"""Rescue page (Tier-3 reader) — at-risk positions + rescue advisories.

Engine-free renderer: the at-risk filtering, rescue-state/heat scoring, and the
ranked candidate rescue actions are all computed in ``services/options_svc`` and
read from Redis (``cache:options:paper_account`` / ``cache:options:captured`` /
``cache:options:rescue:<id>``). This module holds only the PURE display builders
(unit-tested) plus a thin ``render()`` (added in Task 7.2).

The pure builders below MUST import without a NiceGUI app context, so nicegui is
imported lazily inside ``render()`` only (mirrors ``expected_move.py`` /
``simulator.py``).
"""

import screen_names
import page_help as _page_help
from shared.numeric import parsed_finite as _parsed_finite
from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import fmt as _fmt    # the ONE numeric vocabulary (pages/fmt.py)
from .theme import NEG_HEX, POS_HEX, WARN_HEX
from .theme import (BADGE_ACCENT, BADGE_MUTED, BADGE_NEG, BADGE_POS, BADGE_WARN,
                    CARD, MUTED)

# Heat zone colors (higher heat = closer to trouble): green → amber → orange →
# red. Reuses the shared palette idiom from scanner.py / svg.py (#ef5350 red,
# #ffa726 amber, #66bb6a green) so the UI stays consistent; orange bridges the
# amber→red gap for the 50-75 zone.
HEAT_GREEN = POS_HEX   # the theme's pair (audit UI-02)
HEAT_AMBER = WARN_HEX
HEAT_ORANGE = "#ff7043"
HEAT_RED = NEG_HEX

# Cash (credit/debit) text colors — same green/red as pnl_color in captured.py.
CASH_GREEN = POS_HEX
CASH_RED = NEG_HEX
CASH_NEUTRAL = "#9e9e9e"

# rescue_state values that put a position on the at-risk board.
_AT_RISK_STATES = ("tested", "critical")

# Strategy codes the ad-hoc rescue engine can advise on today. Selecting anything
# else (debit spreads, singles, all-call/put condors/butterflies, calendars,
# diagonals) pops a "not available yet" message. Extended as coverage grows — see
# docs/plans/2026-06-23-rescue-adhoc-calculator-tab-design.md.
RESCUE_ADHOC_SUPPORTED = ("PCS", "CCS", "IC", "IRON_BUTTERFLY",
                          "LONG_CALL", "LONG_PUT", "NAKED_CALL", "NAKED_PUT",
                          "VERT_CALL_DEBIT", "VERT_PUT_DEBIT",
                          "CONDOR_CALL", "CONDOR_PUT",
                          "BUTTERFLY_CALL", "BUTTERFLY_PUT")


def heat_color(heat):
    """CSS color for a 0-100 heat value by zone (None / non-numeric -> green).

    <25 green · 25-50 amber · 50-75 orange · >=75 red."""
    try:
        h = float(heat)
    except (TypeError, ValueError):
        return HEAT_GREEN
    if h < 25:
        return HEAT_GREEN
    if h < 50:
        return HEAT_AMBER
    if h < 75:
        return HEAT_ORANGE
    return HEAT_RED


def heat_bg_class(heat):
    """Deep Slate badge token for a 0-100 heat value (tinted bg + colored fg).

    <25 green · 25-50 amber · >=50 red (the mock's "red if >=50" with an amber
    mid-band). None / non-numeric -> green. Used by the heat-cell slot."""
    try:
        h = float(heat)
    except (TypeError, ValueError):
        return BADGE_POS
    if h < 25:
        return BADGE_POS
    if h < 50:
        return BADGE_WARN
    return BADGE_NEG


def heat_border_class(heat):
    """Left-border + faint fill Tailwind classes
    (``border-l-4 border-[<hex>] bg-[<hex>]/[.13]``) tinting an at-risk row's
    symbol cell, or '' when heat is missing/non-numeric.

    The faint fill (``/[.13]`` ≈ the old inline ``${color}22`` alpha) is the
    primary at-a-glance at-risk signal — a 4px border alone is easy to miss on a
    dense scrolling table. Distinct from ``heat_color`` (which defaults missing
    heat to green): a row with no heat value gets NO tint. ``rescue_highlight``
    still gates on the rescue STATE, so a non-at-risk row never gets a tint even
    with valid heat."""
    if _num(heat) is None:
        return ""
    c = heat_color(heat)
    return f"border-l-4 border-[{c}] bg-[{c}]/[.13]"



# Row states the tables tint. Identical tuple in captured/paper/portfolio until
# 2026-08-20, alongside three byte-identical copies of the wrapper below.
AT_RISK_STATES = ("tested", "critical")


def rescue_highlight(state, heat):
    """Left-border Tailwind classes for an at-risk row, or '' (no tint).

    Defensive: a missing/None ``state`` — the common case for captured signals —
    yields no highlight, so normal rows look unchanged.
    """
    return heat_border_class(heat) if state in AT_RISK_STATES else ""


def cash_class(value):
    """Tailwind ``text-[<hex>]`` class for a credit/debit value by sign:
    positive green · negative red · zero/missing neutral. Mirrors ``cash_text``."""
    v = _num(value)
    if v is None or round(v, 2) == 0:
        return f"text-[{CASH_NEUTRAL}]"
    if v > 0:
        return f"text-[{CASH_GREEN}]"
    return f"text-[{CASH_RED}]"


def _num(value, default=None):
    """``value`` as a finite float (numeric text is read), else ``default``.

    NaN, the infinities and a bool are no reading: a bare ``float()`` here
    printed the no-reading dash in red and raised on a typed quantity of
    ``nan`` (tests/test_bad_numbers_money_pages.py)."""
    v = _parsed_finite(value)
    return default if v is None else v


def _strikes_text(row):
    """'short/long' strike pair, dropping missing sides ('500.00/495.00',
    '500.00', '')."""
    short = row.get("short_strike")
    long = row.get("long_strike")
    parts = [_fmt.strike(s) if isinstance(s, (int, float)) else None
             for s in (short, long)]
    parts = [p for p in parts if p is not None]
    return "/".join(parts)


def _underlying_vs_short(row):
    """Short string like '498.00 vs 500.00' (underlying vs short strike), else ''."""
    under = _num(row.get("underlying"))
    short = _num(row.get("short_strike"))
    if under is None and short is None:
        return ""
    u = _fmt.price(under)
    s = _fmt.strike(short)
    return f"{u} vs {s}"


def at_risk_rows(paper_view, captured_view):
    """Display rows for positions/signals on the rescue board.

    Includes paper positions whose ``rescue_state`` is "tested"/"critical", plus
    captured signals flagged the same way (captured is advisory-only and usually
    carries no rescue_state, so none are included unless explicitly flagged).
    Sorted by heat desc. Defensive: missing keys → safe defaults, empty/None
    views → []."""
    rows = []

    for pos in (paper_view or {}).get("positions") or []:
        state = pos.get("rescue_state") or "ok"
        if state not in _AT_RISK_STATES:
            continue
        rows.append(_row_from(pos, source="paper",
                              id_field="position_id", strategy_field="strategy"))

    for sig in (captured_view or {}).get("signals") or []:
        state = sig.get("rescue_state") or "ok"
        if state not in _AT_RISK_STATES:
            continue
        rows.append(_row_from(sig, source="captured",
                              id_field="signal_id", strategy_field="strategy",
                              alt_strategy_field="type"))

    rows.sort(key=lambda r: r["heat"], reverse=True)
    return rows


def _row_from(src, source, id_field, strategy_field, alt_strategy_field=None):
    strategy = src.get(strategy_field)
    if not strategy and alt_strategy_field:
        strategy = src.get(alt_strategy_field)
    return {
        "id": src.get(id_field) or src.get("id") or src.get("symbol") or "",
        "source": source,
        "symbol": src.get("symbol") or "",
        "strategy": strategy or "",
        "strikes": _strikes_text(src),
        "dte": src.get("dte"),
        "expiration": _fmt.expiry_with_days(src.get("expiration")),
        "underlying_vs_short": _underlying_vs_short(src),
        "short_delta": _round2(_num(src.get("current_short_delta"))),
        "pnl": _round2(_num(src.get("unrealized_pnl"))),
        "heat": _num(src.get("heat"), 0.0) or 0.0,
        "state": src.get("rescue_state") or "ok",
    }


