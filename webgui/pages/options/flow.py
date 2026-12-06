"""Flow Alerts — Tier-1 reader of cache:options:flow_alerts.

The options service detects its flow alerts on each 1-min GEX tick (premium
crossover, contract-level unusual activity, dealer gamma-regime flip, outsized
delta, and the HIRO hedging-flow model's surge and reversal), pushes the ones
configured to push to the phone, and publishes a day-scoped rolling list. Until this
page existed the webgui only chimed and toasted them, so a missed toast meant a
lost alert. This is the durable view: today's alerts, newest first.

Pure builders are module-level and NiceGUI-free for testing; ``render()`` mounts
the table and version-polls the bus. Tier-1: imports ONLY ``nicegui`` +
``bus_client`` + ``pages.*`` helpers — no engine/service imports.

Built on the page kit (``pages/ui_kit.py``, the 2026-09-19 consistency
standard): the header line carries the title and the Updated stamp, the filters
sit in a control bar, the status line carries counts only, and one region covers
the table a publish replaces. ⚠ The stamp is NOT ``stale``-aware: this view is
published when an alert fires, so a quiet tape leaves it legitimately old and
calling that stale would report a working feed as broken.
"""
from __future__ import annotations

from .theme import FILL_NEG, FILL_POS, TXT_NEG, TXT_POS
import screen_names
import datetime as _dt
from zoneinfo import ZoneInfo

from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import fmt as _fmt    # the shared numeric vocabulary (``num``)
from shared.symbols import clean_symbol

VIEW = "options:flow_alerts"

_CT_TZ = ZoneInfo("America/Chicago")

# ── the symbol opens that symbol's Dealer Positioning ───────────────────────
# ⚠ The click moved from the ROW to the SYMBOL CELL (the 2026-09-19 standard: a
# page with no detail panel links the cell that names the row, and leaves the
# row click alone — a whole row that navigates gives a reader nowhere safe to
# click). Mirrors ``matrix.py``'s dossier link, including the re-check in the
# handler: the event carries whatever the browser sent.
#
# Drawn only where ``shell.can_navigate`` says the route exists. On the public
# origin ``/options/gamma`` IS published (as ``/gamma``), so the link survives
# there — exactly as the row click did — while an origin serving no Dealer
# Positioning gets plain text instead of a link that leads nowhere.
GAMMA_EVENT = "open_gamma"
# No colour of its own — the cell keeps the table's text colour; the dotted
# underline and the pointer are the affordance (matrix.DOSSIER_LINK_CLASS).
_GAMMA_LINK_CLASS = ("cursor-pointer underline decoration-dotted underline-offset-4 "
                     "hover:decoration-solid")


def gamma_symbol_slot(linked):
    """The symbol cell: a link to that symbol's Dealer Positioning where the
    route exists, else plain text (the public screen). PURE."""
    if not linked:
        return '<q-td :props="props">{{ props.value }}</q-td>'
    return (
        '<q-td :props="props">'
        f'<span class="{_GAMMA_LINK_CLASS}" '
        f"@click.stop=\"() => $parent.$emit('{GAMMA_EVENT}', props.row.symbol)\">"
        "{{ props.value }}<q-tooltip>Open Dealer Positioning</q-tooltip></span>"
        "</q-td>")


# The words a reader sees, keyed by the words the service sends. The KEYS are
# the ``options_svc`` contract, the ``config/flow_alerts.toml`` section names and
# ``_TONE``'s own keys, and they do not change — that separation is what lets the
# label be chosen for the reader rather than for the detector.
#
# And these name the EVENT, not the detector. "Big delta · Call" said which of
# the four things the service runs produced the row; it said nothing about what
# the market did, which is the only reason the row is on screen.
# ⚠ Every one of these is a NOUN PHRASE, and "Hedging flip" is not a typo for
# "Hedging flipped". ``voice.flow_phrase`` builds its contract-less form as
# f"{kind} alert" — the form a gamma flip ALWAYS takes, since it names no
# contract — and a clause there speaks as "Hedging flipped alert, now damping."
# The two HIRO kinds follow the same rule, and the reversal is "Hedging
# reversal" — never "flip", which is already the gamma flip's word.
_KIND_LABEL = {"crossover": "Premium shift", "uoa": "Unusual volume",
               "gamma_flip": "Hedging flip", "big_delta": "Outsized bet",
               "hiro_surge": "Hedging surge", "hiro_flip": "Hedging reversal"}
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

