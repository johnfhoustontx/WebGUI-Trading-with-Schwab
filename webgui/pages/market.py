"""Market Dashboard page (/market) — Tier-1, engine-free. Macro Board redesign.

Reads cache:market:dashboard (published by market_svc) and renders the "Macro
Board": ~90 quote tiles in accent-ruled category frames under a control bar
(breadth meter / new highs and lows / skin toggle). Repaints IN PLACE on the ~2 s version bump; only
tiles whose displayed value actually changed flash (ignition bar + price
flare). Two skins — A (Instrument, default) and B (Heat Lattice) — toggled by a
segmented control and persisted in app_settings.

Design principle: spend the intensity budget only on tiles that changed. The
flat majority stays recessed; colour/glow/motion are reserved for movers.

**On the page kit since 2026-09-19** (the consistency standard,
``docs/plans/2026-09-19-app-ui-consistency-design.md``): the header line carries
the name and the Updated stamp, the breadth meter and the skin toggle sit in a
control bar, and the page wears the app surface, face and text ladder like every
other screen. Two claims went with the page's own top rail — a static
"STREAMING" pill the page could not back, and a session clock that rendered
naive machine-local ``%H:%M:%S``, the only clock in the app that was neither
Central nor a data stamp. The header stamp says the true thing instead.

⚠ **THE WRAPPER CLASSES ARE NOT CHROME.** Every rule in ``theme.MACRO_CSS`` is
scoped under ``.macro-board`` / ``.macro-a|b``, so the ignition bar, the price
flare, the magnitude wash, the heat fill and the lattice bloom ALL hang off
them. They ride the kit's page column; dropping them as surface would kill
every data effect at once.

Tailwind-first per house rules: layout / spacing / colour tokens are Tailwind
classes; the ONE ``ui.add_css`` block (``theme.MACRO_CSS``) now carries the data
effects only — the flash keyframes, the per-tile custom-prop wash and heat fill,
and the lattice's legibility ramp.

IMPORTANT — colour semantics: direction (up/down/flat) keys on the service's
``color_state``, NOT the raw sign of %change. This board is polarity-aware (VIX
up = risk-off = red, TLT up = red, …), which the prototype's naïve pct-sign
colouring would break. Wash MAGNITUDE still scales with |%change|.
"""
import screen_names
import asyncio
import datetime as _dt
from zoneinfo import ZoneInfo

import app_settings
import bus_client
import shell as _shell  # the seam: is_public(), never ``import main``
from nicegui import run, ui
from pages import fmt
from pages import market_chart
from pages import ui_kit as kit
from pages.options import theme
from pages.options.theme import (
    MACRO_COLORS as _MC,
    MACRO_CSS,
    MACRO_TOKENS as _T,
)
from pages.ui_guard import guard, guard_async
from shared import market_calendar as _mc
from pages import copy as _copy  # the ONE copy (pages/copy.py)

VIEW = "market:dashboard"
# Each fund's top holdings, quoted (market_svc/holdings.py). A tile whose
# display symbol is a key of this view's ``funds`` gets the holdings card on
# hover; every other tile keeps its one-line description.
HOLDINGS_VIEW = "market:holdings"
# New highs / lows across US-listed stocks (market_svc/new_highs.py), drawn in
# the control bar beside the breadth meter.
NEW_HIGHS_VIEW = "market:new_highs"
# The stocks behind each of those counts, by sector: read only when a count is
# hovered (hundreds of KB on a broad day; the 2 s poll never reads it).
NEW_HIGHS_DETAIL_VIEW = "market:new_highs_detail"
_CT = ZoneInfo("America/Chicago")

_P = theme.THEME["palette"]
# Surface, text and borders are the APP's now. What stays is every colour that
# encodes a value — the polarity hues, the magnitude wash, the heat fill, the
# category accents; what goes is every grey that drew this page's own ground,
# because a ground, a text step and a border are surface wherever they live.
_FRAME_BG = f"bg-[{_P['input_bg']}]"          # a category frame, above the page
_FRAME_EDGE = f"border-[{_P['card_border']}]"
_TILE_BG = f"bg-[{_P['card_bg']}]"            # a card on that frame
_PRICE_TXT = f"text-[{_P['title']}]"          # ⚠ @keyframes mbpx ends here
_SYM_TXT = f"text-[{_P['muted']}]"
_FAINT_TXT = f"text-[{_P['icon']}]"           # the faintest step of the ladder

# category → left-accent hex (from the reference prototype's G array, keyed by
# the REAL market_svc category names). Pure presentation; cyan fallback.
_ACCENT = {
    "Sectors": "#22D3EE",
    "Broad Market": "#3D7BFF",
    "Top 10": "#00E5A0",
    "Industries": "#C86BFF",
    "Countries": "#35E0FF",
    "Index Futures": "#A9C3E8",
    "Cash Index ETF": "#A9C3E8",
    "Commodities": "#FFB627",
    "Market Internals / Breadth": "#35E0FF",
    "Volatility": "#FFB627",
    "Options Sentiment": "#C86BFF",
    "Currency": "#FF7A3D",
    "Fixed Income / Credit": "#6E82A3",
    "Crypto / Alternatives": "#FF3DCB",
}


def accent_of(cat):
    return _ACCENT.get(cat, _MC["cyan"])


# color_state → direction. Preserves the board's semantic polarity (a red VIX on
# an up move is risk_off_* → "dn"), unlike a raw pct-sign read.
_DIR = {
    "risk_on_strong": "up", "risk_on_mild": "up",
    "risk_off_strong": "dn", "risk_off_mild": "dn",
    "flat": "flat", "no_data": "flat",
}
_RGB = {"up": "0,229,160", "dn": "255,77,109"}
_HEAT_FLAT = "rgba(20,30,48,0.55)"
_BUCKETS = 6  # magnitude quantisation levels (0..5) → a finite class palette


def tile_direction(t):
    """up / dn / flat from the service's polarity-aware color_state."""
    return _DIR.get(t.get("color_state"), "flat")


def _tile_pct(t):
    """The tile's %-change (avg for the basket), or None (value-only / external)."""
    v = t.get("avg_pct") if t.get("basket") else t.get("change_pct")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def tile_magnitude(t):
    """0..1 heat magnitude = |%change| / saturation-ceiling, capped. Tiles with no
    numeric %change (internals, put/call, net-prem) fall back to the color_state
    intensity tier so a 'strong' still reads hotter than a 'mild'."""
    pct = _tile_pct(t)
    if pct is not None:
        return min(abs(pct) / _MC["sat_ceiling"], 1.0)
    st = t.get("color_state") or ""
    if st.endswith("strong"):
        return 1.0
    if st.endswith("mild"):
        return 0.5
    return 0.0


