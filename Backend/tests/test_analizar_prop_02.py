# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 2: Categoría fuera de la lista cerrada.

**Validates: Requirements 2.4**
"""

from __future__ import annotations

import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from api_pruebas.app import crear_app
from finanzas_mcp.business.categorias import CLOSED_CATEGORY_LIST
from finanzas_mcp.models import OcrResult
from tests._dobles import FakeOcr
from tests._sin_red import SinRedTestCase

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def _sin_acentos(texto: str) -> str:
    d = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in d if not unicodedata.combining(c)).casefold().strip()


_EQUIV = {_sin_acentos(c): c for c in CLOSED_CATEGORY_LIST}


def _variante(nombre: str, modo: str) -> str:
    base = nombre if modo != "sin_acentos" else "".join(
        c for c in unicodedata.normalize("NFKD", nombre) if not unicodedata.combining(c)
    )
    if modo == "upper":
        return nombre.upper()
    if modo == "lower":
        return nombre.lower()
    return base


validas = st.builds(
    _variante,
    st.sampled_from(CLOSED_CATEGORY_LIST),
    st.sampled_from(["igual", "upper", "lower", "sin_acentos"]),
)
cualquiera = st.one_of(
    validas,
    st.sampled_from(CLOSED_CATEGORY_LIST).map(lambda c: c + "x"),
    st.text(max_size=20),
)


class TestCategoriaFueraDeListaCerrada(SinRedTestCase):
    cliente: ClassVar[TestClient]
    actual: ClassVar[dict[str, FakeOcr]]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop02_", ignore_cleanup_errors=True)))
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
        actual: dict[str, FakeOcr] = {"ocr": FakeOcr()}
        cls.actual = actual
        app = crear_app(extractor_ocr=lambda ruta: actual["ocr"](ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    # Feature: invoice-analyze-api, Property 2: Categoría fuera de la lista cerrada
    @settings(max_examples=100, deadline=None)
    @given(categoria=cualquiera)
    def test_categoria_fuera_de_lista_cerrada(self, categoria: str) -> None:
        payload = {"comercio": "Tienda", "fecha": "2024-01-15", "total": 100.0,
                   "moneda": "CRC", "categoria": categoria}
        self.actual["ocr"] = FakeOcr(OcrResult(text=json.dumps(payload), confidence=0.95))
        r = self.cliente.post("/facturas/analizar", files={"archivo": ("f.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        oficial = _EQUIV.get(_sin_acentos(categoria)) if categoria.strip() else None
        if oficial is not None:
            self.assertEqual(cuerpo["campos"].get("categoria"), oficial)
            self.assertNotIn("categoria", cuerpo["campos_no_identificados"])
        else:
            self.assertNotIn("categoria", cuerpo["campos"])
            self.assertIn("categoria", cuerpo["campos_no_identificados"])


if __name__ == "__main__":
    unittest.main()
