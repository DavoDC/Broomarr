"""Everything the GUI needs from broomarr/reclaim, kept out of main.py so
the page-building code stays about layout, not data. No safety decision is
made here - every safe/blocked split and every reason string is
broomarr.Library.verdict() or broomarr.MovieLibrary.verdict(), unchanged.
This module only calls it, formats its output and caches the result to
state/last-scan.json (gitignored) so the GUI never scans on launch - see
docs/design/gui-design.md "No auto-scan on launch".
"""
import datetime
import contextlib
import json
import os
import time

import actionlog
import broomarr
import dry_run_report
import keeptag
import protect
import queue_cli
import reclaim
import seerr
import stale

from gui import actors, config, drives, scan_reads
from gui import view
from gui.view import plural, protected_id


def log_run_end(action, actor, ip, kind, count, exc=None, removed=None):
    """The line that closes a remove run: ok with how many went, refused
    for an interlock (ReclaimError), failed for anything else."""
    if exc is None:
        actionlog.log(action, "ok", actor, ip, kind=kind, items=count,
                      removed=removed)
    elif isinstance(exc, reclaim.ReclaimError):
        actionlog.log(action, "refused", actor, ip, kind=kind, items=count,
                      reason=str(exc))
    else:
        actionlog.log(action, "failed", actor, ip, kind=kind, items=count,
                      error=str(exc))


def log_refusal(action, actor, ip, reason, **details):
    """A person's attempt the GUI turned away (not an admin, or a run
    already holding the lock)."""
    actionlog.log(action, "refused", actor, ip, reason=reason, **details)


def _count(section, key):
    return len((section or {}).get(key) or []) if section else None


def _atomic_write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp_path, path)


def _gather_movies(movie_lib):
    """The movie-side equivalent of dry_run_report.evaluate() - same
    shape of output, so the GUI can treat TV and movie items alike. Every
    safe/blocked decision here is movie_lib.verdict(), unchanged; this
    only packages its output as a dict per movie.
    """
    movies = movie_lib.movies()
    index = movie_lib.movie_watch_index()
    safe_items, blocked_items = [], []
    for movie in movies:
        key = broomarr._movie_key(movie)
        users = index.get(key, {}) if key is not None else {}
        ok, reasons = movie_lib.verdict(movie, users)
        watcher = movie_lib.resolve_watcher(
            users, movie_lib.watcher_for(movie))[0]
        last_ts = users[watcher]["last"] if watcher else None
        item = {
            "id": movie.get("id"),
            "title": movie.get("title"),
            "year": movie.get("year"),
            "size_gb": movie.get("sizeOnDisk", 0) / 1e9,
            "size_bytes": movie.get("sizeOnDisk", 0),
            "tmdb_id": movie.get("tmdbId"),
            "status": movie.get("status"),
            "watcher_matched": watcher,
            "last_watched": (
                datetime.datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d")
                if last_ts else None),
            "reasons": reasons,
            "safe": ok,
        }
        (safe_items if ok else blocked_items).append(item)
    safe_items.sort(key=lambda i: -i["size_gb"])
    blocked_items.sort(key=lambda i: (len(i["reasons"]), -i["size_gb"]))
    return safe_items, blocked_items, len(movies)


class ConfigError(Exception):
    """config/config.json is missing or unusable. Carries what to show a
    person: a title naming the file or key, detail, and numbered fix steps.
    Raised instead of SystemExit so no NiceGUI handler can be killed by it.
    """

    def __init__(self, title, detail, steps):
        super().__init__(title)
        self.title = title
        self.detail = detail
        self.steps = list(steps)

    @classmethod
    def from_message(cls, message):
        if message.startswith("No config at"):
            return cls(
                "config/config.json not found",
                "Broomarr needs this file to know where Sonarr and Tautulli "
                "are. It holds your API keys, so it is never committed.",
                ["Copy config/config.example.json to config/config.json.",
                 "Open config/config.json and fill in sonarr_url, "
                 "sonarr_api_key, tautulli_url, tautulli_api_key and "
                 "watcher (radarr_url and radarr_api_key are optional).",
                 "Reload this page."])
        if "is missing:" in message:
            keys = message.split("is missing:", 1)[1].strip()
            return cls(
                "config/config.json is missing required keys",
                "Missing or empty: %s" % keys,
                ["Open config/config.json and set: %s." % keys,
                 "Reload this page."])
        return cls("config/config.json is not usable", message,
                   ["Open config/config.json and fix the problem above.",
                    "Reload this page."])


