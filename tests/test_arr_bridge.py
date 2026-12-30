"""arrkit instance names in config.json, resolved through src/arr_bridge.py.

A fake arrkit checkout is built in tmp_path (no network, no real config), so
these tests run for anyone, with or without a real arrkit next to Broomarr.
"""
import json
import os
import re
import sys

import pytest

import arr_bridge
import broomarr

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")

FAKE_PKG = '''API_VERSION = "%s"
class ArrError(Exception):
    pass
def require(major, minor=0):
    have = [int(p) for p in API_VERSION.split(".")]
    if have[0] != major or have[1] < minor:
        raise ArrError("arrkit has API_VERSION %%s; the consumer needs major %%d." %% (API_VERSION, major))
def resolve_instance(name, config_path=None, app=None):
    from arrkit import config
    inst = config.get_instance(name, config_path)
    if app and inst.type != app:
        raise ArrError("Instance %%r is type %%r, but a %%s instance is needed." %% (name, inst.type, app))
    return inst
'''

FAKE_CONFIG = '''
import json, os
class Instance:
    def __init__(self, d):
        self.name = d["name"]; self.type = d["type"]
        self.url = d["url"]; self.api_key = d["api_key"]
def get_instance(name, source=None, ready=False):
    with open(os.environ["ARRKIT_CONFIG"], encoding="utf-8") as fh:
        data = json.load(fh)
    for d in data["instances"]:
        if d["name"] == name:
            return Instance(d)
    raise ValueError("No instance named %r" % name)
'''


def _is_arrkit(name):
    return name == "arrkit" or name.startswith("arrkit.")


@pytest.fixture(autouse=True)
def clean_arrkit_modules():
    saved = {k: v for k, v in sys.modules.items() if _is_arrkit(k)}
    for k in saved:
        del sys.modules[k]
    path = list(sys.path)
    yield
    for k in [k for k in sys.modules if _is_arrkit(k)]:
        del sys.modules[k]
    sys.modules.update(saved)
    sys.path[:] = path


def make_arrkit(tmp_path, version="1.2.0", instances=None):
    root = tmp_path / "kit"
    pkg = root / "src" / "arrkit"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(FAKE_PKG % version, encoding="utf-8")
    (pkg / "config.py").write_text(FAKE_CONFIG, encoding="utf-8")
    cfg = tmp_path / "arrkit-config.json"
    if instances is None:
        instances = [
            {"name": "sonarr", "type": "sonarr", "url": "http://s:8989", "api_key": "SONKEY"},
            {"name": "radarr", "type": "radarr", "url": "http://r:7878", "api_key": "RADKEY"},
            {"name": "tautulli", "type": "tautulli", "url": "http://t:8181", "api_key": "TAUKEY"},
        ]
    cfg.write_text(json.dumps({"instances": instances}), encoding="utf-8")
    return root, cfg


def use(monkeypatch, root, cfg):
    monkeypatch.setenv("ARRKIT_ROOT", str(root))
    monkeypatch.setenv("ARRKIT_CONFIG", str(cfg))


def write_cfg(tmp_path, body):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return str(path)


INSTANCE_FORM = {"sonarr_instance": "sonarr", "radarr_instance": "radarr",
                 "tautulli_instance": "tautulli", "watcher": "W"}


def test_instance_names_fill_url_and_key(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path))
    cfg = broomarr.load_config(write_cfg(tmp_path, INSTANCE_FORM))
    assert cfg["sonarr_url"] == "http://s:8989" and cfg["sonarr_api_key"] == "SONKEY"
    assert cfg["radarr_url"] == "http://r:7878" and cfg["radarr_api_key"] == "RADKEY"
    assert cfg["tautulli_url"] == "http://t:8181" and cfg["tautulli_api_key"] == "TAUKEY"
    assert cfg["_sources"]["radarr"] == "via arrkit instance 'radarr'"


def test_literal_form_still_works_without_arrkit(tmp_path, monkeypatch):
    monkeypatch.setenv("ARRKIT_ROOT", str(tmp_path / "nowhere"))
    cfg = broomarr.load_config(write_cfg(tmp_path, {
        "sonarr_url": "http://s", "sonarr_api_key": "k",
        "tautulli_url": "http://t", "tautulli_api_key": "k", "watcher": "W"}))
    assert cfg["_sources"]["sonarr"] == "literal url and key in config.json"
    assert cfg["_sources"]["radarr"] == "not configured"


def test_radarr_is_optional_in_instance_form(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path))
    body = dict(INSTANCE_FORM)
    del body["radarr_instance"]
    cfg = broomarr.load_config(write_cfg(tmp_path, body))
    assert not cfg.get("radarr_url")


def test_literal_and_instance_together_is_an_error(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path))
    body = dict(INSTANCE_FORM, sonarr_url="http://x")
    with pytest.raises(SystemExit) as exc:
        broomarr.load_config(write_cfg(tmp_path, body))
    assert "sonarr" in str(exc.value)


def test_arrkit_missing_is_a_clear_error_naming_the_env_var(tmp_path, monkeypatch):
    monkeypatch.setenv("ARRKIT_ROOT", str(tmp_path / "nowhere"))
    # A real arrkit can already be on sys.path from an earlier test in this
    # worker; None in sys.modules makes the import fail whatever the order.
    monkeypatch.setitem(sys.modules, "arrkit", None)
    with pytest.raises(SystemExit) as exc:
        broomarr.load_config(write_cfg(tmp_path, INSTANCE_FORM))
    assert "ARRKIT_ROOT" in str(exc.value)


def test_incompatible_major_version_is_refused(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path, version="2.0.0"))
    with pytest.raises(SystemExit) as exc:
        broomarr.load_config(write_cfg(tmp_path, INSTANCE_FORM))
    assert "API_VERSION" in str(exc.value)


def test_unknown_instance_name_is_a_clear_error_without_keys(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path))
    with pytest.raises(SystemExit) as exc:
        broomarr.load_config(write_cfg(tmp_path, dict(INSTANCE_FORM, radarr_instance="nope")))
    text = str(exc.value)
    assert "nope" in text and "KEY" not in text


def test_instance_of_the_wrong_type_is_refused(tmp_path, monkeypatch):
    use(monkeypatch, *make_arrkit(tmp_path))
    with pytest.raises(SystemExit):
        broomarr.load_config(write_cfg(tmp_path, dict(INSTANCE_FORM, sonarr_instance="radarr")))


def test_check_reports_the_source_of_each_service(tmp_path, monkeypatch, capsys):
    use(monkeypatch, *make_arrkit(tmp_path))
    cfg = broomarr.load_config(write_cfg(tmp_path, INSTANCE_FORM))
    broomarr.print_sources(cfg)
    out = capsys.readouterr().out
    assert "Sonarr: via arrkit instance 'sonarr'" in out
    assert "Radarr: via arrkit instance 'radarr'" in out
    assert "Tautulli: via arrkit instance 'tautulli'" in out
    assert "KEY" not in out


def test_no_other_source_file_names_arrkit_or_gui():
    for name in os.listdir(SRC_DIR):
        if not name.endswith(".py") or name == "arr_bridge.py":
            continue
        text = open(os.path.join(SRC_DIR, name), encoding="utf-8").read()
        assert not re.search(r"^\s*(import|from)\s+arrkit", text, re.M), name
    bridge = open(os.path.join(SRC_DIR, "arr_bridge.py"), encoding="utf-8").read()
    assert "gui" not in re.findall(r"^\s*(?:import|from)\s+(\w+)", bridge, re.M)
