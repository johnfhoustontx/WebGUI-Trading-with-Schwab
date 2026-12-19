"""The paper books' loss caps, from ``config/paper.toml``.

Two books, one file. Per trade:

* ``max_risk_per_trade`` - the automatic Paper Account's cap on one trade. It
  also sizes the scanner's width search (``scanner_engine.DEFAULT_MAX_RISK_DOLLARS``),
  so a width whose single contract busts it is never emitted.
* ``ledger_max_risk_per_trade`` - the Paper Ledger's cap, the book the webgui
  Paper button opens into. ``0`` means NO per-trade limit (shipped so since
  2026-11-23); then the Strategy Finder and the Income Window size their credit
  spreads against the Account's cap instead of this one.

And the summed max loss in one underlying and in one sector
(``shared/book_caps.py`` evaluates them), again one pair per book:
``max_risk_per_symbol`` / ``max_risk_per_sector`` for the Account and
``ledger_max_risk_per_symbol`` / ``ledger_max_risk_per_sector`` for the Ledger.
Until 2026-11-21 both books shared one pair, hard-coded in ``config_paper.py``.

Both per-trade caps shipped at $750 (operator decision, 2026-09-22; the Account's
was $250). On 2026-11-21 the operator raised the Account's to $1,500, with its
symbol cap to $1,500 (one full trade per name, as before) and its sector cap to
$3,000 (two names per sector, as before); the Ledger kept $750 / $750 / $1,500.
On 2026-11-23 the operator took the Ledger's $750 per-trade cap off completely
(``0``) and raised its symbol cap to $1,500, so a single Paper trade up to the
$1,500 sector cap can open.

Read by ``options-scanner/config_paper.py``, which keeps the module-level
constants every consumer already imports. Missing file, bad TOML or a missing or
unusable value -> the built-in default, never a raise.
"""
import math

from repo_paths import PAPER_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "risk": {
        "max_risk_per_trade": 1500.0,
        "ledger_max_risk_per_trade": 0.0,      # 0 = no per-trade limit
        "max_risk_per_symbol": 1500.0,
        "max_risk_per_sector": 3000.0,
        "ledger_max_risk_per_symbol": 1500.0,
        "ledger_max_risk_per_sector": 1500.0,
    },
    # A leg quoted with NO BID is still a market when its offer is at or under
    # this many dollars a share: the option is nearly worthless, which is what
    # the long leg of a winning spread looks like near expiry. Above it, a zero
    # bid is a broken quote and the position is left unmarked for that cycle.
    # A leg priced under its no-arbitrage floor (shared.quotes.below_floor) by
    # more than the larger of floor_tolerance dollars a share and
    # floor_tolerance_pct percent of the floor is not a market for a mark.
    "marks": {"zero_bid_max_ask": 0.25, "chain_max_age_sec": 45,
              "floor_tolerance": 0.05, "floor_tolerance_pct": 2.0},
    # The Paper Ledger marked live from the option stream (options_svc/ledger_live).
    "live_marks": {
        "enabled": True,
        "exits": True,
        "interval_sec": 3,
        "confirm_sec": 10,
        "peak_write_sec": 60,
    },
    # Every posted hourly trade idea is booked into the Paper Ledger as a
    # measurement, and a weekly review reads how they did.
    "idea_trades": {
        "enabled": True,
        "sizing": "live",
        "quantity": 1,
        "mark_interval_min": 5,
        "debit_stop_frac": 0.60,
        "clean_mae_pct": 25.0,
        "min_n": 5,
        "review_model": "sonnet",
    },
    # Quality-triggered trade ideas, in shadow: checked after every scan, booked
    # into the Paper Ledger as "idea_shadow" rows, never posted (idea_shadow.py).
    "idea_shadow": {
        "mode": "shadow",
        "min_grade": "Strong",
        "min_vol_rank": 50.0,
        "max_per_hour": 2,
        "min_gap_min": 20,
        "max_per_day": 10,
        "one_per_symbol": True,
    },
    # The market-context check on trade ideas (shadow first): the rules that veto a
    # candidate the market contradicts, and the thresholds they read.
    "idea_context": {
        "mode": "shadow",
        "rules": {
            "regime_opposes": True,
            "state_leans_against": True,
            "stressed_no_short_premium": True,
            "broad_market_opposes": True,
            "breadth_opposes": True,
            "sector_opposes": False,
            "board_trend_opposes": True,
            "short_premium_below_flip": True,
            "flow_opposes": True,
        },
        "broad_against_min": 4,
        "broad_min_rows": 4,
        "breadth_strong": 0.60,
        "breadth_weak": 0.40,
        "flow_window_min": 60,
        "flow_veto_min": 2,
        "flow_side_share": 0.5,
        "momentum_low": 33.0,
        "momentum_high": 67.0,
    },
    # One mechanical 0-DTE iron condor booked into the Paper Ledger each trading
    # morning ([slots.daily_condor]), past every cap, and measured there.
    "daily_condor": {
        "enabled": True,
        "symbol": "SPY",
        "short_delta": 0.15,
        "width": 5.0,
        "stop_mult": 2.0,
        "sizing": "live",
        "quantity": 1,
        "max_delta_miss": 0.05,
    },
}

