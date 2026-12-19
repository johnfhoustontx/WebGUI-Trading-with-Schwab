"""``cmd:live_order``: a trade, sent to the Schwab account as an order.

Design: docs/plans/2026-11-05-live-order-to-thinkorswim-design.md (Phases 1-2).
This is that stream's handler (``make_app``'s ``extra_consumers``), on a thread
of its own. It is never on ``cmd:options``' table or its slow lane.

Six commands, each answered on a cache view a page watches:

* ``quote`` ``{trade_id}`` or ``{quote_id, spec}``: the trade's legs priced
  from a chain fetched FRESH (``maxAge=0``), with the default size, the max
  loss and the exits -> ``live_order.quote_key(trade_id or quote_id)``.
* ``preview`` ``{ticket_id, alias, contracts, limit}`` plus the same source:
  re-reads the trade, re-checks every limit, builds the order, has Schwab
  check it (``previewOrder``, which places nothing), and stores a TICKET: the
  exact payload, its digest, the account hash ->
  ``live_order.ticket_key(ticket_id)``.
* ``place`` ``{ticket_id}``: places the STORED payload, never one the page
  sends, after claiming the ticket ``previewed -> sending`` in one conditional
  UPDATE (``live_order_store.claim``).
* ``status`` ``{ticket_id}``: Schwab's state of a sent order.
* ``cancel`` ``{ticket_id}`` (Phase 3): cancels the opening order of a ticket
  this app sent, after Schwab's own order says it can be cancelled. Never while
  live orders are off; any hour.
* ``today`` ``{}`` (Phase 3): every ticket sent since midnight Central, each
  open one read from Schwab first -> ``live_order.TODAY_KEY``.

**The opening order goes alone** (2026-12-19, ``attach_exits = false``): no
target and no stop ride on it. :func:`watch_fills` (a thread of its own, started
by the scheduler) reads each sent order every ``[fills] poll_sec`` until Schwab
says it is done. On the fill it records the net fill price per unit
(``live_order.fill_price``), publishes ``live_order.FILLS_KEY`` (the day's
fills, with their legs, so a page can write the ThinkorSwim exits priced off
the fill), and asks the Portfolio service to rebuild (``cmd:portfolio``
``refresh``). Every read here is a READ; nothing is sent to Schwab.

**Replay.** A fresh consumer group replays its stream's backlog on its first
launch. Three guards, each enough on its own: a command older than
``max_command_age_sec`` (or with no time at all) is dropped unread; a ticket is
single-use; a ticket expires ``ticket_ttl_sec`` after its preview.

**An answer that never comes is not a failure.** If the place call times out or
errors after it may have reached Schwab, the ticket is ``unknown`` and is NEVER
sent again: the service lists the account's orders around that time and, on
exactly one match, records its id. The page says to check ThinkorSwim.

**Two sources of a trade.** A Paper Ledger trade idea (``trade_id``) is read
from the Ledger itself, never from the page's echo. Any other trade comes from
a detail panel as a SPEC: its ticker and legs, which ``live_order.read_spec``
checks as strictly (the one ticker allow-list, each leg, a structure that may be
sent, expiries that bound the loss). Either way the service prices the legs
itself, builds the payload itself, and places only what Schwab previewed.

**What reaches Tier 1.** The views carry the account's ALIAS only: never its
number or hash, and Schwab's answers are scrubbed (``live_order.scrub``) before
they are stored or published. The authenticator code is Tier 1's (``auth``):
the page asks for it before it enqueues a ``place``, and signs the ticket at
that Send (``shared/live_unlock_proof.py``); a ``place`` without a fresh,
matching signature is refused here (audit SE-201).

Imports nothing from ``compute`` (which has a line ceiling).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import math
import time
from zoneinfo import ZoneInfo

import requests

from repo_paths import PROXY_URL
from services import _degrade
from services.options_svc import live_order_store as store
from shared import live_order, live_orders_config, live_unlock_proof, market_calendar, tos_order_config

log = logging.getLogger(__name__)

AREA = "options.live_order"
_CT = ZoneInfo("America/Chicago")
_CALLER = "options_svc.live_order"
#: Seconds the service waits for the proxy. The place call's own Schwab timeout
#: is 30 s; past this the outcome is unknown, never a failure.
_TIMEOUT = {"chain": 30, "accounts": 20, "preview": 45, "place": 45, "read": 20}
#: The most tickets the day's list carries (a day has a handful).
_TODAY_MAX = 50
#: The views stay this long: a ticket is a record the page may reopen today.
_VIEW_TTL_SEC = 24 * 3600
#: How far either side of the send the order list is searched for an order whose
#: answer never came back.
_RECONCILE_WINDOW_SEC = 120


# ── the outside world (each one patched in tests) ────────────────────────────

def _now() -> float:
    return time.time()


def _session() -> requests.Session:
    from proxy_client import _client_secret   # schwab-proxy/ is on sys.path (services._proxy)
    s = requests.Session()
    secret = _client_secret()
    if secret:
        s.headers["X-Proxy-Secret"] = secret
    s.headers["X-Caller"] = _CALLER
    return s


def _get(path, params=None, *, timeout):
    """``(status, json-or-text)`` of a GET to the proxy. Raises on no answer."""
    r = _session().get(f"{PROXY_URL}{path}", params=params, timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def _post(path, body, *, timeout):
    """``(status, json-or-text)`` of a POST to the proxy. Raises on no answer."""
    r = _session().post(f"{PROXY_URL}{path}", json=body, timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def _delete(path, *, timeout):
    """``(status, json-or-text)`` of a DELETE to the proxy (the cancel route
    only). Raises on no answer."""
    r = _session().delete(f"{PROXY_URL}{path}", timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def _ledger_row(trade_id):
    """The Paper Ledger row with this id, or None."""
    from services.options_svc import idea_ledger
    import paper_trader                         # options-scanner/ (put on sys.path by idea_ledger)
    for t in paper_trader.get_all_trades():
        if t.get("trade_id") == trade_id:
            return t if idea_ledger.is_idea(t) else None
    return None


# ── small pieces ─────────────────────────────────────────────────────────────

class Refused(Exception):
    """A request this service will not act on, with a reason the page shows."""


def _age_sec(ts):
    """Seconds since an ISO enqueue time; None when there is none to read."""
    if not isinstance(ts, str):
        return None
    try:
        when = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    return _now() - when.timestamp()


def _digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def _iso(epoch):
    return _dt.datetime.fromtimestamp(epoch, _CT).isoformat(timespec="seconds") \
        if epoch else None


def _utc_ms(epoch):
    return _dt.datetime.fromtimestamp(epoch, _dt.timezone.utc) \
        .strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _in_session(epoch) -> bool:
    return market_calendar.is_regular_hours(_dt.datetime.fromtimestamp(epoch, _CT))


def _exit_settings():
    return tos_order_config.settings()


def _publish(bus, key, payload) -> None:
    bus.cache_set(key, payload, ttl=_VIEW_TTL_SEC)


def _legs_of(row):
    """The idea's option legs in the builder's shape (no symbol yet)."""
    out = []
    for leg in row.get("legs") or ():
        if not isinstance(leg, dict):
            raise Refused("a leg of this idea cannot be read")
        kind = str(leg.get("kind", "")).lower()
        if kind not in ("call", "put"):
            raise Refused("this idea has a share leg; it cannot be sent from here")
        qty = leg.get("qty", 1)
        if isinstance(qty, float) and qty == int(qty):
            qty = int(qty)
        out.append({"kind": kind, "side": str(leg.get("side", "")).lower(),
                    "strike": leg.get("strike"), "qty": qty,
                    "expiration": str(leg.get("expiration") or row.get("expiration"))[:10]})
    if not out:
        raise Refused("this idea has no legs")
    return out


def _read_idea(trade_id, idea_posted=None):
    if not isinstance(trade_id, str) or not live_order.TRADE_ID_RE.match(trade_id):
        raise Refused("not a Paper Ledger trade")
    row = _ledger_row(trade_id)
    if row is None:
        raise Refused("no trade idea with this id in the Paper Ledger")
    if idea_posted is not None and row.get("idea_posted") != idea_posted:
        raise Refused("the Ledger's idea is not the one this ticket was opened for")
    symbol = str(row.get("symbol") or "")
    expiration = str(row.get("expiration") or "")[:10]
    try:
        if _dt.date.fromisoformat(expiration) < _dt.datetime.fromtimestamp(_now(), _CT).date():
            raise Refused("this idea has expired")
    except ValueError:
        raise Refused("this idea's expiry cannot be read") from None
    return row, symbol, expiration


def _today():
    return _dt.datetime.fromtimestamp(_now(), _CT).date()


def _source(args):
    """The trade a command names: ``{trade_id, idea_posted, symbol, legs,
    label, strategy, posted_price, price_source}``. Raises Refused."""
    spec = args.get("spec")
    if spec is None:
        row, symbol, _expiration = _read_idea(args.get("trade_id"), args.get("idea_posted"))
        legs, lots = live_order.merge_legs(_legs_of(row))
        posted = abs(float(row.get("entry_credit") or 0.0)) or None
        return {"trade_id": row["trade_id"], "idea_posted": row.get("idea_posted"),
                "symbol": symbol, "legs": legs, "label": row.get("idea_label"),
                "strategy": row.get("strategy"),
                "posted_price": None if posted is None else posted / lots,
                "price_source": "idea"}
    quote_id = args.get("quote_id")
    if not isinstance(quote_id, str) or not live_order.TICKET_ID_RE.match(quote_id):
        raise Refused("this ticket's id cannot be read; open it again from the trade")
    try:
        got = live_order.read_spec(spec, _today())
    except ValueError as e:
        raise Refused(str(e)) from None
    return {"trade_id": quote_id, "idea_posted": None, "symbol": got["symbol"],
            "legs": got["legs"], "label": got["label"], "strategy": None,
            "posted_price": got["price"], "price_source": "panel"}


def _side(legs, mids):
    """``(debit, net mid or None)``: the side off the legs, or, for a CUSTOM
    order that both buys and sells, off the mids. Raises Refused."""
    debit = live_order.is_debit(legs)
    priced = live_order.net_mid(legs, mids)
    if debit is None:
        if priced is None:
            raise Refused("this order both buys and sells, and with no two-sided "
                          "market on every leg it cannot tell which way it pays")
        debit = priced[1]
    return debit, priced


def _priced_legs(symbol, legs):
    """``(legs with symbol, mids)`` from a chain fetched fresh across every
    leg's expiry. Raises Refused."""
    exps = sorted({leg["expiration"] for leg in legs})
    try:
        status, chain = _get("/chains", {
            "symbol": symbol, "contractType": "ALL", "fromDate": exps[0],
            "toDate": exps[-1], "maxAge": 0}, timeout=_TIMEOUT["chain"])
    except requests.RequestException:
        raise Refused("the chain could not be read; try again") from None
    if status != 200 or not isinstance(chain, dict):
        raise Refused(f"the chain could not be read (proxy answered {status})")
    out, mids = [], []
    for leg in legs:
        c = live_order.find_contract(chain, leg["kind"], leg["expiration"], leg["strike"])
        if c is None or not isinstance(c.get("symbol"), str):
            raise Refused(f"the {leg['expiration']} {leg['strike']:g} {leg['kind']} "
                          "is not in today's chain")
        out.append({**leg, "symbol": c["symbol"]})
        mids.append(live_order.contract_mid(c))
    return out, mids