# Colored cells bind the stamped ``_tone_class`` field via :class (Tailwind-first
# — no inline style). Raw <q-td> template, the scanner.py add_slot idiom.
_TONE_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._tone_class">{{ props.value }}</span>
  </q-td>
'''

# Share cell: render the numeric share_pct as "35%" (big_delta), or a muted dash
# for the other alert types (which carry no share).
_SHARE_SLOT = r'''
  <q-td :props="props" class="text-right">
    <span v-if="props.value != null">{{ Number(props.value).toFixed(2) }}%</span>
    <span v-else class="text-grey-6">—</span>
  </q-td>
'''


# Bought / sold cell: one segmented bar for the session's share, and under it a
# second for what has traded since the alert (only once the stream has volume).
# Two lines rather than one long one: on one line the stream figure pushed the
# table past the page. The bar is ``sides_bar``'s segments; the row's own text
# (``sides`` / ``sides_after``) is the hover, so all three shares can always be
# read in words. Sizes are fixed classes; only a segment's width and tone are
# data, and both arrive as classes stamped on the row.
#
# ⚠ Two nested rows, and the nesting is the point. The outer one never wraps,
# so the label stays left of its bar. The inner one holds the bar and the text
# printed beside it and DOES wrap, onto a line under the bar's own left edge
# rather than under the label. ``flex-nowrap`` is explicit because Quasar's own
# ``.flex`` wraps.
#
# The inner row's floor (460px = the bar, the gap and 152px) is what decides
# WHEN it wraps. With real summaries this table is wider than the page and
# scrolls sideways (measured on the harness at 1,700px), and a table that
# overflows gives a wrappable cell only its minimum. With no floor that
# minimum is the bar alone, so every text beside a bar dropped a line and a
# row with two bars stood four lines tall. 152px holds the usual text ("Unknown
# 10.00% · of 12,400"); the rare longer one (two slivers and a volume) wraps.
_BAR_ROW = "flex flex-nowrap items-start gap-2 py-[2px]"
_BAR_GROUP = "flex flex-wrap items-center gap-x-2 gap-y-[2px] min-w-[460px]"
_BAR_LABEL = "shrink-0 whitespace-nowrap text-[11px] leading-5 text-grey-6"
_BAR_TRACK = "flex flex-nowrap h-5 w-[300px] shrink-0 overflow-hidden rounded"
_BAR_SEG = ("h-full min-w-0 overflow-hidden whitespace-nowrap text-center "
            "text-[11px] font-medium leading-5 tabular-nums")
_BAR_BESIDE = "whitespace-nowrap text-[11px] leading-5 text-grey-6"
# The label column is as wide as the longer of the two labels, so the two bars
# of one cell start on the same pixel.
_BAR_LABEL_WIDE = f"{_BAR_LABEL} w-[78px]"
SESSION_LABEL = "≈ Session"
AFTER_LABEL = "≈ Since alert"


def _bar_line(bar, tip, label, label_class=_BAR_LABEL):
    """One labelled bar of a table cell, as a Vue fragment. ``bar`` and ``tip``
    are ROW FIELD names: the bar's segments and the words behind them. PURE."""
    return (
        f'<div v-if="props.row.{bar}" class="{_BAR_ROW}">'
        f'<span class="{label_class}">{label}</span>'
        f'<div class="{_BAR_GROUP}">'
        f'<div class="{_BAR_TRACK}">'
        f'<div v-for="s in props.row.{bar}.segs" :key="s.key" '
        f'class="{_BAR_SEG}" :class="s.cls">{{{{ s.text }}}}</div>'
        f'<q-tooltip>{{{{ props.row.{tip} }}}}</q-tooltip></div>'
        f'<span v-if="props.row.{bar}.beside" class="{_BAR_BESIDE}">'
        f'{{{{ props.row.{bar}.beside }}}}</span>'
        '</div></div>')


_SIDES_SLOT = (
    '<q-td :props="props">'
    + _bar_line("sides_bar", "sides", SESSION_LABEL, _BAR_LABEL_WIDE)
    + _bar_line("sides_after_bar", "sides_after", AFTER_LABEL, _BAR_LABEL_WIDE)
    + '</q-td>')
# The Previous session panel has one figure per row, so its bar carries the
# estimate mark and nothing else.
_FOLLOWUP_SIDES_SLOT = (
    '<q-td :props="props">' + _bar_line("sides_bar", "sides", "≈") + '</q-td>')


def alert_kind_label(a):
    return _KIND_LABEL.get((a or {}).get("type"), "Flow")


def side_label(a):
    return _SIDE_LABEL.get((a or {}).get("side"), "")


def tone_class(a):
    d = a or {}
    return _TONE.get((d.get("type"), d.get("side")), _TONE_NEUTRAL)


def _money(v):
    """Compact dollars: $2.13M / $400.00k / $912.00. '' when unusable."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    a = abs(v)
    if a >= 999_500:            # rounds to >= $1.00M -> use the M form
        return f"${v/1e6:.2f}M"
    if a >= 1e3:
        return f"${v/1e3:.2f}k"
    return f"${v:,.2f}"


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


def age_text(ts, now):
    """How long ago the alert fired: 'just now' / '2m ago' / '1h 14m ago'.

    Clamped at zero — a ts slightly in the future (service/GUI clock skew) reads
    'just now', never a negative age."""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return ""
    try:
        secs = now.timestamp() - float(ts)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return ""
    if secs < 60:
        return "just now"
    mins = int(secs // 60)
    if mins < 60:
        return f"{mins}m ago"
    return f"{mins // 60}h {mins % 60}m ago"


def _share_pct(a):
    """big_delta's share of its symbol's gross delta-notional as a NUMBER (35.0 =
    35%), for the sortable Share column. None for other alert types / a missing or
    invalid share — so the column stays blank there and sorts them to one end."""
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
    its speech, the Symbol band) and ``status_text``'s count both go through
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
            "share_pct": _share_pct(a),     # numeric % for the sortable Share column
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


def sides_text(entry):
    """:func:`sides_parts` on ONE line, for a reader with no room for two."""
    return " · ".join(p for p in sides_parts(entry) if p)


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


# ── previous session: opened or closed ───────────────────────────────────────
# The next session's open interest for each contract flagged yesterday. The
# change, as a share of that day's volume, says whether the volume mostly
# opened new positions or closed old ones. A finite map of the service's
# verdict codes to whole words; an unknown code reads as no reading.
_VERDICT_WORDS = {
    "opened": "Mostly opened",
    "closed": "Mostly closed",
    "mixed": "Mixed, or traded within the day",
    "expired": "Expired — no reading",
    "none": "No reading",
}
_VERDICT_WAITING = "Waiting for today's open interest"
FOLLOWUP_CAPTION = (
    "Open interest the morning after, for each contract flagged in the previous "
    "session. If it rose by at least half of that day's volume, the volume "
    "mostly opened new positions; if it fell by as much, it mostly closed old "
    "ones. An estimate. A contract that expired on its alert day has no reading.")


def _count(v):
    f = _fmt.num(v)
    return _fmt.NO_READING if f is None else f"{f:,.0f}"


def _followup_contract(r):
    strike = _fmt.num(r.get("strike"))
    if strike is None or r.get("side") not in ("call", "put"):
        return ""
    cp = "C" if r["side"] == "call" else "P"
    return f"{_exp_short(r.get('expiry'), None)} {strike:.2f}{cp}".strip()


def followup_rows(view):
    """Display rows for the Previous session panel, in the order the alerts
    fired. Total over a missing or malformed view; a row that is not a dict is
    skipped."""
    rows = (view or {}).get("rows") if isinstance(view, dict) else None
    if not isinstance(rows, list):
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        verdict = r.get("verdict")
        ratio = _fmt.num(r.get("oi_ratio"))
        entry = {"poll": {
            "bought": r.get("poll_bought"), "sold": r.get("poll_sold"),
            "unlabelled": r.get("poll_unlabelled")}}
        poll, _ = _entry_shares(entry)
        out.append({
            "id": r.get("alert_id") or f"row|{len(out)}",
            "symbol": r.get("symbol", ""),
            "contract": _followup_contract(r),
            "kind": (alert_kind_label({"type": r.get("alert_type")})
                     if r.get("alert_type") else ""),
            "volume": _fmt.num(r.get("volume")),
            "sides": sides_text(entry),
            "sides_bar": sides_bar(poll),
            "sides_bought": _bought_pct(poll),
            "oi": f"{_count(r.get('oi_prev'))} → {_count(r.get('oi_next'))}",
            "change": ("" if ratio is None
                       else f"{_fmt.pct(ratio * 100, signed=True)} of volume"),
            "reading": (_VERDICT_WAITING if verdict is None
                        else _VERDICT_WORDS.get(verdict, _VERDICT_WORDS["none"])),
        })
    return out


# Whole contracts with thousands separators; the column stays numeric so it
# sorts by size.
_COUNT_FORMAT = ("(val) => (typeof val === 'number') "
                 f"? val.toLocaleString('en-US') : '{_fmt.NO_READING}'")


def followup_columns():
    spec = [("symbol", "Symbol"), ("contract", "Contract"), ("kind", "Alert type"),
            ("volume", "Volume that day"), ("sides", "Bought / sold (estimate)"),
            ("oi", "Open interest, before → after"),
            ("change", "Change"), ("reading", "Reading")]
    cols = [{"name": f, "label": l, "field": f, "sortable": True, "align": "left"}
            for f, l in spec]
    next(c for c in cols if c["name"] == "volume")[":format"] = _COUNT_FORMAT
    # Drawn as a bar (``_FOLLOWUP_SIDES_SLOT``), sorted by the bought share.
    next(c for c in cols if c["name"] == "sides")["field"] = "sides_bought"
    return cols


def followup_title(view):
    """"Previous session · Fri 2 Oct", or the bare heading with no usable date."""
    date = view.get("date") if isinstance(view, dict) else None
    try:
        d = _dt.date.fromisoformat(date)
    except (TypeError, ValueError):
        return "Previous session"
    return f"Previous session · {d.strftime('%a')} {d.day} {d.strftime('%b')}"


# The kinds whose alerts the service may stamp ``public: False`` today.
_NON_PUBLIC_KINDS = ("hiro_surge", "hiro_flip")


def held_kinds(view):
    """The HIRO kinds the service held back today: an alert of that kind is
    stamped ``public: False``. Read from the flag on the alert, never from
    ``[hiro]`` config. PURE."""
    alerts = view.get("alerts") if isinstance(view, dict) else None
    if not isinstance(alerts, list):
        return frozenset()
    return frozenset(a.get("type") for a in alerts
                     if isinstance(a, dict) and a.get("public") is False
                     and a.get("type") in _NON_PUBLIC_KINDS)


def kind_options(rows, hiding, held=frozenset()):
    """The "Alert type" picker's options. While hiding non-public alerts, a
    HIRO kind the service HELD BACK today (:func:`held_kinds`) and with no
    visible row is left out, so the public picker never offers a type it is
    hiding. A kind with no alerts at all is offered, with its 0, as the app
    offers it: on 2026-12-04 a quiet day dropped "Hedging reversal" from the
    website alone. Otherwise every kind. PURE."""
    if not hiding:
        return dict(_KIND_LABEL)
    seen = {r.get("_kind_key") for r in rows or () if isinstance(r, dict)}
    return {k: v for k, v in _KIND_LABEL.items()
            if k not in held or k in seen}


# ── the "Alert type" chips, and remembering them ────────────────────────────
# The reader's choice is stored as the types switched OFF (``app_settings``),
# never the types switched on: a type that did not exist when the choice was
# saved — a new detector, or a HIRO kind the public picker had left out — is
# then SHOWN, the same default every type gets on a first visit. Stored the
# other way round, a new type would arrive hidden and the page would quietly
# drop the one alert nobody had seen before.
HIDDEN_KINDS_KEY = "flow_hidden_kinds"


def parse_hidden_kinds(raw):
    """The saved hidden set, keeping only kinds this page knows. Anything else
    — a missing key, a hand-edited string, a retired kind — reads as "nothing
    hidden", never as an error. PURE."""
    if not isinstance(raw, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(k for k in raw if isinstance(k, str) and k in _KIND_LABEL)


def toggle_kind(hidden, key):
    """The hidden set after clicking ``key``'s chip; ``key=None`` is the All
    chip, which shows everything. Never mutates ``hidden``. PURE."""
    if key is None:
        return frozenset()
    return frozenset(set(hidden) ^ {key})


def shown_kinds(hidden):
    """The kind keys ``filter_rows`` keeps for a hidden set. PURE."""
    return {k for k in _KIND_LABEL if k not in hidden}


def kind_chips(rows, options, hidden, symbol):
    """One chip per offered kind: ``(key, label, count, active)``, in the
    picker's order, the count being today's alerts of that kind for the chosen
    symbol (all symbols when none is). A kind with no alerts still gets its
    chip — a zero is the answer to "did any trade?", and a chip that appears
    and vanishes with the tape would move every other chip under the cursor.
    PURE."""
    counts = {}
    for r in rows or ():
        if not isinstance(r, dict) or (symbol and r.get("symbol") != symbol):
            continue
        k = r.get("_kind_key")
        counts[k] = counts.get(k, 0) + 1
    return [(k, label, counts.get(k, 0), k not in hidden)
            for k, label in (options or {}).items()]


def filter_rows(rows, kinds, symbol):
    """Rows matching the selected kind keys and symbol.

    ``kinds=None`` and ``symbol=None`` mean unfiltered; an EMPTY kinds set means
    the user deselected everything and should see nothing."""
    out = []
    for r in rows or []:
        if kinds is not None and r.get("_kind_key") not in kinds:
            continue
        if symbol and r.get("symbol") != symbol:
            continue
        out.append(r)
    return out


def symbol_options(rows):
    """Sorted distinct symbols present in today's alerts (for the filter dropdown)."""
    return sorted({r.get("symbol") for r in rows or [] if r.get("symbol")})


def status_text(view):
    """Status line. Distinguishes a quiet day from a service that isn't publishing —
    on an empty table those look identical otherwise.

    The quiet-day line describes the MARKET, not this page: "No flow alerts yet
    today" reads as a screen with nothing on it, where "Nothing unusual has
    traded yet today" reads as a tape that has done nothing — the true statement,
    and already the Desk's wording for its own empty flow panel."""
    if not isinstance(view, dict) or not view:
        return _copy.WAITING_OPTIONS
    n = len(_shown(view.get("alerts")) or [])
    date = view.get("date") or ""
    if not n:
        return f"Nothing unusual has traded yet today · {date}".rstrip(" ·")
    return f"{n} alert{'' if n == 1 else 's'} today · {date}".rstrip(" ·")


def filtered_status(base, total, shown):
    """The status line with the filter's effect appended when it hides rows —
    "9 alerts today · 2026-10-02 · 5 shown". Since the hidden types are
    remembered, a reader coming back tomorrow would otherwise read the day's
    count over a shorter table with nothing to say why. PURE."""
    if shown < total:
        return f"{base} · {shown} shown"
    return base


def flow_columns():
    # "Alert type" and "What traded" are the DESK's words for these same two
    # quantities — its flow panel prints both — because one number labelled two
    # ways on two screens is the drift that page exists to avoid. "Alert" became
    # "Summary": it sat directly beside "Alert type" and named a different thing.
    spec = [("time", "Time"), ("age", "Age"), ("symbol", "Symbol"),
            ("kind", "Alert type"), ("side", "Side"),
            ("detail", "What traded"), ("text", "Summary")]
    cols = [{"name": f, "label": l, "field": f, "sortable": True, "align": "left"}
            for f, l in spec]
    # Share = big_delta's % of its symbol's gross delta-notional (numeric, so the
    # table sorts by conviction — click it to rank the day's fires biggest-first).
    # Blank for the other alert types. Sits just before the Alert text.
    # "Share" alone never said share OF WHAT.
    cols.insert(6, {"name": "share", "label": "Share of flow",
                    "field": "share_pct", "sortable": True, "align": "right"})
    # Beside "What traded": the bought / sold estimate for the same contract.
    # "(estimate)" is in the header because Schwab publishes no trade tape.
    # The cell is a bar (``_SIDES_SLOT``); the column sorts by the bought
    # share, a number, where the text it replaced sorted as a string.
    cols.insert(6, {"name": "sides", "label": "Bought / sold (estimate)",
                    "field": "sides_bought", "sortable": True, "align": "left"})
    return cols


def render():
    """Build the Flow Alerts page: today's alerts newest-first, version-polling
    ``cache:options:flow_alerts``.

    Tier-1 (engine-free). Two cadences share one 2 s timer: the payload is re-read
    only when the cache VERSION moves, while the Age column is recomputed every
    tick against the rows already on screen — so age stays live without churning
    the table."""
    import app_settings
    import bus_client
    import shell as _shell
    from nicegui import run, ui

    from pages import ui_kit as kit
    from pages.ui_guard import guard, guard_async

    from . import theme as _t
    from .handoff import GAMMA_ROUTE, send_to_gamma
    from .swing import strategy_chip   # the app's one filter-chip look

    # The hidden types come back from the settings store, so a reload — or a
    # new tab — keeps what the reader switched off. On the public origin the
    # store is frozen: every visitor starts from the default and a click there
    # is never written (``app_settings.set`` is a no-op).
    # ``payload`` is kept so the table can be rebuilt when only the bought/sold
    # estimate moved: that view changes every minute, the alert list only when
    # an alert fires.
    state = {"version": None, "rows": [], "symbol": None, "chips": None,
             "payload": None, "sides": None, "sides_ver": None,
             "follow_ver": None, "follow_open": False, "sent": None,
             "status": _copy.WAITING_OPTIONS,
             "hidden": parse_hidden_kinds(app_settings.get(HIDDEN_KINDS_KEY))}

    # No description line: the standard keeps the body to the header, the
    # filters, the status line and the table. What it said — today's alerts,
    # newest first, and where a click goes — lives in the page help
    # (``page_help.HELP_MD["/options/flow"]``).
    linked = _shell.can_navigate(GAMMA_ROUTE)
    # One answer per page: the origin is process state.
    hiding = _shell.hides_non_public()
    with kit.page():
        kit.header(screen_names.name("/options/flow"), view=VIEW)
        with kit.control_bar():
            symbol_sel = kit.select_field("Symbol", ["All"], value="All", width="w-40")
            # One chip per alert type, each carrying today's count — the
            # Strategy Finder's filter row. It replaced a multi-select whose
            # chips wrapped inside a fixed-width box: six names in a 288px
            # field read as a pile, not a control. ``min-h-10`` matches the
            # dense input beside it, so the two sit on one line; ``basis-80``
            # sends the group onto a line of its own on a phone rather than
            # squeezing it into a column beside the Symbol box.
            with kit.field("Alert type") as kind_field:
                kind_field.classes("flex-1 basis-80 min-w-0")
                chips_row = ui.row().classes("min-h-10 items-center gap-2 flex-wrap")
        status = kit.status_line(_copy.WAITING_OPTIONS)
        # Today's alerts arrive as one payload; until it lands an empty table
        # reads as "a quiet session" rather than "not loaded yet".
        region = kit.region("Loading today's alerts…")
        with region.content:
            table = kit.table(flow_columns(), numeric=("share",))
        # The previous session's flagged contracts and what their open interest
        # did overnight. Empty (and so invisible) until the service publishes it.
        follow_box = ui.column().classes("w-full gap-2")
    table.add_slot("body-cell-symbol", gamma_symbol_slot(linked))
    table.add_slot("body-cell-side", _TONE_SLOT)
    table.add_slot("body-cell-text", _TONE_SLOT)
    table.add_slot("body-cell-share", _SHARE_SLOT)
    table.add_slot("body-cell-sides", _SIDES_SLOT)

    @guard
    def _open_gamma(e):
        """The symbol cell's click. Re-checks the symbol — the event carries
        whatever the browser sent, and the handed-off symbol reaches a chain
        fetch and a Redis key name — then hands off through the seam, which is
        a no-op on an origin that serves no Dealer Positioning."""
        sym = clean_symbol(e.args) if isinstance(e.args, str) else None
        if sym is not None:
            send_to_gamma(sym)

    if linked:
        table.on(GAMMA_EVENT, _open_gamma)

    def _paint_chips():
        """Rebuild the chip row — only when a count or a state moved, since
        the 2 s age tick reaches here too."""
        chips = kind_chips(state["rows"],
                           kind_options(state["rows"], hiding,
                                        held_kinds(state.get("payload"))),
                           state["hidden"], state["symbol"])
        if chips == state["chips"]:
            return
        state["chips"] = chips
        chips_row.clear()
        with chips_row:
            strategy_chip(f"All {sum(n for _k, _l, n, _a in chips)}",
                          active=all(a for _k, _l, _n, a in chips),
                          on_click=lambda: _on_chip(None)).classes("whitespace-nowrap")
            for key, label, n, active in chips:
                strategy_chip(f"{label} {n}", active=active,
                              on_click=lambda k=key: _on_chip(k)) \
                    .classes("whitespace-nowrap")

    def _apply_filters():
        _paint_chips()
        rows = filter_rows(state["rows"], shown_kinds(state["hidden"]),
                           state["symbol"])
        # Sent only when what the table shows moved (audit IO-03): the 2 s tick
        # lands here to refresh ages that change once a minute, and re-sending
        # every row each tick cost each visitor 13-80 KB/s. The ages are written
        # into these dicts in place, so the comparison is with a COPY of what
        # was sent.
        shown = [dict(r) for r in rows]
        if shown != state["sent"]:
            state["sent"] = shown
            table.rows = rows        # the setter sends it: no second update()
        text = filtered_status(state["status"], len(state["rows"]), len(rows))
        if status.text != text:
            status.text = text
        region.busy.hide()

    def _tick_age():
        now = _dt.datetime.now(tz=_CT_TZ)
        for r in state["rows"]:
            r["age"] = age_text(r.get("ts"), now)
        _apply_filters()

    def _paint_followup(view):
        # On the event loop: ``sides_view_shown`` reads the client's request.
        rows = followup_rows(sides_view_shown(view))
        follow_box.clear()
        if not rows:
            return
        # Folded until the reader opens it. The panel is rebuilt whenever its
        # view moves, so the open state lives in page state, not the element.
        with follow_box, ui.expansion(
                followup_title(view), value=state["follow_open"],
                on_value_change=guard(
                    lambda e: state.update(follow_open=bool(e.value)))) \
                .classes(f"w-full {_t.LABEL}") \
                .props('dense header-class="text-subtitle2 font-semibold"'):
            kit.status_line(FOLLOWUP_CAPTION)
            kit.table(followup_columns(), rows, numeric=("volume",)) \
                .add_slot("body-cell-sides", _FOLLOWUP_SIDES_SLOT)

    def _paint(payload):
        state["payload"] = payload
        state["rows"] = alert_rows(payload, sides_view_shown(state["sides"]))
        opts = ["All"] + symbol_options(state["rows"])
        if list(symbol_sel.options) != opts:
            symbol_sel.options = opts
            # A symbol that stopped appearing today would otherwise leave the table
            # permanently empty with no visible cause.
            if state["symbol"] is not None and state["symbol"] not in opts:
                state["symbol"] = None
                symbol_sel.value = "All"
            symbol_sel.update()
        state["status"] = status_text(payload)
        _tick_age()

    @guard
    def _on_chip(key):
        state["hidden"] = toggle_kind(state["hidden"], key)
        app_settings.set(HIDDEN_KINDS_KEY, sorted(state["hidden"]))
        _apply_filters()

    @guard
    def _on_symbol_change(e):
        state["symbol"] = None if e.value in (None, "All") else e.value
        _apply_filters()

    symbol_sel.on_value_change(_on_symbol_change)

    @guard_async
    async def _poll():
        # ONE batched :ver probe off the loop; a payload is read only when its
        # own version moved.
        vers = await run.io_bound(bus_client.read_versions,
                                  (VIEW, SIDES_VIEW, FOLLOWUP_VIEW))
        moved = False
        v = vers.get(VIEW)
        if v is not None and v != state["version"]:
            payload = await run.io_bound(bus_client.read, VIEW)
            if payload:
                state["version"], state["payload"] = v, payload
                moved = True
        sv = vers.get(SIDES_VIEW)
        if sv is not None and sv != state["sides_ver"]:
            state["sides"] = await run.io_bound(bus_client.read, SIDES_VIEW)
            state["sides_ver"] = sv
            moved = True
        fv = vers.get(FOLLOWUP_VIEW)
        if fv is not None and fv != state["follow_ver"]:
            state["follow_ver"] = fv
            _paint_followup(await run.io_bound(bus_client.read, FOLLOWUP_VIEW))
        if moved and state["payload"]:
            _paint(state["payload"])
        else:
            _tick_age()      # no new data — just keep the ages honest

    state["sides"], state["sides_ver"] = bus_client.read_full(SIDES_VIEW)
    follow, state["follow_ver"] = bus_client.read_full(FOLLOWUP_VIEW)
    _paint_followup(follow)
    payload, version = bus_client.read_full(VIEW)
    if payload:
        state["version"] = version
        _paint(payload)
    else:
        _paint_chips()
        region.busy.show()
    ui.timer(2.0, _poll)
