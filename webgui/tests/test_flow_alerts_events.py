"""The Flow Alerts page wired up: picks, replay, what the website may show, and
what is sent to the browser."""
import asyncio
import html as _html
import re
import types

import pytest
from test_flow_alerts_model import HALF, raw

import app_settings
import bus_client
from pages import copy
from pages.options import flow
from pages.options import flow_alerts_picks as pk

DATE = HALF.isoformat()
TALLY = {"bought": 250.0, "sold": 350.0, "unlabelled": 400.0}


class Page:
    """One render, its events, its poll, and the scripts it sent."""

    def __init__(self):
        from nicegui import context, ui
        layout = context.client.layout
        before = set(layout._event_listeners)
        with ui.card() as self.card:
            flow.render()
        self.on = {e.type: e.handler for k, e in layout._event_listeners.items()
                   if k not in before}

    def send(self, event, args):
        with self.card:
            self.on[event](types.SimpleNamespace(args=args))

    def _timers(self):
        return [t for t in self.card.descendants() if type(t).__name__ == "Timer"]

    def poll(self):
        (tick,) = [t.callback for t in self._timers() if t.interval == 2.0]

        async def go():
            with self.card:
                await tick()
        asyncio.run(go())

    @property
    def sent(self):
        """How many times a script went out: once per paint that changed anything."""
        return len([t for t in self._timers() if t.interval == 0.05])

    @property
    def html(self):
        return " ".join(str(getattr(e, "content", "")) for e in self.card.descendants()
                        if type(e).__name__ == "Html")

    @property
    def text(self):
        return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", self.html)).split())

    @property
    def chosen(self):
        """The symbol the side list shows."""
        got = re.search(r'id="[^"]*-chosen".*?<h3[^>]*>([^<]*)</h3>', self.html, re.S)
        return got and got.group(1)


def publish(*rows, date=DATE):
    bus_client.bus().cache_set("cache:" + flow.VIEW, {"date": date, "alerts": list(rows)})


def publish_sides(contracts, date=DATE, public=True):
    bus_client.bus().cache_set("cache:" + flow.SIDES_VIEW,
                               {"date": date, "public": public, "contracts": contracts})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    import shell
    from pages.options import handoff
    bus_client.reset()
    monkeypatch.setattr(shell, "is_public", lambda: False)
    saved = {}
    monkeypatch.setattr(app_settings, "get",
                        lambda k, _real=app_settings.get: saved.get(k, _real(k)))
    monkeypatch.setattr(app_settings, "set", saved.__setitem__)
    yield saved
    handoff.take_pending_gamma()
    bus_client.reset()


@pytest.fixture
def went(monkeypatch):
    from nicegui import ui
    to = []
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: to.append(a[0]))
    return to


@pytest.fixture
def clock(monkeypatch):
    now = types.SimpleNamespace(t=1000.0)
    monkeypatch.setattr(flow, "time", types.SimpleNamespace(monotonic=lambda: now.t))
    return now


def go_public(monkeypatch, on=True):
    import shell
    monkeypatch.setattr(shell, "is_public", lambda: on)


def three():
    return (raw("uoa", "call", "09:10", "QQQ"), raw("uoa", "put", "09:40", "QQQ"),
            raw("big_delta", "call", "10:10", "SPY"))


# ── what the website may show ────────────────────────────────────────────────

def scripts(monkeypatch):
    """Everything handed to the browser as script, in order."""
    out = []
    real = flow._panel.script
    monkeypatch.setattr(flow._panel, "script",
                        lambda uid, data: out.append(real(uid, data)) or out[-1])
    return out


def test_a_held_alert_leaves_no_trace_on_the_website(monkeypatch):
    held = raw("hiro_surge", None, "10:20", "ZZHELD", public=False, text="ZZTEXT")
    publish(*three(), held)
    app = Page()
    assert "ZZHELD" in app.html and "4 alerts in 3 symbols" in app.text
    go_public(monkeypatch)
    sent = scripts(monkeypatch)
    web = Page()
    everything = web.html + "".join(sent)
    assert sent and "ZZHELD" not in everything and "ZZTEXT" not in everything
    assert held["id"] not in everything
    assert "3 alerts in 2 symbols" in web.text
    web.send(pk.SYMBOL_EVENT, "ZZHELD")
    web.send(pk.OPEN_EVENT, held["id"])
    assert "ZZHELD" not in web.html
    # ...and the shared build made for the website never answers the app.
    go_public(monkeypatch, False)
    assert "ZZHELD" in Page().html


def test_only_held_alerts_read_as_a_quiet_day_on_the_website(monkeypatch):
    publish(raw("hiro_flip", public=False))
    go_public(monkeypatch)
    assert flow._panel.QUIET in Page().text


def test_the_estimate_is_hidden_when_not_public(monkeypatch):
    rows = three()
    publish(*rows)
    publish_sides({r["id"]: {"poll": TALLY, "stream": None} for r in rows}, public=False)
    assert "Bought 25.0%" in Page().text
    go_public(monkeypatch)
    assert "Bought 25.0%" not in Page().text
    publish_sides({r["id"]: {"poll": TALLY, "stream": None} for r in rows}, public=True)
    assert "Bought 25.0%" in Page().text