def _structure(legs):
    try:
        ctype = live_order.complex_type(legs)
    except ValueError as e:
        raise Refused(f"the legs cannot be read: {e}") from None
    if ctype not in live_order.SENDABLE_TYPES:
        raise Refused("this structure is not sent from here")
    try:
        live_order.check_expiries(legs)
    except ValueError as e:
        raise Refused(str(e)) from None
    return ctype


def _exits(legs, limit, debit, symbol):
    """The exits at ``limit``. ``variant`` is what the order carries: ``open``
    (none, as shipped), else the target and a single option's stop.
    ``on_order`` says whether the target rides on the order at all."""
    cfg = _exit_settings()
    pcts = cfg["debit"] if debit else cfg["credit"]
    target, stop = live_order.exit_prices(limit, debit, pcts, symbol,
                                          live_orders_config.ticks())
    variant = live_order.exit_variant(legs, attach=live_orders_config.attach_exits())
    return {"target": target, "stop": stop, "stop_on_order": variant == "bracket",
            "on_order": variant != "open", "exit_tif": cfg["exit_tif"],
            "variant": variant, "pcts": pcts}


def _account_hash(alias):
    """The hash of the account this alias names. Tier 2 only: it never leaves."""
    last4 = live_orders_config.last4_for(alias)
    if last4 is None:
        raise Refused("that account is not one orders may go to")
    try:
        status, accounts = _get("/accounts", timeout=_TIMEOUT["accounts"])
    except requests.RequestException:
        raise Refused("the accounts could not be read; try again") from None
    if status != 200 or not isinstance(accounts, list):
        raise Refused(f"the accounts could not be read (proxy answered {status})")
    hashes = [a.get("hashValue") for a in accounts if isinstance(a, dict)
              and str(a.get("accountNumber", "")).endswith(last4)]
    if len(hashes) != 1 or not isinstance(hashes[0], str):
        raise Refused("that account is not linked to this Schwab sign-in")
    return hashes[0]


