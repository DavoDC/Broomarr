"""Read-only status snapshot for /status.json and window.__debug (GUI-3).

No safety logic and no writes: it only counts what the cached scan, the
queue and the history already hold. Kept free of NiceGUI so tests can call
it directly.
"""
import time

import buildinfo

from gui import config  # noqa: F401  (sys.path side effect)
from gui import data, view


SCHEMA_VERSION = 1
POLL_INTERVAL_SECONDS = 2  # how often an open page polls /api/build
STALE_SCAN_DAYS = 3  # mirrors reclaim.DEFAULT_MAX_SCAN_AGE_DAYS (a test pins it)


def build_sha():
    return buildinfo.describe()["sha"]


def envelope(store, now=None):
    """The fields every payload carries (WS-050, WS-051, WS-061): the schema
    version, when this was generated, whether the cached scan is too old to
    trust (or missing), and how often a page polls."""
    age = store.scan_age_days()
    return {"schema_version": SCHEMA_VERSION,
            "generated_at": time.time() if now is None else now,
            "stale": age is None or age > STALE_SCAN_DAYS,
            "scan_in_flight": bool(getattr(store, "scan_in_flight", False)),
            "poll_interval": POLL_INTERVAL_SECONDS}


def build_status(store, tabs, demo=False, sha=None, build_id=None):
    """Counts per tab: dashboard = safe candidates (tv + movies), tv and
    movies = the safe items listed on the tab, protected = titles kept by
    hand, history = removals.
    """
    scan = store.load_cached_scan() or {}
    tv = scan.get("tv") or {}
    movies = scan.get("movies") or {}
    counts = {
        "dashboard": len(tv.get("safe", [])) + len(movies.get("safe", [])),
        "tv": _listed_count(scan, "tv"),
        "movies": _listed_count(scan, "movies"),
        "protected": len(_protected(store)[0]),
        "history": len(store.history()),
    }
    return {
        **envelope(store),
        "state_url": "/state/<tab>.json",
        "tabs": list(tabs),
        "counts": {t: counts.get(t, 0) for t in tabs},
        "last_scan": scan.get("scanned_at"),
        "demo": bool(demo),
        "scenario": getattr(store, "scenario", None),
        "health": health(store),
        "build_sha": sha if sha is not None else build_sha(),
        "build_id": build_id,
    }


# Outranks the rest: with no readable list, nothing is safe.
PROTECTED_PROBLEM = "The protected list cannot be read, so nothing is listed as safe"
WATCHER_NOBODY = "The watcher matches nobody, so nothing is listed as safe"


def _protected(store):
    """(entries, error) - empty for a store that keeps no protected list."""
    probe = getattr(store, "protected", None)
    return probe() if probe else ([], None)


def _row(kind_, item):
    return {
        "id": item["id"],
        "kind": kind_,
        "title": item["title"],
        "year": item.get("year"),
        "size_gb": item.get("size_gb"),
        "verdict": "safe",
        "reasons": list(item.get("reasons") or []),
    }


def _review_rows(scan, key, kind_):
    """A section's rows: only the safe items. Blocked items are never listed."""
    section = (scan or {}).get(key) or {}
    return [_row(kind_, i) for i in section.get("safe", [])]


def _unwatched_rows(scan):
    """The Unwatched rows (the scan's stale list), TV first. Read from the
    scan key 'stale', which keeps its name; the word on screen is Unwatched."""
    rows = []
    for key, kind in (("tv", "tv"), ("movies", "movie")):
        for item in ((scan or {}).get(key) or {}).get("stale", []):
            rows.append(dict(
                _row(kind, item), verdict="unwatched",
                arrived=item["arrived"], last_watched=item["last_watched"],
                played_by=list(item["played_by"])))
    return rows


def _listed_count(scan, key):
    """Items a review tab lists: the safe ones."""
    return len(_review_rows(scan, key, "tv" if key == "tv" else "movie"))


def _unwatched_count(scan, key):
    """Items the Unwatched view of a review tab lists."""
    return len(((scan or {}).get(key) or {}).get("stale", []))


def _count(rows, verdict):
    return sum(1 for r in rows if r["verdict"] == verdict)


def _gb(items):
    return "%.1f GB" % sum(i["size_gb"] for i in items)


def total_reclaimable(scan):
    """TV Shows plus Movies, for the top card; None when nothing is safe."""
    safe = [item for key in ("tv", "movies")
            for item in ((scan or {}).get(key) or {}).get("safe", [])]
    return _gb(safe) if safe else None


