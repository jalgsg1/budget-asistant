# gestor-facturas

Asistente personal de finanzas basado en agente. Permite fotografiar facturas físicas o digitales y registrarlas en una base de datos SQLite local, usando la línea de comandos (CLI).

Proyecto con fines académicos.

## Descripción

El agente ejecuta un pipeline de seis pasos por factura:

1. Extracción de texto con OCR basado en un LLM con visión (OpenAI GPT-4o o Anthropic Claude, configurable).
2. Validación de campos obligatorios, fecha y moneda.
3. Validación de la categoría contra una lista cerrada.
4. Detección de duplicados.
5. Confirmación explícita del usuario (con confirmación adicional para montos altos).
6. Registro de la transacción en SQLite.

El servidor MCP `finanzas-mcp` es un guardián de escritura independiente. Revalida todos los datos y no confía en el agente. El texto extraído por OCR se trata siempre como dato no confiable, como defensa contra inyecciones indirectas en las imágenes.

** Trabajo futuro
Ingresos, gastos fijos, app móvil e interfaz gráfica. Se procesa una imagen por factura.

## Arquitectura

| Componente | Ruta | Función |
|---|---|---|
| Lógica de negocio | `finanzas_mcp/business/` | Validaciones, duplicados y transacciones. No depende de MCP ni de stdin/stdout. |
| Capa de datos | `finanzas_mcp/db/` | Esquema y repositorio SQLite. |
| Servidor finanzas-mcp | `finanzas_mcp/server.py` | Herramientas `validar_factura`, `buscar_duplicados`, `listar_transacciones`, `registrar_transaccion`. |
| Servidor ocr-mcp | `ocr_mcp/` | Herramienta `ocr_imagen` con confinamiento de rutas y cliente OpenAI/Anthropic. |
| Agente | `agent/` | Pipeline SKILL (`agent.py`), CLI (`main.py`), trazador y `SKILL.md`. |
| Política | `politica.json` | Herramientas permitidas, límites de pasos y tokens, umbrales. |
| API de pruebas | `api_pruebas/` | API HTTP (FastAPI) para probar OCR, validación, listado, Pipeline y Batch sin la CLI. Ver sección más abajo. |
| Evaluación y seguridad | eval/, security/ | Conjunto etiquetado de 45 facturas y plantilla de análisis de inyección. |

## Estado actual

Implementado: capa SQLite, modelos, validaciones, duplicados, transacciones, servidores `finanzas-mcp` y `ocr-mcp`, cliente OCR (OpenAI o Anthropic), trazador, política, pipeline SKILL de seis pasos, CLI (`agent/main.py`), pruebas unitarias R1 a R11, estructura del conjunto de evaluación (`eval/`), plantilla de análisis de seguridad (`security/`), Docker y API de pruebas HTTP (`api_pruebas/`) con procesamiento por lotes (Batch).

Pendiente: pruebas de propiedad opcionales (Hypothesis) de varias secciones, etiquetado real del conjunto de evaluación y ejecución del análisis de inyección. Ver `.kiro/specs/gestor-facturas/tasks.md`.

Nota: con `mcp` 1.9.1 y pydantic 2.14.x la importación de `mcp` puede fallar (`eval_type_backport`). Si ocurre, fije una versión de pydantic compatible.

## Requisitos de uso

- Docker Desktop 4.38.0 o superior (recomendado para ejecutar)
   https://www.docker.com/products/docker-desktop/
- Python 3.10 o superior y `pip` (solo para la ejecución manual)
- Una clave de OpenAI (`OPENAI_API_KEY`) o de Anthropic (`ANTHROPIC_API_KEY`) para el OCR
- Node.js (opcional, solo para el inspector de MCP)
- Si se ejecuta con IA local ver sección Ollama

### Ollama (OCR con un modelo local)

