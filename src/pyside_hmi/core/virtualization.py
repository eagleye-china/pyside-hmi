# src/pyside_hmi/core/virtualization.py
"""P5 产业化性能 · 虚拟化内核（L2 纯 Python、零 Qt 依赖）。

旗舰版方案 §6.2「视口裁剪 + 缓冲带」「对象池」「数据帧合并」的开放实现：

- :class:`VirtualWindow` 把「全量有序序列 + 可视窗口」投影为窗口内条目与绝对索引偏移，
  并以 **滞回阈值** 决定何时滑动窗口：只要当前窗口仍覆盖「可视区 + 缓冲带」，
  滚动就不触发模型重建（QML ``Repeater`` 不会全量销毁/重建 delegate）；
- :class:`ObjectPool` 复用高频创建的数据槽/句柄（参考线、手柄、趋势点的求值结果载体），
  统计 ``created`` / ``reused`` / ``peak_active`` / ``reuse_rate``；
  **QML delegate 实体的回收由窗口模型承担**，本池不声称复用 QQuickItem；
- :class:`FrameStats` 记录帧时间分位数（p50/p95/p99）并按 16.7 ms 预算判定；
- :func:`cull_rects` 委托 ``core.viewport.Rect.intersects`` 做可见性判定，
  **不复制** ``Viewport.cull`` / ``ViewportStore.cull`` 的几何语义。

治理边界：不触碰 ``ProjectDocument``，不修改 ``pyside-nova`` / ``pyside-orbit``（L1）源码，
不引入 Qt 依赖；视图态投影与 QML 接线由 ``runtime/`` 与 ``qml/`` 承担。
"""
from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from .viewport import DEFAULT_CULL_MARGIN, Rect

DEFAULT_OVERSCAN = DEFAULT_CULL_MARGIN
DEFAULT_FRAME_BUDGET_MS = 16.7


class VirtualizationError(ValueError):
    """虚拟化参数非法。"""


def _number(value: Any, name: str, *, positive: bool = False,
            nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(float(value)):
        raise VirtualizationError(f"{name} 必须为有限数值: {value!r}")
    out = float(value)
    if positive and out <= 0:
        raise VirtualizationError(f"{name} 必须为正数: {out!r}")
    if nonnegative and out < 0:
        raise VirtualizationError(f"{name} 不得为负数: {out!r}")
    return out


@dataclass(frozen=True)
class WindowSlice:
    """一次窗口投影的不可变结果；``offset`` 为窗口首项在内容坐标系中的位置。"""

    start: int
    end: int
    total: int
    offset: float
    scroll: float
    capacity: int

    @property
    def count(self) -> int:
        return max(0, self.end - self.start)

    @property
    def indices(self) -> range:
        return range(self.start, self.end)

    def take(self, items: Sequence[Any]) -> list[Any]:
        """从全量序列中取出窗口切片（不复制领域算法，仅做切片）。"""
        return list(items[self.start:self.end])

    def covers(self, index: int) -> bool:
        return self.start <= index < self.end

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end, "count": self.count,
                "total": self.total, "offset": self.offset, "scroll": self.scroll,
                "capacity": self.capacity}


