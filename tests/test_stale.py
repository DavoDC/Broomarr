"""stale_verdict(): the second removal list - titles nobody played, or barely
played, long ago. Every block case here was written before src/stale.py: this
verdict reaches a delete call, and here an absent history row is what makes a
title a candidate, so anything unclear must block.
"""

import datetime

import pytest

import broomarr
import reclaim
import stale

NOW = datetime.datetime(2026, 7, 26, tzinfo=datetime.timezone.utc)


def ago(days):
    return (NOW - datetime.timedelta(days=days)).timestamp()


def iso(days):
    return (NOW - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


CONFIG = {
    "sonarr_url": "http://sonarr", "sonarr_api_key": "x",
    "tautulli_url": "http://tautulli", "tautulli_api_key": "x",
    "radarr_url": "http://radarr", "radarr_api_key": "x",
    "watcher": "Watcher", "max_scan_age_days": 3, "max_items": 10,
    "max_bytes": 250_000_000_000,
}


def show(id=1, title="A Show", added=200, **extra):
    row = {"id": id, "title": title, "ended": True, "status": "ended",
           "tvdbId": 100 + id, "added": iso(added), "tags": [], "genres": [],
           "statistics": {"sizeOnDisk": 1000}}
    row.update(extra)
    return row


def film(id=1, title="A Film", added=200, year=2020, **extra):
    row = {"id": id, "title": title, "year": year, "status": "released",
           "hasFile": True, "sizeOnDisk": 1000, "tmdbId": 500 + id,
           "tags": [], "genres": [], "added": iso(added),
           "movieFile": {"dateAdded": iso(added)}}
    row.update(extra)
    return row


def play(show="Old Other", user="Guest", season=1, ep=1, days=400, key=None,
         status=1.0):
    return {"grandparent_title": show, "friendly_name": user,
            "watched_status": status, "parent_media_index": season,
            "media_index": ep, "stopped": ago(days),
            "grandparent_rating_key": key}


def film_play(title="Old Other", year=1990, user="Guest", days=400, key=None,
              status=1.0, play_duration=None, duration=None, percent=5):
    row = {"title": title, "year": year, "friendly_name": user,
           "watched_status": status, "stopped": ago(days), "rating_key": key,
           "percent_complete": percent}
    if play_duration is not None:
        row["play_duration"] = play_duration
    if duration is not None:
        row["duration"] = duration
    return row


class World:
    """One fake Sonarr, Radarr and Tautulli. The oldest-history row is there
    by default, so arrival dates fall inside the history."""

    def __init__(self, shows=(), films=(), plays=(), film_plays=(),
                 files=None, meta=None, oldest=True, tags=()):
        self.shows, self.films = list(shows), list(films)
        self.plays = list(plays) + ([play()] if oldest else [])
        self.film_plays = list(film_plays) + ([film_play()] if oldest else [])
        self.files = files if files is not None else {
            s["id"]: [{"dateAdded": s.get("added")}] for s in self.shows}
        self.meta = meta or {}
        self.tags = list(tags)
        self.truncated = False
        self.removed = set()

    def fetch(self, url, headers=None):
        if url.startswith("http://tautulli"):
            if "cmd=get_metadata" in url:
                key = url.split("rating_key=")[1].split("&")[0]
                return {"response": {"data": self.meta.get(key, {})}}
            rows = (self.plays if "media_type=episode" in url
                    else self.film_plays)
            if not isinstance(rows, list):
                return {"response": {"data": rows}}
            total = len(rows) + (5 if self.truncated else 0)
            return {"response": {"data": {"data": rows,
                                          "recordsFiltered": total}}}
        if url.endswith("/api/v3/tag"):
            return self.tags
        if "/api/v3/episodefile?seriesId=" in url:
            return self.files.get(int(url.rsplit("=", 1)[1]), [])
        for base, rows in (("http://sonarr/api/v3/series", self.shows),
                           ("http://radarr/api/v3/movie", self.films)):
            if url.startswith(base + "/"):
                wanted = int(url.split("?")[0].rsplit("/", 1)[1])
                if wanted in self.removed:
                    return None
                return next((r for r in rows if r["id"] == wanted), None)
            if url.startswith(base):
                return rows
        raise ValueError("unexpected url: %s" % url)

    def libs(self, **cfg):
        config = dict(CONFIG, **cfg)
        return (broomarr.Library(config, fetch=self.fetch, now=NOW),
                broomarr.MovieLibrary(config, fetch=self.fetch, now=NOW))


def judge_show(world, index=0, **cfg):
    lib, _ = world.libs(**cfg)
    ok, reasons, facts = stale.stale_verdict(
        lib, world.shows[index], stale.read_history(lib))
    assert ok == (not reasons)
    return ok, " | ".join(reasons), facts


def judge_film(world, index=0, **cfg):
    _, lib = world.libs(**cfg)
    ok, reasons, facts = stale.stale_verdict(
        lib, world.films[index], stale.read_history(lib))
    assert ok == (not reasons)
    return ok, " | ".join(reasons), facts


# -- candidates ---------------------------------------------------------------

def test_never_played_show_that_arrived_long_ago_is_a_candidate():
    ok, _, facts = judge_show(World([show()]))
    assert ok
    assert facts["last_played"] is None and facts["played_by"] == []
    assert facts["arrived"] == pytest.approx(ago(200))


@pytest.mark.parametrize("added,expected", [
    (200, "UNWATCHED LIST: yes"),
    (10, "UNWATCHED LIST: no - arrived less than 60 days ago"),
])
def test_the_explain_line_says_why_a_show_is_or_is_not_unwatched(added, expected):
    world = World(shows=[show(added=added)])
    lib, _ = world.libs()
    assert stale.explain_line(lib, world.shows[0]) == expected


def test_the_explain_line_names_who_played_what():
    world = World(shows=[show()], plays=[
        play(show="A Show", user="Sam", ep=e, days=100) for e in (1, 2)])
    lib, _ = world.libs()
    line = stale.explain_line(lib, world.shows[0])
    assert line.startswith("UNWATCHED LIST: no - 2 episodes have been played")
    assert "Sam: S01E01, S01E02" in line


def test_never_played_film_is_a_candidate():
    assert judge_film(World(films=[film()]))[0]


def test_one_episode_played_long_ago_is_a_candidate():
    world = World([show()], plays=[play("A Show", days=91),
                                   play("A Show", "Watcher", days=120)])
    ok, _, facts = judge_show(world)
    assert ok
    assert facts["last_played"] == pytest.approx(ago(91))
    assert facts["played_by"] == ["Guest", "Watcher"]


def test_a_history_under_another_show_does_not_count():
    world = World([show()], plays=[play("Else", key="9")],
                  meta={"9": {"guids": ["tvdb://999"]}})
    assert judge_show(world)[0]


# -- TV blocks ----------------------------------------------------------------

@pytest.mark.parametrize("plays", [
    [play("A Show", days=89)],
    [play("A Show", ep=1), play("A Show", ep=2)],
    [play("A Show", ep=1), play("A Show", "Watcher", ep=2, status=0.1)],
    [play("A Show", season=None)],
    [dict(play("A Show"), stopped=None)],
], ids=["recent", "two episodes", "partial counts", "unknown episode",
        "undated play"])
def test_played_show_blocks(plays):
    assert not judge_show(World([show()], plays=plays))[0]


def test_arrived_too_recently_blocks():
    assert not judge_show(World([show(added=59)]))[0]


def test_the_newest_episode_file_is_the_arrival():
    world = World([show()], files={1: [{"dateAdded": iso(200)},
                                       {"dateAdded": iso(10)}]})
    assert not judge_show(world)[0]


def test_the_series_added_date_is_the_arrival_when_later():
    world = World([show(added=10)], files={1: [{"dateAdded": iso(200)}]})
    assert not judge_show(world)[0]


def test_arrival_before_history_began_blocks():
    ok, why, _ = judge_show(World([show(added=500)]))
    assert not ok and "history" in why


def test_a_newer_file_does_not_hide_that_a_show_predates_history():
    world = World([show(added=500)], files={1: [{"dateAdded": iso(200)}]})
    ok, why, _ = judge_show(world)
    assert not ok and "history" in why


@pytest.mark.parametrize("added", [iso(500), None], ids=["older", "undated"])
def test_an_upgraded_film_that_may_predate_history_blocks(added):
    assert not judge_film(World(films=[film(added=200) | {"added": added}]))[0]


@pytest.mark.parametrize("files", [
    None, {"message": "no"}, [], [{}], [{"dateAdded": "soon"}], ["x"],
    [{"dateAdded": iso(200)}, {"dateAdded": None}],
], ids=["none", "not a list", "no files", "no date", "bad date",
        "bad row", "one undated"])
def test_unreadable_or_absent_files_block(files):
    assert not judge_show(World([show()], files={1: files}))[0]


def test_unreadable_series_added_blocks():
    world = World([dict(show(), added=None)],
                  files={1: [{"dateAdded": iso(200)}]})
    assert not judge_show(world)[0]


@pytest.mark.parametrize("rows", [None, "x", {"data": None}, {"data": []},
                                  {"data": ["x"]}],
                         ids=["none", "text", "no list", "empty", "bad row"])
def test_unreadable_history_raises(rows):
    world = World([show()])
    world.plays = rows
    lib, _ = world.libs()
    with pytest.raises(broomarr.UnreadableFacts):
        stale.read_history(lib)


def test_truncated_history_raises():
    world = World([show()])
    world.truncated = True
    with pytest.raises(broomarr.UnreadableFacts):
        stale.read_history(world.libs()[0])


def test_keep_tag_blocks():
    world = World([show(tags=[1])], tags=[{"id": 1, "label": "keep"}])
    assert not judge_show(world)[0]
    world = World(films=[film(tags=[1])], tags=[{"id": 1, "label": "keep"}])
    assert not judge_film(world)[0]


@pytest.mark.parametrize("cfg", [
    {"protected_titles": ["A Show", "A Film"]},
    {"protected_categories": ["Anime"]},
], ids=["title", "genre"])
def test_protected_config_blocks(cfg):
    assert not judge_show(World([show(genres=["Anime"])]), **cfg)[0]
    assert not judge_film(World(films=[film(genres=["Anime"])]), **cfg)[0]


def test_same_title_ambiguity_blocks():
    world = World([show(1), show(2)], plays=[play("A Show", key="7")])
    ok, why, _ = judge_show(world)
    assert not ok and "share the title" in why


@pytest.mark.parametrize("name", ["A Show (2019)", "A  Show!", "a show"])
def test_a_differently_written_title_still_counts_as_played(name):
    world = World([show()], plays=[play(name, ep=1), play(name, ep=2)])
    assert not judge_show(world)[0]


def test_an_alternate_title_still_counts_as_played():
    world = World([show(alternateTitles=[{"title": "Une Serie"}])],
                  plays=[play("Une Serie", days=10)])
    assert not judge_show(world)[0]


def test_an_id_match_under_another_title_counts_as_played():
    world = World([show()], plays=[play("Different", key="9", days=10)],
                  meta={"9": {"guids": ["tvdb://101"]}})
    assert not judge_show(world)[0]


# -- movie blocks ---------------------------------------------------------------

@pytest.mark.parametrize("row", [
    film_play("A Film", 2020),
    film_play("A Film", 2021),
    film_play("A Film", None),
    film_play("A Film (2020)", 2020),
    dict(film_play("A Film", 2020), stopped=None),
], ids=["watched", "year off by one", "no year", "suffix", "undated"])
def test_a_watched_or_unclear_film_play_blocks(row):
    assert not judge_film(World(films=[film()], film_plays=[row]))[0]


def test_an_id_match_blocks_a_film():
    world = World(films=[film()], film_plays=[film_play("Autre", 2001,
                                                        key="4")],
                  meta={"4": {"guids": ["tmdb://501"]}})
    assert not judge_film(world)[0]


# -- films played briefly -----------------------------------------------------

def test_the_short_play_limit_is_fifteen_minutes():
    assert stale.SHORT_PLAY_SECONDS == 900


def test_a_film_abandoned_after_a_few_minutes_is_a_candidate():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, status=0.1, play_duration=300)])
    ok, _, facts = judge_film(world)
    assert ok
    assert facts["last_played"] == ago(400)
    assert facts["played_by"] == ["Guest"]


