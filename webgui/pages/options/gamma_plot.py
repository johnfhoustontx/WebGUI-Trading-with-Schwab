"""Dealer Positioning's charts as Plotly figures: pure builders, no NiceGUI.

Each takes the same keywords the page has always used and returns a plain dict,
``{"data": [...], "layout": {...}}``, for ``plot_kit``. What a cell, a bar or a
level IS comes from ``gamma`` and ``gamma_heat``; this module only draws it.

⚠ ``gamma`` imports this module, so ``_g.<name>`` is read inside functions only:
a read while this module loads would find ``gamma`` half built.

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
from urllib.parse import quote

from shared import gamma_heat_config as _heat_cfg

from pages import fmt as _fmt
from pages import plot_kit

from . import gamma as _g
from . import gamma_heat as _heat
from .theme import contrast_ratio

# The by-strike bars and the heatmap use the SAME top and bottom margins, so one
# strike is at one height in both. The bottom fits the heatmap's time labels.
PLOT_MARGIN_TOP, PLOT_MARGIN_BOTTOM = 48, 64
_BAR_FILL = 0.92          # a bar's share of its strike's row
_GLOW_PX = 5
# The classes the page puts on the three panels: the styles and the scripts
# below find a panel by its class.
BARS_CLASS, HEAT_CLASS, HEDGE_CLASS = "gamma-bars", "gamma-heat", "gamma-hedge"


# --- strike bars -----------------------------------------------------------------

def _bar_trace(name, points, color, width, line_color):
    """One horizontal bar trace from ``[(y, value, hover)]``."""
    return {
        "type": "bar", "orientation": "h", "name": name, "width": width,
        "y": [p[0] for p in points], "x": [p[1] for p in points],
        "marker": {"color": color, "line": {"color": line_color, "width": 1}},
        "hovertext": [p[2] for p in points], "hoverinfo": "text",
        "textposition": "none",
    }


def _level_bars(b, data, mode):
    """``(calls, puts)`` points of the book as it stands."""
    if mode == "size":
        gex = data["gex"]
        rows = list(zip(b["strikes"], b["hovers"]))
        return ([(s, _heat.cell_value(gex[s], "call"), h) for s, h in rows],
                [(s, _heat.cell_value(gex[s], "put"), h) for s, h in rows])
    points = list(zip(b["strikes"], b["nets"], b["hovers"]))
    return [p for p in points if p[1] >= 0], [p for p in points if p[1] < 0]


def _change_bars(b, data, mode, basis):
    """``(calls, puts)`` points of each strike's change since ``basis``. A
    strike the basis does not hold has no bar, and with no basis there are none:
    never the level under a title that says change."""
    pos, neg = [], []
    if not isinstance(basis, dict):
        return pos, neg
    gex = (data or {}).get("gex") or {}
    sides = ("call", "put") if mode == "size" else (mode,)
    for s in b["strikes"]:
        pairs = [(_heat.cell_value(gex.get(s), side), _heat.cell_value(basis.get(s), side))
                 for side in sides]
        if any(now is None or was is None for now, was in pairs):
            continue
        moved = [now - was for now, was in pairs]
        hover = f"{_fmt.strike(s)}: " + " / ".join(
            f"{_heat.VALUES[side].lower()} change {m:+,.0f}"
            for side, m in zip(sides, moved))
        if mode == "size":
            pos.append((s, moved[0], hover))
            neg.append((s, moved[1], hover))
        else:
            (pos if moved[0] >= 0 else neg).append((s, moved[0], hover))
    return pos, neg


# Behind a level's label: a wall is drawn in the heat's own colour, and a label
# moved off its line can sit on another one.
LABEL_BASE = "#0b1020"
LABEL_BACK = _heat.rgba(LABEL_BASE, 0.85)
_LABEL_CONTRAST = 4.5


def _label_colour(colour):
    """A level's colour as text: lightened only until it reads on ``LABEL_BASE``.
    The wall colours are the operator's, and a deep blue or maroon does not."""
    for step in range(20):
        shown = _heat.tint(colour, step / 20) if step else colour
        if contrast_ratio(shown, LABEL_BASE) >= _LABEL_CONTRAST:
            break
    return shown


def _level_labels(lines, yrange, height):
    """The labels of the levels across the strike axis, none over another."""
    notes = [{**note, "bgcolor": LABEL_BACK, "borderpad": 0,
              "font": {**note["font"], "color": _label_colour(note["font"]["color"])}}
             for _, note in lines]
    return plot_kit.space_labels(notes, yrange,
                                 height - PLOT_MARGIN_TOP - PLOT_MARGIN_BOTTOM)


