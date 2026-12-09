# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 11: El análisis no registra datos
(ni base ni trazas de batch) y escribe una traza por llamada en TRACES_DIR.

**Validates: Requirements 6.1, 6.2, 6.3**
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from api_pruebas.app import crear_app
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG" + b"0" * 64

_texto = st.text(min_size=1, max_size=20)

_payload = st.fixed_dictionaries(
    {},
    optional={
        "comercio": _texto,
        "fecha": st.dates().map(lambda d: d.isoformat()),
        "total": st.floats(min_value=0.01, max_value=1e6, allow_nan=False),
        "moneda": st.sampled_from(["CRC", "USD", "EUR"]),
        "categoria": st.sampled_from(["alimentacion", "transporte", "otra", "invalida"]),
    },
)

_ocr_texto = st.one_of(
    _payload.map(json.dumps),
    st.just("no es json"),
    st.just("{}"),
)


def _filas(db: Path) -> int:
    if not db.exists():
        return 0
    con = sqlite3.connect(str(db))
    try:
        try:
            return con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        except sqlite3.OperationalError:
            return 0
    finally:
        con.close()


def _contenido(directorio: Path) -> dict[str, bytes | None]:
    if not directorio.exists():
        return {}
    return {
        str(p.relative_to(directorio)): (p.read_bytes() if p.is_file() else None)
        for p in sorted(directorio.rglob("*"))
    }


class TestAnalisisSinEfectosSecundarios(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]
    rutas: ClassVar[dict[str, Path]]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop11_", ignore_cleanup_errors=True)))
        cls.rutas = {
            "db": tmp / "test.db",
            "traces": tmp / "traces",
            "batch": tmp / "batch_traces",
        }
        cls.enterClassContext(
            mock.patch.dict(
                os.environ,
                {
                    "MCP_USER_ID": "usuario_test",
                    "DB_PATH": str(cls.rutas["db"]),
                    "INVOICES_DIR": str(tmp / "facturas"),
                    "TRACES_DIR": str(cls.rutas["traces"]),
                    "BATCH_TRACES_DIR": str(cls.rutas["batch"]),
                },
            )
        )
        ocr = FakeOcr(OcrResult(text="{}", confidence=0.99))
        cls.ocr = ocr
        app = crear_app(extractor_ocr=lambda ruta: ocr(ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    @settings(max_examples=100, deadline=None)
    @given(
        texto=_ocr_texto,
        confianza=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
        n=st.integers(min_value=1, max_value=4),
    )
    def test_analisis_sin_efectos_secundarios(self, texto: str, confianza: float, n: int) -> None:
        """Feature: invoice-analyze-api, Property 11: Análisis sin efectos secundarios"""
        rutas = self.rutas
        self.ocr.resultados = [OcrResult(text=texto, confidence=confianza)]

        filas_antes = _filas(rutas["db"])
        traces_antes = _contenido(rutas["traces"])
        batch_antes = _contenido(rutas["batch"])

        respuestas: list[dict[str, Any]] = []
        for _ in range(n):
            r = self.cliente.post(
                "/facturas/analizar",
                files={"archivo": ("f.png", PNG, "image/png")},
            )
            self.assertEqual(r.status_code, 200, r.text)
            respuestas.append(r.json())

        self.assertEqual(_filas(rutas["db"]), filas_antes)
        self.assertEqual(_contenido(rutas["batch"]), batch_antes)

        # Cada análisis escribe exactamente una traza nueva, consultable por /trazas.
        traces_despues = _contenido(rutas["traces"])
        self.assertTrue(all(traces_despues.get(k) == v for k, v in traces_antes.items()))
        nuevas = [k for k in traces_despues if k not in traces_antes]
        self.assertEqual(len(nuevas), n)
        ids = [resp["trace_id"] for resp in respuestas]
        self.assertEqual(len(set(ids)), n)
        for trace_id in ids:
            traza = self.cliente.get(f"/trazas/{trace_id}")
            self.assertEqual(traza.status_code, 200, traza.text)
            self.assertEqual(traza.json()["user_id"], "usuario_test")

        sin_id = [{k: v for k, v in resp.items() if k != "trace_id"} for resp in respuestas]
        self.assertTrue(all(resp == sin_id[0] for resp in sin_id))


if __name__ == "__main__":
    unittest.main()
