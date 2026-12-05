"""Click-through on the published screens: it must land somewhere that exists.

The pages navigate with the PRIVATE app's route table, and ``live_screens``
re-maps most of those paths — ``/options/matrix`` is served at ``/opportunity``,
``/options/flow`` at ``/flow``, ``/sentiment/bullbear`` at ``/bullbear``. Only
``/sentiment`` survives by coincidence of naming, so on the Desk and the Flow
Alerts tape every internal link was a 404 and the whole feature read as broken.

Two sub-problems, two answers:

* a published page that lives at a DIFFERENT path is navigated to at that path.
  The map is DERIVED from ``live_screens.SCREENS`` — each Screen names both the
  route the private app serves it at and the route this origin publishes it at,
  so the two cannot disagree and there is no second table to maintain.
* a route that is deliberately NOT published — ``/options/portfolio`` (the
  Paper Account), ``/portfolio`` — has nowhere to go, so the control is not drawn as
  clickable and the handler refuses. No public stand-in is invented for it, and
  nothing links to ``app.neuralstrike.co``: the site must never advertise the
  private app.
"""
import ast
import pathlib

import pytest

import live_screens

_MAIN = pathlib.Path(__file__).resolve().parents[1] / "main.py"
_PAGES = pathlib.Path(__file__).resolve().parents[1] / "pages"


# --- the map is derived, and its halves are checked against reality ---------

def test_public_routes_maps_each_private_route_to_the_screen_that_publishes_it():
    """Derived from the table, never written out a second time."""
    expected = {}
    for s in live_screens.SCREENS:
        expected.setdefault(s.private_route, s.route)
    assert live_screens.PUBLIC_ROUTES == expected
    assert live_screens.PUBLIC_ROUTES, "an empty map would make every test vacuous"


def test_a_dealer_positioning_click_lands_on_the_plain_gamma_screen():
    """FOUR screens render ``options.gamma`` — Gamma, Net Prem and the two
    Premium Divergence boards — so ``/options/gamma`` has four candidates and
    the table's ORDER decides. That is the one place order is load-bearing, so
    it is asserted rather than left to be discovered."""
    assert live_screens.PUBLIC_ROUTES["/options/gamma"] == "/gamma"


def _page_routes_to_modules():
    """``{route: {dotted page module}}`` read off ``main.py``'s own source.

    ``@_page("/x")`` decorates a function whose body does
    ``from pages... import <module>``, which is the only statement of what the
    private app serves where. Reading it here is what stops ``private_route``
    becoming a field someone typed once and nobody ever checked."""
    tree = ast.parse(_MAIN.read_text(encoding="utf-8"))
    out = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        routes = [d.args[0].value for d in node.decorator_list
                  if isinstance(d, ast.Call) and isinstance(d.func, ast.Name)
                  and d.func.id == "_page" and d.args
                  and isinstance(d.args[0], ast.Constant)]
        if not routes:
            continue
        mods = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.ImportFrom) and (sub.module or "") == "pages":
                mods |= {a.name for a in sub.names}
            elif isinstance(sub, ast.ImportFrom) \
                    and (sub.module or "").startswith("pages."):
                pkg = sub.module[len("pages."):]
                mods |= {f"{pkg}.{a.name}" for a in sub.names}
        for route in routes:
            out.setdefault(route, set()).update(mods)
    return out


def test_every_screen_names_the_route_the_private_app_really_serves_it_at():
    """THE NON-DRIFT GUARD.

    ``private_route`` is the one field with no runtime consequence on the
    private app, so a typo in it would show up only as a 404 on the public
    site. This reads main.py and asserts that the route each screen names is
    (a) a route main registers and (b) the one that renders that screen's own
    page module."""
    served = _page_routes_to_modules()
    assert served, "no @_page routes found — the check would be vacuous"
    for s in live_screens.SCREENS:
        assert s.private_route in served, (
            f"{s.slug} names private_route {s.private_route!r}, which main.py "
            "does not register")
        assert s.module in served[s.private_route], (
            f"{s.slug} names private_route {s.private_route!r}, but main.py "
            f"renders pages.{sorted(served[s.private_route])} there — not "
            f"pages.{s.module}")


# --- the shell resolves a route to wherever it lives in THIS process --------

