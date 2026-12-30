"""How it works layout (UI pass item 3): two headed sections on one three-column
grid, no arrow icons, and a 'Safe or blocked' note that makes no promise to
show every blocked item (item 5)."""
from pathlib import Path

from gui import view

ROOT = Path(__file__).resolve().parents[1]


def _read(name):
    return (ROOT / "gui" / name).read_text(encoding="utf-8")


def test_one_headed_section():
    assert view.HOWTO_HEADINGS == ("How to clear space",)


def test_the_three_steps_and_no_extra_cards():
    assert [h for h, _, _ in view.HOWTO_STEPS] == ["Scan", "Open", "Remove"]
    assert not hasattr(view, "HOWTO_NOTES")


def test_no_arrow_icons_between_steps():
    assert "arrow_forward" not in _read("main.py")
    assert "bm-how-arrow" not in _read("main.py")


def test_the_cards_use_a_three_column_grid():
    css = _read("chrome.py")
    assert "repeat(3,1fr)" in css
    assert "@media(max-width:390px)" in css or "max-width:480px" in css


def test_cards_stretch_to_equal_height():
    assert "align-items:stretch" in _read("chrome.py")


