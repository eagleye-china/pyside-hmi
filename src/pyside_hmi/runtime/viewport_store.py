# src/pyside_hmi/runtime/viewport_store.py
"""视图态单一写入口：基于 pyside-orbit ``NovaStore`` 的画布视口状态。

Dogfooding 边界（与旗舰版方案 §4 / §7 一致）：
- 视图态（zoom / offset / 当前画面 / 三态模式 / 选中集）归 ``NovaStore``；
- 文档数据（图元、变量、报警）归 ``ProjectDocument``，**两套真相严禁混放**；
- 所有几何计算委托零 Qt 的 ``core.viewport.Viewport``，store 不复制变换公式；
- 通过 ``@action`` 受控写，可被 orbit 的 ``on_action`` 拦截器审计，QML 侧直接绑定属性。
"""
from __future__ import annotations

from typing import Any, Iterable

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.document import ProjectDocument, ScreenElement
from ..core.viewport import (
    DEFAULT_CULL_MARGIN,
    MAX_ZOOM,
    MIN_ZOOM,
    Rect,
    Viewport,
    ViewportTransform,
)
from ..symbols.registry import SymbolRegistry

VIEW_MODES = frozenset({"design", "preview", "runtime"})


@store("hmi:viewport")
class ViewportStore(NovaStore):
    """画布视图态 store；QML 通过 ``hmiViewport`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.canvas_width: float = 1920.0
        self.canvas_height: float = 1080.0
        self.view_width: float = 1920.0
        self.view_height: float = 1080.0
        self.zoom: float = 1.0
        self.offset_x: float = 0.0
        self.offset_y: float = 0.0
        self.cull_margin: float = DEFAULT_CULL_MARGIN
        self.active_screen: str = ""
        self.mode: str = "design"
        self.selected_ids: list[str] = []

    # ---- 临时纯计算核心（唯一几何事实源 core.viewport.Viewport） ----------
    def _core(self) -> Viewport:
        vp = Viewport(self.canvas_width, self.canvas_height,
                      self.view_width, self.view_height, cull_margin=self.cull_margin)
        vp.set_transform(self.zoom, self.offset_x, self.offset_y)
        return vp

    def _commit(self, vp: Viewport, **extra: Any) -> None:
        self.patch(zoom=vp.zoom, offset_x=vp.offsetX, offset_y=vp.offsetY,
                   view_width=vp.view_width, view_height=vp.view_height,
                   canvas_width=vp.canvas_width, canvas_height=vp.canvas_height, **extra)

    # ---- 派生只读属性（@computed 只依赖叶子字段） ------------------------
    @computed("zoom", "offset_x", "offset_y")
    def matrix(self) -> list[float]:
        """Qt ``QTransform`` 序 (m11, m12, m21, m22, dx, dy)，供 QML Matrix4x4 消费。"""
        return list(ViewportTransform(self.zoom, self.offset_x, self.offset_y).matrix())

    @computed("zoom")
    def zoom_percent(self) -> int:
        return round(self.zoom * 100)

    @computed("zoom", "offset_x", "offset_y", "view_width", "view_height", "cull_margin")
    def visible_rect(self) -> dict[str, float]:
        """可见文档矩形（含缓冲带），QML 可绑定做视口裁剪提示。"""
        return self.visible_document_rect().to_dict()

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def sync_from_document(self, doc: ProjectDocument, *, fit: bool = True) -> None:
        """从文档读取画布尺寸；只更新视图态，绝不修改文档。"""
        base = doc.manifest.canvasBase
        vp = self._core()
        vp.canvas_width, vp.canvas_height = float(base.width), float(base.height)
        if fit:
            vp.zoom_to_fit()
        default_screen = next((s.id for s in doc.screens if s.kind == "base"),
                              doc.screens[0].id if doc.screens else "")
        extra = {"active_screen": default_screen} if not self.active_screen and default_screen else {}
        self._commit(vp, **extra)

    @action
    def set_view_size(self, width: float, height: float) -> None:
        vp = self._core()
        vp.set_view_size(width, height)
        self._commit(vp)

    @action
    def set_mode(self, mode: str) -> None:
        if mode not in VIEW_MODES:
            raise ValueError(f"视图模式非法: {mode!r}（应为 {sorted(VIEW_MODES)}）")
        self.patch(mode=mode)

    @action
    def set_active_screen(self, screen_id: str) -> None:
        self.patch(active_screen=screen_id, selected_ids=[])

    @action
    def select(self, ids: Iterable[str]) -> None:
        self.patch(selected_ids=list(dict.fromkeys(ids)))

    @action
    def clear_selection(self) -> None:
        if self.selected_ids:
            self.patch(selected_ids=[])

    @action
    def pan_by(self, dx: float, dy: float) -> None:
        vp = self._core()
        vp.pan_by(dx, dy)
        self._commit(vp)

    @action
    def zoom_at(self, view_x: float, view_y: float, factor: float) -> float:
        vp = self._core()
        result = vp.zoom_at(view_x, view_y, factor)
        self._commit(vp)
        return result

    @action
    def zoom_by(self, factor: float) -> float:
        vp = self._core()
        result = vp.zoom_by(factor)
        self._commit(vp)
        return result

    @action
    def zoom_to_fit(self, margin: float = 0.0) -> float:
        vp = self._core()
        result = vp.zoom_to_fit(margin)
        self._commit(vp)
        return result

    @action
    def center_on(self, doc_x: float, doc_y: float) -> None:
        vp = self._core()
        vp.center_on(doc_x, doc_y)
        self._commit(vp)

    @action
    def reset_view(self) -> None:
        vp = self._core()
        vp.reset()
        self._commit(vp)

    # ---- 只读几何查询（普通方法，避免 @property 被 auto_properties 误收为 state 字段） ----
    def viewport_transform(self) -> ViewportTransform:
        return ViewportTransform(self.zoom, self.offset_x, self.offset_y)

    def to_view(self, doc_x: float, doc_y: float) -> tuple[float, float]:
        return self.viewport_transform().to_view(doc_x, doc_y)

    def to_document(self, view_x: float, view_y: float) -> tuple[float, float]:
        return self.viewport_transform().to_document(view_x, view_y)

    def visible_document_rect(self, margin: float | None = None) -> Rect:
        return self._core().visible_document_rect(margin)

    def cull(self, elements: Iterable[ScreenElement], *,
             registry: SymbolRegistry | None = None) -> list[ScreenElement]:
        return self._core().cull(elements, registry=registry)

    def hit_test(self, elements: Iterable[ScreenElement],
                 view_x: float, view_y: float) -> ScreenElement | None:
        doc_x, doc_y = self.to_document(view_x, view_y)
        return Viewport.hit_test(elements, doc_x, doc_y)

    def diagnostics(self) -> dict[str, Any]:
        """合并 orbit store 诊断与当前变换摘要。"""
        return {**super().diagnostics(), "transform": self.viewport_transform().to_dict(),
                "visibleRect": self.visible_rect, "activeScreen": self.active_screen}
