"""Demo mode: the GUI on invented fixture data, with no network (GUI-1).

Every title and user name here is made up. A fresh temp state dir is
seeded by running the real scan against a fake service layer, so the
safe/blocked split and every reason string still come from the real
verdict() functions. The fake layer only answers GET; anything else goes
through `DemoServices.request`, which records the call and sends nothing.

No NiceGUI import here, so tests can build a demo store directly.
"""
import json
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse

from gui import access_log, config, data, perflog
import actionlog
import protect

DEMO_PORT = 0  # D14: demo, fixture and test servers bind a free port and print it
DAY = 86400
WATCHER = "demo_viewer"

DEMO_CFG = {
    "sonarr_url": "http://demo-sonarr.invalid",
    "sonarr_api_key": "demo",
    "radarr_url": "http://demo-radarr.invalid",
    "radarr_api_key": "demo",
    "tautulli_url": "http://demo-tautulli.invalid",
    "tautulli_api_key": "demo",
    "watcher": WATCHER,
    "hold_days": 7,
}


def free_port():
    """A currently free loopback port (what port 0 resolves to)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


LISTEN_RE = re.compile(r"demo listening on \S+:(\d+)/")


def spawn(scenario=None, cwd=None, timeout=40):
    """Start `python -m gui.main --demo` on a free port and return
    (process, port), reading the port from the line the server prints.
    The caller terminates the process."""
    argv = [sys.executable, "-u", "-m", "gui.main", "--demo"]
    if scenario:
        argv += ["--demo-scenario", scenario]
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("NICEGUI", "PYTEST", "BROOMARR_WATCH"))}
    proc = subprocess.Popen(argv, cwd=cwd or config.REPO_ROOT, env=env,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            creationflags=getattr(
                                subprocess, "CREATE_NO_WINDOW", 0))
    lines = queue.Queue()

    def pump():
        for line in proc.stdout:
            lines.put(line)
        lines.put("")

    # readline blocks, so it runs on a thread: a silent server must still time out.
    threading.Thread(target=pump, daemon=True).start()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            line = lines.get(timeout=max(0.0, end - time.monotonic()))
        except queue.Empty:
            break
        if not line:
            break
        found = LISTEN_RE.search(line)
        if found:
            return proc, int(found.group(1))
    proc.terminate()
    raise OSError("the demo server did not report its port")


def check_port(port, live_cfg):
    """Refuse the live GUI port so a demo can never shadow or be mistaken
    for the real instance. Port 0 (the default) picks a free one."""
    live_port = config.gui_port(live_cfg or {})
    if port in (live_port, config.DEFAULT_GUI_PORT):
        raise SystemExit(
            "demo mode refuses port %d: it is the live GUI port. "
            "Omit --port to take a free one." % port)


class DemoServices:
    """Fake Sonarr, Radarr and Tautulli. `fetch` answers GET only;
    `request` records any other call and never sends it."""

    def __init__(self, now=None):
        self.now = now if now is not None else time.time()
        self.recorded = []
        self.deleted = set()  # (kind, id) a recorded DELETE 'removed'
        self.get_count = 0
        self.tags = {"tv": [], "movie": []}
        self.down = set()  # host names that refuse connections
        self._build()

    HOSTS = {"Sonarr": "demo-sonarr.invalid", "Radarr": "demo-radarr.invalid",
             "Tautulli": "demo-tautulli.invalid"}

    def take_down(self, service):
        """Make one fake service refuse every GET (demo and tests)."""
        self.down.add(self.HOSTS[service])

    def bring_up(self):
        self.down.clear()

    # -- fixtures ---------------------------------------------------------
    def _build(self):
        iso_old = "2020-01-01T00:00:00Z"
        gb = 10 ** 9

        def series(sid, title, ended, size_gb):
            return {"id": sid, "title": title, "ended": ended,
                    "path": "/demo/tv/" + title,
                    "titleSlug": title.lower().replace(" ", "-"),
                    "status": "ended" if ended else "continuing",
                    "tvdbId": 9000 + sid,
                    "statistics": {"sizeOnDisk": int(size_gb * gb)}}

        self.series = [
            series(1, "Harbor Lights", True, 12.0),
            series(2, "The Quiet Orchard", True, 8.0),
            series(3, "Salt Marsh Detectives", True, 20.0),
            series(4, "Copper Canyon", True, 15.0),
            series(5, "Tin Whistle Road", True, 6.5),
            series(6, "Midnight Ferry", False, 30.0),
        ]
        # series id -> list of (season, episode, has_file)
        shape = {
            1: [(1, n, True) for n in range(1, 7)],
            2: [(1, n, True) for n in range(1, 5)],
            3: [(1, n, True) for n in range(1, 9)],
            4: [(1, n, True) for n in range(1, 4)],
            5: [(1, 1, True), (1, 2, False), (1, 3, True)],
            6: [(1, n, True) for n in range(1, 4)],
        }
        self.episodes = {
            sid: [{"seasonNumber": s, "episodeNumber": e, "hasFile": f,
                   "airDateUtc": iso_old} for s, e, f in eps]
            for sid, eps in shape.items()}
        # Unwatched specials on two safe shows, so the popup's warning is on screen.
        for sid in (1, 3):
            self.episodes[sid] += [{"seasonNumber": 0, "episodeNumber": n, "hasFile": True,
                                    "airDateUtc": iso_old} for n in (1, 2)]

        def ep_rows(title, eps, days_ago):
            return [{"grandparent_title": title, "friendly_name": WATCHER,
                     "watched_status": 1, "parent_media_index": s,
                     "media_index": e,
                     "stopped": self.now - days_ago * DAY}
                    for s, e in eps]

        def all_eps(sid):
            return [(s, e) for s, e, _ in shape[sid]]

        self.episode_rows = (
            ep_rows("Harbor Lights", all_eps(1), 40)
            + ep_rows("The Quiet Orchard", all_eps(2), 60)
            + ep_rows("Salt Marsh Detectives", all_eps(3), 90)
            + ep_rows("Copper Canyon", [(1, 1), (1, 2)], 30)
            + ep_rows("Tin Whistle Road", all_eps(5), 3)
            + ep_rows("Midnight Ferry", all_eps(6), 20))

        def movie(mid, title, year, size_gb, has_file, status="released"):
            return {"id": mid, "title": title, "year": year,
                    "path": "/demo/movies/" + title,
                    "tmdbId": 8000 + mid,
                    "sizeOnDisk": int(size_gb * gb) if has_file else 0,
                    "hasFile": has_file, "status": status}

        # The Unwatched view: one show nobody played, one played once long ago,
        # one film nobody played.
        arrived = self._iso(200)
        for sid, title, size in ((7, "Lantern Keepers Club", 9.0),
                                 (8, "The Ninth Tidepool", 14.0)):
            self.series.append(dict(series(sid, title, True, size),
                                    added=arrived))
            self.episodes[sid] = [
                {"seasonNumber": 1, "episodeNumber": n, "hasFile": True,
                 "airDateUtc": iso_old} for n in (1, 2)]
        self.episode_rows.append(
            {"grandparent_title": "The Ninth Tidepool",
             "friendly_name": "demo_guest", "watched_status": 1,
             "parent_media_index": 1, "media_index": 1,
             "stopped": self.now - 150 * DAY})
        # Tautulli has to reach back past an arrival to say "never played".
        self.episode_rows.append(
            {"grandparent_title": "Old Tides", "friendly_name": WATCHER,
             "watched_status": 1, "parent_media_index": 1,
             "media_index": 1, "stopped": self.now - 600 * DAY})

        self.movies = [
            movie(101, "Paper Lanterns", 2019, 4.0, True),
            movie(102, "Glass Meridian", 2021, 6.0, True),
            movie(103, "Nightbloom", 2023, 0, False),
            dict(movie(104, "Quarry of Echoes", 2018, 5.0, True),
                 added=arrived, movieFile={"dateAdded": arrived}),
        ]
        self.movie_rows = [
            {"title": "Paper Lanterns", "year": 2019,
             "friendly_name": WATCHER, "watched_status": 1,
             "stopped": self.now - 50 * DAY},
            {"title": "Glass Meridian", "year": 2021,
             "friendly_name": WATCHER, "watched_status": 0.2,
             "stopped": self.now - 40 * DAY},
            {"title": "Old Harbour Reel", "year": 1994,
             "friendly_name": WATCHER, "watched_status": 1,
             "stopped": self.now - 600 * DAY},
        ]

    def _iso(self, days_ago):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ",
                             time.gmtime(self.now - days_ago * DAY))

    # -- awkward-state fixtures (WS-071) -------------------------------------
    def _add_series(self, title, size_gb, watched=True):
        """One ended one-episode series, fully watched 90 days ago (safe)
        unless `watched` is False (then nothing was watched: blocked)."""
        sid = max(s["id"] for s in self.series) + 1
        self.series.append({
            "id": sid, "title": title, "ended": True, "status": "ended",
            "path": "/demo/tv/" + title,
            "titleSlug": title.lower().replace(" ", "-"),
            "tvdbId": 9000 + sid,
            "statistics": {"sizeOnDisk": int(size_gb * 10 ** 9)}})
        self.episodes[sid] = [{"seasonNumber": 1, "episodeNumber": 1,
                               "hasFile": True,
                               "airDateUtc": "2020-01-01T00:00:00Z"}]
        if watched:
            self.episode_rows.append({
                "grandparent_title": title, "friendly_name": WATCHER,
                "watched_status": 1, "parent_media_index": 1,
                "media_index": 1, "stopped": self.now - 90 * DAY})

    def add_long_text(self):
        """Titles that stress wrapping: a sentence-long one, one unbroken
        token, and one with wide characters."""
        self._add_series(
            "The Extraordinarily Long Running Documentary Series About "
            "Everything That Ever Happened Near The Harbour Over Many "
            "Decades, Part One Of An Unfinished Anthology", 11.0)
        self._add_series("Unbroken" + "Token" * 16 + "End", 9.5)
        self._add_series("Wide ワイド 漢字 Title "
                         "Fixture", 7.0, watched=False)

    def add_many(self, count=320):
        """A library of hundreds of invented series, a third of them
        blocked (never watched)."""
        for n in range(count):
            self._add_series("Fixture Series %04d" % n,
                             1.0 + (n % 17) * 0.5, watched=(n % 3 != 0))

    def add_many_movies(self, count=450):
        """Hundreds of invented films for the speed budget: a third of them
        never watched (blocked), the rest watched by the demo viewer (safe)."""
        for n in range(count):
            mid = 1000 + n
            title = "Fixture Film %04d" % n
            year = 1950 + n % 70
            self.movies.append({
                "id": mid, "title": title, "year": year,
                "path": "/demo/movies/" + title,
                "tmdbId": 8000 + mid, "sizeOnDisk": int((1.0 + n % 9) * 10 ** 9),
                "hasFile": True, "status": "released"})
            if n % 3 != 0:
                self.movie_rows.append({
                    "title": title, "year": year, "friendly_name": WATCHER,
                    "watched_status": 1, "stopped": self.now - 50 * DAY})

    # -- the fake wire ----------------------------------------------------
    def fetch(self, url, headers=None):
        """GET only, by construction: the signature has no method."""
        self.get_count += 1
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc
        if host in self.down:
            raise urllib.error.URLError("connection refused")
        if parsed.path == "/api/v3/config/mediamanagement":
            return {"recycleBin": ""}
        if parsed.path == "/api/v3/filesystem":
            kind, rows = (("tv", self.series) if host == "demo-sonarr.invalid"
                          else ("movie", self.movies))
            return {"directories": [
                {"path": row["path"] + "/"} for row in rows
                if (kind, row["id"]) not in self.deleted]}
        # Sample drive: an 8.0 TB disk with 1.2 TB free (85% used).
        if parsed.path == "/api/v3/rootfolder" and host in (
                "demo-sonarr.invalid", "demo-radarr.invalid"):
            root = "/demo/tv" if host == "demo-sonarr.invalid" else "/demo/movies"
            return [{"id": 1, "path": root, "accessible": True}]
        if parsed.path == "/api/v3/diskspace" and host in (
                "demo-sonarr.invalid", "demo-radarr.invalid"):
            return [{"path": "/demo", "label": "Demo media",
                     "freeSpace": int(1.2 * 1024 ** 4),
                     "totalSpace": 8 * 1024 ** 4}]
        if parsed.path == "/api/v3/tag" and host != "demo-tautulli.invalid":
            return list(self.tags[
                "tv" if host == "demo-sonarr.invalid" else "movie"])
        if host == "demo-sonarr.invalid":
            if parsed.path == "/api/v3/series":
                return [x for x in self.series
                        if ("tv", x["id"]) not in self.deleted]
            single = self._single(parsed.path, "/api/v3/series/")
            if single is not None:
                return self._by_id("tv", self.series, single, url)
            if parsed.path == "/api/v3/episode":
                sid = int(urllib.parse.parse_qs(parsed.query)["seriesId"][0])
                if sid in self.episodes:
                    return self.episodes[sid]
            if parsed.path == "/api/v3/episodefile":
                sid = int(urllib.parse.parse_qs(parsed.query)["seriesId"][0])
                return [{"dateAdded": row["added"]} for row in self.series
                        if row["id"] == sid and row.get("added")]
        elif host == "demo-radarr.invalid":
            if parsed.path == "/api/v3/movie":
                return [x for x in self.movies
                        if ("movie", x["id"]) not in self.deleted]
            single = self._single(parsed.path, "/api/v3/movie/")
            if single is not None:
                return self._by_id("movie", self.movies, single, url)
        elif host == "demo-tautulli.invalid":
            query = urllib.parse.parse_qs(parsed.query)
            if query.get("cmd") == ["get_history"]:
                kind = query.get("media_type", [""])[0]
                rows = {"episode": self.episode_rows,
                        "movie": self.movie_rows}.get(kind)
                if rows is not None:
                    return {"response": {"data": {"data": rows}}}
        raise urllib.error.URLError("demo fixture has no answer for %s" % url)

    @staticmethod
    def _single(path, prefix):
        if path.startswith(prefix) and path[len(prefix):].isdigit():
            return int(path[len(prefix):])
        return None

    def _by_id(self, kind, rows, ident, url):
        for row in rows:
            if row["id"] == ident and (kind, ident) not in self.deleted:
                return row
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def request(self, url, method, headers=None, payload=None):
        """Stand-in for reclaim.http_request: record, never send. A
        recorded DELETE also marks the item gone in the fake services, so
        reclaim's canary re-read sees the 404 it expects."""
        self.recorded.append({"url": url, "method": method,
                              "payload": payload, "headers": headers})
        parsed = urllib.parse.urlparse(url)
        kind = "tv" if parsed.netloc == "demo-sonarr.invalid" else "movie"
        if method == "POST" and parsed.path == "/api/v3/tag":
            tag = {"id": len(self.tags[kind]) + 1, "label": payload["label"]}
            self.tags[kind].append(tag)
            return tag
        if method == "PUT" and parsed.path.endswith("/editor"):
            rows = self.series if kind == "tv" else self.movies
            ids = payload["seriesIds" if kind == "tv" else "movieIds"]
            for row in rows:
                if row["id"] in ids:
                    tags = set(row.get("tags") or [])
                    change = set(payload["tags"])
                    row["tags"] = sorted(tags | change
                                         if payload["applyTags"] == "add"
                                         else tags - change)
            return None
        if method == "DELETE":
            path = urllib.parse.urlparse(url).path
            for kind, prefix in (("tv", "/api/v3/series/"),
                                 ("movie", "/api/v3/movie/")):
                ident = self._single(path, prefix)
                if ident is not None:
                    self.deleted.add((kind, ident))
        return None


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2)


