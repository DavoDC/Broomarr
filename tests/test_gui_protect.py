"""The Protect feature in the GUI: the store, the hidden rows and counts, the
Protected tab, the card buttons and the wide popup with no fact shown twice.
"""
import json
import os

import pytest

import protect
import reclaim
from gui import config, demo, status, view

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")
LABELS = {t: t for t in ("dashboard", "tv", "movies", "protected",
                         "history")}


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _body(source, def_line):
    start = source.index(def_line)
    end = source.find("\ndef ", start + len(def_line))
    return source[start:end if end != -1 else len(source)]


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services, tmp_path
    config.set_state_dir(old)


def _first(store, kind, verdict="safe"):
    return store.load_cached_scan()["tv" if kind == "tv" else "movies"][
        verdict][0]


def _ids(store, kind):
    section = store.load_cached_scan()["tv" if kind == "tv" else "movies"]
    return {i["id"] for i in section["safe"] + section["blocked"]}


# -- isolation --------------------------------------------------------------

def test_demo_protected_file_lives_in_the_state_dir(seeded):
    store, _, tmp_path = seeded
    inside = str(tmp_path / "protected.json")
    assert store.protected_path() == inside
    assert store.cfg["protected_file"] == inside


def test_missing_config_demo_never_reads_the_real_file(tmp_path):
    old = config.STATE_DIR
    try:
        store = demo.build_missing_config(str(tmp_path))
        assert store.protected_path() == str(tmp_path / "protected.json")
    finally:
        config.set_state_dir(old)


# -- protect, hide, unprotect ------------------------------------------------

@pytest.mark.parametrize("kind,field,external", [
    ("tv", "tvdbId", "tvdb_id"), ("movie", "tmdbId", "tmdb_id")])
def test_protecting_records_ids_and_hides_at_once(seeded, kind, field,
                                                  external):
    store, _, _ = seeded
    item = _first(store, kind)
    store.protect_item(kind, item)
    entry = store.protected_entries()[0]
    assert (entry["kind"], entry["service_id"], entry["title"]) == (
        kind, item["id"], item["title"])
    assert entry[field] == item[external] and item[external]
    assert entry["added_at"] > 0
    assert item["id"] not in _ids(store, kind)


def test_counts_lists_and_reclaimable_drop_without_a_rescan(seeded):
    store, _, _ = seeded
    before = status.build_status(store, list(LABELS))["counts"]
    stats = status.tab_state(store, "dashboard", LABELS)
    item = _first(store, "tv")
    scanned_at = store.load_cached_scan()["scanned_at"]
    store.protect_item("tv", item)
    after = status.build_status(store, list(LABELS))["counts"]
    assert store.load_cached_scan()["scanned_at"] == scanned_at
    assert after["tv"] == before["tv"] - 1
    assert after["dashboard"] == before["dashboard"] - 1
    assert after["protected"] == before["protected"] + 1 == 1
    rows = status.tab_state(store, "tv", LABELS)["rows"]
    assert item["id"] not in [r["id"] for r in rows]
    now = status.tab_state(store, "dashboard", LABELS)
    assert now["counts"]["safe"] == stats["counts"]["safe"] - 1
    tile = {t["id"]: t["value"] for t in now["stats"]["tv"]}
    old = {t["id"]: t["value"] for t in stats["stats"]["tv"]}
    assert tile["tv-reclaimable"] != old["tv-reclaimable"]


def test_a_protected_blocked_title_leaves_the_review_rows(seeded):
    store, _, _ = seeded
    item = _first(store, "tv", "blocked")
    store.protect_item("tv", item)
    rows = status.tab_state(store, "tv", LABELS)["rows"]
    assert item["id"] not in [r["id"] for r in rows if r["verdict"] == "blocked"]


def test_a_new_scan_keeps_a_protected_title_hidden(seeded):
    store, _, _ = seeded
    for kind in ("tv", "movie"):
        item = _first(store, kind)
        store.protect_item(kind, item)
        store.run_scan()
        assert item["id"] not in _ids(store, kind)


def test_removing_a_protected_title_is_refused(seeded):
    store, services, _ = seeded
    item = _first(store, "tv")
    store.protect_item("tv", item)
    with pytest.raises(reclaim.ReclaimError):
        store.remove("tv", item)
    assert "DELETE" not in [r["method"] for r in services.recorded]


