# Documento de Diseño: separate-ocr-llm-provider

## Overview

Hoy `LLM_PROVIDER` y `OCR_MODEL` configuran dos cosas distintas a la vez: el OCR de `ocr_mcp` (y `api_pruebas`) y el LLM general de `baseline` y `eval`. Además, el proveedor OCR se deduce de la clave disponible y el modelo tiene valores por defecto. Este diseño separa ambas configuraciones y elimina los valores por defecto y los respaldos entre ellas.

| Configuración | Variables | Consumidores |
|---|---|---|
| `Config_LLM` | `LLM_PROVIDER`, `LLM_MODEL` | `baseline/llm.py`, `baseline/_comun.py`, `eval/benchmark.py` |
| `Config_OCR` | `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` | `ocr_mcp/ocr_client.py`, `ocr_mcp/server.py`, `api_pruebas`, `eval/runner.py` |
| Compartida | `OLLAMA_BASE_URL`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OLLAMA_API_KEY` (opcional) | Ambas |

Decisiones principales:

1. Cada configuración tiene su propio resolvedor puro sobre un `Mapping[str, str]`: `resolver_config_llm` (ya existe) y `resolver_config_ocr` (nuevo). Ninguno lee las variables del otro.
2. No hay valores por defecto de proveedor ni de modelo. Si falta una variable, el error nombra cada variable faltante. La única excepción es `OLLAMA_BASE_URL`, que conserva `http://localhost:11434/v1`.
3. `ocr_mcp` y `baseline` no se importan entre sí (restricción vigente de la spec `evaluacion-experimental-paper`). Por eso la constante de la URL por defecto de Ollama y su función de resolución se escriben en ambos módulos.
4. `Config` de `api_pruebas` gana el campo `ocr_provider` y conserva el campo `ocr_model`, cuyo origen pasa a ser `OCR_LLM_MODEL`.
5. El extractor de `api_pruebas` se cachea por la tupla `(proveedor, modelo)`.

## Decisiones sobre los puntos abiertos

| Punto abierto | Decisión | Justificación |
|---|---|---|
| Nombres de los campos de `Config` | `ocr_provider: str \| None` y `ocr_model: str \| None` | Simétricos entre sí y con los nombres ya usados en `eval/runner.py` (`proveedor`, `modelo`). Se conserva `ocr_model` para no renombrar un campo cuyo significado no cambia; solo cambia la variable de origen. |
| Clave de la caché del extractor | `(proveedor, modelo)` con el proveedor en minúsculas y ambos sin espacios laterales | Con la clave actual (`ocr_model`), dos proveedores con el mismo nombre de modelo compartirían extractor. |
| `docker-compose.yml` | Sin cambios | El ancla `x-comun` ya inyecta todo `Backend/.env` mediante `env_file`. Las variables nuevas llegan solas a los cuatro servicios. Solo `DB_PATH`, `INVOICES_DIR` y `TRACES_DIR` se fijan en `environment:`, y no cambian. |
| `.env.example` | No se crea en esta spec | El archivo no existe en el repositorio, aunque la spec `docker-env-file` lo diseñó. Crearlo queda fuera del alcance. Se actualizan los bloques de ejemplo del README y el bloque de ejemplo del diseño de `docker-env-file`. |
| `Backend/.env` | Se renombra `OCR_MODEL` a `OCR_LLM_MODEL` y se agregan `OCR_LLM_PROVIDER` y `LLM_MODEL` conservando los valores existentes | Los valores de las claves no se copian a ningún documento. La edición cambia solo nombres de variables y líneas nuevas sin secretos. |
| Specs `docker-env-file` y `evaluacion-experimental-paper` | Actualización solo de texto (ver "Actualización de specs existentes") | Describen variables que el código ya no leerá. No cambia su comportamiento especificado. |
| `OLLAMA_BASE_URL` en Docker | Se documenta en el README; no se agrega al compose | Ya está documentado `http://host.docker.internal:11434/v1`. |

## Architecture

