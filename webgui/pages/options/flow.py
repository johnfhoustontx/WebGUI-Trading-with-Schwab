"""Flow Alerts: today's unusual trades, by symbol and half hour.

The options service detects its flow alerts on each 1-min GEX tick (premium
crossover, contract-level unusual activity, dealer gamma-regime flip, outsized
delta, and the HIRO hedging-flow model's surge and reversal), pushes the ones
configured to push to the phone, and publishes a day-scoped rolling list. This
is the durable view of that list.

This module holds the page and the words and shares the Desk and the Symbol page
also read (``alert_rows``, ``sides_bar``, ...). The by-symbol page is
``flow_alerts_model`` (what it says), ``flow_alerts_panel`` (how it is drawn)
and ``flow_alerts_picks`` (what a click may change). Tier-1: no engine or
service imports.

⚠ The Updated stamp is NOT ``stale``-aware: this view is published when an alert
fires, so a quiet tape leaves it legitimately old and calling that stale would
report a working feed as broken.

Design: docs/plans/2026-12-24-flow-alerts-by-symbol-design.md
"""
from __future__ import annotations

from .theme import FILL_NEG, FILL_POS, TXT_NEG, TXT_POS
import screen_names
import datetime as _dt
import time
from zoneinfo import ZoneInfo

from pages import fmt as _fmt    # the shared numeric vocabulary (``num``)
from shared.symbols import clean_symbol

from . import flow_alerts_model as _model
from . import flow_alerts_panel as _panel
from . import flow_alerts_picks as _picks
from . import flow_parts as _parts
from . import flow_replay as _replay
from .panel_events import event_value

VIEW = "options:flow_alerts"

_CT_TZ = ZoneInfo("America/Chicago")


# ⚠ The two gamma sides had to move WITH their kind. "Hedging flipped · To
# positive" would read worse than the name it replaced: "to positive" is only
# interpretable once you already know the subject is gamma sign, and that is
# precisely the word the new kind name takes away.
#
# The call/put four are untouched, and deliberately literal. For those rows this
# page can say WHICH SIDE traded and never who initiated — Schwab publishes no
# time-and-sales tape to this app — so "Call" must keep meaning the contract
# class and nothing more.
#
# ⚠ The HIRO sides are the one exception, and an honest one only because they
# are a MODEL: options_svc infers each print's initiator from where it sits
# against the quote and turns that into the stock dealers would have to trade
# to hedge it. "Dealers buying" is that model's estimate, not an observed trade,
# and the row's own text and the help guide say so.
_SIDE_LABEL = {"calls_over": "Calls over", "puts_over": "Puts over",
               "call": "Call", "put": "Put",
               "to_positive": "Now damping", "to_negative": "Now amplifying",
               "dealers_buying": "Dealers buying", "dealers_selling": "Dealers selling",
               "to_buying": "Now buying", "to_selling": "Now selling"}

# Direction → a FIXED Tailwind class (the finite-set mapping the UI standard
# requires — never a computed color, never an inline style).
_TONE_POS = TXT_POS   # the theme's one pair (audit UI-02)
_TONE_NEG = TXT_NEG
_TONE_NEUTRAL = "text-slate-300"
# big_delta measures exposure changing hands, not a bullish/bearish claim (option
# volume is unsigned) — it gets its own hue rather than reusing pos/neg.
_TONE_BIG_DELTA_CALL = "text-violet-400"
_TONE_BIG_DELTA_PUT = "text-fuchsia-400"
_TONE = {
    ("crossover", "calls_over"): _TONE_POS,
    ("crossover", "puts_over"): _TONE_NEG,
    ("uoa", "call"): _TONE_POS,
    ("uoa", "put"): _TONE_NEG,
    # A gamma flip to POSITIVE means dealer hedging damps volatility, to NEGATIVE
    # that it amplifies it — constructive vs risky rather than bullish vs bearish,
    # but the same two colors carry it.
    ("gamma_flip", "to_positive"): _TONE_POS,
    ("gamma_flip", "to_negative"): _TONE_NEG,
    ("big_delta", "call"): _TONE_BIG_DELTA_CALL,
    ("big_delta", "put"): _TONE_BIG_DELTA_PUT,
    # Dealers BUYING stock to hedge is upward pressure on price; selling, downward.
    ("hiro_surge", "dealers_buying"): _TONE_POS,
    ("hiro_surge", "dealers_selling"): _TONE_NEG,
    ("hiro_flip", "to_buying"): _TONE_POS,
    ("hiro_flip", "to_selling"): _TONE_NEG,
}


