# -*- coding: utf-8 -*-
"""Registro de proveedores LLM (patrón factory) compartido por los roles general y ocr.

Solo importa la biblioteca estándar; langchain se importa dentro de cada constructor.
No importa ocr_mcp ni finanzas_mcp. No escribe en stdout.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

ROL_GENERAL = "general"
ROL_OCR = "ocr"
ROLES: tuple[str, ...] = (ROL_GENERAL, ROL_OCR)
URL_OLLAMA_POR_DEFECTO = "http://localhost:11434/v1"
_VARIABLE_URL_POR_ROL: dict[str, str] = {
    ROL_GENERAL: "LLM_BASE_URL",
    ROL_OCR: "OCR_LLM_BASE_URL",
}


def _validar_rol(rol: str) -> None:
    if rol not in _VARIABLE_URL_POR_ROL:
        raise ValueError(f"Rol LLM desconocido: '{rol}'. Use uno de: {', '.join(ROLES)}.")


def resolver_url_base(rol: str, env: Mapping[str, str]) -> str:
    """Endpoint de Ollama para ``rol``: variable del rol, luego OLLAMA_BASE_URL, luego el local."""
    _validar_rol(rol)
    for variable in (_VARIABLE_URL_POR_ROL[rol], "OLLAMA_BASE_URL"):
        valor = (env.get(variable) or "").strip()
        if valor:
            return valor
    return URL_OLLAMA_POR_DEFECTO


@dataclass(frozen=True)
class ParametrosModelo:
    rol: str                      # ROL_GENERAL | ROL_OCR
    modelo: str                   # nombre del modelo, sin validar aquí
    env: Mapping[str, str]        # entorno del que se leen URL y OLLAMA_API_KEY
    api_key: str | None = None    # None: el constructor aplica su respaldo
    temperature: float | None = None
    max_tokens: int = 1024
    timeout: float | None = None  # solo se envía si no es None
    max_retries: int | None = None  # solo se envía si no es None


ConstructorProveedor = Callable[[ParametrosModelo], Any]
_REGISTRO: dict[str, ConstructorProveedor] = {}


def _normalizar(nombre: str) -> str:
    return nombre.strip().lower()


def registrar_proveedor(nombre: str, constructor: ConstructorProveedor) -> None:
    """Registra (o reemplaza) el constructor de ``nombre`` sin tocar a los creadores."""
    clave = _normalizar(nombre)
    if not clave:
        raise ValueError("El nombre del proveedor LLM no puede estar vacío.")
    _REGISTRO[clave] = constructor


def proveedores_registrados() -> tuple[str, ...]:
    return tuple(_REGISTRO)


def crear_modelo(proveedor: str, params: ParametrosModelo) -> Any:
    """Chat_Model del constructor registrado para ``proveedor`` (sin distinguir mayúsculas)."""
    _validar_rol(params.rol)
    constructor = _REGISTRO.get(_normalizar(proveedor))
    if constructor is None:
        raise ValueError(
            f"Proveedor LLM no registrado: '{proveedor.strip()}'. "
            f"Registrados: {', '.join(_REGISTRO)}."
        )
    return constructor(params)


def _temperatura(params: ParametrosModelo) -> float:
    return 0 if params.temperature is None else params.temperature


def _clave_ollama(params: ParametrosModelo) -> str:
    # Ollama ignora la clave, pero el cliente de OpenAI exige un valor.
    return (
        (params.api_key or "").strip()
        or (params.env.get("OLLAMA_API_KEY") or "").strip()
        or "ollama"
    )


def _construir_openai(params: ParametrosModelo) -> Any:
    from langchain_openai import ChatOpenAI  # import diferido

    return ChatOpenAI(
        model=params.modelo,
        temperature=_temperatura(params),
        api_key=params.api_key,  # type: ignore[arg-type]
        max_tokens=params.max_tokens,
    )


def _construir_anthropic(params: ParametrosModelo) -> Any:
    from langchain_anthropic import ChatAnthropic  # import diferido

    # Modelos Claude recientes rechazan temperature: se omite si es None.
    extra: dict[str, Any] = {} if params.temperature is None else {"temperature": params.temperature}
    return ChatAnthropic(
        model=params.modelo,
        api_key=params.api_key,  # type: ignore[arg-type]
        max_tokens=params.max_tokens,
        **extra,
    )


def _construir_ollama(params: ParametrosModelo) -> Any:
    from langchain_openai import ChatOpenAI  # import diferido (endpoint compatible con OpenAI)

    extra: dict[str, Any] = {}
    if params.timeout is not None:
        extra["timeout"] = params.timeout
    if params.max_retries is not None:
        extra["max_retries"] = params.max_retries
    return ChatOpenAI(
        model=params.modelo,
        temperature=_temperatura(params),
        base_url=resolver_url_base(params.rol, params.env),
        api_key=_clave_ollama(params),  # type: ignore[arg-type]
        max_tokens=params.max_tokens,
        **extra,
    )


registrar_proveedor("openai", _construir_openai)
registrar_proveedor("anthropic", _construir_anthropic)
registrar_proveedor("ollama", _construir_ollama)
