# src/pyside_hmi/core/inspector.py
"""博途式属性检查器内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1「博途式检查器」与 §8 P2「属性检查器」落地：
- 六大分组（常规 / 几何 / 外观 / 动画 / 事件 / 权限），选中即联动；
- 字段描述由 ``SymbolManifest.properties`` + 元素几何 + 绑定 + 状态规则 + 动作 +
  权限**单向派生**，QML 不复制任何属性语义；
- 变量可绑定到清单声明的绑定槽（``BindingPatchCommand``），绑定槽元信息随字段下发；
- 所有写经 ``CommandStack`` 的最小补丁命令，Ctrl+Z/Y 精确可逆；
- 颜色/令牌字段拒绝裸 hex，与 ``ProjectDocument.validate`` 的 COLOR_HEX 口径一致。
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from typing import Any

from .commands import (
    MISSING,
    BindingPatchCommand,
    Command,
    CommandStack,
    GeometryPatchCommand,
    PropertyPatchCommand,
    SecurityPatchCommand,
)
from .document import (
    SECURITY_ROLES,
    DocumentError,
    ProjectDocument,
    ScreenElement,
)
from ..symbols.registry import SymbolRegistry, SymbolRegistryError

GROUP_ORDER = ("常规", "几何", "外观", "动画", "事件", "权限")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$")


class InspectorError(ValueError):
    """检查器字段读写非法。"""


def _group_of(source_group: str) -> str:
    """清单 group → 六大标准分组；未列出的归入「常规」并保留来源留痕。"""
    return source_group if source_group in GROUP_ORDER else "常规"


@dataclass(frozen=True)
class InspectorField:
    """单个可编辑/只读字段；``name`` 为跨 QML↔Python 的稳定键。"""

    name: str
    label: str
    group: str
    type: str
    value: Any
    default: Any = None
    unit: str = ""
    choices: tuple[str, ...] = ()
    readonly: bool = False
    bindable: bool = False
    binding: str = ""
    sourceGroup: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "label": self.label, "group": self.group,
            "type": self.type, "value": self.value, "default": self.default,
            "unit": self.unit, "choices": list(self.choices),
            "readonly": self.readonly, "bindable": self.bindable,
            "binding": self.binding, "sourceGroup": self.sourceGroup,
        }


@dataclass(frozen=True)
class InspectorSchema:
    """选中元素的完整检查器描述（QML 单向消费）。"""

    screen_id: str
    element_id: str
    type_id: str
    typeVersion: str
    symbolMode: str
    displayName: str
    fields: tuple[InspectorField, ...] = ()
    groups: tuple[dict[str, Any], ...] = ()
    variables: tuple[str, ...] = ()

    def field(self, name: str) -> InspectorField | None:
        return next((f for f in self.fields if f.name == name), None)

    def values(self) -> dict[str, Any]:
        return {f.name: f.value for f in self.fields}

    def bindings(self) -> dict[str, str]:
        return {f.name.split("props.", 1)[1]: f.binding
                for f in self.fields if f.bindable and f.binding}

    def to_dict(self) -> dict[str, Any]:
        return {
            "screenId": self.screen_id, "elementId": self.element_id,
            "typeId": self.type_id, "typeVersion": self.typeVersion,
            "symbolMode": self.symbolMode, "displayName": self.displayName,
            "fields": [f.to_dict() for f in self.fields],
            "groups": [copy.deepcopy(g) for g in self.groups],
            "variables": list(self.variables),
        }


def _coerce(field: InspectorField, value: Any) -> Any:
    """按字段类型归一化 QML 传入值；非法值抛 ``InspectorError``。"""
    t = field.type
    if t in ("number", "int"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)):
            raise InspectorError(f"字段 {field.name} 需要有限数值，收到 {value!r}")
        num = float(value)
        if t == "int":
            return int(num)
        return num
    if t == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise InspectorError(f"字段 {field.name} 需要布尔值，收到 {value!r}")
    if not isinstance(value, str):
        raise InspectorError(f"字段 {field.name} 需要字符串，收到 {value!r}")
    if t == "enum" and field.choices and value not in field.choices:
        raise InspectorError(f"字段 {field.name} 取值 {value!r} 不在 {list(field.choices)}")
    if t in ("token", "color") and _HEX_COLOR_RE.match(value):
        raise InspectorError(f"字段 {field.name} 应使用 NovaTheme/安全色令牌，不接受裸 hex: {value}")
    return value


class InspectorController:
    """检查器字段派生与受控编辑内核；视图态由 ``InspectorStore`` 持有。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
                 stack: CommandStack | None = None) -> None:
        self.doc = doc
        self.registry = registry
        self.stack = stack or CommandStack(doc)

    def _element(self, screen_id: str, element_id: str) -> ScreenElement:
        el = self.doc.get_element(screen_id, element_id)
        if el is None:
            raise InspectorError(f"元素不存在: {screen_id}/{element_id}")
        return el

    def _manifest(self, el: ScreenElement):
        if self.registry is None:
            return None
        try:
            return self.registry.get(el.typeId)
        except SymbolRegistryError:
            return None

    def describe(self, screen_id: str, element_id: str) -> InspectorSchema:
        """由文档 + 清单派生字段描述，不修改文档。"""
        el = self._element(screen_id, element_id)
        manifest = self._manifest(el)
        fields: list[InspectorField] = []
        add = fields.append
        variables = tuple(sorted(v.id for v in self.doc.variables))

        # ── 常规：类型-实例元信息（只读） + 清单「常规/数据」属性 ──────────
        add(InspectorField("type.id", "图元类型", "常规", "string",
                           el.typeId, readonly=True))
        add(InspectorField("type.version", "库版本", "常规", "string",
                           el.typeVersion, readonly=True))
        add(InspectorField("type.mode", "跟随模式", "常规", "enum",
                           el.symbolMode, choices=("follow", "detach"), readonly=True))
        add(InspectorField("type.elementId", "元素 ID", "常规", "string",
                           el.id, readonly=True))

        resolved: dict[str, Any] = {}
        if manifest is not None:
            resolved = self.registry.resolved_properties(el.to_symbol_instance(self.registry))
            for name, spec in manifest.properties.items():
                group = _group_of(spec.group)
                if group in ("几何", "动画", "事件", "权限"):
                    group = "常规"
                value = resolved.get(name, spec.default)
                add(InspectorField(
                    name=f"props.{name}", label=name, group=group,
                    type=spec.type, value=copy.deepcopy(value),
                    default=copy.deepcopy(spec.default), unit=spec.unit or "",
                    choices=tuple(spec.choices),
                    bindable=name in manifest.bindings,
                    binding=el.bindings.get(name, ""),
                    sourceGroup=spec.group,
                ))

        # ── 几何：唯一可写坐标源 ────────────────────────────────────────
        for key, label, typ in (("x", "X", "number"), ("y", "Y", "number"),
                                ("w", "宽", "number"), ("h", "高", "number"),
                                ("z", "层级", "int")):
            add(InspectorField(f"geometry.{key}", label, "几何", typ,
                               getattr(el, key), unit="px" if key != "z" else ""))

        # ── 动画 / 事件：只读摘要（完整编辑属 P3） ──────────────────────
        add(InspectorField("state.ruleCount", "状态规则", "动画", "int",
                           len(el.stateRules), readonly=True))
        add(InspectorField("state.summary", "规则条件", "动画", "string",
                           " | ".join(r.when for r in el.stateRules), readonly=True))
        actions = sum(len(v) for v in el.actions.values())
        add(InspectorField("action.count", "动作数", "事件", "int",
                           actions, readonly=True))
        add(InspectorField("action.summary", "触发", "事件", "string",
                           " | ".join(sorted(el.actions)), readonly=True))

        # ── 权限：写角色与二次确认 ──────────────────────────────────────
        add(InspectorField("security.writeRole", "写角色", "权限", "enum",
                           el.security.writeRole, choices=tuple(sorted(SECURITY_ROLES))))
        add(InspectorField("security.confirm", "写二次确认", "权限", "bool",
                           el.security.confirm))

        groups: list[dict[str, Any]] = []
        for name in GROUP_ORDER:
            group_fields = [f.to_dict() for f in fields if f.group == name]
            if group_fields:
                groups.append({"name": name, "fields": group_fields})
        return InspectorSchema(
            screen_id=screen_id, element_id=element_id, type_id=el.typeId,
            typeVersion=el.typeVersion, symbolMode=el.symbolMode,
            displayName=manifest.displayName if manifest else el.typeId,
            fields=tuple(fields), groups=tuple(groups), variables=variables,
        )

    def set_field(self, screen_id: str, element_id: str,
                  name: str, value: Any) -> Command:
        """按字段名提交最小补丁命令；只读字段与非法值拒绝执行。"""
        schema = self.describe(screen_id, element_id)
        field = schema.field(name)
        if field is None:
            raise InspectorError(f"未知字段: {name}")
        if field.readonly:
            raise InspectorError(f"字段只读: {name}")
        target = _coerce(field, value)
        el = self._element(screen_id, element_id)
        if name.startswith("geometry."):
            key = name.split(".", 1)[1]
            after = dict(el.geometry)
            after[key] = target
            if after["w"] <= 0 or after["h"] <= 0:
                raise InspectorError("元素宽高必须为正数")
            cmd = GeometryPatchCommand(screen_id, {element_id: (dict(el.geometry), after)},
                                       label=f"inspect:{name}",
                                       merge_key=f"inspect:{screen_id}:{element_id}:{name}")
        elif name.startswith("props."):
            prop = name.split(".", 1)[1]
            before = el.props.get(prop, MISSING)
            if before == target:
                raise InspectorError(f"字段值未变化: {name}")
            cmd = PropertyPatchCommand(screen_id, {element_id: {prop: (before, target)}},
                                       merge_key=f"inspect:{screen_id}:{element_id}:{name}")
        elif name.startswith("security."):
            before = el.security.to_dict()
            after = dict(before)
            after[name.split(".", 1)[1]] = target
            if before == after:
                raise InspectorError(f"字段值未变化: {name}")
            cmd = SecurityPatchCommand(screen_id, {element_id: (before, after)})
        else:
            raise InspectorError(f"字段不可编辑: {name}")
        return self.stack.execute(cmd)

    def set_binding(self, screen_id: str, element_id: str,
                    prop: str, var_id: str | None) -> Command:
        """绑定/解绑绑定槽；``var_id`` 为 None 或空串表示解绑。"""
        el = self._element(screen_id, element_id)
        manifest = self._manifest(el)
        if manifest is not None and prop not in manifest.bindings:
            raise InspectorError(f"图元 {el.typeId} 不支持绑定槽: {prop}")
        new = var_id if var_id else None
        if new is not None and self.doc.get_variable(new) is None:
            raise InspectorError(f"绑定变量不存在: {new}")
        before = el.bindings.get(prop)
        if before == new:
            raise InspectorError(f"绑定未变化: {prop}")
        cmd = BindingPatchCommand(screen_id, {element_id: {prop: (before, new)}})
        return self.stack.execute(cmd)

    def diagnostics(self) -> dict[str, Any]:
        return self.stack.diagnostics()
