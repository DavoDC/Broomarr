"""Deep check of the app's own logs, so errors are found without anyone asking.

Reads data/logs/actions.log (one JSON line per action, src/actionlog.py) and
every data/logs/gui_*.log (Python tracebacks written by the GUI), then reports:

  1. every action whose outcome is "failed" (matched on outcome, never title);
  2. every traceback, grouped by its final exception line, with the count and
     the first and last time it was seen;
  3. every "remove ok" with no later "seerr-clear" row for the same title, but
     only once the log shows Seerr is in use (the removal writes its Seerr row
     right after the "remove ok" row, src/reclaim.py execute()). Removals before
     the first seerr-clear row are not judged: the log cannot say whether Seerr
     was configured then.

Absolute paths, IPv4 addresses and URL hosts are replaced by <path>, <ip> and
<host> in everything printed, so the output can be pasted into a report.

Usage: python scripts/check_logs.py [--since ISO_TIME] [--logs-dir DIR]
Exit:  0 nothing found, 1 something found, 2 the logs folder cannot be read.
Standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DIR = os.path.join(ROOT, "data", "logs")

GUI_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2}T\S+) (\S+) (.*)$")
TRACE_START = "Traceback (most recent call last):"
SEPARATOR = re.compile(r"^(During handling of the above exception|"
                       r"The above exception was the direct cause)")
EXC_LINE = re.compile(r"^[A-Za-z_][\w.]*(?:: .*)?$")

REDACTIONS = [
    (re.compile(r"https?://[^\s'\"/]+"), "<host>"),
    (re.compile(r"[A-Za-z]:(?:\\\\?|/)[^'\"\s]*"), "<path>"),
    (re.compile(r"(?<![\w.:])/(?:[\w.\-]+/)+[\w.\-]*"), "<path>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),
]


def redact(text):
    for pattern, token in REDACTIONS:
        text = pattern.sub(token, text)
    return text


def plural(count, one, many):
    return "%d %s" % (count, one if count == 1 else many)


def parse_time(text):
    """An aware datetime, or None. A naive value is taken as local time."""
    try:
        when = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.astimezone()
    return when


def iso_arg(text):
    when = parse_time(text)
    if when is None:
        raise argparse.ArgumentTypeError("not an ISO time: %r" % text)
    return when


def read_actions(path):
    """(rows, unreadable). Each row gets a "_when" datetime."""
    rows, unreadable = [], 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                unreadable += 1
                continue
            when = parse_time(row.get("time")) if isinstance(row, dict) else None
            if when is None or not isinstance(row.get("details", {}), dict):
                unreadable += 1
                continue
            row["_when"] = when
            rows.append(row)
    return rows, unreadable


def read_tracebacks(path):
    """One dict per traceback: start (datetime or None), final (last exception
    line, or None) and earlier (the exception lines before it in the same chain).
    A chained exception ("During handling ...") is one traceback, counted once
    under its last exception line; the earlier lines keep the root cause visible."""
    blocks, cur, chained = [], None, False
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            raw = raw.rstrip("\r\n")
            when, text = raw, raw
            match = GUI_PREFIX.match(raw)
            if match:
                when, text = parse_time(match.group(1)), match.group(3)
            else:
                when = None
            if text.startswith(TRACE_START):
                if cur is not None and not chained:
                    blocks.append(cur)
                    cur = None
                if cur is None:
                    cur = {"start": when, "final": None, "earlier": []}
                chained = False
                continue
            if cur is None or not text.strip():
                continue
            if SEPARATOR.match(text):
                chained = True
                continue
            if text[:1].isspace():
                continue
            if EXC_LINE.match(text):
                if cur["final"] is not None:
                    cur["earlier"].append(cur["final"])
                cur["final"] = text
                continue
            blocks.append(cur)
            cur, chained = None, False
    if cur is not None:
        blocks.append(cur)
    return blocks


def removal_key(row):
    details = row.get("details") or {}
    return details.get("kind"), details.get("service_id")


def is_title_removal(row):
    """reclaim.execute() writes one "remove ok" per title with result="removed"
    (src/reclaim.py). gui/data.py writes a batch "remove" row with items and
    removed counts instead; that row names no title and is not judged here."""
    return (row.get("action") == "remove" and row.get("outcome") == "ok"
            and (row.get("details") or {}).get("result") == "removed")


def seerr_gaps(rows):
    """(gaps, note). A gap is a title removal after the first seerr-clear row
    with no seerr-clear row for the same kind and service id after it."""
    seerr_at = [i for i, r in enumerate(rows) if r.get("action") == "seerr-clear"]
    if not seerr_at:
        return [], "Seerr check skipped: no seerr-clear row in the log window"
    first, gaps = seerr_at[0], []
    for i, row in enumerate(rows):
        if i <= first or not is_title_removal(row):
            continue
        key = removal_key(row)
        if not any(rows[j].get("action") == "seerr-clear" and removal_key(rows[j]) == key
                   for j in range(i + 1, len(rows))):
            gaps.append(row)
    return gaps, None


def error_text(row):
    details = row.get("details") or {}
    return str(details.get("error") or details.get("reason") or "")


def in_window(when, since):
    return since is None or (when is not None and when >= since)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", type=iso_arg, default=None,
                        help="only rows and tracebacks at or after this ISO time")
    parser.add_argument("--logs-dir", default=DEFAULT_DIR,
                        help="folder with actions.log and gui_*.log (default data/logs)")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.logs_dir):
        print("check_logs: cannot read logs folder %s" % redact(args.logs_dir), file=sys.stderr)
        return 2

    since = args.since
    actions_path = os.path.join(args.logs_dir, "actions.log")
    rows, unreadable = [], 0
    if os.path.exists(actions_path):
        rows, unreadable = read_actions(actions_path)
    rows = [r for r in rows if in_window(r["_when"], since)]

    gui_files = sorted(glob.glob(os.path.join(args.logs_dir, "gui_*.log")))
    groups = {}
    for path in gui_files:
        for block in read_tracebacks(path):
            if not in_window(block["start"], since):
                continue
            key = redact(block["final"] or "(no exception line)")
            entry = groups.setdefault(key, {"count": 0, "first": None, "last": None,
                                            "earlier": []})
            entry["count"] += 1
            for line in block["earlier"]:
                line = redact(line)
                if line != key and line not in entry["earlier"]:
                    entry["earlier"].append(line)
            if block["start"] is not None:
                if entry["first"] is None or block["start"] < entry["first"]:
                    entry["first"] = block["start"]
                if entry["last"] is None or block["start"] > entry["last"]:
                    entry["last"] = block["start"]

    failed = [r for r in rows if r.get("outcome") == "failed"]
    gaps, seerr_note = seerr_gaps(rows)
    total_tracebacks = sum(g["count"] for g in groups.values())

    print("check_logs: %s, %s, %s read%s"
          % (plural(len(rows), "action row", "action rows"),
             plural(len(gui_files), "gui log", "gui logs"),
             plural(unreadable, "unreadable line", "unreadable lines"),
             "" if since is None else ", since " + since.isoformat(timespec="seconds")))
    print("FAILED: %s" % plural(len(failed), "failed action", "failed actions"))
    for row in failed:
        print("  %s  %s  %s" % (row.get("time"), row.get("action"),
                                redact(error_text(row))))
    print("TRACEBACKS: %s" % plural(total_tracebacks, "traceback", "tracebacks"))
    for key, entry in sorted(groups.items(), key=lambda kv: -kv[1]["count"]):
        print("  %3d  %s" % (entry["count"], key))
        for line in entry["earlier"]:
            print("       earlier in chain: %s" % line)
        if entry["first"] is not None:
            print("       first %s  last %s" % (entry["first"].isoformat(timespec="seconds"),
                                                entry["last"].isoformat(timespec="seconds")))
    print("SEERR: %s" % plural(len(gaps), "removal without a Seerr row",
                               "removals without a Seerr row"))
    if seerr_note:
        print("  " + seerr_note)
    for row in gaps:
        kind, service_id = removal_key(row)
        print("  %s  %s  service id %s  no seerr-clear row after it"
              % (row.get("time"), kind, service_id))

    found = len(failed) + total_tracebacks + len(gaps)
    print("SUMMARY: %s" % ("clean" if found == 0 else
                           "%s, %s, %s" % (plural(len(failed), "failed action", "failed actions"),
                                           plural(total_tracebacks, "traceback", "tracebacks"),
                                           plural(len(gaps), "Seerr gap", "Seerr gaps"))))
    return 1 if found else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="backslashreplace")
    except AttributeError:
        pass
    sys.exit(main())
