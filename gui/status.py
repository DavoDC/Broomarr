"""Read-only status snapshot for /status.json and window.__debug (GUI-3).

No safety logic and no writes: it only counts what the cached scan, the
queue and the history already hold. Kept free of NiceGUI so tests can call
it directly.
"""
import subprocess

from gui import config


def build_sha():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=config.REPO_ROOT,
            capture_output=True, text=True, timeout=5)
        sha = out.stdout.strip()
        return sha if out.returncode == 0 and sha else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def build_status(store, tabs, demo=False, sha=None):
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
        "tabs": list(tabs),
        "counts": {t: counts.get(t, 0) for t in tabs},
        "last_scan": scan.get("scanned_at"),
        "demo": bool(demo),
        "build_sha": sha if sha is not None else build_sha(),
    }
