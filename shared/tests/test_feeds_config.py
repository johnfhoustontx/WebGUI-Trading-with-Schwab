"""config/feeds.toml - which market-data feed serves which symbol."""
import tomllib

import pytest

import repo_paths
from shared import feeds_config as fc


@pytest.fixture(autouse=True)
def _fresh():
    fc.reset()
    yield
    fc.reset()


def _cfg(monkeypatch, **tables):
    """``load()`` returns the defaults with whole tables replaced."""
    monkeypatch.setattr(fc, "load", lambda: {**fc.DEFAULTS, **tables})


def test_missing_file_gives_defaults(monkeypatch):
    monkeypatch.setattr(fc, "load", lambda: {})
    assert fc.mode() == "off"
    assert fc.section("tasty")["sessions"] == 3
    assert fc.owner_of("XLE") == "tastytrade"   # the built-in assignment


def test_shipped_file_matches_the_built_in_defaults():
    assert fc.load() == fc.DEFAULTS
    with open(repo_paths.REPO_ROOT / "config" / "feeds.toml", "rb") as fh:
        assert tomllib.load(fh) == fc.DEFAULTS


def test_ships_off():
    assert fc.mode() == "off"


@pytest.mark.parametrize("bad", ["ON", "enabled", "", None, 1, True])
def test_bad_mode_reads_off(monkeypatch, bad):
    monkeypatch.setattr(fc, "load", lambda: {**fc.DEFAULTS, "mode": bad})
    assert fc.mode() == "off"


@pytest.mark.parametrize("good", fc.MODES)
def test_a_known_mode_is_kept(monkeypatch, good):
    monkeypatch.setattr(fc, "load", lambda: {**fc.DEFAULTS, "mode": good})
    assert fc.mode() == good


def test_owner_of_assigned_and_unassigned():
    assert fc.owner_of("XLE") == "tastytrade"
    assert fc.owner_of("TSLA2") == "schwab"
    assert fc.owner_of("$SPX") == "schwab"


def test_owner_of_follows_the_assign_table(monkeypatch):
    _cfg(monkeypatch, assign={"tastytrade": ["ZZZ"]})
    assert fc.owner_of("ZZZ") == "tastytrade"
    assert fc.owner_of("XLE") == "schwab"


def test_a_bad_assign_list_assigns_nothing_extra(monkeypatch):
    _cfg(monkeypatch, assign={"tastytrade": "XLE"})
    # the wrong type reads as the shipped list
    assert fc.owner_of("XLE") == "tastytrade"


def test_sessions_clamped_to_five(monkeypatch):
    _cfg(monkeypatch, tasty={**fc.DEFAULTS["tasty"], "sessions": 9})
    assert fc.section("tasty")["sessions"] == 5


def test_sessions_never_below_one(monkeypatch):
    _cfg(monkeypatch, tasty={**fc.DEFAULTS["tasty"], "sessions": 0})
    assert fc.section("tasty")["sessions"] == 1


def test_subscription_cap_never_above_25000(monkeypatch):
    _cfg(monkeypatch, tasty={**fc.DEFAULTS["tasty"],
                             "max_subscriptions_per_session": 90000})
    assert fc.section("tasty")["max_subscriptions_per_session"] == 25000


def test_a_wrongly_typed_value_reads_its_default(monkeypatch):
    _cfg(monkeypatch, tasty={**fc.DEFAULTS["tasty"], "fresh_sec": "soon"},
         health={**fc.DEFAULTS["health"], "schwab_fail_streak": True})
    assert fc.section("tasty")["fresh_sec"] == 5
    assert fc.section("health")["schwab_fail_streak"] == 5


def test_a_table_replaced_by_a_scalar_reads_as_defaults(monkeypatch):
    _cfg(monkeypatch, window=3)
    assert fc.section("window") == fc.DEFAULTS["window"]


def test_an_unknown_table_is_empty():
    assert fc.section("nonsense") == {}


def test_failover_to_tasty_lists_the_shipped_symbols():
    assert fc.failover_to_tasty() == ["$SPX", "$VIX", "SPY", "QQQ"]


def test_ndx_is_not_on_standby():
    """Decided 2026-12-18: $NDX's chain does not fit the standby's room."""
    assert "$NDX" not in fc.failover_to_tasty()