@pytest.fixture
def published():
    import shell
    shell.publish(live_screens.PUBLIC_ROUTES)
    yield
    shell.unpublish()


def test_the_private_process_resolves_every_route_to_itself():
    """⚠ THE ONE THAT PROTECTS THE APP. With no ``publish()`` the seam is a
    pass-through, so ``navigate_to`` is ``ui.navigate.to`` and every route —
    published or not — stays navigable."""
    import shell
    for route in ("/options/matrix", "/options/flow", "/sentiment/bullbear",
                  "/options/paper", "/options/captured",
                  "/options/gamma", "/sentiment"):
        assert shell.route_for(route) == route
        assert shell.can_navigate(route) is True


def test_the_published_process_remaps_what_it_serves(published):
    import shell
    assert shell.route_for("/options/matrix") == "/opportunity"
    assert shell.route_for("/options/flow") == "/flow"
    assert shell.route_for("/sentiment/bullbear") == "/bullbear"
    assert shell.route_for("/options/gamma") == "/gamma"
    assert shell.route_for("/sentiment") == "/sentiment"


def test_the_published_process_refuses_a_route_it_does_not_serve(published):
    """Deliberately unpublished — the Paper Account and the brokerage
    Portfolio are the owner's. (The Paper Ledger and Captured Signals were
    examples here until the owner published them read-only, 2026-12-04.)"""
    import shell
    for route in ("/options/portfolio", "/portfolio",
                  "/settings", "/terminate"):
        assert shell.route_for(route) is None
        assert shell.can_navigate(route) is False


def test_navigate_to_an_unserved_route_is_a_no_op(published, monkeypatch):
    import shell
    went = []
    monkeypatch.setattr(shell.ui.navigate, "to",
                        lambda *a, **k: went.append(a))
    shell.navigate_to("/options/portfolio")
    assert went == []
    shell.navigate_to("/options/matrix")
    assert went == [("/opportunity",)]


# --- no page reaches ui.navigate.to behind the seam's back ------------------
# Enumerated over the page modules a published screen can reach, so a page
# added next year is covered without anyone remembering to add it here.

def _module_path(dotted):
    return _PAGES.joinpath(*dotted.split(".")).with_suffix(".py")


def _reachable_modules():
    """Every ``pages.*`` module transitively imported by a published screen."""
    seen, todo = set(), [s.module for s in live_screens.SCREENS]
    while todo:
        dotted = todo.pop()
        if dotted in seen:
            continue
        seen.add(dotted)
        path = _module_path(dotted)
        if not path.is_file():
            continue
        pkg = dotted.rsplit(".", 1)[0] if "." in dotted else ""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if n.level:                    # from .handoff import send_to_gamma
                    mod = f"{pkg}.{mod}" if mod else pkg
                    found |= {f"{mod}.{a.name}" if mod else a.name
                              for a in n.names}
                elif mod == "pages":
                    found |= {a.name for a in n.names}
                elif mod.startswith("pages."):
                    sub = mod[len("pages."):]
                    found.add(sub)
                    found |= {f"{sub}.{a.name}" for a in n.names}
            elif isinstance(n, ast.Import):
                found |= {a.name[len("pages."):] for a in n.names
                          if a.name.startswith("pages.")}
        todo += [m for m in found if _module_path(m).is_file()]
    return sorted(seen)


def _navigate_calls(tree):
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "to"
            and isinstance(n.func.value, ast.Attribute)
            and n.func.value.attr == "navigate"]


def test_the_walk_reaches_the_pages_that_actually_navigate():
    """Non-vacuity: the closure must really contain the navigating modules."""
    reachable = set(_reachable_modules())
    assert {"desk", "options.gamma", "options.handoff"} <= reachable
    assert len(reachable) > 20, reachable