def _round2(v):
    """Round a float to 2dp (kills binary-float tails like -41.0000000000014);
    leaves None as None."""
    return round(v, 2) if isinstance(v, (int, float)) else v


def cash_text(value):
    """Credit/debit display dict: {'text': '+$120.00'|'-$45.00'|'$0.00', 'color': ...,
    'class': 'text-[<hex>]'}.

    Positive = credit (green), negative = debit (red), zero/missing = neutral.
    ``class`` is the Tailwind equivalent of ``color`` (for the .classes() render
    path); ``color`` is retained for back-compat with existing callers/tests."""
    v = _num(value)
    cls = cash_class(value)
    if v is None or round(v, 2) == 0:
        return {"text": _fmt.money(0), "color": CASH_NEUTRAL, "class": cls}
    return {"text": _fmt.money(v, signed=True),
            "color": CASH_GREEN if v > 0 else CASH_RED, "class": cls}


# ── the whole trade after a choice (options_svc/rescue_outcome.py) ───────────
OUTCOME_NOTE = ("The whole trade at expiry on {expiry}: the cash it opened "
                "with, this choice's cash and commission, and what is left then.")
HOLD_NOTE = "The whole trade at expiry on {expiry}, held as it is."


def _chance_text(value):
    v = _num(value)
    return None if v is None else _fmt.pct(v * 100.0)


def outcome_cells(outcome):
    """``[(label, {"text", "class"})]`` for a candidate's ``outcome``: the one
    locked result of a choice that leaves no position, else the worst case,
    the best case and the chances. Empty when it was not worked out, so a card
    never shows a zero for "not known". PURE."""
    o = outcome if isinstance(outcome, dict) else {}
    if not o:
        return []
    if o.get("locked") is not None:
        cell = cash_text(o["locked"])
        return [("Locks in", {"text": cell["text"], "class": cell["class"]})]
    cells = []
    for label, key, flag, word, sign in (
            ("Worst case", "worst", "loss_unlimited", "Unlimited loss", -1),
            ("Best case", "best", "gain_unlimited", "Unlimited", 1)):
        if o.get(flag):
            cells.append((label, {"text": word, "class": cash_class(sign)}))
        elif o.get(key) is not None:
            cell = cash_text(o[key])
            cells.append((label, {"text": cell["text"], "class": cell["class"]}))
    if o.get("expected") is not None:
        cell = cash_text(o["expected"])
        cells.append(("Expected result", {"text": cell["text"], "class": cell["class"]}))
    for label, key in (("Chance of profit", "chance_profit"),
                       ("Chance it beats closing now", "chance_beats_close")):
        text = _chance_text(o.get(key))
        if text is not None:
            cells.append((label, {"text": text, "class": ""}))
    return cells


def outcome_note(outcome, template=OUTCOME_NOTE):
    """The sentence under the cells saying what they measure, or ''. PURE."""
    o = outcome if isinstance(outcome, dict) else {}
    if not o or o.get("locked") is not None or not o.get("expiry"):
        return ""
    return template.format(expiry=o["expiry"])


def hold_cells(advisory):
    """:func:`outcome_cells` for doing nothing (``advisory["hold"]``). PURE."""
    return outcome_cells((advisory or {}).get("hold"))


VERDICT_TITLE = "Condor or butterfly"
VERDICT_NOTE = ("The expected result is the average of every ending the option prices "
                "allow, at one volatility for every strike, so two fairly priced "
                "choices often come out close. The market read is a rule of thumb, "
                "not measured. Neither is a forecast.")


def verdict_lines(advisory):
    """``(headline, [reasons])`` of the condor-against-butterfly verdict, or
    None when the menu does not offer both. PURE."""
    adv = advisory if isinstance(advisory, dict) else {}
    v = adv.get("verdict")
    if adv.get("error") or not isinstance(v, dict) or not v.get("headline"):
        return None
    return str(v["headline"]), [str(r) for r in v.get("reasons") or []]


# Metric label/key/formatter map for a candidate card (only non-None shown).
def _fmt_cash(v):
    return f"${v:,.2f}"


def _fmt_delta(v):
    return f"{v:.2f}"


def _fmt_plain(v):
    """A day count or a date: as it is."""
    return _fmt.plain(v) if isinstance(v, (int, float)) else str(v)


def _fmt_price(v):
    """A breakeven or a strike width: two places."""
    return _fmt.strike(v) if isinstance(v, (int, float)) else str(v)


_CANDIDATE_METRICS = (
    # ``new_max_loss`` = the max loss of the position that REMAINS after the action
    # (a close leaves you flat → $0 residual risk, NOT "this trade had no loss").
    ("new_max_loss", "Max loss after", _fmt_cash),
    ("new_breakeven", "Breakeven", _fmt_price),
    ("new_short_delta", "Short delta", _fmt_delta),
    ("new_width", "Width", _fmt_price),
    ("new_expiry", "Expiry", _fmt_plain),
    ("dte_after", "DTE after", _fmt_plain),
)


def _leg_text(leg, with_price=True):
    """'SELL PUT 500.00 @1.20' from an est_fill_legs entry (defensive).

    ``with_price=False`` drops the ``@1.20``: a per-leg fill is worked off that
    leg's own bid and ask, so the public page shows it only when republishing
    quotes is switched on (``public_scan.show_leg_quotes``)."""
    side = (leg.get("side") or "").upper()
    right = (leg.get("right") or "").upper()
    strike = leg.get("strike")
    strike_s = (_fmt.strike(strike) if isinstance(strike, (int, float))
                else str(strike or ""))
    price = leg.get("price")
    parts = [p for p in (side, right, strike_s) if p]
    text = " ".join(parts)
    if with_price and isinstance(price, (int, float)):
        text = f"{text} @{price:.2f}"
    return text


RAISES_RISK = "Raises the worst case"


def raises_risk(outcome, hold):
    """True when a choice can lose more than doing nothing: its worst case is
    below the held trade's, or its loss is unlimited where the held trade's is
    not. None when either is not worked out. PURE."""
    if not isinstance(outcome, dict) or not isinstance(hold, dict):
        return None
    if hold.get("loss_unlimited"):
        return False
    if outcome.get("loss_unlimited"):
        return True
    worst, held = _num(outcome.get("worst")), _num(hold.get("worst"))
    if worst is None or held is None:
        return None
    return worst < held - 0.5


def candidate_card_rows(advisory, leg_prices=True):
    """One display dict per ranked candidate in the advisory (already ordered).

    Each: {title, apply_kind, gross_text, commission_text, net_text,
    realized_text (cash_text or None — the P&L LOCKED IN for close/partial),
    metrics [list of 'Label: value' for non-None new_* fields; the trivial
    'Max loss after: $0' is suppressed on a full close], legs, rationale, context,
    warnings, score}. Defensive: advisory with error / no candidates → []."""
    adv = advisory or {}
    if adv.get("error"):
        return []
    cards = []
    for cand in adv.get("candidates") or []:
        action = cand.get("action")
        outcome = outcome_cells(cand.get("outcome"))
        metrics = []
        for key, label, fmt in _CANDIDATE_METRICS:
            val = cand.get(key)
            if val is None:
                continue
            # The worst case above is the whole trade's; the engine's figure
            # is the remaining position's alone. One risk number per card.
            if key == "new_max_loss" and outcome:
                continue
            # A full close leaves no position → "Max loss after: $0" is trivially
            # true and reads as "no loss"; the locked-in P&L is shown instead.
            if key == "new_max_loss" and action == "close":
                continue
            try:
                rendered = fmt(val)
            except (TypeError, ValueError):
                rendered = str(val)
            metrics.append(f"{label}: {rendered}")
        realized = cand.get("realized_pnl")
        cards.append({
            "title": cand.get("label") or cand.get("action") or "Rescue",
            "apply_kind": cand.get("apply_kind") or "advisory",
            "gross_text": cash_text(cand.get("gross_cash")),
            "commission_text": cash_text(
                -abs(c) if (c := _num(cand.get("commission"))) is not None else None),
            "net_text": cash_text(cand.get("net_cash")),
            "realized_text": cash_text(realized) if realized is not None else None,
            "outcome": outcome,
            "outcome_note": outcome_note(cand.get("outcome")),
            "metrics": metrics,
            "legs": [_leg_text(l, leg_prices) for l in cand.get("est_fill_legs") or []],
            "rationale": list(cand.get("rationale") or []),
            "context": list(cand.get("context") or []),
            "warnings": list(cand.get("warnings") or []),
            "score": cand.get("score"),
            "raises_risk": bool(raises_risk(cand.get("outcome"), adv.get("hold"))),
        })
    return cards


