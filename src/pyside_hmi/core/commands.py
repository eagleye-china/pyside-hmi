# src/pyside_hmi/core/commands.py
"""可逆编辑命令栈（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.3 模型铁律：所有编辑经 ``CommandStack`` 支持 Undo/Redo，
并为后续 AI 协同（``nova-hmi-mcp``）提供可审计的变更记录。

设计约束：
- 命令保存**最小补丁**（如几何前后值），不做全文档快照，2000 图元下 Undo/Redo 保持毫秒级；
- ``apply`` 抛异常时命令不入栈，文档与栈状态保持一致；
- 连续微调/拖动可在合并窗口内按 ``merge_key`` 合并为单条命令，避免 Ctrl+Z 逐像素回退；
- 所有文档写入均调用 ``ProjectDocument`` 显式 API 并自然递增 ``revision``。
"""
from __future__ import annotations

import copy
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .document import DocumentError, ProjectDocument, Screen, ScreenElement
from ..symbols.registry import SymbolRegistry

Geometry = dict[str, float | int]
GeometryPatch = dict[str, tuple[Geometry, Geometry]]


class CommandError(ValueError):
    """命令构造或执行非法。"""


class Command(ABC):
    """单条可逆编辑命令。"""

    name: str = "command"
    merge_key: str = ""

    @abstractmethod
    def apply(self, doc: ProjectDocument) -> None:
        """将命令作用于文档；失败应抛异常且不产生副作用。"""

    @abstractmethod
    def revert(self, doc: ProjectDocument) -> None:
        """回滚命令作用，恢复文档到 apply 前状态。"""

    def merge(self, _other: Command) -> bool:
        """可否吸收后继同类命令；默认不合并。"""
        return False

    def detail(self) -> dict[str, Any]:
        return {}


@dataclass
class GeometryPatchCommand(Command):
    """批量修改一个或多个元素的几何（x/y/w/h/z）。"""

    screen_id: str
    patch: GeometryPatch
    label: str = "move"
    merge_key: str = ""
    name: str = "edit_geometry"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("GeometryPatchCommand 补丁不能为空")
        self.patch = {
            eid: (dict(before), dict(after))
            for eid, (before, after) in self.patch.items()
        }

    def apply(self, doc: ProjectDocument) -> None:
        for eid, (_before, after) in self.patch.items():
            doc.update_element_geometry(self.screen_id, eid,
                                        x=after["x"], y=after["y"],
                                        w=after["w"], h=after["h"], z=int(after["z"]))

    def revert(self, doc: ProjectDocument) -> None:
        for eid, (before, _after) in self.patch.items():
            doc.update_element_geometry(self.screen_id, eid,
                                        x=before["x"], y=before["y"],
                                        w=before["w"], h=before["h"], z=int(before["z"]))

    def merge(self, other: Command) -> bool:
        if (not isinstance(other, GeometryPatchCommand)
                or not self.merge_key or self.merge_key != other.merge_key
                or self.screen_id != other.screen_id
                or set(self.patch) != set(other.patch)):
            return False
        # 吸取后继 after，保留最初 before → 一次撤销回到拖动起点
        self.patch = {eid: (self.patch[eid][0], other.patch[eid][1])
                      for eid in self.patch}
        return True

    def detail(self) -> dict[str, Any]:
        first = next(iter(self.patch.values()))
        dx = first[1]["x"] - first[0]["x"]
        dy = first[1]["y"] - first[0]["y"]
        return {"label": self.label, "screen": self.screen_id,
                "count": len(self.patch), "dx": dx, "dy": dy}


@dataclass
class AddElementsCommand(Command):
    """批量新增元素（用于拖入图元、偏移复制）。"""

    screen_id: str
    elements: list[ScreenElement]
    registry: SymbolRegistry | None = None
    name: str = "add_elements"

    def __post_init__(self) -> None:
        if not self.elements:
            raise CommandError("AddElementsCommand 元素列表不能为空")
        self.elements = [copy.deepcopy(el) for el in self.elements]

    def apply(self, doc: ProjectDocument) -> None:
        for el in self.elements:
            doc.add_element(self.screen_id, copy.deepcopy(el), self.registry)

    def revert(self, doc: ProjectDocument) -> None:
        for el in reversed(self.elements):
            doc.remove_element(self.screen_id, el.id)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "ids": [e.id for e in self.elements],
                "count": len(self.elements)}