def test_no_reachable_page_navigates_to_an_internal_route_behind_the_seam():
    """THE ENUMERATION.

    A bare ``ui.navigate.to("/options/matrix")`` is correct in the private app
    and a 404 on the public origin, and nothing about reading the line says
    which process it will run in. So the rule is ABSOLUTE for every page a
    published screen can reach — no "unless it is behind a gate", which would
    make the reviewer of the next page re-derive whether that gate really
    closes. ``shell.navigate_to`` is the identity in the private app, so
    uniformity is free.

    ⚠ Scoped by the IMPORT CLOSURE of the published screens, which
    over-approximates what a published render can actually reach (a page may
    import another for one pure helper). Over-approximating is the
    safe direction here: the cost is routing a private-only navigation through
    a no-op resolver."""
    offenders = []
    for dotted in _reachable_modules():
        path = _module_path(dotted)
        if not path.is_file():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += [f"pages/{dotted.replace('.', '/')}.py:{call.lineno}"
                      for call in _navigate_calls(tree)]
    assert offenders == [], (
        f"{offenders} call ui.navigate.to directly. On live.neuralstrike.co "
        "the private route table does not exist, so that is a 404. Use "
        "shell.navigate_to(<private route>), which resolves it — or None.")


# --- what the Desk actually wires, in both processes ------------------------
# The Desk carries every one of the click-throughs, so it is driven here
# rather than asserted from source: a handler that navigates correctly and is
# never wired to anything looks identical in a file.

def _desk_clicks(monkeypatch):
    """``([targets], [row elements with a click listener])`` for one render.

    Every click listener the Desk just wired is DRIVEN with ``ui.navigate.to``
    captured, which is the only way to see where a lambda actually goes."""
    from nicegui import ui
    from pages import desk

    # ONE patch covers every module: ``from nicegui import ui`` binds the same
    # module object everywhere, so ``shell.ui.navigate`` and ``handoff.ui.
    # navigate`` ARE this object. Patching each separately would only look
    # thorough.
    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))

    before = set(ui.context.client.elements)
    desk.render()
    clickable = []
    for key, el in ui.context.client.elements.items():
        if key in before:
            continue
        for listener in el._event_listeners.values():
            if listener.type == "click":
                clickable.append(el)
                listener.handler(None)
    return went, clickable


def _seed_desk(monkeypatch):
    """Enough published data that every clickable panel really draws a row.

    A panel with a cold cache renders a placeholder and NO row, so without this
    the navigation assertions below would pass by drawing nothing at all."""
    import bus_client

    headline = {"id": "n1", "title": "A headline", "tickers": [],
                "url": "https://news.example/1", "source": "S", "sources": ["S"],
                "published_at": "2026-09-25T15:00:00+00:00"}
    data = {
        # Both keys: the private Desk reads ``news:feed`` and the published one
        # ``news:feed_public`` (``desk.bus_key``).
        "news:feed": {"items": [headline]},
        "news:feed_public": {"items": [headline]},
        # The two books the Desk used to merge. Seeded so that the tests below
        # prove it IGNORES them, rather than passing because nothing was there.
        "options:paper_account": {"positions": [
            {"position_id": "p1", "symbol": "SPY", "strategy": "PCS",
             "quantity": 1, "status": "OPEN", "rescue_state": "tested"}]},
        "options:captured": {"signals": [{"signal_id": "c1", "symbol": "QQQ",
                                          "status": "OPEN"}]},
        "options:matrix": {"rows": [{"symbol": "$SPX", "hotness": 50,
                                     "signal": "buy", "spot": 5000.0}]},
        "options:flow_alerts": {"alerts": [{"id": "f1", "symbol": "SPY",
                                            "type": "crossover", "side": "call",
                                            "text": "x", "ts": 1}]},
        "sentiment:bullbear": {"levels": {"sector": [
            {"symbol": "XLK", "name": "Technology", "trend": 1.0, "rs": 0.4,
             "day_move": 0.5}]}},
    }
    monkeypatch.setattr(bus_client, "read", lambda v: data.get(v))
    monkeypatch.setattr(bus_client, "read_full",
                        lambda v: (data.get(v), 1 if v in data else None))
    monkeypatch.setattr(bus_client, "read_versions",
                        lambda vs: {v: (1 if v in data else None) for v in vs})


