"""The sidebar has no status box under the menu: the watcher line moved to the
Settings tab (see test_gui_settings_tab.py)."""
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "gui" / "main.py"


def test_sidebar_has_no_status_column():
    source = MAIN.read_text(encoding="utf-8")
    assert "bm-side-status" not in source
    assert "sidebar-status" not in source
