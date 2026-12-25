"""Flow Alerts by symbol: the headline, the grid or the list, the chosen
symbol's alerts and yesterday's, as one ``ui.html`` fragment, and its script.

Pure builders over ``flow_alerts_model``. The cells are kept short on purpose:
a full day is 90 symbols by 15 half hours, and all of it is sent to each reader.
So what every cell repeats is in ``CSS``, which the page adds with ``ui.add_css``
(``ui.html`` strips a ``<style>``); what differs is an inline style.

Design: docs/plans/2026-12-24-flow-alerts-by-symbol-design.md
"""
from pages import copy as _copy
from pages import fmt as _fmt

from . import flow_alerts_model as _m
from . import flow_alerts_picks as _k
from . import flow_panels as _fx
from . import flow_parts as _p
from . import flow_replay as _replay
from . import net_prem_config as _cfg

C, INK, esc = _p.C, _p.INK, _p.esc

SIDE_PX = 384
GRID_ROWS, LIST_ROWS, BEFORE_ROWS = 18, 20, 6
WIDE_FROM = 12                  # columns: from here only whole hours are labelled
CELL_MIN = 26                   # px a half hour never goes under
CELL_LABELLED = 56              # when every half hour wears its label: "Pre-open"
GRID_FIXED = (78, 48, 212)      # px: symbol, alerts, biggest alert
GRID_MIN = 600
LIST_MIN = 820
MIN_TIMED = _cfg.value("replay", "min_readings")

CAVEAT = ("An alert says something large traded, not which way. "
          "Bought and sold are estimates.")
QUIET = "Nothing unusual has traded yet today"
NO_MATCH = "No alerts match these filters"
LIST_HEADS = (("time", "Time", 7), ("symbol", "Symbol", 9), ("kind", "Alert type", 14),
              ("what", "What traded", 16), ("size", "Size", 22),
              ("odd", "How unusual", 18), ("bought", "Bought / sold (est.)", 14))
MARK = {"call": INK["call_fill"], "put": INK["put_fill"], None: C["ink_3"]}

CSS = f"""
.fa i{{display:inline-block;width:8px;height:8px;margin-right:7px}}
.fa [id$=chosen]{{scroll-margin-top:44px}}
.fa table button{{font:inherit;color:inherit;border:0;padding:0;cursor:pointer}}
.fa button:focus-visible{{outline:2px solid currentColor;outline-offset:1px}}
.fa-g td{{padding:0;white-space:nowrap}}
.fa-g td:last-child{{overflow:hidden;text-overflow:ellipsis}}
.fa-g td button,.fa-g th button{{width:100%;height:22px;display:block}}
.fa-g td button:hover{{filter:brightness(1.25)}}
.fa-g tbody th button{{background:none;text-align:left;padding-left:9px;font-weight:600}}
.fa-g td.n{{padding-right:8px;text-align:right}}
.fa-l td{{height:30px;padding:0 10px 0 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.fa-l button{{background:none;min-height:28px}}
.fa-l td button{{font-weight:600}}
.fa-l td div{{height:8px}}
.fa-g tr>:first-child{{position:sticky;left:0;z-index:1;padding:0;text-align:left;
 background:{C["ground"]};box-shadow:2px 0 {C["ground"]}}}
.fa-g tbody tr.on>:first-child{{background:{_p.EDGE}}}
.fa-g tr.on th button{{box-shadow:inset 3px 0 {C["ink"]}}}
.fa-g td>span+span{{color:{C["ink_2"]}}}
.fa-y td,.fa-y tbody th{{border-top:1px solid {C["rule"]};height:28px;padding:0 16px 0 0;
 white-space:nowrap;text-align:left}}
.fa-y tbody th{{font-weight:600}}
.fa-y td.n{{text-align:right}}
"""

_LINE = f"border-top:1px solid {C['rule']};"
_HEAD = f"padding:0;height:22px;font-weight:400;font-size:12px;color:{C['ink_3']};"
_LINK = (f"{_p.BUTTON}font-weight:500;color:{C['ink']};text-decoration:underline;"
         "text-underline-offset:3px;")


def _pressed(on):
    return f'aria-pressed="{str(bool(on)).lower()}"'


def _plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


#############################################
# CONTROLS
#############################################

def _swatch(side, w=8, h=12):
    """A colour with the edge line its cells wear."""
    tone = _p.cell_tone(3 * (side == "call"), 3 * (side is None), 3 * (side == "put"))
    return (f'<span aria-hidden="true" style="display:inline-block;width:{w}px;height:{h}px;'
            f'margin-right:7px;background:{tone["background"]};box-shadow:{tone["shadow"] or "none"}">'
            f'</span>')


