"""Portfolio compute module — NiceGUI-free engine-call layer for ``portfolio_svc``.

The service-side orchestration the legacy desktop ``portfolio_analyzer.py``
performed across its build worker + streamed Tk redraws: pull positions and price
history through the proxy, classify into sectors, run the three sector comparisons
(``build_portfolio``), compute the slow per-symbol baselines, score the live
scorecard (``evaluate_portfolio`` + ``suggest``), and **format** the whole thing
into display-ready rows via that app's ``view_model``. Formatting lives here (Tier
2) so the GUI tier stays a thin renderer with no engine imports.

This module must NOT import ``nicegui`` or anything from ``webgui/``. It depends
only on the shared ``services._proxy`` accessor and the copied
``portfolio-analyzer/src`` engines.

**Isolated engine imports.** ``portfolio-analyzer`` exposes its engines as a
top-level ``src`` package (so does ``trade-analyzer`` — the two collide if both
are on ``sys.path`` in one process). Because ``portfolio_svc`` runs in its own
process, pinning ``src`` here cannot clash with the other domains' engines (the
same isolation ``sentiment_svc``/``trade_svc`` rely on). Run the service test
suites **per folder**, never all of ``services`` at once.

Every engine-call function is defensive (degrades to an empty/error result rather
than raising), so one bad position or proxy hiccup can never crash the service.
"""
import datetime
import logging
import sys
from datetime import datetime as _dt, timezone
from zoneinfo import ZoneInfo

from repo_paths import PORTFOLIO_ANALYZER
from services import _proxy
from services._parallel import parallel_map
from services.portfolio_svc import prior_closes
from shared import live_orders_config
from shared import market_calendar
from shared import portfolio_config
from shared.positions import merge_positions

# ── isolated engine imports (separate process — no cross-app name collision) ──
if str(PORTFOLIO_ANALYZER) not in sys.path:
    sys.path.insert(0, str(PORTFOLIO_ANALYZER))

from src.benchmark import load_benchmark_weights  # noqa: E402
from src.data import PortfolioData  # noqa: E402
from src.day_pl import correct_option_day_pl  # noqa: E402
from src.lots import open_lots  # noqa: E402
from src.entries import weighted_avg_entry  # noqa: E402
from src.evaluation import compute_baseline, evaluate_portfolio  # noqa: E402
from src.live import (  # noqa: E402, F401  (re-exported for the scheduler's two stream workers)
    apply_option_tick, apply_tick, option_stream_symbols, stream_symbols)
from src.portfolio import build_portfolio  # noqa: E402
from src.suggestions import suggest  # noqa: E402
from src.sync import sync_trades  # noqa: E402
from src.thresholds import Thresholds, load_thresholds  # noqa: E402
from src.trade_store import ENTRIES_PATH, load_store, save_store  # noqa: E402
from src.view_model import (  # noqa: E402
    format_account_groups, format_holdings_rows, format_performance_rows,
    format_sector_rows)

_log = logging.getLogger("portfolio_svc.compute")
_CT = ZoneInfo("America/Chicago")
_TODAY = object()   # fetch_accounts' default: the Central date, on a trading day

# Settings file for the suggestion thresholds (mirrors the desktop app's path).
_SETTINGS_PATH = PORTFOLIO_ANALYZER / "data" / "eval_settings.json"


def _now_iso():
    return _dt.now(timezone.utc).isoformat()


def make_data():
    """A fresh proxy-backed ``PortfolioData`` (owns the SSE stream consumer)."""
    return PortfolioData()


def proxy_up() -> bool:
    """True when the schwab-proxy is reachable + healthy; never raises."""
    try:
        return bool(_proxy.health().get("up"))
    except Exception:  # noqa: BLE001
        return False


def load_benchmark() -> dict:
    """S&P benchmark sector weights for comparison #2; ``{}`` on any failure."""
    try:
        return load_benchmark_weights()
    except Exception:  # noqa: BLE001 — a missing benchmark just skips comparison #2.
        return {}


def load_trades(data, *, path=ENTRIES_PATH, today=None) -> list:
    """Load the trade store and run the daily incremental proxy sync.

    Mirrors the desktop launch flow (``load_store`` → ``sync_trades`` → persist).
    Defensive end-to-end: a corrupt store reads as empty; a proxy/sync failure
    leaves the existing trades intact. ``today`` is injectable for tests.
    """
    try:
        store = load_store(path)
    except Exception:  # noqa: BLE001
        return []
    today = today or datetime.date.today().isoformat()
    try:
        before = (store.get("last_sync"), len(store.get("trades", [])))
        store = sync_trades(data, store, today=today)
        if (store.get("last_sync"), len(store.get("trades", []))) != before:
            save_store(path, store)
    except Exception:  # noqa: BLE001 — sync failure must not lose the local store.
        pass
    return store.get("trades", [])


