"""GUI-35: the two Hold Queue lists read as
deliberate, a header bar exists and dark mode
is enabled once."""
import os

import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

MAIN = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "gui", "main.py")


def test_dark_mode_is_set_once_by_ui_run_not_also_in_index():
    with open(MAIN, encoding="utf-8") as fh:
        src = fh.read()
    assert "dark_mode(" not in src
    assert src.count("dark=True") == 2  # run() and run_demo()


def test_header_bar_is_served(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, tv = get(port, "/?tab=tv")
        _, history = get(port, "/?tab=history")
    assert "\"data-testid\":\"header-bar\"" in tv
    assert "Review / TV Shows" in tv
    assert "Reclaim / History" in history