load, reset_cache = toml_loader(PAPER_TOML, DEFAULTS, label="paper.toml")


def _dollars(key):
    """``[risk].<key>`` as a positive finite float, else the shipped default.

    A zero, negative, NaN or non-number cap would refuse every trade (or, as a
    NaN, silently switch the cap off), so it degrades rather than binds."""
    sec = load().get("risk")
    raw = sec.get(key) if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return DEFAULTS["risk"][key]
    val = float(raw)
    return val if math.isfinite(val) and val > 0 else DEFAULTS["risk"][key]


def zero_bid_max_ask() -> float:
    """The largest offer at which a leg with no bid still counts as quoted.
    Zero switches it off (a zero bid is never a market). A negative, NaN or
    non-number value reads as the shipped default."""
    sec = load().get("marks")
    raw = sec.get("zero_bid_max_ask") if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return DEFAULTS["marks"]["zero_bid_max_ask"]
    val = float(raw)
    return val if math.isfinite(val) and val >= 0 else DEFAULTS["marks"]["zero_bid_max_ask"]


def mark_floor_tolerance() -> tuple:
    """``(dollars, percent)``: how far under its no-arbitrage floor a leg's price
    may sit and still be marked (``shared.quotes.below_floor``). A negative, NaN,
    infinite or non-number value reads as the shipped default, each on its own."""
    sec = load().get("marks")
    sec = sec if isinstance(sec, dict) else {}
    out = []
    for key in ("floor_tolerance", "floor_tolerance_pct"):
        raw, default = sec.get(key), DEFAULTS["marks"][key]
        ok = not isinstance(raw, bool) and isinstance(raw, (int, float))             and math.isfinite(raw) and raw >= 0
        out.append(float(raw) if ok else default)
    return tuple(out)


def mark_chain_max_age_sec() -> int:
    """How old a stored chain a position MARK may be priced from, in seconds.
    (A fill always asks for one fetched now.) A negative, NaN or non-number
    value reads as the shipped default."""
    sec = load().get("marks")
    raw = sec.get("chain_max_age_sec") if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return DEFAULTS["marks"]["chain_max_age_sec"]
    val = float(raw)
    if not (math.isfinite(val) and val >= 0):
        return DEFAULTS["marks"]["chain_max_age_sec"]
    return int(val)


def live_marks() -> dict:
    """``[live_marks]``: the Paper Ledger's live marks. Always a full dict; each
    key that is missing or unusable reads as its shipped default on its own, and
    nothing here raises. ``enabled`` and ``exits`` must be real booleans;
    ``interval_sec`` is a whole 1..60, ``confirm_sec`` 0..300 and
    ``peak_write_sec`` 5..3600."""
    d = DEFAULTS["live_marks"]
    sec = load().get("live_marks")
    if not isinstance(sec, dict):
        sec = {}

    def _flag(key):
        v = sec.get(key)
        return v if isinstance(v, bool) else d[key]

    return {
        "enabled": _flag("enabled"),
        "exits": _flag("exits"),
        "interval_sec": _idea_int(sec.get("interval_sec"), 1, 60, d["interval_sec"]),
        "confirm_sec": _idea_int(sec.get("confirm_sec"), 0, 300, d["confirm_sec"]),
        "peak_write_sec": _idea_int(sec.get("peak_write_sec"), 5, 3600,
                                    d["peak_write_sec"]),
    }


