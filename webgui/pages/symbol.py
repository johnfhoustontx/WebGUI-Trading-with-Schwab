"""The Symbol Snapshot (/symbol; /ticker on the website).

Two states of one route:

* no ``?symbol=``: a tile for every symbol the app holds, with its price and
  day change (``pages/snapshot_tiles.py``), repainted as the Macro Board's
  quote poll publishes;
* ``?symbol=TSLA``: that symbol's board, a 16:9 document of its own
  (``pages/snapshot_doc.py``, served by ``snapshot_routes.py``) held in a frame,
  with a Back to tiles control, a row of links to the pages that own what the
  board summarizes, and the Deep Dive and AI Query buttons.

The page is the SAME on both origins, controls included (2026-12-29).

It replaced the Symbol Dossier on 2026-12-27. The tiles and the board cover the
held symbols only and read no paper book; the board says "Not covered" for
anything else. This module sends no command on either origin. The one place
the page sends one from is ``pages/symbol_reports.py``: Deep Dive and AI Query,
and the any-ticker bar over the tiles, which is how a symbol the app does not
hold is still looked up. It picks the command each origin may send.

⚠ ``symbol`` arrives from an address anyone can type. It goes through
``shared.symbols.clean_symbol`` before it is part of a frame's address, and
the board's own route cleans it again.

The pure band builders below (``structure_band``, ``volatility_band``,
``context_band``, ``signal_band``, ``flow_band``, ``earnings_line``,
``gex_freshness``) are the dossier's, kept because the board's figures
(``pages/snapshot_facts.py``) are built from them: a wall, a regime word or an
alert reads the same on the board as on the page that owns it.

Design: ``docs/plans/2026-12-27-symbol-snapshot-design.md``.
"""
import datetime as _dt
import logging
from urllib.parse import quote as _quote
from zoneinfo import ZoneInfo

import bus_client
import screen_names
import shell as _shell
from nicegui import run, ui

from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import desk as _desk
from pages import snapshot_tiles as _tiles
from pages import symbol_facts as sf
from pages import symbol_reports as _reports
from pages import tile_line
from pages import ui_kit as kit
from pages.fmt import num as _num  # the ONE copy (pages/fmt.py)
from pages.structure import (flip_read, regime_word, structure_positions,
                             walls_trustworthy)
from pages.options import handoff as _handoff
from pages.options import persistence as _persistence
from pages.options import scanner as _scanner
# The chromatic console tokens are READINGS (an IV-vs-HV band) and keep the
# console's data hues; the neutral text steps are the app's.
from pages.options.theme import (CARD, CON_ACCENT, CON_WARN, LABEL, MUTED,
                                 TXT_NEG, TXT_POS)
from pages.ui_guard import guard, guard_async
from pages.view_watch import watch_view
from shared import symbol_snapshot_config as _cfg
from shared.symbols import clean_symbol, display_symbol

log = logging.getLogger(__name__)

ROUTE = "/symbol"
_CT = ZoneInfo("America/Chicago")
_DASH = "—"


def today_ct():
    """Today in CENTRAL time — the basis the day envelope is stamped with."""
    return _scanner.today_ct()


def _hhmm(stamp):
    """``HH:MM`` of an ISO timestamp, or None when there is no time in it."""
    try:
        return _dt.datetime.fromisoformat(str(stamp)).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


LIVE, STOPPED, AGE_UNKNOWN = "live", "stopped", "unknown"


def gex_freshness(gex_status_view):
    """``"live"`` | ``"stopped"`` | ``"unknown"`` for the dealer collector.

    The Desk's own ``freshness_facts``: a published age past its threshold is
    STOPPED (a closed market reads stopped — nothing is collecting); no age at
    all is UNKNOWN, the Desk's "Data age unknown", and never live. The two
    are different claims, so the walls band says different things for them."""
    facts = _desk.freshness_facts(gex_status_view)
    if facts["age_seconds"] is None:
        return AGE_UNKNOWN
    return STOPPED if facts["stale"] else LIVE


# ── the earnings line ───────────────────────────────────────────────────────