def bar_figure(data, spot, view="GEX", walls=None, flip=None, n_side=None, height=680,
               yrange=None, mode="net", balanced=(), scale="adaptive", lock=None,
               frame="strike", half=None, show="level", change_window_min=30,
               basis=None, contours=None, smooth=None):
    """The by-strike bars for one view: strikes up the side, exposure across.

    ``yrange`` is the strike axis, shared with the heatmap. ``mode`` is the
    heatmap's value: Net, Calls and Puts draw one bar a strike, Size draws the
    strike's calls and its puts. ``scale="locked"`` with a ``lock`` holds the
    exposure axis at the lock's extent, widened for a larger bar, so a length
    means one amount all session. ``frame="spot"`` measures strikes and levels
    from ``spot``. ``show`` other than ``"level"`` draws each strike's change
    since ``basis``.

    ``contours``, ``smooth`` and ``half`` are the heatmap's: both builders take
    one set of keywords (``HeatControls.read``), and the bars are never
    averaged."""
    b = _g.bars_from_gex(data, spot, n_side, mode)
    changed = show != "level"
    from_spot = frame == "spot" and _g._is_level(spot)
    origin = spot if from_spot else 0.0
    label = _g._view_label(view)
    yr = yrange if yrange is not None else _g.bar_yrange(b["strikes"], spot)
    # One explicit width: left to itself Plotly sizes each trace by its own
    # closest pair, and a trace with fewer strikes would draw fatter bars.
    gaps = [hi - lo for lo, hi in zip(b["strikes"], b["strikes"][1:]) if hi > lo]
    width = min(gaps, default=1.0) * _BAR_FILL

    if changed:
        pos, neg = _change_bars(b, data, mode, basis)
        projected = []                  # the projected close is a level, not a change
    else:
        pos, neg = _level_bars(b, data, mode)
        # Each strike's net after its own 0-DTE charm drift, as an outline ON the
        # solid bar, so it reads whether it extends past the bar or pulls back.
        projected = [(s, v, f"{_fmt.strike(s)}: projected close {v:,.0f}")
                     for s, v in zip(b["strikes"], b["projected"]) if _g._is_level(v)]

    traces = [
        _bar_trace(name, [(s - origin, v, h) for s, v, h in points], color, width, line)
        for name, points, color, line in (
            ("Call gamma", pos, _g.BAR_POS_COLOR, _g._darker(_g.BAR_POS_COLOR)),
            ("Put gamma", neg, _g.BAR_NEG_COLOR, _g._darker(_g.BAR_NEG_COLOR)),
            ("Projected close", projected, plot_kit.CLEAR, _g.PROJ_FLIP_COLOR))
        if points]

    lines = [plot_kit.level_line(
                a["value"] - origin, a["color"], width=2, text=a["text"],
                dash=plot_kit.SOLID if a["text"].startswith("Spot")
                else plot_kit.DASH if "flip" in a["text"] else plot_kit.DOT)
             for a in _g.line_annotations(spot, flip, walls, balanced)]

    title = f"{label} by strike"
    if mode != "net":
        title += f" · {_heat.VALUES[mode]}"
    if changed:
        title += f" · {_heat.show_suffix(show, change_window_min)}"

    exposure = plot_kit.axis(label, zeroline=True, zerolinecolor=plot_kit.ZERO)
    held = _heat.bar_max(lock, mode) if scale == "locked" else None
    if held:
        values = [v for t in traces for v in t["x"]]
        exposure["range"] = [min([-held, *values]), max([held, *values])]

    return {"data": traces, "layout": {
        **plot_kit.layout(height, title=title, margin={
            "l": 72, "r": 10, "t": PLOT_MARGIN_TOP, "b": PLOT_MARGIN_BOTTOM}),
        "barmode": "overlay",
        "xaxis": exposure,
        "yaxis": plot_kit.axis("From spot" if from_spot else "Strike",
                               range=list(yr), tickformat=".2f",
                               showgrid=False),
        "shapes": [shape for shape, _ in lines],
        "annotations": _level_labels(lines, yr, height),
    }}


def _dressed():
    """``(panel class, side, fill, gradient's end)`` for each bevelled bar. The
    strike bars are lit from above and the hedge columns from the left: across
    the bar's thickness either way."""
    down, right = 'x2="0" y2="1"', 'x2="1" y2="0"'
    return ((BARS_CLASS, "pos", _g.BAR_POS_COLOR, down),
            (BARS_CLASS, "neg", _g.BAR_NEG_COLOR, down),
            (HEDGE_CLASS, "pos", _g.HEDGE_BUY_COLOR, right),
            (HEDGE_CLASS, "neg", _g.HEDGE_SELL_COLOR, right))


