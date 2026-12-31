"""Headless Chrome capture matrix for the GUI.

    python scripts/capture.py                      every tab x every demo scenario x desktop and phone width
    python scripts/capture.py --scenarios default --tabs dashboard,tv --widths 390
    python scripts/capture.py --url http://127.0.0.1:<port>   an already running server (label "live")

For each demo scenario it starts `python -m gui.main --demo` on a spare port, drives ONE headless Chrome
with a fresh temporary profile over the DevTools protocol, and for every tab and width writes
<name>.png and <name>.dom.html under captures/<scenario>/ (gitignored). A visit FAILS when the page logs an
[app-error], shows the red error banner (or has no banner element, meaning the page never ran), has no build
line in the footer, has an empty tab, did not select the requested tab, or scrolls horizontally at phone width.

Read-only: it only navigates, measures and screenshots; it never clicks, so it can never open the REMOVE flow.
Standard library only. Exit 0 all pass, 1 a visit failed, 2 could not run.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from gui import casing  # noqa: E402

TABS = ("dashboard", "tv", "movies", "search", "protected", "history", "settings")
# missing-config is left out on purpose: that page is a single config error screen with no tabs.
SCENARIOS = ("default", "never-scanned", "watcher-mismatch", "service-down",
             "long-text", "huge-list", "in-flight")
WIDTHS = (1280, 390)
EXTRA_WIDTHS = {"dashboard": (1095,)}  # the Movies card was once cut off here
EXTRA_VIEWS = {"tv": ("unwatched",), "movies": ("unwatched",)}  # the second view on each review tab
PHONE_MAX = 500  # at or below this width a horizontal scrollbar is a failure

CHROME_CANDIDATES = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")

BUILD_RE = re.compile(r'<[^>]*data-testid="build-footer"[^>]*>\s*(?:[0-9a-f]{7,40}(?:\+dirty)?\s+(?:\d{2}/\d{2}/\d{4}\s+)?\d{1,2}:\d{2}(?:am|pm)|build unknown)')


def find_chrome():
    for path in CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    return shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")


def _tag(dom, attr, value):
    m = re.search(r'<[^>]*\b%s="%s"[^>]*>' % (attr, re.escape(value)), dom)
    return m.group(0) if m else ""


def verify_dom(tab, dom, console, width=None, scenario=None):
    """Problems found in one rendered visit (empty list means it passes)."""
    problems = []
    if scenario not in (None, "default", "live") and 'data-testid="fixture-banner"' not in dom:
        problems.append("fixture scenario %s shows no FIXTURE banner" % scenario)
    if "[app-error]" in console:
        line = next((l.strip() for l in console.splitlines() if "[app-error]" in l), "")
        problems.append("console logged an [app-error]: " + line)
    banner = _tag(dom, "id", "error-banner")
    if not banner:
        problems.append("no error banner element in the page (the page never ran)")
    elif not re.search(r"\bhidden\b", banner):
        problems.append("error banner is visible")
    if not BUILD_RE.search(dom):
        problems.append("footer has no build line")
    if 'aria-selected="true"' not in _tag(dom, "data-testid", "tab-" + tab):
        problems.append("tab %s was not selected" % tab)
    length = re.search(r'data-content-len="(\d+)"', dom)
    if not length:
        problems.append("tab content was not measured")
    elif int(length.group(1)) == 0:
        problems.append("tab %s is empty" % tab)
    if 'data-debug="ok"' not in dom:
        problems.append("window.__debug is not a live handle with state, setTab, forceStatus and help")
    elif 'data-debug-tab="%s"' % tab not in dom:
        problems.append("window.__debug.state() does not report %s as the active tab" % tab)
    if 'data-chrome-scrollbar="yes"' in dom:
        problems.append("a native scrollbar shows in the header, tab area or page beside a short tab (WS-127)")
    if width and width <= PHONE_MAX:
        scroll = re.search(r'data-hscroll="(yes|no)"', dom)
        if not scroll:
            problems.append("page did not report its horizontal overflow")
        elif scroll.group(1) == "yes":
            problems.append("page scrolls horizontally at %dpx wide" % width)
    return problems


# -- a tiny DevTools client (stdlib) ------------------------------------------------------------

def encode_frame(payload, opcode=0x1, mask=None):
    mask = mask if mask is not None else os.urandom(4)
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


class WebSocket:
    def __init__(self, url, timeout=30.0):
        rest = url.split("://", 1)[1]
        host_port, _, path = rest.partition("/")
        host, _, port = host_port.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                           % (path, host_port, key)).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("DevTools closed during the handshake")
            buf += chunk
        head, _, self._buf = buf.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise OSError("DevTools refused the WebSocket upgrade")

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("DevTools closed the connection")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send(self, obj):
        self.sock.sendall(encode_frame(json.dumps(obj).encode("utf-8")))

    def recv(self):
        message = b""
        while True:
            b1, b2 = self._read(2)
            opcode, length = b1 & 0x0F, b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(length)
            if opcode == 0x8:
                return None
            if opcode == 0x9:
                self.sock.sendall(encode_frame(payload, opcode=0xA))
                continue
            if opcode in (0x0, 0x1, 0x2):
                message += payload
                if b1 & 0x80:
                    return json.loads(message.decode("utf-8"))

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Session:
    def __init__(self, ws):
        self.ws, self._id, self.events = ws, 0, []

    def call(self, method, params=None, timeout=30.0):
        self._id += 1
        mine = self._id
        self.ws.sock.settimeout(timeout)
        self.ws.send({"id": mine, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = self.ws.recv()
            if msg is None:
                raise OSError("DevTools closed while waiting for " + method)
            if msg.get("id") == mine:
                if "error" in msg:
                    raise OSError("%s: %s" % (method, msg["error"].get("message")))
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)
        raise OSError("timed out waiting for " + method)

    def pump(self, seconds):
        self.ws.sock.settimeout(0.2)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                msg = self.ws.recv()
            except (socket.timeout, TimeoutError):
                continue
            if msg is None:
                return
            if "method" in msg:
                self.events.append(msg)
        self.ws.sock.settimeout(30.0)

    def evaluate(self, expression):
        res = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        return res.get("result", {}).get("value")


def console_text(events):
    lines = []
    for e in events:
        if e.get("method") == "Runtime.consoleAPICalled":
            args = e["params"].get("args", [])
            lines.append(" ".join(str(a.get("value", a.get("description", ""))) for a in args))
        elif e.get("method") == "Runtime.exceptionThrown":
            d = e["params"].get("exceptionDetails", {})
            lines.append("[app-error] uncaught: %s %s" % (d.get("text", ""),
                                                          d.get("exception", {}).get("description", "")))
    return "\n".join(lines)


# Elements with a data-testid whose right edge lies past the layout viewport (a real scrollbar
# narrows that viewport, so a card that fits here can still be cut off in a browser).
OVERFLOW_JS = ('(function(){var w=document.documentElement.clientWidth,out=[];'
               'document.querySelectorAll("[data-testid]").forEach(function(e){var r=e.getBoundingClientRect();'
               'if(r.width>0&&r.right>w+0.5)out.push(e.getAttribute("data-testid"));});'
               'return out.slice(0,8);})()')
# A poster card's labels stay on one line and inside the card.
WRAP_JS = ('(function(){var out=[];'
           # a check that measured nothing must not pass
           'if(document.querySelector(".bm-posters > *")&&!document.querySelector(".bm-posters .bm-card"))'
           'out.push("no card was measured");document.querySelectorAll(".bm-posters .bm-card").forEach(function(card){'
           'var c=card.getBoundingClientRect();card.querySelectorAll("*").forEach(function(e){'
           'if(e.children.length||!e.textContent.trim()||!e.offsetParent)return;'
           'var r=e.getBoundingClientRect(),f=parseFloat(getComputedStyle(e).fontSize);'
           'if(e.closest(".q-img"))return;'
           'if(r.height>f*2.2||r.right>c.right+0.5)out.push(e.textContent.trim());'
           '});});return out.slice(0,8);})()')
# Every size on screen is one colour: accent text, or dark text on an accent pill.
SIZE_JS = ('(function(){var p=document.createElement("i");p.style.color="var(--accent)";document.body.appendChild(p);'
           'var a=getComputedStyle(p).color;p.remove();var out=[];document.body.querySelectorAll("*").forEach(function(e){'
           'if(e.tagName==="SCRIPT"||e.tagName==="STYLE"||!e.getClientRects().length)return;'
           'var own=[].filter.call(e.childNodes,function(n){return n.nodeType===3;})'
           '.map(function(n){return n.textContent;}).join("");'
           'if(!/\\d\\.\\d+ GB/.test(own))return;var cs=getComputedStyle(e);'
           'if(cs.color!==a&&cs.backgroundColor!==a)out.push(own.trim());});return out.slice(0,8);})()')
# A filled button sits on the light accent, so its label must be the dark ink.
BUTTON_JS = ('(function(){var p=document.createElement("i");p.style.color="var(--on-accent)";document.body.appendChild(p);'
             'var a=getComputedStyle(p).color;p.remove();var out=[];document.querySelectorAll(".q-btn.bg-primary").forEach(function(e){'
             'if(e.getClientRects().length&&getComputedStyle(e).color!==a)out.push(e.textContent.trim());});return out.slice(0,8);})()')
READY_JS = ('document.readyState==="complete" &&!!document.querySelector(\'[data-testid="tab-content"]\')'
            ' && document.querySelector(\'[data-testid="tab-content"]\').innerText.trim().length>0')
MEASURE_JS = ('(function(){var d=document.documentElement,c=document.querySelector(\'[data-testid="tab-content"]\');'
              'd.setAttribute("data-hscroll",d.scrollWidth>d.clientWidth?"yes":"no");'
              'var h=document.querySelector(\'[data-testid="header-bar"]\'),sd=document.querySelector(".bm-side"),bad=false;'
              '[h,sd].forEach(function(r){if(!r)return;r.querySelectorAll("*").forEach(function(e){var cs=getComputedStyle(e);'
              'if(/auto|scroll/.test(cs.overflowX+cs.overflowY)&&(e.offsetWidth-e.clientWidth>1||e.offsetHeight-e.clientHeight>1))bad=true;});'
              'var cs=getComputedStyle(r);if(/auto|scroll/.test(cs.overflowX+cs.overflowY)&&r.scrollHeight>r.clientHeight+1)bad=true;});'
              # On a phone the footer flows under the content, so it counts.
              'var f=document.querySelector(\'[data-testid="build-footer"]\');'
              'var fh=f&&getComputedStyle(f).position==="static"?f.offsetHeight:0;'
              'var shortPage=c&&c.getBoundingClientRect().bottom+16+fh<=innerHeight;'
              'if(shortPage&&d.scrollHeight>innerHeight+1)bad=true;'
              'd.setAttribute("data-chrome-scrollbar",bad?"yes":"no");'
              'var g=window.__debug,live=!!g&&["state","setTab","forceStatus","help"].every(function(m){return typeof g[m]==="function";});'
              'd.setAttribute("data-debug",live?"ok":"missing");d.setAttribute("data-debug-tab",live?String(g.state().active_tab):"");'
              'd.setAttribute("data-content-len",String(c?c.innerText.trim().length:0));})()')


class Browser:
    """One headless Chrome with a fresh temporary profile."""

    def __init__(self, chrome):
        self.profile = tempfile.mkdtemp(prefix="broomarr-capture-")
        self.proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--user-data-dir=" + self.profile,
             "--remote-debugging-port=0", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        marker = Path(self.profile) / "DevToolsActivePort"
        end = time.monotonic() + 20
        port = None
        while time.monotonic() < end and port is None:
            if marker.exists():
                lines = marker.read_text(encoding="utf-8").splitlines()
                if len(lines) >= 2 and lines[0].isdigit():
                    port = int(lines[0])
            if self.proc.poll() is not None:
                raise OSError("Chrome exited before DevTools was ready")
            time.sleep(0.1)
        if port is None:
            raise OSError("Chrome DevTools did not come up")
        targets = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=10).read())
        page = next(t for t in targets if t.get("type") == "page")
        self.ws = WebSocket(page["webSocketDebuggerUrl"])
        self.session = Session(self.ws)
        for domain in ("Page", "Runtime", "Log"):
            self.session.call(domain + ".enable")

    def visit(self, url, png, width, height=900, steps=()):
        """(dom, console) for one visit at a true `width` px layout viewport; writes a full-page screenshot.
        `steps` are JS expressions run in order after load (each click waits for the page to settle)."""
        s = self.session
        s.events = []
        s.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                                                      "deviceScaleFactor": 1, "mobile": False})
        s.call("Page.navigate", {"url": url})
        end = time.monotonic() + 20
        while time.monotonic() < end and not s.evaluate(READY_JS):
            s.pump(0.4)
        s.pump(1.5)  # let the dashboard's automatic service check land
        for step in steps:
            s.evaluate(step)
            s.pump(1.2)
        s.evaluate(MEASURE_JS)
        self.overflow = s.evaluate(OVERFLOW_JS) or []
        self.wrapped = s.evaluate(WRAP_JS) or []
        self.off_colour = s.evaluate(SIZE_JS) or []
        self.pale = s.evaluate(BUTTON_JS) or []
        dom = s.evaluate("document.documentElement.outerHTML") or ""
        size = s.call("Page.getLayoutMetrics")["cssContentSize"]
        shot = s.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True,
                                                  "clip": {"x": 0, "y": 0, "width": width,
                                                           "height": min(size["height"], 6000), "scale": 1}})
        png.write_bytes(base64.b64decode(shot["data"]))
        return "<!DOCTYPE html>" + dom, console_text(s.events)

    def close(self):
        self.ws.close()
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


# -- the demo server per scenario ---------------------------------------------------------------

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class DemoServer:
    def __init__(self, scenario):
        self.port = free_port()
        argv = [sys.executable, "-m", "gui.main", "--demo", "--port", str(self.port)]
        if scenario != "default":
            argv += ["--demo-scenario", scenario]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NICEGUI", "PYTEST", "BROOMARR_WATCH"))}
        self.proc = subprocess.Popen(argv, cwd=str(REPO), env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        end = time.monotonic() + 40
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise OSError("demo server (%s) exited early" % scenario)
            try:
                if urllib.request.urlopen(self.base + "/status.json", timeout=2).status == 200:
                    return
            except OSError:
                time.sleep(0.3)
        raise OSError("demo server (%s) did not start" % scenario)

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def visits(tabs, widths):
    """(tab, width) pairs; the default widths also get each tab's extra ones."""
    default = tuple(widths) == WIDTHS
    return [(tab, width) for tab in tabs
            for width in (*widths, *(EXTRA_WIDTHS.get(tab, ()) if default else ()))]


