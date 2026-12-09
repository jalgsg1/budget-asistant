# Design Document: llm-model-factory

## Overview

Two places build LangChain chat models with their own `if/elif` chain per provider:

- `baseline/llm.py::crear_modelo_chat` (general role). `ClienteLangChain` and `agent/agente_llm.py::ModeloChatLangChain` call it.
- `ocr_mcp/ocr_client.py::OcrClient.__init__` (OCR role). `ocr_mcp/server.py`, `api_pruebas/servicios.py` and `eval/runner.py` construct it.

This design adds a neutral package `llm_factory/` with a provider registry (factory pattern) and a per-role base URL resolver. Both creators keep their public signatures and their role-specific parameters, and delegate the provider dispatch to `llm_factory.crear_modelo`. Each role selects a local model (`ollama`) or a remote one (`openai`, `anthropic`) through its existing variables (`LLM_PROVIDER`/`LLM_MODEL`, `OCR_LLM_PROVIDER`/`OCR_LLM_MODEL`). Each role can also point to its own Ollama endpoint (`LLM_BASE_URL`, `OCR_LLM_BASE_URL`), and `OLLAMA_BASE_URL` stays as the shared fallback.

Out of scope: variable names, configuration error messages, the OCR prompts, `_OLLAMA_STOP`, image downscaling, field normalization, `_call_llm` content building, `docker-compose.yml` and `Dockerfile`.

### Design decisions

| Decision | Chosen option | Alternative considered | Reason |
|---|---|---|---|
| Location of the registry | New top-level package `llm_factory/` | Put it in `baseline/` or `ocr_mcp/` | `baseline` must not import `ocr_mcp` (Req 3.8), and `ocr_mcp` importing `baseline` would couple the MCP server to evaluation code. A neutral package keeps both directions clean. |
| Who owns per-role parameters | The caller (`crear_modelo_chat`, `OcrClient`) passes `max_tokens`, `timeout`, `max_retries` | Per-role tables inside the factory | The values differ by role and provider (OCR Ollama uses 512 tokens and a timeout). Keeping them at the call site keeps each creator's current numbers visible where they were, and the factory stays role-agnostic except for the base URL. |
| Who owns provider differences | The builder (temperature default, Anthropic temperature omission, Ollama key and base URL) | The caller | These rules are identical in both roles today, so they belong to the provider. |
| Environment access | `ParametrosModelo.env: Mapping[str, str]` supplied by the caller | Read `os.environ` inside the factory | Req 2.6 and testability: tests pass plain dicts. |
| Config validation lists | `PROVEEDORES_LLM` and `PROVEEDORES_SOPORTADOS` stay as constants | Derive them from the registry | Error messages must stay byte-identical (Req 3.7, 4.7). A new provider registered at runtime is reachable through `crear_modelo`; exposing it through `LLM_PROVIDER` also needs those tuples updated, which lives outside the creators (Req 1.4 is still met). |

## Architecture

```mermaid
flowchart LR
    subgraph general["Role: general"]
        CL[baseline.llm.ClienteLangChain]
        MC[agent.agente_llm.ModeloChatLangChain]
        CMC[baseline.llm.crear_modelo_chat]
        RCL[baseline.llm.resolver_config_llm]
    end
    subgraph ocr["Role: ocr"]
        SRV[ocr_mcp.server / api_pruebas / eval.runner]
        OC[ocr_mcp.ocr_client.OcrClient]
        RCO[ocr_mcp.ocr_client.resolver_config_ocr]
    end
    subgraph factory["llm_factory (stdlib only at import)"]
        CM[crear_modelo]
        REG[(_REGISTRO)]
        URL[resolver_url_base]
        BO[_construir_openai]
        BA[_construir_anthropic]
        BL[_construir_ollama]
    end
    CL --> CMC
    MC --> CMC
    CMC -- "ROL_GENERAL" --> CM
    RCL -.config.-> CMC
    SRV --> OC
    RCO -.config.-> OC
    OC -- "ROL_OCR" --> CM
    CM --> REG
    REG --> BO & BA & BL
    BL --> URL
    BO -. lazy import .-> LO[langchain_openai.ChatOpenAI]
    BL -. lazy import .-> LO
    BA -. lazy import .-> LA[langchain_anthropic.ChatAnthropic]
```

