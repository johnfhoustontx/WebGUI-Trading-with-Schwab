"""Net Premium: the headline, the chart over its field, the split and the board,
as one ``ui.html`` fragment, and the script that drives it.

Pure builders over ``net_prem_model``. Nothing here imports ``gamma``, which
imports this; the page passes the symbol groups and the per-symbol colours in.

The chart lights ONE plotted line (the spotlight) and keeps every unplotted
symbol behind it as a faint line, so the field is visible without plotting it.
Geometry is worked out here once; the script gets the axis ends and the values.

Design: docs/plans/2026-12-24-net-premium-flow-redesign-design.md
"""
from bisect import bisect_left

from . import flow_panels as _fx
from . import flow_parts as _p
from . import flow_replay as _replay
from . import net_prem_model as _m

C, INK, esc = _p.C, _p.INK, _p.esc

_FRAMES = _p.LastFew(2)      # one replay board per payload, for every page open
VB = (_p.CHART_WIDE, 480)
PLOT = (56.0, 12.0, 736.0, 440.0)       # x0, y0, x1, y1
LABEL_X = 746.0
TIME_Y = 458.0
LABEL_GAP = 17.0
LINE_W, SPOT_W = 1.5, 3
GHOST_POINTS = 90
RING_R = 6

PICK_EVENT = "fx_net_prem_pick"
GROUP_EVENT = "fx_net_prem_group"
DO_EVENT = "fx_net_prem_do"
FLOW_EVENT = "fx_net_prem_flow"
ACTIONS = ("clear", "reset", "group")

MODE_WORDS = {
    "skew": ("Skew %", "Net as a share of each symbol's own premium, so any two compare."),
    "dollars": ("Dollars", "Call dollars minus put dollars, on one shared scale."),
}
EMPTY = {
    "loading": ("Loading today's premium", "One moment."),
    "never": ("Net premium has not been published yet",
              "The options service writes it once a minute during the session."),
    "ready": ("No premium collected yet",
              "The panel fills in with the session's first reading."),
}
NOTHING_PLOTTED = "Pick a symbol from the board to plot it."


def fmt(v, mode):
    return _m.percent(v) if mode == "skew" else _m.money(v)


#############################################
# THE CHART
#############################################

def area(xs, ys, zero):
    """``(above, below)``: the area between a line and zero, as path data, split
    exactly where the line crosses. A gap in the line is a gap in the area."""
    out, run, side = {-1: [], 1: []}, [], 0

    def flush():
        if side and len(run) > 1:
            out[side].append(f"{_p.trace(*zip(*run))}V{zero:.1f}H{run[0][0]:.1f}Z")

    for x, y in zip(xs, ys):
        if y is None:
            flush()
            run, side = [], 0
            continue
        now = (y > zero) - (y < zero)           # pixels: up is smaller
        if now and side and now != side:
            px, py = run[-1]
            cross = (px + (x - px) * (zero - py) / (y - py), zero)
            run.append(cross)
            flush()
            run = [cross]
        side = now or side
        run.append((x, y))
    flush()
    return "".join(out[-1]), "".join(out[1])


def _series(rows, mode):
    return [(ts, _m.value(call, put, mode)) for ts, call, put in rows]


def ring_label(symbol, side, ts):
    return f"{symbol} first {'call' if side > 0 else 'put'}-led {_fx.fmt_time(ts)}"


def _ring_box(x, label):
    """``(x, width)`` of a ring's label: left of the ring, or right of it when
    there is no room."""
    # The page drops an index symbol's "$", so it takes no width.
    w = len(label.replace("$", "")) * 5.9 + 18
    left = x - 14 - w
    return (left if left > PLOT[0] else x + 14), w


