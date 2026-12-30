"""GUI-28: consistent toast feedback, checked on gui/main.py's AST because
the handlers are closures inside page builders."""
import ast
import os

MAIN = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "gui", "main.py")


def _tree():
    with open(MAIN, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _is_notify(node):
    # do_remove posts through the say() helper, which wraps ui.notify on
    # the grid host, so its calls count as notifications too.
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Attribute):
        return node.func.attr == "notify"
    return isinstance(node.func, ast.Name) and node.func.id == "say"


def _message_start(call):
    arg = call.args[0]
    if isinstance(arg, ast.BinOp):
        arg = arg.left
    return arg.value if isinstance(arg, ast.Constant) else None


def _notify_type(call):
    for kw in call.keywords:
        if kw.arg == "type" and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


def test_success_toasts_are_positive():
    # The removal toast is worded by view.removal_message (test_disk_check).
    wanted = {"Scan complete.": 0}
    for node in ast.walk(_tree()):
        if _is_notify(node):
            start = _message_start(node)
            if start in wanted:
                assert _notify_type(node) == "positive", start
                wanted[start] += 1
    assert all(count >= 1 for count in wanted.values()), wanted


def test_logout_confirms_before_navigating():
    for node in ast.walk(_tree()):
        if isinstance(node, ast.FunctionDef) and node.name == "do_logout":
            calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute)]
            names = [c.func.attr for c in calls]
            assert "notify" in names
            notify = next(c for c in calls if c.func.attr == "notify")
            assert _message_start(notify) == "Logged out."
            assert names.index("notify") < names.index("to")
            return
    raise AssertionError("do_logout not found")
