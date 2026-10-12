"""State favicon (WS-124): a coloured disc from the one health verdict.
Colours come from the token palette; no NiceGUI import, no safety logic."""
from gui import tokens

STATE_TOKEN = {"ok": "safe", "attention": "amber", "problem": "red"}


def svg(state):
    colour = tokens.PALETTE[STATE_TOKEN.get(state, "red")]
    back = tokens.PALETTE["bg-sidebar"]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect width="64" height="64" rx="12" fill="%s"/>'
            '<circle cx="32" cy="32" r="20" fill="%s"/>'
            '<path d="M22 40 L42 22 M26 44 L46 26" stroke="%s" '
            'stroke-width="4" stroke-linecap="round"/></svg>'
            % (back, colour, back))
