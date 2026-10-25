"""Pure view helpers (gui/view.py): no NiceGUI, no network."""
from gui import view


def test_hold_label_shows_count_only_when_nonzero():
    assert view.hold_label("Hold Queue", 0) == "Hold Queue"
    assert view.hold_label("Hold Queue", 3) == "Hold Queue (3)"


def test_pending_count_counts_only_pending():
    items = {"1": {"state": "PENDING"}, "2": {"state": "CANCELLED"},
             "3": {"state": "REMOVED"}, "4": {"state": "PENDING"}}
    assert view.pending_count(items) == 2


def test_confirm_matches_only_on_exact_remove():
    assert view.confirm_matches("REMOVE")
    assert view.confirm_matches("  REMOVE ")
    for typed in ("", None, "remove", "Remove", "REMOV", "REMOVED", "RE MOVE"):
        assert not view.confirm_matches(typed)


def test_remove_button_props_are_grey_until_confirmed():
    off = view.remove_button_props(False)
    on = view.remove_button_props(True)
    assert "color=red" not in off and "disable" in off
    assert "color=red" in on and "disable" not in on.split()


SCAN_AT = 1000.0


def test_removed_ids_reads_queue_and_history_for_the_kind():
    queue = {"1": {"state": "REMOVED", "kind": "tv", "service_id": 5,
                   "removed_at": 2000.0},
             "2": {"state": "PENDING", "kind": "tv", "service_id": 6},
             "3": {"state": "CANCELLED", "kind": "tv", "service_id": 7}}
    history = [{"kind": "tv", "service_id": 8, "removed_at": 2500.0},
               {"kind": "movie", "service_id": 9, "removed_at": 2500.0}]
    assert view.removed_ids("tv", SCAN_AT, queue, history) == {5, 8}
    assert view.removed_ids("movie", SCAN_AT, queue, history) == {9}


def test_removal_before_the_scan_does_not_mark_a_rescanned_item():
    """A fresh scan that lists an id again (re-added in Sonarr) wins over an
    older removal record."""
    history = [{"kind": "tv", "service_id": 8, "removed_at": 500.0}]
    assert view.removed_ids("tv", SCAN_AT, {}, history) == set()


def test_removed_ids_tolerates_missing_fields_and_no_scan():
    history = [{"kind": "tv"}, {"kind": "tv", "service_id": 4}]
    assert view.removed_ids("tv", None, {}, history) == {4}


def test_nav_style_marks_only_the_active_tab():
    on = view.nav_button_style(True)
    off = view.nav_button_style(False)
    assert on != off
    assert "border-left" in on and "border-left:3px solid transparent" in off


def test_status_lines_show_scan_watcher_quiet_and_hold():
    cfg = {"watcher": "alice", "quiet_days": 21, "hold_days": 5}
    lines = dict(view.status_lines(cfg, "scanned 2 day(s) ago"))
    assert lines == {"Last scan": "scanned 2 day(s) ago", "Watcher": "alice",
                     "Quiet days": "21", "Hold days": "5"}


def test_status_lines_say_unknown_rather_than_guess():
    lines = dict(view.status_lines({}, "not scanned yet", default_hold=7))
    assert lines["Watcher"] == "not set"
    assert lines["Hold days"] == "7"
    assert lines["Quiet days"] == "not set"


def test_empty_state_never_scanned():
    key, message = view.empty_state(False, 0, 0, False, "", 0)
    assert key == "never-scanned" and "not been scanned" in message


def test_empty_state_scanned_but_no_candidates_at_all():
    key, message = view.empty_state(True, 0, 0, False, "", 0)
    assert key == "no-candidates"


def test_empty_state_nothing_safe_points_at_the_blocked_items():
    key, message = view.empty_state(True, 0, 4, False, "", 0)
    assert key == "nothing-safe" and "4 blocked" in message


def test_empty_state_everything_filtered_by_search():
    key, message = view.empty_state(True, 3, 1, True, "zzz", 0)
    assert key == "filtered" and "zzz" in message


def test_empty_state_none_when_rows_are_visible():
    assert view.empty_state(True, 3, 1, False, "", 3) is None
    assert view.empty_state(True, 3, 1, True, "a", 1) is None


def test_the_four_empty_states_read_differently():
    messages = {view.empty_state(False, 0, 0, False, "", 0)[1],
                view.empty_state(True, 0, 0, False, "", 0)[1],
                view.empty_state(True, 0, 4, False, "", 0)[1],
                view.empty_state(True, 3, 1, True, "q", 0)[1]}
    assert len(messages) == 4


ITEMS = [
    {"id": 1, "title": "Harbor Lights", "size_gb": 12.0,
     "last_watched": "2026-01-10"},
    {"id": 2, "title": "the Quiet Orchard", "size_gb": 8.0,
     "last_watched": "2025-11-02"},
    {"id": 3, "title": "Salt Marsh", "size_gb": 20.0,
     "last_watched": None},
]


def titles(items):
    return [i["title"] for i in items]


def test_search_is_case_insensitive_substring_on_title():
    assert titles(view.filter_sort(ITEMS, "ARBOR", "default")) == [
        "Harbor Lights"]
    assert titles(view.filter_sort(ITEMS, "  ", "default")) == titles(ITEMS)
    assert view.filter_sort(ITEMS, "zzz", "default") == []


