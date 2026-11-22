# Requirements Document

## Introduction

Hoy el Backend usa una única configuración de proveedor y modelo (`LLM_PROVIDER` y `OCR_MODEL`) para dos usos distintos: la extracción OCR de `ocr_mcp` y el LLM general de `baseline` y `eval`. Esta funcionalidad separa ambas configuraciones para que cada una se defina por su cuenta y puedan usar proveedores distintos a la vez.

Variables resultantes:

- LLM general (`baseline/llm.py`, `eval/runner.py`): `LLM_PROVIDER` y `LLM_MODEL`.
- OCR (`ocr_mcp/server.py`, `ocr_mcp/ocr_client.py`, `api_pruebas`): `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`.

La variable anterior `OCR_MODEL` se renombra a `OCR_LLM_MODEL` en `ocr_mcp/server.py`, `api_pruebas/config.py`, `api_pruebas/servicios.py`, `baseline/llm.py`, `eval/runner.py`, `tests/test_baselines.py`, el README y `Backend/.env`. Ambas configuraciones aceptan los proveedores `openai`, `anthropic` y `ollama`. No existe valor por defecto ni respaldo entre las dos configuraciones: si falta una variable OCR, `ocr_mcp` falla con un error que nombra la variable. `OLLAMA_BASE_URL` es compartida por ambas configuraciones.

Los valores secretos de `Backend/.env` (claves de API) no se copian a ningún documento de esta spec.

## Glossary

- **Config_LLM**: Configuración del LLM general, formada por `LLM_PROVIDER` y `LLM_MODEL`.
- **Config_OCR**: Configuración del LLM de extracción OCR, formada por `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`.
- **Proveedor_Soportado**: Uno de los valores `openai`, `anthropic` u `ollama`, sin distinguir mayúsculas ni espacios laterales.
- **Modelo_Ollama_OCR**: Uno de los modelos `glm-ocr:latest` o `deepseek-ocr:latest`.
- **Ocr_Client**: Clase `OcrClient` de `ocr_mcp/ocr_client.py`, que construye el modelo de visión y extrae datos de facturas.
- **Ocr_Server**: Servidor MCP de `ocr_mcp/server.py` que crea el `Ocr_Client` de forma diferida.
- **Resolver_LLM**: Función `resolver_config_llm` de `baseline/llm.py`, que valida la `Config_LLM`.
- **Cliente_LLM_Baseline**: Cliente `ClienteLangChain` de `baseline/llm.py`, que invoca el LLM general.
- **Api_Pruebas**: Paquete `api_pruebas`, cuya configuración está en `api_pruebas/config.py` y cuyo extractor está en `api_pruebas/servicios.py`.
- **Eval_Runner**: Módulo `eval/runner.py`, que ejecuta la evaluación experimental.
- **Variable_Clave_API**: Variable de entorno con la clave del proveedor: `OPENAI_API_KEY` para `openai` y `ANTHROPIC_API_KEY` para `anthropic`.
- **OLLAMA_BASE_URL**: Variable de entorno con la URL base de Ollama, compartida por `Config_LLM` y `Config_OCR`.
- **Documentacion**: Archivo `README` del Backend y el archivo `Backend/.env` de configuración local.

## Requirements

### Requirement 1: Variables OCR separadas

**User Story:** Como desarrollador, quiero configurar el proveedor y el modelo del OCR en variables propias, para que el OCR use un proveedor distinto al del LLM general.

#### Acceptance Criteria

1. THE Ocr_Server SHALL leer el proveedor OCR desde la variable `OCR_LLM_PROVIDER` y el modelo OCR desde la variable `OCR_LLM_MODEL`.
2. THE Ocr_Client SHALL ignorar los valores de `LLM_PROVIDER` y `LLM_MODEL` al resolver la `Config_OCR`.
3. WHEN `OCR_LLM_PROVIDER` y `LLM_PROVIDER` tienen valores distintos, THE Ocr_Client SHALL usar el valor de `OCR_LLM_PROVIDER`.
4. THE Ocr_Server SHALL ignorar la variable `OCR_MODEL`.

### Requirement 2: Error claro ante configuración OCR faltante

**User Story:** Como desarrollador, quiero que el OCR falle con un mensaje claro cuando falte su configuración, para detectar de inmediato una variable sin definir.

#### Acceptance Criteria