class VirtualWindow:
    """等距行列表的窗口化状态机（滞回滑动 + 缓冲带）。

    参数与方案 §6.2 对齐：``overscan`` 默认 0.10（与 ``Viewport.cull_margin`` 同源），
    窗口容量 ``capacity = core_rows + 2 * overscan_rows``，其中
    ``core_rows = ceil(viewport_size / item_stride)``。
    """

    def __init__(self, total: int = 0, viewport_size: float = 0.0,
                 item_stride: float = 1.0, *, overscan: float = DEFAULT_OVERSCAN,
                 scroll: float = 0.0) -> None:
        self._total = self._total_of(total)
        self._viewport_size = _number(viewport_size, "viewport_size", nonnegative=True)
        self._stride = _number(item_stride, "item_stride", positive=True)
        self._overscan = self._overscan_of(overscan)
        self._scroll = 0.0
        self._first_visible = 0
        self._start = 0
        self._end = 0
        self.set_scroll(scroll, force=True)

    @staticmethod
    def _total_of(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise VirtualizationError(f"total 必须为非负整数: {value!r}")
        return int(value)

    @staticmethod
    def _overscan_of(value: Any) -> float:
        v = _number(value, "overscan", nonnegative=True)
        if not (0.0 <= v < 1.0):
            raise VirtualizationError(f"overscan 应在 [0, 1) 内: {v!r}")
        return v

    # ---- 只读状态 -------------------------------------------------------
    @property
    def total(self) -> int:
        return self._total

    @property
    def viewport_size(self) -> float:
        return self._viewport_size

    @property
    def item_stride(self) -> float:
        return self._stride

    @property
    def overscan(self) -> float:
        return self._overscan

    @property
    def scroll(self) -> float:
        return self._scroll

    @property
    def first_visible(self) -> int:
        return self._first_visible

    @property
    def max_scroll(self) -> float:
        return max(0.0, self._total * self._stride - self._viewport_size)

    @property
    def slice(self) -> WindowSlice:
        return WindowSlice(self._start, self._end, self._total,
                           self._start * self._stride, self._scroll,
                           self._metrics()[2])

    def _metrics(self) -> tuple[int, int, int]:
        """返回 ``(core_rows, overscan_rows, capacity)``。"""
        if self._viewport_size <= 0 or self._total <= 0:
            return 0, 0, 0
        core = max(1, math.ceil(self._viewport_size / self._stride))
        over = max(1, math.ceil(core * self._overscan)) if self._overscan > 0 else 0
        return core, over, core + 2 * over

    # ---- 配置与滚动 -----------------------------------------------------
    def configure(self, *, total: int | None = None, viewport_size: float | None = None,
                  item_stride: float | None = None,
                  overscan: float | None = None) -> bool:
        """更新配置；返回窗口区间是否发生变化（需要重建模型）。

        配置未变化时**不强制重建**，以保留 ``set_scroll`` 的滞回语义。
        """
        changed = False
        if total is not None:
            value = self._total_of(total)
            changed |= value != self._total
            self._total = value
        if viewport_size is not None:
            value = _number(viewport_size, "viewport_size", nonnegative=True)
            changed |= value != self._viewport_size
            self._viewport_size = value
        if item_stride is not None:
            value = _number(item_stride, "item_stride", positive=True)
            changed |= value != self._stride
            self._stride = value
        if overscan is not None:
            value = self._overscan_of(overscan)
            changed |= value != self._overscan
            self._overscan = value
        return self.set_scroll(self._scroll, force=changed)

    def set_total(self, total: int) -> bool:
        return self.configure(total=total)

    def set_viewport(self, size: float) -> bool:
        return self.configure(viewport_size=size)

    def set_scroll(self, y: float, *, force: bool = False) -> bool:
        """滚动到内容坐标 ``y``；返回窗口区间是否变化。

        滞回语义：当前窗口仍覆盖 ``[first_visible - overscan_rows,
        first_visible + core_rows + overscan_rows)`` 时保持不变，仅更新 scroll。
        """
        scroll = _number(y, "scroll", nonnegative=True)
        self._scroll = min(scroll, self.max_scroll)
        self._first_visible = (int(self._scroll // self._stride)
                               if self._stride > 0 and self._total > 0 else 0)
        self._first_visible = min(self._first_visible, max(0, self._total - 1))
        core, over, cap = self._metrics()
        lo = max(0, self._first_visible - over)
        hi = min(self._total, self._first_visible + core + over)
        covered = (not force and cap > 0
                   and self._start <= lo and self._end >= hi
                   and self._end <= self._total)
        if covered:
            return False
        new_start = 0 if cap == 0 else min(max(0, self._first_visible - over),
                                           max(0, self._total - cap))
        new_end = 0 if cap == 0 else min(self._total, new_start + cap)
        changed = (new_start, new_end) != (self._start, self._end)
        self._start, self._end = new_start, new_end
        return changed

    def scroll_by(self, delta: float) -> bool:
        return self.set_scroll(self._scroll + _number(delta, "delta"))

    def ensure_visible(self, index: int) -> bool:
        """把第 ``index`` 项滚入可视区（用于选中联动/键盘导航）。"""
        if isinstance(index, bool) or not isinstance(index, int):
            raise VirtualizationError(f"index 必须为整数: {index!r}")
        if self._total <= 0:
            return self.set_scroll(0.0, force=True)
        i = max(0, min(index, self._total - 1))
        core = max(1, self._metrics()[0])
        top = i * self._stride
        bottom = top + self._stride
        if top < self._scroll:
            return self.set_scroll(top)
        if bottom > self._scroll + self._viewport_size:
            return self.set_scroll(bottom - self._viewport_size)
        return False

    def diagnostics(self) -> dict[str, Any]:
        core, over, cap = self._metrics()
        return {"total": self._total, "viewportSize": self._viewport_size,
                "stride": self._stride, "overscan": self._overscan,
                "coreRows": core, "overscanRows": over, "capacity": cap,
                "scroll": self._scroll, "maxScroll": self.max_scroll,
                "firstVisible": self._first_visible,
                "start": self._start, "end": self._end,
                "instantiated": self._end - self._start}


class ObjectPool:
    """数据槽/句柄对象池（非 QQuickItem 池）；复用率可证伪统计。"""

    def __init__(self, factory: Callable[[], Any] | None = None, *,
                 name: str = "default", max_idle: int = 256) -> None:
        self._factory: Callable[[], Any] = factory or dict
        self.name = str(name)
        self.max_idle = max(0, int(max_idle))
        self._idle: list[Any] = []
        self._created = 0
        self._acquired = 0
        self._reused = 0
        self._released = 0
        self._active = 0
        self._peak = 0

    def acquire(self) -> tuple[Any, bool]:
        """返回 ``(对象, 是否复用)``。"""
        if self._idle:
            obj, reused = self._idle.pop(), True
            self._reused += 1
        else:
            obj, reused = self._factory(), False
            self._created += 1
        self._acquired += 1
        self._active += 1
        self._peak = max(self._peak, self._active)
        return obj, reused

    def release(self, obj: Any) -> None:
        if self._active > 0:
            self._active -= 1
        self._released += 1
        if len(self._idle) < self.max_idle:
            self._idle.append(obj)

    def checkout(self, count: int) -> list[Any]:
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise VirtualizationError(f"count 必须为非负整数: {count!r}")
        return [self.acquire()[0] for _ in range(count)]

    def recycle(self, objs: Iterable[Any]) -> int:
        items = list(objs)
        for obj in items:
            self.release(obj)
        return len(items)

    @property
    def reuse_rate(self) -> float:
        return self._reused / self._acquired if self._acquired else 0.0

    def stats(self) -> dict[str, Any]:
        return {"name": self.name, "created": self._created,
                "acquired": self._acquired, "reused": self._reused,
                "released": self._released, "idle": len(self._idle),
                "active": self._active, "peakActive": self._peak,
                "reuseRate": round(self.reuse_rate, 6), "maxIdle": self.max_idle}


class FrameStats:
    """帧时间分位数与 16.7 ms 预算判定（10 Hz 刷新 / 60 fps 目标）。"""

    def __init__(self, budget_ms: float = DEFAULT_FRAME_BUDGET_MS,
                 capacity: int = 600) -> None:
        self.budget_ms = _number(budget_ms, "budget_ms", positive=True)
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise VirtualizationError(f"capacity 必须为正整数: {capacity!r}")
        self._samples: deque[float] = deque(maxlen=capacity)

    def add(self, ms: float) -> int:
        self._samples.append(_number(ms, "ms", nonnegative=True))
        return len(self._samples)

    def extend(self, values: Iterable[float]) -> int:
        for v in values:
            self.add(v)
        return len(self._samples)

    @property
    def count(self) -> int:
        return len(self._samples)

    def percentile(self, q: float) -> float:
        """线性插值分位数；``q`` ∈ [0, 1]，无样本返回 0。"""
        qq = _number(q, "q", nonnegative=True)
        if not (0.0 <= qq <= 1.0):
            raise VirtualizationError(f"q 应在 [0, 1] 内: {qq!r}")
        if not self._samples:
            return 0.0
        ordered = sorted(self._samples)
        if len(ordered) == 1:
            return ordered[0]
        pos = (len(ordered) - 1) * qq
        lo, hi = math.floor(pos), math.ceil(pos)
        if lo == hi:
            return ordered[lo]
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)

    @property
    def p50(self) -> float:
        return self.percentile(0.50)

    @property
    def p95(self) -> float:
        return self.percentile(0.95)

    @property
    def p99(self) -> float:
        return self.percentile(0.99)

    @property
    def mean(self) -> float:
        return statistics.fmean(self._samples) if self._samples else 0.0

    @property
    def maximum(self) -> float:
        return max(self._samples) if self._samples else 0.0

    @property
    def budget_hits(self) -> int:
        return sum(1 for s in self._samples if s > self.budget_ms)

    @property
    def ok(self) -> bool:
        """有样本且 p95 不超过预算才判定达标（无证据不宣称达标）。"""
        return self.count > 0 and self.p95 <= self.budget_ms

    def diagnostics(self) -> dict[str, Any]:
        return {"count": self.count, "p50": round(self.p50, 4),
                "p95": round(self.p95, 4), "p99": round(self.p99, 4),
                "mean": round(self.mean, 4), "max": round(self.maximum, 4),
                "budgetMs": self.budget_ms, "budgetHits": self.budget_hits,
                "ok": self.ok}


def cull_rects(rects: Iterable[tuple[str, Rect]], visible: Rect) -> list[str]:
    """返回与 ``visible`` 相交的键，判定完全委托 ``Rect.intersects``。"""
    return [key for key, rect in rects if rect.intersects(visible)]


def cull_ratio(total: int, kept: int) -> float:
    """裁剪保留比例；``total=0`` 时返回 0，避免除零。"""
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise VirtualizationError(f"total 必须为非负整数: {total!r}")
    if isinstance(kept, bool) or not isinstance(kept, int) or kept < 0:
        raise VirtualizationError(f"kept 必须为非负整数: {kept!r}")
    return min(1.0, kept / total) if total else 0.0
