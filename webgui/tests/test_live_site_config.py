"""``config/live_site.toml``: the website's own defaults (``live_site_config``).

The website (``live_main``) freezes its settings at start. Its market-summary
ticker is OFF there by default since 2026-12-05, the owner's ask; the app's
own ticker is unchanged.
"""
import app_settings
import live_site_config


def test_the_ticker_ships_off_on_the_website():
    assert live_site_config.ticker_shown() is False


def test_the_switch_turns_it_on():
    assert live_site_config.ticker_shown({"ticker": {"show": True}}) is True


def test_anything_but_a_real_true_leaves_it_off():
    """A typo in the file must not put the ticker on."""
    for cfg in ({}, {"ticker": {}}, {"ticker": {"show": "yes"}},
                {"ticker": {"show": 1}}, {"ticker": "on"}):
        assert live_site_config.ticker_shown(cfg) is False, cfg


def test_the_pins_name_the_app_settings_key_the_ticker_reads():
    pins = live_site_config.pins()
    assert pins == {"ticker_enabled": False}
    assert set(pins) <= set(app_settings.DEFAULTS)

# The entrypoint's own freeze is checked in test_live_main.py
# (test_the_website_freezes_the_ticker_off), behind that file's teardown:
# importing live_main cannot be undone, and a second import freezes nothing.