```mermaid
graph TD
    ENV[Entorno / Backend/.env] --> LLMV[LLM_PROVIDER, LLM_MODEL]
    ENV --> OCRV[OCR_LLM_PROVIDER, OCR_LLM_MODEL]
    ENV --> SHARED[OLLAMA_BASE_URL, claves de API]

    LLMV --> RL[baseline/llm.py<br/>resolver_config_llm]
    SHARED --> RL
    RL --> CL[ClienteLangChain<br/>openai / anthropic / ollama]
    RL --> BM[eval/benchmark.py]

    OCRV --> RO[ocr_mcp/ocr_client.py<br/>resolver_config_ocr]
    SHARED --> RO
    RO --> OC[OcrClient]
    OC --> SRV[ocr_mcp/server.py<br/>_get_client]
    OC --> SVC[api_pruebas/servicios.py<br/>obtener_extractor_ocr]
    OCRV --> CFG[api_pruebas/config.py<br/>cargar_config]
    CFG --> SVC
    BM -->|Config_OCR| RUN[eval/runner.py<br/>correr_arquitectura]
    RUN --> OC
    BM -->|Config_LLM| CL
```

Los dos resolvedores no comparten estado ni leen las mismas variables de proveedor y modelo. `eval/benchmark.py` es el único lugar que resuelve ambas, y cada una solo cuando el sistema seleccionado la necesita.

## Components and Interfaces

### 1. `ocr_mcp/ocr_client.py`

Se elimina `_DEFAULT_MODELS` y la deducción por clave. `resolve_provider` se reemplaza por `resolver_config_ocr`.

```python
PROVEEDORES_SOPORTADOS = ("openai", "anthropic", "ollama")
OLLAMA_OCR_MODELS = ("deepseek-ocr:latest", "glm-ocr:latest")
_OLLAMA_URL_POR_DEFECTO = "http://localhost:11434/v1"
_CLAVES = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


class ConfigOcrError(ValueError):
    """Configuración OCR incompleta o inválida; el mensaje nombra cada variable."""


@dataclass(frozen=True)
class ConfigOcr:
    proveedor: str   # openai | anthropic | ollama (minúsculas)
    modelo: str
    api_key_var: str | None  # None con ollama


def resolver_url_ollama(env: Mapping[str, str]) -> str:
    return (env.get("OLLAMA_BASE_URL") or "").strip() or _OLLAMA_URL_POR_DEFECTO


def resolver_config_ocr(
    env: Mapping[str, str],
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> ConfigOcr:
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
            f"OCR_LLM_PROVIDER inválido: '{proveedor}'. "
            "Use 'openai', 'anthropic' u 'ollama'.")
    if proveedor == "ollama":
        if modelo not in OLLAMA_OCR_MODELS:
            raise ConfigOcrError(
                f"Modelo Ollama no soportado: '{modelo}'. "
                f"Use uno de: {', '.join(OLLAMA_OCR_MODELS)}.")
        return ConfigOcr(proveedor, modelo, None)
    clave = _CLAVES[proveedor]
    if not (api_key or (env.get(clave) or "").strip()):
        raise ConfigOcrError(f"Falta la variable de entorno {clave}")
    return ConfigOcr(proveedor, modelo, clave)
```

Comportamiento de `OcrClient.__init__(model, api_key, temperature, provider)`:

- Llama a `resolver_config_ocr(os.environ, provider, model, api_key)`. Un `provider` explícito no consulta `OCR_LLM_PROVIDER` (Req 2.5). Sin `provider`, solo se lee `OCR_LLM_PROVIDER` (Req 2.6). Nunca se leen `LLM_PROVIDER`, `LLM_MODEL` ni `OCR_MODEL`.
- Con `ollama`: `ChatOpenAI(base_url=resolver_url_ollama(os.environ), api_key=os.environ.get("OLLAMA_API_KEY") or "ollama", ...)`.
- Con `openai` o `anthropic`: la ausencia de clave deja de ser un `WARNING` y pasa a ser `ConfigOcrError` que nombra la variable (Req 3.6). No hay pruebas existentes que construyan `OcrClient` con `__new__` salvo `tests/test_ocr_confianza.py`, que no ejecuta `__init__`.
- `ConfigOcrError` hereda de `ValueError`, por lo que cumple el `ValueError` exigido en los Req 2.4 y 3.2 y sigue siendo un error de creación para los Req 2.1 a 2.3.

### 2. `ocr_mcp/server.py`

