"""tools/weekly_stock_review.py: the Saturday stock-call review."""
import datetime as dt

import pytest

from shared import stock_review as sr
from tools import weekly_stock_review as tool

D0 = dt.date(2026, 10, 1)
CALLS = [
    {"symbol": "UP", "date": D0, "kind": "buy", "zone_high": None, "zone_low": None,
     "post": "A <Post>", "slug": "a-post", "note": ""},
    {"symbol": "DOWN", "date": D0, "kind": "avoid", "zone_high": None, "zone_low": None,
     "post": "A <Post>", "slug": "a-post", "note": ""},
    {"symbol": "ZONE", "date": D0, "kind": "wait", "zone_high": 90.0, "zone_low": 80.0,
     "post": "B", "slug": "", "note": ""},
]


def _candles(closes):
    out = []
    for i, c in enumerate(closes):
        day = dt.datetime.combine(D0 + dt.timedelta(days=i), dt.time(5), dt.timezone.utc)
        out.append({"datetime": int(day.timestamp() * 1000), "close": c, "low": c})
    return {"candles": out}


SERIES = {"SPY": [100] * 60, "UP": [100 + i for i in range(60)],
          "DOWN": [100 - i for i in range(60)], "ZONE": [100] * 30 + [88] * 30}


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(sr, "calls", lambda: list(CALLS))
    asked = []

    def get(path, params, timeout):
        asked.append((path, params["symbol"]))
        closes = SERIES.get(params["symbol"])
        return _candles(closes) if closes else None
    return get, asked


def _run(get, tmp_path, **kw):
    log = []
    code = tool.run(get=get, archive_root=tmp_path, sleep=lambda s: None,
                    log=log.append, asof=dt.date(2027, 1, 1),
                    now=dt.datetime(2027, 1, 2, 8, 30), **kw)
    return code, log


def test_it_writes_one_document_for_the_week_of_the_last_close(wired, tmp_path):
    get, asked = wired
    code, _log = _run(get, tmp_path)
    assert code == 0
    last = D0 + dt.timedelta(days=59)
    out = tmp_path / sr.week_key(last) / "report.html"
    html = out.read_text(encoding="utf-8")
    assert asked[0] == ("/pricehistory", "SPY")
    assert [s for _p, s in asked] == ["SPY", "UP", "DOWN", "ZONE"]
    assert "Holding up" in html and "not a measured" in html
    assert "Wait for price 80.00 to 90.00, reached" in html
    assert "A &lt;Post&gt;" in html and "<Post>" not in html
    assert "https://neuralstrike.co/blog/a-post/" in html
    assert not list(tmp_path.rglob("*.tmp"))


def test_a_run_short_of_prices_writes_nothing(wired, tmp_path, monkeypatch):
    get, _asked = wired
    monkeypatch.setitem(SERIES, "UP", None)
    monkeypatch.setitem(SERIES, "DOWN", None)
    code, log = _run(get, tmp_path)
    assert code == 1 and "Nothing written" in log[-1]
    assert not list(tmp_path.rglob("report.html"))


def test_no_benchmark_writes_nothing(wired, tmp_path, monkeypatch):
    get, _asked = wired
    monkeypatch.setitem(SERIES, "SPY", None)
    code, log = _run(get, tmp_path)
    assert code == 1 and "SPY" in log[-1]
    assert not list(tmp_path.rglob("report.html"))


def test_no_calls_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "calls", lambda: [])
    code, _log = _run(lambda *a: None, tmp_path)
    assert code == 1 and not list(tmp_path.iterdir())


def test_one_unpriced_call_is_named_not_scored(wired, tmp_path, monkeypatch):
    get, _asked = wired
    monkeypatch.setitem(SERIES, "ZONE", None)
    monkeypatch.setattr(sr, "fetch_settings",
                        lambda: {**sr.DEFAULTS["fetch"], "min_priced_pct": 50.0})
    code, _log = _run(get, tmp_path)
    html = next(tmp_path.rglob("report.html")).read_text(encoding="utf-8")
    assert code == 0 and "Not scored this week (no price history): ZONE." in html


def test_asof_cuts_the_bars(wired, tmp_path):
    get, _asked = wired
    log = []
    cut = D0 + dt.timedelta(days=40)
    assert tool.run(get=get, archive_root=tmp_path, sleep=lambda s: None,
                    log=log.append, asof=cut) == 0
    assert (tmp_path / sr.week_key(cut) / "report.html").is_file()


def test_bad_candles_are_dropped():
    payload = {"candles": [{"datetime": 1, "close": 0, "low": 1}, {"close": 5},
                           {"datetime": 86_400_000, "close": 5.0, "low": 0}]}
    assert tool.bars_of(payload) == [(dt.date(1970, 1, 2), 5.0, 5.0)]
    assert tool.bars_of(None) == [] and tool.bars_of({}) == []


def test_the_archive_is_the_folder_the_page_reads():
    assert tool.ARCHIVE_ROOT.parts[-3:] == ("webgui", "data", "stock_review")
