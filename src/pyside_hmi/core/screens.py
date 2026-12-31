# src/pyside_hmi/core/screens.py
"""多画面标签内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.1「画面标签栏 [1#电解槽×][系列总览][+]」与博途五类画面的开放实现：
- ``ScreenTabCatalog`` 由 ``ProjectDocument.screens`` **单向派生**标签视图，
  数组顺序即标签顺序，不引入第二类画面真相（当前画面真相归 ``ViewportStore.active_screen``）；
- ``ScreenTabController`` 把新建、复制、关闭、重命名、改类型、拖动排序翻译为
  ``CommandStack`` 上的最小补丁命令，与拖放/选择/检查器/图层树**共用同一栈**；
- 关闭画面带工程护栏：至少保留一个画面，且母版/导航/弹窗引用未清理时拒绝关闭，
  避免产生悬空引用（与 ``ProjectDocument.validate`` 的引用校验同口径）。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from ..symbols.registry import SymbolRegistry
from .commands import (
    CommandStack, ScreenAddCommand, ScreenMoveCommand,
    ScreenPatchCommand, ScreenRemoveCommand,
)
from .document import SCREEN_KINDS, ProjectDocument, Screen

SCREEN_KIND_LABELS = {
    "base": "基础画面",
    "popup": "弹出画面",
    "master": "画面母版",
    "template": "画面模板",
    "widget": "用户控件",
}
_ACCENT_BY_KIND = {
    "base": "focusRing", "popup": "info", "master": "positive",
    "template": "warning", "widget": "outlineStrong",
}


class ScreenTabError(ValueError):
    """画面标签操作非法。"""


@dataclass(frozen=True)
class ScreenTab:
    """供 QML 标签栏消费的只读投影。"""

    id: str
    name: str
    kind: str
    kind_label: str
    accent: str
    index: int
    element_count: int
    hidden_count: int
    master_id: str
    closable: bool
    active: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "kind": self.kind,
            "kindLabel": self.kind_label, "accent": self.accent,
            "index": self.index, "elementCount": self.element_count,
            "hiddenCount": self.hidden_count, "masterId": self.master_id,
            "closable": self.closable, "active": self.active,
        }


class ScreenTabCatalog:
    """文档画面列表 → 标签视图模型的单向投影。"""

    def __init__(self, doc: ProjectDocument) -> None:
        self.doc = doc

    def tabs(self, *, active_id: str = "") -> list[ScreenTab]:
        closable = len(self.doc.screens) > 1
        return [
            ScreenTab(
                id=s.id, name=s.name, kind=s.kind,
                kind_label=SCREEN_KIND_LABELS.get(s.kind, s.kind),
                accent=_ACCENT_BY_KIND.get(s.kind, "outlineStrong"),
                index=i, element_count=len(s.elements),
                hidden_count=sum(1 for e in s.elements if not e.visible),
                master_id=s.masterId or "", closable=closable,
                active=(s.id == active_id) if active_id else i == 0,
            )
            for i, s in enumerate(self.doc.screens)
        ]

    def diagnostics(self) -> dict[str, Any]:
        return {"count": len(self.doc.screens),
                "kinds": sorted({s.kind for s in self.doc.screens}),
                "elements": sum(len(s.elements) for s in self.doc.screens)}


class ScreenTabController:
    """画面标签编辑入口：所有写入经共享 CommandStack。"""

    def __init__(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
                 stack: CommandStack | None = None) -> None:
        self.doc = doc
        self.registry = registry
        self.stack = stack or CommandStack(doc)
        self.catalog = ScreenTabCatalog(doc)

    def tabs(self, *, active_id: str = "") -> list[ScreenTab]:
        return self.catalog.tabs(active_id=active_id)

    def resolve_active(self, preferred: str = "") -> str:
        """当前画面失效时给出有效落位（供切屏/关闭后回写视图态）。"""
        if preferred and self.doc.get_screen(preferred) is not None:
            return preferred
        return next((s.id for s in self.doc.screens if s.kind == "base"),
                    self.doc.screens[0].id if self.doc.screens else "")

    # ---- 内部 -----------------------------------------------------------
    def _unique_id(self) -> str:
        existing = {s.id for s in self.doc.screens}
        n = 1
        while f"screen_{n}" in existing:
            n += 1
        return f"screen_{n}"

    def _index(self, screen_id: str) -> int:
        idx = next((i for i, s in enumerate(self.doc.screens) if s.id == screen_id), -1)
        if idx < 0:
            raise ScreenTabError(f"画面不存在: {screen_id}")
        return idx

    def _require_screen(self, screen_id: str) -> Screen:
        screen = self.doc.get_screen(screen_id)
        if screen is None:
            raise ScreenTabError(f"画面不存在: {screen_id}")
        return screen

    @staticmethod
    def _dedupe_elements(screen: Screen) -> None:
        """复制画面时消除元素 ID 冲突，保持新画面自洽。"""
        seen: set[str] = set()
        for el in screen.elements:
            if el.id in seen:
                base, n = el.id, 1
                while f"{base}_copy{n}" in seen:
                    n += 1
                el.id = f"{base}_copy{n}"
            seen.add(el.id)

    # ---- 受控编辑 -------------------------------------------------------
    def create(self, name: str = "", kind: str = "base", *,
               clone_from: str | None = None) -> ScreenAddCommand:
        """新建画面（可克隆现有画面）；ID 去冲突，一次命令可撤销。"""
        if kind not in SCREEN_KINDS:
            raise ScreenTabError(f"画面类型非法: {kind!r}（应为 {sorted(SCREEN_KINDS)}）")
        new_id = self._unique_id()
        default_name = f"新画面 {len(self.doc.screens) + 1}"
        if clone_from is not None:
            source = self._require_screen(clone_from)
            screen = copy.deepcopy(source)
            screen.id = new_id
            screen.name = str(name).strip() or f"{source.name} 副本"
            screen.kind = kind if kind != source.kind else screen.kind
            self._dedupe_elements(screen)
        else:
            screen = Screen(id=new_id, name=str(name).strip() or default_name, kind=kind)
        cmd = ScreenAddCommand(screen, index=None)
        self.stack.execute(cmd)
        return cmd  # type: ignore[return-value]

    def duplicate(self, screen_id: str) -> ScreenAddCommand:
        source = self._require_screen(screen_id)
        return self.create(f"{source.name} 副本", source.kind, clone_from=screen_id)

    def can_close(self, screen_id: str) -> tuple[bool, str]:
        """关闭护栏：至少一屏 + 无母版/导航/弹窗悬空引用。"""
        self._require_screen(screen_id)
        if len(self.doc.screens) <= 1:
            return False, "工程至少保留一个画面"
        refs = self.doc.screen_references(screen_id)
        if refs:
            return False, f"画面仍被 {len(refs)} 处引用（{refs[0]} …），请先清理母版或动作目标"
        return True, ""

    def close(self, screen_id: str) -> tuple[str, ScreenRemoveCommand]:
        """关闭画面，返回建议激活的相邻画面 ID；护栏不通过时抛异常。"""
        ok, reason = self.can_close(screen_id)
        if not ok:
            raise ScreenTabError(reason)
        idx = self._index(screen_id)
        remaining = [s.id for i, s in enumerate(self.doc.screens) if i != idx]
        next_active = remaining[min(idx, len(remaining) - 1)]
        screen = copy.deepcopy(self.doc.screens[idx])
        cmd = ScreenRemoveCommand(screen, index=idx)
        self.stack.execute(cmd)
        return next_active, cmd  # type: ignore[return-value]

    def rename(self, screen_id: str, name: str) -> ScreenPatchCommand:
        clean = str(name).strip()
        if not clean:
            raise ScreenTabError("画面名称不能为空")
        screen = self._require_screen(screen_id)
        cmd = ScreenPatchCommand(screen_id, {"name": (screen.name, clean)})
        self.stack.execute(cmd)
        return cmd  # type: ignore[return-value]

    def set_kind(self, screen_id: str, kind: str) -> ScreenPatchCommand:
        if kind not in SCREEN_KINDS:
            raise ScreenTabError(f"画面类型非法: {kind!r}")
        screen = self._require_screen(screen_id)
        cmd = ScreenPatchCommand(screen_id, {"kind": (screen.kind, kind)})
        self.stack.execute(cmd)
        return cmd  # type: ignore[return-value]

    def move(self, screen_id: str, index: int) -> ScreenMoveCommand:
        before = self._index(screen_id)
        after = max(0, min(len(self.doc.screens) - 1, int(index)))
        if before == after:
            raise ScreenTabError("标签位置未变化")
        cmd = ScreenMoveCommand(screen_id, before, after)
        self.stack.execute(cmd)
        return cmd  # type: ignore[return-value]

    def diagnostics(self) -> dict[str, Any]:
        return {**self.stack.diagnostics(), **self.catalog.diagnostics()}
