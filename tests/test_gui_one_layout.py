"""Every list of titles is a poster grid with the same popup (docs/DESIGN.md)."""
import inspect

from gui import main, view

REMOVED = {"kind": "tv", "service_id": 9, "item_id": "0", "title": "Old Tides",
           "size_bytes": 9_000_000_000, "removed_at": 0, "removed_by": "admin",
           "evidence": {"safe": True, "reasons": [], "episodes_on_disk": 6,
                        "unwatched_on_disk": [], "watcher_matched": "viewer"}}


def test_protected_and_history_are_poster_grids_with_a_popup():
    for build in (main._build_protected, main._build_history):
        body = inspect.getsource(build)
        assert "bm-posters" in body
        assert "_record_tile(" in body
        assert "_record_popup(" in body


def test_history_detail_shows_what_was_recorded_at_removal():
    facts, lines = view.history_detail(REMOVED)
    facts = dict(facts)
    assert facts["Size"] == "9.0 GB"
    assert facts["Removed by"] == "admin"
    assert facts["Watcher"] == "viewer"
    assert (True, "All 6 episodes watched") in lines


def test_history_without_a_snapshot_never_ticks_anything():
    _, lines = view.history_detail(dict(REMOVED, evidence={}))
    assert lines == [(None, "No evidence snapshot was recorded for this item.")]