def _seg(uid, prefix, name, options, current, marks=()):
    out = "".join(
        f'<button type="button" id="{uid}-{prefix}-{key}" {_pressed(key == current)} '
        f'style="{_p.BUTTON}display:inline-flex;align-items:center;padding:0 12px;'
        f'min-height:30px;font-weight:500;'
        + (f'background:{C["ink"]};color:{C["ground"]}' if key == current
           else f'color:{C["ink_2"]}')
        + f'">{_swatch(key) if key in marks else ""}{esc(label)}</button>'
        for key, label in options.items())
    return (f'<div role="group" aria-label="{name}" style="display:flex;overflow:hidden;'
            f'border:1px solid {_p.EDGE};border-radius:6px">{out}</div>')


def _chips(uid, counts, hidden):
    out = []
    for kind, n in counts.items():
        on = kind not in hidden
        look = (f'background:{_p.EDGE};color:{C["ink"]}' if on
                else f'color:{C["ink_3"]};text-decoration:line-through')
        out.append(f'<button type="button" id="{uid}-k-{kind}" {_pressed(on)} '
                   f'style="{_p.BUTTON}display:inline-flex;align-items:center;gap:6px;'
                   f'padding:0 10px;min-height:30px;border:1px solid {_p.EDGE};'
                   f'border-radius:6px;{look}">'
                   f'<span>{_swatch(None) if kind == "hedging" else ""}'
                   f'{esc(_m.CHIP_LABEL[kind])}</span><span>{n}</span></button>')
    return (f'<div role="group" aria-label="Alert type" style="display:flex;flex-wrap:wrap;'
            f'gap:4px">{"".join(out)}</div>')


def _controls(uid, picks, counts, hidden):
    order = (_seg(uid, "o", "Order", _k.ORDERS, picks["order"])
             if picks["view"] == "symbol" else "")
    return (f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;'
            f'margin-top:14px">{_seg(uid, "v", "View", _k.VIEWS, picks["view"])}'
            f'{_seg(uid, "d", "Side", _k.SIDES, picks["side"], ("call", "put"))}'
            f'{_chips(uid, counts, hidden)}{order}</div>')


def _more(uid, part, n, first, opened, noun):
    if n <= first:
        return ""
    label = f"Show the first {first}" if opened else f"Show all {n}{noun}"
    return (f'<button type="button" id="{uid}-more-{part}" '
            f'aria-expanded="{str(opened).lower()}" '
            f'style="{_LINK}min-height:32px;margin-top:6px">{label}</button>')


#############################################
# THE GRID
#############################################

def _said(cell):
    names = ("call", "hedging", "put")
    return ", ".join(f"{n} hedging" if name == "hedging" else _plural(n, name)
                     for n, name in zip(cell, names) if n)


def _bar(cell):
    """A total's thin bar, split by side."""
    total = sum(cell)
    if not total:
        return _p.TRACK
    a, b = cell[0] / total * 100, (cell[0] + cell[1]) / total * 100
    return (f"linear-gradient(90deg,{MARK['call']} {a:.0f}%,{MARK[None]} 0 {b:.0f}%,"
            f"{MARK['put']} 0)")


def _col_head(i, column, wide, last):
    whole = column.key in ("pre", "close") or column.label.endswith(":00")
    text = esc(column.label if whole or not wide else "")
    if i == last:       # wider than its half hour: it hangs into the one before
        short = text.removesuffix(" on") if wide else text      # the spoken name has it whole
        text = f'<span style="display:block;margin-left:-48px">{short}</span>'
    return (f'<th scope="col" aria-label="{esc(column.spoken)}" style="{_HEAD}'
            f'background:{C["ground"]};white-space:nowrap;'
            f'text-align:{"right" if i == last else "left"}">{text}</th>')


def _cell(uid, i, j, row, column, picked):
    counts = row.cells[j]
    n = sum(counts)
    if not n:
        return "<td></td>"
    tone = _p.cell_tone(*counts)
    ring = f"outline:2px solid {C['ink']};" if picked else ""
    shadow = f"box-shadow:{tone['shadow']};" if tone["shadow"] else ""
    return (f'<td><button id="{uid}-c{i}-{j}" '
            f'{_pressed(True) + " " if picked else ""}'
            f'aria-label="{esc(row.symbol.lstrip("$"))}, {esc(column.spoken)}: {_said(counts)}" '
            f'style="{ring}{shadow}color:{tone["ink"]};background:{tone["background"]}">{n}</button></td>')


