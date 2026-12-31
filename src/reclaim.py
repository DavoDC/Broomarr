"""Broomarr's reclaim path - the record of a removal and the delete calls.

This is the only module in Broomarr that can write to Sonarr or Radarr.
`broomarr.py` stays read-only forever; this module imports it and calls
`Library.verdict()` / `MovieLibrary.verdict()`, never the other way round.
See docs/References/reclaim-backend-design.md section 3 for the full design
this file implements, including why each of the seven interlocks in
execute() exists.

The state machine has three stored states - PENDING, CANCELLED, REMOVED.
A person presses Remove in the GUI, confirms one dialog, and that press runs
flag() then execute() in one go. Nothing here is reachable without that
human press - there is no scheduler, no cron entry and no background thread
anywhere in this file.
"""

import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import actionlog
import broomarr
import build
import seerr
import stale

SECONDS_PER_DAY = broomarr.SECONDS_PER_DAY

# A hold_days key left in an existing config is ignored: there is no wait.
DEFAULT_MAX_SCAN_AGE_DAYS = 3
DEFAULT_MAX_ITEMS = 20
DEFAULT_MAX_BYTES = 250_000_000_000  # 250 GB
# Both apps delete the files after answering the DELETE, so look again.
DISK_CHECKS = 5


class ReclaimError(Exception):
    """Raised to abort an entire execute() run. Every raise site names
    which interlock refused and why - see execute() below.
    """


def _clear_seerr(cfg, record, live, disk, fetch, request, status):
    """(outcome, why) from seerr.clear(), or (None, None). Only once the files
    are gone: Seerr must not offer a title that is still on disk."""
    if disk == "left":
        return None, None
    return seerr.clear(cfg, record["kind"], live.get("tmdbId"),
                       tvdb_id=live.get("tvdbId"), fetch=fetch,
                       request=request, status=status)


# One lock for every read-merge-write of the queue and history files, shared
# by all Queue objects in the process (the GUI makes a fresh one per call).
_STORE_LOCK = threading.RLock()
# Windows refuses os.replace while another handle holds the target open,
# so a busy file gets a few short retries before the error is raised.
_REPLACE_TRIES = 5


def _atomic_write_json(path, data):
    """Write JSON to path via a uniquely named sibling temp file plus
    os.replace, so a crash mid-write leaves either the old file or the new
    one, never a half-written one. Each call gets its own temp name, so two
    writers never share one file, and a PermissionError from os.replace is
    retried briefly. The temp file is removed if the write never lands.
    """
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=os.path.basename(path) + ".",
                                    suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        for attempt in range(1, _REPLACE_TRIES + 1):
            try:
                os.replace(tmp_path, path)
                return
            except PermissionError:
                if attempt == _REPLACE_TRIES:
                    raise
                time.sleep(0.05 * attempt)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def http_request(url, method, headers=None, payload=None):
    """The one write-capable HTTP call in Broomarr. Deliberately its own
    function rather than a generalisation of broomarr.http_get, so that
    no code path reachable from broomarr.py can issue a non-GET request
    even by accident - see test_broomarr_module_issues_no_non_get_request.
    A 200 or 202 with an empty body is success for both Sonarr and Radarr.
    """
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(broomarr.direct_url(url), data=data,
                                 headers=headers or {},
                                 method=method)
    with urllib.request.urlopen(req, timeout=120) as response:
        body = response.read().decode("utf-8").strip()
    return json.loads(body) if body else None


