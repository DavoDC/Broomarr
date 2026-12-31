"""The Search tab's rows: every Sonarr series and Radarr movie whose title
contains the query, each with one status:

  protected  - protect list or keep tag; no removal from Search, ever
  watched    - on the last scan's Watched list (the existing popup path)
  unwatched  - on the last scan's Unwatched list (the existing popup path)
  not_listed - on neither list; the reason says why, and when files are on
               disk a manual item is offered (removable only with the
               "I watched this elsewhere" confirmation, see reclaim.py)

Read-only. Nothing here deletes; deletion stays in src/reclaim.py.
"""
import broomarr
import reclaim
import stale

SEARCH_LIMIT = 50


def _size_bytes(kind, record):
    if kind == "tv":
        return (record.get("statistics") or {}).get("sizeOnDisk", 0)
    return record.get("sizeOnDisk", 0)


def _has_files(kind, record):
    if kind == "tv":
        return ((record.get("statistics") or {}).get("episodeFileCount", 0)
                or 0) > 0
    return bool(record.get("hasFile"))


def _listed(scan, kind):
    """{service id: ("safe" | "stale", scan item)} for one library."""
    section = (scan or {}).get("tv" if kind == "tv" else "movies") or {}
    out = {}
    for which in ("safe", "stale"):
        for item in section.get(which, []):
            out[item["id"]] = (which, item)
    return out


def _label(episode):
    if episode is None:
        return ""
    if episode == stale.UNKNOWN_EPISODE:
        return "unknown episode"
    return "S%02dE%02d" % episode


def _players_view(kind, plays):
    """Who played it, for the confirmation popup: every user with any play,
    finished episodes (TV only), watched (film only), the unfinished plays as
    (label, furthest percent or None) and the last date as epoch seconds."""
    rows = []
    for user in sorted({p.user for p in plays}):
        mine = [p for p in plays if p.user == user]
        done = {p.episode for p in mine
                if (stale._number(p.status) or 0) >= 1}
        partial = {}
        for p in mine:
            if p.episode in done:
                continue
            seen = [x for x in (partial.get(p.episode),
                                stale._number(p.percent)) if x is not None]
            partial[p.episode] = max(seen) if seen else None
        rows.append({
            "user": user,
            "episodes": len(done) if kind == "tv" else None,
            "watched": None if kind == "tv" else bool(done),
            "partial": [(_label(e), partial[e])
                        for e in sorted(partial, key=repr)],
            "last": max((p.when or 0 for p in mine), default=0)})
    return rows


def _users(kind, lib, movie_lib, record, ctx):
    """Watch history for one title. The bulk Tautulli read happens once per
    search, and only when a title that needs it is found."""
    if kind == "tv":
        if ctx.get("index") is None:
            ctx["index"] = lib.watch_index()
        return lib.users_for(record, ctx["index"], ctx["series"])
    if ctx.get("index") is None:
        ctx["index"] = movie_lib.movie_watch_index()
    key = broomarr._movie_key(record)
    return ctx["index"].get(key, {}) if key is not None else {}


def _not_listed(kind, lib, movie_lib, record, ctx, row):
    client = lib if kind == "tv" else movie_lib
    try:
        users = _users(kind, lib, movie_lib, record, ctx)
    except Exception as exc:  # fail closed: any read error blocks
        row["reason"] = "watch history cannot be read: %s" % exc
        return row
    if isinstance(users, broomarr.BlockedJoin):
        row["reason"] = users.reason
        return row
    try:
        ok, reasons = client.verdict(record, users)
    except Exception as exc:  # fail closed
        row["reason"] = "could not be checked: %s" % exc
        return row
    row["reason"] = (reasons[0] if reasons else
                     "not on the last scan - rescan to refresh the lists")
    if not _has_files(kind, record):
        return row
    if "history_" + kind not in ctx:
        try:
            ctx["history_" + kind] = stale.read_history(client)
        except Exception:
            ctx["history_" + kind] = None  # manual_plays reads again and says why
    history = ctx["history_" + kind]
    plays, why = reclaim.manual_plays(
        client, record, ctx["series"] if kind == "tv" else movie_lib.movies(),
        read=(lambda: history) if history else None)
    if why:
        row["reason"] = why
        return row
    size = _size_bytes(kind, record)
    row["manual"] = {
        "kind": kind, "id": record.get("id"), "title": record.get("title"),
        "verdict_kind": "manual", "watched_elsewhere": False,
        "size_bytes": size, "size_gb": size / 1e9,
        "players": reclaim.plays_snapshot(plays),
        "players_view": _players_view(kind, plays),
        "year": record.get("year"),
        "tvdb_id": record.get("tvdbId") if kind == "tv" else None}
    return row


def _row(kind, lib, movie_lib, record, listed, ctx):
    row = {"kind": kind, "id": record.get("id"),
           "title": record.get("title"), "year": record.get("year"),
           "size_bytes": _size_bytes(kind, record), "status": None,
           "reason": "", "item": None, "manual": None}
    client = lib if kind == "tv" else movie_lib
    blocked = client.protected_reason(record) or client.keep_reason(record)
    if blocked:
        row.update(status="protected", reason=blocked)
        return row
    hit = listed.get(record.get("id"))
    if hit:
        which, item = hit
        row.update(status="watched" if which == "safe" else "unwatched",
                   item=item)
        return row
    row["status"] = "not_listed"
    return _not_listed(kind, lib, movie_lib, record, ctx, row)


def search(lib, movie_lib, scan, query, limit=SEARCH_LIMIT):
    """{"rows": [...], "total": int, "limit": int} for titles containing
    `query` (case-insensitive), sorted by title, at most `limit` rows.
    `total` is the full match count so the page can say how many were cut.
    """
    needle = (query or "").strip().lower()
    if not needle:
        return {"rows": [], "total": 0, "limit": limit}
    series = lib.series()
    films = movie_lib.movies() if movie_lib is not None else []
    matches = [("tv", lib, rec) for rec in series
               if needle in (rec.get("title") or "").lower()]
    matches += [("movie", movie_lib, rec) for rec in films
                if needle in (rec.get("title") or "").lower()]
    matches.sort(key=lambda m: (m[2].get("title") or "").lower())
    ctx = {"series": series}
    rows = []
    for kind, _client, record in matches[:limit]:
        rows.append(_row(kind, lib, movie_lib, record,
                         _listed(scan, kind), ctx))
    return {"rows": rows, "total": len(matches), "limit": limit}
