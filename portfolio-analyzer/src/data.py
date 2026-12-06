"""Proxy-backed data access for the portfolio analyzer.

All Schwab access funnels through schwab-proxy — this client owns no tokens.
"""
import sys, pathlib
import threading
import time
import requests
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # repo root
from repo_paths import PROXY_URL, SCHWAB_PROXY
if str(SCHWAB_PROXY) not in sys.path:      # hyphenated folder: import by path
    sys.path.insert(0, str(SCHWAB_PROXY))
import proxy_client as _proxy_client  # noqa: E402
from shared.numeric import finite  # noqa: E402
from shared import portfolio_config  # noqa: E402

# The account list, shared by every PortfolioData in the process (audit
# API-07): ``{base_url: (monotonic time read, [accounts])}``. A rebuild makes a
# fresh PortfolioData every 120 seconds, and the stop monitor another, so an
# instance attribute would have saved nothing.
_ACCOUNTS = {}
_ACCOUNTS_LOCK = threading.Lock()


def reset_accounts_cache() -> None:
    """Forget the account list (a failed read does this; so does a test)."""
    with _ACCOUNTS_LOCK:
        _ACCOUNTS.clear()


def _accounts_ttl() -> float:
    return portfolio_config.refresh()["accounts_sec"]


def _checked(r):
    """``r`` if the proxy answered, else raise - with the PROXY'S OWN reason when
    it refused the account routes (401 wrong secret, 503 none configured), so the
    Portfolio page says what to do instead of "503 Server Error"."""
    if r.status_code in (401, 503):
        try:
            detail = r.json().get("detail")
        except Exception:  # noqa: BLE001 - no JSON body: fall through to raise_for_status
            detail = None
        if detail:
            raise RuntimeError(f"Schwab proxy refused the account request: {detail}")
    r.raise_for_status()
    return r


