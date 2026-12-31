"""Posted trade ideas on the public site (neuralstrike.co).

After ``handlers.run_trade_idea`` posts a card, it lands here too:

    deploy/site/ideas/<YYYY-MM-DD>/<HHMM>-<SYMBOL>.png    the card as posted
    deploy/site/ideas/<YYYY-MM-DD>/<HHMM>-<SYMBOL>.webp   a 1200-wide copy for the page
    deploy/site/ideas.json                                 the manifest the page reads

``deploy/site/assets/ideas.js`` renders the home page's strip and ``ideas.html``
from the manifest. Both paths are GITIGNORED generated state, exactly like
``live/*.webp``: committed, the first post would dirty prod's tree and
``tools/promote.sh`` refuses a dirty tree.

The manifest sits at the site ROOT, not inside ``ideas/``, so Caddy gives it
``no-cache`` with the pages while the images under ``/ideas/*`` get a lifetime -
one path, one Cache-Control rule.

Only POSTED ideas come here - the same cards already public on X, Discord and
Telegram - so the site discloses nothing new. ``publish`` never raises: a site
write must never cost a post.
"""
import datetime as _dt
import io
import json
import logging
import os
import pathlib
import re
import shutil
import tempfile
import threading
from zoneinfo import ZoneInfo

import repo_paths
from services import _degrade
from services.options_svc import trade_idea as _ti
from shared import card_draw as _card_draw
from shared import social_cards as _social_cards
from shared import social_posts as _social_posts
from shared.numeric import parsed_finite as _finite  # noqa: E402 - one shared definition (audit CQ-07)

log = logging.getLogger(__name__)

SITE_ROOT = pathlib.Path(repo_paths.SITE_ROOT)   # tests redirect this
IDEAS_DIR = "ideas"
MANIFEST = "ideas.json"
WEB_WIDTH = 1200          # the card is drawn at 2x (2400 wide); half is plenty on a page
WEBP_QUALITY = 86

_CT = ZoneInfo("America/Chicago")
# The expiry-day close: 16:00 ET = 15:00 CT. An idea not closed at a target or
# stop by then settles at intrinsic on that day's close.
SETTLE_AT = _dt.time(15, 0)

# Every read-modify-write of ideas.json holds this: the post (trade idea branch)
# and the result refresh run on different executor threads of one process.
_LOCK = threading.Lock()

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REF_RE = re.compile(r"^ideas/\d{4}-\d{2}-\d{2}/[A-Za-z0-9-]+\.(png|webp|jpg)$")


def slug(symbol) -> str:
    """A file-safe symbol: '$SPX' -> 'SPX', 'BRK/B' -> 'BRK-B'."""
    s = "".join(c if c.isalnum() else "-" for c in str(symbol or "").lstrip("$"))
    return s.strip("-") or "trade"


def entry(symbol, label, grade, caption_text, now) -> dict:
    """One manifest row. ``now`` is the post time (Central); it names the files."""
    day, stem = f"{now:%Y-%m-%d}", f"{now:%H%M}-{slug(symbol)}"
    return {"time": f"{now:%H:%M}", "symbol": str(symbol or ""),
            "label": str(label or ""), "grade": str(grade or ""),
            "alt": str(caption_text or ""),
            "img": f"{IDEAS_DIR}/{day}/{stem}.webp",
            "full": f"{IDEAS_DIR}/{day}/{stem}.png"}


def entry_facts(idea, *, approx=False, posted=None) -> dict:
    """What a result is measured from - the legs, structure, expiry, entry cash (per
    contract, commission in), max loss / profit, the stock price at the post and the
    post time. All of it is already printed on the card. ``{}`` when the idea
    cannot be measured."""
    legs = []
    for lg in idea.get("legs") or []:
        strike = _finite(lg.get("strike")) if isinstance(lg, dict) else None
        if strike is None or lg.get("kind") not in ("call", "put") \
                or lg.get("side") not in ("long", "short"):
            return {}
        legs.append({"side": lg["side"], "kind": lg["kind"], "strike": strike,
                     "qty": int(lg.get("qty") or 1)})
    cash, max_loss = _finite(idea.get("entry_cash")), _finite(idea.get("max_loss"))
    expiration = str(idea.get("expiration") or "")[:10]
    if not legs or cash is None or not max_loss or max_loss <= 0 \
            or not _DAY_RE.match(expiration):
        return {}
    return {"legs": legs, "type": str(idea.get("type") or ""), "expiration": expiration,
            "entry_cash": cash, "max_loss": max_loss,
            "max_profit": _finite(idea.get("max_profit")),
            "spot": _finite(idea.get("spot")), "approx": bool(approx),
            "posted": posted.isoformat(timespec="seconds") if posted else None}


# ── The exit rules (config/trade_mgmt.toml, the same numbers the app trades) ──
def _held_for_the_move(legs) -> bool:
    """A structure whose profit keeps growing with the move AND that sells an
    option to pay for it: the two backspreads. ``structure_marks.open_ended`` is
    the one definition of the first half."""
    import sys
    if str(repo_paths.OPTIONS_SCANNER) not in sys.path:
        sys.path.insert(0, str(repo_paths.OPTIONS_SCANNER))
    import structure_marks
    return (structure_marks.open_ended(legs)
            and any(lg["side"] == "short" for lg in legs))


