# Requirements Document

## Introduction

The Budget Assistant backend creates LangChain chat models in two places with duplicated `if/elif` branching per provider: `baseline/llm.py::crear_modelo_chat` (general LLM, used by the baselines and by `agent/agente_llm.py`) and `ocr_mcp/ocr_client.py::OcrClient.__init__` (OCR LLM, used by `ocr_mcp`, `api_pruebas/servicios.py` and `eval/runner.py`). This feature introduces a neutral shared package, `llm_factory/`, with a single provider registry (factory pattern). Both roles (general LLM configured by `LLM_PROVIDER`/`LLM_MODEL`, OCR LLM configured by `OCR_LLM_PROVIDER`/`OCR_LLM_MODEL`) obtain their chat model from the registry. Each role can independently use a local model (Ollama) or a remote model (OpenAI, Anthropic), and each role can point to its own Ollama endpoint through `LLM_BASE_URL` and `OCR_LLM_BASE_URL`, with `OLLAMA_BASE_URL` as shared fallback.

The scope is minimal: environment variable names, configuration error messages, per-provider model parameters, OCR prompt handling, image downscaling and field normalization stay unchanged.

## Glossary

- **Llm_Factory**: The new shared Python package `llm_factory/` at the workspace root that owns the Provider_Registry and the Base_URL_Resolver.
- **Provider_Registry**: The single mapping inside the Llm_Factory from a provider name (`openai`, `anthropic`, `ollama`) to its Provider_Builder.
- **Provider_Builder**: A registered callable that receives a model name, a Role, an API key and generation parameters and returns a Chat_Model for one provider.
- **Chat_Model**: A LangChain chat model instance (`ChatOpenAI` or `ChatAnthropic`) returned by the Llm_Factory.
- **Role**: The purpose of a Chat_Model. Two values exist: `general` (configured by `LLM_PROVIDER` and `LLM_MODEL`) and `ocr` (configured by `OCR_LLM_PROVIDER` and `OCR_LLM_MODEL`).
- **Local_Provider**: The `ollama` provider, reached through its OpenAI-compatible endpoint.
- **Base_URL_Resolver**: The Llm_Factory function that returns the Ollama endpoint URL for a given Role.
- **General_Config_Resolver**: The existing function `baseline/llm.py::resolver_config_llm`, which returns a `ConfigLlm` or raises `ConfigLlmError`.
- **OCR_Config_Resolver**: The existing function `ocr_mcp/ocr_client.py::resolver_config_ocr`, which returns a `ConfigOcr` or raises `ConfigOcrError`.
- **General_Chat_Creator**: The existing function `baseline/llm.py::crear_modelo_chat`.
- **Ocr_Client**: The existing class `ocr_mcp/ocr_client.py::OcrClient`.
- **Ocr_Ollama_Models**: The closed list of Ollama models accepted for the `ocr` Role: `glm-ocr:latest` and `deepseek-ocr:latest`.
- **Default_Ollama_URL**: The value `http://localhost:11434/v1`.
- **Env_Example**: The file `env_ejemplo.txt` at the workspace root.
- **Docker_Image**: The image built by the workspace `Dockerfile` and used by the `ocr-mcp` and `api-pruebas` services in `docker-compose.yml`.
- **Unit_Test_Suite**: The tests run with `python -m unittest discover -s tests -v`.

## Requirements

### Requirement 1: Shared provider registry

**User Story:** As a developer of the Budget Assistant, I want a single registry that maps each provider to the code that builds its chat model, so that the provider branching lives in one place instead of being duplicated per role.

#### Acceptance Criteria

1. THE Llm_Factory SHALL expose a Provider_Registry containing exactly the providers `openai`, `anthropic` and `ollama`.
2. WHEN a caller requests a Chat_Model for a registered provider name, THE Llm_Factory SHALL return the Chat_Model built by the Provider_Builder registered for that provider name.
3. IF a caller requests a Chat_Model for a provider name absent from the Provider_Registry, THEN THE Llm_Factory SHALL raise a `ValueError` whose message names the requested provider and lists the registered provider names.
4. THE Llm_Factory SHALL expose a registration function that adds a Provider_Builder under a new provider name, so that a later provider is added without editing the General_Chat_Creator or the Ocr_Client.
5. THE Llm_Factory SHALL match provider names case-insensitively after removing leading and trailing whitespace.
6. THE Llm_Factory SHALL import only Python standard library modules at module import time and SHALL import `langchain_openai` and `langchain_anthropic` inside the Provider_Builder that uses each module.
7. THE Llm_Factory SHALL contain no import of the `ocr_mcp` package or the `finanzas_mcp` package.
8. THE Llm_Factory SHALL declare type hints on every function parameter and return value.
9. THE Llm_Factory SHALL write diagnostic messages to `sys.stderr` only.

