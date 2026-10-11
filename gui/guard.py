"""Request guard for the GUI: loopback bind, Host allowlist, same-origin and
per-launch token on writes, security headers (WS-020 to WS-032).

The threat is a loopback app that can start a real action: a web page in
another browser tab (DNS rebinding, cross-site POST), or an accidental
exposure. Layers, outermost first:

1. `bind_host` keeps the listener on 127.0.0.1 unless a loud override is set.
2. Every request, HTTP or WebSocket, must carry a Host of localhost or
   127.0.0.1 (our port or none), or a name the operator listed in
   `gui_allowed_hosts` (a tailnet name, for example). Anything else is a 403,
   which is what defeats DNS rebinding.
3. Every write (any method but GET, HEAD, OPTIONS) needs a loopback client, no
   proxy headers, a same-origin Origin (or Referer), a JSON body of at most
   4 KB and the per-launch token in `X-Broomarr-Token`. NiceGUI's own
   `/_nicegui_ws/` channel cannot send that header, so it is exempt from the
   token and the content rules only; it still needs Host and Origin.
4. A WebSocket handshake (the channel that carries the page's button clicks)
   needs the Host check and, because browsers always send Origin there, a
   same-origin Origin whenever one is present.
5. Every response carries nosniff, a CSP of this origin only with
   frame-ancestors 'none', and Cache-Control no-store (NiceGUI's hashed static
   files under /_nicegui/ keep their own caching).

The GUI sends no CORS header, so a foreign page can neither read it nor pass
the Origin check. Nothing here is safety logic for deletion: that lives in
src/reclaim.py behind the interlocks, and this guard only narrows who can
reach the page. No NiceGUI import.
"""
import hmac
import json
import secrets
from urllib.parse import urlsplit

LOOPBACK_CLIENTS = ("127.0.0.1", "::1")
ALLOWED_HOSTNAMES = ("localhost", "127.0.0.1")
PROXY_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
                 "forwarded", "x-real-ip", "via")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
MAX_BODY = 4096
TOKEN_HEADER = "X-Broomarr-Token"
INTERNAL_CHANNEL = "/_nicegui_ws/"
STATIC_PREFIX = "/_nicegui/"
TOKEN = secrets.token_urlsafe(24)  # fresh per process, so per launch


def _get(headers, name):
    wanted = name.lower()
    for key, value in headers.items():
        if str(key).lower() == wanted:
            return str(value)
    return None


def _split(netloc):
    """(hostname lower, port or None); ValueError for a malformed value."""
    parts = urlsplit("//" + netloc.strip())
    return (parts.hostname or "").lower(), parts.port


def host_allowed(host_header, port, extra_hosts=(), allow_bare=True):
    """localhost or 127.0.0.1 with our port (or none when allow_bare), or a
    configured extra host name on any port."""
    if not host_header:
        return False
    try:
        name, got = _split(host_header)
    except ValueError:
        return False
    if name in [h.lower() for h in extra_hosts]:
        return True
    if name not in ALLOWED_HOSTNAMES:
        return False
    return got == port or (allow_bare and got is None)


def _same_origin(url, port, extra_hosts):
    if not url or url == "null":
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    try:
        name, _ = _split(parts.netloc)
    except ValueError:
        return False
    if name in [h.lower() for h in extra_hosts]:
        return True
    return parts.scheme == "http" and host_allowed(
        parts.netloc, port, allow_bare=False)


def is_proxied(headers):
    return any(_get(headers, h) is not None for h in PROXY_HEADERS)


def check_websocket(headers, client_ip, port, extra_hosts=()):
    """None when a WebSocket handshake may proceed, else (status, reason)."""
    if not host_allowed(_get(headers, "Host"), port, extra_hosts):
        return 403, "host not allowed"
    origin = _get(headers, "Origin")
    if origin is not None and not _same_origin(origin, port, extra_hosts):
        return 403, "cross-origin request refused"
    return None


def check_request(method, headers, client_ip, port, token, extra_hosts=(),
                  path=""):
    """None when the request may proceed, else (status, short reason)."""
    if not host_allowed(_get(headers, "Host"), port, extra_hosts):
        return 403, "host not allowed"
    if method.upper() in SAFE_METHODS:
        return None
    if client_ip not in LOOPBACK_CLIENTS:
        return 403, "loopback clients only"
    if not extra_hosts and is_proxied(headers):
        return 403, "proxied requests are refused"
    origin, referer = _get(headers, "Origin"), _get(headers, "Referer")
    source = origin if origin is not None else referer
    if source is None:
        return 403, "origin required"
    if not _same_origin(source, port, extra_hosts):
        return 403, "cross-origin request refused"
    if path.startswith(INTERNAL_CHANNEL):
        return None
    if not (_get(headers, "Content-Type") or "").lower().startswith(
            "application/json"):
        return 415, "content type must be application/json"
    length = _get(headers, "Content-Length")
    if length is None:
        return 411, "content length required"
    if not length.isdigit():
        return 400, "bad content length"
    if int(length) > MAX_BODY:
        return 413, "body too large"
    supplied = _get(headers, TOKEN_HEADER) or ""
    if not supplied or not hmac.compare_digest(
            supplied.encode("utf-8"), token.encode("utf-8")):
        return 403, "missing or wrong token"
    return None


def bind_host(host, allow_non_loopback):
    """The address to listen on: always 127.0.0.1 unless the operator set
    gui_allow_non_loopback, in which case the named host is used as given."""
    host = (host or "").strip()
    if host in ("", "127.0.0.1", "localhost"):
        return "127.0.0.1"
    if allow_non_loopback:
        return host
    raise SystemExit(
        "refusing to bind %s: the GUI is loopback only (127.0.0.1). Reach it "
        "from elsewhere through a reverse proxy such as tailscale serve, or "
        "set gui_allow_non_loopback in config.json if you truly mean it."
        % host)


CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self' ws: wss:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")


def security_headers(path=""):
    headers = [("X-Content-Type-Options", "nosniff"),
               ("Content-Security-Policy", CSP)]
    if not path.startswith(STATIC_PREFIX):
        headers.append(("Cache-Control", "no-store"))
    return headers


def token_meta():
    """The tag a page embeds so its own scripts can send the write token."""
    return '<meta name="broomarr-token" content="%s">' % TOKEN


class GuardMiddleware:
    """Pure ASGI (BaseHTTPMiddleware never sees WebSockets), so one class
    guards both the HTTP routes and the WebSocket handshake."""

    def __init__(self, app, extra_hosts=None, token=None):
        self.app = app
        self.extra_hosts = tuple(extra_hosts or ())
        self.token = token or TOKEN

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        client = (scope.get("client") or ("", 0))[0]
        port = (scope.get("server") or (None, None))[1]
        path = scope.get("path", "")
        if kind == "websocket":
            refusal = check_websocket(headers, client, port, self.extra_hosts)
            if refusal:
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
            return
        refusal = check_request(scope["method"], headers, client, port,
                                self.token, self.extra_hosts, path)
        extra = security_headers(path)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                have = {k.lower() for k, _ in message.get("headers", [])}
                merged = list(message.get("headers", []))
                for name, value in extra:
                    if name.lower().encode() not in have:
                        merged.append((name.lower().encode(), value.encode()))
                message = dict(message, headers=merged)
            await send(message)

        if refusal:
            status, reason = refusal
            body = json.dumps({"error": reason}).encode("utf-8")
            await send_with_headers({"type": "http.response.start",
                                     "status": status,
                                     "headers": [(b"content-type",
                                                  b"application/json"),
                                                 (b"content-length",
                                                  str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send_with_headers)
