"""Flow: one symbol's price above its call and put premium on one clock, with the
strike ladder beside them, as one ``ui.html`` fragment, and its script.

Price and premium are two plots, never two scales in one box, so a crossing in
the lower plot is always a real one: call dollars overtaking put dollars.

Pure builders. Premium is in $M here except in the raw rows.

Design: docs/plans/2026-12-24-net-premium-flow-redesign-design.md
"""
import math

from pages import fmt as _fmt
from shared.numeric import finite

from . import flow_panels as _fx
from . import flow_parts as _p
from . import flow_replay as _replay
from . import net_prem_model as _m

C, INK, esc = _p.C, _p.INK, _p.esc

VB = (_p.CHART_WIDE, 580)
X0, X1 = 56.0, 692.0
PRICE = (24.0, 196.0)           # top and bottom of the price plot
PREMIUM = (254.0, 560.0)
LABEL_X = 700.0
TIME_Y = 573.0
NET_W = 74.0                    # the bracket's label

EMPTY = "No call or put premium collected for this session yet."
EMPTY_MORE = "It fills in with the next one-minute poll."
LADDER_EMPTY = ("No strike ladder for this session yet. It fills in with the next "
                "one-minute poll.")
DIM = ".6"                      # every ladder bar but the two largest


#############################################
# THE NUMBERS
#############################################

def _whole(v):
    v = finite(v)
    return None if v is None else int(v)


def series_of(rows):
    """The snapshot's ``flow`` rows as parallel arrays, time ascending.

    A row needs both premiums: the fill is the area between them. A missing price
    is ``None``, and the price line breaks there."""
    kept = []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        ts, call, put = (finite(row.get(k)) for k in ("ts", "call_prem", "put_prem"))
        if ts is None or call is None or put is None:
            continue
        kept.append((int(ts), finite(row.get("spot")), call / 1e6, put / 1e6,
                     _whole(row.get("call_vol")), _whole(row.get("put_vol"))))
    kept.sort(key=lambda r: r[0])
    keys = ("ts", "spot", "call", "put", "call_vol", "put_vol")
    return {key: [r[i] for r in kept] for i, key in enumerate(keys)}


def lead(call_m, put_m, symbol):
    """``$SPX: calls lead by $1.02B``."""
    net = call_m - put_m
    amount = _m.money(abs(net), signed=False)
    if amount == "$0":
        return f"{symbol}: calls and puts are level"
    return f"{symbol}: {'calls' if net > 0 else 'puts'} lead by {amount}"


def stories(series):
    """The line under the headline as of EACH reading: whether the lead has
    changed hands, and when the gap was widest. One pass over the session."""
    pairs = [(ts, c - p) for ts, c, p in zip(series["ts"], series["call"], series["put"])]
    settled = {i: ts for i, ts, _side in _m.settled_changes(pairs)}
    out, led, count, changed, last, widest = [], set(), 0, None, 0, None
    for i, (ts, net) in enumerate(pairs):
        if i in settled:
            count, changed = count + 1, settled[i]
        if net:
            last = 1 if net > 0 else -1
            led.add(last)
        if widest is None or abs(net) > widest[1]:
            widest = (ts, abs(net))
        if not last:
            out.append("Neither side has led today.")
            continue
        if count:
            times = {1: "once,", 2: "twice, last"}.get(count, f"{count} times, last")
            first = f"The lead has changed hands {times} at {_fx.fmt_time(changed)}."
        elif len(led) == 2:
            # The other side was ahead, but only in the opening minutes or in passing.
            first = "The lead has not changed hands today."
        else:
            first = f"{'Puts' if last > 0 else 'Calls'} have not led at any point today."
        out.append(f"{first} The gap was widest at {_fx.fmt_time(widest[0])}.")
    return out


def top_strikes(rows):
    """``(most_calls, most_puts)``: the strikes holding the most of each in one
    minute's ladder, or ``None`` without one."""
    if not rows:
        return None
    return max(rows, key=lambda r: r[1])[0], max(rows, key=lambda r: r[2])[0]