def summary_line(advisory):
    """One-line headline for the advisory.

    Normal: 'SPY PCS — TESTED · heat 72 · 6 rescue options'. Error → the error.
    With apply_result: prepend 'Applied <action> ✓' / 'Prices moved — re-review'."""
    adv = advisory or {}
    if adv.get("error"):
        return str(adv["error"])

    prefix = ""
    res = adv.get("apply_result")
    if res:
        action = res.get("action") or "rescue"
        if res.get("ok"):
            prefix = f"Applied {action} ✓ · "
        elif res.get("stale"):
            # NOTHING WAS MUTATED - the engine says so twice (paper_adjust's
            # "stale (re-review) and nothing is mutated", handlers' "aborts
            # (stale) without mutating"). The old wording said only that prices
            # moved, which on a page whose Apply button was just pressed reads
            # as easily as "it went through" as "nothing happened".
            prefix = "Nothing applied — prices moved · "
        elif res.get("error"):
            prefix = f"Apply failed: {res['error']} · "
        else:
            prefix = "Apply failed · "

    symbol = adv.get("symbol") or "?"
    strategy = adv.get("strategy") or ""
    state = (adv.get("state") or "ok").upper()
    heat = adv.get("heat")
    heat_s = _fmt.plain(heat) if isinstance(heat, (int, float)) else "—"
    n = len(adv.get("candidates") or [])
    opt_word = "option" if n == 1 else "options"

    head = f"{symbol} {strategy}".strip()
    return f"{prefix}{head} — {state} · heat {heat_s} · {n} rescue {opt_word}"


# ── ad-hoc trade rescue (pure spec mapping from leg-editor legs) ──────────────
# Error surfaced when the legs aren't a recognized supported structure.
_ADHOC_STRUCT_ERR = ("Rescue supports single options and credit spreads / iron "
                     "condors/flies — this structure isn't recognized.")

_ADHOC_RATIO_ERR = ("Rescue reads spreads whose legs all have the same quantity. "
                    "These legs do not, so this is a ratio, which it does not "
                    "support.")

# (option_type, side) → single-option strategy code (Phase 1).
_SINGLE_STRAT = {
    ("call", "long"): "LONG_CALL", ("put", "long"): "LONG_PUT",
    ("call", "short"): "NAKED_CALL", ("put", "short"): "NAKED_PUT",
}


def _range_spec_from_parsed(symbol, parsed, expiration):
    """Recognize a single-type LONG range structure (condor / butterfly) from
    parsed legs → an ad-hoc rescue spec carrying per-unit ``legs``, or ``None`` if
    the legs aren't such a structure (fall through to the vertical/error paths).

    All legs must be ONE option type. Legs are aggregated into signed net qty per
    strike (long +, short −); ``q`` = the unit count (the wing net magnitude):
      * 4 distinct strikes, ascending nets ``[+q,−q,−q,+q]`` → CONDOR_CALL/PUT;
      * 3 distinct strikes, ascending nets ``[+q,−2q,+q]``   → BUTTERFLY_CALL/PUT.
    Only LONG (debit) structures match — a short fly/condor's nets are inverted and
    fall through. ``entry_credit`` (per unit, per share) = Σ(sign·prem·qty)/q
    (NEGATIVE for these debits). Pure; never raises."""
    types = {leg["option_type"] for leg in parsed}
    if types not in ({"call"}, {"put"}):
        return None
    right = "CALL" if types == {"call"} else "PUT"

    # signed net qty per strike (long +, short −).
    nets: dict[float, int] = {}
    for leg in parsed:
        sign = 1 if leg["side"] == "long" else -1
        nets[leg["strike"]] = nets.get(leg["strike"], 0) + sign * leg["qty"]
    strikes = sorted(nets)
    net_seq = [nets[k] for k in strikes]

    q = None
    strat = None
    if len(strikes) == 4 and net_seq[0] > 0:
        q = net_seq[0]
        if net_seq == [q, -q, -q, q]:
            strat = "CONDOR_CALL" if right == "CALL" else "CONDOR_PUT"
    elif len(strikes) == 3 and net_seq[0] > 0:
        q = net_seq[0]
        if net_seq == [q, -2 * q, q]:
            strat = "BUTTERFLY_CALL" if right == "CALL" else "BUTTERFLY_PUT"
    if strat is None or not q or q < 1:
        return None

    # per-unit legs (divide the net by q); a wing = |1| long, a body = |1 or 2| short.
    legs = []
    for k in strikes:
        n = nets[k] // q
        legs.append({"right": right, "side": "long" if n > 0 else "short",
                     "strike": k, "qty": abs(n)})

    # entry_credit per unit per share = Σ(sign·prem·qty)/q  (short +, long −).
    total = sum((1 if leg["side"] == "short" else -1) * leg["premium"] * leg["qty"]
                for leg in parsed)
    entry_credit = total / q

    return {
        "symbol": str(symbol or "").strip().upper(),
        "strategy": strat,
        "legs": legs,
        "expiration": expiration,
        "quantity": int(q),
        "entry_credit": entry_credit,
    }