def test_the_private_desk_navigates_exactly_where_it_always_did(monkeypatch):
    """⚠ THE ONE THAT PROTECTS THE APP. Every one of these click-throughs is
    how the Desk stays as terse as it is — a row you cannot open is a row you
    have to go and find."""
    _seed_desk(monkeypatch)
    went, _ = _desk_clicks(monkeypatch)
    assert "/sentiment" in went                     # the regime card
    assert "/options/matrix" in went                # an Opportunity row
    assert "/options/flow" in went                  # a Flow row
    assert "/sentiment/bullbear" in went            # the Bull/Bear strip
    assert "/options/gamma" in went                 # a dealer row
    assert "/news" in went                          # "All headlines"
    # The Desk holds no position, so nothing on it opens either book's page.
    assert not {"/options/paper", "/options/captured",
                "/options/portfolio"} & set(went)


def test_the_published_desk_navigates_only_where_this_origin_serves(
        monkeypatch, published):
    """Nothing 404s, and nothing points at the private app."""
    _seed_desk(monkeypatch)
    went, _ = _desk_clicks(monkeypatch)
    served = {s.route for s in live_screens.SCREENS}
    assert set(went) <= served, f"404 on the live origin: {set(went) - served}"
    # And the remap really happened rather than the page drawing nothing.
    assert {"/opportunity", "/flow", "/bullbear", "/sentiment", "/gamma",
            "/news"} <= set(went)


def _desk_texts():
    from nicegui import ui
    from pages import desk

    before = set(ui.context.client.elements)
    desk.render()
    return [getattr(e, "text", None)
            for key, e in ui.context.client.elements.items() if key not in before]


def test_the_private_desk_draws_no_position_even_with_both_books_published(
        monkeypatch):
    """The Positions panel left the Desk. With an at-risk paper trade and a
    captured signal both published, none of it reaches the page."""
    _seed_desk(monkeypatch)
    texts = [t for t in _desk_texts() if t]
    assert "A headline" in texts                    # the seed really painted
    assert "Positions" not in texts
    assert "AT RISK" not in texts and "PAPER" not in texts
    assert not any(t.startswith("OPEN ") for t in texts)


def test_the_published_desk_draws_no_position_either(monkeypatch, published):
    """The paper account and the captured tape are the OWNER'S positions. They
    used to be drawn on the public Desk as rows that opened nothing; now the
    public Desk does not read them at all."""
    from pages import desk

    _seed_desk(monkeypatch)
    texts = [t for t in _desk_texts() if t]
    assert "A headline" in texts
    assert "Positions" not in texts
    assert "AT RISK" not in texts and "PAPER" not in texts
    polled = {desk.bus_key(v) for v in desk.VIEWS}
    assert not {"options:paper_account", "options:captured"} & polled
    assert "news:feed_public" in polled and "news:feed" not in polled


def test_a_headline_row_is_never_a_click_through_on_either_origin(monkeypatch):
    """Its headline is the link (to the article); a row click on top of it
    would fire both. The one way on to /news is "All headlines"."""
    from nicegui import ui
    from pages import desk

    _seed_desk(monkeypatch)
    went, clickable = _desk_clicks(monkeypatch)
    assert went.count("/news") == 1
    more = [el for el in clickable if getattr(el, "text", None) == desk.NEWS_MORE]
    assert len(more) == 1
    links = [el for el in ui.context.client.elements.values()
             if isinstance(el, ui.link) and el.text == "A headline"]
    assert links and all(el.props.get("href") == "https://news.example/1"
                         for el in links)
    assert not any(el in clickable for el in links)