def _clean_ladder(rows):
    """One minute's usable rows, highest strike first, premium in $M to the three
    digits that are shown, so the script and this file pick the same two strikes."""
    out = []
    for row in rows or ():
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        k, c, p = (finite(v) for v in row[:3])
        if k is not None and c is not None and p is not None:
            out.append((k, _m._sig(c / 1e6, 3), _m._sig(p / 1e6, 3)))
    return sorted(out, reverse=True) or None


def price_axis(spots, latest_strikes):
    """``(lo, hi, ticks)`` for the price plot: the session's range, stretched to
    take in the latest reading's two strikes while that at most doubles it."""
    live = [s for s in spots if s is not None]
    if not live:
        return 0.0, 1.0, []
    lo, hi = min(live), max(live)
    if hi <= lo:
        pad = abs(hi) * 0.001 or 1.0
        lo, hi = lo - pad, hi + pad
    room = 2 * (hi - lo)
    for k in sorted(latest_strikes or (), key=lambda k: abs(k - (lo + hi) / 2)):
        a, b = min(lo, k), max(hi, k)
        if b - a <= room:
            lo, hi = a, b
    power = 10.0 ** math.floor(math.log10((hi - lo) / 5))
    step = next(s * power for s in (1, 2, 2.5, 5, 10) if s * power >= (hi - lo) / 5)
    first, last = math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9)
    ticks = [round(k * step, 10) for k in range(first, last + 1)]
    return ticks[0], ticks[-1], ticks


#############################################
# THE CHART
#############################################

def level_marks(tops, lo, hi):
    """``[(which, strike, words)]`` for the strikes inside the price axis. The same
    strike on both sides is one line."""
    if not tops:
        return []
    calls, puts = tops
    marks = ([("both", calls, "most calls and puts")] if calls == puts else
             [("call", calls, "most calls"), ("put", puts, "most puts")])
    return [mark for mark in marks if lo <= mark[1] <= hi]


LEVELS = {"call": INK["call_fill"], "put": INK["put_fill"], "both": C["ink_2"]}


def _placed(uid, marks, y_of):
    """The level lines and their words, each hidden unless its strike is on the
    axis. Two labels closer than a line of text are pushed apart."""
    at = {which: (strike, words) for which, strike, words in marks}
    ys = {which: y_of(strike) for which, (strike, _words) in at.items()}
    if len(ys) == 2:
        (a, ka), (b, kb) = ((w, y_of(at[w][0])) for w in at)
        if abs(ka - kb) < 16:
            mid, sign = (ka + kb) / 2, 1 if ka <= kb else -1
            ys = {a: mid - 8 * sign, b: mid + 8 * sign}
    lines, labels = [], []
    for which, colour in LEVELS.items():
        strike, said = at.get(which, (None, ""))
        off = ' style="display:none"' if strike is None else ""
        y = 0 if strike is None else y_of(strike)
        lines.append(f'<line id="{uid}-v-{which}" x1="{X0}" y1="{y:.1f}" x2="{X1}" '
                     f'y2="{y:.1f}" stroke="{colour}" stroke-width="1" '
                     f'stroke-dasharray="5 4"{off}></line>')
        labels.append(_p.text(LABEL_X, ys.get(which, 0),
                              f"{_fmt.strike(strike)} {said}" if off == "" else "",
                              fill=C["ink_2"], node_id=f"{uid}-vt-{which}"))
    return "".join(lines), "".join(labels)


def _bracket(x, yc, yu):
    """``(path, transform)`` of the bracket on the net and its label: left of the
    reading, or right of it in the first sixth of the plot."""
    side = 1 if (x - X0) < (X1 - X0) / 6 else -1
    b = x + side * 10
    tip = b - side * 4
    left = b + 6 if side > 0 else b - 6 - NET_W
    return (f"M{tip:.1f} {yc:.1f}H{b:.1f}V{yu:.1f}H{tip:.1f}",
            f"translate({left:.1f} {(yc + yu) / 2:.1f})")


