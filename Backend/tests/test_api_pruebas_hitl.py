# -*- coding: utf-8 -*-
"""Integración de ``api_pruebas`` con la decisión HITL (spec evaluacion-experimental-paper, tarea 12.4).

Sin red: el OCR se simula con ``FakeOcr`` y las herramientas del Pipeline son
las locales (no se define ``FINANZAS_MCP_URL`` ni ``OCR_MCP_URL``).

**Validates: Requirements 3.1, 8.1, 18.3, 18.4, 18.5, 18.6**
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

from agent.constantes import PROMPT_REGISTRAR, RAZON_SIEMPRE
from api_pruebas.app import crear_app
from api_pruebas.esquemas import BatchRespuesta, PipelineRespuesta
from finanzas_mcp.models import OcrResult
from tests._sin_red import SinRedTestCase

JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
BACKEND = Path(__file__).resolve().parent.parent
CAMPOS_PIPELINE = {"status", "termination_reason", "transaction_id", "trace_id", "mensajes", "prompts"}
CAMPOS_REPORTE = {"batch_id", "subcarpeta", "fecha", "total", "conteos", "imagenes"}
CAMPOS_IMAGEN = {
    "archivo", "clasificacion", "motivo", "detalle", "status", "termination_reason",
    "trace_id", "transaction_id", "reglas_incumplidas", "duplicada_de",
}


def _ocr_factura(total: float) -> OcrResult:
    datos = {"comercio": "Super X", "fecha": "2024-01-10", "total": total,
             "moneda": "CRC", "categoria": "Alimentación"}
    return OcrResult(text=json.dumps(datos, ensure_ascii=False), confidence=0.99, confianza_ocr=0.99)


def _decisiones(traza: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in traza["entries"] if e["action"] == "decision_hitl"]


class TestPolitica(SinRedTestCase):
    def test_politica_en_modo_siempre(self) -> None:
        politica = json.loads((BACKEND / "politica.json").read_text(encoding="utf-8"))
        self.assertEqual(politica["modo_hitl"], "siempre")


class TestApiPruebasHitl(SinRedTestCase):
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
        # patch.dict restaura el entorno completo al salir, incluidas estas claves.
        for variable in ("BATCH_TRACES_DIR", "FINANZAS_MCP_URL", "OCR_MCP_URL"):
            os.environ.pop(variable, None)

        lote = tmp / "facturas" / "lote"
        lote.mkdir(parents=True)
        for nombre in ("a.jpg", "b.jpg", "c.jpg"):
            (lote / nombre).write_bytes(JPG)
        (tmp / "facturas" / "uno.jpg").write_bytes(JPG)

        contador = {"n": 0}

        def extractor(_ruta: str) -> OcrResult:
            contador["n"] += 1
            return _ocr_factura(100.0 * contador["n"])  # totales distintos: sin duplicados

        app = crear_app(extractor_ocr=extractor)
        self.cliente = self.enterContext(TestClient(app))
        # La red se bloquea después de crear el event loop del TestClient (usa socketpair en Windows).
        super().setUp()

    def test_pipeline_run_traza_contiene_decision_hitl(self) -> None:
        r = self.cliente.post("/pipeline/run", json={"ruta": "uno.jpg", "respuestas": ["tok"]})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertEqual(set(cuerpo), CAMPOS_PIPELINE)
        self.assertEqual(CAMPOS_PIPELINE, set(PipelineRespuesta.model_fields))
        self.assertEqual(cuerpo["status"], "success")
        # En modo "siempre" el agente ya no pide token: una factura limpia no muestra prompts.
        self.assertFalse(any(PROMPT_REGISTRAR in p for p in cuerpo["prompts"]))
        self.assertEqual(cuerpo["prompts"], [])

        t = self.cliente.get(f"/trazas/{cuerpo['trace_id']}")
        self.assertEqual(t.status_code, 200, t.text)
        traza = t.json()
        self.assertEqual(len(_decisiones(traza)), 1)
        self.assertIs(traza["decision_hitl"]["hitl_solicitado"], True)
        self.assertEqual(traza["decision_hitl"]["razon"], RAZON_SIEMPRE)
        self.assertEqual(RAZON_SIEMPRE, "modo_hitl=siempre")

    def test_batch_run_cada_traza_contiene_decision_hitl(self) -> None:
        r = self.cliente.post("/batch/run", json={"subcarpeta": "lote", "respuestas_por_defecto": ["tok"]})
        self.assertEqual(r.status_code, 200, r.text)
        cuerpo = r.json()
        self.assertEqual(set(cuerpo), set(BatchRespuesta.model_fields))
        self.assertEqual(set(cuerpo), {"batch_id", "reporte"})
        reporte = cuerpo["reporte"]
        self.assertEqual(set(reporte), CAMPOS_REPORTE)
        self.assertEqual(reporte["total"], 3)
        self.assertEqual(len(reporte["imagenes"]), 3)

        for imagen in reporte["imagenes"]:
            with self.subTest(archivo=imagen.get("archivo")):
                self.assertEqual(set(imagen), CAMPOS_IMAGEN)
                self.assertEqual(imagen["clasificacion"], "ok", imagen)
                t = self.cliente.get(f"/trazas/{imagen['trace_id']}")
                self.assertEqual(t.status_code, 200, t.text)
                self.assertEqual(len(_decisiones(t.json())), 1)

    def test_esquemas_openapi_sin_campos_hitl_nuevos(self) -> None:
        esquemas = self.cliente.app.openapi()["components"]["schemas"]
        self.assertEqual(set(esquemas["PipelineRespuesta"]["properties"]), CAMPOS_PIPELINE)
        self.assertEqual(set(esquemas["ReporteBatch"]["properties"]), CAMPOS_REPORTE)
        self.assertEqual(set(esquemas["ImagenResultado"]["properties"]), CAMPOS_IMAGEN)


if __name__ == "__main__":
    unittest.main()
