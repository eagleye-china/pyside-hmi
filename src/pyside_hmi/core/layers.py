# src/pyside_hmi/core/layers.py
"""图层树内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1「项目树 … 图层树」与 HMI-3.00 工程树语义的开放实现：
- ``LayerTree`` 由 ``ProjectDocument`` + ``SymbolRegistry`` **单向派生**图层节点，
  绝不反向写文档；节点按 z 降序（顶层在上），支持中文/拼音/英文/类型检索与分组统计；
- ``LayerController`` 把显隐、锁定、重命名、Z 序重排、删除翻译为
  ``CommandStack`` 上的最小补丁命令，与 P2 拖放/检查器**共用同一栈**；
- 显隐/锁定落在 ``ScreenElement`` 的可选元数据上（默认态不序列化），
  因此保存/重载一致、Undo/Redo 可逆，且 ``SelectionController`` 会过滤隐藏/锁定图元。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..symbols.registry import SymbolRegistry, SymbolRegistryError
from .commands import (
    Command, CommandStack, ElementMetaPatchCommand, RemoveElementsCommand,
)
from .document import ProjectDocument, Screen, ScreenElement
from .library import KIND_LABELS, normalize_query, pinyin_initials
from .selection import Z_ACTIONS

LAYER_GROUP_MODES = frozenset({"kind", "category"})
MAX_LAYER_NAME = 64
_ACCENT_BY_KIND = {
    "Primitive": "info",
    "Industrial": "focusRing",
    "Composite": "positive",
}


class LayerError(ValueError):
    """图层操作非法（未知元素、错误动作、非法名称等）。"""


@dataclass(frozen=True)
class LayerNode:
    """供 QML Repeater 直接消费的扁平图层节点（文档坐标与 z 序只读镜像）。"""

    element_id: str
    name: str
    type_id: str
    type_name: str
    kind: str
    kind_label: str
    category: str
    group: str
    accent: str
    z: int
    visible: bool
    locked: bool
    selected: bool
    bindings: int
    rules: int
    geometry: dict[str, float]
    depth: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "elementId": self.element_id, "name": self.name,
            "typeId": self.type_id, "typeName": self.type_name,
            "kind": self.kind, "kindLabel": self.kind_label,
            "category": self.category, "group": self.group, "accent": self.accent,
            "z": self.z, "visible": self.visible, "locked": self.locked,
            "selected": self.selected, "bindings": self.bindings,
            "rules": self.rules, "geometry": dict(self.geometry),
            "depth": self.depth,
        }


@dataclass(frozen=True)
class LayerSnapshot:
    """一次图层派生结果；``nodes`` 已按显示顺序排序。"""

    screen_id: str
    nodes: list[LayerNode] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0
    hidden_count: int = 0
    locked_count: int = 0
    selected_count: int = 0
    max_z: int = -1
    query: str = ""
    group_by: str = "kind"

    def node_ids(self) -> list[str]:
        return [n.element_id for n in self.nodes]

    def node(self, element_id: str) -> LayerNode | None:
        return next((n for n in self.nodes if n.element_id == element_id), None)

    def index(self, element_id: str) -> int:
        return next((i for i, n in enumerate(self.nodes) if n.element_id == element_id), -1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "screenId": self.screen_id, "nodes": [n.to_dict() for n in self.nodes],
            "groups": [dict(g) for g in self.groups], "total": self.total,
            "hiddenCount": self.hidden_count, "lockedCount": self.locked_count,
            "selectedCount": self.selected_count, "maxZ": self.max_z,
            "query": self.query, "groupBy": self.group_by,
        }

    def diagnostics(self) -> dict[str, Any]:
        return {"screen": self.screen_id, "nodes": len(self.nodes),
                "total": self.total, "groups": len(self.groups),
                "hidden": self.hidden_count, "locked": self.locked_count,
                "selected": self.selected_count, "maxZ": self.max_z,
                "query": self.query, "groupBy": self.group_by}


class LayerTree:
    """文档 + 图元清单 → 图层视图模型的单向投影。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry | None = None) -> None:
        self.doc = doc
        self.registry = registry

    def _manifest(self, el: ScreenElement):
        if self.registry is None:
            return None
        try:
            return self.registry.get(el.typeId)
        except (SymbolRegistryError, KeyError):
            return None

    @staticmethod
    def _display_name(el: ScreenElement, manifest: Any) -> str:
        override = el.name or str(el.props.get("title") or el.props.get("cellName") or "")
        return override or (manifest.displayName if manifest is not None else el.typeId)

    @staticmethod
    def _haystack(*parts: str) -> str:
        texts = [p for p in parts if p]
        return " ".join([*texts, *[pinyin_initials(p) for p in texts]]).lower()

    def describe(self, screen_id: str, *, selected_ids: Iterable[str] = (),
                 query: str = "", group_by: str = "kind") -> LayerSnapshot:
        """派生图层树；``query`` 为多词 AND 模糊检索（含拼音首字母）。"""
        if group_by not in LAYER_GROUP_MODES:
            raise LayerError(f"未知分组模式: {group_by!r}（应为 {sorted(LAYER_GROUP_MODES)}）")
        screen: Screen = self.doc._require_screen(screen_id)
        selected = set(selected_ids)
        tokens = [t.lower() for t in normalize_query(query)]
        ordered = sorted(screen.elements, key=lambda e: (-e.z, e.id))
        total = len(ordered)
        max_z = max((e.z for e in ordered), default=-1)
        hidden = sum(1 for e in ordered if not e.visible)
        locked = sum(1 for e in ordered if e.locked)

        nodes: list[LayerNode] = []
        for el in ordered:
            manifest = self._manifest(el)
            kind = manifest.kind if manifest is not None else ""
            category = manifest.category if manifest is not None else ""
            kind_label = KIND_LABELS.get(kind, kind or "未知")
            group = kind_label if group_by == "kind" else (category or "未分类")
            display = self._display_name(el, manifest)
            if tokens:
                hay = self._haystack(display, el.id,
                                     el.typeId, manifest.displayName if manifest else "",
                                     kind_label, category)
                if not all(t in hay for t in tokens):
                    continue
            nodes.append(LayerNode(
                element_id=el.id, name=display, type_id=el.typeId,
                type_name=manifest.displayName if manifest is not None else el.typeId,
                kind=kind, kind_label=kind_label, category=category,
                group=group, accent=_ACCENT_BY_KIND.get(kind, "outlineStrong"),
                z=el.z, visible=bool(el.visible), locked=bool(el.locked),
                selected=el.id in selected, bindings=len(el.bindings),
                rules=len(el.stateRules),
                geometry={"x": el.x, "y": el.y, "w": el.w, "h": el.h},
            ))

        groups: list[dict[str, Any]] = []
        seen: dict[str, dict[str, Any]] = {}
        for node in nodes:
            entry = seen.get(node.group)
            if entry is None:
                entry = {"name": node.group, "count": 0, "accent": node.accent,
                         "hidden": 0, "locked": 0}
                seen[node.group] = entry
                groups.append(entry)
            entry["count"] += 1
            entry["hidden"] += 0 if node.visible else 1
            entry["locked"] += 1 if node.locked else 0
        return LayerSnapshot(
            screen_id=screen_id, nodes=nodes, groups=groups, total=total,
            hidden_count=hidden, locked_count=locked,
            selected_count=sum(1 for n in nodes if n.selected),
            max_z=max_z, query=str(query), group_by=group_by,
        )