def _size(words):
    return " ".join(p for p in (words["size"], words["unit"]) if p)


def _grid(uid, rows, columns, all_cells, n, picks):
    wide, last = len(columns) >= WIDE_FROM, len(columns) - 1
    sym, count, big = GRID_FIXED
    cell = CELL_MIN if wide else CELL_LABELLED
    least = max(GRID_MIN, sym + count + big + (cell + 2) * len(columns))
    heads = "".join(_col_head(i, c, wide, last) for i, c in enumerate(columns))
    every = "".join(
        f'<td id="{uid}-t{j}" style="background:{C["ground"]};text-align:center;'
        f'color:{C["ink_2"]}"><span>{sum(c) or ""}</span><div style="height:4px;'
        f'background:{_bar(c)}"></div></td>' for j, c in enumerate(all_cells))
    opened = "grid" in picks["more"]
    body = []
    for i, r in enumerate(rows if opened else rows[:GRID_ROWS]):
        on = r.symbol == picks["shown"]
        cells = "".join(_cell(uid, i, j, r, c, picks["cell"] == (r.symbol, c.key))
                        for j, c in enumerate(columns))
        w = _m.words(r.biggest)
        body.append(
            f'<tr{" class=" + chr(34) + "on" + chr(34) if on else ""}><th scope="row">'
            f'<button id="{uid}-s{i}" {_pressed(on)}>'
            f'{esc(r.symbol)}</button></th>{cells}'
            f'<td id="{uid}-n{i}" class="n">{r.n}</td>'
            f'<td id="{uid}-b{i}"><i style="background:{MARK[r.biggest.side]}"></i><span>{esc(w["what"])}'
            f'</span> <span>{esc(_size(w))}</span></td></tr>')
    return (f'<div id="{uid}-box" class="fa-g" style="overflow-x:auto;margin-top:6px"><table style="width:100%;'
            f'min-width:{least}px;table-layout:fixed;border-collapse:separate;border-spacing:2px">'
            f'<colgroup><col style="width:{sym}px"><col span="{len(columns)}" '
            f'style="background:{_p.TRACK}"><col style="width:{count}px">'
            f'<col style="width:{big}px"></colgroup><thead><tr>'
            f'<th scope="col" style="{_HEAD}padding-left:9px">'
            f'Symbol</th>{heads}<th scope="col" style="{_HEAD}text-align:right;'
            f'padding-right:8px">Alerts</th><th scope="col" style="{_HEAD}text-align:left">'
            f'Biggest alert</th></tr></thead><tbody><tr><th scope="row" style="'
            f'padding-left:9px;font-weight:400;color:{C["ink_2"]}">All'
            f'</th>{every}<td id="{uid}-total" class="n" style="'
            f'color:{C["ink_2"]}">{n}</td><td></td></tr>{"".join(body)}</tbody></table></div>'
            + _more(uid, "grid", len(rows), GRID_ROWS, opened, " symbols"))


#############################################
# THE LIST
#############################################

def _list(uid, alerts, sides, picks, opened_id):
    key, falling = picks["sort"]
    heads = []
    for k, label, width in LIST_HEADS:
        on = k == key
        arrow = f'<span aria-hidden="true"> {"↓" if falling else "↑"}</span>' if on else ""
        sort = f' aria-sort="{"descending" if falling else "ascending"}"' if on else ""
        heads.append(f'<th scope="col"{sort} style="{_HEAD}width:{width}%;text-align:left;'
                     f'background:{C["ground"]}"><button type="button" id="{uid}-h-{k}" '
                     f'style="'
                     f'color:{C["ink"] if on else C["ink_2"]}">{esc(label)}{arrow}</button></th>')
    opened = "list" in picks["more"]
    body = []
    for i, a in enumerate(alerts if opened else alerts[:LIST_ROWS]):
        w = _m.words(a)
        shade = f' style="background:{_p.EDGE}"' if a.id == opened_id else ""
        body.append(
            f'<tr{shade}><td>{_m.clock(a.ts) or _fmt.NO_READING}</td><td>'
            f'<button id="{uid}-l{i}">{esc(a.symbol)}</button></td>'
            f'<td>{_m.TYPE_LABEL[a.type]}</td><td>{_dot(a.side)}{esc(w["what"])}</td>'
            f'<td>{esc(_size(w))}</td><td>{esc(w["odd"])}</td>'
            f'<td>{_p.estimate_bar(sides.get(a.id, (None, None))[0], 0)}</td></tr>')
    # Hairlines: the table's own ground shows through 1px between the rows.
    return (f'<div id="{uid}-box" class="fa-l" style="overflow-x:auto;margin-top:6px"><table style="width:100%;'
            f'min-width:{LIST_MIN}px;table-layout:fixed;border-collapse:separate;'
            f'border-spacing:0 1px;background:{C["rule"]};cursor:pointer"><colgroup>'
            f'<col span="{len(LIST_HEADS)}" style="background:{C["ground"]}"></colgroup>'
            f'<thead><tr>{"".join(heads)}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'
            + _more(uid, "list", len(alerts), LIST_ROWS, opened, ""))


