import datetime as _dt
import math

from typing import Literal

from pydantic import ConfigDict, FiniteFloat, NonNegativeInt, StrictBool, field_validator

from .envelope import _Base


class ScanResult(_Base):
    """Options-scan payload produced by ``scanner_engine.run_full_scan``.

    Signals are heterogeneous, sparse dicts that vary by trade type
    (PCS / CCS / IC), so the lists are modelled loosely as ``list[dict]``.
    This contract validates the *envelope* shape (the lists/dicts exist and
    have the right container types) as a gate against gross drift — it does
    not over-specify each signal (the GUI's ``signal_rows`` already tolerates
    sparse fields).

    ``signals_directional`` (single-leg LONG_CALL / LONG_PUT / SHORT_CALL /
    SHORT_PUT) is a THIRD list, not more of the same — do not merge it into the
    other two. Two reasons:

    * **Different score.** options-scanner's ``scoring.py`` is a premium
      seller's model and structurally cannot score a long call, so these are
      scored by ``strategy_scoring`` (Fit+Quality). Keeping them separate means
      their scores are never ranked against the premium composites.
    * **Different SHAPE.** These carry the ``strategy_scanner`` normalized
      shape: a ``legs`` list (not flat ``short_strike``/``long_strike``),
      per-contract dollars (×100, not per-share), ``rr`` (a ratio, not
      ``rr_pct``, a percent), and ``breakevens`` (a list, not the scalar
      ``breakeven``). Code reading these lists must not assume one shape.

    ``structures_0dte`` / ``structures_swing`` are everything ELSE the scan
    builds for those two windows - debit spreads, straddles and strangles,
    butterflies and condors, calendars and diagonals (``structure_scan``). The
    normalized shape and the Fit+Quality score, like ``signals_directional``,
    and their OWN lists for the same two reasons: a row here appended to
    ``signals_0dte`` would be ranked against the premium composites and read by
    ten modules that assume a credit spread (the push, the trade-idea post, the
    Opportunity Board's count). Each row also carries ``group``, the family
    that built it, and - when it is long premium kept through an earnings
    report - ``spans_earnings`` and ``earnings_date``.
    """

    signals_0dte: list[dict] = []
    signals_swing: list[dict] = []
    # Additive with a default: payloads cached before this field existed (Redis
    # persists cache:options:scan across restarts) must still validate.
    signals_directional: list[dict] = []
    structures_0dte: list[dict] = []
    structures_swing: list[dict] = []
    vix_term_structure: dict = {}
    # The sentiment regime filter's verdict, read by the vetted shadow picker.
    sentiment_regime: dict | None = None
    timestamp: str | None = None
    errors: list = []
    warnings: list = []


class IncomeScan(_Base):
    """cache:options:income — the 30-45 DTE income window's published candidates.

    ⚠ **Rows are heterogeneous**, so ``candidates`` is modelled loosely as
    ``list[dict]`` — the same judgement ``ScanResult`` makes above, for the same
    reason. ``compute.income_scan`` adapts two-leg credit spreads (``PCS`` /
    ``CCS``), which carry BOTH the flat ``short_strike``/``rr_pct`` contract and
    a normalized ``legs`` list, into ONE jointly-ranked list beside
    ``SHORT_PUT``, which carries only the normalized shape (``legs`` / ``rr``, a
    ratio, not a percent / ``breakevens``, a list, not a scalar). Code reading
    these rows must not assume either shape. This contract validates the
    ENVELOPE (the containers exist and have the right types) as a gate against
    gross drift; it deliberately does not over-specify a row.

    ⚠ **The chain is deliberately absent.** Publishing it alongside the
    candidates would repeat the ``cache:options:calc_chain`` incident — 8.77 MB,
    **53% of all prod Redis string bytes**, until ``thin_calc_chain`` cut it 92%
    — and worse here, since a 30-45 DTE chain is wider than the 0-DTE one that
    caused it. A page needing marks re-reads the chain view it already has.

    Note the naming, and do not "harmonise" it: ``compute.income_scan`` returns
    ``swing_scan``'s per-SYMBOL shape (``signals`` / ``view`` / ``filtered_out``)
    for one symbol, while this is the PUBLISHED view merging many symbols into
    one ranked list — hence ``candidates`` rather than ``signals``. The two are
    different objects at different tiers.

    Every field carries a default: Redis persists this view across a service
    restart, so a payload written before a field existed must still validate.
    """

    candidates: list[dict] = []      # heterogeneous ranked rows (see above)
    # What the pass ATTEMPTED, not what succeeded — publish_income's own words,
    # and the page repeats them. A symbol whose chain fetch failed is counted
    # here and named in ``errors``; reporting 1 after 22 failures would read as
    # a thin market rather than a broken pass.
    scanned_symbols: int = 0
    # How many scored candidates the VOLATILITY floor refused across the pass —
    # premium too cheap to sell at this symbol's IV rank (gap assessment B2).
    # Separate from a quality drop and from an error: on a low-IV day this alone
    # can empty the board, and the page says so rather than leaving a short board
    # indistinguishable from a quiet tape.
    vol_filtered: int = 0
    errors: list = []
    warnings: list = []
    ts: str | None = None            # publish time


