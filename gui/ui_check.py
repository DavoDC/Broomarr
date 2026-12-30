"""UI invariant check: what a tab paints must equal what its state endpoint
says. Fetches the served page and /state.json from a running server and
compares row test ids. Standard library only, read-only GETs, so it is
safe against the live GUI too.

    python -m gui.ui_check [--port N] [--host 127.0.0.1]
    python -m gui.ui_check --fast [--tab KEY] [--port N]

--fast checks one tab: --tab KEY, or the first tab in /state.json.

Without --port it starts its own demo server on a free port, checks it and
stops it (the demo prints its port). With --port it checks that server.

Exit 0 and "ok" when every tab agrees, exit 1 with one line per problem.
"""
import argparse
import json
import re
import sys
import urllib.error
import urllib.request

ROW_KINDS = {"tv": ("tv",), "movies": ("movie",),
             "protected": ("protected",), "history": ("history",)}
# A review tab paints one of two lists: Watched (verdict safe) or Unwatched.
REVIEW_VIEWS = {"watched": "safe", "unwatched": "unwatched"}


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def rendered_ids(tab, html):
    """Every row test id the page paints for `tab`, whole."""
    kinds = "|".join(re.escape(k) for k in ROW_KINDS[tab])
    pattern = r'data-testid\\?":\\?"(row-(?:%s)-[^"\\]+)' % kinds
    return set(re.findall(pattern, html))


def _view_rows(state, which):
    """The rows one view of a review tab lists, from its verdict."""
    return [r for r in state.get("rows", [])
            if r["verdict"] == REVIEW_VIEWS[which]]


def _expected_ids(tab, state, which="watched"):
    rows = state.get("rows", [])
    if tab in ("tv", "movies"):
        # One view's rows only (blocked ones are never listed), and only the
        # first batch; 'Show more' paints the rest (see compare_rows).
        from gui import view
        kind = ROW_KINDS[tab][0]
        return {"row-%s-%s" % (kind, r["id"])
                for r in view.page(_view_rows(state, which), view.BATCH)[0]}
    if tab == "protected":
        return {"row-%s-%s-%s" % (tab, r["kind"], r["id"]) for r in rows}
    return {"row-history-%s" % r["item_id"] for r in rows}


def compare_rows(tab, state, html, which="watched"):
    if tab not in ROW_KINDS:
        return []
    want, got = _expected_ids(tab, state, which), rendered_ids(tab, html)
    problems = []
    for missing in sorted(want - got):
        problems.append("%s: state lists %s but the page does not paint it"
                        % (tab, missing))
    for extra in sorted(got - want):
        problems.append("%s: page paints %s but state does not list it"
                        % (tab, extra))
    if tab in ("tv", "movies"):
        from gui import view
        if len(_view_rows(state, which)) > view.BATCH and \
                "show-more-%s" % ROW_KINDS[tab][0] not in html:
            problems.append("%s (%s view): more than one batch of rows but no "
                            "show-more button is painted" % (tab, which))
    return problems


def compare_dashboard(state, html):
    """The dashboard must paint its headline text and every stat tile."""
    html = html.replace('\\"', '"')
    problems = []
    if 'data-testid":"status-line' not in html:
        problems.append("dashboard: the status line is not painted")
    elif state["headline"]["text"] not in html:
        problems.append("dashboard: headline text %r is not painted"
                        % state["headline"]["text"])
    for group in state.get("stats", {}).values():
        for tile in group:
            if 'data-testid":"stat-%s"' % tile["id"] not in html:
                problems.append("dashboard: state lists stat-%s but the page "
                                "does not paint it" % tile["id"])
    for key in ("tv", "movies"):
        # A kind's card, and so its unwatched line, exists only with a scan.
        if state.get("stats", {}).get(key) and \
                'data-testid":"stat-%s-unwatched"' % key not in html:
            problems.append("dashboard: state counts unwatched %s but the page "
                            "does not paint it" % key)
    return problems


def compare_chrome(html):
    """WS-127: the page must tell the browser it is dark (so native
    scrollbars are dark, not a light artefact) and must not pad the shell,
    which made the page itself scroll beside a full-height sidebar."""
    html = html.replace('\\"', '"')
    problems = []
    if "color-scheme:dark" not in html:
        problems.append("chrome: html lacks color-scheme:dark, native "
                        "scrollbars would paint light")
    if ".nicegui-content{padding:0" not in html:
        problems.append("chrome: the shell is padded, so the page scrolls "
                        "beside the sidebar")
    return problems


def first_tab(base):
    """The first tab key /state.json lists, or None if it cannot be read."""
    code, body = _get(base + "/state.json")
    if code != 200:
        return None
    return next(iter(json.loads(body).get("tabs") or {}), None)


def check(base, only_tab=None):
    code, body = _get(base + "/state.json")
    if code != 200:
        return ["/state.json returned %s" % code]
    tabs = json.loads(body)["tabs"]
    if only_tab is not None:
        if only_tab not in tabs:
            return ["unknown tab %r: state lists %s"
                    % (only_tab, ", ".join(tabs) or "none")]
        tabs = {only_tab: tabs[only_tab]}
    problems = []
    for tab, state in tabs.items():
        # TV Shows and Movies each paint two views; every other tab has one.
        urls = [("watched", "/?tab=%s" % tab)]
        if tab in ("tv", "movies"):
            urls.append(("unwatched", "/?tab=%s&view=unwatched" % tab))
        for which, path in urls:
            code, html = _get(base + path)
            if code != 200:
                problems.append("%s (%s): page returned %s" % (tab, which, code))
                continue
            problems.extend(compare_chrome(html))
            problems.extend(compare_rows(tab, state, html, which))
            if tab == "dashboard" and "headline" in state:
                problems.extend(compare_dashboard(state, html))
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m gui.ui_check")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--fast", action="store_true",
                        help="check one tab only (--tab, else the first)")
    parser.add_argument("--tab", default=None, metavar="KEY",
                        help="with --fast: the tab key to check")
    args = parser.parse_args(argv)
    if args.tab is not None and not args.fast:
        parser.error("--tab needs --fast")
    proc = None
    port = args.port
    if port is None:
        from gui import demo
        proc, port = demo.spawn()
    try:
        base = "http://%s:%d" % (args.host, port)
        only = None
        if args.fast:
            only = args.tab or first_tab(base)
        problems = check(base, only_tab=only) if only else check(base)
    finally:
        if proc is not None:
            proc.terminate()
    for line in problems:
        print(line)
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
