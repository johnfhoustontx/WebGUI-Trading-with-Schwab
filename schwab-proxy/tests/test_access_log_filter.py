"""The proxy's access log keeps only the requests that failed (audit IO-09)."""
import logging
import logging.config

import pytest

import access_log_filter as alf
from shared import marketdata_config


def _record(status, args=None):
    if args is None:
        args = ("127.0.0.1:5555", "GET", "/chains?symbol=SPY", "1.1", status)
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                             '%s - "%s %s HTTP/%s" %d', args, None)


@pytest.fixture
def successes(monkeypatch):
    """Set ``[access_log] successes`` as the proxy reads it, per line."""
    def _set(value):
        monkeypatch.setattr(marketdata_config, "section",
                            lambda name: {"successes": value} if name == "access_log" else {})
    return _set


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_a_successful_request_is_dropped(successes, status):
    successes(False)
    assert alf.AccessLogFilter().filter(_record(status)) is False


@pytest.mark.parametrize("status", [101, 304, 400, 401, 403, 404, 429, 500, 502, 503])
def test_a_request_that_did_not_succeed_is_kept(successes, status):
    successes(False)
    assert alf.AccessLogFilter().filter(_record(status)) is True


def test_the_switch_puts_every_line_back(successes):
    successes(True)
    assert alf.AccessLogFilter().filter(_record(200)) is True


@pytest.mark.parametrize("args", [None, (), ("a", "b"), ("a", "GET", "/", "1.1", "200")])
def test_a_record_of_another_shape_is_kept(successes, args):
    """A uvicorn change can only make the log longer, never hide a failure."""
    successes(False)
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "x", args, None)
    assert alf.AccessLogFilter().filter(rec) is True


def test_the_shipped_default_keeps_only_failures():
    assert marketdata_config.DEFAULTS["access_log"] == {"successes": False}
    assert marketdata_config.section("access_log") == {"successes": False}


def test_the_filter_survives_uvicorns_logging_setup():
    """``uvicorn.run`` applies its own ``dictConfig``; a filter installed
    before it must still be on the access logger after."""
    import uvicorn.config
    name = "uvicorn.access"
    lg = logging.getLogger(name)
    before = list(lg.filters)
    try:
        alf.install(name)
        alf.install(name)                              # once, however often called
        logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
        assert sum(isinstance(f, alf.AccessLogFilter) for f in lg.filters) == 1
    finally:
        lg.filters[:] = before


def test_the_proxy_installs_it_before_uvicorn_runs():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "schwab_proxy.py").read_text(
        encoding="utf-8")
    main = src[src.index('if __name__ == "__main__":'):]
    assert main.index("access_log_filter.install()") < main.index("uvicorn.run(")