def adhoc_spec_from_legs(symbol, legs):
    """Map leg-editor legs → the ad-hoc rescue spec ``compute_rescue_adhoc``
    consumes (``{symbol, strategy, short_strike, long_strike, call_short?,
    call_long?, expiration, quantity, entry_credit}``), or ``{"error": "..."}``.

    Credit structures ONLY (PCS / CCS / IC — an iron fly folds into IC). Each leg
    is ``{option_type: "call"/"put", side: "long"/"short", strike, expiry, qty,
    premium}`` (premium per share). Rules:

    * every leg needs a numeric strike (else error);
    * a SINGLE expiration across all legs (no calendars);
    * exactly one short + one long put (short > long) and no calls → PCS;
    * exactly one short + one long call (short < long) and no puts → CCS;
    * a valid put credit spread AND a valid call credit spread → IC (iron fly =
      the put/call shorts may share a strike);
    * anything else (single leg, only shorts, a debit spread, a ratio, wrong
      counts) → error;
    * ``entry_credit`` (per share) = Σ short premiums − Σ long premiums, must be
      > 0 (missing premium treated as 0);
    * ``quantity`` = the short leg's qty (default 1).
    Pure (no nicegui); never raises."""
    parsed = []
    for leg in legs or []:
        strike = _num((leg or {}).get("strike"))
        if strike is None:
            return {"error": "Every leg needs a strike."}
        parsed.append({
            "option_type": str(leg.get("option_type") or "").strip().lower(),
            "side": str(leg.get("side") or "").strip().lower(),
            "strike": strike,
            "expiry": str(leg.get("expiry") or "").strip(),
            "qty": int(_num(leg.get("qty"), 1) or 1),
            "premium": _num(leg.get("premium"), 0.0) or 0.0,
        })
    if not parsed:
        return {"error": "Add at least one leg."}

    expiries = {leg["expiry"] for leg in parsed if leg["expiry"]}
    if len(expiries) > 1:
        return {"error": "Rescue needs a single expiration (no calendars)."}
    expiration = next(iter(expiries), "")

    # Single-leg structures (Phase 1): long/naked call & put. entry_credit is
    # SIGNED — a long pays a debit (negative), a naked short receives a credit (+).
    if len(parsed) == 1:
        leg = parsed[0]
        strat = _SINGLE_STRAT.get((leg["option_type"], leg["side"]))
        if strat is None:
            return {"error": _ADHOC_STRUCT_ERR}
        signed = leg["premium"] if leg["side"] == "short" else -leg["premium"]
        return {
            "symbol": str(symbol or "").strip().upper(),
            "strategy": strat,
            "short_strike": leg["strike"],
            "expiration": expiration,
            "quantity": leg["qty"] or 1,
            "entry_credit": signed,
        }

    put_short = [leg for leg in parsed if leg["option_type"] == "put" and leg["side"] == "short"]
    put_long = [leg for leg in parsed if leg["option_type"] == "put" and leg["side"] == "long"]
    call_short = [leg for leg in parsed if leg["option_type"] == "call" and leg["side"] == "short"]
    call_long = [leg for leg in parsed if leg["option_type"] == "call" and leg["side"] == "long"]
    n_puts = len(put_short) + len(put_long)
    n_calls = len(call_short) + len(call_long)

    # Single-type range structures (condor / butterfly) — recognized from the full
    # leg set (≥3 distinct strikes, one option type); returns its own legs-based spec.
    range_spec = _range_spec_from_parsed(symbol, parsed, expiration)
    if range_spec is not None:
        return range_spec

    # Everything below is a vertical or an iron condor, read by leg SHAPE - so
    # every leg must carry ONE quantity. Without this a 1x2 (a ratio backspread:
    # short one, long two further out) was read as a credit spread of one
    # contract and its second long silently dropped.
    if len({leg["qty"] for leg in parsed}) != 1:
        return {"error": _ADHOC_RATIO_ERR}

    valid_pcs = (len(put_short) == 1 and len(put_long) == 1
                 and put_short[0]["strike"] > put_long[0]["strike"])
    valid_ccs = (len(call_short) == 1 and len(call_long) == 1
                 and call_short[0]["strike"] < call_long[0]["strike"])
    # Debit verticals — opposite strike ordering to the credit spreads.
    valid_call_debit = (len(call_short) == 1 and len(call_long) == 1
                        and call_long[0]["strike"] < call_short[0]["strike"])
    valid_put_debit = (len(put_short) == 1 and len(put_long) == 1
                       and put_long[0]["strike"] > put_short[0]["strike"])

    spec: dict = {}
    is_debit = False
    if n_calls == 0 and valid_pcs:
        spec["strategy"] = "PCS"
        spec["short_strike"] = put_short[0]["strike"]
        spec["long_strike"] = put_long[0]["strike"]
        short_qty = put_short[0]["qty"]
    elif n_puts == 0 and valid_ccs:
        spec["strategy"] = "CCS"
        spec["short_strike"] = call_short[0]["strike"]
        spec["long_strike"] = call_long[0]["strike"]
        short_qty = call_short[0]["qty"]
    elif valid_pcs and valid_ccs:
        spec["strategy"] = "IC"
        spec["short_strike"] = put_short[0]["strike"]
        spec["long_strike"] = put_long[0]["strike"]
        spec["call_short"] = call_short[0]["strike"]
        spec["call_long"] = call_long[0]["strike"]
        short_qty = put_short[0]["qty"]
    elif n_puts == 0 and valid_call_debit:
        spec["strategy"] = "VERT_CALL_DEBIT"
        spec["long_strike"] = call_long[0]["strike"]
        spec["short_strike"] = call_short[0]["strike"]
        short_qty = call_long[0]["qty"]
        is_debit = True
    elif n_calls == 0 and valid_put_debit:
        spec["strategy"] = "VERT_PUT_DEBIT"
        spec["long_strike"] = put_long[0]["strike"]
        spec["short_strike"] = put_short[0]["strike"]
        short_qty = put_long[0]["qty"]
        is_debit = True
    else:
        return {"error": _ADHOC_STRUCT_ERR}

    entry_credit = (sum(leg["premium"] for leg in parsed if leg["side"] == "short")
                    - sum(leg["premium"] for leg in parsed if leg["side"] == "long"))
    # Credit structures must be a net credit; a debit vertical's entry_credit is
    # NEGATIVE (the debit paid) — expected, so the >0 guard applies to credit only.
    if not is_debit and entry_credit <= 0:
        return {"error": "Not a net-credit structure (entry credit must be positive)."}

    spec.update({
        "symbol": str(symbol or "").strip().upper(),
        "expiration": expiration,
        "quantity": short_qty or 1,
        "entry_credit": entry_credit,
    })
    return spec


# ── render-only helpers ──────────────────────────────────────────────────────
def at_risk_columns():
    """Column defs for the at-risk ui.table."""
    return [
        {"name": "symbol", "label": "Symbol", "field": "symbol", "align": "left"},
        {"name": "strategy", "label": "Strategy", "field": "strategy", "align": "left"},
        {"name": "strikes", "label": "Strikes", "field": "strikes", "align": "left"},
        # "Expiry", not "Strike Date": the field IS ``expiration``, and there is
        # no such thing as a strike date on a spread carrying two strikes.
        {"name": "strike_date", "label": "Expiry", "field": "expiration",
         "align": "left"},
        # The candidate cards' own metric list already calls this "Short delta"
        # (``_CANDIDATE_METRICS``). One number on one screen gets one name.
        {"name": "short_delta", "label": "Short delta", "field": "short_delta",
         "align": "right"},
        # Every row here is an at-risk OPEN position, so this is the Captured
        # Signals case rather than the Paper Ledger one, where closed rows make
        # "Open P&L" wrong for half the book.
        {"name": "pnl", "label": "Open P&L", "field": "pnl", "align": "right"},
        {"name": "heat", "label": "Heat", "field": "heat", "align": "right"},
        # "Risk state", not "Status": the Paper Ledger's Status column means
        # OPEN/CLOSED, and reusing the word for TESTED/CRITICAL would put one
        # name on two different things.
        {"name": "state", "label": "Risk state", "field": "state", "align": "left"},
    ]


def _table_rows(rows):
    """Add an ``_heat_class`` field (consumed by the body-cell-heat slot) + an
    ``id``-keyed row each ui.table row needs."""
    out = []
    for r in rows:
        out.append({**r, "_heat_class": heat_bg_class(r.get("heat"))})
    return out


# The page's own ``_RESCUE_CSS`` went with the 2026-09-19 page-kit migration:
# the shell's app-wide ``TABLE_CSS`` already gives every table a sticky header
# over a bounded scrolling body, and the kit's table carries the dense props.


def draw_outcome(cells, note=""):
    """The worst case, best case and chances as one row, with the sentence
    saying what they measure. Draws nothing for an outcome not worked out."""
    from nicegui import ui

    if not cells:
        return
    with ui.row().classes("items-center gap-4 flex-wrap"):
        for label, cell in cells:
            with ui.row().classes("items-center gap-1"):
                ui.label(f"{label}:").classes(f"{MUTED} text-sm")
                ui.label(cell["text"]).classes(f"text-sm font-semibold {cell['class']}")
    if note:
        ui.label(note).classes(f"text-xs {MUTED}")


def draw_verdict(advisory):
    """The condor-against-butterfly verdict, above the cards. Draws nothing
    when there is none."""
    from nicegui import ui

    found = verdict_lines(advisory)
    if found is None:
        return
    headline, reasons = found
    with ui.column().classes(f"{CARD} w-full gap-1"):
        ui.label(VERDICT_TITLE).classes(f"text-sm {MUTED}")
        ui.label(headline).classes("text-sm font-semibold")
        for reason in reasons:
            ui.label(f"• {reason}").classes(f"text-sm {MUTED}")
        ui.label(VERDICT_NOTE).classes(f"text-xs {MUTED}")


