"""
scanner_engine.py - Core scanning logic for Options Scanner
Version: 1.3.0
Last Updated: 2026-05-06

Reusable scanning engine called by both CLI scanner and GUI dashboard.

Version 1.3.0 Changes:
- Sentiment/trend regime filter (regime_filter.py) gates CCS/PCS by
  SentimentDashboard composite score + per-symbol technical trend.
  Drops the structurally-doomed side before scoring (e.g. CCS in bull
  regime), based on EOD post-mortem of CCS bleed (2026-04/05).

Version 1.2.0 Changes:
- Integrated composite scoring model (scoring.py)
- Signals now include composite_score, grade, and factor_scores
- Sorted by composite score (primary) then R:R (secondary)

Version 1.1.0 Changes:
- Integrated IV Rank, IV Percentile, and Expected Move via iv_analysis module

Version 1.0.0 Changes:
- Extracted from scanner.py for reuse
"""

import math
import sys
import pathlib as _pathlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))  # repo root
from shared.market_calendar import is_trading_day as _cal_is_trading_day  # noqa: E402
from shared.market_calendar import is_session_open as _cal_is_session_open  # noqa: E402
from shared import scanner_config as _scfg  # noqa: E402
from shared import vol_gate as _vol_gate  # noqa: E402
from shared import structures as _structures  # noqa: E402
from shared import quotes as _quotes  # noqa: E402 - the ONE mid price
from shared import expected_move as _em  # noqa: E402 - the ONE expected move
from shared.numeric import positive_finite as _positive_finite  # noqa: E402
from shared import iv_history as _iv_history  # noqa: E402
from repo_paths import IV_HISTORY_DB  # noqa: E402

# Cap per-scan concurrency to stay well below Schwab API rate limits while
# still collapsing per-symbol round-trips from O(symbols) to ~O(1).
_SCAN_MAX_WORKERS = 4

log = logging.getLogger("scanner")

# Round-trip Schwab commission (config/commissions.toml) folded into ADDITIVE
# net-of-fee economics on each signal. The gross credit/max_loss/rr_pct stay
# untouched (they feed the tuned composite score + sort + paper BP sizing +
# webgui display); the net_* fields beside them carry the net-of-commission
# edge. See the 2026-07-01 calc-accuracy remediation in the root CLAUDE.md.
from commissions import round_trip_commission
import config_paper as _config_paper

# Per-trade risk budget the WIDTH SEARCH sizes against (gap assessment A6).
#
# ⚠ It defaulted to a phantom $100,000 account at 5% - a $5,000 budget - while the
# manual paper book capped one trade at $250, so the E[PnL] race was decided for
# a book 20x the real one and routinely picked a width whose single contract the
# engine then refused. Measured on the live book 2026-09-11: 169 of 773 paper
# orders (21.9%) rejected RISK_TOO_HIGH across 35 dates, 75 of them MU.
#
# The MANUAL book's cap is the default because run_full_scan's captured signals
# feed that entry cycle. It is config/paper.toml's max_risk_per_trade ($1,500
# since 2026-11-21).
DEFAULT_MAX_RISK_DOLLARS = _config_paper.MAX_RISK_PER_TRADE

_CONTRACT_MULT = 100.0                       # shares per option contract
_LEGS_BY_TYPE = {"PCS": 2, "CCS": 2, "IC": 4}


def _attach_net_economics(sig):
    """Attach commission + net-of-fee economics to a scanner signal, in place.

    Adds ``commission`` (round-trip $ per 1 contract), ``net_credit``,
    ``net_max_loss`` and ``net_rr_pct`` (per-share, same units as the gross
    ``credit``/``max_loss``). Leaves the gross fields untouched. Defensive: any
    missing/garbage economics degrade the net fields to the gross values (or
    None) rather than raising — a signal must never crash on commission math.
    """
    try:
        n_legs = _LEGS_BY_TYPE.get(sig.get("type"), 2)
        commission = round_trip_commission(n_legs, sig.get("symbol"))
        sig["commission"] = round(commission, 2)
        per_share = commission / _CONTRACT_MULT
        credit = sig.get("credit")
        max_loss = sig.get("max_loss")
        if credit is None or max_loss is None:
            sig["net_credit"] = credit
            sig["net_max_loss"] = max_loss
            sig["net_rr_pct"] = sig.get("rr_pct")
            return
        net_credit = round(credit - per_share, 2)
        net_max_loss = round(max_loss + per_share, 2)
        sig["net_credit"] = net_credit
        sig["net_max_loss"] = net_max_loss
        sig["net_rr_pct"] = (round(net_credit / net_max_loss * 100, 1)
                             if net_max_loss > 0 else sig.get("rr_pct"))
    except Exception:  # pragma: no cover - defensive: never crash a signal
        log.warning("commission fields for %s %s fell back to gross",
                    sig.get("symbol"), sig.get("type"), exc_info=True)
        sig.setdefault("commission", 0.0)
        sig.setdefault("net_credit", sig.get("credit"))
        sig.setdefault("net_max_loss", sig.get("max_loss"))
        sig.setdefault("net_rr_pct", sig.get("rr_pct"))

from watchlist import get_scan_symbols, get_load_error
import fill_model

TZ = ZoneInfo("America/Chicago")

#############################################
# MARKET HOURS
#############################################
# NYSE full-closure holidays come from shared/market_calendar.py — derived
# algorithmically per year, so there is no set to maintain. The former local
# ``HOLIDAYS_2026`` literal was 2026-only AND was missing Juneteenth, which made
# ``is_market_hours`` (and through it ``paper_engine.in_trading_window``) treat
# every holiday from 2027 onward as a normal trading day.


def is_trading_day(dt=None):
    """True on a weekday that is not an NYSE full-closure holiday.

    Accepts a ``datetime`` or a ``date`` (or None for "now", CT)."""
    if dt is None:
        dt = datetime.now(TZ)
    d = dt.date() if hasattr(dt, "date") else dt
    return _cal_is_trading_day(d)

def is_market_hours(dt=None, start_h=8, start_m=0, end_h=15, end_m=15):
    if dt is None:
        dt = datetime.now(TZ)
    if not is_trading_day(dt):
        return False
    t = dt.time()
    from datetime import time as dtime
    return dtime(start_h, start_m) <= t <= dtime(end_h, end_m)

#############################################
# DATA FETCHING
#############################################

def fetch_quotes(client, symbols):
    try:
        r = client.get_quotes(symbols)
        return r.json() if r.status_code == 200 else {}
    except Exception as e:
        log.error(f"Quote fetch: {e}")
        return {}

def fetch_option_chain(client, symbol, from_date=None, to_date=None):
    try:
        kwargs = {"contract_type": client.Options.ContractType.ALL}
        if from_date:
            kwargs["from_date"] = from_date
        if to_date:
            kwargs["to_date"] = to_date
        r = client.get_option_chain(symbol, **kwargs)
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        log.error(f"Chain fetch {symbol}: {e}")
        return None


def _contract_count(exp_map):
    """Contracts in one side's expiration map (``{exp: {strike: [contract]}}``)."""
    total = 0
    for strikes in exp_map.values():
        if not isinstance(strikes, dict):
            continue
        for contracts in strikes.values():
            total += len(contracts) if isinstance(contracts, (list, tuple)) else 1
    return total


def slice_chain(chain, from_date, to_date):
    """The part of ``chain`` whose expirations fall in ``[from_date, to_date]``:
    what a fetch of that window would have returned, out of a wider fetch.
    Returns a new dict; ``chain`` is untouched. ``None`` stays ``None``.

    The header follows the cut, because the scan reads it:

    * ``numberOfContracts`` is recounted over what was kept.
    * A window that keeps NO expiration on either side carries
      ``underlyingPrice`` 0.0. ⚠ That is what Schwab itself answers for such a
      window. Measured 2026-10-03, SOFI, a +1..+2 day window holding no
      expiration: HTTP 200, ``status: "SUCCESS"``, both maps empty,
      ``numberOfContracts: 0``, ``underlyingPrice: 0.0``. So in a FETCHED chain
      an empty window and an unpriced underlying are indistinguishable, and the
      cut reproduces that rather than improving on it:
      ``chain_has_underlying`` - hence the funnel's ``underlying_zero`` and
      ``screen_spreads``' early return - turns on this price, and a cut that
      kept the wide chain's real one would make the same empty window read
      differently depending on how it was fetched. (``run_full_scan``'s
      docstring states the same fact from the funnel's side.)
    """
    if not chain:
        return chain
    lo, hi = from_date.isoformat(), to_date.isoformat()
    out = dict(chain)
    contracts = 0
    for side in ("callExpDateMap", "putExpDateMap"):
        exp_map = chain.get(side) or {}
        out[side] = {k: v for k, v in exp_map.items()
                     if lo <= str(k).split(":")[0] <= hi}
        contracts += _contract_count(out[side])
    out["numberOfContracts"] = contracts
    if not out["callExpDateMap"] and not out["putExpDateMap"]:
        out["underlyingPrice"] = 0.0
    return out


def scan_windows(today):
    """The scan's three chain windows as ``{name: (from_date, to_date)}``:
    ``zero`` 0..+4 days (the "0-DTE" bucket), ``swing`` +5..+15 and ``iv``
    +20..+45 (ATM IV extraction). Why those ranges is recorded in
    ``run_full_scan``, beside the DTE bounds that have to agree with them."""
    return {
        "zero": (today, today + timedelta(days=4)),
        "swing": (today + timedelta(days=5), today + timedelta(days=15)),
        "iv": (today + timedelta(days=20), today + timedelta(days=45)),
    }


# The order the three windows are fetched in when each is its own request: the
# order ``run_full_scan`` has always asked for them.
_SCAN_FETCH_ORDER = ("iv", "swing", "zero")


def _wide_scan(symbol) -> bool:
    """Whether the scan fetches ONE wide chain for ``symbol`` (config/marketdata.toml
    [scan]). Any trouble reading the setting means three fetches, as before.

    The exclusion list is hand-typed, so it is matched without regard to case
    and anything in it that is not text is ignored. A list that is not a list
    at all excludes everything: three fetches is the safe reading of a setting
    that cannot be read.
    """
    try:
        from shared import marketdata_config
        cfg = marketdata_config.section("scan")
        if cfg.get("wide_fetch") is not True:
            return False
        listed = cfg.get("wide_fetch_exclude", [])
        if not isinstance(listed, (list, tuple)):
            return False
        exclude = {s.strip().upper() for s in listed if isinstance(s, str)}
        return str(symbol).strip().upper() not in exclude
    except Exception:  # noqa: BLE001 — the old behaviour is the safe fallback.
        log.debug("wide scan fetch setting unreadable for %s", symbol, exc_info=True)
        return False


def _lists_an_expiration(chain) -> bool:
    """Whether a chain holds at least one expiration, on either side."""
    return isinstance(chain, dict) and bool(
        chain.get("callExpDateMap") or chain.get("putExpDateMap"))


def scan_chains(client, symbol, today) -> dict:
    """The scan's three chains for one symbol: ``{"iv", "swing", "zero"}``.

    One fetch out to the last window's end, cut locally, when the wide fetch is
    on for this symbol; otherwise three fetches.

    ⚠ A wide answer with NOTHING USABLE in it falls back to the three window
    fetches, so the wide mode is never worse than what it replaced. "Nothing
    usable" is no answer at all (``None``) OR an answer holding no expiration on
    either side. Without the fallback a symbol whose 45-day chain has outgrown
    one request would lose its buckets on every scan, silently:
    ``fetch_option_chain`` logs nothing on a non-200, the only bound on size is
    the hand-typed ``wide_fetch_exclude`` list, and an HTTP 200 with both maps
    empty is what Schwab answers for a window with nothing listed - so a
    request it would not serve and a name with no options cannot be told apart.
    Hence the one WARNING. The cost: a failing symbol makes four requests where
    the switch-off scan makes three, and so does a name that genuinely lists
    nothing out to the last window's end. An answer with expirations on only ONE
    side is a real chain and is cut as usual."""
    windows = scan_windows(today)
    if _wide_scan(symbol):
        wide = fetch_option_chain(client, symbol, from_date=windows["zero"][0],
                                  to_date=windows["iv"][1])
        if _lists_an_expiration(wide):
            return {name: slice_chain(wide, lo, hi) for name, (lo, hi) in windows.items()}
        log.warning(
            "Wide chain fetch for %s returned nothing usable (no answer, or no "
            "expirations); the scan is using three window fetches for it instead. "
            "If this repeats, %s may belong in scan.wide_fetch_exclude "
            "(config/marketdata.toml).", symbol, symbol)
    return {name: fetch_option_chain(client, symbol, from_date=windows[name][0],
                                     to_date=windows[name][1])
            for name in _SCAN_FETCH_ORDER}


def fetch_price_history(client, symbol):
    try:
        r = client.get_price_history_every_day(symbol)
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        log.error(f"History fetch {symbol}: {e}")
        return None

#############################################
# TECHNICALS
#############################################

def calc_technicals(hist):
    if not hist or "candles" not in hist or len(hist["candles"]) < 50:
        return None
    closes = [c["close"] for c in hist["candles"]]
    def sma(d, p):
        return sum(d[-p:]) / p if len(d) >= p else None
    cur = closes[-1]
    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    candles = hist["candles"]
    hi20 = max(c["high"] for c in candles[-20:])
    lo20 = min(c["low"] for c in candles[-20:])
    trs = []
    for i in range(1, min(15, len(candles))):
        c, p = candles[-i], candles[-i-1]
        trs.append(max(c["high"]-c["low"], abs(c["high"]-p["close"]), abs(c["low"]-p["close"])))
    atr = sum(trs)/len(trs) if trs else 0
    trend = "NEUTRAL"
    if s20 and s50:
        if cur > s20 > s50: trend = "BULLISH"
        elif cur < s20 < s50: trend = "BEARISH"
        elif cur > s20 and s20 < s50: trend = "RECOVERING"
        elif cur < s20 and s20 > s50: trend = "WEAKENING"
    # RSI(14)
    rsi14 = None
    if len(closes) >= 15:
        gains, losses = [], []
        for i in range(1, len(closes)):
            change = closes[i] - closes[i-1]
            gains.append(max(change, 0))
            losses.append(max(-change, 0))
        period = 14
        if len(gains) >= period:
            avg_gain = sum(gains[-period:]) / period
            avg_loss = sum(losses[-period:]) / period
            # Wilder's smoothing over remaining data
            for i in range(len(gains) - period, len(gains)):
                avg_gain = (avg_gain * (period - 1) + gains[i]) / period
                avg_loss = (avg_loss * (period - 1) + losses[i]) / period
            if avg_loss == 0:
                rsi14 = 100.0
            else:
                rs = avg_gain / avg_loss
                rsi14 = round(100 - (100 / (1 + rs)), 1)

    return {"price": round(cur,2), "sma20": round(s20,2) if s20 else None,
            "sma50": round(s50,2) if s50 else None, "sma200": round(s200,2) if s200 else None,
            "high20": round(hi20,2), "low20": round(lo20,2), "atr14": round(atr,2), "trend": trend,
            "rsi14": rsi14}

def vix_regime(vix):
    if vix < 15: return {"regime": "LOW", "label": "Low vol", "color": "#1D9E75"}
    elif vix < 20: return {"regime": "NORMAL", "label": "Normal", "color": "#378ADD"}
    elif vix < 30: return {"regime": "ELEVATED", "label": "Elevated", "color": "#EF9F27"}
    else: return {"regime": "HIGH", "label": "High vol", "color": "#E24B4A"}

def calc_vix_term_structure(vix, vix9d, vix3m):
    """Determine VIX term structure from spot and term VIX values."""
    if not vix or not vix9d or not vix3m:
        return {"structure": "UNKNOWN", "vix9d_ratio": None, "vix3m_ratio": None}

    vix9d_ratio = round(vix9d / vix, 3) if vix > 0 else None
    vix3m_ratio = round(vix3m / vix, 3) if vix > 0 else None

    if vix9d < vix < vix3m:
        structure = "CONTANGO"
    elif vix9d > vix:
        structure = "BACKWARDATION"
    else:
        structure = "MIXED"

    return {"structure": structure, "vix9d_ratio": vix9d_ratio, "vix3m_ratio": vix3m_ratio}

# --- Expected Move windows (Option-A discipline: tighten outward at short DTE) ---
# 0-DTE uses an intraday-decayed window: shorts must sit between
#   1.5x and 3.0x of the REMAINING session EM (daily_EM * sqrt(hours_left/6.5)).
# Swing uses a DTE-aware multiplier curve (linear interp between anchors)
#   applied to period_EM = daily_EM * sqrt(DTE).
# Every threshold named here comes from config/scanner.toml [selection]
# (shared/scanner_config.selection); the values in the comments are the shipped
# ones. They were literals until 2026-10-04 (audit CQ-10).
_SEL = _scfg.selection()
ZERO_DTE_MIN_MULT = _SEL["zero_dte_min_mult"]      # 0.618
ZERO_DTE_MAX_MULT = _SEL["zero_dte_max_mult"]      # 3.0

# CT session boundaries for 0-DTE intraday decay.
from datetime import time as _dt_time
SESSION_OPEN  = _dt_time(8, 30)
SESSION_CLOSE = _dt_time(15, 0)
SESSION_HOURS = 6.5

# 0-DTE bucket EM-window curve for DTE 1-4 (same-day handled separately by
# zero_dte_em_window). Min mult held flat at 0.618; max anchors preserved
# from the prior shared curve so the outer bound is unchanged.
ZERO_DTE_BUCKET_EM_CURVE = [
    (1, ZERO_DTE_MIN_MULT, 2.50),
    (3, ZERO_DTE_MIN_MULT, 2.20),
    (4, ZERO_DTE_MIN_MULT, 2.10),
]

