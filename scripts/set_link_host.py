"""Point the GUI's Sonarr, Radarr and Tautulli links at another host name.

    python scripts/set_link_host.py HOST      writes <service>_link_url
    python scripts/set_link_host.py --remove  goes back to <service>_url

Each link keeps its service's port, over https. Only the gitignored config
file changes, so the host name never enters the repo."""
import json
import os
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import actionlog  # noqa: E402
import broomarr  # noqa: E402

SERVICES = ("sonarr", "radarr", "tautulli")


def link_urls(cfg, host):
    out = {}
    for service in SERVICES:
        url = cfg.get(service + "_url")
        if url:
            parts = urlsplit(url)
            port = ":%d" % parts.port if parts.port else ""
            out[service + "_link_url"] = "https://%s%s%s" % (host, port, parts.path.rstrip("/"))
    return out


def apply(path, resolved, host):
    """Rewrite the link keys in the file at `path`; host None removes them."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    for service in SERVICES:
        raw.pop(service + "_link_url", None)
    links = link_urls(resolved, host) if host else {}
    raw.update(links)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh, indent=2)
        fh.write("\n")
    return links


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__)
        return 2
    host = None if args[0] == "--remove" else args[0]
    links = apply(broomarr.CONFIG, broomarr.load_config(broomarr.CONFIG), host)
    print("set %s" % ", ".join(sorted(links)) if links else "link addresses removed")
    actionlog.log("set_link_host", "ok", actionlog.os_user(),
                  removed=host is None, services=sorted(links))
    return 0


if __name__ == "__main__":
    sys.exit(main())