def chart(points, selected, ghosts, colours, mode, spot, uid):
    """``(svg, geom)``: the plotted lines over the faint field.

    The scale comes from the plotted symbols alone; a faint line that runs past it
    is clipped. Every symbol sits on one timeline, the union of their timestamps,
    because they do not share a clock."""
    u = _fx._id(uid)
    x0, y0, x1, y1 = PLOT
    plotted = [s for s in selected if points.get(s)]
    faint = [s for s in ghosts if points.get(s) and s not in plotted]
    times = sorted({r[0] for s in (*plotted, *faint) for r in points[s]})
    index = {ts: i for i, ts in enumerate(times)}
    n = len(times)
    xs = [_fx._scale(i, 0, max(n - 1, 1), x0, x1) for i in range(n)]
    values = {s: _series(points[s], mode) for s in (*plotted, *faint)}

    scaled = [v for s in (plotted or faint) for _ts, v in values[s] if v is not None]
    lo, hi, ticks = _m.nice_axis(min(scaled, default=0.0), max(scaled, default=0.0), mode)

    def y_of(v):
        return _fx._scale(v, lo, hi, y1, y0)

    zero = y_of(0.0)
    shut = _p.close_mark(times, xs)
    out = [f'<svg viewBox="0 0 {VB[0]} {VB[1]}" role="img" '
           f'aria-label="Net premium by symbol through the session" '
           f'style="display:block;width:100%;height:auto">',
           "<defs>"]
    for name, colour, ya, yb, oa, ob in (
            ("gup", INK["call_fill"], y0, zero, ".5", "0"),
            ("gdn", INK["put_fill"], zero, y1, "0", ".6")):
        out.append(f'<linearGradient id="{u}-{name}" gradientUnits="userSpaceOnUse" '
                   f'x1="0" y1="{ya:.1f}" x2="0" y2="{yb:.1f}">'
                   f'<stop offset="0" stop-color="{colour}" stop-opacity="{oa}"></stop>'
                   f'<stop offset="1" stop-color="{colour}" stop-opacity="{ob}"></stop>'
                   f'</linearGradient>')
    out.append("</defs>")
    out.append(_p.close_shade(shut, x1, y0, y1))
    for t in ticks:
        if abs(t) > 1e-9:
            out.append(_p.rule(x0, x1, y_of(t), C["rule"]))
        out.append(_p.text(x0 - 8, y_of(t), _m.axis_label(t, mode), anchor="end",
                           fill=C["ink"] if abs(t) <= 1e-9 else C["ink_3"]))

    # The nested box clips: a faint line may run far outside the plotted scale.
    out.append(f'<svg x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" '
               f'viewBox="{x0} {y0} {x1 - x0} {y1 - y0}" overflow="hidden">')
    for i, s in enumerate(faint):
        pts = [(xs[index[ts]], None if v is None else y_of(v))
               for ts, v in _m.thin(values[s], GHOST_POINTS)]
        d = _p.trace(*zip(*pts))
        out.append(f'<path id="{u}-g{i}" d="{d}" fill="none" stroke="{C["ghost"]}" '
                   f'stroke-width="1" stroke-linejoin="round"></path>')
    lines = []
    for s in plotted:
        v = [None] * n
        for ts, val in values[s]:
            v[index[ts]] = val
        lines.append({"s": s, "c": colours.get(s, C["ink_2"]), "v": v,
                      "y": [None if q is None else y_of(q) for q in v]})
    lit = next((ln for ln in lines if ln["s"] == spot), None)
    up, down = area(xs, lit["y"], zero) if lit else ("", "")
    out.append(f'<path id="{u}-aup" d="{up}" fill="url(#{u}-gup)"></path>'
               f'<path id="{u}-adn" d="{down}" fill="url(#{u}-gdn)"></path></svg>')
    out.append(_p.rule(x0, x1, zero, C["rule_zero"], width=1.5))

    for i, ln in enumerate(lines):
        d = _p.trace(xs, ln["y"])
        out.append(f'<path id="{u}-l{i}" d="{d}" fill="none" stroke="{ln["c"]}" '
                   f'stroke-width="{SPOT_W if ln is lit else LINE_W}" '
                   f'stroke-linejoin="round"></path>')

    rings = []
    for i, ln in enumerate(lines):
        # Which side leads is the same in both scales, so the ring is too.
        pairs = _series(points[ln["s"]], "skew")
        ts = _m.first_on_current_side(pairs)
        if ts is None:
            continue
        last = next(v for _t, v in reversed(pairs) if v is not None)
        label = ring_label(ln["s"], last, ts)
        bx, bw = _ring_box(xs[index[ts]], label)
        rings.append({"i": i, "at": index[ts], "label": label, "bx": bx, "bw": bw})
        out.append(f'<circle id="{u}-o{i}" cx="{xs[index[ts]]:.1f}" cy="{zero:.1f}" '
                   f'r="{RING_R}" fill="{C["ground"]}" stroke="{ln["c"]}" '
                   f'stroke-width="2"></circle>')
    if rings:
        own = next((r for r in rings if lines[r["i"]] is lit), None)
        show = own or rings[0]
        ly = min(zero + 24, y1 - 14)
        out.append(f'<g id="{u}-ring" style="{"" if own else "display:none"}">'
                   f'<rect id="{u}-ringbox" x="{show["bx"]:.1f}" y="{ly - 11:.1f}" '
                   f'width="{show["bw"]:.1f}" height="22" rx="4" fill="{_p.RAISED}"></rect>'
                   + _p.text(show["bx"] + 8, ly, show["label"], fill=C["ink"],
                             node_id=f"{u}-ringtext") + "</g>")

    out.append(_p.close_label(shut, x1, y0 + 12))
    out.append(f'<rect id="{u}-cover" x="{x0}" y="{y0 - 6}" width="0" '
               f'height="{y1 - y0 + 12}" fill="{C["ground"]}" style="display:none"></rect>')
    out.append(_p.moving_edge(u, y0, y1))

    ends = [next(y for y in reversed(ln["y"]) if y is not None) for ln in lines
            if any(y is not None for y in ln["y"])]
    named = [(i, ln) for i, ln in enumerate(lines) if any(y is not None for y in ln["y"])]
    for (i, ln), y in zip(named, _fx.declutter(ends, LABEL_GAP, lo=y0, hi=y1)):
        value = next(v for v in reversed(ln["v"]) if v is not None)
        out.append(f'<g id="{u}-e{i}" transform="translate(0 {y:.1f})">'
                   f'<circle cx="{LABEL_X + 4}" cy="0" r="4" fill="{ln["c"]}"></circle>'
                   f'<text x="{LABEL_X + 13}" y="0" dy="0.35em" font-size="12" '
                   f'font-family="{_p.SANS}" fill="{C["ink_2"]}">'
                   f'<tspan font-weight="600" fill="{C["ink"]}">{esc(ln["s"])}</tspan>'
                   f'<tspan id="{u}-ev{i}" dx="5">{esc(fmt(value, mode))}</tspan>'
                   f'</text></g>')
    if n:
        out.append(_p.time_axis(times, xs, TIME_Y))
    if not plotted:
        out.append(_p.text((x0 + x1) / 2, y0 + 40, NOTHING_PLOTTED, size=14,
                           fill=C["ink_2"], anchor="middle"))
    out.append(f'<line id="{u}-cur" x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" '
               f'stroke="{C["ink_2"]}" stroke-width="1" style="display:none"></line>'
               f'<rect id="{u}-hit" x="{x0}" y="{y0}" width="{x1 - x0}" '
               f'height="{y1 - y0}" fill="transparent" style="cursor:crosshair"></rect>'
               f'</svg>')
    return "".join(out), {
        "n": n, "times": times, "labels": [_fx.fmt_time(ts) for ts in times], "xs": xs,
        "lo": lo, "hi": hi, "zero": zero, "lines": lines, "ghosts": faint,
        "rings": rings, "ringy": None if not rings else min(zero + 24, y1 - 14)}