def test_sort_keys():
    assert titles(view.filter_sort(ITEMS, "", "title-asc")) == [
        "Harbor Lights", "Salt Marsh", "the Quiet Orchard"]
    assert titles(view.filter_sort(ITEMS, "", "title-desc"))[0] == (
        "the Quiet Orchard")
    assert titles(view.filter_sort(ITEMS, "", "size-desc")) == [
        "Salt Marsh", "Harbor Lights", "the Quiet Orchard"]
    assert titles(view.filter_sort(ITEMS, "", "size-asc"))[0] == (
        "the Quiet Orchard")


def test_last_watched_sort_puts_unknown_last_either_way():
    oldest = titles(view.filter_sort(ITEMS, "", "watched-oldest"))
    newest = titles(view.filter_sort(ITEMS, "", "watched-newest"))
    assert oldest == ["the Quiet Orchard", "Harbor Lights", "Salt Marsh"]
    assert newest == ["Harbor Lights", "the Quiet Orchard", "Salt Marsh"]


def test_default_keeps_scan_order_and_unknown_sort_falls_back():
    assert view.filter_sort(ITEMS, "", "default") == ITEMS
    assert view.filter_sort(ITEMS, "", "bogus") == ITEMS


def test_tv_evidence_facts_show_the_real_numbers():
    item = {"status": "ended", "ended": True, "watcher_matched": "alice",
            "last_watched": "2026-01-10", "quiet_margin_days": 12,
            "episodes_on_disk": 8, "episodes_watched": 6,
            "unwatched_on_disk": ["S01E07", "S01E08"],
            "missing_episodes": [], "upcoming_episodes": ["S02E01"],
            "reasons": ["2 episode(s) on disk not watched"], "safe": False}
    facts = dict(view.evidence_facts("tv", item, quiet_days=14))
    assert facts["Episodes"] == "8 on disk, 6 watched by alice"
    assert facts["Unwatched on disk"] == "S01E07, S01E08"
    assert facts["Missing episodes"] == "none"
    assert facts["Upcoming episodes"] == "S02E01"
    assert facts["Last watched"] == "2026-01-10"
    assert "12 day(s)" in facts["Quiet period"] and "14" in facts[
        "Quiet period"]
    assert facts["Series status"] == "ended"


def test_tv_evidence_facts_never_invent_what_the_scan_lacks():
    facts = dict(view.evidence_facts("tv", {"reasons": [], "safe": False},
                                     quiet_days=14))
    assert facts["Last watched"] == "no recorded view"
    assert facts["Episodes"] == "unknown"
    assert facts["Unwatched on disk"] == "unknown"
    assert facts["Watcher"] == "no match in watch history"


def test_movie_evidence_facts():
    item = {"status": "released", "watcher_matched": "alice",
            "last_watched": "2026-02-01", "size_gb": 4.0, "reasons": [],
            "safe": True}
    facts = dict(view.evidence_facts("movie", item, quiet_days=14))
    assert facts["Status"] == "released"
    assert facts["Last watched"] == "2026-02-01"
    assert facts["Watcher"] == "alice"
    assert "Episodes" not in facts


def test_plural_reads_as_english_not_parenthesised():
    assert view.plural(1, "day") == "1 day"
    assert view.plural(0, "day") == "0 days"
    assert view.plural(3, "movie") == "3 movies"
    assert view.plural(2, "friendly name") == "2 friendly names"


def test_days_left_rounds_up_like_the_dashboard_preview():
    # The hold tab said "~4 day(s)" for an item the dashboard called
    # "5 day(s) left": one floored, the other ceiled. Both now use this.
    assert view.days_left(7, 2.5) == 5
    assert view.days_left(7, 7.0) == 0
    assert view.days_left(7, 9.0) == 0
    assert view.days_left_text(5) == "5 days left"
    assert view.days_left_text(1) == "1 day left"


def test_hold_preview_uses_the_shared_days_left():
    items = {"a": {"state": "PENDING", "title": "A", "kind": "tv",
                   "flagged_at": 0}}
    out = view.hold_preview(items, 7, 2.5 * 86400)
    assert out["items"][0]["days_left"] == view.days_left(7, 2.5)


def test_flagged_button_leads_to_the_hold_queue_not_a_dead_end():
    label, props = view.flagged_button_props("tv", 7)
    assert label == "In hold queue"
    assert "disable" not in props
    assert "data-testid=flagged-tv-7" in props


def test_hold_row_parts_split_title_from_size():
    assert view.hold_row_parts({"title": "A", "size_bytes": 12e9}) == (
        "A", "12.0 GB")


def test_blocked_rows_say_tv_or_movie_and_keep_the_sort():
    tv = [{"id": 1, "title": "T", "reasons": ["a", "b"], "size_gb": 1.0}]
    mv = [{"id": 2, "title": "M", "reasons": ["a"], "size_gb": 5.0}]
    rows = view.blocked_rows(tv, mv)
    assert [(r["title"], r["kind_label"]) for r in rows] == [
        ("M", "Movie"), ("T", "TV show")]


def test_blocked_rows_testids_unique_when_ids_collide():
    tv = [{"id": 7, "title": "T", "reasons": ["a"], "size_gb": 1.0}]
    mv = [{"id": 7, "title": "M", "reasons": ["a"], "size_gb": 2.0}]
    ids = [r["testid"] for r in view.blocked_rows(tv, mv)]
    assert sorted(ids) == ["row-blocked-movie-7", "row-blocked-tv-7"]


def test_card_style_lives_in_view_not_main():
    import gui.main as main_mod
    assert not hasattr(main_mod, "_card_style")
    assert view._card_style().startswith("background:var(--bg-card)")
    assert view._card_style("gap:4px;").endswith("gap:4px;")
