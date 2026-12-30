"""Clear a removed title's record in Seerr, so it stops showing as available. Standard library only.

Optional: with no seerr_url / seerr_api_key in config nothing here makes a call. Called by
reclaim.execute() after the files are confirmed gone, and never raises: a Seerr problem must not
turn a finished removal into an error. The key is an admin key, so it is only sent over https or to a
local address, and redirects are refused.
"""
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request

import broomarr

TIMEOUT = 20
_SHARED = ipaddress.ip_network("100.64.0.0/10")  # carrier range used by Tailscale
_NOT_TRACKED_4K = (None, 1)  # Seerr MediaStatus.UNKNOWN


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_get(url, headers=None):
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(broomarr.direct_url(url), headers=headers or {})
    with opener.open(req, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def http_cookies(url, headers):
    """The Set-Cookie lines a GET returns (the body is not needed)."""
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(broomarr.direct_url(url), headers=headers)
    with opener.open(req, timeout=TIMEOUT) as response:
        return response.headers.get_all("Set-Cookie") or []


_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]+")


def csrf_headers(base, key, status=None):
    """Headers that let a DELETE pass Seerr's CSRF check, or {} when it is off or the
    status page cannot be read. Seerr hands out `_csrf` and `XSRF-TOKEN` cookies on
    GET /api/v1/status; the DELETE echoes them back. Values are checked before they
    go into a header."""
    try:
        cookies = {}
        for line in (status or http_cookies)("%s/api/v1/status" % base, {"X-Api-Key": key}):
            name, _, value = line.split(";", 1)[0].partition("=")
            cookies[name.strip()] = value.strip()
    except Exception:  # no status page means no token: send the DELETE as before
        return {}
    csrf, token = cookies.get("_csrf"), cookies.get("XSRF-TOKEN")
    if not (csrf and token and _TOKEN.fullmatch(csrf) and _TOKEN.fullmatch(token)):
        return {}
    return {"X-XSRF-TOKEN": token, "Cookie": "_csrf=%s; XSRF-TOKEN=%s" % (csrf, token)}


def address_problem(url):
    """None if the key may be sent to `url`, otherwise why not."""
    parts = urllib.parse.urlparse(url)
    if parts.scheme == "https" and parts.hostname:
        return None
    if parts.scheme == "http" and parts.hostname:
        if parts.hostname == "localhost":
            return None
        try:
            ip = ipaddress.ip_address(parts.hostname)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_loopback or ip.is_private or ip in _SHARED):
            return None
    return "seerr_url must be https, or http to a local address"


def requested(cfg, fetch=None):
    """{(kind, tvdbId for tv or tmdbId for movie): tmdbId} for every requested title.

    Only used to draw links, so it is empty when Seerr is unset, unsafe or not answering.
    """
    base = str(cfg.get("seerr_url") or "").rstrip("/")
    key = cfg.get("seerr_api_key")
    out, skip = {}, 0
    if not base or not key or address_problem(base):
        return out
    try:
        while True:
            page = (fetch or http_get)("%s/api/v1/request?take=100&skip=%d" % (base, skip),
                                       {"X-Api-Key": key})
            for row in page["results"]:
                kind, media = row.get("type"), row.get("media") or {}
                ident = media.get("tvdbId" if kind == "tv" else "tmdbId")
                if ident and type(media.get("tmdbId")) is int:
                    out[(kind, ident)] = media["tmdbId"]
            skip += 100
            if not page["results"] or skip >= page["pageInfo"]["results"]:
                return out
    except Exception:  # links are a convenience; a scan never fails over them
        return {}


def mark(scan, found):
    """Stamp "seerr_id" on every scanned item that was requested."""
    for section, kind, field in (("tv", "tv", "tvdb_id"), ("movies", "movie", "tmdb_id")):
        for name in ("safe", "blocked", "stale"):
            for item in (scan.get(section) or {}).get(name, []):
                if (kind, item.get(field)) in found:
                    item["seerr_id"] = found[(kind, item.get(field))]


def clear(cfg, kind, tmdb_id, tvdb_id=None, fetch=None, request=None, status=None):
    """Delete Seerr's media record (and its requests) for one removed title.

    Returns (outcome, why): (None, None) when Seerr is not configured, else "cleared", "absent"
    (Seerr does not track it) or "failed" with the reason.
    """
    base = str(cfg.get("seerr_url") or "").rstrip("/")
    key = cfg.get("seerr_api_key")
    if not base or not key:
        return None, None
    problem = address_problem(base)
    if problem:
        return "failed", problem
    if type(tmdb_id) is not int or tmdb_id <= 0:
        return "failed", "no TMDB id for this title"
    headers = {"X-Api-Key": key}
    try:
        found = (fetch or http_get)("%s/api/v1/%s/%d" % (base, "tv" if kind == "tv" else "movie", tmdb_id), headers)
        info = found.get("mediaInfo")
        if not info:
            return "absent", None
        if type(info.get("id")) is not int:
            return "failed", "Seerr sent an unreadable record"
        if info.get("status4k") not in _NOT_TRACKED_4K:
            return "failed", "Seerr also tracks a 4K copy on this record"
        if tvdb_id and info.get("tvdbId") and info["tvdbId"] != tvdb_id:
            return "failed", "Seerr's record is for a different show"
        if request is None:
            import reclaim
            request = reclaim.http_request
        delete_headers = dict(headers)
        delete_headers.update(csrf_headers(base, key, status))
        request("%s/api/v1/media/%d" % (base, info["id"]), "DELETE", headers=delete_headers)
    except urllib.error.HTTPError as exc:
        return "failed", "Seerr did not answer (HTTP %d)" % exc.code
    except Exception as exc:  # any failure is a report, never a crash of a finished removal
        return "failed", "Seerr did not answer (%s)" % type(exc).__name__
    return "cleared", None
