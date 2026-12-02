"""One Claude review of one Holdings option trade: the Review button on the
Portfolio page (design: docs/plans/2026-12-02-portfolio-trade-review-design.md).

**Code computes, Claude advises.** The handler gathers what the app already
knows about the trade (the rescue advisory with its priced menu, the gain-side
moves, the symbol's dossier, headlines and the market regime) and hands it
here. This module:

1. writes every fact as a code-made sentence (:func:`facts`), with each move
   named ``M1 … Mn``;
2. asks Claude once, with a forced answer ``{read, watch, picks}`` where a pick
   names a move by its id (:func:`review`);
3. checks the answer (:func:`check`): a pick must name a listed move, and
   **every number Claude writes must be one the facts hold**. Prompts alone
   did not stop the Desk summary bending facts (2026-09-10), and here the facts
   are a real position's prices, so a reply with a figure of its own is
   WITHHELD and the moves are shown in the app's order instead.

Nothing here places, sends or changes anything: the answer is advice over moves
the operator copies to ThinkorSwim themselves.

PURE apart from the injected Claude client: imports nothing from ``compute``.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re

from shared.numeric import parsed_finite as _num

log = logging.getLogger(__name__)

TOOL_NAME = "submit_review"
MAX_TOKENS = 1500

SYSTEM = (
    "You review one open option trade for its owner, an experienced options "
    "trader. You are given numbered facts the app computed, and a menu of moves, "
    "each named M1, M2 and so on, that the app has already priced. Your job is "
    "judgement: which moves best keep more of the gain or cut the loss from "
    "here, and why, given the trade, dealer positioning, volatility, earnings, "
    "the headlines and the market regime.\n\n"
    "Rules:\n"
    "- Pick only from the menu, by its id. Picking none is allowed when holding "
    "as it is looks best; say so in the read.\n"
    "- Every number you write must appear in the facts, written as it is there. "
    "Write no other number: no new prices, strikes, percentages, dates or "
    "counts. Say any other amount in words. A reply with a number the facts do "
    "not hold is discarded.\n"
    "- Do not restate the menu's cash or risk figures unless they are the "
    "reason for a pick. When you say what a move locks in, keeps or costs, use "
    "the move's own figure from its menu line, never the open profit or loss "
    "before commission.\n"
    "- If the facts say the market is closed, the prices are the last close: say "
    "that a move can only be made at the next open, not now.\n"
    "- read: two to four plain sentences on where the trade stands and what "
    "matters most now. watch: one sentence naming the level or event to watch. "
    "why: one or two sentences for each pick.\n"
    "- Plain words, no headings, no markdown.")

TOOL = {
    "name": TOOL_NAME,
    "description": "Submit the review of the trade.",
    "input_schema": {
        "type": "object",
        "properties": {
            "read": {"type": "string",
                     "description": "Two to four sentences on where the trade stands."},
            "watch": {"type": "string",
                      "description": "One sentence: the level or event to watch."},
            "picks": {
                "type": "array",
                "description": "The moves you would make, best first, by menu id.",
                "items": {"type": "object",
                          "properties": {"move": {"type": "string"},
                                         "why": {"type": "string"}},
                          "required": ["move", "why"]}},
        },
        "required": ["read", "watch", "picks"],
    },
}

NOTE_NO_CLAUDE = ("Claude is not configured on the options service, so these are "
                  "the app's moves in its own order.")
NOTE_FAILED = "Claude did not answer ({reason}). These are the app's moves in its own order."
NOTE_WITHHELD = ("Claude's read was withheld: it wrote a figure the app did not give "
                 "it ({figures}). These are the app's moves in its own order.")
NOTE_NO_MOVES = "The app found no move to price for this trade right now."
# A review run outside the regular session (the first live one ran at 07:30 CT
# and said "close now" on the previous close's marks). No figure in either.
FACT_CLOSED = ("The options market is closed now: the option prices here are the "
               "last close or thin quotes outside the session, and no move can be "
               "made until the next open.")
NOTE_CLOSED = ("The market is closed: these prices are the last close or thin quotes "
               "outside the session, some moves cannot be priced until the open, and "
               "nothing can be traded before then.")

_REGIME_WORDS = {"bullish": "bullish", "bearish": "bearish",
                 "lack_of_bearishness": "resilient (lack of bearishness)",
                 "lack_of_bullishness": "tiring (lack of bullishness)",
                 "neutral": "neutral"}


# ── facts ────────────────────────────────────────────────────────────────────

def _money(value) -> str:
    return f"{value:,.2f}"


def _dte(expiration, today) -> int | None:
    try:
        return (_dt.date.fromisoformat(str(expiration)[:10]) - today).days
    except (TypeError, ValueError):
        return None


def _outcome_text(o) -> str:
    """The whole trade after a move (``rescue_outcome``), as words, or ''."""
    if not isinstance(o, dict):
        return ""
    if o.get("locked") is not None:
        return f"locks in {_money(o['locked'])}"
    parts = []
    if o.get("loss_unlimited"):
        parts.append("the loss is open-ended")
    elif _num(o.get("worst")) is not None:
        parts.append(f"worst {_money(o['worst'])}")
    if o.get("gain_unlimited"):
        parts.append("the gain is open-ended")
    elif _num(o.get("best")) is not None:
        parts.append(f"best {_money(o['best'])}")
    chance = _num(o.get("chance_profit"))
    if chance is not None:
        parts.append(f"chance of a profit {chance * 100:.0f} percent")
    return ", ".join(parts)


def move_line(move_id, cand) -> str:
    """One menu line: ``M3: Roll up 1 width for more credit. Cash 74.80 after
    commission; …``. Every figure is the candidate's own."""
    bits = [f"{move_id}: {cand.get('label')}."]
    cash = _num(cand.get("net_cash"))
    if cash is not None:
        bits.append(f"Cash {'in' if cash >= 0 else 'out'} {_money(abs(cash))} "
                    f"after commission.")
    nml = _num(cand.get("new_max_loss"))
    if nml is not None:
        bits.append(f"Most the rest can lose {_money(nml)}.")
    outcome = _outcome_text(cand.get("outcome"))
    if outcome:
        bits.append(f"Whole trade after it: {outcome}.")
    bits += [str(r).strip() for r in cand.get("rationale") or [] if str(r).strip()]
    bits += [f"Caution: {str(w).strip()}" for w in cand.get("warnings") or []
             if str(w).strip()]
    return " ".join(bits)