#############################################
# THE TABLES
#############################################

def _bar_cell(uid, i, skew):
    half = 0.0 if skew is None else min(abs(skew), 100.0) / 2
    left = 50 - half if skew is not None and skew < 0 else 50.0
    fill = INK["put_fill"] if skew is not None and skew < 0 else INK["call_fill"]
    return (f'<div style="position:relative;height:7px;margin:0 4px;background:{_p.TRACK}">'
            f'<div id="{uid}-b{i}" style="position:absolute;top:0;bottom:0;'
            f'left:{left:.1f}%;width:{half:.1f}%;background:{fill}"></div>'
            f'<div style="position:absolute;top:-3px;bottom:-3px;left:50%;width:1px;'
            f'background:{C["rule_zero"]}"></div></div>')


def _board_row(uid, i, row, colour, full):
    sym, on = row["symbol"], row["on"]
    dot = colour if on else "transparent"
    ring = colour if on else C["rule_zero"] if row["has_data"] else _p.EDGE
    mark = (f'<span style="flex:none;width:9px;height:9px;box-sizing:border-box;'
            f'border-radius:50%;border:1.5px solid {ring};background:{dot}"></span>')
    name = ("display:flex;align-items:center;gap:8px;width:100%;height:25px;"
            f"font-weight:{600 if on else 400};")
    if not row["has_data"]:
        first = f'<span style="{name}">{mark}{esc(sym)}</span>'
        ink = C["ink_3"]
    else:
        off = full and not on
        ink = C["ink"] if on else C["ink_3"] if off else C["ink_2"]
        first = (f'<button type="button" id="{uid}-r{i}" aria-pressed="{str(on).lower()}"'
                 f'{" disabled=" + chr(34) + "disabled" + chr(34) if off else ""} '
                 f'style="{_p.BUTTON}{name}{"cursor:default;" if off else ""}">'
                 f'{mark}{esc(sym)}</button>')
    cell = "padding:0;height:25px;text-align:right;white-space:nowrap;"
    return (f'<tr id="{uid}-t{i}" style="color:{ink}">'
            f'<th scope="row" style="padding:0;text-align:left;font-weight:400">{first}</th>'
            f'<td style="padding:0;height:25px">{_bar_cell(uid, i, row["skew"])}</td>'
            f'<td id="{uid}-k{i}" style="{cell}color:{C["ink_2"]}">'
            f'{esc(_m.percent(row["skew"])) if row["has_data"] else ""}</td>'
            f'<td id="{uid}-n{i}" style="{cell}'
            f'color:{C["ink"] if row["has_data"] else C["ink_3"]}">'
            f'{esc(_m.money(row["net"])) if row["has_data"] else "No data"}</td></tr>')