def exit_levels(facts):
    """``(target, stop)`` in P&L dollars per contract; either may be None.

    Target = ``tp_frac`` of the credit on a credit trade, of the DEBIT on a single
    long option (it has no max profit), and of the max profit on any other debit
    structure (signal_recommender._debit_target_base). Stop = ``stop_mult`` x the
    credit where the structure keeps its loss rules, or ``debit_stop_frac`` of the
    debit where one is set (it ships unset). The delta and time rules are not
    modelled.

    A backspread has NO target and is held to expiry, as the app's tracked rows
    hold it (``structure_marks._target_base``): it is entered for a few dollars
    either way, and half of that is not what the trade is for."""
    from shared import trade_mgmt
    rules = trade_mgmt.structure_rules(facts.get("type") or None)
    cash, legs = facts["entry_cash"], facts["legs"]
    tp = None if _held_for_the_move(legs) else _finite(rules.get("tp_frac"))
    if cash >= 0:                                        # credit
        target = tp * cash if tp else None
        mult = _finite(rules.get("stop_mult"))
        stop = mult * cash if mult and rules.get("loss_rules", True) else None
    else:                                                # debit
        debit = -cash
        single_long = len(legs) == 1 and legs[0]["side"] == "long"
        mp = facts.get("max_profit")
        base = debit if single_long or not mp or mp <= 0 else mp
        target = tp * base if tp else None
        frac = _finite(rules.get("debit_stop_frac"))
        stop = frac * debit if frac else None
    rnd = lambda v: None if v is None else round(v, 2)   # noqa: E731
    return rnd(target), rnd(stop)


# ── The option model: Black-Scholes at the entry's implied volatility ─────────
# Stock prices only. The IV is SOLVED from the entry price at the post, then held
# constant - the one assumption the page names ("modelled").
_IV_LO, _IV_HI = 0.01, 5.0


# options-scanner's pricing module (the rate, the pricer, time-to-expiry).
from services.options_svc.options_pricing import calculator as _calc  # noqa: E402


def _settlement(expiration):
    return _dt.datetime.combine(_dt.date.fromisoformat(expiration), SETTLE_AT, _CT)


def model_pnl(facts, iv, spot, when):
    """P&L per contract (commission in) if the position is worth its model value."""
    oc = _calc()
    T = oc.expiry_time_to_years(when, _dt.date.fromisoformat(facts["expiration"]))
    value = sum((1 if lg["side"] == "long" else -1) * lg["qty"]
                * oc.bs_price(spot, lg["strike"], T, oc.RISK_FREE_RATE, iv, lg["kind"])
                for lg in facts["legs"])
    return value * _ti.MULT + facts["entry_cash"]


def solve_iv(facts):
    """The volatility that prices the position at its entry, or None (no entry
    stock price, no time left, or no volatility reaches the entry price)."""
    spot, posted = facts.get("spot"), facts.get("posted")
    if not spot or not posted:
        return None
    when = _dt.datetime.fromisoformat(posted)
    if when >= _settlement(facts["expiration"]):
        return None
    f = lambda s: model_pnl(facts, s, spot, when)       # noqa: E731
    lo, hi = f(_IV_LO), f(_IV_HI)
    if lo * hi > 0:
        return None
    a, b = _IV_LO, _IV_HI
    for _ in range(80):
        mid = (a + b) / 2
        if (f(mid) > 0) == (hi > 0):
            b = mid
        else:
            a = mid
    return round((a + b) / 2, 6)


def scan(facts, iv, candles, since, now):
    """Walk the 1-minute bars after ``since`` (up to ``now`` and the expiry close)
    and return ``(exit, last_bar_time)``, the order ``_recommend_debit`` checks in:
    stop first, then target. ``exit`` is None when neither was reached.

    Fills, both read cautiously: a TARGET is a resting limit, booked AT the target
    even when the price gapped past it; a STOP is a market order, so a bar that
    OPENS beyond it (an overnight gap) fills at that open's modelled value - worse
    than the level - and one reached intraday fills at the level. A bar that could
    hit both counts as the stop."""
    target, stop = exit_levels(facts)
    end = min(now, _settlement(facts["expiration"]))
    bars = sorted((t, c) for c in candles or () if isinstance(c, dict)
                  for t in [_candle_time(c)] if t is not None and since < t < end)
    last = since
    for t, c in bars:
        prices = [p for p in (_finite(c.get("high")), _finite(c.get("low")),
                              _finite(c.get("close"))) if p]
        if not prices:
            continue
        last = t
        opening = _finite(c.get("open"))
        if opening and stop is not None:
            at_open = model_pnl(facts, iv, opening, t)
            if at_open <= -stop:                          # gapped through the stop
                return _closed(facts, "stop", at_open, opening, t), last
        pnls = [(model_pnl(facts, iv, p, t), p) for p in prices]
        worst, best = min(pnls), max(pnls)
        if stop is not None and worst[0] <= -stop:
            return _closed(facts, "stop", -stop, worst[1], t), last
        if target is not None and best[0] >= target:
            return _closed(facts, "target", target, best[1], t), last
    return None, last


def _move(facts, spot):
    entry = facts.get("spot")
    return round((spot - entry) / entry * 100.0, 2) if entry else None


def _pct(facts, pnl):
    return round(pnl / facts["max_loss"] * 100.0, 1)


