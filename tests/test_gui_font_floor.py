"""No text in the GUI is under 14px. Checks font-size declarations in
gui/*.py (px, pt, rem, em; rem and em at 16px) and the Quasar classes that
render below the floor (text-caption, text-overline)."""
import pathlib
import re

GUI = pathlib.Path(__file__).resolve().parent.parent / "gui"
FLOOR_PX = 14
SIZE = re.compile(r"font-size\s*[:=]\s*[\"']?\s*([0-9]*\.?[0-9]+)\s*(px|pt|rem|em)?")
TINY_CLASS = re.compile(r"\btext-(caption|overline)\b")
TO_PX = {"px": 1.0, "pt": 4.0 / 3.0, "rem": 16.0, "em": 16.0, None: 1.0}


def small_sizes():
    found = []
    for path in sorted(GUI.glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in SIZE.finditer(line):
                px = float(match.group(1)) * TO_PX[match.group(2)]
                if px < FLOOR_PX:
                    found.append("%s:%d %s" % (path.name, number, match.group(0)))
            if TINY_CLASS.search(line):
                found.append("%s:%d %s" % (path.name, number, TINY_CLASS.search(line).group(0)))
    return found


def test_no_gui_text_under_14px():
    found = small_sizes()
    assert not found, "text under %dpx: %s" % (FLOOR_PX, "; ".join(found))