def earnings_line(date, status, today=None):
    """One line for the Context band, keeping the THREE-valued status.

    ``not_listed`` means the vendor does not cover the name, and renders "not
    covered" — never "none scheduled", which is a different fact (the name is
    covered and has no report). Conflating them is how an earnings gate fails
    open. A cached date without a status (the scan funnel carries the date but
    not the status) still prints the date; no date and no status claims nothing.
    """
    if status == "not_listed":
        return "Earnings: not covered by the calendar"
    if status == "none_scheduled":
        return "Earnings: none scheduled"
    try:
        when = _dt.date.fromisoformat(str(date)[:10])
    except (TypeError, ValueError):
        when = None
    if when is None:
        if status == "upcoming":
            return "Earnings: upcoming, date not read"
        return "Earnings: no date read"
    try:
        base = _dt.date.fromisoformat(str(today or today_ct())[:10])
    except (TypeError, ValueError):
        base = None
    head = f"Earnings {when.strftime('%b')} {when.day}"
    if base is None:
        return head
    days = (when - base).days
    if days == 0:
        tail = "today"
    elif days == 1:
        tail = "tomorrow"
    elif days > 1:
        tail = f"in {days} days"
    else:
        tail = f"{-days} day{'s' if days != -1 else ''} ago"
    return f"{head} · {tail}"


# ── the fact bands ──────────────────────────────────────────────────────────

WALLS_STALE = ("Walls withheld — the dealer collector is not running, so the "
               "last walls it drew are not a current read.")
WALLS_AGE_UNKNOWN = ("Walls withheld — data age unknown: the dealer collector "
                     "has published no age, so its walls cannot be called "
                     "current.")
WALLS_ZERO_GRID = ("Walls withheld — net GEX reads exactly zero, the "
                   "after-hours signature of an empty grid.")


def structure_band(facts, freshness=LIVE, source=None, fetched_at=None):
    """The Structure band: the wall/flip/spot bar, the flip side, net GEX.

    Each wall is gated on WHERE IT CAME FROM (``source`` is ``merge_facts``'
    per-fact map):

    * A **cached** wall is the collector's, so it is withheld unless the
      collector is ``live`` (``gex_freshness``) — the Desk's rule. A wall of
      unknown source is treated as cached, the conservative reading.
    * A **fetched** wall came from the dossier's own chain read, seconds or
      minutes old, and the collector never drew it — so the collector's state
      says nothing about it. It is shown, with its fetch time.
    * Both obey the zero-grid rule (``structure.walls_trustworthy``): a net GEX
      of exactly zero is the after-hours all-zero grid whose walls are an
      argmax tie-break. Net GEX may be CACHED (the matrix) or FETCHED (the
      dossier carries it since fce4e7b, and the service then publishes no
      walls at all for a zero grid). The reason is recorded whenever net GEX
      reads 0.0, wall value or not, so a fetched zero-grid symbol says why its
      walls are missing rather than showing a blank; an ABSENT net GEX claims
      no grid either way. ⚠ One mixed-source consequence, deliberate and
      conservative: when the cache has walls but no net GEX and the fetch
      fills net GEX with 0.0, the cached walls are withheld as well — the
      page has one net GEX, and it says the grid is empty.

    With the two walls from different moments the BAR is not drawn — it would
    place spot between two walls read at different times, a geometry neither
    source saw — unless both survive.

    A fetched symbol carries no ``gex_regime``, so its regime word comes from
    its own flip read (the same above/below question).
    """
    f = facts if isinstance(facts, dict) else {}
    src = source if isinstance(source, dict) else {}
    spot, flip = _num(f.get("spot")), _num(f.get("flip"))
    net_gex = _num(f.get("net_gex"))
    grid_ok = walls_trustworthy(net_gex, False)
    walls, reasons, fetched = {}, set(), False
    if not grid_ok:
        reasons.add(WALLS_ZERO_GRID)    # with or without a wall to withhold
    for key in ("put_wall", "call_wall"):
        raw_wall = _num(f.get(key))
        is_fetch = src.get(key) == sf.SOURCE_FETCH
        ok = grid_ok and (is_fetch or freshness == LIVE)
        walls[key] = raw_wall if ok else None
        if raw_wall is None:
            continue
        if not ok:
            if not grid_ok:
                reasons.add(WALLS_ZERO_GRID)
            elif freshness == AGE_UNKNOWN:
                reasons.add(WALLS_AGE_UNKNOWN)
            else:
                reasons.add(WALLS_STALE)
        elif is_fetch:
            fetched = True
    pw, cw = walls["put_wall"], walls["call_wall"]
    withheld = bool(reasons)
    reason = next((r for r in (WALLS_ZERO_GRID, WALLS_AGE_UNKNOWN, WALLS_STALE)
                   if r in reasons), "")
    note = ""
    if fetched:
        when = _hhmm(fetched_at) if fetched_at else None
        note = f"walls fetched {when}" if when else "walls fetched"
    side, dist = flip_read(spot, flip)
    regime = f.get("gex_regime") or side
    return {"spot": spot, "flip": flip, "put_wall": pw, "call_wall": cw,
            "side": side, "distance": dist,
            "net_gex": net_gex, "net_gex_text": _desk.fmt_gex(net_gex),
            "withheld_reason": reason, "walls_note": note,
            "regime_word": regime_word(regime),
            "setup": _desk.setup_word(f.get("dealer_regime")),
            # None whenever either wall is withheld: structure_positions needs
            # BOTH, which is what keeps a mixed-source pair off one bar.
            "pos": structure_positions(spot, flip, pw, cw),
            "walls_withheld": withheld,
            "has_any": any(v is not None for v in (spot, flip, pw, cw))
            or withheld}


