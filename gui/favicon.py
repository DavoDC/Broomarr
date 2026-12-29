"""State favicon (WS-124): a broom on a tile coloured by the one health verdict.
Colours come from the token palette; no NiceGUI import, no safety logic."""
from gui import tokens

STATE_TOKEN = {"ok": "safe", "attention": "amber", "problem": "red"}

# Upright broom on a 16px grid: handle, binding, bristles. The tray draws these too.
BROOM = (
    ((7, 1), (9, 1), (9, 8), (7, 8)),
    ((5, 8), (11, 8), (11, 10), (5, 10)),
    ((5, 11), (11, 11), (14, 15), (11, 15), (10, 13), (9, 15),
     (7, 15), (6, 13), (5, 15), (2, 15)),
)


def svg(state):
    colour = tokens.PALETTE[STATE_TOKEN.get(state, "red")]
    shapes = "".join(
        '<polygon points="%s" fill="%s"/>' % (
            " ".join("%d,%d" % point for point in shape),
            tokens.PALETTE["on-accent"])
        for shape in BROOM)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" '
            'shape-rendering="crispEdges">'
            '<rect width="16" height="16" rx="2" fill="%s"/>%s</svg>'
            % (colour, shapes))