def _extreme(uid, name, series, xs, y_price, pick):
    live = [(s, i) for i, s in enumerate(series["spot"]) if s is not None]
    if not live:
        return "", None
    value = pick(s for s, _i in live)
    i = next(i for s, i in live if s == value)
    y, near_end = y_price[i], xs[i] > (X0 + X1) / 2
    at = y - 10 if name == "High" else y + 11
    body = _p.text(xs[i] + (-6 if near_end else 6), at, f"{name} {_fmt.price(value)}",
                   anchor="end" if near_end else "start", fill=C["ink_2"],
                   node_id=f"{uid}-{name.lower()}")
    return (f'<circle cx="{xs[i]:.1f}" cy="{y:.1f}" r="2.5" fill="{C["ink_2"]}"></circle>'
            + body), i


def chart(series, ladder, uid):
    """``(svg, geom)``. ``ladder`` is one entry of clean rows (or ``None``) for each
    reading. The marks at the reading shown carry ids: the script moves them."""
    u = _fx._id(uid)
    n = len(series["ts"])
    if not n:
        return "", None
    xs = [_fx._scale(i, 0, max(n - 1, 1), X0, X1) for i in range(n)]
    tops = top_strikes(ladder[-1]) if ladder else None
    p_lo, p_hi, p_ticks = price_axis(series["spot"], tops)
    _zero, m_hi, m_ticks = _m.nice_axis(0.0, max(*series["call"], *series["put"], 0.0),
                                        "dollars")

    def y_price(v):
        return _fx._scale(v, p_lo, p_hi, PRICE[1], PRICE[0])

    def y_prem(v):
        return _fx._scale(v, 0.0, m_hi, PREMIUM[1], PREMIUM[0])

    yp = [None if s is None else y_price(s) for s in series["spot"]]
    yc, yu = [y_prem(v) for v in series["call"]], [y_prem(v) for v in series["put"]]
    shut = _p.close_mark(series["ts"], xs)
    out = [f'<svg viewBox="0 0 {VB[0]} {VB[1]}" role="img" '
           f'aria-label="Price above call and put premium through the session" '
           f'style="display:block;width:100%;height:auto">',
           _p.close_shade(shut, X1, *PRICE), _p.close_shade(shut, X1, *PREMIUM),
           _p.text(X0, 8, "Price", fill=C["ink"], weight=600),
           _p.text(X0, 238, "Premium at current prices", fill=C["ink"], weight=600)]
    for t in p_ticks:
        out.append(_p.rule(X0, X1, y_price(t), C["rule"]))
        out.append(_p.text(X0 - 8, y_price(t), _fmt.strike(t), anchor="end"))
    for t in m_ticks:
        base = abs(t) < 1e-9
        out.append(_p.rule(X0, X1, y_prem(t), C["rule_zero"] if base else C["rule"]))
        out.append(_p.text(X0 - 8, y_prem(t), _m.axis_label(t, "dollars"), anchor="end",
                           fill=C["ink"] if base else C["ink_3"]))

    level_lines, level_words = _placed(u, level_marks(tops, p_lo, p_hi), y_price)
    out.append(level_lines)
    out.append(f'<path d="{_p.trace(xs, yp)}" fill="none" stroke="{C["ink"]}" '
               f'stroke-width="2" stroke-linejoin="round"></path>')
    high, hi_at = _extreme(u, "High", series, xs, yp, max)
    low, lo_at = _extreme(u, "Low", series, xs, yp, min)
    out += [high, low]

    for paths, colour in zip(_fx.ribbon_segments(xs, yc, yu),
                             (INK["call_fill"], INK["put_fill"])):
        for d in paths:
            out.append(f'<path d="{d}" fill="{colour}" fill-opacity=".3"></path>')
    for ys, colour in ((yc, INK["call_fill"]), (yu, INK["put_fill"])):
        out.append(f'<path d="{_p.trace(xs, ys)}" fill="none" stroke="{colour}" '
                   f'stroke-width="2.5" stroke-linejoin="round"></path>')
    out.append(_p.close_label(shut, X1, PREMIUM[0] + 10))
    out.append(f'<rect id="{u}-cover" x="{X0}" y="{PRICE[0] - 4}" width="0" '
               f'height="{PREMIUM[1] - PRICE[0] + 2}" fill="{C["ground"]}" '
               f'style="display:none"></rect>')
    out.append(_p.moving_edge(u, PRICE[0], PREMIUM[1]))
    out.append(f'<line id="{u}-cur" x1="{X0}" y1="{PRICE[0]}" x2="{X0}" '
               f'y2="{PREMIUM[1]}" stroke="{C["ink_2"]}" stroke-width="1" '
               f'style="display:none"></line>')

    # The reading shown: three dots, the bracket on the net, and the names.
    for name, colour, y in (("dp", C["ink"], yp[-1]), ("dc", INK["call_fill"], yc[-1]),
                            ("du", INK["put_fill"], yu[-1])):
        off = ' style="display:none"' if y is None else ""
        out.append(f'<circle id="{u}-{name}" cx="{xs[-1]:.1f}" cy="{y or 0:.1f}" r="4" '
                   f'fill="{colour}" stroke="{C["ground"]}" stroke-width="1.5"{off}>'
                   f'</circle>')
    path, move = _bracket(xs[-1], yc[-1], yu[-1])
    net = series["call"][-1] - series["put"][-1]
    out.append(f'<path id="{u}-brk" d="{path}" fill="none" stroke="{C["ink"]}" '
               f'stroke-width="1.5"></path><g id="{u}-net" transform="{move}">'
               f'<rect x="0" y="-11" width="{NET_W}" height="22" rx="4" '
               f'fill="{C["ink"]}"></rect>'
               + _p.text(NET_W / 2, 0, _m.money(net), anchor="middle", fill=C["ground"], weight=600,
                         node_id=f"{u}-nettext") + "</g>")
    out.append(level_words)
    ends = _fx.declutter([yc[-1], yu[-1]], 16, lo=PREMIUM[0], hi=PREMIUM[1])
    for name, y, colour in (("Calls", ends[0], INK["call_fill"]),
                            ("Puts", ends[1], INK["put_fill"])):
        key = name[0].lower()
        out.append(f'<g id="{u}-e{key}" transform="translate(0 {y:.1f})">'
                   f'<circle cx="{LABEL_X + 4}" cy="0" r="4" fill="{colour}"></circle>'
                   + _p.text(LABEL_X + 13, 0, name, fill=C["ink"], weight=600) + "</g>")
    out.append(_p.time_axis(series["ts"], xs, TIME_Y))
    out.append(f'<rect id="{u}-hit" x="{X0}" y="{PRICE[0]}" width="{X1 - X0}" '
               f'height="{PREMIUM[1] - PRICE[0]}" fill="transparent" '
               f'style="cursor:crosshair"></rect></svg>')
    return "".join(out), {
        "n": n, "xs": xs, "price": (p_lo, p_hi), "prem": (0.0, m_hi),
        "y_price": yp, "y_call": yc, "y_put": yu, "hi_at": hi_at, "lo_at": lo_at}


