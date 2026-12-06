"""One clock and one day format on every page (audit UI-06, 2026-12-06).

The audit found 12-hour and 24-hour clocks side by side (the Macro Board's
"AS OF 10:42 AM CT" beside "prices 14:32 CT") and seven date orders. The owner
chose the 24-hour clock. ``fmt.clock`` and ``fmt.day`` are the one way to print
either; the month names are fixed English, never the host locale's.
"""
import datetime as dt
import pathlib
import re

import pytest

from pages import fmt

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
T = dt.datetime(2026, 12, 7, 9, 5, 7)


def test_the_clock_is_24_hour():
    assert fmt.clock(T) == "09:05"
    assert fmt.clock(T.replace(hour=14, minute=32)) == "14:32"
    assert fmt.clock(T, seconds=True) == "09:05:07"
    assert fmt.clock(T, zone=True) == "09:05 CT"


def test_no_time_is_empty():
    assert fmt.clock(None) == "" and fmt.day(None) == ""


@pytest.mark.parametrize("kw, want", [({}, "Dec 7"), ({"weekday": True}, "Mon Dec 7"),
                                      ({"year": True}, "Dec 7, 2026"),
                                      ({"weekday": True, "year": True}, "Mon Dec 7, 2026")])
def test_one_day_order(kw, want):
    assert fmt.day(T, **kw) == want
    assert fmt.day(T.date(), **kw) == want


def test_the_month_name_does_not_follow_the_locale():
    import inspect
    assert "strftime" not in inspect.getsource(fmt.day)
    assert "strftime" not in inspect.getsource(fmt.clock)


# A 12-hour clock, or a date order other than fmt.day's, written in a page.
_BANNED = re.compile(
    r"""strftime\(\s*["'][^"']*(%I|%p|%b %d|%m/%d|%d %b)"""   # strftime("%I:%M %p")
    r"""|\{[^}]*:[^}]*(%I|%p|%d %b|%b %d)[^}]*\}"""           # f"{at:%a %d %b}"
    r"""|\.day\}\s*\{[^}]*strftime\(\s*["']%b""")             # f"{d.day} {d.strftime('%b')}"


def test_no_page_writes_its_own_clock_or_day_order():
    found = []
    for path in WEBGUI.rglob("*.py"):
        if "tests" in path.parts or path.name == "fmt.py":
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _BANNED.search(line) and "# day-order: ThinkorSwim" not in line:
                found.append(f"{path.relative_to(WEBGUI)}:{n}: {line.strip()}")
    assert found == []
