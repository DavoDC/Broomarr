"""The Unwatched list's data path: what a scan stores, what a row says, and
that a removal from this list is flagged as stale (so it is re-verified as
stale). The scan keeps the key 'stale'; the screen says Unwatched."""
import datetime

import pytest

import protect
from gui import data, demo, main, status, view


@pytest.fixture()
def store(tmp_path):
    previous = data.config.STATE_DIR
    built, _services = demo.build(str(tmp_path))
    yield built
    data.config.set_state_dir(previous)


def test_a_scan_stores_a_stale_list_apart_from_the_safe_list(store):
    scan = store.load_cached_scan()
    for key in ("tv", "movies"):
        stale = scan[key]["stale"]
        assert stale and scan[key]["stale_error"] is None
        assert not ({i["id"] for i in stale}
                    & {i["id"] for i in scan[key]["safe"]})
        assert all(i["verdict_kind"] == "stale" for i in stale)


def test_a_scan_saved_without_a_stale_list_does_not_gain_an_empty_one(store):
    old = {"scanned_at": 0, "tv": {"safe": [], "blocked": [], "total": 0}}
    assert "stale" not in store._without_removed(old)["tv"]


def test_unwatched_rows_are_listed_for_both_kinds(store):
    rows = [r for tab in ("tv", "movies")
            for r in status.tab_state(store, tab, main.TAB_LABELS)["rows"]
            if r["verdict"] == "unwatched"]
    assert {r["kind"] for r in rows} == {"tv", "movie"}
    assert all(r["arrived"] for r in rows)
    assert any(r["last_watched"] is None for r in rows)
    assert any(r["played_by"] for r in rows)


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_remove_takes_a_stale_item_off_disk(store, kind):
    section = "tv" if kind == "tv" else "movies"
    item = store.load_cached_scan()[section]["stale"][0]
    out = store.remove(kind, item, by="tester")
    assert len(out["removed"]) == 1
    left = store.load_cached_scan()[section]["stale"]
    assert item["id"] not in {i["id"] for i in left}


def test_a_stale_item_without_its_mark_is_refused(store):
    item = dict(store.load_cached_scan()["tv"]["stale"][0])
    del item["verdict_kind"]
    with pytest.raises(data.reclaim.ReclaimError):
        store.remove("tv", item)


def test_protecting_a_stale_item_drops_it(store):
    item = store.load_cached_scan()["tv"]["stale"][0]
    store.protect_item("tv", item)
    left = store.load_cached_scan()["tv"]["stale"]
    assert item["id"] not in {i["id"] for i in left}


def test_an_unreadable_protected_list_empties_the_stale_list():
    scan = {"tv": {"safe": [], "blocked": [], "stale": [{"id": 1}]}}
    assert protect.filter_scan(scan, [], "boom")["tv"]["stale"] == []


def test_stale_words():
    never = {"verdict_kind": "stale", "safe": False, "arrived": "2026-01-02",
             "last_watched": None, "played_by": [], "size_gb": 1.0}
    assert view.removable(never)
    assert ("Last played", "never") in view.evidence_facts("tv", never)
    assert ("Arrived", "02/01/2026") in view.evidence_facts("tv", never)
    assert all(met for met, _ in view.condition_lines("tv", never))
    assert not view.removable({"safe": False})


def test_the_unwatched_card_says_how_long_without_dates_or_names():
    today = datetime.date.today()

    def ago(days):
        return (today - datetime.timedelta(days=days)).isoformat()

    never = {"verdict_kind": "stale", "arrived": ago(40), "last_watched": None,
             "played_by": ["Someone"]}
    assert view.stale_card_lines(never) == ["Unwatched 5 weeks"]
    played = {"verdict_kind": "stale", "arrived": ago(400),
              "last_watched": ago(20), "played_by": ["A", "B"]}
    assert view.stale_card_lines(played) == ["Unwatched 2 weeks"]
    assert view.stale_card_lines({"verdict_kind": "stale",
                                  "arrived": ago(1)}) == ["Unwatched 1 day"]
    assert view.stale_card_lines({"verdict_kind": "stale"}) == []


def test_the_card_counts_months_from_nine_weeks_and_years_from_two_years():
    today = datetime.date.today()

    def card(days):
        since = (today - datetime.timedelta(days=days)).isoformat()
        return view.stale_card_lines({"verdict_kind": "stale", "arrived": since})

    assert card(62) == ["Unwatched 8 weeks"]
    assert card(63) == ["Unwatched 2 months"]
    assert card(90) == ["Unwatched 3 months"]
    assert card(630) == ["Unwatched 21 months"]
    assert card(719) == ["Unwatched 23 months"]
    assert card(720) == ["Unwatched 2 years"]
    assert card(1100) == ["Unwatched 3 years"]
    # The popup's "ago" line keeps its weeks: only the card line changed.
    assert view.how_long_ago(630) == "90 weeks ago"
