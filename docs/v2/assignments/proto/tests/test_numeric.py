import math

import pytest

from edu_assign import numeric
from edu_assign.numeric import ExprError, check_value, evaluate, evaluate_steps, parse_number

LBO_DATA = {"entry_ebitda": 50, "entry_multiple": 10, "leverage": 6, "growth": 0.08, "years": 5,
            "exit_multiple": 10, "paydown": 100}
LBO_STEPS = [
    ("entry_ev", "entry_ebitda * entry_multiple"),
    ("debt", "entry_ebitda * leverage"),
    ("equity_in", "entry_ev - debt"),
    ("exit_ebitda", "entry_ebitda * (1 + growth) ** years"),
    ("exit_ev", "exit_ebitda * exit_multiple"),
    ("equity_out", "exit_ev - (debt - paydown)"),
    ("moic", "equity_out / equity_in"),
    ("irr", "moic ** (1 / years) - 1"),
    ("irr_flows", "irr(-equity_in, 0, 0, 0, 0, equity_out)"),
]


def test_lbo_reference_values():
    env = evaluate_steps(LBO_DATA, LBO_STEPS)
    assert env["moic"] == pytest.approx(534.664 / 200, rel=1e-4)
    assert env["irr"] == pytest.approx(env["irr_flows"], abs=1e-9)   # closed form == bisection


@pytest.mark.parametrize("expr", [
    "__import__('os').system('true')", "().__class__", "entry_ebitda.real", "[1][0]", "(lambda: 1)()",
    "open('x')", "10 ** 10 ** 10", "sqrt(-1)", "1 / 0", "(-8) ** (1/3)", "x if 1 else 2",
])
def test_hostile_or_invalid_expressions_are_rejected(expr):
    t = __import__("time").monotonic()
    with pytest.raises(ExprError):
        evaluate(expr, {"entry_ebitda": 1.0})
    assert __import__("time").monotonic() - t < 0.5


@pytest.mark.parametrize("raw,value,pct", [
    ("2.67", 2.67, False), ("2.67x", 2.67, False), ("21.7%", 21.7, True), (" $1,250.5m ", 1250.5, False),
    ("(3.2)", -3.2, False), ("−0.5", -0.5, False), ("1e3", 1000.0, False),
])
def test_parse_number(raw, value, pct):
    assert parse_number(raw) == (pytest.approx(value), pct)


@pytest.mark.parametrize("raw", ["", "about two", "2.6 to 2.7", "2.6/2.7"])
def test_parse_number_rejects_ambiguous(raw):
    assert parse_number(raw)[0] is None


def test_check_value_tolerance_and_percent_hint():
    assert check_value("2.67x", 2.6733, "x", 0.01, 0)["status"] == "correct"
    assert check_value("3.67", 2.6733, "x", 0.01, 0)["status"] == "incorrect"
    assert check_value("21.7", 21.72, "%", 0, 0.3)["status"] == "correct"
    r = check_value("0.217", 21.72, "%", 0, 0.3)
    assert r["status"] == "format" and "percent" in r["message"]
    assert check_value("0.217%", 21.72, "%", 0, 0.3)["status"] == "incorrect"