def _check_size(contracts, max_loss):
    """The hard ceilings. Raises Refused."""
    if isinstance(contracts, bool) or not isinstance(contracts, int) or contracts < 1:
        raise Refused("contracts must be a whole number of 1 or more")
    if contracts > live_orders_config.max_contracts():
        raise Refused(f"more than {live_orders_config.max_contracts()} contracts")
    if max_loss is None:
        raise Refused("this order's loss has no limit")
    if max_loss > live_orders_config.max_risk_usd():
        raise Refused(f"the max loss ${max_loss:,.2f} is more than the "
                      f"${live_orders_config.max_risk_usd():,.2f} ceiling")


# ── the views (alias only) ───────────────────────────────────────────────────

_TICKET_FIELDS = ("ticket_id", "trade_id", "idea_posted", "alias", "symbol",
                  "structure", "contracts", "debit", "max_loss", "verdict",
                  "messages", "status", "order_id", "order_status", "error")


def _ticket_view(t, extra=None) -> dict:
    """What the page may see of a ticket. Never the hash, the payload's account
    or Schwab's raw answer."""
    view = {k: t.get(k) for k in _TICKET_FIELDS}
    view["limit"] = t.get("limit_price")
    view["created_at"] = _iso(t.get("created_at"))
    view["expires_at"] = _iso(t.get("expires_at"))
    view["sent_at"] = _iso(t.get("sent_at"))
    view["expires_epoch"] = t.get("expires_at")
    view["can_cancel"] = live_order.offers_cancel(t.get("status"), t.get("order_status"))
    payload = t.get("payload") or {}
    view["legs"] = [{"instruction": l.get("instruction"), "quantity": l.get("quantity"),
                     "symbol": (l.get("instrument") or {}).get("symbol")}
                    for l in payload.get("orderLegCollection") or ()]
    view.update(extra or {})
    return view