#############################################
# THE FRAGMENT
#############################################

def tenor(dte):
    """``0-DTE`` for the nearest expiry in the collected window, and a neutral
    phrase when the snapshot carries none."""
    v = finite(dte)
    return "Nearest expiry" if v is None else f"{int(v)}-DTE"


def _figure(uid, key, label, value, swatch=None, colour=None):
    dot = "" if swatch is None else (
        f'<span style="display:inline-block;width:10px;height:3px;margin-right:7px;'
        f'vertical-align:middle;background:{swatch}"></span>')
    return (f'<div><dt id="{uid}-l{key}" style="font-size:12px;font-weight:400;'
            f'color:{C["ink_2"]}">{dot}{esc(label)}</dt>'
            f'<dd id="{uid}-f{key}" style="margin:2px 0 0;font-size:20px;line-height:1.2;'
            f'font-weight:600;white-space:nowrap;color:{colour or C["ink"]}">{esc(value)}</dd></div>')


def _figures(uid, series):
    """The row of figures at the latest reading; the script moves it."""
    spot, call, put, cv, pv = (series[k][-1] for k in
                               ("spot", "call", "put", "call_vol", "put_vol"))
    net, total = call - put, call + put
    tone = INK["call_ink"] if net > 0 else INK["put_ink"] if net < 0 else C["ink"]
    return "".join((
        _figure(uid, "p", f"Price at {_fx.fmt_time(series['ts'][-1])}", _fmt.price(spot)),
        _figure(uid, "c", "Calls", _m.money(call, signed=False), INK["call_fill"],
                INK["call_ink"]),
        _figure(uid, "u", "Puts", _m.money(put, signed=False), INK["put_fill"],
                INK["put_ink"]),
        _figure(uid, "n", "Net", _m.money(net), colour=tone),
        _figure(uid, "s", "Skew", _m.percent(net / total * 100 if total > 0 else None),
                colour=tone),
        _figure(uid, "v", "Contracts, calls / puts",
                "—" if cv is None or pv is None else f"{cv:,} / {pv:,}")))