def bevel_defs():
    """The bevel's gradients, as a hidden SVG for the page body. ``bevel_css``
    points at them by id."""
    grads = "".join(
        f'<linearGradient id="{panel}-{side}" x1="0" y1="0" {end}>'
        + "".join(f'<stop offset="{pos}" stop-color="{c}"/>'
                  for pos, c in _g.bevel_stops(hexc))
        + "</linearGradient>"
        for panel, side, hexc, end in _dressed())
    return ('<svg width="0" height="0" class="absolute" aria-hidden="true">'
            f"<defs>{grads}</defs></svg>")


def bevel_css():
    """The bars' bevel and glow, one rule a line. Plotly draws flat bars with no
    shadow, so a rule finds a bar by the fill Plotly wrote on it: nothing runs
    in the page, and the look survives every redraw."""
    rules = []
    for panel, side, hexc, _end in _dressed():
        r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
        rules.append(f'.{panel} .barlayer path[style*="fill: rgb({r}, {g}, {b})"] '
                     f"{{ fill: url(#{panel}-{side}) !important; "
                     f"filter: drop-shadow(0 0 {_GLOW_PX}px {hexc}); }}")
    return "\n".join(rules)


# --- a narrow screen ----------------------------------------------------------------

_NARROW_TITLE = 11          # px; three lines of it fit PLOT_MARGIN_TOP
_NARROW_LINE = 14.5


def _narrow_title(title, text):
    """Hung from the top edge, because Plotly centres the FIRST line otherwise. The
    pad then places a single line's top, but a broken title's first baseline."""
    pad = _NARROW_TITLE + 1 if "<br>" in text else 2
    return {**title, "text": text, "y": 1, "yanchor": "top", "yref": "container",
            "pad": {"t": pad}, "font": {**title["font"], "size": _NARROW_TITLE}}


def narrow(fig):
    """``fig`` for a phone: a smaller title, a line for each of its parts. A new
    figure, because the one given may be shared between tabs. The hedge strip has
    no title, so it is drawn as it is."""
    lay = fig["layout"]
    if "title" not in lay:
        return fig
    parts = lay["title"]["text"].split(" · ")
    top = max(lay["margin"]["t"], _NARROW_LINE * len(parts) + 2)
    return {**fig, "layout": {
        **lay, "margin": {**lay["margin"], "t": top},
        "title": _narrow_title(lay["title"], "<br>".join(parts))}}


def narrow_bars(fig):
    """The strike bars for a phone, where they get about 80 px: bars and level
    lines only. The heatmap beside them names the levels at the same heights,
    and what is being drawn."""
    lay = fig["layout"]
    title = lay["title"]["text"].split(" · ")[0].replace(" by ", "<br>by ")
    small = {"size": 9}
    bare = {k: v for k, v in lay["yaxis"].items() if k != "title"}
    exposure = {k: v for k, v in lay["xaxis"].items() if k != "title"}
    return {**fig, "layout": {
        **lay, "annotations": [], "margin": {**lay["margin"], "l": 6, "r": 6},
        "title": _narrow_title(lay["title"], title),
        "yaxis": {**bare, "showticklabels": False},
        "xaxis": {**exposure, "nticks": 3, "tickangle": 0, "tickfont": small}}}


# --- what the page installs ---------------------------------------------------------

def press_css():
    """The heatmap's hover text shows only while the left button is held
    (``press_js``): it follows the pointer, and would cover the cells being read.
    Hidden by a rule, so a redraw changes nothing."""
    return (f".{HEAT_CLASS} .hoverlayer {{ visibility: hidden; }}\n"
            f"body.gamma-held .{HEAT_CLASS} .hoverlayer {{ visibility: visible; }}")


def press_js():
    """Mark the page while the left button is held over the heatmap. The press is
    caught on the way DOWN and stopped: Plotly would take it for a drag, and it
    answers no hover during one. The mark is on the body, which no repaint
    touches."""
    return (
        "(()=>{const b=document.body;if(b._gammaPress)return;b._gammaPress=true;"
        f"document.addEventListener('mousedown',(e)=>{{if(e.button!==0||!e.target.closest('.{HEAT_CLASS}'))return;"
        "e.stopPropagation();e.preventDefault();b.classList.add('gamma-held');},true);"
        "document.addEventListener('mouseup',()=>b.classList.remove('gamma-held'),true);})();")


