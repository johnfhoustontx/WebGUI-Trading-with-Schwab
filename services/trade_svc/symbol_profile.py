"""The Symbol Snapshot's stored figures: the daily refresh and its cache views.

Once per trading day, before the open, ``refresh`` pulls each held symbol's
slow figures into ``symbol_profile_store`` and ``publish`` writes them to
Redis, one view per symbol plus the tile list. A board then opens from Redis
alone: no Schwab call, no SEC call.

Each outside read is a small module-level seam (``_fundamentals``,
``_financials``, ``_closes``, ``_short``, ``_eps``, ``_listing``) so the
refresh is tested without the proxy or the network. A figure a source did not
give is ``None``, never zero; Schwab's short-interest field is a 0.0 sentinel
for every symbol and is never read.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as dt
import logging
import time

from services import _degrade
from services._parallel import parallel_map
from services.trade_svc import symbol_profile_store as store
from shared import symbol_snapshot_config as cfg
from shared.numeric import finite

logger = logging.getLogger(__name__)

VIEW = "trade:symbol_profile"
TILES_VIEW = "trade:symbol_tiles"
MATRIX_KEY = "cache:options:matrix"

# Schwab's fundamental field -> the profile's name for it.
_SCHWAB_FIELDS = (
    ("marketCap", "market_cap"), ("peRatio", "pe"), ("epsTTM", "eps"),
    ("beta", "beta"), ("high52", "high52"), ("low52", "low52"),
    ("sharesOutstanding", "shares"), ("grossMarginTTM", "gross_margin"),
    ("operatingMarginTTM", "operating_margin"),
    ("netProfitMarginTTM", "net_margin"),
)
_POOL = 4
# Daily closes asked for: enough for the longest shipped period (252 sessions).
_HISTORY_YEARS = 2


def view_key(symbol) -> str:
    return f"cache:{VIEW}:{symbol}"


# ── pure builders ───────────────────────────────────────────────────────────

# A usable float, or None (a bool, a string, NaN and infinity are not).
_number = finite


def _kind(symbol, listing):
    if str(symbol).startswith("$"):
        return "index"
    if str(symbol).startswith("/"):
        return "future"
    return "stock" if listing else "fund"


def profile_fields(symbol, raw, short_pct, listing, eps) -> dict:
    """One symbol's profile row. ``raw`` is Schwab's ``fundamental`` dict,
    ``short_pct`` the percent of float short (never Schwab's own field),
    ``listing`` the listed-stocks classification, ``eps`` the last report's
    ``{"actual", "estimate"}`` with the record ``{"beats", "quarters"}``
    (:func:`eps_record`); any of them may be ``None``."""
    raw = raw if isinstance(raw, dict) else {}
    listing = listing if isinstance(listing, dict) else {}
    eps = eps if isinstance(eps, dict) else {}
    out = {"name": listing.get("name") or None,
           "kind": _kind(symbol, listing),
           "sector": listing.get("sector") or None,
           "industry": listing.get("industry") or None}
    for schwab_name, name in _SCHWAB_FIELDS:
        out[name] = _number(raw.get(schwab_name))
    out["short_pct_float"] = _number(short_pct)
    out["eps_actual"] = _number(eps.get("actual"))
    out["eps_estimate"] = _number(eps.get("estimate"))
    out["eps_beats"] = _count(eps.get("beats"))
    out["eps_quarters"] = _count(eps.get("quarters"))
    return out


def _count(value):
    """A whole count of zero or more, or None (a bool is not a count)."""
    return value if isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0 else None


def eps_record(rows, quarters) -> dict:
    """``{"actual", "estimate", "beats", "quarters"}`` from reported quarters,
    NEWEST FIRST, each ``(reported, estimated)``; ``None`` with no row.

    ``actual`` / ``estimate`` are the newest report's. The record counts only
    quarters that carry BOTH figures, among the newest ``quarters`` of them: a
    quarter with no estimate is not a miss. A beat is reported above estimate."""
    rows = list(rows or [])
    if not rows:
        return None
    both = [(_number(r), _number(e)) for r, e in rows]
    both = [(r, e) for r, e in both if r is not None and e is not None][:quarters]
    return {"actual": rows[0][0], "estimate": rows[0][1],
            "beats": sum(1 for r, e in both if r > e) if both else None,
            "quarters": len(both) or None}


def performance_rows(closes, periods) -> list:
    """Percent change of the last close over each of ``periods`` sessions;
    ``None`` where the history is shorter than the period or a price is not
    a usable positive number."""
    out = []
    for days in periods:
        pct = None
        if len(closes) > days:
            then, now = _number(closes[-1 - days]), _number(closes[-1])
            if then and now and then > 0:
                pct = (now / then - 1.0) * 100.0
        out.append({"days": days, "pct": pct})
    return out


# ── the held list ───────────────────────────────────────────────────────────

def held_symbols(bus) -> list:
    """The symbols the options service collects (its matrix rows, in order),
    less ``[scope] exclude``. Empty when the matrix is not published."""
    env = bus.cache_get(MATRIX_KEY)
    return cfg.held_from_matrix(env.payload if env is not None else None,
                                cfg.config()["scope"]["exclude"])


# ── outside reads (seams) ───────────────────────────────────────────────────

def _fundamentals(symbol):
    from services import _proxy
    return _proxy.schwab_client.get_fundamentals(symbol)


def _closes(symbol):
    from services.trade_svc import compute
    df = compute._price_history(symbol, "year", _HISTORY_YEARS, "daily", 1)
    return [] if df is None or "close" not in df else list(df["close"])


def _short(symbol, float_shares):
    """Percent of float short from the FINRA store ``compute`` already keeps
    current, or None."""
    from services.trade_svc import compute
    from src.analysis.fundamentals import Fundamentals
    return compute._enrich_short_interest(
        Fundamentals(), symbol, float_shares).short_int_to_float


def _eps_db():
    """The earnings-history store, or None under pytest when nothing pointed
    it at a store of the test's own."""
    from services.trade_svc import compute
    from services.trade_svc import earnings_history as eh
    path = compute._eps_history_db_path()
    if compute._under_pytest() and path == eh.DEFAULT_DB_PATH:
        return None
    return eh.init_db(path)


def _eps(symbol):
    """The last report and the record (:func:`eps_record`) from the
    earnings-history store, or None. Reads only; :func:`refresh_eps` fetches."""
    from services.trade_svc import earnings_history as eh
    conn = _eps_db()
    if conn is None:
        return None
    quarters = cfg.config()["earnings"]["record_quarters"]
    try:
        rows = eh._cursor(conn).execute(
            "SELECT reported_eps, estimated_eps FROM eps_surprises "
            "WHERE symbol = ? AND reported_eps IS NOT NULL "
            "ORDER BY fiscal_date_ending DESC LIMIT ?",
            (symbol, max(quarters * 2, 8))).fetchall()
    finally:
        conn.close()
    return eps_record([(r["reported_eps"], r["estimated_eps"]) for r in rows],
                      quarters)


def refresh_eps(symbols, *, sleep=time.sleep) -> int:
    """Ask Alpha Vantage for the earnings history of the stocks that are due,
    ONE AT A TIME, and return how many were asked for.

    This is the only thing that fills the store ``_eps`` reads (the Trade
    Analyzer's analyze did, until it was removed on 2026-12-28). At most
    ``[earnings] refresh_per_day`` calls a run with ``pause_sec`` between
    them: the vendor refuses more than 5 a minute, a refused call is still
    counted against the day, and ``earnings_history`` keeps its own daily
    budget under the vendor's so the earnings calendar always has its call.
    Never raises."""
    from services.trade_svc import earnings_history as eh
    conf = cfg.config()["earnings"]
    limit = conf["refresh_per_day"]
    # With no key every call is refused before it is sent: wait for none.
    if limit <= 0 or not eh.api_key():
        return 0
    asked = 0
    try:
        conn = _eps_db()
        if conn is None:
            return 0
        try:
            for symbol in symbols:
                if asked >= limit or eh.budget_left(conn) <= 0:
                    break
                if cfg.kind_by_name(symbol) or not eh.is_due(conn, symbol) \
                        or not _listing(symbol):
                    continue
                if asked:
                    sleep(conf["pause_sec"])
                eh.refresh(conn, symbol)
                asked += 1
        finally:
            conn.close()
    except Exception:
        _degrade.degraded("trade.symbol_eps_refresh")
    return asked


def _listing(symbol):
    from services.trade_svc import listed_stocks
    return listed_stocks.classification(symbol, top=1)


def _financials(symbol, years):
    from services.trade_svc import edgar_financials, edgar_fundamentals
    conn = edgar_fundamentals.init_db()
    try:
        return edgar_financials.fetch(conn, symbol, years)
    finally:
        conn.close()


# ── refresh ─────────────────────────────────────────────────────────────────

def _days_between(earlier, later):
    return (dt.date.fromisoformat(later) - dt.date.fromisoformat(earlier)).days


def _pull(symbol, periods):
    """Everything fetched for one symbol, off the store's thread."""
    listing = _listing(symbol)
    raw = None if symbol.startswith("$") else _fundamentals(symbol)
    float_shares = raw.get("marketCapFloat") if isinstance(raw, dict) else None
    short = _short(symbol, float_shares) if listing else None
    fields = profile_fields(symbol, raw, short, listing,
                            _eps(symbol) if listing else None)
    perf = (performance_rows(_closes(symbol), periods)
            if fields["kind"] != "stock" else [])
    return fields, perf


def refresh(conn, symbols, *, today) -> int:
    """Pull and store every symbol; return how many were stored. One symbol's
    failure is counted as a degrade and does not stop the rest. The day is
    marked done only when something was stored."""
    conf = cfg.config()
    periods = conf["performance"]["periods_days"]
    # Before the pull, so a history fetched today is on today's profile.
    refresh_eps(symbols)

    def one(symbol):
        try:
            return symbol, _pull(symbol, periods)
        except Exception:
            _degrade.degraded("trade.symbol_profile", detail=symbol)
            return symbol, None

    stored = 0
    for symbol, got in parallel_map(one, list(symbols), workers=_POOL):
        if got is None:
            continue
        fields, perf = got
        store.put_profile(conn, symbol, fields, today)
        store.put_performance(conn, symbol, perf, today)
        if fields["kind"] != "stock":
            if store.financials_day(conn, symbol) is None:
                store.put_financials(conn, symbol, [], today)
        else:
            _refresh_financials(conn, symbol, today, conf)
        stored += 1
    if stored:
        store.set_last_run_day(conn, today)
    return stored


def _refresh_financials(conn, symbol, today, conf):
    last = store.financials_day(conn, symbol)
    if last and _days_between(last, today) < conf["refresh"]["financials_after_days"]:
        return
    # The store write is inside the guard too: rows the store refuses (seen on
    # prod: one period named twice) must cost that one symbol its financials,
    # never the rest of the refresh. A refused write keeps what is stored.
    try:
        rows = _financials(symbol, conf["board"]["revenue_years"])
        if rows is not None:      # None is a failed fetch: keep what is stored
            store.put_financials(conn, symbol, rows, today)
    except Exception:
        _degrade.degraded("trade.symbol_financials", detail=symbol)


# ── publish ─────────────────────────────────────────────────────────────────

_TILE_VERDICTS = ("bull", "bear")     # Mixed, or no case, marks no tile


def publish_symbol(bus, conn, symbol):
    """Write one symbol's stored figures (its newest case among them) and
    return what was read, or ``None`` when nothing is stored."""
    got = store.get(conn, symbol)
    if got is not None:
        bus.cache_set(view_key(symbol), got, skip_unchanged=True)
    return got


def publish(bus, conn, symbols) -> None:
    """Write each stored symbol's figures and the tile list. Neither view
    carries a timestamp, so an unchanged store bumps no version."""
    tiles = []
    for symbol in symbols:
        got = publish_symbol(bus, conn, symbol)
        profile = (got or {}).get("profile") or {}
        verdict = ((got or {}).get("case") or {}).get("verdict")
        tiles.append({"symbol": symbol, "name": profile.get("name"),
                      "kind": profile.get("kind"),
                      "sector": profile.get("sector"),
                      "industry": profile.get("industry"),
                      "verdict": verdict if verdict in _TILE_VERDICTS else None})
    bus.cache_set(f"cache:{TILES_VIEW}", {"symbols": tiles}, skip_unchanged=True)
