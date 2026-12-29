"""Poster cards: a round broom Handle button overlaid on the top right of the
poster, in place of the bottom action bar. It opens the same popup as the
poster and must not fire the poster's own click twice. Demo values only.
"""
import inspect
import os
import re

from gui import chrome, main, tokens

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, "gui")
CSS = chrome.base_css()


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _rule(selector):
    match = re.search(re.escape(selector) + r"\{([^}]*)\}", CSS)
    assert match, "no rule for %s" % selector
    return match.group(1)


def _tile_source():
    return inspect.getsource(main._poster_tile)


# -- The bottom bar is gone ---------------------------------------------------

def test_bottom_action_bar_is_removed_from_the_css_and_the_cards():
    assert ".bm-card-actions" not in CSS
    assert ".bm-card-actions" not in _tile_source()
    assert ".bm-card-actions" not in _read("main.py")


def test_poster_keeps_rounded_corners_on_all_sides():
    assert "border-radius:3px" in _rule(".bm-poster")
    assert ":not(:last-child)" not in CSS


# -- The round broom button ---------------------------------------------------

def test_handle_is_a_32_pixel_circle_inset_eight_pixels_top_right():
    rule = _rule(".bm-handle")
    for fragment in ("position:absolute", "top:8px", "right:8px",
                     "width:32px", "height:32px", "border-radius:50%"):
        assert fragment in rule, fragment


def test_handle_background_is_the_scrim_token_and_hover_stays_round():
    assert "background:var(--scrim)" in _rule(".bm-handle")
    assert "border-radius:50%" in _rule(".bm-handle:hover")


def test_scrim_is_a_palette_token_not_a_hex_or_inline_colour():
    assert tokens.PALETTE["scrim"] == "rgba(0,0,0,0.65)"
    assert tokens.var("scrim") == "var(--scrim)"


def test_handle_sits_inside_the_poster_with_tooltip_label_and_testid():
    source = _tile_source()
    assert 'aria-label="Handle"' in source
    assert "data-testid=handle-%s-%s" in source
    assert "bm-handle" in source
    # A native title, not a ui.tooltip element per card (speed: 450 cards).
    assert 'title="Handle"' in source
    assert 'ui.tooltip("Handle")' not in source
    # Inside the poster element, so the overlay is positioned on it.
    assert source.index("bm-handle") > source.index('classes("bm-poster")')


# -- One popup per press ------------------------------------------------------

def test_handle_click_does_not_bubble_to_the_poster():
    source = _tile_source()
    assert "click.stop" in source
    assert "open_popup(item)" in source


def test_handle_keys_do_not_bubble_to_the_poster_key_handlers():
    source = _tile_source()
    assert "keydown.stop" in source


# -- Served page ---------------------------------------------------------------

def test_served_movies_tab_has_no_bottom_bar_and_has_handles(tmp_path):
    import pytest
    pytest.importorskip("nicegui")
    from gui_server import demo_server, get
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/?tab=movies")
    assert "bm-card-actions" not in body
    assert "bm-handle" in body