def _refusal_view(ticket_id, reason, args=None) -> dict:
    a = args or {}
    return {"ticket_id": ticket_id, "trade_id": a.get("trade_id"), "status": "refused",
            "alias": a.get("alias"), "error": reason, "messages": [],
            "checked_at": _iso(_now())}


# ── quote ────────────────────────────────────────────────────────────────────

def _quote(bus, args) -> None:
    from_panel = args.get("spec") is not None
    view_id = args.get("quote_id") if from_panel else args.get("trade_id")
    try:
        if from_panel and not (isinstance(view_id, str)
                               and live_order.TICKET_ID_RE.match(view_id)):
            raise ValueError("a panel's quote id is the page's own 32 hex")
        key = live_order.quote_key(view_id)
    except ValueError:
        log.warning("live_order quote: bad id %r ignored", view_id)
        return
    view = {"trade_id": view_id, "checked_at": _iso(_now()),
            "mode": live_orders_config.mode(), "aliases": live_orders_config.aliases(),
            "in_session": _in_session(_now())}
    try:
        src = _source(args)
        symbol = src["symbol"]
        legs, mids = _priced_legs(symbol, src["legs"])
        ctype = _structure(legs)
        debit, priced = _side(legs, mids)
        posted = src["posted_price"]
        exps = sorted({l["expiration"] for l in legs})
        view.update({
            "symbol": symbol, "structure": ctype, "strategy": src["strategy"],
            "idea_posted": src["idea_posted"], "idea_label": src["label"],
            "expiration": exps[0], "expirations": exps, "debit": debit,
            "posted_price": posted, "price_source": src["price_source"],
            "legs": [{**{k: l[k] for k in ("kind", "side", "strike", "qty", "expiration",
                                           "symbol")}, "mid": m}
                     for l, m in zip(legs, mids)],
        })
        if priced is None:
            view["error"] = "one leg has no two-sided market; the price cannot be read"
        else:
            price = live_order.round_to_tick(priced[0], symbol, live_orders_config.ticks())
            loss = live_order.max_loss_per_contract(legs, price, debit)
            drift = None if not posted else round((price - posted) / posted * 100, 1)
            view.update({
                "live_price": price, "max_loss_per_contract": loss,
                "max_profit_per_contract": live_order.max_profit_per_contract(legs, price, debit),
                "default_contracts": live_order.default_contracts(
                    loss, live_orders_config.default_risk_usd(),
                    live_orders_config.max_contracts()),
                "drift_pct": drift,
                "drift_warn": drift is not None and abs(drift) > live_orders_config.max_drift_pct(),
                "exits": _exits(legs, price, debit, symbol),
            })
    except Refused as e:
        view["error"] = str(e)
    except ValueError as e:
        view["error"] = f"the order cannot be priced: {e}"
    _publish(bus, key, view)


# ── preview ──────────────────────────────────────────────────────────────────