def wrong_case(dom):
    return ["'%s' should be capitalised" % word for word in casing.page_problems(dom)]


def capture(browser, base, outdir, tabs, widths, scenario=None):
    """Visit every tab at every width; returns {name: [problems]}."""
    outdir.mkdir(parents=True, exist_ok=True)
    results = {}
    for tab, width in visits(tabs, widths):
        for view in (None, *EXTRA_VIEWS.get(tab, ())):
            suffix = "-" + view if view else ""
            query = "&view=" + view if view else ""
            name = "%s%s-%d" % (tab, suffix, width)
            png = outdir / (name + ".png")
            dom, console = browser.visit("%s/?tab=%s%s" % (base, tab, query), png, width)
            (outdir / (name + ".dom.html")).write_text(dom, encoding="utf-8")
            problems = verify_dom(tab, dom, console, width, scenario)
            problems += wrong_case(dom)
            if browser.overflow:
                problems.append("past the right edge at %dpx: %s" % (width, ", ".join(browser.overflow)))
            if browser.wrapped:
                problems.append("card label wraps or spills at %dpx: %s" % (width, ", ".join(browser.wrapped)))
            if browser.off_colour:
                problems.append("size not in the size colour: %s" % ", ".join(browser.off_colour))
            if browser.pale:
                problems.append("filled button label not dark: %s" % ", ".join(browser.pale))
            if not png.exists() or png.stat().st_size == 0:
                problems.append("no screenshot was written")
            results[name] = problems
    return results


