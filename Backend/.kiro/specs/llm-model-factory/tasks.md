# Implementation Plan: llm-model-factory

## Overview

Implementation in Python 3.12. The work first builds the neutral `llm_factory/` package (registry, `ParametrosModelo`, per-role base URL resolver) together with its own tests. Then it moves the general role (`baseline/llm.py`) and the OCR role (`ocr_mcp/ocr_client.py`) onto `llm_factory.crear_modelo`, keeping every per-provider parameter and every existing error message. Last, it documents the new variables in `env_ejemplo.txt` and confirms the Docker image already ships the package. All tests live in `tests/test_llm_factory.py`, use `unittest` + `hypothesis` (`@settings(max_examples=100)`), subclass `tests._sin_red.SinRedTestCase` and make no network calls. Files are read and written with `encoding="utf-8"`, every function has type hints, and nothing in `llm_factory` writes to stdout.

## Tasks

- [x] 1. Create the `llm_factory` package and its registry tests
  - [x] 1.1 Implement `llm_factory/fabrica.py` and `llm_factory/__init__.py`
    - Create `llm_factory/fabrica.py` exactly as in the design: `ROL_GENERAL`, `ROL_OCR`, `ROLES`, `URL_OLLAMA_POR_DEFECTO`, `_VARIABLE_URL_POR_ROL`, `_validar_rol`, `resolver_url_base(rol, env)`, frozen dataclass `ParametrosModelo`, `ConstructorProveedor`, `_REGISTRO`, `_normalizar`, `registrar_proveedor`, `proveedores_registrados`, `crear_modelo`, `_temperatura`, `_clave_ollama`, `_construir_openai`, `_construir_anthropic`, `_construir_ollama`
    - Register builders in the order `openai`, `anthropic`, `ollama` at module end
    - Module-level imports limited to `collections.abc`, `dataclasses`, `typing` (and `__future__`); `langchain_openai` / `langchain_anthropic` imported only inside the builders; no import of `ocr_mcp` or `finanzas_mcp`; no `print` to stdout
    - Error messages: `"Proveedor LLM no registrado: '<nombre>'. Registrados: openai, anthropic, ollama."`, `"Rol LLM desconocido: '<rol>'. Use uno de: general, ocr."`, empty-name `ValueError` in `registrar_proveedor`
    - Create `llm_factory/__init__.py` re-exporting the public names listed in the design
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [x] 1.2 Write property test for the per-role base URL lookup order
    - Create `tests/test_llm_factory.py` with a `SinRedTestCase` subclass and shared hypothesis strategies: role in `ROLES`; each of `LLM_BASE_URL`, `OCR_LLM_BASE_URL`, `OLLAMA_BASE_URL` drawn from `st.one_of(st.none(), st.just(""), whitespace-only, padded non-blank text)` (`None` means the key is absent)
    - Compare `resolver_url_base(rol, env)` with a reference implementation written in the test; assert the other role's variable has no effect
    - Docstring tag: `Feature: llm-model-factory, Property 1: Per-role base URL lookup order`
    - **Property 1: Per-role base URL lookup order**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.6, 6.3, 7.1**

  - [x] 1.3 Write property test for case-insensitive dispatch of registered providers
    - Inside `mock.patch.dict(fabrica._REGISTRO)` per example, register a builder double returning a sentinel under a generated non-blank name through `registrar_proveedor`
    - Call `crear_modelo` with case and surrounding-whitespace variants of the name and a `ParametrosModelo` with a valid role; assert the sentinel is returned and the double received `params` unchanged
    - Docstring tag: `Feature: llm-model-factory, Property 3: Registered providers dispatch case-insensitively`
    - **Property 3: Registered providers dispatch case-insensitively**
    - **Validates: Requirements 1.2, 1.4, 1.5, 7.2**

  - [x] 1.4 Write property test for rejection of unregistered providers
    - Generate text whose `strip().lower()` is not a registry key; replace the registered builders with `mock.MagicMock` doubles via `mock.patch.dict(fabrica._REGISTRO)`
    - Assert `ValueError`, that the message contains the stripped name and every name from `proveedores_registrados()`, and that no double was called
    - Docstring tag: `Feature: llm-model-factory, Property 4: Unregistered providers are rejected with the registered list`
    - **Property 4: Unregistered providers are rejected with the registered list**
    - **Validates: Requirements 1.3, 7.2**

  - [x] 1.5 Write example and smoke tests for the factory module
    - Default `proveedores_registrados()` equals `("openai", "anthropic", "ollama")`
    - Readable example: register a test provider with `registrar_proveedor` and obtain its model through `crear_modelo` without touching `crear_modelo_chat` or `OcrClient` (restore the registry afterwards)
    - Unknown role raises `ValueError` in `resolver_url_base` and in `crear_modelo`; empty name raises `ValueError` in `registrar_proveedor`
    - Import isolation: `subprocess.run([sys.executable, "-c", ...])` with `cwd` at the workspace root and `encoding="utf-8"`; assert neither `langchain_openai` nor `langchain_anthropic` is in `sys.modules` after `import llm_factory`
    - Forbidden imports: parse `llm_factory/*.py` and `baseline/llm.py` with `ast` (read with `encoding="utf-8"`) and assert no `import`/`from` of `ocr_mcp` or `finanzas_mcp`
    - Type hints: for each public function in `llm_factory.fabrica`, `inspect.get_annotations(eval_str=True)` covers every parameter and `return`
    - Stdout silence: `contextlib.redirect_stdout` around `crear_modelo` with a builder double leaves the buffer empty
    - _Requirements: 1.1, 1.6, 1.7, 1.8, 1.9, 3.8, 7.3, 7.4_