def test_protect_refuses_a_title_the_current_scan_does_not_show(seeded):
    store, _, _ = seeded
    stale = dict(_first(store, "tv"), title="Something else")
    with pytest.raises(protect.ProtectedFileError, match="Reload"):
        store.protect_item("tv", stale)
    assert store.protected_entries() == []


def test_unprotect_brings_the_title_back_from_the_cached_scan(seeded):
    store, _, _ = seeded
    item = _first(store, "tv")
    store.protect_item("tv", item)
    row = status.tab_state(store, "protected", LABELS)["rows"][0]
    store.unprotect_item(row["kind"], row["id"])
    assert store.protected_entries() == []
    assert item["id"] in _ids(store, "tv")


def test_protected_tab_state_lists_the_titles(seeded):
    store, _, _ = seeded
    item = _first(store, "movie")
    store.protect_item("movie", item)
    state = status.tab_state(store, "protected", LABELS)
    assert state["counts"] == {"protected": 1}
    assert [(r["kind"], r["id"], r["title"]) for r in state["rows"]] == [
        ("movie", item["id"], item["title"])]


def test_an_unreadable_file_offers_nothing_and_says_so(seeded):
    store, _, tmp_path = seeded
    (tmp_path / "protected.json").write_text("not json", encoding="utf-8")
    scan = store.load_cached_scan()
    assert scan["tv"]["safe"] == [] and scan["movies"]["safe"] == []
    health = status.health(store)
    assert health["state"] == "problem"
    assert any("protected list" in r for r in health["reasons"])
    headline = status.tab_state(store, "dashboard", LABELS)["headline"]
    assert "protected list" in headline["text"]
    assert status.tab_state(store, "protected", LABELS)["rows"] == []


# -- tab ----------------------------------------------------------------------

def test_protected_tab_is_in_the_nav_with_a_heart():
    pytest.importorskip("nicegui")
    from gui import main
    assert "protected" in [k for _, ks in main.NAV_GROUPS for k in ks]
    assert main.TAB_LABELS["protected"] == "Protected"
    assert "protected" in main.BUILDERS
    assert view.TAB_ICONS["protected"] == "favorite"


def test_protected_rows_carry_type_date_and_testid():
    rows = view.protected_rows([
        {"kind": "tv", "service_id": 4, "title": "T", "added_at": 0},
        {"kind": "movie", "service_id": 4, "title": "M", "added_at": 86400}])
    assert sorted((r["testid"], r["kind_label"]) for r in rows) == [
        ("row-protected-movie-4", "Movie"),
        ("row-protected-tv-4", "TV Show")]
    assert all(len(r["added"]) == 10 and r["added"][2] == "/" for r in rows)


def test_ui_check_reads_the_protected_rows():
    from gui import ui_check
    state = {"rows": [{"kind": "tv", "id": 4}]}
    html = 'data-testid":"row-protected-tv-4"'
    assert ui_check.compare_rows("protected", state, html) == []
    assert ui_check.compare_rows("protected", state, "")


# -- roles --------------------------------------------------------------------

@pytest.mark.parametrize("def_line,call", [
    ("def do_protect(", "STORE.protect_item"),
    ("def do_unprotect(", "STORE.unprotect_item")])
def test_keep_handlers_check_the_admin_role_and_the_removal_lock(def_line,
                                                                 call):
    body = _body(_read("main.py"), def_line)
    assert body.index("auth.require_admin()") < body.index(call)
    assert body.index("_execute_lock.acquire(blocking=False)") < body.index(
        call)


@pytest.mark.parametrize("admin,removed,expected", [
    (True, False, True), (False, False, False), (True, True, False)])
def test_can_protect(admin, removed, expected):
    assert view.can_protect(admin, removed) is expected


# -- cards and popups ---------------------------------------------------------

def test_history_lists_removals_only():
    body = _body(_read("main.py"), "def _build_history(")
    assert "Stopped protecting" not in body and "actors.read" not in body

def test_cards_carry_no_remove_or_protect():
    body = _body(_read("main.py"), "def _poster_tile(")
    assert "open_popup(item)" in body
    assert "do_remove" not in body and "on_remove" not in body
    assert "bm-poster-trash" not in _read("main.py") + _read("chrome.py")


def test_protect_asks_first_with_yes_and_cancel():
    source = _read("main.py")
    ask = _body(source, "def _ask(")
    assert '"Cancel"' in ask and "on_yes" in ask
    keep = _body(source, "def _ask_keep(")
    assert '"Protect %s?"' in keep and '"Yes"' in keep and "do_protect(" in keep


