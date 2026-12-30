"""Access log: one JSON line per HTTP request in data/logs/access.jsonl.
Pure ASGI middleware tested on a bare Starlette app (no NiceGUI)."""
import asyncio
import json
import os
import re

import pytest

from gui import access_log

PORT = 8472
FAKE_TOKEN = "FAKETOKEN-0123456789abcdef"


def _app(directory, **kw):
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def ok(request):
        return JSONResponse({"ok": True})

    from gui import guard
    app = Starlette(routes=[Route("/x", ok, methods=["GET", "POST"])])
    app.add_middleware(guard.GuardMiddleware)
    app.add_middleware(access_log.AccessLogMiddleware, directory=directory,
                       **kw)
    return app


def _call(app, method="GET", headers=None, path="/x", query=b"",
          client=("127.0.0.1", 5000)):
    out = {"status": None}
    headers = headers or {"Host": "127.0.0.1:%d" % PORT,
                          "User-Agent": "test-agent/1.0"}
    scope = {"type": "http", "method": method, "path": path,
             "raw_path": path.encode(), "query_string": query,
             "headers": [(k.lower().encode(), v.encode())
                         for k, v in headers.items()],
             "client": client, "server": ("127.0.0.1", PORT),
             "scheme": "http", "http_version": "1.1", "root_path": ""}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]

    asyncio.run(app(scope, receive, send))
    return out


def _lines(directory):
    path = os.path.join(str(directory), "access.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# -- pure helpers --------------------------------------------------------------
def test_client_uses_forwarded_for_only_from_loopback_peer():
    h = {"x-forwarded-for": "10.0.0.1, 203.0.113.9"}
    assert access_log.client_address(h, "127.0.0.1") == "203.0.113.9"
    assert access_log.client_address(h, "::1") == "203.0.113.9"
    assert access_log.client_address(h, "198.51.100.7") == "198.51.100.7"


def test_client_takes_the_last_forwarded_for_entry_not_a_forgeable_first():
    h = {"x-forwarded-for": "6.6.6.6, 203.0.113.9"}
    assert access_log.client_address(h, "127.0.0.1") == "203.0.113.9"


def test_client_falls_back_to_peer_without_forwarded_for():
    assert access_log.client_address({}, "127.0.0.1") == "127.0.0.1"
    assert access_log.client_address({"x-forwarded-for": " "},
                                     "127.0.0.1") == "127.0.0.1"


def test_default_dir_honours_the_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("BROOMARR_ACCESS_LOG_DIR", str(tmp_path))
    assert access_log.default_dir() == str(tmp_path)


def test_time_is_iso_with_offset():
    stamp = access_log.now_iso()
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
                    r"(\.\d+)?([+-]\d{2}:\d{2}|Z)$", stamp)


# -- the middleware --------------------------------------------------------------
def test_one_line_per_request_with_expected_fields(tmp_path):
    out = _call(_app(tmp_path), "GET", path="/x")
    assert out["status"] == 200
    rows = _lines(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == {"time", "sha", "ip", "method", "path", "status",
                        "user_agent"}
    assert row["method"] == "GET" and row["path"] == "/x"
    assert row["status"] == 200 and row["ip"] == "127.0.0.1"
    assert row["user_agent"] == "test-agent/1.0"


def test_query_string_and_secrets_never_reach_the_log(tmp_path):
    headers = {"Host": "127.0.0.1:%d" % PORT,
               "User-Agent": "test-agent/1.0",
               "Cookie": "session=SECRETCOOKIE",
               "Authorization": "Bearer SECRETAUTH"}
    _call(_app(tmp_path), "GET", headers=headers, path="/x",
          query=("token=%s" % FAKE_TOKEN).encode())
    raw = open(os.path.join(str(tmp_path), "access.jsonl"),
               encoding="utf-8").read()
    assert "/x" in raw
    assert FAKE_TOKEN not in raw
    assert "token=" not in raw
    assert "SECRETCOOKIE" not in raw and "SECRETAUTH" not in raw


def test_refused_request_is_logged_with_its_status(tmp_path):
    out = _call(_app(tmp_path), "GET", headers={"Host": "evil.example"})
    assert out["status"] == 403
    rows = _lines(tmp_path)
    assert rows[-1]["status"] == 403 and rows[-1]["path"] == "/x"


def test_forwarded_for_is_recorded_for_loopback_peer(tmp_path):
    headers = {"Host": "127.0.0.1:%d" % PORT,
               "X-Forwarded-For": "203.0.113.9"}
    _call(_app(tmp_path), "GET", headers=headers)
    assert _lines(tmp_path)[-1]["ip"] == "203.0.113.9"


def test_rotation_keeps_three_backups(tmp_path):
    app = _app(tmp_path, max_bytes=300)
    for _ in range(40):
        _call(app, "GET")
    names = sorted(os.listdir(str(tmp_path)))
    assert "access.jsonl" in names
    assert "access.jsonl.1" in names and "access.jsonl.2" in names
    assert "access.jsonl.3" in names
    assert "access.jsonl.4" not in names
    assert os.path.getsize(os.path.join(str(tmp_path), "access.jsonl")) <= 300


def test_logging_failure_never_breaks_the_request(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    out = _call(_app(str(blocker)), "GET")
    assert out["status"] == 200


def test_gitignored_under_data():
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    got = subprocess.run(["git", "check-ignore", "-q",
                          "data/logs/access.jsonl"], cwd=root)
    assert got.returncode == 0