@pytest.mark.parametrize("seconds,stale_now", [(899, True), (900, False),
                                               (1200, False)])
def test_a_film_under_900_seconds_is_stale_and_900_blocks(seconds, stale_now):
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, status=0.1, play_duration=seconds)])
    assert judge_film(world)[0] == stale_now


def test_a_short_play_counts_duration_when_play_duration_is_absent():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, status=0.1, duration=300)])
    assert judge_film(world)[0]


def test_a_film_watched_to_the_end_blocks_even_when_short():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, status=1.0, play_duration=300)])
    assert not judge_film(world)[0]


@pytest.mark.parametrize("days,stale_now", [(89, False), (90, True)])
def test_a_short_play_is_stale_only_once_barely_days_old(days, stale_now):
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, days=days, status=0.1, play_duration=300)])
    assert judge_film(world)[0] == stale_now


def test_a_recent_short_play_blocks_even_beside_an_old_one():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, days=400, status=0.1, play_duration=300),
        film_play("A Film", 2020, days=30, status=0.1, play_duration=300)])
    assert not judge_film(world)[0]


@pytest.mark.parametrize("row", [
    film_play("A Film", 2020, status=0.1),
    film_play("A Film", 2020, status=0.1, play_duration="300"),
    film_play("A Film", 2020, status=0.1, play_duration=True),
    film_play("A Film", 2020, status=0.1, play_duration=-5),
    dict(film_play("A Film", 2020, play_duration=300), watched_status=None),
    dict(film_play("A Film", 2020, play_duration=300), watched_status="0.1"),
    {k: v for k, v in film_play("A Film", 2020, play_duration=300).items()
     if k != "watched_status"},
    dict(film_play("A Film", 2020, status=0.1, play_duration=300),
         stopped=None),
], ids=["no duration", "text duration", "bool duration", "negative duration",
        "null status", "text status", "no status", "no date"])
