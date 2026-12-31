# src/pyside_hmi/core/tags.py
"""标签运行时（L2 纯 Python，零 Qt 依赖）。

``TagStore`` 持有变量的**当前工程值 / 质量码 / 死区基准**，是运行态唯一的数据真相：
- ``apply(samples)`` 消费 ``SimulatorEngine`` 的帧合并样本，做死区过滤与质量码传播；
- ``write(tag, value)`` 为命令写入口（setTag / PLCSIM 监控表），绕过死区；
- ``changed_tags()`` 给出本帧变更集，供 ``StateRuleEngine`` 与 QML 帧合并消费；
- ``values_dict()`` 返回工程值（已应用 ``scale``），规则求值与画布显示共用一套数值。

与 ``ProjectDocument`` 的边界：文档中的 ``variables[].value`` 只是**初始值声明**，
运行期值一律不回写文档，``ProjectDocument.revision`` 在 10 Hz 刷新中保持恒定。
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from .document import ProjectDocument, QUALITY_CODES, TagVariable
from .simulator import SimSample


class TagError(ValueError):
    """标签运行时调用非法。"""


@dataclass
class TagRuntime:
    """单变量运行态；``last_published`` 是死区判定基准。"""

    id: str
    type: str = "float"
    group: str = "默认"
    unit: str = ""
    connection: str = "sim"
    address: str = ""
    deadband: float = 0.0
    scale: float = 1.0
    value: Any = 0.0
    quality: str = "good"
    last_published: Any = None
    published_quality: str = "good"
    timestamp: float = 0.0
    updates: int = 0
    suppressed: int = 0

    @classmethod
    def from_variable(cls, var: TagVariable) -> TagRuntime:
        initial = var.value if var.value is not None else {
            "bool": False, "float": 0.0, "int": 0, "string": "", "enum": ""}.get(var.type, 0.0)
        quality = var.quality if var.quality in QUALITY_CODES else "good"
        return cls(
            id=var.id, type=var.type, group=var.group, unit=var.unit,
            connection=var.connection, address=var.address,
            deadband=float(var.deadband), scale=float(var.scale),
            value=copy.deepcopy(initial), quality=quality,
            last_published=copy.deepcopy(initial), published_quality=quality,
        )

    def scaled(self) -> Any:
        """工程值：数值型应用 scale，其余原样。"""
        if isinstance(self.value, (int, float)) and not isinstance(self.value, bool):
            return self.value * self.scale
        return self.value

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "type": self.type, "group": self.group, "unit": self.unit,
            "value": copy.deepcopy(self.value), "scaled": self.scaled(),
            "quality": self.quality, "deadband": self.deadband, "scale": self.scale,
            "timestamp": self.timestamp, "updates": self.updates, "suppressed": self.suppressed,
        }


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class TagStore:
    """变量运行值的单一事实源；不持有 QObject，可独立单测。"""

    def __init__(self) -> None:
        self._tags: dict[str, TagRuntime] = {}
        self._changed: tuple[str, ...] = ()
        self._frames: int = 0
        self._writes: int = 0
        self._suppressed: int = 0

    # ---- 绑定与查询 -----------------------------------------------------
    def bind(self, doc: ProjectDocument) -> None:
        self._tags = {v.id: TagRuntime.from_variable(v) for v in doc.variables}
        self._changed = ()
        self._frames = 0
        self._writes = 0
        self._suppressed = 0

    def _require(self, tag: str) -> TagRuntime:
        rt = self._tags.get(tag)
        if rt is None:
            raise TagError(f"未知变量: {tag}")
        return rt

    @property
    def frame_count(self) -> int:
        return self._frames

    def tags(self) -> tuple[str, ...]:
        return tuple(self._tags)

    def get(self, tag: str) -> dict[str, Any]:
        return self._require(tag).to_dict()

    def value(self, tag: str) -> Any:
        """工程值（已应用 scale），供绑定与表达式求值。"""
        return self._require(tag).scaled()

    def raw_value(self, tag: str) -> Any:
        return copy.deepcopy(self._require(tag).value)

    def quality(self, tag: str) -> str:
        return self._require(tag).quality

    def values_dict(self) -> dict[str, Any]:
        return {t: rt.scaled() for t, rt in self._tags.items()}

    def qualities_dict(self) -> dict[str, str]:
        return {t: rt.quality for t, rt in self._tags.items()}

    def units_dict(self) -> dict[str, str]:
        return {t: rt.unit for t, rt in self._tags.items()}

    def changed_tags(self) -> tuple[str, ...]:
        return self._changed

    # ---- 死区与发布判定 -------------------------------------------------
    def _should_publish(self, rt: TagRuntime, value: Any, quality: str) -> bool:
        if quality != rt.quality:
            return True
        if rt.deadband > 0 and _numeric(value) and _numeric(rt.last_published):
            return abs(float(value) - float(rt.last_published)) > rt.deadband
        return value != rt.last_published

    def _publish(self, rt: TagRuntime, value: Any, quality: str,
                 timestamp: float, *, force: bool = False) -> bool:
        if quality not in QUALITY_CODES:
            raise TagError(f"质量码非法: {quality!r}")
        if not force and not self._should_publish(rt, value, quality):
            rt.suppressed += 1
            self._suppressed += 1
            return False
        rt.value = copy.deepcopy(value)
        rt.quality = quality
        rt.last_published = copy.deepcopy(value)
        rt.published_quality = quality
        rt.timestamp = timestamp
        rt.updates += 1
        return True

    def apply(self, samples: Iterable[SimSample], *, timestamp: float = 0.0) -> tuple[str, ...]:
        """消费一帧样本（帧合并后），返回本帧实际发布的变量 ID 元组。"""
        ts = float(timestamp)
        changed: list[str] = []
        for sample in samples:
            rt = self._tags.get(sample.tag)
            if rt is None:
                raise TagError(f"样本引用未知变量: {sample.tag}")
            if self._publish(rt, sample.value, sample.quality, ts):
                changed.append(sample.tag)
        self._frames += 1
        self._changed = tuple(dict.fromkeys(changed))
        return self._changed

    def write(self, tag: str, value: Any, *, timestamp: float = 0.0,
              quality: str | None = None) -> bool:
        """命令写（绕过死区）；仅变更运行态，不修改文档。"""
        rt = self._require(tag)
        q = quality or rt.quality
        ok = self._publish(rt, value, q, float(timestamp), force=True)
        if ok:
            self._writes += 1
            self._changed = (tag,)
        return ok

    def diagnostics(self) -> dict[str, Any]:
        return {
            "tags": len(self._tags),
            "frames": self._frames,
            "writes": self._writes,
            "suppressed": self._suppressed,
            "changed": list(self._changed),
            "updates": {t: rt.updates for t, rt in self._tags.items()},
            "suppressedByTag": {t: rt.suppressed for t, rt in self._tags.items()},
            "qualities": self.qualities_dict(),
        }
