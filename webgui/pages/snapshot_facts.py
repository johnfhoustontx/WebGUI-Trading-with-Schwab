"""The Symbol Snapshot board's figures.

One pure function, :func:`board`, turns the views a board reads into the dict
its document shows: text already formatted, levels as plain numbers for the
drawn graphics, ``None`` wherever there is no reading. Nothing here touches
Redis, the clock or NiceGUI's elements, so the whole board is tested as data.

The live half reuses the Symbol page's own band builders (``structure_band``,
``volatility_band``, ``context_band``, ``signal_band``, ``flow_band``), so the
board and every other screen read a wall, a regime or an alert the same way.
The slow half is the ``trade:symbol_profile:<SYMBOL>`` view trade_svc publishes
from its store.

No paper book and no position is read, on either origin. Card titles are fixed
sentences chosen by the numbers; no model writes them.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as _dt
from zoneinfo import ZoneInfo

from pages import fmt
from pages import snapshot_tiles as _tiles
from pages import symbol as _symbol
from pages import symbol_facts as sf
from pages.fmt import num as _num
from shared import symbol_snapshot_config as _cfg
from shared.symbols import clean_symbol, display_symbol

_CT = ZoneInfo("America/Chicago")
# The board spells an absent figure out; the app's tables print a dash.
NO_READING = "No reading"

MATRIX = "options:matrix"
FUNNEL = "options:scan_funnel"
SCAN_DAY = "options:scan_day"
GEX_STATUS = "options:gex_status"
FLOW = "options:flow_alerts"
REGIME = "sentiment:regime"
BULLBEAR = "sentiment:bullbear"
QUOTES = "market:held_quotes"
PROFILE = "trade:symbol_profile"
LOGOS = "trade:symbol_logos"
TERRAIN = "options:gamma_terrain"

CASE_LINES = 3      # trade_svc/symbol_case.LINES: a card is laid out for three
CASE_NOTE = "a model's read, not advice"
MIXED = "Mixed"

_STAGE_STATE = {_symbol.LIVE: "live", _symbol.STOPPED: "stale",
                _symbol.AGE_UNKNOWN: "cold"}
_VOL_TITLE = {"high": "Volatility runs high", "low": "Volatility runs low",
              "mid": "Volatility in line", "na": "No volatility reading"}
_PERIOD_LABEL = {21: "1 month", 63: "3 months", 126: "6 months", 252: "1 year"}
# A credit spread keeps its strikes in ``short_strike`` / ``long_strike``; an
# iron condor adds ``call_short`` / ``call_long`` (shared/structures.py).
_STRIKE_KEYS = ("short_strike", "long_strike", "call_short", "call_long")


def profile_view(symbol) -> str:
    return f"{PROFILE}:{symbol}"


def terrain_view(symbol) -> str:
    return f"{TERRAIN}:{symbol}"


def views(symbol, *, public) -> tuple:
    """The views one board reads. The same names on both origins: none of them
    is a book, a dossier or the news feed, so the website needs no other set."""
    del public
    return (MATRIX, FUNNEL, SCAN_DAY, GEX_STATUS, FLOW, REGIME, BULLBEAR,
            QUOTES, profile_view(symbol), LOGOS, terrain_view(symbol))


def held(symbol, matrix, exclude) -> bool:
    return symbol in _cfg.held_from_matrix(matrix, exclude)


# ── formatting ──────────────────────────────────────────────────────────────

def _shown(formatter, v, **kw):
    """``formatter(v)``, or the board's :data:`NO_READING` for no figure."""
    return NO_READING if _num(v) is None else formatter(v, **kw)


def _dollars(v):
    return NO_READING if _num(v) is None else f"${fmt.price(v)}"


def _big_money(v, signed=False):
    """``$1.56T`` / ``$103.57B``: ``fmt.money_short`` with a trillions step."""
    f = _num(v)
    if f is None:
        return NO_READING
    if abs(f) >= 1e12:
        sign = "-" if f < 0 else ("+" if signed else "")
        return f"{sign}${fmt.ratio(abs(f) / 1e12)}T"
    return fmt.money_short(f, signed=signed)


def _tone(v):
    f = _num(v)
    return "flat" if not f else ("pos" if f > 0 else "neg")


def _signed_price(v):
    f = _num(v)
    return f"{'-' if f < 0 else '+'}{fmt.price(abs(f))}"


# ── the header ──────────────────────────────────────────────────────────────

def _held_quote(symbol, d):
    quotes = (d.get(QUOTES) or {}).get("quotes")
    q = quotes.get(symbol) if isinstance(quotes, dict) else None
    return q if isinstance(q, dict) and _num(q.get("last")) is not None else None