def _board(uid, tables, index, colours, full):
    out = []
    head = "padding:0;height:24px;font-weight:400;font-size:12px;"
    for table in tables:
        rows = "".join(_board_row(uid, index[r["symbol"]], r,
                                  colours.get(r["symbol"], C["ink_2"]), full)
                       for r in table["rows"])
        out.append(
            f'<table style="width:100%;border-collapse:separate;border-spacing:0;'
            f'table-layout:fixed;margin-top:8px"><thead><tr style="color:{C["ink_3"]}">'
            f'<th scope="col" style="{head}width:31%;text-align:left;font-weight:500;white-space:nowrap;'
            f'color:{C["ink_2"]}">{esc(table["label"])}</th>'
            f'<th scope="col" style="{head}width:27%"><span style="display:flex;'
            f'justify-content:space-between;padding:0 4px"><span>Puts</span>'
            f'<span>Calls</span></span></th>'
            f'<th scope="col" style="{head}width:20%;text-align:right">Skew</th>'
            f'<th scope="col" style="{head}width:22%;text-align:right">Net</th>'
            f'</tr></thead><tbody>{rows}</tbody></table>')
    return "".join(out)


def _split_table(uid, rows, colours, flow_symbol):
    if not rows:
        return ""
    link = ("" if flow_symbol is None else
            f'<button type="button" id="{uid}-flow" style="{_p.BUTTON}font-weight:500;'
            f'color:{C["ink"]};text-decoration:underline;text-underline-offset:3px">'
            f'Open {esc(flow_symbol)} flow</button>')
    line = f"border-top:1px solid {C['rule']};height:33px;padding:0;white-space:nowrap;"
    head = "font-weight:400;font-size:12px;height:24px;padding:0;"
    body = []
    for r in rows:
        share = r["call_share"]
        bar = "" if share is None else (
            f'<div style="display:flex;gap:2px;height:8px;margin:0 14px">'
            f'<div style="width:{share:.1f}%;background:{INK["call_fill"]};'
            f'border-radius:2px 0 0 2px"></div><div style="flex:1;'
            f'background:{INK["put_fill"]};border-radius:0 2px 2px 0"></div></div>')
        body.append(
            f'<tr style="text-align:right"><th scope="row" style="{line}text-align:left;'
            f'font-weight:600"><span style="display:inline-block;width:8px;height:8px;'
            f'border-radius:50%;margin-right:8px;'
            f'background:{colours.get(r["symbol"], C["ink_2"])}"></span>'
            f'{esc(r["symbol"])}</th>'
            f'<td style="{line}">{esc(_m.money(r["call"], signed=False))}</td>'
            f'<td style="{line}">{bar}</td>'
            f'<td style="{line}text-align:left">{esc(_m.money(r["put"], signed=False))}</td>'
            f'<td style="{line}font-weight:600">{esc(_m.money(r["net"]))}</td></tr>')
    return (f'<div style="display:flex;justify-content:space-between;align-items:baseline;'
            f'gap:16px;margin:18px 0 6px"><h3 style="{_p.H3}">Calls against puts</h3>'
            f'{link}</div><div style="overflow-x:auto"><table style="width:100%;'
            f'min-width:480px;border-collapse:separate;border-spacing:0;'
            f'table-layout:fixed"><thead><tr style="color:{C["ink_3"]};text-align:right">'
            f'<th scope="col" style="{head}width:14%;text-align:left">Symbol</th>'
            f'<th scope="col" style="{head}width:14%;text-align:right">Calls</th>'
            f'<th scope="col" style="{head}width:44%"></th>'
            f'<th scope="col" style="{head}width:14%;text-align:left">Puts</th>'
            f'<th scope="col" style="{head}width:14%;text-align:right">Net</th>'
            f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


#############################################
# THE FRAGMENT
#############################################

def _scale_row(uid, mode, replay):
    seg = "".join(
        f'<button type="button" id="{uid}-m-{key}" aria-pressed="{str(key == mode).lower()}" '
        f'style="{_p.BUTTON}padding:0 14px;min-height:30px;font-weight:500;'
        + (f'background:{C["ink"]};color:{C["ground"]}' if key == mode
           else f'color:{C["ink_2"]}') + f'">{esc(MODE_WORDS[key][0])}</button>'
        for key in ("skew", "dollars"))
    plain = f"{_p.BUTTON}min-height:32px;"
    return (f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;'
            f'margin-top:14px"><div style="display:flex;border:1px solid {_p.EDGE};'
            f'border-radius:6px;overflow:hidden">{seg}</div>'
            f'<span style="flex:1 1 240px;color:{C["ink_2"]}">{esc(MODE_WORDS[mode][1])}'
            f'</span><div style="display:flex;gap:16px;align-items:center;'
            f'color:{C["ink_2"]}">{_p.replay_button(uid) if replay else ""}'
            f'<button type="button" id="{uid}-do-clear" style="{plain}">Clear</button>'
            f'<button type="button" id="{uid}-do-reset" style="{plain}">Reset</button>'
            f'</div></div>')


def _filters(uid, groups, group):
    keys = [(_m.ALL_GROUPS, "All"), *((g["key"], g["label"]) for g in groups)]
    out = "".join(
        f'<button type="button" id="{uid}-f{i}" aria-pressed="{str(key == group).lower()}" '
        f'style="{_p.BUTTON}padding:0 10px;min-height:30px;border-radius:6px;'
        f'font-weight:500;'
        + (f'background:{_p.EDGE};color:{C["ink"]}' if key == group
           else f'color:{C["ink_2"]}') + f'">{esc(label)}</button>'
        for i, (key, label) in enumerate(keys))
    extra = "" if group == _m.ALL_GROUPS else (
        f'<button type="button" id="{uid}-do-group" style="{_p.BUTTON}padding:0 10px;'
        f'min-height:28px;margin-top:6px;border-radius:6px;border:1px solid {_p.EDGE};'
        f'color:{C["ink"]}">Plot this group</button>')
    return (f'<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:8px">{out}</div>'
            f'{extra}', [key for key, _label in keys])


def _payload_values(line):
    """Four significant digits, the last reading exact, so the hover box and the
    line's end label agree."""
    v = [_m._sig(x) for x in line["v"]]
    v[-1] = line["v"][-1]
    return v


def _last_line(uid, reading, note):
    return (f'<p style="margin:14px 0 0;font-size:12px;color:{C["ink_3"]}">{reading} '
            f'<span id="{uid}-note" style="color:{C["ink"]}">{esc(note)}</span></p>')


def note_js(uid, note):
    """Change the feed's trouble line without repainting the panel."""
    return (f"(function(){{var e=document.getElementById({_replay._lit(_fx._id(uid) + '-note')});"
            f"if(e) e.textContent={_replay._lit(note)};}})();")


def panel(points, *, selected, group, mode, groups, baskets, colours, flow_symbols,
          spot, state, now, uid, note=""):
    """``(html, payload)``. ``note`` is what is wrong with the feed, if anything,
    and ends the last line (``note_js`` changes it in place). ``state`` is ``"loading"``, ``"never"`` or ``"ready"``;
    ``spot`` is ``net_prem_model.spotlight``'s answer, which the page remembers."""
    u = _fx._id(uid)
    mode = mode if mode in MODE_WORDS else "skew"
    known = list(dict.fromkeys(s for g in groups for s in g["symbols"]))
    if group not in [g["key"] for g in groups]:
        group = _m.ALL_GROUPS
    index = {s: i for i, s in enumerate(known)}
    points = {s: rows for s, rows in points.items() if s in index and rows}
    selected = [s for s in selected if s in index]
    latest = _m.latest(points)
    full = len(selected) >= _m.MAX_PLOTTED

    filters, keys = _filters(u, groups, group)
    tables = _m.board(groups, latest, selected, group)
    count = (f"{len(selected)} plotted, the maximum" if full
             else f"{len(selected)} plotted")
    side = (f'<div style="{_p.SIDE}"><div style="display:flex;'
            f'justify-content:space-between;align-items:center;gap:12px">'
            f'<h3 style="{_p.H3}">Board</h3><span style="color:{C["ink_2"]}">{count}'
            f'</span></div>{filters}{_board(u, tables, index, colours, full)}</div>')

    payload = {"syms": known, "groups": keys, "modes": list(MODE_WORDS), "mode": mode,
               "n": 0, "flow": None}
    if points:
        shown = [r["symbol"] for t in tables for r in t["rows"]
                 if r["has_data"] and not r["on"]]
        svg, geom = chart(points, selected, shown, colours, mode, spot, u)
        head = _m.headline(latest, baskets)
        rows = _m.split(latest, selected)
        flow = next((r["symbol"] for r in rows if r["symbol"] in flow_symbols), None)
        stamps = [rows_[-1][0] for rows_ in points.values()]
        replay = max(len(r) for r in points.values()) >= _m.MIN_READINGS
        pill = _fx.session_pill(stamps, now=now)
        main = (_p.headline(u, head["title"], head["detail"], right=_p.status(pill))
                + _scale_row(u, mode, replay) + _p.chart_box(u, svg)
                + _split_table(u, rows, colours, flow)
                + _last_line(u, f"Last reading {_fx.fmt_time(max(stamps))} CT, "
                                "one a minute.", note))
        payload |= {
            "n": geom["n"], "t": geom["labels"], "flow": flow, "spot": spot,
            "x0": PLOT[0], "x1": PLOT[2], "y0": PLOT[1], "y1": PLOT[3], "vb": VB[0],
            "lx": LABEL_X, "gap": LABEL_GAP, "lo": geom["lo"], "hi": geom["hi"],
            "lines": [{"s": ln["s"], "c": ln["c"], "v": _payload_values(ln)}
                      for ln in geom["lines"]],
            "ghosts": geom["ghosts"],
            "rings": [{**r, "bx": round(r["bx"], 1), "bw": round(r["bw"], 1)}
                      for r in geom["rings"]],
            "col": {"call": INK["call_fill"], "put": INK["put_fill"],
                    "ink": C["ink"], "ink2": C["ink_2"], "ghost": C["ghost"],
                    "row": _p.TRACK},
            "span": (geom["times"][-1] - geom["times"][0]) / 60 if geom["n"] else 0}
        if replay:
            f = _FRAMES.get(points, tuple(baskets), lambda: _m.frames(points, baskets))
            order = geom["times"] or [0]
            payload["f"] = {"at": [min(bisect_left(order, t), len(order) - 1)
                                   for t in f["t"]],
                            "board": [f["board"].get(s) for s in known],
                            "heads": f["heads"]}
    else:
        title, detail = EMPTY.get(state, EMPTY["ready"])
        main = (_p.headline(u, title, detail) + _scale_row(u, mode, False)
                + _p.empty_box(title) + _last_line(u, "", note))
    html = (f'<div id="{u}-root" style="{_p.PANEL}">'
            f'<div style="{_p.MAIN}">{main}</div>{side}</div>')
    return html, payload


#############################################
# THE SCRIPT
#############################################

_BODY_JS = r"""
  var hit=g('hit'), tip=g('tip'), n=D.n, L=D.lines||[], F=D.f, rows=[], hover=null;
  function X(i){ return n>1 ? D.x0+i/(n-1)*(D.x1-D.x0) : (D.x0+D.x1)/2; }
  function Y(v){ return D.y1-(v-D.lo)/(D.hi-D.lo)*(D.y1-D.y0); }
  function say(v){ return D.mode==='skew'?pct(v):money(v,true); }

  // ---- the spotlight ------------------------------------------------------
  function closed(run,z){
    if(run.length<2) return '';
    return 'M'+run.map(function(p){return p[0].toFixed(1)+' '+p[1].toFixed(1);}).join('L')
      +'L'+run[run.length-1][0].toFixed(1)+' '+z.toFixed(1)
      +'L'+run[0][0].toFixed(1)+' '+z.toFixed(1)+'Z';
  }
  function area(pts){
    var z=Y(0), d={up:'',dn:''}, run=[], side=0;
    function flush(){ if(side) d[side<0?'up':'dn']+=closed(run,z); run=[]; side=0; }
    pts.forEach(function(p){
      if(p===null){ flush(); return; }
      var s=p[1]<z?-1:(p[1]>z?1:0);
      if(run.length&&s&&side&&s!==side){
        var q=run[run.length-1], t=(z-q[1])/(p[1]-q[1]), m=[q[0]+(p[0]-q[0])*t,z];
        run.push(m); flush(); run=[m];
      }
      if(s) side=s;
      run.push(p);
    });
    flush();
    return d;
  }
  function pointsOf(s){
    var k, v, out=[];
    for(k=0;k<L.length;k++) if(L[k].s===s){
      return L[k].v.map(function(v,i){ return none(v)?null:[X(i),Y(v)]; });
    }
    var b=F&&F.board[D.syms.indexOf(s)];
    if(!b||D.ghosts.indexOf(s)<0) return null;
    for(k=0;k<b.length;k++){
      v=b[k]&&b[k][D.mode==='skew'?0:1];
      out.push(none(v)?null:[X(F.at[k]),Y(v)]);
    }
    return out;
  }
  function light(s){
    if(!n) return;
    L.forEach(function(q,k){ set('l'+k,{'stroke-width':q.s===s?3:1.5}); });
    D.ghosts.forEach(function(q,k){
      set('g'+k,{stroke:q===s?D.col.ink2:D.col.ghost,'stroke-width':q===s?2:1});
    });
    var pts=s?pointsOf(s):null, d=pts?area(pts):{up:'',dn:''}, f=pts?D.ghosts.indexOf(s):-1;
    // A lit faint line is redrawn from the points its area is drawn from.
    if(f>=0) set('g'+f,{d:pts.map(function(p,k){
      return p?(k&&pts[k-1]?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1):'';}).join('')});
    set('aup',{d:d.up}); set('adn',{d:d.dn});
    lit=s; ringLabel();
  }
  var lit=D.spot, upto=n-1;
  function ringLabel(){
    var r=D.rings.filter(function(q){ return L[q.i].s===lit&&q.at<=upto; })[0];
    show('ring',!!r);
    if(!r) return;
    set('ringbox',{x:r.bx,width:r.bw});
    set('ringtext',{x:r.bx+8});
    put('ringtext',r.label);
  }
  function relight(){
    var k=kept[id], m=k&&k.keys&&k.at.match(/-r(\d+)$/);
    light(hover!==null?hover:(m?D.syms[+m[1]]:D.spot));
  }

  // ---- the board and the controls ------------------------------------------
  D.syms.forEach(function(s,i){
    var row=g('t'+i), b=g('r'+i);
    if(!row||!b) return;
    rows.push(i);
    row.addEventListener('mouseenter',function(){
      hover=s; row.style.background=D.col?D.col.row:''; relight(); });
    row.addEventListener('mouseleave',function(){
      hover=null; row.style.background=''; relight(); });
    b.addEventListener('click',function(){ send(__PICK__,s); });
  });
  root.addEventListener('focusin',relight);
  root.addEventListener('focusout',function(){ setTimeout(function(){
    if(document.body.contains(root)) relight(); },1); });
  D.groups.forEach(function(k,i){
    var e=g('f'+i); if(e) e.addEventListener('click',function(){ send(__GROUP__,k); });
  });
  D.modes.forEach(function(k){
    var e=g('m-'+k); if(e) e.addEventListener('click',function(){ send(__MODE__,k); });
  });
  __ACTIONS__.forEach(function(k){
    var e=g('do-'+k); if(e) e.addEventListener('click',function(){ send(__DO__,k); });
  });
  if(g('flow')) g('flow').addEventListener('click',function(){ send(__FLOW__,D.flow); });

  // ---- hover over the plot -------------------------------------------------
  function out(){ show('cur',false); if(tip) tip.style.display='none'; }
  function over(e){
    if(run||!L.length) return;
    var r=hit.getBoundingClientRect(); if(!r.width) return;
    var i=Math.max(0,Math.min(n-1,Math.round((e.clientX-r.left)/r.width*(n-1))));
    var x=X(i), at=(x-D.x0)/(D.x1-D.x0);
    set('cur',{x1:x.toFixed(1),x2:x.toFixed(1)}); show('cur',true);
    tip.textContent='';
    var head=document.createElement('div');
    head.textContent=D.t[i]+' CT'; head.style.cssText='font-weight:600;margin-bottom:4px';
    tip.appendChild(head);
    L.map(function(q){ return {s:q.s,c:q.c,v:q.v[i]}; })
     .filter(function(q){ return !none(q.v); })
     .sort(function(a,b){ return b.v-a.v; })
     .forEach(function(q){
       var line=document.createElement('div'); line.style.cssText='display:flex;gap:8px;align-items:center';
       [['','flex:none;width:10px;height:3px;background:'+q.c],
        [q.s,'flex:1;color:'+D.col.ink2],[say(q.v),'font-weight:600']].forEach(function(c){
         var el=document.createElement('span'); el.textContent=c[0]; el.style.cssText=c[1];
         line.appendChild(el);
       });
       tip.appendChild(line);
     });
    tip.style.display='';
    tip.style.top='28px';
    tip.style.left=(x/D.vb*100)+'%';
    tip.style.transform=at>0.6?'translateX(calc(-100% - 12px))':'translateX(12px)';
  }
  if(hit&&L.length){
    hit.addEventListener('pointermove',over);
    hit.addEventListener('pointerleave',out);
    hit.addEventListener('pointercancel',out);
  }

  // ---- replay --------------------------------------------------------------
  var saved=null, step=-1, headAt=-1;
  function begin(){
    out(); step=headAt=-1;
    saved={title:g('title').textContent,detail:g('detail').textContent,rows:[],ends:[]};
    rows.forEach(function(i){
      var b=g('b'+i);
      saved.rows.push([i,b.style.left,b.style.width,b.style.background,
                       g('k'+i).textContent,g('n'+i).textContent]);
    });
    L.forEach(function(q,k){
      var e=g('e'+k);
      if(e) saved.ends.push([k,e.getAttribute('transform'),g('ev'+k).textContent]);
    });
    show('cover',true);
  }
  function spread(ys){
    // The same rule as flow_panels.declutter: keep the order, push apart.
    var order=ys.map(function(_y,i){return i;}).sort(function(a,b){return ys[a]-ys[b];});
    var prev=null, placed=ys.slice();
    order.forEach(function(i){ placed[i]=prev===null?ys[i]:Math.max(ys[i],prev+D.gap); prev=placed[i]; });
    var shift=prev!==null&&prev>D.y1?prev-D.y1:0;
    if(shift) shift=Math.min(shift,placed[order[0]]-D.y0);
    return placed.map(function(y){ return y-shift; });
  }
  function boardAt(k){
    rows.forEach(function(i){
      var c=F.board[i]&&F.board[i][k], b=g('b'+i), s=c&&c[0], half=none(s)?0:Math.min(Math.abs(s),100)/2;
      b.style.left=(s<0?50-half:50)+'%'; b.style.width=half+'%';
      b.style.background=s<0?D.col.put:D.col.call;
      put('k'+i,c?pct(s):'—'); put('n'+i,c?money(c[1],true):'—');
    });
  }
  function frame(p){
    var at=p*(n-1), i=Math.floor(at), x=X(at), up=[], ys=[], k;
    set('cover',{x:x.toFixed(1),width:(D.x1-x+3).toFixed(1)});
    edge(x,D.t[i],D.x0,D.x1);
    L.forEach(function(q,j){
      var v=q.v[i]; show('e'+j,!none(v));
      if(none(v)) return;
      up.push(j); ys.push(Y(v)); put('ev'+j,say(v));
    });
    spread(ys).forEach(function(y,j){ set('e'+up[j],{transform:'translate(0 '+y.toFixed(1)+')'}); });
    D.rings.forEach(function(r){ show('o'+r.i,r.at<=i); });
    if(upto!==i){ upto=i; ringLabel(); }
    for(k=Math.max(step,0);k+1<F.at.length&&F.at[k+1]<=i;) k++;
    if(k!==step){
      step=k; boardAt(k);
      for(var h=Math.max(headAt,0);h+1<F.heads.length&&F.heads[h+1][0]<=k;) h++;
      if(h!==headAt){ headAt=h; put('title',F.heads[h][1]); put('detail',F.heads[h][2]); }
    }
  }
  function rest(){
    show('cover',false);
    put('title',saved.title); put('detail',saved.detail);
    saved.rows.forEach(function(r){
      var b=g('b'+r[0]); if(!b) return;
      b.style.left=r[1]; b.style.width=r[2]; b.style.background=r[3];
      put('k'+r[0],r[4]); put('n'+r[0],r[5]);
    });
    saved.ends.forEach(function(e){
      show('e'+e[0],true); set('e'+e[0],{transform:e[1]}); put('ev'+e[0],e[2]);
    });
    D.rings.forEach(function(r){ show('o'+r.i,true); });
    upto=n-1; ringLabel();
  }
"""


def script(uid, payload):
    """The panel's script, bound afresh on every paint, the empty states
    included: the board and the scale work there too."""
    body = _BODY_JS
    for name, value in (("__PICK__", PICK_EVENT), ("__GROUP__", GROUP_EVENT),
                        ("__MODE__", _fx.MODE_EVENT), ("__ACTIONS__", list(ACTIONS)),
                        ("__DO__", DO_EVENT), ("__FLOW__", FLOW_EVENT)):
        body = body.replace(name, _replay._lit(value))
    return _replay.script(uid, payload, body)
