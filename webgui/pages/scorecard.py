"""The paper account's scorecard vocabulary — PURE formatters.

``money`` and ``percent`` format the scorecard ``services/options_svc/book_perf``
builds, for the Paper Account page's one-line track record. They sit in their own
module for the reason ``pages/fmt.py`` (the numeric vocabulary) and
``pages/copy.py`` (the shared sentences) do: formatting a screen shows for one
condition belongs in one place.

The chips, breakdown tables and best/worst line that used to live here drew the
Claude Trades page, and went with it on 2026-09-22.
"""


def money(v):
    """Signed dollar string for a P/L cell; exactly-zero is unsigned (``$0.00``),
    and ``None`` → ``$0.00`` so a fresh-account scorecard reads cleanly."""
    from pages import fmt                         # the one money formatter (audit UI-08)
    return fmt.money(v if fmt.num(v) is not None else 0.0, signed=True)


def percent(frac):
    """A 0..1 fraction as a 2-dp percent (``0.6667 → '66.67%'``); None/junk → '0.00%'."""
    try:
        return f"{float(frac) * 100:.2f}%"
    except (TypeError, ValueError):
        return "0.00%"
