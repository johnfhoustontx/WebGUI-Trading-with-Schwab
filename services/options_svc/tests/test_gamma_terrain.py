"""The Symbol board's gamma terrain: built from the scan's chains, published
one view per symbol."""
import datetime as dt

import pytest

from services.options_svc import gamma_terrain as gt
from services.options_svc import handlers
from shared.bus import Bus
from shared.bus.client import reset_fake_bus

TODAY = dt.date(2027, 1, 4)
CONF = {"enabled": True, "band_pct": 10, "bins": 20, "max_dte": 45,
        "keep_hours": 96, "smooth_bins": 2}


class _Engine:
    """Stands in for ``GammaEngine``: each chain IS its term grid's cells."""

    def compute_term_grid(self, chain, top_n=5):
        return {"cells": chain["cells"]}


def _cell(net):
    return {"net_gex_usd": net}


def _chains():
    return [{"cells": {"2027-01-08": {95.0: _cell(-400.0), 100.0: _cell(100.0),
                                      105.0: _cell(900.0), 150.0: _cell(5e9)}}},
            {"cells": {"2027-01-15": {100.0: _cell(50.0), 100.4: _cell(25.0)},
                       "2027-03-19": {100.0: _cell(7e9)},       # past max_dte
                       "2027-01-22": {100.0: _cell(0.0)}}},     # holds no gamma
            None]


@pytest.fixture(autouse=True)
def _empty():
    gt.take()
    yield
    gt.take()


def test_build_sums_each_expiration_into_price_bins():
    out = gt.build(_Engine(), "ABC", _chains(), 100.0, today=TODAY, conf=CONF)
    assert (out["symbol"], out["date"], out["lo"], out["hi"]) == (
        "ABC", "2027-01-04", 90.0, 110.0)
    assert [(r["exp"], r["dte"]) for r in out["rows"]] == [
        ("2027-01-08", 4), ("2027-01-15", 11)]
    near, far = (r["net"] for r in out["rows"])
    assert len(near) == len(far) == 20
    assert (near[5], near[10], near[15]) == (-400, 100, 900)
    assert sum(near) == 600                 # the 150 strike is outside the band
    assert far[10] == 75                    # two strikes in one bin are summed


def test_no_terrain_without_two_expirations_or_a_price():
    one = [{"cells": {"2027-01-08": {100.0: _cell(5.0)}}}]
    assert gt.build(_Engine(), "ABC", one, 100.0, today=TODAY, conf=CONF) is None
    for spot in (None, 0, float("nan"), "x"):
        assert gt.build(_Engine(), "ABC", _chains(), spot, today=TODAY, conf=CONF) is None


def test_collect_keeps_and_take_empties(monkeypatch):
    monkeypatch.setattr(gt._cfg, "config", lambda: {"terrain": CONF})
    gt.collect("ABC", {"zero": _chains()[0], "swing": _chains()[1], "iv": None},
               100.0, engine=_Engine(), today=TODAY)
    kept = gt.take()
    assert list(kept) == ["ABC"] and len(kept["ABC"]["rows"]) == 2
    assert gt.take() == {}


def test_collect_off_keeps_nothing(monkeypatch):
    monkeypatch.setattr(gt._cfg, "config", lambda: {"terrain": dict(CONF, enabled=False)})
    gt.collect("ABC", {"zero": _chains()[0], "swing": _chains()[1]}, 100.0,
               engine=_Engine(), today=TODAY)
    assert gt.take() == {}


def test_collect_never_raises(monkeypatch):
    seen = []
    monkeypatch.setattr(gt._cfg, "config", lambda: {"terrain": CONF})
    monkeypatch.setattr(gt._degrade, "degraded", lambda area, **k: seen.append(area))

    class _Broken:
        def compute_term_grid(self, chain, top_n=5):
            raise RuntimeError("no grid")

    gt.collect("ABC", {"zero": {"cells": {}}}, 100.0, engine=_Broken(), today=TODAY)
    assert seen == ["options.gamma_terrain"] and gt.take() == {}


def test_rescan_publishes_what_the_scan_collected(monkeypatch):
    reset_fake_bus()
    bus = Bus(fake=True)
    monkeypatch.setattr(gt._cfg, "config", lambda: {"terrain": CONF})

    def _scan():
        gt.collect("ABC", {"zero": _chains()[0], "swing": _chains()[1]}, 100.0,
                   engine=_Engine(), today=TODAY)
        return {"signals_0dte": [], "signals_swing": [], "timestamp": "t"}

    monkeypatch.setattr(handlers.compute, "run_scan", _scan)
    monkeypatch.setattr(handlers.push_notify, "notify_signals", lambda *a, **k: None)
    handlers.rescan(bus)
    view = bus.cache_get(gt.key("ABC")).payload
    assert view["symbol"] == "ABC" and len(view["rows"]) == 2
    assert isinstance(view["ts"], float)
    assert gt.take() == {}


def test_run_scan_hands_the_scan_its_hook(monkeypatch):
    seen = {}
    monkeypatch.setattr(handlers.compute, "run_full_scan",
                        lambda client, **k: seen.update(k) or {})
    handlers.compute.run_scan()
    assert seen["on_chains"] is gt.collect