class RescueLeg(_Base):
    side: str = ""        # "BUY" | "SELL"
    right: str = ""       # "PUT" | "CALL"
    strike: float = 0.0
    expiry: str | None = None
    qty: int = 0
    price: float = 0.0


class RescueCandidate(_Base):
    """One ranked rescue action with full economics (commission-inclusive)."""
    action: str                     # close | partial_close | narrow | convert_ic |
                                    # convert_butterfly | broken_wing | roll_down |
                                    # roll_out | roll_down_out | inverted | futures_hedge
    label: str
    applies: bool = True
    apply_kind: str = "execute"     # "execute" | "advisory"
    gross_cash: float = 0.0         # credit (+) / debit (-) before fees
    commission: float = 0.0
    net_cash: float = 0.0           # gross_cash - commission
    realized_pnl: float | None = None   # P&L LOCKED IN by the action (close/partial)
    new_max_loss: float | None = None
    new_breakeven: float | None = None
    new_short_delta: float | None = None
    new_width: float | None = None
    new_expiry: str | None = None
    dte_after: int | None = None
    est_fill_legs: list[RescueLeg] = []
    rationale: list[str] = []
    context: list[str] = []
    warnings: list[str] = []
    score: float = 0.0
    # The WHOLE trade after this choice (options_svc/rescue_outcome.py): worst,
    # best, the chance of a profit. None = not worked out, never zero.
    outcome: dict | None = None


class RescueMark(_Base):
    underlying: float | None = None
    current_value: float | None = None
    unrealized_pnl: float | None = None
    short_delta: float | None = None
    dte: int | None = None


class RescueAdvisory(_Base):
    """cache:options:rescue:<position_id> — ranked rescue menu for one position."""
    position_id: int | str          # paper id (int) | captured signal_id (str)
    source: str = "paper"           # "paper" | "captured" (captured = advisory-only)
    symbol: str
    strategy: str
    state: str = "ok"               # ok | watch | tested | critical
    heat: float = 0.0
    mark: RescueMark = RescueMark()
    context: list[str] = []
    candidates: list[RescueCandidate] = []
    # The same outcome for doing nothing (``rescue_outcome.attach``).
    hold: dict | None = None
    # Condor against butterfly (``rescue_verdict.judge``); None when the menu
    # does not offer both.
    verdict: dict | None = None
    priced_from_version: int | None = None
    ts: str | None = None
    error: str | None = None


class MatrixSnapshot(_Base):
    """cache:options:matrix — one row per watchlist symbol for the Matrix Display tab.

    Rows are heterogeneous per-symbol dicts (see ``matrix.build_rows``); like the
    other view models this contract validates only the envelope shape. Every field
    carries a default so a payload cached before a field existed still validates
    (Redis persists cache:options:matrix across a service restart).
    """
    date: str | None = None            # CT date the row counts are scoped to
    session_date: str | None = None    # gex session date used for series/flip
    ts: str | None = None
    rows: list[dict] = []              # heterogeneous per-symbol row dicts (see matrix.build_rows)
    premium: dict | None = None        # dollar-weighted net-premium skew (see matrix.market_premium_aggregate)
    error: str | None = None

    @field_validator("date", "session_date", "ts", mode="before")
    @classmethod
    def _isoformat_dates(cls, v):
        """Accept a date/datetime OBJECT and store its isoformat.

        ``build_matrix`` passes ``session_date`` straight through from
        ``scheduler.active_session_date()``, which returns a ``datetime.date``.
        json.dumps stringified it on the way into Redis, so the wire format was
        always a string and the ``str`` annotation read as correct - the
        mismatch only surfaced once the payload was validated IN MEMORY.
        Normalising rather than widening the annotation keeps one shape on both
        sides of the bus, and keeps the cached bytes byte-identical to what the
        un-gated publish wrote (which is what ``skip_unchanged`` compares).
        """
        return v.isoformat() if isinstance(v, _dt.date) else v


