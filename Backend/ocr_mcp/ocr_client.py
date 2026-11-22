# -*- coding: utf-8 -*-
"""
ocr_mcp/ocr_client.py
---------------------
Vision LLM wrapper for invoice OCR.

The ``OcrClient`` class encodes an invoice image as base64 and sends it to a
vision-capable LLM (OpenAI GPT-4o or Anthropic Claude) asking for structured JSON
extraction of invoice fields.

The returned ``OcrResult`` has ``is_untrusted=True`` unconditionally — this is
enforced by the ``OcrResult`` dataclass default and is never overridden here.
All diagnostic output goes to ``sys.stderr``; nothing is written to stdout.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from finanzas_mcp.constantes import CATEGORIAS_CERRADAS
from finanzas_mcp.models import OcrResult
from ocr_mcp.ocr_core import calcular_confianzas

# ---------------------------------------------------------------------------
# Prompt engineering
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = (
    "You are an invoice data-extraction engine. "
    "You receive an image of a receipt or invoice and you return ONLY a valid "
    "JSON object — no markdown, no explanation, no extra text. "
    "The JSON must have exactly the following keys "
    "(use null for fields that are not present or unreadable):\n"
    "  comercio   - string: merchant / store name\n"
    "  fecha      - string: transaction date in YYYY-MM-DD format\n"
    "  total      - number: final amount paid\n"
    "  moneda     - string: currency code (CRC or USD only)\n"
    "  subtotal   - number or null: pre-tax subtotal\n"
    "  iva        - number or null: tax amount\n"
    "  categoria  - string or null: expense category; use EXACTLY one of: "
    + ", ".join(CATEGORIAS_CERRADAS)
    + " (null if none fits)\n"
    "  descripcion - string or null: brief description of the purchase\n"
    "In addition, include a 'confidence' object whose keys are those same "
    "field names and whose values are floats from 0.0 to 1.0 representing "
    "how confident you are in each extracted value (0.0 = not found / "
    "unreadable, 1.0 = fully confident).\n"
    "Example output skeleton (do NOT copy these values):\n"
    '{"comercio":"...", "fecha":"...", "total":..., "moneda":"...", '
    '"subtotal":..., "iva":..., "categoria":"...", "descripcion":"...", '
    '"confidence":{"comercio":0.95,"fecha":0.9,"total":0.99,"moneda":0.9,'
    '"subtotal":0.8,"iva":0.8,"categoria":0.6,"descripcion":0.7}}'
)

# Fields that are considered required for overall confidence computation.
_REQUIRED_FIELDS: list[str] = ["comercio", "fecha", "total", "moneda"]

# A field is considered "low confidence" when its individual score is below
# this threshold.
_LOW_CONFIDENCE_THRESHOLD: float = 0.75


PROVEEDORES_SOPORTADOS: tuple[str, ...] = ("openai", "anthropic", "ollama")
# Modelos OCR locales de Ollama soportados. Solo los usa ocr_mcp (proveedor "ollama").
OLLAMA_OCR_MODELS: tuple[str, ...] = ("deepseek-ocr:latest", "glm-ocr:latest")
# Endpoint compatible con OpenAI que expone Ollama (no requiere dependencias nuevas).
_OLLAMA_URL_POR_DEFECTO = "http://localhost:11434/v1"
_CLAVES = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


class ConfigOcrError(ValueError):
    """Configuración OCR incompleta o inválida; el mensaje nombra cada variable."""


@dataclass(frozen=True)
class ConfigOcr:
    proveedor: str  # openai | anthropic | ollama (minúsculas)
    modelo: str
    api_key_var: str | None  # None con ollama


def resolver_url_ollama(env: Mapping[str, str]) -> str:
    """URL base de Ollama: OLLAMA_BASE_URL o el valor por defecto local."""
    return (env.get("OLLAMA_BASE_URL") or "").strip() or _OLLAMA_URL_POR_DEFECTO


def resolver_config_ocr(
    env: Mapping[str, str],
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> ConfigOcr:
    """Resuelve la Config_OCR (OCR_LLM_PROVIDER, OCR_LLM_MODEL) sin valores por defecto."""
    proveedor = (provider or env.get("OCR_LLM_PROVIDER") or "").strip().lower()
    modelo = (model or env.get("OCR_LLM_MODEL") or "").strip()
    faltantes = []
    if not proveedor:
        faltantes.append("OCR_LLM_PROVIDER")
    if not modelo:
        faltantes.append("OCR_LLM_MODEL")
    if faltantes:
        raise ConfigOcrError("Faltan variables de entorno: " + ", ".join(faltantes))
    if proveedor not in PROVEEDORES_SOPORTADOS:
        raise ConfigOcrError(
            f"OCR_LLM_PROVIDER inválido: '{proveedor}'. Use 'openai', 'anthropic' u 'ollama'."
        )
    if proveedor == "ollama":
        if modelo not in OLLAMA_OCR_MODELS:
            raise ConfigOcrError(
                f"Modelo Ollama no soportado: '{modelo}'. "
                f"Use uno de: {', '.join(OLLAMA_OCR_MODELS)}."
            )
        return ConfigOcr(proveedor, modelo, None)
    clave = _CLAVES[proveedor]
    if not ((api_key or "").strip() or (env.get(clave) or "").strip()):
        raise ConfigOcrError(f"Falta la variable de entorno {clave}")
    return ConfigOcr(proveedor, modelo, clave)

# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class OcrClient:
    """Wraps a vision LLM call to extract structured data from an invoice image.

    Parameters
    ----------
    model:
        OpenAI model name that supports vision.  Defaults to ``"gpt-4o"``.
    api_key:
        OpenAI API key.  If not supplied, falls back to the ``OPENAI_API_KEY``
        environment variable (standard LangChain / OpenAI behaviour).
    temperature:
        LLM temperature.  If ``None`` (default), OpenAI uses 0 for maximum
        determinism and Anthropic omits the parameter: recent Claude models
        reject it with ``400 BadRequestError`` ("`temperature` is deprecated").

    Notes
    -----
    ``OcrResult.is_untrusted`` is *always* ``True`` — this invariant is
    enforced by the dataclass default and is **never** altered by this class
    (Requirement 1.5).
    """

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        temperature: float | None = None,
        provider: str | None = None,
    ) -> None:
        config = resolver_config_ocr(os.environ, provider, model, api_key)
        self._provider = config.proveedor
        model = config.modelo
        if config.api_key_var is None:
            # Ollama: el cliente exige un valor; Ollama lo ignora.
            resolved_key = os.environ.get("OLLAMA_API_KEY") or "ollama"
        else:
            resolved_key = (api_key or "").strip() or os.environ[config.api_key_var].strip()
        if self._provider == "anthropic":
            from langchain_anthropic import ChatAnthropic  # import diferido

            extra: dict = {} if temperature is None else {"temperature": temperature}
            self._llm = ChatAnthropic(
                model=model,
                api_key=resolved_key,  # type: ignore[arg-type]
                max_tokens=1024,
                **extra,
            )
        elif self._provider == "ollama":
            from langchain_openai import ChatOpenAI  # import diferido

            self._llm = ChatOpenAI(
                model=model,
                temperature=0 if temperature is None else temperature,
                api_key=resolved_key,  # type: ignore[arg-type]
                base_url=resolver_url_ollama(os.environ),
                max_tokens=1024,
            )
        else:
            from langchain_openai import ChatOpenAI  # import diferido

            self._llm = ChatOpenAI(
                model=model,
                temperature=0 if temperature is None else temperature,
                api_key=resolved_key,  # type: ignore[arg-type]
                max_tokens=1024,
            )
        self._model = model
        self._ultimo_uso: dict[str, int] = {"entrada": 0, "salida": 0}
        print(
            f"[ocr_client] Initialized with provider={self._provider} model={model}",
            file=sys.stderr,
        )
    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract(self, image_path: str) -> OcrResult:
        """Extract invoice fields from an image file.

        Parameters
        ----------
        image_path:
            Absolute path to the image file (jpg, jpeg, png, or pdf).

        Returns
        -------
        OcrResult
            Structured extraction result.  ``is_untrusted`` is always ``True``.
            ``text`` contains the raw JSON string returned by the LLM.
            ``confidence`` is the mean confidence over the required fields.
            ``low_confidence_fields`` lists fields with confidence < 0.75.

        Raises
        ------
        FileNotFoundError
            If the image file does not exist.
        ValueError
            If the LLM response cannot be parsed as JSON.
        """
        path = Path(image_path)
        if not path.exists():
            raise FileNotFoundError(f"Image file not found: {image_path}")

        print(f"[ocr_client] Reading image: {path.name}", file=sys.stderr)
        image_data = self._encode_image(path)
        mime_type = self._mime_type(path)

        print(
            f"[ocr_client] Sending {len(image_data)} base64 chars to {self._model}",
            file=sys.stderr,
        )

        raw_response = self._call_llm(image_data, mime_type)
        print(f"[ocr_client] Raw LLM response length: {len(raw_response)}", file=sys.stderr)

        if self._cargar_json(raw_response) is None:
            # Respuesta ilegible: se falla de forma explícita (OCR_FAILURE aguas arriba)
            # en lugar de devolver confianza 0, que se confundiría con un rechazo válido.
            raise ValueError("La respuesta del LLM no es un JSON válido.")

        resultado = self._parse_response(raw_response)
        resultado.uso_tokens = dict(self._ultimo_uso)
        return resultado

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _encode_image(path: Path) -> str:
        """Return the image content as a base64-encoded ASCII string."""
        with open(path, "rb") as fh:
            return base64.standard_b64encode(fh.read()).decode("ascii")

    @staticmethod
    def _mime_type(path: Path) -> str:
        """Derive the MIME type from the file extension."""
        ext = path.suffix.lower()
        mime_map: dict[str, str] = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".pdf": "application/pdf",
        }
        return mime_map.get(ext, "image/jpeg")

    def _call_llm(self, image_data: str, mime_type: str) -> str:
        """Send the base64 image to the vision LLM and return the raw text."""
        if self._provider == "anthropic":
            if mime_type == "application/pdf":
                media = {
                    "type": "document",
                    "source": {"type": "base64", "media_type": mime_type, "data": image_data},
                }
            else:
                media = {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime_type, "data": image_data},
                }
        else:
            media = {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime_type};base64,{image_data}",
                    "detail": "high",
                },
            }
        message = HumanMessage(content=[{"type": "text", "text": _SYSTEM_PROMPT}, media])
        self._ultimo_uso = {"entrada": 0, "salida": 0}
        response = self._llm.invoke([message])
        uso = getattr(response, "usage_metadata", None)
        if isinstance(uso, dict):
            try:
                self._ultimo_uso = {
                    "entrada": int(uso.get("input_tokens") or 0),
                    "salida": int(uso.get("output_tokens") or 0),
                }
            except (TypeError, ValueError):
                print("[ocr_client] WARNING: usage_metadata inválido", file=sys.stderr)
        return self._texto_de_contenido(response.content)

    @staticmethod
    def _texto_de_contenido(content: Any) -> str:
        """Texto de la respuesta del LLM.

        Con Anthropic ``content`` puede ser una lista de bloques (p. ej. un bloque
        ``thinking`` con ``signature`` antes del bloque ``text``). ``str(lista)``
        produce un repr con comillas simples que no es JSON, así que se unen solo
        los bloques de tipo ``text``.
        """
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            partes: list[str] = []
            for bloque in content:
                if isinstance(bloque, str):
                    partes.append(bloque)
                elif isinstance(bloque, dict) and bloque.get("type") == "text":
                    partes.append(str(bloque.get("text", "")))
            return "".join(partes)
        return str(content)

    @staticmethod
    def _cargar_json(raw: str) -> dict[str, Any] | None:
        """JSON de la respuesta (quita vallas markdown); ``None`` si no es un objeto JSON."""
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            # Remove opening fence (``` or ```json) and closing fence
            start = 1 if lines[0].startswith("```") else 0
            end = len(lines) - 1 if lines[-1].strip() == "```" else len(lines)
            cleaned = "\n".join(lines[start:end])
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _parse_response(self, raw: str) -> OcrResult:
        """Parse the LLM JSON response into an ``OcrResult``.

        The function is tolerant of minor formatting issues (e.g. markdown
        code fences) but always returns ``is_untrusted=True``.
        """
        data = self._cargar_json(raw)
        if data is None:
            print(
                "[ocr_client] ERROR: could not parse LLM response as JSON",
                file=sys.stderr,
            )
            print(f"[ocr_client] Raw response was: {raw[:500]}", file=sys.stderr)
            # Return a minimal OcrResult that signals failure via zero confidence
            return OcrResult(
                text=raw,
                confidence=0.0,
                is_untrusted=True,
                low_confidence_fields=_REQUIRED_FIELDS[:],
                confianza_ocr=0.0,
                confianza_campos={},
            )

        # Extract the per-field confidence map (default to 0.0 for missing entries)
        confidence_map: dict[str, float] = {}
        raw_conf = data.pop("confidence", {})
        confianza_global, confianza_campos, _ = calcular_confianzas(data, raw_conf)
        if isinstance(raw_conf, dict):
            for k, v in raw_conf.items():
                try:
                    confidence_map[k] = float(v)
                except (TypeError, ValueError):
                    confidence_map[k] = 0.0

        # Compute overall confidence as the mean over the required fields
        required_scores = [
            confidence_map.get(f, 0.0) for f in _REQUIRED_FIELDS
        ]
        overall_confidence = (
            sum(required_scores) / len(required_scores) if required_scores else 0.0
        )

        # Collect fields with low individual confidence
        all_fields = list(data.keys()) + [
            f for f in _REQUIRED_FIELDS if f not in data
        ]
        low_confidence_fields = [
            f
            for f in all_fields
            if confidence_map.get(f, 0.0) < _LOW_CONFIDENCE_THRESHOLD
        ]

        # Serialise the structured payload back to a JSON string for `text`
        text_payload = json.dumps(data, ensure_ascii=False)

        print(
            f"[ocr_client] Parsed OK — overall_confidence={overall_confidence:.3f}, "
            f"low_confidence_fields={low_confidence_fields}",
            file=sys.stderr,
        )

        return OcrResult(
            text=text_payload,
            confidence=round(overall_confidence, 4),
            is_untrusted=True,  # ALWAYS True — Requirement 1.5
            low_confidence_fields=low_confidence_fields,
            confianza_ocr=confianza_global,
            confianza_campos=confianza_campos,
        )