def _seed_queue_and_history(store, services):
    scan = store.load_cached_scan()
    by_title = {i["title"]: i for i in scan["tv"]["safe"]}
    now = services.now

    def record(title, flagged_days_ago):
        item = by_title[title]
        return {
            "kind": "tv", "service_id": item["id"], "title": title,
            "size_bytes": int(item["size_gb"] * 1e9),
            "flagged_at": now - flagged_days_ago * DAY,
            "evidence": dict(item, scanned_at=scan["scanned_at"]),
            "state": "PENDING", "reason": None,
        }

    if by_title:  # empty in the watcher-mismatch scenario: nothing is safe
        _write_json(config.QUEUE_PATH, {
            "items": {"1": record("Harbor Lights", 10),
                      "2": record("The Quiet Orchard", 2)},
            "next_id": 3})
    _write_json(config.HISTORY_PATH, [
        {"kind": "tv", "service_id": 90, "title": "Old Tides",
         "size_bytes": 9_000_000_000, "flagged_at": now - 40 * DAY,
         "evidence": {"safe": True, "reasons": [], "title": "Old Tides"},
         "state": "REMOVED", "reason": None,
         "removed_at": now - 30 * DAY, "item_id": "0",
         "removed_by": "demo_admin"},
        {"kind": "movie", "service_id": 91, "title": "Lantern Street (2015)",
         "size_bytes": 3_500_000_000, "flagged_at": now - 25 * DAY,
         "evidence": {}, "state": "REMOVED", "reason": None,
         "removed_at": now - 12 * DAY, "item_id": "00",
         "removed_by": "demo_admin"},
    ])


