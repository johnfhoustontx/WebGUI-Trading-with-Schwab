"""The vetted shadow picker: drop the candidates the market contradicts, then pick
from the rest with the hourly's own rules (``trade_idea.pick_within_risk``).

Pure. A tilt never reorders: the order stays symbol-not-posted-today, score, grade,
variety. The pick is compared with the hourly's by trade key and recorded by
``idea_context_db``. Design: docs/plans/2026-12-19-trade-idea-market-context-design.md
"""
from __future__ import annotations

from services.options_svc import idea_context, idea_shadow, trade_idea
from shared import paper_limits


def day_state(state, today) -> dict:
    """``state`` when it is today's and well formed, else a fresh day."""
    if (isinstance(state, dict) and state.get("date") == today
            and isinstance(state.get("keys"), list)):
        return {"date": today, "keys": list(state["keys"])}
    return {"date": today, "keys": []}


def record(state, idea) -> dict:
    """``state`` with ``idea``'s trade key added (a new dict)."""
    keys = list(state.get("keys") or [])
    key = idea_shadow.trade_key(idea)
    if key not in keys:
        keys.append(key)
    return {**state, "keys": keys}


def _counts(verdicts, field) -> dict:
    out = {rule: 0 for rule in paper_limits.IDEA_CONTEXT_RULES}
    for v in verdicts:
        for f in v[field]:
            if f.get("rule") in out:
                out[f["rule"]] += 1
    return out


def decide(ideas, hourly_pick, posted_before, state, ctx, cfg, *, grades, max_risk) -> dict:
    ideas = list(ideas or [])
    verdicts = [idea_context.verdict(i, ctx, cfg) for i in ideas]
    done = set((state or {}).get("keys") or ())
    hourly_key = idea_shadow.trade_key(hourly_pick) if hourly_pick is not None else None
    unvetoed = [i for i, v in zip(ideas, verdicts) if not v["vetoed"]]
    # What the day already booked is not booked again -- but the hourly's own pick
    # is never excluded by it: it must come out "same as hourly", not as a
    # different trade booked with no veto behind it.
    kept = [i for i in unvetoed
            if (key := idea_shadow.trade_key(i)) == hourly_key or key not in done]

    def verdict_of(target):
        if target is None:
            return None
        for i, v in zip(ideas, verdicts):
            if i is target:
                return v
        return idea_context.verdict(target, ctx, cfg)

    # The hourly's own trade (which may be a risk-cap substitute for a set-aside
    # first choice) that passed every rule IS the vetted pick: re-ranking `kept`
    # could put a different trade first. Only a vetoed hourly pick is replaced.
    hourly_verdict = verdict_of(hourly_pick)
    if hourly_pick is not None and not hourly_verdict["vetoed"]:
        pick = hourly_pick
    else:
        pick = trade_idea.pick_within_risk(kept, posted_before, grades=grades,
                                           max_risk=max_risk)[0]

    if pick is not None:
        same = (hourly_pick is not None
                and idea_shadow.trade_key(pick) == idea_shadow.trade_key(hourly_pick))
        reason = "same as hourly" if same else "differs"
    elif hourly_pick is None:
        reason = "nothing eligible"
    else:
        reason = "already booked" if unvetoed else "all vetoed"
    return {"pick": pick, "reason": reason,
            "hourly_verdict": hourly_verdict,
            "pick_verdict": verdict_of(pick),
            "veto_counts": _counts(verdicts, "vetoes"),
            "fired_counts": _counts(verdicts, "fired"),
            "candidates": len(ideas), "kept": len(kept)}
