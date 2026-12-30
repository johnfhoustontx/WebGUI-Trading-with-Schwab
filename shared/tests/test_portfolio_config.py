"""config/portfolio.toml - which accounts the Holdings tab shows last."""
import pytest

from shared import portfolio_config as pc


@pytest.fixture(autouse=True)
def _fresh():
    pc.reset_cache()
    yield
    pc.reset_cache()


def _with(monkeypatch, raw):
    """Patch the RAW loader, so a test proves the value is read, not merely equal."""
    monkeypatch.setattr(pc, "load_raw", lambda: raw)


def test_the_shipped_word_is_ira():
    assert pc.holdings_last() == ["IRA"]


def test_the_words_are_read_from_the_file(monkeypatch):
    _with(monkeypatch, {"holdings": {"last": [" Trust ", "", 7, "Roth"]}})
    assert pc.holdings_last() == ["Trust", "Roth"]


def test_an_empty_list_is_kept_and_a_bad_value_is_the_default(monkeypatch):
    _with(monkeypatch, {"holdings": {"last": []}})
    assert pc.holdings_last() == []
    _with(monkeypatch, {"holdings": {"last": "IRA"}})
    assert pc.holdings_last() == ["IRA"]
    _with(monkeypatch, {"holdings": "nonsense"})
    assert pc.holdings_last() == ["IRA"]


@pytest.mark.parametrize("label, last", [
    ("IRA", True), ("Roth IRA", True), ("ira account", True), ("My-IRA", True),
    ("Miranda", False), ("Trading account", False), ("Account 2", False),
    (None, False),
])
def test_a_word_matches_whole_and_in_any_case(label, last):
    assert pc.goes_last(label, ["IRA"]) is last


def test_named_accounts_move_after_the_others_and_each_side_keeps_its_order():
    accounts = [{"label": "Roth IRA"}, {"label": "Trading account"},
                {"label": "IRA"}, {"label": "Account 4"}]
    assert [a["label"] for a in pc.order_accounts(accounts, ["IRA"])] == [
        "Trading account", "Account 4", "Roth IRA", "IRA"]
    # no words: Schwab's order stands
    assert pc.order_accounts(accounts, []) == accounts


def test_the_order_uses_the_configured_words(monkeypatch):
    _with(monkeypatch, {"holdings": {"last": ["Trading"]}})
    accounts = [{"label": "Trading account"}, {"label": "IRA"}]
    assert [a["label"] for a in pc.order_accounts(accounts)] == [
        "IRA", "Trading account"]


# ── [refresh] ────────────────────────────────────────────────────────────────

def test_the_shipped_refresh_settings():
    assert pc.refresh() == {"positions_sec": 120, "offhours_sec": 3600,
                            "accounts_sec": 3600}


def test_refresh_settings_are_read_from_the_file(monkeypatch):
    _with(monkeypatch, {"refresh": {"positions_sec": 300, "offhours_sec": 7200.0,
                                    "accounts_sec": 900}})
    assert pc.refresh() == {"positions_sec": 300, "offhours_sec": 7200,
                            "accounts_sec": 900}


def test_a_bad_refresh_value_is_that_keys_default(monkeypatch):
    _with(monkeypatch, {"refresh": {"positions_sec": 5, "offhours_sec": True}})
    assert pc.refresh() == pc.DEFAULTS["refresh"]
    _with(monkeypatch, {"refresh": {"positions_sec": float("nan"), "offhours_sec": "1h"}})
    assert pc.refresh() == pc.DEFAULTS["refresh"]
    _with(monkeypatch, {"refresh": 120})
    assert pc.refresh() == pc.DEFAULTS["refresh"]


# ── [stop_alerts] ────────────────────────────────────────────────────────────

def test_the_shipped_stop_alert_settings():
    assert pc.stop_alerts() == {
        "enabled": True, "skip": ["IRA"], "stop": "schwab", "fallback": "thinkorswim",
        "near_pct": 20.0, "interval_sec": 5, "confirm_sec": 15,
        "orders_sec": 60, "orders_lookback_days": 60}


def test_stop_alert_settings_are_read_from_the_file(monkeypatch):
    _with(monkeypatch, {"stop_alerts": {
        "enabled": False, "skip": [], "stop": " Fixed ", "fallback": "Trailing",
        "near_pct": 10, "interval_sec": 30, "confirm_sec": 0,
        "orders_sec": 120, "orders_lookback_days": 30}})
    assert pc.stop_alerts() == {
        "enabled": False, "skip": [], "stop": "fixed", "fallback": "trailing",
        "near_pct": 10.0, "interval_sec": 30, "confirm_sec": 0,
        "orders_sec": 120, "orders_lookback_days": 30}


