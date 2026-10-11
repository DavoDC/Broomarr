"""WS-121: the GUI loads nothing from the internet. No font, script, style or
image URL in GUI source, and the content security policy names no outside
origin. Demo service names (.invalid) and loopback addresses are fine."""
import re
from pathlib import Path

from gui import guard

REPO = Path(__file__).resolve().parent.parent
URL = re.compile(r"""https?://[^\s'")<>]+""")
OK = re.compile(r"^https?://(127\.0\.0\.1|localhost|%s|[a-z0-9.-]+\.invalid)",
                re.IGNORECASE)


def external_urls():
    found = []
    for path in sorted((REPO / "gui").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for n, line in enumerate(text.splitlines(), 1):
            for url in URL.findall(line):
                if not OK.match(url):
                    found.append("%s:%d: %s" % (path.name, n, url))
    return found


def test_gui_source_names_no_external_url():
    assert external_urls() == []


def test_no_remote_font_or_stylesheet_hook():
    for path in sorted((REPO / "gui").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "@import" not in text, path.name
        assert "fonts.googleapis" not in text, path.name
        assert "<link" not in text.lower(), path.name


def test_csp_allows_only_this_origin():
    for directive in guard.CSP.split(";"):
        for token in directive.split()[1:]:
            assert not token.startswith(("http:", "https:", "//")), directive
