"""Who did it: the visitor's name, and a log of protect and unprotect.

A visit on this computer is "local". A visit through `tailscale serve`
carries the Tailscale account's name in headers that serve sets itself, so
they are trusted only while the GUI listens on loopback. Anyone else has no
name and may look but not change anything. With `tailnet_people` configured,
only those listed are named: by login, or for a device that sends no login (a
tagged one) by the address serve forwards. No NiceGUI import.
"""
import json
import os
import time
from email.header import decode_header, make_header
from urllib.parse import urlsplit

from gui import config, guard

LOG_NAME = "protect-log.jsonl"


def _decoded(value):
    try:
        return str(make_header(decode_header(value))).strip()
    except (ValueError, LookupError):
        return ""


def identity(headers, client_ip, trust_headers=True, people=None):
    """The visitor's name, "local" for this computer, or None."""
    found = {str(k).lower(): str(v) for k, v in headers.items()}
    if trust_headers:
        login = _decoded(found.get("tailscale-user-login", ""))
        if people is not None:
            # serve replaces X-Forwarded-For; the last entry is the one it set
            key = login or found.get("x-forwarded-for", "").split(",")[-1]
            if key.strip() in people:
                return people[key.strip()]
        elif login:
            return _decoded(found.get("tailscale-user-name", "")) or login
    try:
        host = urlsplit("//" + found.get("host", "")).hostname
    except ValueError:
        return None
    direct = (host in guard.ALLOWED_HOSTNAMES
              and client_ip in guard.LOOPBACK_CLIENTS
              and not guard.is_proxied(found))
    return "local" if direct else None


def shown(name, local_name=None):
    """The recorded name as a person reads it."""
    return local_name if name == "local" and local_name else name


def path():
    return os.path.join(config.STATE_DIR, LOG_NAME)


def log(action, kind, row_id, title, by):
    """Append one event. The action itself has already happened, so a log
    that cannot be written is reported, not raised."""
    event = {"action": action, "kind": kind, "id": row_id, "title": title,
             "by": by, "at": time.time()}
    try:
        os.makedirs(config.STATE_DIR, exist_ok=True)
        with open(path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")
    except OSError as exc:
        print("could not record who did it: %s" % exc)


def read():
    try:
        with open(path(), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, ValueError):
        return []
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("title"), str) \
                and type(event.get("at")) in (int, float):
            events.append(event)
    return events


def protected_by(events, kind, row_id, title):
    """Who protected this entry last, or None if that was never recorded."""
    for event in reversed(events):
        if (event.get("action"), event.get("kind"), event.get("id"),
                event.get("title")) == ("protect", kind, row_id, title):
            return event.get("by")
    return None


def unprotected(events):
    """The stop-protecting events, newest first."""
    return sorted((e for e in events if e.get("action") == "unprotect"),
                  key=lambda e: -e["at"])