```python
def _get_client() -> OcrClient:
    global _client
    if _client is None:
        _client = OcrClient()  # resuelve OCR_LLM_PROVIDER y OCR_LLM_MODEL
    return _client
```

La creación sigue siendo diferida. Si `resolver_config_ocr` falla, `_client` queda en `None` y el error sale de `_get_client` nombrando las variables. No se lee `OCR_MODEL`.

### 3. `api_pruebas/config.py`

```python
@dataclass(frozen=True)
class Config:
    ...
    test_db_allowlist: tuple[Path, ...]
    ocr_provider: str | None
    ocr_model: str | None
    policy: Policy
    ...

# en cargar_config:
ocr_provider=(env.get("OCR_LLM_PROVIDER") or "").strip().lower() or None,
ocr_model=(env.get("OCR_LLM_MODEL") or "").strip() or None,
```

`cargar_config` no falla si faltan las variables OCR, igual que hoy con `OCR_MODEL`: la API arranca y los endpoints que no usan OCR siguen funcionando. El error aparece al crear el extractor.

### 4. `api_pruebas/servicios.py`

```python
_extractor_cache: dict[tuple[str, str], ExtractorOcr] = {}


def obtener_extractor_ocr(config: Config) -> ExtractorOcr:
    proveedor = (config.ocr_provider or "").strip().lower()
    modelo = (config.ocr_model or "").strip()
    faltantes = [n for n, v in (("OCR_LLM_PROVIDER", proveedor),
                                ("OCR_LLM_MODEL", modelo)) if not v]
    if faltantes:
        raise ConfigError("Faltan variables de entorno: " + ", ".join(faltantes))
    clave = (proveedor, modelo)
    with _extractor_lock:
        extractor = _extractor_cache.get(clave)
        if extractor is None:
            from ocr_mcp.ocr_client import OcrClient  # import diferido

            extractor = OcrClient(model=modelo, provider=proveedor).extract
            _extractor_cache[clave] = extractor
        return extractor
```

La comprobación de faltantes ocurre antes de tomar el lock y no cachea nada. Si `OcrClient` lanza (proveedor inválido, modelo Ollama no permitido, clave ausente), no se guarda ninguna entrada. `ConfigError` ya se importa desde `api_pruebas.config`.

### 5. `baseline/llm.py`

```python
PROVEEDORES_LLM = ("openai", "anthropic", "ollama")
_CLAVES_PROVEEDOR = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_OLLAMA_URL_POR_DEFECTO = "http://localhost:11434/v1"  # copia local: baseline no importa ocr_mcp


@dataclass(frozen=True)
class ConfigLlm:
    proveedor: str    # "openai" | "anthropic" | "ollama"
    modelo: str       # LLM_MODEL
    api_key_var: str  # "" con ollama
```

`resolver_config_llm(env)`:

1. Lee `LLM_PROVIDER` (minúsculas, sin espacios) y `LLM_MODEL`. No lee `OCR_MODEL` ni `OCR_LLM_*`.
2. Acumula `faltantes` con `LLM_PROVIDER` y `LLM_MODEL`.
3. Si el proveedor no está en `PROVEEDORES_LLM`, lanza `ConfigLlmError` que nombra `LLM_PROVIDER`, el valor y los tres proveedores, más las faltantes si las hay.
4. Con `openai` o `anthropic`, agrega la clave a `faltantes` si está ausente o vacía.
5. Con `ollama`, acepta cualquier `LLM_MODEL` no vacío y no exige clave (`api_key_var=""`).
6. Si hay `faltantes`, lanza `ConfigLlmError` con todas.

`ClienteLangChain.__init__` agrega la rama `ollama`:

```python
elif config.proveedor == "ollama":
    from langchain_openai import ChatOpenAI  # import diferido

    self._llm = ChatOpenAI(
        model=config.modelo,
        temperature=0 if temperature is None else temperature,
        api_key=api_key or os.environ.get("OLLAMA_API_KEY") or "ollama",
        base_url=resolver_url_ollama(os.environ),
        max_tokens=1024,
    )
```

`_media` e `invocar` no cambian: la rama `else` de `_media` ya produce `image_url`, que es el formato del endpoint compatible con OpenAI. Los parámetros (`max_tokens=1024`, temperatura 0 por defecto) son los mismos que usa con `openai`. Ollama no acepta PDF; no se agrega manejo especial porque el Golden Set usa imágenes.