# The IV-vs-HV band word -> a fixed class. ``high`` and ``low`` are the reading
# and keep the console's data hues; ``mid`` (neither) and ``na`` (no reading)
# are text steps and take the app's.
_BAND_CLASS = {"high": CON_WARN, "low": CON_ACCENT, "mid": LABEL,
               "na": MUTED}


def volatility_band(facts):
    """The Volatility band: Vol Rank, IV vs HV, ATM IV and the expected move.

    IV vs HV uses ``symbol_facts.iv_vs_hv`` — the scorer's own band words and
    boundaries. The expected move is ``symbol_facts.expected_move`` off the
    matrix's ATM IV, falling back to the fetched ``current_iv`` (the same
    percent basis) for an off-watchlist symbol that has no matrix row.
    """
    f = facts if isinstance(facts, dict) else {}
    iv, hv = _num(f.get("current_iv")), _num(f.get("hv_current"))
    ratio = sf.iv_vs_hv(iv, hv)
    if ratio["ratio"] is None:
        text = "IV vs HV —"
    else:
        text = (f"IV {iv:.2f} vs HV {hv:.2f} · {ratio['band']} "
                f"({ratio['ratio']:.2f}×)")
    atm = _num(f.get("atm_iv"))
    em = sf.expected_move(f.get("spot"), atm if atm is not None else iv)
    return {"iv_rank": _num(f.get("iv_rank")), "band": ratio["band"],
            "band_class": _BAND_CLASS.get(ratio["band"], MUTED),
            "iv_hv_text": text, "atm_iv": atm, "iv_state": f.get("iv_state"),
            "em_day": em["day"], "em_week": em["week"]}


def context_band(ctx):
    """The Context band's words: regime, sector / industry, quadrant, rank."""
    c = ctx if isinstance(ctx, dict) else {}
    row = c.get("bullbear") if isinstance(c.get("bullbear"), dict) else None
    rank, prev = (_num(row.get("rank")), _num(row.get("rank_prev"))) \
        if row else (None, None)
    rank_text = ""
    if rank is not None:
        rank_text = f"#{int(rank)}"
        if prev is not None and int(prev) != int(rank):
            rank_text += f" (was {int(prev)})"
    reg = c.get("regime")
    place = ""
    if row:
        place = " / ".join(str(x) for x in (row.get("sector"),
                                           row.get("industry")) if x)
    return {"regime": reg, "place": place, "quadrant": c.get("quadrant"),
            "quadrant_label": c.get("quadrant_label"), "rank_text": rank_text,
            "on_map": row is not None}


# ── today: signals, flow ────────────────────────────────────────────────────
_LIST_LABELS = {"signals_0dte": "0-DTE", "signals_swing": "Swing",
                "signals_directional": "Directional",
                # The Scanner's Other-structures lists, under the tab they sit on.
                "structures_0dte": "0-DTE", "structures_swing": "Swing"}
