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
    assert pins["ticker_enabled"] is False
    assert set(pins) <= set(app_settings.DEFAULTS)


def test_the_gamma_page_opens_as_the_owner_asked():
    """The owner's screenshot, 2026-12-26."""
    assert live_site_config.gamma_pins() == {
        "gamma_level_tracks": False, "gamma_spot_style": "line",
        "gamma_well": True, "gamma_ridge": True, "gamma_heat_value": "net",
        "gamma_heat_show": "level", "gamma_heat_scale": "adaptive",
        "gamma_heat_frame": "strike", "gamma_heat_smooth": "medium",
        "gamma_heat_contours": True}
    assert live_site_config.gamma_pins().items() <= live_site_config.pins().items()


def test_a_gamma_value_in_the_file_is_read_and_a_bad_one_is_not():
    pins = live_site_config.gamma_pins(
        {"gamma": {"scale": "share", "contours": False, "smooth": "huge",
                   "ridge_plot": "no", "value": ["net"]}})
    assert pins["gamma_heat_scale"] == "share"
    assert pins["gamma_heat_contours"] is False
    assert pins["gamma_heat_smooth"] == "medium"
    assert pins["gamma_ridge"] is True
    assert pins["gamma_heat_value"] == "net"
    for cfg in ({}, {"gamma": "on"}):
        assert live_site_config.gamma_pins(cfg) == live_site_config.gamma_pins()


def test_the_choices_are_the_pickers_own():
    from pages.options import gamma_heat as gh
    for key, offered in (("value", gh.VALUES), ("show", gh.SHOWS),
                         ("scale", gh.SCALES), ("frame", gh.FRAMES),
                         ("smooth", gh.SMOOTHS)):
        assert live_site_config.GAMMA_CHOICES[key] == tuple(offered), key


# The entrypoint's own freeze is checked in test_live_main.py
# (test_the_website_freezes_the_ticker_off), behind that file's teardown:
# importing live_main cannot be undone, and a second import freezes nothing.
