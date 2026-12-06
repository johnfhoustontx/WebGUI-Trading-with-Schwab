"""Shared user-facing copy for the pages.

The sibling of ``pages/fmt.py``, which does the same job for the shared NUMERIC
vocabulary and carries the same "the ONE copy" comment at every call site. This
file holds sentences instead: text that more than one screen shows for one
condition, where two screens wording it differently would be a defect rather
than a style difference.

**Why a module and not an import between pages.** ``pages/desk.py`` imports both
``pages.options.flow`` (for ``alert_rows`` and its tone map) and
``pages.options.matrix`` (for ``signal_class``), so neither of those can import
back without a cycle. The Flow Alerts pass settled for a guarded copy — a
restated literal plus a test pinning it equal to the Desk's. That is the right
answer for two copies and the wrong one for three, so this module exists and the
guard is gone with the copy it guarded.

It imports nothing from ``pages``, which is what makes it safe for any page to
import at any depth.
"""

# A domain's feed has published NOTHING this session — shown by /desk (four
# panels), /options/flow and /options/matrix.
#
# ⚠ This is NOT the line for "the feed is fine and has nothing to report". That
# distinction is the whole reason this app must never print a zero it did not
# read, and every page drawing this one also carries its own quiet-market line:
# a dead service and a still tape must never render the same words. See
# ``desk.EMPTY_*`` and ``flow.status_text``'s empty branch.
#
# It names no service. "Waiting for the options service" is what it said until
# 2026-09-04, and off-hours — when it is the most-read text on three screens —
# that made a closed market read as a fault worth chasing.
WAITING_OPTIONS = "No data yet — the options feed hasn't published this session."

# Same condition, other domains. The sentiment line had TWO spellings across
# four screens (with and without "the"); the market one has a single site
# today and lives here so the next screen to need it finds it rather than
# inventing a fifth wording.
WAITING_SENTIMENT = ("No data yet — the sentiment feed hasn't published "
                     "this session.")
WAITING_MARKET = "No data yet — the market feed hasn't published this session."

# The news feed's (2026-09-26): the Desk's headlines strip and the Symbol
# Dossier's "In the news" band both show it. Each keeps its own quiet-feed line
# (``desk.EMPTY_NEWS``, "No headlines for <SYM> in the feed.").
WAITING_NEWS = "No headlines yet — the news feed hasn't published this session."

# Outside the live-price window the public Rescue, Calculator and Simulator
# still run (``after_hours`` in config/sessions.toml), on whatever Schwab
# returns after the close. One wording on all three screens, so a visitor reads
# the same caveat wherever they are.
AFTER_HOURS_PRICES = ("The market is closed. Bid, ask and mark prices after the "
                      "close may be stale or incorrect, so results built from "
                      "them may be off. Prices are live {start}–{end} CT on "
                      "trading days.")

# ── column vocabulary (audit UI-14/15, the owner's words, 2026-12-06) ─────────
# One word per idea in every header and label. "P&L", "Profit / loss",
# "Expiration", "Exp", "Qty" and "Quantity" said the same three things six ways;
# ``tests/test_vocabulary.py`` fails on a page that brings one back.
PNL = "P/L"
EXPIRY = "Expiry"
CONTRACTS = "Contracts"