### 6. `baseline/_comun.py`

Sin cambios de código: llama a `resolver_config_llm(os.environ)` antes de crear la BD, el cliente o el procesador, y su mensaje de error ya nombra las variables. Solo se actualiza el texto de ayuda si menciona `OCR_MODEL`.

### 7. `eval/runner.py`

En `correr_arquitectura`, la construcción de `Config` pasa a:

```python
config = Config(
    ...,
    test_mode=False, test_db_allowlist=(),
    ocr_provider=proveedor, ocr_model=modelo,
    policy=policy, policy_dict=policy_dict, max_upload_bytes=DEFAULT_MAX_BYTES,
)
```

La creación del extractor cuando `extractor_ocr is None` pasa a `OcrClient(model=modelo, provider=proveedor).extract`, que es lo que ya hace. Los parámetros `proveedor` y `modelo` de `correr_arquitectura` representan ahora la `Config_OCR`.

### 8. `eval/benchmark.py`

`ejecutar` resuelve cada configuración solo si se usa, y antes de `_validar_golden_set()` y de crear cualquier archivo:

```python
usa_baseline = any(s in prompts_nombres for s in sistemas)
usa_mcp = "arquitectura_mcp" in sistemas
errores = []
config_llm = config_ocr = None
if usa_baseline:
    try: config_llm = resolver_config_llm(os.environ)
    except ConfigLlmError as exc: errores.append(str(exc))
if usa_mcp:
    try: config_ocr = resolver_config_ocr(os.environ)
    except ConfigOcrError as exc: errores.append(str(exc))
if errores:
    raise ErrorCli("Configuración incompleta: " + " | ".join(errores))
```

Uso posterior:

- `ClienteLangChain(config_llm)` para los baselines.
- `runner.correr_arquitectura(items, particion, proveedor=config_ocr.proveedor, modelo=config_ocr.modelo)` para la arquitectura MCP.
- `construir_resultados(..., proveedor, modelo, ...)` conserva su firma. `proveedor` y `modelo` toman la `Config_LLM` si hay baselines y quedan como cadena vacía si no. La `Config_OCR` se registra en `parametros` como `ocr_proveedor` y `ocr_modelo` cuando se usa la arquitectura MCP. Ningún código ni prueba lee hoy esos campos, así que no hay consumidores que adaptar.

### 9. Documentación y archivos de configuración

- `Backend/README.md` y `README.md` (raíz): reemplazar toda mención de `OCR_MODEL`; documentar las cinco variables, los valores permitidos y la ausencia de valores por defecto; quitar la frase "se detecta por la clave" y la que dice que el baseline rechaza `ollama`; actualizar los ejemplos dotenv y PowerShell; explicar que `OCR_LLM_MODEL` con `ollama` solo admite `glm-ocr:latest` o `deepseek-ocr:latest`, y que `LLM_MODEL` con `ollama` no tiene esa restricción.
- `baseline/README.md`: `Requiere LLM_PROVIDER, LLM_MODEL y la clave del proveedor (ollama no la necesita).`
- `Backend/.env`: renombrar `OCR_MODEL` a `OCR_LLM_MODEL`, agregar `OCR_LLM_PROVIDER` y `LLM_MODEL`. No se transcribe ningún valor secreto en esta spec, en el README ni en las tareas.
- `docker-compose.yml`, `Dockerfile`, `.dockerignore`: sin cambios.

## Data Models

```text
Config_LLM  = { proveedor ∈ {openai, anthropic, ollama}, modelo: str ≠ "", api_key_var: str }
Config_OCR  = { proveedor ∈ {openai, anthropic, ollama}, modelo: str ≠ "", api_key_var: str | None }
              si proveedor = ollama  ⇒ modelo ∈ {glm-ocr:latest, deepseek-ocr:latest}
Config (api_pruebas) += ocr_provider: str | None   (de OCR_LLM_PROVIDER, en minúsculas)
                        ocr_model:    str | None   (de OCR_LLM_MODEL)
Caché de extractores = dict[(proveedor, modelo) → ExtractorOcr]
```

Normalización: el proveedor se compara en minúsculas y sin espacios laterales; el modelo se recorta de espacios laterales y conserva mayúsculas. Un valor con solo espacios se trata como vacío.

