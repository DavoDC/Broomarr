"""The async button handlers touch the page only through the page root after
they await. A re-render during the await can delete the button or row that
started the handler, and NiceGUI then raises "The parent element this slot
belongs to has been deleted" (seen in the live log on a removal).

So each handler captures the client before its first await, and every UI
call after that await sits inside `with on_page(client):`.
"""
import ast
import os

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")

HANDLERS = ("do_check", "do_rescan", "do_remove", "remove_picked")
UI_TOKENS = ("ui.notify(", "ui.run_javascript(", "render_rows()",
             "refresh_nav()", "refresh()", "build_active_tab(",
             "picker.result(", "_say(", "say(", "paint_dots(")
ENTER = "with on_page(client)"


def _handler_lines(name):
    with open(os.path.join(GUI, "main.py"), encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return ast.get_source_segment(source, node).splitlines()
    raise AssertionError("no async handler named %s in gui/main.py" % name)


def _indent(line):
    return len(line) - len(line.lstrip())


def _inside_page(lines, index):
    """True when line `index` sits under a `with on_page(client):` line."""
    indent = _indent(lines[index])
    for prev in range(index - 1, -1, -1):
        if not lines[prev].strip():
            continue
        if _indent(lines[prev]) < indent:
            if lines[prev].strip().startswith(ENTER):
                return True
            indent = _indent(lines[prev])
            if indent == 0:
                return False
    return False


def _first_await(lines):
    for i, line in enumerate(lines):
        if "await " in line:
            return i
    return None


def test_each_async_handler_is_found():
    for name in HANDLERS:
        assert _handler_lines(name), name


def test_each_handler_captures_the_client_before_its_first_await():
    for name in HANDLERS:
        lines = _handler_lines(name)
        first = _first_await(lines)
        assert first is not None, "%s never awaits" % name
        head = "\n".join(lines[:first])
        assert "client = ui.context.client" in head, (
            "%s must capture the client before awaiting" % name)


def test_no_ui_call_after_an_await_runs_outside_the_page_root():
    bad = []
    for name in HANDLERS:
        lines = _handler_lines(name)
        first = _first_await(lines)
        for i in range(first + 1, len(lines)):
            line = lines[i]
            if not any(tok in line for tok in UI_TOKENS):
                continue
            if "def " in line:
                continue
            if not _inside_page(lines, i):
                bad.append("%s: %s" % (name, line.strip()))
    assert not bad, ("UI after an await must run inside `with on_page(client):`"
                     ": " + "; ".join(bad))


def test_one_shot_timers_live_on_the_page_root():
    """A timer is an element: one made in a tab body dies with the tab, and
    NiceGUI raises when it then fires."""
    with open(os.path.join(GUI, "main.py"), encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    timers = [i for i, line in enumerate(lines) if "ui.timer(" in line]
    assert timers
    for i in timers:
        assert _inside_page(lines, i), lines[i].strip()


def test_the_page_root_helper_exists_in_chrome():
    with open(os.path.join(GUI, "chrome.py"), encoding="utf-8") as fh:
        source = fh.read()
    assert "def on_page(client):" in source
    assert "client.layout" in source