class Queue:
    """The removal queue, backed by state/reclaim-queue.json, plus the
    append-only removal history at state/reclaim-history.json. Both files
    are written atomically - see _atomic_write_json().
    """

    def __init__(self, queue_path, history_path, now=None):
        self.path = queue_path
        self.history_path = history_path
        self._now = now
        self.items = {}
        self._next_id = 1
        self._dirty_ids = set()
        self._load()

    def now(self):
        if self._now is not None:
            return self._now
        import datetime
        return datetime.datetime.now(datetime.timezone.utc)

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            # A corrupt or truncated state/reclaim-queue.json must not
            # take down every page for whoever opens it next - treat it
            # as an empty queue rather than raising a bare traceback out
            # of the GUI's page-build code. Never overwrites the bad file
            # itself: the next successful flag()/cancel() only ever
            # writes the items this instance touches (see _save()), so
            # the corrupt bytes stay on disk for a human to inspect
            # rather than being silently replaced.
            self.items = {}
            self._next_id = 1
            return
        self.items = data.get("items", {})
        self._next_id = data.get("next_id", 1)

    def _save(self):
        """Reload-then-merge, not a blind overwrite. NiceGUI hands out a
        fresh Queue per open browser tab over the same file (see
        gui/data.Data.queue()), so this instance's in-memory self.items
        can already be stale by the time it saves. Re-reading the file
        immediately before writing and merging only the items THIS
        instance itself changed - tracked in self._dirty_ids by flag(),
        cancel(), return_to_pending() and mark_removed() - means a
        concurrent writer's change to a different item is never silently
        discarded. next_id only ever grows, so two instances flagging
        around the same time still land on distinct ids.
        """
        with _STORE_LOCK:
            on_disk_items, on_disk_next_id = {}, 1
            if os.path.exists(self.path):
                try:
                    with open(self.path, encoding="utf-8") as fh:
                        on_disk = json.load(fh)
                    on_disk_items = on_disk.get("items", {})
                    on_disk_next_id = on_disk.get("next_id", 1)
                except json.JSONDecodeError:
                    # Same corrupt-file tolerance as _load() (audit finding): a file
                    # that cannot be parsed is treated as empty rather than letting a stale bad file block
                    # every future flag()/cancel()/mark_removed() forever.
                    # This instance's own in-memory items (self.items,
                    # self._next_id, both already validated at __init__ time)
                    # are what actually gets written below instead.
                    # An unreadable file (OSError) is NOT treated as empty:
                    # that would write back only this instance's items and
                    # drop every other record, so the save raises instead.
                    on_disk_items, on_disk_next_id = {}, self._next_id

            merged_items = dict(on_disk_items)
            for item_id in self._dirty_ids:
                merged_items[item_id] = self.items[item_id]
            merged_next_id = max(self._next_id, on_disk_next_id)

            _atomic_write_json(self.path,
                               {"items": merged_items,
                                "next_id": merged_next_id})
            self.items = merged_items
            self._next_id = merged_next_id

    def flag(self, kind, service_id, title, size_bytes, evidence):
        """Add one item to the queue as PENDING. Writes no request to any
        service - flagging is purely local state. Returns the new item id.

        Deduped against an existing PENDING record for the same (kind,
        service_id): a second flag click on the same title before a
        re-render lands must not create a second queue entry pointing at
        the same Sonarr/Radarr id - both would eventually come due, both
        would pass re-verification, and the second one's pre-delete
        re-read would hit the "no longer found" path once the first
        delete already happened. Once that record is no longer PENDING
        (cancelled or removed), the same id is flaggable again.
        """
        with _STORE_LOCK:
            # Another Queue may have flagged since this one loaded: take the
            # file as truth before deduping and before choosing an id, or two
            # Queues hand out the same id and one record overwrites the other.
            self._reload_locked()
            for existing_id, record in self.items.items():
                if (record["state"] == "PENDING"
                        and record["kind"] == kind
                        and record["service_id"] == service_id):
                    return existing_id

            item_id = str(self._next_id)
            self._next_id += 1
            self.items[item_id] = {
                "kind": kind,
                "service_id": service_id,
                "title": title,
                "size_bytes": size_bytes,
                "flagged_at": self.now().timestamp(),
                "evidence": evidence,
                "state": "PENDING",
                "reason": None,
            }
            self._dirty_ids.add(item_id)
            self._save()
            return item_id

    def _reload_locked(self):
        """Adopt the on-disk items and next_id. Caller holds _STORE_LOCK.
        A file that cannot be parsed leaves the in-memory view alone."""
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError:
            return
        self.items = data.get("items", {})
        self._next_id = max(self._next_id, data.get("next_id", 1))

    def cancel(self, item_id):
        """Mark a PENDING item CANCELLED without deleting anything. Always
        one click, never a confirmation.
        """
        self.items[item_id]["state"] = "CANCELLED"
        self._dirty_ids.add(item_id)
        self._save()

    def return_to_pending(self, item_id, reason):
        """An item that failed live re-verification stays PENDING with the
        new reason, and is not deleted - see execute() interlock 3.
        """
        record = self.items[item_id]
        record["state"] = "PENDING"
        record["reason"] = reason
        self._dirty_ids.add(item_id)
        self._save()

    def set_disk(self, item_id, outcome):
        """Store what disk_outcome() saw on the record and its history line."""
        self._note(item_id, "disk", outcome)

    def set_seerr(self, item_id, outcome):
        """Store what clearing Seerr did, like set_disk()."""
        self._note(item_id, "seerr", outcome)

    def set_seerr_id(self, item_id, tmdb_id):
        """Keep the Seerr page's id, so History can still link to it."""
        self._note(item_id, "seerr_id", tmdb_id)

    def _note(self, item_id, key, outcome):
        with _STORE_LOCK:
            self.items[item_id][key] = outcome
            self._dirty_ids.add(item_id)
            self._save()
            with open(self.history_path, encoding="utf-8") as fh:
                history = json.load(fh)
            for entry in reversed(history):
                if entry.get("item_id") == item_id:
                    entry[key] = outcome
                    break
            _atomic_write_json(self.history_path, history)

    def mark_removed(self, item_id):
        """Move one item to REMOVED and append it to history, immediately
        after its delete is confirmed - never batched to the end of the
        run. See execute() interlock 7.
        """
        with _STORE_LOCK:
            record = self.items[item_id]
            record["state"] = "REMOVED"
            record["removed_at"] = self.now().timestamp()
            record["build"] = build.STAMP
            self._dirty_ids.add(item_id)
            self._save()
            history = []
            if os.path.exists(self.history_path):
                with open(self.history_path, encoding="utf-8") as fh:
                    history = json.load(fh)
            history.append(dict(record, item_id=item_id))
            _atomic_write_json(self.history_path, history)


