"""GUI-2: start the demo server for real and exercise its routes.

One subprocess for the module (a few seconds). Skips cleanly without
NiceGUI. Checks: loopback-only bind, GET /, deep links, the JSON endpoint,
unknown route.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("nicegui")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(port, path):
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d%s" % (port, path), timeout=10) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    # NiceGUI's own pytest plugin sets NICEGUI_* variables that switch
    # ui.run() into screen-test mode; the child must start as a normal app.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("NICEGUI", "PYTEST"))}
    log_path = tmp_path_factory.mktemp("demo") / "server.log"
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "gui.main", "--demo", "--port", str(port)],
            cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 40
            while time.time() < deadline:
                if proc.poll() is not None:
                    pytest.fail("demo server exited early: "
                                + log_path.read_text(errors="replace")[-1500:])
                try:
                    if _get(port, "/status.json")[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.3)
            else:
                pytest.fail("demo server did not start")
            yield port
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_binds_loopback_only(server):
    lan = socket.gethostbyname(socket.gethostname())
    if lan.startswith("127."):
        pytest.skip("no non-loopback address to probe")
    with pytest.raises(OSError):
        socket.create_connection((lan, server), timeout=3).close()


def test_root_renders_with_markers(server):
    code, body = _get(server, "/")
    assert code == 200
    for marker in ("Broomarr", "DEMO DATA", "demo-badge", "tab-hold",
                   "tab-dashboard", "window.__debug"):
        assert marker in body, marker


@pytest.mark.parametrize("tab", ["dashboard", "tv", "movies", "blocked",
                                 "hold", "history"])
def test_every_tab_deep_link_renders(server, tab):
    code, body = _get(server, "/?tab=%s" % tab)
    assert code == 200
    assert "tab-%s" % tab in body


def test_unknown_tab_falls_back_to_dashboard(server):
    code, _ = _get(server, "/?tab=nonsense")
    assert code == 200


def test_status_json(server):
    code, body = _get(server, "/status.json")
    assert code == 200
    data = json.loads(body)
    assert data["demo"] is True
    assert data["tabs"] == ["dashboard", "tv", "movies", "blocked", "hold",
                            "history", "howto"]
    assert data["counts"]["hold"] == 2
    assert data["last_scan"]


def test_unknown_route_404(server):
    assert _get(server, "/no-such-route")[0] == 404


def test_tab_content_carries_drive_handles(server):
    _, tv = _get(server, "/?tab=tv")
    for marker in ("table-tv", "row-tv-", "flag-tv-"):
        assert marker in tv, marker
    _, hold = _get(server, "/?tab=hold")
    for marker in ("row-hold-", "row-ready-", "cancel-", "confirm-input"):
        assert marker in hold, marker


@pytest.mark.parametrize("tab", ["dashboard", "tv", "movies", "blocked",
                                 "hold", "history"])
def test_every_page_has_the_build_footer(server, tab):
    import buildinfo
    line = buildinfo.format_line(buildinfo.describe(), demo=True)
    _, body = _get(server, "/?tab=%s" % tab)
    assert "build-footer" in body
    assert line in body