class NetPremiumSnapshot(_Base):
    """cache:options:net_premium — intraday net-premium series per symbol for the
    Dealer Positioning "Net Prem" view.

    ``series`` maps a display symbol (including the composite ``BIG10``) to
    ``[[ts, call_prem, put_prem], …]`` for ``session_date``, as produced by
    ``compute.build_net_premium``, which crops to RTH. Like the other view models
    this validates only the envelope shape. Every field carries a default so a
    payload cached before a field existed still validates.
    """
    session_date: str | None = None    # gex session date the series cover
    ts: str | None = None              # publish time (NOT the per-row ts inside series)
    series: dict = {}                  # {symbol: [[ts, call_prem, put_prem], …]}
    error: str | None = None


class ScanFunnel(_Base):
    """cache:options:scan_funnel — why each symbol did or did not produce a
    Market Scanner signal (design 2026-09-15, Part 3).

    Its OWN view, for two reasons. The ``ScanResult`` projection would DROP it
    (that contract does not declare the field, and a top-level key a contract
    does not declare is a key the pages lose), and every scan reader — the
    Scanner page, the day union — would otherwise pay for
    bytes it never shows, which is the documented "a cropped payload is not a
    BOUNDED payload" lesson taken one step earlier.

    ``symbols`` maps a symbol to the account ``scanner_engine.run_full_scan``
    built for it: the quote, the IV rank it measured, the earnings date it gated
    on, whether it stopped before reaching a chain, and one bucket per scan
    window. Like the other view models this validates only the ENVELOPE shape —
    a bucket is heterogeneous (the two spread windows carry a strike tally the
    DIRECTIONAL one has no analogue for) and over-specifying one would mean a
    contract change every time a counter is added. ``run_full_scan``'s docstring
    is the authority on the counters themselves.

    ⚠ **A symbol's account is a FIXED key set — keep it that way.** Measured
    2026-09-15 through this contract and ``json.dumps``: **~1.35 KB per symbol**
    (2,678 B for a two-symbol scan), so ~105 KB at 80 symbols, and **1.77 KB**
    worst case with all eleven ``WIDTH_STAGES`` filled in both spread buckets
    (~142 KB). The counters do not grow with chain size, which is the only
    reason this view is small; a field that scales with strikes or expirations
    would put it back in the class the performance audit split
    ``cache:options:gamma`` out of.

    Every field carries a default: Redis persists the view across a service
    restart, so a payload written before a field existed must still validate.
    """
    timestamp: str | None = None       # the SCAN's stamp, not the publish time
    symbols: dict[str, dict] = {}      # symbol -> the per-symbol account


# ── the five money-path views (audit AR-08) ─────────────────────────────────
# Small on purpose. Each checks the container shapes and the few numbers a wrong
# value of would be read as a real one. ``extra="allow"`` because the service
# publishes the payload it VALIDATED, not ``model_dump()``: a key these models
# do not name must never be a key the pages lose.

class _MoneyView(_Base):
    model_config = ConfigDict(extra="allow")


class PaperAccountView(_MoneyView):
    """cache:options:paper_account — the manual paper account."""
    snapshot: dict | None = None
    positions: list[dict] = []
    orders: list[dict] = []
    lots: list[dict] = []
    has_account: StrictBool = False
    perf: dict | None = None
    greeks: dict | None = None


class RescueSummary(_MoneyView):
    """cache:options:rescue_summary — the at-risk counts behind the nav badge."""
    n_tested: NonNegativeInt = 0
    n_critical: NonNegativeInt = 0
    position_ids: list[int | str] = []

    @field_validator("n_tested", "n_critical", mode="before")
    @classmethod
    def _whole(cls, v):
        # 1.5 positions is not a count; pydantic would otherwise refuse it too,
        # but a bool or a numeric string would pass.
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("a count is a whole number")
        return v


class PaperTradesView(_MoneyView):
    """cache:options:paper_trades — the Paper Ledger."""
    trades: list[dict] = []


class LedgerCaps(_MoneyView):
    """cache:options:ledger_caps — the Ledger's book, for the Paper dialog.

    The three money figures must be real numbers when they are present: a NaN
    equity makes every cap comparison False, and the preview then says a trade
    fits."""
    open: list[dict] = []
    starting_balance: FiniteFloat | None = None
    realized_pnl: FiniteFloat | None = None
    equity: FiniteFloat | None = None
    limits: dict = {}
    sectors: dict = {}
    unmapped_prefix: str = "?"

    @field_validator("starting_balance", "realized_pnl", "equity", mode="before")
    @classmethod
    def _a_number(cls, v):
        if v is None:
            return v
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("not a number")
        return v


class PaperCreateResult(_MoneyView):
    """cache:options:paper_create — the answer to one Paper click."""
    status: Literal["opened", "refused", "stale", "error"]
    seq: int = 0
    ts: str | None = None
    symbol: str | None = None
    rungs: list = []
    message: str | None = None


# ── the Opening Scalp view (cache:options:scalp) ─────────────────────────────
# Not a money path, but the same write-side gate: the page reads a measured win
# rate off this payload, so a rate that is not a unit number must never publish.