class PortfolioData:
    def __init__(self, base_url: str = PROXY_URL):
        self.base = base_url
        self.session = requests.Session()
        # The proxy's account routes (/accounts, /positions, /transactions)
        # refuse a caller without the shared secret, and this client is the
        # only thing that calls them. X-Caller is the per-caller count label.
        _proxy_client._apply_secret(self.session)
        _proxy_client._apply_identity(self.session)

    def get_positions(self) -> list[dict]:
        r = _checked(self.session.get(f"{self.base}/positions", timeout=30))
        return r.json().get("positions", [])

    def get_account_positions(self, fills_on: str | None = None,
                              fills_from: str | None = None) -> list[dict]:
        """Each linked account's own positions, in Schwab's account order.

        ``[{"account_number": str, "positions": [...], "cash": float | None}]``
        (``cash`` is the account's cash balance, ``None`` when the proxy sent
        none). With ``fills_on`` (an ISO date) each account also carries
        ``fills``: its trade rows from ``fills_from`` (default: the same day)
        through ``fills_on``, from ``/transactions``, or ``None`` when that
        read failed (the positions still stand). The option legs' day P/L
        (``src/day_pl.py``) and lots (``src/lots.py``) are rebuilt from them. The SAME per-account
        calls the proxy's merged ``/positions`` makes, done here so the account
        each position sits in survives (the Holdings tab shows them by
        account). An account whose fetch fails is skipped; only a total
        failure raises, as the merged route does.

        ⚠ ``account_number`` is for Tier 2 to turn into an alias and drop: it
        must never reach a cache view (``cache:*`` is publicly readable).
        """
        out, failures, last_exc = [], 0, None
        accounts = [a for a in self.get_accounts() if a.get("hashValue")]
        for acct in accounts:
            try:
                r = _checked(self.session.get(
                    f"{self.base}/positions/{acct['hashValue']}", timeout=30))
                body = r.json()
                entry = {"account_number": str(acct.get("accountNumber") or ""),
                         "positions": body.get("positions", []),
                         "cash": (body.get("balances") or {}).get("cash")}
                if fills_on:
                    try:
                        entry["fills"] = self.get_transactions(
                            acct["hashValue"], fills_from or fills_on, fills_on)
                    except Exception:  # noqa: BLE001 - no fills: Schwab's day P/L stands
                        entry["fills"] = None
                out.append(entry)
            except Exception as exc:  # noqa: BLE001 - one account must not hide the rest
                failures += 1
                last_exc = exc
        if failures:
            reset_accounts_cache()      # a hash may be stale: read the list again
        if accounts and failures == len(accounts):
            raise RuntimeError(f"every account's positions fetch failed: {last_exc}")
        return out

    def get_names(self, symbols) -> dict:
        """``{symbol: name}`` from Schwab's instrument search (each instrument's
        ``description``), in ONE ``/instruments`` call with the symbols
        comma-separated. Not ``/quotes``: the proxy asks Schwab for the quote
        fields only, which carry no name. A symbol with no name is left out;
        a failed call raises (the caller decides what a missing name shows)."""
        syms = sorted({s for s in symbols or [] if s})
        if not syms:
            return {}
        r = _checked(self.session.get(
            f"{self.base}/instruments",
            params={"symbol": ",".join(syms), "projection": "symbol-search"},
            timeout=30))
        out = {}
        body = r.json() or {}
        for item in (body.get("instruments") if isinstance(body, dict) else None) or []:
            if not isinstance(item, dict):
                continue
            sym, name = item.get("symbol"), item.get("description")
            if sym in syms and name:
                out[sym] = str(name)
        return out

    def get_option_closes(self, symbols) -> dict:
        """``{symbol: yesterday's close}`` for option contracts, from ONE
        ``/quotes`` call (Schwab's quote ``closePrice``). A symbol with no
        usable close is left out; a failed call raises."""
        syms = sorted({s for s in symbols or [] if s})
        if not syms:
            return {}
        r = _checked(self.session.get(f"{self.base}/quotes",
                                      params={"symbols": ",".join(syms)}, timeout=30))
        body = r.json() or {}
        out = {}
        for sym in syms:
            entry = body.get(sym) if isinstance(body, dict) else None
            quote = entry.get("quote") if isinstance(entry, dict) else None
            close = quote.get("closePrice") if isinstance(quote, dict) else None
            close = finite(close)
            if close is not None and close >= 0:
                out[sym] = close
        return out

    def get_accounts(self) -> list[dict]:
        """Return the linked accounts (Schwab list of objects with hashValue).

        Reused for ``[refresh] accounts_sec`` (an hour) across every instance
        in the process; an empty answer is not kept. Each caller gets its own
        copy of the list."""
        now = time.monotonic()
        with _ACCOUNTS_LOCK:
            hit = _ACCOUNTS.get(self.base)
        if hit is not None and now - hit[0] < _accounts_ttl():
            return [dict(a) for a in hit[1]]
        r = _checked(self.session.get(f"{self.base}/accounts", timeout=30))
        accounts = r.json()
        if isinstance(accounts, list) and accounts:
            with _ACCOUNTS_LOCK:
                _ACCOUNTS[self.base] = (now, [dict(a) for a in accounts
                                              if isinstance(a, dict)])
        return accounts

    def forget_accounts(self) -> None:
        """Read the account list again next time (after a failed read)."""
        reset_accounts_cache()

    def first_account_hash(self) -> str | None:
        """First linked account's hashValue, or None if there are no accounts."""
        accounts = self.get_accounts()
        if not accounts:
            return None
        return accounts[0].get("hashValue")

    def account_hashes(self) -> list[str]:
        """Every linked account's hashValue (empty list if there are none).

        Used by the transaction sync to pull trades from all accounts, mirroring
        the proxy's ``/positions`` aggregation across the whole linked book.
        """
        return [a.get("hashValue") for a in self.get_accounts() if a.get("hashValue")]

    def get_transactions(self, account_hash: str, start_date: str, end_date: str) -> list[dict]:
        r = self.session.get(f"{self.base}/transactions/{account_hash}",
                             params={"start_date": start_date, "end_date": end_date}, timeout=30)
        _checked(r)
        return r.json().get("transactions", [])

    def get_orders(self, account_hash: str, from_time: str, to_time: str,
                   timeout: float = 30) -> list:
        """The account's orders entered between two UTC ISO times
        (``2026-11-06T14:30:00.000Z``), Schwab's own JSON. A READ: the proxy's
        ``GET /orders/{hash}``. Raises when the proxy does not answer 200.

        ⚠ An order names its account: what this returns stays in Tier 2."""
        r = _checked(self.session.get(
            f"{self.base}/orders/{account_hash}",
            params={"from_time": from_time, "to_time": to_time}, timeout=timeout))
        body = r.json()
        return body if isinstance(body, list) else []

    def get_daily_history(self, symbol: str, months: int = 12):
        import pandas as pd
        if months <= 1:
            period_type, period = "month", 1
        elif months <= 3:
            period_type, period = "month", 3
        elif months <= 6:
            period_type, period = "month", 6
        else:
            period_type, period = "year", 1
        r = self.session.get(f"{self.base}/pricehistory", params={
            "symbol": symbol, "periodType": period_type, "period": period,
            "frequencyType": "daily", "frequency": 1}, timeout=30)
        r.raise_for_status()
        data = r.json()
        candles = (data or {}).get("candles") or []
        if not candles:
            return None
        df = pd.DataFrame(candles)
        df["datetime"] = pd.to_datetime(df["datetime"], unit="ms")
        return df

    def stream_quotes(self, symbols, on_tick, should_stop) -> None:
        """Consume the proxy's SSE quote stream, calling ``on_tick`` per tick.

        Opens ``GET {base}/stream/quotes?symbols=...`` with ``stream=True``,
        iterates lines, and for every ``data: {...}`` line (parsed via
        :func:`src.live.parse_sse_line`) calls ``on_tick(tick)``.

        Runs until ``should_stop()`` returns truthy or the connection drops /
        errors, then **returns** — the caller is responsible for reconnect. This
        is blocking I/O meant to run on a background thread; it is not unit
        tested (the pure parse/apply logic in ``src.live`` is).

        Args:
            symbols: iterable of symbol strings to subscribe to.
            on_tick: callable ``tick_dict -> None`` invoked per quote.
            should_stop: zero-arg callable; when it returns truthy the loop
                stops (checked between lines).
        """
        self._stream("/stream/quotes", symbols, on_tick, should_stop)

    def stream_options(self, symbols, on_tick, should_stop) -> None:
        """The proxy's OPTION stream (``/stream/options``), as
        :meth:`stream_quotes` is the equity one. Contract symbols go as they
        are: the padding inside one (``"SPY   261218P00600000"``) is part of
        it. Each tick carries Schwab's ``mark``."""
        self._stream("/stream/options", symbols, on_tick, should_stop)

    def _stream(self, path, symbols, on_tick, should_stop) -> None:
        from src.live import parse_sse_line

        syms = ",".join(symbols)
        if not syms:
            return
        try:
            with self.session.get(
                f"{self.base}{path}",
                params={"symbols": syms},
                stream=True,
                timeout=(10, None),  # connect timeout; no read timeout for SSE.
            ) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if should_stop():
                        return
                    if raw is None:
                        continue
                    tick = parse_sse_line(raw)
                    if tick is not None:
                        on_tick(tick)
        except Exception:
            # Connection drop / parse / HTTP error: return so the caller can
            # decide whether to reconnect. Never raise out of the stream loop.
            return
