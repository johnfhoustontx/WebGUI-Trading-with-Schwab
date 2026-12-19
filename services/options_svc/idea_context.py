"""Judge one trade idea against the market around it (pure; no bus, clock or I/O).

``ctx`` is a plain dict the caller builds; ``cfg`` is ``paper_limits.idea_context()``.
Each layer returns ``{"state", "fired", "tilts", "facts"}``:

* ``state`` is ``veto`` when a fired rule is switched on, ``pass`` when some rule
  could be judged and none vetoed, ``absent`` when nothing could be judged;
* ``fired`` lists every rule whose condition held, switched on or not (a switched
  off rule is RECORDED, never acted on);
* ``tilts`` are signed readings (+1 agrees with the idea, -1 against) recorded only;
* ``facts`` are plain-word lines naming each reading and its value.

A neutral idea (a condor, a butterfly) is never vetoed by a direction rule. A
reading that is missing, stale or not a finite number makes its rule ``absent``,
never ``pass``.
"""
from __future__ import annotations

from shared.numeric import finite

LAYERS = ("backdrop", "broad", "sector", "board", "dealer", "flow")

RULE_LAYER = {
    "regime_opposes": "backdrop",
    "state_leans_against": "backdrop",
    "stressed_no_short_premium": "backdrop",
    "broad_market_opposes": "broad",
    "breadth_opposes": "broad",
    "sector_opposes": "sector",
    "board_trend_opposes": "board",
    "short_premium_below_flip": "dealer",
    "flow_opposes": "flow",
}

_FIRED, _PASS, _ABSENT = "fired", "pass", "absent"


def direction(idea) -> int:
    """+1 bullish, -1 bearish, 0 neutral or unknown."""
    bias = idea.get("bias") if isinstance(idea, dict) else None
    return {"bullish": 1, "bearish": -1}.get(bias, 0)


def sells_premium(idea) -> bool | None:
    """True when the position is short volatility; None when vega is absent."""
    vega = finite(idea.get("position_vega")) if isinstance(idea, dict) else None
    return None if vega is None else vega < 0


def _word(d: int) -> str:
    return "bullish" if d > 0 else "bearish"


def _switched_on(cfg, rule) -> bool:
    rules = cfg.get("rules") if isinstance(cfg, dict) else None
    return bool(isinstance(rules, dict) and rules.get(rule) is True)


def _layer(cfg, results, tilts=None, facts=None) -> dict:
    """Fold per-rule ``(rule, status, text)`` results into a layer answer."""
    fired = [{"rule": r, "text": t} for r, s, t in results if s == _FIRED]
    judged = any(s != _ABSENT for _, s, _ in results)
    if any(_switched_on(cfg, f["rule"]) for f in fired):
        state = "veto"
    elif judged:
        state = "pass"
    else:
        state = "absent"
    return {"state": state, "fired": fired, "tilts": dict(tilts or {}),
            "facts": list(facts or [])}


def _third_tilt(pct, d, cfg) -> int | None:
    """A momentum percentile as a tilt for an idea of direction ``d``."""
    p = finite(pct)
    if p is None or d == 0:
        return None
    high = finite(cfg.get("momentum_high"))
    low = finite(cfg.get("momentum_low"))
    if high is None or low is None:
        return None
    if p > high:
        return d
    if p < low:
        return -d
    return 0


def _pct_text(x) -> str:
    return f"{x:+.2f}%"


# --------------------------------------------------------------- backdrop

def _regime_opposes(idea, ctx, d):
    rule = "regime_opposes"
    verdict = ctx.get("regime_verdict")
    if not isinstance(verdict, dict) or verdict.get("active") is not True or d == 0:
        return rule, _ABSENT, "", None
    sym = idea.get("symbol")
    per = (verdict.get("per_symbol") or {}).get(sym) if isinstance(
        verdict.get("per_symbol"), dict) else None
    src = per if isinstance(per, dict) else verdict
    allow_ccs, allow_pcs = src.get("allow_ccs"), src.get("allow_pcs")
    if allow_ccs is None and allow_pcs is None:
        return rule, _ABSENT, "", None
    blocked_bear = d < 0 and allow_ccs is False
    blocked_bull = d > 0 and allow_pcs is False
    fact = ("Regime filter: new call credit spreads blocked" if allow_ccs is False
            else "Regime filter: new put credit spreads blocked" if allow_pcs is False
            else "Regime filter: no side blocked")
    if blocked_bear or blocked_bull:
        side = "call credit spreads" if blocked_bear else "put credit spreads"
        return (rule, _FIRED,
                f"The regime filter blocks {side}, against this {_word(d)} idea", fact)
    return rule, _PASS, "", fact


def _state_leans_against(idea, ctx, d):
    rule = "state_leans_against"
    prior = ctx.get("prior_state")
    if not isinstance(prior, str) or not prior or d == 0:
        return rule, _ABSENT, "", None
    fact = f"Prior session's market state: {prior.replace('_', ' ')}"
    if (prior == "lack_of_bearishness" and d < 0) or (
            prior == "lack_of_bullishness" and d > 0):
        return (rule, _FIRED,
                f"Prior session read as {prior.replace('_', ' ')}, against this "
                f"{_word(d)} idea", fact)
    return rule, _PASS, "", fact


def _stressed_no_short_premium(idea, ctx):
    rule = "stressed_no_short_premium"
    key = ctx.get("regime_key")
    sells = sells_premium(idea)
    if not isinstance(key, str) or not key or sells is None:
        return rule, _ABSENT, "", None
    fact = f"Market regime: {key}"
    if key in ("crisis", "choppy") and sells:
        return (rule, _FIRED,
                f"The regime is {key} and this idea sells premium", fact)
    return rule, _PASS, "", fact