def _ladder_rows(uid, slots, rows, spot):
    """``slots`` table rows holding the latest minute's ladder. The script refills
    them for another minute, so a row's markup is written once, here."""
    rows = rows or []
    most = max((max(c, p) for _k, c, p in rows), default=0)
    tops = top_strikes(rows) or ()
    near = min(range(len(rows)), key=lambda i: abs(rows[i][0] - spot)) \
        if rows and spot is not None else -1
    cell = "padding:0;height:22px;"
    small = f"{cell}font-size:12px;white-space:nowrap;color:{C['ink_2']};"
    out = []
    for i in range(slots):
        k, c, p = rows[i] if i < len(rows) else (None, 0, 0)
        bar = (f'<div id="{{}}" style="height:14px;border-radius:3px;width:{{:.1f}}%;'
               f'opacity:{"1" if k in tops else DIM};{{}}"></div>')
        scale = 100 / most if most else 0
        put = bar.format(f"{uid}-bu{i}", p * scale,
                         f"margin-left:auto;background:{INK['put_fill']}")
        call = bar.format(f"{uid}-bc{i}", c * scale, f"background:{INK['call_fill']}")
        row = "display:none" if k is None else f"background:{_p.RAISED}" if i == near else ""
        out.append(
            f'<tr id="{uid}-s{i}" style="{row}">'
            f'<td id="{uid}-pu{i}" style="{small}text-align:left">'
            f'{esc(_m.money(p, signed=False))}</td><td style="{cell}">{put}</td>'
            f'<th id="{uid}-k{i}" scope="row" style="{cell}font-weight:600;'
            f'text-align:center">{esc(_fmt.strike(k))}</th><td style="{cell}">{call}</td>'
            f'<td id="{uid}-pc{i}" style="{small}text-align:right">'
            f'{esc(_m.money(c, signed=False))}</td></tr>')
    return "".join(out)


def no_ladder_text(ts):
    """A minute without a ladder says so; the one before it is never carried."""
    return f"No strike ladder at {_fx.fmt_time(ts)}."


