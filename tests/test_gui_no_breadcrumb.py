"""The breadcrumb repeated the sidebar, so it is for screen readers only."""
from pathlib import Path

GUI = Path(__file__).resolve().parent.parent / "gui"


def test_header_bar_is_hidden_from_view_but_still_announced():
    main = (GUI / "main.py").read_text(encoding="utf-8")
    css = (GUI / "chrome.py").read_text(encoding="utf-8")
    assert 'classes("bm-sr-only")' in main
    assert ".bm-sr-only{position:absolute !important;" in css