def test_unknown_facts_about_a_short_play_block(row):
    assert not judge_film(World(films=[film()], film_plays=[row]))[0]


def test_two_short_plays_that_add_up_to_fifteen_minutes_block():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, days=400, status=0.1, play_duration=500),
        film_play("A Film", 2020, days=300, status=0.1, play_duration=400)])
    assert not judge_film(world)[0]


def test_two_short_plays_under_fifteen_minutes_together_are_stale():
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, days=400, user="A", status=0.1,
                  play_duration=400),
        film_play("A Film", 2020, days=300, user="B", status=0.1,
                  play_duration=390)])
    ok, _, facts = judge_film(world)
    assert ok
    assert facts["played_by"] == ["A", "B"]
    assert facts["last_played"] == ago(300)


@pytest.mark.parametrize("seconds,stale_now", [(300, True), (900, False)])
def test_an_id_matched_short_play_obeys_the_same_rule(seconds, stale_now):
    world = World(films=[film()], film_plays=[
        film_play("Autre", 2001, status=0.1, play_duration=seconds, key="4")],
        meta={"4": {"guids": ["tmdb://501"]}})
    assert judge_film(world)[0] == stale_now


@pytest.mark.parametrize("change", [
    {"hasFile": False}, {"movieFile": None}, {"movieFile": {}},
    {"movieFile": {"dateAdded": "x"}}, {"year": None},
], ids=["no file", "no movieFile", "no date", "bad date", "no year"])
def test_unreadable_film_facts_block(change):
    assert not judge_film(World(films=[dict(film(), **change)]))[0]