def layer_backdrop(idea, ctx, cfg) -> dict:
    d = direction(idea)
    ctx = ctx if isinstance(ctx, dict) else {}
    out = [_regime_opposes(idea, ctx, d), _state_leans_against(idea, ctx, d),
           _stressed_no_short_premium(idea, ctx)]
    facts = [f for _, _, _, f in out if f]
    cur = ctx.get("current_state")
    if isinstance(cur, str) and cur:
        facts.append(f"Current market state (recorded only): {cur.replace('_', ' ')}")
    tilts = {}
    mom = (ctx.get("stock_momentum") or {}).get(idea.get("symbol")) if isinstance(
        ctx.get("stock_momentum"), dict) else None
    t = _third_tilt(mom, d, cfg)
    if t is not None:
        tilts["stock_momentum"] = t
        facts.append(f"{idea.get('symbol')} momentum ranks in the "
                     f"{finite(mom):.0f}th percentile")
    return _layer(cfg, [(r, s, t_) for r, s, t_, _ in out], tilts, facts)


# ------------------------------------------------------------------ broad

def _broad_market_opposes(idea, ctx, cfg, d):
    rule = "broad_market_opposes"
    read = ctx.get("market_read")
    rows = read.get("rows") if isinstance(read, dict) else None
    if not isinstance(rows, list) or d == 0:
        return rule, _ABSENT, "", None
    against_v, for_v = ("headwind", "tailwind") if d > 0 else ("tailwind", "headwind")
    against = for_ = readable = 0
    for row in rows:
        v = row.get("verdict") if isinstance(row, dict) else None
        if v not in ("tailwind", "headwind", "neutral"):
            continue
        readable += 1
        if v == against_v:
            against += 1
        elif v == for_v:
            for_ += 1
    min_rows = cfg.get("broad_min_rows")
    against_min = cfg.get("broad_against_min")
    if readable < min_rows:
        return rule, _ABSENT, "", None
    fact = (f"Market read: {against} of {readable} readings against, "
            f"{for_} for a {_word(d)} idea")
    if against >= against_min and for_ <= 1:
        return (rule, _FIRED,
                f"{against} of {readable} market readings are against this "
                f"{_word(d)} idea and {for_} for it", fact)
    return rule, _PASS, "", fact


def _breadth_opposes(idea, ctx, cfg, d):
    rule = "breadth_opposes"
    share = finite(ctx.get("prior_up_share"))
    if share is None or d == 0:
        return rule, _ABSENT, "", None
    fact = f"Breadth: {share * 100:.0f}% of NYSE volume rose yesterday"
    if (d < 0 and share > cfg.get("breadth_strong")) or (
            d > 0 and share < cfg.get("breadth_weak")):
        return (rule, _FIRED,
                f"Only {share * 100:.0f}% of NYSE volume rose yesterday, against "
                f"this {_word(d)} idea" if d > 0 else
                f"{share * 100:.0f}% of NYSE volume rose yesterday, against this "
                f"bearish idea", fact)
    return rule, _PASS, "", fact


def layer_broad(idea, ctx, cfg) -> dict:
    d = direction(idea)
    ctx = ctx if isinstance(ctx, dict) else {}
    out = [_broad_market_opposes(idea, ctx, cfg, d), _breadth_opposes(idea, ctx, cfg, d)]
    return _layer(cfg, [(r, s, t) for r, s, t, _ in out], None,
                  [f for _, _, _, f in out if f])


# ----------------------------------------------------------------- sector

def layer_sector(idea, ctx, cfg) -> dict:
    d = direction(idea)
    ctx = ctx if isinstance(ctx, dict) else {}
    rule = "sector_opposes"
    sectors = ctx.get("sector_of")
    name = sectors.get(idea.get("symbol")) if isinstance(sectors, dict) else None
    readings = ctx.get("sector_readings")
    rd = readings.get(name) if isinstance(readings, dict) and isinstance(
        name, str) else None
    if not isinstance(name, str) or not name or name == "INDEX" or not isinstance(rd, dict):
        return _layer(cfg, [(rule, _ABSENT, "")])
    tilts, facts = {}, []
    day = finite(rd.get("day_pct"))
    mom = finite(rd.get("momentum_pct"))
    quad = rd.get("quadrant") if isinstance(rd.get("quadrant"), str) else None
    if day is not None:
        facts.append(f"Sector {name}: {_pct_text(day)} today")
    if mom is not None:
        facts.append(f"Sector {name} momentum ranks in the {mom:.0f}th percentile")
    if quad:
        facts.append(f"Sector {name} rotation: {quad}")
    if d != 0:
        if day is not None:
            tilts["sector_day"] = 0 if day == 0 else (1 if (day > 0) == (d > 0) else -1)
        t = _third_tilt(mom, d, cfg)
        if t is not None:
            tilts["sector_momentum"] = t
        if quad in ("leading", "improving"):
            tilts["sector_rotation"] = d
        elif quad in ("lagging", "weakening"):
            tilts["sector_rotation"] = -d
        elif quad:
            tilts["sector_rotation"] = 0
    if d == 0 or day is None:
        return _layer(cfg, [(rule, _ABSENT, "")], tilts, facts)
    if (d > 0 and day < 0) or (d < 0 and day > 0):
        text = (f"Sector {name} is {_pct_text(day)} today, against this "
                f"{_word(d)} idea")
        return _layer(cfg, [(rule, _FIRED, text)], tilts, facts)
    return _layer(cfg, [(rule, _PASS, "")], tilts, facts)