SESSION_LABEL = "≈ Session"
AFTER_LABEL = "≈ Since alert"


def alert_kind_label(a):
    return _model.TYPE_LABEL.get((a or {}).get("type"), "Flow")


def side_label(a):
    return _SIDE_LABEL.get((a or {}).get("side"), "")


def tone_class(a):
    d = a or {}
    return _TONE.get((d.get("type"), d.get("side")), _TONE_NEUTRAL)


def _money(v):
    """Compact dollars: $2.13M / $400.00K / $912.00. '' when unusable."""
    return "" if _fmt.num(v) is None else _fmt.money_short(v)   # audit UI-08


def _hiro_money(v):
    """Signed dollars with a B form ($SPX hedging runs to billions): $2.40B /
    -$310.00M / -$4.00k. '' when unusable. Page-local: Tier 1 cannot import the
    service's formatter. A value that ROUNDS to zero carries no sign — "-$0.00"
    would read as a direction the number does not have."""
    v = _fmt.num(v)
    if v is None:
        return ""
    if abs(v) >= 999_500_000:            # rounds to >= $1.00B -> use the B form
        body = f"${abs(v)/1e9:.2f}B"
    else:
        body = _money(abs(v))
    return ("-" + body) if v < 0 and body != "$0.00" else body


def _approx(money):
    """``≈`` in front of a modelled dollar figure. A negative takes a space
    (``≈ -$310.00M``) so the sign stays legible rather than fusing with the
    ``≈`` into one glyph-cluster; a positive takes none (``≈$2.40B``)."""
    return f"≈ {money}" if money.startswith("-") else f"≈{money}"


# Every HIRO detail cell ends with this. The Desk's flow panel and the Symbol
# page draw ``detail``, not the alert's own text, so the "this is a model"
# qualifier must ride the detail or those two surfaces lose it.
_HIRO_MODEL = "model"


def _hiro_detail(d):
    """The two HIRO detail cells. A missing or non-finite reading DROPS its
    clause rather than printing an invented zero ("0% unlabelled", "spot 0");
    the headline dollar figure is the one thing the row cannot do without.
    Dollar figures carry ``≈`` and the cell ends in "model": every number here
    is an estimate of hedging nobody observed."""
    if d.get("type") == "hiro_surge":
        impact = _fmt.num(d.get("impact"))
        if impact is None:
            return ""
        head = _approx(_hiro_money(abs(impact)))
        window = _fmt.num(d.get("window_min"))
        if window is not None and window > 0:
            head += f" in {_fmt.plain(window)} min"
        parts = [head]
        mult = _fmt.num(d.get("mult"))
        if mult is not None:
            parts.append(f"{_fmt.ratio(mult)}× normal")
        share = _fmt.num(d.get("unclassified_share"))
        if share is not None:
            parts.append(f"{share:.2%} unlabelled")
        parts.append(_HIRO_MODEL)
        return " · ".join(parts)
    cum = _fmt.num(d.get("cum"))
    if cum is None:
        return ""
    parts = [f"running total {_approx(_hiro_money(cum))}"]
    spot = _fmt.num(d.get("spot"))
    if spot is not None:
        parts.append(f"spot {_fmt.price(spot)}")
    parts.append(_HIRO_MODEL)
    return " · ".join(parts)


def _exp_short(expiry, dte):
    if dte == 0:
        return "0DTE"
    try:
        _, m, d = str(expiry).split("-")
        int(m), int(d)
        return _fmt.expiry(expiry)
    except (AttributeError, TypeError, ValueError):
        return str(expiry or "")


