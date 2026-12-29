"""GUI-27: each tab sets its own browser title, with the pending count."""
import re

import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_title_names_the_tab_and_omits_a_zero_count():
    assert view.page_title("dashboard", 0) == "Broomarr"
    assert view.page_title("dashboard", 2) == "Broomarr (2)"
    assert view.page_title("history", 0) == "Broomarr - history"


def test_title_carries_the_pending_count():
    assert view.page_title("Hold Queue", 3) == "Broomarr - Hold Queue (3)"


def test_each_tab_gets_its_own_served_title(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, hold = get(port, "/?tab=hold")
        _, history = get(port, "/?tab=history")
    assert "<title>Broomarr - hold queue (2)</title>" in hold
    assert "<title>Broomarr - history (2)</title>" in history


def test_switch_updates_the_title_on_every_tab_change():
    import inspect
    from gui import main
    src = inspect.getsource(main.index)
    switch_body = src[src.index("def switch("):src.index("nav_buttons = {}")]
    assert "ui.page_title(" in switch_body


def test_home_tab_title_is_the_bare_app_name(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, home = get(port, "/")
    assert re.search(r"<title>Broomarr( \(\d+\))?</title>", home)
