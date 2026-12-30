"""The one place the GUI palette is defined (GUI-15). Every colour the GUI
paints is a CSS custom property declared here and injected once per page by
style_block(); call sites reference it as var(name), never as a hex string.
Pure data and a contrast helper: no NiceGUI import, no safety logic.
"""

PALETTE = {
    # Surfaces
    "bg-page": "#202020",
    "bg-sidebar": "#2a2a2a",
    "bg-card": "#262626",
    "bg-active": "#202020",
    "bg-warn": "#3a2c00",
    "bg-error": "#3a1a1a",
    "border-card": "#3a3a3a",
    # The logo's purple, lightened so it reads as text on every dark surface
    "accent": "#a78bfa",
    # The app icon only: one fixed colour, unlike the other apps' icons
    "brand": "#8b5cf6",
    "on-brand": "#fff",
    # Text
    "text-soft": "#ccc",
    "text-secondary": "#999",
    "text-tertiary": "#979797",
    "text-group": "#a8a8a8",
    "on-accent": "#111",
    # Status colours (Sonarr's success, warning and danger; docs/design/gui-design.md "Visual system": red
    # appears in exactly one place, the execute control in the Hold Queue)
    "safe": "#27c24c",
    "amber": "#ff902b",
    "slate": "#8aa3af",
    "red": "#f76e6e",
    # Tinted surfaces for a toned panel
    "bg-safe": "#16301d",
}

# One tone vocabulary for the whole GUI: what a number or dot MEANS decides
# its colour. Green is safe/up, slate is blocked/idle, amber is held or
# waiting on a person, red is a problem and nothing else (a blocked item is
# working as intended, so it is never red).
TONES = {
    "safe": "safe",
    "blocked": "slate",
    "hold": "amber",
    "problem": "red",
    "idle": "text-secondary",
    # A size on disk, everywhere it appears: not a verdict, so not green.
    "size": "accent",
}


def var(name):
    """The CSS reference for a palette entry, e.g. var(--safe)."""
    if name not in PALETTE:
        raise KeyError("unknown palette token %r" % name)
    return "var(--%s)" % name


def tone(name):
    """The CSS colour reference for a tone, e.g. tone("safe") is var(--safe)."""
    if name not in TONES:
        raise KeyError("unknown tone %r" % name)
    return var(TONES[name])


def css_root():
    return ":root{%s}" % "".join(
        "--%s:%s;" % (name, value) for name, value in PALETTE.items())


def style_block():
    """<style> declaring every token; add it to a page's head first."""
    # The framework paints buttons, links and ticks with its own blue unless
    # told otherwise; filled buttons need dark text on the light accent.
    return ("<style>%sbody{--q-primary:var(--accent) !important;}"
            # Among !important rules the earliest cascade layer wins.
            "@layer theme{.q-btn.bg-primary{color:var(--on-accent) !important;}}"
            "</style>"
            % css_root())


def _channel(value):
    value /= 255.0
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def _luminance(hex_colour):
    digits = hex_colour.lstrip("#")
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    r, g, b = (int(digits[i:i + 2], 16) for i in (0, 2, 4))
    return (0.2126 * _channel(r) + 0.7152 * _channel(g)
            + 0.0722 * _channel(b))


def contrast_ratio(fg_name, bg_name):
    """WCAG contrast ratio between two palette tokens."""
    a, b = _luminance(PALETTE[fg_name]), _luminance(PALETTE[bg_name])
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)
