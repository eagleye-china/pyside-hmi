# src/pyside_hmi/symbols/__init__.py
"""Nova HMI Symbols —— 图元库（P0）。

用法::

    from pyside_hmi.symbols import SymbolRegistry
    reg = SymbolRegistry()
    reg.load_builtin()
    inst = reg.make_instance("industry.hmi_gauge", "g1", x=40, y=20)
"""
from __future__ import annotations

from pathlib import Path

from .manifest import (
    INSTANCE_MODES,
    KINDS,
    SCHEMA_VERSION,
    SymbolInstance,
    SymbolManifest,
    SymbolManifestError,
    SymbolPort,
    SymbolProperty,
    validate_manifest_dict,
)
from .registry import (
    SymbolRegistry,
    SymbolRegistryError,
    SyncReport,
    is_version_compatible,
    parse_dependency,
)

MANIFESTS_DIR = Path(__file__).resolve().parent / "manifests"

__all__ = [
    "HMI_API_VERSION",
    "INSTANCE_MODES",
    "KINDS",
    "MANIFESTS_DIR",
    "SCHEMA_VERSION",
    "SymbolInstance",
    "SymbolManifest",
    "SymbolManifestError",
    "SymbolPort",
    "SymbolProperty",
    "SymbolRegistry",
    "SymbolRegistryError",
    "SyncReport",
    "is_version_compatible",
    "parse_dependency",
    "validate_manifest_dict",
]

HMI_API_VERSION = "1.0.0"


def builtin_registry() -> SymbolRegistry:
    """返回一个已加载全部内置图元类型的注册中心。"""
    reg = SymbolRegistry()
    reg.load_builtin()
    return reg
