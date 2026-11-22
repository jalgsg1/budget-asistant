# Implementation Plan: separate-ocr-llm-provider

## Overview

Plan de implementación incremental que separa la configuración del OCR (`OCR_LLM_PROVIDER`, `OCR_LLM_MODEL`) de la del LLM general (`LLM_PROVIDER`, `LLM_MODEL`). El lenguaje de implementación es Python, el mismo del Backend. Las tareas siguen este orden: resolvedor OCR en `ocr_mcp/ocr_client.py` → resolvedor LLM y soporte de Ollama en `baseline/llm.py` → servidor MCP → `api_pruebas` → `eval/runner.py` y `eval/benchmark.py` → `Backend/.env`, README y specs existentes → pruebas de documentación.

Cada tarea se apoya en las anteriores y termina integrada. No hay valores por defecto ni respaldo entre las dos configuraciones, y `OCR_MODEL` se ignora. Los valores de las claves de API de `Backend/.env` no se copian a ningún archivo: las ediciones de ese archivo solo cambian nombres de variables y agregan líneas sin secretos. Las tareas con `*` son pruebas opcionales; las propiedades usan Hypothesis, que ya está en `requirements.txt`.

## Tasks

- [x] 1. Configuración OCR en `ocr_mcp/ocr_client.py`
  - [x] 1.1 Implementar `resolver_config_ocr` y adaptar `OcrClient`
    - Eliminar `_DEFAULT_MODELS` y la deducción del proveedor por la clave disponible
    - Agregar `PROVEEDORES_SOPORTADOS`, `OLLAMA_OCR_MODELS`, `ConfigOcrError` (hereda de `ValueError`), `ConfigOcr` y `resolver_url_ollama` con `http://localhost:11434/v1` por defecto
    - Implementar `resolver_config_ocr(env, provider, model, api_key)` según el diseño: nombra cada variable faltante, rechaza proveedores no soportados, restringe los modelos de `ollama` y exige la clave de `openai` y `anthropic`
    - Hacer que `OcrClient.__init__` llame a `resolver_config_ocr(os.environ, provider, model, api_key)` sin leer `LLM_PROVIDER`, `LLM_MODEL` ni `OCR_MODEL`
    - Con `ollama`, crear `ChatOpenAI` con `base_url=resolver_url_ollama(os.environ)` y `api_key=OLLAMA_API_KEY` o `"ollama"`
    - Convertir la advertencia por clave ausente en `ConfigOcrError` que nombra la variable
    - _Requirements: 1.1, 1.2, 1.3, 2.4, 2.5, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

  - [ ]* 1.2 Escribir prueba de propiedad para la independencia entre Config_LLM y Config_OCR
    - Crear `tests/test_config_ocr.py` con la etiqueta `**Feature: separate-ocr-llm-provider, Property 1: Independencia entre Config_LLM y Config_OCR**`
    - Generar entornos con valores arbitrarios en las cinco variables y verificar que cambiar las variables ajenas no altera resultado ni error
    - **Property 1: Independencia entre Config_LLM y Config_OCR**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 2.6, 4.1, 4.2, 6.6, 7.4**

  - [ ]* 1.3 Escribir prueba de propiedad para variables OCR faltantes
    - En `tests/test_config_ocr.py`, verificar que `resolver_config_ocr` nombra exactamente las variables faltantes (ausentes, vacías o con solo espacios) aunque haya claves de API presentes
    - **Property 2: Variables OCR faltantes se nombran y no se deducen por la clave**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.7**

  - [ ]* 1.4 Escribir prueba de propiedad para proveedor no soportado
    - En `tests/test_config_ocr.py`, verificar que el `ValueError` de OCR y el `ConfigLlmError` nombran la variable, el valor recibido y los tres proveedores
    - **Property 3: Proveedor no soportado se rechaza con un mensaje completo**
    - **Validates: Requirements 2.4, 4.4**

  - [ ]* 1.5 Escribir prueba de propiedad para el proveedor explícito
    - En `tests/test_config_ocr.py`, verificar que el argumento `provider` prevalece sobre cualquier valor de `OCR_LLM_PROVIDER`, incluso ausente o inválido
    - **Property 4: Un proveedor explícito prevalece sobre el entorno**
    - **Validates: Requirements 2.5**

  - [ ]* 1.6 Escribir prueba de propiedad para los modelos de Ollama
    - En `tests/test_config_ocr.py`, verificar que `ollama` en `Config_OCR` solo acepta `glm-ocr:latest` y `deepseek-ocr:latest`, y que `Config_LLM` acepta cualquier modelo no vacío sin clave
    - **Property 5: Ollama restringe los modelos OCR y no los del LLM general**
    - **Validates: Requirements 3.1, 3.2, 4.6**

  - [ ]* 1.7 Escribir prueba de propiedad para proveedores en la nube
    - En `tests/test_config_ocr.py`, verificar que `openai` y `anthropic` aceptan cualquier modelo no vacío en ambas configuraciones y fallan nombrando la clave cuando falta
    - **Property 6: Proveedores en la nube aceptan cualquier modelo y exigen su clave**
    - **Validates: Requirements 3.5, 3.6, 4.5**

  - [ ]* 1.8 Escribir prueba de propiedad para la URL de Ollama
    - En `tests/test_config_ocr.py`, verificar que `resolver_url_ollama` de `ocr_mcp` y la de `baseline` devuelven el mismo resultado: el valor recortado, o `http://localhost:11434/v1` si está ausente, vacío o con solo espacios
    - **Property 8: Resolución de la URL de Ollama**
    - **Validates: Requirements 3.3, 3.4, 5.2, 5.3**

