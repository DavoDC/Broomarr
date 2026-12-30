"""Type scale and layout at 100% zoom: bigger text, a 240px sidebar, the
dashboard capped at 1200px, the sidebar status box gone, neutral dividers.

The page is a NiceGUI closure, so the layout rules are read from the CSS
string (chrome.base_css) and the source text (the style of
tests/test_gui_layout_pass.py). Demo values only.
"""
import inspect
import os
import re

from gui import chrome, main, view

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, "gui")
CSS = chrome.base_css()


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _rule(selector):
    """The declaration block of the first rule whose selector is `selector`."""
    match = re.search(re.escape(selector) + r"\{([^}]*)\}", CSS)
    assert match, "no rule for %s" % selector
    return match.group(1)


# -- 1. Type scale ----------------------------------------------------------

def test_body_button_and_field_text_is_fifteen_pixels():
    assert "font-size:15px" in _rule("body,.q-btn,.q-field")


def test_section_headline_number_and_caption_scale():
    assert "font-size:17px" in _rule(".bm-section")
    assert "font-size:24px" in _rule(".bm-headline")
    assert "font-size:40px" in _rule(".bm-num")
    assert "font-size:14px" in _rule(".bm-cap")


def test_nav_buttons_are_fifteen_pixels_with_twenty_pixel_icons():
    assert "font-size:15px" in view.ACTIVE_NAV_STYLE
    assert "font-size:15px" in view.INACTIVE_NAV_STYLE
    assert ".bm-side .q-btn__content .q-icon{font-size:20px" in CSS


def test_sidebar_is_240_pixels_everywhere():
    assert "flex:0 0 240px" in _rule(".bm-side")
    assert "width:240px" in _read("main.py")
    assert "220px" not in _read("main.py")


def test_footer_is_240_wide_and_fourteen_pixels():
    source = inspect.getsource(chrome.render_footer)
    assert "width:240px" in source
    assert "font-size:14px" in source


def test_header_title_and_logo_grow():
    source = _read("main.py")
    assert "font-size:32px" in source
    assert "width=40 height=40" in source
    assert "width:40px;height:40px" in source


def test_scan_button_is_sixteen_pixels():
    assert "font-size:16px;font-weight:600;" in _read("main.py")


def test_scan_age_line_is_fourteen_pixels():
    assert "padding:0 16px 8px;font-size:14px;" in _read("main.py")


def test_dashboard_service_detail_is_fourteen_pixels():
    source = inspect.getsource(main._dot)
    assert "font-size:14px" in source
    assert "font-size:12px" not in source


def test_phone_nav_buttons_match_the_desktop_nav_size():
    phone = CSS.split("@media (max-width:768px){", 1)[1]
    assert ".bm-side .q-btn{width:auto !important;margin:0 !important;" in phone
    assert "height:auto !important;font-size:15px !important;}" in phone


# -- 2. Dashboard cap --------------------------------------------------------

def test_dashboard_column_is_capped_at_1200_pixels():
    rule = _rule(".bm-dash")
    assert "max-width:1200px" in rule
    assert "width:100%" in rule
    assert "width:100%" in _rule(".bm-media")


# -- 3. Sidebar: no status box, neutral dividers ----------------------------

def test_sidebar_status_box_is_gone():
    for name in os.listdir(GUI):
        if name.endswith(".py"):
            assert "bm-side-status" not in _read(name), name
            assert "sidebar-status" not in _read(name), name
    assert not hasattr(view, "status_lines")


def test_group_separators_are_the_neutral_card_border():
    source = _read("main.py")
    assert "AMBER_COLOR if group_label" not in source
    assert "margin:6px 0;background:var(--border-card);" in source