## Error Handling

| Condición | Excepción | Mensaje |
|---|---|---|
| `OCR_LLM_PROVIDER` y/o `OCR_LLM_MODEL` ausentes o vacías (OcrClient, servidor) | `ConfigOcrError` (`ValueError`) | `Faltan variables de entorno: OCR_LLM_PROVIDER, OCR_LLM_MODEL` (solo las que faltan) |
| Lo mismo al crear el extractor de `api_pruebas` | `ConfigError` | Mismo texto |
| Proveedor OCR no soportado | `ConfigOcrError` | Nombra `OCR_LLM_PROVIDER`, el valor y los tres proveedores |
| Modelo Ollama OCR no permitido | `ConfigOcrError` | Nombra el modelo y lista los dos permitidos |
| Falta `OPENAI_API_KEY` o `ANTHROPIC_API_KEY` en OCR | `ConfigOcrError` | `Falta la variable de entorno <NOMBRE>` |
| `LLM_PROVIDER` / `LLM_MODEL` / clave faltantes | `ConfigLlmError` | `Faltan variables de entorno: ...` con cada una |
| Proveedor LLM no soportado | `ConfigLlmError` | Nombra `LLM_PROVIDER`, el valor y los tres proveedores |
| Benchmark con configuración incompleta | `ErrorCli` | `Configuración incompleta: ...` con todas las variables faltantes de los sistemas seleccionados |

Los mensajes nunca incluyen el valor de una clave, solo su nombre. Con la configuración incompleta no se crea BD temporal, directorio de trazas ni archivo de resultados.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Independencia entre Config_LLM y Config_OCR

*For any* entorno con valores arbitrarios en `LLM_PROVIDER`, `LLM_MODEL`, `OCR_MODEL`, `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`, `resolver_config_ocr` devuelve un resultado que depende solo de `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`, y `resolver_config_llm` devuelve un resultado que depende solo de `LLM_PROVIDER` y `LLM_MODEL`. Cambiar cualquiera de las demás variables no altera el resultado ni el error.

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 2.6, 4.1, 4.2, 6.6, 7.4**

### Property 2: Variables OCR faltantes se nombran y no se deducen por la clave

*For any* entorno al que le falte (ausente, vacía o solo espacios) cualquier subconjunto no vacío de `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL`, con cualquier combinación de `OPENAI_API_KEY` y `ANTHROPIC_API_KEY` presentes, `resolver_config_ocr` falla con un error que nombra exactamente las variables faltantes, y `obtener_extractor_ocr` falla igual sin crear ni cachear un extractor.

**Validates: Requirements 2.1, 2.2, 2.3, 2.7, 6.4**

### Property 3: Proveedor no soportado se rechaza con un mensaje completo

*For any* cadena no vacía que, tras recortar espacios y pasar a minúsculas, no sea `openai`, `anthropic` ni `ollama`, `resolver_config_ocr` lanza un `ValueError` que nombra `OCR_LLM_PROVIDER`, el valor recibido y los tres proveedores, y `resolver_config_llm` lanza `ConfigLlmError` que nombra `LLM_PROVIDER`, el valor recibido y los tres proveedores.

**Validates: Requirements 2.4, 4.4**

### Property 4: Un proveedor explícito prevalece sobre el entorno

*For any* proveedor soportado pasado como argumento y *for any* valor de `OCR_LLM_PROVIDER` en el entorno (incluso ausente o inválido), `resolver_config_ocr` devuelve el proveedor del argumento.

**Validates: Requirements 2.5**

### Property 5: Ollama restringe los modelos OCR y no los del LLM general

*For any* cadena de modelo no vacía, `resolver_config_ocr` con proveedor `ollama` tiene éxito si y solo si el modelo es `glm-ocr:latest` o `deepseek-ocr:latest`, y en caso contrario lanza un `ValueError` que nombra el modelo y lista los dos permitidos. En cambio, `resolver_config_llm` con `LLM_PROVIDER=ollama` acepta *any* `LLM_MODEL` no vacío sin exigir clave de API.

**Validates: Requirements 3.1, 3.2, 4.6**

### Property 6: Proveedores en la nube aceptan cualquier modelo y exigen su clave

