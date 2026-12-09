# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 9: Respuesta de fallo uniforme.

**Validates: Requirements 4.4, 4.5**
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from api_pruebas.app import crear_app
from api_pruebas.servicios import CAMPOS_FACTURA
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

MAX_BYTES = 512
PNG = b"\x89PNG" + b"0" * 64

_mensaje = st.text(max_size=40)


class _ErrorPersonalizado(Exception):
    pass


_excepciones = st.tuples(
    st.sampled_from([RuntimeError, ValueError, OSError, KeyError, TypeError, _ErrorPersonalizado]),
    _mensaje,
).map(lambda t: t[0](t[1]))

_json_ilegible = st.one_of(
    st.just(""),
    st.just("{"),
    st.just("no es json"),
    st.just("[1, 2]"),
    st.just("null"),
    st.just("42"),
    st.text(max_size=30).filter(lambda s: not s.strip().startswith(("{", "[", '"')) and s.strip() not in {"null", "true", "false"}),
)

_nombre = st.text(alphabet="abcdefg", min_size=1, max_size=6)

Caso = tuple[str, bytes, list[OcrResult | BaseException]]


@st.composite
def _fallos(draw: st.DrawFn) -> Caso:
    """Devuelve (nombre, contenido, ocr_resultados) de un caso de fallo."""
    tipo = draw(st.sampled_from(["excepcion", "json", "extension", "firma", "tamano"]))
    base = PNG
    if tipo == "excepcion":
        return "f.png", base, [draw(_excepciones)]
    if tipo == "json":
        return "f.png", base, [OcrResult(text=draw(_json_ilegible), confidence=0.99)]
    if tipo == "extension":
        ext = draw(st.sampled_from([".exe", ".txt", ".gif", ".bmp", ".zip", ""]))
        return draw(_nombre) + ext, base, [OcrResult(text="{}", confidence=0.99)]
    if tipo == "firma":
        ext, firma_ajena = draw(
            st.sampled_from(
                [(".png", b"%PDF"), (".pdf", b"\x89PNG"), (".jpg", b"\x89PNG"), (".jpeg", b"%PDF"), (".png", b"xxxx")]
            )
        )
        return draw(_nombre) + ext, firma_ajena + b"0" * 32, [OcrResult(text="{}", confidence=0.99)]
    relleno = draw(st.integers(min_value=1, max_value=200))
    return "f.png", PNG + b"0" * (MAX_BYTES + relleno), [OcrResult(text="{}", confidence=0.99)]


class TestRespuestaDeFalloUniforme(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop09_", ignore_cleanup_errors=True)))
        cls.enterClassContext(
            mock.patch.dict(
                os.environ,
                {
                    "MCP_USER_ID": "usuario_test",
                    "DB_PATH": str(tmp / "test.db"),
                    "INVOICES_DIR": str(tmp / "facturas"),
                    "TRACES_DIR": str(tmp / "traces"),
                    "MAX_IMAGE_BYTES": str(MAX_BYTES),
                },
            )
        )
        ocr = FakeOcr(OcrResult(text="{}", confidence=0.99))
        cls.ocr = ocr
        app = crear_app(extractor_ocr=lambda ruta: ocr(ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    @settings(max_examples=100, deadline=None)
    @given(caso=_fallos())
    def test_respuesta_de_fallo_uniforme(self, caso: Caso) -> None:
        """Feature: invoice-analyze-api, Property 9: Respuesta de fallo uniforme"""
        nombre, contenido, resultados = caso
        self.ocr.resultados = resultados
        self.ocr.llamadas.clear()

        r = self.cliente.post(
            "/facturas/analizar", files={"archivo": (nombre, contenido, "application/octet-stream")}
        )

        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertEqual(cuerpo["campos"], {})
        self.assertEqual(set(cuerpo["campos_no_identificados"]), set(CAMPOS_FACTURA))
        # CAMPOS_FACTURA: comercio, fecha, total, moneda, categoria y descripcion.
        self.assertEqual(len(CAMPOS_FACTURA), 6)
        self.assertEqual(len(cuerpo["campos_no_identificados"]), len(CAMPOS_FACTURA))
        self.assertGreaterEqual(len(cuerpo["advertencias"]), 1)
        self.assertTrue(all(isinstance(a, str) and a.strip() for a in cuerpo["advertencias"]))


if __name__ == "__main__":
    unittest.main()
