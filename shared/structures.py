"""The option-structure taxonomy — which side the risk is on, and how many legs.

This is **vocabulary, not policy**: it answers "what shape is this position",
never "what should we do about it". The trader's rules live in
``config/trade_mgmt.toml`` (see ``shared/trade_mgmt.py``); the shapes here are
facts about the structures themselves, so they are code rather than config.

**It exists because the same three sets had reached SEVEN copies across tiers
that cannot import each other** — ``options-scanner`` engines and
``services/options_svc`` — and one of those copies was wrong:
``paper_adjust.apply_roll`` tested ``strategy in ("PCS", "IC")`` to pick the
option right, so a short put resolved to ``"CALL"`` and its roll would have been
priced off the call chain. It was unreachable only because single-leg positions
had no roll candidate to apply. The full census is in
docs/plans/2026-09-11-income-exit-rules-design.md §5.

⚠ Input is NORMALISED (stripped + upper-cased). ``paper_engine`` upper-cased
before testing and ``rescue`` did not, so the two genuinely disagreed about
``"short_put"``. One answer now, and it is the permissive one.
"""
import math

# The Income Window's cash-secured put. TWO spellings for ONE structure -
# SHORT_PUT on the scan side, NAKED_PUT on the Calculator/rescue side - and both
# can sit in the paper book, so anything keyed on one must accept the other.
SHORT_PUT = ("SHORT_PUT", "NAKED_PUT")

# The Income Window's covered call. A tuple rather than a bare string because
# the short put's history says a second spelling is a matter of time.
COVERED_CALL = ("COVERED_CALL",)

# ONE short option, not a spread: the two structures the Income Window opens.
SINGLE_LEG = SHORT_PUT + COVERED_CALL

# Put-side structures: the danger is the underlying FALLING toward the short
# strike. An iron condor is BOTH sides and counts as put-side here because
# ``short_strike`` holds its put short - the field every proximity test reads.
PUT_SIDE = ("PCS", "IC") + SHORT_PUT

# How many option legs it takes to CLOSE the structure. An iron condor is four,
# because it is a put spread AND a call spread; the income structures are one.
_LEGS = {"IC": 4, **{s: 1 for s in SINGLE_LEG}}

# What an unrecognised structure costs to close. Commissions are the consumer,
# and UNDER-billing an unknown structure makes an action look cheaper than it is
# against the alternatives it is ranked against - so the default is the spread.
_DEFAULT_LEGS = 2

# Debit structures the Paper LEDGER records, reprices and settles generically by
# their legs (paper_trader._create_debit_trade / signal_repricer.reprice_legs /
# legs_intrinsic_value). Anything NOT here that is not a credit spread is refused
# BY NAME at the top of create_paper_trade (a ValueError) - it used to fall into the
# credit branch and KeyError on ``short_strike``, protection the first such row to
# gain that field would have removed. The page's Paper button is pinned to this
# list by test_cross_tier_mirrors.
# ⚠ No straddle or strangle, long or short: they are ANALYSIS ONLY (D1,
# docs/plans/2026-09-12-straddle-strangle-design.md), pinned by
# options-scanner/tests/test_straddle_analysis_only.py.
LEDGER_DEBIT = ("LONG_CALL", "LONG_PUT", "BULL_CALL", "BEAR_PUT",
                "BUTTERFLY_CALL", "BUTTERFLY_PUT", "CONDOR_CALL", "CONDOR_PUT")

# The credit spreads the Paper LEDGER's credit branch books
# (paper_trader.create_paper_trade): the two-strike verticals and the iron condor,
# which carries TWO names - ``IC`` is the engine's key, ``IRON_CONDOR`` the Strategy
# Finder's. With LEDGER_DEBIT this is everything the Paper button may send; the
# page's list is pinned to their union by test_cross_tier_mirrors.
LEDGER_CREDIT = ("PCS", "CCS", "IC", "IRON_CONDOR")


# The structures the paper ACCOUNT's entry cycle may open ON ITS OWN, from a
# captured signal. An ALLOW-list on purpose: the cycle reads every open captured
# signal, its sizer and its order are written for a credit spread or an iron
# condor and nothing else, and the Market Scanner records other structures so
# their outcomes can be studied. A structure added anywhere else in the app is
# refused there by omission. ``IC`` only - ``IRON_CONDOR`` is the Strategy
# Finder's spelling, and nothing captured carries it.
ACCOUNT_AUTO_ENTRY = ("PCS", "CCS", "IC")

# The ``scanner_type`` of a row in ``signals.db`` that is TRACKED, not traded:
# a structure the Market Scanner records so its outcome can be measured. Such a
# row shares the credit spreads' tables with a different shape (a signed
# ``entry_credit``, a ``legs_json`` blob, no strike columns), so every reader of
# that store written for a credit spread must leave it out. The one list:
# ``signal_db``, the paper Account and the calibration tools all read it here.
TRACKED_SCANNER_TYPES = ("0DTE_STRUCT", "SWING_STRUCT")


def is_tracked_type(scanner_type) -> bool:
    """Is this ``scanner_type`` one of the tracked ones?"""
    return normalise(scanner_type) in TRACKED_SCANNER_TYPES


def not_tracked_sql(prefix="") -> str:
    """SQL for "not a tracked row", for a reader that writes its own query.

    ``IS NULL OR`` because ``NULL NOT IN (...)`` is NULL, which would silently
    drop every row from before the column was filled."""
    col = f"{prefix}scanner_type"
    listed = ",".join(f"'{t}'" for t in TRACKED_SCANNER_TYPES)
    return f"({col} IS NULL OR {col} NOT IN ({listed}))"


