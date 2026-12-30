"""Cover art for the poster grid: GET /poster/<kind>/<id> (gui/main.py).

The bytes come from Sonarr (kind "tv") or Radarr (kind "movie") at
/api/v3/MediaCover/<id>/poster-250.jpg, fetched with a GET and the API key in
the X-Api-Key header, so the key never reaches the browser. Every cover seen is
kept in the state folder and served when the service cannot give it; a title
with no saved copy is looked up again. The original SVG placeholder is only for
demo mode and a title with no art anywhere. No NiceGUI import, no safety logic,
no non-GET request.
"""
import hashlib
import html
import json
import os
import re
import threading
import urllib.request
from urllib.parse import quote

import broomarr
from gui import config, tokens

KINDS = {"tv": "sonarr", "movie": "radarr"}
MAX_BYTES = 8000000
TIMEOUT = 30

# Set by gui/main.py run_demo, the same way chrome.set_demo is. Demo never
# touches the network.
DEMO = False

# Placeholder tiles: flat colour from a hash of the id, with the ink that
# reads on it. Colours come from the one palette in gui/tokens.py.
_TILES = (
    (tokens.PALETTE["accent"], tokens.PALETTE["on-accent"]),
    (tokens.PALETTE["safe"], tokens.PALETTE["on-accent"]),
    (tokens.PALETTE["amber"], tokens.PALETTE["on-accent"]),
    (tokens.PALETTE["slate"], tokens.PALETTE["on-accent"]),
    (tokens.PALETTE["brand"], tokens.PALETTE["on-brand"]),
)
_TITLE_MAX = 40
_ID_RE = re.compile(r"[1-9][0-9]{0,17}")


def set_demo(value):
    global DEMO
    DEMO = bool(value)


def parse_id(text):
    """The item id as an int when it is a positive integer, else None."""
    if not _ID_RE.fullmatch(str(text)):
        return None
    return int(text)


def _check(kind, item_id):
    if kind not in KINDS:
        raise ValueError("unknown kind")
    if not isinstance(item_id, int) or item_id < 1:
        raise ValueError("item id must be a positive integer")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is refused, never followed: the API key goes only to the
    configured address. The 3xx then raises HTTPError, which fetch() turns
    into the placeholder."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(_NoRedirects)

# Cover art relayed to the page. Anything else from upstream is refused.
ALLOWED_TYPES = ("image/jpeg", "image/png", "image/webp")


def _get_bytes(url, headers):
    """One GET; returns (body, content type). Raises on any failure."""
    req = urllib.request.Request(broomarr.direct_url(url), headers=headers,
                                 method="GET")
    with OPENER.open(req, timeout=TIMEOUT) as resp:
        body = resp.read(MAX_BYTES + 1)
        ctype = resp.headers.get_content_type()
    if len(body) > MAX_BYTES:
        raise ValueError("cover larger than the limit")
    return body, ctype


# (scan item key, service key) for the id that tells same-named titles apart.
_ID_KEYS = {"tv": ("tvdb_id", "tvdbId"), "movie": ("tmdb_id", "tmdbId")}


def _known(store, kind, item_id):
    """(title, tvdb/tmdb id) from the cached scan (no service call); either
    may be None."""
    try:
        scan = store.load_cached_scan() or {}
    except Exception:  # display only: an unreadable cache means no title
        return None, None
    key, field = _ID_KEYS[kind]
    section = scan.get("tv" if kind == "tv" else "movies") or {}
    for bucket in ("safe", "blocked"):
        for item in section.get(bucket) or []:
            if item.get("id") == item_id:
                return item.get("title"), item.get(key)
    for entry in store.protected_entries():
        if entry.get("kind") == kind and entry.get("service_id") == item_id:
            return entry.get("title"), entry.get(field)
    return None, None


def _stem(kind, title, wanted):
    """Path, without extension, of the saved cover of one title."""
    return os.path.join(
        os.path.dirname(config.HISTORY_PATH), "covers",
        "%s-%s" % (kind, hashlib.sha256(
            ("%s|%s" % (title, wanted) if wanted else title).encode("utf-8")
        ).hexdigest()[:16]))


def _save(stem, body, ctype):
    """Keep a cover once. A failed write never costs the page its image."""
    path = stem + _EXTENSIONS[ctype]
    if os.path.exists(path):
        return
    temp = "%s.%d" % (path, threading.get_ident())
    try:
        os.makedirs(os.path.dirname(stem), exist_ok=True)
        with open(temp, "wb") as fh:
            fh.write(body)
        os.replace(temp, path)
    except OSError:
        pass


