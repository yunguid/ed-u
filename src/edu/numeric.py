"""Deterministic numeric checking: reference values come from code, never from the model's arithmetic.

An assignment's `data` (named inputs) and `steps` (named formulas) are evaluated here by a whitelisting AST
evaluator: float arithmetic, a few math functions, irr/npv. There are no attributes, subscripts, comprehensions,
lambdas or names outside the environment, so an expression cannot reach Python objects. All constants are
floats, so `**` cannot build a huge integer.
"""

import ast
import math
import re
from collections.abc import Callable, Mapping


class ExprError(ValueError):
    pass


def _irr(*flows: float) -> float:
    """Internal rate of return of cash flows at t = 0, 1, ...; bisection on (-0.9999, 10)."""
    if not all(math.isfinite(f) for f in flows):
        raise ExprError("irr cash flows must be finite")
    if not (any(f < 0 for f in flows) and any(f > 0 for f in flows)):
        raise ExprError("irr needs at least one negative and one positive cash flow")
    # Strip trailing zero flows so the final term has exponent 0 when scaled by (1 + r)^N for r < 0.
    end = len(flows)
    while end > 0 and flows[end - 1] == 0.0:
        end -= 1
    trimmed = flows[:end]
    scale = max(abs(f) for f in trimmed)
    scaled = [f / scale for f in trimmed]

    def npv_scaled(r: float) -> float:
        """Sign-preserving scaled NPV via Horner's rule: never divides by 0 or overflows (1 + r)**t."""
        x = 1.0 + r
        acc = 0.0
        if x >= 1.0:
            u = 1.0 / x
            for f in reversed(scaled):
                acc = acc * u + f
        else:
            for f in scaled:
                acc = acc * x + f
        return acc

    lo, hi = -0.9999, 10.0
    v_lo, v_hi = npv_scaled(lo), npv_scaled(hi)
    if v_lo == 0.0:
        return lo
    if v_hi == 0.0:
        return hi
    if (v_lo > 0.0) == (v_hi > 0.0):
        raise ExprError("irr has no root in (-99.99%, 1000%)")
    for _ in range(200):
        mid = (lo + hi) / 2
        v_mid = npv_scaled(mid)
        if v_mid == 0.0:
            return mid
        if (v_lo > 0.0) != (v_mid > 0.0):
            hi = mid
        else:
            lo, v_lo = mid, v_mid
    return (lo + hi) / 2


def _npv(rate: float, *flows: float) -> float:
    return sum(f / (1 + rate) ** t for t, f in enumerate(flows))


FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs, "min": min, "max": max, "round": lambda x, n=0.0: round(x, int(n)), "sqrt": math.sqrt, "exp": math.exp, "ln": math.log,
    "log10": math.log10, "irr": _irr, "npv": _npv,
}
_BINOPS = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b,
}
MAX_EXPR_CHARS = 400


def evaluate(expr: str, env: Mapping[str, float]) -> float:
    if len(expr) > MAX_EXPR_CHARS:
        raise ExprError(f"expression longer than {MAX_EXPR_CHARS} characters")
    try:
        tree = ast.parse(expr.replace("^", "**"), mode="eval")
    except SyntaxError as e:
        raise ExprError(f"syntax error in {expr!r}: {e.msg}") from None

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ExprError(f"unknown name {node.id!r}")
            return float(env[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return _BINOPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS and not node.keywords:
            return float(FUNCS[node.func.id](*(ev(a) for a in node.args)))
        raise ExprError(f"not allowed in an expression: {ast.dump(node)[:80]}")

    try:
        value = ev(tree)
    except (ZeroDivisionError, OverflowError, ValueError, TypeError) as e:
        raise ExprError(f"{expr!r} failed: {type(e).__name__}: {e}") from None
    if isinstance(value, complex) or not math.isfinite(value):
        raise ExprError(f"{expr!r} is not a finite real number")
    return value


def evaluate_steps(data: Mapping[str, float], steps: list[tuple[str, str]]) -> dict[str, float]:
    """Evaluate named steps in order; each may use the data and earlier steps. Returns data + step values."""
    env = dict(data)
    for name, expr in steps:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            raise ExprError(f"step name {name!r} must be snake_case")
        if name in env:
            raise ExprError(f"step name {name!r} is defined twice")
        env[name] = evaluate(expr, env)
    return env


_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def parse_number(raw: str) -> tuple[float | None, bool]:
    """Parse a learner's typed number. Returns (value, had_percent_sign).

    Accepts thousands separators, a leading currency sign, a trailing unit word or symbol ("2.7x", "21.4 %",
    "$1,250m"), a unicode minus, and parentheses for negatives ("(10)", "(10)%", "($1,250m)"). Anything with two
    numbers is rejected (None).
    """
    s = raw.strip().replace("−", "-").replace(",", "").replace("\xa0", " ")
    matches = list(_NUMBER.finditer(s))
    if len(matches) != 1:
        return None, False
    match = matches[0]
    num_str = match.group(0)
    value = float(num_str)
    before = s[: match.start()]
    after = s[match.end() :]
    close_idx = after.find(")")
    open_idx = after.find("(")
    in_parens = before.rfind("(") > before.rfind(")") and close_idx != -1 and (open_idx == -1 or close_idx < open_idx)
    if in_parens and not num_str.startswith(("+", "-")):
        value = 0.0 if value == 0.0 else -value
    return value, "%" in s


def check_value(raw: str, expected: float, unit: str, rel_tol: float, abs_tol: float) -> dict:
    """Code verdict for one numeric field. `unit == "%"` means the expected value is in percent points."""
    value, had_percent = parse_number(raw)
    if value is None:
        return {"status": "unparseable", "value": None, "expected": expected,
                "message": "Enter a single number (units are optional)."}
    ok = math.isclose(value, expected, rel_tol=rel_tol, abs_tol=abs_tol)
    if not ok and unit == "%" and not had_percent and math.isclose(value * 100, expected, rel_tol=rel_tol, abs_tol=abs_tol):
        return {"status": "format", "value": value, "expected": expected,
                "message": f"That looks like a fraction; this field is in percent (you may mean {value * 100:g})."}
    if not ok and unit == "fraction" and had_percent and math.isclose(value / 100, expected, rel_tol=rel_tol, abs_tol=abs_tol):
        return {"status": "format", "value": value, "expected": expected,
                "message": f"That looks like a percent; this field expects a fraction (you may mean {value / 100:g})."}
    return {"status": "correct" if ok else "incorrect", "value": value, "expected": expected,
            "error_rel": (value - expected) / expected if expected else None, "message": ""}
