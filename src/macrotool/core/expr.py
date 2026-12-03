"""A small, safe expression evaluator for step parameters.

Expressions are used by `loop` counts, `if` conditions and `set` values.
Only literals, variables, arithmetic, comparisons, boolean operators and a
fixed set of functions are allowed: never `eval`, attribute access, calls to
arbitrary objects or comprehensions.
"""

from __future__ import annotations

import ast

MAX_TEXT = 2000
MAX_DEPTH = 40
MAX_EXPONENT = 32
MAX_REPEAT = 1000

FUNCTIONS = {
    "abs": abs,
    "int": int,
    "float": float,
    "str": str,
    "len": len,
    "min": min,
    "max": max,
    "round": round,
    **{name: getattr(str, name) for name in ("lower", "upper")},
}


class ExprError(ValueError):
    pass


def evaluate(text: str, variables: dict):
    """Evaluate `text` against the variables. Missing names read as 0."""
    if not isinstance(text, str):
        raise ExprError("expression must be text")
    text = text.strip()
    if not text:
        raise ExprError("the expression is empty")
    if len(text) > MAX_TEXT:
        raise ExprError("the expression is too long")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"bad expression: {e.msg}") from None
    return _eval(tree.body, variables, 0)


def evaluate_number(text: str, variables: dict) -> float:
    """Evaluate to a number; booleans are 0/1, numeric strings are parsed."""
    value = evaluate(text, variables)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    try:
        return float(str(value).strip())
    except ValueError:
        raise ExprError(f"{text!r} is not a number") from None


def evaluate_bool(text: str, variables: dict) -> bool:
    value = evaluate(text, variables)
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def _eval(node: ast.AST, variables: dict, depth: int):
    if depth > MAX_DEPTH:
        raise ExprError("the expression is nested too deeply")
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)) or node.value is None:
            return node.value
        raise ExprError("unsupported literal")
    if isinstance(node, ast.Name):
        return variables.get(node.id, 0)
    if isinstance(node, ast.UnaryOp):
        value = _eval(node.operand, variables, depth + 1)
        if isinstance(node.op, ast.USub):
            return -_number(value)
        if isinstance(node.op, ast.UAdd):
            return +_number(value)
        if isinstance(node.op, ast.Not):
            return not _truth(value)
        raise ExprError("unsupported operator")
    if isinstance(node, ast.BoolOp):
        values = [_truth(_eval(v, variables, depth + 1)) for v in node.values]
        if isinstance(node.op, ast.And):
            return all(values)
        if isinstance(node.op, ast.Or):
            return any(values)
        raise ExprError("unsupported boolean operator")
    if isinstance(node, ast.BinOp):
        left = _eval(node.left, variables, depth + 1)
        right = _eval(node.right, variables, depth + 1)
        return _binary(node.op, left, right)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, variables, depth + 1)
        for op, comparator in zip(node.ops, node.comparators, strict=False):
            right = _eval(comparator, variables, depth + 1)
            if not _compare(op, left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        return _call(node, variables, depth)
    raise ExprError("this expression is not allowed")


def _truth(value) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def _number(value) -> float:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    try:
        return float(str(value).strip())
    except ValueError:
        raise ExprError(f"{value!r} is not a number") from None


def _binary(op, left, right):
    if isinstance(op, ast.Add):
        if isinstance(left, str) or isinstance(right, str):
            return str(left) + str(right)
        return _number(left) + _number(right)
    if isinstance(op, ast.Sub):
        return _number(left) - _number(right)
    if isinstance(op, ast.Mult):
        if isinstance(left, str) or isinstance(right, str):
            text = left if isinstance(left, str) else right
            count = int(_number(right if isinstance(left, str) else left))
            if count < 0 or count > MAX_REPEAT:
                raise ExprError("string repeat is out of range")
            return text * count
        return _number(left) * _number(right)
    if isinstance(op, ast.Div):
        divisor = _number(right)
        if divisor == 0:
            raise ExprError("division by zero")
        return _number(left) / divisor
    if isinstance(op, ast.FloorDiv):
        divisor = _number(right)
        if divisor == 0:
            raise ExprError("division by zero")
        return _number(left) // divisor
    if isinstance(op, ast.Mod):
        divisor = _number(right)
        if divisor == 0:
            raise ExprError("division by zero")
        return _number(left) % divisor
    if isinstance(op, ast.Pow):
        base, exponent = _number(left), _number(right)
        if abs(exponent) > MAX_EXPONENT:
            raise ExprError("the exponent is too large")
        return base**exponent
    raise ExprError("unsupported operator")


def _compare(op, left, right) -> bool:
    try:
        if isinstance(op, ast.Eq):
            return left == right
        if isinstance(op, ast.NotEq):
            return left != right
        if isinstance(op, ast.Lt):
            return _number(left) < _number(right)
        if isinstance(op, ast.LtE):
            return _number(left) <= _number(right)
        if isinstance(op, ast.Gt):
            return _number(left) > _number(right)
        if isinstance(op, ast.GtE):
            return _number(left) >= _number(right)
        if isinstance(op, ast.In):
            return left in right
        if isinstance(op, ast.NotIn):
            return left not in right
    except TypeError:
        raise ExprError("these values can't be compared") from None
    raise ExprError("unsupported comparison")


def _call(node: ast.Call, variables: dict, depth: int):
    if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
        raise ExprError("that function is not available")
    if node.keywords:
        raise ExprError("keyword arguments are not available")
    fn = FUNCTIONS[node.func.id]
    args = [_eval(arg, variables, depth + 1) for arg in node.args]
    try:
        return fn(*args)
    except (TypeError, ValueError, OverflowError) as e:
        raise ExprError(str(e)) from None
