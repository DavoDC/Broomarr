"""The page's `window.__debug` handle (WS-057, WS-091): a live object, not a
snapshot. No NiceGUI import, no safety logic, read-only except `setTab`
(which clicks a tab button exactly as a person would) and `forceStatus`
(which only overlays the page's own copy of the status numbers).

    __debug.version        build id of the process that served this page
    __debug.state()        what the page shows right now: active tab, header
                           text, painted row test ids, tab badges, scan
                           banner, error banner, last poll and last error,
                           plus the status snapshot (with any forced fields)
    __debug.setTab(key)    switch tab like a click; false for an unknown key
    __debug.forceStatus(o) overlay fields on state().status until
                           forceStatus(null); sets data-forced-status on <html>
    __debug.help()         this list as text

The status snapshot's own keys (tabs, counts, last_scan, demo, build_sha,
build_id) stay as top-level properties for older readers.
"""
import json

METHODS = ("state", "setTab", "forceStatus", "help")

_HELP = ("window.__debug: version, state(), setTab(key), forceStatus(obj|null), "
         "help(). Deep link /?tab=<tab>. Data: /state.json, "
         "/state/<tab>.json, /status.json, /api/build.")

_TEMPLATE = """(function(){
var snap = %(snapshot)s, forced = null, h = window.__debug || {};
function q(s){return document.querySelector(s);}
function txt(s){var e=q(s);return e?e.innerText.trim():null;}
function active(){var b=q('[role=tab][aria-selected="true"]');
  var t=b&&b.getAttribute('data-testid');return t?t.slice(4):null;}
function rows(){return Array.prototype.map.call(
  document.querySelectorAll('[data-testid^="row-"]'),
  function(e){return e.getAttribute('data-testid');});}
Object.keys(snap).forEach(function(k){h[k]=snap[k];});
h.version = snap.build_id || null;
h.active_tab = %(tab)s;
h.state = function(){
  var r=rows(), b=q('#error-banner');
  return {version:h.version, active_tab:active(), header:txt('[data-testid=header-text]'),
    row_count:r.length, rows:r, hold_badge:(txt('[data-testid=tab-hold]')||'').split('\\n').pop(),
    scan_banner:txt('[data-testid=scan-banner]'),
    error_banner_visible:!!(b&&!b.hidden), last_error:h.last_error||null,
    last_poll:h.last_poll||null, forced:forced,
    status:Object.assign({}, snap, forced||{})};};
h.setTab = function(key){var b=q('[data-testid="tab-'+key+'"]');
  if(!b)return false;b.click();return true;};
h.forceStatus = function(obj){forced=obj||null;
  document.documentElement.setAttribute('data-forced-status',obj?'yes':'no');
  return forced;};
h.help = function(){return %(help)s;};
window.__debug = h;})();"""


def script(snapshot, tab):
    """The <script> markup that installs the live handle."""
    body = _TEMPLATE % {"snapshot": json.dumps(snapshot),
                        "tab": json.dumps(tab), "help": json.dumps(_HELP)}
    return "<script>%s</script>" % body.replace("</", "<\\/")