*For any* proveedor en `{openai, anthropic}` y *for any* modelo no vacío, `resolver_config_ocr` y `resolver_config_llm` tienen éxito cuando la clave del proveedor está presente y no vacía, y fallan nombrando esa variable cuando está ausente o vacía.

**Validates: Requirements 3.5, 3.6, 4.5**

### Property 7: Variables LLM faltantes se nombran todas

*For any* entorno al que le falte cualquier subconjunto de `LLM_PROVIDER`, `LLM_MODEL` y la clave del proveedor seleccionado, `resolver_config_llm` lanza `ConfigLlmError` cuyo mensaje contiene el nombre de cada variable faltante.

**Validates: Requirements 4.3**

### Property 8: Resolución de la URL de Ollama

*For any* valor de `OLLAMA_BASE_URL`, la función de resolución de URL de `ocr_mcp/ocr_client.py` y la de `baseline/llm.py` devuelven el valor recortado cuando no es vacío y `http://localhost:11434/v1` cuando está ausente, vacío o con solo espacios. Ambas devuelven el mismo resultado para el mismo entorno.

**Validates: Requirements 3.3, 3.4, 5.2, 5.3**

### Property 9: Carga de la configuración de api_pruebas

*For any* entorno con valores arbitrarios en `OCR_LLM_PROVIDER`, `OCR_LLM_MODEL` y `OCR_MODEL`, `cargar_config` produce `ocr_provider` igual al proveedor normalizado (o `None` si está vacío) y `ocr_model` igual al modelo recortado (o `None` si está vacío), sin influencia de `OCR_MODEL`.

**Validates: Requirements 1.4, 6.1**

### Property 10: Un extractor por combinación de proveedor y modelo

*For any* secuencia de `Config` con pares `(ocr_provider, ocr_model)` válidos, `obtener_extractor_ocr` construye exactamente un `OcrClient` por cada par distinto (el proveedor comparado sin distinguir mayúsculas), devuelve el mismo extractor para pares repetidos, y le pasa a `OcrClient` el proveedor y el modelo del par.

**Validates: Requirements 6.2, 6.3**

### Property 11: El benchmark valida la configuración antes de procesar

*For any* entorno incompleto y *for any* selección de sistemas, `eval.benchmark.ejecutar` termina con `ErrorCli` que nombra cada variable faltante de las configuraciones que esos sistemas requieren (`Config_LLM` si hay algún baseline, `Config_OCR` si está `arquitectura_mcp`), y no crea BD temporal, directorio de trazas ni archivo de resultados.

**Validates: Requirements 4.7, 6.7**

## Testing Strategy

Los resolvedores son funciones puras sobre un `Mapping`, así que las propiedades se prueban con Hypothesis (ya está en `requirements.txt`), mínimo 100 iteraciones y sin red. Cada prueba lleva la etiqueta `**Feature: separate-ocr-llm-provider, Property N: <título>**`.

### Pruebas basadas en propiedades

| Propiedad | Archivo | Notas |
|---|---|---|
| 1, 2, 3, 4, 5, 6, 8 | `tests/test_config_ocr.py` (nuevo) | Llaman a `resolver_config_ocr` y a `resolver_config_llm` con diccionarios. No construyen clientes de LangChain. |
| 7 | `tests/test_baselines.py` | Se adapta la prueba existente: `OCR_MODEL` pasa a `LLM_MODEL` y se agrega `ollama` a los proveedores generados (sin clave exigida). |
| 9 | `tests/test_config_ocr.py` | `cargar_config(env)` con un `Mapping` que incluye `MCP_USER_ID`. No toca `os.environ`. |
| 10 | `tests/test_extractor_cache.py` (nuevo) | Se parchea `ocr_mcp.ocr_client.OcrClient` con un doble que cuenta construcciones y se vacía `_extractor_cache` antes de cada ejemplo. |
| 11 | `tests/test_benchmark_config.py` (nuevo) | Se parchea `runner` y `ClienteLangChain` con dobles, y se usa un directorio temporal para verificar que no se escribe nada. |

### Pruebas de ejemplo y de humo