def _finite_number(v, name: str):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{name} is not a finite number")
    return v


def _unit_number(v, name: str):
    _finite_number(v, name)
    if not 0.0 <= v <= 1.0:
        raise ValueError(f"{name} is outside [0, 1]")
    return v


def _signed_unit_number(v, name: str):
    _finite_number(v, name)
    if not -1.0 <= v <= 1.0:
        raise ValueError(f"{name} is outside [-1, 1]")
    return v


_RATE_KEYS = ("p", "lo", "hi", "p_base", "chance")
#: The rates a timeline cell may carry: a rate and its base, or the highlighted
#: role's (``edge_p`` / ``edge_p_base``).
_TIMELINE_RATE_KEYS = ("p", "p_base", "edge_p", "edge_p_base", "chance")


def _check_roles(roles) -> None:
    """Each rate on each role of ``roles`` is a unit number when it is present.
    The one walk for every role mapping: the symbols and the intraday latest."""
    if roles is None:
        return
    if not isinstance(roles, dict):
        raise ValueError("roles is not a mapping")
    for role in roles.values():
        if not isinstance(role, dict):
            raise ValueError("a role is not a mapping")
        for key in _RATE_KEYS:
            if role.get(key) is not None:
                _unit_number(role[key], key)


def _check_chance(entry) -> None:
    """An entry's ``chance`` (the fitted chance of target) is absent, ``None``, or
    a mapping whose ``by_role`` values are each a unit number or ``None``."""
    chance = entry.get("chance")
    if chance is None:
        return
    if not isinstance(chance, dict):
        raise ValueError("chance is not a mapping")
    by_role = chance.get("by_role")
    if by_role is None:
        return
    if not isinstance(by_role, dict):
        raise ValueError("chance by_role is not a mapping")
    for value in by_role.values():
        if value is not None:
            _unit_number(value, "chance")


class ScalpView(_MoneyView):
    """cache:options:scalp — the Opening Scalp page: each symbol's call and its
    measured win rate per structure (roles), with the morning's inputs, and the
    intraday section (every 15 minutes: ``slot``, ``latest`` per symbol, and the
    ``timeline`` rows).

    A rate that is not known is None ("not measured"), never 0.0 and never a
    number that reads as a real one. Every field has a default, so a payload Redis
    kept across a restart still validates, and one written before ``intraday``
    existed reads as ``{}``."""
    day: str | None = None
    generated_at: str | None = None
    state: Literal["call", "waiting", "closed", "error"] = "waiting"
    symbols: dict[str, dict] = {}   # symbol -> direction, bucket, alignment, roles, …
    context: dict = {}
    scorecard: dict = {}
    intraday: dict = {}   # slot, latest: symbol -> entry, timeline: [row, …]

    @field_validator("symbols", mode="after")
    @classmethod
    def _rates_are_unit_numbers(cls, symbols):
        for entry in symbols.values():
            if entry.get("alignment") is not None:
                _finite_number(entry["alignment"], "alignment")
            _check_roles(entry.get("roles"))
            _check_chance(entry)
        return symbols

    @field_validator("intraday", mode="after")
    @classmethod
    def _intraday_is_unit_numbers(cls, intraday):
        latest = intraday.get("latest")
        if latest is not None:
            if not isinstance(latest, dict):
                raise ValueError("intraday latest is not a mapping")
            for entry in latest.values():
                if not isinstance(entry, dict):
                    raise ValueError("an intraday entry is not a mapping")
                _check_roles(entry.get("roles"))
                _check_chance(entry)
                confirmation = entry.get("confirmation")
                if confirmation is None:
                    continue
                if not isinstance(confirmation, dict):
                    raise ValueError("intraday confirmation is not a mapping")
                if confirmation.get("score") is not None:
                    _signed_unit_number(confirmation["score"], "confirmation score")
        timeline = intraday.get("timeline")
        if timeline is not None:
            if not isinstance(timeline, list):
                raise ValueError("intraday timeline is not a list")
            for row in timeline:
                if not isinstance(row, dict):
                    raise ValueError("a timeline row is not a mapping")
                # A row holds its symbols' cells directly, or under "symbols"
                # (the shape scalp_intraday_call publishes); both are checked.
                nested = row.get("symbols")
                if nested is not None and not isinstance(nested, dict):
                    raise ValueError("a timeline row's symbols is not a mapping")
                cells = list(row.values()) + list((nested or {}).values())
                for cell in cells:
                    if not isinstance(cell, dict):
                        continue
                    for key in _TIMELINE_RATE_KEYS:
                        if cell.get(key) is not None:
                            _unit_number(cell[key], key)
        return intraday