# The lists whose rows are the NORMALIZED candidate shape (a ``legs`` list),
# which the credit-spread row builder cannot read.
_NORMALIZED_LISTS = ("signals_directional", "structures_0dte", "structures_swing")


def _display_rows(key, signals, setups):
    """One list's rows through the Market Scanner's own builders + stampers."""
    if key in _NORMALIZED_LISTS:
        rows = _scanner.directional_rows(signals)
    else:
        rows = _scanner.signal_rows(signals)
    _scanner.stamp_stale(rows, signals)
    _scanner.stamp_persistence(rows, signals, setups)
    by_id = {s.get("id"): s for s in signals if s.get("id")}
    out = []
    for r in rows:
        sig = by_id.get(r.get("id")) or {}
        entry = setups.get(sig.get("setup_key"))
        scores = entry.get("scores") if isinstance(entry, dict) else None
        out.append({
            "id": r.get("id"), "list": _LIST_LABELS.get(key, key),
            "what": r.get("type") or r.get("strategy_label") or _DASH,
            "strikes": r.get("strikes") or r.get("legs") or "",
            "expiration": str(sig.get("expiration") or "")[:10], "dte": r.get("dte"),
            "score": r.get("composite_score"),
            "score_class": r.get("_score_class", ""),
            "seen_since": r.get("seen_since", _DASH),
            "score_trend": r.get("score_trend", _DASH),
            "trend_class": r.get("_trend_class", MUTED),
            "stale": bool(r.get("_stale")),
            "stale_since": r.get("stale_since", ""),
            "spark": _persistence.score_sparkline(scores),
            "setup_key": sig.get("setup_key"),
        })
    return out


def signal_band(symbol, day_env, today=None):
    """``{"state", "message", "rows", "setups"}`` for the Signals column.

    Three absences, three sentences: a feed that has published nothing
    (``WAITING_OPTIONS``), an envelope from a previous session (the scanner's
    own ``day_note`` — never rendered as live), and a quiet tape for this name.

    ``setups`` holds one ``persistence_facts`` detail line per distinct setup
    among the rows ("Live since 09:15 · 1 gap"): the setup can outlive any one
    row, which is the whole reason the coarse key exists.
    """
    sym = clean_symbol(symbol)
    if not isinstance(day_env, dict) or not day_env:
        return {"state": "cold", "message": _copy.WAITING_OPTIONS,
                "rows": [], "setups": []}
    today = today or today_ct()
    if not _scanner.day_is_today(day_env, today):
        return {"state": "stale", "message": _scanner.day_note(day_env, today),
                "rows": [], "setups": []}
    signals = sf.signals_for(sym, day_env, today)
    if not signals:
        return {"state": "empty", "message": f"No signals for {sym} today.",
                "rows": [], "setups": []}
    setups = day_env.get("setups")
    setups = setups if isinstance(setups, dict) else {}
    rows = []
    for key in _scanner.DAY_LISTS:
        mine = [s for s in signals if s.get("list") == key]
        if mine:
            rows.extend(_display_rows(key, mine, setups))
    seen, details = set(), []
    for r in rows:
        k = r["setup_key"]
        if k is None or k in seen:
            continue
        seen.add(k)
        detail = _persistence.persistence_facts(setups.get(k))["detail"]
        if detail:
            details.append({"what": r["what"], "detail": detail})
    return {"state": "rows", "message": "", "rows": rows, "setups": details}


def flow_band(symbol, flow_env):
    """Today's flow alerts in the symbol, newest first, as Flow Alerts builds
    them — or the cold-feed / quiet-tape line."""
    sym = clean_symbol(symbol)
    if not isinstance(flow_env, dict):
        return {"message": _copy.WAITING_OPTIONS, "rows": []}
    rows = sf.alerts_for(sym, flow_env)
    if not rows:
        return {"message": f"No flow alerts for {sym} today.", "rows": []}
    return {"message": "", "rows": [
        {"time": r.get("time", ""), "kind": _desk.flow_kind_text(r),
         "detail": r.get("detail", ""), "tone": r.get("_tone_class", ""),
         "text": r.get("text", "")} for r in rows]}


