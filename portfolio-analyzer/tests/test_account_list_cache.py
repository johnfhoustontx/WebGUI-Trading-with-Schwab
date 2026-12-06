"""The account list is read once an hour, not on every rebuild (audit API-07).

``/accounts`` was read 602 times a day: every 120-second rebuild, and every
stop-monitor read of the orders, asked for the same hashes. They change only
when an account is linked or unlinked.
"""
import pytest

from shared import portfolio_config
from src import data
from src.data import PortfolioData


class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code = body, status

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Clock:
    t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(data.time, "monotonic", c)
    return c


def _counting(monkeypatch, pd_, body=None):
    calls = []

    def get(url, **kw):
        calls.append(url)
        if url.endswith("/accounts"):
            return _Resp(body if body is not None else [{"hashValue": "ABC"}])
        return _Resp({"positions": []})
    monkeypatch.setattr(pd_.session, "get", get)
    return calls


def test_the_list_is_read_once_across_rebuilds(monkeypatch, clock):
    first, second = PortfolioData("http://x"), PortfolioData("http://x")
    c1, c2 = _counting(monkeypatch, first), _counting(monkeypatch, second)
    assert first.account_hashes() == ["ABC"]
    clock.t += 120
    assert second.account_hashes() == ["ABC"]
    assert c1.count("http://x/accounts") == 1 and c2 == []


def test_it_is_read_again_after_the_configured_time(monkeypatch, clock):
    monkeypatch.setattr(portfolio_config, "refresh",
                        lambda: {"positions_sec": 120, "offhours_sec": 3600,
                                 "accounts_sec": 600})
    pd_ = PortfolioData("http://x")
    calls = _counting(monkeypatch, pd_)
    pd_.get_accounts()
    clock.t += 599
    pd_.get_accounts()
    clock.t += 2
    pd_.get_accounts()
    assert calls.count("http://x/accounts") == 2


def test_a_failed_account_read_forgets_the_list(monkeypatch, clock):
    """A hash Schwab no longer knows must not be asked about for an hour."""
    pd_ = PortfolioData("http://x")
    calls = []

    def get(url, **kw):
        calls.append(url)
        if url.endswith("/accounts"):
            return _Resp([{"hashValue": "ABC", "accountNumber": "1"}])
        return _Resp({}, status=400)
    monkeypatch.setattr(pd_.session, "get", get)
    with pytest.raises(RuntimeError):
        pd_.get_account_positions()
    pd_.get_accounts()
    assert calls.count("http://x/accounts") == 2


def test_each_caller_gets_its_own_copy(monkeypatch, clock):
    pd_ = PortfolioData("http://x")
    _counting(monkeypatch, pd_)
    pd_.get_accounts().append({"hashValue": "ZZZ"})
    assert pd_.get_accounts() == [{"hashValue": "ABC"}]


def test_an_empty_list_is_not_remembered(monkeypatch, clock):
    pd_ = PortfolioData("http://x")
    calls = _counting(monkeypatch, pd_, body=[])
    pd_.get_accounts()
    pd_.get_accounts()
    assert calls.count("http://x/accounts") == 2


def test_the_shipped_interval_is_an_hour():
    assert portfolio_config.refresh()["accounts_sec"] == 3600