def _bucket(mag):
    return max(0, min(_BUCKETS - 1, int(round(mag * (_BUCKETS - 1)))))


def dir_color_class(direction):
    """`[--c:#hex]` — the direction colour the ignition bar + price flare use."""
    hexs = {"up": _MC["up"], "dn": _MC["dn"], "flat": _MC["flat"]}
    return f"[--c:{hexs.get(direction, _MC['flat'])}]"


def wash_class(direction, mag):
    """Skin-A magnitude wash `[--wash:rgba(...)]` (alpha 0.03 + m·0.11), or
    transparent for flat. Quantised to a finite palette (Tailwind-first)."""
    if direction == "flat" or mag <= 0:
        return "[--wash:transparent]"
    b = _bucket(mag)
    alpha = round(0.03 + (b / (_BUCKETS - 1)) * 0.11, 3)
    return f"[--wash:rgba({_RGB[direction]},{alpha})]"


def heat_class(direction, mag):
    """Skin-B heat fill `[--heat:rgba(...)]` (alpha 0.06 + m·0.30); a dim slate
    for flat. Quantised to a finite palette."""
    if direction == "flat" or mag <= 0:
        return f"[--heat:{_HEAT_FLAT}]"
    b = _bucket(mag)
    alpha = round(0.06 + (b / (_BUCKETS - 1)) * 0.30, 3)
    return f"[--heat:rgba({_RGB[direction]},{alpha})]"


def border_class(direction):
    # up / dn are the polarity tints and are DATA; ``flat`` is the absence of a
    # move, so it takes the app's card border rather than a grey of this page's.
    return {
        "up": "border-[rgba(0,229,160,0.26)]",
        "dn": "border-[rgba(255,77,109,0.26)]",
        "flat": f"border-[{_P['card_border']}]",
    }[direction]


def change_text_class(direction):
    return {"up": _T["MB_UP"], "dn": _T["MB_DN"], "flat": _T["MB_FLAT"]}[direction]