# ── the page ────────────────────────────────────────────────────────────────
TILES_VIEW = "trade:symbol_tiles"
QUOTES_VIEW = "market:held_quotes"
MATRIX_VIEW = "options:matrix"
LOGOS_VIEW = "trade:symbol_logos"
LINES_VIEW = "market:held_lines"

NOT_COVERED = ("Not covered: that is not a symbol this page holds. "
               "Pick one of the tiles below.")
NO_TILES = ("No symbols yet. The tiles appear once the options service has "
            "published its board.")
NO_KINDS = ("No tiles yet. A symbol gets its tile once the app has stored what "
            "kind of symbol it is.")
BACK = "Back to tiles"
BOARD_TITLE = "Symbol Snapshot board"

# The pages that own what the board summarizes, in the board's own order,
# then the Strategy Finder: the step from a read on a symbol to a structure.
FINDER_ROUTE = "/options/swing"
_LINK_ROUTES = ("/options/gamma", "/options/scanner", "/options/flow", "/news",
                FINDER_ROUTE)

# A tile's day change: a finite state to a FIXED class.
_TONE_CLASS = {"pos": TXT_POS, "neg": TXT_NEG, "flat": MUTED}
_ARROW = {"pos": "▲", "neg": "▼", "flat": ""}


def page_state(symbol, held=None):
    """``("tiles", None)`` | ``("board", SYMBOL)`` | ``("not_covered", None)``.

    ``held`` is the held set when the page knows it. A string that does not
    clean to a ticker is answered here and never reaches an address; so is a
    ticker outside a known held set. With no held set (a cold feed) a cleaned
    ticker still opens its board, and the board says what it can."""
    raw = "" if symbol is None else str(symbol).strip()
    if not raw:
        return "tiles", None
    sym = clean_symbol(raw)
    if not sym or (held and sym not in held):
        return "not_covered", None
    return "board", sym


def _held():
    """The held set off the matrix this process already has, or ``None``."""
    return _cfg.held_from_matrix(bus_client.read_shared(MATRIX_VIEW),
                                 _cfg.config()["scope"]["exclude"]) or None


def board_src(symbol):
    """The board document's address in THIS process, for a CLEANED symbol."""
    base = _shell.route_for(ROUTE) or ROUTE
    return f"{base}/board?symbol={_quote(symbol, safe='')}"


def logo_src(symbol):
    """The logo's address in THIS process, for a CLEANED symbol."""
    base = _shell.route_for(ROUTE) or ROUTE
    return f"{base}/logo?symbol={_quote(symbol, safe='')}"


def board_links():
    """``[(label, route)]`` for the row over the board: only the routes this
    process can open."""
    return [(screen_names.name(route), route) for route in _LINK_ROUTES
            if _shell.can_navigate(route)]


def _open(route, symbol):
    if route == "/options/gamma":
        # Dealer Positioning opens on the symbol the board is showing.
        return lambda *_: _handoff.send_to_gamma(symbol)
    if route == FINDER_ROUTE:
        # The Finder keeps a stash of its own (it predates the shared one).
        return lambda *_: _handoff.send_to_swing(symbol)
    # Every other link opens its page on the same symbol too.
    return lambda *_: _handoff.send_symbol_to(route, symbol)


def _read_tiles():
    """The tile rows, read off the event loop. The matrix is the SHARED parse:
    read-only here, as ``snapshot_tiles.rows`` treats it."""
    return _tiles.rows(bus_client.read(TILES_VIEW), bus_client.read(QUOTES_VIEW),
                       bus_client.read_shared(MATRIX_VIEW),
                       _cfg.config()["scope"]["exclude"],
                       _cfg.config()["tiles"]["kinds"],
                       logos=bus_client.read(LOGOS_VIEW),
                       lines=bus_client.read_shared(LINES_VIEW))


_TONES = (TXT_POS, TXT_NEG, MUTED)