def _idea_int(raw, lo, hi, default):
    """A whole number in ``lo..hi``; a bool, float or string is not one."""
    if isinstance(raw, bool) or not isinstance(raw, int):
        return default
    return raw if lo <= raw <= hi else default


def _idea_float(raw, lo, hi, default):
    """A finite number in ``(lo, hi]``: ``lo`` itself is refused."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    val = float(raw)
    return val if math.isfinite(val) and lo < val <= hi else default


SIZINGS = ("live", "fixed")


def _sizing(raw, default):
    """``"live"`` or ``"fixed"`` (any case, spaces trimmed), else ``default``."""
    if isinstance(raw, str) and raw.strip().lower() in SIZINGS:
        return raw.strip().lower()
    return default


def booking_quantity(cfg: dict, risk_per_contract) -> int:
    """How many contracts a self-managed Ledger row books (``[idea_trades]`` or
    ``[daily_condor]``, as ``cfg``).

    ``sizing = "live"``: the live order ticket's own opening size
    (``shared.live_order.default_contracts`` with ``config/live_orders.toml``'s
    ``default_risk_usd`` and ``max_contracts``), so the Ledger holds the number of
    contracts a live order of the same trade opens at (the operator's rule,
    2026-11-07). ``risk_per_contract`` is one contract's max loss in dollars; an
    unknown or unbounded one sizes 1, as the ticket does. ``"fixed"``: ``quantity``."""
    if cfg.get("sizing") != "live":
        return int(cfg["quantity"])
    from shared import live_order, live_orders_config   # lazy: only the bookers need it
    return live_order.default_contracts(risk_per_contract,
                                        live_orders_config.default_risk_usd(),
                                        live_orders_config.max_contracts())


def idea_trades() -> dict:
    """``[idea_trades]``: how the hourly trade ideas are booked into the Paper
    Ledger and reviewed. Always a full dict. Each key that is missing or unusable
    reads as its shipped default on its own - a bad ``quantity`` does not take
    the other keys with it - and nothing here raises.

    ``enabled`` must be a real boolean (a string such as ``"yes"`` is not one).
    ``sizing`` is ``"live"`` or ``"fixed"`` (see ``booking_quantity``).
    ``quantity`` and ``min_n`` are positive whole numbers; ``mark_interval_min``
    is 1..60 minutes; ``debit_stop_frac`` is a fraction in (0, 1];
    ``clean_mae_pct`` a percentage in (0, 100]; ``review_model`` a non-empty
    string."""
    d = DEFAULTS["idea_trades"]
    sec = load().get("idea_trades")
    if not isinstance(sec, dict):
        sec = {}
    enabled = sec.get("enabled")
    model = sec.get("review_model")
    return {
        "enabled": enabled if isinstance(enabled, bool) else d["enabled"],
        "sizing": _sizing(sec.get("sizing"), d["sizing"]),
        "quantity": _idea_int(sec.get("quantity"), 1, 10**6, d["quantity"]),
        "mark_interval_min": _idea_int(sec.get("mark_interval_min"), 1, 60,
                                       d["mark_interval_min"]),
        "debit_stop_frac": _idea_float(sec.get("debit_stop_frac"), 0.0, 1.0,
                                       d["debit_stop_frac"]),
        "clean_mae_pct": _idea_float(sec.get("clean_mae_pct"), 0.0, 100.0,
                                     d["clean_mae_pct"]),
        "min_n": _idea_int(sec.get("min_n"), 1, 10**6, d["min_n"]),
        "review_model": (model.strip() if isinstance(model, str) and model.strip()
                         else d["review_model"]),
    }


#: ``[idea_shadow] mode``: "off" books nothing, "shadow" books the picks into the
#: Ledger without posting them. There is no posting mode yet.
IDEA_SHADOW_MODES = ("off", "shadow")
#: ``[idea_shadow] min_grade`` -> the grades that qualify, best first.
IDEA_SHADOW_GRADES = {"Strong": ("Strong",), "Good": ("Strong", "Good")}


def idea_shadow() -> dict:
    """``[idea_shadow]``: the quality-triggered trade ideas, booked in shadow
    (``options_svc/idea_shadow.py``). Always a full dict; each key that is missing
    or unusable reads as its shipped default on its own, and nothing here raises.

    ``mode`` is one of ``IDEA_SHADOW_MODES``; ``min_grade`` a key of
    ``IDEA_SHADOW_GRADES`` (``grades`` is added, the qualifying grades);
    ``min_vol_rank`` 0..100, where 0 is off; ``max_per_hour`` 1..4;
    ``min_gap_min`` 0..59; ``max_per_day`` 1..30; ``one_per_symbol`` a real
    boolean."""
    d = DEFAULTS["idea_shadow"]
    sec = load().get("idea_shadow")
    if not isinstance(sec, dict):
        sec = {}
    mode = sec.get("mode")
    grade = sec.get("min_grade")
    one = sec.get("one_per_symbol")
    vol = sec.get("min_vol_rank")
    vol_ok = (not isinstance(vol, bool) and isinstance(vol, (int, float))
              and math.isfinite(float(vol)) and 0.0 <= float(vol) <= 100.0)
    grade = grade if grade in IDEA_SHADOW_GRADES else d["min_grade"]
    return {
        "mode": mode if mode in IDEA_SHADOW_MODES else d["mode"],
        "min_grade": grade,
        "grades": IDEA_SHADOW_GRADES[grade],
        "min_vol_rank": float(vol) if vol_ok else d["min_vol_rank"],
        "max_per_hour": _idea_int(sec.get("max_per_hour"), 1, 4, d["max_per_hour"]),
        "min_gap_min": _idea_int(sec.get("min_gap_min"), 0, 59, d["min_gap_min"]),
        "max_per_day": _idea_int(sec.get("max_per_day"), 1, 30, d["max_per_day"]),
        "one_per_symbol": one if isinstance(one, bool) else d["one_per_symbol"],
    }


#: ``[idea_context] mode``: "off" checks nothing, "shadow" checks and records.
IDEA_CONTEXT_MODES = ("off", "shadow")
#: ``[idea_context.rules]``: one switch per veto rule, in the order they are read.
IDEA_CONTEXT_RULES = ("regime_opposes", "state_leans_against",
                      "stressed_no_short_premium", "broad_market_opposes",
                      "breadth_opposes", "sector_opposes", "board_trend_opposes",
                      "short_premium_below_flip", "flow_opposes")


def _ctx_float(raw, lo, hi, default):
    """A finite number in ``lo..hi`` inclusive; a bool or string is not one."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    val = float(raw)
    return val if math.isfinite(val) and lo <= val <= hi else default