- [x] 2. Configuración del LLM general en `baseline/llm.py`
  - [x] 2.1 Actualizar `resolver_config_llm` y agregar la rama `ollama`
    - Leer `LLM_PROVIDER` y `LLM_MODEL`, ignorando `OCR_MODEL`, `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`
    - Agregar `PROVEEDORES_LLM`, `_OLLAMA_URL_POR_DEFECTO` y `resolver_url_ollama` como copia local (`baseline` no importa `ocr_mcp`)
    - Lanzar `ConfigLlmError` con cada variable faltante, con el proveedor inválido y los tres soportados, y con la clave ausente de `openai` o `anthropic`; con `ollama` aceptar cualquier `LLM_MODEL` no vacío y no exigir clave
    - Agregar la rama `ollama` en `ClienteLangChain.__init__` con `ChatOpenAI` (`base_url`, `max_tokens=1024`, temperatura 0 por defecto) y conservar `openai` y `anthropic`
    - Actualizar el texto de ayuda de `baseline/_comun.py` si menciona `OCR_MODEL`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 2.2 Escribir prueba de propiedad para variables LLM faltantes
    - Adaptar la prueba existente de `tests/test_baselines.py`: `OCR_MODEL` pasa a `LLM_MODEL` y se agrega `ollama` a los proveedores generados, sin clave exigida
    - **Property 7: Variables LLM faltantes se nombran todas**
    - **Validates: Requirements 4.3**

  - [ ]* 2.3 Escribir pruebas de ejemplo para Ollama en el baseline
    - En `tests/test_baselines.py`, parchear `langchain_openai.ChatOpenAI` y verificar `model`, `base_url`, `max_tokens=1024` y que `invocar` devuelve `RespuestaLlm` con un LLM doble
    - Verificar que las pruebas existentes de `openai` y `anthropic` siguen pasando
    - _Requirements: 5.1, 5.4, 5.5, 7.1_

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Servidor MCP en `ocr_mcp/server.py`
  - [x] 4.1 Hacer que `_get_client` use la configuración OCR separada
    - Crear `OcrClient()` sin argumentos para que resuelva `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`
    - Mantener la creación diferida: si la resolución falla, `_client` queda en `None` y el error nombra las variables
    - Eliminar toda lectura de `OCR_MODEL`
    - _Requirements: 1.1, 1.4, 2.1, 2.2, 2.3_

  - [ ]* 4.2 Escribir pruebas de ejemplo para los errores del servidor OCR
    - Crear `tests/test_ocr_server_config.py` con `_client = None` y el entorno parcheado
    - Verificar que `_get_client()` lanza un error que nombra `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` o ambas, y que `_client` sigue en `None`
    - Verificar que `OCR_MODEL` definida no sustituye a `OCR_LLM_MODEL`
    - _Requirements: 1.4, 2.1, 2.2, 2.3, 7.2_

