"""Trade compute module: the proxy and store helpers ``trade_svc`` shares.

What is left of the Trade Analyzer's engine-call layer after its screens and
the swing model were removed on 2026-12-28:

* the price-history fetch and the FINRA short-interest join the Symbol
  Snapshot's daily refresh uses (``symbol_profile.py``);
* the path of the earnings-history store (a seam the tests point elsewhere);
* the EquityDeepDive wrappers behind the Symbol page's Deep Dive and AI Query.

It must NOT import ``nicegui`` or anything from ``webgui/``.

``trade-analyzer`` exposes its library as ``src.analysis.*``; its folder goes
on ``sys.path`` here because ``symbol_profile`` builds a
``src.analysis.fundamentals.Fundamentals``. ``trade_svc`` runs in its own
process, so that top-level name cannot collide with another domain's.

Every function is defensive: it catches and degrades rather than raising, so
one bad symbol can never crash the service.
"""
import os
import sys
from datetime import date, datetime, timezone

import pandas as pd

from repo_paths import TRADE_ANALYZER
from services import _degrade, _proxy

# ``technical`` is imported standalone (its folder on ``sys.path``), never via
# the ``shared.analysis_lib`` package.
_ANALYSIS_LIB = TRADE_ANALYZER.parent / "shared" / "analysis_lib"
for _path in (_ANALYSIS_LIB, TRADE_ANALYZER):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _candles_to_df(data):
    """Schwab /pricehistory JSON -> sorted OHLCV DataFrame, or None."""
    if not data or "candles" not in data or not data["candles"]:
        return None
    df = pd.DataFrame(data["candles"])
    if "datetime" not in df.columns:
        return None
    df["datetime"] = pd.to_datetime(df["datetime"], unit="ms")
    return df.sort_values("datetime").reset_index(drop=True)


def _price_history(symbol, period_type, period, freq_type, freq):
    """Fetch an OHLCV DataFrame for ``symbol`` via the proxy, or None on failure."""
    try:
        data = _proxy.schwab_client._request("/pricehistory", {
            "symbol": symbol, "periodType": period_type, "period": period,
            "frequencyType": freq_type, "frequency": freq,
        })
        return _candles_to_df(data)
    except Exception:
        return None



def _today_ct_str():
    return date.today().isoformat()



# ── short interest: FINRA numerator, Schwab denominator ─────────────────────
# Schwab ships shortIntToFloat/shortIntDayToCover as a 0.0 sentinel for every
# symbol, so parse_schwab_fundamentals maps them to None and the real values
# are joined in here. Schwab still supplies the FLOAT (``marketCapFloat`` is
# float in SHARES despite the name). See services/trade_svc/short_interest.py.
_SI_REFRESH_DAY = [None]   # one refresh attempt per calendar day, at most


def _short_interest_db_path():
    """Isolated so tests can point the enrichment at a tmp store."""
    from services.trade_svc import short_interest as _si
    return _si.DEFAULT_DB_PATH


def _refresh_short_interest(conn):
    """At most one FINRA cycle check per day. FINRA publishes bi-monthly, so
    this is a no-op on all but ~24 days a year; the daily probe is one cheap
    request that usually finds the store already current."""
    today = _today_ct_str()
    if _SI_REFRESH_DAY[0] == today:
        return
    _SI_REFRESH_DAY[0] = today
    try:
        from services.trade_svc import short_interest as _si
        _si.refresh(conn)
    except Exception:
        _degrade.degraded("trade.refresh_short_interest")


def _enrich_short_interest(fundamentals, symbol, float_shares):
    """Fill the two short-interest fields from FINRA, in place.

    Never raises and never falls back to Schwab's 0.0 — a symbol FINRA does
    not carry (a rename, most often) leaves both fields None, because a
    sentinel reinstated here would silently disable the squeeze gate again."""
    conn = None
    try:
        from services.trade_svc import short_interest as _si
        path = _short_interest_db_path()
        # Same isolation rule the journal and PIT stores carry, and this one
        # matters more: unguarded it opened a SQLite file inside the repo AND
        # pulled a live FINRA cycle — measured, 22,341 rows downloaded during a
        # single suite run. A test that wants the join patches the path, which
        # opts back in.
        if _under_pytest() and path == _si.DEFAULT_DB_PATH:
            return fundamentals
        conn = _si.init_db(path)
        _refresh_short_interest(conn)
        got = _si.for_symbol(conn, symbol, float_shares)
        if got:
            fundamentals.short_int_to_float = got["pct_of_float"]
            fundamentals.short_int_day_to_cover = got["days_to_cover"]
    except Exception:
        _degrade.degraded("trade.enrich_short_interest")
    finally:
        if conn is not None:
            try:
                from services.trade_svc import short_interest as _si2
                _si2.close_db(conn)
            except Exception:
                pass
    return fundamentals



