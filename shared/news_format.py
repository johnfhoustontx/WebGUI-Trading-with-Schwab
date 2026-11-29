"""The news feed's money figure, held once for the service and the page.

``news_svc/impact`` writes it into a Form 4 reason and ``webgui/pages/news_view``
into the row's detail line; until 2026-11-28 each held a copy, so the two could
print one trade two ways. Stdlib only (no import at all): Tier 1 takes it, and
``webgui/tests/test_news_format_tier1.py`` pins that.
"""

#: (scale, suffix, decimal places), largest first.
MONEY_UNITS = ((1e9, "B", 1), (1e6, "M", 1), (1e3, "K", 0), (1.0, "", 0))


def money(v) -> str:
    """``$136.4M``-style. A figure that ROUNDS to 1000 of its unit steps up
    one unit, so 999,600 reads ``$1.0M``, never ``$1000K``."""
    sign, a = ("-" if v < 0 else ""), abs(v)
    i = next((k for k, (scale, _, _) in enumerate(MONEY_UNITS) if a >= scale),
             len(MONEY_UNITS) - 1)
    while True:
        scale, suffix, places = MONEY_UNITS[i]
        text = f"{a / scale:.{places}f}"
        if i == 0 or float(text) < 1000:
            return f"{sign}${text}{suffix}"
        i -= 1
