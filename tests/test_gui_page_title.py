"""GUI-27: each tab sets its own browser title, with the pending count."""
import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_title_is_the_app_name_with_any_pending_count():
    assert view.page_title(0) == "Broomarr"
    assert view.page_title(3) == "Broomarr (3)"


def test_every_tab_serves_the_same_title(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        bodies = [get(port, "/?tab=%s" % t)[1]
                  for t in ("dashboard", "tv", "hold", "history")]
    for body in bodies:
        assert "<title>Broomarr (2)</title>" in body


def test_switch_updates_the_title_on_every_tab_change():
    import inspect
    from gui import main
    src = inspect.getsource(main.index)
    switch_body = src[src.index("def switch("):src.index("nav_buttons = {}")]
    assert "ui.page_title(" in switch_body
