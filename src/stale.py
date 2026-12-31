"""The second removal list: titles the safe list never shows because nobody
watched them. Read-only, like broomarr.py.

A TV show is stale when nobody ever played it and it arrived 60+ days ago, or
when at most one episode was ever played and that was 90+ days ago. A movie is
stale when it arrived 60+ days ago and either nobody ever played it, or every
play of it stopped in the first 15%, the plays add up to under 15 minutes
(900 seconds) and the latest play was 90+ days ago.

Here an ABSENT history row is what makes a title a candidate, so the join is
deliberately wide: any play by anyone, under the same or a similarly written
title, an alternate title or a matching id, counts against it, except a short
abandoned film play as described above. Anything unclear blocks.
"""

import collections
import datetime
from concurrent.futures import ThreadPoolExecutor
import functools
import re

import broomarr

DEFAULT_DAYS = {"stale_never_days": 60, "stale_barely_days": 90}
UNKNOWN_EPISODE = ("unknown",)  # a play whose episode cannot be identified
UNDATED = ("undated",)          # a play with no date
HISTORY_ROWS = 50000
SHORT_PLAY_SECONDS = 900  # a film's plays in total, under a full watch
SHORT_PLAY_PERCENT = 15   # every play of it stopped before this far in

Play = collections.namedtuple(
    "Play", "title rating_key user year when status seconds percent episode")
History = collections.namedtuple("History", "index plays oldest")


def days(cfg, key):
    """A whole number of days of 1 or more, else the default."""
    value = cfg.get(key)
    if type(value) is int and value >= 1:
        return value
    return DEFAULT_DAYS[key]


@functools.lru_cache(maxsize=None)
def normal_title(title):
    """One spelling for titles Sonarr, Radarr and Plex write differently."""
    raw = (title or "").strip().lower()
    text = re.sub(r"\s*\([^()]*\)$", "", raw).replace("&", " and ")
    words = "".join(c if c.isalnum() else " " for c in text).split()
    if words[:1] == ["the"]:
        words = words[1:]
    return "".join(words) or raw


def _names(record):
    others = record.get("alternateTitles") or []
    titles = [record.get("title"), record.get("originalTitle")]
    titles += [o.get("title") for o in others if isinstance(o, dict)]
    return {normal_title(t) for t in titles if t}


def _stamp(row):
    for key in ("stopped", "started"):
        value = row.get(key)
        if type(value) in (int, float) and value > 0:
            return value
    return None


def _length(row):
    """Seconds actually played: play_duration, else duration. None if absent."""
    value = row.get("play_duration")
    return row.get("duration") if value is None else value


def _number(value):
    """The value as a number of zero or more, else None. Text and bools are
    not numbers here."""
    if type(value) in (int, float) and value == value and value >= 0:
        return value
    return None


def read_history(lib):
    """Every play Tautulli has for this kind of title, partial ones included.
    Raises UnreadableFacts unless the whole history came back: a missing row
    would read as "never played"."""
    tv = lib.KIND == "tv"
    data = lib.tautulli("get_history", media_type="episode" if tv else "movie",
                        length=HISTORY_ROWS)
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise broomarr.UnreadableFacts("Tautulli returned no watch history")
    total = data.get("recordsFiltered")
    if len(rows) >= HISTORY_ROWS or (type(total) is int and total > len(rows)):
        raise broomarr.UnreadableFacts(
            "Tautulli history is longer than one read - cannot claim a title "
            "was never played")
    index, plays, stamps = broomarr.WatchIndex(), [], []
    for row in rows:
        if not isinstance(row, dict):
            raise broomarr.UnreadableFacts(
                "Tautulli returned an unreadable history row")
        when = _stamp(row)
        if when:
            stamps.append(when)
        title = row.get("grandparent_title" if tv else "title")
        title = str(title or "").strip().lower()
        if not title:
            continue
        user = row.get("friendly_name") or "unknown user"
        rating_key = row.get("grandparent_rating_key" if tv else "rating_key")
        mark = None
        if tv:
            season = broomarr._to_int(row.get("parent_media_index"))
            episode = broomarr._to_int(row.get("media_index"))
            mark = (UNKNOWN_EPISODE if season is None or episode is None
                    else (season, episode))
        plays.append(Play(title, rating_key, user,
                          broomarr._to_int(row.get("year")), when,
                          row.get("watched_status"), _length(row),
                          row.get("percent_complete"), mark))
        if not tv:
            continue
        for users in (index.setdefault(title, {}),
                      index.by_key.setdefault(title, {}).setdefault(
                          rating_key, {})):
            entry = users.setdefault(user,
                                     {"eps": set(), "last": 0, "when": {}})
            entry["eps"].add(mark)
            if when:
                entry["last"] = max(entry["last"], when)
            else:
                entry["eps"].add(UNDATED)
    if not stamps:
        raise broomarr.UnreadableFacts("Tautulli history carries no dates")
    return History(index, plays, min(stamps))


