"""calc.eval：安全的四则运算求值（mode=real）。

只允许数字常量、+ - * /、括号和一元正负号；
布尔值、字符串、名称、** // %、函数调用、非有限结果一律 ValueError
（执行器映射为 bad_args）。
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Any, Dict, Mapping

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return True
    return math.isfinite(value)


def _evaluate(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        if not _is_finite_number(node.value):
            raise ValueError(f"仅允许有限数值常量，收到 {node.value!r}")
        return node.value
    if isinstance(node, ast.BinOp):
        op = _BINOPS.get(type(node.op))
        if op is None:
            raise ValueError(f"不支持的运算符 {type(node.op).__name__}")
        value = op(_evaluate(node.left), _evaluate(node.right))
        if not _is_finite_number(value):
            raise ValueError("运算结果不是有限数值")
        return value
    if isinstance(node, ast.UnaryOp):
        operand = _evaluate(node.operand)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ValueError(f"不支持的一元运算符 {type(node.op).__name__}")
    raise ValueError(f"不支持的语法节点 {type(node).__name__}")


def calc_eval(args: Mapping[str, Any]) -> Dict[str, Any]:
    """按 args.expr 求值，返回 {"value": number}。"""
    expr = args["expr"]
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"表达式语法错误: {exc.msg}") from exc

    try:
        value = _evaluate(tree.body)
    except ZeroDivisionError as exc:
        raise ValueError("除零") from exc
    except OverflowError as exc:
        raise ValueError("数值溢出") from exc

    return {"value": value}