# Swing EM-window curve (DTE 5-15): (DTE, min_mult, max_mult). Linear interp between rows.
SWING_EM_CURVE = [
    (1,  1.50, 2.50),
    (3,  1.25, 2.20),
    (5,  1.00, 2.00),
    (7,  0.85, 1.85),
    (10, 0.70, 1.70),
    (15, 0.50, 1.50),
]

DELTA_SANITY_MAX = _SEL["delta_sanity_max"]  # 0.40. Reject |delta| above this
                         # as a data-glitch rail.
                         # EM windows are the primary selector now.

# Hard ceiling on the SHORT-leg delta at entry. Sits safely below the
# entry-relative DELTA_STOP hard ceiling (signal_recommender) so a position can
# never be born past its own exit. The EM window is the primary strike selector;
# this is the delta-domain rail that DELTA_SANITY_MAX (0.40, a glitch rail) is
# too loose to provide.
# 2026-06-11 quality retune: tightened 0.30 -> 0.27 to favor further-OTM shorts
# (higher PoP per trade). See docs/plans/2026-06-11-quality-first-selection-design.md.
MAX_ENTRY_SHORT_DELTA = _SEL["max_entry_short_delta"]      # 0.27

# Intraday directional veto: suppress the offside vertical once a symbol has
# moved more than this fraction of its daily expected move. Stops selling calls
# into a rising tape / puts into a falling one. See the 2026-06-11 design doc.
MOMENTUM_VETO = _SEL["momentum_veto"]      # 0.6

# Index symbols whose dealer-gamma signal is reliable enough to gate on.
INDEX_SYMBOLS = frozenset({"$SPX", "SPY", "QQQ"})
# Net-GEX regime: ratio = net/gross in [-1,1]. <= this => strongly-negative
# (trend-prone) -> skip index premium. See 2026-06-12 design doc.
GEX_STRONG_NEG = _scfg.scores()["gex_strong_neg"]
# Elevated score floor required for index premium spreads in a mildly-negative
# GEX regime (above the 58 capture floor).
NEG_GEX_MIN_SCORE = _scfg.scores()["neg_gex_min"]

# Required credit/width margin ABOVE the delta-implied breakeven (|short_delta|).
# 0.00 = enforce the zero-margin breakeven (cr/w >= |delta|, i.e. non-negative
# modeled EV) only. A live differential scan (2026-06-10) showed a positive
# margin starves the book ~90%: efficient option markets price spreads at
# cr/w ~= |delta|, so demanding edge above fair value removes nearly everything;
# the premium edge is the variance-risk-premium realized over many trades (the
# IV factors in scoring), not a per-trade static credit. The gate is retained
# (tunable) and still adds the breakeven floor to the explicit-widths path,
# which has no E[PnL] check. See docs/plans/2026-06-10-signal-quality-edge-gates.
# 2026-06-11 quality retune: raised 0.00 -> 0.02 to require a thin edge above
# fair value (cr/w >= |delta| + 0.02), trading a small volume cut for higher
# per-trade quality. See docs/plans/2026-06-11-quality-first-selection-design.md.
EDGE_MARGIN = _SEL["edge_margin"]      # 0.02


# Size the EM strike window off the EXPIRATION's own ATM IV instead of the
# symbol-level ~30-DTE IV that `iv_analysis.extract_atm_iv` returns.
#
# The old path computed daily_em from IV30 and scaled it by sqrt(dte), which
# assumes a FLAT term structure. Measured live 2026-08-07: SPY's 3-DTE expiry
# priced 8.1 vol against IV30 10.3, so the sqrt-scaled EM overstated that
# expiration's own move by 27% (18% at 4 DTE, 6% at 5 DTE). In contango this
# pushes short strikes further out than intended; on an event day, when the
# front expiry's IV spikes above IV30, it pulls them in too close.
#
# ONLY the vol input changes. `effective_daily_em` returns a DAILY-equivalent
# EM, so the sqrt(dte) period scaling, the 0-DTE hours-to-close decay and every
# multiplier curve below are byte-for-byte unchanged.
#
# Kill switch: set False to restore the IV30-scaled behavior exactly.
USE_EXPIRY_EM = True


def effective_daily_em(chain, exp_str, underlying, fallback):
    """Daily-equivalent EM for ONE expiration, falling back to the caller's.

    Falls back to ``fallback`` (never None/0) whenever the per-expiry IV is
    unavailable: a 0 would disable the EM filter entirely and silently accept
    every strike, which is a far worse failure than using the old estimate.
    """
    if not USE_EXPIRY_EM:
        return fallback
    try:
        # Lazy, matching run_full_scan's existing `from iv_analysis import ...`:
        # keeps scanner_engine's module-level import graph unchanged for the
        # services that import it.
        import iv_analysis
        iv = iv_analysis.expiry_atm_iv(chain, exp_str, underlying)
        if not iv or iv <= 0:
            return fallback
        em = iv_analysis.expiry_daily_em(underlying, iv)
        return em if em and em > 0 else fallback
    except Exception:  # noqa: BLE001
        log.exception(f"  per-expiry EM failed for {exp_str}; using the 30d estimate")
        return fallback


def _interp_em_curve(curve, dte):
    """Linear-interpolate (min_mult, max_mult) for a DTE against a curve.

    DTE outside the curve's range clamps to the nearest endpoint.
    """
    if dte <= curve[0][0]:
        return (curve[0][1], curve[0][2])
    if dte >= curve[-1][0]:
        return (curve[-1][1], curve[-1][2])
    for i in range(len(curve) - 1):
        d0, mn0, mx0 = curve[i]
        d1, mn1, mx1 = curve[i + 1]
        if d0 <= dte <= d1:
            t = (dte - d0) / (d1 - d0)
            return (mn0 + t * (mn1 - mn0), mx0 + t * (mx1 - mx0))
    return (curve[-1][1], curve[-1][2])


def zero_dte_bucket_em_window(dte):
    """Return (min_mult, max_mult) for a 0-DTE-bucket strike at DTE 1-4."""
    return _interp_em_curve(ZERO_DTE_BUCKET_EM_CURVE, dte)


# Directional pass: short strike sits 0.0x-0.618x of period EM from spot
# (or 0.0x-0.618x of remaining EM at DTE=0). The band stops just where the
# premium band starts, so directional and premium do not overlap.
DIRECTIONAL_MIN_MULT = _SEL["directional_min_mult"]      # 0.0
DIRECTIONAL_MAX_MULT = _SEL["directional_max_mult"]      # 0.618


def directional_em_window(dte):
    """Return (min_mult, max_mult) for the directional EM band.

    DTE-independent: directional is always (0.0, 0.618) applied to whatever
    period_EM the caller computes.
    """
    return (DIRECTIONAL_MIN_MULT, DIRECTIONAL_MAX_MULT)


def swing_em_window(dte):
    """Return (min_mult, max_mult) for a swing EM window at this DTE.

    Linear interpolation between SWING_EM_CURVE anchors. DTE outside the
    [1, 15] range clamps to the nearest endpoint.
    """
    if dte <= SWING_EM_CURVE[0][0]:
        return (SWING_EM_CURVE[0][1], SWING_EM_CURVE[0][2])
    if dte >= SWING_EM_CURVE[-1][0]:
        return (SWING_EM_CURVE[-1][1], SWING_EM_CURVE[-1][2])

    for i in range(len(SWING_EM_CURVE) - 1):
        d0, mn0, mx0 = SWING_EM_CURVE[i]
        d1, mn1, mx1 = SWING_EM_CURVE[i + 1]
        if d0 <= dte <= d1:
            t = (dte - d0) / (d1 - d0)
            return (mn0 + t * (mn1 - mn0), mx0 + t * (mx1 - mx0))

    # Unreachable, but defensive
    return (SWING_EM_CURVE[-1][1], SWING_EM_CURVE[-1][2])


def _hours_until_close(now_ct):
    """Hours remaining in the session, clamped to [0, SESSION_HOURS].
    Pre-open returns SESSION_HOURS (full day); at/after close returns 0.
    """
    t = now_ct.time()
    if t <= SESSION_OPEN:
        return SESSION_HOURS
    if t >= SESSION_CLOSE:
        return 0.0
    delta_secs = (
        (SESSION_CLOSE.hour - t.hour) * 3600
        + (SESSION_CLOSE.minute - t.minute) * 60
        - t.second
    )
    return max(0.0, delta_secs / 3600.0)


def zero_dte_em_window(now_ct, daily_em):
    """Return (remaining_em, min_mult, max_mult) for a 0-DTE strike check.

    Remaining EM decays with sqrt(hours_left / SESSION_HOURS):
        remaining_em = daily_em * sqrt(hours_left / 6.5)

    Pre-open uses full daily_em; at/after close yields remaining_em = 0
    (caller should reject all candidates).
    """
    if daily_em <= 0:
        return (0.0, ZERO_DTE_MIN_MULT, ZERO_DTE_MAX_MULT)
    hours_left = _hours_until_close(now_ct)
    remaining_em = daily_em * math.sqrt(hours_left / SESSION_HOURS)
    return (remaining_em, ZERO_DTE_MIN_MULT, ZERO_DTE_MAX_MULT)


# --- Liquidity gate thresholds (hard filters, pre-scoring) ---
# Contracts failing any check are rejected before scoring.
# Long legs (protective wings) use relaxed thresholds — they are further OTM
# with naturally wider spreads and lower OI. They just need to be tradeable.
LIQUIDITY_THRESHOLDS = {
    "0-DTE": {
        "min_oi": 100,           # min open interest — short leg
        "min_oi_long": 20,       # min open interest — long leg (protective wing)
        "min_volume": 50,        # min volume on short leg (long leg exempt)
        "max_spread_pct": 0.15,  # max bid-ask spread (% of mid) — short leg only
    },
    "SWING": {
        "min_oi": 50,
        "min_oi_long": 10,
        "min_volume": 10,
        "max_spread_pct": 0.25,
    },
    # 30-45 DTE income window. Deliberately NOT a copy of SWING: the two horizons
    # differ on each axis, and in opposite directions.
    #
    #   min_oi 100 (long 20) -- ABOVE swing's. Open interest is a STOCK, not a
    #   flow: a monthly strike has had weeks to accumulate resting size, so 50
    #   contracts here is a far weaker signal of tradeability than 50 on a strike
    #   listed days ago. Matching 0-DTE's floor is the honest equivalent.
    #
    #   min_volume 5 -- BELOW swing's 10. Volume is a flow, and the same strike
    #   trades less PER DAY the further out it is: interest spreads across many
    #   more listed expirations and holders sit rather than scalp. A swing-sized
    #   volume floor would reject genuinely liquid monthlies. 5 also matches
    #   strategy_scoring.VOL_FLOOR, the per-leg floor the cash-secured-put side
    #   of this same window is already measured against.
    #
    #   max_spread_pct 0.20 -- between 0-DTE's 0.15 and swing's 0.25. The gate is
    #   a RATIO, and the mark is much larger at 35 DTE, so the same cents-wide
    #   market reads as a smaller percentage; a window whose whole thesis is the
    #   premium collected can afford to demand a tighter market than the 1-15 DTE
    #   swing does without becoming unreachable. MIN_ABS_SPREAD still bypasses it
    #   for penny-wide markets.
    "INCOME": {
        "min_oi": 100,
        "min_oi_long": 20,
        "min_volume": 5,
        "max_spread_pct": 0.20,
    },
}

# Every trade_type the scanner actually emits. This exists for ONE reason:
# `passes_liquidity_gate` fails OPEN on a trade type LIQUIDITY_THRESHOLDS does
# not carry ("unknown trade type -- don't filter"), and that silence is how the
# INCOME window came to run with no OI floor, no volume floor and no spread cap
# at all. The default is correct and stays -- other callers legitimately pass
# trade types this dict has never covered, and a blanket fail-closed would
# silently empty them -- so the guard is a test over this tuple instead
# (tests/test_scanner_engine.py::TestScannedTradeTypesAreAllGated).
SCANNED_TRADE_TYPES = ("0-DTE", "SWING", "INCOME")

# The windows whose positions are ALWAYS held across sessions, and so can be
# held through an earnings report. "0-DTE" is absent from the tuple because most
# -- not all -- of that bucket is flat by the close; see earnings_gate_applies,
# which is the predicate every caller must use.
#
# Exported because the gate is applied in TWO places: screen_spreads' own loop,
# and services/options_svc.compute.swing_scan's post-build filter over the
# builder families, which screen_spreads never sees. They must agree, and a
# shared predicate over shared data is the only way they cannot drift.
EARNINGS_GATED_TRADE_TYPES = ("SWING", "INCOME")


def _dte_int(dte):
    """``dte`` as an int, or None when it cannot be read."""
    try:
        return int(float(dte))
    except (TypeError, ValueError):
        return None


def earnings_gate_applies(trade_type, dte):
    """Whether a candidate at this DTE can be HELD through a report.

    ⚠ The "0-DTE" bucket spans **DTE 0..4** (``zerodte_max_dte = 4``; see the
    bucket semantics on ``is_short_strike_in_em_window``), so its name is a
    window label, not a statement about time to expiry. The exemption rests on
    the position being flat by the close, which is true at DTE 0 and false at
    every other DTE in the bucket.

    This was not a theoretical gap. On 2026-09-08 sixteen ORCL candidates were
    captured as ``0DTE`` with ``dte_at_entry=3``, expiring 2026-09-11 -- either
    side of the report scheduled for 2026-09-10 -- and fourteen positions were
    opened against them.

    An unreadable ``dte`` does NOT earn the exemption: the carve-out rests on
    knowing the expiry is same-day. That fails closed on the EXEMPTION, not on
    the gate -- nothing is dropped unless a report actually straddles the
    expiry. Unknown trade types stay ungated, matching the deliberate fail-open
    default the liquidity gate documents.
    """
    if trade_type in EARNINGS_GATED_TRADE_TYPES:
        return True
    if trade_type == "0-DTE":
        return _dte_int(dte) != 0
    return False

# Absolute spread cents below which the percentage gate is bypassed.
# Penny-wide markets on cheap options (e.g. $0.05 mid, $0.01 ask-bid) are
# the tightest possible markets — rejecting them as "wide" because 1¢/5¢
# = 20% is wrong. Far-OTM 0-DTE option chains on SPY/QQQ are entirely
# composed of 5–25¢ marks with 1–2¢ markets; the % gate alone gives zero
# qualifying strikes most days.
MIN_ABS_SPREAD = _SEL["min_abs_spread"]      # 0.02

# --- IV Rank hard floor (pre-filter) ---
# Signals below this IV Rank are rejected — selling cheap premium is destructive.
# 2026-06-11 quality retune: raised 0-DTE 25->35, SWING 20->30 to demand richer
# premium before selling. Binds only on low-IV days (most days have IV Rank well
# above these floors). See docs/plans/2026-06-11-quality-first-selection-design.md.
MIN_IV_RANK = _scfg.min_iv_rank()

# --- Long-premium IV Rank CEILING (the mirror of the floor above) ---
# Refuse to BUY premium above this IV Rank. Ships all-zero = OFF, because this app
# has no long-premium outcome data to set a level from; the mechanism exists so
# turning it on is one TOML edit. 0 means off, not "a ceiling at zero" -- see
# shared/vol_gate.py. Gap assessment B2.
MAX_IV_RANK = _scfg.max_iv_rank()

# --- Adaptive minimum credit % by VIX regime ---
MIN_CREDIT_PCT = _scfg.min_credit_pct()

# --- Directional pass parameters ---
DIRECTIONAL_DELTA_RANGE = _scfg.directional_delta_range()
_DIR = _scfg.directional()
DIRECTIONAL_MAX_PER_SYMBOL_BUCKET = _DIR["max_per_symbol_bucket"]
DIRECTIONAL_MAX_RISK_PCT = _DIR["max_risk_pct"]     # account risk per directional trade
DIRECTIONAL_MIN_CREDIT_PCT = _DIR["min_credit_pct"]  # higher floor — these strikes pay more

# --- Single-leg candidate parameters (LONG/SHORT calls & puts) ---
# Deliberately NOT named DIRECTIONAL_*: the block above tunes a directionally-
# biased CREDIT spread (mode="DIRECTIONAL"), which is also "directional". The
# distinguishing concept here is SINGLE-LEG.
#
# Built per symbol per DTE window and scored on strategy_scoring's Fit+Quality
# model -- options-scanner's own `scoring.py` is a premium-seller's model that
# cannot score a long call (it rewards positive theta and penalizes long vega).
# 4 structures x 2 windows (0-DTE + swing) = 8.
SINGLE_LEG_MAX_PER_SYMBOL = _scfg.single_leg()["max_per_symbol"]

# Emission cut for single-leg directional candidates: a candidate must reach
# SINGLE_LEG_MIN_SCORE on strategy_scoring's Fit+Quality composite AND not carry
# an excluded grade. Everything else is dropped in run_full_scan rather than
# published to the Scanner's Directional tab -- the tab is a shortlist of
# tradeable ideas, not a dump of everything the builder can construct.
#
# NOTE the two cuts are redundant TODAY: a hard-gate failure pins the composite
# at strategy_scoring.GATE_FAIL_CAP (39) and the post-grade state tilt adds at
# most +6, so a Weak candidate tops out at 45 and can never clear 50. Both are
# kept because they express DIFFERENT intents ("no low-scoring trades" vs "no
# gate-failing trades") and either constant can move independently.
SINGLE_LEG_MIN_SCORE = _scfg.single_leg()["min_score"]
SINGLE_LEG_EXCLUDED_GRADES = tuple(_scfg.single_leg()["excluded_grades"])
# A BOUGHT call or put carries these on top: shipped as Weak and Marginal, so
# the tab lists a long option only at Good or Strong (the operator's decision,
# 2026-10-07). Short calls and puts keep the list above - they rarely grade
# above Marginal, and the same cut would remove every one.
SINGLE_LEG_LONG_EXCLUDED_GRADES = tuple(_scfg.single_leg_long_excluded_grades())


