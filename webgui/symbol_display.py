"""Index symbols on screen without Schwab's dollar sign.

Schwab names an index with a leading ``$`` (``$SPX``, ``$VIX``, ``$TICK``),
and the services, the cache views and the config files keep that name: it is
the name Schwab answers to. A reader should see ``SPX``. A future keeps its
slash (``/ES``), so it is never read as a stock.

The symbols reach the screen through hundreds of labels, table cells, chart
labels and sentences the services write, so the rule is applied once, in the
browser, to the TEXT of every page both origins serve: a ``$`` that opens a
word and is followed by a capital letter is dropped. A dollar figure always
has a digit after its ``$`` (``$136.4M``), so money is never touched. Values in
input boxes are not text and stay as they are; a symbol box accepts the plain
name because ``shared.symbols.clean_symbol`` maps it back (``SPX`` -> ``$SPX``).

An element that must show the raw name (Settings -> Configuration, where the
config files' own spelling is what the operator edits) carries the class
:data:`RAW_CLASS`, and nothing inside it is rewritten.

``PATTERN`` is written in the regex syntax Python and JavaScript share, so the
test reads it with ``re`` and checks the same cases the browser sees.
"""

RAW_CLASS = "ns-raw-symbols"

# A "$" that opens a word (start, or after anything but a letter, digit or
# "$"), then a capital and up to six more capitals or digits, with Schwab's
# optional ".X" suffix, and the word ending there.
PATTERN = r"(^|[^A-Za-z0-9$])\$([A-Z][A-Z0-9]{0,6}(?:\.X)?)(?![A-Za-z0-9])"

SYMBOL_DISPLAY_JS = """
(function () {
  if (window.__nsSymbolDisplay) { return; }
  window.__nsSymbolDisplay = true;
  var FIND = new RegExp(%(pattern)r);
  var EVERY = new RegExp(%(pattern)r, "g");
  var SKIP = {SCRIPT: 1, STYLE: 1, TEXTAREA: 1, CODE: 1, PRE: 1, NOSCRIPT: 1};
  function raw(el) {
    for (; el; el = el.parentElement) {
      if (SKIP[el.tagName] || el.isContentEditable) { return true; }
      if (el.classList && el.classList.contains(%(raw)r)) { return true; }
    }
    return false;
  }
  function fix(node) {
    var v = node.nodeValue;
    if (!v || v.indexOf("$") < 0 || !FIND.test(v) || raw(node.parentElement)) { return; }
    var plain = v.replace(EVERY, "$1$2");
    if (plain !== v) { node.nodeValue = plain; }
  }
  function walk(root) {
    if (root.nodeType === 3) { fix(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 11) { return; }
    var it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    var n;
    while ((n = it.nextNode())) { fix(n); }
  }
  function start() {
    walk(document.body);
    new MutationObserver(function (changes) {
      for (var i = 0; i < changes.length; i++) {
        var c = changes[i];
        if (c.type === "characterData") { fix(c.target); continue; }
        for (var j = 0; j < c.addedNodes.length; j++) { walk(c.addedNodes[j]); }
      }
    }).observe(document.body, {childList: true, subtree: true, characterData: true});
  }
  if (document.body) { start(); } else { document.addEventListener("DOMContentLoaded", start); }
})();
""" % {"pattern": PATTERN, "raw": RAW_CLASS}

HEAD_HTML = f"<script>{SYMBOL_DISPLAY_JS}</script>"