def _progress_detail(spec, dossier) -> str:
    """The Holdings row's progress text as one line, with its earnings line
    dropped when the dossier says when (or that no) report is due: the two
    come from different reads, and on 2026-12-02 one said "Earnings date not
    known." while the other said none was scheduled."""
    dos_knows = (dossier or {}).get("earnings_status") in ("upcoming", "none_scheduled")
    lines = [ln.strip() for ln in str(spec.get("verdict_detail") or "").splitlines()]
    kept = [ln for ln in lines if ln and not (dos_knows and ln.startswith("Earnings"))]
    return " ".join(" ".join(kept).split())


def facts(spec, advisory, moves, dossier, headlines, regime, today,
          market_open=True) -> list[str]:
    """The code-written sentences Claude is given, and the only source of the
    figures it may write. ``moves`` are ``[(id, candidate)]``. ``market_open``
    False adds :data:`FACT_CLOSED` straight after the trade."""
    spec, adv, dos = spec or {}, advisory or {}, dossier or {}
    mark = adv.get("mark") or {}
    out = []
    qty = int(_num(spec.get("quantity")) or 1)
    days = _dte(spec.get("expiration"), today)
    title = spec.get("title") or f"{spec.get('symbol')} {spec.get('strategy')}"
    line = f"The trade: {title}, {qty} contract{'s' if qty != 1 else ''}"
    out.append(line + (f", {days} days to expiry." if days is not None else "."))
    if not market_open:
        out.append(FACT_CLOSED)
    entry = _num(spec.get("entry_credit"))
    if entry is not None:
        out.append(f"Opened for a {'credit' if entry > 0 else 'debit'} of "
                   f"{abs(entry):.2f} a share.")
    cv = _num(mark.get("current_value"))
    if cv is not None and entry is not None:
        out.append(f"It costs {cv:.2f} a share to close now." if entry > 0
                   else f"It is worth {cv:.2f} a share now.")
    pnl = _num(mark.get("unrealized_pnl"))
    if pnl is not None:
        out.append(f"Open {'profit' if pnl >= 0 else 'loss'} {_money(abs(pnl))} "
                   f"dollars, before the commission to close.")
    if spec.get("verdict"):
        detail = _progress_detail(spec, dos)
        out.append(f"Progress: {spec['verdict']}. {detail}".strip())
    if adv.get("state"):
        out.append(f"The rescue engine rates the trade {adv['state']}.")
    hold = _outcome_text(adv.get("hold"))
    if hold:
        out.append(f"Held as it is to expiry: {hold}.")
    spot = _num(dos.get("spot")) or _num(mark.get("underlying"))
    sym = spec.get("symbol")
    if spot is not None:
        out.append(f"{sym} last {spot:.2f}.")
    gex = []
    for key, word in (("flip", "gamma flip"), ("put_wall", "put wall"),
                      ("call_wall", "call wall")):
        v = _num(dos.get(key))
        if v is not None:
            gex.append(f"{word} {v:.2f}")
    net = _num(dos.get("net_gex"))
    if net is not None and net != 0:
        gex.append(f"net dealer gamma {'positive' if net > 0 else 'negative'}")
    if gex:
        out.append("Dealer positioning: " + ", ".join(gex) + ".")
    vol = []
    iv, rank, hv = (_num(dos.get(k)) for k in ("current_iv", "iv_rank", "hv_current"))
    if iv is not None:
        vol.append(f"implied volatility {iv:.1f} percent")
    if rank is not None:
        vol.append(f"volatility rank {rank:.0f} of 100")
    if hv is not None:
        vol.append(f"realized volatility {hv:.1f} percent")
    if vol:
        out.append("Volatility: " + ", ".join(vol) + ".")
    status, edate = dos.get("earnings_status"), dos.get("earnings_date")
    if status == "upcoming" and edate:
        when = ("before" if str(edate)[:10] <= str(spec.get("expiration"))[:10]
                else "after")
        out.append(f"Next earnings report {str(edate)[:10]}, {when} this trade expires.")
    elif status == "none_scheduled":
        out.append("No earnings report is scheduled.")
    if regime:
        out.append(f"Market regime: {_REGIME_WORDS.get(regime, str(regime).replace('_', ' '))}.")
    for h in headlines or []:
        out.append(f"Headline: {h}")
    for move_id, cand in moves:
        out.append(move_line(move_id, cand))
    return out