def alert_detail(a):
    """The type-specific detail cell. Total — missing fields yield ''."""
    d = a or {}
    t = d.get("type")
    try:
        if t == "crossover":
            cp, pp = _money(d.get("call_prem")), _money(d.get("put_prem"))
            if not cp or not pp:
                return ""
            return f"{cp} calls vs {pp} puts"
        if t == "uoa":
            if d.get("strike") is None or d.get("volume") is None:
                return ""
            cp = "C" if d.get("side") == "call" else "P"
            return (f"{_exp_short(d.get('expiry'), d.get('dte'))} "
                    f"{float(d['strike']):.2f}{cp} · "
                    f"{int(d['volume']):,} vol / {int(d.get('oi') or 0):,} OI "
                    f"({float(d.get('vol_oi') or 0):.2f}×) · {_money(d.get('premium'))}")
        if t == "gamma_flip":
            spot, flip = d.get("spot"), d.get("flip")
            if spot is None or flip is None:
                return ""
            return f"spot {float(spot):,.2f} vs flip {float(flip):,.2f}"
        if t == "big_delta":
            if d.get("strike") is None or d.get("delta_notional") is None:
                return ""
            cp = "C" if d.get("side") == "call" else "P"
            pct = d.get("pct_of_gross")
            pct_txt = f"{float(pct):.2%}" if isinstance(pct, (int, float)) else "—"
            return (f"{_exp_short(d.get('expiry'), d.get('dte'))} "
                    f"{float(d['strike']):.2f}{cp} · "
                    f"{_money(d.get('delta_notional'))} · {pct_txt} of gross")
        if t in ("hiro_surge", "hiro_flip"):
            return _hiro_detail(d)
    except (TypeError, ValueError):
        return ""
    return ""


def fmt_time(ts):
    """Unix seconds → Central 'HH:MM:SS'. '' when unusable."""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return ""
    try:
        return _dt.datetime.fromtimestamp(ts, tz=_CT_TZ).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


def _share_pct(a):
    """big_delta's share of its symbol's gross delta-notional as a NUMBER (35.0 =
    35%), or None for other alert types and for a missing or invalid share."""
    if not isinstance(a, dict) or a.get("type") != "big_delta":
        return None
    p = a.get("pct_of_gross")
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return None
    return round(float(p) * 100, 2)


def _hiding():
    """True when this render must hide non-public alerts: on the public
    origin. Imported lazily, as ``render`` does."""
    import shell as _shell
    return _shell.hides_non_public()


def _shown(alerts):
    """The alerts THIS render may display. While hiding (see ``_hiding``) an
    alert the service stamped ``public: False`` (HIRO until ``[hiro].public`` is
    on) is dropped; an alert with no ``public`` key stays, which is every older
    type. Otherwise the list comes back UNCHANGED.

    This is the one filter: ``alert_rows`` (the Flow page, the Desk panel and
    its speech, the Symbol band) and ``fragment`` both go through
    it, so a hidden alert cannot reach a published row OR count here."""
    if not isinstance(alerts, list) or not _hiding():
        return alerts
    return [a for a in alerts
            if not (isinstance(a, dict) and a.get("public") is False)]


def alert_rows(view, sides=None):
    """Display rows, NEWEST FIRST. The service appends oldest-first.

    ``sides`` is the ``cache:options:flow_sides`` payload, ALREADY passed
    through :func:`sides_view_shown` by the caller; each row's ``sides`` is the
    bought / sold estimate for its contract, or ``""``.

    Total over a missing/malformed view — ``render()`` does no validation."""
    alerts = (view or {}).get("alerts") if isinstance(view, dict) else None
    if not isinstance(alerts, list):
        return []
    estimates = _sides_contracts(sides, view.get("date"))
    rows = []
    for a in _shown(alerts):
        if not isinstance(a, dict):
            continue
        entry = estimates.get(a.get("id"))
        sides, sides_after = sides_parts(entry)
        poll, stream = _entry_shares(entry)
        ts = a.get("ts")
        ts = ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
        rows.append({
            # row_key: a missing/duplicate id would collapse rows in the table,
            # so fall back to a positional key rather than an empty string.
            "id": a.get("id") or f"{a.get('symbol', '')}|{len(rows)}",
            "ts": ts,
            "time": fmt_time(ts),
            "age": "",                      # filled by the live age tick
            "symbol": a.get("symbol", ""),
            "kind": alert_kind_label(a),
            "_kind_key": a.get("type") or "",
            "side": side_label(a),
            # The contract itself, carried RAW for the Desk's spoken alert
            # (``voice.flow_phrase`` hardens them; ``detail`` below is the
            # printed form). Additive — no column declares them. They ride this
            # row rather than being read a second time out of the raw payload,
            # because two readers of one payload is how the documented
            # sectors-vs-rotation split happened. Absent for the alert kinds
            # that name no contract, and absent means ``None``: a ``dte`` of 0
            # means 0DTE, which is the last value to manufacture from a gap.
            "strike": a.get("strike"),
            "expiry": a.get("expiry"),
            "dte": a.get("dte"),
            # The alert's own dollar premium, raw (the Symbol Snapshot's flow
            # card prints it in its own column); None where the type has none.
            "premium": a.get("premium"),
            "detail": alert_detail(a),
            # The bought / sold ESTIMATE: the session's share, and on a second
            # line what has traded since the alert. Additive, like the three
            # above; "" for an alert that names no contract or has no tally.
            "sides": sides,
            "sides_after": sides_after,
            # The same two figures as bars (the cell), as raw shares (the Desk
            # draws its own, narrower bar from them), and the bought share as a
            # number, which is what the column sorts by. None, never a zero,
            # where there is no estimate.
            "sides_bar": sides_bar(poll),
            "sides_after_bar": sides_bar(stream, volume=True),
            "sides_shares": poll,
            "sides_after_shares": stream,
            "sides_bought": _bought_pct(poll),
            "share_pct": _share_pct(a),     # numeric %
            "text": a.get("text", ""),
            "_tone_class": tone_class(a),
            # Stamped by the service: an unvalidated alert the Desk must not
            # speak (``desk.fold_flow_arrivals``). Only a real True silences;
            # an alert with no flag speaks as it always has.
            "quiet": a.get("quiet") is True,
        })
    rows.reverse()
    return rows


