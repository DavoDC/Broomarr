"""Command-line path for the queue: flag, list, cancel. Nothing else.

    python src/queue_cli.py --flag "Title"          flag one safe TV show
    python src/queue_cli.py --flag-movie "Title"    flag one safe movie
    python src/queue_cli.py --queue                 list Hold Queue + History
    python src/queue_cli.py --cancel <id|title>     cancel a PENDING item

This module deliberately has NO way to remove anything: it never calls
reclaim.execute(), never marks an item removed and never issues a write
request. Real deletion stays in the GUI behind the Remove button and its
confirm box (tests/test_queue_cli.py asserts this). It lives apart from broomarr.py so
that the decision engine keeps its "never imports reclaim" invariant.

flag_item() is the single implementation of "flag one scanned item"; the GUI
(gui/data.py Data.remove) calls it too, so the two cannot drift. Standard
library only, never imports gui.
"""
import datetime
import json
import math
import os
import sys

import actionlog
import broomarr
import buildinfo
import protect
import reclaim

_ACTIONS = {"--flag": "flag", "--flag-movie": "flag", "--cancel": "cancel"}

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(REPO_ROOT, "state")
LAST_SCAN = "last-scan.json"
QUEUE = "reclaim-queue.json"
HISTORY = "reclaim-history.json"


def flag_item(lib, movie_lib, queue, scan, kind, item):
    """Flag one scanned item. Writes only the local queue file. The keep-tag
    guard re-reads the live record first; the evidence snapshot carries the
    scan's scanned_at, which execute()'s freshness interlock checks later.
    Returns the queue item id.
    """
    live = reclaim.refuse_if_keep(lib, movie_lib, kind, item["id"],
                                  item["title"]) or {}
    _refuse_if_protected(lib if kind == "tv" else movie_lib, kind, item, live)
    evidence = dict(item, scanned_at=scan["scanned_at"] if scan else None)
    size_bytes = item.get("size_bytes")
    if size_bytes is None:
        # Scan cached before size_bytes existed: round UP so the max_bytes
        # cap is never checked against less than real.
        size_bytes = math.ceil(item["size_gb"] * 1e9)
    return queue.flag(kind, item["id"], item["title"], size_bytes, evidence)


def _refuse_if_protected(client, kind, item, live):
    """Raise ReclaimError for a protected title, or an unreadable list."""
    try:
        entries = protect.load(protect.path_for(client.cfg))
    except protect.ProtectedFileError as exc:
        raise reclaim.ReclaimError(
            "refusing to flag %r: protected list: %s" % (item["title"], exc))
    if protect.find(entries, kind, item["id"],
                    live.get("tvdbId") or item.get("tvdb_id"),
                    live.get("tmdbId") or item.get("tmdb_id")):
        raise reclaim.ReclaimError(
            "refusing to flag %r: protected by you (kept forever)"
            % item["title"])


