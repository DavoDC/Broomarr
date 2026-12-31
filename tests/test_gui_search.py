"""The Search tab: its place in the nav, its wording, and the two gates the
page relies on - the Remove button of a manual item stays off until the
"I watched this elsewhere" box is ticked, and the server refuses an unticked
manual item even if a client sends one anyway.
"""
import pytest

import reclaim
from gui import config, demo, main, view


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services
    config.set_state_dir(old)


def test_search_is_in_the_review_group_right_after_movies():
    review = dict(main.NAV_GROUPS)["REVIEW"]
    assert review == ["dashboard", "tv", "movies", "search"]


def test_search_has_a_plain_label_and_a_plain_tooltip():
    assert main.TAB_LABELS["search"] == "Search"
    tip = main.TAB_TIPS["search"]
    assert tip and "stale" not in tip.lower()
    assert "\u2014" not in tip and "\u2013" not in tip


def test_search_has_an_icon_of_its_own():
    assert view.TAB_ICONS["search"] == "search"
    assert list(view.TAB_ICONS.values()).count("search") == 1


def test_status_words_are_watched_unwatched_protected_or_not_on_a_list():
    labels = {s: view.search_status_label(s) for s in
              ("watched", "unwatched", "protected", "not_listed")}
    assert labels == {"watched": "Watched", "unwatched": "Unwatched",
                      "protected": "Protected", "not_listed": "Not on a list"}
    assert not any("stale" in v.lower() for v in labels.values())


def test_manual_remove_needs_both_the_tick_and_an_admin():
    assert view.manual_remove_enabled(False, True) is False
    assert view.manual_remove_enabled(True, False) is False
    assert view.manual_remove_enabled(True, True) is True


def test_search_titles_always_carry_the_year():
    assert view.title_with_year("A Film", 2020) == "A Film (2020)"
    assert view.title_with_year("A Show (2019)", 2019) == "A Show (2019)"
    assert view.title_with_year("A Show", None) == "A Show (year unknown)"


def test_a_player_line_shows_progress_of_partial_plays():
    line = view.player_line({"user": "Sam", "episodes": None,
                             "watched": False, "partial": [("", 40)]}, "never")
    assert line == "Sam: not finished, partly played 40%, last played never"
    line = view.player_line({"user": "Sam", "episodes": 2, "watched": None,
                             "partial": [("S01E03", None)]}, "x")
    assert line == ("Sam: 2 episode(s) finished, partly played S01E03 "
                    "(progress unknown), last played x")


def test_an_unticked_manual_item_is_refused_and_nothing_is_deleted(seeded):
    store, services = seeded
    store.ensure_libraries()
    series = store.lib.series()[0]
    item = {"kind": "tv", "id": series["id"], "title": series["title"],
            "verdict_kind": "manual", "watched_elsewhere": False,
            "players": [], "size_bytes": 1000, "size_gb": 1e-6,
            "tvdb_id": series.get("tvdbId")}
    with pytest.raises(reclaim.ReclaimError):
        store.remove("tv", item)
    assert services.recorded == []
