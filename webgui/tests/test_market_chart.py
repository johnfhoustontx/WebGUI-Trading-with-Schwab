"""Pure rules behind the Macro Board tile popup (pages/market_chart.py)."""
from pages import market_chart as mc


def _open(s, key):
    t = s.enter(key)
    assert s.due(key, t) is not None
    return t


def test_leave_before_delay_opens_nothing():
    s = mc.PopupState()
    t = s.enter("SPY")
    s.leave("SPY")
    assert s.due("SPY", t) is None
    assert s.open_key is None


def test_stale_token_opens_nothing():
    s = mc.PopupState()
    t1 = s.enter("SPY")
    s.leave("SPY")
    t2 = s.enter("SPY")
    assert s.due("SPY", t1) is None
    assert s.due("SPY", t2) == ""
    assert s.open_key == "SPY"


def test_opening_a_second_popup_closes_the_first():
    s = mc.PopupState()
    _open(s, "SPY")
    t = s.enter("QQQ")
    assert s.due("QQQ", t) == "SPY"
    assert s.open_key == "QQQ"


def test_pointer_inside_popup_keeps_it_open():
    s = mc.PopupState()
    _open(s, "SPY")
    s.leave("SPY")
    s.set_inside("SPY", True)
    assert s.should_close("SPY") is False
    s.set_inside("SPY", False)
    assert s.should_close("SPY") is True


def test_should_close_false_while_on_tile_or_not_open():
    s = mc.PopupState()
    assert s.should_close("SPY") is False
    t = s.enter("SPY")
    s.due("SPY", t)
    assert s.should_close("SPY") is False  # still on the tile
    s.closed("SPY")
    assert s.open_key is None
    _open(s, "SPY")
    s.closed("QQQ")  # not the open key: no effect
    assert s.open_key == "SPY"


def test_chart_settings_absent_means_off():
    for p in (None, {}, {"chart": "x"}):
        c = mc.chart_settings(p)
        assert c["enabled"] is False
        assert c["hover_delay_ms"] == 500
        assert c["interval"] == "5"


def test_chart_settings_cleans_junk_per_key():
    c = mc.chart_settings({"chart": {
        "enabled": True, "interval": "7", "theme": "pink",
        "hover_delay_ms": True, "timezone": ""}})
    assert c == {"enabled": True, "interval": "5", "theme": "dark",
                 "hover_delay_ms": 500, "timezone": "America/Chicago"}
    c = mc.chart_settings({"chart": {
        "enabled": True, "interval": "15", "theme": "light",
        "hover_delay_ms": 250, "timezone": "Etc/UTC"}})
    assert c == {"enabled": True, "interval": "15", "theme": "light",
                 "hover_delay_ms": 250, "timezone": "Etc/UTC"}
    assert mc.chart_settings({"chart": {"hover_delay_ms": 9000}})["hover_delay_ms"] == 500


def test_chart_url_encodes_symbol():
    u = mc.chart_url("CME_MINI:ES1!", mc.chart_settings({"chart": {"enabled": True}}))
    assert u.startswith("https://s.tradingview.com/widgetembed/?")
    assert "CME_MINI%3AES1%21" in u
    assert "interval=5" in u and "theme=dark" in u
    assert "timezone=America%2FChicago" in u
    for frag in ("style=1", "hide_side_toolbar=1", "hide_top_toolbar=1",
                 "saveimage=0", "locale=en", "range=1D"):
        assert frag in u
    assert "hidetoptoolbar" not in u and "hidesidetoolbar" not in u


def test_expand_url():
    defaults = mc.chart_settings({"chart": {"enabled": True}})
    assert mc.expand_url("CBOE:VIX", defaults) == (
        "https://www.tradingview.com/chart/?symbol=CBOE%3AVIX&interval=5&theme=dark")
    light = mc.chart_settings({"chart": {"theme": "light", "interval": "15"}})
    assert mc.expand_url("AMEX:SPY", light).endswith("&interval=15&theme=light")


def test_popup_has_chart():
    on = {"enabled": True}
    assert mc.popup_has_chart({"chart_symbol": "AMEX:SPY"}, on) is True
    assert mc.popup_has_chart({"chart_symbol": None}, on) is False
    assert mc.popup_has_chart({"chart_symbol": ""}, on) is False
    assert mc.popup_has_chart({"chart_symbol": "AMEX:SPY"}, {"enabled": False}) is False


def test_popup_embeds_chart():
    on = {"enabled": True}
    spy = {"chart_symbol": "AMEX:SPY", "chart_embed": True}
    vix = {"chart_symbol": "CBOE:VIX", "chart_embed": False}
    assert mc.popup_embeds_chart(spy, on) is True
    assert mc.popup_embeds_chart(vix, on) is False
    assert mc.popup_has_chart(vix, on) is True          # Expand still offered
    # An older payload without the field embeds, as before.
    assert mc.popup_embeds_chart({"chart_symbol": "AMEX:SPY"}, on) is True
    assert mc.popup_embeds_chart({"chart_symbol": None, "chart_embed": True}, on) is False
    assert mc.popup_embeds_chart(spy, {"enabled": False}) is False


def test_rehover_on_open_tile_opens_nothing():
    s = mc.PopupState()
    _open(s, "SPY")
    t2 = s.enter("SPY")
    assert s.due("SPY", t2) is None
    assert s.open_key == "SPY"


def test_displacing_a_popup_clears_its_inside_flag():
    s = mc.PopupState()
    _open(s, "SPY")
    s.set_inside("SPY", True)
    t = s.enter("QQQ")
    assert s.due("QQQ", t) == "SPY"
    _open(s, "SPY")
    s.leave("SPY")
    assert s.should_close("SPY") is True


def test_stale_token_keeps_the_open_key():
    s = mc.PopupState()
    _open(s, "SPY")
    t = s.enter("QQQ")
    s.leave("QQQ")
    assert s.due("QQQ", t) is None
    assert s.open_key == "SPY"


def test_popup_leave_onto_its_own_tile_does_not_close():
    s = mc.PopupState()
    _open(s, "SPY")
    s.leave("SPY")
    s.set_inside("SPY", True)       # pointer reaches the popup
    s.enter("SPY")                  # then moves back onto the tile ...
    s.set_inside("SPY", False)      # ... leaving the popup
    assert s.should_close("SPY") is False