- [x] 5. Configuración y extractor de `api_pruebas`
  - [x] 5.1 Agregar `ocr_provider` a `Config` y cargarlo desde `OCR_LLM_PROVIDER`
    - En `api_pruebas/config.py`, agregar el campo `ocr_provider: str | None` y conservar `ocr_model: str | None`
    - En `cargar_config`, leer `OCR_LLM_PROVIDER` (recortado, en minúsculas, `None` si está vacío) y `OCR_LLM_MODEL` (recortado, `None` si está vacío) sin fallar si faltan
    - Actualizar los lugares del código que construyen `Config` con `ocr_model=` para agregar `ocr_provider=`
    - _Requirements: 1.4, 6.1_

  - [x] 5.2 Cachear el extractor por `(proveedor, modelo)` en `api_pruebas/servicios.py`
    - Cambiar `_extractor_cache` a `dict[tuple[str, str], ExtractorOcr]`
    - En `obtener_extractor_ocr`, lanzar `ConfigError` que nombra cada variable faltante antes de tomar el lock y sin cachear nada
    - Crear `OcrClient(model=modelo, provider=proveedor).extract` y no guardar entrada si `OcrClient` lanza
    - _Requirements: 6.2, 6.3, 6.4_

  - [ ]* 5.3 Escribir prueba de propiedad para un extractor por combinación
    - Crear `tests/test_extractor_cache.py`: parchear `ocr_mcp.ocr_client.OcrClient` con un doble que cuenta construcciones y vaciar `_extractor_cache` antes de cada ejemplo
    - Verificar una construcción por par distinto, el mismo extractor para pares repetidos y que se pasan proveedor y modelo
    - Verificar que variables faltantes producen `ConfigError` sin crear ni cachear extractor
    - **Property 10: Un extractor por combinación de proveedor y modelo**
    - **Validates: Requirements 6.2, 6.3, 6.4**

  - [ ]* 5.4 Escribir prueba de propiedad para la carga de configuración de `api_pruebas`
    - En `tests/test_config_ocr.py`, llamar a `cargar_config(env)` con un `Mapping` que incluye `MCP_USER_ID` y sin tocar `os.environ`
    - Verificar `ocr_provider` y `ocr_model` normalizados, `None` si están vacíos, y sin influencia de `OCR_MODEL`
    - **Property 9: Carga de la configuración de api_pruebas**
    - **Validates: Requirements 1.4, 6.1**

- [x] 6. Evaluador experimental
  - [x] 6.1 Adaptar `eval/runner.py` a `Config_OCR`
    - Construir `Config` con `ocr_provider=proveedor` y `ocr_model=modelo` en lugar de solo `ocr_model`
    - Crear el extractor con `OcrClient(model=modelo, provider=proveedor).extract` cuando `extractor_ocr is None`
    - _Requirements: 6.5, 6.6_

  - [x] 6.2 Validar ambas configuraciones en `eval/benchmark.py` antes de procesar
    - En `ejecutar`, resolver `resolver_config_llm` si hay baselines y `resolver_config_ocr` si está `arquitectura_mcp`, antes de `_validar_golden_set()` y de crear archivos
    - Acumular los errores y lanzar `ErrorCli("Configuración incompleta: ...")` con todas las variables faltantes
    - Usar `Config_LLM` en `ClienteLangChain` y `Config_OCR` en `runner.correr_arquitectura`
    - Registrar `ocr_proveedor` y `ocr_modelo` en `parametros` cuando se usa la arquitectura MCP, y dejar `proveedor` y `modelo` de `construir_resultados` con la `Config_LLM` (cadena vacía si no hay baselines)
    - _Requirements: 4.7, 6.6, 6.7_

  - [ ]* 6.3 Escribir prueba de propiedad para la validación previa del benchmark
    - Crear `tests/test_benchmark_config.py`: parchear `runner` y `ClienteLangChain` con dobles y usar un directorio temporal
    - Verificar `ErrorCli` con cada variable faltante de los sistemas seleccionados y que no se crea BD temporal, directorio de trazas ni archivo de resultados
    - **Property 11: El benchmark valida la configuración antes de procesar**
    - **Validates: Requirements 4.7, 6.7**

  - [ ]* 6.4 Escribir prueba de ejemplo para la `Config` del runner
    - Ejecutar `correr_arquitectura` con un extractor doble y verificar que construye `Config` con `ocr_provider` y `ocr_model` sin error
    - Verificar que `Config_LLM` y `Config_OCR` con proveedores distintos se usan cada una en su sistema
    - _Requirements: 6.5, 6.6, 7.4_

