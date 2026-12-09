# -*- coding: utf-8 -*-
"""Property 2: Preservation - invocaciones con image_path (spec docker-agent-image-path).

**Validates: Requirements 3.1, 3.2, 3.3, 3.4**
"""

from __future__ import annotations

import contextlib
import io
import unittest
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import yaml
from hypothesis import given, settings, strategies as st

from agent import main as cli

BACKEND_DIR = Path(__file__).resolve().parent.parent

EXIT_MAP = {"success": 0, "validation_error": 1, "user_abort": 2,
            "step_limit": 3, "token_limit": 3}

paths = st.text(min_size=1).filter(lambda s: s.strip() and not s.startswith("-") and "\x00" not in s)


class _FakeStdin:
    def __init__(self, tty: bool) -> None:
        self._tty = tty
        self.reads = 0

    def isatty(self) -> bool:
        return self._tty

    def readline(self) -> str:
        self.reads += 1
        raise AssertionError("stdin no debe leerse cuando hay image_path")

    read = readline


class _FakeToolbox:
    def __init__(self, user_id: str) -> None:
        self.tools: dict[str, Any] = {}

    def __enter__(self) -> _FakeToolbox:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@contextlib.contextmanager
def _setup(status: str, tty: bool) -> Iterator[tuple[list[str], _FakeStdin]]:
    calls: list[str] = []

    def fake_run_cli(
        image_path: str,
        tools: Any,
        io: Any = None,
        policy: Any = None,
        user_id: str | None = None,
        traces_dir: str | None = None,
    ) -> SimpleNamespace:
        calls.append(image_path)
        return SimpleNamespace(status=status, termination_reason="x", transaction_id=None)

    stdin = _FakeStdin(tty)
    with contextlib.ExitStack() as pila:
        pila.enter_context(mock.patch.object(cli, "McpToolbox", _FakeToolbox))
        pila.enter_context(mock.patch.object(cli, "run_cli", fake_run_cli))
        pila.enter_context(mock.patch.object(cli, "_force_utf8", lambda: None))
        pila.enter_context(mock.patch.object(cli.sys, "stdin", stdin))
        # La CLI informa el resultado por stdout; se captura para no ensuciar la salida de las pruebas.
        pila.enter_context(contextlib.redirect_stdout(io.StringIO()))
        yield calls, stdin


class PreservacionImagePathTest(unittest.TestCase):
    @settings(max_examples=50, deadline=None)
    @given(ruta=paths, status=st.sampled_from(sorted(EXIT_MAP)), tty=st.booleans())
    def test_argv_ruta_preserved(self, ruta: str, status: str, tty: bool) -> None:
        with _setup(status, tty) as (calls, stdin):
            code = cli.main(argv=[ruta])
        self.assertEqual(calls, [ruta])
        self.assertEqual(stdin.reads, 0)
        self.assertEqual(code, EXIT_MAP[status])

    @settings(max_examples=50, deadline=None)
    @given(ruta=paths, status=st.sampled_from(sorted(EXIT_MAP)), tty=st.booleans())
    def test_image_path_kwarg_no_stdin(self, ruta: str, status: str, tty: bool) -> None:
        with _setup(status, tty) as (calls, stdin):
            code = cli.main(image_path=ruta)
        self.assertEqual(calls, [ruta])
        self.assertEqual(stdin.reads, 0)
        self.assertEqual(code, EXIT_MAP[status])

    def test_exit_codes_map_unchanged(self) -> None:
        self.assertEqual(cli._EXIT_CODES, EXIT_MAP)


# ---------------------------------------------------------------------------
# docker-compose.yml
# ---------------------------------------------------------------------------

SERVICIOS_COMPOSE = ("finanzas-mcp", "ocr-mcp", "api-pruebas")


class ComposeTest(unittest.TestCase):
    compose: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.compose = yaml.safe_load((BACKEND_DIR / "docker-compose.yml").read_text(encoding="utf-8"))

    def test_compose_services_volumes_env(self) -> None:
        for svc in SERVICIOS_COMPOSE:
            with self.subTest(svc=svc):
                self.assertIn(svc, self.compose["services"])
                s = self.compose["services"][svc]
                self.assertLessEqual(
                    {"./data:/app/data", "./facturas:/app/facturas", "./traces:/app/traces"}, set(s["volumes"])
                )
                env = s["environment"]
                self.assertEqual(env["DB_PATH"], "/app/data/facturas.db")
                self.assertEqual(env["INVOICES_DIR"], "/app/facturas")
                self.assertEqual(env["TRACES_DIR"], "/app/traces")
                self.assertEqual(env["MCP_USER_ID"], "${MCP_USER_ID:-default_user}")

    def test_compose_service_commands(self) -> None:
        sv = self.compose["services"]
        # Los MCP corren por Streamable HTTP dentro de compose.
        self.assertEqual(sv["finanzas-mcp"]["command"][:3], ["python", "-m", "finanzas_mcp.server"])
        self.assertIn("streamable-http", sv["finanzas-mcp"]["command"])
        self.assertEqual(sv["ocr-mcp"]["command"][:3], ["python", "-m", "ocr_mcp.server"])
        self.assertIn("streamable-http", sv["ocr-mcp"]["command"])
        self.assertEqual(sv["api-pruebas"]["command"][:3], ["python", "-m", "api_pruebas"])
        # El servicio CLI "gestor-facturas" (perfil "cli") quedó comentado en el commit 134950e;
        # el nombre sigue vivo como la imagen común que construyen y usan los tres servicios.
        self.assertEqual(set(sv), set(SERVICIOS_COMPOSE))
        for svc in SERVICIOS_COMPOSE:
            with self.subTest(svc=svc):
                self.assertEqual(sv[svc]["image"], "gestor-facturas:latest")


if __name__ == "__main__":
    unittest.main()