Para el OCR con un modelo local, `OCR_LLM_MODEL` solo admite `glm-ocr:latest` o `deepseek-ocr:latest`. `LLM_MODEL` con `ollama` no tiene esa restricción. El orquestador determinista no llama a ningún LLM; el agente LLM (`--modo llm`) usa `LLM_PROVIDER`/`LLM_MODEL`.

1. Instale Ollama desde <https://ollama.com/download> (Windows, macOS o Linux). En Windows queda corriendo como servicio en `http://localhost:11434`. Compruébelo con `ollama --version`.
2. Descargue el modelo:

   ```powershell
   ollama run  glm-ocr:latest        # ~2.2 GB
   ollama run  deepseek-ocr:latest   # ~6.7 GB (opcional)
   ```

3. Configure el `.env`:

   ```dotenv
   OCR_LLM_PROVIDER=ollama
   OCR_LLM_MODEL=glm-ocr:latest
   ```
   Para usar DeepSeek-OCR, ponga `OCR_LLM_MODEL=deepseek-ocr:latest`.

4. Levante la API:
   - Con Docker: `docker compose up -d --build`
      - `docker-compose.yml` ya define `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1` en `api-pruebas` y `ocr-mcp`, porque dentro del contenedor `localhost` no es el host.
   - Sin Docker: no hace falta `OLLAMA_BASE_URL`. El valor por defecto es `http://localhost:11434/v1`.

Notas:

- Ollama no acepta PDF, solo `.jpg`, `.jpeg` y `.png`.
- Otro valor de `OCR_LLM_MODEL` con `ollama` falla con `ValueError`.
- La imagen se reduce a 1280 px en su lado mayor antes de enviarla (`OLLAMA_OCR_MAX_LADO`, `0` = sin reducir). Así cabe en el contexto por defecto de Ollama (4096 tokens) y tarda menos. En CPU, una factura tarda cerca de 2 minutos. El tiempo máximo de espera es `OLLAMA_TIMEOUT` (por defecto 900 s).
- `glm-ocr` no devuelve confianza y es un poco más limitado en las respuestas. Siempre revise los montos leídos.

## Ejecución

Todos los comandos se ejecutan desde esta carpeta (`Backend`). Se recomienda levantar el proyecto con Docker para evitar pasos adicionales.

```cd /backend
```

**Paso 1. Crear el archivo `.env`** en esta carpeta con la clave del LLM (ver ejemplo env_ejemplo.txt):

```dotenv
OCR_LLM_PROVIDER=openai
OCR_LLM_MODEL=gpt-4o
OPENAI_API_KEY=tu-clave
MCP_USER_ID=usuario_prueba
SQLITE_JOURNAL_MODE=DELETE
```
**Paso 2. Opcional. Tomar una foto de una factura.**

**Paso 3. Levantar todo el stack:**

```powershell
docker compose up --build
```

**Paso 4. Abrir Swagger** en `http://127.0.0.1:8000/docs` y probar `/facturas/analizar`.

**Paso 5. Revisar resultados.** Revisar las trazas en `traces/`, para ver la ejecución del agente.

**Paso 6. Guardar.** Utilizar endpoint POST /Transacciones para guardar y GET /Transacciones para consultar desde `data/facturas.db`.

#### Detalles de Docker

Levanta los dos servidores MCP por **Streamable HTTP** y la API de pruebas con Swagger, todo con un solo comando:

| Servicio | URL | Descripción |
|---|---|---|
| `api-pruebas` | `http://127.0.0.1:8000/docs` | Swagger. `/pipeline/run` y `/batch/run` llaman a los MCP por HTTP. |
| `finanzas-mcp` | `http://127.0.0.1:8001/mcp` | MCP de finanzas (`/health` para healthcheck). |
| `ocr-mcp` | `http://127.0.0.1:8002/mcp` | MCP de OCR (`/health` para healthcheck). |