def render_candidate_card(container, card, apply_factory=None, footer=None):
    """One ranked candidate, drawn into ``container``. Shared by the private
    page's two tabs, the public Rescue form (``rescue_live``) and the Portfolio
    page's Rescue dialog, so a menu reads the same everywhere.
    ``apply_factory`` is consulted only for an ``execute`` card; the public
    form's cards are all advisory. ``footer()`` draws anything a caller adds
    under the card's own lines (the Portfolio dialog's Copy buttons)."""
    from nicegui import ui

    from pages import ui_kit as kit

    with container:
        with ui.column().classes(f"{CARD} w-full gap-2"):
            with ui.row().classes("items-center gap-3 w-full"):
                ui.label(card["title"]).classes("text-subtitle1")
                if card.get("score") is not None:
                    ui.badge(f"score {_fmt.plain(card['score'])}"
                             if isinstance(card["score"], (int, float))
                             else f"score {card['score']}").classes(BADGE_ACCENT)
                if card.get("raises_risk"):
                    ui.badge(RAISES_RISK).classes(BADGE_WARN)
                ui.space()
                if card["apply_kind"] == "execute":
                    kit.button("Apply", kind="primary", icon="play_arrow",
                               on_click=apply_factory(card))
                else:
                    # This marks a candidate the app will NOT execute for
                    # you, so it reads as the instruction it is.
                    ui.label("Manual — you place this one yourself") \
                        .classes(f"{MUTED} text-sm")
            # Gross / commission / net cash line (cash_text colors); the
            # locked-in P&L follows when the action realizes one (close/partial).
            with ui.row().classes("items-center gap-4"):
                # Gross and Net stay: sitting either side of Commission in
                # one money row makes the pairing self-evident. "Comm" was a
                # casual shortening with no such excuse.
                cells = [("Gross", "gross_text"),
                         ("Commission", "commission_text"),
                         ("Net", "net_text")]
                if card.get("realized_text"):
                    cells.append(("Realized P&L", "realized_text"))
                for lbl, key in cells:
                    cell = card[key]
                    with ui.row().classes("items-center gap-1"):
                        ui.label(f"{lbl}:").classes(f"{MUTED} text-sm")
                        ui.label(cell["text"]).classes(cell["class"])
            draw_outcome(card.get("outcome"), card.get("outcome_note"))
            if card["metrics"]:
                with ui.row().classes("gap-4 flex-wrap"):
                    for m in card["metrics"]:
                        ui.label(m).classes("text-sm")
            if card["legs"]:
                with ui.column().classes("gap-0"):
                    for leg in card["legs"]:
                        ui.label(leg).classes("text-sm font-mono")
            for r in card["rationale"]:
                ui.label(f"• {r}").classes(f"text-sm {MUTED}")
            if card["context"]:
                with ui.row().classes("gap-1 flex-wrap"):
                    for c in card["context"]:
                        ui.badge(str(c)).classes(BADGE_MUTED)
            for w in card["warnings"]:
                ui.badge(str(w)).classes(BADGE_NEG)
            if footer is not None:
                footer()