Import dependencies:

- `llm_factory` imports only `__future__`, `dataclasses`, `collections.abc` and `typing` at module level. It imports `langchain_openai` and `langchain_anthropic` inside the builders (Req 1.6). It never imports `ocr_mcp` or `finanzas_mcp` (Req 1.7).
- `baseline/llm.py` imports `llm_factory` (allowed by Req 3.8).
- `ocr_mcp/ocr_client.py` imports `llm_factory`.

Creation sequence for the OCR role with Ollama:

```mermaid
sequenceDiagram
    participant S as ocr_mcp.server
    participant O as OcrClient.__init__
    participant R as resolver_config_ocr
    participant F as llm_factory.crear_modelo
    participant B as _construir_ollama
    participant U as resolver_url_base
    S->>O: OcrClient()
    O->>R: resolver_config_ocr(os.environ, provider, model, api_key)
    R-->>O: ConfigOcr("ollama", "glm-ocr:latest", None)
    O->>F: crear_modelo("ollama", ParametrosModelo(rol="ocr", max_tokens=512, timeout=900.0, max_retries=0, ...))
    F->>B: constructor(params)
    B->>U: resolver_url_base("ocr", env)
    U-->>B: OCR_LLM_BASE_URL or OLLAMA_BASE_URL or default
    B-->>F: ChatOpenAI(...)
    F-->>O: Chat_Model
```

## Components and Interfaces

### `llm_factory/__init__.py`

Re-exports the public API of `llm_factory/fabrica.py`:

```python
from llm_factory.fabrica import (
    ROL_GENERAL,
    ROL_OCR,
    ROLES,
    URL_OLLAMA_POR_DEFECTO,
    ConstructorProveedor,
    ParametrosModelo,
    crear_modelo,
    proveedores_registrados,
    registrar_proveedor,
    resolver_url_base,
)
```

### `llm_factory/fabrica.py`

```python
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
```

Notes:

- The registry insertion order is `openai`, `anthropic`, `ollama`, so `proveedores_registrados()` returns exactly those three by default (Req 1.1) and the `ValueError` lists them in that order (Req 1.3).
- `crear_modelo` writes nothing. Diagnostics stay in the existing `print(..., file=sys.stderr)` calls of `ClienteLangChain` and `OcrClient` (Req 1.9).
- `from langchain_openai import ChatOpenAI` runs inside the builder at call time, so tests that patch `langchain_openai.ChatOpenAI` or `langchain_anthropic.ChatAnthropic` intercept the construction without network access.

### `baseline/llm.py` (modified)

Only `resolver_url_ollama`, `crear_modelo_chat` and the constant change. `ConfigLlm`, `ConfigLlmError`, `resolver_config_llm`, `PROVEEDORES_LLM`, `ClienteLangChain` and its `_media`/`invocar` stay as they are.

```python
from llm_factory import ROL_GENERAL, URL_OLLAMA_POR_DEFECTO, ParametrosModelo, crear_modelo, resolver_url_base

_OLLAMA_URL_POR_DEFECTO = URL_OLLAMA_POR_DEFECTO  # alias conservado


def resolver_url_ollama(env: Mapping[str, str]) -> str:
    """URL del endpoint de Ollama para el rol general (delegado a llm_factory)."""
    return resolver_url_base(ROL_GENERAL, env)


def crear_modelo_chat(
    config: ConfigLlm,
    api_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int = 1024,
) -> Any:
    """Modelo de chat de LangChain para ``config`` a través del registro de llm_factory.

    ``temperature=None``: 0 en OpenAI/Ollama y omitida en Anthropic.
    """
    import os

    clave = api_key or (os.environ.get(config.api_key_var) if config.api_key_var else None)
    return crear_modelo(
        config.proveedor,
        ParametrosModelo(
            rol=ROL_GENERAL,
            modelo=config.modelo,
            env=os.environ,
            api_key=clave,
            temperature=temperature,
            max_tokens=max_tokens,
        ),
    )
```