def _date(value):
    """Epoch of a Sonarr or Radarr timestamp, or None."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\.\d+", "", value.replace("Z", "+00:00"))
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.timestamp()


def _ids_match(lib, record, rating_key):
    ids = broomarr.Library._series_ids(record)
    found = broomarr.Library._guid_ids(lib, rating_key) if ids else None
    return bool(found and ids & found)


def _show_plays(lib, series, history, all_series):
    """([plays of this show by anyone], None) or (None, why it is unclear)."""
    users = lib.users_for(series, history.index, all_series)
    if isinstance(users, broomarr.BlockedJoin):
        return None, users.reason
    found = [(name, data) for name, data in users.items()]
    exact = str(series.get("title") or "").lower()
    names = _names(series)
    claimed = set().union(*[_names(s) for s in all_series])
    for title, by_key in history.index.by_key.items():
        for rating_key, others in by_key.items():
            similar = title != exact and normal_title(title) in names
            if similar or (normal_title(title) not in claimed
                           and _ids_match(lib, series, rating_key)):
                found.extend(others.items())
    return found, None


def _show_arrival(lib, series):
    """(arrival epoch, None) or (None, why): the later of the date the show
    was added and its newest episode file."""
    files = lib.sonarr("/api/v3/episodefile?seriesId=%s" % series["id"])
    if not isinstance(files, list):
        return None, "could not read the episode files from Sonarr"
    if not files:
        return None, "no files on disk"
    stamps = [_date(f.get("dateAdded")) if isinstance(f, dict) else None
              for f in files]
    stamps.append(_date(series.get("added")))
    if None in stamps:
        return None, "cannot tell when it arrived"
    return max(stamps), None


def _arrival_reason(record, arrived, history):
    """Checks the date the title was first added as well as its newest file:
    a later upgrade does not move a title inside the history."""
    added = _date(record.get("added"))
    if added is None:
        return "cannot tell when it arrived"
    if min(added, arrived) <= history.oldest:
        return ("it arrived before the watch history begins - cannot claim "
                "it was never watched")
    return None


def _judge_show(lib, series, history, all_series):
    why = lib.keep_reason(series) or lib.protected_reason(series)
    if why:
        return why, None
    found, why = _show_plays(
        lib, series, history,
        lib.series() if all_series is None else all_series)
    if why:
        return why, None
    episodes = set().union(*[data["eps"] for _, data in found])
    if UNDATED in episodes:
        return "a play of it has no date", None
    if UNKNOWN_EPISODE in episodes:
        return "a play of it names no episode", None
    if len(episodes) > 1:
        return "%d episodes have been played" % len(episodes), None
    last = max((data["last"] for _, data in found), default=None)
    now = lib.now().timestamp()
    barely = days(lib.cfg, "stale_barely_days")
    if last and now - last < barely * broomarr.SECONDS_PER_DAY:
        return "played in the last %d days" % barely, None
    arrived, why = _show_arrival(lib, series)
    why = why or _arrival_reason(series, arrived, history)
    never = days(lib.cfg, "stale_never_days")
    if not why and not last and (
            now - arrived < never * broomarr.SECONDS_PER_DAY):
        why = "arrived less than %d days ago" % never
    return why, {"arrived": arrived, "last_played": last,
                 "played_by": sorted({name for name, _ in found})}


def _same_film(movie, names, play):
    year = broomarr._to_int(movie.get("year"))
    return (normal_title(play.title) in names
            and (play.year is None or year is None
                 or abs(play.year - year) <= 1))


def _unclaimed(lib, movies, history):
    """The plays that match no movie by title, the only ones worth an id
    lookup. Built once per movie list and history, not once per movie."""
    built = lib.__dict__.get("_unclaimed_plays")
    if built and built[0] is movies and built[1] is history:
        return built[2]
    known = [(m, _names(m)) for m in movies]
    plays = [p for p in history.plays
             if not any(_same_film(m, n, p) for m, n in known)]
    lib.__dict__["_unclaimed_plays"] = (movies, history, plays)
    return plays


def _judge_film(lib, movie, history, _all_series=None):
    movies = lib.movies()
    live = next((m for m in movies if m.get("id") == movie.get("id")), None)
    if live is None:
        return "could not find this movie in Radarr's current list", None
    for candidate in (movie, live):
        why = lib.keep_reason(candidate) or lib.protected_reason(candidate)
        if why:
            return why, None
    key = broomarr._movie_key(live)
    if key is None:
        return "Radarr has no usable title and year for it", None
    if key in lib._duplicate_keys():
        return ("another movie in Radarr shares this title and year - cannot "
                "tell them apart"), None
    names = _names(live)
    plays = [p for p in history.plays if _same_film(live, names, p)]
    plays += [p for p in _unclaimed(lib, movies, history)
              if _ids_match(lib, live, p.rating_key)]
    if plays:
        why = _short_plays_reason(plays, lib)
        if why:
            return why, None
    if live.get("hasFile") is not True:
        return "no file on disk", None
    arrived = _date((live.get("movieFile") or {}).get("dateAdded"))
    if arrived is None:
        return "cannot tell when it arrived", None
    why = _arrival_reason(live, arrived, history)
    never = days(lib.cfg, "stale_never_days")
    if not why and lib.now().timestamp() - arrived < (
            never * broomarr.SECONDS_PER_DAY):
        why = "arrived less than %d days ago" % never
    last = max((p.when for p in plays), default=None)
    return why, {"arrived": arrived, "last_played": last,
                 "played_by": sorted({p.user for p in plays})}


def _short_plays_reason(plays, lib):
    """Why a film's plays still block, or None when they are all short
    abandoned tries: each stopped short of a full watch, under 15 minutes in
    all, and the latest at least stale_barely_days old. Unknown facts block."""
    seconds = 0
    for play in plays:
        status = _number(play.status)
        if status is None:
            return "a play of it has no watch status"
        if status >= 1:
            return "%s has watched it" % play.user
        length = _number(play.seconds)
        if length is None:
            return "a play of it has no length"
        percent = _number(play.percent)
        if percent is None:
            return "a play of it has no progress"
        if percent >= SHORT_PLAY_PERCENT:
            return "%s got %d%% into it" % (play.user, percent)
        if play.when is None:
            return "a play of it has no date"
        seconds += length
    if seconds >= SHORT_PLAY_SECONDS:
        return "played for %d minutes in total" % (seconds // 60)
    last = max(p.when for p in plays)
    barely = days(lib.cfg, "stale_barely_days")
    if lib.now().timestamp() - last < barely * broomarr.SECONDS_PER_DAY:
        return "played in the last %d days" % barely
    return None


def stale_verdict(lib, record, history, all_series=None):
    """Is this Sonarr series (lib is a Library) or Radarr movie (a
    MovieLibrary) stale? Returns (stale, [why not], facts). Any read that
    fails blocks. `all_series` is for a scan that has just read the list; a
    removal leaves it out and reads it live."""
    judge = _judge_show if lib.KIND == "tv" else _judge_film
    try:
        why, facts = judge(lib, record, history, all_series)
    except Exception as exc:
        return False, ["could not read the facts: %s" % exc], None
    return not why, [why] if why else [], facts


def explain_line(lib, record):
    """One line for the command line's explanation of a title."""
    try:
        history = read_history(lib)
    except Exception as exc:
        return "UNWATCHED LIST: no - could not read the facts: %s" % exc
    ok, reasons, _ = stale_verdict(lib, record, history)
    if ok:
        return "UNWATCHED LIST: yes"
    line = "UNWATCHED LIST: no - " + reasons[0]
    if lib.KIND == "tv":
        found, _ = _show_plays(lib, record, history, lib.series())
        for user, data in found or []:
            eps = sorted(e for e in data["eps"] if isinstance(e, tuple))
            line += "\n    %s: %s (last %s)" % (
                user, ", ".join("S%02dE%02d" % e for e in eps[:6]),
                _day(data["last"]) or "unknown")
    return line