# The popup captures: the first TV row opens the item popup; Protect in that popup opens the
# Keep confirm. Each name must appear in the DOM after its steps, or the visit fails.
OPEN_FIRST_ROW = "document.querySelector('[data-testid^=\"row-tv-\"]').click()"
OPEN_PROTECT = "document.querySelector('[data-testid^=\"popup-protect-\"]').click()"
OPEN_FIRST_CARD = "document.querySelector('.bm-posters [data-testid^=\"row-\"]').click()"
START_SELECT = "document.querySelector('[data-testid=\"select-tv\"]').click()"
OPEN_REVIEW = "document.querySelector('[data-testid=\"review-removal\"]').click()"
# The page source names a popup before it opens, so ask the live layout.
SHOWN_JS = ('(function(){var e=document.querySelector(\'[data-testid="%s"]\');'
            'return !!e&&e.getBoundingClientRect().width>0;})()')
# (name, steps, testid that must appear, tab)
POPUP_CAPTURES = (
    ("item-popup", (OPEN_FIRST_ROW,), "item-popup-card", "tv"),
    ("protect-confirm", (OPEN_FIRST_ROW, OPEN_PROTECT), "confirm-popup", "tv"),
    ("protected-popup", (OPEN_FIRST_CARD,), "item-popup-card", "protected"),
    ("history-popup", (OPEN_FIRST_CARD,), "item-popup-card", "history"),
    ("select-bar", (START_SELECT, OPEN_FIRST_ROW), "select-bar", "tv"),
    ("batch-review", (START_SELECT, OPEN_FIRST_ROW, OPEN_REVIEW), "batch-remove", "tv"),
)
# A TV title's popup must still offer its Sonarr page, protected or not.
POPUP_LINKS = {"item-popup": "link-sonarr", "protected-popup": "link-sonarr"}


