"""/api/manifest.json is the agent's map; it must match the routes the app registers."""
import json
import os
import re

from gui import manifest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name):
    with open(os.path.join(REPO, "gui", name), encoding="utf-8") as f:
        return f.read()


def _registered():
    main, auth = _src("main.py"), _src("auth.py")
    api = set(re.findall(r'add_api_route\("(/[^"]*)"', main))
    pages = set(re.findall(r'@ui\.page\("(/[^"]*)"', main + auth))
    return api | pages


def test_every_registered_route_is_listed():
    listed = {p for _, p, _, _ in manifest.ROUTES}
    assert _registered() <= listed, sorted(_registered() - listed)


def test_every_listed_route_is_registered():
    listed = {p for _, p, _, _ in manifest.ROUTES}
    assert listed <= _registered(), sorted(listed - _registered())


def test_manifest_route_is_get_only():
    assert 'add_api_route("/api/manifest.json", api_manifest, methods=["GET"])' in _src("main.py")


def test_access_matches_method():
    for method, path, access, _ in manifest.ROUTES:
        assert access in (manifest.READ, manifest.MUTATING)
        assert (method == "GET") == (access == manifest.READ), path


def test_live_server_serves_the_manifest(tmp_path):
    from gui_server import demo_server, get
    with demo_server(str(tmp_path / "log.txt")) as port:
        status, body = get(port, "/api/manifest.json")
    doc = json.loads(body)
    assert status == 200 and doc["schema"] == 1
    assert {"method": "GET", "path": "/api/manifest.json", "access": "read-only",
            "note": "this document"} in doc["routes"]
    assert doc == manifest.build()