def crosshair_js():
    """One crosshair for the bars AND the heatmap: a horizontal line across both
    at the pointer's strike, and a vertical one in the panel under the pointer.

    Two overlay lines on the chart row (``.gamma-xhair-row``), which never take
    the pointer. The plot band is the panel less the shared margins. Not the
    hedge strip: its height is dollars. Installs once a row."""
    return (
        "(()=>{const row=document.querySelector('.gamma-xhair-row');"
        "if(!row||row._xhair)return;row._xhair=true;"
        f"const MT={PLOT_MARGIN_TOP},MB={PLOT_MARGIN_BOTTOM};"
        "const mk=(css)=>{const d=document.createElement('div');"
        "d.style.cssText='position:absolute;pointer-events:none;display:none;z-index:6;'+css;"
        "row.appendChild(d);return d;};"
        "const h=mk('left:0;right:0;height:0;border-top:1px dashed rgba(245,245,245,0.6);');"
        "const v=mk('width:0;border-left:1px dashed rgba(245,245,245,0.6);');"
        "const hide=()=>{h.style.display='none';v.style.display='none';};"
        "row.addEventListener('mousemove',(e)=>{"
        "const rr=row.getBoundingClientRect();let hit=null;"
        f"row.querySelectorAll('.{BARS_CLASS},.{HEAT_CLASS}').forEach((c)=>{{const r=c.getBoundingClientRect();"
        "if(e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom)hit=r;});"
        "if(!hit){hide();return;}const top=hit.top+MT,bot=hit.bottom-MB;"
        "if(e.clientY<top||e.clientY>bot){hide();return;}"
        "h.style.top=(e.clientY-rr.top)+'px';h.style.display='block';"
        "v.style.left=(e.clientX-rr.left)+'px';v.style.top=(top-rr.top)+'px';"
        "v.style.height=(bot-top)+'px';v.style.display='block';});"
        "row.addEventListener('mouseleave',hide);})();")


WIDTH_EVENT = "gamma_row_width"


def width_js():
    """Tell the page how wide its chart row is, now and whenever that changes."""
    return """
(() => {
  const row = document.querySelector('.gamma-xhair-row');
  if (!row || row.dataset.widthWatched) return;
  row.dataset.widthWatched = '1';
  let sent = 0, timer = null;
  const send = () => {
    const width = Math.round(row.getBoundingClientRect().width);
    if (!width || width === sent) return;
    sent = width;
    emitEvent('__EVENT__', {width});
  };
  send();
  new ResizeObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(send, 150);
  }).observe(row);
})();
""".replace("__EVENT__", WIDTH_EVENT)


def page_js():
    """The scripts the page runs once its charts are there."""
    return crosshair_js() + press_js() + width_js()


def install():
    """The panels' styles and the bevel's gradients, on the page being built."""
    from nicegui import ui
    ui.add_css(bevel_css())
    ui.add_css(press_css())
    ui.add_body_html(bevel_defs())


# --- the heatmap -----------------------------------------------------------------

# Minutes between two time labels, the first that gives at most _MAX_TICKS.
_TICK_STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 240)
_MAX_TICKS = 16


def _clock_minutes(times):
    """Each ``HH:MM`` as minutes past midnight; its place in the list when any
    is not a time."""
    try:
        return [int(t[:2]) * 60 + int(t[3:5]) for t in times]
    except ValueError:
        return list(range(len(times)))


def _time_ticks(times):
    """The columns that carry a time label: every so many minutes on the clock,
    few enough not to run together on a phone."""
    minutes = _clock_minutes(times)
    if len(times) <= _MAX_TICKS:
        return list(range(len(times)))
    for step in _TICK_STEPS:
        ticks = [i for i, m in enumerate(minutes) if m % step == 0]
        if len(ticks) <= _MAX_TICKS:
            break
    return ticks


def _wash_image():
    """The wash behind the cells. Plotly has no gradient background, so it is a
    stretched picture under the traces."""
    marks = "".join(f'<stop offset="{pos}" stop-color="{colour}"/>'
                    for pos, colour in _g._wash_background()["stops"])
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="64" '
           'preserveAspectRatio="none"><defs><linearGradient id="w" x1="0" y1="0" '
           f'x2="0" y2="1">{marks}</linearGradient></defs>'
           '<rect width="8" height="64" fill="url(#w)"/></svg>')
    return {"source": "data:image/svg+xml;utf8," + quote(svg), "xref": "paper",
            "yref": "paper", "x": 0, "y": 1, "sizex": 1, "sizey": 1,
            "sizing": "stretch", "layer": "below"}


def _line(name, xs, ys, color, *, width=1, dash=plot_kit.SOLID, **more):
    """A line over the cells. It answers no hover unless ``more`` says so."""
    return {"type": "scatter", "mode": "lines", "name": name, "x": xs, "y": ys,
            "line": {"color": color, "width": width, "dash": dash},
            "connectgaps": False, "hoverinfo": "skip", **more}