def capture_popups(browser, base, outdir, widths, scenario=None):
    """Screenshot the item popup and the Protect confirm at every width; returns {name: [problems]}."""
    outdir.mkdir(parents=True, exist_ok=True)
    results = {}
    for width in widths:
        for label, steps, marker, tab in POPUP_CAPTURES:
            name = "%s-%d" % (label, width)
            png = outdir / (name + ".png")
            dom, _console = browser.visit("%s/?tab=%s" % (base, tab), png, width, steps=steps)
            (outdir / (name + ".dom.html")).write_text(dom, encoding="utf-8")
            shown = browser.session.evaluate(SHOWN_JS % marker)
            problems = [] if shown else ["%s did not open" % marker]
            problems += wrong_case(dom)
            link = POPUP_LINKS.get(label)
            # With Sonarr down, a protected title outside the scan has no link to build.
            if scenario == "service-down" and label == "protected-popup":
                link = None
            if link and not browser.session.evaluate(SHOWN_JS % link):
                problems.append("popup has no %s" % link)
            if browser.off_colour:
                problems.append("size not in the size colour: %s" % ", ".join(browser.off_colour))
            if browser.pale:
                problems.append("filled button label not dark: %s" % ", ".join(browser.pale))
            if browser.overflow:
                problems.append("past the right edge at %dpx: %s" % (width, ", ".join(browser.overflow)))
            if not png.exists() or png.stat().st_size == 0:
                problems.append("no screenshot was written")
            results[name] = problems
    return results