def test_yesterday_is_hidden_when_not_public(monkeypatch):
    publish(*three())
    row = {"alert_id": "a", "symbol": "ZZOLD", "side": "call", "strike": 5.0,
           "expiry": DATE, "alert_type": "uoa", "verdict": "opened", "oi_ratio": .6,
           "oi_prev": 1.0, "oi_next": 9.0, "volume": 10.0}
    bus_client.bus().cache_set("cache:" + flow.FOLLOWUP_VIEW,
                               {"date": "2026-12-23", "public": False, "rows": [row]})
    assert "ZZOLD" in Page().html
    go_public(monkeypatch)
    assert "ZZOLD" not in Page().html


def test_an_estimate_from_another_day_is_not_shown():
    rows = three()
    publish(*rows)
    publish_sides({r["id"]: {"poll": TALLY, "stream": None} for r in rows}, date="2026-12-23")
    assert "Bought 25.0%" not in Page().text


# ── clicks ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("junk", [None, 5, {}, {"symbol": "SPY"}, [], ["SPY", "QQQ"], "NOPE",
                                  "x" * 10_000, "QQQ|99", "QQQ|", "|", "__proto__", True])
def test_events_ignore_unknown_payloads(fresh, went, junk):
    publish(*three())
    page = Page()
    before, sent = page.html, page.sent
    for event in (*pk.PICK_EVENTS, pk.GAMMA_EVENT):
        page.send(event, junk)
    assert page.html == before and page.sent == sent
    assert fresh == {} and went == []


def test_every_pick_repaints():
    rows = three()
    publish(*rows)
    page = Page()
    for event, value, want in (
            (pk.SYMBOL_EVENT, "SPY", "1 alert: 1 on calls"), (pk.CELL_EVENT, "QQQ|0930", None),
            (pk.OPEN_EVENT, rows[2]["id"], "1 alert: 1 on calls"), (pk.ORDER_EVENT, "name", None),
            (pk.VIEW_EVENT, "time", None), (pk.SORT_EVENT, "symbol", None),
            (pk.SIDE_EVENT, "put", "1 of 3 alerts shown")):
        before = page.html
        if event == pk.CELL_EVENT:
            value = next(f"QQQ|{c}" for c in page_columns())
        page.send(event, value)
        assert page.html != before, event
        assert want is None or want in page.text, event


def page_columns():
    from pages.options import flow_alerts_model as m
    cols = m.columns_of(HALF)
    a = m.alerts_of([raw("uoa", "call", "09:40")], HALF)[0]
    return [cols[m.column_index(a, cols)].key]


def test_a_row_click_picks_and_never_navigates(went):
    publish(*three())
    page = Page()
    assert page.chosen == "QQQ"
    page.send(pk.SYMBOL_EVENT, "SPY")
    assert page.chosen == "SPY" and went == []


def test_a_chip_is_saved_in_the_app(fresh):
    publish(*three())
    page = Page()
    page.send(pk.KIND_EVENT, "unusual")
    assert fresh == {flow.HIDDEN_KINDS_KEY: ["uoa"]}
    assert "1 of 3 alerts shown" in page.text
    assert "1 of 3 alerts shown" in Page().text       # a new page starts from it


def test_a_chip_is_not_saved_on_the_website(monkeypatch, tmp_path):
    """The website's store is frozen: the click works for this reader's page,
    and nothing reaches the file or the next visitor."""
    monkeypatch.undo()
    monkeypatch.setattr(app_settings, "_PATH", tmp_path / "settings.json")
    app_settings.freeze({})
    try:
        go_public(monkeypatch)
        publish(*three())
        page = Page()
        page.send(pk.KIND_EVENT, "unusual")
        assert "1 of 3 alerts shown" in page.text
        assert "3 alerts in 2 symbols" in Page().text
        assert not (tmp_path / "settings.json").exists()
    finally:
        app_settings.unfreeze()


def test_picks_are_per_page():
    publish(*three())
    one, two = Page(), Page()
    one.send(pk.SYMBOL_EVENT, "SPY")
    one.send(pk.VIEW_EVENT, "time")
    assert one.chosen == "SPY" and two.chosen == "QQQ"
    two.poll()
    assert two.chosen == "QQQ"


def test_a_symbol_gone_from_the_day_is_forgotten():
    publish(*three())
    page = Page()
    page.send(pk.SYMBOL_EVENT, "SPY")
    publish(raw("uoa", "call", "09:10", "IWM", day=HALF))
    page.poll()
    assert page.chosen == "IWM" and "SPY" not in page.html
    publish(*three())
    page.poll()
    assert page.chosen == "QQQ"                       # the old pick does not come back


# ── the Dealer Positioning link ──────────────────────────────────────────────

def test_the_gamma_link_hands_the_symbol_over(went):
    from pages.options import handoff
    publish(*three())
    Page().send(pk.GAMMA_EVENT, "SPY")
    assert went == ["/options/gamma"] and handoff.take_pending_gamma() == "SPY"


