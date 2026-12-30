"""ui_check on the dashboard: the headline and stat tiles the state lists must be painted."""
from gui import ui_check

STATE = {"headline": {"text": "3 items look safe to remove", "tone": "safe"},
         "stats": {"tv": [{"id": "tv-total"}, {"id": "tv-safe"}],
                   "movies": [{"id": "movies-total"}]}}
HTML = ('{"data-testid":"status-line"} 3 items look safe to remove '
        '{"data-testid":"stat-tv-total"} {"data-testid":"stat-tv-safe"} '
        '{"data-testid":"stat-movies-total"} '
        '{"data-testid":"stat-tv-unwatched"} '
        '{"data-testid":"stat-movies-unwatched"}').replace('"', '\\"')


def test_matching_dashboard_has_no_problems():
    assert ui_check.compare_dashboard(STATE, HTML) == []


def test_missing_tile_is_reported():
    html = HTML.replace("stat-tv-safe", "stat-other")
    assert any("stat-tv-safe" in p for p in ui_check.compare_dashboard(STATE, html))


def test_missing_headline_is_reported():
    html = HTML.replace("3 items look safe to remove", "")
    assert any("headline" in p for p in ui_check.compare_dashboard(STATE, html))


def test_chrome_needs_dark_color_scheme_and_unpadded_shell():
    ok = "html{color-scheme:dark;} .nicegui-content{padding:0 !important;}"
    assert ui_check.compare_chrome(ok) == []
    assert any("color-scheme" in p for p in ui_check.compare_chrome(".nicegui-content{padding:0}"))
    assert any("padded" in p for p in ui_check.compare_chrome("html{color-scheme:dark;}"))