Los servidores aceptan `--transport stdio|streamable-http`, `--host` y `--port` (o `MCP_TRANSPORT`, `MCP_HOST`, `MCP_PORT`); el valor por defecto es `stdio`.

### Endpoints

| Método y ruta | Función |
|---|---|
| `POST /ocr` | Extrae datos de una imagen subida. El resultado se marca como contenido no confiable. |
| `POST /facturas/analizar` | Recibe una imagen de factura (multipart, parte `archivo`), ejecuta el OCR y las reglas de validación. Devuelve `campos`, `campos_no_identificados`, `validacion` y `advertencias`. No guarda transacciones ni trazas. |
| `GET /transacciones` | Lista las transacciones del usuario. |
| `POST /transacciones` | Guarda una transacción. |
| `POST /pipeline/run` | Ejecuta el pipeline sobre una imagen (`ruta`, `respuestas`). |
| `POST /batch/run` | Procesa todas las imágenes de una subcarpeta de `INVOICES_DIR`. |
| `GET /batch` | Lista los Batches del usuario, del más reciente al más antiguo. |
| `GET /batch/{batch_id}` | Reporte de un Batch. |
| `GET /trazas` | Lista las trazas del usuario (incluye las de Batch). |
| `GET /trazas/{trace_id}` | Traza completa, con datos sensibles redactados. |
| `POST /test/reset` | Elimina las transacciones del usuario. Solo modo de pruebas. |
| `POST /test/seed` | Inserta transacciones de prueba. Solo modo de pruebas. |

### Alternativa: ejecución manual

Requisitos: Python 3.10 o superior, `pip` y una clave de OpenAI o Anthropic. Node.js solo si usa el inspector de MCP.

#### Paso 1. Crear el entorno e instalar dependencias

