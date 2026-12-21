"""The Symbol Dossier (/symbol) — one screen per ticker, and a link out of every
band to the page that owns that fact.

Design: ``docs/plans/2026-09-17-symbol-dossier-design.md``.

Tier-1 reader. It polls eleven shared cache views plus this symbol's own
``cache:options:dossier:<SYMBOL>`` on ONE batched ``read_versions`` every two
seconds (``VIEWS`` / ``REGION_VIEWS``, the Desk's shape), and repaints only the
bands whose views moved. Every number comes from ``pages/symbol_facts.py`` or a
builder the owning page already uses — this module holds the band assembly
(pure, tested in ``tests/test_symbol_page.py``) and the widgets.

**The fetch rule is the one that costs money.** A symbol the scanner covers is
answered entirely from cache. Anything else needs a ``dossier`` command on
``cmd:options`` — 4-5 Schwab calls against the proxy budget the 1-minute GEX
poll depends on. So a fetch is enqueued ONLY on navigation to a symbol and on
an explicit Refresh click, never by the poll timer (``should_enqueue`` says so,
and a source-level test pins that ``_poll`` cannot reach the enqueue at all).

No Highcharts, deliberately — the Desk's call: every chart is one click from
the page that owns it, and its absence sidesteps the hidden-mount and missing-
ResizeObserver traps outright.

Private only: it enqueues commands, which the public process refuses, so it is
NOT in ``live_screens.SCREENS``.

**On the page kit since 2026-09-19** (the consistency standard,
``docs/plans/2026-09-19-app-ui-consistency-design.md``): the header line carries
the name and the Updated stamp, the ticker field has a LABEL rather than a
placeholder standing in for one, and the two controls are kit buttons. The
page's own console ground, its condensed display face and its whole neutral
text ladder are gone; every colour that encodes a READING stays — the coverage
chip's tones, the IV-vs-HV band, the signed day change, the Bull/Bear quadrant,
the composite-score band, the stale-row dimming and the Vol Rank bar.

⚠ **The stamp reads ``options:matrix``, NOT this symbol's dossier.** A dossier
is written once and never republished, and a SCANNED symbol has no dossier at
all, so a stamp on ``cache:options:dossier:<SYMBOL>`` would read "Waiting for
data" on exactly the names this page covers best. The per-symbol chip
(``SCANNED HH:MM`` / ``FETCHED HH:MM``) answers that other question and stays.
"""
import screen_names
import datetime as _dt
import logging
from urllib.parse import quote as _quote
from zoneinfo import ZoneInfo

import bus_client
import shell as _shell
from nicegui import run, ui

from pages import bullbear as _bb
from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import desk as _desk
from pages import news_view as _news
from pages import symbol_facts as sf
from pages import ui_kit as kit
from pages import fmt as _fmt
from pages.fmt import num as _num  # the ONE copy (pages/fmt.py)
from pages.structure import (flip_read, regime_word, structure_map,
                             structure_positions, walls_trustworthy)
from pages.options import handoff as _handoff
from pages.options.paper import dte_from_expiration
from pages.options import persistence as _persistence
from pages.options import scanner as _scanner
from pages.options import svg as _svg
from pages.options.overlay import LOAD_TIMEOUT_SEC, build_loading_overlay
# The four CHROMATIC console tokens are READINGS — a coverage state, an
# IV-vs-HV band — and they survive the console's surface vocabulary. Its
# neutral text ladder does not: a text step is surface wherever it lives.
from pages.options.theme import (CARD, CON_ACCENT, CON_NEG, CON_POS, CON_WARN,
                                 LABEL, MUTED, THEME)
from pages.ui_guard import guard, guard_async
from shared.symbols import clean_symbol

log = logging.getLogger(__name__)

ROUTE = "/symbol"
_CT = ZoneInfo("America/Chicago")
_DASH = "—"

# ── the fetch decision ──────────────────────────────────────────────────────
NAVIGATE, REFRESH, POLL = "navigate", "refresh", "poll"
_FETCH_TRIGGERS = (NAVIGATE, REFRESH)
NO_QUOTE, FETCH_FAILED = "no_quote", "fetch_failed"   # dossier.py's two words


def should_enqueue(coverage, trigger, *, have_dossier=False, feed_cold=False,
                   current=False):
    """Whether this ``trigger`` may spend a ``dossier`` fetch on ``coverage``.

    * ``poll`` — and anything unrecognised — NEVER enqueues. A clock must not
      be what spends Schwab calls.
    * A **scanned** symbol never enqueues: the cache holds every fact, and the
      merge rule would prefer the cache over the fetch anyway.
    * A **cold options feed** enqueues nothing: the service that would answer
      the fetch is the one that has not published.
    * On **navigation**, a dossier the service still holds (``have_dossier`` —
      see ``reusable_dossier``) is reused; the 15-minute TTL exists so a repeat
      lookup spends nothing, and only the page can decide not to ask.
    * **Refresh** is the explicit re-fetch — except of a dossier that is
      ``current`` (``dossier_is_current``): the service would drop that fetch
      as a duplicate, so the page must not send it.
    """
    if trigger not in _FETCH_TRIGGERS or feed_cold:
        return False
    if not sf.needs_fetch(coverage):
        return False
    if trigger == REFRESH and current:
        return False
    return not (trigger == NAVIGATE and have_dossier)


# ⚠ A MIRROR of ``services/options_svc/handlers.py`` ``DOSSIER_DEDUP_SEC``: the
# service skips a dossier fetch for a symbol whose key was written under this
# many seconds ago (unless that write was a ``fetch_failed``). Tier 1 cannot
# import the service, so the number is restated here, and
# ``shared/tests/test_cross_tier_mirrors.py`` fails if the two drift. A Refresh
# inside the window would be a silent no-op server-side — the version never
# moves, and the page would sit on FETCHING and then claim a look-up "still
# queued" that is not queued at all.
DOSSIER_DEDUP_SEC = 60


def _age_seconds(stamp, *, naive_zone):
    """Seconds since ISO ``stamp``, or None. A naive stamp is read in
    ``naive_zone`` — UTC for the envelope's write time, Central for
    ``fetched_at`` — and an aware one is compared as the instant it names."""
    try:
        when = _dt.datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=naive_zone)
    return (_dt.datetime.now(_dt.timezone.utc) - when).total_seconds()


