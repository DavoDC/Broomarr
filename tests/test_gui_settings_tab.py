"""Settings tab: a read-only watcher select and one caption, last in the HELP
group next to How it works. Demo values only (the watcher name is "alice")."""
import inspect

import pytest

pytest.importorskip("nicegui")

from gui import main, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_settings_is_the_last_tab_next_to_how_it_works():
    assert main.NAV_GROUPS[-1][1] == ["howto", "settings"]


def test_settings_has_a_label_an_icon_and_a_builder():
    assert main.TAB_LABELS["settings"] == "Settings"
    assert view.TAB_ICONS["settings"] == "settings"
    assert "settings" in main.BUILDERS


def test_watcher_value_is_the_configured_name_or_no_watcher():
    assert view.watcher_value({"watcher": "alice"}) == "alice"
    assert view.watcher_value({}) == "No watcher set"
    assert view.watcher_value({"watcher": ""}) == "No watcher set"


def test_caption_says_what_the_watcher_gates_and_where_to_change_it():
    assert view.SETTINGS_CAPTION == (
        "Who must have watched something before it can be removed. "
        "Change it in config/config.json.")


def test_settings_watcher_is_a_disabled_select_capped_at_320_pixels():
    source = inspect.getsource(main._build_settings)
    assert "ui.select(" in source
    assert "data-testid=settings-watcher" in source
    assert "disable" in source
    assert "max-width:320px" in source
    assert "view.SETTINGS_CAPTION" in source
    assert '"Watcher"' in source


def test_served_settings_tab_carries_the_select_and_caption(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/?tab=settings")
    assert "settings-watcher" in body
    assert "Who must have watched something" in body
