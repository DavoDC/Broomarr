"""Clear a removed title's record in Seerr, so it stops showing as available. Standard library only.

Optional: with no seerr_url / seerr_api_key in config nothing here makes a call. Called by
reclaim.execute() after the files are confirmed gone, and never raises: a Seerr problem must not
turn a finished removal into an error. The key is an admin key, so it is only sent over https or to a
local address, and redirects are refused.
"""
import ipaddress
import json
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


def clear(cfg, kind, tmdb_id, tvdb_id=None, fetch=None, request=None):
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
        request("%s/api/v1/media/%d" % (base, info["id"]), "DELETE", headers=headers)
    except Exception as exc:  # any failure is a report, never a crash of a finished removal
        return "failed", "Seerr did not answer (%s)" % type(exc).__name__
    return "cleared", None
