"""State favicon (WS-124): a broom on a tile coloured by the one health verdict.
Colours come from the token palette; no NiceGUI import, no safety logic."""
from gui import tokens

STATE_TOKEN = {"ok": "safe", "attention": "amber", "problem": "red"}

# Tilted broom on a 16px grid: handle, binding, bristles. The tray draws these too.
BROOM = (
    ((13, 1), (15, 3), (9, 9), (7, 7)),
    ((5, 5), (11, 11), (10, 12), (4, 6)),
    ((4, 7), (9, 12), (7, 15), (6, 13), (4, 15), (3, 12), (1, 13),
     (3, 10), (1, 9)),
)


def svg(state):
    colour = tokens.PALETTE[STATE_TOKEN.get(state, "red")]
    shapes = "".join(
        '<polygon points="%s" fill="%s"/>' % (
            " ".join("%d,%d" % point for point in shape),
            tokens.PALETTE["on-accent"])
        for shape in BROOM)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<rect width="16" height="16" rx="2" fill="%s"/>%s</svg>'
            % (colour, shapes))