- [x] 2. Checkpoint - Ensure all tests pass
  - Run `python -m unittest tests.test_llm_factory -v`; ensure all tests pass, ask the user if questions arise.

- [x] 3. Move both creators onto the registry
  - [x] 3.1 Refactor `baseline/llm.py` for the general role
    - Import `ROL_GENERAL`, `URL_OLLAMA_POR_DEFECTO`, `ParametrosModelo`, `crear_modelo`, `resolver_url_base` from `llm_factory`
    - Keep `_OLLAMA_URL_POR_DEFECTO` as an alias of `URL_OLLAMA_POR_DEFECTO`
    - `resolver_url_ollama(env)` returns `resolver_url_base(ROL_GENERAL, env)`
    - Replace the `if/elif` body of `crear_modelo_chat(config, api_key, temperature, max_tokens=1024)` with a single `crear_modelo(config.proveedor, ParametrosModelo(rol=ROL_GENERAL, ...))` call; key is `api_key or os.environ.get(config.api_key_var)` when `api_key_var` is set, else `api_key` (Ollama fallback handled by the builder)
    - Leave `ConfigLlm`, `ConfigLlmError`, `resolver_config_llm`, `PROVEEDORES_LLM`, `ClienteLangChain` and every error message untouched; add no import of `ocr_mcp` or `finanzas_mcp`
    - _Requirements: 2.5, 2.7, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9_

  - [x] 3.2 Refactor `ocr_mcp/ocr_client.py` for the OCR role
    - Import `ROL_OCR`, `URL_OLLAMA_POR_DEFECTO`, `ParametrosModelo`, `crear_modelo`, `resolver_url_base` from `llm_factory`
    - Keep `_OLLAMA_URL_POR_DEFECTO` as an alias; `resolver_url_ollama(env)` returns `resolver_url_base(ROL_OCR, env)`
    - In `OcrClient.__init__`, replace the provider branching with one `crear_modelo` call as in the design: `resolved_key=None` for Ollama, `max_tokens=512` for Ollama else 1024, `timeout=float(os.environ.get("OLLAMA_TIMEOUT", "900"))` and `max_retries=0` only for Ollama
    - Keep the constructor signature `(model, api_key, temperature, provider)`, `self._provider`, `self._model`, `self._ultimo_uso` and the existing `sys.stderr` init message
    - Leave `PROVEEDORES_SOPORTADOS`, `OLLAMA_OCR_MODELS`, `_CLAVES`, `ConfigOcr`, `ConfigOcrError`, `resolver_config_ocr`, `_SYSTEM_PROMPT`, `_PROMPT_GLM_OCR`, `_OLLAMA_STOP`, `extract`, `_encode_image_reducida`, `_call_llm`, normalization helpers and `_parse_response` unchanged
    - _Requirements: 2.5, 2.7, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9_

