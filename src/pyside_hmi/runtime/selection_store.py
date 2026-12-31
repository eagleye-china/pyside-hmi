# src/pyside_hmi/runtime/selection_store.py
"""选择/拖动视图态单一写入口：基于 pyside-orbit ``NovaStore`` 的交互状态。

Dogfooding 边界（与旗舰版方案 §4 / §6.2 / §7 一致）：
- 选中集、参考线、拖动预览、手柄等交互态归 ``NovaStore``，由 QML 单向绑定消费；
- 文档几何由 ``SelectionController`` 经 ``CommandStack`` 提交，视图态不复制几何公式；
- 拖动过程仅更新 ``preview`` 与 ``guides``，不触碰 ``ProjectDocument``，松手时一次提交；
- ``ViewportStore`` 的 ``selected_ids`` 仅为供画布层消费的只读镜像，真相归本 store。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.document import ProjectDocument
from ..core.selection import HANDLES, SelectionController
from ..core.viewport import Rect
from ..symbols.registry import SymbolRegistry
from .viewport_store import ViewportStore


@store("hmi:selection")
class SelectionStore(NovaStore):
    """画布选择/拖动交互态 store；QML 通过 ``hmiSelection`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.selected_ids: list[str] = []
        self.dragging: bool = False
        self.marquee_active: bool = False
        self.active_handle: str = ""
        self.snap_enabled: bool = True
        self.grid_snap: bool = True
        self.grid_size: int = 10
        self.guides: list[dict[str, Any]] = []
        self.bounds_dict: dict[str, float] = {}
        self.handles_dict: list[dict[str, Any]] = []
        self.preview: dict[str, Any] = {}
        self._doc: ProjectDocument | None = None
        self._controller: SelectionController | None = None
        self._viewport: ViewportStore | None = None
        self._origin: tuple[float, float] = (0.0, 0.0)
        self._marquee_additive: bool = False
        self._overlay_connections: list[tuple[Any, Any]] = []

    @action
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry | None = None,
             viewport: ViewportStore | None = None,
             *, controller: SelectionController | None = None) -> SelectionStore:
        """绑定文档与可选视口；不修改文档。"""
        self._doc = doc
        self._viewport = viewport
        self._controller = controller or SelectionController(doc, registry)
        self.grid_size = int(doc.screens[0].grid.size) if doc.screens else 10
        self._sync_selection()
        return self

    # ---- 派生只读属性（@computed 只依赖叶子字段） ------------------------
    @computed("selected_ids")
    def count(self) -> int:
        return len(self.selected_ids)

    @computed("selected_ids", "dragging")
    def status(self) -> str:
        if self.dragging:
            return "dragging"
        return f"selected:{len(self.selected_ids)}"

    # ---- 内部坐标与状态同步 --------------------------------------------
    def _require_controller(self) -> SelectionController:
        if self._controller is None:
            raise RuntimeError("SelectionStore 尚未 bind() 文档")
        return self._controller

    def _screen_id(self) -> str:
        if self._viewport is not None and self._viewport.active_screen:
            return self._viewport.active_screen
        if self._doc is not None and self._doc.screens:
            return self._doc.screens[0].id
        return ""

    def _to_doc(self, view_x: float, view_y: float) -> tuple[float, float]:
        if self._viewport is not None:
            return self._viewport.to_document(view_x, view_y)
        return float(view_x), float(view_y)

    def _sync_selection(self) -> None:
        ctrl = self._require_controller()
        sid = self._screen_id()
        if sid:
            ctrl.prune_selection(sid)
        ids = list(ctrl.selected_ids)
        bounds = ctrl.bounds(sid)
        handles = ctrl.handles(sid)
        self.patch(
            selected_ids=ids,
            bounds_dict=bounds.to_dict() if bounds else {},
            handles_dict=[{"handle": k, "x": v[0], "y": v[1]}
                          for k, v in handles.items()],
        )
        # 只读镜像：供 Viewport 层消费，不产生第二类选中真相
        if self._viewport is not None and list(self._viewport.selected_ids) != ids:
            self._viewport.patch(selected_ids=ids)

    @staticmethod
    def _guides_dict(guides: Any) -> list[dict[str, Any]]:
        return [g.to_dict() for g in guides]

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def select(self, ids: Any) -> None:
        self._require_controller().select(ids)
        self._sync_selection()

    @action
    def clear(self) -> None:
        self._require_controller().clear()
        self._sync_selection()

    @action
    def select_all(self) -> None:
        self._require_controller().select_all(self._screen_id())
        self._sync_selection()

    @action
    def pick(self, view_x: float, view_y: float, additive: bool = False) -> str | None:
        ctrl = self._require_controller()
        hit = ctrl.pick(self._screen_id(), *self._to_doc(view_x, view_y), additive=additive)
        self._sync_selection()
        return hit

    @action
    def begin_marquee(self, view_x: float, view_y: float, additive: bool = False) -> None:
        self._origin = self._to_doc(view_x, view_y)
        self._marquee_additive = additive
        self.patch(marquee_active=True)

    @action
    def update_marquee(self, view_x: float, view_y: float) -> None:
        ctrl = self._require_controller()
        x, y = self._to_doc(view_x, view_y)
        ox, oy = self._origin
        rect = Rect(min(ox, x), min(oy, y), abs(x - ox), abs(y - oy))
        ctrl.marquee(self._screen_id(), rect, additive=self._marquee_additive)
        self._sync_selection()

    @action
    def end_marquee(self) -> None:
        self._marquee_additive = False
        self.patch(marquee_active=False)

    @action
    def begin_drag(self, view_x: float, view_y: float) -> None:
        self._origin = self._to_doc(view_x, view_y)
        self.patch(dragging=True, marquee_active=False, active_handle="", preview={}, guides=[])

    @action
    def update_drag(self, view_x: float, view_y: float) -> None:
        ctrl = self._require_controller()
        x, y = self._to_doc(view_x, view_y)
        snap = self.snap_enabled or self.grid_snap
        preview = ctrl.drag_preview(
            self._screen_id(), x - self._origin[0], y - self._origin[1],
            snap=snap, grid_size=self.grid_size if self.grid_snap else 0)
        self.patch(preview=preview.to_dict(), guides=self._guides_dict(preview.guides))

    @action
    def end_drag(self, view_x: float, view_y: float) -> None:
        ctrl = self._require_controller()
        x, y = self._to_doc(view_x, view_y)
        snap = self.snap_enabled or self.grid_snap
        ctrl.commit_drag(
            self._screen_id(), x - self._origin[0], y - self._origin[1],
            snap=snap, grid_size=self.grid_size if self.grid_snap else 0,
            merge_key=f"drag:{self._screen_id()}:{','.join(ctrl.selected_ids)}")
        self.patch(dragging=False, preview={}, guides=[])
        self._sync_selection()

    @action
    def begin_resize(self, handle: str, view_x: float, view_y: float) -> None:
        if handle not in HANDLES:
            raise ValueError(f"未知手柄: {handle!r}（应为 {HANDLES}）")
        self._origin = self._to_doc(view_x, view_y)
        self.patch(dragging=True, marquee_active=False, active_handle=handle,
                   preview={}, guides=[])

    @action
    def update_resize(self, view_x: float, view_y: float,
                      keep_aspect: bool = False) -> None:
        ctrl = self._require_controller()
        x, y = self._to_doc(view_x, view_y)
        preview = ctrl.resize_preview(
            self._screen_id(), self.active_handle,
            x - self._origin[0], y - self._origin[1],
            keep_aspect=keep_aspect, snap=self.grid_snap, grid_size=self.grid_size)
        self.patch(preview=preview.to_dict(), guides=[])

    @action
    def end_resize(self, view_x: float, view_y: float,
                   keep_aspect: bool = False) -> None:
        ctrl = self._require_controller()
        x, y = self._to_doc(view_x, view_y)
        ctrl.commit_resize(
            self._screen_id(), self.active_handle,
            x - self._origin[0], y - self._origin[1],
            keep_aspect=keep_aspect, snap=self.grid_snap, grid_size=self.grid_size,
            merge_key=f"resize:{self._screen_id()}:{self.active_handle}")
        self.patch(dragging=False, active_handle="", preview={}, guides=[])
        self._sync_selection()

    @action
    def nudge(self, dx: float, dy: float) -> None:
        self._require_controller().nudge(self._screen_id(), dx, dy)
        self._sync_selection()

    @action
    def align(self, mode: str) -> None:
        self._require_controller().align(self._screen_id(), mode)
        self._sync_selection()

    @action
    def distribute(self, axis: str = "x") -> None:
        self._require_controller().distribute(self._screen_id(), axis)
        self._sync_selection()

    @action
    def z_order(self, action_name: str) -> None:
        self._require_controller().z_order(self._screen_id(), action_name)

    @action
    def duplicate(self, *, offset: tuple[float, float] = (20.0, 20.0)) -> None:
        self._require_controller().duplicate(self._screen_id(), offset=offset)
        self._sync_selection()

    @action
    def delete(self) -> None:
        self._require_controller().delete(self._screen_id())
        self._sync_selection()

    @action
    def undo(self) -> None:
        self._require_controller().stack.undo()
        self._sync_selection()

    @action
    def redo(self) -> None:
        self._require_controller().stack.redo()
        self._sync_selection()

    @action
    def set_snap(self, *, edge_center: bool = True, grid: bool = True) -> None:
        self.patch(snap_enabled=bool(edge_center), grid_snap=bool(grid))

    @action
    def set_grid_size(self, size: int) -> None:
        if int(size) <= 0:
            raise ValueError("grid_size 必须为正数")
        self.patch(grid_size=int(size))

    # ---- QML SelectionOverlay 信号桥接（不依赖 @action 的 Q_INVOKABLE 暴露）----
    def attach_overlay(self, overlay: Any) -> int:
        """把 QML 指针信号连到 @action 受控入口；返回连接数，支持 detach_overlay 退场。"""
        pairs = (
            (overlay.pointerPressed, self._on_pointer_pressed),
            (overlay.pointerMoved, self._on_pointer_moved),
            (overlay.pointerReleased, self._on_pointer_released),
            (overlay.handlePressed, self._on_handle_pressed),
            (overlay.handleMoved, self._on_handle_moved),
            (overlay.handleReleased, self._on_handle_released),
        )
        for sig, slot in pairs:
            sig.connect(slot)
        self._overlay_connections = list(pairs)
        return len(pairs)

    def detach_overlay(self) -> None:
        for sig, slot in self._overlay_connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._overlay_connections = []

    def _on_pointer_pressed(self, x: float, y: float, additive: bool) -> None:
        hit = self.pick(float(x), float(y), bool(additive))
        if hit and not additive:
            self.begin_drag(float(x), float(y))
        elif not hit:
            self.begin_marquee(float(x), float(y), bool(additive))

    def _on_pointer_moved(self, x: float, y: float) -> None:
        if self.dragging:
            self.update_drag(float(x), float(y))
        elif self.marquee_active:
            self.update_marquee(float(x), float(y))

    def _on_pointer_released(self, x: float, y: float) -> None:
        if self.dragging:
            self.end_drag(float(x), float(y))
        elif self.marquee_active:
            self.end_marquee()

    def _on_handle_pressed(self, handle: str, x: float, y: float) -> None:
        self.begin_resize(str(handle), float(x), float(y))

    def _on_handle_moved(self, x: float, y: float, keep_aspect: bool) -> None:
        if self.dragging:
            self.update_resize(float(x), float(y), bool(keep_aspect))

    def _on_handle_released(self, x: float, y: float, keep_aspect: bool) -> None:
        if self.dragging:
            self.end_resize(float(x), float(y), bool(keep_aspect))

    def diagnostics(self) -> dict[str, Any]:
        base = dict(super().diagnostics())
        ctrl = self._controller
        return {**base, "screen": self._screen_id(),
                "controller": ctrl.diagnostics() if ctrl else None}