class LayerController:
    """图层树编辑入口：所有写入经共享 CommandStack 的最小补丁命令。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
                 stack: CommandStack | None = None) -> None:
        self.doc = doc
        self.registry = registry
        self.stack = stack or CommandStack(doc)
        self.tree = LayerTree(doc, registry)

    def describe(self, screen_id: str, *, selected_ids: Iterable[str] = (),
                 query: str = "", group_by: str = "kind") -> LayerSnapshot:
        return self.tree.describe(screen_id, selected_ids=selected_ids,
                                  query=query, group_by=group_by)

    # ---- 内部 -----------------------------------------------------------
    def _require_element(self, screen_id: str, element_id: str) -> ScreenElement:
        el = self.doc.get_element(screen_id, element_id)
        if el is None:
            raise LayerError(f"元素不存在: {screen_id}/{element_id}")
        return el

    def _meta(self, screen_id: str, element_id: str, field_name: str,
              value: Any) -> ElementMetaPatchCommand | None:
        el = self._require_element(screen_id, element_id)
        before = getattr(el, field_name)
        if before == value:
            return None
        cmd = ElementMetaPatchCommand(screen_id, {element_id: {field_name: (before, value)}})
        return self.stack.execute(cmd)  # type: ignore[return-value]

    # ---- 受控编辑 -------------------------------------------------------
    def set_visible(self, screen_id: str, element_id: str,
                    visible: bool) -> ElementMetaPatchCommand | None:
        return self._meta(screen_id, element_id, "visible", bool(visible))

    def toggle_visible(self, screen_id: str, element_id: str) -> ElementMetaPatchCommand | None:
        el = self._require_element(screen_id, element_id)
        return self.set_visible(screen_id, element_id, not el.visible)

    def set_locked(self, screen_id: str, element_id: str,
                   locked: bool) -> ElementMetaPatchCommand | None:
        return self._meta(screen_id, element_id, "locked", bool(locked))

    def toggle_locked(self, screen_id: str, element_id: str) -> ElementMetaPatchCommand | None:
        el = self._require_element(screen_id, element_id)
        return self.set_locked(screen_id, element_id, not el.locked)

    def rename(self, screen_id: str, element_id: str,
               name: str) -> ElementMetaPatchCommand | None:
        clean = str(name).strip()
        if len(clean) > MAX_LAYER_NAME:
            raise LayerError(f"图层名称不得超过 {MAX_LAYER_NAME} 字符")
        return self._meta(screen_id, element_id, "name", clean)

    def reorder(self, screen_id: str, element_id: str,
                action: str) -> ElementMetaPatchCommand | None:
        """Z 序重排：front / back / forward / backward，与画布 Z 操作同口径。"""
        if action not in Z_ACTIONS:
            raise LayerError(f"未知 Z 序操作: {action!r}（应为 {sorted(Z_ACTIONS)}）")
        el = self._require_element(screen_id, element_id)
        zs = [e.z for e in self.doc._require_screen(screen_id).elements]
        z_min, z_max = min(zs), max(zs)
        target = {
            "front": z_max + 1, "back": z_min - 1,
            "forward": el.z + 1, "backward": el.z - 1,
        }[action]
        return self._meta(screen_id, element_id, "z", int(target))

    def set_z(self, screen_id: str, element_id: str,
              z: int) -> ElementMetaPatchCommand | None:
        return self._meta(screen_id, element_id, "z", int(z))

    def delete(self, screen_id: str, element_ids: Iterable[str]) -> Command | None:
        ids = list(dict.fromkeys(element_ids))
        if not ids:
            return None
        self.doc._require_screen(screen_id)
        els = [copy.deepcopy(self._require_element(screen_id, eid)) for eid in ids]
        return self.stack.execute(RemoveElementsCommand(screen_id, els))  # type: ignore[return-value]

    def diagnostics(self) -> dict[str, Any]:
        return {**self.stack.diagnostics(), "screens": len(self.doc.screens),
                "types": len(self.registry.all()) if self.registry else 0}
