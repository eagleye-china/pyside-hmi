# src/pyside_hmi/core/document.py
"""Nova HMI 工程文档模型（L2 领域核心，纯 Python、零 Qt 依赖）。

单一事实源对应 ``schemas/hmi-schema-1.0.0.json``：Git 友好的 ``.hmi.json``
与未来 ``.nhmpack`` 中的工程清单共用同一套 dataclass 与校验规则。

设计约束（与旗舰版方案 §6.3 / §4 一致）：
- 几何一律使用文档坐标；缩放/平移属于 Viewport 视图态，不写入模型；
- 绑定与状态规则按变量 ID 引用，不内联业务 QML；
- 颜色优先使用 ``NovaTheme.*`` / ``Hmi.HmiSafetyPalette.*`` 令牌，裸 hex 报 warning；
- 类型-实例同步复用 ``pyside_hmi.symbols.SymbolRegistry``，本模块不复制同步规则；
- 所有编辑经显式方法并递增 ``revision``，供 P2 的 CommandStack 记录可逆变更。
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ..symbols.manifest import INSTANCE_MODES, SymbolInstance
from ..symbols.registry import SymbolRegistry, SyncReport

DOCUMENT_SCHEMA_VERSION = "1.0.0"
THEMES = frozenset({"light", "dark", "deepspace"})
SCREEN_KINDS = frozenset({"base", "popup", "master", "template", "widget"})
TAG_TYPES = frozenset({"bool", "int", "float", "string", "enum"})
CONNECTION_KINDS = frozenset({"simulator", "modbus-tcp", "mqtt", "opc-ua"})
QUALITY_CODES = frozenset({"good", "bad", "uncertain"})
ALARM_KINDS = frozenset({"discrete", "analog"})
SIM_WAVES = frozenset({"sine", "random", "step", "manual"})
ACTION_KINDS = frozenset({"setTag", "navigate", "popup", "macro"})
# P3 受限宏契约：语句 op 白名单与资源上限。宏脚本是「结构化 AST 数组」而非源码
# 字符串，core/macro.py 的 MacroEngine 与此处静态校验共用本组单一事实源。
MACRO_OPS = frozenset({"let", "if", "setTag", "navigate", "popup", "noop"})
MACRO_ACTION_KINDS = frozenset({"setTag", "navigate", "popup"})
MACRO_MAX_STATEMENTS = 64
MACRO_MAX_DEPTH = 4
MACRO_STEP_BUDGET = 256
MACRO_LOCALS_LIMIT = 16
MACRO_EXPR_LIMIT = 256
MACRO_DERIVED_LIMIT = 32
MACRO_ACTION_DEPTH_LIMIT = 3
SECURITY_ROLES = frozenset({"engineer", "operator", "guest"})
# 角色等级由低到高，供 P3 动作管线与 P4 写守卫共用（单一事实源）。
ROLE_ORDER = ("guest", "operator", "engineer")
SOURCE_SCOPES = frozenset({"system", "project", "user"})
PROPERTY_TYPES = frozenset({"string", "number", "bool", "token", "color", "enum", "var"})
MAX_ELEMENTS_PER_SCREEN = 2000

_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$")
_FORBIDDEN_EXPR_TOKENS = ("__", "eval(", "exec(", "import ", "open(", "getattr(", "setattr(", "lambda")


class DocumentError(ValueError):
    """工程文档格式、引用或编辑操作非法。"""


@dataclass(frozen=True)
class ValidationIssue:
    """一致性检查条目：``severity`` 为 ``error`` 或 ``warning``。"""
    severity: str
    code: str
    path: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"severity": self.severity, "code": self.code,
                "path": self.path, "message": self.message}

    def __str__(self) -> str:
        return f"[{self.severity.upper()}] {self.code} @ {self.path}: {self.message}"


def _issue(code: str, path: str, message: str, *, severity: str = "error") -> ValidationIssue:
    return ValidationIssue(severity=severity, code=code, path=path, message=message)


def _as_dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DocumentError(f"{path} 必须为 JSON 对象")
    return value


def _as_list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise DocumentError(f"{path} 必须为 JSON 数组")
    return value


def _require_id(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise DocumentError(f"{path} 非法标识符: {value!r}")
    return value


def _finite(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise DocumentError(f"{path} 必须为有限数值: {value!r}")
    return float(value)


@dataclass
class CanvasBase:
    width: int = 1920
    height: int = 1080

    def to_dict(self) -> dict[str, int]:
        return {"width": int(self.width), "height": int(self.height)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CanvasBase:
        d = _as_dict(data, "manifest.canvasBase")
        width, height = int(_finite(d.get("width", 1920), "manifest.canvasBase.width")), \
            int(_finite(d.get("height", 1080), "manifest.canvasBase.height"))
        if width < 320 or height < 240:
            raise DocumentError("manifest.canvasBase 最小尺寸为 320×240")
        return cls(width, height)


@dataclass
class ProjectManifest:
    id: str
    name: str
    theme: str = "deepspace"
    canvasBase: CanvasBase = field(default_factory=CanvasBase)
    hmiApiBaseline: str = "1.0.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "theme": self.theme,
            "canvasBase": self.canvasBase.to_dict(),
            "hmiApiBaseline": self.hmiApiBaseline,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectManifest:
        d = _as_dict(data, "manifest")
        if not isinstance(d.get("id"), str) or not d["id"].strip():
            raise DocumentError("manifest.id 不能为空")
        if not isinstance(d.get("name"), str) or not d["name"].strip():
            raise DocumentError("manifest.name 不能为空")
        return cls(
            id=d["id"], name=d["name"],
            theme=d.get("theme", "deepspace"),
            canvasBase=CanvasBase.from_dict(d.get("canvasBase", {})),
            hmiApiBaseline=str(d.get("hmiApiBaseline", "1.0.0")),
        )


@dataclass
class Connection:
    id: str
    kind: str = "simulator"
    pollHz: int = 10
    options: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "pollHz": int(self.pollHz), **copy.deepcopy(self.options)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Connection:
        d = _as_dict(data, "connection")
        cid = _require_id(d.get("id"), "connection.id")
        known = {"id", "kind", "pollHz"}
        return cls(cid, str(d.get("kind", "simulator")),
                   int(_finite(d.get("pollHz", 10), f"connection[{cid}].pollHz")),
                   {k: copy.deepcopy(v) for k, v in d.items() if k not in known})


@dataclass
class SymbolTypeRef:
    id: str
    version: str = "1.0.0"
    source: str = "system"

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "version": self.version, "source": self.source}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SymbolTypeRef:
        d = _as_dict(data, "symbolType")
        tid = d.get("id")
        if not isinstance(tid, str) or not tid:
            raise DocumentError("symbolTypes[].id 不能为空")
        return cls(tid, str(d.get("version", "1.0.0")), str(d.get("source", "system")))


@dataclass
class SimSpec:
    """变量模拟器波形声明（TagStore / SimulatorEngine 消费）。"""
    wave: str = "sine"
    min: float = 0.0
    max: float = 100.0
    period: float = 10.0
    step: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {"wave": self.wave, "min": self.min, "max": self.max,
                "period": self.period, "step": self.step}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SimSpec:
        d = _as_dict(data, "variable.sim")
        return cls(str(d.get("wave", "sine")),
                   _finite(d.get("min", 0.0), "variable.sim.min"),
                   _finite(d.get("max", 100.0), "variable.sim.max"),
                   _finite(d.get("period", 10.0), "variable.sim.period"),
                   _finite(d.get("step", 1.0), "variable.sim.step"))


@dataclass
class TagVariable:
    id: str
    type: str = "float"
    group: str = "默认"
    unit: str = ""
    value: Any = None
    connection: str = "sim"
    address: str = ""
    deadband: float = 0.0
    scale: float = 1.0
    quality: str = "good"
    sim: SimSpec | None = None
    options: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {
            "id": self.id, "type": self.type, "group": self.group, "unit": self.unit,
            "value": copy.deepcopy(self.value), "connection": self.connection,
            "address": self.address, "deadband": self.deadband, "scale": self.scale,
            "quality": self.quality,
        }
        if self.sim is not None:
            out["sim"] = self.sim.to_dict()
        out.update(copy.deepcopy(self.options))
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TagVariable:
        d = _as_dict(data, "variable")
        vid = _require_id(d.get("id"), "variable.id")
        known = {"id", "type", "group", "unit", "value", "connection", "address",
                 "deadband", "scale", "quality", "sim"}
        sim = SimSpec.from_dict(d["sim"]) if isinstance(d.get("sim"), dict) else None
        return cls(
            vid, str(d.get("type", "float")), str(d.get("group", "默认")),
            str(d.get("unit", "")), copy.deepcopy(d.get("value")),
            str(d.get("connection", "sim")), str(d.get("address", "")),
            _finite(d.get("deadband", 0.0), f"variables[{vid}].deadband"),
            _finite(d.get("scale", 1.0), f"variables[{vid}].scale"),
            str(d.get("quality", "good")), sim,
            {k: copy.deepcopy(v) for k, v in d.items() if k not in known},
        )


@dataclass
class AlarmRule:
    id: str
    variable: str
    kind: str = "analog"
    condition: str = ""
    priority: int = 1
    ackRequired: bool = True
    category: str = ""
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "variable": self.variable, "kind": self.kind,
            "condition": self.condition, "priority": int(self.priority),
            "ackRequired": bool(self.ackRequired),
            **({"category": self.category} if self.category else {}),
            **({"message": self.message} if self.message else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AlarmRule:
        d = _as_dict(data, "alarm")
        return cls(
            _require_id(d.get("id"), "alarm.id"),
            _require_id(d.get("variable"), "alarm.variable"),
            str(d.get("kind", "analog")), str(d.get("condition", "")),
            int(_finite(d.get("priority", 1), "alarm.priority")),
            bool(d.get("ackRequired", True)),
            str(d.get("category", "")), str(d.get("message", "")),
        )


@dataclass
class ScreenGrid:
    size: int = 10
    visible: bool = True
    snap: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"size": int(self.size), "visible": bool(self.visible), "snap": bool(self.snap)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScreenGrid:
        d = _as_dict(data, "screen.grid")
        return cls(int(_finite(d.get("size", 10), "screen.grid.size")),
                   bool(d.get("visible", True)), bool(d.get("snap", True)))


@dataclass
class StateRule:
    """博途式动画规则：``when`` 为白名单表达式，命中时应用 ``overrides``。"""
    when: str
    overrides: dict[str, Any] = field(default_factory=dict)
    priority: int = 0
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"when": self.when, "overrides": copy.deepcopy(self.overrides)}
        if self.priority:
            out["priority"] = int(self.priority)
        if self.description:
            out["description"] = self.description
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StateRule:
        d = _as_dict(data, "stateRule")
        return cls(str(d.get("when", "")),
                   copy.deepcopy(_as_dict(d.get("overrides", {}), "stateRule.overrides")),
                   int(_finite(d.get("priority", 0), "stateRule.priority")),
                   str(d.get("description", "")))


@dataclass
class ElementSecurity:
    writeRole: str = "operator"
    confirm: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"writeRole": self.writeRole, "confirm": bool(self.confirm)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElementSecurity:
        d = _as_dict(data, "element.security")
        return cls(str(d.get("writeRole", "operator")), bool(d.get("confirm", False)))


@dataclass
class ScreenElement:
    """画面图元实例：几何 + 属性覆盖 + 绑定 + 状态规则 + 动作 + 权限。"""
    id: str
    typeId: str
    typeVersion: str
    symbolMode: str = "follow"
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    z: int = 0
    props: dict[str, Any] = field(default_factory=dict)
    bindings: dict[str, str] = field(default_factory=dict)
    stateRules: list[StateRule] = field(default_factory=list)
    actions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    security: ElementSecurity = field(default_factory=ElementSecurity)
    knownProperties: tuple[str, ...] = ()
    # 图层树元数据（P2 阶段二）：均为可选，默认态不进入序列化，保证既有工程零漂移。
    name: str = ""
    visible: bool = True
    locked: bool = False

    @property
    def geometry(self) -> dict[str, float | int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "z": self.z}

    def to_symbol_instance(self, registry: SymbolRegistry | None = None) -> SymbolInstance:
        """转换为 P0 ``SymbolInstance``，接入 Registry 的类型跟随/detach 引擎。"""
        known = self.knownProperties
        if not known and registry is not None:
            known = tuple(sorted(registry.get(self.typeId).properties))
        return SymbolInstance(
            instanceId=self.id, typeId=self.typeId, typeVersion=self.typeVersion,
            symbolMode=self.symbolMode, overrides=copy.deepcopy(self.props),
            knownProperties=tuple(known),
            x=self.x, y=self.y, w=self.w, h=self.h, z=self.z,
        )

    def apply_symbol_instance(self, inst: SymbolInstance) -> None:
        """将 Registry 同步结果写回元素（几何以文档为准）。"""
        self.typeVersion = inst.typeVersion
        self.symbolMode = inst.symbolMode
        self.props = copy.deepcopy(inst.overrides)
        self.knownProperties = tuple(inst.knownProperties)

    def resolved_props(self, registry: SymbolRegistry) -> dict[str, Any]:
        return registry.resolved_properties(self.to_symbol_instance(registry))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id, "typeId": self.typeId, "typeVersion": self.typeVersion,
            "symbolMode": self.symbolMode,
            "x": self.x, "y": self.y, "w": self.w, "h": self.h, "z": int(self.z),
        }
        if self.props:
            out["props"] = copy.deepcopy(self.props)
        if self.bindings:
            out["bindings"] = dict(self.bindings)
        if self.stateRules:
            out["stateRules"] = [r.to_dict() for r in self.stateRules]
        if self.actions:
            out["actions"] = copy.deepcopy(self.actions)
        if self.security != ElementSecurity():
            out["security"] = self.security.to_dict()
        if self.knownProperties:
            out["knownProperties"] = list(self.knownProperties)
        if self.name:
            out["name"] = self.name
        if not self.visible:
            out["visible"] = False
        if self.locked:
            out["locked"] = True
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScreenElement:
        d = _as_dict(data, "element")
        eid = _require_id(d.get("id"), "element.id")
        tid = d.get("typeId")
        if not isinstance(tid, str) or not tid:
            raise DocumentError(f"elements[{eid}].typeId 不能为空")
        actions_raw = _as_dict(d.get("actions", {}), f"elements[{eid}].actions")
        actions = {k: copy.deepcopy(_as_list(v, f"elements[{eid}].actions[{k}]"))
                   for k, v in actions_raw.items()}
        return cls(
            id=eid, typeId=tid, typeVersion=str(d.get("typeVersion", "1.0.0")),
            symbolMode=str(d.get("symbolMode", "follow")),
            x=_finite(d.get("x", 0), f"elements[{eid}].x"),
            y=_finite(d.get("y", 0), f"elements[{eid}].y"),
            w=_finite(d.get("w", 0), f"elements[{eid}].w"),
            h=_finite(d.get("h", 0), f"elements[{eid}].h"),
            z=int(_finite(d.get("z", 0), f"elements[{eid}].z")),
            props=copy.deepcopy(_as_dict(d.get("props", {}), f"elements[{eid}].props")),
            bindings={str(k): str(v) for k, v in
                      _as_dict(d.get("bindings", {}), f"elements[{eid}].bindings").items()},
            stateRules=[StateRule.from_dict(r) for r in
                        _as_list(d.get("stateRules", []), f"elements[{eid}].stateRules")],
            actions=actions,
            security=(ElementSecurity.from_dict(d["security"]) if "security" in d else ElementSecurity()),
            knownProperties=tuple(d.get("knownProperties", ())),
            name=str(d.get("name", "")),
            visible=bool(d.get("visible", True)),
            locked=bool(d.get("locked", False)),
        )


@dataclass
class Screen:
    id: str
    name: str
    kind: str = "base"
    masterId: str | None = None
    grid: ScreenGrid = field(default_factory=ScreenGrid)
    elements: list[ScreenElement] = field(default_factory=list)

    def element_ids(self) -> set[str]:
        return {e.id for e in self.elements}

    def get_element(self, element_id: str) -> ScreenElement | None:
        for el in self.elements:
            if el.id == element_id:
                return el
        return None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id, "name": self.name, "kind": self.kind,
            "grid": self.grid.to_dict(),
            "elements": [e.to_dict() for e in self.elements],
        }
        if self.masterId:
            out["masterId"] = self.masterId
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Screen:
        d = _as_dict(data, "screen")
        sid = _require_id(d.get("id"), "screen.id")
        if not isinstance(d.get("name"), str) or not d["name"].strip():
            raise DocumentError(f"screens[{sid}].name 不能为空")
        return cls(
            id=sid, name=d["name"], kind=str(d.get("kind", "base")),
            masterId=d.get("masterId"),
            grid=ScreenGrid.from_dict(d.get("grid", {})),
            elements=[ScreenElement.from_dict(e) for e in
                      _as_list(d.get("elements", []), f"screens[{sid}].elements")],
        )


@dataclass
class ProjectDocument:
    """工程文档根对象；``revision`` 为内存编辑计数器，不进入序列化。"""
    manifest: ProjectManifest
    connections: list[Connection] = field(default_factory=list)
    symbolTypes: list[SymbolTypeRef] = field(default_factory=list)
    variables: list[TagVariable] = field(default_factory=list)
    alarms: list[AlarmRule] = field(default_factory=list)
    screens: list[Screen] = field(default_factory=list)
    schemaVersion: str = DOCUMENT_SCHEMA_VERSION
    revision: int = 0

    # ---- 序列化 ---------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": DOCUMENT_SCHEMA_VERSION,
            "manifest": self.manifest.to_dict(),
            "connections": [c.to_dict() for c in self.connections],
            "symbolTypes": [t.to_dict() for t in self.symbolTypes],
            "variables": [v.to_dict() for v in self.variables],
            "alarms": [a.to_dict() for a in self.alarms],
            "screens": [s.to_dict() for s in self.screens],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectDocument:
        d = _as_dict(data, "document")
        version = d.get("schemaVersion")
        if version != DOCUMENT_SCHEMA_VERSION:
            raise DocumentError(f"不支持的 schemaVersion: {version!r}（当前仅支持 {DOCUMENT_SCHEMA_VERSION}）")
        return cls(
            manifest=ProjectManifest.from_dict(d.get("manifest", {})),
            connections=[Connection.from_dict(c) for c in
                         _as_list(d.get("connections", []), "connections")],
            symbolTypes=[SymbolTypeRef.from_dict(t) for t in
                         _as_list(d.get("symbolTypes", []), "symbolTypes")],
            variables=[TagVariable.from_dict(v) for v in
                       _as_list(d.get("variables", []), "variables")],
            alarms=[AlarmRule.from_dict(a) for a in
                    _as_list(d.get("alarms", []), "alarms")],
            screens=[Screen.from_dict(s) for s in
                     _as_list(d.get("screens", []), "screens")],
        )

    @classmethod
    def load(cls, path: str | Path) -> ProjectDocument:
        p = Path(path)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> Path:
        """原子写入，避免异常中断产生半成品工程文件。"""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"
        fd, tmp = tempfile.mkstemp(prefix=".hmi_", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
            os.replace(tmp, p)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return p

    def snapshot(self) -> dict[str, Any]:
        """深拷贝快照，供 CommandStack 做 Undo/Redo 状态记录。"""
        return copy.deepcopy(self.to_dict())

    def restore_snapshot(self, snapshot: dict[str, Any]) -> None:
        restored = ProjectDocument.from_dict(snapshot)
        self.manifest = restored.manifest
        self.connections = restored.connections
        self.symbolTypes = restored.symbolTypes
        self.variables = restored.variables
        self.alarms = restored.alarms
        self.screens = restored.screens
        self.revision += 1

    # ---- 查询 -----------------------------------------------------------
    def get_screen(self, screen_id: str) -> Screen | None:
        return next((s for s in self.screens if s.id == screen_id), None)

    def get_connection(self, conn_id: str) -> Connection | None:
        return next((c for c in self.connections if c.id == conn_id), None)

    def get_variable(self, var_id: str) -> TagVariable | None:
        return next((v for v in self.variables if v.id == var_id), None)

    def get_alarm(self, alarm_id: str) -> AlarmRule | None:
        return next((a for a in self.alarms if a.id == alarm_id), None)

    def _require_screen(self, screen_id: str) -> Screen:
        screen = self.get_screen(screen_id)
        if screen is None:
            raise DocumentError(f"画面不存在: {screen_id}")
        return screen

    def get_element(self, screen_id: str, element_id: str) -> ScreenElement | None:
        screen = self.get_screen(screen_id)
        return screen.get_element(element_id) if screen else None

    def iter_elements(self, screen_id: str | None = None) -> Iterable[tuple[str, ScreenElement]]:
        screens = [self._require_screen(screen_id)] if screen_id else self.screens
        for screen in screens:
            for element in screen.elements:
                yield screen.id, element

    def used_variables(self) -> set[str]:
        """收集所有静态绑定与动作引用的变量 ID（StateRule.when 另由 AST 解释器解析）。"""
        used: set[str] = set()
        for _sid, el in self.iter_elements():
            used.update(el.bindings.values())
            for actions in el.actions.values():
                for act in actions:
                    if isinstance(act, dict) and isinstance(act.get("tag"), str):
                        used.add(act["tag"])
        return used

    # ---- 编辑 API（revision 递增，供 CommandStack 包装） ------------------
    def add_screen(self, screen: Screen) -> None:
        if self.get_screen(screen.id) is not None:
            raise DocumentError(f"重复画面 id: {screen.id}")
        self.screens.append(screen)
        self.revision += 1

    def remove_screen(self, screen_id: str) -> Screen:
        screen = self._require_screen(screen_id)
        if len(self.screens) <= 1:
            raise DocumentError("工程至少保留一个画面")
        self.screens.remove(screen)
        self.revision += 1
        return screen

    def insert_screen(self, screen: Screen, index: int | None = None) -> Screen:
        """按位置插入画面（供多画面标签新建/复制与 Undo 精确还原）。"""
        if self.get_screen(screen.id) is not None:
            raise DocumentError(f"重复画面 id: {screen.id}")
        pos = len(self.screens) if index is None else max(0, min(len(self.screens), int(index)))
        self.screens.insert(pos, screen)
        self.revision += 1
        return screen

    def patch_screen(self, screen_id: str, changes: dict[str, Any]) -> Screen:
        """修改画面元数据（name / kind / masterId / grid），一次 revision。"""
        screen = self._require_screen(screen_id)
        allowed = {"name", "kind", "masterId"}
        unknown = set(changes) - allowed
        if unknown:
            raise DocumentError(f"画面元数据字段非法: {sorted(unknown)}")
        for key, value in changes.items():
            if key == "name" and (not isinstance(value, str) or not value.strip()):
                raise DocumentError("screens[].name 不能为空")
            setattr(screen, key, value)
        self.revision += 1
        return screen

    def move_screen(self, screen_id: str, index: int) -> int:
        """调整标签顺序；返回实际落位。"""
        screen = self._require_screen(screen_id)
        self.screens.remove(screen)
        pos = max(0, min(len(self.screens), int(index)))
        self.screens.insert(pos, screen)
        self.revision += 1
        return pos

    def screen_references(self, screen_id: str) -> list[str]:
        """列出引用该画面的位置（母版 / 导航 / 弹窗动作），供删除护栏。"""
        refs: list[str] = []
        for screen in self.screens:
            if screen.masterId == screen_id:
                refs.append(f"screens[{screen.id}].masterId")
            for el in screen.elements:
                for trigger, actions in el.actions.items():
                    for idx, act in enumerate(actions):
                        if isinstance(act, dict) and act.get("kind") in ("navigate", "popup") \
                                and act.get("target") == screen_id:
                            refs.append(
                                f"screens[{screen.id}].elements[{el.id}].actions[{trigger}][{idx}].target")
        return refs

    def set_element_meta(self, screen_id: str, element_id: str, *,
                         name: str | None = None, visible: bool | None = None,
                         locked: bool | None = None, z: int | None = None) -> ScreenElement:
        """图层树元数据编辑（名称 / 显隐 / 锁定 / Z 序），一次 revision。"""
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        if name is not None:
            el.name = str(name)
        if visible is not None:
            el.visible = bool(visible)
        if locked is not None:
            el.locked = bool(locked)
        if z is not None:
            el.z = int(_finite(z, "z"))
        self.revision += 1
        return el

    def add_variable(self, var: TagVariable) -> None:
        if self.get_variable(var.id) is not None:
            raise DocumentError(f"重复变量 id: {var.id}")
        self.variables.append(var)
        self.revision += 1

    def remove_variable(self, var_id: str) -> TagVariable:
        var = self.get_variable(var_id)
        if var is None:
            raise DocumentError(f"变量不存在: {var_id}")
        if var_id in self.used_variables():
            raise DocumentError(f"变量 {var_id} 仍被画面绑定引用，禁止删除")
        if any(a.variable == var_id for a in self.alarms):
            raise DocumentError(f"变量 {var_id} 仍被报警规则引用，禁止删除")
        self.variables.remove(var)
        self.revision += 1
        return var

    def add_element(self, screen_id: str, element: ScreenElement,
                    registry: SymbolRegistry | None = None) -> ScreenElement:
        screen = self._require_screen(screen_id)
        if screen.get_element(element.id) is not None:
            raise DocumentError(f"画面 {screen_id} 内元素 id 重复: {element.id}")
        if element.symbolMode not in INSTANCE_MODES:
            raise DocumentError(f"symbolMode 非法: {element.symbolMode!r}")
        if (element.w <= 0 or element.h <= 0) and registry is not None:
            size = registry.get(element.typeId).defaultSize
            if element.w <= 0:
                element.w = float(size["w"])
            if element.h <= 0:
                element.h = float(size["h"])
        if registry is not None:
            errs = registry.validate_instance(element.to_symbol_instance(registry))
            if errs:
                raise DocumentError("; ".join(errs))
            if not element.knownProperties:
                element.knownProperties = tuple(sorted(registry.get(element.typeId).properties))
        screen.elements.append(element)
        self.revision += 1
        return element

    def remove_element(self, screen_id: str, element_id: str) -> ScreenElement:
        screen = self._require_screen(screen_id)
        element = screen.get_element(element_id)
        if element is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        screen.elements.remove(element)
        self.revision += 1
        return element

    def update_element_geometry(self, screen_id: str, element_id: str, *,
                                x: float | None = None, y: float | None = None,
                                w: float | None = None, h: float | None = None,
                                z: int | None = None) -> ScreenElement:
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        new_w = _finite(w, "w") if w is not None else el.w
        new_h = _finite(h, "h") if h is not None else el.h
        if new_w <= 0 or new_h <= 0:
            raise DocumentError("元素宽高必须为正数")
        if x is not None:
            el.x = _finite(x, "x")
        if y is not None:
            el.y = _finite(y, "y")
        el.w, el.h = new_w, new_h
        if z is not None:
            el.z = int(_finite(z, "z"))
        self.revision += 1
        return el

    def set_element_prop(self, screen_id: str, element_id: str, name: str, value: Any,
                         registry: SymbolRegistry | None = None) -> None:
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        if registry is not None and name not in registry.get(el.typeId).properties:
            raise DocumentError(f"属性不存在于类型 {el.typeId}: {name}")
        el.props[name] = copy.deepcopy(value)
        self.revision += 1

    def set_binding(self, screen_id: str, element_id: str, prop: str,
                    var_id: str | None, registry: SymbolRegistry | None = None) -> None:
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        if registry is not None and prop not in registry.get(el.typeId).bindings:
            raise DocumentError(f"图元 {el.typeId} 不支持绑定槽: {prop}")
        if var_id is None:
            el.bindings.pop(prop, None)
        else:
            if self.get_variable(var_id) is None:
                raise DocumentError(f"绑定变量不存在: {var_id}")
            el.bindings[prop] = var_id
        self.revision += 1

    def add_state_rule(self, screen_id: str, element_id: str, rule: StateRule,
                       registry: SymbolRegistry | None = None) -> None:
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        if registry is not None:
            props = registry.get(el.typeId).properties
            for key in rule.overrides:
                if key not in props:
                    raise DocumentError(f"状态规则覆盖属性不存在于 {el.typeId}: {key}")
        el.stateRules.append(rule)
        self.revision += 1

    # ---- 类型-实例同步（复用 P0 SymbolRegistry） --------------------------
    def sync_symbol_types(self, registry: SymbolRegistry,
                          *, screen_id: str | None = None) -> list[SyncReport]:
        """将 follow 模式元素跟随到库类型最新版本；detach 元素保持不变。"""
        reports: list[SyncReport] = []
        for sid, el in self.iter_elements(screen_id):
            inst = el.to_symbol_instance(registry)
            report = registry.sync_instance(inst)
            if report.changed:
                el.apply_symbol_instance(inst)
                reports.append(report)
        if reports:
            self.revision += 1
        return reports

    def detach_element(self, screen_id: str, element_id: str,
                       registry: SymbolRegistry) -> SyncReport:
        el = self.get_element(screen_id, element_id)
        if el is None:
            raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
        inst = el.to_symbol_instance(registry)
        report = registry.detach_instance(inst)
        el.apply_symbol_instance(inst)
        self.revision += 1
        return report

    # ---- 一致性校验（面向 P3 Validator 的地基） --------------------------
    def validate(self, registry: SymbolRegistry | None = None) -> list[ValidationIssue]:
        """返回所有 error / warning；空 errors 表示工程可编译。"""
        issues: list[ValidationIssue] = []
        add = issues.append
        m = self.manifest
        if m.theme not in THEMES:
            add(_issue("THEME_INVALID", "manifest.theme", f"主题非法: {m.theme}"))
        if m.canvasBase.width < 320 or m.canvasBase.height < 240:
            add(_issue("CANVAS_TOO_SMALL", "manifest.canvasBase", "画布最小尺寸 320×240"))

        self._validate_unique(issues, "connections", [c.id for c in self.connections])
        self._validate_unique(issues, "symbolTypes", [t.id for t in self.symbolTypes])
        self._validate_unique(issues, "variables", [v.id for v in self.variables])
        self._validate_unique(issues, "alarms", [a.id for a in self.alarms])
        self._validate_unique(issues, "screens", [s.id for s in self.screens])

        conn_ids = {c.id for c in self.connections}
        var_ids = {v.id for v in self.variables}
        screen_ids = {s.id for s in self.screens}

        for c in self.connections:
            p = f"connections[{c.id}]"
            if c.kind not in CONNECTION_KINDS:
                add(_issue("CONNECTION_KIND", p, f"连接类型非法: {c.kind}"))
            if c.pollHz <= 0 or c.pollHz > 1000:
                add(_issue("POLL_HZ", p + ".pollHz", "pollHz 应在 (0, 1000] 内"))

        addresses: set[tuple[str, str]] = set()
        for v in self.variables:
            p = f"variables[{v.id}]"
            if v.type not in TAG_TYPES:
                add(_issue("TAG_TYPE", p + ".type", f"变量类型非法: {v.type}"))
            if v.quality not in QUALITY_CODES:
                add(_issue("TAG_QUALITY", p + ".quality", f"质量码非法: {v.quality}"))
            if v.connection and conn_ids and v.connection not in conn_ids:
                add(_issue("TAG_CONNECTION", p + ".connection", f"连接不存在: {v.connection}"))
            if v.address:
                key = (v.connection, v.address)
                if key in addresses:
                    add(_issue("ADDRESS_CONFLICT", p + ".address",
                               f"连接 {v.connection} 下地址重复: {v.address}"))
                addresses.add(key)
            if v.sim is not None:
                if v.sim.wave not in SIM_WAVES:
                    add(_issue("SIM_WAVE", p + ".sim.wave", f"波形非法: {v.sim.wave}"))
                if v.sim.min > v.sim.max:
                    add(_issue("SIM_RANGE", p + ".sim", "sim.min 不得大于 sim.max"))
                if v.sim.period <= 0:
                    add(_issue("SIM_PERIOD", p + ".sim.period", "sim.period 必须为正数"))

        for a in self.alarms:
            p = f"alarms[{a.id}]"
            if a.variable not in var_ids:
                add(_issue("ALARM_TAG_MISSING", p + ".variable", f"报警引用未知变量: {a.variable}"))
            if a.kind not in ALARM_KINDS:
                add(_issue("ALARM_KIND", p + ".kind", f"报警类型非法: {a.kind}"))
            if not a.condition.strip():
                add(_issue("ALARM_CONDITION", p + ".condition", "报警条件不能为空"))
            if a.priority < 1 or a.priority > 9:
                add(_issue("ALARM_PRIORITY", p + ".priority", "报警优先级应在 1..9"))
            self._check_expression(a.condition, p + ".condition", add)

        self._validate_screen_masters(issues)

        for screen in self.screens:
            sp = f"screens[{screen.id}]"
            if screen.kind not in SCREEN_KINDS:
                add(_issue("SCREEN_KIND", sp + ".kind", f"画面类型非法: {screen.kind}"))
            if screen.masterId and screen.masterId not in screen_ids:
                add(_issue("MASTER_MISSING", sp + ".masterId", f"母版不存在: {screen.masterId}"))
            if screen.grid.size <= 0:
                add(_issue("GRID_SIZE", sp + ".grid.size", "网格尺寸必须为正数"))
            if len(screen.elements) > MAX_ELEMENTS_PER_SCREEN:
                add(_issue("PERF_BUDGET", sp + ".elements",
                           f"单屏图元 {len(screen.elements)} 超出预算 {MAX_ELEMENTS_PER_SCREEN}",
                           severity="warning"),)
            self._validate_unique(issues, sp + ".elements", [e.id for e in screen.elements])
            for el in screen.elements:
                self._validate_element(el, sp + f".elements[{el.id}]", var_ids, screen_ids, registry, add)
        return issues

    def errors(self, registry: SymbolRegistry | None = None) -> list[ValidationIssue]:
        return [i for i in self.validate(registry) if i.severity == "error"]

    @staticmethod
    def _validate_unique(issues: list[ValidationIssue], path: str, ids: list[str]) -> None:
        seen: set[str] = set()
        for ident in ids:
            if ident in seen:
                issues.append(_issue("DUPLICATE_ID", path, f"重复 id: {ident}"))
            seen.add(ident)

    def _validate_screen_masters(self, issues: list[ValidationIssue]) -> None:
        by_id = {s.id: s for s in self.screens}
        for screen in self.screens:
            chain: set[str] = {screen.id}
            cur = screen.masterId
            while cur:
                if cur in chain:
                    issues.append(_issue("MASTER_CYCLE", f"screens[{screen.id}].masterId",
                                         f"母版继承链存在循环: {' -> '.join(sorted(chain))} -> {cur}"))
                    break
                chain.add(cur)
                parent = by_id.get(cur)
                cur = parent.masterId if parent else None

    def _validate_element(self, el: ScreenElement, path: str, var_ids: set[str],
                          screen_ids: set[str], registry: SymbolRegistry | None,
                          add: Any) -> None:
        if el.w <= 0 or el.h <= 0:
            add(_issue("GEOMETRY_INVALID", path, "元素宽高必须为正数"))
        if el.symbolMode not in INSTANCE_MODES:
            add(_issue("SYMBOL_MODE", path + ".symbolMode", f"跟随模式非法: {el.symbolMode}"))
        if el.security.writeRole not in SECURITY_ROLES:
            add(_issue("SECURITY_ROLE", path + ".security.writeRole",
                       f"权限角色非法: {el.security.writeRole}"))

        manifest = None
        if registry is not None:
            try:
                manifest = registry.get(el.typeId)
            except Exception as exc:  # noqa: BLE001
                add(_issue("SYMBOL_UNKNOWN", path + ".typeId", str(exc)))
            else:
                if el.symbolMode == "follow" and el.typeVersion != manifest.version:
                    add(_issue("SYMBOL_VERSION", path + ".typeVersion",
                               f"跟随实例版本 {el.typeVersion} 与库版本 {manifest.version} 不一致"))
                errs = registry.validate_instance(el.to_symbol_instance(registry))
                for e in errs:
                    add(_issue("SYMBOL_INSTANCE", path, e))

        for key, value in el.props.items():
            if manifest is not None and key not in manifest.properties:
                add(_issue("PROP_UNKNOWN", path + f".props.{key}",
                           f"属性不存在于类型 {el.typeId}"))
                continue
            spec = manifest.properties.get(key) if manifest else None
            self._check_prop_value(value, path + f".props.{key}", spec, add)

        for prop, var_id in el.bindings.items():
            if manifest is not None and prop not in manifest.bindings:
                add(_issue("BINDING_SLOT", path + f".bindings.{prop}",
                           f"图元 {el.typeId} 不支持绑定槽 {prop}"))
            if var_id not in var_ids:
                add(_issue("BINDING_TAG_MISSING", path + f".bindings.{prop}",
                           f"绑定变量不存在: {var_id}"))

        for idx, rule in enumerate(el.stateRules):
            rp = path + f".stateRules[{idx}]"
            if not rule.when.strip():
                add(_issue("RULE_EMPTY", rp + ".when", "状态规则条件不能为空"))
            self._check_expression(rule.when, rp + ".when", add)
            for key, value in rule.overrides.items():
                if manifest is not None and key not in manifest.properties:
                    add(_issue("RULE_PROP_UNKNOWN", rp + f".overrides.{key}",
                               f"覆盖属性不存在于类型 {el.typeId}"))
                spec = manifest.properties.get(key) if manifest else None
                self._check_prop_value(value, rp + f".overrides.{key}", spec, add)

        screen_kinds = {s.id: s.kind for s in self.screens}
        for trigger, actions in el.actions.items():
            if not isinstance(actions, list):
                continue
            for idx, act in enumerate(actions):
                ap = path + f".actions[{trigger}][{idx}]"
                if not isinstance(act, dict):
                    add(_issue("ACTION_SHAPE", ap, "动作必须为 JSON 对象"))
                    continue
                kind = act.get("kind")
                if kind not in ACTION_KINDS:
                    add(_issue("ACTION_KIND", ap, f"动作类型非法: {kind!r}"))
                elif kind == "navigate" and act.get("target") not in screen_ids:
                    add(_issue("ACTION_TARGET", ap + ".target",
                               f"导航目标画面不存在: {act.get('target')!r}"))
                elif kind == "popup" and (act.get("target") not in screen_ids
                                          or screen_kinds.get(act.get("target")) != "popup"):
                    add(_issue("ACTION_POPUP_TARGET", ap + ".target",
                               f"弹窗目标不存在或非 popup 画面: {act.get('target')!r}"))
                elif kind == "setTag" and act.get("tag") not in var_ids:
                    add(_issue("ACTION_TAG", ap + ".tag",
                               f"写变量不存在: {act.get('tag')!r}"))
                elif kind == "macro":
                    # P3 受限宏切片：递延警告改为静态 shape/op/语句数校验；深层
                    # AST 白名单、表达式编译与步数预算由 core/macro.py 承担。
                    script = act.get("script")
                    if not isinstance(script, list) or not script:
                        add(_issue("ACTION_MACRO_SHAPE", ap + ".script",
                                   "受限宏脚本必须为非空语句数组"))
                    elif len(script) > MACRO_MAX_STATEMENTS:
                        add(_issue("ACTION_MACRO_BUDGET", ap + ".script",
                                   f"宏语句数 {len(script)} 超出预算 {MACRO_MAX_STATEMENTS}"))
                    else:
                        for sidx, stmt in enumerate(script):
                            if not isinstance(stmt, dict) or stmt.get("op") not in MACRO_OPS:
                                bad = (stmt.get("op") if isinstance(stmt, dict)
                                       else type(stmt).__name__)
                                add(_issue("ACTION_MACRO_OP", ap + f".script[{sidx}]",
                                           f"宏语句 op 非法: {bad!r}"))

    @staticmethod
    def _check_expression(expr: str, path: str, add: Any) -> None:
        if not isinstance(expr, str):
            return
        low = expr.lower()
        for token in _FORBIDDEN_EXPR_TOKENS:
            if token in low:
                add(_issue("EXPR_FORBIDDEN", path, f"表达式含禁止记号: {token!r}"))
                return

    @staticmethod
    def _check_prop_value(value: Any, path: str, spec: Any, add: Any) -> None:
        """按清单属性类型做静态检查与颜色令牌提示。"""
        is_color = (spec is not None and spec.type in {"token", "color"}) or (
            isinstance(value, str) and "color" in path.lower())
        if is_color and isinstance(value, str) and _HEX_COLOR_RE.match(value):
            add(_issue("COLOR_HEX", path, f"颜色应优先使用令牌而非裸 hex: {value}", severity="warning"))
        if spec is None:
            return
        expected = spec.type
        ok = True
        if expected == "string":
            ok = isinstance(value, str)
        elif expected == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))
        elif expected == "bool":
            ok = isinstance(value, bool)
        elif expected == "enum":
            ok = isinstance(value, str) and (not spec.choices or value in spec.choices)
        elif expected in {"token", "color", "var"}:
            ok = isinstance(value, str)
        if not ok:
            add(_issue("PROP_TYPE", path, f"属性值与类型 {expected} 不匹配: {value!r}"))
