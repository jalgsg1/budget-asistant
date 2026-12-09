# -*- coding: utf-8 -*-
"""Pruebas de ejemplo de ``POST /facturas/analizar`` y del retiro de ``POST /validar``.

Validates: Requirements 1.1, 1.4, 5.1, 7.1, 7.2, 7.4, 7.5
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from api_pruebas.app import crear_app
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

BACKEND = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
CLAVES = {"campos", "campos_no_identificados", "validacion", "advertencias", "trace_id"}


class TestFacturasAnalizar(SinRedTestCase):
    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(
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
        payload = {"comercio": "Auto Mercado", "total": 15200.0, "moneda": "CRC"}
        ocr = FakeOcr(OcrResult(text=json.dumps(payload), confidence=0.95))
        app = crear_app(extractor_ocr=lambda ruta: ocr(ruta))
        self.cliente = self.enterContext(TestClient(app))
        # La red se bloquea después de crear el event loop del TestClient (usa socketpair en Windows).
        super().setUp()

    def test_png_minimo_devuelve_200_con_cuatro_claves(self) -> None:
        r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(r.json()), CLAVES)

    def test_sin_archivo_devuelve_422_validation_error(self) -> None:
        r = self.cliente.post("/facturas/analizar")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["code"], "VALIDATION_ERROR")

    def test_openapi_contiene_analizar_y_no_validar(self) -> None:
        spec = self.cliente.get("/openapi.json").json()
        self.assertIn("/facturas/analizar", spec["paths"])
        self.assertIn("AnalisisFacturaRespuesta", json.dumps(spec["paths"]["/facturas/analizar"]))
        self.assertNotIn("/validar", spec["paths"])

    def test_post_validar_devuelve_404_estandar(self) -> None:
        r = self.cliente.post("/validar", json={})
        self.assertEqual(r.status_code, 404)
        cuerpo = r.json()
        self.assertIn("code", cuerpo)
        self.assertIn("message", cuerpo)

    def test_rutas_existentes_siguen_registradas(self) -> None:
        rutas = set(self.cliente.get("/openapi.json").json()["paths"])
        for prefijo in ("/ocr", "/transacciones", "/pipeline", "/batch", "/trazas"):
            with self.subTest(prefijo=prefijo):
                self.assertTrue(any(p.startswith(prefijo) for p in rutas), prefijo)


class TestRetiroDeValidar(SinRedTestCase):
    def test_no_existen_factura_py_ni_facturain(self) -> None:
        self.assertFalse((BACKEND / "api_pruebas" / "rutas" / "factura.py").exists())
        for py in (BACKEND / "api_pruebas").rglob("*.py"):
            with self.subTest(archivo=py.relative_to(BACKEND).as_posix()):
                self.assertNotIn("FacturaIn", py.read_text(encoding="utf-8"), py)


if __name__ == "__main__":
    unittest.main()