def dossier_is_current(dossier, written_at=None):
    """Whether the service would drop a Refresh of this dossier as a duplicate.

    The service's own rule (``handlers._recent_dossier``): written under
    ``DOSSIER_DEDUP_SEC`` ago and not a ``fetch_failed``. It measures the
    ENVELOPE's write time, so ``written_at`` — the view's ``:ts`` stamp, the
    same instant — is used when the page has it. Without it the page falls back
    to ``fetched_at``, NAIVE CENTRAL, which is stamped when the fetch STARTS and
    so reads a few seconds older than the write: the fallback errs toward
    sending a Refresh the service may drop, never toward refusing one it would
    run. A future stamp or anything unreadable is not current.
    """
    if not isinstance(dossier, dict) or not dossier:
        return False
    if dossier.get("error") == FETCH_FAILED:
        return False
    age = None
    if written_at:
        age = _age_seconds(written_at, naive_zone=_dt.timezone.utc)
    if age is None:
        age = _age_seconds(dossier.get("fetched_at"), naive_zone=_CT)
    return age is not None and 0 <= age < DOSSIER_DEDUP_SEC


def reusable_dossier(dossier):
    """A cached dossier navigation should reuse rather than re-fetch.

    A ``no_quote`` result IS reusable — a typo will not start quoting in a
    minute, and must not re-spend on every visit. A ``fetch_failed`` one is not:
    it records an outage, and the next visit may well succeed."""
    return isinstance(dossier, dict) and dossier.get("error") != FETCH_FAILED


def fetch_command(raw):
    """The ``dossier`` command for ``raw``, or None when the allow-list refuses.

    ``shared.symbols.clean_symbol`` is the SAME allow-list the service applies:
    the symbol becomes part of a Redis key name there, so the page never builds
    a command for anything it would reject."""
    sym = clean_symbol(raw)
    return None if sym is None else {"type": "dossier", "args": {"symbol": sym}}


def dossier_view(raw):
    """``options:dossier:<SYMBOL>`` (the service's ``dossier_key`` without the
    ``cache:`` prefix bus_client adds), or None for a rejected symbol."""
    sym = clean_symbol(raw)
    return None if sym is None else f"options:dossier:{sym}"


# ── the poll ────────────────────────────────────────────────────────────────
# Every SHARED view, polled as ONE batch (the Desk's rule: a new view joins this
# tuple, never a poller of its own). The symbol's own dossier view is appended
# per page by ``poll_views``, since it is per-symbol.
VIEWS = ("options:matrix", "options:scan_funnel", "options:scan_day",
         "options:gex_status",
         "options:flow_alerts", "options:paper_account", "options:paper_trades",
         "options:captured",
         "sentiment:regime", "sentiment:bullbear", _news.VIEW, _news.VIEW_SEC)

# What the header's Updated stamp reads. ⚠ NOT this symbol's dossier: that key
# is written ONCE per look-up and never republished, and a scanned symbol has
# no dossier at all — a stamp on it would read "Waiting for data" on exactly
# the names this page covers best. The matrix is what most of the bands lean
# on, and it is published on a schedule, which is what makes ``stale=True``
# honest. The per-symbol chip answers the other question.
HEADER_VIEW = "options:matrix"

# Stands in for this page's ``options:dossier:<SYMBOL>`` in ``REGION_VIEWS``.
DOSSIER = "options:dossier"

# Big: the day union runs to megabytes by the close, so it is read through
# ``bus_client.read_gated`` rather than a plain read.
SCAN_DAY = "options:scan_day"

_BOOK_VIEWS = tuple(view for _tag, view, _key in sf.BOOK_VIEWS)

# Which views each band depends on — a repaint touches only the bands whose
# inputs moved. Coverage (scanned / collected / unknown) reads the matrix and
# the funnel, so every fact band depends on both.
REGION_VIEWS = {
    "header": ("options:matrix", "options:scan_funnel", DOSSIER),
    # gex_status GATES the cached walls (see gex_freshness), as on the Desk.
    "structure": ("options:matrix", "options:scan_funnel", DOSSIER,
                  "options:gex_status"),
    "volatility": ("options:matrix", "options:scan_funnel", DOSSIER),
    "context": ("sentiment:regime", "sentiment:bullbear",
                "options:matrix", "options:scan_funnel", DOSSIER),
    "signals": (SCAN_DAY,),
    "flow": ("options:flow_alerts",),
    # The whole feed, private only: this page is not a public screen, so it
    # reads ``news:feed`` (the Desk's ``bus_key`` is what swaps the key there).
    # Headlines and the SEC items are split at the producer; an insider buy on
    # the symbol is dossier material, so the band reads ``news:sec`` too.
    "news": (_news.VIEW, _news.VIEW_SEC),
    "positions": _BOOK_VIEWS,
}

POLL_SEC = 2.0

# The first read runs OFF the event loop, on a one-shot timer this soon after
# the page builds. Measured 2026-09-18: the seed read of all twelve views (then;
# eleven since the driver book was removed)
# against a 3.98 MB day union takes a median 37.6 ms (fakeredis, real
# bus_client path), nearly all of it JSON parse — past the ~20 ms a render may
# block the loop every other tab shares.
SEED_DELAY_SEC = 0.01


def poll_views(symbol, *, public=False):
    """The shared ``VIEWS`` plus this symbol's dossier view (none if rejected).

    ``public``: the website's set. No books (they are the OWNER's positions)
    and no dossier: a dossier exists only for a ticker the owner looked up, so
    reading one would publish what the owner is looking at. The news views stay
    under their app names here; :func:`bus_key` swaps the keys they are read at."""
    if public:
        return tuple(v for v in VIEWS if v not in _BOOK_VIEWS)
    view = dossier_view(symbol)
    return VIEWS if view is None else VIEWS + (view,)


# The website reads the news feed's PUBLIC views (feeds flagged public in
# config/news.toml): the private pair is readable by that process too, so
# what keeps it off the website is this map (CLAUDE.md, the public screens).
_PUBLIC_NEWS = {_news.VIEW: _news.VIEW_PUBLIC,
                _news.VIEW_SEC: _news.VIEW_SEC_PUBLIC}


def bus_key(view, *, public=False):
    """The Redis view ``view`` is read at: on the website, the news feed's
    public pair; everything else is its own name."""
    return _PUBLIC_NEWS.get(view, view) if public else view


def regions_for(changed, symbol):
    """The bands to repaint for the set of ``changed`` views.

    This symbol's dossier view maps to the ``DOSSIER`` token; any other
    symbol's dossier view is not this page's and repaints nothing."""
    own = dossier_view(symbol)
    tokens = set()
    for v in changed:
        if v == own:
            tokens.add(DOSSIER)
        elif not str(v).startswith(DOSSIER + ":"):
            tokens.add(v)
    return {region for region, deps in REGION_VIEWS.items()
            if tokens.intersection(deps)}


def today_ct():
    """Today in CENTRAL time — the basis the day envelope is stamped with."""
    return _scanner.today_ct()