1. IF `OCR_LLM_PROVIDER` está ausente o vacía al crear el `Ocr_Client` desde el `Ocr_Server`, THEN THE Ocr_Server SHALL terminar la creación con un error que nombra `OCR_LLM_PROVIDER`.
2. IF `OCR_LLM_MODEL` está ausente o vacía al crear el `Ocr_Client` desde el `Ocr_Server`, THEN THE Ocr_Server SHALL terminar la creación con un error que nombra `OCR_LLM_MODEL`.
3. IF `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL` están ausentes o vacías, THEN THE Ocr_Server SHALL terminar la creación con un error que nombra ambas variables.
4. IF `OCR_LLM_PROVIDER` no es un Proveedor_Soportado, THEN THE Ocr_Client SHALL lanzar un `ValueError` que nombra `OCR_LLM_PROVIDER`, el valor recibido y los tres proveedores soportados.
5. WHEN el `Ocr_Client` recibe un proveedor como argumento explícito, THE Ocr_Client SHALL usar ese proveedor sin consultar variables de entorno.
6. WHEN el `Ocr_Client` no recibe un proveedor como argumento, THE Ocr_Client SHALL resolver el proveedor únicamente desde `OCR_LLM_PROVIDER`.
7. WHEN `OCR_LLM_PROVIDER` no está definida y existe una Variable_Clave_API, THE Ocr_Client SHALL rechazar la creación con el error de variable faltante, sin elegir proveedor por la clave disponible.

### Requirement 3: Ollama como proveedor OCR

**User Story:** Como desarrollador, quiero usar Ollama como proveedor del OCR con modelos acotados, para ejecutar la extracción en local con un modelo diseñado para OCR.

#### Acceptance Criteria

1. WHERE `OCR_LLM_PROVIDER` es `ollama`, THE Ocr_Client SHALL aceptar únicamente los Modelo_Ollama_OCR como valor de `OCR_LLM_MODEL`.
2. IF `OCR_LLM_PROVIDER` es `ollama` y `OCR_LLM_MODEL` no es un Modelo_Ollama_OCR, THEN THE Ocr_Client SHALL lanzar un `ValueError` que nombra el modelo recibido y lista los Modelo_Ollama_OCR.
3. WHERE `OCR_LLM_PROVIDER` es `ollama`, THE Ocr_Client SHALL conectarse a la URL de `OLLAMA_BASE_URL`.
4. WHERE `OCR_LLM_PROVIDER` es `ollama` y `OLLAMA_BASE_URL` está ausente o vacía, THE Ocr_Client SHALL conectarse a `http://localhost:11434/v1`.
5. WHERE `OCR_LLM_PROVIDER` es `openai` o `anthropic`, THE Ocr_Client SHALL aceptar cualquier valor no vacío de `OCR_LLM_MODEL`.
6. WHERE `OCR_LLM_PROVIDER` es `openai` o `anthropic` y la Variable_Clave_API correspondiente está ausente, THE Ocr_Client SHALL lanzar un error que nombra esa variable.

### Requirement 4: Configuración del LLM general

**User Story:** Como investigador, quiero que el LLM general use `LLM_PROVIDER` y `LLM_MODEL`, para evaluar el baseline con un modelo independiente del OCR.

#### Acceptance Criteria

1. THE Resolver_LLM SHALL leer el proveedor desde `LLM_PROVIDER` y el modelo desde `LLM_MODEL`.
2. THE Resolver_LLM SHALL ignorar las variables `OCR_MODEL`, `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`.
3. IF `LLM_PROVIDER` o `LLM_MODEL` están ausentes o vacías, THEN THE Resolver_LLM SHALL lanzar `ConfigLlmError` que nombra cada variable faltante.
4. IF `LLM_PROVIDER` no es un Proveedor_Soportado, THEN THE Resolver_LLM SHALL lanzar `ConfigLlmError` que nombra `LLM_PROVIDER`, el valor recibido y los tres proveedores soportados.
5. WHERE `LLM_PROVIDER` es `openai` o `anthropic` y la Variable_Clave_API correspondiente está ausente o vacía, THE Resolver_LLM SHALL lanzar `ConfigLlmError` que nombra esa variable.
6. WHERE `LLM_PROVIDER` es `ollama`, THE Resolver_LLM SHALL aceptar cualquier valor no vacío de `LLM_MODEL` y no exigir Variable_Clave_API.
7. WHEN el Resolver_LLM falla, THE Resolver_LLM SHALL lanzar el error antes de que el Cliente_LLM_Baseline procese una factura.