def test_film_arrival_rules():
    assert not judge_film(World(films=[film(added=59)]))[0]
    assert not judge_film(World(films=[film(added=500)]))[0]


def test_duplicate_films_block():
    assert not judge_film(World(films=[film(1), film(2)]))[0]


# -- config -------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, "10", 0, -5, True, 1.5, []])
def test_a_bad_day_setting_falls_back_to_the_default(bad):
    assert stale.days({"stale_never_days": bad}, "stale_never_days") == 60
    assert stale.days({"stale_barely_days": bad}, "stale_barely_days") == 90


def test_a_good_day_setting_is_used():
    assert judge_show(World([show(added=40)]), stale_never_days=30)[0]
    world = World([show()], plays=[play("A Show", days=40)])
    assert judge_show(world, stale_barely_days=30)[0]


# -- the list -----------------------------------------------------------------

def test_a_scan_does_not_reread_the_show_list_per_show():
    world = World([show(1, "One Show"), show(2, "Two Show"),
                   show(3, "Red Show")])
    lib, _ = world.libs()
    reads = []
    inner = lib.series
    lib.series = lambda: reads.append(1) or inner()
    assert len(stale.scan_list(lib, inner())) == 3
    assert not reads


def test_a_scan_matches_each_play_against_the_films_once(monkeypatch):
    films = [film(i, "Film %s" % "abcdefgh"[i]) for i in range(8)]
    plays = [film_play("Gone %d" % i, key=str(i)) for i in range(20)]
    _, lib = World(films=films, film_plays=plays).libs()
    compared = []
    inner = stale._same_film
    monkeypatch.setattr(stale, "_same_film",
                        lambda *a: compared.append(1) or inner(*a))
    stale.scan_list(lib, lib.movies())
    # every play against every film once to find the unclaimed, then each
    # film against the plays
    assert len(compared) <= 2 * len(films) * (len(plays) + 1)


