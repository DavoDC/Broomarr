"""The cover-art route: gui/posters.py and GET /poster/<kind>/<id>.

Every test here is offline. The real-mode path takes a stubbed urlopen or a
stubbed get function; the live route checks run the demo server.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from gui import config, posters
from gui_server import demo_server

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "S3CRET-KEY-VALUE-123"


class FakeStore:
    """The two Data methods posters.fetch uses, with nothing behind them."""

    def __init__(self, cfg=None, scan=None, error=None):
        self.cfg = cfg
        self.scan = scan
        self.error = error

    def ensure_libraries(self):
        if self.error is not None:
            raise self.error
        return self.cfg

    def load_cached_scan(self):
        return self.scan

    def protected_entries(self):
        return []


def live_cfg():
    return {"sonarr_url": "http://localhost:8989", "sonarr_api_key": KEY,
            "radarr_url": "http://localhost:7878", "radarr_api_key": KEY + "R",
            "watcher": "someone"}


def scan_with(title):
    item = {"id": 7, "title": title}
    return {"tv": {"safe": [item], "blocked": []},
            "movies": {"safe": [], "blocked": []}}


@pytest.fixture(autouse=True)
def demo_flag_reset(monkeypatch):
    monkeypatch.setattr(posters, "DEMO", False)


@pytest.fixture(autouse=True)
def state(tmp_path):
    """fetch() saves covers: never into the real state folder."""
    previous = config.set_state_dir(str(tmp_path))
    yield
    config.set_state_dir(previous)


def test_demo_returns_a_svg_placeholder_with_the_title():
    posters.set_demo(True)
    body, ctype = posters.fetch(FakeStore(scan=scan_with("Fake Show")), "tv", 7)
    assert ctype == "image/svg+xml"
    text = body.decode("utf-8")
    assert text.startswith("<svg") and "Fake Show" in text


def test_placeholder_colour_is_a_hash_of_the_id_and_stable():
    posters.set_demo(True)
    first, _ = posters.fetch(FakeStore(), "movie", 42)
    again, _ = posters.fetch(FakeStore(), "movie", 42)
    assert first == again


def test_title_is_xml_escaped_in_the_placeholder():
    posters.set_demo(True)
    body, _ = posters.fetch(FakeStore(scan=scan_with('<script>"x" & y</script>')),
                            "tv", 7)
    text = body.decode("utf-8")
    assert "<script>" not in text
    assert "&lt;script&gt;" in text and "&amp;" in text


def test_bad_kind_or_id_is_refused_before_any_fetch():
    assert posters.parse_id("0") is None
    assert posters.parse_id("-3") is None
    assert posters.parse_id("abc") is None
    assert posters.parse_id("12") == 12
    with pytest.raises(ValueError):
        posters.fetch(FakeStore(), "music", 1)
    with pytest.raises(ValueError):
        posters.fetch(FakeStore(), "tv", 0)


def test_real_mode_gets_sonarr_cover_with_the_key_in_a_header_only(monkeypatch):
    calls = []

    def stub_get(url, headers):
        calls.append((url, headers))
        return b"\xff\xd8jpeg-bytes", "image/jpeg"

    body, ctype = posters.fetch(FakeStore(cfg=live_cfg()), "tv", 7, get=stub_get)
    assert (body, ctype) == (b"\xff\xd8jpeg-bytes", "image/jpeg")
    url, headers = calls[0]
    assert url == "http://localhost:8989/api/v3/MediaCover/7/poster-250.jpg"
    assert headers == {"X-Api-Key": KEY}
    assert KEY not in url


def test_real_mode_movie_uses_radarr():
    calls = []

    def stub_get(url, headers):
        calls.append(url)
        return b"img", "image/png"

    posters.fetch(FakeStore(cfg=live_cfg()), "movie", 9, get=stub_get)
    assert calls == ["http://localhost:7878/api/v3/MediaCover/9/poster-250.jpg"]


def test_real_mode_urlopen_is_a_plain_get_with_the_key_header(monkeypatch):
    seen = {}

    class Resp:
        headers = type("H", (), {"get_content_type": lambda self: "image/jpeg"})()

        def read(self, *_):
            return b"img"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def stub_open(req, timeout=None):
        seen["method"] = req.get_method()
        seen["key"] = req.get_header("X-api-key")
        seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(posters.OPENER, "open", stub_open)
    body, ctype = posters.fetch(FakeStore(cfg=live_cfg()), "tv", 7)
    assert seen["method"] == "GET"
    assert seen["key"] == KEY
    assert KEY not in seen["url"]
    assert (body, ctype) == (b"img", "image/jpeg")


@pytest.mark.parametrize("failure", [
    urllib.error.URLError("refused " + KEY),
    OSError("reset " + KEY),
    ValueError("bad body " + KEY),
])
def test_failing_fetch_gives_the_placeholder_and_never_the_key(failure):
    def stub_get(url, headers):
        raise failure

    body, ctype = posters.fetch(FakeStore(cfg=live_cfg(), scan=scan_with("Plain")),
                                "tv", 7, get=stub_get)
    assert ctype == "image/svg+xml"
    assert b"Plain" in body
    assert KEY.encode() not in body


def test_non_image_reply_gives_the_placeholder():
    body, ctype = posters.fetch(
        FakeStore(cfg=live_cfg(), scan=scan_with("Plain")), "tv", 7,
        get=lambda url, headers: (b"<html>", "text/html"))
    assert ctype == "image/svg+xml"


@pytest.mark.parametrize("ctype", ["image/gif", "image/svg+xml",
                                   "image/bmp", "text/html"])
def test_upstream_types_outside_the_allowlist_give_the_placeholder(ctype):
    # Review fix: only jpeg, png and webp cover art is relayed to the page.
    body, got = posters.fetch(
        FakeStore(cfg=live_cfg(), scan=scan_with("Plain")), "tv", 7,
        get=lambda url, headers: (b"upstream-bytes", ctype))
    assert got == "image/svg+xml"
    assert b"upstream-bytes" not in body


@pytest.mark.parametrize("ctype", ["image/jpeg", "image/png", "image/webp"])
def test_allowed_cover_types_are_relayed(ctype):
    body, got = posters.fetch(
        FakeStore(cfg=live_cfg(), scan=scan_with("Plain")), "tv", 7,
        get=lambda url, headers: (b"cover", ctype))
    assert (body, got) == (b"cover", ctype)


class _RedirectingHandler(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        self.hits.append(self.path)
        if self.path.endswith("/MediaCover/7/poster-250.jpg"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:%d/elsewhere"
                             % self.server.server_port)
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(b"leaked")

    def log_message(self, *args):
        pass


def test_a_redirect_is_refused_and_the_key_is_not_followed_to_it():
    # Review fix: urlopen followed redirects and re-sent X-Api-Key.
    _RedirectingHandler.hits = []
    server = HTTPServer(("127.0.0.1", 0), _RedirectingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = "http://127.0.0.1:%d/MediaCover/7/poster-250.jpg" % server.server_port
        with pytest.raises(urllib.error.HTTPError) as caught:
            posters._get_bytes(url, {"X-Api-Key": KEY})
        assert caught.value.code == 302
        assert _RedirectingHandler.hits == ["/MediaCover/7/poster-250.jpg"]
        assert KEY not in str(caught.value)
    finally:
        server.shutdown()
        server.server_close()


def test_a_redirect_gives_the_placeholder_through_fetch():
    _RedirectingHandler.hits = []
    server = HTTPServer(("127.0.0.1", 0), _RedirectingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cfg = live_cfg()
        cfg["sonarr_url"] = "http://127.0.0.1:%d" % server.server_port
        body, got = posters.fetch(FakeStore(cfg=cfg, scan=scan_with("Plain")),
                                  "tv", 7)
        assert got == "image/svg+xml"
        assert b"leaked" not in body
        assert "/elsewhere" not in _RedirectingHandler.hits
    finally:
        server.shutdown()
        server.server_close()


def test_missing_config_gives_the_placeholder():
    from gui.data import ConfigError
    body, ctype = posters.fetch(
        FakeStore(error=ConfigError("t", "d", [])), "tv", 7,
        get=lambda url, headers: pytest.fail("must not fetch without config"))
    assert ctype == "image/svg+xml"


def test_posters_module_has_no_nicegui_import():
    with open(os.path.join(REPO, "gui", "posters.py"), encoding="utf-8") as fh:
        assert "nicegui" not in fh.read()


def test_route_is_registered_like_favicon_and_listed_in_manifest():
    with open(os.path.join(REPO, "gui", "main.py"), encoding="utf-8") as fh:
        main = fh.read()
    assert 'app.add_api_route("/poster/{kind}/{item_id}", poster, methods=["GET"])' in main
    with open(os.path.join(REPO, "gui", "manifest.py"), encoding="utf-8") as fh:
        assert '"/poster/{kind}/{item_id}"' in fh.read()


def _raw_get(port, path):
    """(status, headers with lower-case names, body)."""
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d%s" % (port, path), timeout=20) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


@pytest.mark.parametrize("path", [
    "/poster/music/1", "/poster/tv/0", "/poster/tv/abc", "/poster/movie/-1",
    "/poster/tv/1.5",
])
def test_live_route_refuses_bad_kind_or_id_with_404(tmp_path, path):
    with demo_server(str(tmp_path / "log.txt")) as port:
        status, _headers, _body = _raw_get(port, path)
    assert status == 404


def test_live_route_serves_a_placeholder_in_demo_with_cache_and_no_key(tmp_path):
    with demo_server(str(tmp_path / "log.txt")) as port:
        status, headers, body = _raw_get(port, "/poster/tv/1")
    assert status == 200
    assert headers.get("content-type", "").startswith("image/svg+xml")
    # A stand-in must not be cached, or it outlives the real art.
    assert headers.get("cache-control") == "no-store"
    assert b"<svg" in body
    assert "x-api-key" not in headers
    assert not re.search(r"api[_-]?key", body.decode("utf-8", "replace"), re.I)


def _down(url, headers):
    raise urllib.error.URLError("down")


def test_a_cover_seen_once_survives_an_outage_and_removal():
    store = FakeStore(cfg=live_cfg(), scan=scan_with("Old Tides"))
    real = (b"img", "image/jpeg")
    posters.fetch(store, "tv", 7, get=lambda url, headers: real)
    assert posters.fetch(store, "tv", 7, get=_down) == real
    record = {"kind": "tv", "title": "Old Tides", "service_id": 7}
    assert posters.removed_cover(store, record, get=_down) == real


def test_a_failed_cover_is_looked_up_by_title():
    found = [{"title": "Old Tides", "images": [
        {"coverType": "poster", "remoteUrl": "https://art.example/p.jpg"}]}]

    def get(url, headers):
        if "/MediaCover/" in url:
            raise urllib.error.URLError("no file")
        if "/lookup?" in url:
            return json.dumps(found).encode(), "application/json"
        return b"art", "image/png"

    store = FakeStore(cfg=live_cfg(), scan=scan_with("Old Tides"))
    assert posters.fetch(store, "tv", 7, get=get) == (b"art", "image/png")
