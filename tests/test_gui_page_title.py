"""The browser tab title is fixed: the app name, the same on every tab.

It used to carry a pending-queue count and change per tab. The queue and
its Hold tab are gone, so the title no longer changes at all.
"""
import pytest

pytest.importorskip("nicegui")

from gui_server import demo_server, get  # noqa: E402


def test_every_tab_serves_the_same_fixed_title(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        bodies = [get(port, "/?tab=%s" % t)[1]
                  for t in ("dashboard", "tv", "history")]
    titles = set()
    for body in bodies:
        start = body.index("<title>") + len("<title>")
        titles.add(body[start:body.index("</title>", start)])
    assert len(titles) == 1
    assert titles.pop().startswith("Broomarr")


def test_switch_does_not_set_a_per_tab_title():
    import inspect
    from gui import main
    src = inspect.getsource(main.index)
    switch_body = src[src.index("def switch("):src.index("nav_buttons = {}")]
    assert "ui.page_title(" not in switch_body