def _price_traces(spots, times, style, interval, from_spot, now_spot, n_obs):
    """The price over the cells: a line with a dark halo, so it reads on bright
    cells, or real candles or bars of the collected minutes.

    The line covers the collected minutes, then runs on FLAT at ``now_spot``
    over the projected ones. Measured from spot it is flat at zero, and price
    against itself has no candles, so there it is always the line."""
    if style in ("candle", "ohlc") and not from_spot:
        bars = _g.ohlc_bars(spots, interval)
        if not bars:
            return []
        x, o, high, low, close = (list(c) for c in zip(*bars))
        return [{"type": "candlestick" if style == "candle" else "ohlc",
                 "name": "Spot candles", "x": x, "open": o, "high": high, "low": low,
                 "close": close, "hoverinfo": "skip",
                 "increasing": {"line": {"color": _g.UP_COLOR, "width": 1}},
                 "decreasing": {"line": {"color": _g.DOWN_COLOR, "width": 1}}}]
    points = [(i, s) for i, s in enumerate(spots) if isinstance(s, (int, float))]
    if now_spot is not None:
        points += [(i, now_spot) for i in range(n_obs, len(times))]
    if not points:
        return []
    xs = [i for i, _ in points]
    ys = [0.0 if from_spot else s for _, s in points]
    return [_line("Spot halo", xs, ys, "rgba(0,0,0,0.85)", width=6),
            _line("Spot", xs, ys, _g.PRICE_LINE, width=2, hoverinfo="text",
                  hovertext=[f"{times[i]} · Spot {_fmt.price(s)}" for i, s in points])]


def _track_traces(levels, spots, from_spot):
    """Where the flip and the walls sat at each minute: stepped, because a wall
    holds a strike and then jumps, with a gap where a minute has no level."""
    out = []
    for name, key, color in (("Flip track", "flip", _g.FLIP_COLOR),
                             ("Call wall track", "call_wall", _g.CALL_WALL_COLOR),
                             ("Put wall track", "put_wall", _g.PUT_WALL_COLOR)):
        vals = (levels or {}).get(key) or []
        if from_spot:
            vals = [v - s if _g._is_level(v) and _g._is_level(s) else None
                    for v, s in zip(vals, spots)]
        points = _g.track_points(vals)
        if any(y is not None for _, y in points):
            trace = _line(name, [x for x, _ in points], [y for _, y in points], color)
            trace["line"]["shape"] = "hv"
            out.append(trace)
    return out


def _contour_traces(ys, z, zmax, contours, now):
    """Lines of equal value, one colour a sign. ``now`` is the edge between the
    collected and the projected columns (None without a projection): past it a
    line is projected, so it is dashed there."""
    out = []
    if not contours or not zmax:
        return out
    lines = _heat.contours(ys, z, zmax, **contours)
    for name, key, color in (("Contours above zero", "pos", _g.CONTOUR_ABOVE_COLOR),
                             ("Contours below zero", "neg", _g.CONTOUR_BELOW_COLOR)):
        # A break is a None in the coordinate the kit cuts on, which here is time.
        xs = [x if y is not None else None for x, y in lines[key]]
        levels = [y for _, y in lines[key]]
        runs = (plot_kit.split_by_bands(levels, xs, [now]) if now is not None
                else [(levels, xs)])
        for (run_y, run_x), suffix, dash in zip(
                runs, ("", " (projected)"), (plot_kit.SOLID, plot_kit.DASH)):
            if run_x:
                out.append(_line(name + suffix, run_x, run_y, color, dash=dash))
    return out


