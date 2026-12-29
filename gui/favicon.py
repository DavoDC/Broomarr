"""Favicon: a white broom on a violet tile. The icon carries no health state.
Colours come from the token palette; no NiceGUI import, no safety logic."""
from gui import tokens

STATE_TOKEN = {"ok": "safe", "attention": "amber", "problem": "red"}

# Flat straw broom on a 16px grid: handle, binding, bristles. The tray draws these too.
# The binding-to-bristles gap is half a unit (y 10 to 10.5).
BROOM = (
    ((7, 1), (9, 1), (9, 8), (7, 8)),
    ((4, 7.5), (12, 7.5), (13, 10), (3, 10)),
    ((3, 10.5), (13, 10.5), (14, 15), (2, 15)),
)


def svg():
    shapes = "".join(
        '<polygon points="%s" fill="%s"/>' % (
            " ".join("%g,%g" % point for point in shape),
            tokens.PALETTE["on-brand"])
        for shape in BROOM)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" '
            '>'
            '<rect width="16" height="16" rx="2" fill="%s"/>%s</svg>'
            % (tokens.PALETTE["brand"], shapes))
