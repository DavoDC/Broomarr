"""D14 and WS-025: the live GUI owns one fixed port, 8472. Demo, fixture and
test servers bind port 0 (a free port) and print it, so no source file may
carry another fixed GUI port and the demo can never take the live one."""
import re
from pathlib import Path

import pytest

from gui import config, demo

REPO = Path(__file__).resolve().parent.parent
LIVE = 8472


def test_the_live_port_is_8472_and_registered_once():
    assert config.DEFAULT_GUI_PORT == LIVE
    owners = [p.name for p in (REPO / "gui").glob("*.py")
              if re.search(r"\b8472\b", p.read_text(encoding="utf-8"))]
    assert owners == ["config.py"], owners


def test_demo_default_port_is_zero_and_never_the_live_port():
    assert demo.DEMO_PORT == 0
    for _ in range(5):
        assert demo.free_port() not in (0, LIVE)
    with pytest.raises(SystemExit):
        demo.check_port(LIVE, {})
    demo.check_port(0, {})


def test_no_gui_source_hardcodes_the_retired_demo_port():
    for folder in ("gui", "scripts", "tests"):
        for path in (REPO / folder).rglob("*"):
            if path.suffix in (".py", ".bat") and path != Path(__file__):
                text = path.read_text(encoding="utf-8", errors="replace")
                if path.name == "test_gui_launch.py":
                    continue  # uses 8473 only as an arbitrary netstat fixture
                assert "8473" not in text, path.name


def test_demo_prints_its_port_and_serves_there():
    import urllib.request
    pytest.importorskip("nicegui")
    proc, port = demo.spawn()
    try:
        assert port not in (0, LIVE)
        body = urllib.request.urlopen(
            "http://127.0.0.1:%d/status.json" % port, timeout=10).read()
        assert b'"demo"' in body
    finally:
        proc.terminate()
        proc.wait(10)