def normalise(strategy) -> str:
    """A structure name in canonical form; ``""`` for anything absent."""
    return str(strategy or "").strip().upper()


def canonical(strategy) -> str:
    """One name per STRUCTURE, collapsing alternate spellings.

    ``config/trade_mgmt.toml``'s ``[structures.*]`` tables are keyed on this, so
    the short put's two spellings cannot be handed different exit rules by
    someone editing one table and not noticing the other. Anything with a single
    spelling comes back normalised and otherwise untouched.
    """
    name = normalise(strategy)
    if name in SHORT_PUT:
        return SHORT_PUT[0]
    if name in COVERED_CALL:
        return COVERED_CALL[0]
    return name


def is_account_auto_entry(strategy) -> bool:
    """May the paper Account's entry cycle open this structure by itself?"""
    return normalise(strategy) in ACCOUNT_AUTO_ENTRY


def is_short_put(strategy) -> bool:
    """A cash-secured / naked short put, in either spelling."""
    return normalise(strategy) in SHORT_PUT


def is_covered_call(strategy) -> bool:
    return normalise(strategy) in COVERED_CALL


def is_single_leg(strategy) -> bool:
    """One short option — priced off that leg's own market, closed as one leg."""
    return normalise(strategy) in SINGLE_LEG


def is_put_side(strategy) -> bool:
    """True when the position's risk is to the DOWNSIDE."""
    return normalise(strategy) in PUT_SIDE


def short_right(strategy) -> str:
    """``"PUT"`` or ``"CALL"`` for the structure's SHORT leg — the option right a
    roll or a close has to be priced on. An iron condor answers ``"PUT"``, which
    is the same put-side approximation ``rescue.build_roll_out`` already warns
    about on its candidate."""
    return "PUT" if is_put_side(strategy) else "CALL"


def option_legs(strategy) -> int:
    """Option legs it takes to close the position — the commission leg count."""
    return _LEGS.get(normalise(strategy), _DEFAULT_LEGS)


# ── which side of a payoff is unbounded ────────────────────────────────────
# The engine emits explicit ``unbounded_profit`` / ``unbounded_loss`` flags; a
# signal cached before them carries only the legacy ``unbounded`` (True for
# either side), partitioned by ``max_profit``: only an unbounded-PROFIT long
# carries ``max_profit=None``. Exactly one side can be unbounded. The engine
# invariants behind that are pinned by options-scanner/tests/test_strategy_scanner.py.
# Until 2026-11-28 this was held three times (strategy_table, finder_view,
# tools/measure_finder_public).

def profit_unbounded(signal) -> bool:
    """True when the PROFIT side is unbounded (a long call)."""
    s = signal or {}
    if s.get("unbounded_profit"):
        return True
    return bool(s.get("unbounded")) and s.get("max_profit") is None


def loss_unbounded(signal) -> bool:
    """True when the LOSS side is unbounded (a naked short)."""
    s = signal or {}
    if s.get("unbounded_loss"):
        return True
    return bool(s.get("unbounded")) and s.get("max_profit") is not None


# ── a credit spread's own max loss ─────────────────────────────────────────

#: Shares per equity option contract.
CONTRACT_MULTIPLIER = 100


def credit_spread_max_loss(width, qty, credit_dollars) -> float:
    """A defined-risk spread's max loss in dollars, never below zero:
    ``width x 100 x qty`` less ``credit_dollars``, the credit the spread that
    REMAINS was sold for (all contracts). Rescue's candidates and the paper
    Account's applied rescue reserve this one figure (2026-11-28; 200,000
    measured inputs gave the same rounded figure as both old forms)."""
    return round(max(0.0, width * CONTRACT_MULTIPLIER * qty - credit_dollars), 2)


# ── the scanner's greek sign convention ────────────────────────────────────

def _finite(value):
    """A real number or ``None`` (``bool`` and non-finite floats rejected)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def position_greek(row, greek):
    """A scanner credit row's ``greek`` (``"theta"``/``"vega"``/``"delta"``) as the
    POSITION holds it, or ``None`` when the row cannot say.

    ⚠ **A scanner credit row's ``net_theta`` / ``net_vega`` are NOT
    position-signed.** ``scanner_engine.screen_spreads`` writes them as
    ``short.greek - long.greek`` - so a credit spread carries POSITIVE vega and
    NEGATIVE theta, the opposite of what the position holds - and
    ``build_iron_condors`` sums the two sides the same way. That convention is
    load-bearing (``signal_recorder`` stores it, the Paper page displays it), so
    it stays; what it must never do is reach anything that reads a position
    sign. It did: ``strategy_scanner._normalize_credit`` copied it into the
    Strategy Finder's normalized contract, where ``shared.vol_gate`` read every
    credit spread as LONG premium and never applied the floor, and
    ``strategy_scoring.fit_vol`` rewarded selling cheap volatility.

    The explicit ``entry_net_<greek>_position`` field wins when the row carries
    one (``screen_spreads`` writes delta, theta and vega; an adapted row carries
    all it can). Otherwise the row is taken to be in the scanner convention and
    its ``net_<greek>`` is negated - correct for a raw scanner row, and for an
    adapted row cached before the explicit fields existed.
    """
    row = row or {}
    explicit = _finite(row.get(f"entry_net_{greek}_position"))
    if explicit is not None:
        return explicit
    legacy = _finite(row.get(f"net_{greek}"))
    if legacy is None:
        return None
    return -legacy if legacy else 0.0