class _Tiles:
    """The tile grid. A moved price sets a few labels in place and a moved line
    its one drawing; the grid is rebuilt only when the set of tiles (or what a
    tile is called) changes. Rebuilding it on every quote tick resent every tile
    every few seconds, and a click that landed during a rebuild could be lost.

    The tile's design: docs/plans/2026-12-30-symbol-tile-price-line-design.md"""

    def __init__(self):
        self.grid = kit.tour_mark(ui.element("div").classes(
            "grid grid-cols-[repeat(auto-fill,minmax(min(100%,300px),1fr))] gap-3 w-full"),
            "ticker-grid")
        self.cards, self.parts = {}, {}
        self._fixed = None      # what a rebuild is decided on
        self._moving = {}       # symbol -> what a tick may change

    @staticmethod
    def _split(rows):
        fixed = [(r["symbol"], r["display"], r["name"], r["logo"]) for r in rows]
        moving = {r["symbol"]: (r["price"], r["change"], r["change_pct"], r["tone"],
                                r["line"]) for r in rows}
        return fixed, moving

    def paint(self, rows, empty_text=""):
        fixed, moving = self._split(rows)
        if fixed != self._fixed or not rows:
            self._fixed, self._moving = fixed, moving
            self._rebuild(rows, empty_text)
            return
        before, self._moving = self._moving, moving
        for row in rows:
            if moving[row["symbol"]] != before.get(row["symbol"]):
                self._set(self.parts[row["symbol"]], row)

    @staticmethod
    def _set(part, row):
        """Bring one tile's moving parts in line with ``row``."""
        part["price"].set_text(row["price"])
        for name, text in (("arrow", _ARROW[row["tone"]] if row["change_pct"] else ""),
                           ("change", row["change"]), ("change_pct", row["change_pct"])):
            part[name].set_text(text)
        part["move"].classes(remove=" ".join(_TONES), add=_TONE_CLASS[row["tone"]])
        line = row["line"]
        part["line"].set_content(line["svg"])
        for name in ("closed", "phase", "end"):
            part[name].set_text(line[name])
        part["end"].classes(remove=" ".join(_TONES), add=_TONE_CLASS[line["end_tone"]])

    def _rebuild(self, rows, empty_text):
        self.cards, self.parts = {}, {}
        self.grid.clear()
        with self.grid:
            if not rows and empty_text:
                kit.empty(empty_text)
            for row in rows:
                self._tile(row)

    def _tile(self, row):
        """One tile: the whole card opens the symbol's board."""
        sym, part = row["symbol"], {}
        card = ui.column().classes(
            f"{CARD} !p-5 !rounded-[14px] !gap-[14px] min-w-0 cursor-pointer "
            "hover:brightness-125 transition")
        card.on("click", guard(_open_board(sym)))
        with card:
            with ui.row().classes("w-full items-start justify-between gap-3 no-wrap"):
                with ui.column().classes("gap-1 min-w-0"):
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        self._logo(row)
                        ui.label(row["display"]).classes(
                            f"text-[24px] leading-[30px] font-bold {LABEL}")
                    ui.label(row["name"] or _DASH).classes(
                        f"text-[12px] leading-[16px] truncate w-full {MUTED}")
                with ui.column().classes("gap-1 items-end flex-none"):
                    part["price"] = ui.label().classes(
                        f"text-[28px] leading-[30px] font-semibold tabular-nums {LABEL}")
                    part["move"] = ui.row().classes(
                        "items-center gap-[6px] no-wrap text-[13px] leading-[16px] "
                        "font-semibold tabular-nums")
                    with part["move"]:
                        for name in ("arrow", "change", "change_pct"):
                            part[name] = ui.label()
                        part["arrow"].classes("text-[10px]")
            with ui.column().classes("w-full gap-2"):
                part["line"] = ui.html("").classes("w-full")
                # The two captions sit under the two stretches of the line.
                with ui.element("div").classes(
                        f"{tile_line.CAPTION_COLUMNS} w-full text-[11px] "
                        f"leading-[14px] tabular-nums {MUTED}"):
                    part["closed"] = ui.label()
                    with ui.row().classes("items-center justify-between gap-1 no-wrap"):
                        part["phase"] = ui.label().classes(
                            f"font-semibold whitespace-nowrap {LABEL}")
                        part["end"] = ui.label()
        self._set(part, row)
        self.cards[sym], self.parts[sym] = card, part

    @staticmethod
    def _logo(row):
        """The company's logo, or its first letters on the same plate."""
        plate = "w-7 h-7 flex-none rounded-[6px] bg-white"
        if row["logo"]:
            ui.element("img").classes(f"{plate} p-[3px] object-contain").props(
                f'src="{logo_src(row["symbol"])}" alt="" loading="lazy"')
            return
        ui.label(row["display"][:2]).classes(
            f"{plate} flex items-center justify-center text-[11px] font-semibold "
            "text-slate-900")