Behavior comparison with the current code:

| Provider | Before | After |
|---|---|---|
| openai | `api_key or os.environ.get(OPENAI_API_KEY)`, temp 0 when None, `max_tokens` | Same values; builder `_construir_openai`. |
| anthropic | `api_key or os.environ.get(ANTHROPIC_API_KEY)`, temperature omitted when None, `max_tokens` | Same values; builder `_construir_anthropic`. |
| ollama | `api_key or OLLAMA_API_KEY or "ollama"`, temp 0, `base_url=OLLAMA_BASE_URL or default`, `max_tokens` | `api_key` (since `api_key_var == ""`) then `OLLAMA_API_KEY` then `"ollama"`; `base_url = LLM_BASE_URL → OLLAMA_BASE_URL → default`. The key values are now stripped, so a whitespace-only `OLLAMA_API_KEY` falls back to `"ollama"` (Req 3.5, 4.5); Ollama ignores the key, so this has no runtime effect. |

`agent/agente_llm.py::ModeloChatLangChain` already calls `baseline.llm.crear_modelo_chat(config, max_tokens=max_tokens)` when `chat is None`, so it needs no change (Req 3.9).

### `ocr_mcp/ocr_client.py` (modified)

`resolver_url_ollama` delegates to the OCR role, and the provider branching in `OcrClient.__init__` becomes one `crear_modelo` call. `PROVEEDORES_SOPORTADOS`, `OLLAMA_OCR_MODELS`, `_CLAVES`, `ConfigOcr`, `ConfigOcrError`, `resolver_config_ocr`, `_SYSTEM_PROMPT`, `_PROMPT_GLM_OCR`, `_OLLAMA_STOP`, `extract`, `_encode_image_reducida`, `_call_llm`, the normalization helpers and `_parse_response` stay as they are.

```python
from llm_factory import ROL_OCR, URL_OLLAMA_POR_DEFECTO, ParametrosModelo, crear_modelo, resolver_url_base

_OLLAMA_URL_POR_DEFECTO = URL_OLLAMA_POR_DEFECTO  # alias conservado


def resolver_url_ollama(env: Mapping[str, str]) -> str:
    """URL base de Ollama para el rol ocr (delegado a llm_factory)."""
    return resolver_url_base(ROL_OCR, env)


class OcrClient:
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
            resolved_key = None  # ollama: el constructor usa OLLAMA_API_KEY o "ollama"
        else:
            resolved_key = (api_key or "").strip() or os.environ[config.api_key_var].strip()
        es_ollama = self._provider == "ollama"
        self._llm = crear_modelo(
            self._provider,
            ParametrosModelo(
                rol=ROL_OCR,
                modelo=model,
                env=os.environ,
                api_key=resolved_key,
                temperature=temperature,
                max_tokens=512 if es_ollama else 1024,
                # En CPU una factura puede tardar minutos; el default de openai
                # (600 s con reintentos) ocultaría el error real.
                timeout=float(os.environ.get("OLLAMA_TIMEOUT", "900")) if es_ollama else None,
                max_retries=0 if es_ollama else None,
            ),
        )
        self._model = model
        self._ultimo_uso: dict[str, int] = {"entrada": 0, "salida": 0}
        print(
            f"[ocr_client] Initialized with provider={self._provider} model={model}",
            file=sys.stderr,
        )
```

Behavior comparison with the current code:

| Provider | Parameters before and after |
|---|---|
| anthropic | `max_tokens=1024`, temperature omitted when None, key from `api_key` or `ANTHROPIC_API_KEY`. |
| openai | `max_tokens=1024`, temp 0 when None, key from `api_key` or `OPENAI_API_KEY`. No `base_url`, `timeout` or `max_retries`. |
| ollama | `max_tokens=512`, temp 0 when None, `timeout=float(OLLAMA_TIMEOUT or "900")`, `max_retries=0`. The explicit `api_key` argument is ignored as before (`resolved_key=None`), so the key is `OLLAMA_API_KEY` or `"ollama"`. Only the base URL lookup changes: `OCR_LLM_BASE_URL → OLLAMA_BASE_URL → default`. |

The constructor signature `(model, api_key, temperature, provider)` is unchanged, so `api_pruebas/servicios.py` and `eval/runner.py` keep working (Req 4.9). `self._provider` and `self._model` keep their values, so the provider-specific branches in `extract` and `_call_llm` (downscaling, glm-ocr prompt, `_OLLAMA_STOP`, normalization, Anthropic `document`/`image` blocks) behave as before (Req 4.8).

### `env_ejemplo.txt` (modified)

All current lines stay. The comments for `LLM_PROVIDER` and `OCR_LLM_PROVIDER` list `openai | anthropic | ollama`, and a block documents the Ollama endpoints:

```text
LLM_PROVIDER="anthropic"            # openai | anthropic | ollama (LLM general: baselines y agente --modo llm)
LLM_MODEL="claude-sonnet-5-5"       # modelo del LLM general (con ollama, cualquier modelo descargado)

OCR_LLM_PROVIDER="ollama"           # openai | anthropic | ollama (OCR)
OCR_LLM_MODEL="glm-ocr:latest"      # modelo de OCR (ollama: glm-ocr:latest | deepseek-ocr:latest)

# Endpoint de Ollama por rol (opcional). Orden de búsqueda para cada rol:
#   1) LLM_BASE_URL (general) u OCR_LLM_BASE_URL (ocr)
#   2) OLLAMA_BASE_URL (compartida)
#   3) http://localhost:11434/v1
# Dentro de Docker, "localhost" es el contenedor: use http://host.docker.internal:11434/v1.
# LLM_BASE_URL="http://localhost:11434/v1"
# OCR_LLM_BASE_URL="http://localhost:11434/v1"
# OLLAMA_BASE_URL="http://localhost:11434/v1"
```

The exact wording of the existing comments can be adjusted, but every variable name present today stays (Req 5.5).

### Docker packaging

The `Dockerfile` runs `COPY . .` into `/app`, and `.dockerignore` excludes only `.venv`, caches, `.git`, `.hypothesis`, `.env`, `data/` and `traces/`. `llm_factory/` therefore lands at `/app/llm_factory`, next to `ocr_mcp/` and `baseline/`, and `python -m ocr_mcp.server` / `python -m api_pruebas` import it from the working directory (Req 6.1, 6.2). No change to `Dockerfile` or `docker-compose.yml`.

`docker-compose.yml` sets `OLLAMA_BASE_URL` for `ocr-mcp` and `api-pruebas` and leaves the role variables unset, so both roles resolve to that value (Req 6.3). If a user adds `OCR_LLM_BASE_URL` or `LLM_BASE_URL` to `.env`, the `env_file` passes it into the containers and it takes precedence over the compose `OLLAMA_BASE_URL`. The `env_ejemplo.txt` note about `host.docker.internal` covers this case.

## Data Models

| Name | Kind | Fields / values | Owner |
|---|---|---|---|
| `ParametrosModelo` | frozen dataclass | `rol`, `modelo`, `env`, `api_key`, `temperature`, `max_tokens=1024`, `timeout=None`, `max_retries=None` | `llm_factory.fabrica` |
| `ConstructorProveedor` | type alias | `Callable[[ParametrosModelo], Any]` | `llm_factory.fabrica` |
| `_REGISTRO` | module dict | `{"openai": _construir_openai, "anthropic": _construir_anthropic, "ollama": _construir_ollama}` | `llm_factory.fabrica` |
| `ROLES` | tuple | `("general", "ocr")` | `llm_factory.fabrica` |
| Role URL variable | dict | `general → LLM_BASE_URL`, `ocr → OCR_LLM_BASE_URL` | `llm_factory.fabrica` |
| `ConfigLlm`, `ConfigOcr` | frozen dataclasses | unchanged | `baseline.llm`, `ocr_mcp.ocr_client` |