### Requirement 5: Soporte de Ollama en el baseline

**User Story:** Como investigador, quiero que el baseline pueda invocar modelos de Ollama, para comparar modelos locales con los de proveedores en la nube.

#### Acceptance Criteria

1. WHERE `LLM_PROVIDER` es `ollama`, THE Cliente_LLM_Baseline SHALL invocar el modelo indicado en `LLM_MODEL` mediante el endpoint compatible con OpenAI de Ollama.
2. WHERE `LLM_PROVIDER` es `ollama`, THE Cliente_LLM_Baseline SHALL conectarse a la URL de `OLLAMA_BASE_URL`.
3. WHERE `LLM_PROVIDER` es `ollama` y `OLLAMA_BASE_URL` está ausente o vacía, THE Cliente_LLM_Baseline SHALL conectarse a `http://localhost:11434/v1`.
4. WHERE `LLM_PROVIDER` es `ollama`, THE Cliente_LLM_Baseline SHALL conservar la misma interfaz de invocación y los mismos parámetros que usa con `openai` y `anthropic`.
5. WHERE `LLM_PROVIDER` es `openai` o `anthropic`, THE Cliente_LLM_Baseline SHALL conservar su comportamiento actual.

### Requirement 6: Api_Pruebas y evaluador con configuración separada

**User Story:** Como desarrollador, quiero que `api_pruebas` y el evaluador usen la configuración OCR separada, para que los endpoints de prueba y los experimentos respeten las nuevas variables.

#### Acceptance Criteria

1. THE Api_Pruebas SHALL leer el proveedor OCR desde `OCR_LLM_PROVIDER` y el modelo OCR desde `OCR_LLM_MODEL` al cargar su configuración.
2. THE Api_Pruebas SHALL pasar el proveedor y el modelo OCR al `Ocr_Client` al crear el extractor.
3. WHEN Api_Pruebas recibe dos configuraciones OCR con proveedor o modelo distintos, THE Api_Pruebas SHALL crear un extractor distinto para cada combinación de proveedor y modelo.
4. IF `OCR_LLM_PROVIDER` o `OCR_LLM_MODEL` están ausentes o vacías al crear el extractor, THEN THE Api_Pruebas SHALL terminar la creación con un error que nombra cada variable faltante.
5. THE Eval_Runner SHALL construir la configuración de `Api_Pruebas` con los campos de proveedor OCR y modelo OCR en lugar del campo `ocr_model`.
6. THE Eval_Runner SHALL usar la `Config_LLM` para el baseline y la `Config_OCR` para la arquitectura MCP.
7. THE Eval_Runner SHALL terminar la evaluación antes de procesar facturas cuando falte alguna variable requerida por la configuración seleccionada, con un error que nombra cada variable faltante.

### Requirement 7: Pruebas y documentación

**User Story:** Como desarrollador, quiero que las pruebas y la documentación reflejen las nuevas variables, para mantener el repositorio coherente.

#### Acceptance Criteria

1. THE tests/test_baselines.py SHALL verificar el Resolver_LLM con `LLM_PROVIDER`, `LLM_MODEL` y la Variable_Clave_API.
2. THE Backend SHALL incluir pruebas que verifican los errores del `Ocr_Client` y del `Ocr_Server` descritos en el Requirement 2.
3. THE Backend SHALL incluir pruebas que verifican los modelos permitidos para `ollama` en la `Config_OCR` y la ausencia de esa restricción en la `Config_LLM`.
4. THE Backend SHALL incluir pruebas que verifican que `Config_LLM` y `Config_OCR` se resuelven de forma independiente cuando ambas están definidas con proveedores distintos.
5. THE Documentacion SHALL describir `LLM_PROVIDER`, `LLM_MODEL`, `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` y `OLLAMA_BASE_URL`, sus valores permitidos y la ausencia de valores por defecto.
6. THE Documentacion SHALL reemplazar toda mención de `OCR_MODEL` por `OCR_LLM_MODEL` o `LLM_MODEL`, según el uso.
7. THE Backend SHALL mantener los valores de claves de API de `Backend/.env` sin copiarlos a ninguna spec ni al README.