def _preview(bus, args) -> None:
    ticket_id = args.get("ticket_id")
    try:
        key = live_order.ticket_key(ticket_id)
    except ValueError:
        log.warning("live_order preview: bad ticket id ignored")
        return
    if store.get(ticket_id) is not None:
        log.warning("live_order preview: ticket %s already exists; repeat ignored", ticket_id)
        return
    try:
        if not live_orders_config.preview_allowed():
            raise Refused("live orders are off (Settings, Configuration, Live orders)")
        alias = args.get("alias")
        contracts = args.get("contracts")
        limit = args.get("limit")
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) \
                or not math.isfinite(limit) or limit <= 0:
            raise Refused("the limit price must be a positive number")
        src = _source(args)
        symbol = src["symbol"]
        legs, mids = _priced_legs(symbol, src["legs"])
        ctype = _structure(legs)
        debit, _priced = _side(legs, mids)
        ticks = live_orders_config.ticks()
        limit = live_order.round_to_tick(float(limit), symbol, ticks)
        loss = live_order.max_loss_per_contract(legs, limit, debit)
        _check_size(contracts, None if loss is None else round(loss * contracts, 2))
        exits = _exits(legs, limit, debit, symbol)
        payload = live_order.schwab_order(
            legs, contracts=contracts, limit=limit, variant=exits["variant"], debit=debit,
            pcts=exits["pcts"], exit_tif=exits["exit_tif"], root=symbol, ticks=ticks)
        account_hash = _account_hash(alias)
    except Refused as e:
        _publish(bus, key, _refusal_view(ticket_id, str(e), args))
        return
    except ValueError as e:
        _publish(bus, key, _refusal_view(ticket_id, f"the order cannot be built: {e}", args))
        return
    try:
        status, answer = _post("/orders/preview", {"account_hash": account_hash,
                                                   "order": payload},
                               timeout=_TIMEOUT["preview"])
    except requests.RequestException:
        status, answer = 502, {"error": "no answer from the proxy"}
    answer = live_order.scrub(answer)
    verdict, messages = live_order.preview_verdict(status, answer)
    now = _now()
    ticket = {
        "ticket_id": ticket_id, "trade_id": src["trade_id"],
        "idea_posted": src["idea_posted"], "alias": alias,
        "account_hash": account_hash, "symbol": symbol, "structure": ctype,
        "contracts": contracts, "limit_price": limit, "debit": int(bool(debit)),
        # What a page writes the exits from once it fills (the order's own
        # legs carry Schwab symbols only).
        "legs": [{k: l[k] for k in ("kind", "side", "strike", "qty", "expiration")}
                 for l in legs],
        "max_loss": None if loss is None else round(loss * contracts, 2),
        "payload": payload, "digest": _digest(payload), "verdict": verdict,
        "messages": messages, "answer": answer,
        "status": "previewed" if verdict == "accepted" else "refused",
        "error": None if verdict == "accepted" else "Schwab did not pass the preview",
        "created_at": now, "updated_at": now,
        "expires_at": now + live_orders_config.ticket_ttl_sec(),
    }
    if not store.insert(ticket):
        log.warning("live_order preview: ticket %s raced a repeat; kept the first", ticket_id)
        return
    _publish(bus, key, _ticket_view(ticket, {"exits": exits,
                                             "in_session": _in_session(now)}))


# ── place ────────────────────────────────────────────────────────────────────

def _matches(order, payload) -> bool:
    """An order in Schwab's list is the one sent: the same legs, sizes and price."""
    if not isinstance(order, dict):
        return False

    def legs(o):
        return sorted((str((l.get("instrument") or {}).get("symbol")), l.get("instruction"),
                       float(l.get("quantity") or 0)) for l in o.get("orderLegCollection") or ())
    try:
        return legs(order) == legs(payload) and \
            abs(float(order.get("price")) - float(payload.get("price"))) < 0.005
    except (TypeError, ValueError):
        return False


def _reconcile(ticket) -> str | None:
    """The id of the one order in the account matching a ticket whose place
    answer never came back, or None. A READ: nothing is ever sent again."""
    sent = ticket.get("sent_at") or _now()
    try:
        status, orders = _get(f"/orders/{ticket['account_hash']}", {
            "from_time": _utc_ms(sent - _RECONCILE_WINDOW_SEC),
            "to_time": _utc_ms(sent + _RECONCILE_WINDOW_SEC)}, timeout=_TIMEOUT["read"])
    except requests.RequestException:
        return None
    if status != 200 or not isinstance(orders, list):
        return None
    found = [o for o in orders if _matches(o, ticket["payload"])]
    if len(found) != 1:
        return None
    oid = found[0].get("orderId")
    return str(oid) if oid is not None else None