def idea_context() -> dict:
    """``[idea_context]``: the market-context check on trade ideas. Always a full
    dict; each key that is missing or unusable reads as its shipped default on its
    own, and nothing here raises.

    ``mode`` is one of ``IDEA_CONTEXT_MODES``; ``rules`` has a real boolean for
    each of ``IDEA_CONTEXT_RULES``; ``broad_against_min`` and ``broad_min_rows``
    1..7; ``breadth_strong`` 0.5..1.0; ``breadth_weak`` 0..0.5;
    ``flow_window_min`` 5..390; ``flow_veto_min`` 1..10; ``flow_side_share``
    0.5..1.0; ``momentum_low`` 0..50; ``momentum_high`` 50..100."""
    d = DEFAULTS["idea_context"]
    sec = load().get("idea_context")
    if not isinstance(sec, dict):
        sec = {}
    raw_rules = sec.get("rules")
    if not isinstance(raw_rules, dict):
        raw_rules = {}
    mode = sec.get("mode")
    return {
        "mode": mode if mode in IDEA_CONTEXT_MODES else d["mode"],
        "rules": {name: (raw_rules[name] if isinstance(raw_rules.get(name), bool)
                         else d["rules"][name]) for name in IDEA_CONTEXT_RULES},
        "broad_against_min": _idea_int(sec.get("broad_against_min"), 1, 7,
                                       d["broad_against_min"]),
        "broad_min_rows": _idea_int(sec.get("broad_min_rows"), 1, 7,
                                    d["broad_min_rows"]),
        "breadth_strong": _ctx_float(sec.get("breadth_strong"), 0.5, 1.0,
                                     d["breadth_strong"]),
        "breadth_weak": _ctx_float(sec.get("breadth_weak"), 0.0, 0.5,
                                   d["breadth_weak"]),
        "flow_window_min": _idea_int(sec.get("flow_window_min"), 5, 390,
                                     d["flow_window_min"]),
        "flow_veto_min": _idea_int(sec.get("flow_veto_min"), 1, 10,
                                   d["flow_veto_min"]),
        "flow_side_share": _ctx_float(sec.get("flow_side_share"), 0.5, 1.0,
                                      d["flow_side_share"]),
        "momentum_low": _ctx_float(sec.get("momentum_low"), 0.0, 50.0,
                                   d["momentum_low"]),
        "momentum_high": _ctx_float(sec.get("momentum_high"), 50.0, 100.0,
                                    d["momentum_high"]),
    }


