"""Every URL a person sees says localhost, and the busy Scan button keeps
its size."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, "gui", name), encoding="utf-8") as fh:
        return fh.read()


def test_no_browsable_url_uses_the_ip():
    """Probes of /status.json and /api keep the IP (localhost stalls on ::1
    on Windows); anything a person opens or reads must not."""
    bad = []
    for path in glob.glob(os.path.join(ROOT, "gui", "*.py")):
        with open(path, encoding="utf-8") as fh:
            for number, line in enumerate(fh, 1):
                if re.search(r"""http://127\.0\.0\.1:%d/?["']""", line):
                    bad.append("%s:%d" % (os.path.basename(path), number))
    assert bad == []


def test_scan_button_content_cannot_wrap():
    assert "bm-scan" in _read("main.py")
    assert re.search(r"\.bm-scan \.q-btn__content\{[^}]*flex-wrap:nowrap",
                     _read("chrome.py"))


def test_busy_label_cannot_move_the_icon_or_widen_the_sidebar():
    css = _read("chrome.py")
    assert ".bm-side{flex:0 0 240px" in css
    assert "justify-content:flex-start" in css
    assert ".bm-side .bm-scan{min-width:150px" in css
