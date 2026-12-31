# src/pyside_hmi/runtime/tag_store.py
"""运行态标签视图态 store：``@store("hmi:tags")``（方案 §4 的 TagStore 视图层）。

正向 Dogfooding：继承 ``pyside-orbit`` ``NovaStore``，``@action`` 受控写、
``@computed`` 派生、``patch`` 逐键补发信号供 QML 单向绑定消费。
数值真相全部委托零 Qt 的 ``core.simulator.SimulatorEngine`` + ``core.tags.TagStore``，
本 store 不复制波形/死区/质量码规则，也不回写 ``ProjectDocument``。

**帧合并**：一次 ``tick()`` 只做一次 ``patch``，10 Hz 采样不会引发信号风暴。
"""
from __future__ import annotations

import random
from typing import Any

from pyside_orbit.store import NovaStore, action, computed, store

from ..core.document import ProjectDocument
from ..core.simulator import SimulatorEngine
from ..core.tags import TagStore


@store("hmi:tags")
class TagRuntimeStore(NovaStore):
    """变量运行值的视图态入口；QML 通过 ``hmiTags`` context property 消费。"""

    def __init__(self) -> None:
        super().__init__()
        self.frame: int = 0
        self.sim_time: float = 0.0
        self.running: bool = False
        self.poll_hz: int = 10
        self.values: dict[str, Any] = {}
        self.qualities: dict[str, str] = {}
        self.units: dict[str, str] = {}
        self.changed: list[str] = []
        self.quality_summary: str = "good"
        self.inject_count: int = 0
        self._sim: SimulatorEngine = SimulatorEngine()
        self._tags: TagStore = TagStore()
        self._doc: ProjectDocument | None = None

    # ---- 派生只读（只依赖叶子字段） -------------------------------------
    @computed("values")
    def tag_count(self) -> int:
        return len(self.values)

    @computed("changed")
    def changed_count(self) -> int:
        return len(self.changed)

    # ---- 内部：一帧一次 patch ------------------------------------------
    def _publish_frame(self) -> None:
        d = self._tags.diagnostics()
        qualities = self._tags.qualities_dict()
        bad = sorted(k for k, v in qualities.items() if v != "good")
        summary = "good" if not bad else f"degraded:{','.join(bad)}"
        self.patch(
            frame=self.frame + 1,
            sim_time=round(self._sim.time, 6),
            values=self._tags.values_dict(),
            qualities=qualities,
            units=self._tags.units_dict(),
            changed=list(self._tags.changed_tags()),
            quality_summary=summary,
        )

    # ---- 受控写入口（@action） ------------------------------------------
    @action
    def bind(self, doc: ProjectDocument, *, seed: int | None = 20261231,
             rng: random.Random | None = None, poll_hz: int | None = None) -> TagRuntimeStore:
        """绑定文档变量与波形；不修改文档。"""
        self._doc = doc
        self._sim = SimulatorEngine(seed=seed, rng=rng)
        self._sim.bind(doc)
        self._tags = TagStore()
        self._tags.bind(doc)
        hz = poll_hz if poll_hz is not None else next(
            (c.pollHz for c in doc.connections if c.kind == "simulator"), 10)
        self.patch(frame=0, sim_time=0.0, running=False, poll_hz=int(hz),
                   values=self._tags.values_dict(),
                   qualities=self._tags.qualities_dict(),
                   units=self._tags.units_dict(), changed=[],
                   quality_summary="good", inject_count=0)
        return self

    @action
    def tick(self, dt: float | None = None) -> list[str]:
        """推进一个采样周期并发布合并帧；返回本帧变更变量 ID。"""
        step = float(dt) if dt is not None else 1.0 / max(1, int(self.poll_hz))
        frame = self._sim.tick(step)
        changed = self._tags.apply(frame, timestamp=self._sim.time)
        self._publish_frame()
        return list(changed)

    @action
    def inject(self, tag: str, value: Any, quality: str | None = None) -> list[str]:
        """手动注入（PLCSIM 监控表等价）；复用 tick 链路保证手动优先于自动波形。"""
        self._sim.inject(tag, value, quality)
        self.patch(inject_count=self.inject_count + 1)
        return self.tick()

    @action
    def write(self, tag: str, value: Any) -> list[str]:
        """命令写（setTag 动作）：绕过死区直接发布，不修改文档。"""
        self._tags.write(tag, value, timestamp=self._sim.time)
        self._publish_frame()
        return list(self._tags.changed_tags())

    @action
    def set_quality(self, tag: str, code: str) -> list[str]:
        """质量码降级/恢复（断线等价）。"""
        self._sim.set_quality(tag, code)
        return self.tick()

    @action
    def start(self) -> None:
        self.patch(running=True)

    @action
    def stop(self) -> None:
        self.patch(running=False)

    @action
    def reset_to_document(self) -> None:
        """回到文档声明的初值（不修改文档；不覆盖 NovaStore.reset 契约）。"""
        if self._doc is not None:
            self.bind(self._doc)

    # ---- 只读查询与诊断 -------------------------------------------------
    def value(self, tag: str) -> Any:
        return self._tags.value(tag)

    def quality(self, tag: str) -> str:
        return self._tags.quality(tag)

    def diagnostics(self) -> dict[str, Any]:
        return {**super().diagnostics(),
                "simulator": self._sim.diagnostics(),
                "tags": self._tags.diagnostics(),
                "pollIntervalMs": round(1000.0 / max(1, int(self.poll_hz)), 3)}