# ── the header chip ─────────────────────────────────────────────────────────
# A finite set of tones, each a fixed class (the Tailwind-first rule). The four
# chromatic ones are the coverage STATE and are data; ``muted`` is the absence
# of one, so it takes the app's muted text rather than a console grey.
CHIP_TONES = {"pos": CON_POS, "accent": CON_ACCENT, "warn": CON_WARN,
              "neg": CON_NEG, "muted": MUTED}


def _hhmm(stamp):
    """``HH:MM`` of an ISO timestamp, or None when there is no time in it."""
    try:
        return _dt.datetime.fromisoformat(str(stamp)).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def coverage_chip(symbol, coverage, dossier, *, pending=False, raw="",
                  feed_cold=False, scanned_at=None, queued=False,
                  current=False, public=False):
    """``{"label", "tone", "message"}`` for the header.

    The three absences the design separates never share a sentence: a symbol
    Schwab did not quote (``no_quote`` — "check the symbol"), a fetch that could
    not reach Schwab at all (``fetch_failed`` — an outage, and the ticker may be
    fine, so it NEVER says "check the symbol"), and a ticker the allow-list
    refused before anything was asked.

    ``feed_cold``: the options feed has not published, so nothing on this page
    can be fetched and "try Refresh" would be a promise Refresh cannot keep —
    those lines say the shared cold-feed sentence instead.

    ``scanned_at`` is the scan funnel's own ``timestamp``: a SCANNED chip names
    the scan's time, so after the close Vol Rank and IV/HV do not read as
    current.

    ``public``: the website looks nothing up, so a symbol the app neither scans
    nor collects is simply not covered there, and no line offers a Refresh.
    """
    tone = CHIP_TONES
    if symbol is None:
        text = str(raw or "").strip()
        if not text:
            return {"label": "", "tone": tone["muted"],
                    "message": "Type a ticker to open its dossier."}
        return {"label": "NOT FOUND", "tone": tone["neg"],
                "message": f"{text[:24]} is not a ticker symbol."}
    if coverage == sf.SCANNED:
        when = _hhmm(scanned_at) if scanned_at else None
        return {"label": f"SCANNED {when}" if when else "SCANNED",
                "tone": tone["pos"], "message": ""}
    if public and coverage != sf.COLLECTED:
        if feed_cold:
            # No matrix or funnel: coverage is unknown, not absent.
            return {"label": "NO DATA", "tone": tone["muted"],
                    "message": _copy.WAITING_OPTIONS}
        return {"label": "NOT COVERED", "tone": tone["muted"],
                "message": f"{symbol} isn't one of the symbols this site "
                           "follows."}
    d = dossier if isinstance(dossier, dict) else None
    error = d.get("error") if d else None
    if pending:
        return {"label": "FETCHING", "tone": tone["accent"],
                "message": f"Fetching {symbol}…"}
    if queued and d is None:
        # The 30 s backstop fired, but the request is still on the stream:
        # options_svc runs ONE consumer on cmd:options, and a dossier queued
        # behind a whole-chain Strategy Finder scan (26-40 s) outlasts it. The
        # poll picks the answer up when it lands. Inviting Refresh here would
        # queue a second paid fetch behind the first.
        return {"label": "QUEUED", "tone": tone["muted"],
                "message": (f"The look-up for {symbol} is still queued behind "
                            "other work — it will appear here when the "
                            "service answers.")}
    if error == FETCH_FAILED:
        return {"label": "FETCH FAILED", "tone": tone["warn"],
                "message": (_copy.WAITING_OPTIONS if feed_cold else
                            f"Couldn't fetch {symbol} — the quote feed didn't "
                            "answer. Try Refresh in a minute.")}
    if coverage == sf.COLLECTED:
        # A collected symbol HAS a quote (it has a matrix row), so a fetch's
        # no-quote is moot here rather than a verdict on the ticker.
        when = _hhmm(d.get("fetched_at")) if d and error is None else None
        label = f"COLLECTED · FETCHED {when}" if when else "COLLECTED"
        return {"label": label, "tone": tone["accent"],
                "message": _current_line(when) if current and when else ""}
    if error == NO_QUOTE:
        return {"label": "NOT FOUND", "tone": tone["neg"],
                "message": f"No quote for {symbol} — check the symbol"}
    if d is not None:
        when = _hhmm(d.get("fetched_at"))
        return {"label": f"FETCHED {when}" if when else "FETCHED",
                "tone": tone["accent"],
                "message": _current_line(when) if current and when else ""}
    return {"label": "NO DATA", "tone": tone["muted"],
            "message": (_copy.WAITING_OPTIONS if feed_cold else
                        f"No reading for {symbol} yet — try Refresh.")}


def _current_line(when):
    """A Refresh inside the dedup window: nothing was sent, and why."""
    return f"Fetched {when} — already current."


def gamma_link_allowed(coverage):
    """Whether the Structure band may link to Dealer Positioning.

    ⚠ Only for a symbol the collector already polls (scanned or collected).
    The Gamma page adds whatever it is handed to its picker and points the
    shared sticky ``cache:options:gamma`` slot at it; the service then
    refreshes that symbol every GEX tick. A collected symbol's refresh reuses
    the tick's own chain. Any other symbol has no tick chain, so every refresh
    is a fresh Schwab chain fetch — one a minute, all session, until someone
    picks another symbol. A link that starts that must not be drawn."""
    return coverage in (sf.SCANNED, sf.COLLECTED)


FIND_TRADES_LABEL = "Find trades"
FINDER_ROUTE = "/options/swing"


def finder_allowed(sym, coverage, dossier):
    """Whether the header may offer "Find trades" — a hand-off that opens the
    Strategy Finder on this symbol and runs its scan at once
    (``handoff.send_to_swing``, the Trade Plan's existing path).

    Only for a symbol with a real quote: one the collector polls, or one whose
    look-up came back with a price. Unlike the Dealer Positioning link this
    starts no recurring cost — a Finder scan is one-shot, and a chain listing
    more than 30 expirations asks before fetching — so the gate is about not
    sending anyone to a scan that cannot work: a pending look-up, an unknown
    ticker (``no_quote``) and an outage (``fetch_failed``) all withhold it."""
    if not sym:
        return False
    if coverage in (sf.SCANNED, sf.COLLECTED):
        return True
    return isinstance(dossier, dict) and dossier.get("error") is None \
        and _num(dossier.get("spot")) is not None


def timeout_applies(token, current):
    """Whether a fetch timeout minted for request ``token`` may clear the page's
    pending state while request ``current`` is the latest. Only its own: an
    older 30 s timer firing mid-way through a newer fetch must be a no-op."""
    return token == current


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


