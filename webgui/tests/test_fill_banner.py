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


def test_dismissed_and_popped_are_bounded():
    for i in range(fb._REMEMBER + 10):
        fb.dismiss(f"x{i}")
    assert len(fb._DISMISSED) == fb._REMEMBER and "x0" not in fb._DISMISSED


def test_it_is_mounted_by_the_private_layout_only():
    root = pathlib.Path(fb.__file__).resolve().parents[1]
    assert "fill_banner.render()" in (root / "main.py").read_text(encoding="utf-8")
    assert "fill_banner" not in (root / "live_main.py").read_text(encoding="utf-8")