@dataclass
class RemoveElementsCommand(Command):
    """批量删除元素；按逆序移除、正序原样恢复。"""

    screen_id: str
    elements: list[ScreenElement]
    name: str = "remove_elements"

    def __post_init__(self) -> None:
        if not self.elements:
            raise CommandError("RemoveElementsCommand 元素列表不能为空")
        self.elements = [copy.deepcopy(el) for el in self.elements]

    def apply(self, doc: ProjectDocument) -> None:
        for el in reversed(self.elements):
            doc.remove_element(self.screen_id, el.id)

    def revert(self, doc: ProjectDocument) -> None:
        screen: Screen = doc._require_screen(self.screen_id)
        for el in self.elements:
            if screen.get_element(el.id) is not None:
                raise DocumentError(f"恢复元素时 id 冲突: {el.id}")
            screen.elements.append(copy.deepcopy(el))
        doc.revision += 1

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "ids": [e.id for e in self.elements],
                "count": len(self.elements)}


@dataclass
class BatchCommand(Command):
    """把多个命令组合为一次原子 Undo/Redo。"""

    label: str
    commands: list[Command] = field(default_factory=list)
    name: str = "batch"

    def __post_init__(self) -> None:
        if not self.commands:
            raise CommandError("BatchCommand 不能为空")

    def apply(self, doc: ProjectDocument) -> None:
        applied: list[Command] = []
        try:
            for cmd in self.commands:
                cmd.apply(doc)
                applied.append(cmd)
        except Exception:
            for cmd in reversed(applied):
                cmd.revert(doc)
            raise

    def revert(self, doc: ProjectDocument) -> None:
        for cmd in reversed(self.commands):
            cmd.revert(doc)

    def detail(self) -> dict[str, Any]:
        return {"label": self.label, "steps": [c.name for c in self.commands]}


class _Missing:
    """属性/绑定补丁中表示「键原先不存在」的哨兵（不进入 JSON 序列化）。"""
    __slots__ = ()

    def __deepcopy__(self, _memo: dict[int, Any]) -> _Missing:
        return self

    def __repr__(self) -> str:
        return "MISSING"


MISSING = _Missing()

PropertyPatch = dict[str, dict[str, tuple[Any, Any]]]
BindingPatch = dict[str, dict[str, tuple[str | None, str | None]]]
SecurityPatch = dict[str, tuple[dict[str, Any], dict[str, Any]]]


def _patch_element(doc: ProjectDocument, screen_id: str, element_id: str):
    el = doc.get_element(screen_id, element_id)
    if el is None:
        raise DocumentError(f"元素不存在: {screen_id}/{element_id}")
    return el


def _apply_property_patch(doc: ProjectDocument, screen_id: str,
                          patch: PropertyPatch, *, key: int) -> None:
    """``key=1`` 取 after，``key=0`` 取 before；一次命令仅递增一次 revision。"""
    changed = False
    for eid, fields in patch.items():
        el = _patch_element(doc, screen_id, eid)
        for name, pair in fields.items():
            value = pair[key]
            if value is MISSING:
                if name in el.props:
                    el.props.pop(name)
                    changed = True
            elif el.props.get(name, MISSING) != value:
                el.props[name] = copy.deepcopy(value)
                changed = True
    if changed:
        doc.revision += 1


def _apply_binding_patch(doc: ProjectDocument, screen_id: str,
                         patch: BindingPatch, *, key: int) -> None:
    changed = False
    for eid, slots in patch.items():
        el = _patch_element(doc, screen_id, eid)
        for prop, pair in slots.items():
            value = pair[key]
            if value is None:
                if prop in el.bindings:
                    el.bindings.pop(prop)
                    changed = True
            elif el.bindings.get(prop) != value:
                el.bindings[prop] = value
                changed = True
    if changed:
        doc.revision += 1


def _apply_security_patch(doc: ProjectDocument, screen_id: str,
                          patch: SecurityPatch, *, key: int) -> None:
    from .document import ElementSecurity
    changed = False
    for eid, pair in patch.items():
        el = _patch_element(doc, screen_id, eid)
        target = ElementSecurity.from_dict(pair[key])
        if el.security != target:
            el.security = target
            changed = True
    if changed:
        doc.revision += 1


@dataclass
class PropertyPatchCommand(Command):
    """P2 属性检查器：批量设置/清除元素属性覆盖（最小补丁，非全量快照）。"""

    screen_id: str
    patch: PropertyPatch
    merge_key: str = ""
    name: str = "set_property"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("PropertyPatchCommand 补丁不能为空")
        self.patch = {eid: {k: (copy.deepcopy(v[0]), copy.deepcopy(v[1]))
                            for k, v in fields.items()}
                      for eid, fields in self.patch.items()}

    def apply(self, doc: ProjectDocument) -> None:
        _apply_property_patch(doc, self.screen_id, self.patch, key=1)

    def revert(self, doc: ProjectDocument) -> None:
        _apply_property_patch(doc, self.screen_id, self.patch, key=0)

    def merge(self, other: Command) -> bool:
        if (not isinstance(other, PropertyPatchCommand)
                or not self.merge_key or self.merge_key != other.merge_key
                or self.screen_id != other.screen_id
                or set(self.patch) != set(other.patch)):
            return False
        merged: PropertyPatch = {}
        for eid, fields in self.patch.items():
            other_fields = other.patch[eid]
            merged[eid] = {k: (v[0], other_fields[k][1]) for k, v in fields.items()
                           if k in other_fields}
            for k, v in other_fields.items():
                if k not in merged[eid]:
                    merged[eid][k] = (MISSING, v[1])
        self.patch = merged
        return True

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id,
                "fields": {eid: list(fields) for eid, fields in self.patch.items()}}


