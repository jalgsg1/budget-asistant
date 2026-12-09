"""
Pruebas del paquete compartido ``llm_factory`` (registro de proveedores y URL base por rol).

Property 1: Per-role base URL lookup order
**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.6, 6.3, 7.1**

Property 2: Legacy resolvers delegate to the factory
**Validates: Requirements 2.7**

Property 3: Registered providers dispatch case-insensitively
**Validates: Requirements 1.2, 1.4, 1.5, 7.2**

Property 4: Unregistered providers are rejected with the registered list
**Validates: Requirements 1.3, 7.2**

Property 5: Per-role, per-provider model parameters are preserved
**Validates: Requirements 2.5, 3.2, 3.3, 3.4, 3.5, 3.6, 4.2, 4.3, 4.4, 4.5**

Property 6: OCR Ollama model list stays closed
**Validates: Requirements 4.6**

Ejemplos y pruebas de humo: registro por defecto, proveedor de prueba, errores
de entrada, aislamiento de importaciones, anotaciones de tipo y silencio en stdout.
**Validates: Requirements 1.1, 1.6, 1.7, 1.8, 1.9, 3.8, 7.3, 7.4**

Cableado y regresión: rol pedido a la fábrica por cada creador, ``ModeloChatLangChain``,
ruta de llamada OCR con Ollama, argumentos explícitos de ``OcrClient`` y textos de error
de configuración.
**Validates: Requirements 3.1, 3.7, 3.9, 4.1, 4.7, 4.8, 4.9, 7.4**

Sin red ni LLM: ``resolver_url_base`` es una función pura que recibe el entorno
como un ``dict``; los constructores registrados en las pruebas son dobles que
devuelven un centinela, así que no se crea ningún modelo de chat real.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import io
import json
import os
import string
import subprocess
import sys
import unittest
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

from hypothesis import given, settings
from hypothesis import strategies as st

import baseline.llm as baseline_llm
import llm_factory.fabrica as fabrica
import ocr_mcp.ocr_client as ocr_client
from llm_factory import (
    ROL_GENERAL,
    ROL_OCR,
    ROLES,
    URL_OLLAMA_POR_DEFECTO,
    ParametrosModelo,
    crear_modelo,
    proveedores_registrados,
    registrar_proveedor,
    resolver_url_base,
)
from tests._sin_red import SinRedTestCase

# ---------------------------------------------------------------------------
# Estrategias compartidas (reutilizadas por la Property 2)
# ---------------------------------------------------------------------------

VARIABLES_URL: tuple[str, ...] = ("LLM_BASE_URL", "OCR_LLM_BASE_URL", "OLLAMA_BASE_URL")
_VARIABLE_DEL_ROL: dict[str, str] = {ROL_GENERAL: "LLM_BASE_URL", ROL_OCR: "OCR_LLM_BASE_URL"}

ROL = st.sampled_from(ROLES)

_ESPACIOS = st.text(alphabet=" \t\n\r\x0b\x0c\u00a0\u2003", min_size=1, max_size=4)
_NUCLEO = (
    st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=30)
    .map(str.strip)
    .filter(bool)
)
_TEXTO_CON_RELLENO = st.builds(
    lambda izq, nucleo, der: izq + nucleo + der,
    st.one_of(st.just(""), _ESPACIOS),
    _NUCLEO,
    st.one_of(st.just(""), _ESPACIOS),
)

# ``None`` significa que la variable no está en el entorno.
VALOR_URL = st.one_of(st.none(), st.just(""), _ESPACIOS, _TEXTO_CON_RELLENO)


@st.composite
def entornos_url(draw: st.DrawFn) -> dict[str, str]:
    """Entorno con cada variable de URL ausente, vacía, solo espacios o texto con relleno."""
    env: dict[str, str] = {}
    for variable in VARIABLES_URL:
        valor = draw(VALOR_URL)
        if valor is not None:
            env[variable] = valor
    return env


ENTORNO_URL = entornos_url()


def _url_esperada(rol: str, env: Mapping[str, str]) -> str:
    """Implementación de referencia: variable del rol, luego OLLAMA_BASE_URL, luego el local."""
    del_rol = env.get(_VARIABLE_DEL_ROL[rol], "").strip()
    if del_rol:
        return del_rol
    compartida = env.get("OLLAMA_BASE_URL", "").strip()
    if compartida:
        return compartida
    return URL_OLLAMA_POR_DEFECTO


# ---------------------------------------------------------------------------
# Property 1
# ---------------------------------------------------------------------------


class TestUrlBasePorRol(SinRedTestCase):
    @settings(max_examples=100)
    @given(rol=ROL, env=ENTORNO_URL, otro_valor=VALOR_URL)
    def test_orden_de_busqueda_por_rol(self, rol: str, env: dict[str, str], otro_valor: str | None) -> None:
        """Feature: llm-model-factory, Property 1: Per-role base URL lookup order"""
        resultado = resolver_url_base(rol, env)
        self.assertEqual(resultado, _url_esperada(rol, env))

        # La variable del otro rol no influye en el resultado.
        otra_variable = _VARIABLE_DEL_ROL[ROL_OCR if rol == ROL_GENERAL else ROL_GENERAL]
        env_variado = {k: v for k, v in env.items() if k != otra_variable}
        if otro_valor is not None:
            env_variado[otra_variable] = otro_valor
        self.assertEqual(resolver_url_base(rol, env_variado), resultado)


# ---------------------------------------------------------------------------
# Property 2
# ---------------------------------------------------------------------------


class TestResolvedoresHeredadosDelegan(SinRedTestCase):
    @settings(max_examples=100)
    @given(env=ENTORNO_URL)
    def test_resolvedores_heredados_delegan_en_la_fabrica(self, env: dict[str, str]) -> None:
        """Feature: llm-model-factory, Property 2: Legacy resolvers delegate to the factory"""
        self.assertEqual(
            baseline_llm.resolver_url_ollama(env), resolver_url_base(ROL_GENERAL, env)
        )
        self.assertEqual(ocr_client.resolver_url_ollama(env), resolver_url_base(ROL_OCR, env))


# ---------------------------------------------------------------------------
# Property 3
# ---------------------------------------------------------------------------

# Solo ASCII sin espacios: ``lower()``/``upper()`` conservan la longitud y toda
# variante de mayúsculas normaliza a la misma clave (evita casos como 'ß' o 'İ').
_ALFABETO_NOMBRE = string.ascii_letters + string.digits + "-_.:/"
NOMBRE_PROVEEDOR = st.text(alphabet=_ALFABETO_NOMBRE, min_size=1, max_size=20)
_RELLENO = st.one_of(st.just(""), _ESPACIOS)


def _con_relleno(izq: str, nucleo: str, der: str) -> str:
    return izq + nucleo + der


@st.composite
def variantes_de(draw: st.DrawFn, nombre: str) -> str:
    """Variante de ``nombre`` con otras mayúsculas por carácter y espacios alrededor."""
    invertir = draw(st.lists(st.booleans(), min_size=len(nombre), max_size=len(nombre)))
    nucleo = "".join(c.swapcase() if inv else c for c, inv in zip(nombre, invertir))
    return _con_relleno(draw(_RELLENO), nucleo, draw(_RELLENO))


@st.composite
def nombre_y_variantes(draw: st.DrawFn) -> tuple[str, list[str]]:
    """Nombre a registrar (con posible relleno) y variantes de mayúsculas/espacios."""
    nombre = draw(NOMBRE_PROVEEDOR)
    registrado = _con_relleno(draw(_RELLENO), nombre, draw(_RELLENO))
    variantes = draw(st.lists(variantes_de(nombre), min_size=1, max_size=4))
    variantes += [nombre.lower(), nombre.upper(), f"  {nombre.upper()}\t"]
    return registrado, variantes


PARAMETROS_MODELO = st.builds(
    ParametrosModelo,
    rol=ROL,
    modelo=st.text(max_size=20),
    env=ENTORNO_URL,
    api_key=st.one_of(st.none(), st.text(max_size=10)),
    temperature=st.one_of(st.none(), st.floats(min_value=0, max_value=2, allow_nan=False)),
    max_tokens=st.integers(min_value=1, max_value=4096),
    timeout=st.one_of(st.none(), st.floats(min_value=1, max_value=900, allow_nan=False)),
    max_retries=st.one_of(st.none(), st.integers(min_value=0, max_value=5)),
)


class TestDespachoSinDistinguirMayusculas(SinRedTestCase):
    @settings(max_examples=100)
    @given(nombres=nombre_y_variantes(), params=PARAMETROS_MODELO)
    def test_proveedor_registrado_se_despacha_sin_distinguir_mayusculas(
        self, nombres: tuple[str, list[str]], params: ParametrosModelo
    ) -> None:
        """Feature: llm-model-factory, Property 3: Registered providers dispatch case-insensitively"""
        registrado, variantes = nombres
        registro_antes = proveedores_registrados()

        with mock.patch.dict(fabrica._REGISTRO):
            centinela = object()
            doble = mock.MagicMock(return_value=centinela)
            registrar_proveedor(registrado, doble)

            for variante in variantes:
                self.assertEqual(fabrica._normalizar(variante), fabrica._normalizar(registrado))
                doble.reset_mock()

                resultado = crear_modelo(variante, params)

                self.assertIs(resultado, centinela)
                doble.assert_called_once_with(params)
                self.assertIs(doble.call_args.args[0], params)

        # El registro se restaura tras cada ejemplo.
        self.assertEqual(proveedores_registrados(), registro_antes)


# ---------------------------------------------------------------------------
# Property 4
# ---------------------------------------------------------------------------

# Nombres casi válidos (prefijos, sufijos, mayúsculas y relleno alrededor de los
# registrados) para que el generador no se limite a texto aleatorio lejano.
@st.composite
def casi_registrados(draw: st.DrawFn) -> str:
    """Nombre registrado con otras mayúsculas, un sufijo extra y relleno alrededor."""
    base = draw(st.sampled_from(proveedores_registrados()))
    base = draw(variantes_de(base)).strip()
    extra = draw(st.text(alphabet=_ALFABETO_NOMBRE + " ", min_size=1, max_size=5))
    antes = draw(st.booleans())
    nucleo = extra + base if antes else base + extra
    return _con_relleno(draw(_RELLENO), nucleo, draw(_RELLENO))


def _no_registrado(nombre: str) -> bool:
    return fabrica._normalizar(nombre) not in fabrica._REGISTRO


NOMBRE_NO_REGISTRADO = st.one_of(
    st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=30),
    casi_registrados(),
).filter(_no_registrado)


class TestProveedorNoRegistrado(SinRedTestCase):
    @settings(max_examples=100)
    @given(nombre=NOMBRE_NO_REGISTRADO, params=PARAMETROS_MODELO)
    def test_proveedor_no_registrado_lanza_value_error_con_la_lista(
        self, nombre: str, params: ParametrosModelo
    ) -> None:
        """Feature: llm-model-factory, Property 4: Unregistered providers are rejected with the registered list"""
        registro_antes = proveedores_registrados()

        with mock.patch.dict(fabrica._REGISTRO):
            dobles: dict[str, mock.MagicMock] = {}
            for clave in list(fabrica._REGISTRO):
                dobles[clave] = mock.MagicMock(name=f"constructor_{clave}")
                fabrica._REGISTRO[clave] = dobles[clave]

            with self.assertRaises(ValueError) as contexto:
                crear_modelo(nombre, params)

            mensaje = str(contexto.exception)
            self.assertIn(nombre.strip(), mensaje)
            for registrado in proveedores_registrados():
                self.assertIn(registrado, mensaje)
            for doble in dobles.values():
                doble.assert_not_called()

        # Los constructores reales vuelven al registro tras cada ejemplo.
        self.assertEqual(proveedores_registrados(), registro_antes)
        self.assertIs(fabrica._REGISTRO["openai"], fabrica._construir_openai)


# ---------------------------------------------------------------------------
# Property 5
# ---------------------------------------------------------------------------

PROVEEDORES_BASE: tuple[str, ...] = ("openai", "anthropic", "ollama")
_CLAVE_DEL_PROVEEDOR: dict[str, str] = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_VARIABLES_OPCIONALES: tuple[str, ...] = ("OLLAMA_API_KEY",) + VARIABLES_URL

# ``os.environ`` rechaza el carácter nulo (y en Windows los sustitutos), así que
# los valores que van al entorno excluyen las categorías Cs y Cc.
_NUCLEO_ENV = (
    st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=1, max_size=30)
    .map(str.strip)
    .filter(bool)
)
_TEXTO_ENV_CON_RELLENO = st.builds(_con_relleno, _RELLENO, _NUCLEO_ENV, _RELLENO)
VALOR_ENV = st.one_of(st.none(), st.just(""), _ESPACIOS, _TEXTO_ENV_CON_RELLENO)
TIMEOUT_NUMERICO = st.one_of(
    st.none(),
    st.integers(min_value=1, max_value=3600).map(str),
    st.floats(min_value=0.5, max_value=3600, allow_nan=False, allow_infinity=False).map(repr),
)
TEMPERATURA = st.one_of(st.none(), st.floats(min_value=0, max_value=2, allow_nan=False))


@dataclass(frozen=True)
class CasoCreacion:
    rol: str
    proveedor: str
    modelo: str  # tal como se entrega al creador
    temperature: float | None
    max_tokens: int | None  # solo rol general; None: no se pasa el argumento
    env: dict[str, str] = field(default_factory=dict)


@st.composite
def casos_de_creacion(draw: st.DrawFn) -> CasoCreacion:
    """Rol, proveedor, modelo aceptado por el resolvedor del rol y entorno opcional."""
    rol = draw(ROL)
    proveedor = draw(st.sampled_from(PROVEEDORES_BASE))
    env: dict[str, str] = {}
    for variable in _VARIABLES_OPCIONALES:
        valor = draw(VALOR_ENV)
        if valor is not None:
            env[variable] = valor
    timeout = draw(TIMEOUT_NUMERICO)
    if timeout is not None:
        env["OLLAMA_TIMEOUT"] = timeout
    if proveedor in _CLAVE_DEL_PROVEEDOR:
        env[_CLAVE_DEL_PROVEEDOR[proveedor]] = draw(_TEXTO_ENV_CON_RELLENO)

    if rol == ROL_GENERAL:
        # ``ConfigLlm`` se construye directamente: el modelo ya viene sin relleno.
        modelo = draw(_NUCLEO_ENV)
        max_tokens = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=8192)))
    else:
        # ``resolver_config_ocr`` recorta el modelo; con Ollama la lista es cerrada.
        nucleo = (
            draw(st.sampled_from(ocr_client.OLLAMA_OCR_MODELS))
            if proveedor == "ollama"
            else draw(_NUCLEO_ENV)
        )
        modelo = _con_relleno(draw(_RELLENO), nucleo, draw(_RELLENO))
        max_tokens = None
    return CasoCreacion(rol, proveedor, modelo, draw(TEMPERATURA), max_tokens, env)


def _kwargs_esperados(caso: CasoCreacion) -> dict[str, Any]:
    """Tabla de la Property 5 escrita a partir del caso, sin pasar por la fábrica."""
    es_ocr = caso.rol == ROL_OCR
    env = caso.env
    esperado: dict[str, Any] = {"model": caso.modelo.strip() if es_ocr else caso.modelo}

    if caso.proveedor != "anthropic":
        esperado["temperature"] = 0 if caso.temperature is None else caso.temperature
    elif caso.temperature is not None:
        esperado["temperature"] = caso.temperature

    if caso.proveedor == "ollama":
        esperado["base_url"] = _url_esperada(caso.rol, env)
        esperado["api_key"] = (env.get("OLLAMA_API_KEY") or "").strip() or "ollama"
    else:
        clave = env[_CLAVE_DEL_PROVEEDOR[caso.proveedor]]
        # OcrClient recorta la clave; crear_modelo_chat la pasa tal como está en el entorno.
        esperado["api_key"] = clave.strip() if es_ocr else clave

    if es_ocr:
        esperado["max_tokens"] = 512 if caso.proveedor == "ollama" else 1024
    else:
        esperado["max_tokens"] = 1024 if caso.max_tokens is None else caso.max_tokens

    if es_ocr and caso.proveedor == "ollama":
        esperado["timeout"] = float(env.get("OLLAMA_TIMEOUT", "900"))
        esperado["max_retries"] = 0
    return esperado


def _crear_por_rol(caso: CasoCreacion) -> Any:
    """Crea el modelo con el creador público del rol (el entorno ya está parcheado)."""
    if caso.rol == ROL_GENERAL:
        config = baseline_llm.ConfigLlm(
            proveedor=caso.proveedor,
            modelo=caso.modelo,
            api_key_var=_CLAVE_DEL_PROVEEDOR.get(caso.proveedor, ""),
        )
        extra: dict[str, Any] = {} if caso.max_tokens is None else {"max_tokens": caso.max_tokens}
        return baseline_llm.crear_modelo_chat(config, temperature=caso.temperature, **extra)
    # OcrClient escribe un mensaje de inicio en stderr; se descarta para no ensuciar la salida.
    with contextlib.redirect_stderr(io.StringIO()):
        cliente = ocr_client.OcrClient(
            provider=caso.proveedor, model=caso.modelo, temperature=caso.temperature
        )
    return cliente._llm


class TestParametrosPorRolYProveedor(SinRedTestCase):
    # deadline=None: el primer ejemplo importa langchain dentro del parche.
    @settings(max_examples=100, deadline=None)
    @given(caso=casos_de_creacion())
    def test_parametros_del_modelo_por_rol_y_proveedor(self, caso: CasoCreacion) -> None:
        """Feature: llm-model-factory, Property 5: Per-role, per-provider model parameters are preserved"""
        # Las clases se parchean antes de vaciar el entorno para que la importación
        # de langchain ocurra con el entorno real.
        with (
            mock.patch("langchain_openai.ChatOpenAI", new_callable=mock.MagicMock) as chat_openai,
            mock.patch(
                "langchain_anthropic.ChatAnthropic", new_callable=mock.MagicMock
            ) as chat_anthropic,
        ):
            with mock.patch.dict(os.environ, caso.env, clear=True):
                modelo_creado = _crear_por_rol(caso)

        usada, no_usada = (
            (chat_anthropic, chat_openai)
            if caso.proveedor == "anthropic"
            else (chat_openai, chat_anthropic)
        )
        usada.assert_called_once()
        no_usada.assert_not_called()
        self.assertIs(modelo_creado, usada.return_value)
        self.assertEqual(usada.call_args.args, ())
        self.assertEqual(usada.call_args.kwargs, _kwargs_esperados(caso))


# ---------------------------------------------------------------------------
# Property 6
# ---------------------------------------------------------------------------

# ``resolver_config_ocr`` solo recorta el modelo (``strip()``, sin ``lower()``), así
# que las variantes de mayúsculas de un modelo válido también deben rechazarse.
@st.composite
def casi_modelos_ocr(draw: st.DrawFn) -> str:
    """Modelo OCR válido con otras mayúsculas o un prefijo/sufijo extra, y relleno."""
    base = draw(variantes_de(draw(st.sampled_from(ocr_client.OLLAMA_OCR_MODELS)))).strip()
    extra = draw(st.text(alphabet=_ALFABETO_NOMBRE + " ", max_size=5))
    nucleo = extra + base if draw(st.booleans()) else base + extra
    return _con_relleno(draw(_RELLENO), nucleo, draw(_RELLENO))


def _modelo_no_soportado(modelo: str) -> bool:
    recortado = modelo.strip()
    return bool(recortado) and recortado not in ocr_client.OLLAMA_OCR_MODELS


MODELO_NO_SOPORTADO = st.one_of(
    st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=30),
    casi_modelos_ocr(),
).filter(_modelo_no_soportado)


class TestListaCerradaDeModelosOllamaOcr(SinRedTestCase):
    @settings(max_examples=100)
    @given(
        modelo=MODELO_NO_SOPORTADO,
        api_key=st.one_of(st.none(), st.text(max_size=10)),
    )
    def test_modelo_fuera_de_la_lista_se_rechaza(self, modelo: str, api_key: str | None) -> None:
        """Feature: llm-model-factory, Property 6: OCR Ollama model list stays closed"""
        with self.assertRaises(ocr_client.ConfigOcrError) as contexto:
            ocr_client.resolver_config_ocr({}, "ollama", modelo, api_key)

        self.assertEqual(
            str(contexto.exception),
            f"Modelo Ollama no soportado: '{modelo.strip()}'. "
            "Use uno de: deepseek-ocr:latest, glm-ocr:latest.",
        )


# ---------------------------------------------------------------------------
# Ejemplos y pruebas de humo (Req. 1.1, 1.6, 1.7, 1.8, 1.9, 3.8, 7.3, 7.4)
# ---------------------------------------------------------------------------

RAIZ: Path = Path(__file__).resolve().parent.parent
_PAQUETES_PROHIBIDOS: tuple[str, ...] = ("ocr_mcp", "finanzas_mcp")
_MODULOS_LANGCHAIN: tuple[str, ...] = ("langchain_openai", "langchain_anthropic")


def _params(rol: str = ROL_GENERAL) -> ParametrosModelo:
    return ParametrosModelo(rol=rol, modelo="modelo-de-prueba", env={})


def _modulos_importados(ruta: Path) -> list[str]:
    """Nombres de módulo de cada ``import``/``from`` (absolutos) del archivo."""
    arbol = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
    nombres: list[str] = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.extend(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            nombres.append(nodo.module)
    return nombres


def _es_prohibido(modulo: str) -> bool:
    return any(modulo == p or modulo.startswith(p + ".") for p in _PAQUETES_PROHIBIDOS)


class TestRegistroPorDefecto(SinRedTestCase):
    def test_registro_por_defecto_contiene_los_tres_proveedores(self) -> None:
        self.assertEqual(proveedores_registrados(), ("openai", "anthropic", "ollama"))


class TestRegistrarProveedorDePrueba(SinRedTestCase):
    def test_proveedor_nuevo_se_obtiene_sin_tocar_los_creadores(self) -> None:
        """Req. 7.3: un proveedor nuevo se agrega solo con ``registrar_proveedor``."""
        modelo_falso = object()
        recibidos: list[ParametrosModelo] = []

        def construir_falso(params: ParametrosModelo) -> object:
            recibidos.append(params)
            return modelo_falso

        params = _params(ROL_OCR)
        with mock.patch.dict(fabrica._REGISTRO):
            registrar_proveedor("proveedor-de-prueba", construir_falso)
            self.assertIn("proveedor-de-prueba", proveedores_registrados())

            self.assertIs(crear_modelo("proveedor-de-prueba", params), modelo_falso)
            self.assertEqual(recibidos, [params])

        self.assertEqual(proveedores_registrados(), ("openai", "anthropic", "ollama"))


class TestErroresDeEntrada(SinRedTestCase):
    def test_rol_desconocido_en_resolver_url_base(self) -> None:
        with self.assertRaises(ValueError) as contexto:
            resolver_url_base("embeddings", {})
        self.assertIn("embeddings", str(contexto.exception))

    def test_rol_desconocido_en_crear_modelo(self) -> None:
        with mock.patch.dict(fabrica._REGISTRO):
            doble = mock.MagicMock()
            registrar_proveedor("openai", doble)
            with self.assertRaises(ValueError) as contexto:
                crear_modelo("openai", _params("embeddings"))
            doble.assert_not_called()
        self.assertIn("embeddings", str(contexto.exception))

    def test_nombre_vacio_en_registrar_proveedor(self) -> None:
        for nombre in ("", "   ", "\t\n"):
            with self.subTest(nombre=nombre), mock.patch.dict(fabrica._REGISTRO):
                with self.assertRaises(ValueError):
                    registrar_proveedor(nombre, mock.MagicMock())
                self.assertEqual(proveedores_registrados(), ("openai", "anthropic", "ollama"))


class TestAislamientoDeImportaciones(SinRedTestCase):
    def test_importar_llm_factory_no_carga_langchain(self) -> None:
        """Req. 1.6: en un proceso limpio, ``import llm_factory`` no carga langchain."""
        codigo = (
            "import json, sys\n"
            "import llm_factory\n"
            f"prefijos = {_MODULOS_LANGCHAIN!r}\n"
            "cargados = sorted(m for m in sys.modules\n"
            "                  if any(m == p or m.startswith(p + '.') for p in prefijos))\n"
            "print(json.dumps(cargados))\n"
        )
        resultado = subprocess.run(
            [sys.executable, "-c", codigo],
            cwd=RAIZ,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(json.loads(resultado.stdout), [])

    def test_sin_importaciones_de_ocr_mcp_ni_finanzas_mcp(self) -> None:
        """Req. 1.7 y 3.8: ni ``llm_factory`` ni ``baseline/llm.py`` importan los servidores."""
        archivos = sorted((RAIZ / "llm_factory").glob("*.py")) + [RAIZ / "baseline" / "llm.py"]
        self.assertTrue(any(a.name == "fabrica.py" for a in archivos))
        for archivo in archivos:
            with self.subTest(archivo=archivo.relative_to(RAIZ).as_posix()):
                prohibidos = [m for m in _modulos_importados(archivo) if _es_prohibido(m)]
                self.assertEqual(prohibidos, [])


class TestAnotacionesDeTipo(SinRedTestCase):
    def test_funciones_publicas_anotan_parametros_y_retorno(self) -> None:
        """Req. 1.8: cada función pública de ``fabrica`` anota parámetros y retorno."""
        funciones = [
            (nombre, funcion)
            for nombre, funcion in inspect.getmembers(fabrica, inspect.isfunction)
            if not nombre.startswith("_") and funcion.__module__ == fabrica.__name__
        ]
        self.assertEqual(
            {nombre for nombre, _ in funciones},
            {"resolver_url_base", "registrar_proveedor", "proveedores_registrados", "crear_modelo"},
        )
        for nombre, funcion in funciones:
            with self.subTest(funcion=nombre):
                anotaciones = inspect.get_annotations(funcion, eval_str=True)
                esperadas = set(inspect.signature(funcion).parameters) | {"return"}
                self.assertEqual(esperadas - set(anotaciones), set())


class TestSilencioEnStdout(SinRedTestCase):
    def test_crear_modelo_no_escribe_en_stdout(self) -> None:
        """Req. 1.9: ``crear_modelo`` no escribe en la salida estándar."""
        buffer = io.StringIO()
        with mock.patch.dict(fabrica._REGISTRO):
            registrar_proveedor("doble", mock.MagicMock(return_value=object()))
            with contextlib.redirect_stdout(buffer):
                crear_modelo("doble", _params())
        self.assertEqual(buffer.getvalue(), "")


# ---------------------------------------------------------------------------
# Cableado y regresión (Req. 3.1, 3.7, 3.9, 4.1, 4.7, 4.8, 4.9, 7.4)
# ---------------------------------------------------------------------------


def _ocr_silencioso(**kwargs: Any) -> ocr_client.OcrClient:
    """``OcrClient(**kwargs)`` descartando su mensaje de inicio en stderr."""
    with contextlib.redirect_stderr(io.StringIO()):
        return ocr_client.OcrClient(**kwargs)


class TestCableadoConLaFabrica(SinRedTestCase):
    def test_crear_modelo_chat_usa_el_rol_general(self) -> None:
        """Req. 3.1: ``crear_modelo_chat`` pide el modelo a la fábrica con el rol general."""
        casos = (
            ("openai", baseline_llm.ConfigLlm("openai", "gpt-x", "OPENAI_API_KEY")),
            ("anthropic", baseline_llm.ConfigLlm("anthropic", "claude-x", "ANTHROPIC_API_KEY")),
            ("ollama", baseline_llm.ConfigLlm("ollama", "llama3.2", "")),
        )
        env = {"OPENAI_API_KEY": "k-openai", "ANTHROPIC_API_KEY": "k-anthropic"}
        for proveedor, config in casos:
            with (
                self.subTest(proveedor=proveedor),
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch("baseline.llm.crear_modelo") as fabrica_doble,
            ):
                modelo = baseline_llm.crear_modelo_chat(config)

                fabrica_doble.assert_called_once()
                self.assertIs(modelo, fabrica_doble.return_value)
                nombre, params = fabrica_doble.call_args.args
                self.assertEqual(nombre, proveedor)
                self.assertEqual(params.rol, "general")
                self.assertEqual(params.modelo, config.modelo)

    def test_ocr_client_usa_el_rol_ocr(self) -> None:
        """Req. 4.1: ``OcrClient`` pide el modelo a la fábrica con el rol ocr."""
        casos = (("openai", "gpt-4o"), ("anthropic", "claude-x"), ("ollama", "glm-ocr:latest"))
        env = {"OPENAI_API_KEY": "k-openai", "ANTHROPIC_API_KEY": "k-anthropic"}
        for proveedor, modelo in casos:
            with (
                self.subTest(proveedor=proveedor),
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch("ocr_mcp.ocr_client.crear_modelo") as fabrica_doble,
            ):
                cliente = _ocr_silencioso(provider=proveedor, model=modelo)

                fabrica_doble.assert_called_once()
                self.assertIs(cliente._llm, fabrica_doble.return_value)
                nombre, params = fabrica_doble.call_args.args
                self.assertEqual(nombre, proveedor)
                self.assertEqual(params.rol, "ocr")
                self.assertEqual(params.modelo, modelo)

    def test_modelo_chat_langchain_sin_chat_usa_crear_modelo_chat(self) -> None:
        """Req. 3.9: sin ``chat`` inyectado, ``ModeloChatLangChain`` llama a ``crear_modelo_chat``.

        ``agente_llm`` hace ``from baseline.llm import crear_modelo_chat`` dentro de
        ``__init__``, así que el atributo se resuelve en cada construcción y basta con
        parchear ``baseline.llm.crear_modelo_chat``.
        """
        from agent.agente_llm import ModeloChatLangChain

        config = baseline_llm.ConfigLlm("ollama", "llama3.2", "")
        with mock.patch("baseline.llm.crear_modelo_chat") as creador:
            modelo = ModeloChatLangChain(config, max_tokens=777)
        creador.assert_called_once_with(config, max_tokens=777)
        self.assertIs(modelo._chat, creador.return_value)
        self.assertEqual((modelo.proveedor, modelo.modelo), ("ollama", "llama3.2"))

        # Con ``chat`` inyectado no se crea ningún modelo.
        inyectado = object()
        with mock.patch("baseline.llm.crear_modelo_chat") as creador:
            modelo = ModeloChatLangChain(config, chat=inyectado)
        creador.assert_not_called()
        self.assertIs(modelo._chat, inyectado)


class TestRutaDeLlamadaOcr(SinRedTestCase):
    def _cliente_ollama(self, modelo: str) -> ocr_client.OcrClient:
        # ChatOpenAI se parchea antes de vaciar el entorno (la importación usa el real).
        with mock.patch("langchain_openai.ChatOpenAI", new_callable=mock.MagicMock):
            with mock.patch.dict(os.environ, {}, clear=True):
                return _ocr_silencioso(provider="ollama", model=modelo)

    def _invocar(self, cliente: ocr_client.OcrClient) -> tuple[str, mock.MagicMock]:
        respuesta = mock.MagicMock(
            content='{"comercio": "Tienda"}',
            usage_metadata={"input_tokens": 11, "output_tokens": 7},
        )
        doble = mock.MagicMock()
        doble.invoke.return_value = respuesta
        cliente._llm = doble
        texto = cliente._call_llm("aGVsbG8=", "image/png")
        return texto, doble

    def test_glm_ocr_usa_su_prompt_y_las_secuencias_de_parada(self) -> None:
        """Req. 4.8: glm-ocr en Ollama envía ``_PROMPT_GLM_OCR`` con ``stop=_OLLAMA_STOP``."""
        cliente = self._cliente_ollama("glm-ocr:latest")
        texto, doble = self._invocar(cliente)

        self.assertEqual(texto, '{"comercio": "Tienda"}')
        self.assertEqual(cliente._ultimo_uso, {"entrada": 11, "salida": 7})
        doble.invoke.assert_called_once()
        (mensajes,), kwargs = doble.invoke.call_args
        self.assertEqual(kwargs, {"stop": ocr_client._OLLAMA_STOP})
        self.assertEqual(ocr_client._OLLAMA_STOP, ["```\n```"])
        self.assertEqual(len(mensajes), 1)
        texto_prompt, media = mensajes[0].content
        self.assertEqual(texto_prompt, {"type": "text", "text": ocr_client._PROMPT_GLM_OCR})
        self.assertEqual(
            media,
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64,aGVsbG8=", "detail": "high"},
            },
        )

    def test_deepseek_ocr_usa_el_prompt_general_con_parada(self) -> None:
        """Req. 4.8: solo glm-ocr cambia el prompt; Ollama siempre pasa ``stop``."""
        cliente = self._cliente_ollama("deepseek-ocr:latest")
        _, doble = self._invocar(cliente)

        (mensajes,), kwargs = doble.invoke.call_args
        self.assertEqual(kwargs, {"stop": ocr_client._OLLAMA_STOP})
        self.assertEqual(
            mensajes[0].content[0], {"type": "text", "text": ocr_client._SYSTEM_PROMPT}
        )


class TestArgumentosExplicitosOcrClient(SinRedTestCase):
    def test_acepta_model_y_provider_como_en_api_pruebas_y_eval_runner(self) -> None:
        """Req. 4.9: ``OcrClient(model=modelo, provider=proveedor)`` como en
        ``api_pruebas/servicios.py`` y ``eval/runner.py``; los argumentos ganan al entorno."""
        parametros = inspect.signature(ocr_client.OcrClient.__init__).parameters
        self.assertEqual(list(parametros), ["self", "model", "api_key", "temperature", "provider"])

        env = {
            "OCR_LLM_PROVIDER": "anthropic",
            "OCR_LLM_MODEL": "modelo-del-entorno",
            "OPENAI_API_KEY": "k-openai",
            "ANTHROPIC_API_KEY": "k-anthropic",
        }
        casos = (
            ("ollama", "glm-ocr:latest"),
            ("ollama", "deepseek-ocr:latest"),
            ("openai", "gpt-4o"),
            ("anthropic", "claude-x"),
        )
        for proveedor, modelo in casos:
            with (
                self.subTest(proveedor=proveedor, modelo=modelo),
                mock.patch("langchain_openai.ChatOpenAI", new_callable=mock.MagicMock),
                mock.patch("langchain_anthropic.ChatAnthropic", new_callable=mock.MagicMock),
                mock.patch.dict(os.environ, env, clear=True),
            ):
                cliente = _ocr_silencioso(model=modelo, provider=proveedor)
                self.assertEqual((cliente._provider, cliente._model), (proveedor, modelo))


class TestMensajesDeConfiguracion(SinRedTestCase):
    """Req. 3.7 y 4.7: textos exactos de ``ConfigLlmError`` / ``ConfigOcrError``.

    ``tests/test_baselines.py`` (Property 17) solo comprueba que el mensaje de
    faltantes nombre cada variable; aquí se fija el texto completo. El mensaje
    "Modelo Ollama no soportado" ya lo fija la Property 6 y no se repite.
    """

    def test_mensajes_de_config_llm_error(self) -> None:
        casos: tuple[tuple[dict[str, str], str], ...] = (
            ({}, "Faltan variables de entorno: LLM_PROVIDER, LLM_MODEL"),
            (
                {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-x"},
                "Faltan variables de entorno: OPENAI_API_KEY",
            ),
            (
                {"LLM_PROVIDER": "anthropic", "LLM_MODEL": "claude-x", "ANTHROPIC_API_KEY": "  "},
                "Faltan variables de entorno: ANTHROPIC_API_KEY",
            ),
            (
                {"LLM_PROVIDER": " Gemini ", "LLM_MODEL": "m"},
                "LLM_PROVIDER inválido: 'gemini'. Use uno de: openai, anthropic, ollama.",
            ),
            (
                {"LLM_PROVIDER": "gemini"},
                "LLM_PROVIDER inválido: 'gemini'. Use uno de: openai, anthropic, ollama."
                " Faltan además: LLM_MODEL.",
            ),
        )
        for env, mensaje in casos:
            with self.subTest(env=env):
                with self.assertRaises(baseline_llm.ConfigLlmError) as contexto:
                    baseline_llm.resolver_config_llm(env)
                self.assertEqual(str(contexto.exception), mensaje)

    def test_mensajes_de_config_ocr_error(self) -> None:
        casos: tuple[tuple[dict[str, str], str], ...] = (
            ({}, "Faltan variables de entorno: OCR_LLM_PROVIDER, OCR_LLM_MODEL"),
            ({"OCR_LLM_PROVIDER": "openai"}, "Faltan variables de entorno: OCR_LLM_MODEL"),
            (
                {"OCR_LLM_PROVIDER": "Gemini", "OCR_LLM_MODEL": "m"},
                "OCR_LLM_PROVIDER inválido: 'gemini'. Use 'openai', 'anthropic' u 'ollama'.",
            ),
            (
                {"OCR_LLM_PROVIDER": "openai", "OCR_LLM_MODEL": "gpt-4o"},
                "Falta la variable de entorno OPENAI_API_KEY",
            ),
            (
                {"OCR_LLM_PROVIDER": "anthropic", "OCR_LLM_MODEL": "claude-x", "ANTHROPIC_API_KEY": " "},
                "Falta la variable de entorno ANTHROPIC_API_KEY",
            ),
        )
        for env, mensaje in casos:
            with self.subTest(env=env):
                with self.assertRaises(ocr_client.ConfigOcrError) as contexto:
                    ocr_client.resolver_config_ocr(env)
                self.assertEqual(str(contexto.exception), mensaje)

    def test_ocr_client_propaga_config_ocr_error_sin_crear_modelo(self) -> None:
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("ocr_mcp.ocr_client.crear_modelo") as fabrica_doble,
        ):
            with self.assertRaises(ocr_client.ConfigOcrError) as contexto:
                _ocr_silencioso(provider="openai", model="gpt-4o")
        self.assertEqual(str(contexto.exception), "Falta la variable de entorno OPENAI_API_KEY")
        fabrica_doble.assert_not_called()


if __name__ == "__main__":
    unittest.main()
