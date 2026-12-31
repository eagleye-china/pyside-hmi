# src/pyside_hmi/core/macro.py
"""P3 受限宏 AST 解释器 · L2 纯 Python 零 Qt 内核（2026-12-31）。

方案 §6.3 要求「事件 → 函数列表（SetTag / 切屏 / 弹窗 / 脚本）」采用
``ActionPipeline``「声明式动作，禁任意 ``eval``」，其中 ``macro`` 标注为
**受限 AST**。本模块给出该受限 AST 的编译与执行，取代 P1/P3 单垂直切片中
``ACTION_MACRO_DEFERRED`` 的递延警告：

* **宏脚本即 AST**：结构化 JSON 语句数组，语句 op 白名单
  ``let / if / setTag / navigate / popup / noop``；无循环、无跳转、无函数定义、
  无任意调用、无属性访问，因此不存在 "解析任意源码" 的攻击面；
* **表达式单一事实源**：``when`` / ``expr`` 委托 ``ExpressionCompiler`` 的
  ``ast.parse`` + 节点白名单求值，禁 ``eval`` / ``exec``，并复核禁止记号；
* **编译期护栏**：语句数 / 嵌套深度 / 表达式长度 / 标识符词法 / 字面量类型 /
  op 与字段形状，全部来自 ``document.py`` 的契约常量；
* **运行期护栏**：步数预算、局部槽上限、派生动作数上限，越界即硬失败并留
  下可定位诊断；
* **权限不可绕过**：宏不直接产生副作用，只产出 :class:`MacroRun.actions`
  派生动作，由 ``ActionPipeline`` 统一施加 ``writeRole`` / 二次确认 /
  目标存在性守卫，且递归深度有上限。

不修改 L1（pyside-nova / pyside-orbit）源码，不改冻结面。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .document import (
    MACRO_ACTION_DEPTH_LIMIT, MACRO_ACTION_KINDS, MACRO_DERIVED_LIMIT,
    MACRO_EXPR_LIMIT, MACRO_LOCALS_LIMIT, MACRO_MAX_DEPTH,
    MACRO_MAX_STATEMENTS, MACRO_OPS, MACRO_STEP_BUDGET,
    _FORBIDDEN_EXPR_TOKENS as _DOC_FORBIDDEN_TOKENS,
    _ID_RE as _DOC_ID_RE,
)  # MACRO_ACTION_DEPTH_LIMIT 供 MACRO_LIMITS 与 ActionPipeline 共用
from .expression import CompiledExpression, ExpressionCompiler, ExpressionError

__all__ = [
    "MacroError", "MacroStatement", "CompiledMacro", "MacroRun", "MacroEngine",
    "script_of", "MACRO_LIMITS",
]

MACRO_LIMITS: dict[str, int] = {
    "maxStatements": MACRO_MAX_STATEMENTS,
    "maxDepth": MACRO_MAX_DEPTH,
    "stepBudget": MACRO_STEP_BUDGET,
    "maxLocals": MACRO_LOCALS_LIMIT,
    "maxExprLen": MACRO_EXPR_LIMIT,
    "maxDerived": MACRO_DERIVED_LIMIT,
    "maxActionDepth": MACRO_ACTION_DEPTH_LIMIT,
}

_LITERAL_TYPES = (int, float, str, bool, type(None))


class MacroError(ValueError):
    """受限宏编译/执行契约越界。"""


def script_of(action: dict[str, Any] | Any) -> Any:
    """从 ``macro`` 动作字典提取脚本（兼容直接传入语句数组）。"""
    if isinstance(action, dict) and action.get("kind") == "macro":
        return action.get("script")
    return action


@dataclass(frozen=True)
class MacroStatement:
    """编译后的单条 AST 语句（不可变，可缓存复用）。"""

    op: str
    name: str = ""
    expr: CompiledExpression | None = None
    tag: str = ""
    target: str = ""
    value: Any = None
    then: tuple["MacroStatement", ...] = ()
    otherwise: tuple["MacroStatement", ...] = ()


@dataclass(frozen=True)
class CompiledMacro:
    """编译产物：规范化语句树 + 规模诊断。"""

    name: str
    statements: tuple[MacroStatement, ...]
    statement_count: int
    expression_count: int
    max_depth: int

    def diagnostics(self) -> dict[str, Any]:
        return {"name": self.name, "statements": self.statement_count,
                "expressions": self.expression_count, "maxDepth": self.max_depth,
                "ops": sorted({s.op for s in self.statements})}


@dataclass
class MacroRun:
    """一次宏执行结果：派生动作 + 步数/分支/局部变量 + 诊断。"""

    actions: list[dict[str, Any]] = field(default_factory=list)
    steps: int = 0
    branches: int = 0
    locals: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    halted: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {"actions": [dict(a) for a in self.actions], "steps": self.steps,
                "branches": self.branches, "locals": dict(self.locals),
                "errors": list(self.errors), "halted": self.halted, "ok": self.ok}


class MacroEngine:
    """受限宏编译 + 执行；表达式求值全委托 ``ExpressionCompiler``。"""

    def __init__(self, compiler: ExpressionCompiler | None = None) -> None:
        self._compiler = compiler or ExpressionCompiler()
        self._compilations = 0
        self._runs = 0
        self._failures: list[str] = []

    # ---- 编译 ------------------------------------------------------------
    def compile(self, script: Any, name: str = "") -> CompiledMacro:
        raw = script_of(script)
        if isinstance(raw, dict) and "script" in raw:
            name = name or str(raw.get("name", ""))
            raw = raw.get("script")
        counter = [0, 0, 0]  # statements, expressions, max_depth
        try:
            statements = self._block(raw, 1, counter)
        except MacroError as exc:
            self._failures.append(str(exc))
            raise
        self._compilations += 1
        return CompiledMacro(name, statements, counter[0], counter[1], counter[2])

    def _block(self, raw: Any, depth: int, counter: list[int]) -> tuple[MacroStatement, ...]:
        if not isinstance(raw, list):
            raise MacroError("宏语句块必须为数组")
        if depth > MACRO_MAX_DEPTH:
            raise MacroError(f"宏嵌套深度超出预算 {MACRO_MAX_DEPTH}")
        counter[2] = max(counter[2], depth)
        out: list[MacroStatement] = []
        for idx, item in enumerate(raw):
            counter[0] += 1
            if counter[0] > MACRO_MAX_STATEMENTS:
                raise MacroError(f"宏语句数超出预算 {MACRO_MAX_STATEMENTS}")
            out.append(self._stmt(item, depth, counter, f"script[{idx}]"))
        return tuple(out)

    def _id(self, value: Any, where: str) -> str:
        if not isinstance(value, str) or not _DOC_ID_RE.match(value):
            raise MacroError(f"{where} 标识符非法: {value!r}")
        return value

    def _expr(self, value: Any, where: str, counter: list[int]) -> CompiledExpression:
        if not isinstance(value, str) or not value.strip():
            raise MacroError(f"{where} 表达式必须为非空字符串")
        if len(value) > MACRO_EXPR_LIMIT:
            raise MacroError(f"{where} 表达式长度超出预算 {MACRO_EXPR_LIMIT}")
        low = value.lower()
        for token in _DOC_FORBIDDEN_TOKENS:
            if token in low:
                raise MacroError(f"{where} 表达式含禁止记号: {token!r}")
        try:
            compiled = self._compiler.compile(value)
        except ExpressionError as exc:
            raise MacroError(f"{where} 表达式编译失败: {exc}") from exc
        counter[1] += 1
        return compiled

    def _literal(self, value: Any, where: str) -> Any:
        if not isinstance(value, _LITERAL_TYPES):
            raise MacroError(f"{where} 字面量类型非法: {type(value).__name__}")
        return value

    def _stmt(self, item: Any, depth: int, counter: list[int],
              where: str) -> MacroStatement:
        if not isinstance(item, dict):
            raise MacroError(f"{where} 语句必须为 JSON 对象")
        op = item.get("op")
        if op not in MACRO_OPS:
            raise MacroError(f"{where} 未知宏语句 op: {op!r}")
        if op == "noop":
            return MacroStatement(op)
        if op == "let":
            return MacroStatement(
                op, name=self._id(item.get("name"), where + ".name"),
                expr=self._expr(item.get("expr"), where + ".expr", counter))
        if op == "if":
            when = self._expr(item.get("when"), where + ".when", counter)
            then = self._block(item.get("then", []), depth + 1, counter)
            otherwise = self._block(item.get("else", []), depth + 1, counter)
            return MacroStatement(op, expr=when, then=then, otherwise=otherwise)
        if op == "setTag":
            tag = self._id(item.get("tag"), where + ".tag")
            if "expr" in item:
                return MacroStatement(
                    op, tag=tag,
                    expr=self._expr(item.get("expr"), where + ".expr", counter))
            return MacroStatement(
                op, tag=tag, value=self._literal(item.get("value"), where + ".value"))
        # navigate / popup
        return MacroStatement(op, target=self._id(item.get("target"), where + ".target"))

    def validate(self, script: Any) -> list[str]:
        """返回编译期问题消息列表（空列表表示可编译）。"""
        try:
            self.compile(script)
        except MacroError as exc:
            return [str(exc)]
        return []

    # ---- 执行 ------------------------------------------------------------
    def run(self, program: CompiledMacro | Any,
            context: dict[str, Any] | None = None, *,
            step_budget: int = MACRO_STEP_BUDGET) -> MacroRun:
        prog = program if isinstance(program, CompiledMacro) else self.compile(program)
        if step_budget <= 0 or step_budget > MACRO_STEP_BUDGET:
            raise MacroError(f"步数预算必须在 1..{MACRO_STEP_BUDGET}")
        run = MacroRun()
        ctx = dict(context or {})
        variables: dict[str, Any] = {}

        def merged() -> dict[str, Any]:
            return {**ctx, **variables}

        def emit(action: dict[str, Any]) -> None:
            if len(run.actions) >= MACRO_DERIVED_LIMIT:
                run.errors.append(f"派生动作数超出预算 {MACRO_DERIVED_LIMIT}")
                run.halted = "derived_budget"
                return
            run.actions.append(action)

        def block(stmts: tuple[MacroStatement, ...]) -> None:
            for st in stmts:
                if run.errors:
                    return
                run.steps += 1
                if run.steps > step_budget:
                    run.errors.append(f"步数预算耗尽（>{step_budget}）")
                    run.halted = "step_budget"
                    return
                self._exec_statement(st, block, merged, variables, emit, run)

        try:
            block(prog.statements)
        except (MacroError, ExpressionError) as exc:
            run.errors.append(f"宏执行失败: {exc}")
            run.halted = "macro_error"
        run.locals = dict(variables)
        self._runs += 1
        return run

    def diagnostics(self) -> dict[str, Any]:
        return {"compilations": self._compilations, "runs": self._runs,
                "failures": len(self._failures),
                "expressions": self._compiler.diagnostics(),
                "limits": dict(MACRO_LIMITS)}

    @staticmethod
    def _value(st: MacroStatement, scope: dict[str, Any]) -> Any:
        if st.expr is not None:
            return st.expr.evaluate(scope)
        return st.value

    @staticmethod
    def _exec_statement(st: MacroStatement, block: Any, scope: Any,
                        variables: dict[str, Any], emit: Any, run: MacroRun) -> None:
        """单条语句执行；只产出派生动作，不产生副作用。"""
        if st.op == "noop":
            return
        if st.op == "let":
            if st.name not in variables and len(variables) >= MACRO_LOCALS_LIMIT:
                run.errors.append(f"局部变量槽超出预算 {MACRO_LOCALS_LIMIT}")
                run.halted = "locals_budget"
                return
            try:
                variables[st.name] = MacroEngine._value(st, scope())
            except ExpressionError as exc:
                run.errors.append(f"let {st.name} 求值失败: {exc}")
                run.halted = "macro_error"
            return
        if st.op == "if":
            try:
                hit = bool(st.expr.evaluate_bool(scope()))
            except ExpressionError as exc:
                run.errors.append(f"if 条件求值失败: {exc}")
                run.halted = "macro_error"
                return
            run.branches += 1
            block(st.then if hit else st.otherwise)
            return
        if st.op == "setTag":
            try:
                value = MacroEngine._value(st, scope())
            except ExpressionError as exc:
                run.errors.append(f"setTag {st.tag} 求值失败: {exc}")
                run.halted = "macro_error"
                return
            emit({"kind": "setTag", "tag": st.tag, "value": value})
            return
        if st.op in MACRO_ACTION_KINDS:
            emit({"kind": st.op, "target": st.target})


def diagnostics() -> dict[str, Any]:
    """模块级契约诊断，供门禁静态核对。"""
    return {"ops": sorted(MACRO_OPS), "actionKinds": sorted(MACRO_ACTION_KINDS),
            "limits": dict(MACRO_LIMITS)}