def _fmt(ts):
    return datetime.datetime.fromtimestamp(
        ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _find(scan, kind, title):
    """The one SAFE scanned item matching title (exact, else unique
    substring, case-insensitive). Blocked, unknown and ambiguous all raise.
    """
    if not scan:
        raise reclaim.ReclaimError(
            "no cached scan (state/last-scan.json) - run a scan in the GUI "
            "first")
    section = scan.get("tv" if kind == "tv" else "movies") or {}
    wanted = title.strip().lower()
    safe = section.get("safe", [])
    blocked = section.get("blocked", [])

    def pick(pool):
        exact = [i for i in pool if i["title"].lower() == wanted]
        return exact or [i for i in pool if wanted in i["title"].lower()]

    hits = pick(safe)
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise reclaim.ReclaimError(
            "%r is ambiguous, matches: %s" % (
                title, "; ".join(i["title"] for i in hits)))
    bhits = pick(blocked)
    if bhits:
        raise reclaim.ReclaimError(
            "refusing %r: blocked, not a safe candidate (%s)" % (
                bhits[0]["title"], "; ".join(bhits[0].get("reasons") or [])))
    raise reclaim.ReclaimError(
        "no safe %s candidate matching %r in the cached scan" % (
            "TV" if kind == "tv" else "movie", title))


def flag_by_title(lib, movie_lib, queue, scan, kind, title):
    """Look title up among the scan's SAFE items, flag it through
    flag_item() (same keep-tag refusal as the GUI), return a report line.
    """
    item = _find(scan, kind, title)
    item_id = flag_item(lib, movie_lib, queue, scan, kind, item)
    record = queue.items[item_id]
    return "Queued %s %r as item %s. Press Remove in the GUI to delete it." % (
        kind, record["title"], item_id)


def _read_history(queue):
    if not os.path.exists(queue.history_path):
        return []
    try:
        with open(queue.history_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def format_queue(queue):
    lines = ["Queue"]
    if not queue.items:
        lines.append("  (empty)")
    for item_id, rec in sorted(queue.items.items(),
                               key=lambda kv: int(kv[0])):
        lines.append("  [%s] %-13s %-5s %s | flagged %s | reason: %s"
                     % (item_id, rec["state"], rec["kind"], rec["title"],
                        _fmt(rec["flagged_at"]),
                        rec.get("reason") or "-"))
    lines.append("")
    lines.append("History")
    history = _read_history(queue)
    if not history:
        lines.append("  (empty)")
    for rec in history:
        lines.append("  [%s] %s | removed %s" % (
            rec.get("item_id", "?"), rec.get("title", "?"),
            _fmt(rec["removed_at"]) if rec.get("removed_at") else "?"))
    return lines


def cancel_item(queue, ident):
    """Cancel a PENDING item, by queue id or (unique) title."""
    ident = ident.strip()
    if ident in queue.items:
        item_id = ident
    else:
        hits = [i for i, r in queue.items.items()
                if r["state"] == "PENDING"
                and ident.lower() in r["title"].lower()]
        if not hits:
            raise reclaim.ReclaimError("no queue item matching %r" % ident)
        if len(hits) > 1:
            raise reclaim.ReclaimError(
                "%r is ambiguous, matches items: %s" % (ident, ", ".join(hits)))
        item_id = hits[0]
    rec = queue.items[item_id]
    if rec["state"] != "PENDING":
        raise reclaim.ReclaimError(
            "item %s (%s) is %s, only PENDING items can be cancelled"
            % (item_id, rec["title"], rec["state"]))
    queue.cancel(item_id)
    return "Cancelled item %s (%s)." % (item_id, rec["title"])


USAGE = """\
Broomarr queue (flag, list, cancel - never removes anything)

  python src/queue_cli.py --flag "Title"          flag one safe TV show
  python src/queue_cli.py --flag-movie "Title"    flag one safe movie
  python src/queue_cli.py --queue                 list the queue and History
  python src/queue_cli.py --cancel <id or title>  cancel a PENDING item
  python src/queue_cli.py --help                  show this message

--flag takes a title from the cached scan's SAFE list (state/last-scan.json,
made by the GUI Re-scan) and applies the same keep-tag refusal as the GUI.
Real removal is GUI-only: press Remove on a row, then Delete on the confirm box.
"""


def build_libs():
    cfg = broomarr.load_config()
    lib = broomarr.Library(cfg)
    movie_lib = broomarr.MovieLibrary(cfg) if cfg.get("radarr_url") else None
    return cfg, lib, movie_lib


def main(argv=None, state_dir=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("--help", "-h"):
        print(USAGE)
        return 0 if argv else 1
    state_dir = state_dir or STATE_DIR
    flag = argv[0]
    arg = " ".join(argv[1:]).strip()
    if flag not in ("--flag", "--flag-movie", "--queue", "--cancel"):
        print(USAGE)
        return 1
    if flag != "--queue" and not arg:
        print("[ERROR] %s needs an argument." % flag)
        return 1

    print(buildinfo.format_line(buildinfo.describe()), file=sys.stderr)
    queue = reclaim.Queue(os.path.join(state_dir, QUEUE),
                          os.path.join(state_dir, HISTORY))
    try:
        cfg, lib, movie_lib = build_libs()
        if flag == "--queue":
            print("\n".join(format_queue(queue)))
            return 0
        if flag == "--cancel":
            print(cancel_item(queue, arg))
            actionlog.log("cancel", "ok", actionlog.os_user(), title=arg)
            return 0
        kind = "tv" if flag == "--flag" else "movie"
        if kind == "movie" and movie_lib is None:
            print("[ERROR] Radarr not configured, movies skipped.")
            return 1
        scan = None
        path = os.path.join(state_dir, LAST_SCAN)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                scan = json.load(fh)
        print(flag_by_title(lib, movie_lib, queue, scan, kind, arg))
        actionlog.log("flag", "ok", actionlog.os_user(), title=arg, kind=kind)
        return 0
    except reclaim.ReclaimError as exc:
        print("[REFUSED] %s" % exc)
        _log_failure(flag, arg, "refused", exc)
        return 1
    except broomarr.SERVICE_ERRORS as exc:
        print("[ERROR] %s" % exc)
        _log_failure(flag, arg, "failed", exc)
        return 1


def _log_failure(flag, arg, outcome, exc):
    """A refused or failed flag/cancel, with the OS user and the reason."""
    if flag in _ACTIONS:
        actionlog.log(_ACTIONS[flag], outcome, actionlog.os_user(),
                      title=arg, reason=str(exc))


if __name__ == "__main__":
    sys.exit(main())