def _closed(facts, status, pnl, spot, when):
    return {"status": status, "pnl": round(pnl, 2), "pnl_pct": _pct(facts, pnl),
            "spot": round(spot, 2), "move_pct": _move(facts, spot),
            "closed_at": when.isoformat(timespec="seconds"),
            "as_of": when.isoformat(timespec="seconds")}


def _open(facts, iv, spot, now):
    """Open: the modelled value now, or - with no model - the expiry payoff at
    this price (``basis`` says which, and the page words each differently)."""
    if iv:
        pnl, basis = model_pnl(facts, iv, spot, now), "model"
    else:
        pnl, basis = _ti.payoff(facts["legs"], facts["entry_cash"], spot), "expiry"
    target, _ = exit_levels(facts)
    return {"status": "open", "basis": basis, "pnl": round(pnl, 2),
            "pnl_pct": _pct(facts, pnl), "spot": round(spot, 2),
            "move_pct": _move(facts, spot), "target": target,
            "as_of": now.isoformat(timespec="seconds")}


def _expired(facts, close, now):
    pnl = _ti.payoff(facts["legs"], facts["entry_cash"], close)
    return {"status": "expired", "pnl": round(pnl, 2), "pnl_pct": _pct(facts, pnl),
            "spot": round(close, 2), "move_pct": _move(facts, close),
            "settled": facts["expiration"], "as_of": now.isoformat(timespec="seconds")}


# ── The Paper Ledger's own result (idea_ledger rows) ─────────────────────────
# Every posted idea is also booked into the Paper Ledger, marked there from real
# option quotes every 5 minutes and closed at its stop or target
# (``idea_ledger.mark_cycle``). Where an idea has a Ledger row, the site shows
# THAT row's status and P&L, so the site and the Ledger never disagree; the model
# above is left for an idea with no row (posted before the Ledger booked ideas,
# or with ``[idea_trades] enabled`` off) or one not marked yet. The stock price
# beside a Ledger result is still read here: the Ledger records none.
#
# The figures are quote-derived, so they follow ``show_leg_quotes`` as the public
# pages do: on a SINGLE-option idea the P&L is that option's price, so while the
# switch is off its result carries the status and exit but no dollar figure
# (``withheld``). A multi-leg idea's net figure is shown either way.
_LEDGER_EXIT = {"TARGET": "target", "STOP": "stop", "TRAIL": "trail",
                "EXPIRED": "expired", "MANUAL": "closed"}


def ledger_key(symbol, posted) -> tuple:
    """How a manifest row finds its Ledger row: the symbol and the post time.
    ``handlers.run_trade_idea`` hands the SAME ``now`` to ``publish`` (the row's
    ``posted``) and ``idea_ledger.book`` (the row's ``idea_posted``)."""
    return (str(symbol or ""), str(posted or ""))


# ── The Ledger's LIVE marks (ledger_live, cache:options:paper_live) ──────────
# In the regular session the Ledger marks every open row from the option stream
# every few seconds; the row's stored ``last_mark_pnl`` moves only every 5 minutes
# (``mark_cycle``). The site takes the live figure where there is one, so an open
# idea shows the same P&L as the Paper Ledger page. Only the DISPLAYED figure:
# the stop, target and the closed result stay ``mark_cycle``'s, on the row.
def with_live_marks(rows, marks, as_of) -> dict:
    """PURE. ``rows`` (``{ledger_key: Ledger row}``) with each OPEN row's live mark
    as its last mark. ``marks`` is the live view's ``{trade_id: {"unrealized_pnl":
    TOTAL $}}`` (per contract x quantity, ``ledger_live.display``), so it is divided
    back to per contract, the basis ``last_mark_pnl`` is in. ``as_of`` is when the
    marks were made. Rows are copied, never changed; no marks or no ``as_of``
    returns ``rows`` as they are."""
    if not rows or not isinstance(marks, dict) or not marks or not as_of:
        return rows
    out = {}
    for key, row in rows.items():
        m = marks.get(str((row or {}).get("trade_id") or ""))
        total = _finite(m.get("unrealized_pnl")) if isinstance(m, dict) else None
        if total is not None and str(row.get("status") or "").upper() == "OPEN":
            try:
                qty = max(1, int(row.get("quantity") or 1))
            except (TypeError, ValueError):
                qty = 1
            row = {**row, "last_mark_pnl": round(total / qty, 2), "last_mark_at": as_of}
        out[key] = row
    return out


def _withhold_single() -> bool:
    """True while the public quotes switch is off (``config/finder_public.toml
    [display] show_leg_quotes``)."""
    from shared import public_scan
    return not public_scan.show_leg_quotes()


