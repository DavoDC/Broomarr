"""GUI-32: the sidebar is not text-only - every tab has an icon."""
import pytest

pytest.importorskip("nicegui")

from gui import main, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_every_tab_has_an_icon():
    for _, keys in main.NAV_GROUPS:
        for key in keys:
            assert view.TAB_ICONS[key]


def test_tab_icons_are_distinct():
    icons = list(view.TAB_ICONS.values())
    assert len(set(icons)) == len(icons)


def test_broom_is_the_flat_straw_design():
    from gui import favicon
    assert favicon.BROOM == (
        ((7, 1), (9, 1), (9, 8), (7, 8)),
        ((4, 7.5), (12, 7.5), (13, 10), (3, 10)),
        ((3, 10.5), (13, 10.5), (14, 15), (2, 15)),
    )


def test_gap_between_binding_and_bristles_is_half_a_unit():
    from gui import favicon
    binding, bristles = favicon.BROOM[1], favicon.BROOM[2]
    gap = min(y for _, y in bristles) - max(y for _, y in binding)
    assert gap == 0.5


def test_served_page_carries_every_nav_icon(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/")
    for icon in view.TAB_ICONS.values():
        assert icon in body
    assert body.count('"icon":"') >= len(view.TAB_ICONS)