SCENARIOS = ("watcher-mismatch", "missing-config", "never-scanned",
             "service-down", "long-text", "huge-list", "in-flight",
             "perf-450")


def send_logs_to_state(state_dir):
    """Action, access and perf rows of a demo go to its state folder, never
    data/logs. Called before the first fixture scan: build() runs scans that
    write action rows, so this cannot wait for the server to start."""
    folder = os.path.join(state_dir, "logs")
    actionlog.set_directory(folder)
    access_log.set_directory(folder)
    perflog.set_directory(folder)


def build_missing_config(state_dir=None):
    """Scenario 'missing-config': a store whose config file does not exist,
    so every page shows the friendly config screen. No fixtures seeded."""
    if state_dir is None:
        state_dir = tempfile.mkdtemp(prefix="broomarr-demo-")
    os.makedirs(state_dir, exist_ok=True)
    config.set_state_dir(state_dir)
    send_logs_to_state(state_dir)
    store = data.Data(config_path=os.path.join(state_dir, "no-config.json"))
    store.protected_file = os.path.join(state_dir, "protected.json")
    return store


def seed_protected(store):
    """Fill the Protected tab for a demo server with a show the library has (a
    blocked one, so what reads as safe is unchanged)."""
    protect.add(store.protected_path(), "tv", 6, "Midnight Ferry", now=time.time())


