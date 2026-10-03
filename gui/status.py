"""Read-only status snapshot for /status.json and window.__debug (GUI-3).

No safety logic and no writes: it only counts what the cached scan, the
queue and the history already hold. Kept free of NiceGUI so tests can call
it directly.
"""
import buildinfo

from gui import config  # noqa: F401  (sys.path side effect)


def build_sha():
    return buildinfo.describe()["sha"]


def build_status(store, tabs, demo=False, sha=None, build_id=None):
    """Counts per tab: dashboard = safe candidates (tv + movies), tv and
    movies = items listed on the tab (safe + blocked), blocked = blocked
    items across both, hold = PENDING queue items, history = removals.
    """
    scan = store.load_cached_scan() or {}
    tv = scan.get("tv") or {}
    movies = scan.get("movies") or {}
    pending = sum(1 for r in store.queue().items.values()
                  if r["state"] == "PENDING")
    counts = {
        "dashboard": len(tv.get("safe", [])) + len(movies.get("safe", [])),
        "tv": len(tv.get("safe", [])) + len(tv.get("blocked", [])),
        "movies": len(movies.get("safe", [])) + len(movies.get("blocked", [])),
        "blocked": len(tv.get("blocked", [])) + len(movies.get("blocked", [])),
        "hold": pending,
        "history": len(store.history()),
    }
    return {
        "state_url": "/state/<tab>.json",
        "tabs": list(tabs),
        "counts": {t: counts.get(t, 0) for t in tabs},
        "last_scan": scan.get("scanned_at"),
        "demo": bool(demo),
        "build_sha": sha if sha is not None else build_sha(),
        "build_id": build_id,
    }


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


def _review_rows(scan, key, kind_):
    section = (scan or {}).get(key) or {}
    return ([_row(kind_, i) for i in section.get("safe", [])]
            + [_row(kind_, i) for i in section.get("blocked", [])])


def _count(rows, verdict):
    return sum(1 for r in rows if r["verdict"] == verdict)


def tab_state(store, tab, tab_labels, hold_days=None):
    """What one tab shows, as data: the rows its page paints (a review tab
    paints safe rows by default and blocked rows once 'show blocked' is
    ticked; this lists both, tagged by verdict) and the counts around them.
    Read-only: the cached scan, the queue and the history. None for an
    unknown tab.
    """
    if tab not in tab_labels:
        return None
    scan = store.load_cached_scan()
    payload = {"tab": tab, "label": tab_labels[tab],
               "scanned": scan is not None,
               "last_scan": (scan or {}).get("scanned_at"),
               "rows": [], "counts": {}}
    if tab in ("tv", "movies"):
        rows = _review_rows(scan, tab, "tv" if tab == "tv" else "movie")
        payload["rows"] = rows
        payload["counts"] = {"safe": _count(rows, "safe"),
                             "blocked": _count(rows, "blocked")}
    elif tab == "blocked":
        rows = [r for r in (_review_rows(scan, "tv", "tv")
                            + _review_rows(scan, "movies", "movie"))
                if r["verdict"] == "blocked"]
        rows.sort(key=lambda r: (len(r["reasons"]), -(r["size_gb"] or 0)))
        payload["rows"] = rows
        payload["counts"] = {"blocked": len(rows)}
    elif tab == "dashboard":
        tv = _review_rows(scan, "tv", "tv")
        movies = _review_rows(scan, "movies", "movie")
        payload["counts"] = {
            "safe": _count(tv, "safe") + _count(movies, "safe"),
            "safe_tv": _count(tv, "safe"),
            "safe_movies": _count(movies, "safe"),
            "blocked": _count(tv, "blocked") + _count(movies, "blocked"),
            "pending": sum(1 for r in store.queue().items.values()
                           if r["state"] == "PENDING"),
            "history": len(store.history())}
        payload["scan_age_days"] = store.scan_age_days()
    elif tab == "hold":
        queue = store.queue()
        if hold_days is None:
            import reclaim
            try:
                hold_days = store.ensure_libraries().get(
                    "hold_days", reclaim.DEFAULT_HOLD_DAYS)
            except Exception:
                hold_days = reclaim.DEFAULT_HOLD_DAYS
        for item_id, record in queue.items.items():
            if record["state"] != "PENDING":
                continue
            payload["rows"].append({
                "item_id": item_id, "kind": record["kind"],
                "title": record["title"],
                "size_gb": round(record["size_bytes"] / 1e9, 2),
                "section": ("ready" if queue.is_due(item_id, hold_days)
                            else "on-hold"),
                "flagged_at": record["flagged_at"]})
        payload["hold_days"] = hold_days
        payload["counts"] = {
            "on_hold": sum(1 for r in payload["rows"]
                           if r["section"] == "on-hold"),
            "ready": sum(1 for r in payload["rows"]
                         if r["section"] == "ready")}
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