def ledger_result(facts, row, prev, *, withhold_single=True):
    """The site result for Ledger ``row``, or None when the row has nothing to show
    yet (OPEN with no mark, or closed with no P&L). PURE.

    Every figure is PER CONTRACT, the card's basis: ``last_mark_pnl`` already is,
    ``realized_pnl`` is divided by the row's quantity. A closed-by-hand row
    (``MANUAL``) is ``closed``, final like a target or stop."""
    prev = prev if isinstance(prev, dict) else {}
    status = str(row.get("status") or "").upper()
    withheld = bool(withhold_single) and len(facts.get("legs") or ()) == 1
    if status == "OPEN":
        pnl = _finite(row.get("last_mark_pnl"))
        if pnl is None:
            return None
        out = {"status": "open", "basis": "ledger", "as_of": row.get("last_mark_at"),
               "target": _finite(row.get("target_pnl"))}
        if prev.get("status") == "open" and _finite(prev.get("spot")):
            out["spot"], out["move_pct"] = prev["spot"], prev.get("move_pct")
    elif status in ("CLOSED", "EXPIRED"):
        realized = _finite(row.get("realized_pnl"))
        if realized is None:
            return None
        pnl = realized / max(1, int(row.get("quantity") or 1))
        state = "expired" if status == "EXPIRED" else \
            _LEDGER_EXIT.get(str(row.get("exit_reason") or "").upper(), "closed")
        out = {"status": state, "basis": "ledger", "closed_at": row.get("exit_time"),
               "as_of": row.get("exit_time")}
        if state == "expired":
            out["settled"] = facts["expiration"]
            if prev.get("basis") == "ledger" and prev.get("status") == "expired" \
                    and _finite(prev.get("spot")):
                out["spot"], out["move_pct"] = prev["spot"], prev.get("move_pct")
    else:
        return None
    if withheld:
        out.pop("target", None)
        out["withheld"] = True
    else:
        out["pnl"], out["pnl_pct"] = round(pnl, 2), _pct(facts, pnl)
    return out


def _from_ledger(i, ledger, withhold_single):
    """``i``'s Ledger result, or None (no Ledger read, no row, nothing to show)."""
    if not ledger or not i.get("legs") or not i.get("posted"):
        return None
    row = ledger.get(ledger_key(i.get("symbol"), i.get("posted")))
    if not isinstance(row, dict):
        return None
    return ledger_result(_facts_of(i), row, i.get("result"),
                         withhold_single=withhold_single)


def _stock_beside(i, r, quotes, closes):
    """Put the stock price on Ledger result ``r``: the latest quote while it is
    open, the expiry-day close once it has expired. A missing one keeps the last."""
    facts = _facts_of(i)
    price = None
    if r["status"] == "open":
        price = _finite((quotes or {}).get(i["symbol"]))
    elif r["status"] == "expired" and r.get("spot") is None:
        price = _finite((closes or {}).get((i["symbol"], i["expiration"])))
    if price:
        r["spot"], r["move_pct"] = round(price, 2), _move(facts, price)
    return r


def apply_ledger(manifest, ledger, withhold_single=True) -> dict:
    """PURE. ``manifest`` with every idea that has a Ledger result showing it (no
    stock price yet). Run before ``due`` so a refresh asks only for what the
    Ledger results still need."""
    for d in _valid_days(manifest):
        for i in d["ideas"]:
            r = _from_ledger(i, ledger, withhold_single)
            if r is not None:
                i["result"] = r
    return manifest


# ── The ideas' performance by period (the page's tile) ───────────────────────
# The figures are the EOD Report's own: when a report is generated the webgui
# sends its "Trade ideas - performance" rows (``webgui/pages/eod.py``
# ``idea_performance``) on ``cmd:options`` and ``set_performance`` writes them
# into the manifest. Nothing here counts a trade, so the tile and the report
# cannot disagree; a result refresh leaves the block as it is.
PERIODS = ("daily", "weekly", "mtd", "ytd")


def _count(v):
    n = _finite(v)
    return int(n) if n is not None and n >= 0 and n == int(n) else None


def clean_performance(raw):
    """PURE. ``raw`` as the manifest block ``{"as_of": day, "periods": {...}}``,
    or None when it is not one: a bad day, a missing period, a realized figure
    that is no number, a count that is no whole number. ``win_rate`` is a
    fraction 0..1 or None."""
    periods = raw.get("periods") if isinstance(raw, dict) else None
    if not isinstance(periods, dict) or not _DAY_RE.match(str(raw.get("as_of") or "")):
        return None
    out = {}
    for k in PERIODS:
        p = periods.get(k)
        if not isinstance(p, dict):
            return None
        realized = _finite(p.get("realized"))
        counts = [_count(p.get(c)) for c in ("closed", "wins", "losses")]
        if realized is None or None in counts:
            return None
        rate = _finite(p.get("win_rate"))
        out[k] = {"realized": round(realized, 2), "closed": counts[0],
                  "wins": counts[1], "losses": counts[2],
                  "win_rate": round(rate, 4) if rate is not None and 0 <= rate <= 1
                  else None}
    return {"as_of": str(raw["as_of"]), "periods": out}


def set_performance(raw, *, root=None) -> bool:
    """Write the EOD Report's idea totals into the manifest. False, and nothing
    written, when ``raw`` is not a performance block, there is no manifest, or
    the manifest already holds a LATER day's (a replayed command). Never raises."""
    try:
        perf = clean_performance(raw)
        if perf is None:
            return False
        path = (pathlib.Path(root) if root is not None else SITE_ROOT) / MANIFEST
        with _LOCK:
            manifest = _read_manifest(path)
            if not isinstance(manifest, dict):
                return False
            old = manifest.get("performance")
            if isinstance(old, dict) and str(old.get("as_of") or "") > perf["as_of"]:
                return False
            if old != perf:
                manifest["performance"] = perf
                _write_atomic(path, json.dumps(manifest, indent=1).encode("utf-8"))
            return True
    except Exception:  # noqa: BLE001 -- a site write must never cost the command lane
        _degrade.degraded("options.site_ideas.performance")
        return False


def _ledger_backed(i):
    return (i.get("result") or {}).get("basis") == "ledger"