def absence_message(symbol, chip, feed_cold, empty_line):
    """What a fact band says when it has nothing to draw.

    The chip's own sentence wins when it explains the gap (fetching / not found
    / fetch failed / a rejected ticker); then a cold options feed; and only then
    the band's own "nothing here" line — a dead feed and a quiet tape must never
    read alike."""
    if symbol is None or chip.get("label") in ("FETCHING", "NOT FOUND",
                                               "FETCH FAILED"):
        return chip.get("message") or _DASH
    if feed_cold:
        return _copy.WAITING_OPTIONS
    return empty_line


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


def _em_text(v):
    f = _num(v)
    return _DASH if f is None else f"±${f:,.2f}"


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


# The news feed has published nothing — the ONE shared sentence, which the
# Desk's headlines strip shows too.
WAITING_NEWS = _copy.WAITING_NEWS
# The band's line when the symbol itself does not clean.
NEWS_NO_SYMBOL = "No headlines for this symbol in the feed."


def _newest_first(r):
    # ``age_min`` is None for an unparseable stamp: those sort last.
    age = r.get("age_min")
    return (age is None, age if age is not None else 0.0)


def news_band(symbol, news_env, now, sec_env=None):
    """The newest headlines AND SEC items (``news:sec``) that NAME the symbol,
    merged newest first — or the cold-feed / quiet line. ``now`` decides each
    row's "today" and time (``news_view.rows``). The band is cold only when
    BOTH views are; SEC items still show while the headline feed is cold.

    ⚠ A row's ``title`` is PLAIN TEXT from a third-party feed; the painter
    draws it through ``ui.link`` / ``ui.label`` only, and links it only when
    ``href`` (``desk.news_href``: http(s) or nothing) is set."""
    sym = clean_symbol(symbol)
    envs = [e for e in (news_env, sec_env) if isinstance(e, dict)]
    if not envs:
        return {"message": WAITING_NEWS, "rows": []}
    if not sym:
        # The allow-list refused it: name no symbol rather than print "None"
        # or echo text the allow-list rejected.
        return {"message": NEWS_NO_SYMBOL, "rows": []}
    # A blank title would draw an empty link, so it is dropped — and the cap
    # applies AFTER that, or untitled items would use up the band's rows.
    merged = [r for env in envs
              for r in _news.for_symbol(env, sym, now=now, limit=None)]
    merged.sort(key=_newest_first)          # stable: ties keep feed order
    rows = [dict(r, title=r["title"].strip())
            for r in merged if r["title"].strip()][:_news.SYMBOL_LIMIT]
    if not rows:
        return {"message": f"No headlines for {sym} in the feed.", "rows": []}
    return {"message": "", "rows": [
        dict(r, source=" · ".join(r["sources"]),
             href=_desk.news_href(r["url"])) for r in rows]}


# Which books the manage cycle's rescue overlay tags (the Desk's ``BOOKS``):
# the automated paper account. The ledger and the captured tape are never
# inspected, so their rows print an em-dash, not "OK".
_RESCUE_BOOKS = ("account",)
_BOOK_LABEL = {"account": "PAPER ACCOUNT", "ledger": "LEDGER",
               "captured": "CAPTURED"}


def position_band(symbol, books):
    """Open rows in the symbol across all three books, or the absence line."""
    sym = clean_symbol(symbol)
    books = books if isinstance(books, dict) else {}
    if all(books.get(v) is None for v in _BOOK_VIEWS):
        return {"message": _copy.WAITING_OPTIONS, "rows": []}
    rows = sf.position_rows(sym, books)
    if not rows:
        return {"message": f"No open position in {sym}.", "rows": []}
    out = []
    for p in rows:
        tagged = p["book"] in _RESCUE_BOOKS
        dte = dte_from_expiration(p.get("expiration"))
        out.append({
            "book": p["book"], "book_label": _BOOK_LABEL.get(p["book"], p["book"]),
            "strategy": _desk.strategy_label(p.get("strategy") or p.get("type")),
            "strikes": _desk.strikes_text(p),
            "expiry": _desk.expiry_text({"expiration": p.get("expiration"),
                                         "dte": dte}),
            "quantity": _num(p.get("quantity")),
            "unrealized": _num(p.get("unrealized_pnl")),
            "rescue_state": p.get("rescue_state") if tagged else None,
            "heat": _num(p.get("heat")) if tagged else None,
            "flag": _desk.position_flag(p.get("rescue_state"),
                                        rescue_tagged=tagged),
        })
    return {"message": "", "rows": out}


# ── widgets ─────────────────────────────────────────────────────────────────
# The app's own ladder, brightest first. The console's went with its ground: a
# text step, a hairline and a link are SURFACE wherever they live. What is not
# here is every colour that encodes a reading — those sit in ``CHIP_TONES``,
# ``_BAND_CLASS`` and the builders the owning pages already export.
_P = THEME["palette"]
_FAINT = f"text-[{_P['icon']}]"                  # a chip's own label
_RULE = f"border-[{_P['card_border']}]"          # a band's hairline, a row's
# The app's one link colour — ``pages/options/swing.py``'s precedent.
_LINK = (f"text-[12px] tracking-[.06em] cursor-pointer text-[{_P['focus']}] "
         f"hover:underline self-start")
_LINE = f"text-[13px] leading-snug {LABEL}"
_SUB = f"text-[11px] leading-snug {MUTED}"
_CHIP = "text-[11px] tracking-[.14em] px-2 py-[2px] rounded-[6px] border"
_ROW = f"w-full items-center gap-x-3 gap-y-1 flex-wrap py-[6px] border-b {_RULE}"

# The classes ``_desk.signed_class`` can return, derived from the function
# rather than restated beside it. A day change is DATA and the Desk owns its
# colours, so a literal ``remove=`` set here would silently stop clearing the
# old class the moment that page's own palette moves.
_SIGNED_CLASSES = " ".join(sorted({_desk.signed_class(v)
                                   for v in (1.0, -1.0, None)}))


def _band(title, links=(), *, tour=None):
    """A card with a section title; returns the body column the painter clears.

    ``links`` is ``((label, handler, route), ...)``; a link is drawn only when
    this process can navigate to ``route``. ``tour`` is the card's page-tour
    mark (``kit.tour_mark``), if the website's tour points at it."""
    with ui.column().classes(f"{CARD} w-full min-w-0 gap-2") as card:
        if tour:
            kit.tour_mark(card, tour)
        kit.section_title(title).classes(f"w-full border-b {_RULE} pb-2")
        body = ui.column().classes("w-full min-w-0 gap-1")
        if links:
            with ui.row().classes("gap-4 flex-wrap pt-1"):
                for label, handler, route in links:
                    if _shell.can_navigate(route):
                        ui.label(f"→ {label}").classes(_LINK).on(
                            "click", guard(handler))
    return body


