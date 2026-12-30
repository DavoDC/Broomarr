"""Show protection inside Sonarr and Radarr: the keep tag on a protected title.

The protected list stays the source of truth (it survives a delete and
re-add, a tag does not). Writes go only to the tag list and to the bulk
editor with a tags change, so no other field of a series or movie is ever
sent and nothing is deleted. Each entry remembers in `tag_state` whether
Broomarr added the tag ("added", or "pending" mid-write) or found it there
("present"), so Unprotect never removes a tag a person added. Every write is
logged. `request` is the caller's write function; standard library only.
"""
import threading

import actionlog
import broomarr
import protect

# One tag change at a time: a scan must not re-tag a title being unprotected.
LOCK = threading.RLock()
_OURS = ("added", "pending")
_APPS = {"tv": ("Sonarr", "sonarr", "series", "seriesIds"),
         "movie": ("Radarr", "radarr", "movie", "movieIds")}


class TagError(OSError):
    """The tag could not be read or written."""


def label_for(cfg):
    """The first configured keep tag, else "keep" (lowercase, as stored)."""
    names = (cfg or {}).get("keep_tags")
    if (isinstance(names, list) and names
            and all(isinstance(n, str) and n.strip() for n in names)):
        return names[0].strip().lower()
    return broomarr.DEFAULT_KEEP_TAGS[0]


def _get(client, kind, tail):
    _, prefix, _, _ = _APPS[kind]
    try:
        return getattr(client, prefix)("/api/v3/" + tail)
    except broomarr.SERVICE_ERRORS as exc:
        raise TagError("%s did not answer: %s" % (_APPS[kind][0], exc)) from exc


def _tag_ids(client, kind):
    return {str(t["label"]).strip().lower(): t["id"]
            for t in _get(client, kind, "tag")}


def _send(client, kind, request, method, tail, payload):
    name, prefix, _, _ = _APPS[kind]
    url = client.cfg[prefix + "_url"].rstrip("/") + "/api/v3/" + tail
    # arr-raw-ok: tag-only writes; arrkit has no tag write
    headers = {"X-Api-Key": client.cfg[prefix + "_api_key"],
               "Content-Type": "application/json"}
    try:
        return request(url, method, headers=headers, payload=payload)
    except (ValueError,) + broomarr.SERVICE_ERRORS as exc:
        raise TagError("%s refused the change: %s" % (name, exc)) from exc


def _edit(client, kind, request, live, tag_id, how, label, actor, ip):
    """Add or remove one tag on one title through the bulk editor."""
    _, _, resource, ids = _APPS[kind]
    details = {"kind": kind, "title": live.get("title"),
               "service_id": live["id"], "label": label}
    try:
        _send(client, kind, request, "PUT", resource + "/editor",
              {ids: [live["id"]], "tags": [tag_id], "applyTags": how})
    except TagError as exc:
        actionlog.log("keep-tag-" + how, "failed", actor, ip,
                      error=str(exc), **details)
        raise
    actionlog.log("keep-tag-" + how, "ok", actor, ip, **details)


def _create(client, kind, request, label, actor, ip):
    try:
        made = _send(client, kind, request, "POST", "tag", {"label": label})
        tag_id = (made or {}).get("id") or _tag_ids(client, kind).get(label)
        if not tag_id:
            raise TagError("the new tag %r is not in the tag list" % label)
    except TagError as exc:
        actionlog.log("keep-tag-create", "failed", actor, ip, kind=kind,
                      label=label, error=str(exc))
        raise
    actionlog.log("keep-tag-create", "ok", actor, ip, kind=kind, label=label)
    return tag_id


def _tag(client, path, entry, live, request, actor, ip):
    """Make sure the live record of one protected entry carries the tag."""
    kind, label = entry["kind"], label_for(client.cfg)
    tag_id = _tag_ids(client, kind).get(label)
    if tag_id is not None and tag_id in (live.get("tags") or []):
        state = "added" if entry.get("tag_state") in _OURS else "present"
        if entry.get("tag_state") != state:
            protect.mark(path, entry, tag_state=state, tag_label=label)
        return
    if tag_id is None:
        tag_id = _create(client, kind, request, label, actor, ip)
    protect.mark(path, entry, tag_state="pending", tag_label=label)
    try:
        _edit(client, kind, request, live, tag_id, "add", label, actor, ip)
    except TagError:
        protect.mark(path, entry, tag_state=None, tag_label=None)
        raise
    protect.mark(path, entry, tag_state="added", tag_label=label)


def tag_one(client, path, kind, service_id, request, actor=None, ip=None):
    """Tag the title just protected. Raises TagError."""
    with LOCK:
        entry = protect.find(protect.load(path), kind, service_id)
        if entry is None:
            return
        live = _get(client, kind, "%s/%d" % (_APPS[kind][2], service_id))
        _tag(client, path, entry, live, request, actor, ip)


def sync(clients, path, request, actor=None, ip=None):
    """Tag every protected title the apps hold: ones protected before tags
    existed, failed writes and re-added titles. Failures are logged and
    retried on the next call."""
    with LOCK:
        entries = protect.load(path)
        for kind, client in clients.items():
            mine = [e for e in entries if e["kind"] == kind]
            if client is None or not mine:
                continue
            try:
                records = _get(client, kind, _APPS[kind][2])
            except TagError as exc:
                actionlog.log("keep-tag-add", "failed", actor, ip, kind=kind,
                              error=str(exc))
                continue
            for entry in mine:
                for live in records:
                    if not protect.matches(entry, kind, live.get("id"),
                                           live.get("tvdbId"),
                                           live.get("tmdbId")):
                        continue
                    try:
                        _tag(client, path, entry, live, request, actor, ip)
                    except TagError:
                        pass  # logged; the next scan tries again


def untag(client, entry, request, actor=None, ip=None):
    """Remove the tag Broomarr added, before an entry is dropped. Returns a
    note when a keep tag stays on the title, else None. Raises TagError when
    a tag of ours could not be removed."""
    kind = entry["kind"]
    ours = entry.get("tag_state") in _OURS
    try:
        ids = _tag_ids(client, kind)
        records = [r for r in _get(client, kind, _APPS[kind][2])
                   if protect.matches(entry, kind, r.get("id"),
                                      r.get("tvdbId"), r.get("tmdbId"))]
    except TagError:
        if ours:
            raise
        return None
    label = entry.get("tag_label")
    keep = client.keep_tag_names()
    note = None
    for live in records:
        carried = set(live.get("tags") or [])
        if ours and ids.get(label) in carried:
            _edit(client, kind, request, live, ids[label], "remove", label,
                  actor, ip)
            carried.discard(ids[label])
        left = sorted(n for n in keep if ids.get(n) in carried)
        if left:
            note = ("It still has the %r tag in %s, which Broomarr did not "
                    "add, so it stays blocked." % (left[0], _APPS[kind][0]))
    return note
