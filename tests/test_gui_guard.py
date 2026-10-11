"""WS-020 to WS-032: the loopback request guard. Pure functions plus the ASGI
middleware on a bare Starlette app (no NiceGUI), then the real demo server."""
import asyncio
import os

import pytest

from gui import guard

PORT = 8472
TOKEN = "t" * 32


def hdr(**kw):
    base = {"Host": "127.0.0.1:%d" % PORT}
    base.update({k.replace("_", "-"): v for k, v in kw.items()})
    return base


def post_headers(**kw):
    base = hdr(Origin="http://127.0.0.1:%d" % PORT,
               Content_Type="application/json", Content_Length="2")
    base["X-Broomarr-Token"] = TOKEN
    base.update({k.replace("_", "-"): v for k, v in kw.items()})
    return base


def check(method, headers, client="127.0.0.1", extra=()):
    return guard.check_request(method, headers, client, PORT, TOKEN,
                               extra_hosts=extra)


# -- Host allowlist (WS-021) ----------------------------------------------------
@pytest.mark.parametrize("host", ["127.0.0.1:8472", "localhost:8472",
                                  "localhost", "127.0.0.1", "LOCALHOST:8472"])
def test_loopback_hosts_pass(host):
    assert check("GET", {"Host": host}) is None


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8472",
                                  "127.0.0.1.evil.example:8472", "localhost:9",
                                  "[::1]:8472", "", "127.0.0.1:abc"])
def test_foreign_hosts_are_refused(host):
    assert check("GET", {"Host": host})[0] == 403


def test_missing_host_is_refused():
    assert check("GET", {})[0] == 403


def test_extra_host_is_allowed_only_when_configured():
    h = {"Host": "box.tailnet.ts.net"}
    assert check("GET", h)[0] == 403
    assert check("GET", h, extra=("box.tailnet.ts.net",)) is None
    assert check("GET", {"Host": "other.ts.net"},
                 extra=("box.tailnet.ts.net",))[0] == 403


# -- Origin and token on writes (WS-022) --------------------------------------------
def test_a_good_write_passes():
    assert check("POST", post_headers()) is None


def test_write_needs_token():
    h = post_headers()
    del h["X-Broomarr-Token"]
    assert check("POST", h)[0] == 403
    assert check("POST", post_headers(X_Broomarr_Token="wrong"))[0] == 403


def test_write_needs_same_origin():
    assert check("POST", post_headers(Origin="http://evil.example"))[0] == 403
    assert check("POST", post_headers(Origin="null"))[0] == 403
    assert check("POST", post_headers(Origin="http://127.0.0.1:9999"))[0] == 403
    assert check("POST", post_headers(Origin="https://127.0.0.1:8472"))[0] == 403


def test_write_without_origin_or_referer_is_refused():
    h = post_headers()
    del h["Origin"]
    assert check("POST", h)[0] == 403
    h["Referer"] = "http://127.0.0.1:%d/?tab=tv" % PORT
    assert check("POST", h) is None


def test_write_refuses_proxy_headers_and_foreign_clients():
    assert check("POST", post_headers(X_Forwarded_For="1.2.3.4"))[0] == 403
    assert check("POST", post_headers(), client="192.168.1.5")[0] == 403


def test_write_needs_json_and_a_small_body():
    assert check("POST", post_headers(Content_Type="text/plain"))[0] == 415
    assert check("POST", post_headers(Content_Length="99999"))[0] == 413


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "POST"])
def test_every_write_method_is_guarded(method):
    assert check(method, hdr())[0] == 403


def test_safe_methods_need_no_token():
    for method in ("GET", "HEAD", "OPTIONS"):
        assert check(method, hdr()) is None


def test_internal_channel_exempt_from_token_but_not_origin():
    """NiceGUI's own socket.io channel carries the page's events and cannot
    send our token header; it still needs Host and a same-origin Origin."""
    assert guard.check_request("POST", hdr(Origin="http://127.0.0.1:%d" % PORT),
                               "127.0.0.1", PORT, TOKEN,
                               path="/_nicegui_ws/socket.io/") is None
    refused = guard.check_request("POST", hdr(Origin="http://evil.example"),
                                  "127.0.0.1", PORT, TOKEN,
                                  path="/_nicegui_ws/socket.io/")
    assert refused[0] == 403


def test_websocket_handshake_checks_host_and_origin_when_present():
    ok = hdr(Origin="http://localhost:%d" % PORT)
    assert guard.check_websocket(ok, "127.0.0.1", PORT) is None
    assert guard.check_websocket(hdr(), "127.0.0.1", PORT) is None
    assert guard.check_websocket(
        hdr(Origin="http://evil.example"), "127.0.0.1", PORT)[0] == 403
    assert guard.check_websocket(
        {"Host": "evil.example"}, "127.0.0.1", PORT)[0] == 403