def _quote(symbol, d, facts):
    """``(last, change, change_pct)``: the held-quotes view, else the matrix."""
    q = _held_quote(symbol, d)
    if q is not None:
        return _num(q["last"]), _num(q.get("change")), _num(q.get("change_pct"))
    return facts.get("spot"), None, facts.get("day_pct")


def _has_logo(symbol, logos) -> bool:
    listed = logos.get("symbols") if isinstance(logos, dict) else None
    return isinstance(listed, list) and symbol in listed


def _header(symbol, profile, last, change, pct, logo=False, ext=("", "flat")):
    name, shown = profile.get("name"), display_symbol(symbol)
    if pct is None:
        change_text = ""
    elif change is None:
        change_text = fmt.pct(pct, signed=True)
    else:
        change_text = f"{_signed_price(change)} ({fmt.pct(pct, signed=True)})"
    low, high = _num(profile.get("low52")), _num(profile.get("high52"))
    range_pct = None
    if None not in (low, high, last) and high > low:
        range_pct = min(100.0, max(0.0, (last - low) / (high - low) * 100.0))
    return {
        "name": f"{name} ({shown})" if name else shown,
        "sector_line": " / ".join(x for x in (profile.get("sector"),
                                              profile.get("industry")) if x),
        "price": _dollars(last), "change": change_text, "tone": _tone(pct),
        "ext": ext[0], "ext_tone": ext[1],
        "low52": _dollars(low), "high52": _dollars(high), "range_pct": range_pct,
        "logo": bool(logo),
        "metrics": [
            {"label": "Market cap", "value": _big_money(profile.get("market_cap"))},
            {"label": "P/E (trailing)", "value": _shown(fmt.ratio, profile.get("pe"))},
            {"label": "EPS (trailing)", "value": _shown(fmt.money, profile.get("eps"))},
            {"label": "Beta", "value": _shown(fmt.ratio, profile.get("beta"))},
            {"label": "Short interest", "value": _shown(fmt.pct, profile.get("short_pct_float"))},
        ]}


# ── the stage ───────────────────────────────────────────────────────────────

def _stage_title(spot, flip, put_wall, call_wall):
    if spot is None or flip is None:
        return "No dealer levels"
    title = ("Price holds above the gamma flip" if spot >= flip
             else "Price sits below the gamma flip")
    gaps = []
    if call_wall is not None and call_wall >= spot:
        gaps.append((call_wall - spot, "under the call wall"))
    if put_wall is not None and put_wall <= spot:
        gaps.append((spot - put_wall, "above the put wall"))
    if gaps:
        gap, words = min(gaps)
        title += f", {_dollars(gap)} {words}"
    return title


def _stage_sub(band, spot, flip):
    parts = []
    if band["net_gex"] is not None:
        parts.append(f"Net gamma {band['net_gex_text']}")
    if spot is not None and flip:
        d = spot - flip
        sign = "-" if d < 0 else "+"
        parts.append(f"distance to flip {sign}${fmt.price(abs(d))} / "
                     f"{fmt.pct(d / flip * 100.0, signed=True)}")
    return ", ".join(parts)


def _strike_span(signal):
    """``(lowest, highest)`` strike a raw signal names, or ``None``."""
    found = [_num(signal.get(k)) for k in _STRIKE_KEYS]
    legs = signal.get("legs")
    for leg in legs if isinstance(legs, list) else []:
        if isinstance(leg, dict):
            found.append(_num(leg.get("strike")))
    found = [s for s in found if s is not None]
    return (min(found), max(found)) if found else None


def _signal_bars(symbol, day_env, today, limit):
    band = _symbol.signal_band(symbol, day_env, today)
    rows = band.get("rows") or []
    raw = {s.get("id"): s for s in sf.signals_for(symbol, day_env, today)
           if isinstance(s, dict)}
    ranked = sorted(rows, key=lambda r: -(_num(r.get("score")) or float("-inf")))
    bars = []
    for r in ranked:
        span = _strike_span(raw.get(r.get("id")) or {})
        if span is None:
            continue
        score = _num(r.get("score"))
        label = r.get("list") or "Signal"
        if score is not None:
            label += f", score {int(round(score))}"
        # The bar's own ends, so the words and the bar say the same thing; the
        # row's full strikes text is too long for the stage's margin.
        ends = fmt.strike(span[0]) if span[0] == span[1] else \
            f"{fmt.strike(span[0])}/{fmt.strike(span[1])}"
        bars.append({"label": label,
                     "value": " ".join(x for x in (r.get("what"), ends) if x),
                     "lo": span[0], "hi": span[1], "kind": "signal"})
        if len(bars) >= limit:
            break
    return bars