def _place(bus, args) -> None:
    ticket_id = args.get("ticket_id")
    try:
        key = live_order.ticket_key(ticket_id)
    except ValueError:
        log.warning("live_order place: bad ticket id ignored")
        return
    t = store.get(ticket_id)
    if t is None:
        _publish(bus, key, _refusal_view(ticket_id, "no such ticket; preview again"))
        return
    now = _now()
    reason = None
    proof_error = live_unlock_proof.verify(ticket_id, args.get("proof"),
                                           live_orders_config.max_command_age_sec(), now)
    if not live_orders_config.place_allowed():
        reason = "live orders are not on (Settings, Configuration, Live orders)"
    elif proof_error is not None:       # the page's authenticator step-up (SE-201)
        reason = proof_error
    elif not _in_session(now):
        reason = "outside the regular session (08:30 to 15:00 Central)"
    elif t["status"] != "previewed":
        reason = f"this ticket is {t['status']}; preview again"
    elif t["expires_at"] <= now:
        reason = "the preview has expired; preview again"
    elif _digest(t["payload"]) != t["digest"]:
        reason = "the stored order does not match its preview"
    else:
        try:
            _check_size(t["contracts"], t["max_loss"])
        except Refused as e:
            reason = str(e)
    if reason is not None:
        _publish(bus, key, _ticket_view(t, {"error": reason}))
        return
    if not store.claim(ticket_id, now):
        # A second delivery of the same Send: the first owns the ticket.
        log.warning("live_order place: ticket %s already claimed; nothing sent", ticket_id)
        return
    store.update(ticket_id, sent_at=now, updated_at=now)
    try:
        status, answer = _post("/orders/place", {"account_hash": t["account_hash"],
                                                 "order": t["payload"]},
                               timeout=_TIMEOUT["place"])
    except requests.RequestException:
        status, answer = None, {"unknown": True, "error": "no answer from the proxy"}
    except Exception:  # noqa: BLE001 - after the claim, any failure is an UNKNOWN outcome
        _degrade.degraded(AREA, detail="place")
        status, answer = None, {"unknown": True, "error": "the send failed part way"}
    answer = live_order.scrub(answer) if isinstance(answer, dict) else {"error": str(answer)[:300]}
    order_id = answer.get("order_id")
    if order_id and status in (200, 201):
        fields = {"status": "sent", "order_id": str(order_id), "error": None}
    elif answer.get("unknown") or status is None or (status or 0) >= 500:
        found = _reconcile({**t, "sent_at": now})
        fields = ({"status": "sent", "order_id": found,
                   "error": "Schwab's answer never came back; the order was found in the account"}
                  if found else
                  {"status": "unknown",
                   "error": "Schwab's answer never came back. Check ThinkorSwim before "
                            "sending again: the order may be working."})
    else:
        fields = {"status": "rejected",
                  "error": str(answer.get("error") or answer.get("detail")
                               or f"Schwab answered {status}")[:500]}
    store.update(ticket_id, updated_at=_now(), **fields)
    if fields["status"] == "sent":
        log.info("live_order: ticket %s sent as order %s (%s)", ticket_id,
                 fields["order_id"], t["alias"])
    else:
        log.warning("live_order: ticket %s %s", ticket_id, fields["status"])
    _publish(bus, key, _ticket_view(store.get(ticket_id)))
    _publish_today(bus)


# ── status ───────────────────────────────────────────────────────────────────

def _read_order(t):
    """Schwab's own JSON for a sent ticket's order, or None. A READ."""
    try:
        status, order = _get(f"/orders/{t['account_hash']}/{t['order_id']}",
                             timeout=_TIMEOUT["read"])
    except requests.RequestException:
        return None
    return order if status == 200 and isinstance(order, dict) else None


def _refresh(t):
    """Bring one ticket up to date with Schwab and return it as stored: expire a
    stale preview, settle an ``unknown``, or read a sent order's status. Reads
    only; nothing is ever sent again."""
    ticket_id = t["ticket_id"]
    if t["status"] == "previewed" and t["expires_at"] <= _now():
        store.update(ticket_id, status="expired", updated_at=_now())
    elif t["status"] == "unknown":
        found = _reconcile(t)
        if found:
            store.update(ticket_id, status="sent", order_id=found, updated_at=_now(),
                         error="Schwab's answer never came back; the order was found "
                               "in the account")
    elif t["status"] == "sent" and t.get("order_id") \
            and not live_order.order_is_final(t.get("order_status")):
        order = _read_order(t)
        if order is not None and isinstance(order.get("status"), str):
            fields = {"order_status": order["status"][:40], "updated_at": _now()}
            if order["status"].upper() == "FILLED" and t.get("filled_at") is None:
                fields.update(_fill_fields(order))
            store.update(ticket_id, **fields)
    return store.get(ticket_id)


def _fill_fields(order) -> dict:
    """The store's fill columns from Schwab's FILLED order: the net price per
    unit and when it filled (its ``closeTime``, else now)."""
    price, source = live_order.fill_price(order)
    at = None
    try:
        when = _dt.datetime.fromisoformat(str(order.get("closeTime")))
        at = when.timestamp() if when.tzinfo is not None else None
    except ValueError:
        at = None
    return {"fill_price": price, "fill_source": source, "filled_at": at or _now()}


