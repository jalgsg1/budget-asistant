# -*- coding: utf-8 -*-
"""Fábrica compartida de modelos de chat LLM para los roles general y ocr."""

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

__all__ = [
    "ROL_GENERAL",
    "ROL_OCR",
    "ROLES",
    "URL_OLLAMA_POR_DEFECTO",
    "ConstructorProveedor",
    "ParametrosModelo",
    "crear_modelo",
    "proveedores_registrados",
    "registrar_proveedor",
    "resolver_url_base",
]
