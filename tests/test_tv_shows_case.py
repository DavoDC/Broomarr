"""The label is 'TV Shows' everywhere a person reads it: sidebar, title,
dashboard card and button, How it works, README and docs. The lowercase
plural is a guard failure, so a new page cannot drift back."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
BAD = re.compile("TV " + "shows")  # split so this file never matches itself
SCANNED = [ROOT / "README.md", *sorted((ROOT / "gui").glob("*.py")),
           *sorted((ROOT / "docs").rglob("*.md")),
           *sorted((ROOT / "tests").glob("*.py"))]


def test_no_lowercase_plural_tv_shows_in_reader_text():
    found = []
    for path in SCANNED:
        if path.name == pathlib.Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if BAD.search(line):
                found.append("%s:%d" % (path.relative_to(ROOT), number))
    assert not found, "write 'TV Shows' in: " + ", ".join(found)
