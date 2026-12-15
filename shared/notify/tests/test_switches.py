"""config/notify.toml: the per-category channel switches (Settings -> General)."""
from shared.notify import switches as sw


def _use(monkeypatch, path):
    load, _reset = sw._make_loader(path)
    monkeypatch.setattr(sw, "_load", load)


def test_shipped_file_has_every_category_on_and_the_calendar_off():
    from shared.notify.channels import ROUTE_CATEGORIES
    for cat in ROUTE_CATEGORIES:
        assert sw.enabled(cat, "discord") is True, cat
        assert sw.enabled(cat, "telegram") is True, cat
    assert sw.enabled("trade_idea", "calendar") is False


def test_off_in_the_file_reads_off_and_keeps_the_sibling(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[channels.signals]\ndiscord = false\n")
    _use(monkeypatch, f)
    assert sw.enabled("signals", "discord") is False
    assert sw.enabled("signals", "telegram") is True


def test_malformed_or_unknown_reads_the_default(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text('[channels.signals]\ndiscord = "no"\n[channels.flow_uoa]\ncalendar = 1\n')
    _use(monkeypatch, f)
    assert sw.enabled("signals", "discord") is True      # a string is not a bool
    assert sw.enabled("flow_uoa", "calendar") is False   # an int is not a bool
    assert sw.enabled("nope", "telegram") is True        # unknown category: on
    assert sw.enabled("nope", "calendar") is False       # the calendar defaults off


def test_an_unreadable_file_reads_the_defaults(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[channels.signals\n")                  # a TOML syntax error
    _use(monkeypatch, f)
    assert sw.enabled("signals", "discord") is True


def test_a_local_override_is_seen_without_a_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_CONFIG_OVERRIDES_IN_TESTS", "1")
    f = tmp_path / "notify.toml"
    f.write_text("[channels.signals]\ndiscord = true\n")
    _use(monkeypatch, f)
    assert sw.enabled("signals", "discord") is True
    (tmp_path / "local").mkdir()
    (tmp_path / "local" / "notify.toml").write_text("[channels.signals]\ndiscord = false\n")
    assert sw.enabled("signals", "discord") is False


def test_calendar_settings_shipped_values():
    assert sw.calendar_settings() == {"calendar_id": "", "lead_min": 5, "duration_min": 5}


def test_calendar_settings_refuse_bad_values(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text('[calendar]\ncalendar_id = " abc@group.calendar.google.com "\n'
                 'lead_min = -3\nduration_min = true\n')
    _use(monkeypatch, f)
    assert sw.calendar_settings() == {"calendar_id": "abc@group.calendar.google.com",
                                      "lead_min": 5, "duration_min": 5}


# ── [site]: publishing trade ideas to neuralstrike.co ──────────────────────
_SITE_DEFAULT = {"trade_ideas": True, "keep_days": 6, "refresh_min": 15, "live_sec": 30,
                 "new_glow_min": 10}


def test_the_shipped_file_publishes_six_days(tmp_path, monkeypatch):
    assert sw.site_settings() == _SITE_DEFAULT


def test_site_settings_default_when_the_section_is_missing(tmp_path, monkeypatch):
    _use(monkeypatch, tmp_path / "missing.toml")
    assert sw.site_settings() == _SITE_DEFAULT


def test_site_settings_read_the_file(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[site]\ntrade_ideas = false\nkeep_days = 3\nrefresh_min = 30\n")
    _use(monkeypatch, f)
    assert sw.site_settings() == {"trade_ideas": False, "keep_days": 3, "refresh_min": 30,
                                  "live_sec": 30, "new_glow_min": 10}


def test_site_settings_reject_bad_values_one_key_at_a_time(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text('[site]\ntrade_ideas = "no"\nkeep_days = 0\nrefresh_min = 2\n')
    _use(monkeypatch, f)
    assert sw.site_settings() == _SITE_DEFAULT
    f.write_text("[site]\nkeep_days = true\nrefresh_min = 90\n")   # a bool is not a count
    _use(monkeypatch, f)
    assert sw.site_settings()["keep_days"] == 6
    assert sw.site_settings()["refresh_min"] == 15


def test_site_new_glow_min_reads_zero_as_off_and_refuses_past_a_day(tmp_path, monkeypatch):
    """How long the Desk's Trade idea button glows after a new idea."""
    f = tmp_path / "notify.toml"
    f.write_text("[site]\nnew_glow_min = 0\n")
    _use(monkeypatch, f)
    assert sw.site_settings()["new_glow_min"] == 0
    f.write_text("[site]\nnew_glow_min = 1441\n")
    _use(monkeypatch, f)
    assert sw.site_settings()["new_glow_min"] == 10


def test_site_live_sec_reads_zero_as_off_and_refuses_past_its_range(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[site]\nlive_sec = 0\n")
    _use(monkeypatch, f)
    assert sw.site_settings()["live_sec"] == 0
    f.write_text("[site]\nlive_sec = 301\n")
    _use(monkeypatch, f)
    assert sw.site_settings()["live_sec"] == 30


# [signals]: a new scanner signal goes out as the trade idea's card unless off.
def test_the_shipped_file_posts_signals_as_an_image():
    assert sw.signals_settings() == {"image": True}


def test_signals_image_reads_off_and_refuses_a_non_bool(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[signals]\nimage = false\n")
    _use(monkeypatch, f)
    assert sw.signals_settings() == {"image": False}
    f.write_text("[signals]\nimage = \"no\"\n")
    _use(monkeypatch, f)
    assert sw.signals_settings() == {"image": True}
    _use(monkeypatch, tmp_path / "missing.toml")
    assert sw.signals_settings() == {"image": True}


# [market_snapshot]: the caption's link to the Sentiment page.
def test_the_shipped_file_links_the_apps_own_sentiment_page():
    from repo_paths import APP_HOST
    assert sw.snapshot_page_url() == f"https://{APP_HOST}/sentiment"


def test_snapshot_page_url_takes_an_https_address_and_refuses_the_rest(
        tmp_path, monkeypatch):
    from repo_paths import APP_HOST
    default = f"https://{APP_HOST}/sentiment"
    f = tmp_path / "notify.toml"
    f.write_text('[market_snapshot]\npage_url = "https://live.example.co/sentiment"\n')
    _use(monkeypatch, f)
    assert sw.snapshot_page_url() == "https://live.example.co/sentiment"
    for bad in ('"http://x.co/sentiment"', '"javascript:alert(1)"',
                '"https://a b"', '""', "3"):
        f.write_text(f"[market_snapshot]\npage_url = {bad}\n")
        _use(monkeypatch, f)
        assert sw.snapshot_page_url() == default, bad
    _use(monkeypatch, tmp_path / "missing.toml")
    assert sw.snapshot_page_url() == default


# ── [trade_idea]: the posted idea's risk cap ────────────────────────────────
def test_the_shipped_trade_idea_cap_is_1500():
    assert sw.trade_idea_settings() == {"max_risk": 1500.0}


def test_trade_idea_cap_defaults_when_the_section_is_missing(tmp_path, monkeypatch):
    _use(monkeypatch, tmp_path / "missing.toml")
    assert sw.trade_idea_settings() == {"max_risk": 1500.0}


def test_trade_idea_cap_reads_the_file_and_zero_is_off(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    f.write_text("[trade_idea]\nmax_risk = 900\n")
    _use(monkeypatch, f)
    assert sw.trade_idea_settings() == {"max_risk": 900.0}
    f.write_text("[trade_idea]\nmax_risk = 0\n")
    _use(monkeypatch, f)
    assert sw.trade_idea_settings() == {"max_risk": 0.0}


def test_trade_idea_cap_refuses_bad_values(tmp_path, monkeypatch):
    f = tmp_path / "notify.toml"
    for bad in ('"1500"', "true", "-5", "nan", "100001"):
        f.write_text(f"[trade_idea]\nmax_risk = {bad}\n")
        _use(monkeypatch, f)
        assert sw.trade_idea_settings() == {"max_risk": 1500.0}, bad
