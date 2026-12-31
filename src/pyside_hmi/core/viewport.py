# src/pyside_hmi/core/viewport.py
"""画布视口（L2 纯 Python 变换核心，零 Qt 依赖）。

单一变换契约（与 ``qml/Nova/HMI/Canvas/Viewport.qml`` 完全一致）::

    view = doc * zoom + offset
    doc  = (view - offset) / zoom

设计铁律（旗舰版方案 §6.2）：缩放/平移只更新本模块的 ``transform``，
**不触碰 ``ProjectDocument`` 与任何图元模型**；渲染层按 ``visible_document_rect``
做视口裁剪 + 10% 缓冲带，并尊重清单 ``perf.flags`` 中的 ``viewport-cullable``。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable

from ..symbols.registry import SymbolRegistry
from .document import ScreenElement

MIN_ZOOM = 0.1
MAX_ZOOM = 8.0
DEFAULT_CULL_MARGIN = 0.10


class ViewportError(ValueError):
    """视口参数非法。"""


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ViewportError(f"{name} 必须为有限数值: {value!r}")
    return float(value)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class Rect:
    """轴对齐矩形（文档坐标或视图坐标，取决于调用上下文）。"""
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2.0, self.y + self.h / 2.0

    def intersects(self, other: Rect) -> bool:
        return (self.x <= other.right and self.right >= other.x
                and self.y <= other.bottom and self.bottom >= other.y)

    def contains_point(self, x: float, y: float) -> bool:
        return self.x <= x <= self.right and self.y <= y <= self.bottom

    def expanded(self, margin_x: float, margin_y: float) -> Rect:
        return Rect(self.x - margin_x, self.y - margin_y,
                    self.w + 2.0 * margin_x, self.h + 2.0 * margin_y)

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


@dataclass(frozen=True)
class ViewportTransform:
    """不可变文档↔视图变换；矩阵序与 Qt ``QTransform`` 一致。"""
    zoom: float = 1.0
    offsetX: float = 0.0
    offsetY: float = 0.0

    def to_view(self, doc_x: float, doc_y: float) -> tuple[float, float]:
        return doc_x * self.zoom + self.offsetX, doc_y * self.zoom + self.offsetY

    def to_document(self, view_x: float, view_y: float) -> tuple[float, float]:
        return (view_x - self.offsetX) / self.zoom, (view_y - self.offsetY) / self.zoom

    def map_rect(self, rect: Rect) -> Rect:
        vx, vy = self.to_view(rect.x, rect.y)
        return Rect(vx, vy, rect.w * self.zoom, rect.h * self.zoom)

    def matrix(self) -> tuple[float, float, float, float, float, float]:
        """返回 ``(m11, m12, m21, m22, dx, dy)``，供 QML ``Matrix4x4`` / Qt 侧直接消费。"""
        return self.zoom, 0.0, 0.0, self.zoom, self.offsetX, self.offsetY

    def to_dict(self) -> dict[str, float]:
        return {"zoom": self.zoom, "offsetX": self.offsetX, "offsetY": self.offsetY}


class Viewport:
    """有界缩放和平移的视口状态机；视图态与文档模型严格分离。"""

    def __init__(
        self,
        canvas_width: float = 1920,
        canvas_height: float = 1080,
        view_width: float | None = None,
        view_height: float | None = None,
        *,
        min_zoom: float = MIN_ZOOM,
        max_zoom: float = MAX_ZOOM,
        cull_margin: float = DEFAULT_CULL_MARGIN,
    ) -> None:
        self.canvas_width = _finite(canvas_width, "canvas_width")
        self.canvas_height = _finite(canvas_height, "canvas_height")
        if self.canvas_width <= 0 or self.canvas_height <= 0:
            raise ViewportError("画布尺寸必须为正数")
        self.view_width = _finite(view_width if view_width is not None else canvas_width, "view_width")
        self.view_height = _finite(view_height if view_height is not None else canvas_height, "view_height")
        if self.view_width <= 0 or self.view_height <= 0:
            raise ViewportError("视口尺寸必须为正数")
        if not (0 < min_zoom <= max_zoom):
            raise ViewportError("缩放上下限非法")
        if not (0.0 <= cull_margin < 1.0):
            raise ViewportError("cull_margin 应在 [0, 1) 内")
        self.min_zoom = float(min_zoom)
        self.max_zoom = float(max_zoom)
        self.cull_margin = float(cull_margin)
        self._zoom = 1.0
        self._offset_x = 0.0
        self._offset_y = 0.0
        self._revision = 0

    @classmethod
    def from_document(cls, doc: Any, view_width: float | None = None,
                      view_height: float | None = None, **kwargs: Any) -> Viewport:
        vp = cls(doc.manifest.canvasBase.width, doc.manifest.canvasBase.height,
                 view_width, view_height, **kwargs)
        vp.zoom_to_fit()
        return vp

    @property
    def transform(self) -> ViewportTransform:
        return ViewportTransform(self._zoom, self._offset_x, self._offset_y)

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def offsetX(self) -> float:
        return self._offset_x

    @property
    def offsetY(self) -> float:
        return self._offset_y

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def view_rect(self) -> Rect:
        return Rect(0.0, 0.0, self.view_width, self.view_height)

    def set_view_size(self, width: float, height: float) -> None:
        w, h = _finite(width, "width"), _finite(height, "height")
        if w <= 0 or h <= 0:
            raise ViewportError("视口尺寸必须为正数")
        if (w, h) == (self.view_width, self.view_height):
            return
        self.view_width, self.view_height = w, h
        self._revision += 1

    def set_transform(self, zoom: float, offset_x: float = 0.0, offset_y: float = 0.0) -> None:
        z = _finite(zoom, "zoom")
        if not (self.min_zoom <= z <= self.max_zoom):
            raise ViewportError(f"zoom 超出 [{self.min_zoom}, {self.max_zoom}]: {z}")
        ox, oy = _finite(offset_x, "offset_x"), _finite(offset_y, "offset_y")
        if (z, ox, oy) == (self._zoom, self._offset_x, self._offset_y):
            return
        self._zoom, self._offset_x, self._offset_y = z, ox, oy
        self._revision += 1

    def pan_by(self, dx: float, dy: float) -> None:
        self.set_transform(self._zoom, self._offset_x + _finite(dx, "dx"),
                           self._offset_y + _finite(dy, "dy"))

    def zoom_at(self, view_x: float, view_y: float, factor: float) -> float:
        """以视图点 ``(view_x, view_y)`` 为锚点缩放，保持其下文档点不动。"""
        f = _finite(factor, "factor")
        if f <= 0:
            raise ViewportError("缩放因子必须为正数")
        vx, vy = _finite(view_x, "view_x"), _finite(view_y, "view_y")
        doc_x, doc_y = self.to_document(vx, vy)
        new_zoom = clamp(self._zoom * f, self.min_zoom, self.max_zoom)
        self.set_transform(new_zoom, vx - doc_x * new_zoom, vy - doc_y * new_zoom)
        return new_zoom

    def zoom_by(self, factor: float) -> float:
        cx, cy = self.view_rect.center
        return self.zoom_at(cx, cy, factor)

    def zoom_to_fit(self, margin: float = 0.0) -> float:
        """将文档画布适配进视口并居中；``margin`` 为留白比例 [0, 1)。"""
        m = _finite(margin, "margin")
        if not (0.0 <= m < 1.0):
            raise ViewportError("margin 应在 [0, 1) 内")
        scale = min(self.view_width / self.canvas_width, self.view_height / self.canvas_height) * (1.0 - m)
        new_zoom = clamp(scale, self.min_zoom, self.max_zoom)
        doc_cx, doc_cy = self.canvas_width / 2.0, self.canvas_height / 2.0
        view_cx, view_cy = self.view_rect.center
        self.set_transform(new_zoom, view_cx - doc_cx * new_zoom, view_cy - doc_cy * new_zoom)
        return new_zoom

    def center_on(self, doc_x: float, doc_y: float) -> None:
        cx, cy = self.view_rect.center
        x, y = _finite(doc_x, "doc_x"), _finite(doc_y, "doc_y")
        self.set_transform(self._zoom, cx - x * self._zoom, cy - y * self._zoom)

    def reset(self) -> None:
        self.set_transform(1.0, 0.0, 0.0)

    def to_view(self, doc_x: float, doc_y: float) -> tuple[float, float]:
        return self.transform.to_view(doc_x, doc_y)

    def to_document(self, view_x: float, view_y: float) -> tuple[float, float]:
        return self.transform.to_document(view_x, view_y)

    def visible_document_rect(self, margin: float | None = None) -> Rect:
        """视口反变换到文档坐标，并按缓冲带扩展（默认 10%）。"""
        m = self.cull_margin if margin is None else _finite(margin, "margin")
        if not (0.0 <= m < 1.0):
            raise ViewportError("margin 应在 [0, 1) 内")
        x, y = self.to_document(0.0, 0.0)
        w, h = self.view_width / self._zoom, self.view_height / self._zoom
        return Rect(x, y, w, h).expanded(w * m, h * m)

    def is_visible(self, x: float, y: float, w: float, h: float,
                   margin: float | None = None) -> bool:
        return Rect(x, y, w, h).intersects(self.visible_document_rect(margin))

    def cull(self, elements: Iterable[ScreenElement], *,
             registry: SymbolRegistry | None = None,
             margin: float | None = None) -> list[ScreenElement]:
        """视口裁剪；带 ``perf.flags=viewport-cullable`` 的元素才允许剔除。"""
        visible = self.visible_document_rect(margin)
        kept: list[ScreenElement] = []
        for el in elements:
            if registry is not None:
                flags = registry.get(el.typeId).perf.get("flags", ())
                if "viewport-cullable" not in flags:
                    kept.append(el)
                    continue
            if Rect(el.x, el.y, el.w, el.h).intersects(visible):
                kept.append(el)
        return kept

    @staticmethod
    def snap_geometry(x: float, y: float, w: float, h: float,
                      grid_size: int | float, *, enabled: bool = True) -> tuple[float, float]:
        """网格吸附（最近格点），返回吸附后的 ``(x, y)``；不改变尺寸。"""
        if not enabled or grid_size <= 0:
            return x, y
        step = float(grid_size)
        return round(x / step) * step, round(y / step) * step

    @staticmethod
    def hit_test(elements: Iterable[ScreenElement], doc_x: float, doc_y: float) -> ScreenElement | None:
        """按 z 降序（同 z 按列表逆序）返回命中的最上层元素。"""
        ordered = sorted(elements, key=lambda e: (e.z, 0))
        for el in reversed(ordered):
            if Rect(el.x, el.y, el.w, el.h).contains_point(doc_x, doc_y):
                return el
        return None

    def state_dict(self) -> dict[str, float]:
        return {
            "zoom": self._zoom, "offsetX": self._offset_x, "offsetY": self._offset_y,
            "viewWidth": self.view_width, "viewHeight": self.view_height,
            "canvasWidth": self.canvas_width, "canvasHeight": self.canvas_height,
            "revision": float(self._revision),
        }
