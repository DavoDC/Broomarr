"""The sidebar footer's divider spans the whole sidebar."""
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "gui" / "main.py"


def test_sidebar_footer_is_full_width():
    source = MAIN.read_text(encoding="utf-8")
    assert 'classes("bm-side-status w-full")' in source