def test_option_roots_shipped_for_spx_only():
    assert fc.option_roots("$SPX") == {"SPX", "SPXW"}
    assert fc.option_roots("SPY") is None
    assert fc.option_roots("$NDX") is None


def test_option_roots_empty_list_means_every_root(monkeypatch):
    _cfg(monkeypatch, roots={"$SPX": []})
    assert fc.option_roots("$SPX") is None


def test_option_roots_follow_the_file(monkeypatch):
    _cfg(monkeypatch, roots={"$NDX": ["NDX", "NDXP", 7]})
    assert fc.option_roots("$NDX") == {"NDX", "NDXP"}
    assert fc.option_roots("$SPX") is None


def test_failover_to_tasty_drops_non_strings(monkeypatch):
    _cfg(monkeypatch, failover={**fc.DEFAULTS["failover"],
                                "to_tasty": ["SPY", 3, "", None, "QQQ"]})
    assert fc.failover_to_tasty() == ["SPY", "QQQ"]


def test_tasty_name_mapped_and_unmapped():
    assert fc.tasty_name("$SPX") == "SPX"
    assert fc.tasty_name("$NDX") == "NDX"
    assert fc.tasty_name("$VIX") == "VIX"
    assert fc.tasty_name("SPY") == "SPY"


def test_the_assignment_is_the_union_of_the_collection_lists():
    """feeds.toml copies symbols.toml's three lists; the two must not drift."""
    with open(repo_paths.REPO_ROOT / "config" / "symbols.toml", "rb") as fh:
        coll = tomllib.load(fh)["collection"]
    want = []
    for key in ("broad", "sectors", "megacaps"):
        for sym in coll[key]:
            if sym not in want:
                want.append(sym)
    assert fc.DEFAULTS["assign"]["tastytrade"] == want


def test_the_tasty_cycle_and_refusal_backoff_defaults():
    t = fc.section("tasty")
    assert t["healthy_cycle_sec"] == 300
    assert t["refusal_backoff_sec"] == 900


def test_the_shadow_compare_interval_default():
    assert fc.section("shadow") == {"compare_every_sec": 60}


def test_a_bad_shadow_interval_reads_its_default(monkeypatch):
    _cfg(monkeypatch, shadow={"compare_every_sec": "often"})
    assert fc.section("shadow")["compare_every_sec"] == 60


def test_the_fix_round_keys_default():
    assert fc.section("tasty")["nested_timeout_sec"] == 15
    assert fc.section("health")["failure_dedupe_sec"] == 1.0
    assert fc.section("runtime") == {"work_queue_max": 64, "health_queue_max": 256}


def test_the_final_review_keys_default():
    assert fc.section("tasty")["nested_backoff_max_sec"] == 1800
    assert fc.section("health")["bad_greeks_chains"] == 2
    assert fc.section("runtime")["health_queue_max"] == 256


def test_cap_is_24000():
    assert fc.section("tasty")["max_subscriptions_per_session"] == 24000


def test_futures_band_default():
    assert fc.section("futures")["band_pct"] == 5


def test_futures_gamma_ships_off():
    assert fc.futures_gamma() == "off"


@pytest.mark.parametrize("val,want", [("collect", "collect"), ("show", "show"),
                                      ("yes", "off"), ("SHOW", "off"), (1, "off"),
                                      (True, "off"), (None, "off")])
def test_futures_gamma_values(monkeypatch, val, want):
    monkeypatch.setattr(fc, "load", lambda: {**fc.DEFAULTS,
                        "futures": {**fc.DEFAULTS["futures"], "gamma": val}})
    assert fc.futures_gamma() == want


def test_futures_schedule_defaults():
    f = fc.section("futures")
    assert (f["recentre_pct"], f["day_interval_min"], f["night_interval_min"],
            f["night_end"]) == (2, 1, 5, "07:00")


def test_subscription_changes_never_above_tastytrades_cap(monkeypatch):
    _cfg(monkeypatch, tasty={**fc.DEFAULTS["tasty"],
                             "subscription_changes_per_min": 50000})
    assert fc.section("tasty")["subscription_changes_per_min"] == 10000