def _side(uid, series, ladder, dte):
    live = [s for s in series["spot"] if s is not None]
    span = f"{_fmt.price(min(live))} to {_fmt.price(max(live))}" if live else "—"
    fact = (f'<div style="display:flex;justify-content:space-between;gap:12px;'
            f'padding:4px 0"><dt style="color:{C["ink_2"]};font-weight:400">{{0}}</dt>'
            f'<dd id="{uid}-{{1}}" style="margin:0;font-weight:600">{{2}}</dd></div>')
    now = ladder[-1]
    tops = top_strikes(now) or (None, None)
    facts = "".join(fact.format(*row) for row in (
        ("Most calls at", "topc", _fmt.strike(tops[0])),
        ("Most puts at", "topu", _fmt.strike(tops[1])),
        ("Session range", "range", esc(span))))
    slots = max((len(rows) for rows in ladder if rows), default=0)
    head = (f"padding:0;height:24px;font-size:12px;font-weight:400;color:{C['ink_3']};")
    body = (f'<p style="margin:12px 0 0;color:{C["ink_2"]}">{esc(LADDER_EMPTY)}</p>'
            if not slots else
            f'<p id="{uid}-nolad" style="{"display:none;" if now else ""}'
            f'margin:12px 0 0;color:{C["ink_2"]}">'
            f'{no_ladder_text(series["ts"][-1])}</p>'
            f'<table id="{uid}-lad" style="{"" if now else "display:none;"}width:100%;'
            f'border-collapse:separate;'
            f'border-spacing:0;table-layout:fixed;margin-top:10px"><thead><tr>'
            f'<th scope="col" style="{head}width:18%;text-align:left">Puts</th>'
            f'<th style="{head}width:22%"></th>'
            f'<th scope="col" style="{head}width:20%;text-align:center">Strike</th>'
            f'<th style="{head}width:22%"></th>'
            f'<th scope="col" style="{head}width:18%;text-align:right">Calls</th>'
            f'</tr></thead><tbody>{_ladder_rows(uid, slots, now, series["spot"][-1])}</tbody></table>')
    return (f'<div style="{_p.SIDE}"><div style="display:flex;'
            f'justify-content:space-between;align-items:center;gap:12px">'
            f'<h3 style="{_p.H3}">Premium by strike</h3>'
            f'<span style="color:{C["ink_2"]}">{esc(tenor(dte))}</span></div>'
            f'<dl style="margin:10px 0 0">{facts}</dl>{body}</div>'), slots


def heads(series, symbol, told, step=2):
    """``[[reading, title, detail or None]]`` for the replay, every ``step``
    readings, with ``told`` from :func:`stories`: a detail is sent only when it
    changes."""
    out, said = [], None
    n = len(series["ts"])
    for i in sorted({*range(0, n, step), n - 1}):
        detail = told[i]
        out.append([i, lead(series["call"][i], series["put"][i], symbol),
                    None if detail == said else detail])
        said = detail
    return out


def panel(rows, ladder, symbol, dte, *, now, uid):
    """``(html, payload)``; the payload is ``None`` with nothing collected."""
    u = _fx._id(uid)
    series = series_of(rows)
    n = len(series["ts"])
    if not n:
        main = (_p.headline(u, f"{symbol}: {EMPTY[0].lower()}{EMPTY[1:]}", EMPTY_MORE)
                + _p.empty_box(EMPTY))
        return (f'<div id="{u}-root" style="{_p.PANEL}">'
                f'<div style="{_p.MAIN}">{main}</div></div>'), None

    clean = [_clean_ladder(r) for r in _fx.align_ladder(series["ts"], ladder)]
    svg, geom = chart(series, clean, u)
    side, slots = _side(u, series, clean, dte)
    replay = n >= _m.MIN_READINGS
    told = stories(series)
    pill = _fx.session_pill(series["ts"], now=now)
    main = (_p.headline(u, lead(series["call"][-1], series["put"][-1], symbol),
                        told[-1], right=_p.status(pill))
            + f'<div style="display:flex;flex-wrap:wrap;align-items:flex-end;'
              f'justify-content:space-between;gap:12px 20px;margin-top:14px">'
              f'<dl style="display:flex;flex-wrap:wrap;gap:10px 28px;margin:0">'
              f'{_figures(u, series)}</dl>{_p.replay_button(u) if replay else ""}</div>'
            + _p.chart_box(u, svg))
    html = (f'<div id="{u}-root" style="{_p.PANEL}">'
            f'<div style="{_p.MAIN}">{main}</div>{side}</div>')
    sig = _m._sig
    payload = {
        "of": symbol, "n": n, "t": [_fx.fmt_time(ts) for ts in series["ts"]],
        "spot": [None if s is None else round(s, 2) for s in series["spot"]],
        # Exact at the last reading, so the figures match the headline.
        "call": [*(sig(v, 5) for v in series["call"][:-1]), series["call"][-1]],
        "put": [*(sig(v, 5) for v in series["put"][:-1]), series["put"][-1]],
        "cv": series["call_vol"], "pv": series["put_vol"],
        "lad": clean if slots else None,
        "slots": slots, "x0": X0, "x1": X1, "lx": LABEL_X, "nw": NET_W,
        "price": [*geom["price"], *PRICE], "prem": [*geom["prem"], *PREMIUM],
        "hiAt": geom["hi_at"], "loAt": geom["lo_at"], "dim": DIM, "near": _p.RAISED,
        "col": {"call": INK["call_ink"], "put": INK["put_ink"], "ink": C["ink"]},
        "span": (series["ts"][-1] - series["ts"][0]) / 60,
        "heads": heads(series, symbol, told) if replay else []}
    return html, payload