# ── bought / sold (estimate) ─────────────────────────────────────────────────
# ``cache:options:flow_sides`` carries, per contract-level alert, the volume the
# options service labelled bought, sold or unlabelled: from the minute poll for
# the whole session, and from a stream of the contract after its alert. Schwab
# publishes no trade tape, so every figure here is an ESTIMATE and the screen
# says so: every figure is marked "≈" and the share nobody could label is always
# shown (the screen's word for it is "unknown"; the service's is ``unlabelled``),
# so a reading never looks better measured than it was.
# Design: docs/plans/2026-10-04-flow-alert-sides-design.md.
SIDES_VIEW = "options:flow_sides"
FOLLOWUP_VIEW = "options:flow_followup"


def shares(tally):
    """``{bought, sold, unlabelled}`` volumes as fractions of their total, plus
    that total as ``volume``. None for a tally that is missing a part, holds a
    non-number or a negative, or sums to nothing. PURE."""
    if not isinstance(tally, dict):
        return None
    parts = [_fmt.num(tally.get(k)) for k in ("bought", "sold", "unlabelled")]
    if any(p is None or p < 0 for p in parts):
        return None
    total = sum(parts)
    if total <= 0:
        return None
    b, s, u = parts
    return {"bought": b / total, "sold": s / total, "unlabelled": u / total,
            "volume": total}


def _share(fraction):
    return _fmt.pct(fraction * 100)


def sides_parts(entry):
    """One contract's estimate as ``(session, since_alert)`` text; either may
    be ``""``. ``entry`` is one value of the view's ``contracts`` map:
    ``{"poll": tally, "stream": tally}``.

    ``session`` is the whole day from the minute poll; ``since_alert`` is the
    stream, once it has volume. The two are never blended: they are different
    samples of different stretches of the day."""
    session = after = ""
    poll, stream = _entry_shares(entry)
    if poll is not None:
        session = (f"≈ bought {_share(poll['bought'])} · sold {_share(poll['sold'])}"
                   f" · unknown {_share(poll['unlabelled'])}")
    if stream is not None:
        # The unknown share is printed here too: neither figure may look
        # better measured than it was.
        after = (f"since the alert: bought {_share(stream['bought'])} · "
                 f"sold {_share(stream['sold'])} · "
                 f"unknown {_share(stream['unlabelled'])} of {stream['volume']:,.0f}")
    return session, after


def _entry_shares(entry):
    """``(session, since_alert)`` shares of one ``contracts`` entry; either is
    None without a usable tally. PURE."""
    if not isinstance(entry, dict):
        return None, None
    return shares(entry.get("poll")), shares(entry.get("stream"))


def _bought_pct(share):
    return None if share is None else round(share["bought"] * 100, 2)


# ── the bought / sold bar ────────────────────────────────────────────────────
# One bar per figure, split in proportion: bought, sold, unknown. The tone is a
# FIXED class per part (a finite map); the width is the documented
# continuous-value exception, one arbitrary class built from the share.
# ⚠ Green and red here mean BOUGHT and SOLD, never bullish and bearish: a put
# that was mostly bought is a red "Put" beside a green bar. That is why these
# are filled blocks while the Side column's call / put tone is coloured text.
_BAR_PARTS = (("bought", "Buy", FILL_POS),
              ("sold", "Sell", FILL_NEG),
              ("unlabelled", "Unknown", "bg-slate-600 text-slate-100"))
