# -*- coding: utf-8 -*-
"""Feature: invoice-analyze-api, Property 3: Forma de la respuesta de análisis.

Para cualquier archivo válido, inválido o con OCR fallido, la respuesta es HTTP 200
con exactamente las claves ``campos``, ``campos_no_identificados``, ``validacion``,
``advertencias`` y ``trace_id``; ``validacion`` tiene ``valid`` y ``reglas`` y cada regla tiene
``regla``, ``valid``, ``code`` y ``message``; ``advertencias`` es lista de cadenas.

**Validates: Requirements 1.3, 3.1, 4.1**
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

CLAVES_RESPUESTA = {
    "campos", "campos_no_identificados", "validacion", "advertencias", "trace_id",
}
CLAVES_REGLA = {"regla", "valid", "code", "message"}

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPG = b"\xff\xd8\xff\xe0" + b"0" * 64

_valor = st.one_of(
    st.none(),
    st.text(max_size=20),
    st.integers(min_value=-10**6, max_value=10**6),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
)
_payload = st.dictionaries(
    st.sampled_from(
        ["comercio", "fecha", "total", "moneda", "categoria", "subtotal", "iva", "descripcion", "otro"]
    ),
    _valor,
    max_size=9,
)

_resultado_ocr = st.one_of(
    # OCR exitoso con JSON de objeto.
    st.builds(
        lambda p, c: OcrResult(text=json.dumps(p), confidence=c),
        _payload,
        st.floats(min_value=0.0, max_value=1.0),
    ),
    # JSON ilegible o que no es objeto.
    st.builds(lambda t: OcrResult(text=t, confidence=0.9), st.text(max_size=30)),
    st.just(OcrResult(text="[1, 2]", confidence=0.9)),
    # Excepción del extractor.
    st.sampled_from([RuntimeError("boom"), ValueError("x"), OSError("disco")]),
)

_archivo = st.one_of(
    st.just(("factura.png", PNG)),
    st.just(("factura.jpg", JPG)),
    st.just(("factura.exe", b"MZ" + b"0" * 10)),  # extensión no permitida
    st.just(("factura.png", b"no-es-png")),  # firma incorrecta
    st.just(("factura.png", PNG + b"0" * 5000)),  # excede max_upload_bytes
)


class TestFormaDeLaRespuesta(SinRedTestCase):
    cliente: ClassVar[TestClient]
    actual: ClassVar[dict[str, FakeOcr]]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="prop03_", ignore_cleanup_errors=True)))
        cls.enterClassContext(
            mock.patch.dict(
                os.environ,
                {
                    "MCP_USER_ID": "usuario_test",
                    "DB_PATH": str(base / "test.db"),
                    "INVOICES_DIR": str(base / "facturas"),
                    "TRACES_DIR": str(base / "traces"),
                    "MAX_IMAGE_BYTES": "1000",
                },
            )
        )
        actual: dict[str, FakeOcr] = {"ocr": FakeOcr()}
        cls.actual = actual
        app = crear_app(extractor_ocr=lambda ruta: actual["ocr"](ruta))
        # El event loop del TestClient se crea aquí, antes de que SinRedTestCase bloquee la red.
        cls.cliente = cls.enterClassContext(TestClient(app))

    @settings(max_examples=100, deadline=None)
    @given(archivo=_archivo, resultado=_resultado_ocr)
    def test_forma_de_la_respuesta(
        self, archivo: tuple[str, bytes], resultado: OcrResult | BaseException
    ) -> None:
        """Feature: invoice-analyze-api, Property 3: Forma de la respuesta de análisis."""
        self.actual["ocr"] = FakeOcr([resultado])
        nombre, contenido = archivo

        r = self.cliente.post("/facturas/analizar", files={"archivo": (nombre, contenido)})

        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertEqual(set(cuerpo), CLAVES_RESPUESTA)
        self.assertIsInstance(cuerpo["campos"], dict)
        self.assertIsInstance(cuerpo["campos_no_identificados"], list)
        validacion = cuerpo["validacion"]
        self.assertEqual(set(validacion), {"valid", "reglas"})
        self.assertIsInstance(validacion["valid"], bool)
        self.assertIsInstance(validacion["reglas"], list)
        for regla in validacion["reglas"]:
            self.assertEqual(set(regla), CLAVES_REGLA)
        self.assertIsInstance(cuerpo["advertencias"], list)
        self.assertTrue(all(isinstance(a, str) for a in cuerpo["advertencias"]))
        self.assertIsInstance(cuerpo["trace_id"], str)
        self.assertTrue(cuerpo["trace_id"])


if __name__ == "__main__":
    unittest.main()
