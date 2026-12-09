# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 5: En el análisis OCR solo ``total`` es
obligatorio; los demás campos faltantes se informan como advertencia sin invalidar R1.

**Validates: Requirements 3.3**
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from api_pruebas.app import crear_app
from finanzas_mcp.business.categorias import CLOSED_CATEGORY_LIST
from finanzas_mcp.constantes import CAMPOS_OBLIGATORIOS
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG" + b"0" * 64

_valores_base = st.fixed_dictionaries(
    {
        "comercio": st.text(min_size=1, max_size=20).filter(lambda s: s.strip()),
        "fecha": st.dates(max_value=date(2025, 1, 1)).map(
            lambda d: d.isoformat()
        ),
        "total": st.floats(min_value=0.01, max_value=1_000_000, allow_nan=False, allow_infinity=False),
        "moneda": st.sampled_from(["CRC", "USD"]),
        "categoria": st.sampled_from(list(CLOSED_CATEGORY_LIST)),
    }
)


@st.composite
def _payload_con_faltante(draw: st.DrawFn) -> tuple[dict[str, Any], list[str]]:
    payload = dict(draw(_valores_base))
    obligatorios = list(CAMPOS_OBLIGATORIOS)
    faltantes = draw(
        st.lists(st.sampled_from(obligatorios), min_size=1, max_size=len(obligatorios), unique=True)
    )
    for campo in faltantes:
        if draw(st.booleans()):
            payload.pop(campo, None)
        else:
            payload[campo] = draw(st.sampled_from([None, "", "   "]))
    return payload, faltantes


class TestSoloTotalEsObligatorioEnOcr(SinRedTestCase):
    cliente: ClassVar[TestClient]
    ocr: ClassVar[FakeOcr]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop05_", ignore_cleanup_errors=True)))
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
    @given(datos=_payload_con_faltante())
    def test_solo_total_es_obligatorio_en_ocr(self, datos: tuple[dict[str, Any], list[str]]) -> None:
        """Feature: invoice-analyze-api, Property 5: solo total invalida con R1"""
        payload, faltantes = datos
        self.ocr.resultados = [OcrResult(text=json.dumps(payload), confidence=0.99)]
        self.ocr.llamadas.clear()

        r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()

        for campo in faltantes:
            self.assertIn(campo, cuerpo["campos_no_identificados"])
        r1 = [x for x in cuerpo["validacion"]["reglas"] if x["regla"] == "R1"]
        opcionales = [c for c in faltantes if c != "total"]

        if "total" in faltantes:
            self.assertIs(cuerpo["validacion"]["valid"], False)
            self.assertTrue(r1)
            self.assertTrue(all(x["valid"] is False for x in r1))
            self.assertTrue(all("total" in x["message"] for x in r1))
        else:
            self.assertFalse(r1)
            self.assertIs(cuerpo["validacion"]["valid"], True)

        if opcionales:
            aviso = [a for a in cuerpo["advertencias"] if "no obligatorios" in a]
            self.assertTrue(aviso)
            self.assertTrue(all(c in aviso[0] for c in opcionales))


if __name__ == "__main__":
    unittest.main()
