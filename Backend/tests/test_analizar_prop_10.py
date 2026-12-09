# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 10: Sin archivos temporales residuales.

**Validates: Requirements 5.2**
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from api_pruebas.app import crear_app
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

MAX_BYTES = 512
PNG = b"\x89PNG" + b"0" * 64
PDF = b"%PDF" + b"0" * 64

_JSON_OK = json.dumps({"merchant": "Tienda", "total": 10.5, "currency": "CRC"})

Caso = tuple[str, bytes, list[OcrResult | BaseException]]


@st.composite
def _casos(draw: st.DrawFn) -> Caso:
    """Devuelve (nombre, contenido, ocr_resultados) de un caso exitoso o fallido."""
    tipo = draw(
        st.sampled_from(["exito_png", "exito_pdf", "excepcion", "json", "extension", "firma", "tamano"])
    )
    if tipo == "exito_png":
        return "f.png", PNG, [OcrResult(text=_JSON_OK, confidence=0.99)]
    if tipo == "exito_pdf":
        return "f.pdf", PDF, [OcrResult(text=_JSON_OK, confidence=0.99)]
    if tipo == "excepcion":
        exc = draw(st.sampled_from([RuntimeError, ValueError, OSError, KeyError, TypeError]))
        return "f.png", PNG, [exc(draw(st.text(max_size=20)))]
    if tipo == "json":
        texto = draw(st.sampled_from(["", "{", "no es json", "[1, 2]", "null", "42"]))
        return "f.png", PNG, [OcrResult(text=texto, confidence=0.99)]
    if tipo == "extension":
        ext = draw(st.sampled_from([".exe", ".txt", ".gif", ".zip", ""]))
        return "f" + ext, PNG, [OcrResult(text="{}", confidence=0.99)]
    if tipo == "firma":
        return "f.png", b"%PDF" + b"0" * 32, [OcrResult(text="{}", confidence=0.99)]
    relleno = draw(st.integers(min_value=1, max_value=200))
    return "f.png", PNG + b"0" * (MAX_BYTES + relleno), [OcrResult(text="{}", confidence=0.99)]


def _listar(directorio: Path) -> set[str]:
    if not directorio.exists():
        return set()
    return {os.path.join(r, n) for r, _, ns in os.walk(directorio) for n in ns}


class TestSinArchivosTemporalesResiduales(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]
    temp_dir: ClassVar[Path]
    invoices: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop10_", ignore_cleanup_errors=True)))
        cls.temp_dir = tmp / "temporal"
        cls.temp_dir.mkdir()
        cls.invoices = tmp / "facturas"
        cls.enterClassContext(
            mock.patch.dict(
                os.environ,
                {
                    "MCP_USER_ID": "usuario_test",
                    "DB_PATH": str(tmp / "test.db"),
                    "INVOICES_DIR": str(cls.invoices),
                    "TRACES_DIR": str(tmp / "traces"),
                    "MAX_IMAGE_BYTES": str(MAX_BYTES),
                },
            )
        )
        cls.enterClassContext(mock.patch.object(tempfile, "tempdir", str(cls.temp_dir)))
        ocr = FakeOcr(OcrResult(text="{}", confidence=0.99))
        cls.ocr = ocr
        app = crear_app(extractor_ocr=lambda ruta: ocr(ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    @settings(max_examples=100, deadline=None)
    @given(caso=_casos())
    def test_sin_archivos_temporales_residuales(self, caso: Caso) -> None:
        """Feature: invoice-analyze-api, Property 10: Sin archivos temporales residuales"""
        nombre, contenido, resultados = caso
        self.ocr.resultados = resultados
        self.ocr.llamadas.clear()
        antes_temp = _listar(self.temp_dir)
        antes_inv = _listar(self.invoices)

        r = self.cliente.post(
            "/facturas/analizar", files={"archivo": (nombre, contenido, "application/octet-stream")}
        )

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(_listar(self.temp_dir), antes_temp)
        self.assertEqual(_listar(self.invoices), antes_inv)
        for args, _ in self.ocr.llamadas:
            self.assertFalse(os.path.exists(args[0]))


if __name__ == "__main__":
    unittest.main()