def _fmt(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def _net_prem_sub(net_m):
    """Compact net-$ subline: '+$2.98B' / '-$540.00M' from net_m (in $M)."""
    try:
        m = float(net_m)
    except (TypeError, ValueError):
        return ""
    sign = "+" if m >= 0 else "-"
    a = abs(m)
    return f"{sign}${a / 1000:.2f}B" if a >= 1000 else f"{sign}${a:.2f}M"


def _skew_word(pct):
    """Signed skew % -> 'Call 31.00%' / 'Put 22.00%' / 'Even' / '—'."""
    if pct is None:
        return "—"
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return "—"
    if abs(p) < 1:
        return "Even"
    return f"Call {p:.2f}%" if p > 0 else f"Put {abs(p):.2f}%"


def tile_text(t):
    """The tile's price + change strings: {last, change}."""
    if t.get("net_prem"):
        pct = t.get("skew_pct")
        if pct is None:
            return {"last": "—", "change": ""}
        return {"last": _skew_word(pct), "change": _net_prem_sub(t.get("net_m"))}
    if t.get("basket"):
        try:
            head = f"{float(t.get('avg_pct')):+.2f}%"
        except (TypeError, ValueError):
            head = "—"
        return {"last": head, "change": t.get("breadth_text", "")}
    if t.get("last") is None:
        return {"last": "—", "change": ""}
    if t.get("value_only"):
        return {"last": _fmt(t["last"], 0), "change": ""}
    last = _fmt(t["last"])
    pct = t.get("change_pct")
    chg = t.get("change")
    parts = []
    if chg is not None:
        parts.append(f"{'+' if chg >= 0 else ''}{_fmt(chg)}")
    if pct is not None:
        parts.append(f"{'+' if pct >= 0 else ''}{_fmt(pct)}%")
    return {"last": last, "change": "  ".join(parts)}


def tile_heading(t):
    """The tile's top line: its name where the service sent one (a sector reads
    "Energy"), else its symbol. ``display`` stays the tile's identity."""
    return str(t.get("label") or t.get("display") or "")


_DESC_MAX = 22


def descriptor_line(t):
    """The tile's third line: the option-skew where a tile has it (SPX/NDX/broad
    ETFs / Top-10 / BIG10), the symbol where the tile is headed by a name (the
    sectors), else the symbol's description (uppercased, truncated).
    Preserves the skew line the spec requires while giving every other tile a
    glanceable descriptor."""
    if "prem_skew_pct" in t:
        return _skew_word(t.get("prem_skew_pct"))
    if t.get("label"):
        # The tile's top line is its name, so this line keeps the symbol.
        return str(t.get("display") or "")
    d = (t.get("description") or "").strip().upper()
    if len(d) <= _DESC_MAX:
        return d
    return d[:_DESC_MAX - 1] + "…"


def order_class(i):
    """Tailwind flex `order-N` mirroring the payload rank (leaderboard frames)."""
    n = i + 1
    return f"order-{n}" if n <= 12 else f"order-[{n}]"


def tile_signature(t):
    """A comparable value for change detection — the displayed price+change. A
    repaint with an identical signature must NOT flash (else every tile strobes
    every 2 s and the signal is worthless)."""
    tx = tile_text(t)
    return (tx["last"], tx["change"])


# The frames the rail's advance/decline reads (2026-08-19). The meter is a
# breadth read on the EQUITY tape, so it counts only the four stock frames.
# Counting the whole board made it meaningless: a bid VIX, a stronger dollar and
# a rallying Treasury are all "declines" by the board's risk polarity, so a
# genuine risk-off session showed the macro hedges cancelling the equity selling
# out and the meter sat near even on exactly the days it should read hardest.
# Names must match ``market_svc.symbols.CATEGORY_ORDER`` — a test pins that.
BREADTH_CATEGORIES = (
    "Broad Market", "Top 10", "Sectors", "Industries")


def breadth_counts(payload):
    """(advancing, declining) across the equity frames, by direction.

    Composite BASKET tiles (BIG10) are skipped: a basket is the average of the
    ten constituents sitting beside it in the same frame, so counting it too
    would double-count the mega-caps.
    """
    up = dn = 0
    for cat in payload.get("categories", []):
        if cat.get("category") not in BREADTH_CATEGORIES:
            continue
        for t in cat.get("tiles", []):
            if t.get("basket"):
                continue
            d = tile_direction(t)
            if d == "up":
                up += 1
            elif d == "dn":
                dn += 1
    return up, dn


# ── new highs / new lows (2026-11-27) ───────────────────────────────────────
# How many US-listed stocks made a new 52 / 13 / 4-week high and low TODAY, from
# TradingView's screener (services/market_svc/new_highs.py). Unlike the meter
# beside it this counts the whole market (~3,400 stocks at $5 and up), not the
# board's tiles. Two lines, the operator's layout: new highs, then new lows.
_NH_WINDOWS = (("52w", "52 wk"), ("13w", "13 wk"), ("4w", "4 wk"))
_NH_LINES = (("highs", "New highs"), ("lows", "New lows"))
_NH_TITLE = "All Stocks"
_NH_EXCHANGE_NAMES = {"AMEX": "NYSE American"}
from pages.fmt import NO_READING as _DASH  # the one missing mark (audit UI-08)  # noqa: E402


def new_highs_visible(view, public) -> bool:
    """Whether the group is drawn: a published, switched-on view in today's
    shape, and on the public process only while the operator's ``[public]
    show`` is on. A view from before the made-today rule (``rows``, no
    ``counts``) is not drawn: its numbers meant "at a high", not "made one"."""
    if not isinstance(view, dict) or view.get("enabled") is False:
        return False
    if not isinstance(view.get("counts"), dict):
        return False
    return not (public and view.get("public") is False)


def _nh_count(counts, window, side) -> str:
    n = ((counts or {}).get(window) or {}).get(side)
    return str(n) if isinstance(n, int) and not isinstance(n, bool) else _DASH


def _nh_price(price) -> str:
    """How the hover names the price floor: "priced $5 and up", or "of any
    price" with no floor."""
    f = fmt.num(price)
    if f is None or f <= 0:
        return "of any price"
    if f == int(f):
        return f"priced ${int(f)} and up"
    return f"priced {fmt.money(price)} and up"


def _nh_exchanges(names) -> str:
    shown = [_NH_EXCHANGE_NAMES.get(n, n) for n in names or []]
    if len(shown) < 2:
        return "".join(shown)
    return ", ".join(shown[:-1]) + " and " + shown[-1]


# ── behind a count: its sectors on hover, a sector's stocks on a click ───────
_NH_SIDE_WORDS = {"highs": "new highs", "lows": "new lows"}
_NH_LEVEL = {"highs": "Day high", "lows": "Day low"}
# Seconds the popup waits after the pointer leaves a count, so it can travel
# onto the popup without the popup closing under it.
_NH_LEAVE_SEC = 0.35
# The popup groups by GICS sector; Industry says where in it each stock sits.
_NH_STOCK_COLUMNS = (("symbol", "Symbol"), ("name", "Company"), ("industry", "Industry"),
                     ("price", "Price"), ("change_pct", "Change %"), ("level", ""))
_NH_STOCK_NUMBERS = ("price", "change_pct", "level")


def _nh_list(detail, window, side):
    if not isinstance(detail, dict) or detail.get("enabled") is False:
        return None
    one = ((detail.get("lists") or {}).get(window) or {}).get(side)
    return one if isinstance(one, dict) else None


def _nh_whole(n) -> str:
    return f"{n:,}" if isinstance(n, int) and not isinstance(n, bool) else _DASH


def new_highs_sectors(detail, view, window, side):
    """The popup for one count: its ``title``, the ``total``, ``rows`` of
    ``(sector, count)`` most first, and a ``note`` when the list was cut short
    of the total. None when there are no lists for it, or they are not from the
    session the counts on the board are from."""
    one = _nh_list(detail, window, side)
    if one is None or not isinstance(view, dict) \
            or detail.get("session") != view.get("session"):
        return None
    total, listed = one.get("total"), one.get("listed")
    rows = [(str(g.get("sector") or ""), _nh_whole(g.get("count")))
            for g in one.get("sectors") or [] if isinstance(g, dict)]
    note = ""
    if isinstance(total, int) and isinstance(listed, int) and listed < total:
        note = f"Sectors of the first {listed:,} of {total:,}."
    label = dict(_NH_WINDOWS)[window]
    return {"title": f"{label} {_NH_SIDE_WORDS[side]}".upper(),
            "total": _nh_whole(total), "rows": rows, "note": note}


def new_highs_stocks(detail, window, side, sector):
    """The window for one sector of one count: its ``title``, the table
    ``rows`` (as the service sorted them: highs the biggest gain first, lows
    the biggest fall) and the ``level_label`` of the day's high or low column.
    None for a sector the list does not have."""
    one = _nh_list(detail, window, side)
    for g in (one or {}).get("sectors") or []:
        if not isinstance(g, dict) or g.get("sector") != sector:
            continue
        rows = [{"id": st.get("symbol"), "symbol": st.get("symbol"),
                 "name": st.get("name"), "industry": st.get("industry") or "",
                 "price": st.get("price"),
                 "change_pct": st.get("change_pct"), "level": st.get("level")}
                for st in g.get("stocks") or [] if isinstance(st, dict)]
        label = dict(_NH_WINDOWS)[window]
        return {"title": f"{sector}: {label} {_NH_SIDE_WORDS[side]} "
                         f"({_nh_whole(g.get('count'))})",
                "rows": rows, "level_label": _NH_LEVEL[side]}
    return None


def _nh_aged(view, ts, now):
    """The confirmed time of the counts (Central) when they are older than the
    view's ``stale_after_sec`` in the regular session, else None. Outside the
    session nothing refreshes, so age there says nothing."""
    limit = view.get("stale_after_sec")
    if not isinstance(limit, int) or limit <= 0 or not ts or now is None:
        return None
    try:
        when = _dt.datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    now_ct, d = now.astimezone(_CT), now.astimezone(_CT).date()
    if not (_mc.is_trading_day(d)
            and _mc.regular_open_on(d) <= now_ct < _mc.session_close_on(d)):
        return None
    return when.astimezone(_CT) if (now - when).total_seconds() > limit else None


def new_highs_cells(view, today, ts=None, now=None) -> dict:
    """The group's strings: its ``title``, ``rows`` as ``(label, [count] * 3)``
    (new highs, then new lows), the window ``labels``, the ``hover`` text, and
    ``stale`` with its
    ``stale_label``: AS OF THE CLOSE when the counts are from another session,
    AS OF <time> CT when, in the session, they are older than the view's
    ``stale_after_sec`` (``ts`` is the view's confirmed stamp). A count the view
    lacks is a dash, never 0."""
    counts = view.get("counts") or {}
    rows = [(label, [_nh_count(counts, w, side) for w, _ in _NH_WINDOWS])
            for side, label in _NH_LINES]
    universe = view.get("universe")
    count = f"{universe:,} " if isinstance(universe, int) and universe > 0 else ""
    hover = ("New highs: stocks whose high today rose above their highest high of "
             "the previous 52, 13 or 4 weeks. New lows: stocks whose low today fell "
             f"below their lowest low. Across {count}"
             f"{_nh_exchanges(view.get('exchanges'))} stocks "
             f"{_nh_price(view.get('min_price'))}, from TradingView's screener; a "
             "stock that has not traded today is not counted. 13 wk is 3 months "
             "and 4 wk is 1 month.")
    delay = view.get("delay_min")
    if isinstance(delay, int) and not isinstance(delay, bool) and delay > 0:
        hover += (f" TradingView's figures run {delay} minutes behind the market, so "
                  f"today's counts start {delay} minutes after the open.")
    if view.get("session") != today:
        stale_label = "AS OF THE CLOSE"
    else:
        aged = _nh_aged(view, ts, now)
        stale_label = ("AS OF " + fmt.clock(aged, zone=True)
                       if aged else "")
    return {"title": _NH_TITLE, "rows": rows,
            "labels": [label for _, label in _NH_WINDOWS],
            "stale": bool(stale_label), "stale_label": stale_label, "hover": hover}


# ── the ETF hover card ──────────────────────────────────────────────────────
def fund_card(holdings, display):
    """The card for one tile from the holdings view, or None for a tile that has
    none (not a fund, the view switched off, or not yet published)."""
    if not isinstance(holdings, dict) or holdings.get("enabled") is False:
        return None
    funds = holdings.get("funds")
    card = funds.get(display) if isinstance(funds, dict) else None
    return card if isinstance(card, dict) else None


def card_shape(holdings):
    """{display: (symbols…)}: what the built cards are made of. When it changes,
    the cards are rebuilt; when only prices move, they are repainted in place."""
    if not isinstance(holdings, dict) or holdings.get("enabled") is False:
        return {}
    funds = holdings.get("funds")
    if not isinstance(funds, dict):
        return {}
    return {d: tuple(r.get("symbol", "") for r in (c.get("rows") or []))
            for d, c in funds.items() if isinstance(c, dict)}


def holding_direction(row):
    """up / dn / flat by the holding's own move: a stock has no inverted polarity."""
    p = fmt.num(row.get("change_pct"))
    if p is None or p == 0:
        return "flat"
    return "up" if p > 0 else "dn"


def holding_text(row):
    """One card row's strings: {symbol, name, last, change}. A stale row (its US
    line has not traded for days) shows the date it last traded, not a move; one
    with no trade on record says so."""
    change = fmt.pct(row.get("change_pct"), signed=True)
    if row.get("stale"):
        try:
            change = "last " + fmt.day(_dt.date.fromisoformat(str(row.get("traded"))))
        except ValueError:
            change = "no trades"
    return {"symbol": str(row.get("symbol") or ""),
            "name": str(row.get("name") or ""),
            "last": fmt.price(row.get("last")),
            "change": change}


def card_footer(holdings):
    """'Holdings as of 2026-11-12 · prices 10:42 CT'. The lists are kept by hand,
    so the date they were checked is part of the reading."""
    if not isinstance(holdings, dict):
        return ""
    parts = []
    if holdings.get("as_of"):
        parts.append(f"Holdings as of {holdings['as_of']}")
    ts = fmt.num(holdings.get("ts"))
    if ts:
        parts.append("prices " + fmt.clock(_dt.datetime.fromtimestamp(ts, _CT), zone=True))
    return " · ".join(parts)


def _reactive_classes(t):
    """Every value-driven class a tile swaps on update, as a dict keyed by role
    (so each can be diffed + removed/added individually — no stacking)."""
    d = tile_direction(t)
    mag = tile_magnitude(t)
    return {
        "cvar": dir_color_class(d),
        "wash": wash_class(d, mag),
        "heat": heat_class(d, mag),
        "border": border_class(d),
        "chtext": change_text_class(d),
        "opacity": "opacity-[.62]" if d == "flat" else "opacity-100",
    }


def render():
    ui.add_css(MACRO_CSS)

    skin = "B" if str(app_settings.get("macro_skin") or "A").upper() == "B" else "A"
    state = {"version": None, "built": False, "tiles": {}, "skin": skin,
             "payload": None, "holdings": None, "h_version": None,
             "cards": {}, "card_shape": {}, "new_highs": None, "nh_version": None, "nh_ts": None,
             # The tile popups (_build_popup): their handles, the open/close
             # rules, and the payload's chart settings read at hover time.
             "popups": {}, "popup_state": market_chart.PopupState(),
             "chart": market_chart.chart_settings(None)}

    # ── frame ────────────────────────────────────────────────────────────────
    # ⚠ ``macro-board`` and the skin class ride the KIT's page column. They are
    # not this page's surface: every rule in MACRO_CSS is scoped under them, so
    # the ignition bar, the price flare, the magnitude wash, the heat fill and
    # the lattice bloom all hang off these two class names.
    wrap = kit.page().classes(f"macro-board macro-{skin.lower()} pb-16")

    # ── control-bar typography (2026-08-16) ─────────────────────────────────
    # ONE label style and ONE value style. It previously ran five near-identical
    # sizes (9 / 9.5 / 10 / 10.5 / 14px) across four different tracking values,
    # which reads as inconsistent even though the family is one.
    #
    # ``leading-none`` on both is what makes the alignment work: with default
    # line-heights a 9.5px caption and a 15px number sit in boxes of different
    # heights, so their baselines cannot line up.
    #
    # ``tabular-nums`` is what aligns the digits, and it is a numeric variant of
    # whatever face is in use — so the counts stay aligned on the app font.
    _LBL = (f"{_FAINT_TXT} text-[10px] tracking-[.18em] leading-none "
            "whitespace-nowrap")
    _VAL = "text-[15px] leading-none tabular-nums"

    with wrap:
        kit.tour_mark(kit.header(screen_names.name("/market"), view=VIEW, stale=True).row,
                      "macro-header")
        # !py-2: the bar holds three short lines, so the card's own padding
        # made the frame mostly empty space.
        with kit.control_bar().classes("!py-2"):
            # Every row in the bar is the same fixed height, so the breadth
            # meter's two lines sit level with the new highs / lows' two rows.
            _NH_CELL = "h-[15px] flex items-center"
            _NH_HEAD = "h-[10px] flex items-center"
            # breadth meter — two lines, ADVANCING and DECLINING, each with its
            # count; an empty header line keeps them level with the counts' rows.
            # pb-[8px]: the counts beside it keep 8 px under their rows for a
            # narrow screen's scrollbar, and the bar aligns its items to the end.
            with kit.tour_mark(ui.column().classes("gap-[7px] min-w-[150px] pb-[8px]"),
                               "macro-breadth"):
                # The scope is not visible in the numbers, so it is on hover:
                # the meter reads the equity frames only (see BREADTH_CATEGORIES).
                ui.tooltip("Advancing / declining across the equity frames: "
                           + ", ".join(BREADTH_CATEGORIES))
                ui.element("div").classes(_NH_HEAD)
                with ui.row().classes(f"justify-between w-full gap-6 flex-nowrap {_NH_CELL}"):
                    ui.label("ADVANCING").classes(_LBL)
                    bup_lbl = ui.label("0").classes(f"{_VAL} {_T['MB_UP']}")
                with ui.row().classes(f"justify-between w-full gap-6 flex-nowrap {_NH_CELL}"):
                    ui.label("DECLINING").classes(_LBL)
                    bdn_lbl = ui.label("0").classes(f"{_VAL} {_T['MB_DN']}")
            # new highs / lows — the title over the line names, then a column
            # per window: its name over the new highs, over the new lows.
            # ⚠ flex-nowrap: wrapped, a window column lands under the line names
            # with nothing to say which line its numbers are. A narrow screen
            # scrolls the group sideways instead (measured at 375 px wide).
            nh_box = kit.tour_mark(ui.row().classes(
                "gap-x-4 items-start flex-nowrap overflow-x-auto overflow-y-hidden "
                f"max-w-full pb-[8px] pl-4 border-l {_FRAME_EDGE}"), "macro-new-highs")
            nh_box.set_visibility(False)
            nh_line_labels = []      # per line: its name
            nh_cells = [[] for _ in _NH_LINES]   # per line: one count label per window
            nh_menus = {}            # (window, side): its popup
            with nh_box:
                with ui.column().classes("gap-[7px]"):
                    # On the names only: on the whole group it would open over
                    # every count's sector popup.
                    nh_tip = ui.tooltip("")
                    nh_title = ui.label(_NH_TITLE.upper()).classes(f"{_LBL} {_NH_HEAD}")
                    for _side, line in _NH_LINES:
                        nh_line_labels.append(
                            ui.label(line.upper()).classes(f"{_LBL} {_NH_CELL}"))
                for wkey, wlabel in _NH_WINDOWS:
                    # One column per window, right-aligned: the counts' last
                    # digits line up under the window's name, whatever the digits.
                    with ui.column().classes("gap-[7px] items-end whitespace-nowrap"):
                        ui.label(wlabel.upper()).classes(f"{_LBL} {_NH_HEAD}")
                        for i, (side, _line) in enumerate(_NH_LINES):
                            colour = _T["MB_UP"] if side == "highs" else _T["MB_DN"]
                            cell = ui.label(_DASH).classes(
                                f"{_VAL} {_NH_CELL} justify-end cursor-pointer {colour}")
                            # The count's sectors: opened by the page on hover
                            # (no-parent-event), filled from the lists view then.
                            with cell:
                                menu = ui.menu().props(
                                    'no-parent-event anchor="bottom right" '
                                    'self="top right"').classes(f"ns-app {theme.CARD}")
                                with menu:
                                    # No scroll of its own: the menu scrolls.
                                    box = ui.column().classes("gap-1 p-3 min-w-[280px]")
                            # Wired once the handlers exist (_nh_wire, below).
                            nh_menus[(wkey, side)] = {"menu": menu, "box": box,
                                                      "cell": cell, "inside": False}
                            nh_cells[i].append(cell)
                # AS OF THE CLOSE sits on the header line, after the windows. A
                # line of its own under the names made this group taller than
                # the breadth meter, and the bar aligns to the end: the meter's
                # two lines then sat a row below the new highs / lows.
                nh_stale = ui.label("AS OF THE CLOSE").classes(f"{_LBL} {_NH_HEAD}")
                nh_stale.set_visibility(False)
            ui.space()
            # ⚠ TWO RAW ``ui.button``s, with their reason recorded in the ui-kit
            # guard's ALLOWED: this is a SEGMENTED PICKER — mutually exclusive by
            # construction, applied instantly with no Go — and ``kit.button``'s
            # four kinds have no selected state, so expressing selection through
            # the kit would mean a page-side class swap over ``button_classes``,
            # the exact drift the kit exists to stop. Only the styling changed.
            with kit.tour_mark(ui.row().classes(f"{_FRAME_EDGE} border rounded-[9px] "
                                                "overflow-hidden"), "macro-skin"):
                btn_a = ui.button("Instrument", color=None,
                                  on_click=lambda: _set_skin("A")) \
                    .props("flat no-caps dense").classes(
                        "text-[11px] rounded-none min-h-[30px] px-3")
                btn_b = ui.button("Heat lattice", color=None,
                                  on_click=lambda: _set_skin("B")) \
                    .props("flat no-caps dense").classes(
                        "text-[11px] rounded-none min-h-[30px] px-3")
        board = kit.tour_mark(ui.row().classes("flex-wrap gap-[13px] items-start w-full"),
                              "macro-board")

    # The selected half is the app's pressed-button fill and title text; the
    # other half is muted body text on the same ground.
    _SEG_ON = f"bg-[{_P['btn_hover']}] text-[{_P['title']}]"
    _SEG_OFF = f"text-[{_P['muted']}]"

    def _paint_seg():
        on, off = _SEG_ON.split(), _SEG_OFF.split()
        btn_a.classes(remove=" ".join(on + off),
                      add=_SEG_ON if state["skin"] == "A" else _SEG_OFF)
        btn_b.classes(remove=" ".join(on + off),
                      add=_SEG_ON if state["skin"] == "B" else _SEG_OFF)

    @guard
    def _set_skin(s):
        state["skin"] = s
        wrap.classes(remove="macro-a macro-b", add=f"macro-{s.lower()}")
        app_settings.set("macro_skin", s)
        _paint_seg()

    # ── tiles ──────────────────────────────────────────────────────────────
    def _build(payload):
        board.clear()
        state["tiles"] = {}
        state["cards"] = {}
        # An open popup goes with the board it belonged to: no on-tile or
        # inside flag from the old tiles may survive into the new ones.
        state["popups"] = {}
        state["popup_state"] = market_chart.PopupState()
        state["payload"] = payload
        state["chart"] = market_chart.chart_settings(payload)
        state["card_shape"] = card_shape(state["holdings"])
        with board:
            for cat in payload.get("categories", []):
                name = cat.get("category", "")
                # ``mb-panel`` STAYS: the lattice skin's own rule reaches the
                # frame through it (see build_macro_css).
                with ui.column().classes(
                        f"mb-panel {_FRAME_BG} {_FRAME_EDGE} border "
                        "rounded-[12px] px-[11px] pt-[10px] pb-[11px] "
                        "gap-[9px]"):
                    with ui.row().classes("items-center gap-[9px] w-full pl-[9px]"):
                        ui.label(name.upper()).classes(
                            f"{_SYM_TXT} text-[10px] font-bold tracking-[.24em]")
                        # The category's own hue, off the finite _ACCENT map.
                        # It used to paint a clip-path-era bar down the frame's
                        # left edge; that chrome went with the notches, and the
                        # accent moved onto the rule the label row already draws.
                        ui.element("div").classes(
                            f"flex-1 h-px bg-gradient-to-r "
                            f"from-[{accent_of(name)}] to-transparent")
                    with ui.row().classes("flex-wrap gap-[7px]"):
                        for i, t in enumerate(cat.get("tiles", [])):
                            _build_tile(t, i)
        state["built"] = True

    def _build_tile(t, i):
        tx = tile_text(t)
        rc = _reactive_classes(t)
        oc = order_class(i)
        # EVERY tile is exactly 137x86 (2026-11-17: 10% smaller than the 152x96
        # it was, at the SAME font sizes - the room came out of the padding and
        # the line heights, and the widest text, "Communications", measured
        # 107px against the 117px inside). Before that: 152x96 (2026-08-16; 94 -> 96 on 2026-08-28 when
        # the descriptor went 9px -> 10px -- the floor has to clear the TALLEST
        # tile or the two-height split below comes straight back, measured live
        # at 95.5 vs 94). It used to be `min-w-[104px]`
        # with no height at all, which produced 6 distinct widths and 2 heights
        # across the 69 tiles:
        #   * WIDTH — a min-width in a wrapping flex row lets each tile grow to
        #     fill whatever space its row has left, so the same tile was 104px in
        #     one frame and 152px in another, and a frame's last row stretched
        #     differently from the rows above it.
        #   * HEIGHT — `descriptor_line` is empty for most tiles, and an empty
        #     label collapses, so tiles WITH a subline stood 16px taller than
        #     tiles without. (A `min-h-[92px]` was documented but never in the
        #     code.)
        # Fixed width + no grow/shrink is what makes them uniform; a frame now
        # sizes to a whole number of tiles instead of stretching them.
        container = ui.column().classes(
            f"mb-tile {_TILE_BG} border {rc['border']} {rc['opacity']} "
            f"{rc['cvar']} {rc['wash']} {rc['heat']} {oc} "
            "rounded-[10px] w-[137px] shrink-0 grow-0 min-h-[86px] "
            "px-[10px] pt-[7px] pb-[6px] gap-0")
        if not state["tiles"]:                    # the tour's example tile
            kit.tour_mark(container, "macro-tile")
        with container:
            ui.element("div").classes("mb-ig")
            ui.label(tile_heading(t)).classes(
                f"mb-sym {_SYM_TXT} text-[11px] leading-[14px] font-bold "
                "tracking-[.13em]")
            # ⚠ ``mb-px``'s resting colour and ``@keyframes mbpx``'s 100% stop
            # must name the SAME colour: the flare has no animation-fill-mode,
            # so at 100% the label reverts to this class and any difference
            # shows as a one-frame snap.
            px_lbl = ui.label(tx["last"]).classes(
                f"mb-px {_PRICE_TXT} text-[17px] font-medium "
                "tabular-nums mt-[3px] leading-tight")
            ch_lbl = ui.label(tx["change"]).classes(
                f"{rc['chtext']} text-[11px] leading-[14px] tabular-nums mt-[2px]")
            # `mb-desc` is the hook the Skin-B text ramp needs (see
            # `build_macro_css`): on the lattice this line carries the option
            # skew over a bright heat fill, where the faint step measured 1.08:1.
            ex_lbl = ui.label(descriptor_line(t)).classes(
                f"mb-desc {_FAINT_TXT} text-[10px] leading-[13px] "
                "tracking-[.05em] mt-[2px] truncate max-w-[116px]")
            _build_popup(t, container)
        state["tiles"][t.get("display")] = {
            "el": container, "px": px_lbl, "ch": ch_lbl, "ex": ex_lbl,
            "rc": rc, "order": oc, "sig": tile_signature(t)}

    # The card's columns: symbol, name, price, move. Fixed widths so the rows
    # line up and a repaint cannot make the card jump.
    _CARD_SYM = f"{_PRICE_TXT} text-[11px] font-bold tracking-[.06em] w-[52px]"
    _CARD_NAME = f"{_SYM_TXT} text-[11px] w-[150px] truncate"
    _CARD_NUM = "text-[11px] tabular-nums text-right"

    def _build_popup(t, container):
        """The tile's popup, opened by the page after the hover delay
        (no-parent-event): the description, or the holdings card built now so
        _paint_cards can reprice it; then, when the tile has a chart, an empty
        slot the chart is put in when it opens, and Expand."""
        key = t.get("display")
        card = fund_card(state["holdings"], key)
        desc = t.get("description", "")
        has_chart = market_chart.popup_has_chart(t, state["chart"])
        embeds = market_chart.popup_embeds_chart(t, state["chart"])
        if card is None and not desc and not has_chart:
            return                                   # nothing to show
        slot = None
        menu = ui.menu().props(
            'no-parent-event anchor="bottom left" self="top left"').classes(
            f"ns-app {theme.CARD}")
        with menu:
            box = ui.column().classes("gap-2")
            with box:
                if card is not None:
                    _build_card(t, card)
                elif desc:
                    ui.label(desc).classes(
                        f"{_PRICE_TXT} text-[12px] font-medium max-w-[400px]")
                if embeds:
                    slot = ui.column().classes("gap-0")
                if has_chart:
                    # A real link (Quasar renders an href'd button as an
                    # anchor): the browser opens the tab on the click itself,
                    # with no round trip a pop-up blocker could refuse, and
                    # no ui.navigate.to, which the published-screens guard
                    # (test_live_navigation.py) keeps for internal routes.
                    url = market_chart.expand_url(t["chart_symbol"], state["chart"])
                    with ui.row().classes("w-full justify-end"):
                        kit.button("Expand", icon="open_in_new").props(
                            f'href="{url}" target="_blank"')
        p = {"menu": menu, "slot": slot,
             "symbol": t["chart_symbol"] if embeds else None}
        state["popups"][key] = p
        _tile_wire(container, key, p)

    def _tile_wire(tile_el, key, p):
        """Hover (or tap) a tile: its popup after the hover delay. It closes
        when the pointer leaves it, or leaves the tile without reaching it.
        ``enter`` and ``leave`` keep the PopupState they started with: a
        rebuild during their sleep replaces it, and they then do nothing."""

        @guard_async
        async def enter(_e=None):
            ps = state["popup_state"]
            token = ps.enter(key)
            await asyncio.sleep(state["chart"]["hover_delay_ms"] / 1000)
            if ps is state["popup_state"]:
                _tile_open(key, ps.due(key, token))

        @guard_async
        async def leave(_e=None):
            ps = state["popup_state"]
            ps.leave(key)
            await asyncio.sleep(_NH_LEAVE_SEC)
            if ps is state["popup_state"] and ps.should_close(key):
                _tile_close(key)

        @guard
        def box_enter(_e=None):
            state["popup_state"].set_inside(key, True)

        @guard_async
        async def box_leave(_e=None):
            # Mirrors the tile's leave: moving from the popup back onto its own
            # tile must not close it (the tile's enter marks the pointer on it).
            ps = state["popup_state"]
            ps.set_inside(key, False)
            await asyncio.sleep(_NH_LEAVE_SEC)
            if ps is state["popup_state"] and ps.should_close(key):
                _tile_close(key)

        @guard_async
        async def click(_e=None):
            # A tap on a tile whose popup is open dismisses it.
            if state["popup_state"].open_key == key:
                _tile_close(key)
                return
            await enter()

        @guard
        def shown(e):
            # Quasar closes a menu by itself too (Escape, a click outside it):
            # that is a close like any other, or the rules would think it open.
            if not e.value and state["popups"].get(key) is p:
                _tile_close(key)

        tile_el.on("mouseenter", enter, args=[])
        tile_el.on("click", click, args=[])
        tile_el.on("mouseleave", leave, args=[])
        # On the menu itself: its own padding is part of the popup, so a
        # pointer crossing it is not "outside".
        p["menu"].on("mouseenter", box_enter, args=[])
        p["menu"].on("mouseleave", box_leave, args=[])
        p["menu"].on_value_change(shown)

    def _tile_open(key, prev):
        """Open ``key``'s popup; ``prev`` is PopupState.due's answer: None does
        nothing at all, a key is the popup this one displaces."""
        if prev is None:
            return
        if prev:
            _tile_close(prev)
        p = state["popups"].get(key)
        if p is None:
            state["popup_state"].closed(key)
            return
        settings = state["chart"]
        if p["slot"] is not None and market_chart.popup_embeds_chart(
                {"chart_symbol": p["symbol"]}, settings):
            url = market_chart.chart_url(p["symbol"], settings)
            p["slot"].clear()
            with p["slot"]:
                ui.element("iframe").props(
                    f'src="{url}" frameborder="0"').classes(
                    "w-[400px] h-[220px] border-0")
        p["menu"].open()

    def _tile_close(key):
        """Close ``key``'s popup and drop its chart. Safe to call twice: the
        grace timer and a displacing open can both close the same key."""
        p = state["popups"].get(key)
        if p is not None:
            p["menu"].close()
            if p["slot"] is not None:
                p["slot"].clear()
        state["popup_state"].closed(key)

    def _build_card(t, card):
        """The holdings card: the fund's name, its top holdings with price and
        move from the previous close, and the date the lists were checked."""
        rows = []
        n = len(card.get("rows") or [])
        with ui.column().classes("gap-[5px] max-w-[410px]"):
            ui.label(t.get("description", "")).classes(
                f"{_PRICE_TXT} text-[12px] font-medium")
            ui.label(f"TOP {n} HOLDINGS" if n else "HOLDINGS").classes(
                f"{_FAINT_TXT} text-[10px] tracking-[.18em]")
            if card.get("note"):
                ui.label(card["note"]).classes(f"{_SYM_TXT} text-[11px]")
            for r in card.get("rows") or []:
                tx, d = holding_text(r), holding_direction(r)
                with ui.row().classes("items-center gap-3 no-wrap"):
                    ui.label(tx["symbol"]).classes(_CARD_SYM)
                    ui.label(tx["name"]).classes(_CARD_NAME)
                    px = ui.label(tx["last"]).classes(
                        f"{_CARD_NUM} {_PRICE_TXT} w-[64px]")
                    ch = ui.label(tx["change"]).classes(
                        f"{_CARD_NUM} {change_text_class(d)} w-[72px]")
                rows.append({"px": px, "ch": ch, "dir": d})
            foot = ui.label(card_footer(state["holdings"])).classes(
                f"{_FAINT_TXT} text-[10px] mt-[3px]")
        state["cards"][t.get("display")] = {"rows": rows, "foot": foot}

    def _paint_cards():
        """Reprice the built cards in place; rebuild the board when a fund's
        list changed (or cards appeared or went), which is rare."""
        h = state["holdings"]
        if card_shape(h) != state["card_shape"]:
            if state["built"] and state["payload"]:
                _build(state["payload"])
            return
        foot = card_footer(h)
        for display, handles in state["cards"].items():
            card = fund_card(h, display) or {}
            for r, hd in zip(card.get("rows") or [], handles["rows"]):
                tx, d = holding_text(r), holding_direction(r)
                hd["px"].text = tx["last"]
                hd["ch"].text = tx["change"]
                if d != hd["dir"]:
                    hd["ch"].classes(remove=change_text_class(hd["dir"]),
                                     add=change_text_class(d))
                    hd["dir"] = d
            handles["foot"].text = foot

    def _update(payload):
        state["payload"] = payload
        flashed = []
        for cat in payload.get("categories", []):
            for i, t in enumerate(cat.get("tiles", [])):
                h = state["tiles"].get(t.get("display"))
                if not h:  # structure changed → rebuild
                    _build(payload)
                    return
                oc = order_class(i)
                if oc != h["order"]:
                    h["el"].classes(remove=h["order"], add=oc)
                    h["order"] = oc
                tx = tile_text(t)
                h["px"].text = tx["last"]
                h["ch"].text = tx["change"]
                h["ex"].text = descriptor_line(t)
                # diff the value-driven classes, swapping only what moved
                new_rc = _reactive_classes(t)
                for role, cls in new_rc.items():
                    if cls != h["rc"].get(role):
                        h["el"].classes(remove=h["rc"][role], add=cls)
                        if role == "chtext":
                            h["ch"].classes(remove=h["rc"][role], add=cls)
                        h["rc"][role] = cls
                # change detection → flash only actual movers
                sig = tile_signature(t)
                if sig != h["sig"]:
                    h["sig"] = sig
                    flashed.append(h["el"].id)
        if flashed:
            _flash(flashed)
        _paint_breadth(payload)

    def _flash(ids):
        # Retrigger the CSS flash on changed tiles in ONE round-trip. Removing +
        # re-adding the class in the same frame won't restart a CSS animation —
        # force a reflow (void offsetWidth) between, per the spec.
        js = ("for(const id of %s){const e=getElement(id);"
              "if(e){e.classList.remove('fl');void e.offsetWidth;"
              "e.classList.add('fl');}}" % ids)
        ui.run_javascript(js)

    def _paint_breadth(payload):
        up, dn = breadth_counts(payload)
        bup_lbl.text, bdn_lbl.text = str(up), str(dn)

    def _nh_wire(cell, wkey, side):
        """Hover (or tap) a count: its sectors. The popup closes when the pointer
        leaves it, or leaves the count without reaching it."""
        m = nh_menus[(wkey, side)]

        @guard_async
        async def enter(_e=None):
            await _nh_open(wkey, side)

        @guard_async
        async def leave(_e=None):
            await asyncio.sleep(_NH_LEAVE_SEC)
            if not m["inside"]:
                m["menu"].close()

        @guard
        def box_enter(_e=None):
            m["inside"] = True

        @guard
        def box_leave(_e=None):
            m["inside"] = False
            m["menu"].close()

        cell.on("mouseenter", enter)
        cell.on("click", enter)
        cell.on("mouseleave", leave)
        m["box"].on("mouseenter", box_enter)
        m["box"].on("mouseleave", box_leave)

    for (wkey, side), m in nh_menus.items():
        _nh_wire(m["cell"], wkey, side)

    async def _nh_open(wkey, side):
        view = state["new_highs"]
        if not new_highs_visible(view, _shell.is_public()):
            return
        detail = await run.io_bound(bus_client.read_shared, NEW_HIGHS_DETAIL_VIEW)
        info = new_highs_sectors(detail, view, wkey, side)
        if info is None:
            return                                 # no lists: no popup
        for key, other in nh_menus.items():
            if key != (wkey, side):
                other["menu"].close()
        m = nh_menus[(wkey, side)]
        m["box"].clear()
        with m["box"]:
            with ui.row().classes("w-full items-baseline no-wrap gap-3 pb-1"):
                ui.label(info["title"]).classes(_LBL)
                ui.space()
                ui.label(info["total"]).classes(f"{_VAL} {theme.LABEL}")
            if not info["rows"]:
                ui.label("None today.").classes(f"text-sm {theme.MUTED}")
            for sector, count in info["rows"]:
                with ui.item(on_click=_nh_sector_click(wkey, side, sector)) \
                        .props("dense").classes("w-full rounded-[6px] px-2"):
                    with ui.item_section():
                        ui.label(sector).classes(f"text-sm {theme.LABEL}")
                    with ui.item_section().props("side"):
                        ui.label(count).classes(f"text-sm tabular-nums {theme.LABEL}")
            if info["note"]:
                ui.label(info["note"]).classes(f"text-xs {theme.MUTED}")
            if info["rows"]:
                ui.label("Click a sector for its stocks.").classes(
                    f"text-xs pt-1 {theme.MUTED}")
        m["menu"].open()

    def _nh_sector_click(wkey, side, sector):
        @guard_async
        async def click(_e=None):
            nh_menus[(wkey, side)]["menu"].close()
            detail = await run.io_bound(bus_client.read_shared, NEW_HIGHS_DETAIL_VIEW)
            data = new_highs_stocks(detail, wkey, side, sector)
            if data is None:
                return
            columns = [{"name": key, "field": key,
                        "label": data["level_label"] if key == "level" else label}
                       for key, label in _NH_STOCK_COLUMNS]
            # A window of its own per click, at the client's top level (it
            # deletes itself once closed), so nothing waits in the page unopened.
            win = kit.window(data["title"], width="w-[960px]")
            with win.content:
                kit.table(columns, data["rows"], row_key="id",
                          numeric=_NH_STOCK_NUMBERS, decimals=_NH_STOCK_NUMBERS)
            win.open()
        return click

    def _paint_new_highs():
        """Called on EVERY poll tick, not only on a new version: outside the
        session the view never changes, and a tab left open must still grey
        Friday's counts on Saturday. Paints only when something shown changed."""
        view = state["new_highs"]
        shown = new_highs_visible(view, _shell.is_public())
        now = _dt.datetime.now(_CT)
        cells = (new_highs_cells(view, now.date().isoformat(), state["nh_ts"], now)
                 if shown else None)
        if (shown, cells) == state.get("nh_painted"):
            return
        state["nh_painted"] = (shown, cells)
        nh_box.set_visibility(shown)
        if not shown:
            return
        nh_tip.text = cells["hover"]
        nh_title.text = cells["title"].upper()
        for i, (label, values) in enumerate(cells["rows"]):
            nh_line_labels[i].text = label.upper()
            for el, text in zip(nh_cells[i], values):
                el.text = text
        nh_stale.text = cells["stale_label"]
        nh_stale.set_visibility(cells["stale"])
        nh_box.classes(remove="opacity-[.62] opacity-100",
                       add="opacity-[.62]" if cells["stale"] else "opacity-100")

    def _paint(payload):
        # Which popups have a chart is decided when the board is built, so a
        # flip of the chart switch rebuilds it; anything else is read at hover.
        chart = market_chart.chart_settings(payload)
        if state["built"] and chart["enabled"] == state["chart"]["enabled"]:
            state["chart"] = chart
            _update(payload)
        else:
            _build(payload)
            _paint_breadth(payload)

    @guard_async
    async def _poll():
        hv = await run.io_bound(bus_client.read_version, HOLDINGS_VIEW)
        if hv is not None and hv != state["h_version"]:
            h = await run.io_bound(bus_client.read, HOLDINGS_VIEW)
            if h:
                state["h_version"] = hv
                state["holdings"] = h
                _paint_cards()
        nv, state["nh_ts"] = await run.io_bound(bus_client.read_meta, NEW_HIGHS_VIEW)
        if nv is not None and nv != state["nh_version"]:
            nh = await run.io_bound(bus_client.read, NEW_HIGHS_VIEW)
            if nh:
                state["nh_version"] = nv
                state["new_highs"] = nh
        _paint_new_highs()
        v = await run.io_bound(bus_client.read_version, VIEW)
        if v is None or v == state["version"]:
            return
        payload = await run.io_bound(bus_client.read, VIEW)
        if payload:
            state["version"] = v
            _paint(payload)

    _paint_seg()
    holdings, h_version = bus_client.read_full(HOLDINGS_VIEW)
    if holdings:
        state["holdings"], state["h_version"] = holdings, h_version
    new_highs, nh_version = bus_client.read_full(NEW_HIGHS_VIEW)
    if new_highs:
        state["new_highs"], state["nh_version"] = new_highs, nh_version
        state["nh_ts"] = bus_client.read_meta(NEW_HIGHS_VIEW)[1]
        _paint_new_highs()
    payload, version = bus_client.read_full(VIEW)
    if payload:
        state["version"] = version
        _paint(payload)
    else:
        with board:
            kit.empty(_copy.WAITING_MARKET)
    ui.timer(2.0, _poll)
