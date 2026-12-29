"""Speed review of the review tables on a 450-item demo library.

Drives headless Chrome with the same browser and demo server as
scripts/capture.py (scenario 'perf-450'), times five user actions in the
browser, and prints the median of three runs as a table. Each timing runs
from the click or input until the change is on screen and one paint frame
has passed, so it includes the server round trip the user feels.

Actions: open the Movies tab, tick "Show close calls", type in search, change
sort, open a poster popup. Writes nothing into captures/. Server-side timings
go to data/logs/perf.jsonl (see gui/perflog.py).

Usage: python scripts/perf_review.py [--runs 3]
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import capture  # noqa: E402  (same browser and demo server as scripts/capture.py)

SCENARIO = "perf-450"
ROWS = 'document.querySelectorAll(\'[data-testid^="row-movie-"]\')'
NOTE_VISIBLE = ("(function(){var n=document.querySelector('[data-testid=\"close-calls-note\"]');"
                "return !!n&&n.offsetParent!==null;})()")
FIRST_ROW ='document.querySelector(\'[data-testid^="row-movie-"]\')'
SET_VALUE = ("var box=document.querySelector('[data-testid=\"search-movie\"]');"
             "var el=box&&box.matches('input')?box:box.querySelector('input');"
             "var set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
             "set.call(el,%s);el.dispatchEvent(new Event('input',{bubbles:true}));")

# Each step: (label, untimed prep JS or None, timed body JS, wait-until JS).
# The timed JS runs inside an async wrapper that waits for the condition and
# then one paint frame before it returns the elapsed milliseconds.
STEPS = (
    ("open Movies tab", None,
     "document.querySelector('[data-testid=\"tab-movies\"]').click();",
     ROWS + ".length>0"),
    ("tick Show close calls", None,
     "window.__pc=" + ROWS + ".length;"
     "document.querySelector('[data-testid=\"show-close-calls-movie\"]').click();",
     NOTE_VISIBLE),
    ("type in search", None,
     "window.__pc=" + ROWS + ".length;" + (SET_VALUE % "'Fixture Film 04'"),
     ROWS + ".length!==window.__pc"),
    ("change sort", "(function(){" + (SET_VALUE % "''") + "})();",
     "window.__first=(" + FIRST_ROW + "||{innerText:''}).innerText;"
     "var opt=[].find.call(document.querySelectorAll('.q-menu .q-item'),"
     "function(e){return e.textContent.indexOf('Title A-Z')>=0;});"
     "if(opt)opt.click();",
     "(" + FIRST_ROW + "||{innerText:''}).innerText!==window.__first"),
    ("open popup", None,
     "" + FIRST_ROW + ".click();",
     "!!document.querySelector('[data-testid=\"popup-close\"]')"),
)

PREP_SORT_MENU = ("(async function(){var end=performance.now()+6000;"
                  "while(!document.querySelector('.q-menu .q-item')&&performance.now()<end)"
                  "{var c=document.querySelector('[data-testid=\"sort-movie\"] .q-field__control');"
                  "if(c)c.click();"
                  "await new Promise(function(r){setTimeout(r,300);});}"
                  "return !!document.querySelector('.q-menu .q-item');})()")

TIMED_TEMPLATE = ("(async function(){var t=performance.now();try{%(body)s}"
                  "catch(e){return 'error: '+e.message;}"
                  "var end=performance.now()+8000;"
                  "while(!(%(cond)s)&&performance.now()<end)"
                  "{await new Promise(function(r){setTimeout(r,5);});}"
                  "await new Promise(function(r){requestAnimationFrame(function(){setTimeout(r,0);});});"
                  "return performance.now()-t;})()")

PREP_CLOSE_CALLS = ("(function(){var cb=document.querySelector('[data-testid=\"show-close-calls-movie\"]');"
                    "return !!cb;})()")


def run_js(session, expression, timeout=30.0):
    res = session.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True,
                                            "returnByValue": True}, timeout=timeout)
    return res.get("result", {}).get("value")


def one_run(browser, base):
    session = browser.session
    session.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 900,
                                                        "deviceScaleFactor": 1, "mobile": False})
    session.call("Page.navigate", {"url": base + "/"})
    end = time.monotonic() + 30
    while time.monotonic() < end and not session.evaluate(capture.READY_JS):
        session.pump(0.3)
    session.pump(1.0)
    results = {}
    for label, prep, body, cond in STEPS:
        if prep:
            run_js(session, prep)
        if label == "change sort":
            run_js(session, PREP_SORT_MENU)
        if label == "tick Show close calls" and not session.evaluate(PREP_CLOSE_CALLS):
            raise OSError("Show close calls checkbox is missing")
        value = run_js(session, TIMED_TEMPLATE % {"body": body, "cond": cond})
        if not isinstance(value, (int, float)):
            raise OSError("%s did not finish: %s" % (label, value))
        results[label] = float(value)
        # Undo the search before the sort step so the sort sees the full list.
        if label == "type in search":
            run_js(session, "(function(){" + (SET_VALUE % "''") + "return true;})()")
            session.pump(0.3)
        if label == "change sort":
            session.pump(0.5)  # let the re-rendered list settle before the popup click
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args(argv)
    chrome = capture.find_chrome()
    server = capture.DemoServer(SCENARIO)
    browser = capture.Browser(chrome)
    runs = {label: [] for label, *_ in STEPS}
    started = time.monotonic()
    try:
        for _ in range(args.runs):
            for label, value in one_run(browser, server.base).items():
                runs[label].append(value)
    finally:
        browser.close()
        server.stop()
    print("%-26s %10s   %s" % ("action (450 items)", "median ms", "runs"))
    for label, *_ in STEPS:
        values = runs[label]
        print("%-26s %10.0f   %s" % (label, statistics.median(values),
                                     " ".join("%.0f" % v for v in values)))
    print("total %.1f s" % (time.monotonic() - started))
    return 0


if __name__ == "__main__":
    sys.exit(main())
