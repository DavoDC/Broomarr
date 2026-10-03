"""The one place Broomarr touches arrkit (a separate, optional kit repo).

config.json may name arrkit instances ("sonarr_instance": "sonarr") instead of
holding a url and key. resolve() turns those names into the same sonarr_url /
sonarr_api_key / radarr_* / tautulli_* values the rest of Broomarr already
reads, in memory only: nothing is written back to config.json.

Standard library only. Never imports gui. arrkit is located by the env var
ARRKIT_ROOT (the checkout), else a sibling folder named arrkit next to this
repo. A stranger who writes literal urls and keys never triggers any of this.
"""
import importlib
import os
import sys

REQUIRED_MAJOR = 1
ENV_ROOT = "ARRKIT_ROOT"

# (service key, display label)
SERVICES = (
    ("sonarr", "Sonarr"),
    ("radarr", "Radarr"),
    ("tautulli", "Tautulli"),
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BridgeError(Exception):
    """A config or arrkit problem; the message never contains a key."""


def _arrkit_root():
    env = os.environ.get(ENV_ROOT)
    if env:
        return env
    return os.path.join(os.path.dirname(REPO_ROOT), "arrkit")


def _under(path, root):
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(root)]) == os.path.abspath(root)
    except ValueError:
        return False


def _load_config_module():
    root = _arrkit_root()
    src = os.path.join(root, "src")
    if not os.path.isfile(os.path.join(src, "arrkit", "__init__.py")):
        raise BridgeError(
            "config.json names arrkit instances, but arrkit was not found at "
            "%s. Set the environment variable %s to the arrkit checkout, put "
            "it next to this repo, or use literal url and key values instead."
            % (root, ENV_ROOT))
    loaded = sys.modules.get("arrkit")
    if loaded is not None and not _under(getattr(loaded, "__file__", "") or "", root):
        for name in [n for n in sys.modules
                     if n == "arrkit" or n.startswith("arrkit.")]:
            del sys.modules[name]
    if src not in sys.path:
        sys.path.insert(0, src)
    pkg = importlib.import_module("arrkit")
    version = str(getattr(pkg, "API_VERSION", ""))
    try:
        major = int(version.split(".")[0])
    except ValueError:
        major = None
    if major != REQUIRED_MAJOR:
        raise BridgeError(
            "arrkit at %s has API_VERSION %r; Broomarr needs major version %d."
            % (root, version or "(none)", REQUIRED_MAJOR))
    return importlib.import_module("arrkit.config")


def resolve(cfg):
    """Fill <service>_url / <service>_api_key from named arrkit instances.

    Returns cfg with an added "_sources" dict (service -> description). Raises
    BridgeError on a literal-plus-instance clash, a missing arrkit, an
    incompatible arrkit, an unknown instance or one of the wrong type.
    """
    sources = {}
    config_module = None
    for service, label in SERVICES:
        inst_key = service + "_instance"
        url_key = service + "_url"
        key_key = service + "_api_key"
        name = cfg.get(inst_key)
        literal = bool(cfg.get(url_key)) or bool(cfg.get(key_key))
        if name and literal:
            raise BridgeError(
                "config.json sets both %s and %s/%s for %s; use one form."
                % (inst_key, url_key, key_key, label))
        if name:
            if config_module is None:
                config_module = _load_config_module()
            try:
                inst = config_module.get_instance(str(name))
            except Exception as exc:
                raise BridgeError(
                    "arrkit could not provide instance %r for %s (%s)."
                    % (name, label, _safe(exc))) from None
            if str(inst.type).lower() != service:
                raise BridgeError(
                    "arrkit instance %r is type %r, but %s needs a %s instance."
                    % (name, inst.type, inst_key, service))
            cfg[url_key] = inst.url
            cfg[key_key] = inst.api_key
            sources[service] = "via arrkit instance %r" % str(name)
        elif literal:
            sources[service] = "literal url and key in config.json"
        else:
            sources[service] = "not configured"
    cfg["_sources"] = sources
    return cfg


def _safe(exc):
    """Exception text for display; falls back to the class name if odd."""
    text = str(exc)
    return text if text and len(text) < 300 else type(exc).__name__