def _dot(side):
    return f'<i style="background:{MARK[side]}"></i>'


#############################################
# THE CHOSEN SYMBOL
#############################################

def _estimate(title, share):
    if share is None:
        return ""
    said = _p.estimate_text(share)
    return (f'<p style="margin:10px 0 4px;font-size:12px;color:{C["ink_2"]}">{esc(title)}</p>'
            f'{_p.estimate_bar(share)}<p style="margin:4px 0 0;font-size:12px;'
            f'color:{C["ink_2"]}">{said[0].upper()}{said[1:]}</p>')


def _opened(alert, words, shares):
    session, since = shares
    say = f'<p style="margin:0">{esc(words["say"])}</p>' if words["say"] else ""
    after = "" if since is None else _estimate(
        f"Since the alert, estimate, of {_plural(round(since['volume']), 'contract')}", since)
    bars = _estimate("Whole session, estimate", session) + after
    return (f'<div style="padding:0 0 12px 15px;color:{C["ink_2"]}">{say}{bars}</div>')


def _chosen(uid, symbol, alerts, listed, sides, columns, picks, opened_id, linked):
    parts = [f"{n} on {name}" for name, n in (
        ("calls", sum(a.side == "call" for a in alerts)),
        ("puts", sum(a.side == "put" for a in alerts)),
        ("hedging", sum(a.side is None for a in alerts))) if n]
    link = (f'<button type="button" id="{uid}-gamma" style="{_LINK}">Dealer Positioning</button>'
            if linked else "")
    only = ""
    if picks["cell"]:
        column = next(c for c in columns if c.key == picks["cell"][1])
        spoken = column.spoken[0].upper() + column.spoken[1:]
        only = (f'<div style="display:flex;justify-content:space-between;gap:12px;'
                f'margin-top:8px"><span>{esc(spoken)}: {len(listed)} of {len(alerts)}</span>'
                f'<button type="button" id="{uid}-all" style="{_LINK}">Show all '
                f'{len(alerts)}</button></div>')
    items = []
    for i, a in enumerate(listed):
        w, on = _m.words(a), a.id == opened_id
        when = _m.clock(a.ts) or "No time"
        two = "display:flex;justify-content:space-between;gap:12px"
        items.append(
            f'<div style="{_LINE}"><button type="button" id="{uid}-a{i}" '
            f'aria-expanded="{str(on).lower()}" style="{_p.BUTTON}display:block;width:100%;'
            f'text-align:left;padding:8px 0"><span style="{two}"><span style="font-weight:600">'
            f'{_dot(a.side)}{esc(w["what"])}</span><span style="text-align:right"><b '
            f'style="font-weight:600">{esc(w["size"])}</b> {esc(w["unit"])}</span></span>'
            f'<span style="{two};padding-left:15px;font-size:12px;color:{C["ink_2"]}"><span>'
            f'{when}, {_m.TYPE_LABEL[a.type].lower()}</span><span style="text-align:right">'
            f'{esc(w["odd"])}</span></span></button>'
            + (_opened(a, w, sides.get(a.id, (None, None))) if on else "") + "</div>")
    return (f'<div id="{uid}-chosen" style="{_p.side(SIDE_PX)}"><div style="display:flex;'
            f'justify-content:space-between;align-items:baseline;gap:12px">'
            f'<h3 style="{_p.H3};font-size:18px">{esc(symbol)}</h3>{link}</div>'
            f'<p id="{uid}-tally" style="margin:2px 0 10px;color:{C["ink_2"]}">'
            f'{_plural(len(alerts), "alert")}: {", ".join(parts)}</p>{only}{"".join(items)}</div>')