def dashboard_stats(scan):
    """The stat tiles, TV and movies as two groups of two (safe, reclaimable),
    each tile {id, label, value, tone}. Empty groups when nothing has been
    scanned."""
    if not scan:
        return {"tv": [], "movies": []}
    out = {}
    for key in ("tv", "movies"):
        safe = (scan.get(key) or {}).get("safe", [])
        out[key] = [
            {"id": key + "-safe", "label": "safe to remove",
             "value": str(len(safe)), "tone": "safe"},
            {"id": key + "-reclaimable", "label": "reclaimable",
             "value": _gb(safe), "tone": "size"},
        ]
    return out


def dashboard_problem(store, scan):
    """The one sentence that outranks everything else on the dashboard, or
    None. Read only: it reports a recorded service failure or a watcher who
    matches nobody (which blocks everything)."""
    if _protected(store)[1]:
        return PROTECTED_PROBLEM
    err = getattr(store, "service_error", None)
    if err is not None:
        return err.title
    mismatch = data.watcher_mismatch(scan) if scan else None
    if mismatch is not None:
        return WATCHER_NOBODY
    return None


def tab_state(store, tab, tab_labels):
    """What one tab shows, as data: the rows its page paints (a review tab
    paints only the safe items) and the counts around them. Read-only: the
    cached scan, the queue and the history. None for an unknown tab.
    """
    if tab not in tab_labels:
        return None
    scan = store.load_cached_scan()
    payload = {**envelope(store), "tab": tab, "label": tab_labels[tab],
               "scanned": scan is not None,
               "last_scan": (scan or {}).get("scanned_at"),
               "rows": [], "counts": {}}
    if tab in ("tv", "movies"):
        kind = "tv" if tab == "tv" else "movie"
        safe = _review_rows(scan, tab, kind)
        unwatched = [r for r in _unwatched_rows(scan) if r["kind"] == kind]
        # Both lists, each row tagged by verdict; the page paints one view.
        payload["rows"] = safe + unwatched
        payload["counts"] = {"safe": len(safe), "unwatched": len(unwatched)}
        payload["errors"] = {
            "unwatched": ((scan or {}).get(tab) or {}).get("stale_error")}
    elif tab == "dashboard":
        tv = _review_rows(scan, "tv", "tv")
        movies = _review_rows(scan, "movies", "movie")
        payload["counts"] = {
            "safe": len(tv) + len(movies),
            "safe_tv": len(tv),
            "safe_movies": len(movies),
            "unwatched_tv": _unwatched_count(scan, "tv"),
            "unwatched_movies": _unwatched_count(scan, "movies"),
            "history": len(store.history())}
        payload["scan_age_days"] = store.scan_age_days()
        payload["stats"] = dashboard_stats(scan)
        text, tone = view.headline(
            scan is not None, payload["counts"]["safe"],
            dashboard_problem(store, scan),
            in_flight=payload["scan_in_flight"])
        payload["headline"] = {"text": text, "tone": tone}
    elif tab == "protected":
        payload["rows"] = view.protected_rows(_protected(store)[0])
        payload["counts"] = {"protected": len(payload["rows"])}
    elif tab == "history":
        for record in sorted(store.history(),
                             key=lambda r: -r.get("removed_at", 0)):
            payload["rows"].append({
                "item_id": record.get("item_id"), "kind": record.get("kind"),
                "title": record["title"],
                "size_gb": round(record["size_bytes"] / 1e9, 2),
                "removed_at": record.get("removed_at"),
                "removed_by": record.get("removed_by")})
        payload["counts"] = {"removed": len(payload["rows"])}
    return payload


def all_tab_states(store, tab_labels):
    return {t: tab_state(store, t, tab_labels) for t in tab_labels}


def health(store):
    """The one health verdict: {state: ok|attention|problem, reasons}.
    A problem (config unusable, a service failing) outranks attention
    (never scanned, stale scan, watcher matches nobody). Read only; the
    header, favicon and tray all show this same answer."""
    problems, notes = [], []
    probe = getattr(store, "config_problem", None)
    cfg_problem = probe() if probe else None
    if cfg_problem is not None:
        problems.append("Config problem: %s" % cfg_problem.title)
    if _protected(store)[1]:
        problems.append(PROTECTED_PROBLEM)
    err = getattr(store, "service_error", None)
    if err is not None:
        problems.append(err.title)
    scan = store.load_cached_scan()
    age = store.scan_age_days()
    if scan is None:
        notes.append("The library has not been scanned yet")
    elif age is not None and age > STALE_SCAN_DAYS:
        notes.append("The last scan is old (%d days), so it cannot be acted on"
                     % int(age))
    if scan and data.watcher_mismatch(scan) is not None:
        notes.append(WATCHER_NOBODY)
    if problems:
        return {"state": "problem", "reasons": problems + notes}
    if notes:
        return {"state": "attention", "reasons": notes}
    return {"state": "ok", "reasons": []}
