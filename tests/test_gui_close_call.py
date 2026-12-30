"""Items 4 and 5: a close call is a blocked item the watcher has nearly
finished, and only those are listed. The rule is display only (view.py); no
verdict changes. The CLOSE CALL badge never wraps.

The reason strings below are the ones src/broomarr.py writes; the item
shapes are the ones src/dry_run_report.py and gui/data.py put in the scan.
"""
import os

from gui import main, status, view


def tv_item(on_disk=10, unwatched=0, reasons=None, watched=None, safe=False,
            **extra):
    """A TV scan item. `unwatched` is how many on-disk episodes were never
    watched; episodes_watched (the scan's own count) includes episodes that
    are no longer on disk, so it is set above the on-disk figure on purpose."""
    item = {"id": 1, "title": "Sample Show", "size_gb": 4.0, "safe": safe,
            "episodes_on_disk": on_disk,
            "episodes_watched": (on_disk - unwatched) if watched is None
            else watched,
            "unwatched_on_disk": ["S01E%02d" % (n + 1) for n in range(unwatched)],
            "reasons": list(reasons or [])}
    item.update(extra)
    return item


def movie_item(reasons=None, last_watched="2026-12-01", safe=False):
    return {"id": 2, "title": "Sample Film", "year": 2020, "size_gb": 2.0,
            "safe": safe, "last_watched": last_watched,
            "reasons": list(reasons or [])}


ONE_NEVER_WATCHED = ["watcher 'Sample' never watched 2 episode(s) on disk: "
                     "S01E01, S01E02"]


# -- Item 5: view.is_close_call ----------------------------------------------

def test_tv_off_disk_watches_do_not_push_a_show_over_eighty_percent():
    # 10 on disk, 3 never watched: 7 of 10 on disk watched is 70%, not a close
    # call. The scan's own count says 9 watched (2 off-disk), which would read
    # as 90% - it must not decide.
    item = tv_item(on_disk=10, unwatched=3, watched=9,
                   reasons=["watcher 'Sample' never watched 3 episode(s) on "
                            "disk: S01E01, S01E02, S01E03"])
    assert view.is_close_call("tv", item) is False


def test_tv_eighty_percent_on_disk_is_a_close_call():
    item = tv_item(on_disk=10, unwatched=2, watched=12, reasons=ONE_NEVER_WATCHED)
    assert view.is_close_call("tv", item) is True


def test_tv_just_under_eighty_percent_is_not():
    item = tv_item(on_disk=5, unwatched=2, reasons=ONE_NEVER_WATCHED)
    assert view.is_close_call("tv", item) is False


def test_tv_without_episodes_on_disk_or_the_unwatched_list_is_not_a_close_call():
    assert view.is_close_call("tv", tv_item(on_disk=0, unwatched=0,
                                            reasons=ONE_NEVER_WATCHED)) is False
    no_count = tv_item(on_disk=None, unwatched=0, watched=0,
                       reasons=ONE_NEVER_WATCHED)
    assert view.is_close_call("tv", no_count) is False
    no_list = tv_item(on_disk=10, unwatched=0, reasons=ONE_NEVER_WATCHED)
    del no_list["unwatched_on_disk"]
    assert view.is_close_call("tv", no_list) is False


def test_exactly_one_reason_is_required():
    two = tv_item(on_disk=10, unwatched=1,
                  reasons=ONE_NEVER_WATCHED + ["still airing (Continuing) - "
                                               "more episodes are coming"])
    assert view.is_close_call("tv", two) is False
    none = tv_item(on_disk=10, unwatched=0, reasons=[])
    assert view.is_close_call("tv", none) is False


def test_safe_items_are_not_close_calls():
    assert view.is_close_call("tv", tv_item(safe=True)) is False
    assert view.is_close_call("movie", movie_item(safe=True)) is False


def test_identity_keep_protected_and_unknown_reasons_never_count():
    for reason in (
            "watcher 'Sample' matches several Tautulli users (a, b) - cannot "
            "tell whose history to trust",
            "protected by you (kept forever) - excluded, not evaluated",
            "protected title 'x' - excluded, not evaluated",
            "could not read tags to rule out a keep tag: boom",
            "could not establish which episodes are on disk: boom",
            "Sample started but never finished this show"):
        item = tv_item(on_disk=10, unwatched=0, reasons=[reason])
        assert view.is_close_call("tv", item) is False, reason


