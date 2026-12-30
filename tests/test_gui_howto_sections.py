"""How it works layout (UI pass item 3): two headed sections on one three-column
grid, no arrow icons, and a 'Safe or blocked' note that makes no promise to
show every blocked item (item 5)."""
from pathlib import Path

from gui import view

ROOT = Path(__file__).resolve().parents[1]


def _read(name):
    return (ROOT / "gui" / name).read_text(encoding="utf-8")


def test_two_headed_sections_in_order():
    assert view.HOWTO_HEADINGS == ("How to clear space", "Good to know")


def test_steps_and_notes_are_the_three_each_they_were():
    assert [h for h, _, _ in view.HOWTO_STEPS] == ["Scan", "Open", "Remove"]
    assert [h for h, _, _ in view.HOWTO_NOTES] == [
        "Keep", "Safe or blocked", "Something wrong?"]


def test_no_arrow_icons_between_steps():
    assert "arrow_forward" not in _read("main.py")
    assert "bm-how-arrow" not in _read("main.py")


def test_both_sections_share_one_three_column_grid():
    css = _read("chrome.py")
    assert "repeat(3,1fr)" in css
    assert "@media(max-width:390px)" in css or "max-width:480px" in css


def test_cards_stretch_to_equal_height():
    assert "align-items:stretch" in _read("chrome.py")


def test_safe_or_blocked_note_does_not_promise_every_blocked_item():
    note = dict((h, t) for h, _, t in view.HOWTO_NOTES)["Safe or blocked"]
    assert "every" not in note.lower()
    assert "close call" in note.lower()