def run_shards(scenarios, parts, shard):
    """[(scenario, results)] in order, every shard running at once: each has
    its own browser and server, so the run takes as long as the slowest one."""
    jobs = [(s, p) for s in scenarios for p in parts]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(zip([s for s, _ in jobs], pool.map(lambda j: shard(*j), jobs)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Headless Chrome capture of every GUI tab; exit 0 pass, 1 fail, 2 could not run.")
    ap.add_argument("--url", help="capture an already running server instead of starting demos (label: live)")
    ap.add_argument("--scenarios", default=",".join(SCENARIOS))
    ap.add_argument("--tabs", default=",".join(TABS))
    ap.add_argument("--widths", default=",".join(str(w) for w in WIDTHS))
    ap.add_argument("--out", default=str(REPO / "captures"))
    args = ap.parse_args(argv)
    chrome = find_chrome()
    if not chrome:
        print("Could not run: Chrome was not found.")
        return 2
    tabs = [t for t in args.tabs.split(",") if t]
    widths = [int(w) for w in args.widths.split(",") if w]
    scenarios = ["live"] if args.url else [s for s in args.scenarios.split(",") if s]
    started = time.monotonic()
    failed = 0
    total = 0

    def shard(scenario, part):
        server = browser = None
        try:
            server = None if args.url else DemoServer(scenario)
            browser = Browser(chrome)
            base = args.url.rstrip("/") if args.url else server.base
            out = Path(args.out) / scenario
            if part == "tabs":
                return capture(browser, base, out, tabs, widths, scenario)
            return capture_popups(browser, base, out, widths, scenario)
        finally:
            if browser:
                browser.close()
            if server:
                server.stop()

    parts = ["tabs", "popups"] if "tv" in tabs else ["tabs"]
    try:
        for scenario, results in run_shards(scenarios, parts, shard):
            for name, problems in results.items():
                total += 1
                failed += 1 if problems else 0
                print("  %s %s/%s" % ("FAIL" if problems else "ok  ", scenario, name))
                for p in problems:
                    print("       - " + p)
    except Exception as exc:
        print("Could not run: %s" % exc)
        return 2
    print("Captured %d visits to %s in %.1fs: %s" % (total, args.out, time.monotonic() - started,
                                                     "FAIL" if failed else "PASS"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
