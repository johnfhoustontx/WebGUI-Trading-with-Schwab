"""Replay the trade-idea context rules over past ideas, from a backup.

    python tools/idea_context_compare.py replay --backup E:/TradingBackups/<dir>
    python tools/idea_context_compare.py compare --backup E:/TradingBackups/<dir>

``compare`` sets the hourly idea beside the vetted shadow pick, slot by slot, from
``idea_context.db`` and the trade book (see ``compare``).

For each CLOSED ``trade_idea`` / ``idea_shadow`` row it rebuilds what the context
check could have read the PRIOR session (the last date before the entry day, so no
reading from the entry day's own close leaks in), asks
``services.options_svc.idea_context.verdict`` and prints, per rule and per state,
how the trades did in R (realized P&L over max loss). Design:
docs/plans/2026-12-19-trade-idea-market-context-design.md ("Measuring it").

States: ``fired`` (the rule's condition held, switched on or not), ``absent`` (its
own inputs could not be read) and ``passed`` (judged, did not fire).

NOT reconstructible from a backup, so those rules always report ``absent``: the
Opportunity Board and dealer positioning (``board``), the regime filter's verdict,
the market read's rows and the regime key (``regime_verdict``, ``market_read``,
``regime_key``), and the bought / sold sides behind a contract alert (``sides``: a
uoa / big_delta alert is no reading; only crossovers read). A sector's rotation
quadrant is not stored either; the sector's day move is the PRIOR session's, since
the backup has daily bars only.

Read-only: every store is opened ``mode=ro&immutable=1``. Run it on a COPY of the
backup, never on the live files.
"""
import argparse
import math
import sqlite3
import sys
import tomllib
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root
from services.options_svc import idea_context  # noqa: E402
from shared import paper_limits  # noqa: E402

SOURCES = ("trade_idea", "idea_shadow")

#: GICS sector name (``config/sectors.toml``'s vocabulary) -> its sector ETF.
SECTOR_ETF = {
    "Information Technology": "XLK", "Health Care": "XLV", "Financials": "XLF",
    "Consumer Discretionary": "XLY", "Consumer Staples": "XLP", "Energy": "XLE",
    "Industrials": "XLI", "Materials": "XLB", "Real Estate": "XLRE",
    "Utilities": "XLU", "Communication Services": "XLC",
}

_BEAR = {"BEAR_PUT", "LONG_PUT"}
_BULL = {"BULL_CALL", "LONG_CALL"}

#: Per rule: does the rule have its OWN inputs for this idea? (A layer can read
#: ``pass`` while one rule inside it could not be judged.)
_JUDGEABLE = {
    "regime_opposes": lambda ctx, d: False,
    "state_leans_against": lambda ctx, d: bool(ctx.get("prior_state")) and d != 0,
    "stressed_no_short_premium": lambda ctx, d: False,
    "broad_market_opposes": lambda ctx, d: False,
    "breadth_opposes": lambda ctx, d: ctx.get("prior_up_share") is not None and d != 0,
    "sector_opposes": None,       # decided from the sector layer's own state
    "board_trend_opposes": lambda ctx, d: False,
    "short_premium_below_flip": lambda ctx, d: False,
    "flow_opposes": None,         # decided from the flow layer's own state
}


def bias_of(strategy):
    s = (strategy or "").upper()
    return "bearish" if s in _BEAR else "bullish" if s in _BULL else "neutral"


def prior_session(days, day):
    """The last date in ``days`` strictly before ``day``, or None."""
    before = [d for d in days if d < day]
    return max(before) if before else None


def r_multiple(pnl, loss):
    if pnl is None or loss is None or not loss > 0:
        return None
    return pnl / loss


def t_day(rows):
    """Mean of the per-day mean R over its standard error; None under 3 days."""
    by_day = {}
    for r in rows:
        by_day.setdefault(r["entry_day"], []).append(r["R"])
    means = [sum(v) / len(v) for v in by_day.values()]
    n = len(means)
    if n < 3:
        return None
    mu = sum(means) / n
    sd = math.sqrt(sum((m - mu) ** 2 for m in means) / (n - 1))
    return None if sd == 0 else mu / (sd / math.sqrt(n))


def _ro(path):
    p = Path(path)
    if not p.exists():
        return None
    return sqlite3.connect(f"file:{p.as_posix()}?mode=ro&immutable=1", uri=True)


def _rows(conn, sql, args=()):
    if conn is None:
        return []
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []


def _sectors(backup, repo_root):
    p = Path(backup) / "config/sectors.toml"
    if not p.exists():
        p = repo_root / "config/sectors.toml"
    with open(p, "rb") as f:
        return tomllib.load(f).get("sectors", {})


