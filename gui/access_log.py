"""Access log (one JSON line per HTTP request) in data/logs/access.jsonl.

Each line holds exactly: time (ISO 8601 with offset), sha (running build), ip, method, path (no
query string), status, user_agent. Nothing else is read or written: no body,
no cookies, no auth headers, no tokens, no query string. The client address
is X-Forwarded-For's last entry only when the direct peer is loopback (the
tailnet proxy case), otherwise the peer itself.

The file rotates at 20 MB, keeping three backups (.1 newest to .3 oldest).
Every failure is swallowed: a logging error must never break a request, and
nothing is printed (the GUI may run under pythonw with no console). Pure ASGI,
standard library only, no NiceGUI and no safety logic.
"""
import datetime
import json
import os
import threading

import build

FILE_NAME = "access.jsonl"
MAX_BYTES = 20 * 1024 * 1024
KEEP = 3
LOOPBACK = ("127.0.0.1", "::1")

_lock = threading.Lock()


def client_address(headers, peer):
    """The client IP: the LAST X-Forwarded-For entry when the peer is
    loopback and the header has one, else the peer address. The last entry
    is the one the local proxy appended; the first is whatever the client
    sent, so it can be forged."""
    peer = peer or ""
    if peer in LOOPBACK:
        for key, value in headers.items():
            if str(key).lower() == "x-forwarded-for":
                last = str(value).split(",")[-1].strip()
                if last:
                    return last
                break
    return peer


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(
        timespec="seconds")


_directory = None


def set_directory(path):
    """Where the log goes when BROOMARR_ACCESS_LOG_DIR is not set. The demo
    points it at its temp state folder before its first request."""
    global _directory
    _directory = path


def default_dir():
    """BROOMARR_ACCESS_LOG_DIR when set (tests point it at a temp folder,
    subprocess servers inherit it), else the set_directory() folder (the
    demo's temp state folder), else data/logs under the repo."""
    override = os.environ.get("BROOMARR_ACCESS_LOG_DIR")
    if override:
        return override
    if _directory:
        return _directory
    from gui import config
    return os.path.join(config.REPO_ROOT, "data", "logs")


def _rotate(path):
    for n in range(KEEP, 0, -1):
        older = "%s.%d" % (path, n)
        if n == KEEP:
            if os.path.exists(older):
                os.remove(older)
            continue
        newer = "%s.%d" % (path, n)
        if os.path.exists(newer):
            os.replace(newer, "%s.%d" % (path, n + 1))
    if os.path.exists(path):
        os.replace(path, "%s.1" % path)


def _write(directory, line, max_bytes):
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, FILE_NAME)
    data = (line + "\n").encode("utf-8")
    with _lock:
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if size and size + len(data) > max_bytes:
            _rotate(path)
        with open(path, "ab") as fh:
            fh.write(data)


class AccessLogMiddleware:
    """Pure ASGI. Add it after the guard and login middleware so it is outside
    them and records their refusals (401, 403, 429) with the real status."""

    def __init__(self, app, directory=None, max_bytes=None):
        self.app = app
        self.directory = directory
        self.max_bytes = max_bytes or MAX_BYTES

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        state = {"status": None}

        async def send_logged(message):
            if message.get("type") == "http.response.start":
                state["status"] = message.get("status")
            await send(message)

        try:
            await self.app(scope, receive, send_logged)
        finally:
            self._record(scope, state["status"])

    def _record(self, scope, status):
        try:
            headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                       for k, v in scope.get("headers", [])}
            peer = (scope.get("client") or ("", 0))[0]
            row = {"time": now_iso(), "sha": build.STAMP,
                   "ip": client_address(headers, peer),
                   "method": scope.get("method", ""),
                   "path": scope.get("path", ""),
                   "status": status,
                   "user_agent": headers.get("user-agent")}
            line = json.dumps(row, ensure_ascii=True)
            _write(self.directory or default_dir(), line, self.max_bytes)
        except Exception:
            pass
