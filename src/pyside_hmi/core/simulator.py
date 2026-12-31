# src/pyside_hmi/core/simulator.py
"""模拟器引擎（L2 纯 Python，零 Qt 依赖）。

消费 ``ProjectDocument.variables[].sim`` 波形声明，产出按帧合并的样本，
由 L4 的 10 Hz 时钟驱动 ``TagStore``。对应旗舰版方案 §6.2「数据帧合并」、
§8 P1「模拟器 10 Hz 驱动数值/颜色/状态正确」。

设计约束：
- 逻辑时间由调用方 ``tick(dt)`` 推进，不读取系统时钟、不起线程，便于确定性单测；
- 随机源可注入（``rng`` / ``seed``），同 seed 同 dt 序列必得同结果；
- **帧合并**：一个 tick 内每个变量至多一个 ``SimSample``；手动注入优先于自动波形，
  多次注入合并为最终值，避免信号风暴；
- 质量码是独立通道：``set_quality()`` 后持续生效，质量码翻转即使值不变也发样本；
- 波形仅做数值生成，死区/scale/发布判定全部交给 ``core.tags.TagStore``，不复制规则。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Iterable

from .document import QUALITY_CODES, SIM_WAVES, ProjectDocument, SimSpec, TagVariable


class SimulatorError(ValueError):
    """模拟器配置或调用非法。"""


@dataclass(frozen=True)
class SimSample:
    """单帧单变量的采样结果；帧合并后每个 tag 至多一条。"""

    tag: str
    value: Any
    quality: str = "good"

    def to_dict(self) -> dict[str, Any]:
        return {"tag": self.tag, "value": self.value, "quality": self.quality}


def _finite(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise SimulatorError(f"{path} 必须为有限数值: {value!r}")
    return float(value)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _initial_value(var: TagVariable) -> Any:
    if var.value is not None:
        return var.value
    return {"bool": False, "float": 0.0, "int": 0, "string": "", "enum": ""}.get(var.type, 0.0)


class SimulatorEngine:
    """按波形声明生成数值；``manual`` 与无 sim 声明的变量仅由注入驱动。"""

    def __init__(self, *, seed: int | None = 20261231, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random(seed)
        self._seed = seed
        self._specs: dict[str, SimSpec] = {}
        self._vars: dict[str, TagVariable] = {}
        self._current: dict[str, Any] = {}
        self._quality: dict[str, str] = {}
        self._published_quality: dict[str, str] = {}
        self._pending: dict[str, SimSample] = {}
        self._t: float = 0.0
        self._ticks: int = 0
        self._merged: int = 0
        self._injections: int = 0
        self._samples: int = 0

    # ---- 绑定与只读查询 -------------------------------------------------
    def bind(self, doc: ProjectDocument) -> None:
        """从文档读取波形声明；不修改文档。"""
        self._specs.clear()
        self._vars.clear()
        self._current.clear()
        self._quality.clear()
        self._published_quality.clear()
        self._pending.clear()
        self._t = 0.0
        for var in doc.variables:
            self._vars[var.id] = var
            self._current[var.id] = _initial_value(var)
            self._quality[var.id] = var.quality if var.quality in QUALITY_CODES else "good"
            self._published_quality[var.id] = self._quality[var.id]
            if var.sim is not None:
                if var.sim.wave not in SIM_WAVES:
                    raise SimulatorError(f"变量 {var.id} 波形非法: {var.sim.wave}")
                if var.sim.min > var.sim.max:
                    raise SimulatorError(f"变量 {var.id} sim.min > sim.max")
                if var.sim.period <= 0:
                    raise SimulatorError(f"变量 {var.id} sim.period 必须为正")
                self._specs[var.id] = var.sim

    @property
    def time(self) -> float:
        return self._t

    @property
    def tick_count(self) -> int:
        return self._ticks

    def current(self, tag: str) -> tuple[Any, str]:
        self._require(tag)
        return self._current[tag], self._quality[tag]

    def waveform(self, tag: str) -> str | None:
        spec = self._specs.get(tag)
        return spec.wave if spec else None

    def tags(self) -> tuple[str, ...]:
        return tuple(self._vars)

    def _require(self, tag: str) -> None:
        if tag not in self._vars:
            raise SimulatorError(f"未知变量: {tag}")

    # ---- 受控注入（帧合并写入 pending） ---------------------------------
    def inject(self, tag: str, value: Any, quality: str | None = None) -> None:
        """手动注入（PLCSIM 等价监控表 / setTag 命令）；同帧多次注入合并为最终值。"""
        self._require(tag)
        if quality is not None and quality not in QUALITY_CODES:
            raise SimulatorError(f"质量码非法: {quality!r}（应为 {sorted(QUALITY_CODES)}）")
        if isinstance(value, float) and not math.isfinite(value):
            raise SimulatorError(f"注入值必须为有限数值: {value!r}")
        self._current[tag] = value
        if quality is not None:
            self._quality[tag] = quality
        old = self._pending.get(tag)
        if old is not None:
            self._merged += 1
        self._pending[tag] = SimSample(tag, value, quality or self._quality[tag])
        self._injections += 1

    def set_quality(self, tag: str, code: str) -> None:
        """质量码通道（断线降级 / bad / uncertain）；独立于数值波形。"""
        self._require(tag)
        if code not in QUALITY_CODES:
            raise SimulatorError(f"质量码非法: {code!r}（应为 {sorted(QUALITY_CODES)}）")
        self._quality[tag] = code

    # ---- 波形与帧推进 ---------------------------------------------------
    def _wave_value(self, tag: str, spec: SimSpec, t: float) -> Any:
        var = self._vars[tag]
        lo, hi = spec.min, spec.max
        if spec.wave == "manual":
            return self._current[tag]
        if var.type == "bool":
            return bool(self._current[tag])
        if spec.wave == "sine":
            mid, amp = (lo + hi) / 2.0, (hi - lo) / 2.0
            return mid + amp * math.sin(2.0 * math.pi * t / spec.period)
        if spec.wave == "step":
            return lo if (int(t / spec.period) % 2 == 0) else hi
        if spec.wave == "random":
            # 步长上限为量程 1/4：默认 step=1.0 相对小量程（如 4.0~4.35 V）
            # 会单帧跳满量程而退化为阶跃，须按量程自适应约束为随机游走
            step = abs(spec.step) if spec.step else (hi - lo) / 20.0
            span = hi - lo
            if span > 0:
                step = min(step, span / 4.0)
            nxt = float(self._current[tag]) + self._rng.uniform(-step, step)
            return _clamp(nxt, lo, hi)
        raise SimulatorError(f"未实现的波形: {spec.wave}")

    def tick(self, dt: float) -> list[SimSample]:
        """推进一个采样周期，返回帧合并后的样本列表（每 tag 至多 1 条）。"""
        d = _finite(dt, "dt")
        if d <= 0:
            raise SimulatorError("dt 必须为正数")
        self._t += d
        self._ticks += 1

        # 1. 自动波形（手动注入优先：pending 已存在的 tag 不被波形覆盖）
        for tag, spec in self._specs.items():
            if tag not in self._pending:
                value = self._wave_value(tag, spec, self._t)
                self._current[tag] = value
                self._pending[tag] = SimSample(tag, value, self._quality[tag])

        # 2. 质量码翻转即使值未变也必须发样本（数据有效性对运行态可见）
        for tag, code in self._quality.items():
            if code != self._published_quality.get(tag):
                old = self._pending.get(tag)
                if old is not None:
                    self._merged += 1
                self._pending[tag] = SimSample(tag, self._current[tag], code)

        frame = list(self._pending.values())
        self._pending.clear()
        for sample in frame:
            self._published_quality[sample.tag] = sample.quality
        self._samples += len(frame)
        return frame

    def diagnostics(self) -> dict[str, Any]:
        return {
            "time": round(self._t, 6),
            "ticks": self._ticks,
            "waves": len(self._specs),
            "waveforms": {t: s.wave for t, s in self._specs.items()},
            "tags": len(self._vars),
            "samples": self._samples,
            "injections": self._injections,
            "merged": self._merged,
            "seed": self._seed,
            "qualities": dict(self._quality),
        }