def max_risk_per_trade() -> float:
    """The automatic Account's per-trade cap (and the scanner's width budget)."""
    return _dollars("max_risk_per_trade")


def ledger_max_risk_per_trade() -> float:
    """The Paper Ledger's per-trade cap, or ``0.0`` for NO per-trade limit.

    The one cap where zero is a setting rather than a typo: ``book_caps.evaluate``
    already skips the per-trade rung when the cap is falsy ("no per-trade
    limit"), and every other rung still binds. A negative, NaN or non-number
    value reads as the shipped default."""
    sec = load().get("risk")
    raw = sec.get("ledger_max_risk_per_trade") if isinstance(sec, dict) else None
    default = DEFAULTS["risk"]["ledger_max_risk_per_trade"]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    val = float(raw)
    return val if math.isfinite(val) and val >= 0 else default


def max_risk_per_symbol() -> float:
    """The automatic Account's summed max loss in one underlying."""
    return _dollars("max_risk_per_symbol")


def max_risk_per_sector() -> float:
    """The automatic Account's summed max loss in one sector."""
    return _dollars("max_risk_per_sector")


def ledger_max_risk_per_symbol() -> float:
    """The Paper Ledger's summed max loss in one underlying."""
    return _dollars("ledger_max_risk_per_symbol")


def ledger_max_risk_per_sector() -> float:
    """The Paper Ledger's summed max loss in one sector."""
    return _dollars("ledger_max_risk_per_sector")


def daily_condor() -> dict:
    """``[daily_condor]``: the daily 0-DTE iron condor booked into the Paper Ledger
    (``options_svc/daily_condor.py``). Always a full dict; each key that is missing
    or unusable reads as its shipped default on its own, and nothing here raises.

    ``enabled`` must be a real boolean; ``symbol`` a ticker ``shared.symbols``
    accepts; ``short_delta`` in (0, 0.5); ``width`` in (0, 100] dollars;
    ``stop_mult`` in (0, 20] - the stop is a LOSS of this multiple of the credit;
    ``sizing`` ``"live"`` or ``"fixed"`` (see ``booking_quantity``); ``quantity`` a
    whole number of condors, 1 or more, booked when ``sizing`` is ``"fixed"``; ``max_delta_miss`` in
    (0, 0.5) - how far a short's delta may sit from ``short_delta`` before the
    day is skipped rather than booked as something else."""
    from shared.symbols import clean_symbol

    d = DEFAULTS["daily_condor"]
    sec = load().get("daily_condor")
    if not isinstance(sec, dict):
        sec = {}
    enabled = sec.get("enabled")
    delta = _idea_float(sec.get("short_delta"), 0.0, 0.5, d["short_delta"])
    miss = _idea_float(sec.get("max_delta_miss"), 0.0, 0.5, d["max_delta_miss"])
    return {
        "enabled": enabled if isinstance(enabled, bool) else d["enabled"],
        "symbol": clean_symbol(sec.get("symbol")) or d["symbol"],
        "short_delta": delta if delta < 0.5 else d["short_delta"],
        "width": _idea_float(sec.get("width"), 0.0, 100.0, d["width"]),
        "stop_mult": _idea_float(sec.get("stop_mult"), 0.0, 20.0, d["stop_mult"]),
        "sizing": _sizing(sec.get("sizing"), d["sizing"]),
        "quantity": _idea_int(sec.get("quantity"), 1, 10**6, d["quantity"]),
        "max_delta_miss": miss if miss < 0.5 else d["max_delta_miss"],
    }