def test_the_gamma_link_refuses_what_the_ticker_rule_refuses(went):
    """The alert list itself is no licence: a name in it still has to pass."""
    from pages.options import handoff
    bad = ("SPY&x=1", "../settings", "TOOLONGSYM", "<b>")
    publish(*three(), *(raw("uoa", "call", "10:00", s) for s in bad))
    page = Page()
    for symbol in (*bad, "AAPL", "", None, {"symbol": "SPY"}):
        page.send(pk.GAMMA_EVENT, symbol)
    assert went == [] and handoff.take_pending_gamma() is None


def test_no_gamma_event_where_the_page_does_not_exist(monkeypatch):
    import shell
    monkeypatch.setattr(shell, "can_navigate", lambda route: False)
    publish(*three())
    page = Page()
    assert pk.GAMMA_EVENT not in page.on
    assert "Dealer Positioning" not in page.text


# ── new data, and a replay ───────────────────────────────────────────────────

def test_a_held_repaint_is_painted_on_off(clock):
    publish(*three())
    page = Page()
    page.send("fx_replay", "on")
    before = page.html
    publish(*three(), raw("uoa", "call", "10:40", "IWM"))
    page.poll()
    page.poll()
    assert page.html == before
    page.send("fx_replay", "off")
    assert "IWM" in page.html


def test_a_replay_that_never_says_off_runs_out(clock):
    publish(*three())
    page = Page()
    page.send("fx_replay", "on")
    publish(*three(), raw("uoa", "call", "10:40", "IWM"))
    page.poll()
    clock.t += 21
    page.poll()
    assert "IWM" in page.html


def test_a_pick_ends_a_replay(clock):
    publish(*three())
    page = Page()
    page.send("fx_replay", "on")
    publish(*three(), raw("uoa", "call", "10:40", "IWM"))
    page.poll()
    page.send(pk.SYMBOL_EVENT, "SPY")
    assert "IWM" in page.html
    publish(raw("uoa", "call", "10:50", "DIA"))
    page.poll()
    assert "DIA" in page.html                         # the hold is over


def test_a_new_minute_without_changes_sends_nothing():
    rows = three()
    publish(*rows)
    publish_sides({})
    page = Page()
    sent = page.sent
    page.poll()
    publish(*rows)
    publish_sides({"someone-else": {"poll": TALLY, "stream": None}})
    page.poll()
    assert page.sent == sent
    publish(*rows, raw("uoa", "call", "10:40", "IWM"))
    page.poll()
    assert page.sent == sent + 1


def test_pages_on_the_same_picks_share_one_build(monkeypatch):
    publish(*three())
    built = []
    real = flow._panel.panel
    monkeypatch.setattr(flow._panel, "panel", lambda *a, **k: built.append(1) or real(*a, **k))
    one, two = Page(), Page()
    assert len(built) == 1
    one.send(pk.SYMBOL_EVENT, "SPY")
    two.poll()
    assert len(built) == 2 and two.chosen == "QQQ"


def test_a_quiet_day_describes_the_market_in_the_desks_words():
    """"No alerts yet" would read as a page with nothing on it."""
    from pages import desk
    publish()
    text = Page().text
    assert flow._panel.QUIET in text and flow._panel.QUIET in desk.EMPTY_FLOW
    assert copy.WAITING_OPTIONS not in text


def test_the_first_alerts_arrive_on_an_open_page():
    page = Page()
    assert copy.WAITING_OPTIONS in page.text
    publish(*three())
    page.poll()
    assert "3 alerts in 2 symbols" in page.text


def test_the_desk_lists_a_burst_in_the_order_speech_names_it():
    """Alerts of one poll share a time: the last appended is the newest, or the
    voice names an alert that is nowhere on the panel."""
    rows = [raw("uoa", when="10:00", symbol=f"SY{i:02d}") for i in range(14)]
    view = {"date": DATE, "alerts": rows}
    spoken = [r["id"] for r in flow.alert_rows(view)]
    assert [a.id for a, _s in flow.newest(view, None, 9)] == spoken[:9]


def test_a_row_of_the_list_always_opens_its_alert():
    from pages.options import flow_alerts_model as model
    rows = [raw("uoa", when="10:00"), raw("big_delta", when="11:00")]
    got = model.alerts_of(rows, model.day_of({"date": DATE}))
    picks = pk.start() | {"view": "time"}
    known = pk.settle(picks, got, model.columns_of(model.day_of({"date": DATE})))
    biggest = model.biggest(got).id         # open at the side though nobody picked it
    assert pk.apply(picks, pk.ROW_EVENT, biggest, known, biggest)
    assert picks["open"] == biggest
    pk.apply(picks, pk.ROW_EVENT, biggest, known, biggest)
    assert picks["open"] == biggest
    pk.apply(picks, pk.OPEN_EVENT, biggest, known, biggest)
    assert picks["open"] == pk.CLOSED       # the side column's own button still closes