Environment variables:

| Variable | Role | New | Read by |
|---|---|---|---|
| `LLM_PROVIDER`, `LLM_MODEL` | general | no | `resolver_config_llm` |
| `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` | ocr | no | `resolver_config_ocr` |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | both | no | config resolvers and creators |
| `LLM_BASE_URL` | general | yes | `resolver_url_base("general", env)` |
| `OCR_LLM_BASE_URL` | ocr | yes | `resolver_url_base("ocr", env)` |
| `OLLAMA_BASE_URL` | both (fallback) | no | `resolver_url_base` |
| `OLLAMA_API_KEY` | both | no | `_construir_ollama` |
| `OLLAMA_TIMEOUT` | ocr | no | `OcrClient.__init__` |
| `OLLAMA_OCR_MAX_LADO` | ocr | no | `OcrClient._encode_image_reducida` |

## Error Handling

| Situation | Where | Result |
|---|---|---|
| Missing or invalid `LLM_PROVIDER`/`LLM_MODEL`/key | `resolver_config_llm` | `ConfigLlmError` with the current messages (unchanged code). |
| Missing or invalid `OCR_LLM_PROVIDER`/`OCR_LLM_MODEL`/key, Ollama model outside `OLLAMA_OCR_MODELS` | `resolver_config_ocr` | `ConfigOcrError` with the current messages (unchanged code). |
| Provider not in the registry | `crear_modelo` | `ValueError("Proveedor LLM no registrado: '<nombre>'. Registrados: openai, anthropic, ollama.")`. The config resolvers reject unknown providers first, so this path is reached only by direct callers of the factory. |
| Unknown role | `resolver_url_base`, `crear_modelo` | `ValueError("Rol LLM desconocido: '<rol>'. Use uno de: general, ocr.")`. |
| Empty provider name on registration | `registrar_proveedor` | `ValueError`. |
| `OLLAMA_TIMEOUT` not numeric | `OcrClient.__init__` | `ValueError` from `float(...)`, as today. |
| `langchain_openai` / `langchain_anthropic` not installed | builder | `ImportError` at creation time, as today (imports were already deferred). |

Servers: `ocr_mcp/server.py` already turns client creation errors into `isError: true` results without stopping the process. This feature raises the same exception types (`ConfigOcrError` is a `ValueError`), so that handling is unchanged. Nothing in `llm_factory` writes to stdout, which keeps the stdio MCP transport clean.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Reflection on redundancy: criteria 2.1 to 2.4, 2.6 and 6.3 all describe one pure lookup and are merged into Property 1. Criteria 1.2, 1.4 and 1.5 describe the same dispatch (registered name, any casing, through the public registration function) and are merged into Property 3. Criteria 2.5, 3.2 to 3.6 and 4.2 to 4.5 are one parameter contract per (role, provider) and are merged into Property 5. Structural criteria (1.1, 1.6 to 1.9, 3.1, 3.7 to 3.9, 4.1, 4.7 to 4.9) are covered by example and smoke tests in the testing strategy.

### Property 1: Per-role base URL lookup order

*For any* role in `("general", "ocr")` and *for any* environment mapping where the role variable (`LLM_BASE_URL` or `OCR_LLM_BASE_URL`) and `OLLAMA_BASE_URL` are each absent, empty, whitespace-only or a padded non-blank string, `resolver_url_base(rol, env)` SHALL return the stripped value of the first non-blank variable in the order [role variable, `OLLAMA_BASE_URL`], or `http://localhost:11434/v1` when both are blank. The variable of the other role SHALL have no effect on the result.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.6, 6.3**