def account_label(account_number, index) -> str:
    """The name an account is shown under: the operator's alias for it.

    The aliases are the ones already kept for live orders
    (``config/local/live_orders.toml`` ``[[accounts]]``, ``last4`` + ``alias``),
    so an account is called the same thing on every page. An account with no
    alias is ``Account 1``, ``Account 2``... in Schwab's own order. ⚠ Never the
    digits: the label goes into ``cache:portfolio:positions``, and ``cache:*``
    is publicly readable.
    """
    last4 = str(account_number or "")[-4:]
    if last4:
        try:
            for a in live_orders_config.accounts():
                if a.get("last4") == last4:
                    return a["alias"]
        except Exception:  # noqa: BLE001 - a bad config names nothing; the fallback stands
            pass
    return f"Account {index + 1}"


def _now_ct():
    """Now, Central and aware (one seam for the tests)."""
    return _dt.now(_CT)


def _session_day(now=None) -> str | None:
    """Today's Central date (ISO) when it is a trading day, else ``None``:
    the day whose fills the option legs' day P/L is rebuilt from."""
    today = (now or _now_ct()).date()
    return today.isoformat() if market_calendar.is_trading_day(today) else None


def _today_ct(now=None) -> str:
    return (now or _now_ct()).date().isoformat()


def fetch_accounts(data, day=_TODAY, today=None, now=None) -> list:
    """``[{"label", "positions", "cash"}]``, one per linked account; raises on
    a total failure. The account number is turned into its label here and
    dropped. ``cash`` is ``None`` when the proxy sent none. Schwab's order,
    except that an account ``config/portfolio.toml [holdings] last`` names
    (shipped: an IRA) comes after the others.

    Each account's fills of the last ``[holdings] lots_lookback_days``
    (through ``today``, the Central date) are read with its positions. Each
    option leg then carries its open ``lots`` (``src/lots.py``), so a leg two
    spreads share is split between them by when each part was opened. On a
    trading day (``day``, an ISO date; ``None`` turns it off) each option
    leg's day P/L is also rebuilt from the day's fills and yesterday's close
    (:func:`_rebuild_day_pl`) rather than taken from Schwab; ``now`` (CT-aware,
    default the clock) says which prior closes it may use
    (``prior_closes.resolve``)."""
    now = now or _now_ct()
    if day is _TODAY:
        day = _session_day(now)
    today = today or _today_ct(now)
    start = (datetime.date.fromisoformat(today) - datetime.timedelta(
        days=portfolio_config.holdings_lots_lookback_days())).isoformat()
    raw = data.get_account_positions(fills_on=today, fills_from=start)
    out = []
    for i, acct in enumerate(raw):
        out.append({"label": account_label(acct.get("account_number"), i),
                    "positions": list(acct.get("positions") or []),
                    "cash": acct.get("cash")})
    fills = [acct.get("fills") for acct in raw]
    if day:
        _rebuild_day_pl(data, out, fills, day, now)
    _attach_lots(out, fills, today)
    out = portfolio_config.order_accounts(out)
    _fill_names(data, [p for a in out for p in a["positions"]])
    return out


def _rebuild_day_pl(data, accounts, fills, day, now) -> None:
    """Each account's option legs with their day P/L rebuilt
    (``src/day_pl.py``): Schwab's ``currentDayProfitLoss`` was +$1,671 on a
    leg that moved +$180 (2026-12-02). ``fills[i]`` is account ``i``'s fills
    of ``day`` (``None``: unknown, so its figures stay Schwab's). Yesterday's
    closes come from ONE quotes call, through ``prior_closes.resolve``: after
    the close Schwab's ``closePrice`` becomes today's close, so the closes
    remembered during the session are used then. A leg held overnight with no
    usable close keeps Schwab's figure."""
    symbols = {p.get("symbol") for acct, f in zip(accounts, fills) if f is not None
               for p in acct["positions"] if p.get("asset_type") == "OPTION"}
    if not symbols:
        return
    try:
        closes = data.get_option_closes(symbols)
    except Exception as exc:  # noqa: BLE001 - no closes: held legs keep Schwab's figure
        _log.warning("option closes unavailable, day P/L partly Schwab's: %s", exc)
        closes = {}
    closes = prior_closes.resolve(closes, day, now)
    for acct, f in zip(accounts, fills):
        acct["positions"] = [
            {**p, "prev_close": closes[p.get("symbol")]}
            if p.get("asset_type") == "OPTION" and p.get("symbol") in closes else p
            for p in correct_option_day_pl(acct["positions"], f, closes, day)]