# How many characters of the bar's own font fit across the WHOLE bar, and the
# breathing room a segment's text needs. They follow the bar's pixel width and
# font size (``_BAR_TRACK`` / ``_BAR_SEG``), so they move only with those
# classes. A narrower bar passes its own count (the Desk does). Measured on the
# page harness: at 11px a figure is 40px and "Unknown 33.36%" 90px, so 46 is
# the largest count that still leaves a few pixels either side of every text.
BAR_CHARS = 46
_BAR_PAD_CHARS = 1


def sides_bar(share, *, chars=BAR_CHARS, volume=False):
    """One figure as a segmented bar: ``{"segs": [...], "beside": text}``, or
    None when ``share`` is (``share`` is :func:`shares`' result).

    Each segment is ``{"key", "cls", "text"}`` in the fixed order bought, sold,
    unknown; a part with no volume has no segment. A segment prints its word
    and figure ("Buy 47.92%") when that fits its width, the figure alone when
    only that fits, and nothing when it is a sliver. A sliver's figure moves to
    ``beside``, the text after the bar, so no share that traded is ever left
    unprinted. ``volume`` appends the contracts the figure covers ("of 1,016").
    PURE."""
    if share is None:
        return None
    segs, beside = [], []
    for key, word, tone in _BAR_PARTS:
        part = share[key]
        if part <= 0:
            continue
        figure = _share(part)
        full = f"{word} {figure}"
        room = part * chars - _BAR_PAD_CHARS
        text = full if len(full) <= room else figure if len(figure) <= room else ""
        if not text:
            beside.append(full)
        segs.append({"key": key, "text": text,
                     "cls": f"{tone} w-[{part * 100:.2f}%]"})
    if volume:
        beside.append(f"of {share['volume']:,.0f}")
    return {"segs": segs, "beside": " · ".join(beside)}


def _sides_contracts(sides, date):
    """The view's ``{alert id: entry}`` map, or ``{}`` when the view is absent,
    malformed, or from ANOTHER DAY. The view is only published once a contract
    is flagged, so a quiet morning still holds yesterday's; its date says so."""
    if not isinstance(sides, dict) or sides.get("date") != date:
        return {}
    contracts = sides.get("contracts")
    return contracts if isinstance(contracts, dict) else {}


def sides_view_shown(view):
    """``view`` if THIS render may show it, else None. While hiding (the public
    origin, a gallery capture) only a view the service stamped ``public: True``
    is shown; a missing flag is closed. Used for both ``flow_sides`` and
    ``flow_followup``.

    ⚠ Call it on the event loop, for the reason in :func:`_shown`."""
    if not _hiding():
        return view
    return view if isinstance(view, dict) and view.get("public") is True else None


#############################################
# THE PAGE
#############################################

# The reader's choice is stored as the alert types switched OFF, never those
# switched on: a type nobody had heard of when it was saved then arrives shown.
HIDDEN_KINDS_KEY = "flow_hidden_kinds"
UID = "flowalerts"
# One build per payload and picks, for every page open on this process.
_DAYS, _BUILT = _parts.LastFew(2), _parts.LastFew(8)


def fragment(payload, sides, before, picks, linked):
    """``(html, script data, known)`` of the page, and moves ``picks`` on to
    what is drawn. ``known`` is what a click may ask for next.

    ⚠ Call it on the event loop: whether this render hides a non-public alert or
    estimate is read from the client's request (:func:`_shown`). Every payload
    is shared with other tabs and is only read."""
    hiding = _hiding()
    sides, before = sides_view_shown(sides), sides_view_shown(before)
    day = _model.day_of(payload)
    alerts = _DAYS.get(payload, (hiding, day), lambda: _model.alerts_of(
        _shown(payload.get("alerts")) if isinstance(payload, dict) else None, day))
    known = _picks.settle(picks, alerts, _model.columns_of(day))
    state = "ready" if alerts else "quiet" if payload else "waiting"

    def build():
        contracts = _sides_contracts(sides, payload.get("date")) if alerts else {}
        rows = before if isinstance(before, dict) else {}
        return _panel.panel(
            alerts, {a.id: _entry_shares(contracts[a.id]) for a in alerts if a.id in contracts},
            _model.followup(rows.get("rows"), rows.get("date")),
            day=day, state=state, picks=picks, linked=linked, uid=UID)

    html, data = _BUILT.get(payload, (hiding, day, linked, dict(picks), sides, before), build)
    return html, data, known