# ── Which ideas a refresh touches ────────────────────────────────────────────
_FINAL = ("target", "stop", "trail", "expired", "closed")
# Settle only once the bars have been scanned to within this of the close (so a
# late target hit is not missed), or give up waiting after GIVE_UP.
SCAN_COMPLETE_SLACK = _dt.timedelta(minutes=15)
GIVE_UP = _dt.timedelta(days=1)


def _facts_of(i):
    return {k: i.get(k) for k in ("legs", "type", "expiration", "entry_cash",
                                  "max_loss", "max_profit", "spot", "posted")}


def _measurable(i):
    return bool(i.get("legs")) and bool(i.get("posted")) \
        and (i.get("result") or {}).get("status") not in _FINAL


def _since(i):
    return _dt.datetime.fromisoformat(i.get("checked_to") or i["posted"])


def due(manifest, now):
    """``(symbols to quote, {(symbol, expiration)} past expiry, {symbol: earliest
    time its bars are needed from})`` for a refresh. An idea showing its Ledger
    result needs no bars: a quote while it is open, its expiry close once."""
    quotes, settle, since = set(), set(), {}
    for d in _valid_days(manifest):
        for i in d["ideas"]:
            if _ledger_backed(i):
                r = i["result"]
                if r.get("status") == "open":
                    quotes.add(i["symbol"])
                elif r.get("status") == "expired" and r.get("spot") is None:
                    settle.add((i["symbol"], i["expiration"]))
                continue
            if not _measurable(i):
                continue
            sym = i["symbol"]
            start = _since(i)
            if i.get("spot") is None:                   # the entry price is missing
                start = min(start, _dt.datetime.fromisoformat(i["posted"])
                            - PRICE_AT_MAX_GAP)
            since[sym] = min(since.get(sym, start), start)
            if now >= _settlement(i["expiration"]):
                settle.add((sym, i["expiration"]))
            else:
                quotes.add(sym)
    return quotes, settle, since


# Schwab's minute history takes periodType=day with period in {1,2,3,4,5,10}.
_MINUTE_PERIODS = (1, 2, 3, 4, 5, 10)


def minute_days(since, now):
    """The smallest period Schwab accepts that reaches back to ``since``."""
    need = (now.date() - since.astimezone(_CT).date()).days + 1
    return next((p for p in _MINUTE_PERIODS if p >= need), _MINUTE_PERIODS[-1])


def apply_results(manifest, quotes, closes, candles, now, ledger=None, *,
                  withhold_single=True) -> dict:
    """PURE. The manifest after one refresh. An idea with a Ledger result in
    ``ledger`` (``{ledger_key: row}``) shows it, whatever the model said before;
    one already showing a Ledger result keeps it when the Ledger could not be read
    (``ledger`` None). Every other idea is modelled: fill a missing entry price
    from the bars, solve the entry IV once, scan the new bars for a target or
    stop, then settle an expired idea or model an open one. A modelled target,
    stop or expiry is FINAL. A missing quote or close leaves the previous result
    alone."""
    days = _valid_days(manifest)
    for d in days:
        for i in d["ideas"]:
            r = _from_ledger(i, ledger, withhold_single)
            if r is not None:
                i["result"] = _stock_beside(i, r, quotes, closes)
                continue
            if _ledger_backed(i) or not _measurable(i):
                continue
            posted = _dt.datetime.fromisoformat(i["posted"])
            bars = candles.get(i["symbol"]) or []
            if i.get("spot") is None:
                i["spot"] = price_at(bars, posted)
            facts = _facts_of(i)
            if not i.get("iv") and i.get("spot"):
                i["iv"] = solve_iv(facts)
            iv = i.get("iv")
            if iv:
                hit, last = scan(facts, iv, bars, _since(i), now)
                if last > _since(i):
                    i["checked_to"] = last.isoformat(timespec="seconds")
                if hit:
                    i["result"] = hit
                    continue
            settle_at = _settlement(i["expiration"])
            if now >= settle_at:
                complete = (not iv or _since(i) >= settle_at - SCAN_COMPLETE_SLACK
                            or now >= settle_at + GIVE_UP)
                close = _finite(closes.get((i["symbol"], i["expiration"])))
                if complete and close:
                    i["result"] = _expired(facts, close, now)
                continue
            last_quote = _finite(quotes.get(i["symbol"]))
            if last_quote:
                i["result"] = _open(facts, iv, last_quote, now)
    out = dict(manifest) if isinstance(manifest, dict) else {}
    out["days"] = days
    return out


def _read_ledger(ledger_fn):
    """``ledger_fn()``, or None when there is none or it fails (each idea then
    keeps the result it shows)."""
    if ledger_fn is None:
        return None
    try:
        return ledger_fn()
    except Exception:  # noqa: BLE001 -- a Ledger read must never cost the refresh
        log.warning("trade idea: Paper Ledger read failed", exc_info=True)
        return None


def _changed(before, after) -> int:
    return sum(1 for d0, d1 in zip(_valid_days(before), after["days"])
               for a, b in zip(d0["ideas"], d1["ideas"])
               if a.get("result") != b.get("result"))


def _stamp_live(manifest, live_sec):
    """``manifest`` carrying ``live_sec``: how often the page re-reads it while a
    trade is open (0 = it does not). None leaves whatever it says."""
    if live_sec is not None:
        manifest["live_sec"] = max(0, int(live_sec))
    return manifest


