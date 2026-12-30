"""Titles a person protected by hand: kept forever, never removed.

The list is data/protected.json (gitignored). A missing file is empty; an
unreadable or malformed one raises ProtectedFileError and the engine blocks
everything. cfg["protected_file"] overrides the path (tests and demo mode).
This file is Broomarr's own: nothing here talks to any service (keeptag.py
mirrors it into Sonarr and Radarr).
"""

import json
import os
import tempfile
import threading
import time

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DEFAULT = os.path.join(_REPO, "data", "protected.json")
DEFAULT_PATH = REPO_DEFAULT
KINDS = ("tv", "movie")
_LOCK = threading.Lock()


class ProtectedFileError(Exception):
    """The protected list cannot be trusted, so nothing may be removed."""


def path_for(cfg):
    value = (cfg or {}).get("protected_file")
    if value is None:
        return DEFAULT_PATH
    if not isinstance(value, str) or not value.strip():
        raise ProtectedFileError("protected_file must be a file path")
    return os.path.join(_REPO, value)  # an absolute value wins


def _real_id(value):
    """A usable id. Sonarr and Radarr use 0 for "not known"."""
    return type(value) is int and value > 0


def _valid(entry):
    if not isinstance(entry, dict) or entry.get("kind") not in KINDS:
        return False
    service_id = entry.get("service_id")
    externals = (entry.get("tvdbId"), entry.get("tmdbId"))
    return ((service_id is None or _real_id(service_id))
            and all(v is None or type(v) is int for v in externals)
            and any(_real_id(v) for v in (service_id,) + externals)
            and isinstance(entry.get("title"), str)
            and type(entry.get("added_at")) in (int, float))


def load(path):
    """The entries. [] only when there is no file at all."""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            entries = json.load(fh)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as exc:
        raise ProtectedFileError("%s cannot be read: %s"
                                 % (os.path.basename(path), type(exc).__name__))
    if not isinstance(entries, list) or not all(map(_valid, entries)):
        raise ProtectedFileError("%s is malformed" % os.path.basename(path))
    return entries


def matches(entry, kind, service_id, tvdb_id=None, tmdb_id=None):
    """Same kind, and the service id or an external id agrees. The external
    ids still match after a title is re-added under a new service id."""
    if entry["kind"] != kind:
        return False
    return any(_real_id(mine) and mine == theirs for mine, theirs in (
        (entry.get("service_id"), service_id),
        (entry.get("tvdbId"), tvdb_id),
        (entry.get("tmdbId"), tmdb_id)))


def find(entries, kind, service_id, tvdb_id=None, tmdb_id=None):
    return next((e for e in entries
                 if matches(e, kind, service_id, tvdb_id, tmdb_id)), None)


def _write(path, entries):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def add(path, kind, service_id, title, tvdb_id=None, tmdb_id=None, now=None):
    """Protect one title. A list that cannot be read is never overwritten."""
    entry = {"kind": kind, "service_id": service_id, "tvdbId": tvdb_id,
             "tmdbId": tmdb_id, "title": title,
             "added_at": time.time() if now is None else now}
    if not _valid(entry):
        raise ProtectedFileError("this title has no usable id or name")
    with _LOCK:
        entries = load(path)
        if not find(entries, kind, service_id, tvdb_id, tmdb_id):
            _write(path, entries + [entry])


def remove(path, kind, service_id, tvdb_id=None, tmdb_id=None):
    """Unprotect; returns how many entries were dropped."""
    with _LOCK:
        entries = load(path)
        kept = [e for e in entries
                if not matches(e, kind, service_id, tvdb_id, tmdb_id)]
        if len(kept) != len(entries):
            _write(path, kept)
        return len(entries) - len(kept)


def mark(path, entry, **fields):
    """Set fields on one stored entry; a None value drops the field."""
    with _LOCK:
        entries = load(path)
        for row in entries:
            if matches(row, entry["kind"], entry.get("service_id"),
                       entry.get("tvdbId"), entry.get("tmdbId")):
                for key, value in fields.items():
                    if value is None:
                        row.pop(key, None)
                        entry.pop(key, None)
                    else:
                        row[key] = entry[key] = value
                _write(path, entries)
                return


def backfill(path, kind, records):
    """Give entries saved without an external id the one the live records
    show, so protection survives a re-add under a new service id. The title
    must match too: a service id can be reused by another title."""
    field = "tvdbId" if kind == "tv" else "tmdbId"
    live = {r.get("id"): r for r in records}
    with _LOCK:
        entries = load(path)
        changed = False
        for entry in entries:
            if entry["kind"] != kind or _real_id(entry.get(field)):
                continue
            record = live.get(entry.get("service_id"))
            if (record and record.get("title") == entry["title"]
                    and _real_id(record.get(field))):
                entry[field] = record[field]
                changed = True
        if changed:
            _write(path, entries)


def filter_scan(scan, entries, error=None):
    """A copy of a scan result without the protected titles, so they leave
    the lists and counts at once. With `error` (the list is unreadable) no
    item stays safe."""
    if scan is None:
        return None
    out = dict(scan)
    for section, kind in (("tv", "tv"), ("movies", "movie")):
        data = scan.get(section)
        if not data:
            continue
        kept = {name: [i for i in data.get(name, []) if not find(
            entries, kind, i.get("id"), i.get("tvdb_id"), i.get("tmdb_id"))]
            for name in ("safe", "blocked", "stale")
            if name != "stale" or name in data}
        if error:
            if "stale" in kept:
                kept["stale"] = []
            kept["blocked"] = [dict(i, safe=False, reasons=[error])
                               for i in kept["safe"]] + kept["blocked"]
            kept["safe"] = []
        out[section] = dict(data, **kept)
    return out