def _move_bars(spot, vol):
    bars = []
    for label, key in (("Expected move (day)", "em_day"),
                       ("Expected move (week)", "em_week")):
        em = _num(vol.get(key))
        if spot is None or em is None or em <= 0:
            continue
        bars.append({"label": label, "value": f"±${fmt.price(em)}",
                     "lo": spot - em, "hi": spot + em, "kind": "move"})
    return bars


def _stage_stamp(state, gex_status):
    if state != "stale":
        return ""
    last = _num((gex_status or {}).get("last_ts")) if isinstance(gex_status, dict) else None
    if last is None:
        return ""
    return f"Last reading {fmt.clock(_dt.datetime.fromtimestamp(last, _CT))}"


def _terrain(symbol, view, conf, local):
    """The stage's gamma terrain from options_svc's view, or ``None``: the
    grid as published, how far the page smooths it, and which scan it is
    from. The drawing checks the grid itself; here only the owner, the switch
    and the words are settled."""
    if not conf["enabled"] or not isinstance(view, dict) or view.get("symbol") != symbol:
        return None
    ts = _num(view.get("ts"))
    stamp = ""
    if ts is not None:
        made = _dt.datetime.fromtimestamp(ts, _CT)
        stamp = (f"Gamma terrain from the {fmt.clock(made)} scan"
                 if made.date() == local.date()
                 else f"Gamma terrain from {fmt.day(made.date())}, {fmt.clock(made)}")
    return {"lo": view.get("lo"), "hi": view.get("hi"), "rows": view.get("rows"),
            "smooth": conf["smooth_bins"], "smooth_rows": conf["smooth_rows"],
            "stamp": stamp}


def _context(symbol, d):
    c = _symbol.context_band(sf.context_facts(symbol, d.get(REGIME), d.get(BULLBEAR)))
    # The regime is the Desk's whole reading (word, arrow, tip, confidence):
    # the board prints its one line, as the Desk does.
    regime = c.get("regime")
    regime = regime.get("line") or regime.get("word") if isinstance(regime, dict) else None
    pairs = (("Regime", regime), ("Quadrant", c.get("quadrant_label")),
             ("Momentum rank", c.get("rank_text")))
    return [{"label": label, "value": str(value)} for label, value in pairs if value]


# ── the bull and bear case ──────────────────────────────────────────────────

def _lines(value):
    whole = (isinstance(value, list) and len(value) == CASE_LINES
             and all(isinstance(x, str) and x.strip() for x in value))
    return list(value) if whole else None


def _cases(case) -> dict:
    """``{"bull": card, "bear": card}`` from the stored case. The winning card
    is checked and carries the reason, the other is dimmed; a mixed case
    checks and dims neither and says so on both. A case that is not whole
    (trade_svc checks it before storing) is not shown at all."""
    empty = {"lines": [], "check": False, "dim": False, "why": "", "date": ""}
    case = case if isinstance(case, dict) else {}
    bull, bear = _lines(case.get("bull")), _lines(case.get("bear"))
    verdict = case.get("verdict")
    try:
        day = _dt.date.fromisoformat(str(case.get("day")))
    except ValueError:
        day = None
    if None in (bull, bear, day) or verdict not in ("bull", "bear", "mixed"):
        return {"bull": dict(empty), "bear": dict(empty)}
    reason = case.get("reason") if isinstance(case.get("reason"), str) else ""
    note = f"Case of {fmt.day(day)} · {CASE_NOTE}"
    out = {}
    for side, lines in (("bull", bull), ("bear", bear)):
        won = verdict == side
        why = reason if won else f"{MIXED}: {reason}" if verdict == "mixed" and reason else ""
        out[side] = {"lines": lines, "check": won,
                     "dim": verdict != "mixed" and not won, "why": why,
                     "date": note}
    return out


# ── the bottom-left card ────────────────────────────────────────────────────

def _latest(rows, field):
    """The newest filed value of ``field``: a trailing row often lacks one the
    last full year has."""
    for row in reversed(rows):
        if _num(row.get(field)) is not None:
            return row[field]
    return None


def eps_line(profile):
    """The last report against its estimate, then the record when the profile
    carries one: ``0.33 vs 0.32 · beat 3 of 4``. A record of fewer than two
    quarters says nothing the first half does not."""
    actual, estimate = _num(profile.get("eps_actual")), _num(profile.get("eps_estimate"))
    if None in (actual, estimate):
        return NO_READING
    text = f"{fmt.ratio(actual)} vs {fmt.ratio(estimate)}"
    beats, quarters = profile.get("eps_beats"), profile.get("eps_quarters")
    if (isinstance(beats, int) and isinstance(quarters, int)
            and not isinstance(beats, bool) and not isinstance(quarters, bool)
            and quarters >= 2 and 0 <= beats <= quarters):
        text += f" · beat {beats} of {quarters}"
    return text