#############################################
# YESTERDAY
#############################################

def _before(uid, before, picks):
    if not before:
        return ""
    rows, opened = before["rows"], "before" in picks["more"]
    heads = "".join(
        f'<th scope="col" style="{_HEAD}text-align:{align};padding-right:16px">{label}</th>'
        for label, align in (("Symbol", "left"), ("Contract", "left"), ("Volume", "right"),
                             ("Open interest", "right"), ("Change / volume", "right"),
                             ("Reading", "left")))
    body = "".join(
        f'<tr><th scope="row">{esc(r["symbol"])}</th>'
        f'<td>{esc(r["contract"])}</td>'
        + "".join(f'<td class="n">{esc(r[k])}</td>'
                  for k in ("volume", "oi", "change"))
        + f'<td>{esc(r["reading"])}</td></tr>'
        for r in (rows if opened else rows[:BEFORE_ROWS]))
    table = "" if not rows else (
        f'<div class="fa-y" style="overflow-x:auto;margin-top:8px"><table style="width:100%;min-width:560px;'
        f'border-collapse:separate;border-spacing:0"><thead><tr>{heads}</tr></thead>'
        f'<tbody>{body}</tbody></table></div>'
        + _more(uid, "before", len(rows), BEFORE_ROWS, opened, " contracts"))
    return (f'<div style="margin-top:26px"><h3 style="{_p.H3}">Yesterday\'s alerts, one day on</h3>'
            f'<p style="margin:4px 0 0;color:{C["ink_2"]}">{esc(before["sentence"])}</p>'
            f'{table}</div>')


#############################################
# THE FRAGMENT
#############################################

def _replay_data(kept, columns, order, rest, drawn, listed, side_list, window):
    """What the script replays, or None below ``MIN_TIMED`` alerts with a time.
    Each step carries the look of its cell at that count: colour stays here.
    ``drawn`` grid rows are on the page; the others' biggest alert is not sent.
    ``window`` is every alert newest first when the page holds only the newest:
    the replay then shows the newest there were at its own time."""
    if sum(a.ts is not None for a in kept) < MIN_TIMED:
        return None
    f = _m.frames(kept, columns, order, rest)
    names = [r.symbol for r in _m.grid(kept, columns, order)]
    by_id, tones, steps, cells = {a.id: a for a in kept}, {}, [], {}
    for minute, r, c, side, kind in f["alerts"]:
        tone = None
        if c is not None:
            cell = cells.setdefault((r, c), [0, 0, 0])
            cell["chp".index(side)] += 1
            look = _p.cell_tone(*cell)
            tone = tones.setdefault((look["background"], look["ink"], look["shadow"]), len(tones))
        steps.append([minute, r, c, "chp".index(side), list(_m.KINDS).index(kind), tone])
    big = []
    for i, r, aid in f["big"]:
        if r >= drawn:
            continue
        w = _m.words(by_id[aid])
        big.append([i, r, {"call": 0, None: 1, "put": 2}[by_id[aid].side], w["what"], _size(w)])
    # The words of a step are put together by the script from its count and minute.
    heads = [[i, detail.removeprefix(f"Latest: {names[f['alerts'][i][1]]} ")]
             for i, _title, detail in f["heads"][:-1]]
    first, last = f["t"][0], f["t"][-1]

    def minutes(alerts):
        clocks = [_m.clock(a.ts) for a in alerts]
        return [int(t[:2]) * 60 + int(t[3:]) if t else last for t in clocks]
    win = None if window is None else [
        [minute, a.id, a.symbol, _m.TYPE_LABEL[a.type], {"call": 0, None: 1, "put": 2}[a.side],
         w["what"], _size(w), w["odd"]]
        for minute, a, w in zip(minutes(window), window, map(_m.words, window))]
    return {"win": win, "m0": first, "span": max(last - first, 1), "steps": steps, "tones": list(tones),
            "heads": heads, "rest": f["heads"][-1], "big": big, "lm": minutes(listed), "am": minutes(side_list),
            "mark": [MARK["call"], MARK[None], MARK["put"]], "track": _p.TRACK,
            "kinds": list(_m.KINDS)}