def test_a_bad_stop_alert_value_is_that_keys_default(monkeypatch):
    _with(monkeypatch, {"stop_alerts": {
        "enabled": "yes", "skip": "IRA", "stop": "market", "fallback": "schwab",
        "near_pct": 0, "interval_sec": True, "confirm_sec": float("nan"),
        "orders_sec": 5, "orders_lookback_days": 0}})
    assert pc.stop_alerts() == pc.DEFAULTS["stop_alerts"]
    _with(monkeypatch, {"stop_alerts": "on"})
    assert pc.stop_alerts() == pc.DEFAULTS["stop_alerts"]


# ── [progress] ───────────────────────────────────────────────────────────────

def test_the_shipped_progress_settings():
    assert pc.progress() == {
        "enabled": True, "near_target_pct": 80.0, "flat_pct": 10.0,
        "at_risk_pct": 50.0, "late_dte": 2, "notify": True,
        "notify_verdicts": ["Target reached", "Near target", "Behind", "At risk"],
        "notify_hold_sec": 60}


def test_progress_settings_are_read_and_a_bad_value_is_that_keys_default(monkeypatch):
    _with(monkeypatch, {"progress": {"enabled": False, "near_target_pct": 60,
                                     "flat_pct": 0, "at_risk_pct": 99.5, "late_dte": True}})
    got = pc.progress()
    assert {k: got[k] for k in ("enabled", "near_target_pct", "flat_pct",
                                "at_risk_pct", "late_dte")} == {
        "enabled": False, "near_target_pct": 60.0, "flat_pct": 0.0,
        "at_risk_pct": 50.0, "late_dte": 2}
    _with(monkeypatch, {"progress": {"notify": False, "notify_hold_sec": 5,
                                     "notify_verdicts": [" at RISK ", "Nonsense", 3,
                                                         "past its stop"]}})
    got = pc.progress()
    assert (got["notify"], got["notify_hold_sec"]) == (False, 5)
    assert got["notify_verdicts"] == ["At risk", "Past its stop"]
    _with(monkeypatch, {"progress": {"notify_verdicts": []}})
    assert pc.progress()["notify_verdicts"] == []          # an empty list is a real answer
    _with(monkeypatch, {"progress": {"notify": 1, "notify_verdicts": "At risk",
                                     "notify_hold_sec": -1}})
    got = pc.progress()
    assert (got["notify"], got["notify_hold_sec"]) == (True, 60)
    assert got["notify_verdicts"] == pc.DEFAULTS["progress"]["notify_verdicts"]
    _with(monkeypatch, {"progress": 3})
    assert pc.progress() == pc.DEFAULTS["progress"]


# ── [rescue] ─────────────────────────────────────────────────────────────────

def test_the_shipped_rescue_settings():
    # Every word: the button is also the chance thermometer.
    assert pc.rescue() == {"enabled": True, "verdicts": list(pc.RESCUE_VERDICTS)}
    assert "No price" in pc.RESCUE_VERDICTS and "No price" not in pc.NOTIFY_VERDICTS


def test_the_chance_settings_are_read_and_a_bad_value_is_that_keys_default(monkeypatch):
    assert pc.chances() == {"enabled": True, "refresh_sec": 30}
    _with(monkeypatch, {"chances": {"enabled": False, "refresh_sec": 60}})
    assert pc.chances() == {"enabled": False, "refresh_sec": 60}
    for bad in ({"enabled": "no", "refresh_sec": 1}, {"refresh_sec": True}, 3):
        _with(monkeypatch, {"chances": bad})
        assert pc.chances() == pc.DEFAULTS["chances"]


def test_rescue_settings_are_read_and_a_bad_value_is_that_keys_default(monkeypatch):
    _with(monkeypatch, {"rescue": {"enabled": False,
                                   "verdicts": [" past ITS stop ", "Nonsense", 3, "At risk"]}})
    assert pc.rescue() == {"enabled": False, "verdicts": ["Past its stop", "At risk"]}
    _with(monkeypatch, {"rescue": {"verdicts": []}})
    assert pc.rescue()["verdicts"] == []                   # an empty list is a real answer
    _with(monkeypatch, {"rescue": {"enabled": 1, "verdicts": "At risk"}})
    assert pc.rescue() == pc.DEFAULTS["rescue"]
    _with(monkeypatch, {"rescue": 3})
    assert pc.rescue() == pc.DEFAULTS["rescue"]