def _refreshed(bus, t):
    """:func:`_refresh`, and when the order has just filled, say so: the fills
    view and a Portfolio rebuild. Returns the ticket as stored."""
    was = t.get("filled_at")
    t = _refresh(t)
    if t is not None and was is None and t.get("filled_at") is not None:
        log.info("live_order: ticket %s filled at %s (%s)", t["ticket_id"],
                 t.get("fill_price"), t.get("fill_source"))
        _publish_fills(bus)
        _ask_portfolio_refresh(bus)
    return t


def _ask_portfolio_refresh(bus) -> None:
    """Ask the Portfolio service to read the positions again, so the new trade
    is on its page. A failure is logged: the page catches up on its own read."""
    try:
        bus.enqueue_command("cmd:portfolio", {"type": "refresh"})
    except Exception:  # noqa: BLE001 - the fill is recorded either way
        log.warning("live_order: the portfolio refresh could not be asked for")


def _status(bus, args) -> None:
    ticket_id = args.get("ticket_id")
    try:
        key = live_order.ticket_key(ticket_id)
    except ValueError:
        return
    t = store.get(ticket_id)
    if t is None:
        return
    _publish(bus, key, _ticket_view(_refreshed(bus, t)))
    _publish_today(bus)


# ── cancel (Phase 3) ─────────────────────────────────────────────────────────

def _cancel(bus, args) -> None:
    """Cancel the opening order of a ticket THIS app sent, while Schwab still
    says it can be cancelled. Any hour, in ``preview`` or ``live`` (never while
    off). Once the opening order has filled, its exits are working orders of
    their own and are managed in ThinkorSwim."""
    ticket_id = args.get("ticket_id")
    try:
        key = live_order.ticket_key(ticket_id)
    except ValueError:
        log.warning("live_order cancel: bad ticket id ignored")
        return
    t = store.get(ticket_id)
    if t is None:
        _publish(bus, key, _refusal_view(ticket_id, "no such ticket"))
        return
    reason = None
    order = None
    if not live_orders_config.cancel_allowed():
        reason = "live orders are off (Settings, Configuration, Live orders)"
    elif t["status"] != "sent" or not t.get("order_id"):
        reason = f"this ticket is {t['status']}: there is no order of it to cancel"
    else:
        order = _read_order(t)
        if order is None:
            reason = "Schwab's order could not be read; try again"
        elif order.get("cancelable") is not True:
            reason = (f"Schwab says the order is {str(order.get('status') or 'not working')}"
                      " and cannot be cancelled")
    if order is not None and isinstance(order.get("status"), str):
        store.update(ticket_id, order_status=order["status"][:40], updated_at=_now())
    if reason is not None:
        _publish(bus, key, _ticket_view(store.get(ticket_id), {"error": reason}))
        _publish_today(bus)
        return
    try:
        status, answer = _delete(f"/orders/{t['account_hash']}/{t['order_id']}",
                                 timeout=_TIMEOUT["place"])
    except requests.RequestException:
        status, answer = None, {"cancelled": None, "error": "no answer from the proxy"}
    answer = live_order.scrub(answer) if isinstance(answer, dict)         else {"error": str(answer)[:300]}
    cancelled = answer.get("cancelled")
    after = _read_order(t)
    if after is not None and isinstance(after.get("status"), str):
        store.update(ticket_id, order_status=after["status"][:40], updated_at=_now())
    if cancelled is True:
        note = "Cancel sent to Schwab."
        log.info("live_order: ticket %s order cancel accepted (%s)", ticket_id, t["alias"])
    elif cancelled is False or (status is not None and 400 <= status < 500):
        note = ("Schwab refused the cancel: "
                + str(answer.get("error") or answer.get("detail") or status)[:300])
        log.warning("live_order: ticket %s cancel refused (%s)", ticket_id, status)
    else:
        note = ("No answer to the cancel. Check the order's status below or in "
                "ThinkorSwim before asking again.")
        log.warning("live_order: ticket %s cancel unanswered", ticket_id)
    _publish(bus, key, _ticket_view(store.get(ticket_id), {"error": note}))
    _publish_today(bus)


# ── today's orders (Phase 3) ─────────────────────────────────────────────────

def _day_start(now):
    """The epoch of midnight Central on ``now``'s date."""
    day = _dt.datetime.fromtimestamp(now, _CT).date()
    return _dt.datetime.combine(day, _dt.time(0), tzinfo=_CT).timestamp()


