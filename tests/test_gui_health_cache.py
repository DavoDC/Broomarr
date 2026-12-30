"""The Services row never says 'not checked' once a check has run. Last
results paint at once with 'checked HH:MM'; a stale cache, a rescan or a
restart only means a background recheck, never a blank row."""
import datetime
import json

import pytest

pytest.importorskip("nicegui")

from gui import config, main, view  # noqa: E402


@pytest.fixture
def health_file(tmp_path, monkeypatch):
    path = str(tmp_path / "health.json")
    monkeypatch.setattr(config, "HEALTH_PATH", path)
    monkeypatch.setitem(main._HEALTH, "at", 0.0)
    monkeypatch.setitem(main._HEALTH, "results", None)
    return path


RESULTS = [("Sonarr", True, "v4"), ("Radarr", True, "v5"),
           ("Tautulli", False, "timeout")]


def names_not_checked(results):
    return [d["name"] for d in view.service_dots(results)
            if d["detail"] == "not checked"]


def test_stale_cache_paints_last_results_at_once(health_file):
    old = datetime.datetime(2026, 12, 29, 18, 5).timestamp()
    with open(health_file, "w", encoding="utf-8") as fh:
        json.dump({"at": old, "results": RESULTS}, fh)
    main._restore_health()
    assert not main._health_fresh()
    assert main._HEALTH["results"] is not None
    assert names_not_checked(main._HEALTH["results"]) == []
    assert view.health_time(main._HEALTH["at"]) == "checked 18:05"


def test_rescan_keeps_results_and_only_marks_them_stale(health_file):
    main._save_health(RESULTS, datetime.datetime.now().timestamp())
    main._mark_health_stale()
    assert main._HEALTH["at"] == 0.0
    assert main._HEALTH["results"] == RESULTS
    assert names_not_checked(main._HEALTH["results"]) == []


def test_results_survive_a_restart(health_file):
    main._save_health(RESULTS, 1000.0)
    main._HEALTH.update(at=0.0, results=None)  # what a fresh process starts with
    main._restore_health()
    assert main._HEALTH["results"] == RESULTS
    assert main._HEALTH["at"] == 1000.0


def test_first_ever_run_has_no_results_so_a_check_starts(health_file):
    main._restore_health()
    assert main._HEALTH["results"] is None
    assert not main._health_fresh()
    assert names_not_checked(None) == ["Sonarr", "Radarr", "Tautulli"]


def test_checked_time_is_blank_before_any_check():
    assert view.health_time(0.0) == ""


def test_an_empty_check_keeps_the_last_good_results(tmp_path, monkeypatch):
    """io_bound hands back None when the check is cancelled."""
    monkeypatch.setattr(config, "HEALTH_PATH", str(tmp_path / "health.json"))
    main._save_health(RESULTS, 1000.0)
    main._save_health(None, 2000.0)
    assert main._HEALTH["results"] == RESULTS
    assert main._HEALTH["at"] == 1000.0