def _eps_history_db_path():
    """Isolated so tests can point the enrichment at a tmp store."""
    from services.trade_svc import earnings_history as _eh
    return _eh.DEFAULT_DB_PATH


def _under_pytest():
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


# ── EquityDeepDive (migrated) — on-demand quant deep dive + chat-prompt query ──
# The engine + IV/RV store live in ``services/trade_svc/deepdive``; these thin
# wrappers run one symbol through it and hand back a JSON-safe {html|markdown, …}
# payload for the handlers to cache. No Anthropic API calls (the AI *note* is a
# generated query, not an API result). All defensive — never raise.
_DEEPDIVE_ARGS = dict(years=1, no_options=False, strikes=40,
                      from_date=None, to_date=None, lookback=252)


def _open_iv_conn():
    """Open (creating if needed) the IV/RV history SQLite store. Isolated so tests
    can stub it away."""
    from repo_paths import IV_HISTORY_DB
    from shared import iv_history as ivh
    IV_HISTORY_DB.parent.mkdir(parents=True, exist_ok=True)
    return ivh.init_db(IV_HISTORY_DB)


def _deep_dive_result(symbol, open_conn=None):
    """Run the migrated EquityDeepDive engine for one symbol → (result dict | None,
    normalized symbol). Records an IV/RV snapshot in the store ``open_conn`` opens
    (the real one by default; the public worker passes a scratch copy). Never raises."""
    from types import SimpleNamespace

    from services.trade_svc.deepdive import engine
    from shared import iv_history as ivh
    symbol = engine.normalize_symbol((symbol or "").strip().upper())
    if not symbol:
        return None, "?"
    args = SimpleNamespace(**_DEEPDIVE_ARGS)
    conn = None
    try:
        client = engine.SchwabClient()  # proxy mode (repo_paths.PROXY_URL)
        conn = (open_conn or _open_iv_conn)()
        result = engine.analyze_symbol(client, symbol, args, conn)
    except Exception:
        result = None
    finally:
        if conn is not None:
            try:
                ivh.close_db(conn)
            except Exception:
                pass
    return result, symbol


def run_deep_dive(symbol):
    """→ ``{'symbol','html','ts'}``. Renders the deep-dive HTML report (or a
    friendly error page). Never raises."""
    from services.trade_svc.deepdive import engine
    result, sym = _deep_dive_result(symbol)
    if not result:
        html = (f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
                f"<title>Deep Dive — {sym}</title></head>"
                f"<body style='font-family:system-ui;background:#0c0f15;color:#e9edf3;padding:40px'>"
                f"<h3>Could not run a deep dive for {sym}</h3>"
                f"<p>Check the symbol, and that the Schwab proxy (:8100) is up and its "
                f"token is valid (visit <code>http://127.0.0.1:8100/auth</code>).</p>"
                f"</body></html>")
        return {"symbol": sym, "html": html, "ts": _now_iso()}
    try:
        html = engine.render_html(
            result["symbol"], result["quote"], result["technicals"],
            result["fundamentals"], result["options"], result["takeaways"],
            result["ranks"])
    except Exception as exc:
        html = f"<html><body><h3>Deep Dive render failed for {sym}: {exc}</h3></body></html>"
    return {"symbol": sym, "html": html, "ts": _now_iso()}


def build_deep_dive_query(symbol):
    """→ ``{'symbol','markdown','ts'}``. Builds the chat prompt (digest injected,
    HOW-TO stripped) for the user to paste into a chat. NO API call. Never raises."""
    from services.trade_svc.deepdive import chat_prompt
    result, sym = _deep_dive_result(symbol)
    if not result:
        return {"symbol": sym, "ts": _now_iso(),
                "markdown": f"Could not build a query for {sym}. Is the proxy up?"}
    try:
        template_text = chat_prompt.find_template().read_text(encoding="utf-8")
        md = chat_prompt.build_prompt(result, template_text)
    except Exception as exc:
        md = f"Query build failed for {sym}: {exc}"
    return {"symbol": sym, "markdown": md, "ts": _now_iso()}