def single_leg_excluded_grades(sig):
    """The grades this single-leg candidate is never listed at.

    Keyed on what the row DOES - every leg bought - never on its name."""
    legs = (sig or {}).get("legs") or []
    bought = bool(legs) and all(
        isinstance(leg, dict) and leg.get("side") == "long" for leg in legs)
    if bought:
        return SINGLE_LEG_EXCLUDED_GRADES + SINGLE_LEG_LONG_EXCLUDED_GRADES
    return SINGLE_LEG_EXCLUDED_GRADES

# Structures other than credit spreads - debit spreads, straddles and strangles,
# butterflies and condors, calendars and diagonals - built by ``structure_scan``
# into their OWN two lists. config/scanner.toml [structures].
STRUCTURES_CFG = _scfg.structures()
# One counter per door a candidate can leave through, in order. A bucket
# partitions: built == vol_gate + earnings + score_cut + capped + outside_rth
# + emitted (see run_full_scan).
STRUCT_FUNNEL_KEYS = ("built", "vol_gate", "earnings", "score_cut", "capped",
                      "outside_rth", "emitted")
# The lists whose funnel bucket keeps its counters FLAT on the bucket (the two
# credit windows keep theirs under ``spreads``), with that bucket's name.
FLAT_FUNNEL_LISTS = (("signals_directional", "DIRECTIONAL"),
                     ("structures_0dte", "STRUCT_0DTE"),
                     ("structures_swing", "STRUCT_SWING"))
_FLAT_FUNNEL_BUCKETS = tuple(name for _key, name in FLAT_FUNNEL_LISTS)


def decimal_atm_iv(daily_em, price, iv_data):
    """ATM implied volatility as a DECIMAL fraction for the Fit + Quality scorer.

    Derived from the engine's authoritative dollar daily expected move
    (``dem = spot * iv * sqrt(1/365)``). ``run_iv_analysis``'s ``current_iv`` is
    a PERCENT - the documented trap - and is only the fallback, read as a
    percent above 1.5 and as a decimal below it; 0.20 when there is nothing.
    One function, so the single-leg pass and the structures pass cannot read
    the same symbol's volatility two ways.
    """
    # shared.expected_move since 2026-11-28: a negative, NaN, infinite or bool
    # reading falls through to the next source instead of becoming the IV.
    return _em.scan_atm_iv(daily_em, price, (iv_data or {}).get("current_iv"))


def get_min_credit_pct(regime, trade_type):
    """Return minimum credit-to-width ratio for the VIX regime and trade type."""
    entry = MIN_CREDIT_PCT.get(trade_type)
    if isinstance(entry, dict):
        return entry.get(regime, entry.get("NORMAL", 0.12))
    return entry if entry is not None else 0.10


def calculate_position_size(max_loss_per_contract, account_size=100000,
                            max_risk_pct=0.05, multiplier=100):
    """Calculate max contracts based on account risk limits.

    Args:
        max_loss_per_contract: Max loss per contract in dollars (e.g., 5.0 for a $5-wide spread)
        account_size: Total account value in dollars
        max_risk_pct: Maximum percentage of account to risk per trade (0.05 = 5%)
        multiplier: Options multiplier (100 for standard options)

    Returns:
        int: Maximum number of contracts (0 if max_loss is invalid)
    """
    max_risk = account_size * max_risk_pct
    loss_per = max_loss_per_contract * multiplier
    if loss_per <= 0:
        return 0
    return int(max_risk / loss_per)


def _is_options_market_open():
    """Return True if options market is open (9:30 AM - 4:00 PM ET / 8:30 AM - 3:00 PM CT)."""
    now = datetime.now(TZ)
    t = now.time()
    from datetime import time as dtime
    return is_trading_day(now) and dtime(8, 30) <= t <= dtime(15, 0)


# 0-DTE, Swing and Directional signals are published only inside the regular session. The
# auto-scan window opens at 08:00 and closes at 15:15 CT (config/sessions.toml
# [windows.scan]), so two scans a day ran before the 08:30 open and two after
# the 15:00 close, and their signals reached the board, the day union and the
# phone - while signal_recorder, gating on is_regular_hours, refused to capture
# any of them. One predicate for both is what makes publish and capture agree.
#
# ⚠ Deliberately NOT _is_options_market_open above: that is the liquidity
# gate's pre-market switch, inclusive of 15:00, and tests patch it for reasons
# that have nothing to do with when a signal may be offered.
OUTSIDE_RTH_WARNING = ("Outside regular trading hours (08:30 CT to the close, "
                       "15:00 CT or a half day's early close): 0-DTE, "
                       "Swing and Directional signals are held until the session "
                       "is open.")


def _signal_clock():
    """The instant the regular-hours gate judges. An indirection so a test can
    pin it; read at the END of the scan, when its signals would be published."""
    return datetime.now(TZ)


def _signals_session_open(now):
    """True inside the regular session on a trading day, 08:30 CT to the day's
    close (15:00, or a half day's early close) - exactly the predicate
    ``signal_recorder.record_signals`` captures on (``is_session_open``)."""
    return _cal_is_session_open(now)


def passes_liquidity_gate(contract, trade_type, is_short_leg=True):
    """Return True if contract meets liquidity thresholds for the trade type.

    Args:
        contract: dict with keys oi, volume, bid, ask, mark
        trade_type: one of SCANNED_TRADE_TYPES ("0-DTE" / "SWING" / "INCOME").
            Anything else fails OPEN — see the note on SCANNED_TRADE_TYPES.
        is_short_leg: if True, volume check is applied; if False, only OI and spread
    """
    thresholds = LIQUIDITY_THRESHOLDS.get(trade_type)
    if thresholds is None:
        return True  # unknown trade type — don't filter

    pre_market = not _is_options_market_open()

    # Open interest check — relaxed for long legs (protective wings)
    min_oi = thresholds["min_oi"] if is_short_leg else thresholds.get("min_oi_long", thresholds["min_oi"])
    if (contract.get("oi") or 0) < min_oi:
        return False

    # Volume check (short leg only — long legs exempt)
    # Skip during pre-market: no volume before options market opens
    if not pre_market and is_short_leg and (contract.get("volume") or 0) < thresholds["min_volume"]:
        return False

    # Bid-ask spread check — short leg only.
    # Long legs (protective wings) are exempt: far-OTM options have tiny
    # premiums where even a nickel spread produces huge percentages.
    # The long leg just defines max loss — mark > 0 + OI is sufficient.
    # Skip during pre-market: bid/ask may be stale or zero.
    #
    # Hybrid gate: a market is OK if EITHER it's penny-tight in absolute
    # terms (≤ MIN_ABS_SPREAD) OR its spread/mid ratio is below the
    # threshold. This admits the natural 1¢-wide quotes on cheap far-OTM
    # 0-DTE options while still catching genuinely wide markets.
    if not pre_market and is_short_leg:
        bid = contract.get("bid") or 0
        ask = contract.get("ask") or 0
        mid = (bid + ask) / 2
        if mid <= 0:
            return False
        abs_spread = ask - bid
        if abs_spread > MIN_ABS_SPREAD:
            spread_pct = abs_spread / mid
            if spread_pct > thresholds["max_spread_pct"]:
                return False

    return True


def is_strike_in_expected_move_window(strike, spot, daily_expected_move,
                                       dte, trade_type, now_ct=None,
                                       mode="PREMIUM"):
    """Return True if the SHORT strike sits in the valid EM window.

    Bucket semantics (2026-05-21 redesign):
      "0-DTE" bucket covers DTE 0..4.
      "SWING" bucket covers DTE 5..15.

    EM curve dispatch (mode="PREMIUM", default):
      DTE == 0                       -> intraday-decayed remaining EM (zero_dte_em_window)
      DTE 1-4, trade_type == "0-DTE" -> zero_dte_bucket_em_window
      DTE >= 1, trade_type == "SWING" (or other) -> swing_em_window
      All non-intraday paths apply the mult to period_EM = daily_em * sqrt(DTE).

    The intraday-decay formula only makes sense for same-session expiry where
    hours-remaining is the dominant factor. For DTE >= 1, period_EM scaled by
    sqrt(DTE) is the standard convention and matches the strikes the swing
    scanner has been producing tradeable signals at.

    Daily EM <= 0 disables the filter (accept all strikes).

    `mode` controls which band is applied:
      "PREMIUM"     (default) -> existing 0.618x-3.0x (DTE=0) / curve-driven (DTE>=1)
      "DIRECTIONAL"           -> 0.0x-0.618x of remaining_EM (DTE=0) or
                                 period_EM (DTE>=1). Same band regardless of bucket.
    """
    if daily_expected_move <= 0:
        return True

    distance = abs(strike - spot)

    # Same-day expiry: intraday-decay window
    if dte == 0:
        if now_ct is None:
            now_ct = datetime.now(TZ)
        remaining_em, premium_min, premium_max = zero_dte_em_window(
            now_ct, daily_expected_move
        )
        if remaining_em <= 0:
            return False
        if mode == "DIRECTIONAL":
            min_mult, max_mult = directional_em_window(dte)
        else:
            min_mult, max_mult = premium_min, premium_max
        return (min_mult * remaining_em) <= distance <= (max_mult * remaining_em)

    # DTE >= 1: DTE-aware multi-day window. The 0-DTE bucket (DTE 1-4) uses a
    # dedicated curve with a 0.618 minimum; the SWING bucket uses its own curve.
    period_em = daily_expected_move * math.sqrt(dte)
    if mode == "DIRECTIONAL":
        min_mult, max_mult = directional_em_window(dte)
    elif trade_type == "0-DTE":
        min_mult, max_mult = zero_dte_bucket_em_window(dte)
    else:
        min_mult, max_mult = swing_em_window(dte)
    return (min_mult * period_em) <= distance <= (max_mult * period_em)


def _prior_close(hist, now_ct):
    """Most recent daily close strictly before today's session, or None.
    During RTH the last candle is today's forming bar — skip it."""
    candles = (hist or {}).get("candles") or []
    today = now_ct.date()
    for c in reversed(candles):
        ts = c.get("datetime")
        close = c.get("close")
        if ts is None or close is None:
            continue
        cdate = datetime.fromtimestamp(ts / 1000, TZ).date()
        if cdate < today:
            return close
    return None


def intraday_move_ratio(price, prior_close, daily_em):
    """Signed intraday move as a fraction of the daily expected move, or None
    when inputs are missing/zero (caller treats None as 'no veto')."""
    if not price or not prior_close or not daily_em or daily_em <= 0:
        return None
    return (price - prior_close) / daily_em


def _apply_momentum_veto(sigs, move_ratio):
    """Drop CCS when up-extended (>= MOMENTUM_VETO), PCS when down-extended.
    None or in-band ratio passes everything through."""
    if move_ratio is None:
        return sigs
    if move_ratio >= MOMENTUM_VETO:
        return [s for s in sigs if s["type"] != "CCS"]
    if move_ratio <= -MOMENTUM_VETO:
        return [s for s in sigs if s["type"] != "PCS"]
    return sigs


def _log_momentum_veto(symbol, window, built, kept, move_ratio):
    """Say what the veto dropped. It is otherwise the one spread gate that
    removes rows without a log line, so a scan it emptied read as no trade with
    no reason (2026-10-02 08:30: every index CCS, the tape up 0.7-0.9x its EM)."""
    n = built - kept
    if n and move_ratio is not None:
        side = "CCS" if move_ratio >= 0 else "PCS"
        log.info(f"  [{window}] momentum veto: {n} {side} removed for {symbol} "
                 f"(move {move_ratio:+.2f}x daily EM, limit {MOMENTUM_VETO:.2f})")


def gex_regime_band(gex_data):
    """Classify net-GEX regime: 'POS' / 'NEG' / 'STRONG_NEG', or None when no
    usable gamma grid. ratio = sum(net) / sum(|net|), normalized so one
    threshold works across $SPX and SPY/QQQ."""
    grid = (gex_data or {}).get("gex") or {}
    net = sum((c.get("net") or 0) for c in grid.values())
    gross = sum(abs(c.get("net") or 0) for c in grid.values())
    if gross <= 0:
        return None
    ratio = net / gross
    if ratio >= 0:
        return "POS"
    if ratio <= GEX_STRONG_NEG:
        return "STRONG_NEG"
    return "NEG"


def passes_wall(sig, walls):
    """Beyond-wall strike placement: CCS short above the call wall (resistance),
    PCS short below the put wall (support); IC must clear both. A None wall side
    imposes no constraint (no gamma data on that side). A missing short strike
    fails (a malformed signal is never admitted)."""
    cw = (walls or {}).get("call_wall")
    pw = (walls or {}).get("put_wall")
    t = sig.get("type")
    ss = sig.get("short_strike")
    if t == "CCS":
        return cw is None or (ss is not None and ss > cw)
    if t == "PCS":
        return pw is None or (ss is not None and ss < pw)
    if t == "IC":
        call_short = sig.get("call_short")
        call_ok = cw is None or (call_short is not None and call_short > cw)
        put_ok = pw is None or (ss is not None and ss < pw)
        return call_ok and put_ok
    return True


def apply_gex_gate(sigs, gex_context):
    """Filter index premium signals by dealer-gamma regime. Per signal:
    non-index / no context / mode=='DIRECTIONAL' -> pass through. STRONG_NEG ->
    drop. NEG -> keep only if beyond-wall AND composite_score >= NEG_GEX_MIN_SCORE.
    POS -> pass through. gex_context maps symbol -> {band, walls}."""
    out = []
    for s in sigs:
        ctx = gex_context.get(s.get("symbol")) if s.get("mode") != "DIRECTIONAL" else None
        if ctx is None:
            out.append(s)
            continue
        band = ctx.get("band")
        if band == "STRONG_NEG":
            continue
        if band == "NEG":
            if not passes_wall(s, ctx.get("walls")):
                continue
            if (s.get("composite_score") or 0) < NEG_GEX_MIN_SCORE:
                continue
        out.append(s)
    return out


def scan_earnings_dates(symbols, db_path=None):
    """``{symbol: next report date or None}`` for one scan, one store open.

    ``run_full_scan`` passed no ``earnings_date`` at all, so its gate --
    ``if earnings_date and earnings_gate_applies(...)`` -- could never fire. The
    older ``data/earnings_cache.json`` it was nominally fed from holds
    ``"date": null`` for every symbol in it. This reads the calendar that is
    actually maintained: ``EARNINGS_CALENDAR_DB``, filled nightly by
    ``trade_svc`` and already consumed by the income window through
    ``shared/earnings.py`` -- which exists precisely so a second reader need not
    import that service.

    ⚠ **A None here means "no date to gate on", NOT "no earnings".**
    ``shared.earnings.coverage`` draws a three-valued distinction and
    ``"not_listed"`` (the vendor does not carry the symbol) is genuinely
    unknown. This resolver deliberately does not surface it: the scan's gate can
    only act on a date, and failing closed on unknown would empty the watchlist
    whenever vendor coverage thins -- measured at 1,814 symbols in the near
    month and 11 by March. The income window, which stamps rows rather than
    dropping them, is where that distinction is carried.

    Never raises: a gate that raises costs the user the whole scan.
    """
    out = {sym: None for sym in symbols or ()}
    if not out:
        return out

    import os

    from shared import earnings as _earn

    path = db_path or _earn.DEFAULT_DB_PATH
    # The repo-root conftest refuses a sqlite3.connect into a live data dir, and
    # init_db would CREATE the store besides. Mirrors compute._income_earnings.
    if db_path is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return out
    conn = None
    try:
        conn = _earn.init_db(path)
        for sym in out:
            row = _earn.lookup(conn, sym)
            if row is not None:
                out[sym] = row["report_date"]
    except Exception:  # noqa: BLE001
        log.warning("scan earnings lookup failed", exc_info=True)
    finally:
        if conn is not None:
            try:
                _earn.close_db(conn)
            except Exception:  # noqa: BLE001
                pass
    return out


