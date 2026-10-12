"""WS-053, WS-054, WS-056: client errors reach the daily log through a
rate limited /__log, and a triage command reads them back."""
import json
import re
import urllib.error
import urllib.request

import pytest

from gui import clientlog


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_record_writes_a_timestamped_line_to_the_daily_file(tmp_path):
    clock = Clock()
    log = clientlog.ClientLog(str(tmp_path), now=clock)
    assert log.record("boom", source="app.js:3") is True
    files = list(tmp_path.iterdir())
    assert len(files) == 1 and re.fullmatch(
        r"client-\d{4}-\d{2}-\d{2}\.log", files[0].name)
    line = files[0].read_text(encoding="utf-8").strip()
    assert "[app-error]" in line and "boom" in line and "app.js:3" in line


def test_message_is_sanitised_and_truncated(tmp_path):
    log = clientlog.ClientLog(str(tmp_path), now=Clock())
    log.record("a\nb\r\x00c" + "x" * 5000)
    text = next(tmp_path.iterdir()).read_text(encoding="utf-8")
    assert text.count("\n") == 1  # newlines in the message cannot forge lines
    assert len(text) < clientlog.MAX_MESSAGE + 200


def test_rate_limit_drops_a_flood_then_recovers(tmp_path):
    clock = Clock()
    log = clientlog.ClientLog(str(tmp_path), now=clock)
    accepted = sum(log.record("e%d" % i) for i in range(100))
    assert accepted == clientlog.BURST
    clock.t += 60
    assert log.record("later") is True


def test_problems_groups_repeats_and_since_filters(tmp_path):
    clock = Clock()
    log = clientlog.ClientLog(str(tmp_path), now=clock)
    log.record("same")
    clock.t += 1
    log.record("same")
    clock.t += 7200
    log.record("fresh")
    rows = clientlog.problems(str(tmp_path), now=clock(), since_seconds=None)
    assert dict(rows) == {"same": 2, "fresh": 1}
    recent = clientlog.problems(str(tmp_path), now=clock(), since_seconds=3600)
    assert dict(recent) == {"fresh": 1}


def test_parse_since():
    assert clientlog.parse_since("30m") == 1800
    assert clientlog.parse_since("2h") == 7200
    assert clientlog.parse_since("1d") == 86400
    with pytest.raises(ValueError):
        clientlog.parse_since("soon")


def test_cli_prints_problems(tmp_path, capsys):
    clientlog.ClientLog(str(tmp_path)).record("visible failure")
    assert clientlog.main(["problems", "--dir", str(tmp_path)]) == 0
    assert "visible failure" in capsys.readouterr().out
    assert clientlog.main(["problems", "--dir", str(tmp_path / "none")]) == 0


def test_error_script_posts_to_the_log_with_the_token():
    from gui import chrome
    js = chrome.error_handler_html()
    assert "/__log" in js and "X-Broomarr-Token" in js and "broomarr-token" in js


nicegui = pytest.importorskip("nicegui")
from gui_server import demo_server, get  # noqa: E402


def post(port, path, body, token=None, origin=True):
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path), data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if origin:
        req.add_header("Origin", "http://127.0.0.1:%d" % port)
    if token:
        req.add_header("X-Broomarr-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_server_log_route_needs_the_token_and_writes(tmp_path):
    with demo_server(str(tmp_path / "log")) as port:
        page = get(port, "/?tab=tv")[1]
        token = re.search(r'broomarr-token[^>]*?content=\\*"([^"\\]+)',
                          page).group(1)
        assert post(port, "/__log", {"message": "x"}) == 403
        assert post(port, "/__log", {"message": "boom from test"}, token) == 204
        assert post(port, "/__log", {"nope": 1}, token) == 400