def heatmap_figure(rows, view="GEX", height=680, yrange=None, forward=None,
                   walls=None, spot=None, flip=None, levels=None,
                   show_tracks=False, spot_style="line", spot_interval=5,
                   projected_flip=None, mode="net", balanced=(), legend=None,
                   scale="adaptive", lock=None, frame="strike", half=None,
                   show="level", change_window_min=30, contours=None,
                   smooth=None, blend=None):
    """The intraday strike-by-time heatmap with price and the levels over it.

    ``yrange`` is the strike axis, shared with the bars. ``mode`` is the number
    each cell draws (``gamma_heat.VALUES``); ``balanced`` are strikes to mark.
    ``legend`` (a dict, when given) receives the scale this paint used.

    ``scale``: ``adaptive`` fits the colours to the visible cells, ``locked``
    uses ``lock`` so a colour is one amount all session, ``share`` draws a cell
    as a percentage of its own column. ``frame="spot"`` resamples each column
    onto ``half`` strikes either side of its OWN spot. ``show`` other than
    ``"level"`` draws each cell less the same strike's cell at the open or
    ``change_window_min`` minutes earlier, taken per STRIKE before any frame; a
    strike with no reading there is a gap.

    ``smooth`` averages the values with their neighbours before they are
    coloured, and the hover says so; ``contours`` traces the grid EXACTLY as it
    is drawn. ``blend`` is only how the picture is drawn between cells
    (``config/gamma_heat.toml [plot]`` when None).

    ``forward`` runs the chart to the close: its projected minutes join the
    collected rows BEFORE every transform, so the session is treated as one.
    Only what means "what happened" stays on the collected columns: candles and
    level tracks."""
    n_obs = len(rows or [])
    rows, band = _g._session_rows(rows, forward)
    m = _g.heatmap_matrix(rows, mode)
    times, strikes, z, spots = m["x"], m["y"], m["z"], m["spots"][:n_obs]
    changed, from_spot = show != "level", frame == "spot"
    if changed:
        z = _heat.delta(z, [r[0] for r in rows],
                        None if show == "open" else change_window_min)
    if yrange is not None and not from_spot:
        # Charm, Delta and Vanna are not zero across the whole chain: only the
        # strikes on screen are sent, and only they set the scale.
        seen = [i for i, s in enumerate(strikes) if yrange[0] <= s <= yrange[1]]
        strikes, z = [strikes[i] for i in seen], [z[i] for i in seen]
    # An even ladder: the "fast" blend is refused on uneven rows.
    ys, z = _g.uniform_strike_grid(strikes, z)
    if from_spot:
        ys, z = _heat.to_spot_frame(ys, z, m["spots"], step=_g._strike_step(ys),
                                    half=_g._window_side(half))
    if smooth:
        z = _heat.smooth(z, **smooth)
    if scale == "share":
        z = _heat.share_of_column(z)
    zmax = _heat.scale_max(z, scale, lock, mode) or None
    if legend is not None:
        legend.update(zmax=zmax, mode=mode, scale=scale)

    where = "%{y:.2f} from spot" if from_spot else "Strike %{y:,.2f}"
    cell = "%{z:.1f}% of column" if scale == "share" else "%{z:,.0f}"
    heat = {"type": "heatmap", "name": "net",
            "x": list(range(len(times))) if ys else [], "y": ys, "z": z,
            "customdata": [times] * len(ys),
            "colorscale": [list(stop) for stop in _g.HEAT_STOPS],
            "showscale": False, "hoverongaps": False,
            "hovertemplate": f"%{{customdata}} · {where} · {_heat.VALUES[mode].lower()}"
                             f"{' change' if changed else ''} {cell}"
                             f"{' (smoothed)' if smooth else ''}<extra></extra>"}
    if ys:
        heat["zsmooth"] = blend or _heat_cfg.blend()
    if zmax:
        heat["zmin"], heat["zmax"] = -zmax, zmax

    projected = len(times) > n_obs
    now = n_obs - 0.5 if projected else None
    now_spot = _fmt.num((forward or {}).get("spot")) if projected else None
    traces = [heat, *_price_traces(spots, times, spot_style, spot_interval,
                                   from_spot, now_spot, n_obs)]
    origin = now_spot if from_spot else 0.0
    if projected and origin is not None:
        for name, side, color in (("EM up", "up", _g.UP_COLOR),
                                  ("EM down", "down", _g.DOWN_COLOR)):
            cone = [(n_obs + j, v - origin) for j, v in enumerate(band[side])
                    if v is not None]
            if cone:
                traces.append(_line(name, [x for x, _ in cone], [y for _, y in cone],
                                    color, dash=plot_kit.SHORT_DASH))
    if show_tracks:
        traces += _track_traces(levels, spots, from_spot)
    traces += _contour_traces(ys, z, zmax, contours, now)

    lines = [plot_kit.level_line(pl["value"], pl["color"], text=pl["text"])
             for pl in _g.wall_plot_lines(spot, walls, flip, projected_flip, balanced,
                                          origin=spot if from_spot else None)]
    labels = _level_labels(lines, yrange, height)
    if projected:
        divider, note = plot_kit.level_line(now, "#8a93a3", axis="x", text="now")
        lines.append((divider, note))
        labels = [*labels, note]
    frame_box = {"type": "rect", "xref": "paper", "yref": "paper", "x0": 0, "x1": 1,
                 "y0": 0, "y1": 1, "line": {"color": _g.PANEL_BORDER, "width": 1}}

    title = (f"{_g._view_label(view)} intraday "
             f"({'distance from spot' if from_spot else 'strike'} × time)")
    if mode != "net":
        title += f" · {_heat.VALUES[mode]}"
    if changed:
        title += f" · {_heat.show_suffix(show, change_window_min)}"

    ticks = _time_ticks(times)
    xaxis = plot_kit.axis(showgrid=False, tickmode="array", tickvals=ticks,
                          ticktext=[times[i] for i in ticks], tickangle=-45,
                          rangeslider={"visible": False})
    if times:
        xaxis["range"] = [-0.5, len(times) - 0.5]
    # The bars beside it own the strike labels, so the cells meet the bars.
    yaxis = plot_kit.axis(showticklabels=False)
    if yrange is not None:
        yaxis["range"] = list(yrange)
    return {"data": traces, "layout": {
        **plot_kit.layout(height, title=title, margin={
            "l": 0, "r": 0, "t": PLOT_MARGIN_TOP, "b": PLOT_MARGIN_BOTTOM}),
        "meta": {"times": times, "observed": n_obs},
        "images": [_wash_image()],
        "xaxis": xaxis, "yaxis": yaxis,
        "shapes": [frame_box, *(shape for shape, _ in lines)],
        "annotations": labels,
    }}