def check_earnings_conflict(earnings_date, expiration):
    """Check if an option expiration straddles an earnings date.
    Returns True if earnings fall between today and expiration (conflict)."""
    if not earnings_date or not expiration:
        return False
    try:
        today = datetime.now(TZ).date()
        earn_dt = datetime.strptime(str(earnings_date)[:10], "%Y-%m-%d").date()
        exp_dt = datetime.strptime(str(expiration)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    earliest = today - timedelta(days=5)
    return earliest <= earn_dt <= exp_dt


def detect_strike_increment(strikes):
    """Detect the standard strike increment from a sorted list of strikes.

    Returns the most common minimum gap, or None if fewer than 2 strikes.
    """
    if len(strikes) < 2:
        return None

    sorted_strikes = sorted(strikes)
    gaps = [round(sorted_strikes[i+1] - sorted_strikes[i], 4)
            for i in range(len(sorted_strikes) - 1)
            if sorted_strikes[i+1] - sorted_strikes[i] > 0]

    if not gaps:
        return None

    # Most common gap is the standard increment
    counter = Counter(gaps)
    return counter.most_common(1)[0][0]


#############################################
# SPREAD SCREENING
#############################################

# The SCALAR keys ``screen_spreads`` writes into a ``funnel`` (``width_reasons``
# is the twelfth and is a Counter). Exported because a reader needs the key set
# to hold the documented partition, and ``run_full_scan`` zero-fills a bucket
# with it: the pass returns EARLY on an unusable chain, so without a zero-fill a
# symbol that never reached the strike loop published ``{}`` and every consumer
# written against the equation below raised KeyError on exactly the symbol the
# funnel exists to explain. ⚠ The write-out keeps its own explicit (key, value)
# pairs — pairing them positionally with this tuple would be a silent
# renumbering hazard — so `test_scan_funnel.py` pins the two sets equal instead.
STRIKE_FUNNEL_KEYS = (
    "expiration_sides_in_window", "expiration_sides_skipped_earnings",
    "delta_reject", "delta_pass", "mark_fail", "delta_ceiling", "em_fail",
    "liq_fail_short", "width_found",
    "strikes_dropped_no_delta", "strikes_dropped_off_increment")


def chain_has_underlying(chain):
    """Can ``screen_spreads`` price this chain at all?

    The ONE rule, because both ``screen_spreads``' own early return and the
    funnel's ``no_underlying`` reason ask it — a mirrored `== 0` in the caller
    would be free to drift from the guard it is meant to describe. ⚠ Schwab
    returns a chain with ``underlyingPrice`` 0 off-hours for some symbols, and
    the pass then refuses it BEFORE counting anything, which is why that state
    needs a reason of its own rather than an all-zero funnel.
    """
    return bool(chain) and chain.get("underlyingPrice", 0) != 0


def screen_spreads(chain, symbol, dte_min, dte_max, put_d_min, put_d_max,
                   call_d_min, call_d_max, min_cr_pct, trade_type,
                   spot=None, daily_expected_move=None, earnings_date=None,
                   widths=None, account_size=100000, max_risk_pct=0.05,
                   now_ct=None, mode="PREMIUM",
                   max_risk_dollars=DEFAULT_MAX_RISK_DOLLARS, funnel=None):
    """Screen one chain for credit spreads.

    ``funnel``: an optional dict the pass fills with its reject tally, so a page
    can answer "why was there no trade on this symbol today?" instead of only
    "no signals". Counting ONLY — every key is written, never read, and nothing
    about the screen moves when it is supplied; ``test_scan_funnel.py`` proves
    that by equivalence rather than by inspection.

    The keys, and exactly what each means:

    ``expiration_sides_in_window`` expirations inside [dte_min, dte_max], counted
                                   PER SIDE — the pass walks the put map then the
                                   call map, so one Friday listed in both is two.
                                   The name says SIDES because a page reading
                                   "2 expirations" over one Friday would be wrong.
    ``expiration_sides_skipped_earnings`` of those, dropped by the earnings gate.
    ``delta_reject`` / ``delta_pass``  strikes outside / inside the delta band.
    ``mark_fail``                  admitted, but the short leg has no usable mark.
    ``delta_ceiling``              |delta| past MAX_ENTRY_SHORT_DELTA (PREMIUM only).
    ``em_fail``                    short strike outside the expected-move window.
    ``liq_fail_short``             the short leg failed its liquidity gate.
    ``width_found``                a width was selected — i.e. a signal was emitted.
    ``width_reasons``              a Counter over ``WIDTH_STAGES``: for each strike
                                   that reached the width search and found nothing,
                                   the FURTHEST stage its best width reached.

    Over the auto-width path those partition the strikes that entered the search::

        delta_pass == mark_fail + delta_ceiling + em_fail + liq_fail_short
                      + width_found + sum(width_reasons.values())

    Every key ACCUMULATES, so one funnel can be carried across a whole watchlist
    and the equation above still holds over the total.

    ⚠ Two more counters sit OUTSIDE that partition, because the strikes they
    count never reach the strike loop to be partitioned:

    ``strikes_dropped_no_delta``   a strike with no contract row, or whose
                                   contract carries no delta — either way there
                                   is no delta to band it with.
    ``strikes_dropped_off_increment`` strikes the strike-increment filter removed.

    They exist because a chain the increment filter EMPTIES otherwise produces a
    funnel of zeroes, which is precisely the shape where the page most needs a
    reason. Do not fold them into the equation above.

    ⚠ The EXPLICIT-widths branch (``widths=[...]``) runs no width search, so it
    contributes no ``width_found`` and no ``width_reasons``; its own ``liq_long``
    / ``credit`` counters stay local to the log line.
    """
    if not chain:
        return []
    if now_ct is None:
        now_ct = datetime.now(TZ)
    underlying = chain.get("underlyingPrice", 0)
    if not chain_has_underlying(chain):
        return []

    results = []

    # Reject-reason counters: initialised here so the "NO SPREADS" log path
    # at the bottom never sees an unbound name when both loops skip entirely
    # (empty exp maps, or every expiration outside [dte_min, dte_max], or
    # every contract failing earlier sanity checks). Counters accumulate
    # across both sides + all expirations — log now shows totals, not just
    # the last expiration's reasons.
    delta_pass = 0; mark_fail = 0; liq_fail_short = 0; liq_fail_long = 0
    em_fail = 0; credit_fail = 0; no_width = 0
    delta_reject = 0; delta_ceiling = 0; width_found = 0
    exp_sides_in_window = 0; exp_sides_skipped_earnings = 0
    dropped_no_delta = 0; dropped_off_increment = 0

    # ⚠ CALL-LOCAL, always — never the funnel's own Counter. The funnel
    # ACCUMULATES across symbols while the log line below describes ONE call, so
    # sharing the object made the second symbol print "no_width=14 | widths:
    # over_trade_cap=28", which contradicts itself on its face. It is folded
    # into the funnel at the write-out point, exactly like the scalars.
    width_reasons = Counter()

    for side, exp_map, d_min, d_max in [
        ("PCS", chain.get("putExpDateMap", {}), put_d_min, put_d_max),
        ("CCS", chain.get("callExpDateMap", {}), call_d_min, call_d_max),
    ]:
        for exp_key, strikes_data in exp_map.items():
            parts = exp_key.split(":")
            exp_str, dte = parts[0], int(float(parts[1]))
            if not (dte_min <= dte <= dte_max):
                continue
            exp_sides_in_window += 1

            # Earnings avoidance — for candidates whose positions are HELD
            # across sessions. SWING and INCOME always are, and at 30-45 DTE
            # straddling a report is the common case rather than the exception;
            # a 0-DTE candidate is exempt only at a genuinely same-day expiry,
            # since that bucket spans DTE 0..4. This is a hold-duration
            # argument, not a claim that check_earnings_conflict would return
            # False for a same-day expiry: its window is [today - 5d,
            # expiration], so a report earlier this week falls inside it.
            if earnings_date and earnings_gate_applies(trade_type, dte):
                if check_earnings_conflict(earnings_date, exp_str):
                    exp_sides_skipped_earnings += 1
                    log.info(f"  [{trade_type}] Skipping {exp_str} — earnings conflict ({earnings_date})")
                    continue

            # Size this expiration's EM window off ITS OWN ATM IV rather than
            # the symbol-level ~30-DTE IV the caller's daily EM was built from.
            # Returns a DAILY-equivalent EM, so every formula downstream is
            # unchanged; degrades to the caller's value when unavailable.
            exp_daily_em = daily_expected_move
            if daily_expected_move is not None and daily_expected_move > 0:
                exp_daily_em = effective_daily_em(
                    chain, exp_str, underlying, daily_expected_move)

            # Stamped onto every signal so scoring's EM-buffer factor can size
            # itself off the SAME vol this window used, instead of the 30-day
            # EM it read for every trade regardless of DTE. None when the kill
            # switch is off, so USE_EXPIRY_EM=False reverts BOTH halves and
            # scoring falls back to the symbol-level IV.
            exp_iv = None
            if USE_EXPIRY_EM:
                try:
                    import iv_analysis
                    exp_iv = iv_analysis.expiry_atm_iv(chain, exp_str, underlying)
                except Exception:  # noqa: BLE001
                    log.exception(f"  per-expiry IV stamp failed for {exp_str}")

            opts = {}
            for sk, contracts in strikes_data.items():
                k = float(sk)
                if not contracts:
                    # No contract row at all. Same absence as a missing delta by
                    # a different route, and it used to leave no trace whatever.
                    dropped_no_delta += 1
                if contracts:
                    c = contracts[0]
                    d = c.get("delta")
                    if d is None:
                        dropped_no_delta += 1
                        continue
                    # Use mark if available; fall back to bid/ask midpoint
                    # or previous close for pre-market scans.
                    bid = c.get("bid") or 0
                    ask = c.get("ask") or 0
                    raw_mark = _positive_finite(c.get("mark")) or 0
                    if raw_mark <= 0:
                        mid = _quotes.contract_mid(c)
                        raw_mark = round(mid, 4) if mid is not None else 0
                    if raw_mark <= 0:
                        raw_mark = c.get("close") or c.get("theoreticalOptionValue") or 0
                    opts[k] = {"strike": k, "delta": d, "mark": raw_mark,
                               "bid": bid, "ask": ask,
                               "theta": c.get("theta") or 0, "vega": c.get("vega") or 0,
                               "gamma": c.get("gamma") or 0, "iv": c.get("volatility") or 0,
                               "volume": c.get("totalVolume") or 0, "oi": c.get("openInterest") or 0}

            # --- Strike increment validation (applies to all strikes) ---
            pre_inc_count = len(opts)
            all_strikes_for_exp = sorted(opts.keys())
            std_increment = detect_strike_increment(all_strikes_for_exp)
            if std_increment is not None and std_increment > 0:
                valid_strikes = {}
                for sk, v in opts.items():
                    remainder = sk % std_increment
                    if remainder < 1e-9 or abs(remainder - std_increment) < 1e-9:
                        valid_strikes[sk] = v
                log.debug(f"  [{trade_type}] {side} Increment filter: inc={std_increment} "
                          f"| {pre_inc_count} -> {len(valid_strikes)} survived")
                dropped_off_increment += pre_inc_count - len(valid_strikes)
                opts = valid_strikes

            for k, short in opts.items():
                d = short["delta"]
                if not (d_min <= d <= d_max):
                    delta_reject += 1
                    continue
                delta_pass += 1
                if short["mark"] <= 0:
                    mark_fail += 1
                    continue
                # Entry-delta ceiling (PREMIUM only): keep the short strike
                # comfortably below the delta stop so positions aren't born past
                # their own exit. The DIRECTIONAL pass intentionally sells closer
                # to spot (0.30-0.55 delta) with its own risk controls, so it is
                # exempt.
                if mode != "DIRECTIONAL" and abs(d) > MAX_ENTRY_SHORT_DELTA:
                    delta_ceiling += 1
                    continue
                # --- Strike validity: only SHORT leg must be in expected move window ---
                if spot is not None and exp_daily_em is not None and exp_daily_em > 0:
                    if not is_strike_in_expected_move_window(
                            k, spot, exp_daily_em, dte, trade_type,
                            now_ct=now_ct, mode=mode):
                        em_fail += 1
                        continue
                if not passes_liquidity_gate(short, trade_type, is_short_leg=True):
                    liq_fail_short += 1
                    continue

                # Width selection: auto (widths=None) or explicit list
                if widths is None:
                    selection = select_best_width(
                        short, opts, side, std_increment or 1.0, trade_type, min_cr_pct,
                        account_size=account_size, max_risk_pct=max_risk_pct,
                        max_risk_dollars=max_risk_dollars,
                        reasons=width_reasons)
                    if selection is None:
                        no_width += 1
                        continue
                    width_found += 1
                    w, lo, credit, ml = selection
                    # Sanity cap already enforced inside select_best_width
                    pop = ((1 + d) if side == "PCS" else (1 - d)) * 100
                    bk = (k - credit) if side == "PCS" else (k + credit)
                    long_k = lo["strike"]

                    results.append({
                        "id": f"{symbol}_{side}_{exp_str}_{k}_{long_k}",
                        "symbol": symbol, "type": side, "trade_type": trade_type,
                        "expiration": exp_str, "dte": dte, "expiry_iv": exp_iv,
                        "short_strike": k, "long_strike": long_k, "width": w,
                        "short_mark": round(short["mark"], 2),
                        "long_mark": round(lo["mark"], 2),
                        "credit": round(credit, 2), "max_loss": round(ml, 2),
                        "rr_pct": round(credit / ml * 100, 1),
                        "pop_pct": round(pop, 1), "short_delta": round(d, 4),
                        "net_theta": round((short["theta"] or 0) - (lo["theta"] or 0), 3),
                        "net_vega": round((short["vega"] or 0) - (lo["vega"] or 0), 3),
                        "entry_net_delta_position": round((lo["delta"] or 0) - (short["delta"] or 0), 4),
                        "entry_net_theta_position": round((lo["theta"] or 0) - (short["theta"] or 0), 3),
                        # Position-signed, beside the two above: ``net_vega`` is
                        # short-minus-long, POSITIVE for a credit spread.
                        "entry_net_vega_position": round((lo["vega"] or 0) - (short["vega"] or 0), 3),
                        "spread_bid": round((short.get("bid") or 0) - (lo.get("ask") or 0), 2),
                        "spread_ask": round((short.get("ask") or 0) - (lo.get("bid") or 0), 2),
                        "short_iv": round(short["iv"], 1), "breakeven": round(bk, 2),
                        "volume": short["volume"], "underlying_price": underlying,
                        "bid": short["bid"], "ask": short["ask"],
                        "suggested_limit": round(short["bid"] + (short["ask"] - short["bid"]) * 0.40, 2),
                        "timestamp": datetime.now(TZ).isoformat(),
                        "mode": mode,
                    })
                else:
                    # Explicit widths list: original behavior
                    for w in widths:
                        long_k = (k - w) if side == "PCS" else (k + w)
                        if long_k not in opts:
                            continue
                        lo = opts[long_k]
                        if lo["mark"] <= 0:
                            continue
                        if not passes_liquidity_gate(lo, trade_type, is_short_leg=False):
                            liq_fail_long += 1
                            continue
                        credit = _entry_credit(short, lo, w)
                        if credit is None or credit <= 0:
                            continue
                        ml = w - credit
                        effective_min = calc_effective_min_credit(w, min_cr_pct)
                        if ml <= 0 or credit / w < effective_min:
                            credit_fail += 1
                            continue
                        # Delta-aware edge floor (same rule as select_best_width):
                        # pay above the |delta| breakeven plus a margin.
                        if credit / w < abs(d) + EDGE_MARGIN:
                            credit_fail += 1
                            continue
                        # Sanity cap: credit cannot exceed ~95% of width in
                        # practice — anything higher indicates bad market data.
                        if credit / w > 0.95:
                            continue

                        pop = ((1 + d) if side == "PCS" else (1 - d)) * 100
                        bk = (k - credit) if side == "PCS" else (k + credit)

                        results.append({
                            "id": f"{symbol}_{side}_{exp_str}_{k}_{long_k}",
                            "symbol": symbol, "type": side, "trade_type": trade_type,
                            "expiration": exp_str, "dte": dte, "expiry_iv": exp_iv,
                            "short_strike": k, "long_strike": long_k, "width": w,
                            "short_mark": round(short["mark"], 2),
                            "long_mark": round(lo["mark"], 2),
                            "credit": round(credit, 2), "max_loss": round(ml, 2),
                            "rr_pct": round(credit / ml * 100, 1),
                            "pop_pct": round(pop, 1), "short_delta": round(d, 4),
                            "net_theta": round((short["theta"] or 0) - (lo["theta"] or 0), 3),
                            "net_vega": round((short["vega"] or 0) - (lo["vega"] or 0), 3),
                            "entry_net_delta_position": round((lo["delta"] or 0) - (short["delta"] or 0), 4),
                            "entry_net_theta_position": round((lo["theta"] or 0) - (short["theta"] or 0), 3),
                            # Position-signed, beside the two above: ``net_vega`` is
                            # short-minus-long, POSITIVE for a credit spread.
                            "entry_net_vega_position": round((lo["vega"] or 0) - (short["vega"] or 0), 3),
                            "spread_bid": round((short.get("bid") or 0) - (lo.get("ask") or 0), 2),
                            "spread_ask": round((short.get("ask") or 0) - (lo.get("bid") or 0), 2),
                            "short_iv": round(short["iv"], 1), "breakeven": round(bk, 2),
                            "volume": short["volume"], "underlying_price": underlying,
                            "bid": short["bid"], "ask": short["ask"],
                            "suggested_limit": round(short["bid"] + (short["ask"] - short["bid"]) * 0.40, 2),
                            "timestamp": datetime.now(TZ).isoformat(),
                            "mode": mode,
                        })

    if funnel is not None:
        # ⚠ ACCUMULATE, never assign — one funnel is carried across a whole
        # watchlist, and a key that overwrote would report the LAST symbol
        # beside keys summing all of them, quietly breaking the partition on
        # exactly the usage the funnel exists for.
        for key, val in (("expiration_sides_in_window", exp_sides_in_window),
                         ("expiration_sides_skipped_earnings", exp_sides_skipped_earnings),
                         ("delta_reject", delta_reject),
                         ("delta_pass", delta_pass),
                         ("mark_fail", mark_fail),
                         ("delta_ceiling", delta_ceiling),
                         ("em_fail", em_fail),
                         ("liq_fail_short", liq_fail_short),
                         ("width_found", width_found),
                         ("strikes_dropped_no_delta", dropped_no_delta),
                         ("strikes_dropped_off_increment", dropped_off_increment)):
            funnel[key] = funnel.get(key, 0) + val
        # ⚠ COERCE rather than trust: a funnel that has been published and read
        # back arrives with a plain dict here, and everything downstream reads
        # ``most_common`` off it. An existing Counter is mutated in place, so a
        # caller holding a reference keeps seeing its own object.
        bucket = funnel.setdefault("width_reasons", Counter())
        if not isinstance(bucket, Counter):
            bucket = Counter(bucket)
            funnel["width_reasons"] = bucket
        bucket.update(width_reasons)

    if not results:
        head = (f"  [{trade_type}] NO SPREADS — exp_sides={exp_sides_in_window} "
                f"earnings_skip={exp_sides_skipped_earnings} delta={delta_pass} "
                f"mark={mark_fail} delta_ceiling={delta_ceiling} em={em_fail} "
                f"liq_short={liq_fail_short}")
        if widths is None:
            # The auto-width path never touches liq_long / credit — printing them
            # meant printing two zeroes on every scan that took this branch, which
            # read as "nothing failed there" rather than "nothing looked there".
            # The width search's own stages are the answer.
            detail = " ".join(f"{s}={width_reasons[s]}" for s in WIDTH_STAGES
                              if width_reasons[s]) or "none"
            log.info(f"{head} no_width={no_width} | widths: {detail}")
        else:
            log.info(f"{head} liq_long={liq_fail_long} credit={credit_fail}")
    else:
        log.info(f"  [{trade_type}] {len(results)} spreads produced")
    results.sort(key=lambda x: x["rr_pct"], reverse=True)
    for s in results:
        _attach_net_economics(s)
    return results


def _ic_position_greek(p, c, greek, ndigits):
    """The iron condor's position-signed ``greek``: its two verticals' sum, or None."""
    pv = _structures.position_greek(p, greek)
    cv = _structures.position_greek(c, greek)
    return None if pv is None or cv is None else round(pv + cv, ndigits)


def _ic_position_vega(p, c):
    """The iron condor's position-signed vega: its two verticals' sum, or None."""
    return _ic_position_greek(p, c, "vega", 3)


def build_iron_condors(spreads, max_n=3):
    pcs = [s for s in spreads if s["type"] == "PCS"][:5]
    ccs = [s for s in spreads if s["type"] == "CCS"][:5]
    ics = []
    for p in pcs:
        for c in ccs:
            if p["symbol"] == c["symbol"] and p["expiration"] == c["expiration"]:
                cr = p["credit"] + c["credit"]
                ml = max(p["width"], c["width"]) - cr
                if ml <= 0:
                    continue
                ics.append({
                    "id": f"{p['symbol']}_IC_{p['expiration']}_{p['short_strike']}_{c['short_strike']}",
                    "symbol": p["symbol"], "type": "IC", "trade_type": p["trade_type"],
                    "expiration": p["expiration"], "dte": p["dte"],
                    # Both legs of an IC share one expiration, so the put side's
                    # stamp is the IC's. Without it an IC would silently fall
                    # back to the symbol-level IV while its component verticals
                    # scored off the expiry's own.
                    "expiry_iv": p.get("expiry_iv"),
                    "short_strike": p["short_strike"], "long_strike": p["long_strike"],
                    "call_short": c["short_strike"], "call_long": c["long_strike"],
                    "short_mark": p.get("short_mark"), "long_mark": p.get("long_mark"),
                    "call_short_mark": c.get("short_mark"),
                    "call_long_mark": c.get("long_mark"),
                    # Forward short-leg liquidity (additive) so the swing scanner's
                    # per-family liquidity gate can check BOTH shorts: put side from
                    # the PCS, call side from the CCS. Other consumers ignore these.
                    "bid": p.get("bid"), "ask": p.get("ask"), "volume": p.get("volume"),
                    "call_bid": c.get("bid"), "call_ask": c.get("ask"),
                    "call_volume": c.get("volume"),
                    "width": p["width"], "credit": round(cr, 2), "max_loss": round(ml, 2),
                    "spread_bid": round(p.get("spread_bid", 0) + c.get("spread_bid", 0), 2),
                    "spread_ask": round(p.get("spread_ask", 0) + c.get("spread_ask", 0), 2),
                    "rr_pct": round(cr / ml * 100, 1),
                    # An IC loses if EITHER short breaches, and the two breaches
                    # are DISJOINT (price cannot finish below the put short AND
                    # above the call short), so the two-sided probability is
                    # P(put ok) + P(call ok) - 1 -- floored at 0. This was
                    # min(...) until 2026-08-20, which reports the BETTER leg:
                    # two 20-delta shorts read 80% against a true ~60%, inflating
                    # calc_expected_pnl's EV and the scoring PoP factor.
                    "pop_pct": round(max(0.0, p["pop_pct"] + c["pop_pct"] - 100.0), 1),
                    "short_delta": round(p["short_delta"] + c["short_delta"], 4),
                    "net_theta": round(p["net_theta"] + c["net_theta"], 3),
                    # Position-signed, and deliberately NOT a ``net_vega``: the Market
                    # Scanner's composite reads a missing one as 0, so adding it would
                    # move every IC score there. The Strategy Finder's adapter and the
                    # Paper ledger are what need it - see structures.position_greek.
                    "entry_net_vega_position": _ic_position_vega(p, c),
                    # Same reasoning, and likewise no raw ``net_delta``. Without it
                    # the Finder's adapter read an IC's delta off four legs that
                    # carry none (0.0 whatever the skew), and signal_recorder
                    # stored a fabricated 0 for every IC.
                    "entry_net_delta_position": _ic_position_greek(p, c, "delta", 4),
                    "breakeven": f"{p['breakeven']}/{c['breakeven']}",
                    "underlying_price": p["underlying_price"],
                    "timestamp": datetime.now(TZ).isoformat(),
                    "mode": "PREMIUM",
                    "_pcs_signal": p,
                    "_ccs_signal": c,
                })
    ics.sort(key=lambda x: x["rr_pct"], reverse=True)
    for s in ics:
        _attach_net_economics(s)
    return ics[:max_n]


#############################################
# FULL SCAN CYCLE
#############################################

MIN_ABS_CREDIT = _SEL["min_abs_credit"]  # 0.25: $25 per contract minimum

# --- Profit target and contract sizing for 0-DTE ---
PROFIT_TARGET = 1000        # Dollar profit target per trade
CONTRACT_ROUND_TO = 5       # Position sizes must be multiples of 5
CONTRACT_DEFAULT = 10       # Typical position size


def calc_expected_pnl(credit, max_loss, pop_pct, contracts):
    """Expected P&L at expiration in dollars.

    E[PnL] = (credit * P(win) - max_loss * P(lose)) * contracts * 100
    """
    p = pop_pct / 100.0
    return ((credit * p) - (max_loss * (1 - p))) * contracts * 100


def calc_contracts_for_target(credit, profit_target=PROFIT_TARGET):
    """Contracts needed to hit profit target if held to expiration for full credit.

    Rounds to nearest multiple of CONTRACT_ROUND_TO (5), minimum 5.
    Returns 0 if credit is non-positive.
    """
    if credit <= 0:
        return 0
    raw = profit_target / (credit * 100)
    rounded = int(round(raw / CONTRACT_ROUND_TO) * CONTRACT_ROUND_TO)
    return max(CONTRACT_ROUND_TO, rounded)


def calc_effective_min_credit(width, min_cr_pct, min_abs_credit=None):
    """Return effective min credit as fraction of width.
    Takes the higher of the percentage threshold and the absolute floor."""
    if min_abs_credit is None:
        min_abs_credit = MIN_ABS_CREDIT
    if width <= 0:
        return min_cr_pct
    abs_as_pct = min_abs_credit / width
    return max(min_cr_pct, abs_as_pct)


# --- Dynamic spread width selection ---
# Candidate widths are strike_increment * these multipliers.
WIDTH_MULTIPLIERS = [1, 2, 3, 5, 10, 15, 20, 25, 50, 100]

# Safety cap -- widths above this ($ value) are impractical.
MAX_WIDTH_DOLLARS = _SEL["max_width_dollars"]      # 200


def _entry_credit(short, lo, width):
    """Candidate credit under the realistic fill model.

    Returns None when the net market is untradeable (gate in fill_model).
    Falls back to mark-mid credit when any leg lacks a two-sided quote
    (pre-market scans price legs off close/theoretical values).
    """
    sb = short.get("bid") or 0
    sa = short.get("ask") or 0
    lb = lo.get("bid") or 0
    la = lo.get("ask") or 0
    if min(sb, sa, lb, la) <= 0:
        return short["mark"] - lo["mark"]
    if not fill_model.is_tradeable(sb, sa, lb, la, width):
        return None
    return fill_model.realistic_vertical_fill(sb, sa, lb, la, "SELL_TO_OPEN")


def size_contracts(n_target, n_risk):
    """Contracts to trade: the profit-target size, capped by the account risk
    limit, floored at CONTRACT_ROUND_TO only where the cap leaves room.

    ⚠ The floor must never RAISE the size past ``n_risk``. Until 2026-08-20 this
    was a bare ``if contracts < CONTRACT_ROUND_TO: contracts = CONTRACT_ROUND_TO``
    applied AFTER the cap, so a binding cap was silently overridden: on a $10k
    account at 5% the cap is $500 = 1 contract of a $4-max-loss spread, and
    forcing 5 risks $2,000 — 4x the stated limit. (``calc_contracts_for_target``
    already applies the same minimum, so the repeat only ever overrode risk.)

    ``n_risk <= 0`` means the cap allows nothing; the caller drops the candidate.
    """
    if n_risk <= 0:
        return 0
    contracts = min(n_target, n_risk)
    if contracts < CONTRACT_ROUND_TO:
        contracts = min(CONTRACT_ROUND_TO, n_risk)
    return contracts


# The stages a candidate width passes through, in search order. A strike that
# finds NO width is attributed to the FURTHEST stage its best width reached —
# "every width cleared the credit floor but one contract costs more than the
# cap" is actionable, where a bare "no width" is not. ⚠ The ORDER is the
# meaning: an entry's position in this tuple is its rank, so a new stage goes
# where the search reaches it, never merely at the end. ``increment_over_cap``
# leads because it happens BEFORE any width is built: the first multiplier is 1,
# so an increment wider than MAX_WIDTH_DOLLARS breaks the loop immediately.
WIDTH_STAGES = ("increment_over_cap",
                "long_leg_missing", "long_leg_unpriced", "long_leg_illiquid",
                "no_credit", "sanity_cap", "credit_floor", "edge_floor",
                "over_trade_cap", "no_contracts", "no_positive_ev")

# Name -> rank. The search writes ``_STAGE["credit_floor"]`` rather than a bare
# 5, because renumbering this tuple by hand is a change no test can catch:
# swapping two integer literals leaves every count the same SHAPE and the suite
# green, while the page renders the wrong reason.
_STAGE = {name: i for i, name in enumerate(WIDTH_STAGES)}


def select_best_width(short, opts, side, strike_increment, trade_type,
                      min_cr_pct, account_size=100000, max_risk_pct=0.05,
                      max_risk_dollars=None, reasons=None):
    """Select the width that maximizes expected total dollar P&L.

    For each candidate width that passes liquidity and the credit/width sanity
    floor, contracts are sized to hit PROFIT_TARGET on a win
    (calc_contracts_for_target), then capped by the account risk limit
    (calculate_position_size). The width with the highest
    E[PnL_total] = (credit·PoP − max_loss·(1−PoP)) × contracts × 100 wins.

    Narrow 0-DTE spreads (small credit, large contract count) and wider swing
    spreads (large credit, small contract count) are evaluated on the same
    dollar-profit basis — no hard per-share credit floor.

    Args:
        short: opts dict entry for the short leg (has strike, delta, mark, etc.)
        opts: dict of all strikes in the chain for this expiration
        side: "PCS" or "CCS"
        strike_increment: float, the chain's standard strike increment
        trade_type: "0-DTE" or "SWING" (for liquidity gate)
        min_cr_pct: minimum credit as fraction of width (regime sanity floor)
        account_size: account size for risk-cap contract sizing
        max_risk_pct: max % of account to risk per trade (0.05 = 5%)
        max_risk_dollars: the REAL per-trade risk budget in dollars (gap
            assessment A6). When supplied it replaces ``account_size *
            max_risk_pct`` for contract sizing AND drops any width whose ONE
            contract exceeds it — a width that cannot be opened at all must not
            win a comparison about expected profit. ⚠ A non-positive or
            non-finite value is treated as "not supplied" rather than as a budget
            of zero: zero would refuse every width (reading as a broken scanner)
            and a NaN would make every ``>`` False, silently restoring the
            phantom. See ``DEFAULT_MAX_RISK_DOLLARS``.
        reasons: optional ``collections.Counter``. When supplied AND this strike
            finds no width at all, the FURTHEST stage any candidate width reached
            (see ``WIDTH_STAGES``) is incremented by one — one count per STRIKE,
            never per width, because the question the funnel answers is "why did
            this strike produce nothing", not "how many widths were tried".
            ⚠ Counting only. It must never change which width wins, and
            ``test_scan_funnel.py`` proves that by equivalence rather than by
            inspection.

    Returns:
        Tuple (width, long_leg_opts, credit, max_loss) or None.
    """
    k = short["strike"]
    d = short["delta"]
    pop = (1 + d) if side == "PCS" else (1 - d)

    # "Not supplied" covers None, 0, negative and NaN — see the arg docs.
    try:
        budget = float(max_risk_dollars)
        if not (budget > 0) or budget != budget:
            budget = None
    except (TypeError, ValueError):
        budget = None

    candidates = []
    furthest = -1   # rank in WIDTH_STAGES; -1 = no width was ever CONSTRUCTED
    for mult in WIDTH_MULTIPLIERS:
        w = mult * strike_increment
        if w > MAX_WIDTH_DOLLARS:
            break
        long_k = (k - w) if side == "PCS" else (k + w)
        if long_k not in opts:
            furthest = max(furthest, _STAGE["long_leg_missing"])
            continue
        lo = opts[long_k]
        if lo["mark"] <= 0:
            furthest = max(furthest, _STAGE["long_leg_unpriced"])
            continue
        if not passes_liquidity_gate(lo, trade_type, is_short_leg=False):
            furthest = max(furthest, _STAGE["long_leg_illiquid"])
            continue
        credit = _entry_credit(short, lo, w)
        if credit is None or credit <= 0:
            furthest = max(furthest, _STAGE["no_credit"])
            continue
        ml = w - credit
        if ml <= 0:
            # A credit at or above the width is a quote fault, not a spread —
            # it belongs with the other "there is no credit to work with" case
            # rather than with the sanity cap, which is about a credit that is
            # merely implausible.
            furthest = max(furthest, _STAGE["no_credit"])
            continue
        if credit / w > 0.95:
            furthest = max(furthest, _STAGE["sanity_cap"])
            continue  # sanity cap on absurd marks
        effective_min = calc_effective_min_credit(w, min_cr_pct)
        if credit / w < effective_min:
            furthest = max(furthest, _STAGE["credit_floor"])
            continue
        # Delta-aware edge floor: pay strictly above the assignment-probability
        # breakeven (|delta|) plus a margin. (E[PnL]>0 below is the zero-margin
        # form of this; this makes the margin explicit.)
        if credit / w < abs(d) + EDGE_MARGIN:
            furthest = max(furthest, _STAGE["edge_floor"])
            continue

        # A width whose ONE contract busts the real budget can never be opened,
        # so it is not a candidate — dropping it here is what stops the search
        # winning a race the entry cycle then refuses (A6).
        if budget is not None and ml * 100 > budget:
            furthest = max(furthest, _STAGE["over_trade_cap"])
            continue

        # Contract sizing: hit profit target on a win, bounded by risk cap.
        n_target = calc_contracts_for_target(credit)
        n_risk = (int(budget // (ml * 100)) if budget is not None
                  else calculate_position_size(ml, account_size, max_risk_pct))
        contracts = size_contracts(n_target, n_risk)
        if contracts <= 0:
            furthest = max(furthest, _STAGE["no_contracts"])
            continue   # the risk cap leaves no room for this width

        # Expected total $P&L at the sized position.
        e_pnl = (credit * pop - ml * (1 - pop)) * contracts * 100
        if e_pnl <= 0:
            furthest = max(furthest, _STAGE["no_positive_ev"])
            continue

        candidates.append((e_pnl, w, lo, credit, ml))

    if not candidates:
        if reasons is not None:
            # ``furthest < 0`` means the loop broke before building a single
            # width — the narrowest candidate, one whole strike increment, is
            # already past MAX_WIDTH_DOLLARS. Naming that ``long_leg_missing``
            # sent the reader hunting for absent strikes that are all present.
            stage = WIDTH_STAGES[furthest] if furthest >= 0 else "increment_over_cap"
            # ⚠ ``+= 1`` would need ``Counter.__missing__``. This funnel exists
            # to be PUBLISHED, so ``width_reasons`` routinely comes back from
            # ``json.loads`` as a plain dict, and a KeyError here aborts the
            # whole scan. ``.get`` works for Counter, dict and defaultdict alike.
            reasons[stage] = reasons.get(stage, 0) + 1
        return None

    # Highest E[PnL] first; ties broken by narrower width (less capital at risk)
    candidates.sort(key=lambda x: (x[0], -x[1]), reverse=True)
    _, w, lo, credit, ml = candidates[0]
    return (w, lo, credit, ml)



def _record_iv_snapshot(symbol, chain_iv, hist, spot=None):
    """Record today's constant-maturity ATM IV for one symbol. Gap assessment C3.

    **Costs no Schwab call.** ``chain_iv`` is the +20..+45 DTE chain
    ``run_full_scan`` already fetched for ``run_iv_analysis``, and ``hist`` the
    year of daily bars it already fetched for the technicals. Measured
    2026-09-12, that window brackets 30 DTE for every symbol tried and yields the
    identical CM30 as a ``today..+60`` fetch - while the GEX collector's
    ``today..+7`` chain would clamp every time, which is why this does not live
    there.

    ⚠ **A CLAMPED reading is refused.** ``cm30_from_chain`` reports its basis, and
    only ``exact`` or ``interpolated`` is stored: a series mixing a 7-day and a
    30-day reading under one column is not rankable, the number still looks like
    an IV, and ``iv_history._rank_from_series`` takes ``min``/``max`` - so ONE
    contaminated sample pins the bottom of the range for a year. A missing sample
    costs one day; a wrong one costs the range.

    Writes on EVERY scan. The upsert is keyed ``(symbol, snapshot_date)``, so the
    day's LAST reading is what is kept - a consistent late-session basis, and also
    what an intraday reader of the same row wants. One tiny upsert per symbol is
    noise beside the chain fetches and candidate scoring this pass already does.

    ⚠ Wholly guarded, and that is deliberate rather than lazy: a scan is the
    app's product and a volatility snapshot is bookkeeping. It also does NOT feed
    selection - ``iv_analysis``'s HV-based proxy remains the scan's ``iv_rank``,
    because acting on a series with 7 samples is exactly the unmeasured change
    this audit keeps finding.
    """
    conn = None
    try:
        cm30, basis = _iv_history.cm30_from_chain(chain_iv, spot=spot)
        if cm30 is None or basis not in ("exact", "interpolated"):
            return
        ladder = _iv_history.atm_iv_ladder(chain_iv, spot=spot)
        front = ladder[0] if ladder else {}
        conn = _iv_history.init_db(IV_HISTORY_DB)
        # Realized vol needs no waiting - it is derivable from bars already in
        # hand - so it is backfilled here too, which is what makes ``rv_rank``
        # and a derived variance risk premium usable TODAY rather than in a year.
        if hist is not None:
            try:
                _iv_history.backfill_rv(conn, symbol, hist)
            except Exception:  # noqa: BLE001 - the IV row is the point; RV is a bonus.
                log.debug("RV backfill for %s degraded", symbol, exc_info=True)
        _iv_history.record_snapshot(
            conn, symbol, spot if spot else (chain_iv or {}).get("underlyingPrice"),
            {"cm30_iv": cm30, "front": {"atm_iv": front.get("atm_iv"),
                                        "dte": front.get("dte")}},
            {})
    except Exception:  # noqa: BLE001 - see the docstring.
        log.debug("IV snapshot for %s degraded", symbol, exc_info=True)
    finally:
        if conn is not None:
            try:
                _iv_history.close_db(conn)
            except Exception:  # noqa: BLE001
                pass


def run_full_scan(client, symbols=None, account_size=100000, max_risk_pct=0.05,
                  collect_funnel=True, on_chains=None):
    """Execute one full scan cycle. Returns structured results dict.

    ``on_chains(symbol, {"zero", "swing", "iv"}, price)`` is called once per
    symbol with the three chains this scan fetched for it, on the calling
    thread, so a caller can reuse them without a second fetch (the options
    service builds the Symbol board's gamma terrain from them). A hook that
    raises is logged and never stops the scan.

    ``results["funnel"]`` is a PER-SYMBOL account of why that symbol did or did
    not produce a signal, so a page can answer "why was there no trade on this
    name today?" instead of only "no signals". Its shape, per symbol::

        {"price": float|None,          # the quote; None = Schwab did not quote it
         "iv_rank": float|None,        # what this scan's IV analysis measured
         "hv_current": float|None,     # 30-day realized vol, a PERCENT; None =
                                       #   IV analysis did not run / measure it
         "current_iv": float|None,     # ATM implied vol, a PERCENT; None likewise
         "earnings_date": str|None,    # the date the earnings gate read
         "stop": None|"no_quote"|"no_data",
         "buckets": {"0DTE": …, "SWING": …, "DIRECTIONAL": …,
                     "STRUCT_0DTE": …, "STRUCT_SWING": …}}

    ⚠ The bucket keys are ``0DTE``/``SWING``, the spelling ``signal_recorder``
    records and ``shared.calibration`` buckets on — NOT the engine's own
    ``trade_type`` string ``"0-DTE"``. One name for one bucket across tiers is
    exactly what ``test_cross_tier_mirrors`` exists to protect.

    A spread bucket carries ``chain`` (a chain arrived for this window),
    ``underlying_zero`` (it arrived and quotes NO underlying price, so
    ``screen_spreads`` refused it before counting anything — without it that
    state is an all-zero bucket with no reason in it, exactly what
    ``build_failed`` exists to prevent on the bucket below). ⚠ It is a
    PER-WINDOW fact and deliberately not the symbol-level ``stop``: the scan did
    reach a chain here, and a page reading ``stop`` would say it never did.
    ⚠ It covers TWO states a fetched chain cannot tell apart, and this docstring
    used to claim otherwise ("the expirations were listed, the spot was not").
    Measured 2026-10-03, SOFI, a +1..+2 day window holding no expiration: Schwab
    answered HTTP 200, ``status: "SUCCESS"``, both maps empty,
    ``numberOfContracts: 0`` and ``underlyingPrice: 0.0``. So a window that lists
    NOTHING arrives with price 0.0 and sets this flag exactly as an unpriced
    underlying does; ``slice_chain`` reproduces that for a window cut from a
    wider fetch, so the flag does not depend on how the window was fetched. What
    it is distinct from is the zero-filled bucket of a chain that DID carry a
    price and still counted nothing. Then ``strikes``
    (``screen_spreads``' own reject tally — see its docstring; ZERO-FILLED from
    ``STRIKE_FUNNEL_KEYS``, so its partition equation holds in every state
    including the two the pass returns early from) and ``spreads``:

    ``built``             signals ``screen_spreads`` returned.
    ``momentum_veto``     of those, dropped by the intraday momentum veto.
    ``iron_condors``      condors BUILT from the survivors — new rows, not
                          survivors, which is why ``kept_after_cap`` can exceed
                          ``built - momentum_veto``.
    ``kept_after_cap``    what the per-symbol cap (top-3 PCS + top-3 CCS) plus
                          those condors actually added to the list.
    ``regime_pass_added`` rows the LATER regime-gated directional pass added to
                          the same list for this symbol. That pass runs its own
                          delta band, so it deliberately contributes nothing to
                          ``strikes`` — mixing two passes' strike counts would
                          make neither readable.
    ``below_iv_floor`` / ``no_iv_history`` / ``regime_filter`` / ``gamma_gate``
                          rows the four post-scoring filters removed.
    ``outside_rth``       rows held back because the scan finished outside the
                          regular 08:30-15:00 CT session - the last gate, so it
                          is every row the others let through.
    ``emitted``           this symbol's rows in the final list. Terminal.

    Those balance, which is what makes the five removal counters readable::

        emitted == kept_after_cap + regime_pass_added
                   - regime_filter - below_iv_floor - no_iv_history - gamma_gate
                   - outside_rth

    The ``DIRECTIONAL`` bucket is the single-leg pass, which has no strike-level
    funnel of its own, and partitions exactly (``outside_rth`` as above)::

        built == vol_gate + score_cut + capped + outside_rth + emitted

    ⚠ unless ``build_failed`` — the block is wrapped in a bare ``except``, so a
    crash can land between any two of those counters and the identity is void.
    Beside them, ``windows_without_candidates`` (a window whose chain was read
    and offered nothing) and ``build_failed`` itself (without the flag a crash
    reads as an honest zero).

    The ``STRUCT_0DTE`` and ``STRUCT_SWING`` buckets are the structures pass
    (``structure_scan``: everything that is not a credit spread, built into
    ``results["structures_0dte"]`` / ``["structures_swing"]``), one per window.
    Flat like DIRECTIONAL, keyed by ``STRUCT_FUNNEL_KEYS``, and they partition
    the same way with one more door, the earnings gate::

        built == vol_gate + earnings + score_cut + capped + outside_rth + emitted

    ``earnings`` counts SHORT premium (and rows whose vega cannot be read) that
    would be held through a report; long premium is kept and flagged instead.
    ``build_failed`` voids the identity, as it does above. A window with no
    chain leaves its bucket at zero; the spread bucket's ``chain`` says why.

    ``collect_funnel=False`` is the EQUIVALENCE LEVER: counting must never move a
    decision, and ``TestScanFunnel`` proves that by running the same scan both
    ways rather than by inspection. The key is present either way (``{}`` when
    off) so a consumer never has to care which it got.
    """
    from iv_analysis import run_iv_analysis
    from scoring import score_all_signals, score_iron_condor, calc_composite_score
    from gamma_tool import GammaEngine, get_gex_walls, calc_dex_from_chain, get_dex_walls, get_directional_walls

    from regime_filter import evaluate_regime, filter_signals

    wl_warning = None
    if symbols is None:
        symbols = get_scan_symbols()
        wl_warning = get_load_error()

    now = datetime.now(TZ)
    today = now.date()
    results = {
        "timestamp": now.isoformat(),
        "vix": 0, "vix_regime": {},
        "sentiment_regime": {},
        "symbols": {},
        "iv_data": {},
        "signals_0dte": [],
        "signals_swing": [],
        "signals_directional": [],
        "structures_0dte": [],
        "structures_swing": [],
        "errors": [],
        "warnings": [],
        "funnel": {},
    }
    if wl_warning:
        results["warnings"].append(wl_warning)

    # Quotes
    quotes = fetch_quotes(client, symbols + ["$VIX", "$VIX9D", "$VIX3M"])
    if not quotes:
        results["errors"].append(
            "No market data — quote fetch failed (check Schwab connection / proxy).")
        return results

    prices = {}
    vix9d = 0
    vix3m = 0
    for sym, data in quotes.items():
        q = data.get("quote", data.get("reference", data))
        p = q.get("lastPrice", 0)
        if sym == "$VIX":
            results["vix"] = p
            results["vix_regime"] = vix_regime(p)
        elif sym == "$VIX9D":
            vix9d = p
        elif sym == "$VIX3M":
            vix3m = p
        else:
            prices[sym] = p

    results["vix_term_structure"] = calc_vix_term_structure(results["vix"], vix9d, vix3m)

    # Surface any requested symbols Schwab couldn't quote (e.g. a malformed
    # ticker in the watchlist) — they are skipped downstream when price is 0.
    requested = [s for s in symbols if s not in ("$VIX", "$VIX9D", "$VIX3M")]
    dropped = [s for s in requested if s not in prices]
    if dropped:
        log.info("Scan dropped %d unquotable symbol(s): %s",
                 len(dropped), ", ".join(dropped))
        results["warnings"].append(
            f"Dropped {len(dropped)} unquotable symbol(s): {', '.join(dropped)}")

    regime_label = results["vix_regime"].get("regime", "NORMAL")

    # Bucket DTE ranges (2026-05-21 redesign):
    #   "0-DTE" bucket scans 0-4 DTE — captures same-day plus the next few
    #     expirations where pro 0/1-DTE strategies actually operate. True 0-DTE
    #     far-OTM at low VIX produces $0.01-$0.03 marks with no tradeable
    #     credit; DTE 1-4 has meaningful overnight/multi-day theta to harvest.
    #   "SWING" bucket scans 5-15 DTE.
    # IV analysis still wants 20-45 DTE for ATM IV extraction.
    # The dates themselves come from ``scan_windows``, the one definition the
    # fetch and the local cut of a wide chain (``scan_chains``) both read.
    _windows = scan_windows(today)
    iv_from, iv_to = _windows["iv"]
    zerodte_from, zerodte_to = _windows["zero"]
    swing_from, swing_to = _windows["swing"]
    zerodte_min_dte = 0
    zerodte_max_dte = 4
    swing_min_dte = 5
    swing_max_dte = 15

    def _empty_iv_data(sym):
        return {
            "symbol": sym, "current_iv": None,
            "iv_rank": None, "iv_percentile": None,
            "iv_high_52w": None, "iv_low_52w": None,
            "hv_rank": None, "hv_percentile": None,
            "hv_high_52w": None, "hv_low_52w": None,
            "expected_moves": {"daily": None, "weekly": None, "monthly": None},
        }

    # Per-symbol I/O runs in a worker thread. The schwab-py client is sync
    # and network-bound, so threads (not asyncio) are the right fit.
    def _fetch_symbol_data(symbol):
        price = prices.get(symbol, 0)
        if price == 0:
            return symbol, None
        hist = fetch_price_history(client, symbol)
        # Swing (1-15 DTE) and IV analysis (20-45 DTE) windows are disjoint,
        # so fetch them separately. run_iv_analysis falls back to a broader
        # 0-60 DTE fetch internally if its chain comes back empty.
        # "0-DTE" bucket now covers 0-4 DTE — fetch the whole window in one call.
        #
        # ``scan_chains`` makes those three fetches (iv_from..iv_to,
        # swing_from..swing_to, zerodte_from..zerodte_to) - or, when
        # config/marketdata.toml [scan] wide_fetch is on for this symbol, ONE
        # fetch from zerodte_from to iv_to cut into the same three windows.
        chains = scan_chains(client, symbol, today)
        chain_iv, chain_swing, chain_0 = chains["iv"], chains["swing"], chains["zero"]
        try:
            iv_data = run_iv_analysis(
                client, symbol, price=price, hist=hist, chain=chain_iv,
            )
        except Exception as e:
            log.warning(f"  IV analysis for {symbol} failed: {e}")
            iv_data = _empty_iv_data(symbol)
        return symbol, {
            "price": price, "hist": hist, "iv_data": iv_data,
            # The +20..+45 DTE chain rides back so the C3 volatility snapshot can
            # be computed from it without a second fetch. It is the ONLY window in
            # this function that brackets the 30-day tenor a comparable series
            # needs - chain_0 stops at +4 and chain_swing at +15.
            "chain_iv": chain_iv,
            "chain_0": chain_0, "chain_s": chain_swing,
        }

    active = [s for s in symbols if prices.get(s, 0) > 0]
    per_sym = {}
    if active:
        with ThreadPoolExecutor(max_workers=min(_SCAN_MAX_WORKERS, len(active))) as ex:
            for symbol, data in ex.map(_fetch_symbol_data, active):
                if data is not None:
                    per_sym[symbol] = data
    if on_chains is not None:
        for _sym, _data in per_sym.items():
            try:
                on_chains(_sym, {"zero": _data["chain_0"], "swing": _data["chain_s"],
                                 "iv": _data["chain_iv"]}, _data["price"])
            except Exception:  # noqa: BLE001 - a reuse hook must not stop the scan
                log.warning("on_chains hook failed for %s", _sym, exc_info=True)

    # One calendar read for the whole scan, ahead of the loop. Before this the
    # live scan passed no earnings_date at all, so screen_spreads' gate --
    # `if earnings_date and earnings_gate_applies(...)` -- could never fire.
    # A symbol with no scheduled report (or an unreadable store) maps to None,
    # which is exactly the pre-existing behaviour for that symbol.
    earnings_by_symbol = scan_earnings_dates(symbols)

    # ── The per-symbol funnel (design 2026-09-15, Part 3) ───────────────────
    # Seeded for EVERY requested symbol, ahead of the loop that skips the
    # unquotable ones: a symbol missing from the funnel entirely is the one
    # shape the page cannot render a reason for.
    funnel = results["funnel"]

    def _spread_bucket():
        # ⚠ ``strikes`` is ZERO-FILLED, not left empty. ``screen_spreads``
        # writes it at a point AFTER two early returns (no chain, no underlying
        # price), so a bucket that never reached the strike loop would otherwise
        # publish ``{}`` — and the partition equation its docstring documents
        # would raise KeyError on exactly the symbol the funnel exists to
        # explain. Zero-filled it holds trivially (0 == 0 + … + 0) in every
        # state, and the pass's ``funnel.get(key, 0) + val`` accumulation is
        # already compatible with a pre-seeded key. A fresh Counter per bucket,
        # never a shared one — ``setdefault`` at the write-out mutates it.
        return {"chain": False, "underlying_zero": False,
                "strikes": dict.fromkeys(STRIKE_FUNNEL_KEYS, 0)
                | {"width_reasons": Counter()},
                "spreads": {
                    "built": 0, "momentum_veto": 0, "iron_condors": 0,
                    "kept_after_cap": 0, "regime_pass_added": 0,
                    "regime_filter": 0, "below_iv_floor": 0,
                    "no_iv_history": 0, "gamma_gate": 0, "outside_rth": 0,
                    "emitted": 0}}

    if collect_funnel:
        for _sym in symbols:
            funnel[_sym] = {
                "price": prices.get(_sym) or None,
                "iv_rank": None,
                "hv_current": None,
                "current_iv": None,
                "earnings_date": earnings_by_symbol.get(_sym),
                "stop": None,
                "buckets": {
                    "0DTE": _spread_bucket(), "SWING": _spread_bucket(),
                    "DIRECTIONAL": {"windows_without_candidates": 0, "built": 0,
                                    "vol_gate": 0, "score_cut": 0, "capped": 0,
                                    "outside_rth": 0, "emitted": 0,
                                    "build_failed": False},
                    "STRUCT_0DTE": dict.fromkeys(STRUCT_FUNNEL_KEYS, 0)
                    | {"build_failed": False},
                    "STRUCT_SWING": dict.fromkeys(STRUCT_FUNNEL_KEYS, 0)
                    | {"build_failed": False}},
            }

    def _bucket(sym, name):
        """The symbol's bucket, or None when collection is off — every call site
        is guarded on that None, so the OFF path touches nothing."""
        entry = funnel.get(sym)
        return entry["buckets"][name] if entry else None

    def _count_removed(name, field, before, after):
        """Attribute a post-scoring filter's drops per symbol.

        The filters take a whole list at a time, so the only honest reading is a
        DIFF of the per-symbol counts either side of the step. Accumulates, like
        every other counter here.
        """
        if not collect_funnel:
            return
        for sym, n in before.items():
            gone = n - after.get(sym, 0)
            b = _bucket(sym, name)
            if gone and b is not None:
                b["spreads"][field] += gone

    def _by_symbol(rows):
        return Counter(r.get("symbol") for r in rows)

    # Serial processing over pre-fetched data — all CPU-bound, no I/O.
    gex_context = {}  # symbol -> {"band", "walls"} for index dealer-gamma gate
    for symbol in symbols:
        data = per_sym.get(symbol)
        if data is None:
            entry = funnel.get(symbol)
            if entry is not None:
                # A price of 0 is a quote the scan cannot use, which is why it
                # reads the same as never having been quoted. "no_data" is the
                # other half — a symbol that WAS quoted and still produced no
                # per-symbol data. ⚠ It is reachable: ``active`` filters on
                # ``price > 0``, so a NEGATIVE quote is dropped from the fetch
                # while ``not prices.get(symbol)`` is False, and that is the one
                # live route to it today.
                entry["stop"] = "no_quote" if not prices.get(symbol) else "no_data"
            continue
        price = data["price"]
        tech = calc_technicals(data["hist"])
        results["symbols"][symbol] = {"price": price, "technicals": tech}

        iv_data = data["iv_data"]
        results["iv_data"][symbol] = iv_data
        if funnel.get(symbol) is not None:
            funnel[symbol]["iv_rank"] = iv_data.get("iv_rank")
            # The two legs of the IV-vs-HV ratio. iv_rank is a VRP proxy (current ATM IV
            # inside the 52-week REALIZED-vol distribution), so it cannot answer "is IV
            # high against realized" on its own. The ScanResult projection drops iv_data,
            # so the funnel is the only per-symbol route to Redis for these. Both are
            # PERCENTS (see compute.scan_vol_inputs for the decimal trap).
            funnel[symbol]["hv_current"] = iv_data.get("hv_current")
            funnel[symbol]["current_iv"] = iv_data.get("current_iv")
        # Daily volatility snapshot (gap assessment C3) - off the IV-window chain
        # and price history this loop already has, so no Schwab call. Never raises.
        _record_iv_snapshot(symbol, data.get("chain_iv"), data.get("hist"),
                            spot=data.get("price"))
        log.info(f"  {symbol} IV={iv_data.get('current_iv','?')}% "
                 f"Rank={iv_data.get('iv_rank','?')} "
                 f"Pctl={iv_data.get('iv_percentile','?')}")

        daily_move = (iv_data.get("expected_moves") or {}).get("daily")
        daily_em = daily_move.get("move_dollars", 0) if isinstance(daily_move, dict) else (daily_move or 0)
        move_ratio = intraday_move_ratio(
            price, _prior_close(data["hist"], datetime.now(TZ)), daily_em)

        # 0-DTE
        chain_0 = data["chain_0"]
        bucket_0 = _bucket(symbol, "0DTE")
        if chain_0 and chain_0.get("status") != "FAILED":
            if bucket_0 is not None:
                bucket_0["chain"] = True
                bucket_0["underlying_zero"] = not chain_has_underlying(chain_0)
            # Compute GEX + DEX walls for 0-DTE short strike proximity scoring
            gamma_engine = GammaEngine()
            gex_data = gamma_engine.calc_from_chain(chain_0)
            band = gex_regime_band(gex_data)
            if symbol in INDEX_SYMBOLS and band is not None:
                gex_context[symbol] = {
                    "band": band,
                    "walls": get_directional_walls(gex_data, price),
                }
            dex_data = calc_dex_from_chain(chain_0)
            gex_walls = get_gex_walls(gex_data, top_n=5) if gex_data else []
            dex_walls = get_dex_walls(dex_data, top_n=5) if dex_data else []

            # Delta is a sanity rail only; EM window is primary. Allow full +/- sanity range.
            pd_min_0, pd_max_0 = -DELTA_SANITY_MAX, -1e-6
            cd_min_0, cd_max_0 =  1e-6,  DELTA_SANITY_MAX
            min_cr_0 = get_min_credit_pct(regime_label, "0-DTE")
            sigs = screen_spreads(chain_0, symbol, zerodte_min_dte, zerodte_max_dte,
                                  pd_min_0, pd_max_0, cd_min_0, cd_max_0, min_cr_0, "0-DTE",
                                  spot=price, daily_expected_move=daily_em,
                                  account_size=account_size, max_risk_pct=max_risk_pct,
                                  now_ct=datetime.now(TZ),
                                  earnings_date=earnings_by_symbol.get(symbol),
                                  funnel=(bucket_0["strikes"]
                                          if bucket_0 is not None else None))

            # Attach walls to every signal for scoring
            for s in sigs:
                s["gex_walls"] = gex_walls
                s["dex_walls"] = dex_walls

            built_0 = len(sigs)
            sigs = _apply_momentum_veto(sigs, move_ratio)
            _log_momentum_veto(symbol, "0-DTE", built_0, len(sigs), move_ratio)
            ics = build_iron_condors(sigs, 2)
            for ic in ics:
                ic["gex_walls"] = gex_walls
                ic["dex_walls"] = dex_walls

            pcs = [s for s in sigs if s["type"] == "PCS"][:3]
            ccs = [s for s in sigs if s["type"] == "CCS"][:3]
            kept_0 = pcs + ccs + ics
            results["signals_0dte"].extend(kept_0)
            if bucket_0 is not None:
                sp = bucket_0["spreads"]
                sp["built"] += built_0
                sp["momentum_veto"] += built_0 - len(sigs)
                sp["iron_condors"] += len(ics)
                sp["kept_after_cap"] += len(kept_0)

        # Swing
        chain_s = data["chain_s"]
        bucket_s = _bucket(symbol, "SWING")
        if chain_s and chain_s.get("status") != "FAILED":
            if bucket_s is not None:
                bucket_s["chain"] = True
                bucket_s["underlying_zero"] = not chain_has_underlying(chain_s)
            pd_min_s, pd_max_s = -DELTA_SANITY_MAX, -1e-6
            cd_min_s, cd_max_s =  1e-6,  DELTA_SANITY_MAX
            min_cr_s = get_min_credit_pct(regime_label, "SWING")
            sigs = screen_spreads(chain_s, symbol, swing_min_dte, swing_max_dte, pd_min_s, pd_max_s, cd_min_s, cd_max_s, min_cr_s, "SWING",
                                  spot=price, daily_expected_move=daily_em,
                                  account_size=account_size, max_risk_pct=max_risk_pct,
                                  now_ct=datetime.now(TZ),
                                  earnings_date=earnings_by_symbol.get(symbol),
                                  funnel=(bucket_s["strikes"]
                                          if bucket_s is not None else None))
            built_s = len(sigs)
            sigs = _apply_momentum_veto(sigs, move_ratio)
            _log_momentum_veto(symbol, "SWING", built_s, len(sigs), move_ratio)
            ics = build_iron_condors(sigs, 2)
            pcs = [s for s in sigs if s["type"] == "PCS"][:3]
            ccs = [s for s in sigs if s["type"] == "CCS"][:3]
            kept_s = pcs + ccs + ics
            results["signals_swing"].extend(kept_s)
            if bucket_s is not None:
                sp = bucket_s["spreads"]
                sp["built"] += built_s
                sp["momentum_veto"] += built_s - len(sigs)
                sp["iron_condors"] += len(ics)
                sp["kept_after_cap"] += len(kept_s)

        # --- Single-leg directional candidates (own tab, own scorer) ---
        # Lazy import: strategy_scoring lazy-imports options-scanner's `scoring`
        # for its liquidity normalizer; keep the binding local to the call.
        #
        # ⚠ Resolved BEFORE the try, not inside it: the block opens with two lazy
        # imports, so an ImportError would leave the name unbound and the except
        # clause below would raise NameError over the real failure.
        bucket_d = _bucket(symbol, "DIRECTIONAL")
        try:
            import strategy_scanner as _ssn
            import strategy_scoring as _ssc

            # ATM IV as a DECIMAL fraction (run_iv_analysis's `current_iv` is a
            # PERCENT -- the documented trap). See decimal_atm_iv.
            atm_iv = decimal_atm_iv(daily_em, price, iv_data)

            view = _ssc.infer_market_view(tech or {}, iv_data or {})
            dir_sigs = []
            # The window's own name rides in the tuple: the volatility gate
            # below needs it to pick that window's floor, and identifying the
            # window by comparing chain objects would be fragile.
            for _chain, _lo, _hi, _win_type in (
                (data.get("chain_0"), zerodte_min_dte, zerodte_max_dte, "0-DTE"),
                (data.get("chain_s"), swing_min_dte, swing_max_dte, "SWING"),
            ):
                if not _chain or _chain.get("status") == "FAILED":
                    continue
                win_sigs = _ssn.build_directional(_chain, symbol, price, atm_iv, _lo, _hi)
                if not win_sigs:
                    # A window whose chain WAS read and offered nothing. A window
                    # with no chain at all took the `continue` above and is
                    # reported by the spread bucket's `chain` instead.
                    if bucket_d is not None:
                        bucket_d["windows_without_candidates"] += 1
                    continue
                # The breakeven-vs-EM quality factor judges each candidate against
                # the 1-sigma move to ITS OWN expiry: ``daily_move`` makes
                # score_all use ``daily_em * sqrt(max(dte, 1))`` per signal.
                # ``em_1sd`` (the move at this window's minimum) is only the
                # fallback when the daily move is unusable.
                #
                # ⚠ It used to be the only input - one move per WINDOW - so a DTE-4
                # trade in the 0-4 window was judged against a one-day move and a
                # DTE-12 trade in the 5-15 window against a five-day one. q_be is
                # `clamp((1 - dist/em_1sd) * 100)`, so a too-small move drives it
                # toward 0 and under-scores the later trades in each window.
                # ``compute.swing_scan`` passes the same ``daily_move``, so the
                # same candidate scores identically on the Scanner and the
                # Strategy Finder.
                em_1sd = (daily_em or 0.0) * math.sqrt(max(_lo, 1))
                _scored = _ssc.score_all(win_sigs, view, atm_iv, em_1sd,
                                         daily_move=daily_em)

                # Volatility gate (gap assessment B2). This list is MIXED --
                # SHORT_PUT / SHORT_CALL beside LONG_CALL / LONG_PUT -- so the
                # gate is PER SIGNAL on the candidate's own vega sign, never over
                # the list: cheap volatility is exactly when the long-premium half
                # is the right trade, and a blanket filter would cut hardest where
                # it must not cut at all. Applied HERE rather than after the merge
                # because this loop is the only place that still knows which
                # WINDOW a candidate came from, and the two windows carry
                # different floors (0-DTE 35, SWING 30). Before the per-symbol cap
                # too, for the reason stated below it: a refused candidate must
                # not spend a slot.
                _kept = [
                    s for s in _scored
                    if not _vol_gate.signal_blocks(
                        s, floor=MIN_IV_RANK.get(_win_type),
                        ceiling=MAX_IV_RANK.get(_win_type),
                        iv_rank=iv_data.get("iv_rank"))
                ]
                if len(_kept) != len(_scored):
                    log.info(f"  [{_win_type}] volatility gate: "
                             f"{len(_scored) - len(_kept)} single-leg candidates "
                             f"removed for {symbol} (IV Rank "
                             f"{iv_data.get('iv_rank')})")
                # Earnings: FLAG, never drop. The same two questions the
                # structures pass asks below (``_spans``), on this window's name
                # and the row's own DTE. Without the flag a single option held
                # through a report reached the trade idea with nothing for its
                # earnings check (``trade_idea._spans_earnings``) to read.
                _e = earnings_by_symbol.get(symbol)
                if _e:
                    for s in _kept:
                        if (earnings_gate_applies(_win_type, s.get("dte"))
                                and check_earnings_conflict(
                                    _e, _ssn.latest_expiration(s))):
                            s["spans_earnings"], s["earnings_date"] = True, _e
                if bucket_d is not None:
                    # `built` counts what reached the gates, i.e. the SCORED
                    # rows: `score_all` returns one row per candidate (it
                    # neutralises a failure rather than dropping it), so this is
                    # `len(win_sigs)` on every shape this builder produces — and
                    # taking it here is what makes the bucket partition exactly.
                    bucket_d["built"] += len(_scored)
                    bucket_d["vol_gate"] += len(_scored) - len(_kept)
                dir_sigs += _kept

            # Drop everything that isn't worth showing, BEFORE the cap below --
            # otherwise a symbol whose best candidates are Weak spends its cap
            # slots on rows that are then dropped, emitting fewer than the cap's
            # worth of tradeable ideas.
            _before_cut = len(dir_sigs)
            dir_sigs = [
                s for s in dir_sigs
                if (s.get("composite_score") or 0) >= SINGLE_LEG_MIN_SCORE
                and s.get("grade") not in single_leg_excluded_grades(s)
            ]
            if bucket_d is not None:
                bucket_d["score_cut"] += _before_cut - len(dir_sigs)

            if dir_sigs:
                # CURRENTLY INERT: _DIRECTIONAL has 4 entries x 2 windows = 8 ==
                # SINGLE_LEG_MAX_PER_SYMBOL, so the slice below can never
                # truncate and this sort cannot change the result. Kept because the
                # cap is what makes it load-bearing: the moment _DIRECTIONAL grows
                # or the cap is lowered, an unsorted concatenation of two
                # separately-sorted windows would truncate to an ARBITRARY 8 rather
                # than the best 8. Sorting here keeps the cap meaning "the best".
                dir_sigs.sort(key=lambda x: (x.get("composite_score") or 0), reverse=True)
                _capped = dir_sigs[:SINGLE_LEG_MAX_PER_SYMBOL]
                if bucket_d is not None:
                    # Counted even though the cap is CURRENTLY INERT (see above):
                    # a zero here is the evidence for that claim, and the moment
                    # _DIRECTIONAL grows it stops being zero without anyone
                    # having to remember to start counting.
                    bucket_d["capped"] += len(dir_sigs) - len(_capped)
                results["signals_directional"].extend(_capped)
        except Exception:  # noqa: BLE001
            # Single-leg directional is additive -- never let it break the
            # credit-spread scan. log.exception (not warning): this try spans two
            # lazy imports and four call sites, so it also catches ImportError --
            # without a traceback a typo'd module name would degrade to a bare
            # per-symbol warning forever. Matches gex_collector.py's
            # degrade-and-continue convention; keeps the swallow, keeps the frame.
            log.exception(f"  single-leg directional build for {symbol} failed")
            # ⚠ The trace is in the log, but the FUNNEL is what the page reads:
            # without this flag a crashed build renders as a bucket of zeroes,
            # indistinguishable from a chain that honestly offered nothing.
            if bucket_d is not None:
                bucket_d["build_failed"] = True

        # --- Structures other than credit spreads (own lists, own scorer) ---
        # Debit spreads, straddles and strangles, butterflies and condors, and
        # ratio backspreads on both
        # windows; calendars and diagonals on SWING alone, their back month read
        # from the +20..+45 chain this scan already fetched for IV analysis - so
        # the pass costs no Schwab call. Built by the Strategy Finder's builders
        # and scored by its scorer (structure_scan), which is why a row here is
        # the same row, with the same score, as on the Finder.
        #
        # Additive, like the single-leg pass above: it must never break the
        # credit scan. ONE try per window, so a crash in one leaves the other
        # standing, and the lazy imports sit inside it for the reason given
        # there. A window with no chain is skipped - the spread bucket's
        # ``chain`` already says so.
        if STRUCTURES_CFG["enabled"]:
            _earn = earnings_by_symbol.get(symbol)
            _band = (STRUCTURES_CFG["short_delta_min"], MAX_ENTRY_SHORT_DELTA)
            for _fkey, _rkey, _chain, _back, _lo, _hi, _back_hi, _wtype in (
                ("STRUCT_0DTE", "structures_0dte", data.get("chain_0"), None,
                 zerodte_min_dte, zerodte_max_dte, None, "0-DTE"),
                ("STRUCT_SWING", "structures_swing", data.get("chain_s"),
                 data.get("chain_iv"), swing_min_dte, swing_max_dte,
                 (iv_to - today).days, "SWING"),
            ):
                bucket_x = _bucket(symbol, _fkey)
                if not _chain or _chain.get("status") == "FAILED":
                    continue
                try:
                    import structure_scan as _sx
                    import strategy_scanner as _ssn
                    import strategy_scoring as _ssc

                    _atm = decimal_atm_iv(daily_em, price, iv_data)
                    _view = _ssc.infer_market_view(tech or {}, iv_data or {})

                    def _spans(sig, _t=_wtype, _e=_earn, _ssn=_ssn):
                        # The same two questions screen_spreads asks, on the
                        # candidate's own DTE and its LAST expiry: a calendar's
                        # back month can span a report its front leg does not.
                        return (bool(_e) and earnings_gate_applies(_t, sig.get("dte"))
                                and check_earnings_conflict(
                                    _e, _ssn.latest_expiration(sig)))

                    _cands = _sx.build_window(
                        _chain, symbol, price, _atm, _lo, _hi,
                        families=STRUCTURES_CFG["families"], short_band=_band,
                        back_chain=_back, back_dte_max=_back_hi,
                        max_debit_frac=STRUCTURES_CFG["backspread_max_debit_frac"])
                    results[_rkey].extend(_sx.select(
                        _cands, view=_view, atm_iv=_atm, daily_em=daily_em,
                        dte_min=_lo, iv_rank=iv_data.get("iv_rank"),
                        floor=MIN_IV_RANK.get(_wtype),
                        ceiling=MAX_IV_RANK.get(_wtype),
                        spans_earnings=_spans, earnings_date=_earn,
                        keep_long_through_earnings=(
                            STRUCTURES_CFG["earnings_long_premium"] == "flag"),
                        min_score=STRUCTURES_CFG["min_score"],
                        excluded_grades=tuple(STRUCTURES_CFG["excluded_grades"]),
                        max_per_family=STRUCTURES_CFG["max_per_family"],
                        bucket=bucket_x))
                except Exception:  # noqa: BLE001
                    # log.exception, and the flag: without it a crashed build is
                    # a bucket of zeroes, the same as a chain that offered
                    # nothing. ⚠ As with the single-leg bucket, a crash can land
                    # between two counters, so the partition is void when set.
                    log.exception(f"  structures pass ({_wtype}) for {symbol} failed")
                    if bucket_x is not None:
                        bucket_x["build_failed"] = True

    # --- Directional pass (regime-gated) ---
    # Evaluate the regime ONCE — both the directional pass and the late
    # sentiment/trend filter below share this result. A single read avoids a
    # mid-scan race where sentiment_bridge.json could be rewritten between
    # two evaluate_regime calls and silently produce inconsistent gating.
    _regime_tech_map = {
        sym: (info.get("technicals") or {})
        for sym, info in results["symbols"].items()
    }
    sentiment_regime = evaluate_regime(technicals_by_symbol=_regime_tech_map)
    results["sentiment_regime"] = sentiment_regime

    if sentiment_regime.get("active"):
        now_ct = datetime.now(TZ)
        for symbol in symbols:
            data = per_sym.get(symbol)
            if data is None:
                continue
            iv_data = results["iv_data"].get(symbol, {})
            daily_move = (iv_data.get("expected_moves") or {}).get("daily")
            daily_em = (daily_move.get("move_dollars", 0)
                        if isinstance(daily_move, dict) else (daily_move or 0))
            spot = data["price"]

            per_sym_regime = (sentiment_regime.get("per_symbol", {}).get(symbol)
                              or {"allow_ccs": sentiment_regime["allow_ccs"],
                                  "allow_pcs": sentiment_regime["allow_pcs"]})

            # BULLISH (allow_ccs=False) -> produce directional PCS
            # BEARISH (allow_pcs=False) -> produce directional CCS
            if not per_sym_regime.get("allow_ccs", True):
                directional_side = "PCS"
            elif not per_sym_regime.get("allow_pcs", True):
                directional_side = "CCS"
            else:
                continue  # neither side blocked -> no directional bet

            put_d_min, put_d_max = DIRECTIONAL_DELTA_RANGE["PCS"]
            call_d_min, call_d_max = DIRECTIONAL_DELTA_RANGE["CCS"]
            # Mask the opposite side: zero-width band, plus screen_spreads uses
            # inclusive bounds and no real contract has delta exactly == 0, so
            # this guarantees the masked side produces nothing.
            if directional_side == "PCS":
                call_d_min = call_d_max = 0.0
            else:
                put_d_min = put_d_max = 0.0

            # 0-DTE bucket
            chain_0 = data.get("chain_0")
            # Guard against pre-existing screen_spreads bug on empty chains (see follow-up task)
            if chain_0 and chain_0.get("status") != "FAILED" and (
                chain_0.get("putExpDateMap") or chain_0.get("callExpDateMap")
            ):
                dir_sigs_0 = screen_spreads(
                    chain_0, symbol, zerodte_min_dte, zerodte_max_dte,
                    put_d_min, put_d_max, call_d_min, call_d_max,
                    DIRECTIONAL_MIN_CREDIT_PCT, "0-DTE",
                    spot=spot, daily_expected_move=daily_em,
                    account_size=account_size,
                    max_risk_pct=DIRECTIONAL_MAX_RISK_PCT,
                    earnings_date=earnings_by_symbol.get(symbol),
                    now_ct=now_ct, mode="DIRECTIONAL",
                )
                dir_sigs_0 = [s for s in dir_sigs_0 if s["type"] == directional_side]
                dir_sigs_0 = dir_sigs_0[:DIRECTIONAL_MAX_PER_SYMBOL_BUCKET]
                results["signals_0dte"].extend(dir_sigs_0)
                # ⚠ No `funnel=` on that screen_spreads call: this pass runs its
                # OWN delta band, so folding its strike counts into the bucket's
                # `strikes` would leave neither pass readable.
                _b = _bucket(symbol, "0DTE")
                if _b is not None:
                    _b["spreads"]["regime_pass_added"] += len(dir_sigs_0)

            # SWING bucket
            chain_s = data.get("chain_s")
            # Guard against pre-existing screen_spreads bug on empty chains (see follow-up task)
            if chain_s and chain_s.get("status") != "FAILED" and (
                chain_s.get("putExpDateMap") or chain_s.get("callExpDateMap")
            ):
                dir_sigs_s = screen_spreads(
                    chain_s, symbol, swing_min_dte, swing_max_dte,
                    put_d_min, put_d_max, call_d_min, call_d_max,
                    DIRECTIONAL_MIN_CREDIT_PCT, "SWING",
                    spot=spot, daily_expected_move=daily_em,
                    account_size=account_size,
                    max_risk_pct=DIRECTIONAL_MAX_RISK_PCT,
                    earnings_date=earnings_by_symbol.get(symbol),
                    now_ct=now_ct, mode="DIRECTIONAL",
                )
                dir_sigs_s = [s for s in dir_sigs_s if s["type"] == directional_side]
                dir_sigs_s = dir_sigs_s[:DIRECTIONAL_MAX_PER_SYMBOL_BUCKET]
                results["signals_swing"].extend(dir_sigs_s)
                _b = _bucket(symbol, "SWING")
                if _b is not None:
                    _b["spreads"]["regime_pass_added"] += len(dir_sigs_s)

    # Sentiment/trend regime filter — drop signals on the structurally-doomed
    # side based on the SentimentDashboard bridge + per-symbol technical trend.
    # Reuses `sentiment_regime` evaluated once above.
    if sentiment_regime.get("active"):
        log.info(f"Sentiment regime: {sentiment_regime.get('reason')}")
        for _key, _name in (("signals_0dte", "0DTE"), ("signals_swing", "SWING")):
            _before = _by_symbol(results[_key])
            results[_key] = filter_signals(results[_key], sentiment_regime)
            _count_removed(_name, "regime_filter",
                           _before, _by_symbol(results[_key]))

    #############################################
    # COMPOSITE SCORING
    #############################################

    # Build technicals map for scoring
    tech_map = {}
    for sym, info in results["symbols"].items():
        tech_map[sym] = info.get("technicals") or {}

    # Score PCS and CCS signals (non-IC)
    spreads_0 = [s for s in results["signals_0dte"] if s["type"] != "IC"]
    spreads_s = [s for s in results["signals_swing"] if s["type"] != "IC"]

    score_all_signals(spreads_0, results["iv_data"], tech_map)
    score_all_signals(spreads_s, results["iv_data"], tech_map)

    # Score Iron Condors using leg scores + delta bonus. If a leg is also one
    # of the top-3 flat PCS/CCS signals, score_all_signals already stamped
    # composite_score onto the dict — reuse it instead of re-running the full
    # 9-factor normalization. Legs that exist only as IC components fall back
    # to the original calc_composite_score path so per-signal behavior is
    # unchanged (peer-percentile theta is not appropriate for lone legs).
    for sig_list in [results["signals_0dte"], results["signals_swing"]]:
        for s in sig_list:
            if s["type"] == "IC":
                pcs_leg = s.get("_pcs_signal")
                ccs_leg = s.get("_ccs_signal")
                iv_for_sym = results["iv_data"].get(s["symbol"], {})
                tech_for_sym = tech_map.get(s["symbol"], {})

                def _leg_score(leg):
                    if leg is None:
                        return None
                    cached = leg.get("composite_score")
                    if cached is not None:
                        return {"composite_score": cached}
                    return calc_composite_score(
                        leg, iv_data=iv_for_sym, technicals=tech_for_sym)

                pcs_sc = _leg_score(pcs_leg)
                ccs_sc = _leg_score(ccs_leg)
                ic_score = score_iron_condor(pcs_sc, ccs_sc, s.get("short_delta"))
                s["composite_score"] = ic_score["composite_score"]
                s["grade"] = ic_score["grade"]
                s["factor_scores"] = {
                    "pcs_leg": ic_score.get("pcs_score", 0),
                    "ccs_leg": ic_score.get("ccs_score", 0),
                    "delta_bonus": ic_score.get("delta_bonus", 0),
                }
                # Clean up internal refs
                s.pop("_pcs_signal", None)
                s.pop("_ccs_signal", None)

    # IV Rank hard floor — reject signals where IV is historically cheap.
    #
    # The old one-liner was `(… .get("iv_rank") or 0) >= min_rank`, which refused
    # an UNKNOWN rank and a CHEAP one through the same expression and said
    # neither out loud. ⚠ 2026-09-15 operator decision: an unknown rank is STILL
    # refused — nothing here may sell premium against a volatility reading it
    # does not have — but it is now a named refusal, because "we have no history
    # for this name" and "this name is cheap today" are different facts and only
    # one of them is about today's market.
    #
    # ⚠ The row set is IDENTICAL, and staying identical is the whole constraint:
    # `not (rank >= min_rank)` rather than `rank < min_rank` so a NaN rank still
    # DROPS, exactly as `(nan or 0) >= min_rank` did. The naive spelling would
    # have kept it (every comparison against a NaN is False) — the pins-the-bound
    # trap running the other way. `TestNoIvHistoryIsANamedRefusal` proves the
    # equivalence against the old expression written out literally.
    for trade_type, sig_list_key, bucket_name in [
            ("0-DTE", "signals_0dte", "0DTE"), ("SWING", "signals_swing", "SWING")]:
        min_rank = MIN_IV_RANK.get(trade_type, 0)
        if min_rank > 0:
            original_count = len(results[sig_list_key])
            kept = []
            for s in results[sig_list_key]:
                rank = results["iv_data"].get(s["symbol"], {}).get("iv_rank")
                if rank is None:
                    _b = _bucket(s["symbol"], bucket_name)
                    if _b is not None:
                        _b["spreads"]["no_iv_history"] += 1
                elif not (rank >= min_rank):
                    _b = _bucket(s["symbol"], bucket_name)
                    if _b is not None:
                        _b["spreads"]["below_iv_floor"] += 1
                else:
                    kept.append(s)
            results[sig_list_key] = kept
            filtered = original_count - len(results[sig_list_key])
            if filtered:
                log.info(f"  [{trade_type}] IV Rank floor: {filtered} signals removed (IV Rank < {min_rank})")

    # Dealer-gamma regime gate (index premium only; directional pass exempt)
    for key, bucket_name in (("signals_0dte", "0DTE"), ("signals_swing", "SWING")):
        before = len(results[key])
        before_by_sym = _by_symbol(results[key])
        results[key] = apply_gex_gate(results[key], gex_context)
        _count_removed(bucket_name, "gamma_gate", before_by_sym,
                       _by_symbol(results[key]))
        dropped = before - len(results[key])
        if dropped:
            log.info(f"  GEX-regime gate: {dropped} index signals removed ({key})")

    # Regular-hours gate - LAST, so the funnel's earlier counters still say what
    # the scan found and ``outside_rth`` says only that the session was closed.
    if not _signals_session_open(_signal_clock()):
        held = 0
        for key, bucket_name in (("signals_0dte", "0DTE"),
                                 ("signals_swing", "SWING")):
            before_by_sym = _by_symbol(results[key])
            held += len(results[key])
            results[key] = []
            _count_removed(bucket_name, "outside_rth", before_by_sym, {})
        # The DIRECTIONAL and structure buckets keep their counters flat (no
        # ``spreads``), so their share is counted here rather than through
        # ``_count_removed``.
        for key, bucket_name in FLAT_FUNNEL_LISTS:
            for sym, n in _by_symbol(results[key]).items():
                entry = funnel.get(sym)
                if entry is not None:
                    entry["buckets"][bucket_name]["outside_rth"] += n
            held += len(results[key])
            results[key] = []
        results["warnings"].append(OUTSIDE_RTH_WARNING)
        log.info(f"  Outside regular hours: {held} signals held")

    # Re-sort all signals by composite score
    results["signals_0dte"].sort(key=lambda x: (x.get("composite_score", 0), x.get("rr_pct", 0)), reverse=True)
    results["signals_swing"].sort(key=lambda x: (x.get("composite_score", 0), x.get("rr_pct", 0)), reverse=True)
    results["signals_directional"].sort(
        key=lambda x: (x.get("composite_score") or 0), reverse=True)
    for key in ("structures_0dte", "structures_swing"):
        results[key].sort(key=lambda x: (x.get("composite_score") or 0),
                          reverse=True)

    # The funnel's terminal number, read straight off the finished lists rather
    # than accumulated — every gate above has run, so this is the count the page
    # renders beside the reasons. ASSIGNED, not added to: it is what SURVIVED,
    # not another thing that happened.
    if collect_funnel:
        for key, bucket_name in (("signals_0dte", "0DTE"),
                                 ("signals_swing", "SWING")) + FLAT_FUNNEL_LISTS:
            counts = _by_symbol(results[key])
            for sym, entry in funnel.items():
                b = entry["buckets"][bucket_name]
                target = b if bucket_name in _FLAT_FUNNEL_BUCKETS else b["spreads"]
                target["emitted"] = counts.get(sym, 0)

    # Add position sizing to all signals
    for sig_list in [results["signals_0dte"], results["signals_swing"]]:
        for s in sig_list:
            ml = s.get("max_loss", 0)
            s["max_contracts"] = calculate_position_size(ml, account_size, max_risk_pct)

    # Inject expected P&L + profit-target sizing on 0-DTE signals only
    for s in results["signals_0dte"]:
        cr = s.get("credit", 0)
        ml = s.get("max_loss", 0)
        pop = s.get("pop_pct", 0)
        s["contracts_for_target"] = calc_contracts_for_target(cr)
        s["expected_pnl_10"] = calc_expected_pnl(cr, ml, pop, CONTRACT_DEFAULT)
        s["expected_pnl_target"] = calc_expected_pnl(cr, ml, pop, s["contracts_for_target"])
        s["max_profit_target"] = round(cr * s["contracts_for_target"] * 100, 2)

    # Surface each symbol's IV block onto its signals so the GUI can show it (it
    # lives in results["iv_data"], not on the signal dicts). Covers the
    # DIRECTIONAL pass too, not just the credit spreads. Unconditional — hoisted OUT
    # of the signal_recorder try below so an import failure there can't strip the
    # columns.
    #
    # Two DIFFERENT fallbacks, deliberately:
    #   * iv_rank keeps `or 0` — the historically-cheap sentinel, matching the
    #     recorder's own prior default. Other code depends on it; don't change it.
    #   * current_iv / iv_low_52w / iv_high_52w / expected_moves fall back to
    #     None. These feed the webgui Trade detail panel's 52-week IV range
    #     marker and Expected Move card, which distinguish "not measured" from
    #     "measured as zero" — a fabricated 0 IV would render as a real reading.
    #     expected_moves is a nested {daily, weekly, monthly} dict whose values
    #     may themselves be None; the reference is copied as-is (the panel
    #     already handles that shape) and every value is a plain float/int, so
    #     the signal stays JSON-serializable for the Redis cache envelope.
    for key in ("signals_0dte", "signals_swing", "signals_directional",
                "structures_0dte", "structures_swing"):
        for s in results[key]:
            iv_for_sym = results["iv_data"].get(s.get("symbol")) or {}
            s["iv_rank"] = iv_for_sym.get("iv_rank") or 0
            s["current_iv"] = iv_for_sym.get("current_iv")
            s["iv_low_52w"] = iv_for_sym.get("iv_low_52w")
            s["iv_high_52w"] = iv_for_sym.get("iv_high_52w")
            s["expected_moves"] = iv_for_sym.get("expected_moves")

    # Persist signals to the signal-tracking DB (score >= 50 dedup)
    try:
        import signal_recorder
        signal_recorder.record_signals(results["signals_0dte"], "0DTE")
        signal_recorder.record_signals(results["signals_swing"], "SWING")
    except Exception as e:
        log.error(f"signal_recorder failed: {e}")

    # Record the structures that are NOT credit spreads, and the Directional
    # tab's single legs, as TRACKED rows: measured to an outcome, never traded.
    # Its own call and its own try - the credit record above is what the paper
    # Account enters from, and nothing here may cost it. ``record_tracked``
    # files them under signal_db.TRACKED_TYPES, which that Account refuses and
    # every credit-spread reader of the store excludes. A Directional row goes
    # to the window its DTE falls in (the same split the two tabs make).
    try:
        import signal_recorder
        _dir = results["signals_directional"]
        _dir_0 = [s for s in _dir if (s.get("dte") or 0) <= zerodte_max_dte]
        _dir_s = [s for s in _dir if (s.get("dte") or 0) > zerodte_max_dte]
        # ONE call for both windows: the caps are shared between them, and two
        # calls would hand every free slot to whichever window was recorded
        # first.
        signal_recorder.record_tracked_scan({
            "0DTE_STRUCT": results["structures_0dte"] + _dir_0,
            "SWING_STRUCT": results["structures_swing"] + _dir_s})
    except Exception as e:
        log.error(f"signal_recorder (tracked structures) failed: {e}")

    # Daily potential-trade journal (futures-options strategy): fires once per
    # day inside the ~13:00 CT entry window, no-op otherwise. Self-gating and
    # idempotent, so it is safe under both orchestrators (CLI scanner.py and the
    # FastAPI scanner_task that calls this). Never let it break the scan.
    try:
        import daily_trade_log
        daily_trade_log.capture_if_due(now)
    except Exception as e:
        log.error(f"daily_trade_log.capture_if_due failed (non-fatal): {e}")

    return results
