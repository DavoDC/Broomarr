"""On a phone the popup's detail rows stay on one line each."""

from pathlib import Path

from gui import chrome

MAIN = (Path(__file__).resolve().parents[1] / "gui" / "main.py").read_text(
    encoding="utf-8")


def test_phone_facts_do_not_wrap():
    css = chrome.base_css()
    phone = css[css.index("@media (max-width:768px){.bm-popup"):]
    assert ".bm-fact-k{flex-basis:100px !important;" in phone
    assert ".bm-fact-v{white-space:nowrap;" in phone
    assert 'classes("bm-fact-k")' in MAIN
    assert 'classes("bm-fact-v")' in MAIN