class _Stores:
    """Everything the replay reads from the backup, loaded once."""

    def __init__(self, backup):
        b = Path(backup)
        self.trades = _ro(b / "options-scanner/data/trades.db")
        state = _ro(b / "sentiment-dashboard/data/market_state.db")
        self.state = dict(_rows(state, "SELECT date, committed_state FROM market_state"))
        mom = _ro(b / "sentiment-dashboard/data/momentum.db")
        self.pct = {(d, lvl, s): p for d, lvl, s, p in _rows(
            mom, "SELECT session_date, level, symbol, percentile FROM momentum_scores")}
        self.bars = {}
        for sym, d, c in _rows(mom, "SELECT symbol, date, close FROM daily_bars "
                                    "WHERE symbol IN (%s)" % ",".join(
                                        "?" * len(SECTOR_ETF)), tuple(SECTOR_ETF.values())):
            self.bars.setdefault(sym, {})[d] = c
        br = _ro(b / "shared/data/breadth.db")
        self.up = dict(_rows(br, "SELECT day, value FROM daily WHERE series='nyse_up_share'"))
        self.spy = dict(_rows(br, "SELECT day, value FROM daily WHERE series='spy_close'"))
        self.alerts = _rows(_ro(b / "services/options_svc/data/alert_log.db"),
                            "SELECT alert_id, ts, symbol, type, side FROM alerts "
                            "ORDER BY ts")
        self.sector_map = _sectors(b, Path(__file__).resolve().parents[1])


def _sector_day_pct(st, etf, prior):
    bars = st.bars.get(etf) or {}
    if prior not in bars:
        return None
    before = prior_session(list(bars), prior)
    if before is None or not bars[before]:
        return None
    return (bars[prior] / bars[before] - 1.0) * 100.0


def _context(st, sym, prior, entry_ts, window_min):
    sector = st.sector_map.get(sym)
    etf = SECTOR_ETF.get(sector)
    readings = {}
    if etf and prior:
        readings[sector] = {"day_pct": _sector_day_pct(st, etf, prior),
                            "momentum_pct": st.pct.get((prior, "sector", etf)),
                            "quadrant": None}
    mine = [{"alert_id": a, "type": t, "side": s} for a, ts, y, t, s in st.alerts
            if y in (sym, "$" + sym) and entry_ts - window_min * 60 < ts <= entry_ts]
    return {
        "prior_state": st.state.get(prior) if prior else None,
        "prior_up_share": st.up.get(prior) if prior else None,
        "stock_momentum": {sym: st.pct.get((prior, "stock", sym))} if prior else {},
        "sector_of": {sym: sector} if sector else {},
        "sector_readings": readings,
        "alerts": {sym: mine},
        "sides": {},                      # not in a backup: contract alerts are no reading
        "board": None, "regime_verdict": None, "market_read": None, "regime_key": None,
        "current_state": None,
    }


def replay(backup_dir, cfg):
    """One row per closed idea trade: ``trade_id, entry_day, R, verdict`` (plus
    ``absent``, the rules whose own inputs were missing). A shadow copy of a posted
    idea is counted once: see ``replay_counted``."""
    return replay_counted(backup_dir, cfg)[0]


def replay_counted(backup_dir, cfg):
    """``(rows, dropped)``: ``dropped`` counts ``idea_shadow`` rows removed because a
    ``trade_idea`` row has the same symbol, strategy, expiration and entry day (the
    same trade booked twice); the ``trade_idea`` copy is the one kept."""
    st = _Stores(backup_dir)
    conn = st.trades
    q = ("SELECT trade_id, symbol, strategy, entry_time, realized_pnl, max_loss_total, "
         "entry_vega, source, expiration FROM trades WHERE source IN (%s) AND UPPER(status) != 'OPEN'"
         % ",".join("?" * len(SOURCES)))
    sessions = sorted(set(st.state) | set(st.up))
    window = cfg.get("flow_window_min", 60)
    out = []
    fetched = [x for x in _rows(conn, q, SOURCES)
               if r_multiple(x[4], x[5]) is not None and x[3]]
    posted = {(x[1], x[2], x[8], x[3][:10]) for x in fetched if x[7] == "trade_idea"}
    dropped = 0
    for tid, sym, strat, et, pnl, loss, vega, _src, exp in fetched:
        r = r_multiple(pnl, loss)
        day = et[:10]
        if _src == "idea_shadow" and (sym, strat, exp, day) in posted:
            dropped += 1
            continue
        entry_ts = datetime.fromisoformat(et).timestamp()
        prior = prior_session(sessions, day)
        ctx = _context(st, sym, prior, entry_ts, window)
        idea = {"symbol": sym, "bias": bias_of(strat), "position_vega": vega,
                "type": strat}
        v = idea_context.verdict(idea, ctx, cfg)
        d = idea_context.direction(idea)
        absent = set()
        for rule, layer in idea_context.RULE_LAYER.items():
            judge = _JUDGEABLE[rule]
            if v["layers"][layer] == "absent" or (judge is not None and not judge(ctx, d)):
                absent.add(rule)
        out.append({"trade_id": tid, "entry_day": day, "R": r, "verdict": v,
                    "absent": absent, "symbol": sym, "source": _src,
                    "bias": idea["bias"]})
    return out, dropped


