# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 6: Redacción de secretos.

**Validates: Requirements 3.4, 4.4, 4.5**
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

PNG = b"\x89PNG" + b"0" * 64

_secreto = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=8, max_size=30).map(
    lambda s: "sk-" + s
)
_prefijo = st.text(alphabet="abc XYZ", max_size=5)
_nombre_var = st.sampled_from(["OPENAI_API_KEY", "ANTHROPIC_API_KEY"])
# Dónde aparece el secreto: campo del OCR, mensaje de excepción o texto ilegible.
_modo = st.sampled_from(["comercio", "descripcion", "fecha", "excepcion", "ilegible", "obligatorio_vacio"])


class TestRedaccionDeSecretos(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop06_", ignore_cleanup_errors=True)))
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
    @given(secreto=_secreto, var=_nombre_var, modo=_modo, prefijo=_prefijo, confianza=st.floats(0.0, 1.0))
    def test_respuesta_no_contiene_secretos(
        self, secreto: str, var: str, modo: str, prefijo: str, confianza: float
    ) -> None:
        """Feature: invoice-analyze-api, Property 6: Redacción de secretos"""
        texto = f"{prefijo}{secreto}"

        payload = {
            "comercio": "Tienda",
            "fecha": "2024-05-01",
            "total": 100.0,
            "moneda": "CRC",
            "categoria": "Alimentación",
        }
        resultado: OcrResult | BaseException
        if modo == "excepcion":
            resultado = RuntimeError(f"fallo con clave {texto}")
        elif modo == "ilegible":
            resultado = OcrResult(text=f"no-json {texto}", confidence=confianza)
        else:
            if modo == "obligatorio_vacio":
                payload["comercio"] = ""
                payload["descripcion"] = texto
            else:
                payload[modo] = texto
            resultado = OcrResult(text=json.dumps(payload), confidence=confianza)
        self.ocr.resultados = [resultado]
        self.ocr.llamadas.clear()

        with mock.patch.dict(os.environ, {var: secreto}):
            r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertNotIn(secreto, json.dumps(cuerpo["validacion"], ensure_ascii=False))
        self.assertNotIn(secreto, json.dumps(cuerpo["advertencias"], ensure_ascii=False))

    @settings(max_examples=100, deadline=None)
    @given(secreto=_secreto, var=_nombre_var, nombre=st.sampled_from(["f.exe", "f.txt", "f"]))
    def test_error_de_archivo_no_contiene_secretos(self, secreto: str, var: str, nombre: str) -> None:
        """Feature: invoice-analyze-api, Property 6: Redacción de secretos (archivo inválido)"""
        with mock.patch.dict(os.environ, {var: secreto}):
            r = self.cliente.post(
                "/facturas/analizar",
                files={"archivo": (f"{secreto}_{nombre}", PNG, "application/octet-stream")},
            )
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertNotIn(secreto, json.dumps(cuerpo["validacion"], ensure_ascii=False))
        self.assertNotIn(secreto, json.dumps(cuerpo["advertencias"], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