# --- the panels under the charts ---------------------------------------------------

def hedge_figure(hedge_rows, times, height=150, col_ts=None):
    """The 0-DTE hedge pressure strip: one column a minute, in billions.

    It is its own chart because its height is dollars, and it is read against the
    heatmap above it. So ``times`` is the heatmap's full list of columns
    (``gamma.heatmap_categories``), and ``col_ts`` places each reading on the
    column that holds its time."""
    points = _g.hedge_points(hedge_rows, col_ts)
    traces = []
    for name, color in (("Dealers buy", _g.HEDGE_BUY_COLOR),
                        ("Dealers sell", _g.HEDGE_SELL_COLOR)):
        side = [(x, y) for x, y, c in points if c == color]
        if side:
            traces.append({
                "type": "bar", "name": name, "width": 0.96,
                "x": [x for x, _ in side], "y": [y for _, y in side],
                "marker": {"color": color, "line": {"width": 0}},
                "hovertext": [f"{times[x]} · Hedge {y:+,.2f}B" for x, y in side],
                "hoverinfo": "text", "textposition": "none"})
    xaxis = plot_kit.axis(showgrid=False, showticklabels=False)
    if times:
        xaxis["range"] = [-0.5, len(times) - 0.5]
    return {"data": traces, "layout": {
        **plot_kit.layout(height, margin={"l": 0, "r": 0, "t": 8, "b": 8}),
        "barmode": "overlay", "xaxis": xaxis,
        "yaxis": plot_kit.axis(showticklabels=False, zeroline=True,
                               zerolinecolor="#42506b"),
    }}


def _strike_panel(title, height, window, yrange):
    """The layout the well and the ridge plot share. They are stacked, so one
    strike is at one place in both: ``window`` exactly, in the same margins."""
    out = plot_kit.layout(height, title=title, margin={
        "l": _g.UNDER_MARGIN_LEFT, "r": _g.UNDER_MARGIN_RIGHT, "t": 36, "b": 32})
    out["title"]["font"] = {"size": 13}
    out["xaxis"] = plot_kit.axis(tickformat=",.0f")
    if window:
        out["xaxis"]["range"] = list(window)
    out["yaxis"] = plot_kit.axis(showgrid=False, showticklabels=False, range=yrange)
    return out


def _marker(name, xs, ys, color, size, **more):
    return {"type": "scatter", "mode": "markers", "name": name, "x": xs, "y": ys,
            "marker": {"color": color, "size": size,
                       "line": {"color": "#0b1020", "width": 1}},
            "hoverinfo": "skip", **more}


def well_figure(points, spot, flip=None, height=None):
    """The gravity well: net gamma by strike drawn as ground (``gamma_well``),
    price as a ball on it, and the low point the ground slopes to.

    Below the zero line is positive gamma, above it negative. Each is shaded to
    the zero line only, so a colour always means that sign. The line between two
    strikes is straight, not curved: the ball sits on it."""
    # No ball on ground with no shape (every net zero): see gamma_well.empty.
    result = _g._well.read(points, spot) if not _g._well.empty(points) else None
    strikes = [k for k, _h, _n in points]
    heights = [h for _k, h, _n in points]
    nets = {k: n for k, _h, n in points}
    traces = []
    for name, (xs, ys), color, fill in zip(
            ("Hill", "Valley"), plot_kit.split_by_sign(strikes, heights),
            (_g.NEG_COLOR, _g.POS_COLOR), (_g.WELL_HILL_FILL, _g.WELL_VALLEY_FILL)):
        if xs:
            traces.append(_line(
                name, xs, ys, color, width=1.5, fill="tozeroy", fillcolor=fill,
                hoverinfo="text",
                # A point that is not a strike is where the ground crosses zero.
                hovertext=["" if x is None else
                           f"Strike {x:,.2f} · net gamma {nets.get(x, 0.0):,.0f}"
                           for x in xs]))
    if result:
        if result["direction"]:
            traces.append(_marker("Low point", [result["floor"]],
                                  [result["floor_height"]], _g.BALANCED_COLOR, 10))
            traces[-1]["marker"]["symbol"] = "diamond"
        traces.append(_marker(
            "Price", [spot], [result["height"]], _g.PRICE_LINE, 14,
            mode="markers+text", text=[_g._well.arrow(result)],
            textposition="top center", hoverinfo="text",
            hovertext=[f"Price {_fmt.price(spot)}"]))

    zero, note = plot_kit.level_line(0, "#6b7890", text="zero gamma")
    note.update(x=0, xanchor="left", font={"color": "#8a97ad", "size": 10})
    lines = [(zero, note)]
    if _g._is_level(flip) and strikes and strikes[0] <= flip <= strikes[-1]:
        lines.append(plot_kit.level_line(flip, _g.FLIP_COLOR, axis="x", width=2,
                                         text=f"Gamma flip {_fmt.price(flip)}"))
    low, high = min([0.0, *heights]), max([0.0, *heights])
    span = (high - low) or 1.0
    title = "GAMMA as ground · valleys damp moves, hills amplify them"
    if _heat_cfg.well_height() == "root":
        title += " · square-root height"
    return {"data": traces, "layout": {
        # Headroom, so the ball's label clears the ball at a peak.
        **_strike_panel(title, height or _g.WELL_HEIGHT,
                        (strikes[0], strikes[-1]) if strikes else None,
                        [low - 0.12 * span, high + 0.3 * span]),
        "shapes": [shape for shape, _ in lines],
        "annotations": [n for _, n in lines],
    }}