def panel(alerts, sides, before, *, day, state, picks, linked, uid):
    """``(html, payload)``. ``alerts`` is ``alerts_of(...)``; ``sides`` maps an
    alert id to its ``(session, since the alert)`` shares; ``before`` is
    ``followup(...)``; ``state`` is ``"waiting"``, ``"quiet"`` or ``"ready"``;
    ``picks`` has been through ``flow_alerts_picks.settle``."""
    u = _fx._id(uid)
    payload = {"of": day.isoformat(), "span": 1, "cols": [], "syms": [], "ids": [], "side": [],
               "sym": picks["shown"], "cell": None, "f": None}
    if state != "ready" or not alerts:
        title, detail = ((_copy.WAITING_OPTIONS, "") if state == "waiting" else
                         (QUIET, "Alerts appear here within a minute of the trade."))
        main = _p.headline(u, title, detail, caveat=CAVEAT) + _before(u, before, picks)
        return (f'<div id="{u}-root" class="fa" style="{_p.PANEL}"><div style="{_p.MAIN}">{main}</div></div>',
                payload)

    columns, hidden = _m.columns_of(day), _m.hidden_kinds(picks["saved"])
    kept = _m.keep(alerts, picks["side"], hidden)
    title, detail = rest = _m.headline(alerts, columns)
    controls = _controls(u, picks, _m.chip_counts(alerts, picks["side"]), hidden)
    n, date = len(alerts), _fmt.day(day, weekday=True)
    count = (f"{len(kept)} of {_plural(n, 'alert')} shown, {date}" if len(kept) < n else
             f"{_plural(n, 'alert')} in {_plural(len({a.symbol for a in alerts}), 'symbol')}, {date}")
    line = f'<p style="margin:12px 0 0;color:{C["ink_2"]}">{count}</p>'
    play = side = ""
    if not kept:
        body = _p.empty_box(NO_MATCH)
    else:
        symbol = picks["shown"]
        mine = _m.sorted_list([a for a in kept if a.symbol == symbol], "time", True, {})
        at = {c.key: i for i, c in enumerate(columns)}
        listed = mine if not picks["cell"] else [
            a for a in mine if _m.column_index(a, columns) == at[picks["cell"][1]]]
        opened_id = _m.biggest(listed).id if picks["open"] is None else picks["open"]
        rows, every = _m.grid(kept, columns, picks["order"]), []
        if picks["view"] == "symbol":
            body = _grid(u, rows, columns, _m.totals(kept, columns), len(kept), picks)
        else:
            bought = {i: s[0]["bought"] for i, s in sides.items() if s[0]}
            every = _m.sorted_list(kept, *picks["sort"], bought)
            body = _list(u, every, sides, picks, opened_id)
        drawn = 0 if every else len(rows) if "grid" in picks["more"] else GRID_ROWS
        side = _chosen(u, symbol, mine, listed, sides, columns, picks, opened_id, linked)
        shown = every if "list" in picks["more"] else every[:LIST_ROWS]
        window = every if picks["sort"] == ("time", True) and len(shown) < len(every) else None
        payload |= {"cols": [c.key for c in columns], "syms": [r.symbol for r in rows],
                    "ids": [a.id for a in shown], "side": [a.id for a in listed],
                    "open": opened_id, "cell": "|".join(picks["cell"]) if picks["cell"] else None,
                    "f": _replay_data(kept, columns, picks["order"], rest, drawn, shown, listed,
                                      window)}
        if payload["f"]:
            play, payload["span"] = _p.replay_button(u), payload["f"]["span"]
    main = (_p.headline(u, title, detail, right=play, caveat=CAVEAT) + controls + line + body
            + _before(u, before, picks))
    return (f'<div id="{u}-root" class="fa" style="{_p.PANEL}"><div style="{_p.MAIN}">{main}</div>{side}</div>',
            payload)


#############################################
# THE SCRIPT
#############################################

