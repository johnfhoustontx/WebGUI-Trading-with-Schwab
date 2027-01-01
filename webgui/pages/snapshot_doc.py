"""The Symbol Snapshot board: one HTML document, filled in by a small poller.

The layout, sizes and colours are the owner's reference board
(docs/plans/assets/symbol-snapshot-reference.html): a 16:9 grid of a header,
a stage, a Bull and a Bear card, and three figure cards. Where the reference
has a figure typed in, this document has an empty element:

* ``data-k="header.price"``: a text figure, set from the board's data by its path;
* ``data-h="metrics"``: a list the server renders (:func:`fragments`);
* ``data-svg="stage"``: a graphic the server draws (``pages/snapshot_svg.py``).

A stage with a gamma terrain comes as a ``scene`` instead, and
``snapshot_stage.js`` (inlined here) draws it so the viewer can drag it round:
the board's one control, with a Reset view button that shows once it is turned.

The reference's "Test a price" slider is gone by the owner's decision: the
board is a point-in-time display. Its pictures and typefaces are served as
files from ``asset_base``; nothing is loaded from another site.

This is a raw document (an ``HTMLResponse``), so its styling is its own CSS,
outside the Tailwind rule that binds NiceGUI pages. It imports no NiceGUI.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import json
from html import escape
from pathlib import Path

_FONTS = (("Barlow", "barlow"), ("Barlow Semi Condensed", "barlow-semi-condensed"))
_WEIGHTS = (400, 500, 600)
NO_CASE = "No case yet"
_STAGE_JS = (Path(__file__).with_name("snapshot_stage.js")).read_text(encoding="utf-8")


def _font_faces(asset_base):
    return "".join(
        f"@font-face{{font-family:'{family}';font-weight:{weight};font-style:normal;"
        f"font-display:swap;src:url({asset_base}/{name}-{weight}.woff2) format('woff2')}}"
        for family, name in _FONTS for weight in _WEIGHTS)


_CSS = """
html{font-size:min(1vw,1.7778vh)}
body{margin:0;background:#0a0e12}
*{box-sizing:border-box;min-width:0}
[hidden]{display:none!important}
.wrap{min-height:100vh;display:flex;align-items:center;justify-content:center;background:radial-gradient(ellipse at 45% 0%,#26323d,#0a0e12 65%);color:#eef4f6;font-family:Barlow,'Helvetica Neue',Arial,sans-serif;font-size:1rem;line-height:1.35}
.g{display:grid;width:100rem;height:56.25rem;padding:.875rem;gap:.75rem;grid-template-columns:31.25rem 18.125rem 16.625rem 30rem;grid-template-rows:5.25rem 26.5rem 21.25rem}
.card{position:relative;overflow:hidden;border-radius:1.25rem;background:linear-gradient(160deg,#18212a,#0b1015 70%);box-shadow:inset 0 1px 0 rgba(255,255,255,.16),inset 0 0 0 1px rgba(255,255,255,.05),0 1.375rem 2.75rem rgba(0,0,0,.55),0 .25rem .625rem rgba(0,0,0,.4)}
.sc{font-family:'Barlow Semi Condensed',Barlow,sans-serif}
.mu{color:#a7b6c0}
[data-t=pos]{color:POS}[data-t=neg]{color:NEG}
h2{margin:0;font-size:1.375rem;line-height:1.12;font-weight:600}
.sub{font-size:.875rem;color:#a7b6c0;margin-top:.1875rem;min-height:1.1875rem}
.hd{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;gap:1.375rem;padding:0 1.5rem 0 .875rem}
.who{display:flex;align-items:center;gap:1rem}
.logo{flex:none;width:3.75rem;height:3.75rem;border-radius:.875rem;background:#26323c;display:flex;align-items:center;justify-content:center;font-size:1.0625rem;font-weight:600;color:#dfe7eb;letter-spacing:.02em}
h1{margin:0;font-size:1.625rem;line-height:1.1;font-weight:600;white-space:nowrap;max-width:22rem;overflow:hidden;text-overflow:ellipsis}
.sector{font-size:.875rem;color:#a7b6c0;white-space:nowrap;max-width:22rem;overflow:hidden;text-overflow:ellipsis;min-height:1.1875rem}
.px{display:flex;align-items:baseline;gap:.75rem}
.px b{font-size:3.625rem;line-height:1;font-weight:600;letter-spacing:-.01em}
.px span{font-size:1.3125rem;font-weight:600;white-space:nowrap}
.px span.ext{font-size:1rem}.px span:empty{display:none}
.chg{display:flex;flex-direction:column;gap:.1875rem;line-height:1.1;align-self:center}
.rng{width:14.75rem}
.rng .ends{display:flex;justify-content:space-between;font-size:.875rem}
.rng .ends b{font-weight:600}
.rail{position:relative;height:.625rem;margin-top:.5625rem;border-radius:.3125rem;background:#05080b;box-shadow:inset 0 .125rem .25rem rgba(0,0,0,.9),0 1px 0 rgba(255,255,255,.12)}
.rail i{position:absolute;left:0;top:0;height:.625rem;border-radius:.3125rem;background:linear-gradient(GLIGHT,GDARK)}
.rail u{position:absolute;top:-.25rem;width:1.125rem;height:1.125rem;margin-left:-.5625rem;border-radius:.5625rem;background:radial-gradient(circle at 35% 30%,#fff,#a9b6bd);box-shadow:0 .1875rem .375rem rgba(0,0,0,.6)}
.mets{display:flex;flex-wrap:wrap;gap:.5rem 1.625rem}
.mets .l{font-size:.875rem;color:#a7b6c0}
.mets .v{font-size:1.5rem;line-height:1.2;font-weight:600;white-space:nowrap}
.st{grid-column:1/4}
.stage{position:absolute;left:0;top:0;width:67.5rem;height:26.5rem}
.st[data-stage=stale] .stage,.st[data-stage=cold] .stage{opacity:.55}
.stage.live{cursor:grab;touch-action:pan-y;user-select:none;-webkit-user-select:none}
.stage.live.turning{cursor:grabbing}
.sthead{position:absolute;left:1.5rem;top:1.25rem;width:21.875rem;pointer-events:none}
.turn{position:absolute;right:1.5rem;top:1.125rem;display:flex;align-items:center;gap:.75rem;font-size:.875rem;color:#a7b6c0}
.turn button{font:inherit;color:#eef4f6;padding:.25rem .75rem;border-radius:.5rem;border:1px solid rgba(255,255,255,.22);background:linear-gradient(#303e49,#1d2830);cursor:pointer}
.tnote{position:absolute;left:1.5rem;bottom:2.625rem;font-size:.8125rem;line-height:1.125rem;color:#a7b6c0;pointer-events:none}
.sthead h2{font-size:1.5625rem}
.sthead .s{margin-top:.5rem;font-size:1rem;color:#cdd8de}
.ctx{position:absolute;right:1.5rem;bottom:1.125rem;text-align:right;white-space:nowrap;font-size:.9375rem;line-height:1.25rem}
.ctx b{font-weight:600}
.foot{position:absolute;left:1.5rem;bottom:1.125rem;font-size:.875rem;color:#a7b6c0;white-space:nowrap}
.foot b{font-weight:600;color:#ffd29a;margin-left:.75rem}
.cs{grid-column:4;height:23.875rem}
.cs.bull{grid-row:2/4;background:#01140d}
.cs.bear{grid-row:2/4;align-self:end;background:#140203}
.cs img{position:absolute;left:0;top:0;width:100%;height:100%;object-fit:cover;object-position:50% 0;-webkit-mask-image:linear-gradient(#000 78%,transparent 99%);mask-image:linear-gradient(#000 78%,transparent 99%)}
.cs .body{position:absolute;left:1.5rem;right:1.5rem;bottom:1.25rem}
.cs h2{margin:0 0 .375rem;font-size:2.5rem;line-height:1.1}
.cs.bull h2{color:GLIGHT}.cs.bear h2{color:RLIGHT}
.cs ul{margin:0;padding:0;list-style:none;font-size:1.125rem;line-height:1.5rem;font-weight:500}
.cs li+li{margin-top:.3125rem}
.cs .when{font-size:.8125rem;color:#a7b6c0;margin-top:.25rem;min-height:1rem}
.ck{position:absolute;right:1.25rem;top:1.25rem;width:3.5rem;height:3.5rem;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:2.25rem;font-weight:600;color:#06140d;background:radial-gradient(circle at 35% 30%,#eafff5,POS 55%,GDARK);box-shadow:0 .375rem .875rem rgba(0,0,0,.6),inset 0 1px 0 rgba(255,255,255,.6)}
.bear .ck{color:#190504;background:radial-gradient(circle at 35% 30%,#fff0ee,NEG 55%,RDARK)}
.why{font-size:.875rem;line-height:1.125rem;color:#cdd8de;margin-top:.375rem}
.why:empty{display:none}
.cs.dim img{filter:saturate(.45) brightness(.6)}
.cs.dim .body{opacity:.62}
.logo.has{background:#fff}
.logo img{width:100%;height:100%;padding:.375rem;object-fit:contain}
.pad{position:relative;padding:1.125rem 1.25rem 0}
.leftsvg{position:absolute;left:.875rem;top:4.875rem;width:18.5rem;height:14.75rem}
.fig{position:absolute;right:1.25rem;top:3.625rem;width:10.5rem;margin:0;font-size:.9375rem}
.fig div{display:flex;justify-content:space-between;align-items:center;height:2rem;border-bottom:1px solid rgba(255,255,255,.1);white-space:nowrap}
.fig dt{color:#a7b6c0}.fig dd{margin:0;font-weight:600}
.gauge{width:14.75rem;height:8.3125rem;margin:.125rem auto 0}
.vb{padding:.25rem 1.25rem 0}
.vb .row{display:flex;justify-content:space-between;font-size:.9375rem;line-height:1.25rem}
.vb .row span{color:#cdd8de}.vb .row b{font-weight:600}
.track{height:.75rem;margin:.1875rem 0 .5625rem;border-radius:.375rem;background:#05080b;box-shadow:inset 0 .125rem .25rem rgba(0,0,0,.9),0 1px 0 rgba(255,255,255,.12)}
.track i{display:block;height:.75rem;border-radius:.375rem}
.track i.warm{background:linear-gradient(#ffd29a,#e0761a)}.track i.cool{background:linear-gradient(#c5d3db,#637a88)}
.big{margin-top:.375rem;font-size:2.25rem;line-height:1;font-weight:600;min-height:2.25rem}
.spheres{height:3.75rem;margin-top:.25rem}
.counts{display:flex;justify-content:space-between;margin:0 1.25rem .375rem;font-size:.875rem;line-height:1.125rem}
.fl{padding:0 1.25rem}
.fl table{width:100%;font-size:.8125rem;line-height:1.125rem;border-collapse:separate;border-spacing:0}
.fl td,.fl th{padding:.3125rem .4375rem .3125rem 0;border-top:1px solid rgba(255,255,255,.1);text-align:left;font-weight:400;white-space:nowrap}
.fl td.p{padding-right:0}
.fl td.w{font-weight:600}.fl td.p{text-align:right;font-weight:600}
.chip{margin-top:.3125rem;padding:.5rem .75rem;border-radius:.625rem;background:linear-gradient(#303e49,#1d2830);box-shadow:inset 0 1px 0 rgba(255,255,255,.18),0 .375rem .75rem rgba(0,0,0,.4);font-size:.9375rem;line-height:1.125rem;font-weight:600}
.chip:empty{display:none}
.none{font-size:1.5rem;color:#a7b6c0;text-align:center;max-width:36rem}
.none b{display:block;font-size:2.25rem;color:#eef4f6;margin-bottom:.5rem}
@media (max-width:480px) and (orientation:portrait){html{font-size:15px}.g{display:flex;flex-direction:column;width:100%;height:auto}.hd{flex-wrap:wrap;padding:16px}.st{overflow-x:auto;min-height:26.5rem}.stage.live{touch-action:auto}.p{min-height:22rem}.g>.cs{height:24rem;align-self:stretch}.fig{position:static;width:auto;margin:15.5rem 20px 16px}}
"""

_BODY = """
<div class="wrap">
<div class="none" id="none" hidden><b>Not covered</b>This symbol is not one the app holds. Go back to the tiles and pick one.</div>
<div class="none" id="cold" hidden><b>Waiting for data</b>The options service has not published its board yet. This page fills in on its own when it does.</div>
<main class="g" id="grid" hidden>
<header class="hd card">
<div class="who"><div class="logo" id="lg"><span id="lgt" data-k="display"></span><img id="lgi" alt="" hidden></div><div><h1 data-k="header.name"></h1><div class="sector" data-k="header.sector_line"></div></div></div>
<div class="px sc"><b data-k="header.price"></b><div class="chg"><span data-k="header.change" data-tone="header.tone"></span><span class="ext" data-k="header.ext" data-tone="header.ext_tone"></span></div></div>
<div class="rng"><div class="ends"><b data-k="header.low52"></b><span class="mu">52-week range</span><b data-k="header.high52"></b></div><div class="rail"><i id="rfill"></i><u id="rdot"></u></div></div>
<div class="mets" data-h="metrics"></div>
</header>
<section aria-label="Price levels and options signals" class="st card" id="st">
<div class="stage sc" data-svg="stage"></div>
<div class="sthead"><h2 data-k="stage.title"></h2><div class="s" data-k="stage.sub"></div></div>
<div class="turn sc" id="turn" hidden><span>Drag to turn</span><button id="home" type="button" hidden>Reset view</button></div>
<div class="tnote sc" id="tnote"></div>
<div class="ctx sc" data-h="context"></div>
<div class="foot sc"><span data-k="as_of"></span><b data-k="stage.stamp"></b></div>
</section>
<section aria-label="Bull case" class="cs bull card" id="bullcard">
<img src="ASSETS/bull.webp" alt="">
<div class="ck" id="bullck" hidden>&#10003;</div>
<div class="body"><h2>Bull case</h2><ul data-h="bull"></ul><div class="why" data-k="bull.why"></div><div class="when" data-k="bull.date"></div></div>
</section>
<section aria-label="Company figures" class="p card">
<div class="leftsvg sc" data-svg="left"></div>
<div class="pad"><h2 data-k="left.title"></h2><div class="sub" data-k="left.sub"></div></div>
<dl class="fig sc" data-h="left_rows"></dl>
</section>
<section aria-label="Volatility" class="p card">
<div class="pad"><h2 data-k="vol.title"></h2><div class="sub" data-k="vol.sub"></div></div>
<div class="gauge sc" data-svg="gauge"></div>
<div class="vb sc" data-h="vol_bars"></div>
</section>
<section aria-label="Flow alerts" class="p card">
<div class="pad"><h2 data-k="flow.title"></h2><div class="big sc" data-k="flow.big" data-tone="flow.tone"></div><div class="sub" data-k="flow.sub"></div></div>
<div class="spheres" data-svg="spheres"></div>
<div class="counts" data-h="flow_counts"></div>
<div class="fl sc"><table><tbody data-h="flow_rows"></tbody></table><div class="chip" data-k="flow.chip"></div></div>
</section>
<section aria-label="Bear case" class="cs bear card" id="bearcard">
<img src="ASSETS/bear.webp" alt="">
<div class="ck" id="bearck" hidden>&#10003;</div>
<div class="body"><h2>Bear case</h2><ul data-h="bear"></ul><div class="why" data-k="bear.why"></div><div class="when" data-k="bear.date"></div></div>
</section>
</main>
</div>
"""

# The one script: fetch the board's data, and when its version moved put each
# figure in its place. Text goes in as text; only the server's own fragments
# and graphics go in as markup.
_SCRIPT = """
(function () {
  var url = DATA_URL, logo = LOGO_URL, every = POLL_MS, last = '';
  var $ = function (id) { return document.getElementById(id); };
  function at(o, path) { return path.split('.').reduce(function (a, k) { return a == null ? a : a[k]; }, o); }
  function each(attr, fn) { Array.prototype.forEach.call(document.querySelectorAll('[' + attr + ']'), function (e) { fn(e, e.getAttribute(attr)); }); }
  function draw(d) {
    var ok = d.state === 'ok';
    $('grid').hidden = !ok; $('cold').hidden = !(d.state === 'cold'); $('none').hidden = ok || d.state === 'cold';
    if (!ok) { return; }
    each('data-k', function (e, k) { var v = at(d, k); e.textContent = v == null ? '' : v; });
    each('data-tone', function (e, k) { e.setAttribute('data-t', at(d, k) || ''); });
    each('data-h', function (e, k) { e.innerHTML = (d.html || {})[k] || ''; });
    each('data-svg', function (e, k) { if (k !== 'stage' || !d.scene) { e.innerHTML = (d.svg || {})[k] || ''; } });
    var host = document.querySelector('[data-svg=stage]'), notes = $('tnote');
    notes.textContent = ''; $('turn').hidden = !d.scene; host.classList.toggle('live', !!d.scene);
    if (d.scene) {
      var st = window.snStage.mount(host, d.scene, function (moved) { $('home').hidden = !moved; });
      $('home').onclick = st.home;
      (d.scene.notes || []).forEach(function (n) { var e = document.createElement('div'); e.textContent = n; notes.appendChild(e); });
    } else { window.snStage.unmount(host); $('home').hidden = true; }
    var pct = d.header.range_pct, shown = typeof pct === 'number';
    $('rfill').style.width = shown ? pct + '%' : '0'; $('rdot').style.left = shown ? pct + '%' : '0'; $('rdot').hidden = !shown;
    $('st').setAttribute('data-stage', d.stage.state);
    $('bullck').hidden = !d.bull.check; $('bearck').hidden = !d.bear.check;
    $('bullcard').classList.toggle('dim', !!d.bull.dim); $('bearcard').classList.toggle('dim', !!d.bear.dim);
    var on = !!d.header.logo && !!logo;
    if (on && !$('lgi').getAttribute('src')) { $('lgi').src = logo; }
    $('lgi').hidden = !on; $('lgt').hidden = on; $('lg').classList.toggle('has', on);
  }
  function poll() {
    fetch(url + '&ver=' + encodeURIComponent(last), { credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
      .then(function (d) { if (!d.unchanged) { last = d.ver || ''; draw(d); } })
      .catch(function () {})
      .then(function () { setTimeout(poll, document.hidden ? every * 5 : every); });
  }
  poll();
})();
"""


def _script_literal(text):
    """``text`` as a JavaScript string that cannot close the script element."""
    return json.dumps(str(text)).replace("<", "\\u003c").replace(">", "\\u003e") \
        .replace("&", "\\u0026")


def _tinted(css, pos_hex, neg_hex):
    """The stylesheet with the theme's green and red, and their shades, in."""
    from pages.snapshot_svg import shade
    for token, colour in (("GLIGHT", shade(pos_hex, 0.45)), ("GDARK", shade(pos_hex, -0.45)),
                          ("RLIGHT", shade(neg_hex, 0.45)), ("RDARK", shade(neg_hex, -0.45)),
                          ("POS", pos_hex), ("NEG", neg_hex)):
        css = css.replace(token, str(colour))
    return css


def document(*, data_url, asset_base, poll_sec, pos_hex, neg_hex,
             logo_url="") -> str:
    """The board's whole document. ``data_url`` and ``logo_url`` already carry
    ``?symbol=``; the logo is asked for only when the data says there is one."""
    assets = escape(str(asset_base), quote=True)
    css = _font_faces(assets) + _tinted(_CSS, pos_hex, neg_hex)
    script = _SCRIPT.replace("DATA_URL", _script_literal(data_url)) \
        .replace("LOGO_URL", _script_literal(logo_url)) \
        .replace("POLL_MS", str(max(1, int(poll_sec)) * 1000))
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<title>Symbol Snapshot</title>\n'
            f'<style>{css}</style>\n</head>\n<body>{_BODY.replace("ASSETS", assets)}'
            f'<script>{_STAGE_JS}{script}</script>\n</body>\n</html>\n')


# ── the lists, rendered here so every text is escaped once, on the server ──

def _e(value):
    return escape("" if value is None else str(value))


def _tone_attr(tone):
    return f' data-t="{_e(tone)}"' if tone in ("pos", "neg") else ""


def _case(lines):
    if not lines:
        return f'<li class="mu">{NO_CASE}</li>'
    return "".join(f"<li>{_e(line)}</li>" for line in lines)


def _vol_bar(bar):
    pct = bar.get("pct")
    fill = (f'<i class="{"cool" if bar.get("tone") == "cool" else "warm"}" '
            f'style="width:{pct:.2f}%"></i>') if isinstance(pct, (int, float)) else ""
    return (f'<div class="row"><span>{_e(bar.get("label"))}</span>'
            f'<b>{_e(bar.get("value"))}</b></div><div class="track">{fill}</div>')


def fragments(board) -> dict:
    """``{holder: html}`` for the lists of a board; ``{}`` when not covered."""
    if not isinstance(board, dict) or board.get("state") != "ok":
        return {}
    flow = board["flow"]
    return {
        "metrics": "".join(
            f'<div><div class="l">{_e(m["label"])}</div><div class="v sc">{_e(m["value"])}</div></div>'
            for m in board["header"]["metrics"]),
        "context": "".join(
            f'<div><span class="mu">{_e(c["label"])}</span> <b>{_e(c["value"])}</b></div>'
            for c in board["stage"]["context"]),
        "left_rows": "".join(
            f'<div><dt>{_e(r["label"])}</dt><dd{_tone_attr(r.get("tone"))}>{_e(r["value"])}</dd></div>'
            for r in board["left"]["rows"]),
        "vol_bars": "".join(_vol_bar(b) for b in board["vol"]["bars"]),
        "flow_counts": (f'<span>{int(flow["calls"])} call side</span>'
                        f'<span>{int(flow["puts"])} put side</span>'),
        "flow_rows": "".join(
            f'<tr><th scope="row">{_e(r["kind"])}</th>'
            f'<td class="w"{_tone_attr(r.get("tone"))}>{_e(r["what"])}</td>'
            f'<td>{_e(r["when"])}</td><td class="p">{_e(r["premium"])}</td></tr>'
            for r in flow["rows"]),
        "bull": _case(board["bull"]["lines"]),
        "bear": _case(board["bear"]["lines"]),
    }