def _day(epoch):
    if not epoch:
        return None
    return datetime.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d")


def _item(kind, record, facts):
    tv = kind == "tv"
    size = ((record.get("statistics") or {}).get("sizeOnDisk", 0) if tv
            else record.get("sizeOnDisk", 0))
    item = {"id": record.get("id"), "title": record.get("title"),
            "size_gb": size / 1e9, "size_bytes": size, "safe": False,
            "verdict_kind": "stale", "reasons": [],
            "status": record.get("status"),
            "arrived": _day(facts["arrived"]),
            "last_watched": _day(facts["last_played"]),
            "played_by": facts["played_by"]}
    if tv:
        item.update(tvdb_id=record.get("tvdbId"),
                    title_slug=record.get("titleSlug"))
    else:
        item.update(tmdb_id=record.get("tmdbId"), year=record.get("year"))
    return item


READS = 8


def scan_list(lib, records, skip=()):
    """The stale items among `records` (the whole library), biggest first.
    `skip` holds ids the safe list already shows. Raises if the history
    cannot be read."""
    history = read_history(lib)
    wanted = [r for r in records if r.get("id") not in skip]
    if lib.KIND == "movie" and wanted:
        _unclaimed(lib, lib.movies(), history)  # once, before the threads
    # Each title costs a request or two; overlapping them is most of the time.
    with ThreadPoolExecutor(READS) as pool:
        verdicts = list(pool.map(
            lambda r: stale_verdict(lib, r, history, records), wanted))
    out = [_item(lib.KIND, record, facts)
           for record, (ok, _, facts) in zip(wanted, verdicts) if ok]
    return sorted(out, key=lambda i: -i["size_gb"])


def scan(lib, movie_lib, skip):
    """{"tv": items, "movies": items or None, "errors": {name: why}}. A list
    that cannot be built is empty and says why; it never fails the scan."""
    out = {"tv": [], "movies": None, "errors": {}}
    for name, kind, client in (("tv", "tv", lib),
                               ("movies", "movie", movie_lib)):
        if client is None:
            continue
        try:
            records = client.series() if kind == "tv" else client.movies()
            out[name] = scan_list(client, records, skip.get(kind, ()))
        except Exception as exc:
            out[name] = []
            out["errors"][name] = str(exc)
    return out
