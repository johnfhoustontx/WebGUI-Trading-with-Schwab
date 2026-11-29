"""options-scanner's pricing module, loaded on first use.

``options_calculator`` is the ONE home of the rate, the pricer and
time-to-expiry (CLAUDE.md: never re-declare them). The Opening Scalp's
simulator and the site's idea results each held this loader until 2026-11-28.
Imports nothing from ``compute``.
"""
import sys

import repo_paths


def calculator():
    """The ``options_calculator`` module (options-scanner on ``sys.path``)."""
    if str(repo_paths.OPTIONS_SCANNER) not in sys.path:
        sys.path.insert(0, str(repo_paths.OPTIONS_SCANNER))
    import options_calculator
    return options_calculator