# ── the numbers check ────────────────────────────────────────────────────────

# A run of digits not glued to a letter on its left (so M3, a move id, is not
# a figure), with thousands commas and a decimal part.
_NUMBER = re.compile(r"(?<![A-Za-z\d])\d[\d,]*(?:\.\d+)?")


def _canon(token: str) -> str:
    whole, _dot, frac = token.replace(",", "").partition(".")
    whole, frac = whole.lstrip("0") or "0", frac.rstrip("0")
    return f"{whole}.{frac}" if frac else whole


def numbers_in(text) -> set[str]:
    """Every figure in ``text``, canonical: no commas, no trailing zeros, so
    ``1,250.00`` and ``1250`` are the same figure."""
    return {_canon(t) for t in _NUMBER.findall(str(text or ""))}


def check(reply, fact_lines, move_ids, max_picks):
    """``(cleaned, bad)``. ``cleaned`` is ``{read, watch, picks}`` with picks
    that name a listed move, each once, at most ``max_picks``; ``bad`` the
    figures Claude wrote that no fact holds (empty means it may be shown)."""
    reply = reply if isinstance(reply, dict) else {}
    ids = {str(m).upper(): m for m in move_ids}
    picks, seen = [], set()
    for p in reply.get("picks") or []:
        if not isinstance(p, dict):
            continue
        move = ids.get(str(p.get("move") or "").strip().upper())
        why = " ".join(str(p.get("why") or "").split())
        if move is None or move in seen or not why:
            continue
        seen.add(move)
        picks.append({"move": move, "why": why})
        if len(picks) >= max_picks:
            break
    cleaned = {"read": " ".join(str(reply.get("read") or "").split()),
               "watch": " ".join(str(reply.get("watch") or "").split()),
               "picks": picks}
    allowed = numbers_in(" ".join(fact_lines))
    written = numbers_in(" ".join([cleaned["read"], cleaned["watch"]]
                                  + [p["why"] for p in picks]))
    return cleaned, sorted(written - allowed)


# ── context ──────────────────────────────────────────────────────────────────