def _revenue_card(profile, rows, years):
    shown = [r for r in rows if _num(r.get("revenue")) is not None]
    trailing = [r for r in shown if r.get("period") == "TTM"]
    shown = [r for r in shown if r.get("period") != "TTM"][-years:] + trailing
    if not shown:
        return None
    bars = [{"label": str(r["period"]), "value": _shown(fmt.ratio, r["revenue"] / 1e9),
             "amount": r["revenue"], "current": r is shown[-1]} for r in shown]
    cash, debt = _latest(rows, "cash"), _latest(rows, "debt")
    out = [
        {"label": "Net income", "value": _big_money(_latest(rows, "net_income")), "tone": ""},
        {"label": "Free cash flow", "value": _big_money(_latest(rows, "fcf")), "tone": ""},
        {"label": "Gross margin", "value": _shown(fmt.pct, profile.get("gross_margin")), "tone": ""},
        {"label": "Operating margin", "value": _shown(fmt.pct, profile.get("operating_margin")), "tone": ""},
        {"label": "Cash", "value": _big_money(cash), "tone": ""},
        {"label": "Debt", "value": _big_money(debt), "tone": "neg" if _num(debt) else ""},
    ]
    if _num(cash) is not None and _num(debt) is not None:
        net = cash - debt
        out.append({"label": "Net cash surplus", "value": _big_money(net, signed=True),
                    "tone": "pos"} if net >= 0 else
                   {"label": "Net debt", "value": _big_money(-net), "tone": "neg"})
    out.append({"label": "EPS vs estimate", "tone": "", "value": eps_line(profile)})
    return {"kind": "revenue",
            "title": f"Revenue reaches {_big_money(shown[-1]['revenue'])}",
            "sub": "$ billions, annual and trailing twelve months",
            "bars": bars, "rows": out}


def _performance_card(rows):
    bars = [{"label": _PERIOD_LABEL.get(r.get("days"), f"{r.get('days')} days"),
             "value": _shown(fmt.pct, r["pct"], signed=True), "amount": r["pct"],
             "current": False}
            for r in rows if isinstance(r, dict) and _num(r.get("pct")) is not None]
    if not bars:
        return None
    return {"kind": "performance", "title": "Price performance",
            "sub": "Percent change over each period", "bars": bars, "rows": []}


def _left(view, years):
    profile = view.get("profile") or {}
    card = None
    if profile.get("kind") == "stock":
        card = _revenue_card(profile, view.get("financials") or [], years)
    elif profile.get("kind"):
        card = _performance_card(view.get("performance") or [])
    return card or {"kind": "none", "title": "No figures stored", "sub": "",
                    "bars": [], "rows": []}


# ── volatility ──────────────────────────────────────────────────────────────

def _bar_pct(v):
    f = _num(v)
    return None if f is None else min(100.0, max(0.0, f))


def _vol(facts, vol):
    iv, hv = _num(facts.get("current_iv")), _num(facts.get("hv_current"))
    ratio = sf.iv_vs_hv(iv, hv)
    return {
        "title": _VOL_TITLE[ratio["band"]],
        "sub": ("" if ratio["ratio"] is None
                else f"IV vs HV: {fmt.ratio(ratio['ratio'])}x"),
        "rank": vol.get("iv_rank"),
        "bars": [
            {"label": "Implied volatility (IV)", "value": _shown(fmt.ratio, iv),
             "pct": _bar_pct(iv), "tone": "warm"},
            {"label": "Historical volatility (HV)", "value": _shown(fmt.ratio, hv),
             "pct": _bar_pct(hv), "tone": "cool"},
            # The true one-year rank is not on a view this page may read yet.
            {"label": "IV rank (1-year)", "value": NO_READING, "pct": None,
             "tone": "warm"},
        ]}


# ── flow ────────────────────────────────────────────────────────────────────

def _expiry_short(value):
    try:
        return fmt.day(_dt.date.fromisoformat(str(value)[:10]))
    except (TypeError, ValueError):
        return ""


