# src/pyside_hmi/runtime/virtualization_store.py
"""P5 产业化性能 · 画布裁剪/对象池/帧预算编排：``@store("hmi:virtualization")``。

正向 Dogfooding：继承 ``pyside-orbit`` ``NovaStore``，``@action`` 受控写、
``@computed`` 派生、``patch`` 一次发布；几何裁剪**完全委托**
``ViewportStore.cull()`` → ``core.viewport.Viewport.cull``（单一几何事实源），
对象池与帧统计完全委托 ``core.virtualization``（L2 纯 Python 内核），
本 store 不复制裁剪/分位数/复用率算法。

反向边界（F-04 / F-05）：叶子名避开 ``fields`` 与 ``_<leaf>`` 私有存储同名方法；
``NovaResizeObserver`` 的 QML 尺寸信号按 F-03 绕行由 Python 侧桥接 ``@action``。
"""
from __future__ import annotations

from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.document import ProjectDocument
from ..core.virtualization import (
    DEFAULT_FRAME_BUDGET_MS, DEFAULT_OVERSCAN, FrameStats, ObjectPool, cull_ratio,
)
from .viewport_store import ViewportStore


@store("hmi:virtualization")
class VirtualizationStore(NovaStore):
    """画布视口裁剪、数据槽对象池与帧预算的视图态编排入口。"""

    def __init__(self) -> None:
        super().__init__()
        self.screen: str = ""
        self.visible_ids: list[str] = []
        self.visible_indices: list[int] = []
        self.cull_total: int = 0
        self.cull_kept: int = 0
        self.cull_margin: float = DEFAULT_OVERSCAN
        self.pool_created: int = 0
        self.pool_reused: int = 0
        self.pool_peak: int = 0
        self.pool_rate: float = 0.0
        self.frame_p95: float = 0.0
        self.frame_budget: float = DEFAULT_FRAME_BUDGET_MS
        self.frame_ok: bool = False
        self.view_width: float = 0.0
        self.view_height: float = 0.0
        self.message: str = ""
        self._doc_ref: ProjectDocument | None = None
        self._viewport_ref: ViewportStore | None = None
        self._pool: ObjectPool = ObjectPool(name="hmi-guides")
        self._frames: FrameStats = FrameStats()
        self._active_objects: list[Any] = []
        self._connections: list[tuple[Any, Any]] = []

    # ---- 派生只读（只依赖叶子字段） -------------------------------------
    @computed("visible_ids")
    def visible_count(self) -> int:
        return len(self.visible_ids)

    @computed("cull_total", "cull_kept")
    def cull_ratio_value(self) -> float:
        return cull_ratio(self.cull_total, self.cull_kept)

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def bind(self, doc: ProjectDocument, viewport: ViewportStore, *,
             margin: float | None = None) -> VirtualizationStore:
        """绑定文档与视口 store；不修改文档。"""
        self._doc_ref = doc
        self._viewport_ref = viewport
        self._pool = ObjectPool(name="hmi-guides")
        self._frames = FrameStats()
        self._active_objects = []
        self.patch(
            cull_margin=float(margin) if margin is not None else viewport.cull_margin,
            view_width=viewport.view_width, view_height=viewport.view_height,
            frame_budget=self._frames.budget_ms,
        )
        self.cull()
        return self

    @action
    def cull(self) -> int:
        """按当前视口可见矩形裁剪当前画面元素；几何判定委托 ``ViewportStore.cull``。"""
        vp, doc = self._viewport_ref, self._doc_ref
        if vp is None or doc is None:
            self.patch(screen="", visible_ids=[], visible_indices=[],
                       cull_total=0, cull_kept=0, message="未绑定视口")
            return 0
        sid = vp.active_screen or next((s.id for s in doc.screens if s.kind == "base"),
                                       doc.screens[0].id if doc.screens else "")
        screen = doc.get_screen(sid)
        elements = list(screen.elements) if screen is not None else []
        # 不传 registry：走 Viewport.cull 的纯几何裁剪分支（运行视图为配置驱动元素）。
        kept = vp.cull(elements)
        kept_ids = {e.id for e in kept}
        ids = [e.id for e in elements if e.id in kept_ids]
        indices = [i for i, e in enumerate(elements) if e.id in kept_ids]
        self.patch(screen=sid, visible_ids=ids, visible_indices=indices,
                   cull_total=len(elements), cull_kept=len(ids), message="")
        return len(ids)

    @action
    def tick(self, ms: float) -> float:
        """记录一帧耗时并刷新 p95 / 预算判定。"""
        self._frames.add(float(ms))
        self.patch(frame_p95=round(self._frames.p95, 4), frame_ok=self._frames.ok)
        return self._frames.p95

    @action
    def checkout(self, count: int) -> int:
        """申领 ``count`` 个数据槽（参考线/手柄/趋势点求值结果载体）。"""
        self._active_objects = self._pool.checkout(int(count))
        self._sync_pool()
        return len(self._active_objects)

    @action
    def recycle(self) -> int:
        """归还本帧申领的数据槽，供下一帧复用。"""
        n = self._pool.recycle(self._active_objects)
        self._active_objects = []
        self._sync_pool()
        return n

    def _sync_pool(self) -> None:
        s = self._pool.stats()
        self.patch(pool_created=s["created"], pool_reused=s["reused"],
                   pool_peak=s["peakActive"], pool_rate=s["reuseRate"])

    @action
    def set_view_size(self, width: float, height: float) -> None:
        """``NovaResizeObserver`` 尺寸回写：同步视口并重新裁剪。"""
        if self._viewport_ref is None:
            self.patch(message="视口未绑定，尺寸回写被忽略")
            return
        w, h = float(width), float(height)
        if w <= 0 or h <= 0:
            self.patch(message=f"视口尺寸非法: {w}x{h}")
            return
        self._viewport_ref.set_view_size(w, h)
        self.patch(view_width=w, view_height=h, message="")
        self.cull()

    # ---- QML NovaResizeObserver 信号桥接（F-03 绕行）--------------------
    def attach_viewport(self, item: Any) -> int:
        pair = (item.viewportResized, self._on_resize)
        pair[0].connect(pair[1])
        self._connections.append(pair)
        return 1

    def _on_resize(self, width: float, height: float) -> None:
        self.set_view_size(float(width), float(height))

    def detach_viewport(self) -> None:
        for sig, slot in self._connections:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections = []

    def diagnostics(self) -> dict[str, Any]:
        return {**super().diagnostics(),
                "pool": self._pool.stats(), "frames": self._frames.diagnostics(),
                "screen": self.screen, "cullRatio": self.cull_ratio_value,
                "attached": len(self._connections)}
