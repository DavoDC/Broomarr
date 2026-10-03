"""The one place Broomarr touches arrkit (a separate, optional kit repo).

config.json may name arrkit instances ("sonarr_instance": "sonarr") instead of holding a url and key.
resolve() fills the same <service>_url / <service>_api_key values the rest of Broomarr reads, in memory only.
Literal urls and keys (the form for outside users) never trigger any of this. Standard library only.
"""
import os
import sys

SERVICES = (("sonarr", "Sonarr"), ("radarr", "Radarr"), ("tautulli", "Tautulli"))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BridgeError(Exception):
    """A config or arrkit problem; the message never contains a key."""


def _arrkit():
    root = os.environ.get("ARRKIT_ROOT") or os.path.join(os.path.dirname(REPO_ROOT), "arrkit")
    src = os.path.join(root, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    try:
        import arrkit
        arrkit.require(1, 2)
    except ImportError:
        raise BridgeError("config.json names arrkit instances, but arrkit was not found at %s. Set ARRKIT_ROOT to "
                          "the arrkit checkout, put it next to this repo, or use literal url and key values." % root) from None
    except Exception as exc:  # arrkit.errors.ArrError: wrong API_VERSION, messages hold no key
        raise BridgeError(str(exc)) from None
    return arrkit


def resolve(cfg):
    """Fill <service>_url / <service>_api_key from named arrkit instances; adds cfg["_sources"] (service -> text)."""
    cfg["_sources"] = {}
    for service, label in SERVICES:
        name, literal = cfg.get(service + "_instance"), cfg.get(service + "_url") or cfg.get(service + "_api_key")
        if name and literal:
            raise BridgeError("config.json sets both %s_instance and %s_url/%s_api_key for %s; use one form."
                              % (service, service, service, label))
        source = "literal url and key in config.json" if literal else "not configured"
        if name:
            try:
                inst = _arrkit().resolve_instance(str(name), app=service)
            except BridgeError:
                raise
            except Exception as exc:
                raise BridgeError("arrkit could not provide instance %r for %s (%s)." % (name, label, exc)) from None
            cfg[service + "_url"], cfg[service + "_api_key"] = inst.url, inst.api_key
            source = "via arrkit instance %r" % str(name)
        cfg["_sources"][service] = source
    return cfg