def newest(view, sides, limit):
    """``[(alert, (session, since the alert) shares)]``, newest first: the first
    rows of the By time list, for the Desk. ``sides`` has been through
    :func:`sides_view_shown`, and this runs on the event loop as it does."""
    if not isinstance(view, dict):
        return []
    alerts = _model.alerts_of(_shown(view.get("alerts")), _model.day_of(view))
    contracts = _sides_contracts(sides, view.get("date"))
    return [(a, _entry_shares(contracts.get(a.id)))
            for a in _model.sorted_list(alerts, "time", True, {})[:max(0, int(limit))]]


def render():
    """Build Flow Alerts: one fragment, repainted when a view it reads moved or
    the reader picked something. Tier-1 (engine-free)."""
    import app_settings
    import bus_client
    import shell as _shell
    from nicegui import run, ui

    from pages import ui_kit as kit
    from pages.ui_guard import guard, guard_async

    from .handoff import GAMMA_ROUTE, send_to_gamma, take_pending_symbol
    from .replay_hold import ReplayHold

    linked = _shell.can_navigate(GAMMA_ROUTE)
    picks = _picks.start(app_settings.get(HIDDEN_KINDS_KEY),
                         symbol=take_pending_symbol("/options/flow"))
    hold = ReplayHold()
    views = (VIEW, SIDES_VIEW, FOLLOWUP_VIEW)
    state = {"vers": {}, "data": dict.fromkeys(views), "known": _picks.Known(),
             "sent": None, "opened": None}

    ui.add_css(_panel.CSS)
    with kit.page():
        kit.tour_mark(kit.header(screen_names.name("/options/flow"), view=VIEW).row, "flow-header")
        with kit.tour_mark(ui.element("div").classes("w-full"), "flow-detail"):
            box = kit.tour_mark(ui.html("").classes("w-full"), "flow-table")

    def _paint():
        hold.stop()         # whatever asked, this paint is the one that was due
        html, data, state["known"] = fragment(*(state["data"][v] for v in views), picks, linked)
        state["opened"] = data.get("open")
        if (html, data) == state["sent"]:
            return
        state["sent"] = (html, data)
        box.content = html
        # One tick later: the browser applies the markup on its own time, and a
        # script run at once would bind to the nodes it replaces.
        script = _panel.script(UID, data)
        ui.timer(0.05, guard(lambda: ui.run_javascript(script)), once=True)

    def _on_pick(event):
        def _on(e):
            if not _picks.apply(picks, event, e.args, state["known"], opened=state["opened"]):
                return
            if event == _picks.KIND_EVENT:
                app_settings.set(HIDDEN_KINDS_KEY, sorted(picks["saved"]))  # a no-op when public
            _paint()
        return guard(_on)

    def _open_gamma(e):
        """The symbol goes on to a chain fetch and a Redis key name: it must be
        one of today's, and one the app's ticker rule accepts."""
        symbol = _picks.checked(_picks.GAMMA_EVENT, e.args, state["known"])
        symbol = clean_symbol(symbol) if symbol else None
        if symbol:
            send_to_gamma(symbol)

    def _on_replay(e):
        word = event_value(e.args, ("on", "off"))
        if word == "on":
            hold.start(time.monotonic())
        elif word == "off" and hold.stop():
            _paint()

    # ``ui.on`` listens per client: one visitor's click reaches only their page.
    for event in _picks.PICK_EVENTS:
        ui.on(event, _on_pick(event))
    if linked:
        ui.on(_picks.GAMMA_EVENT, guard(_open_gamma))
    ui.on(_replay.REPLAY_EVENT, guard(_on_replay))

    def _read(vers):
        """Read each view whose version moved; True when one did. An empty
        answer leaves what is on screen, and is asked for again."""
        moved = False
        for view in views:
            if vers.get(view) is None or vers[view] == state["vers"].get(view):
                continue
            payload = bus_client.read_shared(view)
            if payload:
                state["data"][view], state["vers"][view], moved = payload, vers[view], True
        return moved

    @guard_async
    async def _poll():
        moved = await run.io_bound(lambda: _read(bus_client.read_versions(views)))
        now = time.monotonic()
        if (moved and not hold.defer(now)) or hold.overdue(now):
            _paint()

    _read(bus_client.read_versions(views))
    _paint()
    ui.timer(2.0, _poll)