### Property 2: Legacy resolvers delegate to the factory

*For any* environment mapping, `baseline.llm.resolver_url_ollama(env)` SHALL equal `resolver_url_base("general", env)` and `ocr_mcp.ocr_client.resolver_url_ollama(env)` SHALL equal `resolver_url_base("ocr", env)`.

**Validates: Requirements 2.7**

### Property 3: Registered providers dispatch case-insensitively

*For any* non-blank provider name registered through `registrar_proveedor` with a builder double, *for any* variant of that name with different letter case and surrounding whitespace, and *for any* `ParametrosModelo` with a valid role, `crear_modelo(variant, params)` SHALL return the object returned by that builder, and the builder SHALL receive `params` unchanged.

**Validates: Requirements 1.2, 1.4, 1.5**

### Property 4: Unregistered providers are rejected with the registered list

*For any* string whose stripped lowercase form is not a key of the registry, `crear_modelo(nombre, params)` SHALL raise `ValueError` whose message contains the stripped requested name and every name returned by `proveedores_registrados()`, and SHALL call no builder.

**Validates: Requirements 1.3**

### Property 5: Per-role, per-provider model parameters are preserved

*For any* role, *for any* provider in `("openai", "anthropic", "ollama")`, *for any* non-empty model name accepted by that role's config resolver, *for any* `temperature` in `None` or a float, and *for any* environment with optional `OLLAMA_API_KEY`, `OLLAMA_TIMEOUT`, `LLM_BASE_URL`, `OCR_LLM_BASE_URL` and `OLLAMA_BASE_URL`, creating the chat model through `crear_modelo_chat` (general) or `OcrClient` (ocr) with the LangChain classes patched SHALL construct `ChatOpenAI` or `ChatAnthropic` with exactly these keyword arguments:

| Role | Provider | Class | Keyword arguments |
|---|---|---|---|
| general | openai | `ChatOpenAI` | `model`, `temperature = 0 if None else t`, `api_key`, `max_tokens = 1024` (or the explicit value) |
| general | anthropic | `ChatAnthropic` | `model`, `api_key`, `max_tokens = 1024` (or the explicit value), `temperature` only when not None |
| general | ollama | `ChatOpenAI` | `model`, `temperature = 0 if None else t`, `base_url = resolver_url_base("general", env)`, `api_key = OLLAMA_API_KEY or "ollama"`, `max_tokens = 1024` (or the explicit value) |
| ocr | openai | `ChatOpenAI` | `model`, `temperature = 0 if None else t`, `api_key`, `max_tokens = 1024` |
| ocr | anthropic | `ChatAnthropic` | `model`, `api_key`, `max_tokens = 1024`, `temperature` only when not None |
| ocr | ollama | `ChatOpenAI` | `model`, `temperature = 0 if None else t`, `base_url = resolver_url_base("ocr", env)`, `api_key = OLLAMA_API_KEY or "ollama"`, `max_tokens = 512`, `timeout = float(OLLAMA_TIMEOUT or 900)`, `max_retries = 0` |

The `model` keyword SHALL equal the configured model name for every provider of the general role.

**Validates: Requirements 2.5, 3.2, 3.3, 3.4, 3.5, 3.6, 4.2, 4.3, 4.4, 4.5**

### Property 6: OCR Ollama model list stays closed

*For any* model string not in `OLLAMA_OCR_MODELS`, `resolver_config_ocr` with provider `ollama` SHALL raise `ConfigOcrError` with the message `"Modelo Ollama no soportado: '<modelo stripped>'. Use uno de: deepseek-ocr:latest, glm-ocr:latest."`.

**Validates: Requirements 4.6**

## Testing Strategy

All tests use `unittest` in `tests/`, run with `python -m unittest discover -s tests -v`, and subclass `tests._sin_red.SinRedTestCase` so any socket connection fails the test (Req 7.4). Property tests use `hypothesis` inside `unittest.TestCase` methods, as `tests/test_ocr_confianza.py` already does, with `@settings(max_examples=100)`. Each property test carries a docstring tag `Feature: llm-model-factory, Property <n>: <title>`.