### Requirement 2: Per-role Ollama base URL

**User Story:** As a user running the assistant, I want to choose a separate Ollama endpoint for the general LLM and for the OCR LLM, so that I can run each model locally on a different host or port.

#### Acceptance Criteria

1. WHEN the Base_URL_Resolver is called for the `general` Role and `LLM_BASE_URL` contains a non-blank value, THE Base_URL_Resolver SHALL return the value of `LLM_BASE_URL` with leading and trailing whitespace removed.
2. WHEN the Base_URL_Resolver is called for the `ocr` Role and `OCR_LLM_BASE_URL` contains a non-blank value, THE Base_URL_Resolver SHALL return the value of `OCR_LLM_BASE_URL` with leading and trailing whitespace removed.
3. WHEN the role-specific base URL variable is absent or blank and `OLLAMA_BASE_URL` contains a non-blank value, THE Base_URL_Resolver SHALL return the value of `OLLAMA_BASE_URL` with leading and trailing whitespace removed.
4. WHEN the role-specific base URL variable and `OLLAMA_BASE_URL` are both absent or blank, THE Base_URL_Resolver SHALL return the Default_Ollama_URL.
5. WHEN the Llm_Factory builds a Chat_Model for the Local_Provider, THE Llm_Factory SHALL pass the URL returned by the Base_URL_Resolver for the requested Role as the Chat_Model base URL.
6. THE Base_URL_Resolver SHALL read the environment from a mapping argument supplied by the caller.
7. THE existing functions `baseline/llm.py::resolver_url_ollama` and `ocr_mcp/ocr_client.py::resolver_url_ollama` SHALL remain importable and SHALL return the same value as the Base_URL_Resolver for the `general` Role and the `ocr` Role respectively.

### Requirement 3: General LLM uses the registry

**User Story:** As a developer running the baselines or the agent in `--modo llm`, I want the general LLM to be created through the shared registry, so that switching `LLM_PROVIDER` between a local and a remote model needs no code change.

#### Acceptance Criteria

1. WHEN the General_Chat_Creator is called, THE General_Chat_Creator SHALL obtain the Chat_Model from the Llm_Factory using the `general` Role.
2. WHEN the General_Chat_Creator builds a Chat_Model without an explicit `max_tokens` argument, THE General_Chat_Creator SHALL configure the Chat_Model with `max_tokens` equal to 1024.
3. WHEN the General_Chat_Creator builds a Chat_Model for `openai` or `ollama` with `temperature` equal to `None`, THE General_Chat_Creator SHALL configure the Chat_Model with temperature 0.
4. WHEN the General_Chat_Creator builds a Chat_Model for `anthropic` with `temperature` equal to `None`, THE General_Chat_Creator SHALL omit the temperature parameter from the Chat_Model construction.
5. WHEN the General_Chat_Creator builds a Chat_Model for `ollama` without an explicit API key, THE General_Chat_Creator SHALL use the value of `OLLAMA_API_KEY` as API key, or the literal `ollama` when `OLLAMA_API_KEY` is absent or blank.
6. THE General_Chat_Creator SHALL accept any model name from `LLM_MODEL` for every registered provider.
7. THE General_Config_Resolver SHALL keep the variable names `LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` and SHALL raise `ConfigLlmError` with the same message texts produced before this feature for each missing or invalid configuration.
8. THE module `baseline/llm.py` SHALL contain no import of the `ocr_mcp` package or the `finanzas_mcp` package.
9. WHEN `agent/agente_llm.py::ModeloChatLangChain` is constructed without an injected chat object, THE `ModeloChatLangChain` class SHALL obtain the Chat_Model through the General_Chat_Creator.

### Requirement 4: OCR LLM uses the registry

**User Story:** As a user running the OCR server, I want the OCR model to be created through the same shared registry, so that I can switch `OCR_LLM_PROVIDER` between Ollama and a remote provider independently of the general LLM.

#### Acceptance Criteria