def placeholder(kind, item_id, title):
    """An original SVG tile: flat colour from the id, the title as text."""
    digest = hashlib.sha256(str(item_id).encode("utf-8")).digest()
    fill, ink = _TILES[digest[0] % len(_TILES)]
    label = (title or "%s %d" % ("TV Show" if kind == "tv" else "Movie",
                                 item_id))
    if len(label) > _TITLE_MAX:
        label = label[:_TITLE_MAX - 1] + "..."
    label = html.escape(label, quote=True)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300" '
           'viewBox="0 0 200 300">'
           '<rect width="200" height="300" fill="%s"/>'
           '<text x="100" y="150" text-anchor="middle" dominant-baseline="middle" '
           'font-family="sans-serif" font-size="18" fill="%s">%s</text>'
           '</svg>') % (fill, ink, label)
    return svg.encode("utf-8"), "image/svg+xml"


def cache_control(content_type):
    """Real art may be kept a few minutes; a placeholder (our only SVG) never,
    so a fixed or recovered cover shows on the next load."""
    return ("no-store" if content_type == "image/svg+xml"
            else "private, max-age=300")


_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png",
               "image/webp": ".webp"}


def removed_cover(store, record, get=None):
    """(bytes, content_type) for a removed title's cover, or the placeholder.

    The service no longer holds the title, so it is looked up by name and only
    a single match counts: on the TVDB or TMDB id recorded at removal, else on
    the exact title (the old service id may be reused). The image comes
    from the https address that lookup gives, without the API key, and is kept
    in the state folder so it is fetched once.
    """
    kind, title = record.get("kind"), record.get("title")
    none = placeholder(kind, record.get("service_id") or 1, title)
    if DEMO or kind not in KINDS or not title:
        return none
    key, field = _ID_KEYS[kind]
    wanted = (record.get("evidence") or {}).get(key)
    stem = _stem(kind, title, wanted)
    for ctype, extension in _EXTENSIONS.items():
        if os.path.exists(stem + extension):
            with open(stem + extension, "rb") as fh:
                return fh.read(), ctype
    try:
        cfg = store.ensure_libraries()
        service = KINDS[kind]
        get = get or _get_bytes
        found, _ = get("%s/api/v3/%s/lookup?term=%s" % (
            cfg[service + "_url"].rstrip("/"),
            "series" if kind == "tv" else "movie", quote(title, safe="")),
            {"X-Api-Key": cfg[service + "_api_key"]})  # arr-raw-ok: read-only artwork GET, no arr client here
        match, = [f for f in json.loads(found)
                  if (f.get(field) == wanted if wanted
                      else f.get("title") == title)]
        url = next(i.get("remoteUrl") for i in match.get("images", [])
                   if i.get("coverType") == "poster")
        if not url.startswith("https://"):
            return none
        # TMDB serves sizes by path; "original" runs to megabytes for a card.
        url = url.replace("//image.tmdb.org/t/p/original/",
                          "//image.tmdb.org/t/p/w342/")
        body, ctype = get(url, {})
        if not body or ctype not in ALLOWED_TYPES:
            return none
        _save(stem, body, ctype)
        return body, ctype
    except Exception:  # display only: every failure shows the placeholder
        return none


def fetch(store, kind, item_id, get=None):
    """(bytes, content_type) for one item's cover: from the service, else the
    saved copy or a fresh lookup (removed_cover), else the placeholder.

    Raises ValueError for a bad kind or id (the route answers 404 first).
    `get(url, headers)` is injectable for tests; the default is one GET.
    Error text is dropped so it cannot carry the key into a response.
    """
    _check(kind, item_id)
    title, wanted = _known(store, kind, item_id)
    if DEMO:
        return placeholder(kind, item_id, title)
    try:
        cfg = store.ensure_libraries()
        service = KINDS[kind]
        url = "%s/api/v3/MediaCover/%d/poster-250.jpg" % (
            cfg[service + "_url"].rstrip("/"), item_id)
        headers = {"X-Api-Key": cfg[service + "_api_key"]}  # arr-raw-ok: read-only artwork GET, no arr client here
        body, ctype = (get or _get_bytes)(url, headers)
        if not body or ctype not in ALLOWED_TYPES:
            raise ValueError("not a relayed image type")
    except Exception:  # display only: fall back, never a broken image
        return removed_cover(store, {
            "kind": kind, "service_id": item_id, "title": title,
            "evidence": {_ID_KEYS[kind][0]: wanted}}, get=get)
    if title:
        _save(_stem(kind, title, wanted), body, ctype)
    return body, ctype
