"""GUI-15: one tokens module defines the GUI palette, and no gui module
other than it carries an inline hex colour."""
import glob
import os
import re

import pytest

from gui import tokens

GUI_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "gui")
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def test_main_py_has_no_inline_hex_colours():
    with open(os.path.join(GUI_DIR, "main.py"), encoding="utf-8") as fh:
        assert HEX.findall(fh.read()) == []


def test_only_the_tokens_module_defines_hex_colours():
    offenders = {}
    for path in glob.glob(os.path.join(GUI_DIR, "*.py")):
        if os.path.basename(path) == "tokens.py":
            continue
        with open(path, encoding="utf-8") as fh:
            found = HEX.findall(fh.read())
        if found:
            offenders[os.path.basename(path)] = found
    assert offenders == {}


def test_style_block_declares_every_token_once():
    block = tokens.style_block()
    assert block.startswith("<style>:root{")
    for name in tokens.PALETTE:
        assert block.count("--%s:" % name) == 1


def test_var_references_a_declared_token_and_rejects_unknown():
    assert tokens.var("safe") == "var(--safe)"
    with pytest.raises(KeyError):
        tokens.var("nope")


def test_contrast_ratio_known_values():
    assert tokens.contrast_ratio("text-soft", "bg-card") > 7


SURFACES = ("bg-page", "bg-sidebar", "bg-card")
TEXT = ("text-soft", "text-secondary", "text-tertiary", "text-group",
        "safe", "amber", "slate", "red", "accent")


@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("fg", TEXT)
def test_text_and_status_colours_meet_wcag_aa_on_every_surface(fg, surface):
    assert tokens.contrast_ratio(fg, surface) >= 4.5, (fg, surface)


def test_on_accent_text_meets_aa_on_the_accent():
    assert tokens.contrast_ratio("on-accent", "accent") >= 4.5


def test_toned_panels_keep_their_text_readable():
    assert tokens.contrast_ratio("text-soft", "bg-error") >= 4.5
    assert tokens.contrast_ratio("text-soft", "bg-warn") >= 4.5
    assert tokens.contrast_ratio("safe", "bg-safe") >= 4.5
