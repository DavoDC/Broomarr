"""Second opinion on every item Broomarr calls safe to delete. Read-only.

    python scripts/audit_safe.py

Evaluates the live library exactly as a Scan does, then re-checks each SAFE
item from the raw Sonarr/Radarr/Tautulli answers WITHOUT calling verdict(),
so a mistake in the decision engine cannot agree with itself. It also
reports two things a scan does not look at: whether the watch history really
belongs to this title (by tvdb/tmdb/imdb id, not by name), and which
unwatched specials a delete would take with it. GET requests only. The
report names real titles, so it goes to gitignored captures/.
"""
import datetime
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import broomarr  # noqa: E402
import dry_run_report  # noqa: E402


def _aired(episode, now):
    stamp = episode.get("airDateUtc")
    if not stamp:
        return None
    when = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return when if when <= now else None


def _identity(lib, keys, ids):
    """'confirmed' when every rating key's guids include one of `ids`."""
    verdicts = set()
    for key in keys:
        found = lib._guid_ids(int(key)) if key not in (None, "") else None
        if not found:
            verdicts.add("unknown")
        else:
            verdicts.add("confirmed" if ids & found else "DIFFERENT TITLE")
    for worst in ("DIFFERENT TITLE", "unknown"):
        if worst in verdicts:
            return worst
    return "confirmed" if verdicts else "unknown"


def audit_show(lib, item):
    """(problems, notes) for one safe TV item, from raw data."""
    problems, notes = [], []
    series = lib.sonarr("/api/v3/series/%s" % item["id"])
    episodes = lib.sonarr("/api/v3/episode?seriesId=%s" % item["id"])
    title = series["title"].strip().lower()
    who = item["watcher_matched"]
    rows = [r for r in lib.tautulli("get_history", media_type="episode",
                                    length=50000)["data"]
            if (r.get("grandparent_title") or "").strip().lower() == title
            and r.get("friendly_name") == who
            and (r.get("watched_status") or 0) >= 1]
    watched = {}
    for r in rows:
        key = (broomarr._to_int(r.get("parent_media_index")),
               broomarr._to_int(r.get("media_index")))
        watched[key] = max(watched.get(key, 0), r.get("stopped") or 0)

    if series.get("ended") is not True or series.get("status") != "ended":
        problems.append("Sonarr says ended=%r status=%r"
                        % (series.get("ended"), series.get("status")))
    if series.get("nextAiring"):
        problems.append("Sonarr lists a next airing: %s" % series["nextAiring"])

    specials = 0
    for e in episodes:
        key = (e.get("seasonNumber"), e.get("episodeNumber"))
        label = "S%02dE%02d" % key
        if key[0] == 0:
            specials += bool(e.get("hasFile")) and key not in watched
            continue
        aired = _aired(e, lib.now())
        if aired is None:
            problems.append("%s has not aired" % label)
        elif not e.get("hasFile"):
            problems.append("%s aired but is not on disk" % label)
        elif key not in watched:
            problems.append("%s on disk, never watched by %s" % (label, who))
        elif watched[key] < aired.timestamp():
            notes.append("%s watched before its air date" % label)
    if specials:
        notes.append("%d unwatched special(s) on disk will be deleted too"
                     % specials)

    ids = lib._series_ids(series)
    notes.append("history identity by id: %s" % _identity(
        lib, {r.get("grandparent_rating_key") for r in rows}, ids))
    return problems, notes


def audit_movie(movie_lib, lib, item):
    problems, notes = [], []
    movie = movie_lib.radarr("/api/v3/movie/%s" % item["id"])
    key = broomarr._movie_key(movie)
    who = item["watcher_matched"]
    rows = [r for r in movie_lib.tautulli(
        "get_history", media_type="movie", length=50000)["data"]
        if broomarr._movie_key(r) == key and r.get("friendly_name") == who
        and (r.get("watched_status") or 0) >= 1]
    if movie.get("status") != "released":
        problems.append("Radarr status %r" % movie.get("status"))
    if movie.get("hasFile") is not True:
        problems.append("no file on disk")
    if not rows:
        problems.append("no finished watch by %s" % who)
    ids = lib._series_ids(movie)
    notes.append("history identity by id: %s" % _identity(
        lib, {r.get("rating_key") for r in rows}, ids))
    return problems, notes


def main():
    cfg = broomarr.load_config()
    lib = broomarr.Library(cfg)
    movie_lib = (broomarr.MovieLibrary(cfg) if cfg.get("radarr_url")
                 else None)

    safe_tv = dry_run_report.evaluate(lib)[0]
    results = [("TV", item, audit_show(lib, item)) for item in safe_tv]
    if movie_lib is not None:
        index = movie_lib.movie_watch_index()
        for movie in movie_lib.movies():
            users = index.get(broomarr._movie_key(movie), {})
            if not movie_lib.verdict(movie, users)[0]:
                continue
            item = {"id": movie["id"], "title": movie["title"],
                    "watcher_matched": movie_lib.resolve_watcher(
                        users, movie_lib.watcher_for(movie))[0]}
            results.append(("Movie", item,
                            audit_movie(movie_lib, lib, item)))

    lines, counts = [], {}
    for kind, item, (problems, notes) in results:
        lines.append("%s | %s | %s" % (
            kind, item["title"], "DISAGREE" if problems else "agree"))
        for text in problems + notes:
            lines.append("    " + text)
        for tag in ([kind + " safe"] + (["disagree"] if problems else [])
                    + [n for n in notes if n.startswith("history identity")]
                    + ["with unwatched specials"
                       for n in notes if "special(s)" in n]
                    + ["watched before air date"
                       for n in notes if "before its air" in n][:1]):
            counts[tag] = counts.get(tag, 0) + 1

    os.makedirs(dry_run_report.REPORT_DIR, exist_ok=True)
    path = os.path.join(dry_run_report.REPORT_DIR, "audit-safe.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    for tag, count in sorted(counts.items()):
        print("%4d  %s" % (count, tag))
    print("report: %s" % path)
    return 1 if counts.get("disagree") else 0


if __name__ == "__main__":
    sys.exit(main())