def _flow_row(r):
    side = r.get("side")
    strike = _num(r.get("strike"))
    if strike is not None and side in ("Call", "Put"):
        what = f"{fmt.strike(strike)} {'calls' if side == 'Call' else 'puts'}"
    else:
        what = side or ""
    return {"kind": r.get("kind") or "", "what": what,
            "tone": {"Call": "pos", "Put": "neg"}.get(side, ""),
            "when": _expiry_short(r.get("expiry")),
            "premium": ("" if _num(r.get("premium")) is None
                        else fmt.money_short(r["premium"]))}


def _flow(symbol, d, row, facts, today, limit):
    alerts = sf.alerts_for(symbol, d.get(FLOW))
    calls = sum(1 for r in alerts if r.get("side") == "Call")
    puts = sum(1 for r in alerts if r.get("side") == "Put")
    if not alerts:
        title = "No flow alerts today"
    elif calls > puts:
        title = "Calls lead the flow"
    elif puts > calls:
        title = "Puts lead the flow"
    else:
        title = "Flow is balanced"
    call_prem, put_prem = _num(row.get("call_prem")), _num(row.get("put_prem"))
    big, tone, sub = "", "flat", ""
    if call_prem is not None and put_prem is not None:
        net = call_prem - put_prem
        big, tone = fmt.money_short(net, signed=True), _tone(net)
        sub = "Calls net premium" if net >= 0 else "Puts net premium"
    chip = ""
    if facts.get("earnings_date") or facts.get("earnings_status"):
        chip = _symbol.earnings_line(facts.get("earnings_date"),
                                     facts.get("earnings_status"), today)
    return {"title": title, "big": big, "tone": tone, "sub": sub,
            "calls": calls, "puts": puts,
            "rows": [_flow_row(r) for r in alerts[:limit]], "chip": chip}


# ── the board ───────────────────────────────────────────────────────────────

def board(symbol, d, *, public, now) -> dict:
    """The whole board for ``symbol``. ``d`` maps a view name (``views``) to
    its payload, or ``None`` for a view that is not published. ``now`` is an
    aware datetime. A symbol the app does not hold gets ``not_covered`` and
    nothing else: no per-symbol view is consulted for it."""
    del public   # the flow filter gates on the process (``flow._hiding``)
    conf = _cfg.config()
    sym = clean_symbol(symbol)
    matrix = d.get(MATRIX)
    if sym is not None and not isinstance(matrix, dict):
        # No matrix: nothing says whether the symbol is held. "Not covered"
        # would be a claim the page cannot make.
        return {"state": "cold", "symbol": sym, "display": display_symbol(sym)}
    if sym is None or not held(sym, matrix, conf["scope"]["exclude"]):
        return {"state": "not_covered", "symbol": sym or "",
                "display": display_symbol(sym) if sym else ""}
    local = now.astimezone(_CT)
    today = local.date().isoformat()
    facts = sf.cached_facts(sym, matrix, d.get(FUNNEL))
    row = sf._matrix_row(sym, matrix) or {}
    facts["atm_iv"] = _num(row.get("atm_iv"))
    last, change, pct = _quote(sym, d, facts)
    facts["spot"] = last
    view = d.get(profile_view(sym)) if isinstance(d.get(profile_view(sym)), dict) else {}
    profile = view.get("profile") or {}

    freshness = _symbol.gex_freshness(d.get(GEX_STATUS))
    band = _symbol.structure_band(facts, freshness=freshness)
    vol = _symbol.volatility_band(facts)
    state = _STAGE_STATE[freshness]
    levels = {"put_wall": band["put_wall"], "flip": band["flip"],
              "spot": last, "call_wall": band["call_wall"]}
    stage = {
        "title": _stage_title(last, band["flip"], band["put_wall"], band["call_wall"]),
        "sub": _stage_sub(band, last, band["flip"]),
        "state": state, "stamp": _stage_stamp(state, d.get(GEX_STATUS)),
        "levels": levels,
        "bars": _move_bars(last, vol) + _signal_bars(
            sym, d.get(SCAN_DAY), today, conf["board"]["signals_shown"]),
        "context": _context(sym, d),
        "terrain": _terrain(sym, d.get(terrain_view(sym)), conf["terrain"], local)}
    return {
        "state": "ok", "symbol": sym, "display": display_symbol(sym),
        "as_of": f"As of {fmt.clock(local, seconds=True, zone=True)}",
        "header": _header(sym, profile, last, change, pct,
                          logo=_has_logo(sym, d.get(LOGOS)),
                          ext=_tiles.ext_move(_held_quote(sym, d))),
        "stage": stage,
        "left": _left(view, conf["board"]["revenue_years"]),
        "vol": _vol(facts, vol),
        "flow": _flow(sym, d, row, facts, today, conf["board"]["alerts_shown"]),
        **_cases(view.get("case")),
    }