def _attach_lots(accounts, fills, today) -> None:
    """Each option leg with its open ``lots`` (``src/lots.py``) when the
    account's fills rebuild its quantity exactly; otherwise none, and a leg
    two spreads share is split by contract count. ``fills[i]`` is account
    ``i``'s fills (``None``: unknown)."""
    for acct, f in zip(accounts, fills):
        if not f:
            continue
        by_symbol: dict = {}
        for fill in f:
            if fill.get("asset_type") == "OPTION":
                by_symbol.setdefault(fill.get("symbol"), []).append(fill)
        positions = []
        for p in acct["positions"]:
            lots = (open_lots(by_symbol.get(p.get("symbol")), p.get("quantity"), today)
                    if p.get("asset_type") == "OPTION" else None)
            positions.append({**p, "lots": lots} if lots else p)
        acct["positions"] = positions


# A stock's name does not change: each one is asked for once per process.
_NAMES: dict = {}


def _fill_names(data, positions) -> None:
    """Give each position with no ``description`` from Schwab a name from the
    instrument search, in ONE call for the symbols not already named this
    process. Options are left alone (their row's name is built from the
    underlying and the strategy). A failed lookup leaves the name empty, which
    the page shows as a dash, and is asked again on the next build."""
    missing = [p for p in positions
               if not p.get("description") and p.get("asset_type") != "OPTION"]
    if not missing:
        return
    unknown = sorted({p.get("symbol") for p in missing
                      if p.get("symbol") and p.get("symbol") not in _NAMES})
    if unknown and hasattr(data, "get_names"):
        try:
            _NAMES.update(data.get_names(unknown))
        except Exception:  # noqa: BLE001 - a name is a label; the positions stand without it
            pass
    for p in missing:           # the data client's own fresh dicts
        if _NAMES.get(p.get("symbol")):
            p["description"] = _NAMES[p.get("symbol")]


def build_raw_model(data, trades, *, benchmark=None, classify=None):
    """Build the raw ``{holdings, sectors, accounts}`` portfolio model defensively.

    Each account's positions are fetched on their own (``accounts``, the
    Holdings tab's sections) and folded into the whole book with the proxy's
    own rule (``shared.positions.merge_positions``) for everything keyed by
    symbol: the sector breakdown, the baselines and the scorecard. If the
    per-account fetch fails the build falls back to the proxy's merged
    ``/positions`` and the model has no ``accounts`` (the page then shows one
    "All accounts" section) - with a note in ``errors``.

    Returns ``(model, errors)``. ``classify`` is injectable (tests pass a fake
    classifier to stay offline; production uses the real lazy classifier).
    """
    if benchmark is None:
        benchmark = load_benchmark()
    errors = []
    accounts = None
    try:
        accounts = fetch_accounts(data)
    except Exception as exc:  # noqa: BLE001 - fall back to the merged book below
        errors.append(f"Positions by account unavailable: {exc}")
    try:
        kwargs = {"benchmark": benchmark}
        if classify is not None:
            kwargs["classify"] = classify
        if accounts is not None:
            kwargs["positions"] = merge_positions(
                [p for a in accounts for p in a["positions"]])
        model = build_portfolio(data, trades, **kwargs)
        if accounts is not None:
            model["accounts"] = accounts
        return model, errors
    except Exception as exc:  # noqa: BLE001 — surface, never crash the service.
        return ({"holdings": [], "sectors": []},
                errors + [f"Failed to build portfolio: {exc}"])


