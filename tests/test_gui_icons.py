"""GUI-32: the sidebar is not text-only - every tab and group has an icon."""
import pytest

pytest.importorskip("nicegui")

from gui import main, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_every_tab_and_group_has_an_icon():
    for _, keys in main.NAV_GROUPS:
        for key in keys:
            assert view.TAB_ICONS[key]
    for group, _ in main.NAV_GROUPS:
        assert view.GROUP_ICONS[group]


def test_tab_icons_are_distinct():
    icons = list(view.TAB_ICONS.values())
    assert len(set(icons)) == len(icons)


def test_served_page_carries_every_nav_icon(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/")
    for icon in list(view.TAB_ICONS.values()) + list(
            view.GROUP_ICONS.values()):
        assert icon in body
    assert body.count('"icon":"') >= len(view.TAB_ICONS)