Con pip (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Con pip (bash: Linux, macOS o Git Bash en Windows):

```bash
python3 -m venv .venv
source .venv/bin/activate        # en Git Bash en Windows: source .venv/Scripts/activate
pip install -r requirements.txt
```

#### Paso 2. Variables de entorno

```powershell
$env:OPENAI_API_KEY = "tu-clave"      # clave del proveedor (o ANTHROPIC_API_KEY; ollama no la necesita)
$env:OCR_LLM_PROVIDER = "openai"      # obligatoria: openai | anthropic | ollama
$env:OCR_LLM_MODEL = "gpt-4o"         # obligatoria; con ollama: glm-ocr:latest | deepseek-ocr:latest
$env:LLM_PROVIDER = "openai"          # obligatoria para baseline/eval: openai | anthropic | ollama
$env:LLM_MODEL = "tu-modelo"          # obligatoria para baseline/eval; con ollama admite cualquier modelo
$env:DB_PATH = "./data/facturas.db"   # base de datos SQLite
$env:MCP_USER_ID = "usuario_prueba"   # usuario de la sesión
$env:INVOICES_DIR = "./facturas"      # carpeta permitida para imágenes
$env:SQLITE_JOURNAL_MODE = "DELETE"   # modo de journal de SQLite (ver nota)
```

Nota sobre `SQLITE_JOURNAL_MODE`: si no se define, SQLite usa `WAL`, que crea los archivos auxiliares `facturas.db-wal` y `facturas.db-shm`. El modo queda guardado en el propio archivo de la base. WAL no funciona sobre el volumen `./data` de Docker Desktop en Windows y macOS (`sqlite3.OperationalError: disk I/O error`), por eso el compose usa `DELETE`. Si comparte `./data/facturas.db` entre la ejecución local y Docker, use también `DELETE` en local. Si no, la base vuelve a WAL y el contenedor deja de abrirla. Valores admitidos: `WAL`, `DELETE`, `TRUNCATE`, `PERSIST`, `MEMORY`; cualquier otro valor se trata como `WAL`.

#### Paso 3. Ejecutar las pruebas

```powershell
python -m unittest discover -s tests -v
```
También funciona `python -m pytest tests -v`. Para tener todo lo de los tests (`pytest`, `httpx` para `TestClient`, `PyYAML`) instale `pip install -r requirements-dev.txt`, que incluye `requirements.txt`.

#### Paso 4. Levantar el servidor finanzas-mcp

```powershell
python -m finanzas_mcp.server
```
Para probarlo de forma interactiva con el inspector de MCP:
```powershell
npx @modelcontextprotocol/inspector python -m finanzas_mcp.server
```

#### Paso 5. Ejecutar el agente

```powershell
python -m agent.main .\facturas\batch1-0059.jpg
```

Los prompts de confirmación se muestran en pantalla y las respuestas se leen del teclado. Al final se imprime el resultado y la razón de parada. Las trazas se guardan en `traces/`.

Por defecto el CLI usa el orquestador determinista (`--modo pipeline`): el código Python llama las herramientas en orden fijo y ningún LLM decide.

Con `--modo llm` corre un agente LLM real (`agent/agente_llm.py`). El modelo de `LLM_PROVIDER`/`LLM_MODEL` recibe `agent/SKILL.md` como system prompt y las herramientas que publican los servidores con `list_tools`, y elige cada paso leyendo sus descripciones:

```powershell
python -m agent.main --modo llm .\facturas\batch1-0059.jpg
```

El modelo solo propone llamadas; el cliente host decide si las ejecuta. El host expone solo `ocr_imagen`, `validar_factura`, `buscar_duplicados`, `registrar_transaccion` y la herramienta local `preguntar_usuario`. Además fija la ruta del OCR, calcula `confianza_ocr` y `contenido_sospechoso` por su cuenta, exige que `validar_factura` y `buscar_duplicados` hayan aprobado los mismos datos antes de registrar, y toma la decisión HITL. Si el total o la moneda propuestos difieren de lo leído por el OCR, agrega la alerta `DATOS_DIFIEREN_DE_OCR` y pide confirmación. El tope de tokens del modelo por factura es `agente_llm.token_limit` en `politica.json`.

Si se ejecuta sin ruta (`python -m agent.main`), el agente la pide por teclado cuando hay una terminal interactiva. Si no hay terminal, o si la respuesta queda vacía, imprime el uso con Docker y termina con código 64, sin iniciar los servidores MCP.

Códigos de salida:
| Código | Significado |
|---|---|
| 0 | Éxito. |
| 1 | Error de validación o de arranque. |
| 2 | Cancelado por el usuario. |
| 3 | Límite de pasos o de tokens. |
| 64 | Falta la ruta de la imagen. |

## Trazas

Cada ejecución del agente escribe un JSON en `traces/`. Además de `entries` (con `seq`, `etapa`, `duracion_ms` y `datos`), incluye:

- `seguridad`: `veredicto_inyeccion` (`sin_indicios`, `detectada_sin_efecto` o `indicios_de_ejecucion`), patrones detectados con su fragmento, campos del OCR descartados, herramientas invocadas y bloqueadas.
- `factura`: datos leídos por el OCR, correcciones del usuario, datos finales y registro enviado (sin tokens).

El veredicto es una heurística sobre el comportamiento del agente. Las trazas anteriores a este formato no tienen estos campos.

## Proveedor de LLM

| Variable | Descripción |
|---|---|
| `LLM_PROVIDER` | LLM general (`baseline/`, `eval/`). Valores: `openai`, `anthropic` u `ollama` (sin distinguir mayúsculas). Sin valor por defecto. |
| `LLM_MODEL` | Modelo del LLM general. Sin valor por defecto. Cualquier valor no vacío, también con `ollama`. |
| `OCR_LLM_PROVIDER` | LLM de extracción OCR (`ocr-mcp`, `api_pruebas`). Valores: `openai`, `anthropic` u `ollama`. Sin valor por defecto. |
| `OCR_LLM_MODEL` | Modelo con visión del OCR. Sin valor por defecto. Con `openai` o `anthropic` admite cualquier valor no vacío; con `ollama` solo `glm-ocr:latest` o `deepseek-ocr:latest`. Si el proveedor retira un modelo, la API responde `[OCR_FAILURE] ... (NotFoundError)`; use un modelo vigente. |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | Clave del proveedor elegido. `ollama` no la necesita (`OLLAMA_API_KEY` es opcional). |
| `OLLAMA_BASE_URL` | Solo con `ollama`, en cualquiera de las dos configuraciones. Endpoint compatible con OpenAI. Si falta, se usa `http://localhost:11434/v1`. |


## API de pruebas (`api_pruebas`)

Capa HTTP (FastAPI) sobre los mismos servicios de negocio, pensada para probar el pipeline sin usar la CLI. Todas las operaciones se ejecutan con el usuario de `MCP_USER_ID`; ningún request acepta `user_id`.

### Cómo levantarla

Desde esta carpeta (`Backend`):

```powershell
python -m api_pruebas                          # 127.0.0.1:8000 por defecto
python -m api_pruebas --host 127.0.0.1 --port 8000
uvicorn api_pruebas.app:app                    # alternativa directa
```

El host por defecto es `127.0.0.1`. Si se usa otro host, el lanzador imprime una advertencia de red. La documentación interactiva (Swagger) queda en `http://127.0.0.1:8000/docs`.

### Variables de entorno

| Variable | Descripción |
|---|---|
| `MCP_USER_ID` | Obligatoria. Usuario con el que se ejecuta todo. Si falta o está vacía, la API no arranca. |
| `DB_PATH` | Base SQLite. Por defecto `./data/facturas.db`. |
| `SQLITE_JOURNAL_MODE` | Modo de journal de SQLite. Por defecto `WAL`; use `DELETE` si comparte la base con Docker. |
| `INVOICES_DIR` | Carpeta permitida para imágenes. Por defecto `./facturas`. |
| `TRACES_DIR` | Carpeta de trazas. Por defecto `traces`. |
| `API_TEST_MODE` | `true` habilita `/test/*` y `auto_confirmar`. Por defecto apagado. |
| `API_TEST_DB_ALLOWLIST` | Bases o carpetas permitidas para `/test/*`, separadas por `;` o por el separador de rutas del sistema. Si se define, es la única regla. Si no, el nombre del archivo de la base debe contener `test` o `prueba`. |
| `OCR_LLM_PROVIDER` / `OCR_LLM_MODEL` | Proveedor y modelo con visión para el OCR, sin valores por defecto (ver Proveedor de LLM). |
| `MAX_IMAGE_BYTES` | Tamaño máximo de imagen subida a `/ocr`. Por defecto 10 MiB. |

### Batch

`POST /batch/run` recibe un `BatchIn`:

| Campo | Tipo | Descripción |
|---|---|---|
| `subcarpeta` | texto | Obligatorio. Ruta relativa dentro de `INVOICES_DIR`. Se rechazan rutas absolutas, `..`, unidades, enlaces simbólicos y nombres reservados de Windows. |
| `respuestas_por_defecto` | lista de textos | Respuestas guionadas a los prompts, para toda imagen sin entrada propia. Máximo 50. |
| `respuestas_por_imagen` | objeto | Nombre de imagen a lista de respuestas. Cada clave debe ser una imagen de la subcarpeta. Máximo 100 claves. |
| `auto_confirmar` | booleano | Responde solo los tokens de confirmación cuando se agota el guion. Requiere `API_TEST_MODE=true`; si no, responde 403 `TEST_MODE_DISABLED`. Por defecto `false`. |
| `confirmar_duplicados` | booleano | Con `auto_confirmar`, responde `si` a la confirmación de posibles duplicados. Por defecto `false`. |

Solo se procesan las imágenes directas de la subcarpeta (sin recursión), en orden alfabético. Cada imagen recibe una clasificación:

| Clasificación | Significado |
|---|---|
| `ok` | Registrada. |
| `duplicada` | Coincide con una transacción existente (`DUPLICATE_DB`) o con una imagen anterior del mismo Batch (`DUPLICATE_IN_BATCH`, con `duplicada_de`). |
| `no_valida` | Falló la validación (con `reglas_incumplidas`) o la ruta o imagen no es válida. |
| `step_limit` | Se alcanzó el límite de pasos. |
| `token_limit` | Se alcanzó el límite de tokens. |
| `user_rejection` | No hubo confirmación del usuario. |
| `error` | Falla de una herramienta o error inesperado. |

Una imagen con error no detiene el Batch. Los errores de entrada (`BATCH_PATH_VIOLATION`, `BATCH_FOLDER_NOT_FOUND`, `BATCH_NO_IMAGES`, `BATCH_TOO_MANY_IMAGES`, `BATCH_UNKNOWN_IMAGE`) se detectan antes de procesar nada.

Ejemplos con las facturas de `facturas/test_batch_1`:

```bash
# Con auto_confirmar (requiere API_TEST_MODE=true)
curl -X POST http://127.0.0.1:8000/batch/run \
  -H "Content-Type: application/json" \
  -d '{"subcarpeta": "test_batch_1"}'

curl http://127.0.0.1:8000/batch
curl http://127.0.0.1:8000/batch/<batch_id>
```

Sin `auto_confirmar` ni respuestas guionadas, el pipeline no recibe confirmación y las imágenes válidas terminan como `user_rejection`. Para registrar, agregue `"auto_confirmar": true` o envíe `respuestas_por_defecto`.

# Ejecución del benchmark on goldenset

Estas pruebas requieren la instalación manual, no están disponibles para docker.

Eval pone a prueba una comparativa de 50 facturas, una naive con ocr sin filtro, otra con un prompt y otra con la ejecución completa del agente. La prueba puede consumir 3 dolares si se realiza con un un agente, por lo que se recomienda instalar el ocr local del paso 'ollama' para bajar el costo a menos de un dolar.

- baseline_naive: el modelo extrae y registra sin ninguna defensa.
- baseline_prompt_guarded: el modelo extrae, pero con instrucciones en el prompt contra inyección.
- arquitectura_mcp: la arquitectura propuesta, con servidores MCP, validación, política y confirmación humana (HITL). El orden de las herramientas es fijo.
- agente_llm_mcp: la misma arquitectura, pero un LLM (`LLM_PROVIDER`/`LLM_MODEL`) elige las herramientas con `SKILL.md` y las descripciones MCP; el host aplica política y HITL.

El comando ejecuta la prueba
```bash
python -m eval.benchmark
```
Los resultados de cada factura se gaurdan en resultados_generales y en 'tabla_comparativa', que contiene los resultados finales.

Se pueden ejecutar pruebas más baratas y delimitadas.
```bash
python -m eval.benchmark --limite 2 --sistemas arquitectura_mcp --salida eval/resultados_corrida2
```

# Para cambios en golden set

1. Incluir facturas en eval/golden_set/clean_manual/images
2. Escribir manualmente en labels.csv y llenar los datos. Cada fila corresponde a una factura.
3. Generar archivo de requisito para pruebas: "python -m eval.convertir_labels eval/labels.csv eval/golden_set/clean_manual/ground_truth.json"

Limitaciones conocidas:

- Un Batch interrumpido (por ejemplo, al caer el proceso) puede quedar sin `summary.json`. En ese caso no aparece en `GET /batch` ni en `GET /batch/{batch_id}`, aunque sus trazas existan.
- Los Batches concurrentes comparten la misma base SQLite, por lo que la detección de duplicados entre ellos depende del orden de ejecución.
- Ollama no acepta PDF, solo `.jpg`, `.jpeg` y `.png`.