def baseline_signature(model, trades, day=None):
    """A comparable signature of the inputs that determine the baselines.

    Baselines (the slow per-symbol history pass) only need recomputing when the
    set of EQUITY holdings (symbol + sector ETF), the cost-weighted entries, or
    the calendar day changes — NOT on every periodic rebuild. ``rebuild`` reuses
    the cached baselines when this is unchanged, eliminating the ~2N+1 serial
    history fetches the periodic rebuild used to make unconditionally. The day is
    included so history-derived baselines still refresh at least daily even when
    holdings are static. Defensive — malformed inputs degrade to a best-effort
    signature rather than raising."""
    if day is None:
        day = datetime.date.today().isoformat()
    try:
        holdings = tuple(sorted(
            (h.get("symbol"), h.get("sector_etf"))
            for h in (model.get("holdings") or [])
            if h.get("asset_type") == "EQUITY" and h.get("symbol")
        ))
    except Exception:  # noqa: BLE001
        holdings = ()
    try:
        entries = weighted_avg_entry(trades or [])
        entry_sig = tuple(sorted(
            (sym, round(float(e.get("avg_price") or 0.0), 4),
             e.get("entry_date"), round(float(e.get("total_quantity") or 0.0), 4))
            for sym, e in entries.items()
        ))
    except Exception:  # noqa: BLE001
        entry_sig = ()
    return (day, holdings, entry_sig)


def compute_baselines(data, model, trades) -> dict:
    """SLOW per-EQUITY baseline pass (history-derived stats), defensively.

    Ports the desktop ``_compute_baselines``: fetch daily history for each
    symbol + its sector ETF (SPY once), look up the trade-store entry, and run
    ``compute_baseline``. Per-symbol failures degrade to a missing baseline
    rather than failing the lot. The per-symbol fetches (each ~2 proxy calls) run
    concurrently — they are independent and I/O-bound — so a portfolio of N
    equities no longer serializes ~2N round-trips.
    """
    try:
        entries = weighted_avg_entry(trades or [])
    except Exception:  # noqa: BLE001 — a bad store row must not kill the pass.
        entries = {}
    try:
        spy_df = data.get_daily_history("SPY")
    except Exception:  # noqa: BLE001 — proxy hiccup: spy_ret degrades to None.
        spy_df = None

    equities = [h for h in (model.get("holdings") or [])
                if h.get("asset_type") == "EQUITY" and h.get("symbol")]

    def _one(holding):
        """(symbol, baseline) for one equity, or None on any per-symbol failure."""
        symbol = holding.get("symbol")
        try:
            stock_df = data.get_daily_history(symbol)
            sector_etf = holding.get("sector_etf")
            sector_df = (data.get_daily_history(sector_etf)
                         if sector_etf else None)
            return (symbol, compute_baseline(
                holding, stock_df, sector_df, spy_df, entries.get(symbol)))
        except Exception:  # noqa: BLE001 — skip this symbol, keep the rest.
            return None

    return {sym: bl for sym, bl in
            (r for r in parallel_map(_one, equities) if r is not None)}


def _thresholds() -> Thresholds:
    """User-tuned suggestion thresholds (defaults if the file is absent)."""
    try:
        return load_thresholds(_SETTINGS_PATH)
    except Exception:  # noqa: BLE001
        return Thresholds()


def format_payload(model, baselines, *, proxy_up, streaming, errors,
                   thresholds=None) -> dict:
    """Format a raw model + baselines into the cache-ready display payload.

    Reuses the desktop's ``_refresh_performance`` logic: score every holding
    (``evaluate_portfolio``), run the advisory rules (``suggest``), and turn the
    model + cards into display rows via ``view_model``. Pure given its inputs.
    """
    thresholds = thresholds or _thresholds()
    holdings = model.get("holdings") or []
    cards = evaluate_portfolio(model, baselines or {})

    portfolio_value = sum(h.get("market_value") or 0 for h in holdings)
    avg_weight = 1.0 / len(holdings) if holdings else None
    etf_by_symbol = {h.get("symbol"): h.get("sector_etf") for h in holdings}

    suggestions: dict = {}
    for symbol, card in cards.items():
        ctx = {"portfolio_value": portfolio_value, "avg_weight": avg_weight,
               "sector_etf": etf_by_symbol.get(symbol), "top_sector": None}
        suggestions[symbol] = suggest(card, ctx, thresholds)

    return {
        "holdings_rows": format_holdings_rows(model),
        # The process clock is Central (repo_paths refuses any other), so this
        # is the session date a 0-DTE expiration is compared with.
        "account_groups": format_account_groups(
            model, today=datetime.date.today().isoformat()),
        "sector_rows": format_sector_rows(model),
        "performance_rows": format_performance_rows(cards, suggestions),
        "suggestions": suggestions,
        "proxy_up": bool(proxy_up),
        "streaming": bool(streaming),
        "errors": list(errors or []),
        "timestamp": _now_iso(),
    }
