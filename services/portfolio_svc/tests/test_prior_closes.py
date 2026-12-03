"""prior_closes: the option legs' prior closes, remembered while the session runs.

Schwab's quote closePrice becomes today's close some time after the close
(2026-12-02, 21:39 CT: equal to the mark on every SOFI leg), so after the close
only the closes read during the session may be used.
"""
import datetime as dt
import json

from services.portfolio_svc import prior_closes

_CT = dt.timezone(dt.timedelta(hours=-6))       # Central standard time, December
_DAY = "2026-12-02"


def _at(hour, minute=0, day=2):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=_CT)


def test_phase_is_before_the_open_the_session_and_after_the_close():
    assert prior_closes.phase(_DAY, _at(8, 29)) == "before"
    assert prior_closes.phase(_DAY, _at(8, 30)) == "session"
    assert prior_closes.phase(_DAY, _at(15, 0)) == "session"      # the close is inside
    assert prior_closes.phase(_DAY, _at(15, 1)) == "after"


def test_the_session_returns_the_quotes_and_remembers_them(prior_closes_file):
    assert prior_closes.resolve({"A": 0.74}, _DAY, _at(10)) == {"A": 0.74}
    assert json.loads(prior_closes_file.read_text()) == {
        "day": _DAY, "closes": {"A": 0.74}}
    # a later read adds a leg and keeps the first
    prior_closes.resolve({"B": 0.2}, _DAY, _at(11))
    assert prior_closes.load()["closes"] == {"A": 0.74, "B": 0.2}


def test_after_the_close_only_the_remembered_closes_are_used():
    prior_closes.resolve({"A": 0.74}, _DAY, _at(10))
    # the rolled quote (today's close) is ignored, and a leg never seen in the
    # session is left out, so its figure stays Schwab's
    assert prior_closes.resolve({"A": 0.68, "C": 0.5}, _DAY, _at(21, 39)) == {"A": 0.74}


def test_another_days_memory_is_never_used():
    prior_closes.resolve({"A": 0.74}, "2026-12-01", _at(10, day=1))
    assert prior_closes.resolve({"A": 0.68}, _DAY, _at(21, 39)) == {}
    # the first session read of a new day replaces it
    prior_closes.resolve({"A": 0.68}, _DAY, _at(9))
    assert prior_closes.load() == {"day": _DAY, "closes": {"A": 0.68}}


def test_before_the_open_the_quotes_are_used_and_nothing_is_written(prior_closes_file):
    assert prior_closes.resolve({"A": 0.74}, _DAY, _at(7)) == {"A": 0.74}
    assert not prior_closes_file.exists()


def test_an_unreadable_file_is_an_empty_memory(prior_closes_file):
    prior_closes_file.write_text("{not json")
    assert prior_closes.load() == {"day": None, "closes": {}}
    prior_closes_file.write_text(json.dumps({"day": _DAY, "closes": {"A": "x", "B": 0.2}}))
    assert prior_closes.load()["closes"] == {"B": 0.2}
