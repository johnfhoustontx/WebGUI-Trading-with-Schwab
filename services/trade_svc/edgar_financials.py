"""Revenue, net income, cash and debt from SEC company facts.

The Symbol Snapshot's financials card. One request per company
(``companyfacts``, the file ``edgar_fundamentals`` already reads for free cash
flow), parsed into one row per fiscal year plus a trailing-twelve-months row.

Rules, each from how filers actually tag:

* A year is keyed on its period END date, and every candidate tag is MERGED
  with the newest filing winning per period (``edgar_fundamentals`` learned
  both: ``fy`` is the filing's year, and filers change tags over time).
* A figure a company does not tag is ``None``. The other figures still store.
* Cash and debt are balances on a date, read at the fiscal year's end date.
* Filers rarely tag a fourth quarter on its own, so the trailing twelve months
  is the last full year, plus this year to date, less last year's same period.
  Without both year-to-date figures there is no trailing row.

Never raises. Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as dt
import json
import logging

from services.trade_svc import edgar_fundamentals as edgar

logger = logging.getLogger(__name__)

_REVENUE = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
            "SalesRevenueNet")
_NET_INCOME = ("NetIncomeLoss",)
_CASH = ("CashAndCashEquivalentsAtCarryingValue",
         "CashCashEquivalentsAndShortTermInvestments")
_DEBT_PARTS = ("LongTermDebtNoncurrent", "LongTermDebtCurrent")
_DEBT_WHOLE = ("LongTermDebt", "DebtInstrumentCarryingAmount")

# A fiscal calendar of 52 or 53 weeks moves a period's dates by a few days.
_DATE_SLACK_DAYS = 7


def _facts(gaap, name):
    block = gaap.get(name)
    rows = ((block or {}).get("units") or {}).get("USD") if isinstance(block, dict) else None
    return rows if isinstance(rows, list) else []


def _instants(gaap, concepts):
    """``{date: value}`` for balance facts (an ``end`` and no ``start``),
    first concept that tags a date wins it, newest filing within a concept."""
    out = {}
    for name in concepts:
        seen = {}
        for r in _facts(gaap, name):
            try:
                if r.get("start") or not r.get("end"):
                    continue
                dt.date.fromisoformat(r["end"])
                val = float(r.get("val"))
            except (TypeError, ValueError, AttributeError):
                continue
            prev = seen.get(r["end"])
            if prev is None or (r.get("filed") or "") >= prev[1]:
                seen[r["end"]] = (val, r.get("filed") or "")
        for end, (val, _filed) in seen.items():
            out.setdefault(end, val)
    return out


def _debt(gaap):
    """``{date: debt}``: the two long-term parts summed where both or either is
    tagged, else the single long-term tag."""
    out = {}
    parts = [_instants(gaap, (name,)) for name in _DEBT_PARTS]
    for end in set().union(*parts):
        out[end] = sum(p[end] for p in parts if end in p)
    for end, val in _instants(gaap, _DEBT_WHOLE).items():
        out.setdefault(end, val)
    return out


def _partials(gaap, concepts):
    """Part-year duration facts as ``[(start, end, value, filed)]``."""
    out = []
    for name in concepts:
        for r in _facts(gaap, name):
            try:
                a = dt.date.fromisoformat(r["start"])
                b = dt.date.fromisoformat(r["end"])
                val = float(r.get("val"))
            except (KeyError, TypeError, ValueError):
                continue
            if 0 < (b - a).days < edgar._MIN_YEAR_DAYS:
                out.append((a, b, val, r.get("filed") or ""))
    return out


def _near(a, b):
    return abs((a - b).days) <= _DATE_SLACK_DAYS


def _year_to_date(partials, year_start):
    """The longest year-to-date fact starting at ``year_start``:
    ``(end, value)`` or ``None``. Newest filing wins a tie."""
    best = None
    for a, b, val, filed in partials:
        if _near(a, year_start) and (best is None or (b, filed) > (best[0], best[2])):
            best = (b, val, filed)
    return (best[0], best[1]) if best else None


def _matching(partials, start, end):
    """Last year's fact for the same part of the year, or ``None``."""
    hits = [(filed, val) for a, b, val, filed in partials
            if _near(a, start) and _near(b, end)]
    return max(hits)[1] if hits else None


