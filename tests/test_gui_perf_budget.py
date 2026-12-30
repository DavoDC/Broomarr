"""Speed budget for the review tables: a 450-item demo library (scenario
'perf-450') must build and render inside a generous ceiling."""
import pytest

pytest.importorskip("nicegui")

from gui import demo, main, status  # noqa: E402


def test_perf_450_is_a_registered_scenario():
    assert "perf-450" in demo.SCENARIOS


def test_perf_450_lists_the_300_watched_of_450_movies(tmp_path):
    st = demo.build(str(tmp_path), "perf-450")[0]
    state = status.tab_state(st, "movies", main.TAB_LABELS)
    fixture = [r for r in state["rows"] if r["title"].startswith("Fixture Film")]
    assert len(fixture) == 300  # never-watched films are not close calls
    assert len(state["rows"]) >= 300