#############################################
# THE SCRIPT
#############################################

_BODY_JS = r"""
  var hit=g('hit'), n=D.n;
  if(!hit||!n) return;
  function X(i){ return n>1 ? D.x0+i/(n-1)*(D.x1-D.x0) : (D.x0+D.x1)/2; }
  function Y(a,v){ return a[3]-(v-a[0])/(a[1]-a[0])*(a[3]-a[2]); }
  function px(v){ return none(v)?'—':v.toLocaleString('en-US',
    {minimumFractionDigits:2,maximumFractionDigits:2}); }
  function strike(v){ return none(v)?'—':v.toFixed(2); }
  function whole(v){ return v.toLocaleString('en-US'); }
  function dot(s,x,y){ show(s,!none(y)); if(!none(y)) set(s,{cx:x.toFixed(1),cy:y.toFixed(1)}); }

  function levels(rows){
    var c=null, p=null, at={};
    (rows||[]).forEach(function(r){
      if(!c||r[1]>c[1]) c=r;
      if(!p||r[2]>p[2]) p=r;
    });
    if(c) at=c[0]===p[0]?{both:c[0]}:{call:c[0],put:p[0]};
    var ys=[], put_=[];
    [['call','most calls'],['put','most puts'],['both','most calls and puts']].forEach(function(w){
      var k=at[w[0]], on=!none(k)&&k>=D.price[0]&&k<=D.price[1];
      show('v-'+w[0],on); show('vt-'+w[0],on);
      if(!on) return;
      var y=Y(D.price,k);
      set('v-'+w[0],{y1:y.toFixed(1),y2:y.toFixed(1)});
      put('vt-'+w[0],strike(k)+' '+w[1]);
      ys.push(y); put_.push(w[0]);
    });
    // Two labels closer than a line of text are pushed apart, order kept.
    if(ys.length===2&&Math.abs(ys[0]-ys[1])<16){
      var top=ys[0]<=ys[1]?0:1, mid=(ys[0]+ys[1])/2;
      ys[top]=mid-8; ys[1-top]=mid+8;
    }
    put_.forEach(function(w,j){ set('vt-'+w,{y:ys[j].toFixed(1)}); });
    put('topc',strike(c&&c[0])); put('topu',strike(p&&p[0]));
    return [c,p];
  }
  function ladder(i){
    var rows=D.lad?D.lad[i]:null, top=levels(rows), k, most=0, near=-1, gap=Infinity;
    if(!D.lad) return;
    show('lad',!!rows); show('nolad',!rows);
    if(!rows){ put('nolad','No strike ladder at '+D.t[i]+'.'); return; }
    rows.forEach(function(r,j){
      most=Math.max(most,r[1],r[2]);
      if(!none(D.spot[i])&&Math.abs(r[0]-D.spot[i])<gap){ gap=Math.abs(r[0]-D.spot[i]); near=j; }
    });
    for(k=0;k<D.slots;k++){
      var r=rows[k], full=r&&(r===top[0]||r===top[1]);
      show('s'+k,!!r); if(!r) continue;
      g('s'+k).style.background=k===near?D.near:'';
      put('k'+k,strike(r[0])); put('pc'+k,money(r[1],false)); put('pu'+k,money(r[2],false));
      [['bc',r[1]],['bu',r[2]]].forEach(function(b){
        var e=g(b[0]+k);
        e.style.width=(most?b[1]/most*100:0).toFixed(1)+'%'; e.style.opacity=full?'1':D.dim;
      });
    }
  }
  var shown=-1;
  function at(i,x){
    var c=D.call[i], p=D.put[i], net=c-p, sum=c+p, yc=Y(D.prem,c), yp=Y(D.prem,p);
    if(none(x)) x=X(i);
    dot('dp',x,none(D.spot[i])?null:Y(D.price,D.spot[i])); dot('dc',x,yc); dot('du',x,yp);
    // The bracket stands left of the reading, or right of it early on.
    var s=(x-D.x0)<(D.x1-D.x0)/6?1:-1, b=x+s*10, tip=(b-s*4).toFixed(1);
    set('brk',{d:'M'+tip+' '+yc.toFixed(1)+'H'+b.toFixed(1)+'V'+yp.toFixed(1)+'H'+tip});
    set('net',{transform:'translate('+(s>0?b+6:b-6-D.nw).toFixed(1)+' '
      +((yc+yp)/2).toFixed(1)+')'});
    if(i===shown) return;
    shown=i;
    put('nettext',money(net,true));
    put('lp','Price at '+D.t[i]);
    put('fp',px(D.spot[i])); put('fc',money(c,false)); put('fu',money(p,false));
    put('fn',money(net,true)); put('fs',pct(sum>0?net/sum*100:null));
    ['fn','fs'].forEach(function(q){
      g(q).style.color=net>0?D.col.call:(net<0?D.col.put:D.col.ink);
    });
    put('fv',none(D.cv[i])||none(D.pv[i])?'—':whole(D.cv[i])+' / '+whole(D.pv[i]));
    ladder(i);
  }
  hit.addEventListener('pointermove',function(e){
    if(run) return;
    var r=hit.getBoundingClientRect(); if(!r.width) return;
    var i=Math.max(0,Math.min(n-1,Math.round((e.clientX-r.left)/r.width*(n-1))));
    var x=X(i).toFixed(1);
    set('cur',{x1:x,x2:x}); show('cur',true); at(i);
  });
  function out(){ if(run) return; show('cur',false); at(n-1); }
  hit.addEventListener('pointerleave',out);
  hit.addEventListener('pointercancel',out);

  // ---- replay --------------------------------------------------------------
  var saved=null, headAt=-1, ends=null;
  function begin(){
    show('cur',false); headAt=-1;
    saved=[g('title').textContent,g('detail').textContent];
    ends=['c','p'].map(function(k){ return g('e'+k).getAttribute('transform'); });
    show('cover',true);
  }
  function names(i){
    var a=Y(D.prem,D.call[i]), b=Y(D.prem,D.put[i]), gap=16-Math.abs(a-b);
    if(gap>0){ if(a<=b){ a-=gap/2; b+=gap/2; } else { a+=gap/2; b-=gap/2; } }
    set('ec',{transform:'translate(0 '+a.toFixed(1)+')'});
    set('ep',{transform:'translate(0 '+b.toFixed(1)+')'});
  }
  function frame(p){
    var pos=p*(n-1), i=Math.floor(pos), x=X(pos);
    set('cover',{x:x.toFixed(1),width:(D.x1-x+3).toFixed(1)});
    edge(x,D.t[i],D.x0,D.x1);
    at(i,x); names(i);
    show('high',D.hiAt<=i); show('low',D.loAt<=i);
    while(headAt+1<D.heads.length&&D.heads[headAt+1][0]<=i){
      var h=D.heads[++headAt]; put('title',h[1]); if(h[2]!==null) put('detail',h[2]);
    }
  }
  function rest(){
    show('cover',false); show('high',true); show('low',true);
    put('title',saved[0]); put('detail',saved[1]);
    set('ec',{transform:ends[0]}); set('ep',{transform:ends[1]});
    at(n-1);
  }
  shown=n-1;                 // the panel arrives drawn at its latest reading
"""


def script(uid, payload):
    """The panel's script, or ``""`` with nothing collected."""
    return _replay.script(uid, payload, _BODY_JS) if payload else ""
