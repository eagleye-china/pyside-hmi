# scripts/render_frame_harness.py
"""带渲染帧的实测 harness（P5 产业化性能 · 2026-12-31）。

背景（附录 I 口径边界）：既有八套离屏门禁以 ``QQmlComponent.create()`` +
``processEvents()`` 加载 QML，**不启动 Qt 渲染循环**，因此 QML ``Repeater``
的 delegate 实体不实例化（``findChildren(QObject)`` 恒为常量），无法据此给出
帧率数字。

本 harness 使用 ``QQuickView.show()`` + ``QGuiApplication.processEvents()``
在 ``QT_QPA_PLATFORM=offscreen`` / ``QT_QUICK_BACKEND=software`` 下启动真实
Qt Quick 渲染循环，并以 ``QQuickWindow.grabWindow()`` 强制同步一帧渲染。
可证伪证据：
* QML 侧 ``Component.onCompleted`` 计数 → delegate 真实实例化数；
* ``grabWindow()`` 返回的 QImage 像素 → 渲染帧真实发生；
* 连续 ``grabWindow()`` 的墙钟耗时 → 每帧渲染耗时（p50/p95/p99 → 折算 fps）。

**口径边界**：software 后端 + offscreen 平台、无 GPU、无窗口合成器；帧耗时反映
Qt Quick 场景图 polish/sync/render 的 CPU 成本，不等同于生产 GPU 渲染帧率。
量化判定按方案 §6.2 目标给出，但结论须带此边界，不虚报为生产环境达标。
"""
from __future__ import annotations

import ctypes
import gc
import os
import statistics
import time
from ctypes import wintypes

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickView  # noqa: E402

# 方案 §6.2 量化目标
FRAME_BUDGET_MS = 16.7          # 10 Hz 刷新下帧时间 p95 目标（≈60 fps）
FPS_FLOOR = 30.0                # 2000 图元缩放/拖拽 fps 下限
SOAK_DRIFT_LIMIT = 0.05         # 24 h soak 内存漂移 <5%
DATA_HZ = 10                    # 网关采样 / 模拟器频率

_APP: QGuiApplication | None = None


def app() -> QGuiApplication:
    global _APP
    if _APP is None:
        _APP = QGuiApplication([])
    return _APP


class RenderFrameHarness:
    """管理一个带真实渲染循环的 QQuickView 及其对象生命周期。"""

    def __init__(self, width: int = 1200, height: int = 720) -> None:
        app()
        self.view = QQuickView()
        self.view.resize(width, height)
        self._keep: list[object] = []
        self.first_frame_ms = 0.0
        self.exposed = False

    def set_context(self, name: str, obj: object) -> None:
        self.view.engine().rootContext().setContextProperty(name, obj)

    def load(self, qml: str | bytes) -> object:
        """加载 QML 根项、挂入可视场景树并启动渲染循环，返回根 QQuickItem。"""
        from pyside_hmi import init_hmi
        init_hmi(self.view.engine())
        data = qml.encode("utf-8") if isinstance(qml, str) else qml
        comp = QQmlComponent(self.view.engine())
        comp.setData(data, QUrl())
        if comp.isError():
            raise RuntimeError("; ".join(e.toString() for e in comp.errors()))
        obj = comp.create()
        if obj is None:
            raise RuntimeError(comp.errorString())
        # QQuickItem 必须用 setParentItem（visual parent），QObject.setParent 不进入场景树
        obj.setParentItem(self.view.contentItem())
        self._keep.extend([comp, obj])
        t0 = time.perf_counter()
        self.view.show()
        QGuiApplication.processEvents()
        self.first_frame_ms = (time.perf_counter() - t0) * 1000.0
        self.exposed = self.view.isExposed()
        return obj

    def pulse(self) -> None:
        QGuiApplication.processEvents()

    def frame_times(self, count: int, before_frame=None) -> tuple[list[float], object]:
        """连续强制 ``count`` 个渲染帧，返回每帧耗时(ms)与最后一帧的 QImage。"""
        ts: list[float] = []
        image = None
        for i in range(count):
            if before_frame is not None:
                before_frame(i)
            t0 = time.perf_counter()
            image = self.view.grabWindow()
            ts.append((time.perf_counter() - t0) * 1000.0)
        return ts, image

    def close(self) -> None:
        self.view.close()
        self._keep.clear()


def frame_stats(samples: list[float]) -> dict[str, float]:
    """分位数与折算 fps；分位数**委托** ``core.virtualization.FrameStats``
    的线性插值 percentile，保证 L2 内核与实测 harness 单一事实源。
    """
    if not samples:
        return {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0,
                "min": 0.0, "max": 0.0, "mean": 0.0,
                "fps_p50": 0.0, "fps_p95": 0.0, "budget_hits": 0}
    from pyside_hmi.core.virtualization import FrameStats
    fs = FrameStats(budget_ms=FRAME_BUDGET_MS, capacity=max(600, len(samples)))
    fs.extend(samples)
    ordered = sorted(samples)
    p50, p95 = fs.p50, fs.p95
    return {
        "count": len(samples),
        "p50": p50,
        "p95": p95,
        "p99": fs.p99,
        "min": ordered[0],
        "max": ordered[-1],
        "mean": fs.mean,
        "fps_p50": (1000.0 / p50) if p50 > 0 else float("inf"),
        "fps_p95": (1000.0 / p95) if p95 > 0 else float("inf"),
        "budget_hits": sum(1 for x in samples if x > FRAME_BUDGET_MS),
    }


class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def rss_bytes() -> int:
    """进程工作集（含 C++/QML 分配）；失败返回 -1，调用方须显式处理。"""
    if os.name != "nt":
        try:
            with open("/proc/self/statm", encoding="ascii") as fh:
                return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except OSError:
            return -1
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x0400 | 0x0010, False, os.getpid())
        if not handle:
            return -1
        try:
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            ok = ctypes.windll.psapi.GetProcessMemoryInfo(
                ctypes.c_void_p(handle), ctypes.byref(pmc), pmc.cb)
            return int(pmc.WorkingSetSize) if ok else -1
        finally:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    except (AttributeError, OSError):
        return -1


def gc_baseline() -> dict[str, float]:
    """GC 后采集基线：进程 RSS / Python tracemalloc / GC 对象数。"""
    gc.collect()
    QGuiApplication.processEvents()
    gc.collect()
    cur, peak = __import__("tracemalloc").get_traced_memory()
    return {"rss": float(rss_bytes()), "py": float(cur),
            "py_peak": float(peak), "objects": float(len(gc.get_objects()))}
