# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 1: Partición de campos.

**Validates: Requirements 1.2, 2.1, 2.2, 2.3**
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from hypothesis import given, settings, strategies as st

from api_pruebas.config import cargar_config
from api_pruebas.servicios import CAMPOS_FACTURA, ServiciosNegocio, CLOSED_CATEGORY_LIST
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

_AUSENTE = object()

_texto = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="\x00"),
    min_size=1,
    max_size=20,
).filter(lambda s: s.strip() != "")

_vacios = st.sampled_from([None, "", " ", "   ", "\t", "\n "])

_valores = {
    "comercio": _texto,
    "fecha": st.dates().map(lambda d: d.isoformat()),
    "total": st.one_of(st.floats(min_value=0.01, max_value=1e6, allow_nan=False), _texto),
    "moneda": st.sampled_from(["CRC", "USD", "EUR"]),
    "categoria": st.sampled_from(list(CLOSED_CATEGORY_LIST)),
    "descripcion": _texto,
}


@st.composite
def _salidas_ocr(draw: st.DrawFn) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for nombre in CAMPOS_FACTURA:
        valor = draw(st.one_of(st.just(_AUSENTE), _vacios, _valores[nombre]))
        if valor is not _AUSENTE:
            payload[nombre] = valor
    extras = draw(
        st.dictionaries(
            st.text(min_size=1, max_size=8).filter(lambda k: k not in CAMPOS_FACTURA),
            st.one_of(st.none(), st.integers(), _texto),
            max_size=3,
        )
    )
    return {**extras, **payload}


def _presente(valor: Any) -> bool:
    return valor is not None and not (isinstance(valor, str) and not valor.strip())


class TestParticionDeCampos(SinRedTestCase):
    def setUp(self) -> None:
        super().setUp()
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.config = cargar_config(
            {
                "MCP_USER_ID": "usuario_test",
                "DB_PATH": str(tmp / "t.db"),
                "INVOICES_DIR": str(tmp / "facturas"),
                "TRACES_DIR": str(tmp / "traces"),
            }
        )

    @settings(max_examples=100, deadline=None)
    @given(payload=_salidas_ocr())
    def test_particion_de_campos(self, payload: dict[str, Any]) -> None:
        """Feature: invoice-analyze-api, Property 1: Partición de campos."""
        ocr = FakeOcr(OcrResult(text=json.dumps(payload), confidence=1.0))
        servicios = ServiciosNegocio(self.config, ocr)

        resp = servicios.analizar_subida("factura.png", PNG)

        campos = set(resp.campos)
        no_ident = resp.campos_no_identificados
        # Cada Campo_Factura aparece en exactamente uno de los dos contenedores.
        self.assertTrue(campos.isdisjoint(no_ident))
        self.assertEqual(len(no_ident), len(set(no_ident)))
        self.assertEqual(campos | set(no_ident), set(CAMPOS_FACTURA))
        # campos: solo valores no nulos ni vacíos; no_identificados: exactamente el resto.
        esperados = {n for n in CAMPOS_FACTURA if _presente(payload.get(n))}
        self.assertEqual(campos, esperados)
        self.assertEqual(set(no_ident), set(CAMPOS_FACTURA) - esperados)
        # Orden de CAMPOS_FACTURA y sin claves ajenas.
        self.assertEqual(no_ident, [n for n in CAMPOS_FACTURA if n in set(no_ident)])
        self.assertEqual(list(resp.campos), [n for n in CAMPOS_FACTURA if n in campos])
        self.assertEqual(ocr.n_llamadas, 1)


if __name__ == "__main__":
    unittest.main()