def _go_route(route):
    return lambda *_: _shell.navigate_to(route)


def render(symbol=None):
    """Mount the dossier for ``symbol`` (the ``?symbol=`` query parameter).

    ⚠ ``symbol`` arrives from a URL anyone can type. It goes through
    ``shared.symbols.clean_symbol`` — the same allow-list the service applies —
    before it names a view, a command or a Redis key; anything refused renders
    the not-found state and enqueues nothing.
    """
    raw = "" if symbol is None else str(symbol)
    sym = clean_symbol(raw)
    # The WEBSITE's build (live.neuralstrike.co): read-only, and only what the
    # app publishes for everyone. No look-up (a Schwab fetch) and no Refresh;
    # no Find trades or Expected Move, whose hand-offs go through a stash every
    # visitor would share; no "Your position" band; no dossier, no books and no
    # private news (see poll_views / bus_key). Gated on the PROCESS.
    _public = _shell.is_public()
    _may_enqueue = _shell.may_enqueue()
    views = poll_views(sym, public=_public)
    keys = {v: bus_key(v, public=_public) for v in views}
    own_view = None if _public else dossier_view(sym)
    refresh_btn = finder_btn = pos_body = None
    state = {"versions": {}, "data": {}, "pending": False,
             "refreshing": False, "fetch_seq": 0, "timeout_timer": None,
             "seeded": False, "seeding": False, "cold_painted": False,
             "queued": False, "current": False, "current_timer": None,
             "scan_day_memo": {}}

    overlay = build_loading_overlay()

    @guard
    def _open_typed():
        # Defined before the frame because ``kit.symbol_field`` takes the load
        # handler at BUILD time. ``inp`` is bound below and read here only when
        # the reader presses Enter or tabs out, which is long after.
        text = str(inp.value or "").strip()
        if text:
            _shell.navigate_to(f"{ROUTE}?symbol={_quote(text)}")

    with kit.page() as page_col:
        # ⚠ ``HEADER_VIEW``, never ``own_view``. A dossier is written once and
        # never republished, and a scanned symbol has none at all, so a stamp on
        # this symbol's own key would read "Waiting for data" on the names this
        # page covers best. ``options:matrix`` is what most bands lean on, it is
        # published round the clock, and it is in neither
        # ``alerts.RTH_ONLY_VIEWS`` nor ``alerts.STALE_OVERRIDES`` — so
        # ``stale=True`` ages it on the thresholds the nav badge already uses.
        kit.header(screen_names.name("/symbol"), view=HEADER_VIEW, stale=True)

        # ── header card: the page's SUBJECT ──────────────────────────────────
        # The ticker, its price and its coverage are not page chrome; they are
        # what this screen is about, so they keep their own row under the
        # header line.
        with kit.tour_mark(ui.column().classes(f"{CARD} w-full gap-2"), "ticker-subject"):
            with ui.row().classes("w-full items-center gap-x-4 gap-y-2 flex-wrap"):
                inp = kit.symbol_field(label="Ticker", value=sym or raw, on_load=_open_typed)
                ui.label(sym or _DASH).classes(
                    f"text-[26px] font-bold tracking-[.06em] leading-none "
                    f"{LABEL}")
                spot_lbl = ui.label(_DASH).classes(
                    f"text-[20px] tabular-nums leading-none {LABEL}")
                day_lbl = ui.label("").classes(
                    "text-[14px] tabular-nums leading-none")
                chip_lbl = ui.label("").classes(_CHIP)
                ui.element("div").classes("grow")
                # ONE flex item, never two: the header row wraps, and on a
                # phone two separate buttons can split across lines and strand
                # Refresh at the left edge under the price. Refresh is page
                # state; Find trades is the page's one main action — the only
                # control that takes the reader somewhere to act — so it is the
                # primary and sits rightmost.
                if not _public:
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        refresh_btn = kit.button("Refresh", kind="secondary",
                                                 icon="refresh")
                        finder_btn = kit.button(FIND_TRADES_LABEL,
                                                kind="primary", icon="search")
                        finder_btn.set_visibility(False)  # until a quote is known
            # The one status line: what the coverage chip means in a sentence.
            msg_lbl = kit.status_line()

        # ── bands ────────────────────────────────────────────────────────────
        with ui.element("div").classes(
                "grid grid-cols-1 lg:grid-cols-2 gap-4 w-full"):
            struct_body = _band("Structure", tour="ticker-structure")
            # Filled by _paint_structure once coverage is KNOWN — the link is
            # drawn only for a collected symbol (gamma_link_allowed), so a
            # dead link is never on screen, not even for the first paint.
            with struct_body.parent_slot.parent:
                gamma_slot = ui.row().classes("gap-4 flex-wrap pt-1")
            vol_body = _band("Volatility", () if _public else (
                # The stash carries the symbol, as send_to_gamma does above; a
                # bare navigate opened Expected Move on whatever it last showed.
                ("Expected Move",
                 lambda *_: _handoff.send_to_expected_move({"symbol": sym}),
                 "/options/expected-move"),), tour="ticker-volatility")
        ctx_body = _band("Context", (
            ("Bull / Bear Map", _go_route("/sentiment/bullbear"),
             "/sentiment/bullbear"),), tour="ticker-context")
        with ui.element("div").classes(
                "grid grid-cols-1 lg:grid-cols-2 gap-4 w-full"):
            sig_body = _band("Today's signals", (
                (screen_names.name("/options/scanner"), _go_route("/options/scanner"),
                 "/options/scanner"),), tour="ticker-signals")
            flow_body = _band("Flow alerts", (
                ("Flow Alerts", _go_route("/options/flow"), "/options/flow"),),
                tour="ticker-flow")
        news_body = _band("In the news", (
            ("Market News", _go_route("/news"), "/news"),), tour="ticker-news")
        if not _public:
            pos_body = _band("Your position", (
                ("Paper Ledger", _go_route("/options/paper"), "/options/paper"),
                ("Rescue", _go_route("/options/rescue"), "/options/rescue")))

    # ── state readers ────────────────────────────────────────────────────────
    def _d(view):
        return state["data"].get(view)

    def _coverage():
        return sf.symbol_coverage(sym, _d("options:matrix"),
                                  _d("options:scan_funnel"))

    def _feed_cold():
        # BOTH halves of coverage: a warm matrix beside a cold funnel reads every
        # watchlist name COLLECTED, and would pay to fetch what the next scan is
        # about to publish for free.
        return (_d("options:matrix") is None
                or _d("options:scan_funnel") is None)

    def _merged():
        cached = sf.cached_facts(sym, _d("options:matrix"),
                                 _d("options:scan_funnel"))
        return sf.merge_facts(cached, _d(own_view) if own_view else None)

    def _chip():
        funnel = _d("options:scan_funnel")
        return coverage_chip(sym, _coverage(),
                             _d(own_view) if own_view else None,
                             pending=state["pending"], raw=raw,
                             feed_cold=_feed_cold(),
                             scanned_at=(funnel.get("timestamp")
                                         if isinstance(funnel, dict) else None),
                             queued=state["queued"],
                             current=state["current"], public=_public)

    # ── painters ─────────────────────────────────────────────────────────────
    def _paint_header():
        facts = _merged()["facts"]
        chip = _chip()
        spot_lbl.text = _desk.fmt_price(facts["spot"])
        day_lbl.text = (_desk.fmt_signed_pct(facts["day_pct"])
                        if facts["day_pct"] is not None else "")
        day_lbl.classes(remove=_SIGNED_CLASSES,
                        add=_desk.signed_class(facts["day_pct"]))
        chip_lbl.text = chip["label"]
        chip_lbl.classes(remove=" ".join(set(CHIP_TONES.values())),
                         add=chip["tone"])
        chip_lbl.set_visibility(bool(chip["label"]))
        msg_lbl.text = chip["message"]
        msg_lbl.set_visibility(bool(chip["message"]))
        if finder_btn is not None:
            finder_btn.set_visibility(_finder_ok())

    def _absent(body, empty_line):
        with body:
            kit.empty(absence_message(sym, _chip(), _feed_cold(),
                                      empty_line))

    def _finder_ok():
        return (finder_btn is not None and finder_allowed(sym, _coverage(),
                               _d(own_view) if own_view else None)
                and _shell.can_navigate(FINDER_ROUTE))

    @guard
    def _to_finder(*_):
        # Re-checked at click time: the quote can change after a paint.
        if _finder_ok():
            _handoff.send_to_swing(sym)

    if finder_btn is not None:
        finder_btn.on_click(_to_finder)

    @guard
    def _to_gamma(*_):
        # Re-checked at click time too: coverage can change after a paint.
        if gamma_link_allowed(_coverage()):
            _handoff.send_to_gamma(sym)

    def _paint_gamma_link():
        gamma_slot.clear()
        if (sym is not None and gamma_link_allowed(_coverage())
                and _shell.can_navigate("/options/gamma")):
            with gamma_slot:
                ui.label("→ Dealer Positioning").classes(_LINK).on(
                    "click", _to_gamma)

    def _paint_structure():
        _paint_gamma_link()
        struct_body.clear()
        merged = _merged()
        s = structure_band(merged["facts"],
                           freshness=gex_freshness(_d("options:gex_status")),
                           source=merged["source"],
                           fetched_at=merged["fetched_at"])
        if sym is None or not s["has_any"]:
            _absent(struct_body, f"No dealer structure read for {sym}.")
            return
        with struct_body:
            if s["pos"] is not None:
                structure_map(s["pos"])
            if s["put_wall"] is not None or s["call_wall"] is not None:
                with ui.row().classes("w-full justify-between gap-2"):
                    for key, word in (("put_wall", "put wall"),
                                      ("call_wall", "call wall")):
                        if s[key] is not None:
                            ui.label(f"{word} {_desk.fmt_price(s[key])}").classes(
                                f"{_SUB} tabular-nums")
            if s["walls_note"]:
                ui.label(s["walls_note"]).classes(_SUB)
            if s["walls_withheld"]:
                ui.label(s["withheld_reason"]).classes(_SUB)
            side = s["side"]
            flip_line = f"flip {_desk.fmt_price(s['flip'])}"
            if side:
                flip_line = f"{side} flip ({s['distance']:.2f}%) · " + flip_line
            ui.label(flip_line).classes(
                f"{_LINE} {_desk.flip_side_class(side)}")
            ui.label(f"net GEX {s['net_gex_text']} · {s['regime_word']}"
                     + (f" · {s['setup']}" if s["setup"] else "")).classes(_SUB)

    def _paint_volatility():
        vol_body.clear()
        facts = _merged()["facts"]
        v = volatility_band(facts)
        if sym is None or all(x is None for x in (
                v["iv_rank"], v["atm_iv"], facts["current_iv"],
                facts["hv_current"])):
            _absent(vol_body, f"No volatility read for {sym}.")
            return
        with vol_body:
            with ui.row().classes("items-center gap-3 flex-wrap"):
                ui.label("Vol Rank").classes(_SUB)
                if v["iv_rank"] is not None:
                    ui.html(_svg.gradient_bar_svg(v["iv_rank"]))
                    ui.label(f"{v['iv_rank']:.0f}").classes(
                        f"{_LINE} tabular-nums")
                else:
                    ui.label(_DASH).classes(_LINE)
            ui.label(v["iv_hv_text"]).classes(f"{_LINE} {v['band_class']}")
            atm = v["atm_iv"]
            with ui.row().classes("items-baseline gap-2"):
                ui.label(f"ATM IV {_desk.fmt_iv(atm)}").classes(_LINE)
                if v["iv_state"] and v["iv_state"] != "na":
                    ui.label(str(v["iv_state"])).classes(
                        f"text-[12px] {_desk.iv_state_class(v['iv_state'])}")
            ui.label(f"Expected move {_em_text(v['em_day'])} day · "
                     f"{_em_text(v['em_week'])} week").classes(_SUB)

    def _paint_context():
        ctx_body.clear()
        merged = _merged()
        c = context_band(sf.context_facts(sym, _d("sentiment:regime"),
                                          _d("sentiment:bullbear")))
        facts = merged["facts"]
        with ctx_body:
            with ui.row().classes("w-full items-baseline gap-x-6 gap-y-1 flex-wrap"):
                reg = c["regime"]
                # ONE cold-feed line for the row: both the regime and the map
                # come from the sentiment feed, and saying so twice reads as
                # two separate faults.
                waiting = False
                if reg:
                    ui.label(reg["line"]).classes(
                        f"{_LINE} font-semibold {_desk.regime_tone(reg)}"
                    ).tooltip(reg.get("tip") or "")
                else:
                    ui.label(_copy.WAITING_SENTIMENT).classes(_SUB)
                    waiting = True
                if sym is None:
                    pass                # the header already says why
                elif c["on_map"]:
                    if c["place"]:
                        ui.label(c["place"]).classes(_LINE)
                    ui.label(c["quadrant_label"] or _DASH).classes(
                        f"{_CHIP} {_bb.quadrant_class(c['quadrant'])}")
                    if c["rank_text"]:
                        ui.label(c["rank_text"]).classes(
                            f"{_LINE} tabular-nums")
                elif _d("sentiment:bullbear") is None:
                    if not waiting:
                        ui.label(_copy.WAITING_SENTIMENT).classes(_SUB)
                else:
                    ui.label(f"{sym} is not on the Bull / Bear map.").classes(_SUB)
            if sym is not None:
                ui.label(earnings_line(facts["earnings_date"],
                                       facts["earnings_status"],
                                       today_ct())).classes(_LINE)

    def _paint_signals():
        sig_body.clear()
        if sym is None:
            _absent(sig_body, "")
            return
        band = signal_band(sym, _d(SCAN_DAY), today_ct())
        with sig_body:
            if not band["rows"]:
                kit.empty(band["message"])
                return
            for s in band["setups"]:
                ui.label(f"{s['what']} · {s['detail']}").classes(_SUB)
            for r in band["rows"]:
                row_cls = f"{_ROW} {_scanner.STALE_ROW_CLASS}" if r["stale"] else _ROW
                with ui.row().classes(row_cls):
                    ui.label(r["list"]).classes(f"{_CHIP} {_FAINT}")
                    ui.label(f"{r['what']} {r['strikes']}".strip()).classes(_LINE)
                    ui.label(_desk.expiry_text(r)).classes(f"{_SUB} tabular-nums")
                    if r["score"] is not None:
                        ui.label(f"{r['score']:.0f}").classes(
                            f"text-[12px] px-2 rounded {LABEL} tabular-nums "
                            f"{r['score_class']}")
                    ui.label(r["seen_since"]).classes(f"{_SUB} tabular-nums")
                    ui.label(r["score_trend"]).classes(
                        f"text-[12px] tabular-nums {r['trend_class']}")
                    if r["spark"]:
                        ui.html(r["spark"]).classes(f"text-[{_P['focus']}]")
                    if r["stale"]:
                        ui.label(f"dropped {r['stale_since']}".strip()).classes(_SUB)

    def _paint_flow():
        flow_body.clear()
        if sym is None:
            _absent(flow_body, "")
            return
        band = flow_band(sym, _d("options:flow_alerts"))
        with flow_body:
            if not band["rows"]:
                kit.empty(band["message"])
                return
            for r in band["rows"]:
                with ui.row().classes(_ROW):
                    ui.label(r["time"]).classes(f"{_SUB} tabular-nums")
                    ui.label(r["kind"]).classes(f"{_LINE} {r['tone']}".strip())
                    ui.label(r["detail"]).classes(_SUB)

    def _paint_news():
        news_body.clear()
        if sym is None:
            _absent(news_body, "")
            return
        band = news_band(sym, _d(_news.VIEW), _dt.datetime.now(_CT),
                         sec_env=_d(_news.VIEW_SEC))
        with news_body:
            if not band["rows"]:
                kit.empty(band["message"])
                return
            for r in band["rows"]:
                # ⚠ Third-party PLAIN TEXT: ``ui.link`` / ``ui.label`` escape
                # it. Never ``ui.html``.
                with ui.row().classes(_ROW):
                    ui.label(r["when"] or _DASH).classes(
                        f"{_SUB} tabular-nums whitespace-nowrap shrink-0")
                    ui.label(r["source"] or _DASH).classes(
                        f"text-[11px] leading-snug {_FAINT} "
                        f"whitespace-nowrap shrink-0")
                    title = r["title"] or _DASH
                    if r["href"]:
                        ui.link(title, r["href"], new_tab=True).classes(
                            f"{_LINE} min-w-0 truncate no-underline "
                            f"hover:underline")
                    else:
                        ui.label(title).classes(f"{_LINE} min-w-0 truncate")

    def _paint_positions():
        if pos_body is None:
            return                      # the website builds no position band
        pos_body.clear()
        if sym is None:
            _absent(pos_body, "")
            return
        band = position_band(sym, {v: _d(v) for v in _BOOK_VIEWS})
        with pos_body:
            if not band["rows"]:
                kit.empty(band["message"])
                return
            for r in band["rows"]:
                with ui.row().classes(_ROW):
                    ui.label(r["book_label"]).classes(f"{_CHIP} {_FAINT}")
                    ui.label(f"{r['strategy']} {r['strikes']}").classes(_LINE)
                    ui.label(r["expiry"]).classes(f"{_SUB} tabular-nums")
                    if r["quantity"] is not None:
                        ui.label(f"×{_fmt.plain(r['quantity'])}").classes(
                            f"{_SUB} tabular-nums")
                    ui.label(_desk.fmt_money(r["unrealized"])).classes(
                        f"text-[13px] tabular-nums "
                        f"{_desk.signed_class(r['unrealized'])}")
                    ui.label(r["flag"]).classes(_desk.flag_chip_class(r["flag"]))

    painters = {"header": _paint_header, "structure": _paint_structure,
                "volatility": _paint_volatility, "context": _paint_context,
                "signals": _paint_signals, "flow": _paint_flow,
                "news": _paint_news, "positions": _paint_positions}

    def _release_refresh():
        """Give Refresh back, then re-apply the page's own rule.

        Called from THREE places, because the answer to a Refresh does not
        arrive in the click coroutine: it lands on the bus in ``_paint``, or it
        never lands and ``_fetch_timeout`` is the backstop. ``_on_refresh``'s
        ``finally`` covers only the case where nothing was sent.
        ``kit.set_busy(btn, False)`` ENABLES, so the page's own "nothing to
        refresh without a symbol" rule is re-applied after it."""
        if refresh_btn is None:
            return
        kit.set_busy(refresh_btn, False)
        refresh_btn.set_enabled(sym is not None)

    def _paint(payloads, regions=None):
        state["data"].update(payloads)
        if own_view in payloads and payloads[own_view] is not None \
                and state["pending"]:
            state["pending"] = False
            overlay.hide()
            _release_refresh()
        todo = regions if regions is not None else regions_for(
            set(payloads), sym)
        for region in REGION_VIEWS:            # a stable paint order
            if region in todo:
                painters[region]()

    # ── reads ────────────────────────────────────────────────────────────────
    def _read_one(view):
        """``(payload, version)`` — the day union through ``read_gated``."""
        if view == SCAN_DAY:
            payload, _changed = bus_client.read_gated(view,
                                                      state["scan_day_memo"])
            memo = state["scan_day_memo"].get("state")
            return payload, (memo[0] if memo else None)
        return bus_client.read_full(keys.get(view, view))

    def _read_all():
        return {v: _read_one(v) for v in views}

    def _seed(pairs):
        payloads = {}
        for v, (payload, version) in pairs.items():
            payloads[v] = payload
            state["versions"][v] = version
        _paint(payloads, regions=set(REGION_VIEWS))

    # ── the fetch — navigation and Refresh ONLY ──────────────────────────────
    def _enqueue_fetch(trigger):
        """Enqueue ONE dossier fetch if ``should_enqueue`` allows it.

        The only request site on the page. Its callers pass the trigger
        literally, and the poll is not one of them."""
        if not _may_enqueue:
            return False
        cmd = fetch_command(sym)
        if cmd is None or state["pending"]:
            return False
        have = reusable_dossier(_d(own_view))
        if not should_enqueue(_coverage(), trigger, have_dossier=have,
                              feed_cold=_feed_cold(),
                              current=state["current"]):
            return False
        bus_client.request("options", cmd)
        state["pending"] = True
        state["queued"] = False
        state["current"] = False
        state["fetch_seq"] += 1
        overlay.show(f"Fetching {sym}…")
        _paint_header()
        # One live backstop per page: the previous request's timer is cancelled,
        # and each timer is keyed to its own request anyway (timeout_applies),
        # so an older 30 s timer can never clear a newer fetch.
        if state["timeout_timer"] is not None:
            state["timeout_timer"].cancel()
        token = state["fetch_seq"]
        # Parented explicitly: a Refresh runs from an event handler, and the
        # timer must land in THIS page whatever slot that handler runs in.
        with page_col:
            state["timeout_timer"] = ui.timer(
                LOAD_TIMEOUT_SEC, lambda: _fetch_timeout(token), once=True)
        return True

    @guard
    def _fetch_timeout(token):
        # The backstop: the answer never came (service busy or down). Drop the
        # overlay and let the chip say there is no reading yet.
        if state["pending"] and timeout_applies(token, state["fetch_seq"]):
            state["pending"] = False
            state["queued"] = True
            overlay.hide()
            _release_refresh()
            _paint({}, regions=set(REGION_VIEWS))

    # ── handlers ─────────────────────────────────────────────────────────────
    # ``_open_typed`` is defined above the frame: ``kit.symbol_field`` takes it
    # at build time and wires Enter and tab-out itself.

    @guard_async
    async def _on_refresh():
        # Claimed BEFORE the first await: the read below yields, and a second
        # tap in that window used to reach the enqueue too — a second 4-5-call
        # fetch. A tap while a fetch is still in flight is likewise a no-op.
        if state["refreshing"] or state["pending"] or not state["seeded"]:
            return
        state["refreshing"] = True
        # The button carries its own spinner from here. It is NOT released in
        # the ``finally`` when a fetch went out: that answer arrives over the
        # bus, so the release belongs to ``_paint`` and to the 30 s backstop.
        kit.set_busy(refresh_btn)
        try:
            pairs, written_at = await run.io_bound(_read_for_refresh)
            _seed(pairs)
            # Inside the service's dedup window a fetch would be dropped, so it
            # is not sent: the cache was just re-read, and the chip says the
            # dossier is already current. Chosen over disabling Refresh, which
            # would need a countdown to not read as broken — and Refresh still
            # has a job here (it re-reads every view).
            _mark_current(dossier_is_current(_d(own_view), written_at))
            _enqueue_fetch("refresh")
        finally:
            state["refreshing"] = False
            if not state["pending"]:
                # Nothing was sent (a scanned symbol, or one the service would
                # drop as a duplicate): there is nothing to wait for.
                _release_refresh()

    def _read_for_refresh():
        written_at = bus_client.read_meta(own_view)[1] if own_view else None
        return _read_all(), written_at

    def _mark_current(current):
        state["current"] = bool(current)
        if state["current_timer"] is not None:
            state["current_timer"].cancel()
            state["current_timer"] = None
        if current:
            # The line is true only inside the window; drop it when it ends.
            with page_col:
                state["current_timer"] = ui.timer(
                    DOSSIER_DEDUP_SEC, lambda: _mark_current(False), once=True)
        _paint_header()

    if refresh_btn is not None:
        refresh_btn.on_click(_on_refresh)
        refresh_btn.set_enabled(sym is not None)
        # The coroutine itself, for tests: on_click wraps it in NiceGUI's event
        # dispatch, which a test cannot await (the inputs._symbol_load_last
        # shape).
        refresh_btn._symbol_refresh = _on_refresh

    @guard_async
    async def _poll():
        """ONE batched version probe; payloads read only for views that moved.

        Deliberately cannot fetch: a fetch spends Schwab calls, and only a
        navigation or a Refresh click may do that."""
        if not state["seeded"]:
            # The first read failed (Redis down at build) or is still running.
            # Retrying it IS this tick's job — the page must recover when Redis
            # returns, not sit on its cold lines until a reload.
            try:
                await _initial_load()
            except Exception:           # noqa: BLE001 — logged, retried in 2 s
                log.debug("symbol page: first read still failing",
                          exc_info=True)
            return
        vers = await run.io_bound(bus_client.read_versions,
                                  [keys[v] for v in views])
        vers = {v: vers.get(keys[v]) for v in views}
        changed = [v for v in views
                   if vers.get(v) is not None
                   and vers.get(v) != state["versions"].get(v)]
        if not changed:
            return
        payloads = {}
        for v in changed:
            payload, version = await run.io_bound(_read_one, v)
            payloads[v] = payload
            # ⚠ The ENVELOPE's version, never the probed one (read_gated's own
            # rule). cache_set bumps {key}:ver a round-trip BEFORE it writes the
            # payload, so the probe can see v1 while this read returns nothing.
            # Stored as v1, every later probe would match and the payload —
            # a dossier is written ONCE and never republished — would never be
            # read: FETCHING, then a Refresh that pays for a second fetch.
            state["versions"][v] = version
        _paint(payloads)

    @guard_async
    async def _initial_load():
        """First paint: every band once, cold ones included, so each shows its
        OWN placeholder — then the one navigation fetch, if the cache cannot
        answer. Off the loop (see SEED_DELAY_SEC)."""
        if state["seeding"] or state["seeded"]:
            return                      # one first read at a time, and once
        state["seeding"] = True
        try:
            pairs = await run.io_bound(_read_all)
        except Exception:
            # Never blank bands: paint every band from NO data, which is the
            # cold-feed wording each already has — once, not every retry.
            if not state["cold_painted"]:
                state["cold_painted"] = True
                _paint({}, regions=set(REGION_VIEWS))
            raise
        finally:
            state["seeding"] = False
        _seed(pairs)
        state["seeded"] = True
        # The navigation's own fetch, even when it lands on a poll's retry: a
        # page opened during a Redis blip still gets its one look-up, and only
        # this one (seeded is set, so it cannot recur).
        _enqueue_fetch("navigate")

    ui.timer(SEED_DELAY_SEC, _initial_load, once=True)
    ui.timer(POLL_SEC, _poll)