# -- bind (WS-020) -----------------------------------------------------------------
def test_bind_is_loopback_unless_loudly_overridden():
    assert guard.bind_host("127.0.0.1", False) == "127.0.0.1"
    assert guard.bind_host("localhost", False) == "127.0.0.1"
    assert guard.bind_host("", False) == "127.0.0.1"
    assert guard.bind_host(None, False) == "127.0.0.1"
    for bad in ("0.0.0.0", "192.168.1.5", "::"):
        with pytest.raises(SystemExit) as exc:
            guard.bind_host(bad, False)
        assert "loopback" in str(exc.value)
    assert guard.bind_host("192.168.1.5", True) == "192.168.1.5"


def test_token_is_long_and_not_a_constant_in_source():
    assert len(guard.TOKEN) >= 24
    import inspect
    assert guard.TOKEN not in inspect.getsource(guard)


# -- headers (WS-032) -----------------------------------------------------------------
def test_response_headers_cover_the_standard():
    h = dict(guard.security_headers())
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Cache-Control"] == "no-store"
    csp = h["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "http:" not in csp.replace("ws:", "")  # no external origin


# -- the ASGI middleware on a bare app -----------------------------------------------------
def _app():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def ok(request):
        return JSONResponse({"ok": True})

    app = Starlette(routes=[Route("/x", ok, methods=["GET", "POST"])])
    app.add_middleware(guard.GuardMiddleware)
    return app


def _call(app, method, headers, path="/x", client=("127.0.0.1", 5000)):
    out = {"status": None, "headers": {}}
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(),
             "query_string": b"", "headers": [(k.lower().encode(), v.encode())
                                              for k, v in headers.items()],
             "client": client, "server": ("127.0.0.1", PORT), "scheme": "http",
             "http_version": "1.1", "root_path": ""}

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
            out["headers"] = {k.decode().lower(): v.decode()
                              for k, v in msg["headers"]}

    asyncio.run(app(scope, receive, send))
    return out


def test_middleware_serves_good_get_with_headers():
    out = _call(_app(), "GET", hdr())
    assert out["status"] == 200
    assert out["headers"]["x-content-type-options"] == "nosniff"
    assert out["headers"]["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in out["headers"]["content-security-policy"]


def test_middleware_refuses_bad_host_with_403_and_headers():
    out = _call(_app(), "GET", {"Host": "evil.example"})
    assert out["status"] == 403
    assert out["headers"]["x-content-type-options"] == "nosniff"


def test_middleware_refuses_post_without_token_and_accepts_with_it():
    h = post_headers()
    h["X-Broomarr-Token"] = "nope"
    assert _call(_app(), "POST", h)["status"] == 403
    h["X-Broomarr-Token"] = guard.TOKEN
    assert _call(_app(), "POST", h)["status"] == 200


def test_middleware_closes_a_cross_origin_websocket():
    sent = []
    scope = {"type": "websocket", "path": "/_nicegui_ws/socket.io/",
             "headers": [(b"host", b"127.0.0.1:%d" % PORT),
                         (b"origin", b"http://evil.example")],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", PORT)}

    async def receive():
        return {"type": "websocket.connect"}

    async def send(msg):
        sent.append(msg)

    asyncio.run(_app()(scope, receive, send))
    assert sent and sent[0]["type"] == "websocket.close"


# -- the real server ------------------------------------------------------------------------
def test_real_server_guard_and_headers(tmp_path):
    import http.client
    pytest.importorskip("nicegui")
    from gui_server import demo_server
    with demo_server(str(tmp_path / "log.txt")) as port:
        def req(method, path, headers):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.putrequest(method, path, skip_host=True,
                            skip_accept_encoding=True)
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.endheaders()
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", "replace")
            return resp.status, dict((k.lower(), v)
                                     for k, v in resp.getheaders()), body

        host = "127.0.0.1:%d" % port
        status, headers, body = req("GET", "/status.json", {"Host": host})
        assert status == 200
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert req("GET", "/status.json", {"Host": "evil.example"})[0] == 403
        assert req("GET", "/state.json",
                   {"Host": "rebind.example:%d" % port})[0] == 403
        assert req("POST", "/state.json", {"Host": host})[0] in (403, 405)
        assert req("POST", "/state.json", {"Host": host,
                                           "Origin": "http://evil.example"}
                   )[0] == 403
        # the page carries the per-launch token for its own use only
        status, _, page = req("GET", "/?tab=dashboard", {"Host": host})
        assert status == 200 and 'name="broomarr-token"' in page
        import re
        token = re.search(r'name="broomarr-token" content="([^"]+)"', page).group(1)
        for path in ("/state.json", "/status.json", "/api/build"):
            assert token not in req("GET", path, {"Host": host})[2]


def test_launcher_refuses_a_non_loopback_host_and_guard_stays_pure():
    from gui import launch
    args = launch.parse_args([])
    assert launch.host_for(args, {}) == "127.0.0.1"
    assert launch.host_for(args, {"gui_host": "localhost"}) == "127.0.0.1"
    with pytest.raises(launch.LaunchError):
        launch.host_for(args, {"gui_host": "0.0.0.0"})
    assert launch.host_for(args, {"gui_host": "10.0.0.5",
                                  "gui_allow_non_loopback": True}) == "10.0.0.5"
    import inspect
    src = inspect.getsource(guard)
    assert "import reclaim" not in src and "import nicegui" not in src
    assert "from nicegui" not in src