def test_movie_needs_the_watcher_to_have_finished_it():
    watched = movie_item(reasons=["not yet released (status: announced)"])
    assert view.is_close_call("movie", watched) is True
    unfinished = movie_item(reasons=["Sample started but never finished this "
                                     "movie"], last_watched=None)
    assert view.is_close_call("movie", unfinished) is False
    no_history = movie_item(reasons=["Sample has no watch history for this "
                                     "movie"], last_watched=None)
    assert view.is_close_call("movie", no_history) is False


def test_movie_identity_reasons_never_count_even_with_a_watch():
    for reason in ("another movie in Radarr and this one share a title and "
                   "year - cannot tell them apart",
                   "could not find this movie in Radarr's current list"):
        assert view.is_close_call("movie", movie_item(reasons=[reason])) is False


# -- Item 5: the count of on-disk episodes the watcher watched ---------------

def test_details_line_counts_only_episodes_on_disk():
    item = tv_item(on_disk=10, unwatched=2, watched=12, reasons=ONE_NEVER_WATCHED,
                   last_watched="2026-12-20")
    facts = dict(view.evidence_facts("tv", item))
    assert facts["Episodes"] == "10 on disk, 8 watched"


# -- Item 5: the grid and the state rows list only close calls ---------------

class FakeStore:
    """The few methods status.tab_state reads, over a fixed scan."""

    def __init__(self, scan):
        self.scan = scan

    def load_cached_scan(self):
        return self.scan

    def scan_age_days(self):
        return 0.0

    def history(self):
        return []


def test_tv_tab_state_lists_safe_rows_and_close_calls_only():
    close = tv_item(on_disk=10, unwatched=1, reasons=ONE_NEVER_WATCHED)
    close["id"] = 10
    blocked = tv_item(on_disk=10, unwatched=5,
                      reasons=["still airing (Continuing) - more episodes are "
                               "coming", "2 episode(s) not yet aired"])
    blocked["id"] = 11
    safe = tv_item(on_disk=4, unwatched=0, safe=True)
    safe["id"] = 12
    store = FakeStore({"tv": {"safe": [safe], "blocked": [close, blocked],
                              "total": 3},
                       "movies": None, "watcher": "Sample",
                       "scanned_at": 0.0})
    state = status.tab_state(store, "tv", {"tv": "TV Shows"})
    assert sorted(r["id"] for r in state["rows"]) == [10, 12]
    assert state["counts"] == {"safe": 1, "close_calls": 1}
    dash = status.tab_state(store, "dashboard", {"dashboard": "Dashboard"})
    assert dash["counts"]["blocked"] == 2, "the dashboard still counts every blocked item"


def test_close_call_badge_never_wraps_and_stays_fourteen_pixels():
    badge = main._reason_badge("tv", tv_item(on_disk=10, unwatched=1,
                                             reasons=ONE_NEVER_WATCHED))
    assert "CLOSE CALL" in badge
    assert "white-space:nowrap" in badge
    assert "font-size:14px" in badge
    assert "padding:1px 6px" in badge


def test_other_blocked_items_show_blocked_not_close_call():
    badge = main._reason_badge("tv", tv_item(on_disk=10, unwatched=5,
                                             reasons=["a", "b"]))
    assert "BLOCKED" in badge and "CLOSE CALL" not in badge


def test_grid_lists_close_calls_through_is_close_call_only():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "gui", "main.py")
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    start = source.index("def _build_review_table(")
    body = source[start:source.index("\ndef ", start + 10)]
    assert "close_items" in body or "view.is_close_call(" in body
    assert "pool = safe_items + (blocked_items if show_all.value else [])" \
        not in body


def test_empty_state_does_not_promise_hidden_close_calls_when_there_are_none():
    key, message = view.empty_state(True, 0, 3, False, "", 0, n_close=0)
    assert key == "nothing-safe"
    assert "0 close call" not in message and "hidden" not in message
