"""ui_check --fast: check(base, only_tab=...) visits one tab; default visits all."""
import json

from gui import ui_check

STATE = {"tabs": {"tv": {"rows": []}, "movies": {"rows": []}}}


def _stub_get(monkeypatch):
    """Replace _get with a recorder that serves /state.json and empty pages."""
    urls = []

    def fake_get(url):
        urls.append(url)
        if url.endswith("/state.json"):
            return 200, json.dumps(STATE)
        return 200, ""

    monkeypatch.setattr(ui_check, "_get", fake_get)
    return urls


def test_only_tab_visits_just_that_tab(monkeypatch):
    urls = _stub_get(monkeypatch)
    ui_check.check("http://h:1", only_tab="movies")
    pages = [u for u in urls if "?tab=" in u]
    assert pages == ["http://h:1/?tab=movies",
                     "http://h:1/?tab=movies&view=unwatched"]


def test_unknown_tab_reports_a_problem_without_visiting_pages(monkeypatch):
    urls = _stub_get(monkeypatch)
    problems = ui_check.check("http://h:1", only_tab="nope")
    assert len(problems) == 1 and "nope" in problems[0]
    assert not [u for u in urls if "?tab=" in u]


def test_default_visits_all_tabs(monkeypatch):
    urls = _stub_get(monkeypatch)
    ui_check.check("http://h:1")
    pages = [u for u in urls if "?tab=" in u]
    assert pages == ["http://h:1/?tab=tv",
                     "http://h:1/?tab=tv&view=unwatched",
                     "http://h:1/?tab=movies",
                     "http://h:1/?tab=movies&view=unwatched"]