class ServiceError(ConfigError):
    """Sonarr, Radarr or Tautulli did not answer. A ConfigError subclass so
    every handler that already shows a ConfigError's title shows this one,
    but it names the service and the base URL (never an API key)."""

    @classmethod
    def from_unreachable(cls, exc):
        service = getattr(exc, "service", None) or "A service"
        where = getattr(exc, "base_url", None)
        # The bare cause, not str(exc): str(exc) ends in the same advice
        # the numbered steps below give.
        cause = getattr(exc, "cause", None) or str(exc)
        return cls(
            "%s is not reachable" % service,
            "%s did not answer%s (%s)."
            % (service, " at %s" % where if where else "", cause),
            ["Check that %s is running and reachable from this machine."
             % service,
             "Open config/config.json and check the %s URL and API key are "
             "correct." % service,
             "Click Scan to try again."])


class Data:
    """Lazily-created Library/MovieLibrary, plus the cached scan and the
    hold queue. One instance lives for the life of the GUI process.
    """

    def __init__(self, cfg=None, lib=None, movie_lib=None, request=None,
                 config_path=None):
        """The injectable arguments exist for demo mode and tests; a live
        install passes none and everything is built lazily from config.
        `request` is the callable reclaim.execute uses for non-GET calls.
        """
        self.config_path = config_path
        self.cfg = cfg
        self.lib = lib
        self.movie_lib = movie_lib
        self.last_scan = None
        self._cfg_stamp = None  # set only when cfg was loaded from the file
        self.service_error = None  # last ServiceError from a scan, or None
        self.request = request or reclaim.http_request
        self.scenario = None  # the demo fixture's name, None when live
        self.protected_file = None  # overrides the config's protected list
        self.fixture_in_flight = False  # in-flight fixture: never finishes
        self._scan_running = False

    @property
    def scan_in_flight(self):
        """True while a scan is running (or the in-flight fixture pins it)."""
        return self._scan_running or self.fixture_in_flight

    def config_problem(self):
        """None when config loads, else the ConfigError to show a person."""
        try:
            self.ensure_libraries()
        except ConfigError as exc:
            return exc
        return None

    def _stamp(self):
        """(mtime_ns, size) of the config file, or None if unreadable."""
        try:
            st = os.stat(self.config_path or broomarr.CONFIG)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def ensure_libraries(self):
        """Load config, and again whenever the file on disk changes (one
        stat per call, so an edit shows on the next page load with no
        restart). Raises ConfigError (never SystemExit, which would kill a
        NiceGUI handler) when it is missing or unusable - including when a
        later edit breaks it, so a bad edit never leaves stale settings
        governing the delete path. Injected config (demo, tests) never
        reloads.
        """
        if self.cfg is not None and self._cfg_stamp is not None:
            if self._stamp() != self._cfg_stamp:
                self.cfg = None
        if self.cfg is None:
            stamp = self._stamp()
            try:
                cfg = (broomarr.load_config(self.config_path)
                       if self.config_path else broomarr.load_config())
            except SystemExit as exc:
                raise ConfigError.from_message(str(exc.code)) from None
            except ValueError:
                raise ConfigError(
                    "config/config.json is not valid JSON",
                    "The file exists but could not be parsed.",
                    ["Open config/config.json and fix the syntax "
                     "(a missing comma or quote is the usual cause).",
                     "Or copy config/config.example.json over it and "
                     "re-enter your keys."]) from None
            self.cfg = cfg
            self._cfg_stamp = stamp
            self.lib = broomarr.Library(self.cfg)
            self.movie_lib = (broomarr.MovieLibrary(self.cfg)
                              if self.cfg.get("radarr_url") else None)
        return self.cfg

    def load_cached_scan(self):
        """Read state/last-scan.json without touching any service - what
        the GUI shows on launch, per "no auto-scan on launch". Protected
        and since-removed titles are left out on every read, so neither
        needs a new scan; the cache itself stays whole, so unprotecting
        brings a title back.
        """
        if self.last_scan is None and os.path.exists(config.LAST_SCAN_PATH):
            with open(config.LAST_SCAN_PATH, encoding="utf-8") as fh:
                self.last_scan = json.load(fh)
        if self.last_scan is None:
            return None
        entries, error = self.protected()
        return self._without_removed(
            protect.filter_scan(self.last_scan, entries, error))

    def _without_removed(self, scan):
        """Drop titles removed since the scan from a filtered copy of it."""
        queue_items, history = self.queue().items, self.history()
        for section, kind in (("tv", "tv"), ("movies", "movie")):
            data = scan.get(section)
            if not data:
                continue
            gone = view.removed_ids(kind, scan.get("scanned_at"),
                                    queue_items, history)
            scan[section] = dict(data, **{
                name: [i for i in data.get(name, []) if i["id"] not in gone]
                for name in ("safe", "blocked", "stale")
                # A scan saved without a stale list has not looked, which
                # is not the same as finding nothing.
                if name != "stale" or name in data})
        return scan

    def protected_path(self):
        """Where the protected list lives. Raises ProtectedFileError for an
        unusable override."""
        if self.protected_file:
            return self.protected_file
        if self.lib is None or self._cfg_stamp is not None:
            self.config_problem()  # (re)loads the config that may move it
        return protect.path_for(self.cfg)

    def protected(self):
        """(entries, None), or ([], why) when the list cannot be trusted."""
        try:
            return protect.load(self.protected_path()), None
        except protect.ProtectedFileError as exc:
            return [], "protected list: %s - blocking everything" % exc

    def protected_entries(self):
        return self.protected()[0]

    def link_item(self, row):
        """What view.service_links needs for a Protected row. The scan is read
        unfiltered (the shown lists drop protected titles); a title the scan
        does not hold is asked for in Sonarr or Radarr, matched by name."""
        kind = row["kind"]
        self.load_cached_scan()
        section = (self.last_scan or {}).get(
            "tv" if kind == "tv" else "movies") or {}
        key = "title_slug" if kind == "tv" else "tmdb_id"
        for item in (section.get("safe", []) + section.get("blocked", [])
                     + section.get("stale", [])):
            if (item["id"] == row["id"] and item.get("title") == row["title"]
                    and item.get(key)):
                return item
        record = {"kind": kind, "service_id": row["id"], "title": row["title"]}
        try:
            self.ensure_libraries()
            live = reclaim._fetch_single(self.lib, self.movie_lib, record)
        except (ConfigError, reclaim.ReclaimError):
            live = None
        if live and live.get("title") == row["title"]:
            return dict(record, **{key: live.get(
                "titleSlug" if kind == "tv" else "tmdbId")})
        return record

    def protect_item(self, kind, item, by=None, ip=None):
        """Keep a title forever (see _protect_item), logged as ok or failed.
        Returns None, or why the keep tag could not be written yet."""
        try:
            current = self._protect_item(kind, item, by)
        except (protect.ProtectedFileError, OSError) as exc:
            actionlog.log("protect", "failed", by, ip, kind=kind,
                          title=item.get("title"), service_id=item.get("id"),
                          error=str(exc))
            raise
        actionlog.log("protect", "ok", by, ip, kind=kind,
                      title=current.get("title"), service_id=current["id"])
        client = self.lib if kind == "tv" else self.movie_lib
        if client is None:
            return None
        # shortcut: tags on the event loop, move off it if Protect feels slow
        try:
            keeptag.tag_one(client, self.protected_path(), kind,
                            current["id"], self.request, by, ip)
        except (protect.ProtectedFileError, OSError) as exc:
            return ("It could not be tagged yet, the next scan tries again "
                    "(%s)." % exc)
        return None

    def _protect_item(self, kind, item, by):
        """Keep a title forever. The ids come from the current scan entry,
        and only if it is still the title the person was asked about."""
        scan = self.load_cached_scan() or {}
        section = scan.get("tv" if kind == "tv" else "movies") or {}
        current = next((i for i in section.get("safe", [])
                        + section.get("blocked", []) + section.get("stale", [])
                        if i["id"] == item["id"]), None)
        if current is None or current.get("title") != item.get("title"):
            raise protect.ProtectedFileError(
                "The list changed since this page loaded. Reload the page "
                "and try again.")
        path = self._writable_protected_path()
        tvdb_id, tmdb_id = current.get("tvdb_id"), current.get("tmdb_id")
        if not (tvdb_id if kind == "tv" else tmdb_id):
            external = self._live_external_id(kind, current)
            if kind == "tv":
                tvdb_id = external
            else:
                tmdb_id = external
        protect.add(path, kind, current["id"], current.get("title"),
                    tvdb_id, tmdb_id)
        if by:
            actors.log("protect", kind, current["id"], current.get("title"),
                       by)
        return current

    def _writable_protected_path(self):
        """protected_path() for a change. A broken config may have moved
        the list, so writing to the default file would only look done."""
        if not self.protected_file and self.config_problem() is not None:
            raise protect.ProtectedFileError(
                "The config cannot be read, so nothing was changed. Fix the "
                "config and try again.")
        return self.protected_path()

    def _live_external_id(self, kind, item):
        """The tvdbId/tmdbId from the live record (read only). Without it
        the protection would be lost if the title were added again."""
        record = {"kind": kind, "service_id": item["id"],
                  "title": item.get("title")}
        try:
            self.ensure_libraries()
            live = reclaim._fetch_single(self.lib, self.movie_lib, record)
        except (ConfigError, reclaim.ReclaimError):
            live = None
        value = None
        if live and live.get("title") == item.get("title"):
            value = live.get("tvdbId" if kind == "tv" else "tmdbId")
        if not value:
            raise protect.ProtectedFileError(
                "Its details could not be read. Scan again, then protect it.")
        return value

    def unprotect_item(self, kind, row_id, by=None, ip=None):
        """Drop the entry the Protected tab showed as (kind, row_id), logged
        as ok, or failed when it is no longer on the list. Returns None, or
        why the title stays blocked."""
        try:
            entry, note = self._unprotect_item(kind, row_id, by, ip)
        except (protect.ProtectedFileError, OSError) as exc:
            actionlog.log("unprotect", "failed", by, ip, kind=kind,
                          service_id=row_id, error=str(exc))
            raise
        if entry is None:
            actionlog.log("unprotect", "failed", by, ip, kind=kind,
                          service_id=row_id,
                          error="not on the protected list")
            return None
        actionlog.log("unprotect", "ok", by, ip, kind=kind,
                      title=entry["title"], service_id=entry.get("service_id"))
        return note

    def _unprotect_item(self, kind, row_id, by, ip):
        path = self._writable_protected_path()
        with keeptag.LOCK:
            for entry in protect.load(path):
                if entry["kind"] == kind and protected_id(entry) == row_id:
                    self.config_problem()  # builds the clients if needed
                    client = self.lib if kind == "tv" else self.movie_lib
                    note = (keeptag.untag(client, entry, self.request, by, ip)
                            if client is not None else None)
                    protect.remove(path, kind, entry.get("service_id"),
                                   entry.get("tvdbId"), entry.get("tmdbId"))
                    if by:
                        actors.log("unprotect", kind, row_id, entry["title"],
                                   by)
                    return entry, note
        return None, None

    def scan_age_days(self):
        scan = self.load_cached_scan()
        if not scan:
            return None
        return (time.time() - scan["scanned_at"]) / broomarr.SECONDS_PER_DAY

    def scan_line(self, now):
        """The sidebar line under Scan: the cached scan's local time, labelled
        against `now` (a naive local datetime)."""
        scan = self.load_cached_scan()
        when = (datetime.datetime.fromtimestamp(scan["scanned_at"])
                if scan else None)
        return view.scan_label(when, now)

    def run_scan(self, by=None, ip=None):
        """A full scan against Sonarr/Radarr/Tautulli, cached to disk, logged
        as start, then ok with counts and duration or failed with the error.
        Only ever called by the explicit "Scan" button - never on page load.
        """
        started = time.time()
        actionlog.log("scan", "start", by, ip, kind="library")
        try:
            scan = self._run_scan_once()
        except Exception as exc:
            actionlog.log("scan", "failed", by, ip, kind="library",
                          duration_s=round(time.time() - started, 1),
                          error=str(exc))
            raise
        actionlog.log(
            "scan", "ok", by, ip, kind="library",
            duration_s=round(time.time() - started, 1),
            tv_safe=_count(scan.get("tv"), "safe"),
            tv_blocked=_count(scan.get("tv"), "blocked"),
            movies_safe=_count(scan.get("movies"), "safe"),
            movies_blocked=_count(scan.get("movies"), "blocked"))
        self._sync_keep_tags(by, ip)
        return scan

    def _sync_keep_tags(self, by, ip):
        """Tag protected titles that lack the keep tag. Never fails a scan."""
        try:
            keeptag.sync({"tv": self.lib, "movie": self.movie_lib},
                         self.protected_path(), self.request, by, ip)
        except (protect.ProtectedFileError, OSError) as exc:
            actionlog.log("keep-tag-add", "failed", by, ip, error=str(exc))

    def _run_scan_once(self):
        self.ensure_libraries()
        self._scan_running = True
        try:
            return self._run_scan()
        except broomarr.ServiceUnreachable as exc:
            self.service_error = ServiceError.from_unreachable(exc)
            raise self.service_error from exc
        finally:
            self._scan_running = False

    def _run_scan(self):
        lib, movie_lib = scan_reads.clients(self.lib, self.movie_lib)
        with contextlib.ExitStack() as scope:
            for client in (lib, movie_lib):
                if client is not None:
                    scope.enter_context(client.tags_cached())
            scan = self._scan(lib, movie_lib)
        if movie_lib is not None:
            self.movie_lib._movies_cache = movie_lib._movies_cache
        return scan

    def _scan(self, lib, movie_lib):
        safe, blocked, total_series, candidates = dry_run_report.evaluate(
            lib)
        tv = {"safe": safe, "blocked": blocked, "total": total_series,
             "candidates": candidates}

        movies = None
        if movie_lib is not None:
            m_safe, m_blocked, m_total = _gather_movies(movie_lib)
            movies = {"safe": m_safe, "blocked": m_blocked, "total": m_total}

        # The second list, judged by its own rules; safe titles stay where
        # they are.
        old = stale.scan(lib, movie_lib, {
            "tv": {i["id"] for i in safe},
            "movie": {i["id"] for i in (movies or {}).get("safe", [])}})
        for key, section in (("tv", tv), ("movies", movies)):
            if section is not None:
                section["stale"] = old[key]
                section["stale_error"] = old["errors"].get(key)

        # Does the configured watcher match anyone Tautulli has history
        # for? One extra bulk call; None (unknown) if it cannot be asked.
        try:
            names = broomarr._friendly_names(lib.watch_index())
            watcher_matched = any(lib.matches_watcher(n) for n in names)
        except broomarr.SERVICE_ERRORS:
            watcher_matched = None

        seerr.mark({"tv": tv, "movies": movies}, seerr.requested(self.cfg or {}))

        self._backfill_protected()

        self.last_scan = {"scanned_at": time.time(), "tv": tv,
                          "movies": movies, "watcher": self.lib.watcher,
                          "watcher_matched": watcher_matched}
        _atomic_write_json(config.LAST_SCAN_PATH, self.last_scan)
        self.service_error = None
        return self.last_scan

    def _backfill_protected(self):
        """Fill external ids missing from the protected list. Best effort:
        a failure leaves the list as it was and never fails the scan."""
        try:
            path = self.protected_path()
            entries = protect.load(path)
            for kind, field, client, listing in (
                    ("tv", "tvdbId", self.lib, "series"),
                    ("movie", "tmdbId", self.movie_lib, "movies")):
                if client is not None and any(
                        e["kind"] == kind and not e.get(field)
                        for e in entries):
                    protect.backfill(path, kind, getattr(client, listing)())
        except (protect.ProtectedFileError, OSError):
            pass

    def check_health(self, by=None, ip=None):
        """check_health_once, logged: the person who pressed Recheck, the
        outcome, and which services answered (no error text, which can
        carry a URL)."""
        started = time.time()
        actionlog.log("health", "start", by, ip)
        try:
            results = self._check_health_once()
        except Exception as exc:
            actionlog.log("health", "failed", by, ip,
                          duration_s=round(time.time() - started, 1),
                          error=str(exc))
            raise
        actionlog.log("health", "ok", by, ip,
                      duration_s=round(time.time() - started, 1),
                      results=[{"service": name, "ok": bool(ok)}
                               for name, ok, _msg in results])
        return results

    def _check_health_once(self):
        """The --check output, as data instead of prints - one (ok, message)
        pair per service, plus the watcher-match line. Never writes
        anything; run on demand from the Dashboard, same as --check itself.
        """
        self.ensure_libraries()
        results = []
        friendly_names = set()
        # Reachability only: the library totals are not shown on the Services row.
        try:
            self.lib.series()
            results.append(("Sonarr", True, ""))
        except broomarr.SERVICE_ERRORS as exc:
            results.append(("Sonarr", False, str(exc)))
        if self.movie_lib is not None:
            try:
                self.movie_lib.movies()
                results.append(("Radarr", True, ""))
            except broomarr.SERVICE_ERRORS as exc:
                results.append(("Radarr", False, str(exc)))
        try:
            index = self.lib.watch_index()
            friendly_names = broomarr._friendly_names(index)
            results.append(("Tautulli", True,
                           plural(len(friendly_names),
                                  "viewer") + " in watch history"))
        except broomarr.SERVICE_ERRORS as exc:
            results.append(("Tautulli", False, str(exc)))
        watcher_ok = any(self.lib.matches_watcher(n) for n in friendly_names)
        results.append(("Watched by %s" % self.lib.watcher, watcher_ok,
                        "found in watch history" if watcher_ok
                        else "not found in watch history"))
        return results

    def drive_space(self):
        """(drives, unreadable) for the Dashboard's Media drive card. Reads
        only: each Sonarr and Radarr root folder list and disk-space list
        through the same request helpers the scan uses. A service that
        cannot be asked adds to `unreadable`; nothing is guessed."""
        self.ensure_libraries()
        roots, mounts, failed = [], [], 0
        services = [(self.lib, self.lib.sonarr)]
        if self.movie_lib is not None:
            services.append((self.movie_lib, self.movie_lib.radarr))
        for _client, ask in services:
            try:
                folders = ask("/api/v3/rootfolder")
                spaces = ask("/api/v3/diskspace")
                if not isinstance(folders, list) or not isinstance(spaces, list):
                    raise ValueError("not a list")
            except broomarr.SERVICE_ERRORS:
                failed += 1
                continue
            # A root row that is not an object has no path: it stays in the
            # list as None, so build() counts it as unreadable.
            roots.extend(row.get("path") if isinstance(row, dict) else None
                         for row in folders)
            mounts.extend(row for row in spaces if isinstance(row, dict))
        return drives.build(roots, mounts, failed)

    def queue(self):
        """A fresh Queue view of state/reclaim-queue.json - cheap, and
        always current, since nothing runs in the background to keep one
        in memory in sync.
        """
        return reclaim.Queue(config.QUEUE_PATH, config.HISTORY_PATH)

    def history(self):
        if not os.path.exists(config.HISTORY_PATH):
            return []
        with open(config.HISTORY_PATH, encoding="utf-8") as fh:
            return json.load(fh)

    def record_removal_actor(self, item_ids, username, since=None):
        """Stamp "removed_by" onto the history records for the given item
        ids - called right after a successful reclaim.execute() so an
        attributed history stays a GUI-layer concern, not something
        src/reclaim.py (stdlib-only, no notion of accounts) has to know
        about. Only fills in records that don't already have one, so this
        is safe to call even if it somehow ran twice for the same ids.
        """
        if (not item_ids and since is None) \
                or not os.path.exists(config.HISTORY_PATH):
            return
        with open(config.HISTORY_PATH, encoding="utf-8") as fh:
            history = json.load(fh)
        id_set = set(item_ids or ())
        changed = False
        for record in history:
            # `since` covers a run that stopped partway and returned no ids.
            mine = (record.get("item_id") in id_set if since is None
                    else record.get("removed_at", 0) >= since)
            if mine and "removed_by" not in record:
                record["removed_by"] = username
                changed = True
        if changed:
            _atomic_write_json(config.HISTORY_PATH, history)

    def remove(self, kind, item, by=None, ip=None):
        """The one press behind Remove, after its confirm box: record the item
        locally (flag_item, which refuses keep-tagged titles), then run
        reclaim.execute() on it at once. Every interlock in execute() still
        applies, including the fresh live re-verify. Returns execute()'s
        {"removed": [...]}. Only the GUI's do_remove() calls this. The run
        is closed in the action log, ok or refused or failed.
        """
        cfg = self.ensure_libraries()
        queue = self.queue()
        try:
            item_id = self._flag_current(queue, self.load_cached_scan(),
                                         kind, item)
            out = reclaim.execute(self.lib, self.movie_lib, queue,
                                  [item_id], cfg, request=self.request,
                                  actor=by, ip=ip)
        except Exception as exc:
            log_run_end("remove", by, ip, kind, 1, exc)
            raise
        log_run_end("remove", by, ip, kind, 1, removed=len(out["removed"]))
        return out

    def _flag_current(self, queue, scan, kind, item):
        """Queue one picked title for this run and return its id."""
        if item.get("verdict_kind") == "manual":
            return self._flag_manual(queue, scan, kind, item)
        # The page may be older than the latest scan: act on the current
        # entry, and only if it is still what the confirm box showed.
        section = (scan or {}).get("tv" if kind == "tv" else "movies") or {}
        # The list the person picked from decides which rules re-check it.
        listed = "stale" if item.get("verdict_kind") == "stale" else "safe"
        current = next((i for i in section.get(listed, [])
                        if i["id"] == item["id"]), None)
        if current is None or any(current.get(k) != item.get(k)
                                  for k in ("title", "size_gb")):
            raise reclaim.ReclaimError(
                "The list changed since this page loaded. Reload the page "
                "and try again.")
        self._cancel_pending(queue, kind, current["id"])
        return queue_cli.flag_item(self.lib, self.movie_lib, queue,
                                   scan, kind, current)

    def _flag_manual(self, queue, scan, kind, item):
        """Queue a "Not on a list" title the human confirmed they watched
        elsewhere. No scan list holds it, so the live checks in
        reclaim.refuse_manual_flag() (tick, protection, files, history,
        players snapshot) stand in for the list lookup; execute() still
        re-runs them at the press. Scan freshness (interlock 1) still
        applies through scanned_at.
        """
        evidence = dict(item, scanned_at=scan["scanned_at"] if scan else None)
        reclaim.refuse_manual_flag(self.lib, self.movie_lib, kind,
                                   item["id"], item["title"], evidence)
        self._cancel_pending(queue, kind, item["id"])
        return queue.flag(kind, item["id"], item["title"],
                          item.get("size_bytes", 0), evidence)

    @staticmethod
    def _cancel_pending(queue, kind, service_id):
        """An older record holds old figures and may be too stale to run."""
        for old_id, record in list(queue.items.items()):
            if (record["state"] == "PENDING" and record["kind"] == kind
                    and record["service_id"] == service_id):
                queue.cancel(old_id)

    def remove_many(self, kind, items, by=None, ip=None):
        """The one press behind a combined confirm: queue every picked title,
        then one execute() run, so its caps and canary cover the lot.
        Returns {"removed": [(title, disk)], "skipped": [(title, why)],
        "not_removed": [(title, why)]}, read back from the queue so a run
        that stops partway still says what went. Refusals and the run's end
        are written to the action log.
        """
        cfg = self.ensure_libraries()
        scan = self.load_cached_scan()
        queue = self.queue()
        out = {"removed": [], "skipped": [], "not_removed": []}
        ids = []
        done = {}
        for item in items:
            try:
                ids.append(self._flag_current(queue, scan, kind, item))
            except reclaim.ReclaimError as exc:
                out["skipped"].append((item["title"], str(exc)))
                log_refusal("remove", by, ip, str(exc), kind=kind,
                            title=item["title"])
        stopped, caught = None, None
        if ids:
            try:
                done = reclaim.execute(self.lib, self.movie_lib, queue, ids,
                                       cfg, request=self.request, actor=by,
                                       ip=ip)
            except (reclaim.ReclaimError,
                    broomarr.ServiceUnreachable) as exc:
                stopped, caught = str(exc), exc
        for item_id in ids:
            record = queue.items[item_id]
            title = record["title"]
            if record["state"] == "REMOVED":
                out["removed"].append((title, record.get("disk")))
            elif record.get("reason"):
                out["skipped"].append((title, record["reason"]))
            else:
                out["not_removed"].append((title, stopped or "not removed"))
        if ids:
            log_run_end("remove", by, ip, kind, len(ids), caught,
                        removed=len(out["removed"]))
        if done.get("seerr"):
            out["seerr"] = [(queue.items[i]["title"], outcome, why)
                            for i, (outcome, why) in done["seerr"].items()]
        return out


def watcher_mismatch(scan):
    """Banner text when the scan found that the configured watcher matches
    no Tautulli user, else None. Display only: verdict() already blocks
    everything in that state; this just stops it reading as a clean result.
    A scan from before the field existed, or one that could not check,
    shows no banner (nothing is claimed either way).
    """
    if not scan or scan.get("watcher_matched") is not False:
        return None
    return ("The configured watcher %r matches no user in the Tautulli "
            "watch history, so no TV Show or Movie is listed as safe. A result "
            "of \"0 safe\" here is untrustworthy: it does not mean nothing "
            "is watched, it means nobody was recognised. Fix `watcher` in "
            "config/config.json (it must equal a Tautulli "
            "friendly name), then Scan." % scan.get("watcher", ""))


def format_age(days):
    if days is None:
        return "not scanned yet"
    if days < 1:
        return "scanned today"
    return "scanned %s ago" % plural(int(days), "day")
