# src/pyside_hmi/core/expression.py
"""白名单 AST 表达式解释器（L2 纯 Python，零 Qt 依赖）。

旗舰版方案 §6.3 要求「表达式采用白名单 AST 解释器（禁 eval/exec）」，P1 垂直切片
落地其最小可用实现，供 ``StateRule.when`` 与 ``AlarmRule.condition`` 求值：
- 仅允许 字面量 / 变量引用 / 算术 / 比较 / 布尔逻辑 / 一元运算；
- **显式拒绝** Call、Attribute、Subscript、Lambda、推导式、f-string、海象等所有
  可能产生副作用或访问宿主对象的节点；
- 与 ``document._check_expression`` 的禁止记号静态检查形成双保险；
- 受限宏（macro）仍按方案留在 P3，本模块不提供任何函数/宏调用能力。
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from .document import _FORBIDDEN_EXPR_TOKENS


class ExpressionError(ValueError):
    """表达式语法非法、节点越界或求值失败。"""


_LITERALS = {"true": True, "false": False, "null": None, "none": None}
_ALLOWED_BINOP = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)
_ALLOWED_CMPOP = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_ALLOWED_UNARYOP = (ast.Not, ast.USub, ast.UAdd)
_ALLOWED_BOOLOP = (ast.And, ast.Or)
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare,
    ast.Name, ast.Load, ast.Constant, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd,
    * _ALLOWED_BINOP, * _ALLOWED_CMPOP,
)


@dataclass(frozen=True)
class CompiledExpression:
    """编译产物：可复用的 AST + 依赖变量集合。"""

    source: str
    tree: ast.Expression
    names: tuple[str, ...]

    def evaluate(self, context: dict[str, Any]) -> Any:
        try:
            return _eval(self.tree.body, context)
        except ExpressionError:
            raise
        except (TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
            raise ExpressionError(f"表达式求值失败 {self.source!r}: {exc}") from exc

    def evaluate_bool(self, context: dict[str, Any]) -> bool:
        return bool(self.evaluate(context))


def _eval(node: ast.AST, ctx: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)) or node.value is None:
            return node.value
        raise ExpressionError(f"不支持的字面量: {type(node.value).__name__}")
    if isinstance(node, ast.Name):
        key = node.id
        if key in _LITERALS:
            return _LITERALS[key]
        if key not in ctx:
            raise ExpressionError(f"表达式引用未知变量: {key}")
        return ctx[key]
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, ctx)
        if isinstance(node.op, ast.Not):
            return not operand
        if isinstance(node.op, ast.USub):
            return -operand
        return +operand
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, ctx), _eval(node.right, ctx)
        try:
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            return left % right
        except ZeroDivisionError:
            return 0
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for value in node.values:
                result = _eval(value, ctx)
                if not result:
                    return result
            return result
        for value in node.values:
            result = _eval(value, ctx)
            if result:
                return result
        return result
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval(comparator, ctx)
            if not _compare(op, left, right):
                return False
            left = right
        return True
    raise ExpressionError(f"不支持的 AST 节点: {type(node).__name__}")


def _compare(op: ast.cmpop, left: Any, right: Any) -> bool:
    try:
        if isinstance(op, ast.Eq):
            return bool(left == right)
        if isinstance(op, ast.NotEq):
            return bool(left != right)
        if isinstance(op, ast.Lt):
            return bool(left < right)
        if isinstance(op, ast.LtE):
            return bool(left <= right)
        if isinstance(op, ast.Gt):
            return bool(left > right)
        return bool(left >= right)
    except TypeError:
        return False


def _normalize_operators(source: str) -> str:
    """博途/C 风格 ``&&`` ``||`` ``!`` → Python AST 可接受形式。

    方案 §6.3 契约样例（``voltage >= 4.0 && voltage <= 4.2``）使用博途式记号，
    而 ``ast.parse`` 只识别 and/or/not。逐字符扫描并跳过引号内字符串，
    避免替换掉字符串常量内容；这是词法归一化，不是任意字符串替换，
    归一化结果仍须完整通过节点白名单。
    """
    out: list[str] = []
    i, n = 0, len(source)
    quote: str | None = None
    while i < n:
        ch = source[i]
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(source[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if source.startswith("&&", i):
            out.append(" and ")
            i += 2
            continue
        if source.startswith("||", i):
            out.append(" or ")
            i += 2
            continue
        if ch == "!" and not source.startswith("!=", i):
            out.append(" not ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class ExpressionCompiler:
    """带缓存的编译/求值器；编译期完成节点白名单与禁止记号复核。"""

    def __init__(self) -> None:
        self._cache: dict[str, CompiledExpression] = {}
        self._failures: list[str] = []

    def compile(self, source: str) -> CompiledExpression:
        if not isinstance(source, str) or not source.strip():
            raise ExpressionError("表达式不能为空")
        cached = self._cache.get(source)
        if cached is not None:
            return cached
        low = source.lower()
        for token in _FORBIDDEN_EXPR_TOKENS:
            if token in low:
                self._failures.append(source)
                raise ExpressionError(f"表达式含禁止记号: {token!r}")
        try:
            tree = ast.parse(_normalize_operators(source), mode="eval")
        except SyntaxError as exc:
            self._failures.append(source)
            raise ExpressionError(f"表达式语法错误: {exc.msg}") from exc
        for node in ast.walk(tree):
            if not isinstance(node, _ALLOWED_NODES):
                self._failures.append(source)
                raise ExpressionError(f"表达式含禁止 AST 节点: {type(node).__name__}")
        names = tuple(sorted({n.id for n in ast.walk(tree)
                              if isinstance(n, ast.Name) and n.id not in _LITERALS}))
        compiled = CompiledExpression(source, tree, names)
        self._cache[source] = compiled
        return compiled

    def evaluate(self, source: str, context: dict[str, Any]) -> Any:
        return self.compile(source).evaluate(context)

    def evaluate_bool(self, source: str, context: dict[str, Any]) -> bool:
        return self.compile(source).evaluate_bool(context)

    def referenced_names(self, source: str) -> tuple[str, ...]:
        return self.compile(source).names

    def diagnostics(self) -> dict[str, Any]:
        return {"compiled": len(self._cache), "failures": len(self._failures),
                "sources": sorted(self._cache)}