def _state(row, rule):
    if any(f["rule"] == rule for f in row["verdict"]["fired"]):
        return "fired"
    return "absent" if rule in row.get("absent", ()) else "passed"


def _stats(rows):
    rs = [r["R"] for r in rows]
    n = len(rs)
    return {"n": n, "days": len({r["entry_day"] for r in rows}),
            "mean_r": sum(rs) / n if n else None,
            "win_pct": 100.0 * sum(1 for x in rs if x > 0) / n if n else None,
            "t_day": t_day(rows)}


def rule_table(rows):
    """Per rule and per state (fired / passed / absent): n, days, mean_r, win_pct, t_day."""
    out = []
    for rule in idea_context.RULE_LAYER:
        for state in ("fired", "passed", "absent"):
            out.append({"rule": rule, "state": state,
                        **_stats([r for r in rows if _state(r, rule) == state])})
    return out


def _cell(x, spec):
    return "-" if x is None else format(x, spec)


def spy_below_average(backup_dir, days, window=20):
    """``(below, known)``: on how many of ``days`` the PRIOR session's SPY close sat
    below the mean of its last ``window`` closes (out of those days it could be read)."""
    st = _Stores(backup_dir)
    closes = sorted(st.spy.items())
    below = known = 0
    for day in sorted(set(days)):
        hist = [c for d, c in closes if d < day]
        if len(hist) < window:
            continue
        known += 1
        below += hist[-1] < sum(hist[-window:]) / window
    return below, known