@dataclass
class BindingPatchCommand(Command):
    """P2 属性检查器：批量设置/清除绑定槽（``None`` 表示解绑）。"""

    screen_id: str
    patch: BindingPatch
    name: str = "set_binding"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("BindingPatchCommand 补丁不能为空")

    def apply(self, doc: ProjectDocument) -> None:
        _apply_binding_patch(doc, self.screen_id, self.patch, key=1)

    def revert(self, doc: ProjectDocument) -> None:
        _apply_binding_patch(doc, self.screen_id, self.patch, key=0)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id,
                "slots": {eid: list(slots) for eid, slots in self.patch.items()}}


@dataclass
class SecurityPatchCommand(Command):
    """P2 属性检查器：批量修改元素权限（写角色 / 二次确认）。"""

    screen_id: str
    patch: SecurityPatch
    name: str = "set_security"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("SecurityPatchCommand 补丁不能为空")

    def apply(self, doc: ProjectDocument) -> None:
        _apply_security_patch(doc, self.screen_id, self.patch, key=1)

    def revert(self, doc: ProjectDocument) -> None:
        _apply_security_patch(doc, self.screen_id, self.patch, key=0)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "ids": list(self.patch)}


# ---- 图层树 / 多画面标签（P2 阶段二）------------------------------------
LAYER_META_FIELDS = frozenset({"name", "visible", "locked", "z"})
MetaPatch = dict[str, dict[str, tuple[Any, Any]]]
ScreenMetaPatch = dict[str, tuple[Any, Any]]


def _apply_meta_patch(doc: ProjectDocument, screen_id: str,
                      patch: MetaPatch, *, key: int) -> None:
    """图层元数据最小补丁：一次命令仅递增一次 revision。"""
    changed = False
    for eid, fields in patch.items():
        el = _patch_element(doc, screen_id, eid)
        for field, pair in fields.items():
            value = pair[key]
            if getattr(el, field) != value:
                setattr(el, field, value)
                changed = True
    if changed:
        doc.revision += 1


@dataclass
class ElementMetaPatchCommand(Command):
    """图层树：名称 / 显隐 / 锁定 / Z 序的最小补丁，与拖放共用同一栈。"""

    screen_id: str
    patch: MetaPatch
    name: str = "set_layer_meta"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("ElementMetaPatchCommand 补丁不能为空")
        for eid, fields in self.patch.items():
            unknown = set(fields) - LAYER_META_FIELDS
            if unknown:
                raise CommandError(f"图层元数据字段非法: {sorted(unknown)}")
        self.patch = {eid: {k: (copy.deepcopy(v[0]), copy.deepcopy(v[1]))
                            for k, v in fields.items()}
                      for eid, fields in self.patch.items()}

    def apply(self, doc: ProjectDocument) -> None:
        _apply_meta_patch(doc, self.screen_id, self.patch, key=1)

    def revert(self, doc: ProjectDocument) -> None:
        _apply_meta_patch(doc, self.screen_id, self.patch, key=0)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id,
                "fields": {eid: list(fields) for eid, fields in self.patch.items()}}


@dataclass
class ScreenAddCommand(Command):
    """多画面标签：新建 / 复制画面（按位置插入，Undo 精确移除）。"""

    screen: Screen
    index: int | None = None
    name: str = "add_screen"

    def __post_init__(self) -> None:
        self.screen = copy.deepcopy(self.screen)

    def apply(self, doc: ProjectDocument) -> None:
        doc.insert_screen(copy.deepcopy(self.screen), self.index)

    def revert(self, doc: ProjectDocument) -> None:
        doc.remove_screen(self.screen.id)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen.id, "index": self.index,
                "elements": len(self.screen.elements)}