def refresh_ledger(ledger_fn, *, root=None, live_sec=None) -> int:
    """The LIGHT pass: every idea's Ledger result re-read (with the live marks
    ``ledger_fn`` folds in) and the manifest and the trade pages rewritten where it
    moved. No quote, candle or close is fetched, so it can run every
    ``[site] live_sec``; the stock price beside an open result keeps the one the
    last full ``refresh`` read. Returns the ideas whose result changed. Never
    raises."""
    try:
        path = (pathlib.Path(root) if root is not None else SITE_ROOT) / MANIFEST
        with _LOCK:
            manifest = _read_manifest(path)
            ledger = _read_ledger(ledger_fn)
            if not ledger or not _valid_days(manifest):
                return 0
            before = json.loads(json.dumps(manifest))
            withhold = _withhold_single()
            out = _stamp_live(apply_ledger(json.loads(json.dumps(manifest)), ledger,
                                           withhold), live_sec)
            out = {**out, "days": _valid_days(out)}
            if out != before:
                _write_atomic(path, json.dumps(out, indent=1).encode("utf-8"))
            _sync_pages(path.parent, out, ledger, withhold)
            return _changed(before, out)
    except Exception:  # noqa: BLE001 -- a result refresh must never break the scheduler
        log.warning("trade idea: site live refresh failed", exc_info=True)
        return 0


def refresh(quote_fn, close_fn, now, *, root=None, minutes_fn=None, ledger_fn=None,
            live_sec=None) -> int:
    """Recompute every open idea's result and rewrite the manifest.

    ``ledger_fn() -> {ledger_key: Ledger row}`` is read first (one read of the
    book); an idea with a Ledger result shows it. ``quote_fn(symbols) -> {symbol:
    last}`` is ONE batched call; ``minutes_fn(symbol, days) -> raw 1-minute
    candles`` runs once per symbol with modelled open ideas; ``close_fn(symbol,
    day) -> close`` once per expired idea. ``live_sec`` is stamped on the manifest
    for the page (``refresh_ledger``). Returns the number of ideas whose result
    changed. Never raises."""
    try:
        path = (pathlib.Path(root) if root is not None else SITE_ROOT) / MANIFEST
        with _LOCK:
            manifest = _read_manifest(path)
            before = json.loads(json.dumps(manifest))
            ledger = _read_ledger(ledger_fn)
            withhold = _withhold_single() if ledger else True
            work = _stamp_live(apply_ledger(json.loads(json.dumps(manifest)), ledger,
                                            withhold), live_sec if _valid_days(manifest) else None)
            symbols, settle, since = due(work, now)
            if not symbols and not settle and work == before:
                _sync_pages(path.parent, work, ledger, withhold)
                return 0
            quotes = quote_fn(sorted(symbols)) if symbols else {}
            candles = ({s: minutes_fn(s, minute_days(t, now)) for s, t in sorted(since.items())}
                       if minutes_fn and since else {})
            closes = {(s, e): close_fn(s, e) for s, e in sorted(settle)}
            out = apply_results(work, quotes or {}, closes, candles, now, ledger,
                                withhold_single=withhold)
            n = _changed(before, out)
            if out != before:
                _write_atomic(path, json.dumps(out, indent=1).encode("utf-8"))
            _sync_pages(path.parent, out, ledger, withhold)
            return n
    except Exception:  # noqa: BLE001 -- a result refresh must never break the scheduler
        log.warning("trade idea: site result refresh failed", exc_info=True)
        return 0


# ── Schwab /pricehistory candles (raw: epoch-ms stamps) ─────────────────────
# Read raw rather than through proxy_client's DataFrame helpers, whose datetime
# column is NAIVE UTC (the documented trap). Daily candles are stamped midnight
# Central, so the Central date of the stamp is the session date.
PRICE_AT_MAX_GAP = _dt.timedelta(minutes=15)


def _candle_time(c):
    try:
        return _dt.datetime.fromtimestamp(int(c["datetime"]) / 1000, _CT)
    except (TypeError, ValueError, KeyError, OverflowError, OSError):
        return None


def close_on(candles, day):
    """The close of the daily candle for ``day`` (YYYY-MM-DD), or None."""
    for c in candles or ():
        t = _candle_time(c) if isinstance(c, dict) else None
        if t is not None and f"{t:%Y-%m-%d}" == day:
            return _finite(c.get("close"))
    return None


def price_at(candles, when):
    """The close of the last minute bar at or before ``when`` - None when there is
    none, or it is more than PRICE_AT_MAX_GAP old (not the price at the post)."""
    best = None
    for c in candles or ():
        t = _candle_time(c) if isinstance(c, dict) else None
        if t is not None and t <= when and (best is None or t > best[0]):
            best = (t, _finite(c.get("close")))
    if best is None or when - best[0] > PRICE_AT_MAX_GAP:
        return None
    return best[1]


def _valid_idea(i) -> bool:
    return (isinstance(i, dict) and isinstance(i.get("time"), str)
            and all(isinstance(i.get(k), str) and _REF_RE.match(i[k])
                    for k in ("img", "full")))


