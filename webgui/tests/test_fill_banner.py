"""pages/fill_banner.py: the "Order filled" banner's pure pieces (2026-12-19)."""
import datetime as _dt
import pathlib

from pages import fill_banner as fb

NOW = _dt.datetime(2026, 12, 18, 16, 0, tzinfo=_dt.timezone.utc)
CFG = {"poll_sec": 5, "banner": True, "banner_max_age_min": 480}
LEGS = [{"kind": "put", "side": "short", "strike": 600, "qty": 1, "expiration": "2026-12-30"},
        {"kind": "put", "side": "long", "strike": 595, "qty": 1, "expiration": "2026-12-30"}]


def _fill(tid="t1", minutes_ago=5, **kw):
    f = {"ticket_id": tid, "alias": "Trading account", "symbol": "SPY", "structure": "VERTICAL",
         "contracts": 2, "debit": False, "fill_price": 1.23, "fill_source": "fill",
         "filled_at": "2026-12-18T09:55:00-06:00",
         "filled_epoch": NOW.timestamp() - minutes_ago * 60, "legs": LEGS}
    f.update(kw)
    return f


def _shown(fills, **kw):
    return fb.fills_to_show({"fills": fills}, NOW, mode=kw.pop("mode", "live"),
                            cfg=kw.pop("cfg", CFG), **kw)


def test_a_fresh_fill_is_shown():
    assert [f["ticket_id"] for f in _shown([_fill("a"), _fill("b", 30)])] == ["a", "b"]


def test_an_old_or_dismissed_fill_is_not():
    assert _shown([_fill(minutes_ago=481)]) == []
    assert _shown([_fill("a")], dismissed={"a"}) == []


def test_nothing_with_live_orders_off_or_the_banner_off():
    assert _shown([_fill()], mode="off") == []
    assert _shown([_fill()], cfg=dict(CFG, banner=False)) == []
    assert _shown([_fill()], mode="preview") != []


def test_a_fill_that_cannot_be_priced_is_not_shown():
    assert _shown([_fill(fill_price=None)]) == []
    assert _shown([_fill(legs=None)]) == []
    assert _shown([_fill(filled_epoch=None)]) == []
    assert fb.fills_to_show(None, NOW, mode="live", cfg=CFG) == []
    assert fb.fills_to_show({"fills": "x"}, NOW, mode="live", cfg=CFG) == []


def test_the_line_names_the_trade_the_price_the_account_and_the_time():
    line = fb.fill_line(_fill())
    assert line.startswith("SPY vertical 600/595 put: 2 filled at 1.23 credit")
    assert "Trading account" in line and "09:55" in line
    assert "debit" in fb.fill_line(_fill(debit=True))


def _fresh(monkeypatch):
    monkeypatch.setattr(fb, "_DISMISSED", type(fb._DISMISSED)())
    monkeypatch.setattr(fb, "_POPPED", type(fb._POPPED)())


def test_dismiss_clears_every_fill_the_banner_counted(monkeypatch):
    """"(and 7 more today)": one Dismiss clears the banner (2026-12-22)."""
    _fresh(monkeypatch)
    fills = [_fill("a"), _fill("b", 30), _fill("c", 60)]
    fb.dismiss_all(_shown(fills))
    assert _shown(fills, dismissed=fb._DISMISSED) == []
    later = [_fill("d", 1), *fills]
    assert [f["ticket_id"] for f in _shown(later, dismissed=fb._DISMISSED)] == ["d"]


def test_only_a_new_fill_opens_the_dialog(monkeypatch):
    """An older fill that becomes the newest shown never opens it: Dismiss used
    to open the window of the fill behind the one dismissed."""
    _fresh(monkeypatch)
    a, b, new = _fill("a"), _fill("b", 30), _fill("new", 1)
    assert fb.should_pop([a, b]) is True
    assert fb.should_pop([a, b]) is False
    assert fb.should_pop([b]) is False
    assert fb.should_pop([new, a, b]) is True
    assert fb.should_pop([]) is False


def _render(monkeypatch):
    """The real ``render`` over three fills; ``(events, clicks, box)``."""
    from nicegui import ui

    _fresh(monkeypatch)
    now = _dt.datetime.now(_dt.timezone.utc).timestamp()
    fills = [_fill(t, filled_epoch=now - n * 60) for n, t in enumerate("abc", 1)]
    events, clicks = [], {}
    monkeypatch.setattr(fb.bus_client, "read", lambda view: {"fills": fills})
    monkeypatch.setattr(fb.live_orders_config, "mode", lambda: "live")
    monkeypatch.setattr(fb.live_orders_config, "fills", lambda: CFG)
    monkeypatch.setattr(fb, "exits_dialog", lambda: None)
    monkeypatch.setattr(fb, "close_ticket",
                        lambda tid: events.append(("ticket closed", tid)))
    monkeypatch.setattr(fb, "show_fill",
                        lambda _dlg, f: events.append(("exits", f["ticket_id"])))
    monkeypatch.setattr(fb, "watch_view", lambda *a, **k: None)
    monkeypatch.setattr(fb.ui, "timer", lambda *a, **k: None)
    monkeypatch.setattr(fb.kit, "button",
                        lambda label, on_click=None, **k: clicks.__setitem__(label, on_click))
    with ui.column() as root:
        fb.render()
    return events, clicks, root.default_slot.children[0]


def test_close_ticket_calls_the_closer_the_open_ticket_left():
    from nicegui import ui
    asked = []
    with ui.column():
        fb.close_ticket("t1")                                  # no ticket open: nothing
        ui.context.client._ns_close_ticket = asked.append
        fb.close_ticket("t1")
        del ui.context.client._ns_close_ticket
    assert asked == ["t1"]


# A new fill closes its ticket, then opens the exits window, once.
_POP = [("ticket closed", "a"), ("exits", "a")]


def test_clicking_dismiss_hides_the_banner_and_opens_nothing(monkeypatch):
    events, clicks, box = _render(monkeypatch)
    assert events == _POP and box.visible
    clicks["Dismiss"]()
    assert events == _POP and not box.visible


def test_clicking_exit_orders_opens_them_and_closes_the_banner(monkeypatch):
    events, clicks, box = _render(monkeypatch)
    clicks["Exit orders"]()
    assert events == _POP + [("exits", "a")] and not box.visible


def test_dismissed_and_popped_are_bounded():
    for i in range(fb._REMEMBER + 10):
        fb.dismiss(f"x{i}")
    assert len(fb._DISMISSED) == fb._REMEMBER and "x0" not in fb._DISMISSED


def test_it_is_mounted_by_the_private_layout_only():
    root = pathlib.Path(fb.__file__).resolve().parents[1]
    assert "fill_banner.render()" in (root / "main.py").read_text(encoding="utf-8")
    assert "fill_banner" not in (root / "live_main.py").read_text(encoding="utf-8")
