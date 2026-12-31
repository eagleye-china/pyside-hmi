# src/pyside_hmi/core/state_rules.py
"""StateRule 运行视图引擎（L2 纯 Python，零 Qt 依赖）。

把「静态属性 + 变量绑定 + 动画规则 + 报警条件」解析为每元素的最终属性字典，
供 L4 ``RuntimeViewStore`` 与 QML 运行视图单向消费。对应方案 §6.3、§8 P1
「模拟器 10 Hz 驱动数值/颜色/状态正确」。

合并顺序（后者覆盖前者，越动态优先级越高）：
1. ``SymbolRegistry.resolved_properties()``：库类型默认值 + 实例 props；
2. ``bindings``：图元绑定槽 ← TagStore 工程值；
3. ``stateRules``：按 priority 升序应用（同优先级按声明顺序），高优先级最后覆盖。

质量码护栏：规则/报警引用的变量若质量为 ``bad``/``uncertain``，该规则本帧不命中
（数据无效不驱动动画，避免坏数据误触发），并在诊断中记账。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from ..symbols.registry import SymbolRegistry
from .document import ProjectDocument, ScreenElement
from .expression import ExpressionCompiler, ExpressionError


class StateRuleError(ValueError):
    """状态规则编译或求值配置非法。"""


@dataclass(frozen=True)
class RuleHit:
    """一次规则命中记录，供诊断与运行视图状态栏消费。"""

    screen: str
    element: str
    when: str
    priority: int
    overrides: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"screen": self.screen, "element": self.element, "when": self.when,
                "priority": self.priority, "overrides": copy.deepcopy(self.overrides)}


@dataclass
class EvaluationResult:
    """一帧运行视图的求值产物。"""

    screen: str
    resolved: dict[str, dict[str, Any]] = field(default_factory=dict)
    hits: list[RuleHit] = field(default_factory=list)
    active_alarms: list[str] = field(default_factory=list)
    skipped_quality: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"screen": self.screen, "resolved": copy.deepcopy(self.resolved),
                "hits": [h.to_dict() for h in self.hits],
                "activeAlarms": list(self.active_alarms),
                "skippedQuality": self.skipped_quality}


class StateRuleEngine:
    """编译并求值状态规则与报警条件；不持有 Qt 对象。"""

    def __init__(self) -> None:
        self._compiler = ExpressionCompiler()
        self._doc: ProjectDocument | None = None
        self._registry: SymbolRegistry | None = None
        self._errors: list[str] = []
        self._last: EvaluationResult | None = None
        self._evaluations: int = 0
        self._quality_skips: int = 0

    # ---- 绑定与编译 -----------------------------------------------------
    def bind(self, doc: ProjectDocument, registry: SymbolRegistry | None = None) -> list[str]:
        """编译全部 when / condition；返回编译错误列表（不抛异常，便于一致性检查汇总）。"""
        self._doc = doc
        self._registry = registry
        self._errors = []
        self._last = None
        for screen in doc.screens:
            for el in screen.elements:
                for idx, rule in enumerate(el.stateRules):
                    self._try_compile(rule.when, f"screens[{screen.id}].elements[{el.id}].stateRules[{idx}].when")
        for alarm in doc.alarms:
            self._try_compile(alarm.condition, f"alarms[{alarm.id}].condition")
        return list(self._errors)

    def _try_compile(self, source: str, path: str) -> None:
        try:
            self._compiler.compile(source)
        except ExpressionError as exc:
            self._errors.append(f"{path}: {exc}")

    @property
    def compile_errors(self) -> list[str]:
        return list(self._errors)

    def _require_doc(self) -> ProjectDocument:
        if self._doc is None:
            raise StateRuleError("StateRuleEngine 尚未 bind() 文档")
        return self._doc

    def quality_ok(self, names: tuple[str, ...], qualities: dict[str, str]) -> bool:
        """规则依赖变量是否全部为 good；缺质量码按 good 处理。"""
        return all(qualities.get(name, "good") == "good" for name in names)

    # ---- 一帧求值 -------------------------------------------------------
    def evaluate(self, screen_id: str, values: dict[str, Any], *,
                 qualities: dict[str, str] | None = None) -> EvaluationResult:
        doc = self._require_doc()
        screen = doc.get_screen(screen_id)
        if screen is None:
            raise StateRuleError(f"画面不存在: {screen_id}")
        q = qualities or {}
        result = EvaluationResult(screen=screen_id)
        self._evaluations += 1

        for el in screen.elements:
            resolved = self._base_props(el)
            # 2. 绑定：槽 ← 工程值
            for prop, var_id in el.bindings.items():
                resolved[prop] = copy.deepcopy(values.get(var_id))
            # 3. 规则：priority 升序，高优先级最后覆盖
            ordered = sorted(enumerate(el.stateRules),
                             key=lambda pair: (pair[1].priority, pair[0]))
            for _idx, rule in ordered:
                compiled = self._compiler.compile(rule.when)
                if not self.quality_ok(compiled.names, q):
                    result.skipped_quality += 1
                    self._quality_skips += 1
                    continue
                try:
                    matched = compiled.evaluate_bool(values)
                except ExpressionError:
                    matched = False
                if matched:
                    resolved.update(copy.deepcopy(rule.overrides))
                    result.hits.append(RuleHit(screen_id, el.id, rule.when,
                                               rule.priority, rule.overrides))
            result.resolved[el.id] = resolved

        for alarm in doc.alarms:
            compiled = self._compiler.compile(alarm.condition)
            if not self.quality_ok(compiled.names, q):
                result.skipped_quality += 1
                self._quality_skips += 1
                continue
            try:
                if compiled.evaluate_bool(values):
                    result.active_alarms.append(alarm.id)
            except ExpressionError:
                continue
        self._last = result
        return result

    def _base_props(self, el: ScreenElement) -> dict[str, Any]:
        """第 1 层：库类型默认值 + 实例 props；无 registry 时退化为纯 props。"""
        if self._registry is not None:
            try:
                return dict(self._registry.resolved_properties(
                    el.to_symbol_instance(self._registry)))
            except Exception:  # noqa: BLE001 - 缺失类型时退化为实例 props，由 Validator 报 error
                pass
        return copy.deepcopy(el.props)

    # ---- 便捷查询与诊断 -------------------------------------------------
    def resolved_props(self, screen_id: str, values: dict[str, Any], *,
                       qualities: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
        return self.evaluate(screen_id, values, qualities=qualities).resolved

    def referenced_variables(self) -> set[str]:
        """收集规则与报警表达式引用的变量，补齐 document.used_variables()。"""
        doc = self._require_doc()
        used: set[str] = set()
        for screen in doc.screens:
            for el in screen.elements:
                for rule in el.stateRules:
                    try:
                        used.update(self._compiler.referenced_names(rule.when))
                    except ExpressionError:
                        pass
        for alarm in doc.alarms:
            try:
                used.update(self._compiler.referenced_names(alarm.condition))
            except ExpressionError:
                pass
        return used

    def diagnostics(self) -> dict[str, Any]:
        return {
            "compiler": self._compiler.diagnostics(),
            "compileErrors": list(self._errors),
            "evaluations": self._evaluations,
            "qualitySkips": self._quality_skips,
            "last": self._last.to_dict() if self._last else None,
        }