def test_the_flow_tape_hands_off_to_the_published_gamma_screen(monkeypatch,
                                                               published):
    """``/options/flow``'s SYMBOL CELL hands off through ``handoff.
    send_to_gamma``, which both stashes the symbol and navigates. (⚠ It was the
    ROW click until 2026-09-19; the page-kit standard links the cell that names
    the row and leaves the row alone. The hand-off itself is unchanged, which is
    why this test is.) ⚠ The published Gamma screen PINS its symbol, so the
    stash cannot be honoured there and the visitor lands on the pinned board —
    the page says which symbol it is showing, and a 404 is the worse of the
    two. Recorded here so the trade-off cannot change silently."""
    from pages.options import handoff

    went = []
    monkeypatch.setattr(handoff.ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    monkeypatch.setattr(handoff.ui, "notify", lambda *a, **k: None)
    handoff.send_to_gamma("SPY")
    assert went == ["/gamma"]


# --- the Opportunity Board opens a Symbol Dossier ---------------------------
# ``/symbol`` was unpublished until 2026-12-04, when the dossier went on the
# website READ-ONLY at ``/ticker`` (it looks nothing up there). The board's link
# is drawn wherever ``shell.can_navigate`` says a dossier is served, so it is
# now drawn on both origins, and on the website it lands on ``/ticker``.

def test_the_dossier_is_published_at_ticker():
    """The premise of the tests below."""
    assert live_screens.PUBLIC_ROUTES["/symbol"] == "/ticker"


def test_a_query_string_survives_the_seam(published, monkeypatch):
    """The dossier's ticker rides in the address. The PATH is resolved and the
    query kept; a path this origin does not serve still goes nowhere."""
    import shell
    went = []
    monkeypatch.setattr(shell.ui.navigate, "to",
                        lambda *a, **k: went.append(a[0]))
    shell.navigate_to("/symbol?symbol=MU")
    shell.navigate_to("/options/analyze?v=3")
    assert went == ["/ticker?symbol=MU"]


def test_the_private_app_keeps_its_query_strings(monkeypatch):
    import shell
    went = []
    monkeypatch.setattr(shell.ui.navigate, "to",
                        lambda *a, **k: went.append(a[0]))
    shell.navigate_to("/symbol?symbol=MU")
    shell.navigate_to("/options/analyze?v=3")
    assert went == ["/symbol?symbol=MU", "/options/analyze?v=3"]


def _matrix_table(monkeypatch, rows):
    """Render the board over ``rows`` and return its table element."""
    import bus_client
    from nicegui import ui
    from pages.options import matrix

    payload = {"rows": rows}
    monkeypatch.setattr(bus_client, "read_full", lambda v: (payload, 1))
    monkeypatch.setattr(bus_client, "read", lambda v: payload)
    monkeypatch.setattr(bus_client, "read_version", lambda v: 1)
    before = set(ui.context.client.elements)
    matrix.render()
    new = [e for key, e in ui.context.client.elements.items()
           if key not in before]
    tables = [e for e in new if isinstance(e, ui.table)]
    assert len(tables) == 1
    table = tables[0]
    # Whether THIS render's own copy promises a dossier (the client is shared
    # across tests, so only elements this render added are read).
    #
    # ⚠ CHANGED 2026-09-19: this read the page's LABELS alone, and the label it
    # found was the description sentence under the in-body title. The page-kit
    # standard deletes that line from every page — the sentence now lives in
    # ``page_help.HELP_MD["/options/matrix"]``, which only the private app
    # mounts. So the promise the reader actually meets is the one in the linked
    # cell's own tooltip ("Open the Symbol Dossier"), which is origin-
    # conditional by construction rather than by a second ``if linked``. Both
    # sources are read, so a page that reintroduces a sentence is covered too.
    words = [getattr(e, "text", "") or "" for e in new if isinstance(e, ui.label)]
    words += [s.template for s in table.slots.values() if s.template]
    table.says_dossier = any("dossier" in w.lower() for w in words)
    return table


def _dossier_listeners(table):
    from pages.options import matrix
    return [lst for lst in table._event_listeners.values()
            if lst.type == matrix.DOSSIER_EVENT]


class _Evt:
    def __init__(self, args):
        self.args = args


def test_the_private_board_opens_a_symbols_dossier(monkeypatch):
    """⚠ THE ONE THAT PROTECTS THE APP: the symbol cell is a link, and the
    link lands on ``/symbol?symbol=MU`` through the seam."""
    from nicegui import ui
    from pages.options import matrix

    table = _matrix_table(monkeypatch, [{"symbol": "MU"}])
    assert table.slots["body-cell-symbol"].template \
        == matrix.symbol_slot(linked=True)
    assert table.rows[0]["_dossier"] == "MU"
    assert table.says_dossier

    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    listeners = _dossier_listeners(table)
    assert len(listeners) == 1
    listeners[0].handler(_Evt("MU"))
    assert went == ["/symbol?symbol=MU"]


def test_the_private_board_refuses_a_symbol_the_allow_list_refuses(monkeypatch):
    """The handler re-checks: the event carries whatever the browser sends."""
    from nicegui import ui

    table = _matrix_table(monkeypatch, [{"symbol": "MU"}])
    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    (listener,) = _dossier_listeners(table)
    for bad in ("MU&x=1", "../settings", "", None, {"symbol": "MU"}):
        listener.handler(_Evt(bad))
    assert went == []


def test_the_published_board_opens_the_published_dossier(monkeypatch, published):
    """The website serves the dossier at ``/ticker``, so the board's symbol
    cell is a link there too, and it lands on this origin's address."""
    from nicegui import ui
    from pages.options import matrix

    table = _matrix_table(monkeypatch, [{"symbol": "MU"}])
    assert table.slots["body-cell-symbol"].template         == matrix.symbol_slot(linked=True)
    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    (listener,) = _dossier_listeners(table)
    listener.handler(_Evt("MU"))
    assert went == ["/ticker?symbol=MU"]


# --- Flow Alerts opens a symbol's Dealer Positioning ------------------------
# The twin of the board's dossier link, and it needs its own driving test for
# the same reason: ``flow._open_gamma`` is the ONLY thing between a string the
# browser emitted and a symbol that reaches a Schwab chain fetch and a Redis
# key name (``cache:options:gamma_pub:<SYMBOL>``). A source grep over
# ``render`` cannot see whether the re-check is wired, or whether it works.
#
# ⚠ Unlike ``/symbol``, ``/options/gamma`` IS published (as ``/gamma``), so
# this link is drawn on BOTH origins - exactly as the row click was. The
# origin-conditional half is pinned by ``test_flow_page.py``'s slot test.

_FLOW_ALERT = {"type": "crossover", "side": "calls_over", "symbol": "SPY",
               "ts": 1754750000, "call_prem": 1200000.0, "put_prem": 400000.0,
               "id": "SPY|crossover|calls_over|1754750000",
               "text": "SPY - call premium overtook puts"}


def _flow_table(monkeypatch, alerts):
    """Render the tape over ``alerts`` and return its table element."""
    import bus_client
    from nicegui import ui
    from pages.options import flow

    payload = {"date": "2026-09-19", "alerts": alerts}
    monkeypatch.setattr(bus_client, "read_full", lambda v: (payload, 1))
    monkeypatch.setattr(bus_client, "read", lambda v: payload)
    monkeypatch.setattr(bus_client, "read_version", lambda v: 1)
    before = set(ui.context.client.elements)
    flow.render()
    tables = [e for key, e in ui.context.client.elements.items()
              if key not in before and isinstance(e, ui.table)]
    assert len(tables) == 1
    return tables[0]


def _gamma_listeners(table):
    from pages.options import flow
    return [lst for lst in table._event_listeners.values()
            if lst.type == flow.GAMMA_EVENT]


def test_the_flow_tapes_symbol_opens_dealer_positioning(monkeypatch):
    """⚠ THE ONE THAT PROTECTS THE FEATURE: the symbol cell is a link, the
    handler is wired, and the click both stashes the symbol and navigates."""
    from nicegui import ui
    from pages.options import flow, handoff

    table = _flow_table(monkeypatch, [_FLOW_ALERT])
    assert table.slots["body-cell-symbol"].template == \
        flow.gamma_symbol_slot(linked=True)

    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    (listener,) = _gamma_listeners(table)
    listener.handler(_Evt("SPY"))
    assert went == ["/options/gamma"]
    # ...and the destination page is told which symbol (one-shot, so reading it
    # here also leaves no stash behind to hijack a later test's gamma build).
    assert handoff.take_pending_gamma() == "SPY"


def test_the_flow_tape_refuses_a_symbol_the_allow_list_refuses(monkeypatch):
    """The handler re-checks, because the event carries whatever the browser
    sent - and this symbol reaches a chain fetch and a Redis key name, not just
    a URL. Nothing navigates and nothing is stashed."""
    from nicegui import ui
    from pages.options import handoff

    table = _flow_table(monkeypatch, [_FLOW_ALERT])
    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a[0]))
    (listener,) = _gamma_listeners(table)
    for bad in ("SPY&x=1", "../settings", "SPY QQQ", "TOOLONGSYM", "<b>", "",
                None, {"symbol": "SPY"}):
        listener.handler(_Evt(bad))
    assert went == []
    assert handoff.take_pending_gamma() is None