def headlines_for(feed, symbol, days, limit, now) -> list[str]:
    """The newest ``limit`` headline titles naming ``symbol`` from the news
    feed (``cache:news:feed``), published in the last ``days``. ``now`` is an
    aware datetime; an item with no readable time is left out."""
    if limit <= 0 or not isinstance(feed, dict):
        return []
    sym = str(symbol or "").upper()
    since = now - _dt.timedelta(days=days)
    found = []
    for item in feed.get("items") or []:
        if not isinstance(item, dict) or sym not in (item.get("tickers") or []):
            continue
        title = " ".join(str(item.get("title") or "").split())
        try:
            at = _dt.datetime.fromisoformat(str(item.get("published_at")))
        except (TypeError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=now.tzinfo)
        if title and at >= since:
            found.append((at, title))
    found.sort(key=lambda p: p[0], reverse=True)
    out = []
    for _at, title in found:
        if title not in out:
            out.append(title)
    return out[:limit]


def menu(advisory, gains) -> list[tuple[str, dict]]:
    """``[(id, candidate)]``: the gain-side moves first, then the rescue menu
    in its own ranked order, numbered ``M1 …``."""
    rescue = (advisory or {}).get("candidates") or []
    rows = [c for c in list(gains or []) + list(rescue) if isinstance(c, dict)]
    return [(f"M{i}", c) for i, c in enumerate(rows, 1)]


# ── the review ───────────────────────────────────────────────────────────────

def _ask(client, model, fact_lines, count=None):
    """Claude's ``submit_review`` input, or raises."""
    prompt = ("Facts:\n" + "\n".join(f"{i}. {f}" for i, f in enumerate(fact_lines, 1))
              + "\n\nReview the trade and submit your answer.")
    if count is not None:
        count(client)
    resp = client.messages.create(
        model=model, max_tokens=MAX_TOKENS, thinking={"type": "disabled"},
        system=SYSTEM, tools=[TOOL],
        tool_choice={"type": "tool", "name": TOOL_NAME},
        messages=[{"role": "user", "content": prompt}])
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise RuntimeError("the reply was cut off")
    for block in getattr(resp, "content", None) or []:
        if getattr(block, "type", None) == "tool_use" \
                and getattr(block, "name", "") == TOOL_NAME:
            data = getattr(block, "input", None)
            if isinstance(data, dict):
                return data
    raise RuntimeError("no review in the reply")


def review(spec, advisory, gains, dossier, headlines, regime, *, client,
           settings, request_id, today, at, count=None, market_open=True) -> dict:
    """The answer the page paints, cached at ``cache:options:trade_review``.

    ``ok`` is True only when Claude answered and its text passed :func:`check`;
    otherwise ``note`` says why and ``picks`` is empty, and the page shows the
    moves in the app's order. ``session_note`` is :data:`NOTE_CLOSED` when the
    market is closed, else None. Never raises."""
    spec = spec or {}
    adv = advisory if isinstance(advisory, dict) else {}
    out = {"request_id": request_id, "symbol": spec.get("symbol"),
           "title": spec.get("title"), "at": at, "ok": False, "note": None,
           "read": "", "watch": "", "picks": [], "moves": [], "facts": [],
           "model": settings.get("model"), "mark": adv.get("mark"),
           "hold": adv.get("hold"), "verdict": adv.get("verdict"),
           "session_note": None if market_open else NOTE_CLOSED}
    if adv.get("error") and not gains:
        out["note"] = str(adv["error"])
        return out
    numbered = menu(adv, gains)
    out["moves"] = [{**c, "id": mid} for mid, c in numbered]
    out["facts"] = facts(spec, adv, numbered, dossier, headlines, regime, today,
                         market_open=market_open)
    if not numbered:
        out["note"] = NOTE_NO_MOVES
        return out
    if client is None:
        out["note"] = NOTE_NO_CLAUDE
        return out
    try:
        reply = _ask(client, settings.get("model"), out["facts"], count=count)
    except Exception as exc:  # noqa: BLE001 - the menu still shows
        log.warning("trade review: Claude call failed for %s: %s", spec.get("symbol"), exc)
        out["note"] = NOTE_FAILED.format(reason=str(exc)[:120] or type(exc).__name__)
        return out
    cleaned, bad = check(reply, out["facts"], [m for m, _c in numbered],
                         int(settings.get("max_picks") or 3))
    if bad:
        log.warning("trade review withheld for %s: figures not in the facts %s",
                    spec.get("symbol"), bad)
        out["note"] = NOTE_WITHHELD.format(figures=", ".join(bad[:5]))
        return out
    out.update(ok=True, **cleaned)
    return out