1. WHEN the Ocr_Client is constructed, THE Ocr_Client SHALL obtain the Chat_Model from the Llm_Factory using the `ocr` Role.
2. WHEN the Ocr_Client builds a Chat_Model for `anthropic` with `temperature` equal to `None`, THE Ocr_Client SHALL configure the Chat_Model with `max_tokens` equal to 1024 and SHALL omit the temperature parameter.
3. WHEN the Ocr_Client builds a Chat_Model for `openai` with `temperature` equal to `None`, THE Ocr_Client SHALL configure the Chat_Model with `max_tokens` equal to 1024 and temperature 0.
4. WHEN the Ocr_Client builds a Chat_Model for `ollama` with `temperature` equal to `None`, THE Ocr_Client SHALL configure the Chat_Model with `max_tokens` equal to 512, temperature 0, `max_retries` equal to 0 and a timeout in seconds equal to the numeric value of `OLLAMA_TIMEOUT`, or 900 when `OLLAMA_TIMEOUT` is absent.
5. WHEN the Ocr_Client builds a Chat_Model for `ollama`, THE Ocr_Client SHALL use the value of `OLLAMA_API_KEY` as API key, or the literal `ollama` when `OLLAMA_API_KEY` is absent or blank.
6. IF `OCR_LLM_PROVIDER` is `ollama` and `OCR_LLM_MODEL` is a model outside the Ocr_Ollama_Models, THEN THE OCR_Config_Resolver SHALL raise `ConfigOcrError` with the message text produced before this feature.
7. THE OCR_Config_Resolver SHALL keep the variable names `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL`, `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` and SHALL raise `ConfigOcrError` with the same message texts produced before this feature for each missing or invalid configuration.
8. THE Ocr_Client SHALL keep the glm-ocr prompt, the `_OLLAMA_STOP` stop sequences, the Ollama image downscaling in `extract`, the field normalization for `ollama` and the provider-specific image and PDF content building in `_call_llm` with the same behavior produced before this feature.
9. WHEN `api_pruebas/servicios.py` or `eval/runner.py` constructs the Ocr_Client with explicit `provider` and `model` arguments, THE Ocr_Client SHALL accept the same argument names and values accepted before this feature.

### Requirement 5: Configuration documentation

**User Story:** As a user configuring the `.env` file, I want the example file to show how to select a local or remote model per role, so that I can configure each LLM without reading the code.

#### Acceptance Criteria

1. THE Env_Example SHALL document `LLM_BASE_URL` as the optional Ollama endpoint for the `general` Role.
2. THE Env_Example SHALL document `OCR_LLM_BASE_URL` as the optional Ollama endpoint for the `ocr` Role.
3. THE Env_Example SHALL document the lookup order: role-specific variable, then `OLLAMA_BASE_URL`, then the Default_Ollama_URL.
4. THE Env_Example SHALL list `openai`, `anthropic` and `ollama` as the accepted values of `LLM_PROVIDER` and of `OCR_LLM_PROVIDER`.
5. THE Env_Example SHALL keep every variable name present before this feature.

### Requirement 6: Container packaging

**User Story:** As a user running the stack with Docker Compose, I want the shared package to be available inside the containers, so that the `ocr-mcp` and `api-pruebas` services start without import errors.

#### Acceptance Criteria

1. THE Docker_Image SHALL contain the `llm_factory/` package at the same relative path used by the workspace.
2. WHEN the `ocr-mcp` service or the `api-pruebas` service starts from the Docker_Image, THE service SHALL import the Llm_Factory without an `ImportError`.
3. WHILE `docker-compose.yml` sets `OLLAMA_BASE_URL` and leaves `LLM_BASE_URL` and `OCR_LLM_BASE_URL` unset, THE Base_URL_Resolver SHALL return the `OLLAMA_BASE_URL` value for both Roles.

### Requirement 7: Tests

**User Story:** As a developer, I want unit tests for the registry and the base URL resolution, so that a provider or role change is verified without paid LLM calls.

#### Acceptance Criteria

1. THE Unit_Test_Suite SHALL include `unittest` tests in `tests/` that verify the Base_URL_Resolver lookup order for the `general` Role and for the `ocr` Role.
2. THE Unit_Test_Suite SHALL include `unittest` tests in `tests/` that verify the Llm_Factory returns the Provider_Builder result for a registered provider and raises `ValueError` for an unregistered provider.
3. THE Unit_Test_Suite SHALL include a `unittest` test in `tests/` that registers a test provider through the registration function and obtains the test provider Chat_Model without editing the General_Chat_Creator or the Ocr_Client.
4. THE Unit_Test_Suite SHALL execute the tests of this feature without network calls to OpenAI, Anthropic or Ollama.
5. WHEN the Unit_Test_Suite runs after this feature, THE Unit_Test_Suite SHALL report a number of failing tests less than or equal to the 29 failing tests reported before this feature.