def test_unprotect_asks_first_and_mentions_a_new_scan():
    source = _read("main.py")
    assert "_ask(" in _body(source, "def _build_protected(")
    assert "new scan" in _body(source, "def do_unprotect(")


def test_popup_is_one_press_with_protect_and_close_and_no_tickbox():
    body = _body(_read("main.py"), "def _item_popup(")
    assert "ui.checkbox" not in body
    assert "Delete this from disk" not in _read("main.py")
    assert "view.REMOVE_LABEL" in body
    assert 'chrome.tip_button(\n                    "Protect"' in body
    assert '"Close", "Closes this window.' in body
    assert 'icon="close"' not in body
    assert "bm-detail" in body


def test_popup_shows_size_once_and_no_safe_badge():
    body = _body(_read("main.py"), "def _item_popup(")
    assert "size_gb" not in body
    assert 'view.can_remove(' in body and 'view.removable(item), admin, removed' in body


def test_popup_is_about_1080px_in_three_columns_and_stacks_on_a_phone():
    css = _read("chrome.py")
    assert "max-width:1080px !important" in css
    assert ".bm-detail{display:grid;grid-template-columns:" in css
    assert ".bm-detail{grid-template-columns:minmax(0,1fr);}" in css


def test_remove_button_is_short_and_its_tooltip_says_what_it_does():
    assert view.REMOVE_LABEL == "Remove"
    assert "Deletes" in view.remove_tooltip("tv", seerr=False)


# -- no fact twice ------------------------------------------------------------

def test_last_watched_line_says_how_long_ago_in_plain_words():
    tv = dict(view.evidence_facts("tv", {"last_watched": "2026-12-08",
                                         "days_since_watched": 21,
                                         "size_gb": 1.0}))
    assert tv["Last watched"] == "08/12/2026 (3 weeks ago)"
    movie = dict(view.evidence_facts("movie", {"last_watched": "2026-12-15",
                                               "days_since_watched": 14,
                                               "size_gb": 1.0}))
    assert movie["Last watched"] == "15/12/2026 (2 weeks ago)"


def test_last_watched_line_uses_days_under_two_weeks():
    for days, words in ((0, "today"), (1, "1 day ago"), (13, "13 days ago")):
        facts = dict(view.evidence_facts("tv", {"last_watched": "2026-12-29",
                                                "days_since_watched": days,
                                                "size_gb": 1.0}))
        assert facts["Last watched"] == "29/12/2026 (%s)" % words


def test_no_quiet_period_condition_is_left():
    for kind in ("tv", "movie"):
        texts = [t for _, t in view.condition_lines(
            kind, {"safe": True, "days_since_watched": 3})]
        assert not [t for t in texts if "quiet" in t.lower()]


def test_a_missing_watch_date_is_not_invented():
    facts = dict(view.evidence_facts("tv", {"safe": True, "size_gb": 1.0}))
    assert "Last watched" not in facts


def test_failing_lines_say_each_count_in_short_words():
    item = {"safe": False,
            "reasons": [
                "sam never watched 10 episode(s) on disk: S01E01 ...",
                "1 aired episode(s) never downloaded: S01E11",
                "1 episode(s) not yet aired"]}
    texts = [t for _, t in view.condition_lines("tv", item)]
    assert texts == [
        "10 episodes never watched",
        "1 aired episode not downloaded",
        "1 episode not yet aired"]


def test_episode_ranges_passes_odd_labels_through():
    assert view.episode_ranges(["S01E01", "special", "S01E02"]) == (
        "S01E01, special, S01E02")


def test_detail_rows_never_repeat_a_condition():
    item = {"status": "ended", "watcher_matched": "sam",
            "last_watched": "2026-01-10", "days_since_watched": 12,
            "episodes_on_disk": 8, "episodes_watched": 8, "size_gb": 3.0,
            "unwatched_on_disk": [], "missing_episodes": [],
            "upcoming_episodes": [], "safe": True}
    labels = [label for label, _ in view.evidence_facts("tv", item)]
    assert labels == ["Watcher", "Last watched", "Episodes", "Size"]
    values = dict(view.evidence_facts("tv", item))
    assert values["Episodes"] == "8 on disk, 8 watched"
    movie = [label for label, _ in view.evidence_facts("movie", item)]
    assert movie == ["Watcher", "Last watched", "Size"]