@dataclass
class ScreenRemoveCommand(Command):
    """多画面标签：关闭画面（记录原位置与完整内容，Redo/Undo 均可还原）。"""

    screen: Screen
    index: int = 0
    name: str = "remove_screen"

    def __post_init__(self) -> None:
        self.screen = copy.deepcopy(self.screen)

    def apply(self, doc: ProjectDocument) -> None:
        doc.remove_screen(self.screen.id)

    def revert(self, doc: ProjectDocument) -> None:
        doc.insert_screen(copy.deepcopy(self.screen), self.index)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen.id, "index": self.index}


@dataclass
class ScreenPatchCommand(Command):
    """多画面标签：重命名 / 改类型 / 改母版的最小补丁。"""

    screen_id: str
    patch: ScreenMetaPatch
    name: str = "set_screen_meta"

    def __post_init__(self) -> None:
        if not self.patch:
            raise CommandError("ScreenPatchCommand 补丁不能为空")
        allowed = {"name", "kind", "masterId"}
        unknown = set(self.patch) - allowed
        if unknown:
            raise CommandError(f"画面元数据字段非法: {sorted(unknown)}")

    def apply(self, doc: ProjectDocument) -> None:
        doc.patch_screen(self.screen_id, {k: v[1] for k, v in self.patch.items()})

    def revert(self, doc: ProjectDocument) -> None:
        doc.patch_screen(self.screen_id, {k: v[0] for k, v in self.patch.items()})

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "fields": list(self.patch)}


@dataclass
class ScreenMoveCommand(Command):
    """多画面标签：拖动调整标签顺序（记录前后位置）。"""

    screen_id: str
    before: int
    after: int
    name: str = "move_screen"

    def apply(self, doc: ProjectDocument) -> None:
        doc.move_screen(self.screen_id, self.after)

    def revert(self, doc: ProjectDocument) -> None:
        doc.move_screen(self.screen_id, self.before)

    def detail(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "from": self.before, "to": self.after}


@dataclass(frozen=True)
class AuditEntry:
    """命令执行/撤销/重做审计条目。"""
    seq: int
    action: str
    name: str
    timestamp: float
    detail: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "action": self.action, "name": self.name,
                "timestamp": self.timestamp, "detail": copy.deepcopy(self.detail)}


class CommandStack:
    """单个工程文档的可逆命令栈与审计器。"""

    def __init__(self, doc: ProjectDocument, *, max_depth: int = 200,
                 merge_window_ms: float = 150.0) -> None:
        if max_depth < 1:
            raise CommandError("max_depth 必须为正整数")
        self.doc = doc
        self.max_depth = int(max_depth)
        self.merge_window_ms = float(merge_window_ms)
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self._times: list[float] = []
        self._audit: list[AuditEntry] = []
        self._seq = 0

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_depth(self) -> int:
        return len(self._undo)

    @property
    def redo_depth(self) -> int:
        return len(self._redo)

    @property
    def revision(self) -> int:
        return self.doc.revision

    def execute(self, cmd: Command) -> Command:
        """执行命令并压栈；失败时异常透传且栈不变。"""
        cmd.apply(self.doc)
        now = time.monotonic()
        merged = False
        if (cmd.merge_key and self._undo
                and (now - self._times[-1]) * 1000.0 <= self.merge_window_ms
                and self._undo[-1].merge(cmd)):
            merged = True
        else:
            self._undo.append(cmd)
            self._times.append(now)
            if len(self._undo) > self.max_depth:
                self._undo.pop(0)
                self._times.pop(0)
        self._redo.clear()
        self._record("merge" if merged else "execute", cmd)
        return self._undo[-1]

    def undo(self) -> Command | None:
        if not self._undo:
            return None
        cmd = self._undo.pop()
        self._times.pop()
        cmd.revert(self.doc)
        self._redo.append(cmd)
        self._record("undo", cmd)
        return cmd

    def redo(self) -> Command | None:
        if not self._redo:
            return None
        cmd = self._redo.pop()
        cmd.apply(self.doc)
        self._undo.append(cmd)
        self._times.append(time.monotonic())
        if len(self._undo) > self.max_depth:
            self._undo.pop(0)
            self._times.pop(0)
        self._record("redo", cmd)
        return cmd

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._times.clear()

    def audit_log(self) -> list[dict[str, Any]]:
        return [entry.to_dict() for entry in self._audit]

    def diagnostics(self) -> dict[str, Any]:
        return {"undoDepth": self.undo_depth, "redoDepth": self.redo_depth,
                "maxDepth": self.max_depth, "auditCount": len(self._audit),
                "documentRevision": self.doc.revision}

    def _record(self, action: str, cmd: Command) -> None:
        self._seq += 1
        self._audit.append(AuditEntry(
            seq=self._seq, action=action, name=cmd.name,
            timestamp=time.time(), detail=cmd.detail()))
        if len(self._audit) > self.max_depth * 4:
            del self._audit[:len(self._audit) - self.max_depth * 4]
