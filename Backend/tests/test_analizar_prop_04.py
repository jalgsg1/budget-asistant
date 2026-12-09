# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 4: La validación refleja a evaluar_factura.

**Validates: Requirements 3.2**
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from api_pruebas.app import crear_app
from api_pruebas.servicios import CAMPOS_OBLIGATORIOS_OCR
from finanzas_mcp.business.categorias import CLOSED_CATEGORY_LIST
from finanzas_mcp.business.factura import evaluar_factura
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG" + b"0" * 64

_texto = st.one_of(st.none(), st.just(""), st.just("   "), st.text(min_size=1, max_size=20))
_fecha = st.one_of(
    st.none(),
    st.dates().map(lambda d: d.isoformat()),
    st.just("31/12/2024"),
    st.just("no-es-fecha"),
    st.just(""),
)
_numero = st.one_of(
    st.none(),
    st.floats(min_value=-1000, max_value=1_000_000, allow_nan=False, allow_infinity=False),
    st.just(0),
)
_moneda = st.one_of(st.none(), st.sampled_from(["CRC", "USD", "crc", "EUR", "XXX", ""]))
_categoria = st.one_of(
    st.none(),
    st.sampled_from(list(CLOSED_CATEGORY_LIST)),
    st.sampled_from(list(CLOSED_CATEGORY_LIST)).map(str.upper),
    st.text(max_size=12),
)

_payload = st.fixed_dictionaries(
    {},
    optional={
        "comercio": _texto,
        "fecha": _fecha,
        "total": _numero,
        "moneda": _moneda,
        "categoria": _categoria,
        "descripcion": _texto,
    },
)


class TestValidacionReflejaEvaluarFactura(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop04_", ignore_cleanup_errors=True)))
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
    @given(payload=_payload)
    def test_validacion_refleja_evaluar_factura(self, payload: dict[str, Any]) -> None:
        """Feature: invoice-analyze-api, Property 4: La validación refleja a evaluar_factura"""
        self.ocr.resultados = [OcrResult(text=json.dumps(payload), confidence=0.99)]
        self.ocr.llamadas.clear()

        r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        campos = cuerpo["campos"]
        faltan_obligatorios = any(
            c in cuerpo["campos_no_identificados"] for c in CAMPOS_OBLIGATORIOS_OCR
        )

        # En el análisis OCR la R1 de evaluar_factura se reemplaza por la de total.
        esperado = evaluar_factura(dict(campos))
        fallidas = {(x.regla, x.code) for x in esperado.reglas if x.regla != "R1"}

        validacion = cuerpo["validacion"]
        self.assertIs(validacion["valid"], not (bool(fallidas) or faltan_obligatorios))
        obtenidas = {(x["regla"], x["code"]) for x in validacion["reglas"]}
        self.assertLessEqual(fallidas, obtenidas)


if __name__ == "__main__":
    unittest.main()
