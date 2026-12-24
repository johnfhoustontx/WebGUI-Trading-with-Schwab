"""pages/idea_banner.py: the in-app prompt when a trade idea posts."""
import datetime as _dt
import pathlib

from pages import idea_banner as ib

NOW = _dt.datetime(2026, 11, 6, 15, 10, tzinfo=_dt.timezone.utc)      # 09:10 CT
PROMPT = {"banner": True, "banner_max_age_min": 30}
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _posted(**kw):
    p = {"status": "posted", "at": "2026-11-06T09:00:00-06:00",
         "idea": {"symbol": "PLTR", "label": "Call Debit Spread",
                  "expiration": "2026-11-21"},
         "ledger": {"status": "booked", "trade_id": "ab12cd34"}}
    p.update(kw)
    return p


def test_a_booked_idea_offers_its_ticket():
    got = ib.banner_for(_posted(), NOW, mode="preview", prompt=PROMPT)
    assert got == {"trade_id": "ab12cd34", "href": "/send-order?trade=ab12cd34",
                   "text": "New trade idea: PLTR Call Debit Spread, Nov 21, 2026"}


def test_the_banner_names_the_symbol():
    """The idea's label is the structure alone ("Iron Butterfly")."""
    idea = {"symbol": "SPY", "label": "Iron Butterfly", "expiration": "2026-11-20"}
    got = ib.banner_for(_posted(idea=idea), NOW, mode="preview", prompt=PROMPT)
    assert got["text"] == "New trade idea: SPY Iron Butterfly, Nov 20, 2026"
    idea = {"symbol": "QQQ", "type": "IRON_CONDOR"}                 # no label
    got = ib.banner_for(_posted(idea=idea), NOW, mode="preview", prompt=PROMPT)
    assert got["text"] == "New trade idea: QQQ Iron Condor"


def test_no_banner_when_it_should_not_show():
    cases = [
        (_posted(), {"mode": "off"}),
        (_posted(), {"prompt": {**PROMPT, "banner": False}}),
        (_posted(status="skipped"), {}),
        (_posted(ledger={"status": "duplicate", "trade_id": None}), {}),
        (_posted(ledger={"status": "booked", "trade_id": "a b"}), {}),
        (_posted(at="2026-11-06T08:30:00-06:00"), {}),          # 40 minutes old
        (_posted(at="2026-11-06T09:00:00"), {}),                # no zone
        (_posted(), {"dismissed": {"ab12cd34"}}),
        (None, {}),
    ]
    for payload, kw in cases:
        args = {"mode": "live", "prompt": PROMPT, **kw}
        assert ib.banner_for(payload, NOW, **args) is None, (payload, kw)


def test_dismissed_ids_are_bounded():
    ib._DISMISSED.clear()
    for i in range(ib._DISMISSED_MAX + 5):
        ib.dismiss(f"t{i}")
    assert len(ib._DISMISSED) == ib._DISMISSED_MAX and "t0" not in ib._DISMISSED
    ib._DISMISSED.clear()


def test_the_banner_lives_in_the_private_layout_only():
    assert "idea_banner" in (ROOT / "main.py").read_text(encoding="utf-8")
    for name in ("live_main.py", "shell.py", "frame.py", "live_screens.py"):
        assert "idea_banner" not in (ROOT / name).read_text(encoding="utf-8"), name


def test_opening_the_ticket_closes_the_banner(monkeypatch):
    from collections import OrderedDict

    from nicegui import ui

    opened, clicks = [], {}
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    monkeypatch.setattr(ib, "_DISMISSED", OrderedDict())
    monkeypatch.setattr(ib.bus_client, "read", lambda view: _posted(at=now))
    monkeypatch.setattr(ib.live_orders_config, "mode", lambda: "live")
    monkeypatch.setattr(ib.live_orders_config, "prompt", lambda: PROMPT)
    monkeypatch.setattr(ib, "watch_view", lambda *a, **k: None)
    monkeypatch.setattr(ib.ui, "timer", lambda *a, **k: None)
    monkeypatch.setattr(ib.kit, "button",
                        lambda label, on_click=None, **k: clicks.__setitem__(label, on_click))
    with ui.column() as root:
        ib.render()
        box = root.default_slot.children[0]
        assert box.visible
        # The window opens while the banner (the button's own slot) still stands.
        monkeypatch.setattr(ib.send_order, "open_window",
                            lambda trade: opened.append((trade, box.visible)))
        clicks["Open order ticket"]()
    assert opened == [("ab12cd34", True)] and not box.visible
