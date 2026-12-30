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
    movies = items listed on the tab (safe + close calls; the other blocked
    items are never listed), blocked = every blocked item across both,
    protected = titles kept by hand, history = removals.
    """
    scan = store.load_cached_scan() or {}
    tv = scan.get("tv") or {}
    movies = scan.get("movies") or {}
    counts = {
        "dashboard": len(tv.get("safe", [])) + len(movies.get("safe", [])),
        "tv": _listed_count(scan, "tv"),
        "movies": _listed_count(scan, "movies"),
        "blocked": len(tv.get("blocked", [])) + len(movies.get("blocked", [])),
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
PROTECTED_PROBLEM = "The protected list cannot be read, so every item is blocked"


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
        "verdict": "safe" if item.get("safe") else "blocked",
        "reasons": list(item.get("reasons") or []),
    }


def _review_rows(scan, key, kind_, listed_only=True):
    """A section's rows: every safe item, then its blocked items. With
    listed_only (what a review tab paints) only the close calls among the
    blocked; the Dashboard counts every blocked item, so it passes False."""
    section = (scan or {}).get(key) or {}
    blocked = section.get("blocked", [])
    if listed_only:
        blocked = [i for i in blocked if view.is_close_call(kind_, i)]
    return ([_row(kind_, i) for i in section.get("safe", [])]
            + [_row(kind_, i) for i in blocked])


def _listed_count(scan, key):
    """Items a review tab lists for one section: safe plus close calls."""
    return len(_review_rows(scan, key, "tv" if key == "tv" else "movie"))


def _count(rows, verdict):
    return sum(1 for r in rows if r["verdict"] == verdict)


def _gb(items):
    return "%.1f GB" % sum(i["size_gb"] for i in items)


def dashboard_stats(scan):
    """The stat tiles, TV and movies as two equal groups of four, each tile
    {id, label, value, tone}. Empty groups when nothing has been scanned."""
    if not scan:
        return {"tv": [], "movies": []}
    out = {}
    for key, label in (("tv", "series in Sonarr"), ("movies", "Movies in Radarr")):
        section = scan.get(key) or {}
        safe, blocked = section.get("safe", []), section.get("blocked", [])
        out[key] = [
            {"id": key + "-total", "label": label,
             "value": str(section.get("total", 0)), "tone": "idle"},
            {"id": key + "-safe", "label": "safe to remove",
             "value": str(len(safe)), "tone": "safe"},
            {"id": key + "-blocked", "label": "blocked",
             "value": str(len(blocked)), "tone": "blocked"},
            {"id": key + "-reclaimable", "label": "reclaimable",
             "value": _gb(safe), "tone": "safe"},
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
        return "The watcher matches nobody, so every item is blocked"
    return None


def tab_state(store, tab, tab_labels):
    """What one tab shows, as data: the rows its page paints (a review tab
    paints safe rows by default and close calls once 'Show close calls' is
    ticked; this lists both, tagged by verdict) and the counts around them.
    Read-only: the cached scan, the queue and the history. None for an
    unknown tab.
    """
    if tab not in tab_labels:
        return None
    scan = store.load_cached_scan()
    payload = {**envelope(store), "tab": tab, "label": tab_labels[tab],
               "scanned": scan is not None,
               "last_scan": (scan or {}).get("scanned_at"),
               "rows": [], "counts": {}}
    if tab in ("tv", "movies"):
        rows = _review_rows(scan, tab, "tv" if tab == "tv" else "movie")
        payload["rows"] = rows
        payload["counts"] = {"safe": _count(rows, "safe"),
                             "close_calls": _count(rows, "blocked")}
    elif tab == "dashboard":
        tv = _review_rows(scan, "tv", "tv", listed_only=False)
        movies = _review_rows(scan, "movies", "movie", listed_only=False)
        payload["counts"] = {
            "safe": _count(tv, "safe") + _count(movies, "safe"),
            "safe_tv": _count(tv, "safe"),
            "safe_movies": _count(movies, "safe"),
            "blocked": _count(tv, "blocked") + _count(movies, "blocked"),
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
        notes.append("The watcher matches nobody in Tautulli, so every item "
                     "is blocked")
    if problems:
        return {"state": "problem", "reasons": problems + notes}
    if notes:
        return {"state": "attention", "reasons": notes}
    return {"state": "ok", "reasons": []}