def _trailing(gaap, concepts, annual, last_end):
    """``(value, as_of_date)`` for the trailing twelve months, or ``None``."""
    partials = _partials(gaap, concepts)
    last = dt.date.fromisoformat(last_end)
    cur = _year_to_date(partials, last + dt.timedelta(days=1))
    if cur is None or cur[0] <= last:
        return None
    year = dt.timedelta(days=365)
    prev_end = cur[0] - year
    prior = _matching(partials, last + dt.timedelta(days=1) - year, prev_end)
    if prior is None:
        return None
    return annual[last_end][0] + cur[1] - prior, cur[0]


# A 52/53-week year can end in the first days of January: it is named for the
# year it covered, so its end is stepped back this far before the year is read.
_YEAR_END_SLACK_DAYS = 15


def _fiscal_years(by_end) -> dict:
    """``by_end`` without the spans a QUARTERLY report filed. Some filers give
    net income for the twelve months to each quarter's end: a year long, but
    not a fiscal year, and it would be drawn as a year that has not ended."""
    return {end: fact for end, fact in by_end.items()
            if not str(fact[1] or "").upper().startswith("10-Q")}


def _year_name(end) -> str:
    day = dt.date.fromisoformat(end) - dt.timedelta(days=_YEAR_END_SLACK_DAYS)
    return str(day.year)


def _named_years(ends) -> list:
    """``[(name, end)]`` oldest first, each name once. Two years that still
    share a name (a changed fiscal year end leaves a stub) keep the NEWER end:
    the store keys a row on its name, and a period is named once."""
    by_name = {}
    for end in sorted(ends):
        by_name[_year_name(end)] = end
    return sorted(by_name.items(), key=lambda pair: pair[1])


def parse_financials(body, years):
    """Company facts JSON → rows ``{"period", "revenue", "net_income", "fcf",
    "cash", "debt"}``, oldest first: the last ``years`` fiscal years, then a
    ``"TTM"`` row when it can be worked out."""
    try:
        d = json.loads(body)
        gaap = (d.get("facts") or {}).get("us-gaap") or {}
    except Exception:
        return []
    if not isinstance(gaap, dict):
        return []
    revenue = _fiscal_years(edgar._annual_by_period(gaap, _REVENUE))
    income = _fiscal_years(edgar._annual_by_period(gaap, _NET_INCOME))
    fcf = {r["period_end"]: r["fcf"] for r in edgar.parse_annual_fcf(body)}
    cash, debt = _instants(gaap, _CASH), _debt(gaap)
    named = _named_years(set(revenue) | set(income))[-max(int(years), 1):]
    ends = [end for _, end in named]
    rows = [{"period": name,
             "revenue": revenue[end][0] if end in revenue else None,
             "net_income": income[end][0] if end in income else None,
             "fcf": fcf.get(end), "cash": cash.get(end), "debt": debt.get(end)}
            for name, end in named]
    if ends and ends[-1] in revenue:
        ttm = _trailing(gaap, _REVENUE, revenue, ends[-1])
        if ttm is not None:
            as_of = ttm[1].isoformat()
            net = (_trailing(gaap, _NET_INCOME, income, ends[-1])
                   if ends[-1] in income else None)
            rows.append({"period": "TTM", "revenue": ttm[0],
                         "net_income": net[0] if net else None, "fcf": None,
                         "cash": cash.get(as_of), "debt": debt.get(as_of)})
    return rows


def fetch(conn_edgar, symbol, years):
    """One company's rows, or ``None`` when it files nothing with the SEC or
    the request failed (a failure is not an answer: the caller stores nothing).
    ``conn_edgar`` is ``edgar_fundamentals``'s store, which caches the ticker map."""
    sym = (symbol or "").strip().upper()
    try:
        cik = edgar.cik_for(sym, edgar._ticker_map(conn_edgar) or {})
        if not cik:
            return None
        return parse_financials(edgar._fetch_facts(cik), years)
    except Exception:
        logger.warning("edgar_financials: fetch failed for %s", sym, exc_info=True)
        return None