_BODY_JS = r"""
  // ---- clicks: one listener, so a cell never also fires its row ------------
  var F=D.f, shows=window.__fxShow=window.__fxShow||{};
  function reveal(){
    // Only when the side column sits under the main one.
    var c=g('chosen'), t=g('title');
    delete shows[id];
    if(!c||c.getBoundingClientRect().left>t.getBoundingClientRect().left+40) return;
    var still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
    c.scrollIntoView({block:'start',behavior:still?'auto':'smooth'});
  }
  function pick(ev,v){
    var mark=shows[id]={}; send(ev,v);
    setTimeout(function(){ if(shows[id]===mark) reveal(); },600);   // nothing was repainted
  }
  root.addEventListener('click',function(e){
    var b=e.target.closest('button');
    if(!b){ var tr=e.target.closest('tbody tr'); b=tr&&tr.querySelector('button'); }
    if(!b||!b.id||!root.contains(b)) return;
    var m=b.id.slice(id.length+1).match(/^([a-z]+)-?(.*)$/), v=m&&m[2];
    if(!m) return;
    switch(m[1]){
      case 'v': send(__VIEW__,v); break;
      case 'd': send(__SIDE__,v); break;
      case 'k': send(__KIND__,v); break;
      case 'o': send(__ORDER__,v); break;
      case 'h': send(__SORT__,v); break;
      case 'more': send(__MORE__,v); break;
      case 'gamma': send(__GAMMA__,D.sym); break;
      case 'all': send(__CELL__,D.cell); break;
      case 'a': send(__OPEN__,D.side[+v]); break;
      case 's': pick(__SYMBOL__,D.syms[+v]); break;
      case 'r': pick(__ROW__,F.win[+v][1]); break;
      case 'l': pick(__ROW__,D.ids[+v]); break;
      case 'c': v=v.split('-'); pick(__CELL__,D.syms[+v[0]]+'|'+D.cols[+v[1]]); break;
    }
  });
  root.addEventListener('mouseover',function(e){
    var b=e.target.closest('button[aria-label],[role=img][aria-label]'); if(b&&!b.title) b.title=b.getAttribute('aria-label');
  });

  // ---- a repaint keeps the grid's own sideways place -----------------------
  var box=g('box'), at=window.__fxBox=window.__fxBox||{};
  if(box){
    box.scrollLeft=at[id]||0;
    box.addEventListener('scroll',function(){ at[id]=box.scrollLeft; },{passive:true});
  }
  if(shows[id]) reveal();

  // ---- replay ---------------------------------------------------------------
  var saved=null, k, hk, bk, rowN, cellN, colN, kindN;
  function keep(e,nodes){ if(e) saved.push([e,nodes.map(function(q){ return [q,q.textContent]; }),
                                           [].concat(nodes,e).map(function(q){ return [q,q.style.cssText]; })]); }
  function each(list,prefix,f){ list.forEach(function(v,i){ var e=g(prefix+i); if(e) f(e,v,i); }); }
  function begin(){
    k=0; hk=bk=-1; saved=[]; rowN={}; cellN={}; colN={}; kindN={};
    keep(g('title'),[g('title')]); keep(g('detail'),[g('detail')]);
    if(g('total')) keep(g('total'),[g('total')]);
    if(g('tally')) keep(g('tally'),[g('tally')]);
    D.syms.forEach(function(_s,i){
      var n=g('n'+i), b=g('b'+i);
      if(!n) return;
      keep(n,[n]); n.textContent='';
      keep(b,[].slice.call(b.children)); b.style.visibility='hidden';
      D.cols.forEach(function(_c,j){
        var e=g('c'+i+'-'+j);
        if(e){ keep(e,[e]); e.style.visibility='hidden'; }
      });
    });
    D.cols.forEach(function(_c,j){
      var e=g('t'+j); if(!e) return;
      keep(e.lastElementChild,[]); keep(e,[e.firstElementChild]);
      e.firstElementChild.textContent=''; e.lastElementChild.style.background=F.track;
    });
    F.kinds.forEach(function(q){
      var e=g('k-'+q); if(!e||e.getAttribute('aria-pressed')!=='true') return;
      keep(e,[e.lastElementChild]); e.lastElementChild.textContent='0';
    });
    if(F.win) load();
    else each(F.lm,'l',function(e){ e=e.closest('tr'); keep(e,[]); e.style.display='none'; });
    each(F.am,'a',function(e){ e=e.parentNode; keep(e,[]); e.style.display='none'; });
    put('total','0'); put('tally','0 alerts so far');
  }
  function total(j){
    var e=g('t'+j), c=colN[j], n=c[0]+c[1]+c[2];
    if(!e) return;
    var a=Math.round(c[0]/n*100), b=Math.round((c[0]+c[1])/n*100);
    e.firstElementChild.textContent=n;
    e.lastElementChild.style.background='linear-gradient(90deg,'+F.mark[0]+' '+a+'%,'+F.mark[1]
      +' 0 '+b+'%,'+F.mark[2]+' 0)';
  }
  // By time with only the newest rows on the page: a body of its own, showing
  // the newest there were at the replay's time.
  var film=null, filmAt;
  function reel(now){
    var from=0, r, q;
    while(from<F.win.length&&F.win[from][0]>now) from++;
    if(from===filmAt) return;
    filmAt=from;
    for(var i=0;i<film.rows.length;i++){
      r=film.rows[i]; q=F.win[from+i]; r.style.display=q?'':'none';
      if(!q) continue;
      var c=r.cells, b=c[1].firstElementChild;
      c[0].textContent=two(q[0]/60)+':'+two(q[0]%60);
      b.id=id+'-r'+(from+i); b.textContent=q[2]; c[2].textContent=q[3];
      c[3].firstElementChild.style.background=F.mark[q[4]]; c[3].lastChild.textContent=q[5];
      c[4].textContent=q[6]; c[5].textContent=q[7];
    }
  }
  function load(){
    var was=g('l0').closest('tbody'), body=was.cloneNode(true);
    film={was:was,body:body,rows:[].slice.call(body.rows)}; filmAt=-1;
    film.rows.forEach(function(r){ r.style.background=''; r.cells[6].textContent=''; });
    was.parentNode.replaceChild(body,was);
  }
  function step(s){
    var r=s[1], c=s[2], e;
    rowN[r]=(rowN[r]||0)+1; put('n'+r,String(rowN[r]));
    kindN[s[4]]=(kindN[s[4]]||0)+1;
    e=g('k-'+F.kinds[s[4]]); if(e) e.lastElementChild.textContent=kindN[s[4]];
    if(none(c)) return;
    (colN[c]=colN[c]||[0,0,0])[s[3]]++; total(c);
    var at=r+'-'+c; cellN[at]=(cellN[at]||0)+1;
    e=g('c'+at); if(!e) return;
    var t=F.tones[s[5]];
    e.textContent=cellN[at]; e.style.visibility='';
    e.style.background=t[0]; e.style.color=t[1]; e.style.boxShadow=t[2]||'none';
  }
  function two(v){ v=Math.floor(v); return (v<10?'0':'')+v; }
  function frame(p){
    var now=F.m0+p*F.span, was=k, n=0, h=hk;
    while(k<F.steps.length&&F.steps[k][0]<=now) step(F.steps[k++]);
    if(k===was&&was) return;
    put('total',String(k));
    if(F.rest[0]<k){ put('title',F.rest[1]); put('detail',F.rest[2]); }
    else{
      while(h+1<F.heads.length&&F.heads[h+1][0]<k) h++;
      if(h!==hk&&h>=0){
        var i=(hk=h, F.heads[h][0]), s=F.steps[i];
        put('title',two(s[0]/60)+':'+two(s[0]%60)+' CT, '+(i+1)+(i?' alerts':' alert')+' so far');
        put('detail','Latest: '+D.syms[s[1]]+' '+F.heads[h][1]);
      }
    }
    while(bk+1<F.big.length&&F.big[bk+1][0]<k){
      var q=F.big[++bk], e=g('b'+q[1]);
      if(!e) continue;
      e.style.visibility=''; e.children[0].style.background=F.mark[q[2]];
      e.children[1].textContent=q[3]; e.children[2].textContent=q[4];
    }
    if(film) reel(now);
    else each(F.lm,'l',function(e,m){ if(m<=now) e.closest('tr').style.display=''; });
    each(F.am,'a',function(e,m){ if(m<=now){ n++; e.parentNode.style.display=''; } });
    put('tally',n+(n===1?' alert':' alerts')+' so far');
  }
  function rest(){
    if(film){ film.body.parentNode.replaceChild(film.was,film.body); film=null; }
    saved.forEach(function(s){
      s[1].forEach(function(q){ if(q[0].textContent!==q[1]) q[0].textContent=q[1]; });
      s[2].forEach(function(q){ q[0].style.cssText=q[1]; });
    });
  }
"""


def script(uid, payload):
    """Bound afresh on every paint, in every state."""
    body = _BODY_JS
    for name, value in (("__VIEW__", _k.VIEW_EVENT), ("__SIDE__", _k.SIDE_EVENT),
                        ("__KIND__", _k.KIND_EVENT), ("__ORDER__", _k.ORDER_EVENT),
                        ("__SORT__", _k.SORT_EVENT), ("__MORE__", _k.MORE_EVENT),
                        ("__GAMMA__", _k.GAMMA_EVENT), ("__CELL__", _k.CELL_EVENT),
                        ("__OPEN__", _k.OPEN_EVENT), ("__ROW__", _k.ROW_EVENT), ("__SYMBOL__", _k.SYMBOL_EVENT)):
        body = body.replace(name, _replay._lit(value))
    return _replay.script(uid, payload, body)