# ── [review] ─────────────────────────────────────────────────────────────────

def test_the_shipped_review_settings():
    assert pc.review() == {"enabled": True, "model": "claude-sonnet-5",
                           "engine": "claude_code", "max_picks": 3,
                           "news_days": 3, "news_max": 5, "roll_steps": 2}


def test_review_settings_bad_values_take_defaults(monkeypatch):
    _with(monkeypatch, {"review": {"enabled": False, "model": " claude-sonnet-x ",
                                   "engine": "API", "max_picks": 5, "news_max": 0}})
    got = pc.review()
    assert (got["enabled"], got["model"], got["engine"]) == (False, "claude-sonnet-x", "api")
    assert (got["max_picks"], got["news_max"]) == (5, 0)
    _with(monkeypatch, {"review": {"enabled": 1, "model": "  ", "engine": "cli",
                                   "max_picks": 9, "news_days": True,
                                   "roll_steps": 1.5}})
    assert pc.review() == pc.DEFAULTS["review"]
    _with(monkeypatch, {"review": "on"})
    assert pc.review() == pc.DEFAULTS["review"]


# ── [digest] ─────────────────────────────────────────────────────────────────

def test_the_shipped_digest_settings():
    assert pc.digest() == {"enabled": True, "after_open_min": [30],
                           "before_close_min": [30], "grace_min": 20}


def test_digest_settings_are_read_and_a_bad_value_is_dropped(monkeypatch):
    _with(monkeypatch, {"digest": {"enabled": False, "after_open_min": [240, 60.0, 60],
                                   "before_close_min": [], "grace_min": 5}})
    assert pc.digest() == {"enabled": False, "after_open_min": [60, 240],
                           "before_close_min": [], "grace_min": 5}
    _with(monkeypatch, {"digest": {"enabled": 1, "after_open_min": [True, -5, 391, "30", 45, 7.5,
                                                      float("nan")],
                                   "before_close_min": 30, "grace_min": 0}})
    assert pc.digest() == {"enabled": True, "after_open_min": [45],
                           "before_close_min": [30], "grace_min": 20}
    _with(monkeypatch, {"digest": "on"})
    assert pc.digest() == pc.DEFAULTS["digest"]


# ── [events] ─────────────────────────────────────────────────────────────────

def test_the_shipped_event_settings_are_the_defaults():
    assert pc.events() == pc.DEFAULTS["events"]
    assert (pc.events()["earnings_days"], pc.events()["assign_time_value"]) == (3, 0.10)


def test_event_settings_are_read_and_a_bad_value_is_that_keys_default(monkeypatch):
    _with(monkeypatch, {"events": {"notify": False, "earnings_days": 10, "pin_pct": 1,
                                   "no_earnings": [" spy ", 3]}})
    got = pc.events()
    assert (got["notify"], got["earnings_days"], got["pin_pct"], got["no_earnings"]) == (
        False, 10, 1.0, ["SPY"])
    _with(monkeypatch, {"events": {"enabled": 1, "assign_dte": -1, "calendar_sec": True,
                                   "assign_time_value": float("nan"), "no_earnings": "SPY"}})
    assert pc.events() == pc.DEFAULTS["events"]
    _with(monkeypatch, {"events": []})
    assert pc.events() == pc.DEFAULTS["events"]


def test_the_lots_lookback_is_read_and_bounded(monkeypatch):
    assert pc.holdings_lots_lookback_days() == 90
    _with(monkeypatch, {"holdings": {"lots_lookback_days": 30}})
    assert pc.holdings_lots_lookback_days() == 30
    for bad in (0, 400, True, "30", float("nan")):
        _with(monkeypatch, {"holdings": {"lots_lookback_days": bad}})
        assert pc.holdings_lots_lookback_days() == 90


def test_two_spreads_that_are_one_trade_are_combined_as_shipped(monkeypatch):
    assert pc.holdings_combine() is True
    _with(monkeypatch, {"holdings": {"combine": False}})
    assert pc.holdings_combine() is False
    _with(monkeypatch, {"holdings": {"combine": "yes"}})
    assert pc.holdings_combine() is True                 # not a true or false: the default
    _with(monkeypatch, {"holdings": 3})
    assert pc.holdings_combine() is True