def _valid_days(manifest) -> list:
    """The old manifest's days, each cleaned; anything malformed is dropped."""
    days = manifest.get("days") if isinstance(manifest, dict) else None
    out = []
    for d in days if isinstance(days, list) else ():
        if not (isinstance(d, dict) and isinstance(d.get("date"), str)
                and _DAY_RE.match(d["date"]) and isinstance(d.get("ideas"), list)):
            continue
        out.append({"date": d["date"], "ideas": [i for i in d["ideas"] if _valid_idea(i)]})
    return out


def merge_manifest(manifest, day, new_entry, keep_days, updated) -> dict:
    """PURE. The manifest after ``new_entry`` posts on ``day``.

    A re-post of one slot (same ``full``) replaces, never duplicates. Ideas and
    days run newest first; only the newest ``keep_days`` days survive. A day
    exists only because something posted on it, so this needs no holiday list."""
    by_date = {d["date"]: d["ideas"] for d in _valid_days(manifest)}
    ideas = [i for i in by_date.get(day, []) if i.get("full") != new_entry.get("full")]
    ideas.append(new_entry)
    by_date[day] = sorted(ideas, key=lambda i: i["time"], reverse=True)
    dates = sorted(by_date, reverse=True)[:max(1, int(keep_days))]
    return {"updated": updated, "days": [{"date": d, "ideas": by_date[d]} for d in dates]}


def webp_copy(png, width=WEB_WIDTH):
    """A ``width``-wide WebP of the card, or None when it cannot be made."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(png)) as im:
            im = im.convert("RGB")
            if im.width > width:
                im = im.resize((width, round(im.height * width / im.width)),
                               Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=WEBP_QUALITY, method=6)
            return buf.getvalue()
    except Exception:  # noqa: BLE001 -- the PNG is still published
        log.warning("trade idea: WebP copy failed", exc_info=True)
        return None


def _read_manifest(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 -- a broken manifest is rebuilt, not fatal
        log.warning("trade idea: %s unreadable - starting a new one", path)
        return None


def read_manifest(root=None):
    """The published ``ideas.json`` (or None), read under the same lock as a write."""
    root = pathlib.Path(root) if root is not None else SITE_ROOT
    with _LOCK:
        return _read_manifest(root / MANIFEST)


def _write_atomic(path, data: bytes):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)          # served by Caddy, a different user
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def _prune(ideas_dir, keep):
    """Delete ``ideas/<YYYY-MM-DD>`` folders not in ``keep``. Nothing else."""
    for p in ideas_dir.iterdir():
        if p.is_dir() and _DAY_RE.match(p.name) and p.name not in keep:
            shutil.rmtree(p, ignore_errors=True)


def _png_size(png):
    """``(width, height)`` of the PNG bytes, or None when they do not decode."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(png)) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return None


def _social_card(row, idea, png, root):
    """Add the social card's three fields to ``row``: a JPEG beside the PNG (what
    Instagram takes), the card's own facts and its shape. Each is best-effort and
    left OUT on a failure; the post never depends on any of them."""
    # The shape comes from the PNG itself, so a card_facts failure cannot hide it.
    if _png_size(png) == (2400, 1260):
        row["shape"] = "wide"
    try:
        from services.options_svc import trade_idea_card
        row["card"] = json.loads(json.dumps(trade_idea_card.card_facts(idea)))
    except Exception:  # noqa: BLE001 -- the card and its PNG still publish
        _degrade.degraded("options.site_ideas.card_facts")
        row.pop("card", None)
    try:
        jpg = _card_draw.jpeg_from_png(png, _social_cards.config()["cards"]["jpeg_quality"])
        if jpg:
            rel = row["full"][:-len(".png")] + ".jpg"
            _write_atomic(root / rel, jpg)
            row["jpg"] = rel
    except Exception:  # noqa: BLE001 -- a missing JPEG leaves ``jpg`` out
        _degrade.degraded("options.site_ideas.jpeg")
        row.pop("jpg", None)


def card_rows(manifest) -> list:
    """One ``social_cards.row`` per posted idea that has a JPEG, newest first.

    A row from before the JPEG existed has no ``jpg`` and is left out: there is no
    file for the Social page to offer. ``at`` is the post time."""
    out = []
    days = manifest.get("days") if isinstance(manifest, dict) else None
    for d in days if isinstance(days, list) else ():
        if not isinstance(d, dict) or not isinstance(d.get("ideas"), list):
            continue
        for i in d["ideas"]:
            if not (isinstance(i, dict) and isinstance(i.get("jpg"), str)
                    and _REF_RE.match(i["jpg"]) and _valid_idea(i)):
                continue
            posted = i.get("posted")
            at = posted if isinstance(posted, str) and posted else f"{d.get('date')}T{i['time']}:00"
            stem = i["full"].rsplit("/", 1)[-1][:-len(".png")]
            out.append(_social_cards.row(
                _social_cards.idea_key(d.get("date"), stem), "idea", at,
                f"{i.get('symbol', '')} {i.get('label', '')}".strip(),
                i.get("alt", ""), f"https://{repo_paths.SITE_HOST}/ideas.html",
                i["full"], i["jpg"],
                **_social_posts.idea_posts(
                    i.get("alt", ""), i.get("symbol"),
                    f"https://{repo_paths.SITE_HOST}/{i.get('page') or 'ideas.html'}",
                    at, i.get("expiration"))))
    return out


