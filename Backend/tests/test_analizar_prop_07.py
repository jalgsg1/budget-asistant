# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 7: Advertencia de baja confianza.

**Validates: Requirements 4.2**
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
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG" + b"0" * 64
MARCA = "Confianza OCR baja"

_unidad = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)


class TestAdvertenciaBajaConfianza(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop07_", ignore_cleanup_errors=True)))
        cls.enterClassContext(
            mock.patch.dict(
                os.environ,
                {
                    "MCP_USER_ID": "usuario_test",
                    "DB_PATH": str(tmp / "test.db"),
                    "INVOICES_DIR": str(tmp / "facturas"),
                    "TRACES_DIR": str(tmp / "traces"),
                },
            )
        )
        ocr = FakeOcr(OcrResult(text="{}", confidence=0.99))
        cls.ocr = ocr
        app = crear_app(extractor_ocr=lambda ruta: ocr(ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    @settings(max_examples=100, deadline=None)
    @given(confianza=_unidad, umbral=_unidad)
    def test_advertencia_baja_confianza_iff_menor_que_umbral(self, confianza: float, umbral: float) -> None:
        """Feature: invoice-analyze-api, Property 7: Advertencia de baja confianza"""
        self.ocr.resultados = [OcrResult(text="{}", confidence=confianza)]
        self.ocr.llamadas.clear()

        policy = self.cliente.app.state.config.policy
        with mock.patch.object(policy, "umbral_confianza_ocr", umbral):
            r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG, "image/png")})

        self.assertEqual(r.status_code, 200, r.text)
        hay_aviso = any(MARCA in a for a in r.json()["advertencias"])
        self.assertIs(hay_aviso, confianza < umbral)


if __name__ == "__main__":
    unittest.main()