# -- external ids ------------------------------------------------------------

def _strip_external(store, kind, item):
    store.load_cached_scan()
    section = store.last_scan["tv" if kind == "tv" else "movies"]
    for row in section["safe"] + section["blocked"]:
        if row["id"] == item["id"]:
            row.pop("tvdb_id", None)
            row.pop("tmdb_id", None)


@pytest.mark.parametrize("kind,field,external", [
    ("tv", "tvdbId", "tvdb_id"), ("movie", "tmdbId", "tmdb_id")])
def test_protect_reads_a_missing_external_id_live(seeded, kind, field,
                                                  external):
    store, services, _ = seeded
    item = dict(_first(store, kind))
    _strip_external(store, kind, item)
    store.protect_item(kind, item)
    assert store.protected_entries()[0][field] == item[external]
    assert "DELETE" not in [r["method"] for r in services.recorded]


@pytest.mark.parametrize("live", [
    None, {"title": "@same"}, {"title": "@other", "tvdbId": 5},
    reclaim.ReclaimError("down")])
def test_protect_refuses_when_the_external_id_cannot_be_read(
        seeded, monkeypatch, live):
    store, _, _ = seeded
    item = _first(store, "tv")
    _strip_external(store, "tv", item)

    def fetch(*_):
        if isinstance(live, Exception):
            raise live
        if live is None:
            return None
        return dict(live, title=item["title"] if live["title"] == "@same"
                    else "Another")

    monkeypatch.setattr(reclaim, "_fetch_single", fetch)
    with pytest.raises(protect.ProtectedFileError, match="Scan again"):
        store.protect_item("tv", item)
    assert store.protected_entries() == []


def test_a_scan_backfills_missing_external_ids(seeded):
    store, _, _ = seeded
    items = {kind: _first(store, kind) for kind in ("tv", "movie")}
    for kind, item in items.items():
        protect.add(store.protected_path(), kind, item["id"], item["title"])
    store.run_scan()
    entries = {e["kind"]: e for e in store.protected_entries()}
    assert entries["tv"]["tvdbId"] == items["tv"]["tvdb_id"]
    assert entries["movie"]["tmdbId"] == items["movie"]["tmdb_id"]


def test_backfill_skips_a_reused_service_id(tmp_path):
    path = str(tmp_path / "p.json")
    protect.add(path, "tv", 3, "Alpha")
    protect.backfill(path, "tv", [{"id": 3, "title": "Beta", "tvdbId": 9}])
    assert protect.load(path)[0]["tvdbId"] is None
    protect.backfill(path, "tv", [{"id": 3, "title": "Alpha", "tvdbId": 9}])
    assert protect.load(path)[0]["tvdbId"] == 9


# -- broken config -----------------------------------------------------------

def test_a_broken_config_refuses_protect_and_unprotect(seeded, monkeypatch):
    from gui.data import Data

    store, _, tmp_path = seeded
    item = _first(store, "tv")
    default = tmp_path / "default-protected.json"
    monkeypatch.setattr(protect, "DEFAULT_PATH", str(default))
    bad = tmp_path / "bad-config.json"
    bad.write_text("not json", encoding="utf-8")
    broken = Data(config_path=str(bad))
    with pytest.raises(protect.ProtectedFileError, match="config"):
        broken.protect_item("tv", item)
    assert not default.exists()
    protect.add(str(default), "tv", item["id"], item["title"])
    with pytest.raises(protect.ProtectedFileError, match="config"):
        broken.unprotect_item("tv", item["id"])
    assert len(protect.load(str(default))) == 1


# -- the popup keeps its arr link once a title is protected ------------------

@pytest.mark.parametrize("kind,key", [("tv", "title_slug"), ("movie", "tmdb_id")])
def test_protected_title_still_has_its_link_id(seeded, kind, key):
    store, _, _ = seeded
    store.run_scan()
    item = _first(store, kind)
    store.protect_item(kind, item)
    assert item["id"] not in _ids(store, kind)
    row = {"kind": kind, "id": item["id"], "title": item["title"]}
    assert store.link_item(row)[key] == item[key]
    # not in any scan (protected before the last one): ask the arr app
    store.last_scan = {"tv": {"safe": [], "blocked": []},
                       "movies": {"safe": [], "blocked": []}}
    assert store.link_item(row)[key] == item[key]
    # an id that now belongs to another title is never linked
    assert key not in store.link_item(dict(row, title="Something Else"))