def test_scan_lists_candidates_and_skips_safe_ids():
    world = World([show(1), show(2, "B Show")], [film()])
    out = stale.scan(*world.libs(), skip={"tv": {2}, "movie": set()})
    assert [i["id"] for i in out["tv"]] == [1]
    item = out["tv"][0]
    assert item["verdict_kind"] == "stale" and item["safe"] is False
    assert item["arrived"] == datetime.datetime.fromtimestamp(
        ago(200)).strftime("%Y-%m-%d")
    assert item["last_watched"] is None and item["played_by"] == []
    assert [i["id"] for i in out["movies"]] == [1]


# -- reclaim re-verifies with the matching verdict -----------------------------

def run(world, tmp_path, evidence, kind="tv"):
    lib, movie_lib = world.libs()
    queue = reclaim.Queue(str(tmp_path / "queue.json"),
                          str(tmp_path / "history.json"), now=NOW)
    title = "A Show" if kind == "tv" else "A Film"
    item_id = queue.flag(kind, 1, title, 1000,
                         dict(evidence, scanned_at=NOW.timestamp()))
    calls = []

    def request(url, method, headers=None, payload=None):
        calls.append(method)
        world.removed.add(1)

    reclaim.execute(lib, movie_lib, queue, [item_id], lib.cfg,
                    request=request)
    return queue.items[item_id], calls


STALE = {"verdict_kind": "stale"}


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_execute_removes_a_title_that_is_still_stale(tmp_path, kind):
    world = World([show()], [film()])
    record, calls = run(world, tmp_path, STALE, kind)
    assert record["state"] == "REMOVED" and calls == ["DELETE"]


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_execute_skips_a_title_played_since_the_scan(tmp_path, kind):
    world = World([show()], [film()],
                  plays=[play("A Show", days=1)],
                  film_plays=[film_play("A Film", 2020, days=1)])
    record, calls = run(world, tmp_path, STALE, kind)
    assert record["state"] == "PENDING" and calls == []
    assert record["reason"]


def test_execute_skips_when_history_cannot_be_read(tmp_path):
    world = World([show()])
    world.plays = None
    record, calls = run(world, tmp_path, STALE)
    assert record["state"] == "PENDING" and calls == []


@pytest.mark.parametrize("evidence", [{}, {"verdict_kind": "other"}],
                         ids=["safe list item", "unknown kind"])
def test_execute_never_applies_the_stale_rules_unasked(tmp_path, evidence):
    record, calls = run(World([show()]), tmp_path, evidence)
    assert record["state"] == "PENDING" and calls == []



@pytest.mark.parametrize("percent,stale_now", [(0, True), (14, True),
                                               (15, False), (70, False),
                                               (None, False), ("5", False)])
def test_a_short_play_far_into_a_film_blocks(percent, stale_now):
    # Little recorded time but far into the film: likely watched elsewhere.
    world = World(films=[film()], film_plays=[
        film_play("A Film", 2020, status=0.1, play_duration=30,
                  percent=percent)])
    assert judge_film(world)[0] == stale_now
