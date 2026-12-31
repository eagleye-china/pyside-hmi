# src/pyside_hmi/runtime/library_store.py
"""图元库拖拽视图态单一写入口：基于 pyside-orbit ``NovaStore``。

Dogfooding 边界（与方案 §4 / §7 一致）：
- 检索词、分类、收藏、最近使用、拖拽虚影等交互态归 ``NovaStore``，QML 单向绑定消费；
- 目录与落点规划委托 L2 ``SymbolLibrary`` / ``LibraryDropController``，store 不复制
  搜索、吸附、ID 去冲突、Z 序算法；
- 落点提交经 ``CommandStack`` + ``AddElementsCommand``，与选择/检查器**共用同一栈**，
  保证 Ctrl+Z/Y 对一次拖入 100% 可逆；
- 沿用 F-03 绕行：QML 仅声明信号，由 ``attach_panel()`` 在 Python 侧桥接 ``@action``，
  ``detach_panel()`` 可完整退场。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.commands import CommandStack
from ..core.document import ProjectDocument
from ..core.library import RECENT_KIND, LibraryDropController, SymbolLibrary
from ..symbols.registry import SymbolRegistry
from .selection_store import SelectionStore
from .viewport_store import ViewportStore

RECENT_LIMIT = 8


@store("hmi:library")
class LibraryStore(NovaStore):
    """图元库面板与拖拽落点视图态；QML 通过 ``hmiLibrary`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.query: str = ""
        self.category: str = ""
        self.kind: str = ""
        self.favorites: list[str] = []
        self.recent: list[str] = []
        self.items: list[dict[str, Any]] = []
        self.categories: list[str] = []
        self.dragging: bool = False
        self.drag_type_id: str = ""
        self.ghost: dict[str, Any] = {}
        self.drop_valid: bool = False
        self.last_dropped: str = ""
        self.message: str = ""
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._library: SymbolLibrary | None = None
        self._controller: LibraryDropController | None = None
        self._selection: SelectionStore | None = None
        self._viewport: ViewportStore | None = None
        self._grid_size: float = 0
        self._panel_connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry,
             viewport: ViewportStore | None = None,
             selection: SelectionStore | None = None, *,
             stack: CommandStack | None = None,
             grid_size: float = 0) -> LibraryStore:
        """绑定文档/注册中心；``stack`` 应与选择、检查器共用同一实例。"""
        self._doc = doc
        self._registry = registry
        self._viewport = viewport
        self._selection = selection
        self._library = SymbolLibrary(registry)
        self._controller = LibraryDropController(doc, registry, stack)
        self._grid_size = float(grid_size)
        if grid_size <= 0 and doc.screens:
            self._grid_size = float(doc.screens[0].grid.size)
        self.patch(categories=self._library.categories())
        self._refresh_items()
        return self

    # ---- 派生只读属性 ---------------------------------------------------
    @computed("items")
    def result_count(self) -> int:
        return len(self.items)

    @computed("query", "category", "kind", "drag_type_id")
    def status(self) -> str:
        if self.drag_type_id:
            return f"dragging:{self.drag_type_id}"
        return f"{self.kind or 'all'}/{self.category or 'all'}:{self.query}"

    # ---- 内部：目录刷新与坐标转换 ---------------------------------------
    def _require_controller(self) -> LibraryDropController:
        if self._controller is None or self._library is None:
            raise RuntimeError("LibraryStore 尚未 bind() 文档")
        return self._controller

    def _screen_id(self) -> str:
        if self._selection is not None:
            return self._selection.diagnostics().get("screen", "")
        if self._viewport is not None and self._viewport.active_screen:
            return self._viewport.active_screen
        return self._doc.screens[0].id if self._doc and self._doc.screens else ""

    def _to_doc(self, view_x: float, view_y: float) -> tuple[float, float]:
        if self._viewport is not None:
            return self._viewport.to_document(view_x, view_y)
        return float(view_x), float(view_y)

    def _refresh_items(self) -> None:
        assert self._library is not None
        hits = self._library.search(self.query, category=self.category,
                                    kind=self.kind, favorites=self.favorites,
                                    recent=self.recent)
        fav = set(self.favorites)
        self.patch(items=[dict(i.to_dict(), favorite=i.id in fav) for i in hits])

    def _plan_doc(self, doc_x: float, doc_y: float, type_id: str | None = None):
        """L2 规划入口：仅接受文档坐标，不依赖 Qt。"""
        ctrl = self._require_controller()
        return ctrl.plan(self._screen_id(), type_id or self.drag_type_id,
                         float(doc_x), float(doc_y),
                         grid_size=self._grid_size, snap=self._grid_size > 0)

    def _plan_at(self, view_x: float, view_y: float, type_id: str | None = None):
        dx, dy = self._to_doc(view_x, view_y)
        return self._plan_doc(dx, dy, type_id)

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def set_query(self, text: str) -> None:
        self.patch(query=str(text))
        self._refresh_items()

    @action
    def set_category(self, category: str) -> None:
        self.patch(category="" if category in ("", "__all__") else str(category))
        self._refresh_items()

    @action
    def set_kind(self, kind: str) -> None:
        self.patch(kind="" if kind in ("", "__all__") else str(kind))
        self._refresh_items()

    @action
    def toggle_favorite(self, type_id: str) -> None:
        fav = list(self.favorites)
        if type_id in fav:
            fav.remove(type_id)
        else:
            fav.append(type_id)
        self.patch(favorites=fav)
        self._refresh_items()

    @action
    def begin_drag(self, type_id: str) -> None:
        if self._library is None or self._library.get(str(type_id)) is None:
            raise ValueError(f"未知图元类型: {type_id}")
        self.patch(dragging=True, drag_type_id=str(type_id), ghost={},
                   drop_valid=False, message="")

    @action
    def update_drag(self, view_x: float, view_y: float) -> None:
        if not self.dragging:
            return
        plan = self._plan_at(view_x, view_y)
        self.patch(ghost=plan.to_dict(), drop_valid=plan.valid,
                   message="" if plan.valid else plan.reason)

    @action
    def cancel_drag(self) -> None:
        self.patch(dragging=False, drag_type_id="", ghost={},
                   drop_valid=False, message="")

    def _commit_plan(self, plan: Any) -> str:
        """提交一份规划：一次命令 + 选中新元素 + 最近使用留痕。"""
        if not plan.valid:
            self.patch(dragging=False, drag_type_id="", ghost={},
                       drop_valid=False, message=plan.reason)
            return ""
        eid, _cmd = self._require_controller().commit(plan)
        self._record_recent(plan.type_id)
        if self._selection is not None:
            self._selection.select([eid])
        self.patch(dragging=False, drag_type_id="", ghost={}, drop_valid=False,
                   last_dropped=eid, message=f"已放置 {eid}")
        return eid

    @action
    def commit_drop(self, view_x: float, view_y: float) -> str:
        """松手落点：一次 AddElementsCommand + 选中新元素，无效落点零写入。"""
        return self._commit_plan(self._plan_at(view_x, view_y))

    @action
    def place_at_center(self, type_id: str) -> str:
        """双击/命令面板快捷放置：画布基准中心，走同一套规划与命令栈。"""
        if self._doc is None:
            raise RuntimeError("LibraryStore 尚未 bind() 文档")
        self.begin_drag(str(type_id))
        cx = float(self._doc.manifest.canvasBase.width) / 2.0
        cy = float(self._doc.manifest.canvasBase.height) / 2.0
        return self._commit_plan(self._plan_doc(cx, cy))

    def _record_recent(self, type_id: str) -> None:
        rec = [type_id, *[t for t in self.recent if t != type_id]][:RECENT_LIMIT]
        self.patch(recent=rec)
        if self.kind == RECENT_KIND:
            self._refresh_items()

    @action
    def undo(self) -> None:
        if self._selection is not None:
            self._selection.undo()
        else:
            self._require_controller().stack.undo()

    @action
    def redo(self) -> None:
        if self._selection is not None:
            self._selection.redo()
        else:
            self._require_controller().stack.redo()

    @action
    def clear_filters(self) -> None:
        self.patch(query="", category="", kind="")
        self._refresh_items()

    # ---- QML SymbolLibraryPanel 信号桥接（F-03 绕行） --------------------
    def attach_panel(self, panel: Any) -> int:
        """把 QML 面板信号连到 @action 受控入口；返回连接数，支持退场。"""
        pairs = (
            (panel.searchChanged, self._on_search),
            (panel.categorySelected, self._on_category),
            (panel.kindSelected, self._on_kind),
            (panel.favoriteToggled, self._on_favorite),
            (panel.dragStarted, self._on_drag_started),
            (panel.dragMoved, self._on_drag_moved),
            (panel.dragDropped, self._on_drag_dropped),
            (panel.dragCancelled, self._on_drag_cancelled),
            (panel.itemActivated, self._on_item_activated),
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

    def _on_search(self, text: str) -> None:
        self.set_query(str(text))

    def _on_category(self, category: str) -> None:
        self.set_category(str(category))

    def _on_kind(self, kind: str) -> None:
        self.set_kind(str(kind))

    def _on_favorite(self, type_id: str) -> None:
        self.toggle_favorite(str(type_id))

    def _on_drag_started(self, type_id: str) -> None:
        self.begin_drag(str(type_id))

    def _on_drag_moved(self, x: float, y: float) -> None:
        self.update_drag(float(x), float(y))

    def _on_drag_dropped(self, x: float, y: float) -> None:
        self.commit_drop(float(x), float(y))

    def _on_drag_cancelled(self) -> None:
        self.cancel_drag()

    def _on_item_activated(self, type_id: str) -> None:
        self.place_at_center(str(type_id))

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        ctrl = self._controller
        return {**base, "screen": self._screen_id(),
                "library": self._library.diagnostics() if self._library else None,
                "controller": ctrl.diagnostics() if ctrl else None,
                "favorites": list(self.favorites), "recent": list(self.recent)}