def render(public=False):
    """Render the Rescue page (NiceGUI) — two tabs.

    ``public=True`` is the PUBLIC site's Rescue form, a different page
    (``rescue_live``): the ad-hoc form alone, answered through the public
    request stream. It returns before this page builds anything, so the owner's
    at-risk board, its reads of the paper book and every Apply control never
    exist on the public origin. The public screen names this module so
    ``live_screens.private_route`` stays true.

    Tier-3 reader. **At-Risk Board** version-polls ``options:paper_account`` +
    ``options:captured`` for the board, enqueues a ``rescue`` command on row-click,
    and version-polls the per-id ``options:rescue:<id>`` advisory to paint the
    ranked candidate cards. **Ad-hoc Trade** is a Calculator-style leg editor
    (strategy picker + Symbol/Load + Expiry + Contracts + the full leg table) that
    maps its legs to a credit-structure spec (``adhoc_spec_from_legs``) and enqueues
    ``rescue_adhoc``; its own version-poll on ``options:rescue:adhoc`` paints the
    (advisory-only) cards. The two tabs track their selection/advisory SEPARATELY so
    they never cross-wire. Mirrors ``calculator.py`` / ``simulator.py`` idioms
    (``bus_client.request`` / ``read`` / ``read_version`` + ``@guard``).

    Built on the page kit (``pages/ui_kit.py``, the 2026-09-19 consistency
    standard). ⚠ The rescue menu's spinner is the reason this page needed it:
    each menu is ONE ``kit.region``, so the spinner lives on the region's outer
    element and the repaint clears only ``region.content``. Before that both
    spinners were built INSIDE the cards column a row click clears, so each was
    deleted the first time it was used and the menu built in silence."""
    if public:
        from . import rescue_live
        return rescue_live.render()
    # The private page on the public origin would be a bug: nothing routes it
    # there (the public screen passes public=True). The gate is the belt the
    # live-commands guard asks every published module for, beside the braces
    # of never building the page at all - the swing.py precedent.
    import shell as _shell_gate
    _may_enqueue = _shell_gate.may_enqueue()
    import bus_client
    from nicegui import run, ui

    from pages import ui_kit as kit
    from pages.ui_guard import guard, guard_async

    from .calculator import chain_expiries, chain_strikes
    from . import leg_editor
    from .strategy_menu import build_strategy_menu
    from . import strategies as _strategies
    from .strategies import strategy_label

    def _adhoc_unsupported(code):
        """True + pops a 'not available yet' message when a strategy the rescue
        engine can't advise on yet is selected/computed."""
        if code in RESCUE_ADHOC_SUPPORTED:
            return False
        kit.toast("warn",
                  f"Rescue for '{strategy_label(code)}' is not available yet.")
        return True

    # Page state (local closure, not module globals — built per request). Board and
    # ad-hoc keep independent selection + advisory tracking.
    state: dict = {
        "paper": None, "paper_ver": None,
        "captured": None, "captured_ver": None,
        "board_id": None, "board_source": None,
        "board_advisory": None, "board_advisory_ver": None,
        "rows_by_id": {},          # id -> raw display row (for source/symbol)
        "adhoc_selected": False,
        "adhoc_advisory": None, "adhoc_advisory_ver": None,
    }
    # Ad-hoc chain sub-state (shares the Calculator's calc_chain cache).
    # ``expirations`` is every expiry the SYMBOL lists; ``chain`` holds only the
    # ones whose strikes have arrived. ``pending_move`` is the expiry the user
    # picked while its strikes were still being fetched; ``applying`` suppresses
    # the change handler while the page sets the dropdown itself.
    adhoc: dict = {"chain": None, "spot": 0.0, "chain_ver": None,
                   "chain_fetching": False, "contracts": 1,
                   "expirations": None, "chain_symbol": None,
                   "pending_move": None, "applying": False}

    # ── shared candidate-card rendering (per-container so each tab owns its own
    # cards column + advisory head; the board passes the confirm/apply factory,
    # the ad-hoc tab passes a no-op since its cards are all advisory-only) ──────
    def _render_cards_into(container, head_label, advisory, apply_factory, empty_text):
        container.clear()
        if not advisory:
            head_label.text = empty_text
            return
        head_label.text = summary_line(advisory)
        cards = candidate_card_rows(advisory)
        # candidate_card_rows strips the raw candidate; re-pair so Apply can send it.
        raw_cands = advisory.get("candidates") or []
        if advisory.get("error") or not cards:
            with container:
                kit.empty(advisory.get("error") or "No rescue candidates available.")
            return
        with container:
            draw_verdict(advisory)
        for i, card in enumerate(cards):
            raw = raw_cands[i] if i < len(raw_cands) else {}
            render_candidate_card(container, {**card, "_raw": raw}, apply_factory)

    def _notify_apply_result(adv):
        res = (adv or {}).get("apply_result")
        if not res:
            return
        if res.get("ok"):
            kit.toast("ok", "Rescue applied.")
        elif res.get("stale"):
            # The toast is where the full sentence belongs; the summary prefix
            # above stays short because a headline continues after it.
            kit.toast("warn", "Prices moved — nothing was applied. Check the "
                              "new numbers and try again.")
        else:
            kit.toast("error", f"Apply failed: {res.get('error') or 'unknown'}")

    def _noop_apply(_card):
        return lambda: None

    # ── tabs: folder-style subtabs mounted under the main strip (app standard,
    # like Gamma/Scanner/Simulator) via shell.subtab_slot(); falls back inline
    # when the slot is absent (standalone render / tests). ────────────────────
    import shell as _shell
    _slot = _shell.subtab_slot()

    def _build_tabs():
        with ui.tabs().classes("compact-subtabs").props(
                "dense no-caps inline-label align=left") as t:
            tb = ui.tab("At-Risk Board")
            ta = ui.tab("Ad-hoc Trade")
            for _tab, _key in ((tb, "At-Risk Board"), (ta, "Ad-hoc Trade")):
                with _tab:
                    ui.tooltip(_page_help.subtab_help("/options/rescue", _key)
                               ).props("delay=350 max-width=340px")
        return t, tb, ta

    if _slot is not None:
        with _slot:
            tabs, tab_board, tab_adhoc = _build_tabs()
    else:
        tabs, tab_board, tab_adhoc = _build_tabs()
    _shell.bind_breadcrumb_leaf(tabs, initial="At-Risk Board")   # default on tab_panels

    with kit.page():
        kit.header(screen_names.name("/options/rescue"))
        # The board merges two views ON DEMAND and the menu is computed per
        # click, so there is no one view whose publish time this page could
        # stamp — the header carries the title alone.
        waiting = kit.empty(_copy.WAITING_OPTIONS)
        with ui.tab_panels(tabs, value=tab_board).classes("w-full flush-panels"):
            # ── BOARD PANEL: at-risk table (left) + advisory cards (right) ─────
            with ui.tab_panel(tab_board):
                with ui.row().classes("w-full gap-4 no-wrap items-start") as board_body:
                    with ui.column().classes("min-w-0 grow-[3] shrink basis-0"):
                        at_risk_tbl = kit.table(
                            at_risk_columns(),
                            numeric=("short_delta", "pnl", "heat"))
                        # Color the heat cell by zone (scanner's composite_score idiom).
                        at_risk_tbl.add_slot("body-cell-heat", r"""
                          <q-td :props="props">
                            <q-badge :class="props.row._heat_class"
                                     :label="props.value ?? '—'"/>
                          </q-td>
                        """)
                        # P&L + Δ short shown with exactly 2 decimals (kill float tails).
                        at_risk_tbl.add_slot("body-cell-pnl", r"""
                          <q-td :props="props" class="text-right">
                            {{ props.value == null ? '—' : Number(props.value).toFixed(2) }}
                          </q-td>
                        """)
                        at_risk_tbl.add_slot("body-cell-short_delta", r"""
                          <q-td :props="props" class="text-right">
                            {{ props.value == null ? '—' : Number(props.value).toFixed(2) }}
                          </q-td>
                        """)
                        at_risk_empty = kit.empty(
                            "No tested or critical positions right now.")
                    # Right: the ranked rescue menu for the selected board position.
                    with ui.column().classes("min-w-0 grow-[2] shrink basis-0 gap-2"):
                        advisory_head = kit.section_title(
                            "Select an at-risk position to see rescue options.")
                        # Persistent chart at first render (ESM import-map gotcha): a
                        # minimal payoff placeholder on the DEFAULT-active tab so any
                        # later dynamically-added chart resolves the ESM import map.
                        payoff_chart = ui.highchart(_payoff_figure(None)).classes("w-full")
                        payoff_chart.set_visibility(False)
                        # Computing an advisory reprices every leg against fresh
                        # chains; until it lands the previous position's menu is
                        # still on screen under the new selection. The spinner
                        # sits on the region's OUTER element, so clearing the
                        # cards can never delete it (it used to, every click).
                        advisory = kit.region("Building the rescue menu…")
                        cards_col = advisory.content

            # ── AD-HOC PANEL: Calculator-style leg editor (left) + advisory ────
            with ui.tab_panel(tab_adhoc):
                with ui.row().classes("w-full gap-4 no-wrap items-start"):
                    with ui.column().classes("min-w-0 grow-[3] shrink basis-0 gap-3"):
                        with kit.control_bar():
                            # ⚠ The three STOCK structures are excluded: this form
                            # BOOKS into the paper account, and that account cannot
                            # hold shares inside ``paper_positions`` — they live in
                            # ``equity_lots``, which is the whole reason that table
                            # exists. A covered call submitted here would be stored
                            # as a bare short call, the same defect shape as the
                            # iron butterfly this form relabels an iron condor.
                            with kit.field("Strategy"):
                                adhoc_strat = build_strategy_menu(
                                    value="PCS", classes="w-52", boxed=True,
                                    caption=False,
                                    exclude=_strategies.STOCK_STRATEGIES)
                            adhoc_sym = kit.symbol_field(on_load=lambda: _adhoc_load(),
                                                         width="w-40")
                            adhoc_load_btn = kit.button("Load", kind="primary",
                                                        icon="cloud_upload",
                                                        on_click=lambda: _adhoc_load())
                            adhoc_exp_sel = kit.select_field("Expiry", [], width="w-44")
                            adhoc_contracts = kit.number_field("Contracts", value=1,
                                                               min=1, max=100,
                                                               integer=True)
                        adhoc_status = kit.status_line(
                            "Pick a strategy, load a symbol, then set the legs.")
                        # Legs card (header-table editor, shared with the Calculator).
                        adhoc_leg_box = ui.column().classes("gap-2 w-full")
                        adhoc_compute_btn = kit.button("Compute rescue options",
                                                       kind="primary", icon="healing")
                    # Right: the ranked (advisory-only) rescue menu for the ad-hoc trade.
                    with ui.column().classes("min-w-0 grow-[2] shrink basis-0 gap-2"):
                        adhoc_head = kit.section_title(
                            "Define a trade and compute rescue options.")
                        adhoc_advice = kit.region("Building the rescue menu…")
                        adhoc_cards_col = adhoc_advice.content

    # ── at-risk board ────────────────────────────────────────────────────────
    def _render_at_risk():
        rows = at_risk_rows(state["paper"], state["captured"])
        state["rows_by_id"] = {r["id"]: r for r in rows}
        at_risk_tbl.rows = _table_rows(rows)
        # Re-stamp: a 2 s repaint rebuilds every row dict, so the accent on the
        # position whose menu is on screen has to be put back each time.
        kit.mark_selected(at_risk_tbl.rows, state["board_id"])
        at_risk_tbl.update()
        at_risk_empty.set_visibility(not rows)

    # Built ONCE at the page's own level and retitled per candidate: a dialog
    # built inside a repainted container dies with its slot (the swing.py
    # precedent), and this one is built from a card the next poll replaces.
    apply_dlg = kit.confirm(
        "Apply this rescue?",
        # The single most reassuring fact on the page, and it was
        # implementation-speak.
        "This adjusts your paper position. No real money, and no live order is placed.",
        confirm_text="Apply", on_confirm=lambda: _confirm_apply())
    pending = {"candidate": None}

    def _confirm_apply_factory(candidate):
        @guard
        def _open():
            pending["candidate"] = candidate
            apply_dlg.title.text = \
                f"Apply rescue: {candidate.get('title') or 'this action'}?"
            apply_dlg.open()
        return _open

    def _confirm_apply():
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        candidate = pending["candidate"]
        if not candidate:
            return
        adv = state["board_advisory"] or {}
        bus_client.request("options", {"type": "rescue_apply", "args": {
            "position_id": adv.get("position_id") or state["board_id"],
            "candidate": candidate.get("_raw") or {}}})
        kit.toast("info", "Applying the rescue — the result appears here.")
        advisory.busy.show("Applying…")

    def _render_board_cards():
        _render_cards_into(cards_col, advisory_head, state["board_advisory"],
                           _confirm_apply_factory,
                           "Select an at-risk position to see rescue options.")

    @guard
    def _select(event):
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        row = (event.args[1] if isinstance(event.args, list) and len(event.args) > 1
               else event.args)
        if not isinstance(row, dict):
            return
        rid = row.get("id")
        src = state["rows_by_id"].get(rid, {})
        state["board_id"] = rid
        state["board_source"] = src.get("source")
        kit.mark_selected(at_risk_tbl.rows, rid)
        at_risk_tbl.update()
        advisory_head.text = f"Computing rescue options for {src.get('symbol') or rid}…"
        # Clear the PREVIOUS position's menu, then spin. The spinner is on the
        # region's outer element, so the clear cannot reach it.
        cards_col.clear()
        advisory.busy.show()
        # Enqueue the rescue command — args shape matches handlers'
        # command.args["position_id"]. ``source`` routes paper vs captured
        # (captured → advisory-only menu, no Apply).
        bus_client.request("options", {"type": "rescue",
                                       "args": {"position_id": rid,
                                                "source": state["board_source"] or "paper"}})

    at_risk_tbl.on("rowClick", _select)

    # ── ad-hoc trade rescue: Calculator-style leg editor ──────────────────────
    def _adhoc_strikes_for(expiry, otype):
        chain = adhoc.get("chain") or {}
        if expiry:
            return chain_strikes(chain, expiry, otype)
        # Union across expiries (pre-load / before a per-leg expiry is set).
        out = set()
        for e in chain_expiries(chain):
            out.update(chain_strikes(chain, e, otype))
        return sorted(out)

    def _adhoc_expiries_for():
        """Expiries whose STRIKES are here — the per-leg dropdowns and every
        strike ladder read this. Never the listed set: a leg parked on an expiry
        with no ladder has nothing to snap to."""
        return chain_expiries(adhoc.get("chain") or {})

    def _adhoc_listed_expiries():
        """Every expiration the symbol lists — what the top Expiry dropdown
        offers. Falls back to the loaded set for a payload that carries no
        ``expirations`` (a symbol whose expiration list could not be fetched
        falls back to the old fixed-window chain, which lists nothing)."""
        return list(adhoc.get("expirations") or _adhoc_expiries_for())

    def _adhoc_fetch_leg_expiry(expiry):
        """One leg was picked onto an expiry whose strikes are not here. Fetch
        them; the leg keeps its strike meanwhile and snaps onto the ladder in
        ``_adhoc_merge_chain``. Only that leg moves - the top dropdown's pick
        moves them all."""
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        bus_client.request("options", {"type": "calc_load_expiry", "args": {
            "symbol": adhoc.get("chain_symbol") or _adhoc_sym(),
            "expiry": expiry}})
        adhoc_status.text = f"Loading strikes for {expiry}…"

    adhoc_editor = leg_editor.build_leg_editor(
        adhoc_leg_box, strikes_for=_adhoc_strikes_for, expiries_for=_adhoc_expiries_for,
        show_premium=True, header=True,
        spot_getter=lambda: float(adhoc.get("spot") or 0.0),
        # Every leg's dropdown lists every expiration, as the top one does.
        listed_expiries_for=_adhoc_listed_expiries,
        on_expiry_needed=_adhoc_fetch_leg_expiry)

    def _adhoc_scale_qty(factor):
        """Multiply every leg's qty by ``factor`` (ratio-preserving), like the
        Calculator's Contracts multiplier."""
        if factor == 1:
            return
        legs = adhoc_editor.get_legs()
        if not legs:
            return
        for leg in legs:
            leg["qty"] = max(1, round(int(leg.get("qty", 1) or 1) * factor))
        adhoc_editor.set_legs(legs)

    def _adhoc_seed_template():
        """Apply the selected strategy template, scale it by the current Contracts,
        and propagate the chosen expiry to every leg (tolerates an empty chain)."""
        adhoc_editor.apply_template(adhoc_strat.value)
        _adhoc_scale_qty(max(1, int(adhoc_contracts.value or 1)))
        if adhoc_exp_sel.value:
            adhoc_editor.apply_expiry(adhoc_exp_sel.value)

    @guard
    def _adhoc_on_strategy(_e=None):
        _adhoc_seed_template()
        _adhoc_unsupported(adhoc_strat.value)   # gentle heads-up on select

    def _adhoc_set_expiry(value):
        """Set the Expiry dropdown from CODE, firing nothing. Assignment runs
        NiceGUI's change handlers, and this page's would enqueue a fetch for the
        expiry the load just brought — on every load."""
        adhoc["applying"] = True
        try:
            adhoc_exp_sel.value = value
        finally:
            adhoc["applying"] = False
        adhoc_exp_sel.update()

    @guard
    def _adhoc_on_expiry():
        """An expiry pick moves every leg there. One whose strikes are not here
        yet is fetched first (``calc_load_expiry``); the legs move when it lands,
        in ``_adhoc_merge_chain``."""
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        if adhoc.get("applying"):
            return
        expiry = adhoc_exp_sel.value
        if not expiry:
            return
        if expiry not in _adhoc_expiries_for():
            adhoc["pending_move"] = expiry
            bus_client.request("options", {"type": "calc_load_expiry", "args": {
                "symbol": adhoc.get("chain_symbol") or _adhoc_sym(),
                "expiry": expiry}})
            adhoc_status.text = f"Loading strikes for {expiry}…"
            return
        adhoc["pending_move"] = None
        adhoc_editor.apply_expiry(expiry)

    @guard
    def _adhoc_on_contracts():
        new = max(1, int(adhoc_contracts.value or 1))
        old = adhoc.get("contracts") or 1
        if new != old:
            _adhoc_scale_qty(new / old)
        adhoc["contracts"] = new

    def _adhoc_chain_line():
        """The status line: how much of the chain is here. It says the rest load
        on demand only while that is TRUE — a line that keeps promising more
        after everything has arrived is the reason a strike will not snap where
        the reader expects, and it would be pointing at the wrong thing."""
        listed, loaded = _adhoc_listed_expiries(), _adhoc_expiries_for()
        if not listed:
            return "No chain data for that symbol."
        if len(loaded) < len(listed):
            return (f"Chain loaded — {len(listed)} expirations, strikes for "
                    f"{len(loaded)} so far; the rest load when you pick one.")
        return f"Chain loaded — {len(listed)} expirations."

    def _adhoc_merge_chain(cc):
        """One more expiry's strikes arrived (``calc_load_expiry``). Nothing is
        re-seeded — the structure the user built survives a merge — and the
        pending pick moves the legs only once its ladder is really here."""
        adhoc["chain"] = cc.get("chain")
        adhoc["expirations"] = cc.get("expirations") or adhoc.get("expirations")
        move = adhoc.get("pending_move")
        loaded = _adhoc_expiries_for()
        if move and move == cc.get("added") and cc.get("failed"):
            adhoc["pending_move"] = None
            # Back to an expiry that HAS a ladder, so the form stops offering
            # strikes that are not coming. No toast beside it: the line below
            # says the same thing where the reader is already looking.
            on = next((leg.get("expiry") for leg in adhoc_editor.get_legs()
                       if leg.get("expiry") in loaded), None)
            _adhoc_set_expiry(on or (loaded[0] if loaded else None))
            adhoc_editor.refresh_options()
            adhoc_status.text = f"Could not load strikes for {move}."
            return
        added = cc.get("added")
        if added and cc.get("failed"):
            # A single leg's pick whose ladder is never coming: back onto an
            # expiry that has one, before its placeholder strike is priced.
            legs = adhoc_editor.get_legs()
            if loaded and any(leg.get("expiry") == added for leg in legs):
                for leg in legs:
                    if leg.get("expiry") == added:
                        leg["expiry"] = loaded[0]
                adhoc_editor.set_legs(legs)
            adhoc_status.text = f"Could not load strikes for {added}."
            return
        if move and move in loaded:
            adhoc["pending_move"] = None
            adhoc_editor.apply_expiry(move)
        else:
            adhoc_editor.refresh_options()
        adhoc_status.text = _adhoc_chain_line()

    def _adhoc_apply_chain(cc):
        # Released FIRST, and in this function rather than on the happy path:
        # a symbol with no chain still lands here (``cc`` may be None / empty),
        # and anything below that raises must not leave Load spinning until the
        # 30 s backstop.
        kit.set_busy(adhoc_load_btn, False)
        cc = cc or {}
        # A merge carries ``added`` and the WHOLE payload; it must not reset the
        # selection or re-seed the legs. Symbol-checked, because this cache is
        # shared with the Calculator and a merge there is not ours.
        if (cc.get("added") and adhoc.get("chain") is not None
                and str(cc.get("symbol") or "").upper()
                == str(adhoc.get("chain_symbol") or "").upper()):
            _adhoc_merge_chain(cc)
            return
        adhoc["pending_move"] = None
        adhoc["chain_symbol"] = cc.get("symbol")
        adhoc["chain"] = cc.get("chain")
        adhoc["expirations"] = cc.get("expirations")
        if cc.get("price"):
            adhoc["spot"] = round(cc["price"], 2)
        listed = _adhoc_listed_expiries()
        adhoc_exp_sel.options = listed
        if listed and adhoc_exp_sel.value not in listed:
            # The nearest listed expiry is always one the lazy load brought, so
            # this selection never needs a fetch of its own.
            _adhoc_set_expiry(listed[0])
        else:
            adhoc_exp_sel.update()
        # Re-seed the legs against the real chain so strikes snap to the ladder —
        # unless the user has manually edited them (then just refresh dropdowns).
        if not adhoc_editor.is_dirty():
            _adhoc_seed_template()
        else:
            adhoc_editor.refresh_options()
        adhoc_status.text = _adhoc_chain_line()

    def _adhoc_sym():
        return (adhoc_sym.value or "").strip().upper()

    def _adhoc_wanted_expiries():
        """Expiries the load must bring WITH it: the one selected now and the
        ones the legs sit on. Either missing would coerce a strike away before
        the form could ask for it."""
        out = {adhoc_exp_sel.value}
        for leg in adhoc_editor.get_legs():
            out.add(leg.get("expiry"))
        return sorted(str(e) for e in out if e)

    @guard
    def _adhoc_load():
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        sym = _adhoc_sym()
        if not sym:
            kit.toast("warn", "Enter a symbol first.")
            return
        adhoc_status.text = f"Loading {sym} chain…"
        # Shares the Calculator's calc_chain cache (single-user, one page at a
        # time). ``lazy``: the payload lists EVERY expiration the symbol has, and
        # the Expiry dropdown offers all of them — the eager today→+60d fetch
        # this replaced offered a handful, and rolling out in time is what this
        # form is for. Strikes come for the nearest two plus the ones already in
        # use; the rest are fetched one per pick. It is also the only shape a big
        # chain survives: ONE whole-chain /chains call times out at the proxy's
        # 30 s for SPY, and $SPX's 60 days does not fit a single request.
        bus_client.request("options", {"type": "calc_load", "args": {
            "symbol": sym, "lazy": True, "expiries": _adhoc_wanted_expiries()}})
        # After the enqueue, never before the empty-symbol return above: nothing
        # was sent there, so nothing would arrive to release it.
        kit.set_busy(adhoc_load_btn)

    @guard_async
    async def _adhoc_poll_chain():
        # Cheap :ver probe on the loop; the ~10 MB chain payload is read OFF the loop
        # via run.io_bound (mirrors calculator.py). Version-gated + in-flight-guarded
        # so the big read happens only on a fresh publish, never stacking.
        version = bus_client.read_version("options:calc_chain")
        if version == adhoc["chain_ver"] or adhoc.get("chain_fetching"):
            return
        adhoc["chain_ver"] = version
        adhoc["chain_fetching"] = True
        try:
            cc = await run.io_bound(bus_client.read, "options:calc_chain")
        finally:
            adhoc["chain_fetching"] = False
        _adhoc_apply_chain(cc)

    @guard
    def _adhoc_compute():
        # Gate on the selected strategy first: an unsupported one pops the
        # "not available yet" message instead of a confusing structure error.
        if not _may_enqueue:
            return          # the public origin uses rescue_live only
        if _adhoc_unsupported(adhoc_strat.value):
            return
        spec = adhoc_spec_from_legs(adhoc_sym.value, adhoc_editor.get_legs())
        if spec.get("error"):
            kit.toast("warn", spec["error"])
            return
        state["adhoc_selected"] = True
        state["adhoc_advisory"] = None
        # Baseline to the CURRENT adhoc version so a stale prior result doesn't
        # flash; the poll renders only when the fresh publish bumps it.
        state["adhoc_advisory_ver"] = bus_client.read_version("options:rescue:adhoc")
        adhoc_head.text = f"Computing rescue options for {spec['symbol']}…"
        adhoc_cards_col.clear()
        adhoc_advice.busy.show()
        bus_client.request("options", {"type": "rescue_adhoc", "args": {"spec": spec}})

    # The Load button and the Symbol field are already wired where they are
    # built: ``kit.symbol_field`` owns the one Symbol behaviour (Enter always
    # loads, tab-out loads only a CHANGED symbol).
    adhoc_compute_btn.on_click(_adhoc_compute)
    adhoc_strat.on_value_change(_adhoc_on_strategy)
    adhoc_exp_sel.on_value_change(lambda e: _adhoc_on_expiry())
    adhoc_contracts.on_value_change(lambda e: _adhoc_on_contracts())
    _adhoc_seed_template()   # seed the default PCS template (tolerates empty chain)
    # Track the current calc_chain version WITHOUT applying a possibly-stale cached
    # chain (a prior symbol's); the poll applies only a fresh publish after Load.
    adhoc["chain_ver"] = bus_client.read_version("options:calc_chain")

    # ── version-poll repaint (fetch-free) ────────────────────────────────────
    @guard
    def _poll_boards():
        pv = bus_client.read_version("options:paper_account")
        cv = bus_client.read_version("options:captured")
        absent = pv is None and cv is None
        waiting.set_visibility(absent)
        board_body.set_visibility(not absent)
        changed = False
        if pv != state["paper_ver"]:
            state["paper_ver"] = pv
            state["paper"] = bus_client.read("options:paper_account")
            changed = True
        if cv != state["captured_ver"]:
            state["captured_ver"] = cv
            state["captured"] = bus_client.read("options:captured")
            changed = True
        if changed:
            _render_at_risk()

    @guard
    def _poll_board_advisory():
        rid = state["board_id"]
        if rid is None:
            return
        ver = bus_client.read_version(f"options:rescue:{rid}")
        if ver == state["board_advisory_ver"]:
            return
        state["board_advisory_ver"] = ver
        adv = bus_client.read(f"options:rescue:{rid}")
        state["board_advisory"] = adv or None
        advisory.busy.hide()
        _render_board_cards()
        _notify_apply_result(adv)

    @guard
    def _poll_adhoc_advisory():
        if not state["adhoc_selected"]:
            return
        ver = bus_client.read_version("options:rescue:adhoc")
        if ver == state["adhoc_advisory_ver"]:
            return
        state["adhoc_advisory_ver"] = ver
        adv = bus_client.read("options:rescue:adhoc")
        state["adhoc_advisory"] = adv or None
        adhoc_advice.busy.hide()
        _render_cards_into(adhoc_cards_col, adhoc_head, state["adhoc_advisory"],
                           _noop_apply, "Define a trade and compute rescue options.")
        _notify_apply_result(adv)

    # Initial paint (graceful-empty when the service is cold).
    state["paper_ver"] = bus_client.read_version("options:paper_account")
    state["captured_ver"] = bus_client.read_version("options:captured")
    state["paper"] = bus_client.read("options:paper_account")
    state["captured"] = bus_client.read("options:captured")
    _absent = state["paper_ver"] is None and state["captured_ver"] is None
    waiting.set_visibility(_absent)
    board_body.set_visibility(not _absent)
    _render_at_risk()

    # Opening the page with an empty board → recompute captured marks ("Refresh
    # Marks") so freshly-CUT signals surface. The version-poll repaints when the
    # repriced captured view lands. Fires once on load, not on every poll.
    def _refresh_captured():
        if not _may_enqueue:
            return          # never on the public origin, which draws no board
        bus_client.request("options", {"type": "captured_reprice"})
        at_risk_empty.text = "No at-risk positions yet — refreshing captured marks…"

    if not _absent and not at_risk_tbl.rows:
        _refresh_captured()

    ui.timer(2.0, _poll_boards)
    ui.timer(2.0, _poll_board_advisory)
    ui.timer(1.0, _adhoc_poll_chain)
    ui.timer(2.0, _poll_adhoc_advisory)


def _payoff_figure(_unused):
    """Minimal placeholder payoff chart.

    A persistent ``ui.highchart`` must exist at first render so any dynamically
    added/updated chart on the page resolves the ESM import map (documented
    gotcha). We don't draw a real payoff curve yet — kept intentionally minimal."""
    return {
        "chart": {"type": "line", "backgroundColor": "transparent", "height": 240},
        "title": {"text": "", "style": {"color": "#e6e6e6"}},
        "credits": {"enabled": False},
        "accessibility": {"enabled": False},
        "legend": {"enabled": False},
        "xAxis": {"labels": {"style": {"color": "#bdbdbd"}}},
        "yAxis": {"title": {"text": ""}, "labels": {"style": {"color": "#bdbdbd"}}},
        "series": [],
    }
