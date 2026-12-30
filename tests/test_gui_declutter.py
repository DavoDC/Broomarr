"""Declutter: the GUI lists only safe items. No blocked wording, no close-call
box, and no library totals ("N series in Sonarr", "N Movies in Radarr").
Display only: the safe split and the removal rules are unchanged."""
import re

import pytest

pytest.importorskip("nicegui")

from gui import status, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

FORBIDDEN = ("blocked", "close call", "close-call", "in sonarr", "in radarr")


def _page(tmp_path, path):
    with demo_server(str(tmp_path / "s.log")) as port:
        return get(port, path)[1].replace('\\"', '"').lower()


@pytest.mark.parametrize("tab", ["dashboard", "tv", "movies"])
def test_rendered_tab_has_no_blocked_close_call_or_library_total_wording(
        tmp_path, tab):
    page = _page(tmp_path, "/?tab=%s" % tab)
    assert "safe to remove" in page, "the page did not render its counts"
    for phrase in FORBIDDEN:
        assert phrase not in page, phrase
    assert not re.search(r"\d+ (series|movies?)\b", page)


def test_dashboard_cards_keep_only_safe_count_and_size():
    scan = {"tv": {"total": 9, "safe": [{"id": 1, "size_gb": 2.0}],
                   "blocked": [{"id": 2, "size_gb": 5.0}]},
            "movies": {"total": 4, "safe": [], "blocked": []}}
    tiles = status.dashboard_stats(scan)["tv"]
    assert [t["id"] for t in tiles] == ["tv-safe", "tv-reclaimable"]
    assert [t["label"] for t in tiles] == ["safe to remove", "reclaimable"]


def test_title_chips_keep_only_safe_and_size():
    tiles = [
        {"id": "tv-safe", "label": "safe to remove", "value": "3",
         "tone": "safe"},
        {"id": "tv-reclaimable", "label": "reclaimable", "value": "41.5 GB",
         "tone": "size"},
    ]
    assert view.summary_chips(tiles) == [("3 safe", "safe"),
                                         ("41.5 GB", "size")]


def test_close_call_code_is_gone():
    assert not hasattr(view, "is_close_call")
    assert not hasattr(view, "CLOSE_CALL_REASONS")


def test_review_tab_lists_only_safe_rows():
    scan = {"tv": {"total": 2,
                   "safe": [{"id": 1, "title": "A", "safe": True,
                             "reasons": []}],
                   "blocked": [{"id": 2, "title": "B", "safe": False,
                                "reasons": ["still airing"]}]}}

    class Store:
        def load_cached_scan(self):
            return scan

        def scan_age_days(self):
            return 0

        def history(self):
            return []

    rows = status.tab_state(Store(), "tv", {"tv": "TV Shows"})["rows"]
    assert [r["verdict"] for r in rows] == ["safe"]
    assert status.tab_state(Store(), "tv", {"tv": "TV Shows"})["counts"] == {
        "safe": 1, "unwatched": 0}


def test_popup_episode_count_still_counts_only_episodes_on_disk():
    item = {"id": 1, "title": "Sample Show", "size_gb": 4.0, "safe": True,
            "episodes_on_disk": 10, "episodes_watched": 12,
            "unwatched_on_disk": ["S01E01", "S01E02"], "reasons": [],
            "last_watched": "2026-12-20"}
    facts = dict(view.evidence_facts("tv", item))
    assert facts["Episodes"] == "10 on disk, 8 watched"


def test_empty_state_never_mentions_close_calls():
    key, message = view.empty_state(True, 0, 3, "", 0)
    assert key == "nothing-safe"
    assert "close" not in message.lower() and "blocked" not in message.lower()
    key, message = view.empty_state(True, 0, 3, "xyz", 0)
    assert key == "filtered" and "close" not in message.lower()


def test_protected_problem_and_watcher_text_never_say_blocked():
    assert "blocked" not in status.PROTECTED_PROBLEM.lower()
