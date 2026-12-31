"""Pure view helpers (gui/view.py): no NiceGUI, no network."""
from gui import view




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


def test_watcher_value_ignores_an_old_quiet_days_setting():
    """Owner decision: no quiet period, so Settings shows the watcher only,
    and an old quiet_days value in the config is ignored."""
    cfg = {"watcher": "alice", "quiet_days": 21, "hold_days": 5}
    assert view.watcher_value(cfg) == "alice"


def test_watcher_value_says_unknown_rather_than_guess():
    assert view.watcher_value({}) == "No watcher set"


def test_empty_state_never_scanned():
    key, message = view.empty_state(False, 0, 0, "", 0)
    assert key == "never-scanned" and "not been scanned" in message


def test_empty_state_scanned_but_no_candidates_at_all():
    key, message = view.empty_state(True, 0, 0, "", 0)
    assert key == "no-candidates"


def test_empty_state_nothing_safe_never_mentions_held_items():
    key, message = view.empty_state(True, 0, 4, "", 0)
    assert key == "nothing-safe"
    assert "close" not in message.lower() and "blocked" not in message.lower()


def test_empty_state_everything_filtered_by_search():
    key, message = view.empty_state(True, 3, 1, "zzz", 0)
    assert key == "filtered" and "zzz" in message
    assert "close" not in message.lower()


def test_empty_state_none_when_rows_are_visible():
    assert view.empty_state(True, 3, 1, "", 3) is None
    assert view.empty_state(True, 3, 1, "a", 1) is None


def test_the_four_empty_states_read_differently():
    messages = {view.empty_state(False, 0, 0, "", 0)[1],
                view.empty_state(True, 0, 0, "", 0)[1],
                view.empty_state(True, 0, 4, "", 0)[1],
                view.empty_state(True, 3, 1, "q", 0)[1]}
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
    assert titles(view.filter_sort(ITEMS, "", "title", False)) == [
        "Harbor Lights", "Salt Marsh", "the Quiet Orchard"]
    assert titles(view.filter_sort(ITEMS, "", "title", True))[0] == (
        "the Quiet Orchard")
    assert titles(view.filter_sort(ITEMS, "", "size", True)) == [
        "Salt Marsh", "Harbor Lights", "the Quiet Orchard"]
    assert titles(view.filter_sort(ITEMS, "", "size", False))[0] == (
        "the Quiet Orchard")


def test_last_watched_sort_puts_unknown_last_either_way():
    newest = titles(view.filter_sort(ITEMS, "", "watched", True))
    oldest = titles(view.filter_sort(ITEMS, "", "watched", False))
    assert newest == ["Harbor Lights", "the Quiet Orchard", "Salt Marsh"]
    assert oldest == ["the Quiet Orchard", "Harbor Lights", "Salt Marsh"]


UNWATCHED = [
    {"title": "Mid", "arrived": "2026-03-01", "last_watched": None},
    {"title": "Old", "arrived": "2025-01-01", "last_watched": "2026-06-01"},
    {"title": "Undated", "arrived": None, "last_watched": None},
    {"title": "New", "arrived": "2026-11-01", "last_watched": "2026-11-20"},
]


def test_unwatched_sorts_by_time_since_last_play_or_arrival():
    longest = titles(view.filter_sort(UNWATCHED, "", "unwatched", True))
    shortest = titles(view.filter_sort(UNWATCHED, "", "unwatched", False))
    assert longest == ["Mid", "Old", "New", "Undated"]
    assert shortest == ["New", "Old", "Mid", "Undated"]


def test_each_view_offers_size_title_and_its_own_date_field():
    unwatched = view.sort_fields(True)
    assert unwatched["unwatched"] == "Unwatched time"
    assert "watched" not in unwatched
    watched = view.sort_fields(False)
    assert watched["watched"] == "Last watched"
    assert "unwatched" not in watched
    for fields in (unwatched, watched):
        assert fields["size"] == "Size" and fields["title"] == "Title"
        assert "default" not in fields


def test_direction_text_says_which_way_the_list_runs():
    assert view.default_sort(True) == "unwatched"
    assert view.default_sort(False) == "size"
    assert view.direction_text("size", True) == "Largest first"
    assert view.direction_text("size", False) == "Smallest first"
    assert view.direction_text("unwatched", True) == "Longest unwatched first"


def test_each_field_starts_in_its_natural_direction():
    assert view.natural_direction("title") is False
    assert view.natural_direction("size") is True
    assert view.natural_direction("unwatched") is True
    assert view.natural_direction("watched") is True
    assert view.direction_text("title", False) == "Title A-Z"


def test_an_unknown_field_keeps_scan_order():
    assert view.filter_sort(ITEMS, "", "bogus") == ITEMS


def test_tv_evidence_facts_show_the_real_numbers():
    item = {"status": "ended", "ended": True, "watcher_matched": "alice",
            "last_watched": "2026-01-10", "days_since_watched": 12,
            "episodes_on_disk": 8, "episodes_watched": 6,
            "unwatched_on_disk": ["S01E07", "S01E08"],
            "missing_episodes": [], "upcoming_episodes": ["S02E01"],
            "reasons": ["2 episode(s) on disk not watched"], "safe": False}
    facts = dict(view.evidence_facts("tv", item))
    assert facts["Episodes"] == "8 on disk, 6 watched"
    assert facts["Last watched"] == "10/01/2026 (12 days ago)"
    assert facts["Watcher"] == "alice"


def test_tv_evidence_facts_never_invent_what_the_scan_lacks():
    facts = dict(view.evidence_facts("tv", {"reasons": [], "safe": False}))
    assert set(facts) == {"Size"}  # an absent fact is left out, not guessed


def test_movie_evidence_facts():
    item = {"status": "released", "watcher_matched": "alice",
            "last_watched": "2026-02-01", "size_gb": 4.0, "reasons": [],
            "safe": True}
    facts = dict(view.evidence_facts("movie", item))
    assert facts["Last watched"].startswith("01/02/2026 (")
    assert facts["Watcher"] == "alice"
    assert "Episodes" not in facts


def test_plural_reads_as_english_not_parenthesised():
    assert view.plural(1, "day") == "1 day"
    assert view.plural(0, "day") == "0 days"
    assert view.plural(3, "movie") == "3 movies"
    assert view.plural(2, "friendly name") == "2 friendly names"


def test_card_style_lives_in_view_not_main():
    import gui.main as main_mod
    assert not hasattr(main_mod, "_card_style")
    assert view._card_style().startswith("background:var(--bg-card)")
    assert view._card_style("gap:4px;").endswith("gap:4px;")
