"""Links can use another host name, and no real one is ever committed."""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

from gui import view

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_HOST = re.compile(r"\btail[0-9a-f]{4,}\.ts\.net|\b(?!100\.64\.0\.)100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+")


def _tool():
    spec = importlib.util.spec_from_file_location("lh", ROOT / "scripts" / "set_link_host.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_link_url_wins_over_the_api_url():
    cfg = {"sonarr_url": "http://localhost:8989", "sonarr_link_url": "https://box.example:8989/",
           "tautulli_url": "http://localhost:8181"}
    assert view.service_links("tv", {"title": "A", "title_slug": "a"}, cfg) == [
        ("Sonarr", "https://box.example:8989/series/a"),
        ("Tautulli", "http://localhost:8181/search?query=A")]


def test_set_link_host_keeps_ports_and_other_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"watcher": "x"}), encoding="utf-8")
    resolved = {"sonarr_url": "http://localhost:8989", "tautulli_url": "http://localhost:8181/"}
    _tool().apply(str(path), resolved, "box.example")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "watcher": "x", "sonarr_link_url": "https://box.example:8989",
        "tautulli_link_url": "https://box.example:8181"}
    _tool().apply(str(path), resolved, None)
    assert json.loads(path.read_text(encoding="utf-8")) == {"watcher": "x"}


def test_no_private_network_address_is_tracked():
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.split("\n")
    hits = [n for n in names if n and (ROOT / n).is_file()
            and PRIVATE_HOST.search((ROOT / n).read_text(encoding="utf-8", errors="ignore"))]
    assert hits == []
