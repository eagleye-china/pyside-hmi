# src/pyside_hmi/symbols/manifest.py
"""图元清单（Symbol Manifest）：博途「库类型」的开放 JSON 契约。

单一事实源：每个图元对应一份 ``*.symbol.json``；Python 侧 dataclass 负责
校验与解析，QML 侧只按 ``qmlComponent`` 实例化，图元内部不访问业务数据。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0.0"
KINDS = frozenset({"Primitive", "Industrial", "Composite"})
PORTS_SIDES = frozenset({"left", "right", "top", "bottom"})
INSTANCE_MODES = frozenset({"follow", "detach"})
PROPERTY_TYPES = frozenset({"string", "number", "bool", "token", "color", "enum", "var"})
A11Y_ROLES = frozenset({"group", "button", "image", "text", "meter", "indicator", "container", "graphic"})

_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_DEP_RE = re.compile(r"^([a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+)(@\^\d+\.\d+\.\d+|@\d+\.\d+\.\d+)?$")


class SymbolManifestError(ValueError):
    """图元清单格式或语义不合法。"""


@dataclass(frozen=True)
class SymbolPort:
    id: str
    side: str
    role: str = "signal"


@dataclass(frozen=True)
class SymbolProperty:
    type: str
    default: Any = None
    group: str = "常规"
    unit: str | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class SymbolManifest:
    schemaVersion: str
    id: str
    kind: str
    category: str
    version: str
    qmlComponent: str
    displayName: str
    thumbnail: str = ""
    defaultSize: dict[str, int] = field(default_factory=lambda: {"w": 100, "h": 60})
    ports: tuple[SymbolPort, ...] = ()
    properties: dict[str, SymbolProperty] = field(default_factory=dict)
    bindings: dict[str, str] = field(default_factory=dict)
    stateSlots: tuple[str, ...] = ()
    actions: dict[str, tuple[str, ...]] = field(default_factory=dict)
    a11y: dict[str, str] = field(default_factory=dict)
    perf: dict[str, Any] = field(default_factory=dict)
    dependencies: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SymbolManifest:
        """从 JSON 字典构造并校验；失败抛 ``SymbolManifestError``。"""
        if not isinstance(data, dict):
            raise SymbolManifestError("manifest 必须是 JSON 对象")
        errors = validate_manifest_dict(data)
        if errors:
            raise SymbolManifestError("; ".join(errors))

        ports = tuple(SymbolPort(p["id"], p["side"], p.get("role", "signal")) for p in data.get("ports", []))
        props: dict[str, SymbolProperty] = {}
        for name, spec in data.get("properties", {}).items():
            props[name] = SymbolProperty(
                type=spec["type"],
                default=spec.get("default"),
                group=spec.get("group", "常规"),
                unit=spec.get("unit"),
                choices=tuple(spec.get("choices", ())),
            )
        actions = {k: tuple(v) for k, v in data.get("actions", {}).items()}
        return cls(
            schemaVersion=data["schemaVersion"],
            id=data["id"],
            kind=data["kind"],
            category=data["category"],
            version=data["version"],
            qmlComponent=data["qmlComponent"],
            displayName=data["displayName"],
            thumbnail=data.get("thumbnail", ""),
            defaultSize=dict(data.get("defaultSize", {"w": 100, "h": 60})),
            ports=ports,
            properties=props,
            bindings=dict(data.get("bindings", {})),
            stateSlots=tuple(data.get("stateSlots", ())),
            actions=actions,
            a11y=dict(data.get("a11y", {})),
            perf=dict(data.get("perf", {})),
            dependencies=tuple(data.get("dependencies", ())),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> SymbolManifest:
        p = Path(path)
        raw = json.loads(p.read_text(encoding="utf-8"))
        manifest = cls.from_dict(raw)
        if "_sourcePath" not in raw:
            object.__setattr__(manifest, "_source_path", p)
        return manifest

    @property
    def source_path(self) -> Path | None:
        return getattr(self, "_source_path", None)

    def defaults(self) -> dict[str, Any]:
        return {name: spec.default for name, spec in self.properties.items()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": self.schemaVersion,
            "id": self.id,
            "kind": self.kind,
            "category": self.category,
            "version": self.version,
            "qmlComponent": self.qmlComponent,
            "displayName": self.displayName,
            "thumbnail": self.thumbnail,
            "defaultSize": self.defaultSize,
            "ports": [{"id": p.id, "side": p.side, "role": p.role} for p in self.ports],
            "properties": {
                name: {
                    "type": spec.type,
                    "default": spec.default,
                    "group": spec.group,
                    **({"unit": spec.unit} if spec.unit else {}),
                    **({"choices": list(spec.choices)} if spec.choices else {}),
                }
                for name, spec in self.properties.items()
            },
            "bindings": self.bindings,
            "stateSlots": list(self.stateSlots),
            "actions": {k: list(v) for k, v in self.actions.items()},
            "a11y": self.a11y,
            "perf": self.perf,
            "dependencies": list(self.dependencies),
        }


def validate_manifest_dict(data: Any) -> list[str]:
    """返回清单错误列表；空列表表示合法。"""
    if not isinstance(data, dict):
        return ["manifest 必须是 JSON 对象"]
    errs: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            errs.append(msg)

    check(data.get("schemaVersion") == SCHEMA_VERSION,
          f"schemaVersion 必须为 {SCHEMA_VERSION}")
    tid = data.get("id", "")
    check(isinstance(tid, str) and bool(_ID_RE.match(tid)),
          "id 必须为点分小写标识符，如 industry.hmi_gauge")
    check(data.get("kind") in KINDS, f"kind 必须为 {sorted(KINDS)} 之一")
    check(isinstance(data.get("category"), str) and bool(data["category"]), "category 不能为空")
    check(isinstance(data.get("version"), str) and bool(_SEMVER_RE.match(data.get("version", ""))),
          "version 必须为 x.y.z 语义化版本")
    qml = data.get("qmlComponent", "")
    check(isinstance(qml, str) and qml.endswith(".qml") and ".." not in qml and not qml.startswith("/"),
          "qmlComponent 必须为相对 .qml 路径且不得含 '..'")
    check(isinstance(data.get("displayName"), str) and bool(data["displayName"]),
          "displayName 不能为空")

    size = data.get("defaultSize", {})
    check(isinstance(size, dict) and isinstance(size.get("w"), (int, float))
          and isinstance(size.get("h"), (int, float)) and size["w"] > 0 and size["h"] > 0,
          "defaultSize.w/h 必须为正数")

    ports = data.get("ports", [])
    check(isinstance(ports, list), "ports 必须为数组")
    if isinstance(ports, list):
        seen: set[str] = set()
        for p in ports:
            if not isinstance(p, dict):
                errs.append("ports 元素必须为对象")
                continue
            pid = p.get("id", "")
            check(bool(pid) and pid not in seen, f"port id 缺失或重复: {pid!r}")
            seen.add(pid)
            check(p.get("side") in PORTS_SIDES, f"port {pid!r} side 非法")

    props = data.get("properties", {})
    check(isinstance(props, dict), "properties 必须为对象")
    if isinstance(props, dict):
        for name, spec in props.items():
            check(isinstance(name, str) and bool(re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name)),
                  f"属性名非法: {name!r}")
            check(isinstance(spec, dict) and spec.get("type") in PROPERTY_TYPES,
                  f"属性 {name!r} type 非法")

    check(isinstance(data.get("bindings", {}), dict), "bindings 必须为对象")
    check(isinstance(data.get("stateSlots", []), list), "stateSlots 必须为数组")
    check(isinstance(data.get("actions", {}), dict), "actions 必须为对象")

    a11y = data.get("a11y", {})
    check(isinstance(a11y, dict) and a11y.get("role") in A11Y_ROLES,
          f"a11y.role 必须为 {sorted(A11Y_ROLES)} 之一")
    check(isinstance(a11y.get("label"), str) and bool(a11y.get("label")), "a11y.label 不能为空")

    perf = data.get("perf", {})
    check(isinstance(perf, dict) and isinstance(perf.get("maxInstances"), int)
          and perf["maxInstances"] > 0, "perf.maxInstances 必须为正整数")

    deps = data.get("dependencies", [])
    check(isinstance(deps, list), "dependencies 必须为数组")
    if isinstance(deps, list):
        for dep in deps:
            m = _DEP_RE.match(dep) if isinstance(dep, str) else None
            check(m is not None, f"dependency 格式非法: {dep!r}")
            if m and m.group(1) == tid:
                errs.append(f"图元不得自依赖: {tid}")
    return errs


@dataclass
class SymbolInstance:
    """图元实例：记录库类型引用、跟随模式与属性覆盖集。"""
    instanceId: str
    typeId: str
    typeVersion: str
    symbolMode: str = "follow"
    overrides: dict[str, Any] = field(default_factory=dict)
    knownProperties: tuple[str, ...] = ()
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    z: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "instanceId": self.instanceId,
            "typeId": self.typeId,
            "typeVersion": self.typeVersion,
            "symbolMode": self.symbolMode,
            "overrides": dict(self.overrides),
            "knownProperties": list(self.knownProperties),
            "x": self.x, "y": self.y, "w": self.w, "h": self.h, "z": self.z,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SymbolInstance:
        return cls(
            instanceId=data["instanceId"], typeId=data["typeId"],
            typeVersion=data["typeVersion"],
            symbolMode=data.get("symbolMode", "follow"),
            overrides=dict(data.get("overrides", {})),
            knownProperties=tuple(data.get("knownProperties", ())),
            x=float(data.get("x", 0)), y=float(data.get("y", 0)),
            w=float(data.get("w", 0)), h=float(data.get("h", 0)),
            z=int(data.get("z", 0)),
        )
