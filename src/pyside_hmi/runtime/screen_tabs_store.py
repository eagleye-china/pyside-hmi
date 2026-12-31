# src/pyside_hmi/runtime/screen_tabs_store.py
"""多画面标签栏视图态单一写入口：基于 pyside-orbit ``NovaStore``。

Dogfooding 边界（与方案 §4 / §7 一致）：
- 标签列表、当前激活、诊断等交互态归 ``NovaStore``；画面真相仍在
  ``ProjectDocument.screens``，当前画面真相仍归 ``ViewportStore.active_screen``，
  本 store 只做单向投影与编排，不引入第二类真相；
- 新建/复制/关闭/重命名/改类型/排序委托 L2 ``ScreenTabController``，
  编辑经共享 ``CommandStack``，与拖放、选择、检查器、图层树共用同一栈；
- 切屏是**编排动作**：回写视口 → 清理选中 → 联动检查器/图层树/运行视图刷新，
  但不复制任何领域算法；
- 沿用 F-03 绕行（QML 信号 → ``@action`` 桥接）与 F-04 命名规避。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.commands import CommandStack
from ..core.document import SCREEN_KINDS, ProjectDocument
from ..core.screens import (
    SCREEN_KIND_LABELS, ScreenTabController, ScreenTabError,
)
from ..symbols.registry import SymbolRegistry
from .selection_store import SelectionStore
from .viewport_store import ViewportStore


@store("hmi:screens")
class ScreenTabsStore(NovaStore):
    """画面标签栏视图态；QML 通过 ``hmiScreens`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.tabs: list[dict[str, Any]] = []
        self.active_id: str = ""
        self.kind_options: list[dict[str, str]] = []
        self.references: list[str] = []
        self.last_created: str = ""
        self.message: str = ""
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._controller: ScreenTabController | None = None
        self._viewport: ViewportStore | None = None
        self._selection: SelectionStore | None = None
        self._layers: Any = None
        self._inspector: Any = None
        self._library: Any = None
        self._runtime_view: Any = None
        self._subscriptions: list[Any] = []
        self._panel_connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry,
             viewport: ViewportStore | None = None,
             selection: SelectionStore | None = None, *,
             stack: CommandStack | None = None,
             controller: ScreenTabController | None = None,
             layers: Any = None, inspector: Any = None,
             library: Any = None, runtime_view: Any = None) -> ScreenTabsStore:
        """绑定文档与联动 store；``stack`` 必须与其它面板共用同一实例。"""
        self._doc = doc
        self._registry = registry
        self._viewport = viewport
        self._selection = selection
        self._layers = layers
        self._inspector = inspector
        self._library = library
        self._runtime_view = runtime_view
        self._controller = controller or ScreenTabController(doc, registry, stack)
        self.patch(kind_options=[{"label": SCREEN_KIND_LABELS[k], "value": k}
                                 for k in sorted(SCREEN_KINDS)])
        if viewport is not None:
            self._subscriptions.append(viewport.subscribe(
                self._on_active_screen_changed, fields=("active_screen",)))
        self.refresh()
        return self

    # ---- 派生只读属性 ---------------------------------------------------
    @computed("tabs")
    def tab_count(self) -> int:
        return len(self.tabs)

    @computed("tabs", "active_id", "message")
    def status(self) -> str:
        if self.message:
            return "diagnostic"
        return f"screens:{self.active_id}:{len(self.tabs)}"

    # ---- 内部：刷新与跨面板编排 -----------------------------------------
    def _require_controller(self) -> ScreenTabController:
        if self._controller is None:
            raise RuntimeError("ScreenTabsStore 尚未 bind() 文档")
        return self._controller

    def _on_active_screen_changed(self, _name: str, _value: Any) -> None:
        self.refresh()

    @action
    def refresh(self) -> None:
        """由文档画面列表重新派生标签；不修改文档。"""
        active = (self._viewport.active_screen if self._viewport is not None
                  and self._viewport.active_screen else self.active_id)
        active = self._require_controller().resolve_active(active)
        tabs = self._require_controller().tabs(active_id=active)
        refs = self._doc.screen_references(active) if self._doc and active else []
        self.patch(tabs=[t.to_dict() for t in tabs], active_id=active,
                   references=list(refs))

    def _after_mutation(self, activate: str | None = None) -> str:
        """文档结构变更后同步所有视图态：切屏 → 清选中 → 各面板刷新。"""
        ctrl = self._require_controller()
        target = ctrl.resolve_active(activate or self.active_id)
        if self._viewport is not None and self._viewport.active_screen != target:
            self._viewport.set_active_screen(target)
        if self._selection is not None:
            self._selection.clear()  # 触发 _sync_selection：按新画面裁剪选中集
        if self._inspector is not None:
            self._inspector.refresh()
        if self._layers is not None:
            self._layers.refresh()
        if self._runtime_view is not None and self._runtime_view.screen != target:
            self._runtime_view.set_screen(target)
        self.refresh()
        return target

    def _guard(self, fn, *args: Any):
        try:
            return fn(*args)
        except (ScreenTabError, ValueError) as exc:
            self.patch(message=f"画面操作被拒绝: {exc}")
            return None

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def activate(self, screen_id: str) -> str:
        if self._doc is None or self._doc.get_screen(str(screen_id)) is None:
            self.patch(message=f"画面不存在: {screen_id}")
            return ""
        target = self._after_mutation(str(screen_id))
        self.patch(message="")
        return target

    @action
    def create(self, name: str = "", kind: str = "base",
               clone_from: str = "") -> str:
        try:
            cmd = self._require_controller().create(
                str(name), str(kind), clone_from=str(clone_from) or None)
        except (ScreenTabError, ValueError) as exc:
            self.patch(message=f"画面操作被拒绝: {exc}")
            return ""
        sid = cmd.screen.id
        self.patch(last_created=sid, message="")
        self._after_mutation(sid)
        return sid

    @action
    def duplicate(self, screen_id: str) -> str:
        cmd = self._guard(self._require_controller().duplicate, str(screen_id))
        if cmd is None:
            return ""
        sid = cmd.screen.id
        self.patch(last_created=sid, message="")
        self._after_mutation(sid)
        return sid

    @action
    def close(self, screen_id: str) -> str:
        ctrl = self._require_controller()
        try:
            next_id, _cmd = ctrl.close(str(screen_id))
        except (ScreenTabError, ValueError) as exc:
            self.patch(message=f"画面操作被拒绝: {exc}",
                       references=self._doc.screen_references(str(screen_id))
                       if self._doc else [])
            return ""
        self.patch(message="", last_created="")
        self._after_mutation(next_id)
        return next_id

    @action
    def rename(self, screen_id: str, name: str) -> None:
        if self._guard(self._require_controller().rename, str(screen_id), str(name)) is None:
            return
        self.patch(message="")
        self.refresh()

    @action
    def set_kind(self, screen_id: str, kind: str) -> None:
        if self._guard(self._require_controller().set_kind, str(screen_id), str(kind)) is None:
            return
        self.patch(message="")
        self.refresh()

    @action
    def move(self, screen_id: str, index: int) -> None:
        if self._guard(self._require_controller().move, str(screen_id), int(index)) is None:
            return
        self.patch(message="")
        self.refresh()

    @action
    def undo(self) -> None:
        self._require_controller().stack.undo()
        self._after_mutation()

    @action
    def redo(self) -> None:
        self._require_controller().stack.redo()
        self._after_mutation()

    # ---- QML ScreenTabBar 信号桥接（F-03 绕行） --------------------------
    def attach_panel(self, panel: Any) -> int:
        pairs = (
            (panel.tabActivated, self._on_activate),
            (panel.tabCreated, self._on_create),
            (panel.tabDuplicated, self._on_duplicate),
            (panel.tabClosed, self._on_close),
            (panel.tabRenamed, self._on_rename),
            (panel.tabKindChanged, self._on_kind),
            (panel.tabMoved, self._on_move),
            (panel.screensUndo, self._on_undo),
            (panel.screensRedo, self._on_redo),
        )
        for sig, slot in pairs:
            sig.connect(slot)
        self._panel_connections = list(pairs)
        return len(pairs)

    def detach_panel(self) -> None:
        for sig, slot in self._panel_connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._panel_connections = []

    def _on_activate(self, sid: str) -> None:
        self.activate(str(sid))

    def _on_create(self, name: str, kind: str) -> None:
        self.create(str(name), str(kind))

    def _on_duplicate(self, sid: str) -> None:
        self.duplicate(str(sid))

    def _on_close(self, sid: str) -> None:
        self.close(str(sid))

    def _on_rename(self, sid: str, name: str) -> None:
        self.rename(str(sid), str(name))

    def _on_kind(self, sid: str, kind: str) -> None:
        self.set_kind(str(sid), str(kind))

    def _on_move(self, sid: str, index: int) -> None:
        self.move(str(sid), int(index))

    def _on_undo(self) -> None:
        self.undo()

    def _on_redo(self) -> None:
        self.redo()

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        ctrl = self._controller
        return {**base, "active": self.active_id,
                "controller": ctrl.diagnostics() if ctrl else None,
                "subscribed": len(self._subscriptions)}