- Servidor OCR (Req 2.1 a 2.3): con `_client = None` y el entorno parcheado, `_get_client()` lanza el error que nombra las variables y deja `_client` en `None`.
- Ollama en el baseline (Req 5.1, 5.4): se parchea `langchain_openai.ChatOpenAI`, se comprueba `base_url`, `model` y `max_tokens=1024`, y que `invocar` devuelve `RespuestaLlm` con un LLM doble.
- Regresión (Req 5.5): las pruebas existentes de `openai` y `anthropic` siguen pasando.
- Config del runner (Req 6.5): `correr_arquitectura` con un extractor doble construye `Config` con `ocr_provider` y `ocr_model` sin error.
- Documentación (Req 7.5, 7.6): una prueba comprueba que el README del Backend nombra las cinco variables y que `OCR_MODEL` no aparece en `ocr_mcp`, `api_pruebas`, `baseline`, `eval` ni en los README, salvo en pruebas que verifican que se ignora.
- Secretos (Req 7.7): si `Backend/.env` existe, ningún valor no vacío de variables `*_API_KEY` aparece en `.kiro/specs/separate-ocr-llm-provider/` ni en los README. La prueba no imprime los valores.

### Pruebas que deben actualizarse

`tests/test_baselines.py` (nombres de variables) y cualquier prueba que construya `Config` de `api_pruebas` con `ocr_model=` sin `ocr_provider=`. La búsqueda en `tests/` no encontró otras construcciones de `Config` con ese campo.

## Actualización de specs existentes (solo texto)

No cambia ningún comportamiento especificado en ellas.

| Archivo | Cambio |
|---|---|
| `docker-env-file/design.md` | Línea 7: `OCR_MODEL` por `OCR_LLM_MODEL` y agregar `OCR_LLM_PROVIDER`. Tabla de variables (líneas 31 y 32): `LLM_PROVIDER` y `LLM_MODEL` se leen en `baseline/llm.py` y `eval/benchmark.py`; `OCR_LLM_PROVIDER` y `OCR_LLM_MODEL` en `ocr_mcp/ocr_client.py`, `ocr_mcp/server.py` y `api_pruebas/config.py`. Línea 61: lista de variables que llegan por `env_file`. Bloque de ejemplo de `.env.example` (líneas 72 a 77): reemplazar el proveedor opcional y `OCR_MODEL` por las cuatro variables nuevas sin valores secretos. Línea 175: lista mínima de `.env.example`. |
| `evaluacion-experimental-paper/requirements.md` | Línea 15: `LLM_PROVIDER` y `OCR_MODEL` por `LLM_PROVIDER`/`LLM_MODEL` y `OCR_LLM_PROVIDER`/`OCR_LLM_MODEL`. Req 9.2 (línea 196): el Baseline_Naive usa `LLM_PROVIDER`, `LLM_MODEL` y la clave del proveedor. Req 9.10 (línea 204): `OCR_MODEL` por `LLM_MODEL`. |
| `evaluacion-experimental-paper/design.md` | Línea 505 (comentario `# OCR_MODEL`), línea 511 (docstring de `resolver_config_llm`) y Property 17 (línea 990): `OCR_MODEL` por `LLM_MODEL`. |
| `evaluacion-experimental-paper/tasks.md` | Línea 157 (tarea 9.2): `OCR_MODEL` por `LLM_MODEL`. |

## Security Considerations

- Los mensajes de error y los logs nombran variables, nunca valores de claves. `ClienteLangChain` y `OcrClient` siguen imprimiendo solo proveedor y modelo.
- `Backend/.env` sigue ignorado por git y por `.dockerignore`. Esta spec, el README y las pruebas no contienen valores de claves.
- `OLLAMA_API_KEY` es opcional y solo aplica a Ollama; no se exige ni se registra.
- Quitar la deducción del proveedor por la clave evita que una clave presente por casualidad envíe imágenes de facturas a un proveedor no elegido.

## Dependencies

Sin dependencias nuevas. Ollama se usa con `langchain-openai` contra su endpoint compatible, igual que hoy en `ocr_mcp`.

## Fuera de alcance

- Crear `Backend/.env.example` o cambiar `docker-compose.yml`, `Dockerfile` y `.dockerignore`.
- Soporte de PDF con Ollama.
- Agregar modelos Ollama distintos a `glm-ocr:latest` y `deepseek-ocr:latest` a la `Config_OCR`.
- Mantener compatibilidad con `OCR_MODEL`: la variable se ignora y no hay migración automática.
