"""ui_check on the dashboard: the headline and stat tiles the state lists must be painted."""
from gui import ui_check

STATE = {"headline": {"text": "3 items look safe to remove", "tone": "safe"},
         "stats": {"tv": [{"id": "tv-total"}, {"id": "tv-safe"}],
                   "movies": [{"id": "movies-total"}]}}
HTML = ('{"data-testid":"status-line"} 3 items look safe to remove '
        '{"data-testid":"stat-tv-total"} {"data-testid":"stat-tv-safe"} '
        '{"data-testid":"stat-movies-total"}').replace('"', '\\"')


def test_matching_dashboard_has_no_problems():
    assert ui_check.compare_dashboard(STATE, HTML) == []


def test_missing_tile_is_reported():
    html = HTML.replace("stat-tv-safe", "stat-other")
    assert any("stat-tv-safe" in p for p in ui_check.compare_dashboard(STATE, html))


def test_missing_headline_is_reported():
    html = HTML.replace("3 items look safe to remove", "")
    assert any("headline" in p for p in ui_check.compare_dashboard(STATE, html))
