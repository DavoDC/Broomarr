"""Poster grid and remove popup (docs/design/poster-grid-plan.md).

The grid and popup are NiceGUI closures, so the layout rules are checked on
the source text (the same style as tests/test_gui_role_enforcement.py) and
the pure rules behind them (what the popup ticks, when Remove is offered,
the button label) are checked directly on gui/view.py.
"""
from pathlib import Path
import os

import pytest

from gui import view

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _function_body(source, def_line, stop="\ndef "):
    """The text from one def line to the next top-level def."""
    start = source.index(def_line)
    end = source.find(stop, start + len(def_line))
    return source[start:end if end != -1 else len(source)]


# -- Grid (gui/chrome.py base_css, gui/main.py tiles) -----------------------

def test_grid_is_auto_fill_with_a_150px_minimum_column():
    assert ("grid-template-columns:repeat(auto-fill,minmax(150px,1fr))"
            in _read("chrome.py"))


def test_poster_images_are_two_by_three_and_lazy():
    body = _function_body(_read("main.py"), "def _poster_tile(")
    assert "loading=lazy" in body
    assert "aspect-ratio:2/3" in body
    assert "/poster/%s/%s" in body


def test_tile_has_no_evidence_or_remove_button():
    body = _function_body(_read("main.py"), "def _poster_tile(")
    assert "ui.button" not in body
    assert '"Evidence"' not in body


def test_tiles_open_by_click_enter_and_space_and_are_focusable():
    body = _function_body(_read("main.py"), "def _poster_tile(")
    assert 'tile.on("click"' in body
    assert "keydown.enter" in body
    assert "keydown.space" in body
    assert "tabindex=0" in body


def test_tiles_keep_the_row_testid():
    body = _function_body(_read("main.py"), "def _poster_tile(")
    assert "row-%s-%s" in body


# -- Popup (gui/main.py _item_popup) ----------------------------------------

def test_remove_button_is_disabled_until_the_tickbox_is_ticked():
    body = _function_body(_read("main.py"), "def _item_popup(")
    assert "bind_enabled_from(" in body
    assert "Delete this from disk" in body


def test_popup_offers_no_removal_for_blocked_or_viewers():
    body = _function_body(_read("main.py"), "def _item_popup(")
    assert "view.can_remove(" in body


def test_remove_press_goes_straight_to_the_removal_path_without_a_second_dialog():
    source = _read("main.py")
    body = _function_body(source, "def _item_popup(")
    assert "await on_remove(kind, item)" in body
    assert "do_remove(" in source
    assert "remove_dialog" not in source
    assert "remove-confirm" not in source
    assert "def on_remove(" not in source


def test_removal_notifies_through_a_container_that_survives_the_popup():
    # Review fix: the popup body is cleared when another poster opens
    # mid-removal, so the notify must go through the grid host captured
    # before the await, never through the popup's own slot.
    body = _function_body(_read("main.py"), "async def do_remove(")
    assert "host = rows_container" in body
    assert body.index("host = rows_container") < body.index(
        "await nicegui_run.io_bound")
    assert "with host:" in body
    # The permission notify runs before the await and may stay on the popup.
    # Every notify after the await must sit inside the host-bound say().
    after_await = body[body.index("await nicegui_run.io_bound"):]
    assert "ui.notify(" not in after_await


def test_old_drawer_is_gone():
    source = _read("main.py")
    assert "_evidence_drawer" not in source
    assert "drawer" not in source


def test_blocked_tab_opens_the_same_popup():
    body = _function_body(_read("main.py"), "def _build_blocked(")
    assert "_item_popup(" in body


# -- Pure rules (gui/view.py) -----------------------------------------------

def test_remove_label_names_the_size_to_one_decimal():
    assert view.remove_label(17.44) == "Remove 17.4 GB"


def test_remove_summary_is_gone_with_the_confirm_box():
    assert not hasattr(view, "remove_summary")


@pytest.mark.parametrize("safe,admin,removed,expected", [
    (True, True, False, True),
    (False, True, False, False),
    (True, False, False, False),
    (True, True, True, False),
    (False, False, False, False),
])
def test_can_remove_needs_safe_admin_and_not_already_removed(
        safe, admin, removed, expected):
    assert view.can_remove(safe, admin, removed) is expected


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_safe_item_ticks_every_condition_the_kind_checks(kind):
    lines = view.condition_lines(kind, {"safe": True, "reasons": []})
    assert len(lines) >= 4
    assert all(met for met, _ in lines)
    assert all(text for _, text in lines)


def test_tv_ticks_say_specials_are_excluded():
    # Review fix: the scan ignores season 0 (src/broomarr.py episode_facts).
    text = " ".join(t for _, t in view.condition_lines(
        "tv", {"safe": True, "reasons": []}))
    assert text.count("specials excluded") >= 2


def test_watched_ticks_say_partly_watched_counts_too():
    # Review fix: the scan counts a partial view (watched_status 0.5) as
    # watched, so no tick may say "finished" or imply a full view.
    for kind in ("tv", "movie"):
        texts = [t for _, t in view.condition_lines(
            kind, {"safe": True, "reasons": []})]
        assert not [t for t in texts if "finished" in t.lower()]
        watched = [t for t in texts if "watched" in t.lower()
                   and "quiet" not in t.lower()]
        assert watched
        assert all("watched or partly watched" in t for t in watched)


def test_blocked_item_shows_each_recorded_reason_as_a_cross_and_no_tick():
    lines = view.condition_lines(
        "tv", {"safe": False, "reasons": ["watched 3 days ago", "still airing"]})
    assert lines == [(False, "watched 3 days ago"), (False, "still airing")]


def test_item_with_no_recorded_verdict_is_never_ticked():
    lines = view.condition_lines("movie", {"safe": False, "reasons": []})
    assert lines and not any(met for met, _ in lines)


def test_blocked_rows_say_which_kind_they_are():
    rows = view.blocked_rows(
        [{"id": 1, "title": "A", "reasons": ["x"], "size_gb": 1.0}],
        [{"id": 2, "title": "B", "reasons": ["y"], "size_gb": 2.0}])
    assert sorted(r["kind"] for r in rows) == ["movie", "tv"]


def test_howto_no_longer_names_the_evidence_button_or_the_confirm_box():
    text = " ".join(t for _, ts in view.HOWTO_SECTIONS for t in ts)
    assert "Evidence" not in text
    assert "confirm box" not in text
    assert "tick" in view.HOWTO_PROMISE


def test_popup_confirm_footer_stays_on_screen():
    """The tickbox and Remove button are pinned to the popup bottom."""
    root = Path(__file__).resolve().parent.parent / "gui"
    main = (root / "main.py").read_text(encoding="utf-8")
    css = (root / "chrome.py").read_text(encoding="utf-8")
    assert "bm-popup-foot" in main
    assert ".bm-popup-foot{position:sticky;bottom:" in css