def _fetch_single(lib, movie_lib, record):
    """Re-read one item's own record directly from Sonarr or Radarr - not
    the bulk list, so a delete that already happened is visible as gone
    rather than served from a cache. Returns None if the service reports
    the record as no longer found - a 404, whether from a delete that
    already happened or a record that never existed.

    Calls lib.fetch()/movie_lib.fetch() directly rather than going
    through Library.sonarr()/MovieLibrary.radarr(), because those wrap
    every SERVICE_ERRORS entry (urllib.error.HTTPError included) into a
    generic OSError via _wrap_service_error(), which throws away the
    HTTP status code a 404 needs to be told apart from every other kind
    of failure. Anything other than a 404 still raises - as ReclaimError,
    never a bare OSError, so gui/main.py's do_execute() (which only
    catches ReclaimError) can show the user something instead of nothing.
    """
    if record["kind"] == "tv":
        client, service = lib, "Sonarr"
        base_url = lib.cfg["sonarr_url"]
        url = base_url.rstrip("/") + "/api/v3/series/%s" % record["service_id"]
        # arr-raw-ok: single-record read beside the delete path; migration pending
        headers = {"X-Api-Key": lib.cfg["sonarr_api_key"]}
    else:
        client, service = movie_lib, "Radarr"
        base_url = movie_lib.cfg["radarr_url"]
        url = base_url.rstrip("/") + "/api/v3/movie/%s" % record["service_id"]
        # arr-raw-ok: single-record read beside the delete path; migration pending
        headers = {"X-Api-Key": movie_lib.cfg["radarr_api_key"]}
    try:
        return client.fetch(url, headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise ReclaimError(
            "could not re-read %r from %s immediately before delete: %s"
            % (record["title"], service, exc)) from exc
    except broomarr.SERVICE_ERRORS as exc:
        raise ReclaimError(
            "could not re-read %r from %s immediately before delete: %s"
            % (record["title"], service, exc)) from exc


def _identity_mismatch(record, live):
    """None if the live Sonarr/Radarr record's identity still matches
    what was flagged, otherwise a string naming the mismatch. Guards
    against a service id being reused - a database restore, a
    remove-and-re-add - which would otherwise resolve a week-old flag to
    a different title entirely while every existing interlock (all of
    which key purely on service_id) passes it through unchanged.

    TV compares tvdbId; movies compare (title, year) - the same two
    identities the rest of the repo already treats as the real key
    (_movie_key(), and tvdbId in explain()/dry_run_report). Only compares
    when both sides actually have a value - older evidence or a record
    missing the field skips the check rather than false-alarming on an
    absence that was never a claim of identity in the first place.
    """
    evidence = record["evidence"]
    if record["kind"] == "tv":
        flagged_tvdb = evidence.get("tvdb_id")
        live_tvdb = live.get("tvdbId")
        if (flagged_tvdb is not None and live_tvdb is not None
                and flagged_tvdb != live_tvdb):
            return ("tvdb id changed from %r to %r since this was flagged "
                    "- this Sonarr id no longer refers to the same show"
                    % (flagged_tvdb, live_tvdb))
        return None
    flagged_title = evidence.get("title")
    flagged_year = evidence.get("year")
    live_title = live.get("title")
    live_year = live.get("year")
    if (flagged_title is not None and flagged_year is not None
            and live_title is not None and live_year is not None
            and (flagged_title, flagged_year) != (live_title, live_year)):
        return ("title/year changed from %r (%s) to %r (%s) since this "
                "was flagged - this Radarr id no longer refers to the "
                "same film"
                % (flagged_title, flagged_year, live_title, live_year))
    return None


def refuse_if_keep(lib, movie_lib, kind, service_id, title):
    """Flag-time guard: raise ReclaimError unless the item's LIVE Sonarr or
    Radarr record is readable and carries no keep tag. Re-reads the single
    record (never a cached bulk list) and fails closed - an unreadable or
    vanished record refuses just as a keep tag does. Called before anything
    is written to the queue.
    """
    record = {"kind": kind, "service_id": service_id, "title": title}
    live = _fetch_single(lib, movie_lib, record)
    if live is None:
        raise ReclaimError("refusing to flag %r: no longer found in the "
                           "service" % title)
    client = lib if kind == "tv" else movie_lib
    reason = client.keep_reason(live)
    if reason:
        raise ReclaimError("refusing to flag %r: %s" % (title, reason))
    return live


def _reverify(lib, movie_lib, record):
    """Re-run verdict() against live Sonarr/Radarr and Tautulli data right
    now, from scratch - this can disagree with the evidence captured at
    press time, so it is re-checked here. See interlock 3.

    Raises ReclaimError (rather than returning False, [reason]) on an
    identity mismatch - this is not "the show became unsafe," which the
    ordinary return-to-PENDING path exists for, but "this id no longer
    means what the human confirmed," which aborts the whole run.
    """
    # Which rules put it on a list: none recorded is the safe list, "stale"
    # the stale list. Anything else is unknown and blocks.
    kind_of_verdict = record["evidence"].get("verdict_kind")
    if kind_of_verdict == "manual":
        return _reverify_manual(lib, movie_lib, record)
    if kind_of_verdict not in (None, "stale"):
        return False, ["unknown kind of verdict: %r" % kind_of_verdict]
    stale_item = kind_of_verdict == "stale"
    if record["kind"] == "tv":
        all_series = lib.series()
        series = next((s for s in all_series
                       if s["id"] == record["service_id"]), None)
        if series is None:
            return False, ["no longer found in Sonarr"]
        mismatch = _identity_mismatch(record, series)
        if mismatch:
            raise ReclaimError("refusing %r: %s" % (record["title"], mismatch))
        keep = lib.keep_reason(series)
        if keep:
            return False, [keep]
        if stale_item:
            return stale.stale_verdict(lib, series,
                                       stale.read_history(lib))[:2]
        index = lib.watch_index()
        users = lib.users_for(series, index, all_series)
        return lib.verdict(series, users)
    movie = next((m for m in movie_lib.movies()
                 if m["id"] == record["service_id"]), None)
    if movie is None:
        return False, ["no longer found in Radarr"]
    mismatch = _identity_mismatch(record, movie)
    if mismatch:
        raise ReclaimError("refusing %r: %s" % (record["title"], mismatch))
    keep = movie_lib.keep_reason(movie)
    if keep:
        return False, [keep]
    if stale_item:
        return stale.stale_verdict(movie_lib, movie,
                                   stale.read_history(movie_lib))[:2]
    index = movie_lib.movie_watch_index()
    key = broomarr._movie_key(movie)
    users = index.get(key, {}) if key is not None else {}
    return movie_lib.verdict(movie, users)


def _shares_history(tv, record, other):
    """True if a history row could belong to either of these two titles. A
    film whose year is unknown could be either."""
    if not stale._names(record) & stale._names(other):
        return False
    if tv:
        return True
    year = broomarr._to_int(record.get("year"))
    other_year = broomarr._to_int(other.get("year"))
    return year is None or other_year is None or abs(year - other_year) <= 1


def manual_plays(client, record, all_records, read=None):
    """([every play of this title, partial ones included], None), or
    (None, why the history cannot be trusted). Manual removal is the only
    caller: the human judges these plays, so a list that may be incomplete or
    may belong to another title must block, never read as "no play".
    `read` returns the history, for a search that reads it once.
    """
    tv = client.KIND == "tv"
    if not tv and broomarr._movie_key(record) is None:
        return None, "it has no usable title and year to match history with"
    if any(other.get("id") != record.get("id")
           and _shares_history(tv, record, other) for other in all_records):
        return None, ("another title has the same name - cannot tell their "
                      "watch history apart")
    try:
        history = read() if read else stale.read_history(client)
        names = stale._names(record)
        if tv:
            claimed = set().union(*[stale._names(s) for s in all_records])
            plays = [p for p in history.plays
                     if stale.normal_title(p.title) in names
                     or (stale.normal_title(p.title) not in claimed
                         and stale._ids_match(client, record, p.rating_key))]
        else:
            plays = [p for p in history.plays
                     if stale._same_film(record, names, p)]
            plays += [p for p in stale._unclaimed(client, all_records, history)
                      if stale._ids_match(client, record, p.rating_key)]
    except Exception as exc:  # fail closed: any read error blocks
        return None, "watch history cannot be read: %s" % exc
    return plays, None


def plays_snapshot(plays):
    """Comparable record of the plays the confirmation showed: any new or
    changed play, partial ones included, changes it. Lists, sorted, so order
    and the JSON round trip through the queue never change equality."""
    return sorted(([p.user, p.title, str(p.rating_key),
                    list(p.episode) if p.episode else None, p.when,
                    p.status, p.seconds, p.percent] for p in plays), key=repr)


def _reverify_manual(lib, movie_lib, record):
    """Live checks for a title that is on no list ("Not on a list"),
    removable only on the human's confirmation that they watched it
    elsewhere. Every check re-reads Sonarr/Radarr/Tautulli now and fails
    closed: a missing tick, a protected or keep-tagged title, no file on
    disk, history that cannot be trusted (see manual_plays()), or plays
    that differ from the snapshot the human confirmed all block.
    """
    evidence = record["evidence"]
    if evidence.get("watched_elsewhere") is not True:
        return False, ["not confirmed: the watched elsewhere box was not "
                       "ticked"]
    is_tv = record["kind"] == "tv"
    client = lib if is_tv else movie_lib
    live_all = lib.series() if is_tv else movie_lib.movies()
    live = next((r for r in live_all
                 if r["id"] == record["service_id"]), None)
    if live is None:
        return False, ["no longer found in %s"
                       % ("Sonarr" if is_tv else "Radarr")]
    mismatch = _identity_mismatch(record, live)
    if mismatch:
        raise ReclaimError("refusing %r: %s" % (record["title"], mismatch))
    blocked = client.keep_reason(live) or client.protected_reason(live)
    if blocked:
        return False, [blocked]
    if is_tv:
        try:
            _missing, _upcoming, on_disk = lib.episode_facts(live["id"])
        except broomarr.UnreadableFacts as exc:
            return False, ["episode files cannot be read: %s" % exc]
        if not on_disk:
            return False, ["no files on disk"]
    elif not live.get("hasFile"):
        return False, ["no files on disk"]
    plays, why = manual_plays(client, live, live_all)
    if why:
        return False, [why]
    if plays_snapshot(plays) != evidence.get("players"):
        return False, ["players or played episodes changed since you "
                       "confirmed - nothing removed, check it again"]
    return True, []


def refuse_manual_flag(lib, movie_lib, kind, service_id, title, evidence):
    """Flag-time check: the same live checks execute() re-runs at the press,
    so a manual item that would be refused never reaches the queue."""
    record = {"kind": kind, "service_id": service_id, "title": title,
              "evidence": evidence}
    ok, reasons = _reverify_manual(lib, movie_lib, record)
    if not ok:
        raise ReclaimError("refusing to flag %r: %s"
                           % (title, "; ".join(reasons)))


def _arr_get(lib, movie_lib, record, path):
    """GET one path from the app that holds this record."""
    if record["kind"] == "tv":
        client, prefix = lib, "sonarr"
    else:
        client, prefix = movie_lib, "radarr"
    url = client.cfg[prefix + "_url"].rstrip("/") + path
    # arr-raw-ok: read-only checks beside the delete path; migration pending
    headers = {"X-Api-Key": client.cfg[prefix + "_api_key"]}
    return client.fetch(url, headers)


def _folder_listed(lib, movie_lib, record, folder):
    """True or False as the app itself lists the folder inside its parent,
    None if it cannot say. Asks the app, not this machine's filesystem, so
    it works when the app runs in a container or on another host. An
    unreadable parent also lists as empty, so only a True before the delete
    makes a later False mean anything.
    """
    folder = (folder or "").rstrip("/\\")
    cut = max(folder.rfind("/"), folder.rfind("\\"))
    if cut < 0:
        return None
    query = urllib.parse.urlencode({"path": folder[:cut + 1],
                                    "includeFiles": "false"})
    try:
        listing = _arr_get(lib, movie_lib, record,
                           "/api/v3/filesystem?" + query)
        return any(entry["path"].rstrip("/\\") == folder
                   for entry in listing["directories"])
    except Exception:
        # A failed check must never fail a removal; it reports "unknown".
        return None


def _recycle_bin(lib, movie_lib, record):
    """The app's recycle bin path, "" if it has none, None if unreadable."""
    try:
        return _arr_get(lib, movie_lib, record,
                        "/api/v3/config/mediamanagement")["recycleBin"] or ""
    except Exception:
        return None


def disk_outcome(lib, movie_lib, record, folder, seen_before, sleep):
    """What happened to the files of a title just deleted:
    "left" - its folder is still there; "recycled" - the folder is gone but
    the app moves deletions to a recycle bin, so no space is freed yet;
    "freed" - gone, with no recycle bin; "unknown" - could not tell.
    """
    if not seen_before:
        return "unknown"
    for attempt in range(DISK_CHECKS):
        if attempt:
            sleep(1)
        listed = _folder_listed(lib, movie_lib, record, folder)
        if listed is not True:
            break
    if listed:
        return "left"
    recycle_bin = _recycle_bin(lib, movie_lib, record)
    if listed is None or recycle_bin is None:
        return "unknown"
    return "recycled" if recycle_bin else "freed"


def _delete_url_and_headers(cfg, record):
    if record["kind"] == "tv":
        url = ("%s/api/v3/series/%s?deleteFiles=true"
              "&addImportListExclusion=false"
              % (cfg["sonarr_url"].rstrip("/"), record["service_id"]))
        # arr-raw-ok: delete request: arrkit's write cage does not allow series or movie deletion
        headers = {"X-Api-Key": cfg["sonarr_api_key"]}
    else:
        url = ("%s/api/v3/movie/%s?deleteFiles=true"
              "&addImportExclusion=false"
              % (cfg["radarr_url"].rstrip("/"), record["service_id"]))
        # arr-raw-ok: delete request: arrkit's write cage does not allow series or movie deletion
        headers = {"X-Api-Key": cfg["radarr_api_key"]}
    return url, headers


def _removal_details(record):
    return {"title": record["title"], "kind": record["kind"],
            "service_id": record["service_id"],
            "size_bytes": record["size_bytes"]}


def execute(lib, movie_lib, queue, item_ids, cfg, request=http_request,
            sleep=time.sleep, actor=None, ip=None, seerr_fetch=None,
            seerr_status=None):
    """Run every interlock, in order, then delete. Aborts the whole run
    - raises ReclaimError, deletes nothing - on any interlock failure
    except live re-verification, which instead leaves just the items that
    failed it PENDING (not deleted) and continues with whatever remains safe.
    Called only from a human's Remove press and confirm; cfg hold_days, if
    present, is ignored.

    Returns {"removed": [item_id, ...]} - the ids actually deleted, in
    the order they were deleted (canary first) - and, when anything was
    verified, "disk": {item_id: disk_outcome()} for the deleted ones.
    """
    max_scan_age_days = cfg.get("max_scan_age_days", DEFAULT_MAX_SCAN_AGE_DAYS)
    max_items = cfg.get("max_items", DEFAULT_MAX_ITEMS)
    max_bytes = cfg.get("max_bytes", DEFAULT_MAX_BYTES)
    now_ts = queue.now().timestamp()

    def bookkeep(save, *args, record):
        """One queue save after a real delete. A failure is logged here and
        never raised: the delete already happened, so the run must go on."""
        try:
            save(*args)
        except OSError as exc:
            actionlog.log("bookkeeping", "failed", actor, ip,
                          stage=save.__name__, error=str(exc),
                          **_removal_details(record))

    # Interlock 1: scan freshness. A verdict computed before the watcher
    # started a rewatch must not be acted on days later.
    for item_id in item_ids:
        record = queue.items[item_id]
        scanned_at = record["evidence"].get("scanned_at")
        if scanned_at is None or (now_ts - scanned_at
                                  > max_scan_age_days * SECONDS_PER_DAY):
            raise ReclaimError(
                "refusing %r: scan backing this item is stale or missing"
                % record["title"])

    # Interlock 2: state. Only a PENDING item can be executed - a cancelled
    # or already-removed item is refused outright, never re-run.
    for item_id in item_ids:
        if queue.items[item_id]["state"] != "PENDING":
            raise ReclaimError(
                "refusing %r: item is %s, not PENDING"
                % (queue.items[item_id]["title"],
                   queue.items[item_id]["state"]))

    # Interlock 3: re-verify against live services. Anything that no
    # longer comes back safe stays PENDING with its reason, is not
    # deleted, and is excluded from the rest of this run. MovieLibrary
    # remembers Radarr's list from the last scan, so drop it first.
    if movie_lib is not None:
        movie_lib.refresh()
    verified_ids = []
    for item_id in item_ids:
        record = queue.items[item_id]
        try:
            safe, reasons = _reverify(lib, movie_lib, record)
        except ReclaimError:
            # An identity mismatch, not an ordinary re-verify failure -
            # abort the whole run rather than quietly returning this one
            # item to PENDING. See _identity_mismatch().
            raise
        except Exception as exc:
            safe, reasons = False, ["could not re-verify live: %s" % exc]
        if safe:
            verified_ids.append(item_id)
        else:
            queue.return_to_pending(item_id, "; ".join(reasons))

    if not verified_ids:
        return {"removed": []}

    # Interlock 4: cap. Abort the whole run rather than truncating it -
    # truncating lets sort order pick the victims of a run that was
    # never supposed to happen at this size at all.
    total_bytes = sum(queue.items[i]["size_bytes"] for i in verified_ids)
    if len(verified_ids) > max_items or total_bytes > max_bytes:
        raise ReclaimError(
            "refusing this run: cap exceeded (%d items, %d bytes)"
            % (len(verified_ids), total_bytes))

    # Interlock 5: canary. The smallest item goes alone first; only once
    # it is confirmed gone does the rest of the run proceed.
    ordered_ids = sorted(verified_ids,
                        key=lambda i: queue.items[i]["size_bytes"])

    removed = []
    disk = {}
    cleared = {}
    for position, item_id in enumerate(ordered_ids):
        record = queue.items[item_id]

        # Interlock 6: per-item re-read immediately before the call, in
        # case the record changed since interlock 3 ran.
        current = _fetch_single(lib, movie_lib, record)
        if current is None:
            raise ReclaimError(
                "refusing %r: no longer found immediately before delete"
                % record["title"])
        mismatch = _identity_mismatch(record, current)
        if mismatch:
            raise ReclaimError("refusing %r: %s" % (record["title"], mismatch))

        folder = current.get("path")
        seen_before = _folder_listed(lib, movie_lib, record, folder)

        url, headers = _delete_url_and_headers(cfg, record)
        actionlog.log("remove", "start", actor, ip, **_removal_details(record))
        try:
            request(url, "DELETE", headers=headers)
        except Exception as exc:
            actionlog.log("remove", "failed", actor, ip,
                          error=str(exc), **_removal_details(record))
            raise ReclaimError("delete failed for %r: %s"
                               % (record["title"], exc)) from exc

        if position == 0:
            # Canary verification: confirm the service actually reports
            # it gone before trusting the rest of the run to the same
            # delete call. A systematically broken call must cost one
            # item, not the whole run.
            still_there = _fetch_single(lib, movie_lib, record)
            if still_there is not None:
                raise ReclaimError(
                    "canary failed: %r still reported present after "
                    "delete - stopping the run" % record["title"])

        # Interlock 7: record immediately, not at the end of the run, so
        # a crash mid-run leaves a truthful account of what is already gone.
        # The delete has happened: a failed bookkeeping save below is logged
        # and the run carries on, so the Seerr clear is never skipped.
        bookkeep(queue.mark_removed, item_id, record=record)
        removed.append(item_id)
        disk[item_id] = disk_outcome(lib, movie_lib, record, folder,
                                     seen_before, sleep)
        bookkeep(queue.set_disk, item_id, disk[item_id], record=record)
        actionlog.log("remove", "ok", actor, ip, result="removed",
                      **_removal_details(record))

        outcome, why = _clear_seerr(cfg, record, current, disk[item_id],
                                    seerr_fetch, request, seerr_status)
        if outcome:
            cleared[item_id] = (outcome, why)
            bookkeep(queue.set_seerr, item_id, outcome, record=record)
            if outcome != "absent" and current.get("tmdbId"):
                bookkeep(queue.set_seerr_id, item_id, current["tmdbId"],
                         record=record)
            actionlog.log("seerr-clear", "failed" if why else "ok", actor, ip,
                          result=outcome, error=why,
                          **_removal_details(record))

    return {"removed": removed, "disk": disk, "seerr": cleared}