def _open_board(sym):
    return lambda *_: _shell.navigate_to(f"{ROUTE}?symbol={_quote(sym, safe='')}")


def _tiles_now():
    """The rows, and what to say when there are none (off the event loop)."""
    rows = _read_tiles()
    text = ""
    if not rows:
        # With the matrix published and still no tile, every held symbol is
        # of a kind [tiles] kinds leaves out, or its kind is not stored yet.
        text = (NO_TILES if bus_client.read_version(MATRIX_VIEW) is None
                else NO_KINDS)
    return rows, text


def _build_tiles():
    """The grid, and the three watches that keep it current."""
    tiles = _Tiles()

    @guard_async
    async def _paint():
        tiles.paint(*await run.io_bound(_tiles_now))

    ui.timer(0.01, _paint, once=True)
    poll = float(_cfg.config()["board"]["poll_sec"])
    for view in (QUOTES_VIEW, TILES_VIEW, MATRIX_VIEW, LOGOS_VIEW, LINES_VIEW):
        watch_view(view, _paint, interval=poll)
    return tiles.grid


def _build_board(sym):
    with kit.tour_mark(
            ui.row().classes("w-full items-center gap-x-4 gap-y-2 flex-wrap"),
            "ticker-controls"):
        kit.button(BACK, kind="secondary", icon="arrow_back",
                   on_click=guard(lambda *_: _shell.navigate_to(ROUTE)))
        ui.label(display_symbol(sym)).classes(
            f"text-[20px] font-bold tracking-[.04em] leading-none {LABEL}")
        ui.element("div").classes("grow")
        for label, route in board_links():
            ui.label(f"→ {label}").classes(kit.LINK).on(
                "click", guard(_open(route, sym)))
        # The two reports on this symbol.
        _reports.board_actions(sym)
    # The board is a document of its own (its own typefaces and sizes), so it
    # is framed, not rebuilt from elements. 16:9, as the board is drawn, and
    # never taller than the window: it is one screen, so its width is capped
    # at what the height left under the header allows.
    return ui.element("iframe").classes(
        "w-full aspect-video border-0 rounded-[12px] mx-auto "
        "max-w-[calc((100vh-190px)*16/9)]").props(
        f'src="{board_src(sym)}" title="{BOARD_TITLE}" referrerpolicy="no-referrer"')


def render(symbol=None):
    """Mount the tiles, or the board for ``symbol`` (the ``?symbol=`` parameter).

    Nothing is read here: the held set (the matrix, hundreds of KB) is read by
    a one-shot timer off the event loop, and only when a ticker was asked for."""
    state, sym = page_state(symbol)
    with kit.page():
        # The stamp reads the quote view: it is what moves on this page.
        kit.header(screen_names.name(ROUTE), view=QUOTES_VIEW)
        with kit.tour_mark(ui.column().classes("w-full min-w-0 gap-3"), "ticker-tiles"):
            body = kit.tour_mark(ui.column().classes("w-full min-w-0 gap-3"),
                                 "ticker-board")

    def _fill(state, sym):
        body.clear()
        with body:
            if state == "board":
                _build_board(sym)
                return
            if state == "not_covered":
                kit.notice(NOT_COVERED)
            # Any ticker, held or not.
            kit.tour_mark(_reports.lookup(_held, lambda s: _open_board(s)()),
                          "ticker-lookup")
            _build_tiles()

    if state != "board":
        _fill(state, sym)
        return

    @guard_async
    async def _resolve():
        # A ticker outside the held set gets the notice over the tiles, not a
        # frame around an empty board.
        _fill(*page_state(symbol, await run.io_bound(_held)))

    ui.timer(0.01, _resolve, once=True)