def _today_row(t) -> dict:
    """One sent ticket as a row of the day's list: alias only, never a hash."""
    return {"ticket_id": t["ticket_id"], "alias": t.get("alias"), "symbol": t.get("symbol"),
            "structure": t.get("structure"), "contracts": t.get("contracts"),
            "limit": t.get("limit_price"), "debit": bool(t.get("debit")),
            "max_loss": t.get("max_loss"), "status": t.get("status"),
            "order_id": t.get("order_id"), "order_status": t.get("order_status"),
            "sent_at": _iso(t.get("sent_at")), "error": t.get("error"),
            "can_cancel": live_order.offers_cancel(t.get("status"), t.get("order_status"))}


def _publish_today(bus, refresh=False) -> None:
    """Publish ``live_order.TODAY_KEY``: every ticket sent toward Schwab since
    midnight Central, newest first. ``refresh`` reads each open one first."""
    now = _now()
    rows = []
    for t in store.sent_since(_day_start(now), _TODAY_MAX):
        if refresh:
            t = _refreshed(bus, t)
        rows.append(_today_row(t))
    _publish(bus, live_order.TODAY_KEY, {
        "checked_at": _iso(now), "mode": live_orders_config.mode(), "orders": rows})


def _list_today(bus, args) -> None:
    _publish_today(bus, refresh=True)


# ── fills (2026-12-19) ───────────────────────────────────────────────────────

def _fill_row(t) -> dict:
    """One filled ticket as the fills view carries it: alias only, never a hash.
    ``legs`` is None for a ticket from before the legs were stored."""
    return {"ticket_id": t["ticket_id"], "alias": t.get("alias"),
            "symbol": t.get("symbol"), "structure": t.get("structure"),
            "contracts": t.get("contracts"), "debit": bool(t.get("debit")),
            "limit": t.get("limit_price"), "fill_price": t.get("fill_price"),
            "fill_source": t.get("fill_source"), "filled_at": _iso(t.get("filled_at")),
            "filled_epoch": t.get("filled_at"),
            "legs": t.get("legs") if isinstance(t.get("legs"), list) else None}


def _publish_fills(bus) -> None:
    """Publish ``live_order.FILLS_KEY``: every ticket filled since midnight
    Central, newest first."""
    now = _now()
    rows = [_fill_row(t) for t in store.filled_since(_day_start(now), _TODAY_MAX)]
    _publish(bus, live_order.FILLS_KEY, {"checked_at": _iso(now), "fills": rows})


def watch_once(bus) -> int:
    """One pass of the fill watch: read every ticket sent today whose order may
    still change. Returns how many were read. Never raises."""
    try:
        if live_orders_config.mode() == "off":
            return 0
        open_ = store.open_sent_since(_day_start(_now()), _TODAY_MAX)
        for t in open_:
            _refreshed(bus, t)
        if open_:
            _publish_today(bus)
        return len(open_)
    except Exception:  # noqa: BLE001 - the watch must not die; the next pass tries again
        _degrade.degraded(AREA, detail="fill watch")
        return 0


def watch_fills(bus, stop) -> None:
    """The fill watch's thread: :func:`watch_once` every ``[fills] poll_sec``
    until ``stop`` is set. The fills view is published once at the start, so a
    restart keeps the day's fills on the pages."""
    try:
        _publish_fills(bus)
    except Exception:  # noqa: BLE001
        _degrade.degraded(AREA, detail="fills view")
    while not stop.is_set():
        watch_once(bus)
        stop.wait(live_orders_config.fills()["poll_sec"])


_WATCH = {"thread": None, "stop": None}


def start_fill_watch(bus):
    """Start :func:`watch_fills` on a daemon thread; returns its stop event.
    ONE per process: while it is alive its own stop event is returned (the
    scheduler loop that calls this is restarted after a crash)."""
    import threading
    th = _WATCH["thread"]
    if th is not None and th.is_alive():
        return _WATCH["stop"]
    stop = threading.Event()
    th = threading.Thread(target=watch_fills, args=(bus, stop), daemon=True,
                          name="live-order-fills")
    _WATCH.update(thread=th, stop=stop)
    th.start()
    return stop


_COMMANDS = {"quote": _quote, "preview": _preview, "place": _place, "status": _status,
             "cancel": _cancel, "today": _list_today}


def handle(bus, command) -> None:
    """Answer one ``cmd:live_order`` command. A command older than
    ``max_command_age_sec``, or with no time on it, is dropped unread."""
    fn = _COMMANDS.get(command.type)
    if fn is None:
        log.warning("unknown live_order command %r ignored", command.type)
        return
    age = _age_sec(getattr(command, "ts", None))
    if age is None or age > live_orders_config.max_command_age_sec() or age < -60:
        log.warning("live_order %s dropped: %s", command.type,
                    "no time on it" if age is None else f"{age:.0f} s old")
        return
    args = command.args if isinstance(command.args, dict) else {}
    fn(bus, args)