- [x] 4. Test the refactored creators
  - [x] 4.1 Write property test for the legacy resolvers delegating to the factory
    - Reuse the env strategy from 1.2; assert `baseline.llm.resolver_url_ollama(env) == resolver_url_base("general", env)` and `ocr_mcp.ocr_client.resolver_url_ollama(env) == resolver_url_base("ocr", env)`
    - Docstring tag: `Feature: llm-model-factory, Property 2: Legacy resolvers delegate to the factory`
    - **Property 2: Legacy resolvers delegate to the factory**
    - **Validates: Requirements 2.7**

  - [x] 4.2 Write property test for per-role, per-provider model parameters
    - Patch `langchain_openai.ChatOpenAI` and `langchain_anthropic.ChatAnthropic` with `mock.MagicMock`; patch `os.environ` with `mock.patch.dict(os.environ, {...}, clear=True)` holding the generated optional `OLLAMA_API_KEY`, `OLLAMA_TIMEOUT` (numeric strings), `LLM_BASE_URL`, `OCR_LLM_BASE_URL`, `OLLAMA_BASE_URL` plus the API key the provider needs
    - General role: call `crear_modelo_chat(ConfigLlm(...), temperature=t)` with optional explicit `max_tokens`; OCR role: call `OcrClient(provider=..., model=..., temperature=t)`, drawing the Ollama model from `OLLAMA_OCR_MODELS`
    - Compare the captured `call_args.kwargs` with the table of Property 5 (temperature 0 when `None` for openai/ollama, omitted for anthropic, Ollama `base_url`, Ollama key fallback `"ollama"`, OCR Ollama `max_tokens=512`, `timeout`, `max_retries=0`)
    - Docstring tag: `Feature: llm-model-factory, Property 5: Per-role, per-provider model parameters are preserved`
    - **Property 5: Per-role, per-provider model parameters are preserved**
    - **Validates: Requirements 2.5, 3.2, 3.3, 3.4, 3.5, 3.6, 4.2, 4.3, 4.4, 4.5**

  - [x] 4.3 Write property test for the closed OCR Ollama model list
    - Generate text not in `OLLAMA_OCR_MODELS` and non-blank after `strip()`; call `resolver_config_ocr` with provider `ollama`
    - Assert `ConfigOcrError` with the exact message `"Modelo Ollama no soportado: '<modelo stripped>'. Use uno de: deepseek-ocr:latest, glm-ocr:latest."`
    - Docstring tag: `Feature: llm-model-factory, Property 6: OCR Ollama model list stays closed`
    - **Property 6: OCR Ollama model list stays closed**
    - **Validates: Requirements 4.6**

  - [x] 4.4 Write wiring and regression example tests
    - Patch `baseline.llm.crear_modelo` and `ocr_mcp.ocr_client.crear_modelo`; assert `params.rol` is `"general"` for `crear_modelo_chat` and `"ocr"` for `OcrClient`
    - `agent.agente_llm.ModeloChatLangChain` built without `chat` calls `baseline.llm.crear_modelo_chat` (patched)
    - OCR call path: build `OcrClient(provider="ollama", model="glm-ocr:latest")` with patched `ChatOpenAI`, replace `_llm` with a double, call `_call_llm`, assert the prompt text is `_PROMPT_GLM_OCR` and `stop=_OLLAMA_STOP`
    - `OcrClient` accepts the explicit `provider`/`model` keyword arguments used by `api_pruebas/servicios.py` and `eval/runner.py`
    - Add one example per `ConfigLlmError` / `ConfigOcrError` message only where `tests/test_baselines.py` and the existing OCR config tests do not already pin it
    - _Requirements: 3.1, 3.7, 3.9, 4.1, 4.7, 4.8, 4.9, 7.4_

- [x] 5. Document configuration and confirm packaging
  - [x] 5.1 Update `env_ejemplo.txt`
    - Keep every existing line and variable name
    - Comments for `LLM_PROVIDER` and `OCR_LLM_PROVIDER` list `openai | anthropic | ollama`
    - Add the commented block for `LLM_BASE_URL`, `OCR_LLM_BASE_URL` and `OLLAMA_BASE_URL` with the lookup order (role variable, then `OLLAMA_BASE_URL`, then `http://localhost:11434/v1`) and the `host.docker.internal` note from the design
    - Read and write with `encoding="utf-8"`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 5.2 Confirm the Docker image ships `llm_factory/` (no edit)
    - Read `Dockerfile`, `.dockerignore` and `docker-compose.yml`; confirm `COPY . .` copies `llm_factory/` to `/app/llm_factory`, that `.dockerignore` does not exclude it, and that compose sets only `OLLAMA_BASE_URL` for `ocr-mcp` and `api-pruebas`
    - Change no file; report any exclusion found instead of editing
    - _Requirements: 6.1, 6.2, 6.3_

- [x] 6. Final checkpoint - Ensure all tests pass
  - Run `python -m unittest discover -s tests -v`; the number of failing tests must be at most the 29 failures present before this feature, and every test in `tests/test_llm_factory.py` must pass
  - Run `python -m unittest tests.test_baselines tests.test_benchmark_runner tests.test_agente_llm -v` to confirm the general-role callers still pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Test sub-tasks are not marked optional because Requirement 7 makes the tests part of the feature, and the request asks for coverage of Properties 1 to 6.
- All tests go in `tests/test_llm_factory.py`, so the test sub-tasks run in separate waves to avoid editing the same file in parallel.
- Property tests use `hypothesis` inside `unittest.TestCase` methods, following `tests/test_ocr_confianza.py`.
- Starting the containers (`docker compose up`) is a manual check outside this plan; task 5.2 only inspects the files.
- Each task references requirement clauses for traceability.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3"] },
    { "id": 3, "tasks": ["1.4"] },
    { "id": 4, "tasks": ["1.5"] },
    { "id": 5, "tasks": ["2"] },
    { "id": 6, "tasks": ["3.1", "3.2", "5.1", "5.2"] },
    { "id": 7, "tasks": ["4.1"] },
    { "id": 8, "tasks": ["4.2"] },
    { "id": 9, "tasks": ["4.3"] },
    { "id": 10, "tasks": ["4.4"] },
    { "id": 11, "tasks": ["6"] }
  ]
}
```