def _ridge_shapes(ridge):
    """``{sign: [(x, y, hover), …]}``: a ridge's hill, cut where its value
    crosses zero, each run a closed shape on the baseline."""
    base, time = ridge["baseline"], _g._fmt_ts(ridge["ts"])
    points, out, start = ridge["points"], {1: [], -1: []}, None
    if not points:
        return out
    for upto, sign in ridge["zones"]:
        run = [(k, high, f"{time} · strike {k:,.2f} · {v:,.0f}")
               for k, _low, high, v in points
               if (start is None or k > start) and (upto is None or k <= upto)]
        left = points[0][0] if start is None else start
        right = points[-1][0] if upto is None else upto
        if out[sign]:
            out[sign].append((None, None, ""))
        out[sign] += [(left, base, ""), *run, (right, base, "")]
        start = upto
    return out


def ridge_figure(ridges, view="GEX", mode="net", height=None, window=None):
    """The ridge plot: one hill a moment, the earliest first so the latest is
    drawn in front, with price as a dot on each baseline.

    A ridge is coloured along the strikes by the sign of its value; its height
    is the value's size, so a negative strike is a hill too. ``window`` is the
    bars' ``(lowest, highest)`` strike, whether or not a ridge reaches it."""
    cfg = _heat_cfg.ridge()
    ridges = list(ridges)
    tints = {1: (_g.POS_COLOR, _g.RIDGE_ABOVE_FILL), -1: (_g.NEG_COLOR, _g.RIDGE_BELOW_FILL)}
    traces, lines = [], []
    for r in ridges:
        time = _g._fmt_ts(r["ts"])
        for sign, points in _ridge_shapes(r).items():
            if points:
                color, fill = tints[sign]
                traces.append(_line(
                    time, [x for x, _y, _h in points], [y for _x, y, _h in points],
                    color, fill="toself", fillcolor=fill, hoveron="points",
                    hoverinfo="text", hovertext=[h for _x, _y, h in points]))
        shape, note = plot_kit.level_line(r["baseline"], "#26324a", dash=plot_kit.SOLID,
                                          text=time)
        shape["layer"] = "below"
        note.update(x=0, xanchor="right", xshift=-6, yanchor="middle",
                    font={"color": plot_kit.TEXT, "size": 10})
        lines.append((shape, note))
    dots = [(r["spot"], r["baseline"]) for r in ridges if r["spot"] is not None]
    if dots:
        traces.append(_marker("Price", [x for x, _ in dots], [y for _, y in dots],
                              _g.PRICE_LINE, 6))
    rows = max(len(ridges) - 1, 0)
    top = max((high for r in ridges for _k, _low, high, _v in r["points"]),
              default=rows + cfg["overlap"])
    top = min(top, rows + _g.RIDGE_HEADROOM * cfg["overlap"])
    value = "" if mode == "net" else " " + _heat.VALUES.get(mode, "").lower()
    title = (f"{_g._view_label(view)}{value} by strike through the session"
             f" · a profile every {cfg['every_min']} min · white dot = price")
    if cfg["height"] == "root":
        title += " · square-root height"
    return {"data": traces, "layout": {
        **_strike_panel(title, height or _g.RIDGE_HEIGHT, window, [-0.4, top + 0.4]),
        "shapes": [shape for shape, _ in lines],
        "annotations": [note for _, note in lines],
    }}
