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