### New file `tests/test_llm_factory.py`

Property tests:

- For Property 1, generate `rol` and an env dict with `st.one_of(st.none(), st.just(""), whitespace, padded text)` for `LLM_BASE_URL`, `OCR_LLM_BASE_URL`, `OLLAMA_BASE_URL`; compare with a reference implementation written in the test.
- For Property 2, use the same env generator and compare both legacy functions with `resolver_url_base`.
- For Property 3, work inside `mock.patch.dict(fabrica._REGISTRO, clear=False)` (restores the registry after each example), register a double returning a sentinel under a generated name; call `crear_modelo` with case/whitespace variants; assert identity and received params.
- For Property 4, generate text filtered to exclude registered names after normalization; assert `ValueError`, message content, and that patched builder doubles were not called.
- For Property 5, patch `langchain_openai.ChatOpenAI` and `langchain_anthropic.ChatAnthropic` with `mock.MagicMock`, patch `os.environ` with `mock.patch.dict(..., clear=True)` and the generated variables plus the needed API key, then call `crear_modelo_chat(ConfigLlm(...))` or `OcrClient(provider=..., model=...)`. For the OCR Ollama case, draw the model from `OLLAMA_OCR_MODELS` and `OLLAMA_TIMEOUT` from numeric strings. Compare captured `call_args.kwargs` with the table.
- For Property 6, generate text not in `OLLAMA_OCR_MODELS` (non-blank after strip); assert the exact message.

Example and smoke tests:

- Default registry equals `("openai", "anthropic", "ollama")` (Req 1.1).
- Registering a test provider through `registrar_proveedor` and obtaining its model without editing the creators (Req 7.3). One readable example complements Property 3.
- Unknown role raises `ValueError` in `resolver_url_base` and `crear_modelo`.
- Import isolation (Req 1.6): run `python -c "import llm_factory, sys; print(any(m.startswith(('langchain_openai','langchain_anthropic')) for m in sys.modules))"` with `subprocess.run([sys.executable, ...])` and assert the output is `False`. This test prints in a child process, not in an MCP server.
- Forbidden imports (Req 1.7, 3.8): parse `llm_factory/*.py` and `baseline/llm.py` with `ast` and assert no `import`/`from` of `ocr_mcp` or `finanzas_mcp`.
- Type hints (Req 1.8): for each public function in `llm_factory.fabrica`, assert `inspect.get_annotations` covers every parameter and `return`.
- Stdout silence (Req 1.9): `contextlib.redirect_stdout` around `crear_modelo` with a double; stdout stays empty.
- Wiring (Req 3.1, 4.1): patch `llm_factory.crear_modelo` where it is imported (`baseline.llm.crear_modelo`, `ocr_mcp.ocr_client.crear_modelo`) and assert `params.rol` is `general` / `ocr`.
- `ModeloChatLangChain` without `chat` calls `baseline.llm.crear_modelo_chat` (Req 3.9).
- OCR call path (Req 4.8): build `OcrClient` with patched `ChatOpenAI` for `ollama` + `glm-ocr:latest`, replace `_llm` with a double, call `_call_llm`, and assert the prompt text is `_PROMPT_GLM_OCR` and `stop=_OLLAMA_STOP`.
- Config messages (Req 3.7, 4.7): existing tests in `tests/test_baselines.py` and the OCR config tests keep pinning the messages; add one example per message only where no test exists yet.

### Regression and manual checks

- Run the full suite before and after; the failing count must stay at or below 29 (Req 7.5).
- Docker (Req 6.1, 6.2): `docker compose build` and `docker compose up ocr-mcp api-pruebas`, then confirm the logs show no `ImportError`. This is a manual check because it needs Docker.
- `env_ejemplo.txt` (Req 5.1 to 5.5): reviewed manually against the current variable list.
