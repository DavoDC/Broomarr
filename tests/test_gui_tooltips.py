"""Every button and link in the GUI has a tooltip. The pages build them only
through chrome.tip_button and chrome.tip_link, which take the tooltip as a
required argument, and the shared stylesheet sets every tooltip to 15px.
"""
import ast
import glob
import inspect
import os
import re

from gui import chrome

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")
HELPERS = os.path.join(GUI, "chrome.py")


def _tree(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), path)


def _ui_calls(tree, names):
    """Line numbers of ui.<name>(...) calls in a parsed module."""
    return sorted(
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in names
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "ui")


def _required_args(path, name):
    for node in _tree(path).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            names = [a.arg for a in node.args.args]
            optional = len(node.args.defaults)
            return names[:len(names) - optional]
    return None


def test_no_gui_file_builds_a_bare_button_or_link():
    bare = []
    for path in sorted(glob.glob(os.path.join(GUI, "*.py"))):
        if os.path.abspath(path) == os.path.abspath(HELPERS):
            continue
        for line in _ui_calls(_tree(path), {"button", "link"}):
            bare.append("%s:%d" % (os.path.basename(path), line))
    assert not bare, ("build these with chrome.tip_button or tip_link, "
                      "which need a tooltip: " + ", ".join(bare))


def test_the_helpers_take_the_tooltip_as_a_required_argument():
    assert _required_args(HELPERS, "tip_button") == ["label", "tip"]
    assert _required_args(HELPERS, "tip_link") == ["target", "tip"]


def test_the_helpers_attach_the_tooltip_to_what_they_build():
    assert "ui.tooltip(tip)" in inspect.getsource(chrome.tip_button)
    assert "ui.tooltip(tip)" in inspect.getsource(chrome.tip_link)


def test_the_shared_stylesheet_sets_every_tooltip_to_15px_and_wide():
    css = chrome.base_css()
    rule = re.search(r"\.q-tooltip\{([^}]*)\}", css)
    assert rule, "no global .q-tooltip rule in base_css()"
    body = rule.group(1)
    assert "font-size:15px" in body
    width = re.search(r"max-width:(\d+)px", body)
    assert width and int(width.group(1)) >= 360