def publish(idea, png, caption_text, now, *, root=None, keep_days=6, approx=False,
            glow_min=0) -> bool:
    """Write the card, its web copy and the manifest into the site tree.

    The manifest row also carries the idea's entry facts (``entry_facts``) so its
    result can be refreshed. ``glow_min`` above 0 stamps the manifest's
    ``new_until``: ``now`` plus that many minutes, while which the Desk's Trade
    idea button glows (``[site] new_glow_min``). Never raises; False when nothing
    usable was written."""
    try:
        with _LOCK:
            return _publish(idea, png, caption_text, now, root, keep_days, approx,
                            glow_min)
    except Exception:  # noqa: BLE001 -- a site write must never cost a post
        log.warning("trade idea: site publish failed", exc_info=True)
        return False


def _publish(idea, png, caption_text, now, root, keep_days, approx, glow_min=0):
    root = pathlib.Path(root) if root is not None else SITE_ROOT
    row = entry(idea.get("symbol"), idea.get("label"), idea.get("grade"),
                caption_text, now)
    row.update(entry_facts(idea, approx=approx, posted=now))
    full = root / row["full"]
    full.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(full, png)
    _social_card(row, idea, png, root)
    web = webp_copy(png)
    if web:
        _write_atomic(root / row["img"], web)
    else:
        row["img"] = row["full"]
    _trade_page(row, png, root)
    path = root / MANIFEST
    old = _read_manifest(path)
    manifest = merge_manifest(old, f"{now:%Y-%m-%d}", row,
                              keep_days, now.isoformat(timespec="seconds"))
    if isinstance(old, dict) and isinstance(old.get("performance"), dict):
        manifest["performance"] = old["performance"]     # the page's tile stays up
    if glow_min and glow_min > 0:
        manifest["new_until"] = (now + _dt.timedelta(minutes=glow_min)).isoformat(
            timespec="seconds")
    _write_atomic(path, json.dumps(manifest, indent=1).encode("utf-8"))
    _prune(root / IDEAS_DIR, {d["date"] for d in manifest["days"]})
    return True


# ── the trade's own page (trade_pages.py) ────────────────────────────────────
# Imported inside each function: trade_pages imports this module.

def _trade_page(row, png, root):
    """Write the idea's page and mark it open; ``row`` gains ``page``. Best-effort:
    a page that cannot be written leaves ``page`` out and the post lands."""
    from services.options_svc import trade_pages
    try:
        if trade_pages.write(root, row, png) is None:
            return
        pid = trade_pages.page_id(row)
        row["page"] = f"{trade_pages.TRADE_DIR}/{pid}/"
        ids = trade_pages.open_ids(root)
        if pid not in ids:
            trade_pages.set_open(root, ids + [pid])
        trade_pages.write_sitemap(root)
    except Exception:  # noqa: BLE001 -- a page must never cost a post
        _degrade.degraded("options.site_ideas.trade_page")
        row.pop("page", None)


def page_address(row, root=None):
    """The address of ``row``'s page when it is on disk, else None."""
    from services.options_svc import trade_pages
    root = pathlib.Path(root) if root is not None else SITE_ROOT
    pid = trade_pages.page_id(row)
    if pid is None or not (root / trade_pages.TRADE_DIR / pid / trade_pages.PAGE).is_file():
        return None
    return trade_pages.address(pid)


def _sync_pages(root, manifest, ledger, withhold):
    """Bring every page whose result may move up to date. Never raises.

    A page whose idea is in the manifest takes its row as it now is. One that has
    left it (``keep_days``) takes its Ledger row's result; with the Ledger read
    and no row for it, nothing will move it again, so it is marked ``untracked``
    and finalised. An unreadable Ledger (``ledger`` None) finalises nothing."""
    from services.options_svc import trade_pages
    try:
        open_now = trade_pages.open_ids(root)
        keep, in_manifest = [], set()
        # The page re-reads its trade.json as often as the list re-reads the
        # manifest, so each row carries the manifest's cadence.
        live = {"live_sec": manifest["live_sec"]} if "live_sec" in (manifest or {}) else {}
        for d in _valid_days(manifest):
            for i in d["ideas"]:
                pid = trade_pages.page_id(i)
                if not pid or not i.get("page"):
                    continue
                in_manifest.add(pid)
                trade_pages.rewrite(root, pid, {**trade_pages.page_row(i, pid), **live})
                lrow = (ledger or {}).get(ledger_key(i.get("symbol"), i.get("posted")))
                if pid in open_now and not trade_pages.is_final(
                        i, in_manifest=True, ledger_row=lrow):
                    keep.append(pid)
        for pid in open_now:
            if pid in in_manifest:
                continue
            r = trade_pages.read_row(root, pid)
            if r is None:
                continue
            if ledger is None:
                keep.append(pid)
                continue
            lrow = ledger.get(ledger_key(r.get("symbol"), r.get("posted")))
            if isinstance(lrow, dict):
                res = ledger_result(_facts_of(r), lrow, r.get("result"),
                                    withhold_single=withhold)
                if res is not None:
                    r["result"] = res
            final = trade_pages.is_final(r, in_manifest=False, ledger_row=lrow)
            if final and not isinstance(lrow, dict):
                r["untracked"] = True
            trade_pages.rewrite(root, pid, {**r, **live})
            if not final:
                keep.append(pid)
        if keep != open_now:
            trade_pages.set_open(root, keep)
    except Exception:  # noqa: BLE001 -- the manifest is already written
        _degrade.degraded("options.site_ideas.sync_pages")
