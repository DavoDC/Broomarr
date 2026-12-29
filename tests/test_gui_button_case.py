"""Buttons keep the words as written: Quasar capitalises them unless told not to."""
import ast
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "gui" / "main.py"


def test_every_text_button_opts_out_of_capitals():
    source = MAIN.read_text(encoding="utf-8")
    offenders = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Assign) and not isinstance(node, ast.Expr):
            continue
        text = ast.get_source_segment(source, node)
        labelled = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "button" and n.args for n in ast.walk(node))
        if labelled and "no-caps" not in text:
            offenders.append(node.lineno)
    assert offenders == []
