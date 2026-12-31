# src/pyside_hmi/runtime/simulator_clock.py
"""10 Hz 时钟驱动（L4 Qt 侧）：``SimulatorClock``。

方案 §6.2「网关 10 Hz 采样 → TagStore 合并到 QML 渲染帧（≤60 fps）」：
- 用 ``QTimer`` 按 ``TagRuntimeStore.poll_hz`` 定间隔触发；
- 每次超时只做 ``tags.tick()`` + ``view.refresh()``，各一次 ``patch``，
  即 10 Hz 采样被合并为 10 Hz 渲染帧，不产生信号风暴；
- ``pump(n)`` 供离屏门禁确定性推进（不依赖真实墙上时间），与 QTimer 路径共用
  同一 ``_on_timeout``，保证「测的就是跑的」。

时钟不持有任何数值真相：波形与死区在 core，帧发布在 store。
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Slot

from .runtime_view_store import RuntimeViewStore
from .tag_store import TagRuntimeStore


class SimulatorClock(QObject):
    """把 10 Hz 采样帧驱动到标签 store 与运行视图 store。"""

    def __init__(self, tags: TagRuntimeStore, view: RuntimeViewStore,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tags = tags
        self._view = view
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_timeout)
        self._pumps = 0
        self._apply_interval()

    def _apply_interval(self) -> None:
        self._timer.setInterval(max(1, round(1000.0 / max(1, int(self._tags.poll_hz)))))

    @property
    def interval_ms(self) -> int:
        return self._timer.interval()

    @Slot()
    def _on_timeout(self) -> None:
        self._tags.tick()
        self._view.refresh()
        self._pumps += 1

    def start(self) -> None:
        self._apply_interval()
        self._tags.start()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._tags.stop()

    def pump(self, frames: int) -> int:
        """离屏确定性推进 n 帧；返回累计泵帧数。"""
        if frames < 0:
            raise ValueError("frames 不能为负")
        for _ in range(frames):
            self._on_timeout()
        return self._pumps

    def diagnostics(self) -> dict[str, Any]:
        return {"intervalMs": self.interval_ms, "active": self._timer.isActive(),
                "pumpedFrames": self._pumps,
                "tagFrame": self._tags.frame, "viewFrame": self._view.frame}