- [x] 7. Archivos de configuración, documentación y specs existentes
  - [x] 7.1 Actualizar `Backend/.env`
    - Renombrar `OCR_MODEL` a `OCR_LLM_MODEL`, y agregar `OCR_LLM_PROVIDER` y `LLM_MODEL` con valores existentes o no secretos
    - Dejar intactas las líneas de claves de API sin copiar sus valores a ningún otro archivo
    - _Requirements: 7.5, 7.6, 7.7_

  - [x] 7.2 Actualizar los README
    - En `Backend/README.md` y `README.md` (raíz): reemplazar toda mención de `OCR_MODEL`, documentar `LLM_PROVIDER`, `LLM_MODEL`, `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` y `OLLAMA_BASE_URL` con sus valores permitidos y la ausencia de valores por defecto
    - Quitar la frase de detección del proveedor por la clave y la que dice que el baseline rechaza `ollama`; actualizar los ejemplos dotenv y PowerShell
    - Explicar que `OCR_LLM_MODEL` con `ollama` solo admite `glm-ocr:latest` o `deepseek-ocr:latest` y que `LLM_MODEL` no tiene esa restricción
    - En `baseline/README.md`: `Requiere LLM_PROVIDER, LLM_MODEL y la clave del proveedor (ollama no la necesita).`
    - No incluir valores de claves de API
    - _Requirements: 7.5, 7.6, 7.7_

  - [x] 7.3 Actualizar el texto de las specs existentes
    - `docker-env-file/design.md`: línea 7, tabla de variables (líneas 31 y 32), línea 61, bloque de ejemplo de `.env.example` (líneas 72 a 77) y línea 175, sin valores secretos
    - `evaluacion-experimental-paper/requirements.md`: línea 15, Req 9.2 y Req 9.10
    - `evaluacion-experimental-paper/design.md`: línea 505, línea 511 y Property 17 (línea 990)
    - `evaluacion-experimental-paper/tasks.md`: línea 157 (tarea 9.2)
    - Solo cambia el texto; no se altera el comportamiento especificado
    - _Requirements: 7.6_

  - [ ]* 7.4 Escribir pruebas de documentación y de secretos
    - Crear `tests/test_documentacion_config.py`
    - Verificar que el README del Backend nombra las cinco variables y que `OCR_MODEL` no aparece en `ocr_mcp`, `api_pruebas`, `baseline`, `eval` ni en los README, salvo en pruebas que verifican que se ignora
    - Si `Backend/.env` existe, verificar que ningún valor no vacío de variables `*_API_KEY` aparece en `.kiro/specs/separate-ocr-llm-provider/` ni en los README, sin imprimir los valores
    - _Requirements: 7.5, 7.6, 7.7_

- [x] 8. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Las tareas marcadas con `*` son opcionales y pueden omitirse para un MVP más rápido.
- Cada tarea referencia requisitos específicos para trazabilidad.
- Los checkpoints validan el avance de forma incremental.
- Las pruebas de propiedad validan propiedades universales de corrección; las pruebas de ejemplo validan casos concretos y bordes.
- No se modifican `docker-compose.yml`, `Dockerfile` ni `.dockerignore`, y no se crea `.env.example`.
- El flujo de trabajo termina con la creación de este plan; la implementación se inicia desde las tareas de `tasks.md`.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1", "7.1", "7.2", "7.3"] },
    { "id": 1, "tasks": ["1.2", "2.2", "4.1", "5.1"] },
    { "id": 2, "tasks": ["1.3", "2.3", "4.2", "5.2"] },
    { "id": 3, "tasks": ["1.4", "5.3", "6.1"] },
    { "id": 4, "tasks": ["1.5", "6.2"] },
    { "id": 5, "tasks": ["1.6", "6.3", "6.4"] },
    { "id": 6, "tasks": ["1.7"] },
    { "id": 7, "tasks": ["1.8"] },
    { "id": 8, "tasks": ["5.4"] },
    { "id": 9, "tasks": ["7.4"] }
  ]
}
```
