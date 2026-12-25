"""Fast AST rejection of generated scene code before anything runs. The sandbox, not this, is the security boundary."""

import ast

ALLOWED_IMPORTS = {"from edscene import *", "import numpy as np", "import math"}
BANNED_BUILTINS = {
    "open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars",
    "getattr", "setattr", "delattr", "input", "breakpoint",
}
BANNED_MODULES = {"os", "sys", "subprocess", "shutil", "pathlib", "config", "utils", "tempconfig",
                  "ctypes", "ctypeslib", "f2py", "importlib", "builtins", "socket"}
BANNED_FILE_IO = {"load", "loadtxt", "genfromtxt", "fromfile", "fromregex", "save", "savez", "savez_compressed",
                  "savetxt", "tofile", "memmap", "DataSource"}
REMOVED_APIS = {
    "ShowCreation": "Create",
    "ShowCreationThenDestruction": "ShowPassingFlash",
    "TexMobject": "MathTex",
    "TextMobject": "Tex or Text",
    "OldTex": "Tex or MathTex",
    "OldTexText": "Tex or Text",
    "TexText": "Tex or Text",
    "GraphScene": "Axes",
    "setup_axes": "Axes(...)",
    "FadeInFrom": "FadeIn(m, shift=...)",
    "FadeInFromDown": "FadeIn(m, shift=UP)",
    "FadeOutAndShift": "FadeOut(m, shift=DOWN)",
    "ParametricSurface": "Surface",
    "CONFIG": "constructor arguments",
    "get_graph": "axes.plot",
    "ApplyMethod": "mobject.animate",
    "ThreeDScene": "EdScene (2D scenes only)",
    "MovingCameraScene": "EdScene (move or scale objects instead)",
    "FRAME_WIDTH": "SAFE_WIDTH",
    "FRAME_HEIGHT": "SAFE_HEIGHT",
    "InteractiveScene": "EdScene",
    "PiCreature": "simple geometric shapes (not available in ManimCE)",
}
RESERVED_METHODS = {
    "setup", "tear_down", "render", "beat", "sentence", "play", "wait", "add_sound", "clear_stage",
    "_beats", "_hold",
}


def _banned(name: str, *, is_attr: bool = False) -> str | None:
    if name in BANNED_BUILTINS:
        return f"`{name}` is not allowed (no dynamic code, attribute or file access)"
    if name in BANNED_MODULES:
        return f"`{name}` is not allowed (no system, config or manim-internals access)"
    if is_attr and name in BANNED_FILE_IO:
        return f"`{name}` is not allowed (no file I/O)"
    if name in REMOVED_APIS:
        return f"`{name}` does not exist in ManimCE 0.21; use {REMOVED_APIS[name]}"
    return None


def _const_number(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _const_number(node.operand)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value
    return None


def check(code: str, scene_class: str, beat_ids: list[str]) -> list[str]:
    """Problems with generated scene code, as human-readable strings; empty when it may be probed."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"line {e.lineno}: syntax error: {e.msg}"]
    problems = []
    has_edscene = False
    classes = []
    beat_calls = []
    with_beat_calls = set()

    for node in ast.walk(tree):
        line = f"line {getattr(node, 'lineno', '?')}"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            text = ast.unparse(node)
            if text not in ALLOWED_IMPORTS:
                problems.append(f"{line}: `{text}` is not allowed; the only imports are: {', '.join(sorted(ALLOWED_IMPORTS))}")
            has_edscene |= text == "from edscene import *"
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                problems.append(f"{line}: dunder attribute `.{node.attr}` is not allowed")
            elif reason := _banned(node.attr, is_attr=True):
                problems.append(f"{line}: {reason}")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__") and node.id.endswith("__"):
                problems.append(f"{line}: dunder name `{node.id}` is not allowed")
            elif node.id == "BLACK":
                problems.append(f"{line}: `BLACK` is not allowed (invisible on the black stage); use a visible color or GREY_D/GREY_E")
            elif reason := _banned(node.id):
                problems.append(f"{line}: {reason}")
        elif isinstance(node, ast.ClassDef):
            classes.append(node)
        elif isinstance(node, ast.With):
            with_beat_calls.update(id(item.context_expr) for item in node.items)
        elif isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
            ):
                if node.func.attr == "beat":
                    beat_calls.append(node)
                elif node.func.attr == "wait":
                    dur_node = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "duration"), None)
                    if dur_node is not None:
                        dur = _const_number(dur_node)
                        if dur is not None and dur <= 0:
                            problems.append(f"{line}: `self.wait({ast.unparse(dur_node)})` is not allowed; omit non-positive waits")
            for kw in node.keywords:
                if kw.arg == "run_time":
                    rt = _const_number(kw.value)
                    if rt is not None and rt <= 0:
                        problems.append(f"{line}: `run_time={ast.unparse(kw.value)}` is not allowed; omit non-positive run_time")

    if not has_edscene:
        problems.append("the code must import the house API with `from edscene import *`")

    if len(classes) != 1:
        problems.append(f"expected exactly one class ({scene_class}), found {len(classes)}: {[c.name for c in classes]}")
    for cls in classes:
        if cls.name != scene_class:
            problems.append(f"line {cls.lineno}: class `{cls.name}` is not allowed; define only `class {scene_class}(EdScene)`")
            continue
        if [ast.unparse(b) for b in cls.bases] != ["EdScene"] or cls.keywords:
            problems.append(f"line {cls.lineno}: `{scene_class}` must subclass exactly EdScene")
        methods = {f.name: f for f in cls.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if "construct" not in methods:
            problems.append(f"line {cls.lineno}: `{scene_class}` has no construct() method")
        elif isinstance(methods["construct"], ast.AsyncFunctionDef):
            problems.append(f"line {methods['construct'].lineno}: `construct` must be a regular `def`, not `async def`")
        for name in sorted(RESERVED_METHODS & methods.keys()):
            problems.append(f"line {methods[name].lineno}: do not override `{name}`; EdScene provides it")

    used = []
    for call in sorted(beat_calls, key=lambda c: (c.lineno, c.col_offset)):
        if id(call) not in with_beat_calls:
            problems.append(f"line {call.lineno}: use self.beat(...) only as `with self.beat(\"id\") as d:`")
        if len(call.args) == 1 and not call.keywords and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
            used.append(call.args[0].value)
        else:
            problems.append(f"line {call.lineno}: the beat id must be a single string literal, e.g. self.beat(\"{beat_ids[0] if beat_ids else 's1b1'}\")")
    if used != list(beat_ids):
        problems.append(f"beats are used in the order {used} but must be exactly {list(beat_ids)}, each once, in that order")
    return problems