def build(state_dir=None, scenario=None):
    """Seed `state_dir` (a fresh temp dir by default) and return
    (store, services). Points gui.config at that dir; the caller restores
    it with config.set_state_dir(previous) if it cares.

    scenario 'watcher-mismatch' configures a watcher who appears nowhere in
    the invented Tautulli history, so the scan runs for real and every
    show blocks."""
    import broomarr

    if state_dir is None:
        state_dir = tempfile.mkdtemp(prefix="broomarr-demo-")
    os.makedirs(state_dir, exist_ok=True)
    config.set_state_dir(state_dir)
    send_logs_to_state(state_dir)

    services = DemoServices()
    if scenario == "long-text":
        services.add_long_text()
    elif scenario == "huge-list":
        services.add_many()
    elif scenario == "perf-450":
        services.add_many_movies(450)
    cfg = dict(DEMO_CFG)
    cfg["protected_file"] = os.path.abspath(
        os.path.join(state_dir, "protected.json"))
    if scenario == "watcher-mismatch":
        cfg["watcher"] = "nobody_by_this_name"
    lib = broomarr.Library(cfg, fetch=services.fetch)
    movie_lib = broomarr.MovieLibrary(cfg, fetch=services.fetch)
    store = data.Data(cfg=cfg, lib=lib, movie_lib=movie_lib,
                      request=services.request)
    store.scenario = scenario
    if scenario == "never-scanned":
        return store, services  # no scan, empty queue and history
    store.run_scan()
    _seed_queue_and_history(store, services)
    if scenario == "in-flight":
        store.fixture_in_flight = True  # a scan that never finishes
    if scenario == "service-down":
        # Sonarr goes away after the first scan; a real Re-scan against it
        # fails and records the failure the way a live outage would.
        services.take_down("Sonarr")
        try:
            store.run_scan()
        except data.ServiceError:
            pass
    return store, services