def render(rows, cfg, backup_dir, dropped=0):
    days = sorted({r["entry_day"] for r in rows})
    below, known = spy_below_average(backup_dir, days)
    lines = ["# Idea context replay", "",
             f"Trades: {len(rows)} distinct closed ideas ({dropped} `idea_shadow` duplicates of a "
             f"posted `trade_idea` removed: same symbol, strategy, expiration and entry day), entry days {days[0] if days else '-'} to "
             f"{days[-1] if days else '-'} ({len(days)} days).", "",
             f"SPY (prior session) was below its 20-day average on {below} of {known} "
             f"readable entry days, so every rule is judged in one market regime.", "",
             "Not reconstructible from a backup, so these report `absent`: the Opportunity "
             "Board and dealer positioning, the regime filter, the market read, the regime "
             "key, and contract-alert sides (a uoa / big_delta alert is no reading; only "
             "crossovers read). Sector day move is the prior session's.", "",
             f"Switched on in this config: "
             f"{', '.join(k for k, v in cfg['rules'].items() if v) or 'none'}.", "",
             "| rule | state | n | days | mean R | win % | t (day) |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for t in rule_table(rows):
        lines.append(f"| {t['rule']} | {t['state']} | {t['n']} | {t['days']} | "
                     f"{_cell(t['mean_r'], '+.3f')} | {_cell(t['win_pct'], '.0f')} | "
                     f"{_cell(t['t_day'], '+.2f')} |")
    vet = [r for r in rows if r["verdict"]["vetoed"]]
    keep = [r for r in rows if not r["verdict"]["vetoed"]]
    lines += ["", "| shipped rules | n | days | mean R | win % | t (day) |",
              "|---|---:|---:|---:|---:|---:|"]
    for name, grp in (("vetoed", vet), ("kept", keep), ("all", rows)):
        s = _stats(grp)
        lines.append(f"| {name} | {s['n']} | {s['days']} | {_cell(s['mean_r'], '+.3f')} | "
                     f"{_cell(s['win_pct'], '.0f')} | {_cell(s['t_day'], '+.2f')} |")
    bear_v = [r for r in vet if r["bias"] == "bearish"]
    bear_k = [r for r in keep if r["bias"] == "bearish"]
    lines += ["", "| bearish ideas only | n | days | mean R | win % | t (day) |",
              "|---|---:|---:|---:|---:|---:|"]
    for name, grp in (("vetoed", bear_v), ("kept", bear_k)):
        s = _stats(grp)
        lines.append(f"| {name} | {s['n']} | {s['days']} | {_cell(s['mean_r'], '+.3f')} | "
                     f"{_cell(s['win_pct'], '.0f')} | {_cell(s['t_day'], '+.2f')} |")
    return "\n".join(lines)


def _ro_slots(backup):
    """Every slot of the backup's ``idea_context.db``, read-only (``mode=ro&immutable=1``)."""
    import json
    conn = _ro(Path(backup) / "services/options_svc/data/idea_context.db")
    if conn is None:
        return []
    try:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM slots ORDER BY slot_at")]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    for r in rows:
        try:
            v = json.loads(r.get("hourly_verdict_json") or "null")
        except ValueError:
            v = None
        r["fired"] = [f.get("rule") for f in (v or {}).get("fired", ())]
    return rows


def compare(backup_dir):
    """The hourly idea against the vetted pick, slot by slot.

    ``paired``: over the slots with reason ``"differs"`` whose hourly trade (the
    ``trade_idea`` row of ``hourly_id`` booked that session) AND vetted trade (the
    ``idea_vetted`` row ``booked_trade_id`` names) are both CLOSED: ``n``, ``days``,
    ``mean_diff`` (vetted R minus hourly R, averaged over slots) and ``t_day`` (the
    t of the per-day mean differences). ``rules``: over ALL slots with a closed
    hourly trade, per rule, that trade's R when the rule ``fired`` on it vs ``not``."""
    conn = _ro(Path(backup_dir) / "options-scanner/data/trades.db")
    by_id, hourly = {}, {}
    q = ("SELECT trade_id, entry_time, realized_pnl, max_loss_total, source, idea_id "
         "FROM trades WHERE source IN ('trade_idea', 'idea_vetted') "
         "AND UPPER(status) != 'OPEN'")
    for tid, et, pnl, loss, src, iid in _rows(conn, q):
        r = r_multiple(pnl, loss)
        if r is None or not et:
            continue
        if src == "idea_vetted":
            by_id[str(tid)] = r
        else:
            hourly[(iid, et[:10])] = r
    slots = _ro_slots(backup_dir)
    pairs, rule_rows = [], {}
    counted, paired_h = set(), set()     # each hourly trade once, however many slots saw it
    for s in slots:
        key = (s["hourly_id"], s["session_date"])
        h = hourly.get(key)
        if h is not None and key not in counted:
            counted.add(key)
            for rule in idea_context.RULE_LAYER:
                state = "fired" if rule in s["fired"] else "not"
                rule_rows.setdefault((rule, state), []).append(
                    {"entry_day": s["session_date"], "R": h})
        v = by_id.get(str(s["booked_trade_id"])) if s["booked_trade_id"] is not None else None
        if (s["reason"] == "differs" and h is not None and v is not None
                and key not in paired_h):
            paired_h.add(key)
            pairs.append({"entry_day": s["session_date"], "R": v - h, "h": h, "v": v})
    n = len(pairs)
    paired = {"n": n, "days": len({p["entry_day"] for p in pairs}),
              "mean_diff": sum(p["R"] for p in pairs) / n if n else None,
              "t_day": t_day(pairs)}
    return {
        "slots": len(slots), "paired": paired,
        "hourly_mean_r": sum(p["h"] for p in pairs) / n if n else None,
        "vetted_mean_r": sum(p["v"] for p in pairs) / n if n else None,
        "rules": [{"rule": rule, "state": state, **_stats(rule_rows.get((rule, state), []))}
                  for rule in idea_context.RULE_LAYER for state in ("fired", "not")]}


def render_compare(out):
    p = out["paired"]
    lines = ["# Idea context compare", "",
             f"Slots recorded: {out['slots']}. Paired slots (reason `differs`, both trades "
             f"closed): {p['n']} over {p['days']} days. Each hourly trade counts once; it is "
             "joined to its slots by (`hourly_id`, session date).", "",
             "| hourly mean R | vetted mean R | mean diff (vetted - hourly) | t (day) |",
             "|---:|---:|---:|---:|",
             f"| {_cell(out['hourly_mean_r'], '+.3f')} | {_cell(out['vetted_mean_r'], '+.3f')} | "
             f"{_cell(p['mean_diff'], '+.3f')} | {_cell(p['t_day'], '+.2f')} |", "",
             "Hourly trades by whether each rule fired on them (all slots):", "",
             "| rule | fired | n | days | mean R | win % | t (day) |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for t in out["rules"]:
        lines.append(f"| {t['rule']} | {t['state']} | {t['n']} | {t['days']} | "
                     f"{_cell(t['mean_r'], '+.3f')} | {_cell(t['win_pct'], '.0f')} | "
                     f"{_cell(t['t_day'], '+.2f')} |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("replay", help="replay the rules over a backup's closed ideas")
    rp.add_argument("--backup", required=True, help="a directory laid out like a backup")
    cp = sub.add_parser("compare", help="the hourly idea against the vetted pick, by slot")
    cp.add_argument("--backup", required=True, help="a directory laid out like a backup")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        print(render_compare(compare(args.backup)))
        return 0
    cfg = paper_limits.idea_context()
    rows, dropped = replay_counted(args.backup, cfg)
    print(render(rows, cfg, args.backup, dropped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
