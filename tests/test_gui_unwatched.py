"""TV Shows and Movies each show one of two lists, Watched (the safe list,
the default) or Unwatched. There is no third tab, and old links still land."""
import json

import pytest

pytest.importorskip("nicegui")

from gui import data, demo, main, status, ui_check, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


@pytest.fixture()
def store(tmp_path):
    previous = data.config.STATE_DIR
    built, _services = demo.build(str(tmp_path))
    yield built
    data.config.set_state_dir(previous)


def test_there_is_no_stale_tab():
    assert "stale" not in main.TAB_LABELS
    assert "stale" not in main.BUILDERS
    assert all("stale" not in keys for _, keys in main.NAV_GROUPS)


def test_the_word_stale_is_not_shown_for_a_list():
    words = list(main.TAB_LABELS.values()) + list(main.TAB_TIPS.values())
    words += [view.rule_line("tv", {}), view.rule_line("movie", {})]
    assert not [w for w in words if "stale" in w.lower()]


def test_the_toggle_labels_carry_the_counts():
    assert view.view_label("watched", 3) == "Watched (3)"
    assert view.view_label("unwatched", 0) == "Unwatched (0)"


@pytest.mark.parametrize("raw,expected", [
    ("unwatched", "unwatched"), ("", "watched"), (None, "watched"),
    ("watched", "watched"), ("<script>", "watched")])
def test_only_unwatched_selects_the_other_view(raw, expected):
    assert view.clean_view(raw) == expected


OFFLINE = "Offline viewing may not be recorded, so check before removing."


def test_the_movie_rule_is_short_and_uses_the_configured_days():
    line = view.rule_line("movie", {"stale_never_days": 45,
                                    "stale_barely_days": 100})
    assert line == ("Never played 45+ days after arrival, or stopped in the "
                    "first 15% with under 15 minutes played, last played "
                    "100+ days ago. " + OFFLINE)


def test_both_rule_lines_fit_a_phone_and_use_no_dashes():
    for kind in ("tv", "movie"):
        line = view.rule_line(kind, {})
        assert len(line) < 200
        assert "\u2013" not in line and "\u2014" not in line


def test_a_briefly_played_movie_is_not_called_never_played():
    item = {"verdict_kind": "stale", "safe": False, "size_gb": 1.0,
            "arrived": "2026-01-02", "last_watched": "2026-02-03",
            "played_by": ["A"]}
    text = " ".join(t for _, t in view.condition_lines("movie", item))
    assert "Never played" not in text and "episode" not in text.lower()
    assert "15 minutes" in text
    card = view.stale_card_lines(item)
    assert len(card) == 1 and card[0].startswith("Unwatched ")
    assert "/" not in card[0] and "A" not in card[0]


def test_the_show_rule_adds_the_one_episode_case():
    line = view.rule_line("tv", {"stale_never_days": 45,
                                 "stale_barely_days": 120})
    assert line == ("Never played 45+ days after arrival, or at most one "
                    "episode, last played 120+ days ago. " + OFFLINE)


def test_urls_name_the_unwatched_view():
    assert view.title_url("movies", view="unwatched") == (
        "/?tab=movies&view=unwatched")
    assert view.title_url("movies", "603", "unwatched") == (
        "/?tab=movies&view=unwatched&title=603")
    assert view.title_url("movies", view="watched") == "/?tab=movies"


@pytest.mark.parametrize("old,new", [
    (("stale", ""), ("tv", "unwatched", "")),
    (("stale", "tv-81189"), ("tv", "unwatched", "81189")),
    (("stale", "movie-603"), ("movies", "unwatched", "603")),
    (("stale", "<x>"), ("tv", "unwatched", "")),
])
def test_old_stale_links_move_to_the_unwatched_view(old, new):
    assert view.current_location(old[0], "", old[1]) == new


def test_a_current_link_is_left_alone():
    assert view.current_location("movies", "unwatched", "603") == (
        "movies", "unwatched", "603")
    assert view.current_location("tv", "", "") == ("tv", "watched", "")


@pytest.mark.parametrize("tab,kind", [("tv", "tv"), ("movies", "movie")])
def test_a_tab_state_lists_both_views_apart(store, tab, kind):
    state = status.tab_state(store, tab, main.TAB_LABELS)
    by = {v: [r for r in state["rows"] if r["verdict"] == v]
          for v in ("safe", "unwatched")}
    assert by["safe"] and by["unwatched"]
    assert state["counts"] == {"safe": len(by["safe"]),
                               "unwatched": len(by["unwatched"])}
    assert all(r["kind"] == kind and r["arrived"] for r in by["unwatched"])


@pytest.mark.parametrize("tab,kind,section", [
    ("tv", "tv", "tv"), ("movies", "movie", "movies")])
def test_each_view_paints_only_its_own_list(tmp_path, tab, kind, section):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, safe_page = get(port, "/?tab=%s" % tab)
        _, other = get(port, "/?tab=%s&view=unwatched" % tab)
        _, old = get(port, "/?tab=stale")
        state = json.loads(get(port, "/state/%s.json" % tab)[1])
        problems = ui_check.check("http://127.0.0.1:%d" % port, only_tab=tab)
    assert problems == []
    shown = ui_check.rendered_ids(tab, safe_page)
    unseen = ui_check.rendered_ids(tab, other)
    assert shown and unseen and not (shown & unseen)
    assert "view-toggle" in safe_page and "view-toggle" in other
    # The rule is the Unwatched button's tooltip, not a line on the page.
    assert "view-rule" not in other
    assert "Offline viewing may not be recorded" in other
    assert "STALE" not in other
    assert "unwatched" in state["counts"]
    if tab == "tv":
        assert ui_check.rendered_ids("tv", old) == unseen
