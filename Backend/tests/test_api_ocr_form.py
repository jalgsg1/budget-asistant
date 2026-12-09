# -*- coding: utf-8 -*-
"""Regresión de POST /ocr con subida de .jpg desde Swagger UI.

Antes, ``ruta`` y ``archivo`` eran ``Optional`` y el OpenAPI los publicaba como
``anyOf [string, null]``. Swagger UI no soporta ese esquema en multipart: rellenaba
``ruta`` con "string" y la enviaba junto al archivo, y la API respondía 422.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

from api_pruebas.app import crear_app
from finanzas_mcp.models import OcrResult
from tests._sin_red import SinRedTestCase

JPG = b"\xff\xd8\xff\xe0" + b"0" * 100


def _form_schema(cliente: TestClient) -> dict[str, Any]:
    s = cliente.app.openapi()
    ref = s["paths"]["/ocr"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
    return s["components"]["schemas"][ref.split("/")[-1]]["properties"]


class TestOcrFormulario(SinRedTestCase):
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
        app = crear_app(extractor_ocr=lambda ruta: OcrResult(text="Factura", confidence=0.9))
        self.cliente = self.enterContext(TestClient(app))
        # La red se bloquea después de crear el event loop del TestClient (usa socketpair en Windows).
        super().setUp()

    def test_esquema_sin_anyof_para_swagger(self) -> None:
        props = _form_schema(self.cliente)
        self.assertNotIn("anyOf", props["ruta"])
        self.assertEqual(props["ruta"]["type"], "string")
        self.assertNotIn("anyOf", props["archivo"])
        self.assertEqual(props["archivo"]["type"], "string")

    def test_subida_jpg_ok(self) -> None:
        r = self.cliente.post("/ocr", files={"archivo": ("factura.jpg", JPG, "image/jpeg")})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIs(r.json()["is_untrusted"], True)

    def test_subida_jpg_con_ruta_vacia_ok(self) -> None:
        # Lo que envía Swagger UI cuando el campo ruta queda vacío.
        r = self.cliente.post("/ocr", data={"ruta": ""}, files={"archivo": ("factura.jpg", JPG, "image/jpeg")})
        self.assertEqual(r.status_code, 200, r.text)

    def test_ruta_y_archivo_siguen_siendo_excluyentes(self) -> None:
        r = self.cliente.post("/ocr", data={"ruta": "a.jpg"}, files={"archivo": ("factura.jpg", JPG, "image/jpeg")})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["code"], "VALIDATION_ERROR")

    def test_sin_ruta_ni_archivo_422(self) -> None:
        r = self.cliente.post("/ocr", data={})
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
