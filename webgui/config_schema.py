"""The catalogue behind Settings -> Configuration.

Every key in the editable ``config/*.toml`` files is described here once: a
plain-English label, a sentence of help, its unit, the range the editor accepts,
and which services must restart before a change takes effect. The page
(``pages/config_editor.py``) renders from this and nothing else, so adding a
setting means adding its TOML key AND an entry here -- ``tests/test_config_schema``
fails on a key that has no entry, which is how the standing "configurable by
default" rule (CLAUDE.md) stays visible in the app rather than only in a file.

PURE DATA + pure helpers. No NiceGUI. The one thing read from disk is each chart
pattern's own settings file, whose words sit beside its values
(``pattern_catalogue``). Tier 1 allow-list: nothing new.

Kinds
    int / float     a plain number (``unit`` is only a suffix)
    money           dollars
    fraction        stored as a fraction (0.12), shown and typed as a percent (12)
    bool            on / off
    time            "HH:MM", Central time unless the section says otherwise
    date            "YYYY-MM-DD"
    choice          one of ``choices``
    text            a short piece of text (a tab name); ``blank_ok`` lets "" stand
    symbols         a list of tickers
    phrases         a list of keyword phrases: case and inner spaces kept,
                    split on commas only (each list item too), deduplicated
                    ignoring case; non-string items are skipped
    pair            two numbers [low, high]
    numbers         a list of numbers (``min``/``max`` bound each), at least one
    ladder          a list of [peak, lock] rungs (fractions, shown as percents)
    sector          one of the sector names (the sector-map editor)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from pattern_catalogue import files as _pattern_files
from repo_paths import PATTERN_SETTINGS_DIR

# Unit names of the systemd user units a change needs restarted, as the Status
# page spells them (``trading-<env>-<name>``). "timers" is not a unit: it means
# "regenerate the scheduled timers" (deploy.systemd.generate_units --install).
OPTIONS = "options_svc"
SENTIMENT = "sentiment_svc"
MARKET = "market_svc"
NEWS = "news_svc"
BLOG = "blog_svc"
XFEED = "xfeed_svc"
TRADE = "trade_svc"
WEBGUI = "webgui"
TIMERS = "timers"

RESTART_LABELS = {
    OPTIONS: "Options service",
    SENTIMENT: "Sentiment service",
    MARKET: "Market service",
    NEWS: "News service",
    BLOG: "Blog service",
    XFEED: "X feed service",
    TRADE: "Trade service",
    WEBGUI: "Web app (this page reloads)",
    TIMERS: "Scheduled timers (regenerated, no restart)",
}

SECTORS = (
    "Communication Services", "Consumer Discretionary", "Consumer Staples",
    "Energy", "Financials", "Health Care", "Industrials",
    "Information Technology", "Materials", "Real Estate", "Utilities", "INDEX",
)
# The 11 alone: the new highs / lows map has no broad-market bucket.
GICS_SECTORS = tuple(s for s in SECTORS if s != "INDEX")


@dataclass(frozen=True)
class Field:
    key: str                  # dotted path in the file; one "*" segment allowed
    label: str
    help: str = ""
    kind: str = "float"
    unit: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: tuple = ()
    optional: bool = False    # may be absent from the file: unset = off / inherited
    restart: tuple | None = None   # overrides the section's / file's restart list
    # text only: "" is a real value (e.g. "use the default User-Agent"), stored
    # as "" rather than refused or read as unset.
    blank_ok: bool = False


@dataclass(frozen=True)
class Section:
    title: str
    help: str
    fields: tuple
    restart: tuple | None = None   # overrides the file's restart list
    # Shown, never edited: the page draws the value with no input, and the save
    # path never writes it (see ``is_readonly`` and
    # ``pages/config_editor.overrides_to_save``). A hand-written override of it
    # in config/local is carried through a save untouched.
    readonly: bool = False


@dataclass(frozen=True)
class ConfigFile:
    name: str                 # "scanner.toml"
    title: str                # the category name the operator sees
    icon: str
    summary: str
    restart: tuple
    sections: tuple
    editable: bool = True
    editor: str = "fields"    # "fields" | "sectors" | "readonly"
    caution: str = ""


def _pct(key, label, help, lo=0.0, hi=100.0, step=0.5, **kw):
    return Field(key, label, help, kind="fraction", unit="%", min=lo, max=hi,
                 step=step, **kw)


# ─────────────────────────────────────────────────────────────────────────────
# Trade selection — config/scanner.toml
# ─────────────────────────────────────────────────────────────────────────────
_SCANNER = ConfigFile(
    name="scanner.toml", title="Trade selection", icon="filter_alt",
    summary="Which signals the scanner lets through at all: volatility floors, "
            "minimum credit, and the score a signal needs to be recorded.",
    restart=(OPTIONS,),
    caution="Loosening these produces more signals, including cheaper premium. "
            "The IV-rank floors are the usual reason index names show no signals.",
    sections=(
        Section("Which strikes may be sold",
                "The scanner's strike rules. A short leg must pass every one.", (
            Field("selection.max_entry_short_delta", "Highest short delta at entry",
                  "A short leg above this delta is not sold. Lower means further "
                  "from the money: fewer signals, each more likely to expire "
                  "worthless.",
                  kind="float", min=0.05, max=0.5, step=0.01),
            Field("selection.delta_sanity_max", "Delta treated as a data fault",
                  "A contract whose delta is above this is skipped as bad data. "
                  "Keep it above the entry limit.",
                  kind="float", min=0.1, max=1.0, step=0.01),
            Field("selection.momentum_veto", "Move that stops the offside spread",
                  "Once a symbol has moved more than this fraction of its daily "
                  "expected move, the spread on the side it is moving toward is "
                  "not offered.",
                  kind="float", unit="of the expected move", min=0.0, max=3.0, step=0.05),
            Field("selection.edge_margin", "Credit required above break-even",
                  "A spread must pay credit ÷ width of at least its short delta "
                  "plus this. 0 is break-even on the model. A larger value "
                  "removes most spreads.",
                  kind="float", min=0.0, max=0.2, step=0.005),
            Field("selection.min_abs_credit", "Smallest credit worth taking",
                  "Per share: 0.25 is $25 a contract.",
                  kind="float", unit="$ per share", min=0.0, max=5.0, step=0.05),
            Field("selection.min_abs_spread", "Quote always accepted as tight",
                  "A bid-ask gap this small in dollars is accepted however large "
                  "it is in percent.",
                  kind="float", unit="$", min=0.0, max=1.0, step=0.01),
            Field("selection.max_width_dollars", "Widest spread considered",
                  "The width search stops at this many dollars between strikes.",
                  kind="int", unit="$", min=1, max=1000, step=5),
            Field("selection.zero_dte_min_mult", "Same-day: nearest short strike",
                  "As a multiple of the session's remaining expected move. The "
                  "1–4 day window uses the same minimum.",
                  kind="float", unit="× expected move", min=0.0, max=5.0, step=0.05),
            Field("selection.zero_dte_max_mult", "Same-day: furthest short strike",
                  "As a multiple of the session's remaining expected move.",
                  kind="float", unit="× expected move", min=0.1, max=10.0, step=0.1),
            Field("selection.directional_min_mult", "Directional: nearest short strike",
                  "As a multiple of the expected move.",
                  kind="float", unit="× expected move", min=0.0, max=5.0, step=0.05),
            Field("selection.directional_max_mult", "Directional: furthest short strike",
                  "As a multiple of the expected move. Keep it at or below the "
                  "same-day minimum so the two bands do not overlap.",
                  kind="float", unit="× expected move", min=0.0, max=5.0, step=0.05),
        )),
        Section("Volatility floor (IV rank)",
                "A trade that SELLS premium is refused when the symbol's IV rank "
                "is below this. 0 turns the floor off for that trade type.", (
            Field('iv_rank."0-DTE"', "0-DTE trades (0–4 days)",
                  "Minimum IV rank to sell premium in the 0–4 day window.",
                  kind="int", min=0, max=100, step=1),
            Field("iv_rank.SWING", "Swing trades (5–15 days)",
                  "Minimum IV rank to sell premium in the swing window.",
                  kind="int", min=0, max=100, step=1),
            Field("iv_rank.INCOME", "Income window (30–45 days)",
                  "Minimum IV rank for the Income board's credit spreads and "
                  "cash-secured puts.", kind="int", min=0, max=100, step=1),
        )),
        Section("Volatility ceiling (IV rank)",
                "A trade that BUYS premium is refused when IV rank is above this "
                "— don't buy expensive volatility. 0 means off (shipped off).", (
            Field('iv_rank_ceiling."0-DTE"', "0-DTE trades", "", kind="int",
                  min=0, max=100, step=1),
            Field("iv_rank_ceiling.SWING", "Swing trades", "", kind="int",
                  min=0, max=100, step=1),
            Field("iv_rank_ceiling.INCOME", "Income window", "", kind="int",
                  min=0, max=100, step=1),
        )),
        Section("Minimum credit",
                "The smallest credit accepted, as a percent of the spread's "
                "width. The 0-DTE floor rises with the VIX regime.", (
            _pct("credit.swing", "Swing spreads", "Credit ÷ width for 1–15 day spreads.",
                 hi=60),
            _pct("credit.zero_dte.LOW", "0-DTE, VIX low", "", hi=60),
            _pct("credit.zero_dte.NORMAL", "0-DTE, VIX normal", "", hi=60),
            _pct("credit.zero_dte.ELEVATED", "0-DTE, VIX elevated", "", hi=60),
            _pct("credit.zero_dte.HIGH", "0-DTE, VIX high", "", hi=60),
        )),
        Section("Directional credit spreads",
                "Spreads placed closer to the price because the scanner has a "
                "directional view: they pay more and carry a higher floor.", (
            _pct("directional.min_credit_pct", "Minimum credit",
                 "Credit ÷ width.", hi=80),
            _pct("directional.max_risk_pct", "Account risk per trade",
                 "Maximum loss per directional trade, as a percent of the account.",
                 hi=20, step=0.25),
            Field("directional.max_per_symbol_bucket", "Maximum per symbol",
                  "How many directional spreads one symbol may show per window.",
                  kind="int", min=0, max=20, step=1),
            Field("directional.pcs_delta", "Put credit spread — short delta band",
                  "Short-put delta range, low to high (negative numbers).",
                  kind="pair", min=-1.0, max=0.0, step=0.01),
            Field("directional.ccs_delta", "Call credit spread — short delta band",
                  "Short-call delta range, low to high.",
                  kind="pair", min=0.0, max=1.0, step=0.01),
        )),
        Section("Single options (long and short calls and puts)",
                "The Directional tab's single-leg trades.", (
            Field("single_leg.max_per_symbol", "Maximum per symbol",
                  "Four structures × two windows is 8.", kind="int", min=0,
                  max=40, step=1),
            Field("single_leg.min_score", "Minimum score",
                  "Fit + Quality score a single-leg trade needs (0–100).",
                  kind="float", min=0, max=100, step=1),
            Field("single_leg.excluded_grades", "Grades never shown",
                  "Grades removed from the list outright.", kind="symbols"),
            Field("single_leg.long_excluded_grades",
                  "Grades never shown for a bought call or put",
                  "Removed for long calls and long puts on top of the list "
                  "above. Weak and Marginal leaves only Good and Strong.",
                  kind="symbols"),
        )),
        Section("Other structures (0-DTE and Swing tabs)",
                "Debit spreads, straddles and strangles, butterflies and condors, "
                "calendars and diagonals. Scored separately from the credit "
                "spreads and never ranked against them.", (
            Field("structures.enabled", "Build other structures",
                  "Off removes the Other structures tables' contents; the credit "
                  "spreads are not affected.", kind="bool"),
            Field("structures.families", "Families built",
                  "VERTICAL (debit spreads) · STRADDLE (straddles and strangles) "
                  "· BUTTERFLY (butterflies and condors) · CALENDAR (calendars "
                  "and diagonals, Swing tab only) · RATIO (ratio backspreads).",
                  kind="symbols"),
            Field("structures.min_score", "Minimum score",
                  "Fit + Quality score a structure needs to be shown (0–100).",
                  kind="float", min=0, max=100, step=1),
            Field("structures.excluded_grades", "Grades never shown",
                  "Grades removed from the list outright.", kind="symbols"),
            Field("structures.max_per_family", "Maximum per family",
                  "Most rows of one family one symbol may show in one tab. "
                  "0 is no limit.", kind="int", min=0, max=10, step=1),
            Field("structures.short_delta_min", "Short strangle — lowest delta",
                  "A short strangle sells between this delta and the highest "
                  "short delta at entry, aiming at the midpoint.",
                  kind="float", min=0.0, max=0.5, step=0.01),
            Field("structures.backspread_max_debit_frac",
                  "Ratio backspread — highest cost",
                  "The most a backspread may cost, as a fraction of the distance "
                  "between its two strikes. 0 allows only one entered for a "
                  "credit or at even money.",
                  kind="float", min=0.0, max=1.0, step=0.05),
            Field("structures.earnings_long_premium", "Bought premium through earnings",
                  "\"flag\" keeps a trade that buys premium and would be held "
                  "through an earnings report, and marks the row; \"drop\" removes "
                  "it. A trade that sells premium is always removed.",
                  kind="choice", choices=("flag", "drop")),
        )),
        Section("Score thresholds",
                "Scores run 0–100. A signal must clear the capture score to be "
                "recorded (and so to be traded by the paper account).", (
            Field("scores.capture_min", "Capture score (0-DTE and swing)",
                  "Minimum score to record a signal.", kind="int", min=0,
                  max=100, step=1),
            Field("scores.capture_min_income", "Capture score (income window)",
                  "0 records whatever the Income board offered; the board already "
                  "cuts below the Strategy Finder score.", kind="int", min=0,
                  max=100, step=1),
            Field("scores.capture_min_tracked", "Capture score (tracked structures)",
                  "0 records whatever the Other structures tables showed; their "
                  "own minimum score already decided that.", kind="int", min=0,
                  max=100, step=1),
            Field("scores.neg_gex_min", "Index score in a negative-gamma market",
                  "Index premium spreads need this higher score when dealer gamma "
                  "is mildly negative.", kind="int", min=0, max=100, step=1),
            Field("scores.gex_strong_neg", "Strongly negative gamma cut-off",
                  "Below this dealer-gamma reading, index premium is skipped.",
                  kind="float", min=-5, max=0, step=0.05),
            Field("scores.swing_min", "Strategy Finder minimum score",
                  "Candidates below this are not shown.", kind="float", min=0,
                  max=100, step=1),
        )),
        Section("Captured signals", "", (
            Field("capture.max_open_per_symbol", "Open captured signals per symbol",
                  "Across 0-DTE, swing and income together. 0 turns the cap off.",
                  kind="int", min=0, max=50, step=1),
            Field("capture.tracked", "Record other structures for study",
                  "Records the Market Scanner's debit spreads, straddles, "
                  "butterflies, calendars, backspreads and single options so "
                  "each gets an outcome. They are measured, never traded.",
                  kind="bool"),
            Field("capture.max_open_per_symbol_tracked",
                  "Open tracked structures per symbol, in one family",
                  "Across both tabs. A separate count from the captured signals "
                  "above. 0 turns the cap off.", kind="int", min=0, max=50, step=1),
            Field("capture.max_open_per_family_tracked",
                  "Open tracked structures per family, in all",
                  "Across every symbol. Each open row is priced every 15 "
                  "minutes, so this is what bounds the cost. 0 turns the cap "
                  "off.", kind="int", min=0, max=500, step=1),
        )),
        Section("Chain parsing", "", (
            Field("parse.chains_kept", "Chains kept parsed",
                  "Every strategy builder reads the same option chain; the last "
                  "this many are parsed once and shared. 0 parses every time.",
                  kind="int", min=0, max=64, step=1),
        )),
        Section("Prices under their floor",
                "An option can never be worth less than about its intrinsic value. "
                "A contract priced under that is a stale or broken quote, and the "
                "strategy builders leave it out, so no trade, idea or Finder "
                "result is priced off it.", (
            Field("quote_floor.enabled", "Leave out contracts priced under their floor",
                  "Off: every quote is used as it comes.", kind="bool"),
            Field("quote_floor.tolerance", "How far under, in dollars",
                  "A price may sit this many dollars a share under its floor "
                  "before the contract is left out, or the percent below if that "
                  "is more.",
                  kind="float", unit="$ per share", min=0.0, max=5.0, step=0.01),
            Field("quote_floor.tolerance_pct", "How far under, in percent",
                  "A price may sit this percent of its floor under it before the "
                  "contract is left out, or the dollars above if that is more.",
                  kind="float", unit="%", min=0.0, max=50.0, step=0.5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Exits and risk management — config/trade_mgmt.toml
# ─────────────────────────────────────────────────────────────────────────────
_STRUCT_LABELS = {
    "SHORT_PUT": "Cash-secured put", "COVERED_CALL": "Covered call",
    "LONG_CALL": "Long call", "LONG_PUT": "Long put",
    "BULL_CALL": "Call debit spread", "BEAR_PUT": "Put debit spread",
    "CALL_BACKSPREAD": "Call backspread (tracked)",
    "PUT_BACKSPREAD": "Put backspread (tracked)",
}

_TRADE_MGMT = ConfigFile(
    name="trade_mgmt.toml", title="Exits & trade management", icon="logout",
    summary="When a paper position takes its profit, when it is cut, and when the "
            "Rescue board starts flagging it.",
    restart=(OPTIONS,),
    caution="These close real positions in the paper books on the next manage "
            "cycle.",
    sections=(
        Section("Profit and loss rules (credit spreads)",
                "Apply to every credit structure unless a per-structure rule "
                "below overrides them.", (
            _pct("stops.tp_frac", "Take profit at",
                 "Percent of the credit captured. Captured signals close here "
                 "unless \"At the target\" below says ride; the paper Account "
                 "closes or rides by its Settings switch.",
                 lo=5, hi=100, step=5),
            Field("stops.stop_mult", "Stop loss at",
                  "Cut when the loss reaches this multiple of the credit received.",
                  kind="float", unit="× credit", min=0.25, max=10, step=0.25),
            Field("stops.cut_dte", "Time stop",
                  "Cut a LOSING position at or below this many days to expiry.",
                  kind="int", unit="days", min=0, max=30, step=1),
            Field("stops.time_stop_min_hold_min", "No time stop in the first",
                  "A captured signal is not time-stopped until it has been held "
                  "this long: a fresh spread shows a loss from its bid/ask alone. "
                  "0 turns the hold off. The paper Account and Ledger are not "
                  "affected.", kind="int", unit="min", min=0, max=1440, step=5),
        )),
        Section("Delta stops (the short leg)", "", (
            Field("stops.delta_drift", "Delta drift allowed",
                  "Cut when the short delta has risen this much since entry.",
                  kind="float", min=0.01, max=1, step=0.01),
            Field("stops.delta_hard_ceiling", "Hard delta ceiling",
                  "Cut at this absolute short delta, whatever the entry was.",
                  kind="float", min=0.05, max=1, step=0.01),
            Field("stops.delta_abs_fallback", "Fallback ceiling",
                  "Used when a position's entry delta was never recorded.",
                  kind="float", min=0.05, max=1, step=0.01),
            Field("stops.recovery_dte_min", "Defer a delta stop if at least",
                  "…this many days remain (and the cushion below holds).",
                  kind="int", unit="days", min=0, max=60, step=1),
            _pct("stops.recovery_min_cushion", "…and the price is at least",
                 "…this far from the short strike.", hi=20, step=0.1),
        )),
        Section("Profit-lock ladder",
                "After take-profit arms a break-even stop, the ladder can ratchet "
                "the stop up as the peak profit grows.", (
            Field("trail.active", "Ladder in force",
                  "\"ratchet\" locks profit in steps; \"default\" is a plain "
                  "break-even stop.", kind="choice", choices=("ratchet", "default")),
            Field("trail.ratchet_ladder", "Ratchet rungs",
                  "Each rung: once PEAK profit reaches the first percent of the "
                  "credit, lock in the second.", kind="ladder"),
            Field("trail.default_ladder", "Default rungs",
                  "The plain break-even stop, as a ladder.", kind="ladder"),
        )),
        Section("Profit trail",
                "Protects a trade that has gone green: once its best profit "
                "reaches the start, it is closed when it falls the give-back "
                "below that best, and never below break-even.", (
            _pct("protect.trail_start", "Trail starts at",
                 "Best profit, as a percent of the credit (of the target's base "
                 "for a debit trade). 0 turns the trail off.", lo=0, hi=100, step=5),
            _pct("protect.trail_giveback", "Give back",
                 "How far below its best a trade may fall before it is closed, as "
                 "a percent of the credit. Must be below the start.",
                 lo=1, hi=100, step=1),
            Field("protect.quiet_windows", "Quiet windows (Central)",
                  "Times, as HH:MM-HH:MM, in which the break-even, ladder and "
                  "trail stops wait: the opening and closing quotes are wide. "
                  "The money, time and delta stops still fire.", kind="phrases"),
            Field("protect.captured_at_target", "Captured signals at the target",
                  "\"close\" takes the profit; \"ride\" arms break-even and "
                  "rides under the ladder.", kind="choice", choices=("close", "ride")),
            Field("protect.captured", "Trail captured signals", "", kind="bool"),
            Field("protect.account", "Trail the paper Account", "", kind="bool"),
            Field("protect.ledger", "Trail my Paper Ledger trades",
                  "The Ledger trades you booked yourself.", kind="bool"),
            Field("protect.ledger_self_managed", "Trail the Ledger's own rows",
                  "Trade ideas, the daily condor and shadow ideas.", kind="bool"),
            Field("protect.ledger_take_profit", "Take profit on my Ledger credit trades",
                  "Close the credit trades you booked at the target (+50% of the "
                  "credit). They still have no loss stop.", kind="bool"),
        )),
        Section("Per-structure rules",
                "Override the rules above for one structure. Blank means "
                "inherited or off.", tuple(
            f for s, lbl in _STRUCT_LABELS.items() for f in (
                Field(f"structures.{s}.loss_rules", f"{lbl} — loss stops on",
                      "Off = no money, time or delta stop (the wheel's plan for "
                      "income structures).", kind="bool", optional=True),
                Field(f"structures.{s}.manage_dte", f"{lbl} — close winners at",
                      "Close a PROFITABLE position at or below this many days.",
                      kind="int", unit="days", min=0, max=90, step=1, optional=True),
                Field(f"structures.{s}.exit_dte", f"{lbl} — time exit at",
                      "Debit trades: close at this many days to expiry, win or lose.",
                      kind="int", unit="days", min=0, max=90, step=1, optional=True),
                Field(f"structures.{s}.debit_stop_frac", f"{lbl} — debit stop",
                      "Debit trades: cut once this percent of the debit paid is gone.",
                      kind="fraction", unit="%", min=5, max=100, step=5,
                      optional=True),
                _pct(f"structures.{s}.tp_frac", f"{lbl} — take profit at",
                     "Overrides the global take-profit for this structure.",
                     lo=5, hi=100, step=5, optional=True),
            ))),
        Section("Tracked structures",
                "The Market Scanner's structures that are not credit spreads are "
                "recorded to be measured, never traded. This is how often they "
                "are marked.", (
            Field("tracked.mark_interval_min", "Minutes between marks",
                  "Each mark fetches one chain per open symbol and expiration.",
                  kind="int", unit="minutes", min=1, max=60, step=1),
            Field("tracked.mark_offset_min", "Minutes after each boundary",
                  "10 with an interval of 15 marks at :10, :25, :40 and :55, clear "
                  "of the quarter-hour scan.", kind="int", unit="minutes", min=0,
                  max=59, step=1),
            Field("tracked.front_expiry_close", "Close calendars from",
                  "Central time on a calendar's front expiry day from which it is "
                  "closed on its mark.", kind="time"),
        )),
        Section("Rescue board warnings",
                "When an open position is flagged at risk. These only colour the "
                "board; they close nothing.", (
            Field("rescue.delta_warn", "Warn at short delta", "",
                  kind="float", min=0.05, max=1, step=0.01),
            Field("rescue.money_warn_mult", "Warn at a loss of", "",
                  kind="float", unit="× credit", min=0.1, max=10, step=0.1),
            Field("rescue.money_critical_mult", "Critical at a loss of", "",
                  kind="float", unit="× credit", min=0.1, max=20, step=0.1),
            Field("rescue.dte_manage", "Manage window",
                  "Days to expiry at which a position enters the manage band.",
                  kind="int", unit="days", min=0, max=90, step=1),
            _pct("rescue.proximity_watch_pct", "Watch when price is within",
                 "…this far of the short strike.", hi=20, step=0.1),
            _pct("rescue.proximity_tested_pct", "Tested when price is within",
                 "…this far of the short strike.", hi=20, step=0.1),
            Field("rescue.roll_out_days", "Roll out by about",
                  "A roll out moves to the listed expiry nearest this many days "
                  "past the position's own.",
                  kind="int", unit="days", min=1, max=365, step=1),
            Field("rescue.condor_gap_widths", "Condor sold this far out",
                  "Converting to a condor sells the spread this many spread "
                  "widths past the short strike. For a credit spread this "
                  "applies once price is past that strike.",
                  kind="float", unit="widths", min=1, max=5, step=0.5),
            _pct("rescue.close_call_frac", "Condor or butterfly: close call within",
                 "When the two expected results differ by no more than this "
                 "percent of the sold spread's width in dollars, the market "
                 "read decides.", hi=50, step=0.5),
            _pct("rescue.pin_pct", "Pinning wall within",
                 "A gamma wall this near the butterfly's strike leans to the "
                 "butterfly close to expiry.", hi=10, step=0.1),
            Field("rescue.pin_days", "Pinning wall counts at", "Days to expiry "
                  "or fewer.", kind="int", unit="days", min=0, max=60, step=1),
            Field("rescue.roll_out_more_days", "Also roll out by",
                  "More roll-out dates beside the one above, in days; each "
                  "lands on the nearest listed expiry.", kind="numbers", unit="days",
                  min=1, max=365),
            Field("rescue.strike_roll_widths", "Roll strikes by",
                  "Strike rolls move the spread by these many spread widths.",
                  kind="numbers", unit="widths", min=1, max=10),
            Field("rescue.broken_wing_widths", "Broken wing's far wing",
                  "How far out a broken-wing butterfly buys its far wing, in "
                  "spread widths.", kind="float", unit="widths", min=1.5, max=5,
                  step=0.5),
            _pct("rescue.regime_confidence", "Market trend counts from",
                 "The market-wide trend is read only at this confidence or "
                 "above.", hi=100, step=5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Flow alerts — config/flow_alerts.toml
# ─────────────────────────────────────────────────────────────────────────────
_FLOW = ConfigFile(
    name="flow_alerts.toml", title="Flow alerts", icon="notifications_active",
    summary="The options-flow detectors behind Flow Alerts and the phone pushes.",
    restart=(OPTIONS,),
    sections=(
        Section("Master switch", "", (
            Field("enabled", "Flow alerts on",
                  "Off stops every detector and every flow push.", kind="bool"),
        )),
        Section("Alert record",
                "Every alert that fires is kept, so Model Health can score each "
                "type over months. Changes nothing shown or pushed.", (
            Field("log.enabled", "Keep every alert", "", kind="bool"),
        )),
        Section("Premium crossover",
                "Fires when call premium overtakes put premium (or the reverse).", (
            _pct("crossover.band", "Lead required",
                 "The crossing side must lead by this percent of the larger side.",
                 hi=50, step=0.5),
            Field("crossover.cooldown_min", "Quiet period per symbol", "",
                  kind="int", unit="min", min=0, max=1440, step=5),
            Field("crossover.min_premium", "Ignore until premium reaches", "",
                  kind="money", min=0, max=1e9, step=1000),
        )),
        Section("Unusual activity", "Volume far above open interest.", (
            Field("uoa.k", "Volume at least", "", kind="float",
                  unit="× open interest", min=0.5, max=100, step=0.5),
            Field("uoa.vol_floor", "Minimum volume", "", kind="int",
                  unit="contracts", min=0, max=1e7, step=100),
            Field("uoa.premium_floor", "Minimum premium", "", kind="money",
                  min=0, max=1e10, step=100000),
            Field("uoa.top_n", "Contracts reported per symbol", "", kind="int",
                  min=1, max=50, step=1),
        )),
        Section("Gamma flip", "When price crosses the dealer gamma flip level.", (
            Field("gamma_flip.enabled", "Gamma-flip alerts on", "", kind="bool"),
            _pct("gamma_flip.band_pct", "Dead zone around the flip",
                 "Price must clear the flip by this much to switch regime.",
                 hi=5, step=0.01),
            Field("gamma_flip.cooldown_min", "Quiet period per symbol", "",
                  kind="int", unit="min", min=0, max=1440, step=5),
            Field("gamma_flip.symbols", "Symbols watched",
                  "Leave empty to watch the whole flow universe.", kind="symbols"),
        )),
        Section("Big delta", "One contract carrying a large share of a symbol's "
                "delta-dollars.", (
            Field("big_delta.enabled", "Big-delta detector on", "", kind="bool"),
            Field("big_delta.push", "Send big-delta pushes to the phone",
                  "Off = Flow screen only.", kind="bool"),
            _pct("big_delta.push_threshold", "Push when share of symbol is at least",
                 "A separate, higher bar for the phone.", hi=100, step=1),
            _pct("big_delta.rel_threshold", "Show when share of symbol is at least",
                 "The bar for appearing on the Flow screen.", hi=100, step=1),
            Field("big_delta.min_contract_notional", "…and delta-dollars at least",
                  "Filters out a big share of a thin name.", kind="money", min=0,
                  max=1e11, step=1000000),
            Field("big_delta.delta_lo", "Ignore delta below", "", kind="float",
                  min=0, max=1, step=0.01),
            Field("big_delta.delta_hi", "Ignore delta above", "", kind="float",
                  min=0, max=1, step=0.01),
            Field("big_delta.delta_max", "Reject delta above (bad data)", "",
                  kind="float", min=0, max=2, step=0.05),
            Field("big_delta.top_n", "Contracts reported per symbol", "",
                  kind="int", min=1, max=50, step=1),
        )),
        Section("Hedging flow (HIRO model)",
                "A model of dealer hedging built from the 1-minute chain poll. "
                "Schwab has no trade tape, so each contract gets one buy/sell label "
                "per minute.", (
            Field("hiro.enabled", "Hedging-flow alerts on", "", kind="bool"),
            Field("hiro.push", "Send hedging-flow pushes to the phone",
                  "Off = on screen only, never pushed, and the Desk does not speak "
                  "them.", kind="bool"),
            Field("hiro.public", "Show hedging-flow alerts on the public screens",
                  "Off = they appear in this app only, never on the public live "
                  "screens. Turning it off later leaves alerts already published "
                  "visible there until the list resets overnight.", kind="bool"),
            Field("hiro.symbols", "Symbols watched",
                  "Only symbols in the GEX collection list are measured.",
                  kind="symbols"),
            Field("hiro.window_min", "Surge window", "", kind="int", unit="min",
                  min=5, max=60, step=1),
            Field("hiro.k", "Surge at", "Multiples of the symbol's normal window size.",
                  kind="float", unit="× normal", min=1, max=20, step=0.5),
            Field("hiro.push_k", "Push surges at", "A separate, higher bar for the phone.",
                  kind="float", unit="× normal", min=1, max=20, step=0.5),
            Field("hiro.min_notional", "…and at least", "Ignores a dead tape.",
                  kind="money", min=0, max=1e11, step=1000000),
            _pct("hiro.max_unclassified", "Skip when unlabelled volume exceeds",
                 "Volume with no buy/sell label: a print at the exact midpoint, or "
                 "a quote or delta that cannot be read.", hi=100, step=5),
            Field("hiro.cooldown_min", "Surge quiet period", "Per symbol and direction.",
                  kind="int", unit="min", min=0, max=1440, step=5),
            Field("hiro.baseline_sessions", "Normal size from the last", "",
                  kind="int", unit="sessions", min=1, max=20, step=1),
            Field("hiro.min_minutes", "Until then, wait for", "Minutes of today's data.",
                  kind="int", unit="min", min=15, max=390, step=5),
            Field("hiro.flip_enabled", "Reversal alerts on", "", kind="bool"),
            Field("hiro.flip_band", "Reversal dead zone", "Multiples of normal window size.",
                  kind="float", unit="× normal", min=0.25, max=10, step=0.25),
            Field("hiro.flip_not_before", "No reversals before", "Central time.",
                  kind="time"),
            Field("hiro.flip_cooldown_min", "Reversal quiet period", "",
                  kind="int", unit="min", min=0, max=1440, step=5),
            Field("hiro.keep_sessions", "Keep minute history for", "",
                  kind="int", unit="sessions", min=6, max=120, step=1),
        # No restart: options_svc re-reads [hiro] (mtime-cached) on every
        # 1-minute tick -- the measurement, the rules and the purge alike.
        ), restart=()),
        Section("Bought or sold (estimate)",
                "An estimated bought / sold / unlabelled share on each unusual-volume "
                "and outsized-bet alert. Schwab publishes no trade tape, so new volume "
                "is labelled from where the latest trade price sits against the bid "
                "and ask. Volume that printed while the service was not watching is "
                "counted as unlabelled.", (
            Field("sides.enabled", "Estimate bought and sold on flow alerts",
                  "Off stops the measurement and removes the figures from every "
                  "screen.", kind="bool"),
            Field("sides.public", "Show the estimate on the public screens",
                  "Off = the figures appear in this app only.", kind="bool"),
            Field("sides.stream", "Stream a contract after its alert",
                  "A finer reading of what trades after the alert. Off = the "
                  "once-a-minute reading only.", kind="bool"),
            Field("sides.stream_max_contracts", "Most contracts streamed in a day",
                  "Alerts past this number keep the once-a-minute reading only. "
                  "Schwab allows 3,000 streamed option contracts in all, shared "
                  "with paper-trade tracking.",
                  # 500 = flow_sides_tick.STREAM_HARD_MAX (one request line).
                  kind="int", unit="contracts", min=0, max=500, step=10),
        # No restart: options_svc re-reads [sides] (mtime-cached) every minute.
        ), restart=()),
        Section("Opened or closed (next day)",
                "The next session's open interest for each flagged contract. The "
                "change in open interest, divided by that day's volume, says "
                "whether the volume mostly opened new positions or closed old "
                "ones. A contract that expired on its alert day has no reading.", (
            Field("followup.enabled", "Read next-day open interest", "", kind="bool"),
            Field("followup.opened_ratio", "\"Mostly opened\" at",
                  "Open interest rose by at least this share of the day's volume.",
                  kind="float", unit="× volume", min=0, max=1, step=0.05),
            Field("followup.closed_ratio", "\"Mostly closed\" at",
                  "Open interest fell by at least this share of the day's volume "
                  "(a negative number).",
                  kind="float", unit="× volume", min=-1, max=0, step=0.05),
            Field("followup.keep_sessions", "Keep flagged contracts for", "",
                  kind="int", unit="sessions", min=1, max=250, step=1),
        ), restart=()),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Market hours & schedules — config/sessions.toml
# ─────────────────────────────────────────────────────────────────────────────
_ALL_SVC = (OPTIONS, SENTIMENT, MARKET, WEBGUI)


def _window(name, title, help, restart, *, tz_note="", extra=()):
    return Section(title, help + tz_note, (
        Field(f"windows.{name}.start", "Starts", "", kind="time"),
        Field(f"windows.{name}.end", "Ends", "", kind="time"),
    ) + tuple(extra), restart=restart)


def _after_hours(name, what):
    return Field(f"windows.{name}.after_hours", "Also run outside these hours",
                 f"On: {what} still run outside the hours, and the page warns "
                 "that bid, ask and mark may be stale or wrong. Off: they are "
                 "refused until the hours open.", kind="bool")


_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

_SESSIONS = ConfigFile(
    name="sessions.toml", title="Market hours & schedules", icon="schedule",
    summary="Session times, the operating windows each service works in, and the "
            "clock times of every scheduled job. All times are Central (CT).",
    restart=_ALL_SVC,
    caution="Scheduled Claude briefings are paid calls, and the income scan is the "
            "largest scheduled Schwab spend: moving or adding slots changes cost.",
    sections=(
        Section("Extended hours",
                "Cboe extended trading hours for multi-listed equity options.", (
            Field("activation.extended_hours_from", "Extended hours begin on",
                  "Every extended-hours behaviour is off before this date.",
                  kind="date"),
            Field("alerts.fire_in_extended_hours", "Alert during extended hours",
                  "Phone pushes and toasts outside the regular session.",
                  kind="bool", restart=(OPTIONS,)),
        )),
        Section("Sessions", "The market's own sessions (CT).", (
            Field("sessions.gth.start", "Global trading hours start", "", kind="time"),
            Field("sessions.gth.end", "Global trading hours end", "", kind="time"),
            Field("sessions.regular.start", "Regular session opens", "", kind="time"),
            Field("sessions.regular.end", "Regular session closes", "", kind="time"),
            Field("sessions.curb.start", "Curb session start", "", kind="time"),
            Field("sessions.curb.end", "Curb session end", "", kind="time"),
        )),
        Section("Half days",
                "Sessions that close early, such as the day after Thanksgiving. "
                "Listed, not worked out like the holidays, so add next year's "
                "here. A listed date that does not trade is ignored. Read by the "
                "Market read (its last reading is at the early close), the "
                "homepage weather card, Traded volume and the Opening Scalp; "
                "other screens still run to the regular close on a half day.", (
            Field("early_close.days", "Half days", "YYYY-MM-DD.", kind="dates"),
            Field("early_close.time", "Half days close at",
                  "Central time: after the regular open and not after the "
                  "regular close.", kind="time"),
        )),
        Section("Market pill",
                "The pill in the app header. From the start date it names the "
                "part of the stock market's day: Overnight, Pre-market and "
                "Post-market in amber, Market open in green, Market closed in "
                "grey. Pre-market ends at the regular open and Post-market "
                "starts at the day's close. Overnight shows in the evening only "
                "when the next day trades. It gates nothing.", (
            Field("day_phases.from", "Phases begin on",
                  "Before this date the pill only says open or closed.",
                  kind="date"),
            Field("day_phases.overnight_start", "Overnight starts", "", kind="time"),
            Field("day_phases.premarket_start", "Pre-market starts",
                  "Overnight runs to this time.", kind="time"),
            Field("day_phases.postmarket_end", "Post-market ends",
                  "Market closed from here to the overnight start.", kind="time"),
            Field("day_phases.show_next", "Show what starts next",
                  "After its word the pill names the next part of the day and "
                  "when it starts (Overnight 20:00, Ends 19:00). It stays quiet "
                  "in pre-market and the regular session, where the countdown "
                  "beside it already counts to that open or close.",
                  kind="bool"),
            Field("day_phases.weekday_after_h", "Add the weekday after",
                  "A next time that is not today and further away than this "
                  "carries its weekday: Sun 20:00 on a Friday evening.",
                  kind="float", unit="hours", min=1, max=96, step=1),
        ), restart=(WEBGUI,)),
        _window("scan", "Auto-scan window",
                "When the options service runs its 15-minute rescans.",
                (OPTIONS, WEBGUI), extra=(
            Field("windows.scan.offset_min", "Minutes after the quarter hour",
                  "Each scan starts this many minutes after its quarter hour: "
                  "2 means 9:02, 9:17, 9:32 and 9:47. Schwab refuses calls in "
                  "the first minute after the hour and half hour, so starting "
                  "on the quarter hour loses data. 0 starts on the quarter "
                  "hour. The same scans run either way. Takes effect at the "
                  "next scan, no restart.",
                  kind="int", unit="minutes", min=0, max=10),
        )),
        Section("Gamma collection window",
                "When the 1-minute GEX collector runs. Every minute costs one "
                "chain call per symbol.", (
            Field("windows.collection.start", "Starts", "", kind="time"),
            Field("windows.collection.eth_start", "Starts (extended-hours symbols)",
                  "", kind="time"),
            Field("windows.collection.stop", "Stops", "", kind="time"),
            Field("windows.futures_collection.open_day", "Futures week opens on",
                  "", kind="choice", choices=_DAY_NAMES),
            Field("windows.futures_collection.open", "Futures week opens",
                  "Central time.", kind="time"),
            Field("windows.futures_collection.close_day", "Futures week closes on",
                  "", kind="choice", choices=_DAY_NAMES),
            Field("windows.futures_collection.close", "Futures week closes",
                  "Central time.", kind="time"),
            Field("windows.futures_collection.halt_start", "Futures daily break starts",
                  "Central time.", kind="time"),
            Field("windows.futures_collection.halt_end", "Futures daily break ends",
                  "Central time; the next session begins here.", kind="time"),
            Field("windows.futures_collection.holidays", "Futures holidays",
                  "YYYY-MM-DD. Leave empty for the stock market's "
                  "holidays.", kind="dates", optional=True),
            Field("windows.session_flip.at", "Charts switch to today at",
                  "When Dealer Positioning stops showing the prior session.",
                  kind="time"),
        ), restart=(OPTIONS, WEBGUI)),
        _window("market_snapshot", "Market snapshot pushes", "",
                (OPTIONS, SENTIMENT)),
        _window("gamma_public", "Public Gamma live symbols",
                "When the public Gamma page keeps a visitor's symbol live. "
                "Keep it inside the GEX collection window: only collection "
                "updates a live symbol.", ()),
        _window("finder_public", "Public Strategy Finder scans",
                "When the public site will scan a symbol a visitor types. "
                "Outside it the page shows the last scan.", ()),
        _window("rescue_public", "Public Rescue form",
                "When the public site loads strikes and computes rescue options "
                "against live prices.", (),
                extra=(_after_hours("rescue_public", "rescues"),)),
        _window("tools_public", "Public Calculator and Simulator",
                "When the public site loads a chain, rates a trade or loads a "
                "Simulator snapshot against live prices. Pricing a loaded "
                "position works at any time.", (),
                extra=(_after_hours("tools_public", "those requests"),)),
        Section("Claude briefings (paid)",
                "Scheduled Dealer Positioning briefings. Each one is a paid call.", (
            Field("slots.analyze.grace_min", "Fire if late by at most", "",
                  kind="int", unit="min", min=1, max=120, step=1),
            Field("slots.analyze.*", "", "", kind="time"),
        ), restart=(OPTIONS, WEBGUI)),
        Section("Action digests (phone)",
                "The \"trades needing action\" push.", (
            Field("slots.action_alert.grace_min", "Fire if late by at most", "",
                  kind="int", unit="min", min=1, max=120, step=1),
            Field("slots.action_alert.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Public Strategy Finder warm-up",
                "Queues the warm-up symbols through the public scan worker.", (
            Field("slots.finder_public.grace_min", "Fire if late by at most", "",
                  kind="int", unit="min", min=1, max=120, step=1),
            Field("slots.finder_public.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Paper expiry settlement",
                "Settles the Paper Account's and Paper Ledger's expiring "
                "positions just after the close. Keep the time after 15:00. "
                "On a half day it fires the same minutes after the early close "
                "(15:05 becomes 12:05).", (
            Field("slots.paper_settle.grace_min", "Fire if late by at most",
                  "Long on purpose: a settlement gives the same answer an hour "
                  "later, so a late start should still run it.",
                  kind="int", unit="min", min=1, max=480, step=1),
            Field("slots.paper_settle.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Income scan", "The once-a-day 30–45 day scan.", (
            Field("slots.income.grace_min", "Fire if late by at most", "",
                  kind="int", unit="min", min=1, max=120, step=1),
            Field("slots.income.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Opening Scalp morning call", "When the morning call is made: "
                "today's bars and each scalp symbol's 0DTE chain are fetched and "
                "the call is published. Not 08:35: the autoscan fetches "
                ":32 to :35 and Schwab refuses the first minute after the half hour.", (
            Field("slots.scalp.grace_min", "Fire if late by at most",
                  "A capture is only worth taking near the open, so keep this short.",
                  kind="int", unit="min", min=1, max=120, step=1),
            Field("slots.scalp.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Opening Scalp bar top-up", "The nightly price-bar fetch the "
                "Opening Scalp study reads. Keep it after the 16:00 flow report.", (
            Field("slots.scalp_bars.grace_min", "Fire if late by at most",
                  "A missed night is not lost: the next top-up starts from the "
                  "latest stored bar.",
                  kind="int", unit="min", min=1, max=480, step=1),
            Field("slots.scalp_bars.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Opening Scalp weekly refit", "When the chance-of-target weights "
                "are refitted. The weekday is set under Opening Scalp, Chance of "
                "target; this is the time of day, Central.", (
            Field("slots.scalp_prob.grace_min", "Fire if late by at most",
                  "A refit missed is not lost: the weights stay one week older.",
                  kind="int", unit="min", min=1, max=480, step=1),
            Field("slots.scalp_prob.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Trade idea (Discord and Telegram)", "", (
            Field("slots.trade_idea.grace_min", "Fire if late by at most",
                  "Keep under 60 so a late post can't overlap the next hour.",
                  kind="int", unit="min", min=1, max=59, step=1),
            Field("slots.trade_idea.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("Daily SPY condor", "", (
            Field("slots.daily_condor.grace_min", "Fire if late by at most",
                  "A service that starts later than this skips the day rather "
                  "than entering late.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("slots.daily_condor.*", "", "", kind="time"),
        ), restart=(OPTIONS,)),
        Section("After-close jobs", "", (
            Field("slots.eod_report.at", "End-of-day report", "", kind="time",
                  restart=(TIMERS,)),
            Field("slots.eod_report.half_day_at", "End-of-day report on a half day",
                  "Used instead of the time above on a half day (the market "
                  "closes at the half-day time under Market sessions). Must be "
                  "after that close and before the regular time.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.idea_review.at", "Weekly trade-idea review",
                  "Once a week, on the week's last trading day. Only the time is "
                  "set here. Must be after the 15:05 settlement pass.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.token_watch.at", "Schwab sign-in check",
                  "Once a day, every day: sends a Server alert when the 7-day "
                  "Schwab sign-in is close to running out.", kind="time",
                  restart=(TIMERS,)),
            Field("slots.standby_watch.at", "Standby sync check",
                  "Once a day, every day: sends a Server alert when the warm "
                  "standby is behind, failed or silent. Must be after its "
                  "nightly sync.", kind="time", restart=(TIMERS,)),
            Field("slots.flow_delta.at", "Flow instrumentation report", "",
                  kind="time", restart=(TIMERS,)),
            Field("slots.hiro_report.at", "Hedging-flow validation report",
                  "Scores the day's hedging-flow alerts against the price move "
                  "after each. Must be after the close.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.gex_archive.at", "Gamma Archive",
                  "Copies each closed session into the store that is never "
                  "purged. Must be after collection stops.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.stock_rank.at", "Listed-stocks popularity re-rank (Saturday)",
                  "Refreshes the ranks in the listed-stocks classification file. "
                  "Only the time is set here; the day is always Saturday.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.stock_review.at", "Stock calls review (Saturday)",
                  "Writes the week's review of the Blog's stock calls. Only the "
                  "time is set here; the day is always Saturday.",
                  kind="time", restart=(TIMERS,)),
            Field("slots.momentum.at", "Momentum recompute",
                  "Earlier than ~80 minutes after the close scores stale bars.",
                  kind="time", restart=(SENTIMENT, TRADE, WEBGUI)),
            Field("slots.calibration.at", "Signal calibration rebuild", "",
                  kind="time", restart=(OPTIONS, TRADE, WEBGUI)),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Symbols & watchlists — config/symbols.toml
# ─────────────────────────────────────────────────────────────────────────────
_SYMBOLS = ConfigFile(
    name="symbols.toml", title="Symbols & watchlists", icon="list_alt",
    summary="Which symbols the 1-minute gamma collector polls, and the groups on "
            "the Net Prem view.",
    restart=(OPTIONS, MARKET, WEBGUI),
    caution="Each symbol added to collection costs about 440 extra Schwab chain "
            "calls a day.",
    sections=(
        Section("Always collected", "Unioned with the watchlist workbook.", (
            Field("collection.base", "Core symbols", "", kind="symbols"),
            Field("collection.broad", "Broad ETFs", "", kind="symbols"),
            Field("collection.sectors", "Sector ETFs", "", kind="symbols"),
            Field("collection.megacaps", "Mega-caps", "", kind="symbols"),
        )),
        Section("Baskets", "", (
            Field("baskets.big10", "BIG10 basket",
                  "Summed into one pseudo-symbol by the market and net-premium "
                  "views.", kind="symbols"),
        )),
        Section("Index futures", "The /ES and /NQ tiles on the Macro Board "
                "follow the front-month contract (March, June, September, "
                "December; each expires on the third Friday of its month).", (
            Field("futures.roll_days_before_expiry",
                  "Switch to the next contract this many days before expiry",
                  "8 is the usual roll, the Thursday of the week before expiry. "
                  "0 keeps the expiring contract until expiry day.",
                  kind="int", unit="days", min=0, max=30),
        ), restart=()),
        Section("Futures on the gamma pages", "", (
            Field("futures.gamma_symbols", "Futures the gamma pages show",
                  "A slash and one to three letters each. A typed futures "
                  "symbol that is not here is refused.", kind="symbols"),
        ), restart=(OPTIONS, WEBGUI)),
        Section("Indices", "Schwab names an index with a leading $. Screens "
                "show it without one; a plain name typed in a symbol box is "
                "sent as the index.", (
            Field("indices.schwab_indices", "Indices typed without the $",
                  "Each written with its $, as Schwab names it.",
                  kind="symbols"),
        ), restart=(OPTIONS, NEWS, WEBGUI)),
        Section("Net Prem groups", "The groups on the Net Premium & Flow "
                "board, in display order. Every symbol needs a chart colour.", (
            Field("netprem_groups.*.label", "Tab name", "", kind="text"),
            Field("netprem_groups.*.symbols", "", "", kind="symbols"),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Sector map — config/sectors.toml
# ─────────────────────────────────────────────────────────────────────────────
_SECTORS = ConfigFile(
    name="sectors.toml", title="Sector map", icon="category",
    summary="Which sector each symbol belongs to, for the paper book's sector cap "
            "(at most 5 positions and $1,500 of risk per sector).",
    restart=(OPTIONS,), editor="sectors",
    sections=(Section("Symbol → sector", "", (
        Field("sectors.*", "", "", kind="sector", choices=SECTORS),
    )),),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public Strategy Finder — config/finder_public.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per request by options_svc and the public site, through the mtime-cached
# loader, so a saved change applies to the next scan with no restart.
_FINDER_PUBLIC = ConfigFile(
    name="finder_public.toml", title="Public Strategy Finder", icon="travel_explore",
    summary="The Strategy Finder on the public site: the fixed filters every "
            "visitor's scan runs, how results are reused, and the daily limit.",
    restart=(),
    caution="Each public scan costs about six Schwab calls. The daily limit is "
            "the cap on that spend across every visitor.",
    sections=(
        Section("Filters", "The one filter set every public scan uses. Visitors "
                "cannot change these.", (
            Field("scan.dte_min", "Shortest expiration", "", kind="int",
                  unit="days", min=0, max=365, step=1),
            Field("scan.dte_max", "Longest expiration",
                  "Longer ranges make each scan slower, especially for symbols "
                  "with daily expirations.", kind="int",
                  unit="days", min=1, max=730, step=1),
            Field("scan.put_d_min", "Put short-leg delta, low", "", min=-1,
                  max=0, step=0.01),
            Field("scan.put_d_max", "Put short-leg delta, high", "", min=-1,
                  max=0, step=0.01),
            Field("scan.call_d_min", "Call short-leg delta, low", "", min=0,
                  max=1, step=0.01),
            Field("scan.call_d_max", "Call short-leg delta, high", "", min=0,
                  max=1, step=0.01),
            _pct("scan.min_cr_fraction", "Minimum credit",
                 "As a share of the spread width."),
        )),
        Section("Limits", "", (
            Field("limits.result_ttl_min", "Reuse a result for", "", kind="int",
                  unit="min", min=1, max=240, step=1),
            Field("limits.dedup_sec", "Ignore a repeat request for", "",
                  kind="int", unit="s", min=0, max=3600, step=5),
            Field("limits.negative_ttl_min", "Remember a symbol with no options for",
                  "Stops repeated requests for made-up tickers from using up the "
                  "daily limit.", kind="int", unit="min", min=1, max=1440, step=10),
            Field("limits.max_wait_sec", "Drop a request that waited", "",
                  kind="int", unit="s", min=10, max=3600, step=10),
            Field("limits.daily_budget", "Scans per day",
                  "Across all visitors together.", kind="int", min=1,
                  max=5000, step=10),
            Field("limits.result_keep_hours", "Keep a symbol's result for", "",
                  kind="int", unit="h", min=1, max=168, step=1),
        )),
        Section("Visitors", "", (
            Field("visitor.scans_per_hour", "Scans per visitor per hour",
                  "Counted by address in memory; no address is stored.",
                  kind="int", min=1, max=200, step=1),
        )),
        Section("Display", "", (
            Field("display.show_leg_quotes", "Show per-leg bid and ask",
                  "Off until Schwab's terms on republishing quotes are settled.",
                  kind="bool"),
            Field("display.rows_per_type", "Ideas kept per strategy type",
                  "The rest are counted as not shown.", kind="int", min=1,
                  max=25, step=1),
        )),
        Section("Morning warm-up", "Scanned once each morning so the page's "
                "default symbol has a fresh result. Each uses one scan of the "
                "daily limit.", (
            Field("warm.symbols", "Symbols", "", kind="symbols"),
        ), restart=(OPTIONS,)),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public Gamma page — config/gamma_public.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per request by options_svc and the public site through the mtime-cached
# loader, so a saved change applies with no restart.
_GAMMA_PUBLIC = ConfigFile(
    name="gamma_public.toml", title="Public Gamma page", icon="stacked_line_chart",
    summary="The Gamma page on the public site: how many visitor-picked symbols "
            "are kept live at once, and for how long.",
    restart=(),
    caution="Each live symbol adds one snapshot to the one-minute GEX update, "
            "which already runs past its minute a few times a day. It costs no "
            "Schwab call.",
    sections=(
        Section("Live symbols", "Beyond $SPX, SPY and QQQ, which are always live.", (
            Field("hot.cap", "Symbols live at once", "0 turns this off.",
                  kind="int", min=0, max=40, step=1),
            Field("hot.lease_min", "Keep a symbol live for",
                  "After the last visitor asked for it.", kind="int",
                  unit="min", min=1, max=240, step=1),
            Field("hot.keep_min", "Keep its data after that for", "",
                  kind="int", unit="min", min=1, max=1440, step=5),
        )),
        Section("Page", "", (
            Field("page.renew_min", "An open page renews its symbol every",
                  "Keep this shorter than the time a symbol stays live.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("limits.max_wait_sec", "Drop a request that waited", "",
                  kind="int", unit="s", min=10, max=3600, step=10),
        )),
        Section("Visitors", "", (
            Field("visitor.picks_per_hour", "Symbol changes per visitor per hour",
                  "Counted by address in memory; no address is stored.",
                  kind="int", min=1, max=500, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public Symbol reports — config/reports_public.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per request by trade_svc and the public site through the mtime-cached
# loader, so a saved change applies with no restart.
_REPORTS_PUBLIC = ConfigFile(
    name="reports_public.toml", title="Public Symbol reports", icon="article",
    summary="Deep Dive and AI Query on the public site's Symbol page: how long a "
            "report is reused, and how many visitors may ask for.",
    restart=(),
    caution="Each run costs about four Schwab calls. The daily limit is the cap "
            "on that spend across every visitor.",
    sections=(
        Section("Limits", "One run builds both reports for a symbol.", (
            Field("limits.daily_budget", "Runs a day, all visitors", "",
                  kind="int", min=1, max=5000, step=10),
            Field("limits.result_ttl_min", "Reuse a report for", "",
                  kind="int", unit="min", min=1, max=1440, step=5),
            Field("limits.negative_ttl_min", "Do not retry a failed symbol for",
                  "A symbol with no market data, or a run that failed.",
                  kind="int", unit="min", min=1, max=1440, step=5),
            Field("limits.max_wait_sec", "Drop a request that waited",
                  "Reports run one at a time and can take over a minute.",
                  kind="int", unit="s", min=10, max=900, step=10),
            Field("limits.result_keep_min", "Keep a report's address working for",
                  "", kind="int", unit="min", min=1, max=1440, step=10),
        )),
        Section("Visitors", "", (
            Field("visitor.reports_per_hour", "Report clicks per visitor per hour",
                  "Counted by address in memory; no address is stored.",
                  kind="int", min=1, max=500, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Dealer Positioning heatmap — config/gamma_heat.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per paint by the page through the mtime-cached loader, so a saved change
# applies with no restart.
_GAMMA_HEAT = ConfigFile(
    name="gamma_heat.toml", title="Dealer Positioning heatmap", icon="grid_on",
    summary="What the heatmap on Dealer Positioning marks on its strike axis, "
            "and how its locked colour scale is set.",
    restart=(),
    sections=(
        Section("Balanced strikes",
                "A strike holding large calls and large puts that nearly cancel. "
                "It looks empty when the heatmap shows Net, so it is marked.", (
            _pct("balanced.max_polarity", "Lean at most",
                 "Net as a share of calls plus puts. Lower marks fewer strikes.",
                 lo=0, hi=100, step=1),
            _pct("balanced.min_size_quantile", "Larger than this share of strikes",
                 "Only the largest strikes on screen are marked.",
                 lo=0, hi=100, step=5),
            Field("balanced.max_marks", "Markers at most", "0 turns them off.",
                  kind="int", min=0, max=10, step=1),
        )),
        Section("Locked colour scale",
                "The Locked scale keeps one colour meaning one amount all "
                "session. The options service sets it from the start of the "
                "session and reads these each minute, so no restart is needed. "
                "Changing one during a session moves that session's scale "
                "within a minute.", (
            Field("lock.minutes", "Set it from the first",
                  "Until these have passed the scale adapts to what is on screen.",
                  kind="int", unit="min", min=5, max=390, step=5),
            _pct("lock.quantile", "Take this rank of the cells",
                 "95 ignores the few largest cells, so they do not set the scale.",
                 lo=50, hi=100, step=1),
            Field("lock.headroom", "Multiply by",
                  "Room above the first minutes' largest cells.",
                  kind="float", min=1, max=5, step=0.1),
        )),
        Section("Change view",
                "The heat map's Show picker can draw how each strike has moved "
                "instead of its level.", (
            Field("show.change_window_min", "Change over",
                  "The shorter of the two Change views looks back this far. "
                  "The other one looks back to the open.",
                  kind="int", unit="min", min=5, max=240, step=5),
        )),
        Section("Strikes shown",
                "Read by the page and the options service each time they draw "
                "or publish, so no restart is needed.", (
            Field("window.n_side", "Each side of the price",
                  "On the bars and the heat map.",
                  kind="int", unit="strikes", min=4, max=60, step=1),
            Field("window.spot_side", "Each side of the price, measured from spot",
                  "For the From spot frame. The service keeps this many extra "
                  "strikes around the day's low and high, in every view, every "
                  "minute: 10 costs about an eighth more history on a wide "
                  "day, 20 about two fifths. 0 keeps none.",
                  kind="int", unit="strikes", min=0, max=60, step=1),
        )),
        Section("Contour lines",
                "The heat map's Contours switch draws lines of equal value "
                "over the cells. Read each time the page draws.", (
            Field("contours.steps", "Levels each side of zero",
                  "The top of the colour scale, then each level half the one "
                  "above. 3 draws the full scale, a half and a quarter.",
                  kind="int", min=1, max=5, step=1),
            Field("contours.min_columns", "Shortest line drawn",
                  "A line spanning fewer minutes than this is a speck and is "
                  "left out. 0 draws everything.",
                  kind="int", unit="min", min=0, max=60, step=1),
            Field("contours.max_points", "Most points drawn",
                  "For each of the two signs. Past it the shortest lines are "
                  "dropped, so a busy session cannot slow the page.",
                  kind="int", unit="points", min=500, max=40000, step=500),
        )),
        Section("Smoothing",
                "The heat map's Smooth picker averages each cell with its "
                "neighbours before it is coloured. These are the widths at "
                "Medium; Light is half of them and Strong twice.", (
            Field("smooth.minutes", "Along time",
                  "How many minutes either side a cell is mostly averaged "
                  "over. Higher is smoother and lags further behind the "
                  "newest readings.", kind="float", unit="min",
                  min=0, max=30, step=0.5),
            Field("smooth.strikes", "Across strikes",
                  "How many strikes either side. Keep it under about 1, or "
                  "two neighbouring walls merge into one. 0 leaves strikes "
                  "alone.", kind="float", unit="strikes", min=0, max=5, step=0.1),
        )),
        Section("Projected afternoon",
                "From the open the heat maps run to the close. Right of the "
                "\"now\" line the cells are projected with price, open interest "
                "and volatility held where they are, on all four views, and the "
                "contour lines carry on through them, dashed. The options service "
                "reads these each minute, so no restart is needed.", (
            Field("forward.enabled", "Show the projected afternoon",
                  "Off shows the collected minutes only.", kind="bool"),
            Field("forward.step_min", "Price it every",
                  "The page fills the minutes between. Smaller is finer and "
                  "costs the service more each minute.",
                  kind="int", unit="min", min=1, max=30, step=1),
        )),
        Section("Gravity well",
                "The Gamma view's Gravity well switch draws net gamma by strike "
                "as ground, with the price as a ball on it.", (
            Field("well.height", "Height",
                  "Root draws each strike at the square root of its net gamma, "
                  "so the one largest strike does not flatten the rest. Linear "
                  "draws it in proportion. A strike keeps its side of zero "
                  "either way.", kind="choice", choices=("root", "linear")),
        )),
        Section("Heatmap picture",
                "How the heatmap blends each cell into its neighbours.", (
            Field("plot.blend", "Blend",
                  "Fast stretches a picture of one dot per cell. Best works out "
                  "every screen dot, so colours are exact, but a thin dark seam "
                  "shows where the value crosses zero.",
                  kind="choice", choices=("fast", "best")),
        )),
        Section("Ridge plot",
                "The Ridge plot switch draws one by-strike profile every so "
                "many minutes, stacked front to back, the earliest on top.", (
            Field("ridge.every_min", "A profile every",
                  "The latest reading is always drawn as well. Reload the page "
                  "after changing this: it changes how many profiles the chart "
                  "holds.", kind="int", unit="min", min=5, max=120, step=5),
            Field("ridge.overlap", "Typical peak spans",
                  "In rows, for the middle profile of those drawn. Higher "
                  "overlaps the profiles more. A profile several times the "
                  "rest is drawn in proportion.", kind="float", unit="rows",
                  min=0.5, max=8, step=0.5),
            Field("ridge.height", "Height",
                  "Root draws the square root of each value's size, so the "
                  "largest strike does not flatten the rest. Linear draws it "
                  "in proportion.", kind="choice", choices=("root", "linear")),
        )),
        Section("Layout",
                "How the row is shared between the by-strike bars and the "
                "heat map on the four Greek views. The panels are created at "
                "this split, so the web app must restart.", (
            _pct("layout.heat_share", "Heat map width",
                 "Its share of the row; the bars take the rest. The 0-DTE "
                 "hedge-pressure panel under the heat map follows its width.",
                 lo=30, hi=90, step=5),
        ), restart=(WEBGUI,)),
        Section("Open Interest tab",
                "Open interest by strike and expiry, with put and call bars "
                "for one expiry. The page reads its settings each time it "
                "draws, the options service each time it builds the grid.", (
            Field("open_interest.span_pct", "Strikes within",
                  "Of the price, each side.",
                  kind="float", unit="%", min=1, max=30, step=0.5),
            Field("open_interest.max_rows", "Strike rows at most",
                  "A chain with more strikes inside the span is drawn in "
                  "wider steps, each row the sum of the strikes it holds.",
                  kind="int", unit="rows", min=12, max=120, step=4),
            _pct("open_interest.cap_quantile", "Colour scale tops out at",
                 "This rank of the cells on screen. 92 ignores the largest "
                 "few, so one very large strike does not wash out the rest.",
                 lo=50, hi=100, step=1),
            Field("open_interest.limited_symbols", "Symbols not shown whole",
                  "Every other symbol shows every expiration it has. These "
                  "have chains too large to ask for whole and show the "
                  "nearest few instead.", kind="symbols"),
            Field("open_interest.expiries", "Expiries for those symbols",
                  "Nearest first.",
                  kind="int", unit="expirations", min=5, max=40, step=1),
            Field("open_interest.refresh_min", "Wider chain fetched every",
                  "At most, per symbol. Open interest is published once a "
                  "day, so a short interval buys nothing.",
                  kind="int", unit="min", min=1, max=720, step=5),
            Field("open_interest.retry_min", "A failed fetch is retried after",
                  "Not on the page's next refresh: a request that keeps "
                  "failing would hold up the options service each time.",
                  kind="int", unit="min", min=1, max=120, step=1),
        )),
        Section("Load timings",
                "One line in the web app's log each time the page opens, a "
                "symbol is picked or a tab is clicked, saying how long each "
                "step took: building the page, reading the data, drawing the "
                "charts and the browser showing them. Applies to the next page "
                "opened.", (
            Field("timing.enabled", "Log load timings",
                  "Off logs nothing.", kind="bool"),
            Field("timing.browser_wait_sec", "Wait for the browser",
                  "How long to wait for the browser to say it has drawn. Past "
                  "it the line is logged without that figure: a hidden tab "
                  "draws nothing.",
                  kind="float", unit="s", min=0.5, max=10, step=0.5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Raw feed and catch-up — config/feed.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per call through the mtime-cached loader (shared/feed_config.py), so a
# saved change applies with no restart.
_FEED = ConfigFile(
    name="feed.toml", title="Raw feed and catch-up", icon="storage",
    summary="Whether each minute's option chains are kept on disk and checked: "
            "the first step towards catching up after a restart with no gap "
            "in the day's data.",
    restart=(),
    sections=(
        Section("Raw feed",
                "Off is how the app ran before the feed: nothing is kept. Tee "
                "keeps each minute and checks that working from the kept copy "
                "gives the same numbers, with no extra Schwab calls.", (
            Field("feed.mode", "Mode",
                  "Off, or tee (keep each minute and check it).",
                  kind="choice", choices=("off", "tee")),
            Field("feed.keep_sessions", "Sessions kept",
                  "About 1 GB each. They are never backed up.",
                  kind="int", min=1, max=30, step=1),
            Field("feed.zlib_level", "Compression",
                  "1 is fastest, 9 is smallest. Saving runs during collection "
                  "every minute, so a lower number delays collection less.",
                  kind="int", min=1, max=9, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Opening Scalp — config/scalp.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per call through the mtime-cached loader (shared/scalp_config.py), so a
# saved change applies with no restart. The call and bar-fetch TIMES are slots in
# sessions.toml, not here.
_SCALP = ConfigFile(
    name="scalp.toml", title="Opening Scalp", icon="bolt",
    summary="The same-day option scalp entered just after the first five minutes "
            "of the session: which symbols it covers, how the option is chosen "
            "and closed, and how the direction call and its study are scored.",
    restart=(),
    sections=(
        Section("Symbols",
                "The symbols the page calls and the bars that are kept for them "
                "and for what the call reads. An input named below that is "
                "missing from the bar list is added for you.", (
            Field("universe.symbols", "Symbols called", "", kind="symbols"),
            Field("bars.symbols", "Bars kept", "", kind="symbols"),
        )),
        Section("Sizes",
                "Per symbol, in dollars. A symbol not listed reads as 1.00.", (
            Field("strike_step.*", "Strike step",
                  "The gap between listed strikes. The scalp's strike is the "
                  "nearest multiple of this to the open.",
                  kind="float", unit="$", min=0.01, max=100, step=0.5),
            Field("width.*", "Spread width",
                  "The credit-spread width the exit rule compares with.",
                  kind="float", unit="$", min=0.01, max=100, step=0.5),
        )),
        Section("What the call reads",
                "Per symbol: the overnight futures, the sector funds that lead "
                "it, and the volatility index. A blank one is left out of the "
                "call, never counted as flat.", (
            Field("inputs.*.futures", "Futures",
                  "The overnight futures contract. Blank leaves it out.",
                  kind="text", blank_ok=True),
            Field("inputs.*.etfs", "Sector funds",
                  "Funds whose opening move votes on the direction.",
                  kind="symbols"),
            Field("inputs.*.vol", "Volatility index",
                  "The index whose overnight move votes against a rise. Blank "
                  "leaves it out.", kind="text", blank_ok=True),
        )),
        Section("The scalp",
                "How the long option is picked and when it is closed.", (
            Field("trade.otm_steps", "Strikes out of the money",
                  "How many strikes beyond the open the long option sits. 0 is "
                  "at the money.", kind="int", min=0, max=20, step=1),
            Field("trade.target_pct", "Profit target",
                  "Close when the option has gained this much of its entry price.",
                  kind="float", unit="%", min=1, max=1000, step=5),
            Field("trade.stop_pct", "Loss stop",
                  "Close when the option has lost this much of its entry price.",
                  kind="float", unit="%", min=1, max=100, step=5),
            Field("trade.time_stop_min", "Time stop",
                  "Close this long after entry whatever the price is.",
                  kind="int", unit="min", min=1, max=390, step=5),
            Field("trade.iv_scale", "Volatility multiplier",
                  "Multiplies the implied volatility the model prices with. 1 "
                  "uses the volatility as observed.",
                  kind="float", min=0.1, max=5, step=0.05),
            Field("trade.min_premium", "Smallest premium",
                  "An option cheaper than this per share is not tradeable and the "
                  "trade is skipped, not scored.",
                  kind="float", unit="$", min=0, max=50, step=0.01),
            Field("trade.chain_strikes", "Strikes saved",
                  "Strikes either side of the open kept when the morning's chain "
                  "is saved.", kind="int", min=1, max=100, step=1),
        )),
        Section("Direction",
                "How far a move has to be before the call counts it.", (
            Field("direction.dead_zone_pct", "Flat return band",
                  "A return smaller than this is flat, not up or down.",
                  kind="float", unit="%", min=0, max=5, step=0.01),
            Field("direction.dead_zone_frac", "Neutral band",
                  "A reading's place in its range (0 to 1) within this of the "
                  "middle is neutral.", kind="float", min=0, max=0.5, step=0.01),
            Field("direction.open_dead_zone_pct", "Flat opening band",
                  "The same flat band for the first five minutes' move.",
                  kind="float", unit="%", min=0, max=5, step=0.01),
            Field("direction.buckets", "Confidence cut points",
                  "Two shares of inputs agreeing with the call, low then high, "
                  "that split it into low, medium and high confidence.",
                  kind="pair", min=0.01, max=0.99, step=0.05),
        )),
        Section("Study and page", "", (
            Field("study.iv_scales", "Volatility multipliers tried",
                  "The study re-prices every trade at each of these, to show how "
                  "much the answer leans on the volatility assumption.",
                  kind="numbers", min=0.1, max=5),
            Field("study.min_samples", "Smallest sample",
                  "The fewest scored mornings a group needs before it can be "
                  "marked as an edge. It gates only that verdict: every group's "
                  "rate is still shown, with its count.",
                  kind="int", min=1, max=1000, step=1),
            Field("study.scorecard_days", "Scorecard window",
                  "Trading days the scorecard looks back over.",
                  kind="int", unit="days", min=1, max=250, step=1),
            Field("news.items", "Headlines per call",
                  "Headlines shown beside each morning call.",
                  kind="int", min=0, max=20, step=1),
            Field("context.report_url", "Reports link",
                  "The premarket and prior-close reports the page links to. "
                  "Shown beside the call, not part of its probability.",
                  kind="text"),
        )),
        Section("Intraday calls",
                "A new call every few minutes through the session, Central "
                "time. A slot is entered on the last 5-minute bar that has "
                "closed.", (
            Field("intraday.start", "First call",
                  "The first slot of the day: not before 08:45, and no slot may "
                  "fall at 08:36, the morning call's time.", kind="time"),
            Field("intraday.end", "Last call",
                  "The last slot of the day. It must be after the first, and the "
                  "last call's entry plus the time stop must not pass the 15:00 "
                  "close.", kind="time"),
            Field("intraday.interval_min", "Minutes between calls",
                  "The gap from one slot to the next.",
                  kind="int", unit="min", min=1, max=390, step=1),
            Field("intraday.grace_min", "Fire if late by at most",
                  "How many minutes late a slot may still fire.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("intraday.dead_zone_pct", "Flat intraday band",
                  "A move smaller than this is flat, not up or down.",
                  kind="float", unit="%", min=0, max=5, step=0.01),
            Field("intraday.breadth_agree", "Breadth agreement",
                  "The share of the ten largest stocks that must lean one way "
                  "for the breadth to count (0 to 1).",
                  kind="float", min=0.01, max=1, step=0.05),
            Field("intraday.vwap_max_missing", "Missing bars allowed for VWAP",
                  "The share of the session's 5-minute bars, from the open to the "
                  "entry bar, that may be missing before the side of VWAP is "
                  "left out (0 up to, not including, 1).",
                  kind="float", min=0, max=0.99, step=0.05),
            Field("intraday.min_brier_margin", "Edge margin over the base rate",
                  "How much lower than the base rate's a bucket's Brier score must "
                  "be, at every volatility multiplier, before an intraday call "
                  "counts as an edge. 0.005 is about a 7-point win-rate difference "
                  "near a 50% win rate (0 up to, not including, 0.25).",
                  kind="float", min=0, max=0.249, step=0.001),
        )),
        Section("Intraday blocks",
                "The three parts of the day the study keeps apart. Every slot "
                "belongs to one block and blocks may not overlap, or the "
                "defaults apply to all three.", (
            Field("intraday.blocks.morning.start", "Morning starts",
                  "The first slot in the morning block.", kind="time"),
            Field("intraday.blocks.morning.end", "Morning ends",
                  "The last slot in the morning block.", kind="time"),
            Field("intraday.blocks.midday.start", "Midday starts",
                  "The first slot in the midday block.", kind="time"),
            Field("intraday.blocks.midday.end", "Midday ends",
                  "The last slot in the midday block.", kind="time"),
            Field("intraday.blocks.afternoon.start", "Afternoon starts",
                  "The first slot in the afternoon block.", kind="time"),
            Field("intraday.blocks.afternoon.end", "Afternoon ends",
                  "The last slot in the afternoon block.", kind="time"),
        )),
        Section("Confirmation",
                "The check scored beside each intraday call. It never changes "
                "the call.", (
            Field("confirm.flow_window_min", "Flow look-back",
                  "Minutes of flow alerts read.",
                  kind="int", unit="min", min=1, max=390, step=5),
            Field("confirm.flow_margin", "Flow lead needed",
                  "How many more alerts one side needs than the other to lean.",
                  kind="float", min=0.5, max=100, step=0.5),
            Field("confirm.netprem_margin", "Net premium lead needed",
                  "The share of total net premium one side must lead by to "
                  "lean (0 to 1).", kind="float", min=0, max=1, step=0.01),
            Field("confirm.sides_majority", "Bought or sold majority needed",
                  "The share of an option alert's labelled volume that must be "
                  "bought (or sold) before the alert counts as bullish or "
                  "bearish. Above 0.5, up to 1.", kind="float", min=0.51,
                  max=1, step=0.01),
            Field("confirm.breadth_min_members", "Big names needed for breadth",
                  "How many of the ten biggest stocks must have a usable reading "
                  "before a breadth is read: a usable dealer wall for the dealer "
                  "read's breadth of room, and a move outside the flat band over "
                  "their last 15 minutes for the intraday price breadth.",
                  kind="int", min=1, max=50, step=1),
            Field("confirm.min_sources", "Sources needed for a word",
                  "How many of the four sources (flow, net premium, dealer "
                  "positioning, sentiment) must give a reading before they are "
                  "summed up as Confirms, Mixed or Contradicts. One source alone "
                  "is not a confirmation.", kind="int", min=1, max=4, step=1),
            Field("confirm.max_age_min", "Oldest reading used",
                  "A confirming reading older than this is treated as absent.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("confirm.cuts", "Mixed band",
                  "Contradicts at or below the low number, Confirms at or above "
                  "the high one, Mixed between. Low must be below zero and high "
                  "above it.", kind="pair", min=-1, max=1, step=0.01),
            Field("confirm.weights.flow", "Weight: flow",
                  "What flow counts for in the score. 0 leaves it out.",
                  kind="float", min=0, max=10, step=0.1),
            Field("confirm.weights.netprem", "Weight: net premium",
                  "What net premium counts for in the score.",
                  kind="float", min=0, max=10, step=0.1),
            Field("confirm.weights.dealer", "Weight: dealer positioning",
                  "What dealer positioning counts for in the score.",
                  kind="float", min=0, max=10, step=0.1),
            Field("confirm.weights.sentiment", "Weight: sentiment",
                  "What the sentiment read counts for in the score.",
                  kind="float", min=0, max=10, step=0.1),
        )),
        Section("Chance of target",
                "The fitted chance a call reaches its target: each factor is "
                "scaled, pushes the chance by a weight, and the weights are "
                "refitted weekly from the stored history. Until a factor has "
                "history its weight is the assumed one below.", (
            Field("prob.show", "Show the chance",
                  "Show the fitted chance beside each call.", kind="bool"),
            Field("prob.regime_factor", "Use the dealer gamma regime",
                  "Whether the 15-minute calls' chance reads negative or positive "
                  "dealer gamma, at midday and in the afternoon. Turning it on "
                  "takes effect at the next weekly refit; turning it off stops "
                  "its push once the service restarts.", kind="bool"),
            Field("prob.ema_period", "Moving average bars",
                  "Bars in the moving average whose slope is a factor.",
                  kind="int", min=2, max=200, step=1),
            Field("prob.slope_bars", "Slope bars",
                  "Bars the moving average's slope is measured over.",
                  kind="int", min=1, max=50, step=1),
            Field("prob.rsi_period", "RSI bars",
                  "Bars in the RSI factor.", kind="int", min=2, max=100, step=1),
            Field("prob.timeframes", "Bar sizes",
                  "Minutes per bar the slope and RSI factors are read on. Whole "
                  "multiples of 5, rising.", kind="numbers", unit="min",
                  min=5, max=390),
            Field("prob.lookback_sessions", "Warm-up sessions",
                  "Sessions of bars read before an entry to warm up the moving "
                  "average and RSI.", kind="int", min=1, max=60, step=1),
            Field("prob.cap", "Factor cap",
                  "The most one scaled factor may count, in scaled units, so one "
                  "extreme reading cannot dominate.",
                  kind="float", min=0.1, max=10, step=0.1),
            Field("prob.room_cap", "Room cap",
                  "The most the room to the nearest wall counts, as a multiple "
                  "of the target's points.",
                  kind="float", min=0.1, max=10, step=0.1),
            Field("prob.flow_cap", "Flow alert cap",
                  "The most flow alerts counted on one side.",
                  kind="int", min=1, max=50, step=1),
            Field("prob.assumed_share", "Learned share before a weight is trusted",
                  "A factor's weight is shown as assumed while less than this "
                  "share of it was learned from data (the rest is its starting "
                  "assumption). Between 0 and 1, not either end.",
                  kind="float", min=0.01, max=0.99, step=0.05),
        )),
        Section("Chance of target: assumed weights",
                "What each factor is assumed to push the chance by, before its "
                "own history has moved it. Starting guesses, not measurements: "
                "the weekly refit replaces them as history grows. 0 assumes no "
                "push.", (
            Field("prob.priors.slope_5", "Slope, 5-minute",
                  "Assumed push from the 5-minute moving average "
                  "sloping with the call.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.slope_15", "Slope, 15-minute",
                  "The same on 15-minute bars.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.slope_60", "Slope, 60-minute",
                  "The same on 60-minute bars.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.rsi_5", "RSI, 5-minute",
                  "Assumed push from the 5-minute RSI reading with the "
                  "call.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.rsi_15", "RSI, 15-minute",
                  "The same on 15-minute bars.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.rsi_60", "RSI, 60-minute",
                  "The same on 60-minute bars.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.room", "Room to the nearest wall",
                  "Assumed push from the room between the entry and the "
                  "nearest dealer wall in the call's direction.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.breadth_room", "Room across the big ten",
                  "Assumed push from the same room across the ten "
                  "biggest stocks.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.flip_side", "Side of the gamma flip",
                  "Assumed push from the price being on the call's side "
                  "of the gamma flip.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.netprem", "Net premium",
                  "Assumed push from net premium leaning with the call.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.flow", "Flow alerts",
                  "Assumed push from flow alerts leaning with the call.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.priors.sentiment", "Sentiment",
                  "Assumed push from the sentiment read agreeing with "
                  "the call.",
                  kind="float", min=-2, max=2, step=0.01),
            Field("prob.prior_sd.wide", "Prior spread: loose",
                  "How far a weight may move from its assumed value for the "
                  "factors with long history (price inputs, slopes, momentum, "
                  "time of day), so their history decides them (the spread of "
                  "the pull; smaller holds harder). Above 0.",
                  kind="float", min=0.01, max=10, step=0.05),
            Field("prob.prior_sd.tight", "Prior spread: firm",
                  "The same for the thin sources (dealer read, net premium, "
                  "flow, sentiment), held near their assumed value until their "
                  "history grows. Above 0.",
                  kind="float", min=0.01, max=10, step=0.01),
        )),
        Section("Chance of target: weekly refit",
                "The refit's honesty check, and which day it runs. The time of "
                "day is under the schedule, Opening Scalp weekly refit.", (
            Field("prob.refit_weekday", "Refit day",
                  "0 is Monday, 5 is Saturday, 6 is Sunday.",
                  kind="int", min=0, max=6, step=1),
            Field("prob.min_train_weeks", "Weeks before the check",
                  "Weeks of history the walk-forward check needs before it is "
                  "run.", kind="int", unit="weeks", min=1, max=104, step=1),
            Field("prob.min_brier_margin", "Margin over the usual rate",
                  "How far below the usual rate's Brier score a fit must land "
                  "for the \"beats the usual rate on unseen days\" line to read "
                  "yes. It decides only that line: the chance is shown either "
                  "way (0 up to, not including, 0.25).",
                  kind="float", min=0, max=0.249, step=0.001),
        )),
        Section("Gamma regime study",
                "The declared test of whether the dealer gamma regime changes how "
                "often the 15-minute calls' long options reach their target. "
                "Declared 2026-10-25: change a value only to declare a new "
                "study. Shown, not edited here: these were declared on "
                "2026-10-25.", (
            Field("regime.start_day", "First session counted",
                  "The first session of the test window. Earlier sessions are "
                  "never counted.", kind="date"),
            Field("regime.min_sessions", "Sessions before the study is read",
                  "Usable sessions the afternoon needs graded before the result "
                  "is read, once.",
                  kind="int", unit="sessions", min=1, max=1000, step=1),
            Field("regime.alpha", "Significance level",
                  "The p-value a block's one-sided permutation test must reach "
                  "(0 to 1, not either end).",
                  kind="float", min=0.001, max=0.5, step=0.001),
            Field("regime.min_effect_pp", "Smallest effect",
                  "The smallest gap between the negative and positive regimes' "
                  "win rates that counts as an effect.",
                  kind="float", unit="points", min=0, max=50, step=0.5),
            Field("regime.order", "Order the blocks are tested",
                  "Each of morning, midday and afternoon once. A block is "
                  "tested only if the one before it passed.", kind="phrases"),
            Field("regime.permutations", "Permutations",
                  "Random relabelings the permutation test draws.",
                  kind="int", min=100, max=100000, step=100),
            Field("regime.seed", "Random seed",
                  "Fixed, so a re-run gives the same p-value.",
                  kind="int", min=0, max=2147483647, step=1),
            Field("regime.min_sign_agreement", "Backfill agreement needed",
                  "The share of slots, backfilled against live, whose net-gamma "
                  "sign must agree before the study runs.",
                  kind="fraction", unit="%", min=1, max=100, step=1),
            Field("regime.agree_min_sessions", "Sessions the agreement covers",
                  "Test-window sessions that agreement check must cover.",
                  kind="int", unit="sessions", min=1, max=100, step=1),
        ), readonly=True),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public edge — config/edge.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by deploy/caddy/generate_caddyfile.py only. No service restart applies it:
# the Caddyfile has to be regenerated and Caddy reloaded, as root (see caution).
_EDGE = ConfigFile(
    name="edge.toml", title="Public edge limits", icon="speed",
    summary="How many pages one visitor may load on the public site per window, "
            "the largest sign-in request the edge passes on, and the visitor "
            "log.",
    restart=(),
    caution="The page-load limit needs a Caddy built with the rate-limit module. "
            "Saving here changes nothing until the Caddyfile is regenerated and "
            "Caddy reloaded, as root - see the runbook's Edge rate limit section.",
    sections=(
        Section("Sign-in request size", "", (
            Field("limits.login_body_kb", "Largest sign-in request",
                  "A real sign-in is a few hundred bytes. Larger requests to the "
                  "sign-in address are refused before they reach the app.",
                  kind="int", unit="KB", min=1, max=1024, step=1),
        )),
        Section("Page loads per visitor", "Counts pages only, not the images, "
                "scripts and live connection each page uses.", (
            Field("live_rate_limit.enabled", "Limit page loads", "", kind="bool"),
            Field("live_rate_limit.events", "Pages allowed", "", kind="int",
                  min=1, max=100000, step=1),
            Field("live_rate_limit.window_sec", "Per", "", kind="int", unit="s",
                  min=1, max=86400, step=10),
            Field("live_rate_limit.ipv6_prefix", "Group IPv6 visitors by",
                  "Prefix bits. One IPv6 visitor can use a whole /64, so smaller "
                  "numbers group more loosely.", kind="int", unit="bits", min=1,
                  max=128, step=1),
        )),
        Section("Visitor log", "Every request to neuralstrike.co and "
                "live.neuralstrike.co, with the visitor's IP address. The app's "
                "own address is never logged. Read it with tools/visitor_log.py.", (
            Field("access_log.enabled", "Keep a visitor log", "", kind="bool"),
            Field("access_log.dir", "Folder", "An absolute folder Caddy can "
                  "write to.", kind="text"),
            Field("access_log.keep_days", "Keep for", "A new file starts each "
                  "day; older files are deleted.", kind="int", unit="days",
                  min=1, max=3650, step=1),
            Field("access_log.roll_size_mb", "Start a second file past", "",
                  kind="int", unit="MB", min=1, max=10240, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Pattern research — config/pattern_lab.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by trade-analyzer/research/patterns/run.py at run time: nothing to restart.
_PATTERN_LAB = ConfigFile(
    name="pattern_lab.toml", title="Pattern research", icon="science",
    summary="The offline study of whether a chart pattern adds an edge over the "
            "trend and the market's condition. It places no trades.",
    restart=(),
    caution="These values are the test that was fixed before the first result. "
            "Changing one and running again counts as a new trial in the study's "
            "log.",
    sections=(
        Section("Price data", "The daily bars the study fetches once and keeps.", (
            Field("data.years", "Years of trades", "May not reach back into the "
                  "sealed years.", kind="int", unit="years",
                  min=1, max=15, step=1),
            Field("data.warmup_bars", "Warm-up before the first trade",
                  "Older bars kept only so the averages and the market label are "
                  "ready on the first day. They never produce a trade.",
                  kind="int", unit="bars", min=0, max=1500, step=10),
            Field("data.min_bars", "Shortest history kept",
                  "A stock with fewer daily bars is left out.",
                  kind="int", unit="bars", min=50, max=5000, step=10),
            Field("data.split_suspect_pct", "Suspected split at a one-day move of",
                  "A stock whose close jumps or falls by more than this in one day "
                  "is left out, in case the history is not adjusted for a split.",
                  unit="%", min=10, max=95, step=1),
            Field("data.index_symbol", "Index", "The market every trade is "
                  "compared with.", kind="text"),
        )),
        Section("Sealed years", "Older years kept aside. They are opened once for a "
                "pattern, and only after it passes on the recent years.", (
            Field("sealed.start", "First trade date", "", kind="date"),
            Field("sealed.end", "Last date", "", kind="date"),
        )),
        Section("Market condition", "The four labels: rising and quiet, rising and "
                "volatile, range, falling.", (
            Field("regime.fast_ma", "Short average", "", kind="int", unit="days",
                  min=5, max=400, step=5),
            Field("regime.slow_ma", "Long average", "", kind="int", unit="days",
                  min=5, max=400, step=5),
            Field("regime.slope_lookback", "Slope measured over",
                  "The short average is rising when it is above its value this many "
                  "days ago.", kind="int", unit="days", min=1, max=120, step=1),
            Field("regime.vol_window", "Volatility window", "", kind="int",
                  unit="days", min=5, max=120, step=1),
            Field("regime.vol_ref_window", "Volatility compared with the last", "",
                  kind="int", unit="days", min=60, max=1000, step=1),
            _pct("regime.vol_hi_q", "Volatile above this percentile", ""),
            Field("regime.breadth_ma", "Breadth average",
                  "Breadth is the share of stocks above this average.",
                  kind="int", unit="days", min=5, max=400, step=5),
            Field("regime.breadth_min", "Least breadth for a rising market", "",
                  unit="%", min=0, max=100, step=1),
            Field("regime.confirm_days", "Closes before a label changes", "",
                  kind="int", unit="closes", min=1, max=20, step=1),
            Field("regime.allowed_long", "Conditions a long trade is allowed in",
                  "Any of trend_up_quiet, trend_up_volatile, range, trend_down. Some "
                  "patterns, such as the double bottom, are traded in all of them.",
                  kind="phrases"),
            Field("short.allowed", "Conditions a short trade is allowed in",
                  "The same names. Used by the bearish half of a pattern that looks at "
                  "the market's condition.", kind="phrases"),
        )),
        Section("Stock trend", "", (
            Field("trend.fast_ma", "Short average", "", kind="int", unit="days",
                  min=5, max=400, step=5),
            Field("trend.slow_ma", "Long average", "", kind="int", unit="days",
                  min=5, max=400, step=5),
            Field("trend.atr_period", "Average true range period", "", kind="int",
                  unit="days", min=2, max=100, step=1),
            Field("trend.rs_min", "Least relative strength",
                  "The stock's three-month return less the index's must be above "
                  "this (0.05 is 5 points), or, for a pattern in a falling "
                  "stock, below minus this.", min=-1, max=1, step=0.01),
        )),
        Section("Entry and exits", "Entries fill at the next day's open.", (
            Field("entry.max_gap_atr", "Skip an open this far past the signal",
                  "In average true ranges: above it for a long, below it for a short.", min=0, max=20, step=0.1),
            Field("stop.mode", "Stop", "atr: a multiple of the average true range. "
                  "pattern: the level that proves the pattern wrong.",
                  kind="choice", choices=("atr", "pattern")),
            Field("stop.atr_mult", "Stop distance", "In average true ranges.",
                  min=0.1, max=20, step=0.1),
            Field("target.mode", "Target", "r_multiple: a multiple of the risk. "
                  "measured_move: the pattern's own height. Used by a pattern with no "
                  "hold of its own, such as a flag.",
                  kind="choice", choices=("r_multiple", "measured_move")),
            Field("target.r_mult", "Target distance", "In multiples of the risk.",
                  min=0.1, max=50, step=0.1),
            Field("flip.action", "When the market's condition changes",
                  "While a trade is open.", kind="choice",
                  choices=("hold", "tighten_stop", "exit")),
            Field("flip.tighten_atr", "Tightened stop distance",
                  "In average true ranges from the close.",
                  min=0.1, max=20, step=0.1),
        )),
        Section("Longest hold", "By the market's condition at entry. For a "
                "pattern with no hold of its own, such as a flag.", (
            Field("time_limit_bars.trend_up_quiet", "Rising and quiet", "",
                  kind="int", unit="bars", min=1, max=250, step=1),
            Field("time_limit_bars.trend_up_volatile", "Rising and volatile", "",
                  kind="int", unit="bars", min=1, max=250, step=1),
            Field("time_limit_bars.range", "Range", "",
                  kind="int", unit="bars", min=1, max=250, step=1),
            Field("time_limit_bars.trend_down", "Falling", "",
                  kind="int", unit="bars", min=1, max=250, step=1),
        )),
        Section("Size and costs", "The slippage figures are assumptions: the app "
                "has no measured stock slippage.", (
            Field("size.equity", "Account size", "Fixed: results do not compound.",
                  kind="money", unit="$", min=1000, max=100000000, step=1000),
            Field("size.risk_pct", "Risk per trade", "", unit="%",
                  min=0.01, max=100, step=0.05),
            Field("costs.commission_per_share", "Commission per share", "",
                  kind="money", unit="$", min=0, max=1, step=0.001),
            Field("costs.slippage_bps", "Slippage per side",
                  "In hundredths of a percent.", min=0, max=500, step=1),
            Field("costs.breakout_entry_slippage_bps", "Slippage on a breakout entry",
                  "In hundredths of a percent. For patterns entered on a break, such as "
                  "flags and triangles. The others pay the normal slippage.",
                  min=0, max=500, step=1),
        )),
        Section("Control and verdict", "Each real trade is compared with other "
                "stocks on the same date, in the same trend and with no recent "
                "pattern. Some patterns, such as the double bottom and the triangle, are "
                "compared with stocks that had the same event without the shape, and "
                "then a set may pick the trade itself.", (
            Field("control.draws", "Control sets drawn", "", kind="int",
                  min=1, max=10000, step=10),
            Field("control.seed", "Random seed", "The same seed gives the same "
                  "result.", kind="int", min=0, max=2147483647, step=1),
            Field("control.nearest", "Stocks to draw from", "The closest in "
                  "volatility on that date.", kind="int", min=1, max=1000, step=1),
            Field("control.min_matches", "Fewest stocks for a match", "A trade with "
                  "fewer is left out of the comparison.", kind="int", min=1,
                  max=1000, step=1),
            Field("chance.shuffles", "Shuffled counts in the report",
                  "Each stock's days are put in random order this many times, to show how "
                  "many signals luck alone makes.", kind="int", min=1, max=1000, step=1),
            Field("chance.lucky_pass_pct", "Share of tests luck alone passes",
                  "Measured on made-up markets with no edge. The report uses it to say how "
                  "many passes luck would have given by now.", unit="%", min=0, max=100,
                  step=0.5),
            Field("chance.support_splits", "Random splits for a supporting feature",
                  "A feature such as volume counts as support only when it separates the "
                  "trades better than most random splits do. No verdict reads it.",
                  kind="int", min=100, max=100000, step=100),
            Field("verdict.min_trades", "Fewest matched trades for a verdict", "",
                  kind="int", min=1, max=100000, step=10),
            Field("verdict.control_percentile", "Must beat this share of control "
                  "sets", "", unit="%", min=50, max=100, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Swing model refit — config/swing_model.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by trade-analyzer/fit_swing_model.py at fit time: nothing to restart.
_SWING_MODEL = ConfigFile(
    name="swing_model.toml", title="Swing model refit", icon="model_training",
    summary="The checks a hand-run research fit of the swing model must pass "
            "before its file is written. Nothing in the app reads that model "
            "since the Trade Analyzer was removed.",
    restart=(),
    sections=(
        Section("Write the fitted model only if", "A fit that fails either check "
                "is kept as a rejected copy, and the last accepted file stays "
                "as it was.", (
            Field("refit.min_coverage", "Share of symbols that loaded",
                  "Of the 78 symbols the model is fitted on. A symbol whose "
                  "history fails to load is dropped from the fit.",
                  kind="fraction", min=50, max=100, step=1),
            Field("refit.min_oos_ic", "Out-of-sample score above",
                  "How well the new fit ranked stocks on data it was not fitted "
                  "on (information coefficient). 0 means any real edge at all.",
                  kind="float", min=-0.1, max=0.2, step=0.005),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Listed-stocks re-rank — config/listed_stocks.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by tools/rank_listed_stocks.py at run time, and [display] by
# services/trade_svc/listed_stocks.py on every lookup: nothing to restart.
_LISTED_STOCKS = ConfigFile(
    name="listed_stocks.toml", title="Listed-stocks re-rank", icon="leaderboard",
    summary="How the weekly re-rank scores the listed-stocks classification "
            "file.",
    restart=(),
    sections=(
        Section("Industry leaders", "How many top-ranked stocks of a symbol's "
                "industry a classification lookup returns by default.", (
            Field("display.industry_top", "Stocks listed per industry",
                  "Read on each lookup: no restart.",
                  kind="int", min=1, max=20, step=1),
        )),
        Section("Popularity score", "Each stock's average dollar volume and its "
                "market cap are each turned into a percentile across the whole "
                "file, then blended.", (
            Field("blend.dollar_volume_weight", "Dollar volume's share of the score",
                  "Market cap gets the rest. 50% is an even blend; 100% ranks on "
                  "dollar volume alone.", kind="fraction", min=0, max=100, step=5),
            Field("inputs.market_cap", "Market cap comes from",
                  "schwab: Schwab's current figure, with the file's own column "
                  "where Schwab has none. file: the file's column first, which "
                  "never changes from week to week.",
                  kind="choice", choices=("schwab", "file")),
        )),
        Section("Schwab calls", "The run asks for every symbol in the file, in "
                "batches, through the proxy every service shares.", (
            Field("fetch.fundamentals_batch", "Symbols per volume and market cap call",
                  "", kind="int", min=1, max=300, step=1),
            Field("fetch.quotes_batch", "Symbols per price call", "", kind="int",
                  min=1, max=300, step=1),
            Field("fetch.pause_sec", "Wait between calls",
                  "The proxy allows 5 calls a second across everything; 2 seconds "
                  "uses a tenth of it.", kind="float", unit="s", min=0.2, max=30,
                  step=0.1),
        )),
        Section("Keep last week's ranks if", "", (
            Field("safety.min_coverage", "Schwab answered for fewer than",
                  "Of the file's symbols, on volume and on price. Below this the "
                  "run changes nothing and reports a failure.",
                  kind="fraction", min=50, max=100, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Commissions — config/commissions.toml
# ─────────────────────────────────────────────────────────────────────────────
_COMMISSIONS = ConfigFile(
    name="commissions.toml", title="Commissions", icon="payments",
    summary="Schwab's rates, folded into every P/L and ranking.",
    restart=(OPTIONS,),
    sections=(
        Section("Options", "Per contract, per leg, charged on open and on close.", (
            Field("options.equity", "Stock and ETF options", "", kind="money",
                  min=0, max=10, step=0.01),
            Field("options.index", "Index options", "", kind="money", min=0,
                  max=10, step=0.01),
            Field("options.index_exchange_fee", "Index exchange fee",
                  "Added per index contract.", kind="money", min=0, max=10,
                  step=0.01),
        )),
        Section("Futures", "Per contract, per side.", (
            Field("futures.standard", "Futures commission", "", kind="money",
                  min=0, max=20, step=0.01),
            Field("futures.exchange_fee", "Futures exchange fee", "", kind="money",
                  min=0, max=20, step=0.01),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public Calculator and Simulator — config/tools_public.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per request by options_svc and the public site, through the mtime-cached
# loader, so a saved change applies to the next request with no restart. The
# daily Schwab budget these requests spend is the shared one in
# rescue_public.toml's [budget].
_TOOLS_PUBLIC = ConfigFile(
    name="tools_public.toml", title="Public Calculator and Simulator",
    icon="calculate",
    summary="The Calculator and Simulator on the public site: how results are "
            "reused, how much is held in memory, and how much one visitor may "
            "ask for.",
    restart=(),
    caution="Loading a chain, a Simulator snapshot or a trade rating spends "
            "Schwab calls from the shared daily public budget (Public Rescue "
            "form → Budget). Pricing spends none.",
    sections=(
        Section("Reuse and waiting", "", (
            Field("limits.result_ttl_min", "Reuse a pricing result for", "",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("limits.rate_ttl_min", "Reuse a trade rating for", "",
                  kind="int", unit="min", min=1, max=240, step=1),
            Field("limits.dedup_sec", "Ignore a repeat request for", "",
                  kind="int", unit="s", min=0, max=3600, step=5),
            Field("limits.structure_runs", "Ratings of one trade per reuse window",
                  "The same strikes with different prices. Stops one trade being "
                  "rated again for every price typed.",
                  kind="int", min=1, max=50, step=1),
            Field("limits.max_wait_sec", "Drop a request that waited", "",
                  kind="int", unit="s", min=10, max=3600, step=10),
            Field("limits.result_keep_min", "Keep a result for", "",
                  kind="int", unit="min", min=1, max=1440, step=5),
            Field("limits.answer_keep_min", "Keep a request's answer for", "",
                  kind="int", unit="min", min=1, max=240, step=1),
        )),
        Section("Held in memory", "What the options service keeps between "
                "visitors' requests.", (
            Field("limits.snapshot_limit", "Simulator snapshots held",
                  "One per symbol, shared by every visitor on it.",
                  kind="int", min=1, max=64, step=1),
            Field("limits.snapshot_ttl_min", "Keep a Simulator snapshot for", "",
                  kind="int", unit="min", min=1, max=240, step=1),
            Field("limits.chain_hold_limit", "Quoted chains held",
                  "Used to rate trades and estimate volatility; never published "
                  "while quotes are off.",
                  kind="int", min=1, max=128, step=1),
        )),
        Section("Visitors", "Counted by address in memory; no address is stored.", (
            Field("visitor.tools_per_hour", "Loads and ratings per visitor per hour",
                  "", kind="int", min=1, max=1000, step=1),
            Field("visitor.math_per_hour", "Pricing requests per visitor per hour",
                  "The Calculator reprices on every edit, so this is generous.",
                  kind="int", min=1, max=10000, step=10),
            Field("visitor.handoff_keep_min",
                  "Keep a tab's Calculator position for",
                  "How long a browser tab keeps the position the Calculator "
                  "hands to the Simulator, after it last changed. Held in the "
                  "public site's memory only. Read when the public site "
                  "starts, so a change needs a restart of the public site "
                  "(webgui_live on the System Status page).",
                  kind="int", unit="min", min=1, max=1440, step=5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The website's own defaults — config/live_site.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read once when the website (webgui_live) starts and frozen with the rest of its
# settings, so a change needs that restart; no unit constant names it.
_LIVE_SITE = ConfigFile(
    name="live_site.toml", title="Website defaults", icon="public",
    summary="What the public website (live.neuralstrike.co) shows that a "
            "visitor cannot change. The app's own settings are separate.",
    restart=(),
    sections=(
        Section("Ticker", "The market-summary ticker along the bottom of every "
                "website screen. Read when the website starts, so a change "
                "needs a restart of the website (webgui_live on the System "
                "Status page).", (
            Field("ticker.show", "Show the ticker on the website",
                  "Off as shipped. The app's own ticker switch is under "
                  "Settings and is not changed by this.",
                  kind="bool"),
        )),
        Section("Dealer Positioning", "How the website's Dealer Positioning page "
                "opens. A visitor can change any of these for their own visit. "
                "The app's own page is not changed. Read when the website "
                "starts, so a change needs a restart of the website "
                "(webgui_live on the System Status page).", (
            Field("gamma.level_movement", "Level movement",
                  "Draw where the flip and the walls sat through the session.",
                  kind="bool"),
            Field("gamma.spot", "Spot", "How the price is drawn over the heatmap.",
                  kind="choice", choices=("line", "candle", "ohlc")),
            Field("gamma.gravity_well", "Gravity well",
                  "The panel under the charts, on Gamma only.", kind="bool"),
            Field("gamma.ridge_plot", "Ridge plot",
                  "The panel under the charts, on the four Greek views.",
                  kind="bool"),
            Field("gamma.value", "Value", "What a heatmap cell holds.",
                  kind="choice", choices=("net", "call", "put", "size")),
            Field("gamma.show", "Show", "The level, the change since the open, "
                  "or the change over the last few minutes (window).",
                  kind="choice", choices=("level", "open", "window")),
            Field("gamma.scale", "Scale", "What the colours are measured "
                  "against. Share is the share of each column.",
                  kind="choice", choices=("locked", "adaptive", "share")),
            Field("gamma.frame", "Frame", "Strikes, or distance from spot.",
                  kind="choice", choices=("strike", "spot")),
            Field("gamma.smooth", "Smooth", "How much each heatmap cell is "
                  "averaged with those around it.",
                  kind="choice", choices=("off", "light", "medium", "strong")),
            Field("gamma.contours", "Contours",
                  "Lines of equal value over the heatmap.", kind="bool"),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Public Rescue form — config/rescue_public.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per request by options_svc and the public site, through the mtime-cached
# loader, so a saved change applies to the next request with no restart.
_RESCUE_PUBLIC = ConfigFile(
    name="rescue_public.toml", title="Public Rescue form", icon="healing",
    summary="The Rescue form on the public site: how results are reused, the "
            "daily limits, and how much one visitor may ask for.",
    restart=(),
    caution="Each public rescue reprices the trade and fetches its roll "
            "candidates from Schwab. The daily public budget caps that spend "
            "across every visitor and every public tool.",
    sections=(
        Section("Limits", "", (
            Field("limits.result_ttl_min", "Reuse a rescue menu for",
                  "For the same trade. Short, because the menu reprices live.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("limits.ladder_ttl_min", "Reuse a symbol's strikes for", "",
                  kind="int", unit="min", min=1, max=480, step=5),
            Field("limits.dedup_sec", "Ignore a repeat request for", "",
                  kind="int", unit="s", min=0, max=3600, step=5),
            Field("limits.structure_runs", "Runs of one trade per reuse window",
                  "The same strikes and expiration with different prices. "
                  "Stops one trade being rerun for every price typed.",
                  kind="int", min=1, max=50, step=1),
            Field("limits.max_wait_sec", "Drop a request that waited", "",
                  kind="int", unit="s", min=10, max=3600, step=10),
            Field("limits.result_keep_min", "Keep a rescue menu for", "",
                  kind="int", unit="min", min=1, max=1440, step=5),
            Field("limits.ladder_keep_min", "Keep a symbol's strikes for", "",
                  kind="int", unit="min", min=1, max=1440, step=5),
            Field("limits.answer_keep_min", "Keep a request's answer for", "",
                  kind="int", unit="min", min=1, max=240, step=1),
        )),
        Section("Visitors", "Counted by address in memory; no address is stored.", (
            Field("visitor.computes_per_hour", "Rescues per visitor per hour", "",
                  kind="int", min=1, max=500, step=1),
            Field("visitor.ladders_per_hour", "Strike loads per visitor per hour",
                  "", kind="int", min=1, max=1000, step=1),
        )),
        Section("Budget", "One Schwab allowance behind every public tool, so "
                          "one daily budget shared by all of them.", (
            Field("budget.daily_budget", "Daily public budget",
                  "Requests that reach Schwab per trading day, across the Rescue "
                  "form, the Calculator and the Simulator and every visitor "
                  "together. A request refused for any other reason never counts.",
                  kind="int", min=1, max=20000, step=10),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# System (read-only) — ports + environments
# ─────────────────────────────────────────────────────────────────────────────
_READONLY_NOTE = ("Shown for reference. Changing a port or an environment profile "
                  "means regenerating the systemd units and restarting the whole "
                  "stack, so it is done in the file, not here.")
_PORTS = ConfigFile(name="ports.toml", title="Ports", icon="lan",
                    summary=_READONLY_NOTE, restart=(), sections=(),
                    editable=False, editor="readonly")
_ENVS = ConfigFile(name="environments.toml", title="Environments", icon="dns",
                   summary=_READONLY_NOTE, restart=(), sections=(),
                   editable=False, editor="readonly")

# ─────────────────────────────────────────────────────────────────────────────
# Paper books — config/paper.toml
# ─────────────────────────────────────────────────────────────────────────────
_PAPER = ConfigFile(
    name="paper.toml", title="Paper books", icon="account_balance_wallet",
    summary="The largest loss one trade, one symbol and one sector may carry in "
            "each of your two paper books.",
    restart=(OPTIONS,),
    caution="The Account's cap also decides which spread widths the scanner "
            "offers: a width whose one contract would lose more is never shown.",
    sections=(
        Section("Per-trade loss caps", "The most one trade may lose, in dollars.", (
            Field("risk.max_risk_per_trade", "Paper Account (automatic trades)",
                  "Also the budget the Market Scanner sizes spread widths against.",
                  kind="money", min=1, max=100000, step=50),
            Field("risk.ledger_max_risk_per_trade", "Paper Ledger (the Paper button)",
                  "0 = no per-trade limit (the symbol, sector and position caps "
                  "still apply). Above 0 it is also the budget the Strategy "
                  "Finder and Income Window size credit spreads against; at 0 "
                  "they size against the Paper Account's cap.",
                  kind="money", min=0, max=100000, step=50),
        )),
        Section("Symbol and sector loss caps",
                "The most all open trades in one symbol, or in one sector, may "
                "lose together, in dollars. A symbol cap below the per-trade cap "
                "refuses every trade bigger than it.", (
            Field("risk.max_risk_per_symbol", "Paper Account: one symbol",
                  "Summed max loss of the Account's open trades in one underlying.",
                  kind="money", min=1, max=100000, step=50),
            Field("risk.max_risk_per_sector", "Paper Account: one sector",
                  "Summed max loss in one sector. The index products ($SPX, SPY, "
                  "QQQ, $NDX, DIA, IWM) count as one sector.",
                  kind="money", min=1, max=100000, step=50),
            Field("risk.ledger_max_risk_per_symbol", "Paper Ledger: one symbol",
                  "Summed max loss of the Ledger's open trades in one underlying.",
                  kind="money", min=1, max=100000, step=50),
            Field("risk.ledger_max_risk_per_sector", "Paper Ledger: one sector",
                  "Summed max loss of the Ledger's open trades in one sector.",
                  kind="money", min=1, max=100000, step=50),
        )),
        Section("Marking positions", "", (
            Field("marks.chain_max_age_sec", "Oldest chain a mark may be priced from",
                  "Applies when the proxy answers from its own stored chains. "
                  "An entry or a close is always priced from a chain fetched at "
                  "that moment. Applies at once.",
                  kind="int", unit="seconds", min=0, max=300),
            Field("marks.zero_bid_max_ask", "Largest offer for a leg with no bid",
                  "A leg nobody is bidding for is still priced when its offer is "
                  "at or under this, in dollars a share: a nearly worthless "
                  "option, such as the long leg of a spread that has won. Above "
                  "it the quote is treated as broken and the position is not "
                  "priced that cycle. 0 never prices a leg with no bid. Applies "
                  "at once.",
                  kind="money", min=0, max=5, step=0.05, restart=()),
            Field("marks.floor_tolerance", "Leg under its floor: dollars allowed",
                  "A leg priced under what it must be worth (about its intrinsic "
                  "value) is a stale quote, and the position is not priced that "
                  "cycle rather than stopped on it. A price may sit this many "
                  "dollars a share under, or the percent below if that is more. "
                  "Applies at once.",
                  kind="float", unit="$ per share", min=0.0, max=5.0, step=0.01,
                  restart=()),
            Field("marks.floor_tolerance_pct", "Leg under its floor: percent allowed",
                  "The same allowance as a percent of the floor; the larger of "
                  "the two is used. Applies at once.",
                  kind="float", unit="%", min=0.0, max=50.0, step=0.5, restart=()),
        )),
        Section("Live Paper Ledger marks",
                "In the regular session the Ledger's open trades are priced from "
                "the option stream every few seconds, the way the Portfolio is.", (
            Field("live_marks.enabled", "Mark the Ledger live",
                  "Off: the page shows the hourly marks and the marks a Refresh "
                  "makes.", kind="bool"),
            Field("live_marks.exits", "Stops and targets fire on live marks",
                  "Your own trades only, with the same rules the hourly pass "
                  "uses. Off: live display only, exits stay hourly. The trade "
                  "ideas, the SPY condor and the shadow ideas keep their own "
                  "5-minute cycle either way. The rules were measured on "
                  "5-minute and hourly marks, so on live marks a trail or a "
                  "target fires sooner.", kind="bool"),
            Field("live_marks.interval_sec", "Seconds between live marks", "",
                  kind="int", unit="seconds", min=1, max=60, step=1),
            Field("live_marks.confirm_sec", "Seconds an exit must hold",
                  "A rule must keep saying close for this long before a live "
                  "exit fires, so one wide quote cannot close a trade.",
                  kind="int", unit="seconds", min=0, max=300, step=1),
            Field("live_marks.peak_write_sec", "Longest wait to store a new best",
                  "How often, at most, a new best mark is written for the profit "
                  "trail. It is always written at a close.",
                  kind="int", unit="seconds", min=5, max=3600, step=5),
        )),
        Section("Trade ideas in the Paper Ledger",
                "Every trade idea that is posted is also booked into the "
                "Paper Ledger, so it is measured like any other trade. A weekly "
                "review reads how they did.", (
            Field("idea_trades.enabled", "Book the posted ideas",
                  "Off stops new bookings. Ideas already booked are still "
                  "marked and settled.", kind="bool"),
            Field("idea_trades.sizing", "Contracts per idea from",
                  "live books the number of contracts the live order ticket "
                  "opens at: the most whose max loss is within the live orders' "
                  "default risk, and 1 when one contract risks more. fixed books "
                  "the number below.", kind="choice", choices=("live", "fixed")),
            Field("idea_trades.quantity", "Contracts per idea",
                  "How many contracts each booked idea trades when the size is "
                  "fixed.", kind="int", min=1, max=100, step=1),
            Field("idea_trades.mark_interval_min", "Minutes between marks",
                  "How often the open idea trades are priced.",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("idea_trades.debit_stop_frac", "Debit idea stop-out",
                  "A debit idea is closed when it has lost this fraction of what "
                  "it cost. 0.60 is a 60% loss of the debit paid.",
                  kind="float", min=0.05, max=1.0, step=0.05),
            Field("idea_trades.clean_mae_pct", "Largest drawdown of a clean win",
                  "The weekly review calls a winner clean when its worst "
                  "drawdown before the win stayed within this percent of the "
                  "risk.", kind="float", unit="%", min=1, max=100, step=1),
            Field("idea_trades.min_n", "Fewest ideas before a conclusion",
                  "The weekly review draws no conclusion from a group with "
                  "fewer booked ideas than this.",
                  kind="int", min=1, max=100, step=1),
            Field("idea_trades.review_model", "Weekly review model",
                  "The Claude model tier that writes the weekly judgment. Use a "
                  "tier name such as sonnet, not a version. Applies at the "
                  "next weekly run.", kind="text", restart=()),
        ), restart=(OPTIONS,)),
        Section("Shadow trade ideas in the Paper Ledger",
                "After every scan, a new candidate at the chosen grade, inside the "
                "limits below, is booked into the Paper Ledger tagged Shadow idea "
                "and followed like a posted idea. Nothing is posted anywhere: this "
                "measures whether posting on quality would beat the scheduled posts. "
                "It never takes the posted idea's trade, and the posted ideas "
                "count toward none of the limits.", (
            Field("idea_shadow.mode", "Shadow ideas",
                  "shadow books the picks; off books nothing. Shadow ideas already "
                  "open are still marked and settled.",
                  kind="choice", choices=("shadow", "off")),
            Field("idea_shadow.min_grade", "Lowest grade that qualifies",
                  "Strong, or Strong and Good.",
                  kind="choice", choices=("Strong", "Good")),
            Field("idea_shadow.min_vol_rank", "Lowest Vol Rank to sell premium",
                  "A trade that sells premium needs at least this Vol Rank. 0 "
                  "turns the check off.", kind="float", min=0, max=100, step=1),
            Field("idea_shadow.max_per_hour", "Most shadow picks in an hour",
                  "Shadow picks only, in any 60 minutes.",
                  kind="int", min=1, max=4, step=1),
            Field("idea_shadow.min_gap_min", "Fewest minutes between shadow picks",
                  "Since the last shadow pick.",
                  kind="int", unit="min", min=0, max=59, step=1),
            Field("idea_shadow.max_per_day", "Most shadow picks in a day",
                  "Shadow picks only; the posted ideas are not counted.",
                  kind="int", min=1, max=30, step=1),
            Field("idea_shadow.one_per_symbol", "One shadow pick per symbol a day",
                  "Off still never repeats the same trade.", kind="bool"),
        ), restart=(OPTIONS,)),
        Section("Trade ideas checked against the market",
                "Before a trade idea is picked, the market is read: regime, "
                "sentiment state, the broad market and its breadth, the "
                "opportunity board's trend, dealer positioning and flow alerts. "
                "A second, vetted picker drops the candidates the market "
                "contradicts and books its pick in the Paper Ledger (Vetted idea) "
                "when it differs; the hourly post is unchanged. Each rule has its "
                "own switch; the sector rule ships off and only records.", (
            Field("idea_context.mode", "Check ideas against the market",
                  "shadow checks and records; off checks nothing.",
                  kind="choice", choices=("shadow", "off")),
            Field("idea_context.rules.regime_opposes", "Regime opposes the trade",
                  "Veto a trade the market regime runs against.", kind="bool"),
            Field("idea_context.rules.state_leans_against",
                  "Sentiment state leans against",
                  "Veto a trade the sentiment state leans against.", kind="bool"),
            Field("idea_context.rules.stressed_no_short_premium",
                  "No short premium when stressed",
                  "Veto a trade that sells premium while the market is stressed.",
                  kind="bool"),
            Field("idea_context.rules.broad_market_opposes",
                  "Broad market opposes",
                  "Veto a trade when enough broad-market rows run against it.",
                  kind="bool"),
            Field("idea_context.rules.breadth_opposes", "Breadth opposes",
                  "Veto a trade that market breadth runs against.", kind="bool"),
            Field("idea_context.rules.sector_opposes", "Sector opposes",
                  "Veto a trade its sector runs against. Off records the sector "
                  "and vetoes nothing.", kind="bool"),
            Field("idea_context.rules.board_trend_opposes",
                  "Opportunity board trend opposes",
                  "Veto a trade the opportunity board's trend runs against.",
                  kind="bool"),
            Field("idea_context.rules.short_premium_below_flip",
                  "No short premium below the gamma flip",
                  "Veto a trade that sells premium below the dealers' gamma flip.",
                  kind="bool"),
            Field("idea_context.rules.flow_opposes", "Flow alerts oppose",
                  "Veto a trade that recent flow alerts run against.",
                  kind="bool"),
            Field("idea_context.broad_against_min", "Broad rows against to veto",
                  "How many broad-market rows must run against the trade.",
                  kind="int", min=1, max=7, step=1),
            Field("idea_context.broad_min_rows", "Fewest broad rows with a reading",
                  "Below this many readings the broad-market rule does not apply.",
                  kind="int", min=1, max=7, step=1),
            Field("idea_context.breadth_strong", "Strong breadth above",
                  "Prior session's share of NYSE volume in rising stocks; above this is strong.",
                  kind="float", min=0.5, max=1.0, step=0.01),
            Field("idea_context.breadth_weak", "Weak breadth below",
                  "Prior session's share of NYSE volume in rising stocks; below this is weak.",
                  kind="float", min=0.0, max=0.5, step=0.01),
            Field("idea_context.flow_window_min", "Flow look-back",
                  "How far back flow alerts are read.",
                  kind="int", unit="min", min=5, max=390, step=5),
            Field("idea_context.flow_veto_min", "Opposing flow alerts to veto",
                  "How many opposing flow alerts veto the trade.",
                  kind="int", min=1, max=10, step=1),
            Field("idea_context.flow_side_share", "Share of volume that is a side",
                  "A contract's volume bought or sold above this share counts as "
                  "that side.", kind="float", min=0.5, max=1.0, step=0.05),
            Field("idea_context.momentum_low", "Weak momentum below",
                  "Momentum score under this is weak.",
                  kind="float", min=0, max=50, step=1),
            Field("idea_context.momentum_high", "Strong momentum above",
                  "Momentum score over this is strong.",
                  kind="float", min=50, max=100, step=1),
        ), restart=(OPTIONS,)),
        Section("Daily SPY condor in the Paper Ledger",
                "One 0-DTE iron condor booked into the Paper Ledger every trading "
                "morning, past every risk cap, and measured there. Its stop is "
                "checked with the trade ideas' marks; otherwise it is settled at "
                "the close.", (
            Field("daily_condor.enabled", "Book the daily condor",
                  "Off stops new bookings. A condor already open is still marked "
                  "and settled.", kind="bool"),
            Field("daily_condor.symbol", "Underlying",
                  "Its same-day expiry is traded.", kind="text"),
            Field("daily_condor.short_delta", "Short-leg delta",
                  "Each short leg is the strike whose delta is nearest this.",
                  kind="float", min=0.01, max=0.49, step=0.01),
            Field("daily_condor.width", "Wing width",
                  "Dollars between each short strike and its long wing.",
                  kind="money", min=0.5, max=100, step=0.5),
            Field("daily_condor.stop_mult", "Stop at a loss of",
                  "Closed when the loss reaches this multiple of the credit. 2.0 "
                  "with $1.00 taken in closes when buying it back costs $3.00.",
                  kind="float", unit="x credit", min=0.1, max=20, step=0.1),
            Field("daily_condor.sizing", "Condors per day from",
                  "live books the number of condors the live order ticket opens "
                  "at: the most whose max loss is within the live orders' default "
                  "risk, and 1 when one condor risks more. fixed books the number "
                  "below.", kind="choice", choices=("live", "fixed")),
            Field("daily_condor.quantity", "Condors per day",
                  "How many condors are booked each morning when the size is "
                  "fixed.", kind="int", min=1, max=100, step=1),
            Field("daily_condor.max_delta_miss", "Largest delta miss",
                  "How far a short leg's delta may sit from the target. Past it "
                  "the day is skipped, so a chain with broken deltas near the "
                  "money is never booked as a different trade.",
                  kind="float", min=0.01, max=0.49, step=0.01),
        ), restart=(OPTIONS,)),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Momentum / Bull-Bear Map — config/momentum.toml
# ─────────────────────────────────────────────────────────────────────────────
_MOMENTUM = ConfigFile(
    name="momentum.toml", title="Momentum & Bull / Bear Map", icon="account_tree",
    summary="How GICS sub-industries are scored, and how the Bull / Bear Map "
            "fetches its live day moves.",
    restart=(SENTIMENT,),
    sections=(
        Section("Sub-industry baskets",
                "A GICS sub-industry has no ETF, so it is scored as an equal-weight "
                "basket of its listed stocks.", (
            Field("subindustry.min_members", "Fewest stocks in a basket",
                  "Below this many usable stocks the sub-industry is left out and "
                  "its stocks are scored on their own. At 1, a basket can be one "
                  "stock under another name.",
                  kind="int", min=1, max=5, step=1),
        )),
        Section("Live quotes", "The Bull / Bear Map's day-move column.", (
            Field("bullbear.quote_batch", "Symbols per quote request",
                  "The map asks Schwab for every symbol's day move in batches of "
                  "this size. 375 is the largest batch measured to come back in "
                  "one call.",
                  kind="int", min=50, max=500, step=25),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Sentiment composite input checks — config/sentiment.toml
# ─────────────────────────────────────────────────────────────────────────────
_SENTIMENT = ConfigFile(
    name="sentiment.toml", title="Sentiment inputs", icon="speed",
    summary="When the live sentiment score leaves out an input that is not "
            "live yet. Changes apply at the next refresh.",
    restart=(),
    sections=(
        Section("Breadth", "The advancing and declining NYSE issue counts, and "
                "the new highs and lows.", (
            Field("breadth.min_issues", "Fewest issues counted",
                  "Below this many issues counted as advancing plus declining, "
                  "the counters are not running yet and breadth is left out. "
                  "Before the open Schwab reads 4 and 0, which scored as the "
                  "strongest breadth possible. A live session counts about "
                  "3,000.",
                  kind="int", min=1, max=3000, step=50),
            Field("breadth.highs_lows_window", "New highs / lows window",
                  "Which of the Macro Board's new highs / lows counts breadth "
                  "reads (US stocks at $5 and up, from the market service; "
                  "Schwab has none). 52 weeks is what the NYSE counts measured. "
                  "Only today's counts are used, so before the open they are "
                  "left out.",
                  kind="choice", choices=("52w", "13w", "4w")),
        )),
        Section("Volatility", "VIX1D and VIX9D are read against VIX.", (
            Field("vix.max_skew_min", "Oldest VIX1D or VIX9D beside VIX",
                  "A VIX1D or VIX9D price this many minutes older than VIX's is "
                  "left out. Outside regular hours VIX keeps trading while the "
                  "other two stop at 15:15 CT, so the pair compared two "
                  "different days.",
                  kind="int", unit="min", min=1, max=1440, step=5),
        )),
        Section("Momentum", "The Momentum tile on the Sentiment page: how far "
                "the 0 to 10 score has moved against its close three sessions "
                "ago.", (
            Field("momentum.flat", "Flat within",
                  "A move smaller than this, either way, reads Flat.",
                  kind="float", min=0.05, max=5.0, step=0.05),
            Field("momentum.fast", "Fast from",
                  "A move this large or larger reads Rising Fast or Falling "
                  "Fast. Must be above the flat value, or both go back to the "
                  "shipped pair.",
                  kind="float", min=0.1, max=10.0, step=0.1),
        )),
        Section("After the close", "What the Sentiment page shows once the "
                "session is over.", (
            Field("after_close.hold", "Keep the closing reading",
                  "On: from the close (the early close on a half day) until "
                  "3:00 Central on the next trading day, the sentiment "
                  "score and the trend stay at the session's last reading. "
                  "Off: both are scored around the clock on after-hours "
                  "quotes.", kind="bool"),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Market news — config/news.toml
# ─────────────────────────────────────────────────────────────────────────────
def _pts(key, label, help=""):
    """A points value in the impact score: whole points, either sign."""
    return Field(key, label, help, kind="int", unit="pts", min=-10, max=10, step=1)


# Mirrors shared.news_config.TRANSFORMS / SCHEDULES (pinned equal by
# tests/test_config_schema.py; this module stays import-free).
INDICATOR_TRANSFORMS = ("pct_mom", "change_k", "level_pct", "level_k", "pct_saar")
INDICATOR_SCHEDULES = ("bls", "bea", "fred")

# How the calendar's sources read on screen (``calendar.sources.<name>``).
CALENDAR_SOURCE_NAMES = {
    "fed": "Federal Reserve calendar", "bls": "BLS", "bea": "BEA",
    "fred_calendar": "FRED release calendar", "fred_api": "FRED API",
    "fredgraph": "FRED graph download", "nasdaq_ipo": "Nasdaq IPOs",
}

_NEWS_IMPACT_SECTIONS = (
    Section("Impact", "Every headline gets a High, Med or Low rank from points: "
            "keywords, the feed, insider-buy size and filing type add up to a "
            "score, and these cut it into the three ranks.", (
        Field("impact.high_at", "High at", "A score at or above this is High.",
              kind="int", unit="pts", min=1, max=30, step=1),
        Field("impact.med_at", "Med at", "A score at or above this (and below High) "
              "is Med; anything lower is Low.", kind="int", unit="pts", min=0,
              max=30, step=1),
        Field("impact.stale_after_h", "High fades after",
              "A High item older than this shows as Med.", kind="int", unit="h",
              min=1, max=168, step=1),
        _pts("impact.multi_source", "Carried by two or more feeds",
             "Added when more than one feed ran the same story."),
        _pts("impact.watchlist", "About a followed ticker",
             "Added when the item is tagged with a ticker you follow."),
        Field("impact.match_teaser", "Match keywords in the summary too",
              "Off matches the headline only, which is less noisy.", kind="bool"),
    )),
    Section("Impact keywords", "Tiers of words and phrases. A tier adds its "
            "points once, however many of its words a headline contains. "
            "Matching ignores case.", (
        _pts("impact.keywords.*.points", "Points",
             "Added when any word of this tier matches."),
        Field("impact.keywords.*.words", "Words",
              "Type a word or phrase and press Enter; each chip is matched as a "
              "whole phrase.", kind="phrases"),
    )),
    Section("Impact by feed", "Points added for the feed an item came from. A "
            "story on several feeds takes the highest; a feed not listed adds "
            "nothing.", (
        _pts("impact.source_points.*", ""),
    )),
    Section("Impact: insider buys", "Points for an SEC Form 4 open-market buy, by "
            "the total dollars bought.", (
        Field("impact.form4.small_usd", "Small buy from", "", kind="money",
              min=0, max=1e10, step=50000),
        _pts("impact.form4.small", "Small buy points"),
        Field("impact.form4.large_usd", "Large buy from", "", kind="money",
              min=0, max=1e10, step=100000),
        _pts("impact.form4.large", "Large buy points"),
        Field("impact.form4.huge_usd", "Very large buy from", "", kind="money",
              min=0, max=1e11, step=1000000),
        _pts("impact.form4.huge", "Very large buy points"),
        _pts("impact.form4.officer", "Bought by an officer or director",
             "Added on top of the size points."),
    )),
    Section("Impact: SEC filings", "Points for an offering filing, by its exact "
            "form type.", (
        _pts("impact.filings.untracked", "On a ticker you do not follow",
             "Usually a micro-cap; a negative value pushes these down."),
        _pts("impact.filings.*", ""),
    )),
)

_NEWS_CALENDAR_SECTIONS = (
    Section("Calendar", "The economic calendar: Fed events, data release dates "
            "and the latest values, IPOs and dividends.", (
        Field("calendar.enabled", "Calendar on", "Off stops every calendar fetch.",
              kind="bool"),
        Field("calendar.refresh_min", "Refresh schedules every",
              "Release schedules, Fed events and dividends. A source may set its "
              "own.", kind="int", unit="min", min=5, max=1440, step=5),
        Field("calendar.values_refresh_min", "Refresh values every",
              "Latest indicator values, outside a release watch.", kind="int",
              unit="min", min=15, max=1440, step=15),
        Field("calendar.release_poll_min", "During a release, check every",
              "How often a just-due release is checked for its new value.",
              kind="int", unit="min", min=1, max=30, step=1),
        Field("calendar.release_watch_min", "Watch a release for",
              "How long after its scheduled time a release keeps being checked.",
              kind="int", unit="min", min=5, max=480, step=5),
        Field("calendar.actual_fresh_h", "Mark a new value as released for",
              "", kind="int", unit="h", min=1, max=168, step=1),
    )),
    Section("Calendar sources", "Where each part of the calendar comes from.", (
        Field("calendar.sources.*.enabled", "Enabled", "", kind="bool"),
        Field("calendar.sources.*.url", "Address",
              "Words in {braces} are filled in by the collector.", kind="text"),
        Field("calendar.sources.*.user_agent", "User-Agent",
              "Empty sends the feed User-Agent. BLS refuses a browser one; "
              "Nasdaq requires it.", kind="text", optional=True, blank_ok=True),
        Field("calendar.sources.*.refresh_min", "Refresh every",
              "Unset uses the calendar's own refresh.", kind="int", unit="min",
              min=5, max=1440, step=5, optional=True),
        Field("calendar.sources.*.accept", "Accept header",
              "The response type the source is asked for.", kind="text",
              optional=True),
    )),
    Section("Fed events", "From the Federal Reserve's own calendar.", (
        Field("calendar.fed.types", "Event types shown",
              "Fed calendar types, e.g. FOMC, Beige, Speeches, Testimony.",
              kind="phrases"),
        Field("calendar.fed.horizon_days", "Look ahead",
              "An FOMC meeting can be six weeks out.", kind="int", unit="days",
              min=1, max=180, step=1),
        Field("calendar.fed.speech_horizon_days", "Look ahead for speeches",
              "Board speeches are frequent, so they get a shorter window.",
              kind="int", unit="days", min=1, max=90, step=1),
    )),
    Section("Other releases", "", (
        Field("calendar.events.extra_releases", "Extra releases shown",
              "Release names, as the BLS or BEA schedule spells them, shown as "
              "dated events without a value tile.", kind="phrases"),
        Field("calendar.events.high_impact", "Highlight events whose title contains",
              "An event whose title contains one of these, in any case, is drawn "
              "highlighted on the calendar. The Fed calendar names an FOMC meeting "
              "\"FOMC statement\" and its press conference \"Press conference\"; "
              "\"- Chair\" matches the Chair's own speeches and testimony and never "
              "a Vice Chair's. Leave it empty to highlight no event.",
              kind="phrases"),
    )),
    Section("IPOs", "From Nasdaq's IPO calendar.", (
        Field("calendar.ipo.min_offer_usd", "Smallest deal shown",
              "About half of the rows are SPACs and tiny deals.", kind="money",
              min=0, max=1e11, step=10000000),
        Field("calendar.ipo.lookback_days", "Keep priced deals for", "",
              kind="int", unit="days", min=0, max=60, step=1),
    )),
    Section("Dividends", "Collected by the trade service for the followed "
            "tickers.", (
        Field("calendar.dividends.enabled", "Dividends on", "", kind="bool"),
        Field("calendar.dividends.refresh_at", "Refresh at",
              "Central time, trading days.", kind="time"),
        Field("calendar.dividends.horizon_days", "Look ahead", "", kind="int",
              unit="days", min=1, max=120, step=1),
        Field("calendar.dividends.lookback_days", "Keep past dates for", "",
              kind="int", unit="days", min=0, max=30, step=1),
        Field("calendar.dividends.retry_min", "Retry a failed pull after",
              "How long the trade service waits before trying a failed dividend "
              "pull again.", kind="int", unit="min", min=1, max=1440, step=1,
              restart=(TRADE,)),
    ), restart=(TRADE, NEWS)),
    Section("Earnings calendar", "The dates every earnings check in the app "
            "reads. One request a day for the whole market, made by the trade "
            "service.", (
        Field("calendar.earnings.enabled", "Earnings dates on", "", kind="bool"),
        Field("calendar.earnings.refresh_at", "Refresh at",
              "Central time, trading days.", kind="time"),
        Field("calendar.earnings.retry_min", "Retry a failed pull after",
              "The free tier allows 25 requests a day.",
              kind="int", unit="min", min=1, max=1440, step=1),
    ), restart=(TRADE,)),
    Section("Economic indicators", "One entry per indicator, in tile order. "
            "Indicators sharing a tile name are shown together.", (
        Field("calendar.indicators.*.enabled", "Enabled", "", kind="bool"),
        Field("calendar.indicators.*.label", "Name", "", kind="text"),
        Field("calendar.indicators.*.series", "FRED series",
              "The FRED series id the value is read from.", kind="text"),
        Field("calendar.indicators.*.transform", "Shown as",
              "pct_mom: % change on the month · change_k: change in thousands · "
              "level_pct: the level, as a percent · level_k: the level in "
              "thousands · pct_saar: annualised % rate.", kind="choice",
              choices=INDICATOR_TRANSFORMS),
        Field("calendar.indicators.*.schedule", "Release dates from",
              "bls or bea: matched by release name · fred: by release number.",
              kind="choice", choices=INDICATOR_SCHEDULES),
        Field("calendar.indicators.*.match", "Release name contains",
              "For bls and bea schedules. Surrounding spaces are trimmed, and it "
              "is a prefix match on the release name: \"GDP (\" picks only the "
              "releases starting with that, where \"GDP\" also picks \"GDP by "
              "Industry\".", kind="text", optional=True),
        Field("calendar.indicators.*.release_id", "FRED release number",
              "For the fred schedule.", kind="int", min=1, max=100000, step=1,
              optional=True),
        Field("calendar.indicators.*.time_ct", "Release time",
              "Central time; used only when the date source gives no time.",
              kind="time", optional=True),
        Field("calendar.indicators.*.tile", "Tile", "", kind="text"),
        Field("calendar.indicators.*.high", "High impact",
              "On draws this indicator's tile highlighted on the calendar. Off for "
              "a routine release.", kind="bool", optional=True),
    )),
)

_NEWS = ConfigFile(
    name="news.toml", title="Market news", icon="newspaper",
    summary="Which public feeds the news collector reads, how often, and which "
            "of them the public site may show.",
    restart=(NEWS,),
    caution="Every feed is a public RSS, Google News or SEC feed. A feed marked "
            "not public stays in the app and never reaches live.neuralstrike.co. "
            "The feed list itself is read-only here: add or change a feed in "
            "config/news.toml. The FRED API key is read from FRED_API_KEY in the "
            "stack .env and is never stored here.",
    sections=(
        Section("Polling", "How often every feed is read. Faster costs nothing "
                "in API budget but is discourteous to the publishers.", (
            Field("collector.rth_poll_min", "During market hours",
                  "Minutes between polls, 08:30–15:00 CT. The service never polls "
                  "faster than once a minute.", kind="int", unit="min",
                  min=1, max=60, step=1),
            Field("collector.eth_poll_min", "During extended hours",
                  "Minutes between polls in the early and late sessions, 06:30–08:25 "
                  "and 15:00–15:15 CT.", kind="int", unit="min", min=1, max=120, step=1),
            Field("collector.offhours_poll_min", "Outside market hours",
                  "Minutes between polls on a trading day outside every session.",
                  kind="int", unit="min", min=1, max=240, step=1),
            Field("collector.weekend_poll_min", "Weekends and holidays",
                  "Minutes between polls on Saturday, Sunday and market holidays.",
                  kind="int", unit="min", min=5, max=720, step=5),
            Field("collector.keep_days", "Keep items for",
                  "Older rows are pruned from the store.", kind="int", unit="days",
                  min=1, max=90, step=1),
            Field("collector.view_items", "Rows published",
                  "The newest rows the page, the Desk and the Symbol page read.",
                  kind="int", min=50, max=1000, step=50),
            Field("collector.sec_view_items", "SEC rows published",
                  "The newest SEC filings and insider buys the SEC panel reads.",
                  kind="int", min=10, max=1000, step=10),
            Field("collector.request_timeout_s", "Request timeout",
                  "How long one feed may take to answer before it is skipped "
                  "until the next poll.", kind="int", unit="s", min=5, max=120, step=5),
            Field("collector.sec_user_agent", "SEC User-Agent",
                  "The SEC requires a contact address in every request.", kind="text"),
            Field("collector.feed_user_agent", "Feed User-Agent",
                  "Sent to every feed that is not the SEC. Keep the leading "
                  "Mozilla/5.0: Yahoo answers a missing-page error to a client "
                  "without it.", kind="text"),
            Field("collector.max_body_bytes", "Largest response read",
                  "A feed answering more than this is skipped until the next poll "
                  "instead of being read into memory.", kind="int", unit="bytes",
                  min=100000, max=50000000, step=100000),
        )),
        Section("Tickers", "The per-ticker feeds and the watchlist filter use the "
                "gamma collection list (Symbols & watchlists) plus these.", (
            Field("tickers.extras", "Extra tickers",
                  "Followed by the news feeds but not scanned for trades.",
                  kind="symbols"),
        )),
        Section("Trending", "", (
            Field("trending.window_h", "Trending window",
                  "The Trending chips count ticker mentions in this window.",
                  kind="int", unit="h", min=1, max=48, step=1),
        )),
        Section("Desk", "", (
            Field("desk.headlines", "Headlines on the Desk",
                  "How many of the newest stories the Desk's Headlines panel "
                  "shows. Nine matches the Flow alerts panel beside it.",
                  kind="int", min=1, max=30, step=1),
            Field("desk.board_rows", "Opportunity Board rows on the Desk",
                  "How many of the hottest names the Desk's Opportunity Board "
                  "shows. Nine fills the panel beside six Dealer Positioning "
                  "rows; six fits four.",
                  kind="int", min=1, max=30, step=1),
            Field("desk.dealer_symbols", "Dealer Positioning rows on the Desk",
                  "The symbols the Dealer Positioning panel lists, in order. "
                  "/ES and /NQ appear only while the futures are switched on.",
                  kind="symbols"),
        ), restart=(WEBGUI,)),
        Section("Duplicates", "Two different feeds with one headline within a "
                "day are always shown as one story.", (
            Field("dedupe.same_feed_merge_h", "One feed's repeated headline",
                  "When ONE feed publishes the same headline twice within this "
                  "many hours, it is shown once. Longer apart, both are kept, so a "
                  "daily column with a fixed title is not folded into yesterday's. "
                  "SEC filing feeds are never folded this way: their headlines "
                  "follow a template, so two different filings can share one. "
                  "0 turns this off.", kind="int", unit="h", min=0, max=24, step=1),
        )),
        *_NEWS_IMPACT_SECTIONS,
        *_NEWS_CALENDAR_SECTIONS,
        Section("Feed switches", "One pair per feed, named by the feed. A switch "
                "is a table entry, so changing one leaves every other feed alone.", (
            Field("feed_flags.*.enabled", "Enabled",
                  "Off stops polling this feed; its items age out of the store.",
                  kind="bool"),
            Field("feed_flags.*.public", "Show on the public site",
                  "Off keeps this feed's headlines in the app only.", kind="bool"),
        )),
        Section("Feeds", "One entry per source, in display order. Read-only here: "
                "a list in config/local would replace the whole shipped list, so "
                "feeds are added and changed in config/news.toml.", (
            Field("feeds.*.name", "Name", "", kind="text"),
            Field("feeds.*.kind", "Kind", "rss · yahoo_ticker · google_news · "
                  "edgar_form4 · edgar_filings", kind="choice",
                  choices=("rss", "yahoo_ticker", "google_news", "edgar_form4",
                           "edgar_filings")),
            Field("feeds.*.url", "Feed URL", "For rss and yahoo_ticker ({symbol} "
                  "expands over the ticker set).", kind="text", optional=True),
            Field("feeds.*.query", "Google News search", "", kind="text",
                  optional=True),
            Field("feeds.*.forms", "SEC form types", "", kind="symbols",
                  optional=True),
            Field("feeds.*.min_value_usd", "Insider buy floor",
                  "A buy on an untracked ticker is shown only at or above this.",
                  kind="money", min=0, optional=True),
        ), readonly=True),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The site Blog — config/blog.toml
# ─────────────────────────────────────────────────────────────────────────────
# Every min / max below mirrors shared.blog_inbox.BOUNDS, which is what the
# loader enforces: outside it a value reads as the shipped one with no sign on
# this page. Pinned equal, both ways, by tests/test_config_schema.py; this
# module stays import-free.
#
# Restart: the blog service only, never this app. shared.blog_inbox's accessors
# re-read the file (mtime-cached) on every call, and a page calls them as it is
# built, so the web GUI picks a change up on the next page load. The service is
# restarted because that is the flow a service's settings follow here, and
# nothing is lost by it: it holds no market data.
_BLOG = ConfigFile(
    name="blog.toml", title="Site blog", icon="article",
    summary="What the Blog accepts as a draft, how large a document and its "
            "details may be, and whether its typefaces are copied onto this server.",
    restart=(BLOG,),
    caution="Nothing here publishes anything: an entry reaches the public site "
            "only when you press Publish on the Blog page.",
    sections=(
        Section("The public site", "", (
            Field("site.enabled", "Write entries to the site",
                  "Off, drafts still arrive and can be previewed, but Publish "
                  "and Unpublish change nothing on the public site and the list "
                  "of entries there stays as it is: an entry you unpublish "
                  "stays on the site. Switched back on, the site catches up at "
                  "the next refresh below.", kind="bool"),
            Field("site.republish_min", "Refresh the Blog page's lists every",
                  "The lists of drafts and published entries are sent to this "
                  "app whenever one changes. They are also sent again this "
                  "often, so the page recovers by itself if the server's cache "
                  "is ever emptied. The public site's blog pages are checked "
                  "against what is published on the same timer, and only what "
                  "differs is rewritten.", kind="int", unit="min",
                  min=1, max=1440, step=1),
            Field("site.new_badge_hours", "Show \"new\" on the Blog menu for",
                  "After an entry is first published, the public site's menu "
                  "shows a small glowing \"new\" tag on Blog for this many "
                  "hours. Editing an entry later does not bring it back. 0 "
                  "never shows it. Takes effect at the next refresh above.",
                  kind="int", unit="h", min=0, max=720, step=1),
        )),
        Section("Drafts", "What is accepted as a draft from an upload on the "
                "Blog page.", (
            Field("limits.max_html_kb", "Largest document",
                  "A document larger than this is refused before it is read. "
                  "Measured as the file arrives, before anything is removed "
                  "from it. The first entry written for the site was 35 KB.",
                  kind="int", unit="KB", min=1, max=4096, step=1),
            Field("limits.max_drafts", "Drafts waiting at once",
                  "With this many drafts waiting, a new one is refused until "
                  "you publish or discard one.",
                  kind="int", unit="drafts", min=1, max=200, step=1),
            Field("limits.clean_sec", "Time to clean one document",
                  "Each document is cleaned in a separate process, stopped if it "
                  "takes longer than this; a document that times out is refused "
                  "and the Blog service moves on. A badly built document can take "
                  "minutes to parse, so this is the guard. The Blog service does "
                  "one thing at a time, so every other Blog request waits while "
                  "a document is cleaned, and a request that has waited longer "
                  "than \"Every other command\" under Services (900 seconds as "
                  "shipped) when its turn comes is not carried out. Keep this "
                  "well under that.",
                  kind="int", unit="seconds", min=2, max=120, step=1),
            Field("limits.clean_mem_mb", "Memory for cleaning one document",
                  "The memory that cleaning process may use before it is stopped "
                  "(Linux only; on Windows the time limit above is the whole "
                  "guard). It stops a malformed document exhausting memory.",
                  kind="int", unit="MB", min=128, max=4096, step=64),
        )),
        Section("An entry's details", "The title, summary, tags and address shown "
                "with an entry. A longer title, summary or tag is cut to fit; a "
                "longer address is refused.", (
            Field("limits.title_chars", "Longest title",
                  "A longer title is cut here.",
                  kind="int", unit="characters", min=1, max=300, step=1),
            Field("limits.summary_chars", "Longest summary",
                  "The summary is the line under the title in the list of "
                  "entries and in a shared link's preview. A longer one is cut "
                  "here.", kind="int", unit="characters", min=1, max=1000, step=1),
            Field("limits.max_tags", "Most tags on one entry",
                  "Tags past this number are dropped.",
                  kind="int", unit="tags", min=1, max=24, step=1),
            Field("limits.tag_chars", "Longest tag",
                  "A longer tag is cut here.",
                  kind="int", unit="characters", min=1, max=64, step=1),
            Field("limits.slug_chars", "Longest address",
                  "The address is the last part of an entry's link: lower-case "
                  "letters, digits and hyphens. A longer one is refused, not "
                  "cut, because half an address is a different address.",
                  kind="int", unit="characters", min=16, max=120, step=1),
        )),
        Section("Typefaces", "An entry written in Claude Chat asks Google Fonts "
                "for its typefaces. The public site loads nothing from another "
                "website, so they are copied onto this server when the draft "
                "arrives.", (
            Field("fonts.enabled", "Copy an entry's typefaces",
                  "Off, nothing is fetched and an entry is shown in the "
                  "fallback fonts its own design names.", kind="bool"),
            Field("fonts.subsets", "Character sets copied",
                  "Google's names for them, in lower case: latin, latin-ext, "
                  "cyrillic, greek, vietnamese. Each one is another file for "
                  "every weight of every typeface. Icon fonts are filed under "
                  "a name of their own, fallback: add it to copy them. A name "
                  "is lower-case letters, digits and hyphens; one not written "
                  "that way is dropped, and with none left latin and latin-ext "
                  "are copied. A name written that way which Google does not "
                  "use is kept and matches nothing, so nothing is copied for "
                  "it: check the spelling.", kind="phrases"),
            Field("fonts.max_links", "Most typeface stylesheets for one entry",
                  "An entry names its typefaces in one or more links to Google "
                  "Fonts. Links past this number are not followed.",
                  kind="int", unit="links", min=1, max=16, step=1),
            Field("fonts.max_css_kb", "Largest typeface stylesheet",
                  "What Google Fonts sends back for one link is the list of "
                  "files to copy. A larger list than this is not read.",
                  kind="int", unit="KB", min=16, max=2048, step=16),
            Field("fonts.max_files", "Most typeface files for one entry",
                  "Files past this number are not copied, and the text they "
                  "would have styled uses a fallback font. It counts the "
                  "files asked for, so one that fails to arrive still uses "
                  "one up.",
                  kind="int", unit="files", min=1, max=64, step=1),
            Field("fonts.max_file_kb", "Largest typeface file",
                  "A larger file is not stored.",
                  kind="int", unit="KB", min=16, max=1024, step=16),
            Field("fonts.max_total_mb", "Most typeface bytes for one entry",
                  "All of one entry's typeface files together. They are held "
                  "in memory at once while a draft is being filed, so this is "
                  "what one draft can cost. Once it is reached no more are "
                  "fetched, and the draft says how many were left out. As it "
                  "ships it is above what the two settings before it allow, so "
                  "it only matters once one of them is raised.",
                  kind="int", unit="MB", min=1, max=64, step=1),
            Field("fonts.max_rules", "Most typeface rules written into one entry",
                  "Each weight and style of a typeface, in each character set, "
                  "is one rule added to the entry, and several rules can share "
                  "one file. Rules past this number are left out and the draft "
                  "says how many. It keeps what is added to an entry small: at "
                  "most about 3 KB for each rule, usually a tenth of that.",
                  kind="int", unit="rules", min=1, max=1000, step=1),
            Field("fonts.timeout_sec", "Longest wait for Google Fonts",
                  "For each request. A typeface that does not arrive in time is "
                  "left out and the draft says so; it never holds a draft up.",
                  kind="int", unit="seconds", min=1, max=60, step=1),
            Field("fonts.total_sec", "Longest spent copying one entry's typefaces",
                  "For all of one entry's requests together. Once it has "
                  "passed, the typefaces not copied yet are left out and the "
                  "draft says so. Keep it well under \"Every other command\" "
                  "under Services (900 seconds as shipped): the next Blog "
                  "request is not read until this one's typefaces are done, "
                  "and one that has waited longer than that expires: it is "
                  "not carried out.",
                  kind="int", unit="seconds", min=1, max=600, step=1),
            Field("fonts.user_agent", "Browser named to Google Fonts",
                  "Google Fonts sends woff2 files, split by character set, "
                  "only to a browser it knows can read them. This is the "
                  "browser the Blog service says it is. Change it when drafts "
                  "start saying their typeface rules were not usable while "
                  "Google Fonts itself is working: that is Google no longer "
                  "answering this one with woff2. Paste the User-Agent of a "
                  "current desktop Chrome. Plain letters, digits and "
                  "punctuation only, 20 to 300 characters.", kind="text"),
        )),
    ),
)

# The push categories' plain-English names (config/notify.toml [channels.*]),
# shared by the Configuration editor's row labels and Settings -> General's grid.
NOTIFY_CATEGORY_NAMES = {
    "signals": "New scanner signals",
    "flow_uoa": "Unusual options activity",
    "flow_crossover": "Put/call premium crossover",
    "flow_gamma_flip": "Gamma flip",
    "flow_hiro": "Hedging flow",
    "action_alert": "Open-position action digest",
    "eod_summary": "End-of-day summary",
    "gamma_briefing": "Dealer Positioning briefings",
    "market_snapshot": "Market snapshot",
    "market_state": "Market state change",
    "trade_idea": "Trade idea",
    "system": "Server alerts",
    "x_feed": "X feed posts",
    "portfolio_stop": "Portfolio stop",
    "portfolio_progress": "Portfolio trade progress",
    "portfolio_digest": "Portfolio summary",
    "portfolio_event": "Portfolio trade events",
}

# ─────────────────────────────────────────────────────────────────────────────
# Push notifications — config/notify.toml (also Settings -> General's grid)
# ─────────────────────────────────────────────────────────────────────────────
_NOTIFY = ConfigFile(
    name="notify.toml", title="Push notifications", icon="notifications",
    summary="Which channels each push category is sent to, and the trade idea's "
            "Google Calendar event.",
    restart=(),       # read at send time (shared/notify/switches.py)
    sections=(
        Section("Channels", "One entry per category. The same switches are on "
                "Settings → General.", (
            Field("channels.*.discord", "Discord", "Off stops this category's "
                  "Discord posts.", kind="bool"),
            Field("channels.*.telegram", "Telegram", "Off stops this category's "
                  "Telegram posts.", kind="bool"),
            Field("channels.*.calendar", "Google Calendar event",
                  "Trade idea only: also create a short event in the calendar "
                  "below.", kind="bool", optional=True),
        )),
        Section("Google Calendar", "The trade idea's event. Needs the "
                "service-account key at shared/google_calendar_sa.json on the "
                "server, and the calendar shared with that account. The popup "
                "is the calendar's own default notification — set it to \"at "
                "time of event\".", (
            Field("calendar.calendar_id", "Calendar ID",
                  "Google Calendar → the calendar's Settings → Integrate "
                  "calendar → Calendar ID. Blank = no event.",
                  kind="text", blank_ok=True),
            Field("calendar.lead_min", "Event starts after the post",
                  "The popup fires when the event starts. Under about 4 minutes "
                  "your phone may not have synced the event in time, and no "
                  "popup arrives.",
                  kind="int", unit="min", min=0, max=60, step=1),
            Field("calendar.duration_min", "Event length", "",
                  kind="int", unit="min", min=1, max=120, step=1),
        )),
        Section("Trade idea risk", "The hourly trade idea and the shadow "
                "ideas never post a trade that could lose more than this.", (
            Field("trade_idea.max_risk", "Most an idea may lose",
                  "Per contract, commission included: what a long option or "
                  "debit spread costs, or a credit spread's width less its "
                  "credit. An idea over it is swapped for a graded trade under "
                  "it on the same stock and in the same direction, else the "
                  "next-best idea under it; with none, nothing posts that hour. "
                  "Applies from the next idea. 0 turns the cap off.",
                  kind="float", unit="$", min=0, max=100000, step=100),
        )),
        Section("Public site", "Each posted trade idea also appears on "
                "neuralstrike.co: the home page shows the newest three, and "
                "ideas.html shows every card of the days kept.", (
            Field("site.trade_ideas", "Publish trade ideas to the website",
                  "Off still posts to Discord, Telegram and X, but adds nothing "
                  "to the site. Cards already there stay.", kind="bool"),
            Field("site.keep_days", "Days kept on the site",
                  "Counts days on which an idea was posted, so weekends and "
                  "holidays do not use one up. Older cards are deleted.",
                  kind="int", unit="days", min=1, max=30, step=1),
            Field("site.refresh_min", "Result refresh",
                  "How often each open idea's result is recomputed from the stock "
                  "price during the session. One quote call per refresh.",
                  kind="int", unit="min", min=5, max=60, step=5),
            Field("site.live_sec", "Open P/L update",
                  "How often an open idea's P/L on the site is brought up to the "
                  "Paper Ledger's live figure in the regular session, and how often "
                  "an open page re-reads it. No Schwab call. The service checks "
                  "every 30 seconds, so less acts as 30. 0 turns it off.",
                  kind="int", unit="s", min=0, max=300, step=30),
            Field("site.new_glow_min", "Trade idea button glows for",
                  "How long the Desk's Trade idea button glows after a new idea "
                  "reaches the site. Applies from the next idea. 0 turns the "
                  "glow off.",
                  kind="int", unit="min", min=0, max=1440, step=5),
        )),
        Section("Server alerts", "Sent when a part of the system has stopped "
                "and stayed down, when the nightly backup fails, and when the "
                "Schwab sign-in is about to run out. Switch the category on or "
                "off under Channels above.", (
            Field("system.token_warn_hours", "Warn before the Schwab sign-in expires",
                  "The sign-in lasts 7 days and is renewed only by signing in "
                  "again on the proxy's /auth page. The warning is sent once a "
                  "day while this many hours or fewer remain.",
                  kind="int", unit="hours", min=1, max=168, step=1),
            Field("system.status_clock_warn_hours",
                  "Sign-in clock turns yellow under",
                  "The System Status page counts down the Schwab sign-in. It "
                  "is green while more than this many hours remain, yellow "
                  "under it, and red once the sign-in has expired. Sends "
                  "nothing.",
                  kind="int", unit="hours", min=1, max=168, step=1),
            Field("system.failure_repeat_hours", "Repeat a failure alert after",
                  "One alert per failing part per this many hours, so a job "
                  "that fails every 15 minutes does not send four an hour.",
                  kind="int", unit="hours", min=1, max=168, step=1),
        )),
        Section("Sending", "How a Telegram or Discord message is handled when "
                "the service refuses it.", (
            Field("send.retry_max_wait_sec", "Longest wait before trying again",
                  "A message refused as too many messages, or by a server "
                  "error, is sent once more after the wait the service asks "
                  "for, when that wait is no longer than this. 0 never sends "
                  "again. Every refusal is logged.",
                  kind="int", unit="s", min=0, max=30, step=1),
        )),
        Section("New scanner signals", "How a new credit spread or iron "
                "condor from the scanner is posted to Discord and Telegram. "
                "Switch the category on or off under Channels above.", (
            Field("signals.image", "Post as an image",
                  "On posts each new signal as the same card the trade idea "
                  "uses: legs, payoff chart, risk, profit and grade. Off posts "
                  "the older text message. A signal the card cannot draw is "
                  "always sent as text.", kind="bool"),
        )),
        Section("Market snapshot", "The image posted to Discord and Telegram "
                "every 30 minutes in the session. Switch the category on or off "
                "under Channels above.", (
            Field("market_snapshot.page_url", "Link to the Sentiment page",
                  "The address in the caption, where the regime share, lead "
                  "and diagnostic tags are (the image shows the dials and the "
                  "five regime slabs). Blank uses the app's own Sentiment page; "
                  "https://live.neuralstrike.co/sentiment is the public copy. "
                  "Anything that is not an https address reads as blank.",
                  kind="text", blank_ok=True),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Local market data — config/marketdata.toml
# ─────────────────────────────────────────────────────────────────────────────
_SEC = dict(kind="int", unit="seconds", min=0)

_MARKETDATA = ConfigFile(
    name="marketdata.toml", title="Local market data", icon="storage",
    summary="How the Schwab proxy reuses data it has already fetched, how "
            "often watchlist symbols are fetched, and how its paper-trade "
            "tracker retries. Changes apply at once.",
    restart=(),
    caution="Longer time limits save Schwab calls and show older data. Turn the "
            "mode to off to return to fetching everything.",
    sections=(
        Section("Mode", "", (
            Field("mode", "Mode",
                  "Off fetches everything from Schwab. Shadow still fetches "
                  "everything and counts what could have been reused. On answers "
                  "repeat requests locally.",
                  kind="choice", choices=("off", "shadow", "on")),
        )),
        Section("Option chains", "", (
            Field("chains.enabled", "Reuse option chains", "", kind="bool"),
            Field("chains.max_age_sec", "Oldest chain to reuse while a session is open",
                  "Applies to every caller that sends no limit of its own. The "
                  "autoscan is one of them. Never more than five minutes: a "
                  "higher value in the file is read as 300.", **_SEC, max=300),
            Field("chains.closed_max_age_sec", "Oldest chain to reuse while markets are closed",
                  "Never more than an hour.", **_SEC, max=3600),
            Field("chains.max_entries", "Most chains kept at once", "", kind="int",
                  min=50, max=5000),
            Field("chains.shadow_compare_max_age_sec",
                  "Oldest chain compared in shadow mode", "", **_SEC, max=300),
            Field("chains.wide_refetch_max_days",
                  "Longest held window refetched in place of a shorter one",
                  "When a request just misses, the proxy fetches a wider window "
                  "it already holds for that symbol and cuts the answer from it. "
                  "This should equal the collector's window, 7 days. Any higher "
                  "and the collector's own request is replaced by a longer "
                  "window that something else holds.",
                  kind="int", unit="days", min=1, max=14),
        )),
        Section("Quotes", "", (
            Field("quotes.enabled", "Reuse quotes", "", kind="bool"),
            Field("quotes.max_age_sec", "Oldest quote to reuse", "", **_SEC, max=60),
            Field("quotes.max_symbols", "Most symbols kept at once",
                  "Past this the symbols stored longest ago are dropped.",
                  kind="int", min=100, max=50000),
        )),
        Section("Daily price bars", "", (
            Field("bars.enabled", "Reuse daily price bars", "", kind="bool"),
            Field("bars.today_bar", "Today's bar",
                  "ttl re-serves the last fetched series. quote builds today's "
                  "bar from the live quote; use it only once the shadow counts "
                  "show the two agree.",
                  kind="choice", choices=("ttl", "quote")),
            Field("bars.session_ttl_sec", "Oldest series to reuse during the session",
                  "Used when today's bar is set to ttl, and in quote mode "
                  "whenever no usable quote is held.", **_SEC, max=7200),
            Field("bars.session_spread", "Stagger when series are refetched",
                  "Each series gets its own reuse window inside the limit "
                  "above, so the series one scan fetched together are not all "
                  "refetched by the same later scan. A series is then reused "
                  "for up to the limit, on average about half of it the first "
                  "time. Off: every series lives exactly the limit.",
                  kind="bool"),
            Field("bars.today_quote_max_age_sec", "Oldest quote used to build today's bar",
                  "", **_SEC, max=600),
            Field("bars.settle_min", "Minutes after the close before bars are refetched",
                  "", kind="int", unit="minutes", min=0, max=120),
            Field("bars.max_entries", "Most price series kept at once",
                  "One series per symbol and range. Past this the series stored "
                  "longest ago are dropped.",
                  kind="int", min=100, max=50000),
        )),
        Section("Autoscan", "", (
            Field("scan.wide_fetch", "Fetch one wide chain per symbol",
                  "One fetch out to 45 days in place of three.", kind="bool"),
            Field("scan.wide_fetch_exclude", "Symbols that keep three separate fetches",
                  "Their 45-day chain is too large for one request.", kind="symbols"),
        )),
        Section("Request order",
                "Every Schwab market-data call is sent 0.2 seconds after the "
                "one before it. The one-minute collection poll's calls go "
                "ahead of other calls that are waiting.", (
            Field("limiter.priority_run",
                  "Collection calls sent before one other call",
                  "At 4, while the collection poll is fetching, 4 of every 5 "
                  "calls are the poll's and 1 is everything else's, such as a "
                  "scan or a page load. 0 sends calls in the order they arrive.",
                  kind="int", unit="calls", min=0, max=20),
        )),
        Section("Retries",
                "A read that times out or gets a server error from Schwab is "
                "tried again, three attempts in all. The proxy starts no "
                "attempt after the caller has stopped waiting.", (
            Field("retry.attempt_timeout_sec", "Wait for one attempt",
                  "How long one call to Schwab may take before it is tried again.",
                  kind="float", unit="seconds", min=1, max=120),
            Field("retry.max_client_deadline_sec", "Longest caller deadline",
                  "A caller says how long it will wait. A longer wait than this "
                  "is treated as no deadline.",
                  kind="float", unit="seconds", min=5, max=600),
            Field("retry.rate_limited_retries", "Retries after a refusal (429)",
                  "How many times a market-data request Schwab refused as too "
                  "many requests is tried again. Schwab refuses mostly in the "
                  "first seconds of each 5-minute mark, so one try a few "
                  "seconds later usually gets through. 0 answers the refusal "
                  "at once.",
                  kind="int", unit="tries", min=0, max=3),
            Field("retry.rate_limited_wait_sec", "Wait before retrying a refusal",
                  "About how long the proxy waits before trying a refused "
                  "request again (a quarter more or less, so the requests one "
                  "busy second refused do not all come back together). No "
                  "retry is made that the caller would not wait for.",
                  kind="float", unit="seconds", min=0.5, max=30),
        )),
        Section("Paper-trade tracker",
                "The proxy streams the legs of open paper credit spreads. A "
                "trade it could not start tracking is tried again after 30 "
                "seconds, then 60, 120 and so on, up to these limits.", (
            Field("tracker.retry_max_sec", "Longest wait before trying again",
                  "For a failure Schwab recovering will not fix, such as a "
                  "strike that is not in the chain.",
                  **{**_SEC, "min": 30}, max=86400),
            Field("tracker.fetch_retry_max_sec",
                  "Longest wait after Schwab did not send the chain",
                  "Kept short so tracking resumes soon after an outage or a "
                  "Schwab re-authorization.",
                  **{**_SEC, "min": 30}, max=3600),
        )),
        Section("Access log",
                "The proxy writes one log line per request it answers.", (
            Field("access_log.successes", "Log successful requests",
                  "Off logs only the requests that failed, such as a 429 or "
                  "a 401. On logs every request, about 130,000 lines a day. "
                  "Turn it on to see when each call was made, for example "
                  "before moving a scheduled slot.", kind="bool"),
        )),
        Section("Collector", "", (
            Field("collection.tail_interval_min",
                  "Minutes between real fetches for watchlist symbols",
                  "1 fetches every symbol every minute. At 3, symbols that are "
                  "collected only because they are on the watchlist are fetched "
                  "every third minute and carried forward in between. Use 3 or "
                  "5: the Opportunity Board's flow acceleration reads a "
                  "15-minute window, and an interval that does not divide 15 "
                  "puts an uneven number of real fetches in each window. Takes "
                  "effect only while the mode is on and option-chain reuse is on.",
                  kind="int", unit="minutes", min=1, max=5),
            Field("collection.fresh_max_age_sec",
                  "Oldest chain the collector treats as new",
                  "Does two jobs. An answer older than this is treated as "
                  "carried forward. While the store is on, it is also the age "
                  "limit the collector sends for every symbol fetched every "
                  "minute, and for the others on the minute they are due. Above "
                  "30 seconds, such a symbol is regularly answered with the "
                  "previous minute's chain and treated as new.", **_SEC, max=30),
            Field("collection.max_gamma_ratio",
                  "Most a carried gamma may grow",
                  "Caps how far a carried contract's gamma may move above "
                  "Schwab's value between fetches, as a multiple of that value.",
                  kind="float", unit="times", min=1, max=1000, step=1),
            Field("collection.cap_refetch_max",
                  "Most symbols refetched when the gamma cap binds",
                  "When the cap above holds a carried gamma down, that symbol "
                  "is fetched for real in the same minute instead of being "
                  "written capped. This is the most symbols one minute "
                  "refetches that way. 0 writes the capped chain.",
                  kind="int", unit="symbols", min=0, max=40),
            Field("collection.empty_retry_min",
                  "Minutes before retrying a symbol with nothing listed",
                  "A symbol with monthly options only has no expiration inside "
                  "the collector's seven-day window for most of the month. "
                  "Schwab answers with an empty chain, nothing is charted, and "
                  "the collector waits this long before asking again. 0 asks "
                  "every minute. Works whatever the mode above is.",
                  kind="int", unit="minutes", min=0, max=720),
            Field("collection.carry_slack_sec",
                  "Slack when asking for a stored chain",
                  "Seconds added to the interval when the collector asks for a "
                  "stored chain, so one fetched a little late still counts.",
                  **_SEC, max=60),
            Field("collection.traded_premium",
                  "Record traded premium as it trades",
                  "Stores, per strike, a running total in which each minute's "
                  "new volume is priced once, at that minute's mark. Unlike "
                  "the premium the Flow view shows, it cannot fall when prices "
                  "fall. Nothing reads it yet. It adds about an eighth to the "
                  "gamma history database. Turning it off and on again during "
                  "a session leaves the volume traded in between out of the "
                  "total.", kind="bool"),
            Field("collection.traded_premium_late_sec",
                  "Seconds after which new volume counts as priced late",
                  "Used only by the daily check line in the options service's "
                  "log. New volume first seen more than this long after the "
                  "symbol's previous reading is counted as priced late.",
                  **{**_SEC, "min": 30}, max=600),
            Field("collection.start_sec",
                  "Second of the minute the collector starts on",
                  "The options service looks at its schedule on this second of "
                  "every minute, and again 30 seconds later, so this is when "
                  "the one-minute collection starts. Keep it clear of the "
                  "first seconds of the minute: on days it started at second "
                  "2, Schwab refused about twice as many chain requests. "
                  "Applies within a minute.",
                  kind="int", unit="seconds", min=0, max=29),
            Field("collection.mark_every_min",
                  "Minutes between late-start marks",
                  "On a minute that is a multiple of this (every 5 minutes: "
                  ":00, :05, :10 ...) the collection starts on the second "
                  "below instead. Most of Schwab's refusals fall in the first "
                  "twenty seconds of those minutes. 0 turns the marks off.",
                  kind="int", unit="minutes", min=0, max=30),
            Field("collection.mark_start_sec",
                  "Second the collector starts on at a mark",
                  "The second of a mark minute the one-minute collection "
                  "starts on. Applies within a minute.",
                  kind="int", unit="seconds", min=0, max=29),
            Field("collection.refused_carry",
                  "Use the stored chain when Schwab refuses a watchlist symbol",
                  "When Schwab refuses a watchlist-only symbol's chain, the "
                  "collector uses the copy the proxy holds instead of losing "
                  "the minute: re-priced at the live price and kept out of "
                  "the flow alerts, like the minutes between its real "
                  "fetches. Core symbols never do. Works only while local "
                  "answers are on.",
                  kind="bool"),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Market-data feeds — config/feeds.toml
# ─────────────────────────────────────────────────────────────────────────────
_FEEDS = ConfigFile(
    name="feeds.toml", title="Market-data feeds", icon="swap_horiz",
    summary="Which symbols the proxy gets from tastytrade instead of Schwab, "
            "and when it moves a symbol from one feed to the other. The proxy "
            "reads a saved change on its next request, except moving the mode "
            "from off to shadow or on.",
    restart=(),
    caution="Moving the mode from off to shadow or on needs the Schwab proxy "
            "restarted (System Status, Restart on its card): with the mode off "
            "at start nothing of tastytrade's is built. Shadow and on switch "
            "at once. Leave the mode off to take every symbol from Schwab, as "
            "before. Shadow reads tastytrade and compares it without using it. "
            "Moving the mode back to off answers from Schwab at once but keeps "
            "the tastytrade connections open until the proxy is restarted.",
    sections=(
        Section("Mode", "", (
            Field("mode", "Mode",
                  "Off takes every symbol from Schwab. Shadow still takes "
                  "everything from Schwab and compares tastytrade with it. On "
                  "serves the symbols below from tastytrade.",
                  kind="choice", choices=("off", "shadow", "on")),
        )),
        Section("Symbols from tastytrade", "", (
            Field("assign.tastytrade", "Symbols served from tastytrade",
                  "Every other symbol stays on Schwab.", kind="symbols"),
        )),
        Section("tastytrade names",
                "A symbol's name where tastytrade spells it differently. A "
                "symbol not listed here has the same name on both.", (
            Field("symbols.*", "tastytrade name", "", kind="text"),
        )),
        Section("Option roots",
                "The option roots a symbol's tastytrade chain is built from. "
                "tastytrade lists a third SPX root (SPXO) that Schwab's $SPX "
                "chain does not carry. A symbol not listed takes every root.", (
            Field("roots.*", "Roots", "", kind="symbols"),
        )),
        Section("tastytrade connection", "", (
            Field("tasty.sessions", "Streaming connections",
                  "The connections that carry the symbols above. The rest of "
                  "the 5 are kept for the failover list below. Never more than "
                  "5, and at most 4 while the failover list is set.",
                  kind="int", min=1, max=5),
            Field("tasty.max_subscriptions_per_session",
                  "Most symbols streamed on one connection",
                  "Never more than 25,000. Ships at 24,000.", kind="int", min=100, max=25000),
            Field("tasty.fresh_sec", "Oldest quote treated as fresh",
                  "", **_SEC, max=300),
            Field("tasty.auth_backoff_max_min", "Longest wait between sign-in tries",
                  "", kind="int", unit="minutes", min=1, max=1440),
            Field("tasty.auth_failures_alarm", "Failed sign-ins before an alarm",
                  "When tastytrade refuses the credentials themselves this many "
                  "times in a row, the automatic tries also stop.", kind="int", min=1, max=20),
            Field("tasty.healthy_cycle_sec", "Connection that counts as healthy",
                  "A streaming connection that stayed up this long starts its "
                  "retry wait from the beginning again.", **_SEC, max=3600),
            Field("tasty.refusal_backoff_sec", "Wait after a refused chain",
                  "When the stream refuses a symbol's chain, ask again after "
                  "this long.", **_SEC, max=86400),
            Field("tasty.nested_timeout_sec", "Wait for a symbol's contract list",
                  "The longest wait for tastytrade's list of a symbol's option "
                  "contracts.", kind="int", unit="seconds", min=1, max=120),
            Field("tasty.nested_backoff_max_sec", "Longest wait after a failed contract list",
                  "A symbol whose contract list could not be fetched is tried "
                  "again after 60 seconds, then twice as long each time, up to "
                  "this.", **_SEC, max=86400),
            Field("tasty.restart_min_sec", "Shortest time between restarts",
                  "System Status's Restart on the tastytrade card waits this "
                  "long before it signs in again. tastytrade blocks an address "
                  "that keeps failing to sign in.", kind="int", unit="seconds",
                  min=10, max=3600),
            Field("tasty.subscription_changes_per_min",
                  "Most subscription changes a minute",
                  "Across all the connections. tastytrade refuses more than "
                  "10,000. Lower means the prices take longer to come back "
                  "after a reconnect.", kind="int", min=500, max=10000),
        )),
        Section("Futures options", "", (
            Field("futures.band_pct", "Strikes held either side of the future",
                  "/ES and /NQ options are held only within this share of the "
                  "future's price.", kind="float", unit="%", min=0.5, max=50.0,
                  step=0.5),
            Field("futures.gamma", "Futures gamma",
                  "Off builds nothing. Collect builds and stores /ES and /NQ "
                  "gamma and shows none of it. Show also puts it on the "
                  "pages.", kind="choice", choices=("off", "collect", "show")),
            Field("futures.recentre_pct", "Move the held strikes after a move of",
                  "When the future has moved this share from where the held "
                  "strikes were centred, the strikes are chosen again.",
                  kind="float", unit="%", min=0.25, max=20.0, step=0.25),
            Field("futures.day_interval_min", "Minutes between reads by day",
                  "From the end of the night to 16:00 Central.",
                  kind="int", unit="minutes", min=1, max=60),
            Field("futures.night_interval_min", "Minutes between reads at night",
                  "From 17:00 Central to the end of the night.",
                  kind="int", unit="minutes", min=1, max=60),
            Field("futures.night_end", "Night ends", "Central time.", kind="time"),
            Field("futures.settle_time", "Options settle at",
                  "Central time. From then on the day's expiring /ES and /NQ "
                  "options leave the chain.", kind="time"),
            Field("futures.stale_sec", "Refuse a futures chain older than",
                  "A /ES or /NQ chain is answered only while the future has "
                  "sent something within this long; past it the answer is a "
                  "refusal, never an old chain.", **_SEC, max=3600),
            Field("futures.band_roll_days", "Move the held strikes to the next contract",
                  "Calendar days before the front contract expires, "
                  "measured on the futures session date (a session starts "
                  "at 17:00 Central; weekends and holidays are not skipped). "
                  "0 keeps the expiring contract through its whole "
                  "expiry session and moves them at 17:00 on the expiry day, "
                  "because the week's options belong to the expiring "
                  "contract until then. The Macro Board tiles keep their own "
                  "roll (Symbols, futures roll).",
                  kind="int", unit="days", min=0, max=30),
            Field("futures.stale_walls_min", "Hide a future's walls on the Desk after",
                  "Minutes since the future's newest gamma read. Each future "
                  "is judged on its own reads, never on the S&P index's.",
                  kind="int", unit="minutes", min=1, max=1440),
        )),
        Section("Expiry window", "", (
            Field("window.days", "Days of expiries held per symbol",
                  "", kind="int", unit="days", min=1, max=60),
        )),
        Section("Feed health",
                "When a feed counts as down, which moves its symbols to the "
                "other feed.", (
            Field("health.schwab_fail_streak", "Failed Schwab calls in a row",
                  "This many in a row and Schwab counts as down.",
                  kind="int", min=1, max=100),
            Field("health.bad_greeks_pct", "Chain with unusable Greeks",
                  "When this share of a chain has no usable Greeks, the feed "
                  "counts as bad.", kind="int", unit="%", min=1, max=100),
            Field("health.bad_greeks_chains", "Bad chains in a row",
                  "Schwab counts as down for unusable Greeks only after this "
                  "many bad chains in a row of a symbol in the failover list "
                  "below; other symbols' chains never count.",
                  kind="int", min=1, max=20),
            Field("health.tasty_grace_sec", "Wait after tastytrade connects",
                  "", **_SEC, max=600),
            Field("health.tasty_stale_sec", "No data from tastytrade for",
                  "This long and tastytrade counts as down.", **_SEC, max=600),
            Field("health.failure_dedupe_sec", "Count one Schwab failure once within",
                  "Requests waiting on the same Schwab call all receive its "
                  "failure; failures of one symbol this close together count "
                  "once toward the streak.", kind="float", unit="seconds",
                  min=0.0, max=30.0, step=0.1),
        )),
        Section("Failover", "", (
            Field("failover.to_tasty", "Symbols moved to tastytrade when Schwab is down",
                  "", kind="symbols"),
            Field("failover.failback_after_min", "Healthy minutes before moving back",
                  "", kind="int", unit="minutes", min=1, max=240),
            Field("failover.max_switches_per_session", "Most moves in one session",
                  "Stops a flapping feed from moving symbols back and forth.",
                  kind="int", min=0, max=20),
        )),
        Section("Shadow comparison", "", (
            Field("shadow.compare_every_sec", "Compare a symbol at most every",
                  "In shadow mode, how often one symbol's tastytrade chain is "
                  "compared with Schwab's.", **_SEC, max=3600),
            Field("runtime.work_queue_max", "Comparisons waiting at most",
                  "Shadow comparisons queued at once; past this one is skipped "
                  "and counted.", kind="int", min=1, max=10000),
            Field("runtime.health_queue_max", "Schwab answers waiting to be checked",
                  "Schwab answers queued for the health check at once; past "
                  "this the oldest is skipped and counted.",
                  kind="int", min=1, max=100000),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Queued commands — config/services.toml
# ─────────────────────────────────────────────────────────────────────────────
_COMMANDS = ConfigFile(
    name="services.toml", title="Services", icon="hourglass_bottom",
    summary="How long a click may wait in a service's queue before the service "
            "refuses to act on it, how much of each queue is kept, and when a "
            "service reports itself unhealthy.",
    restart=(OPTIONS, SENTIMENT, TRADE, MARKET, NEWS, BLOG),
    caution="These stop a restarted service from re-running its queue's history. "
            "Longer limits let stale clicks through; shorter ones drop a click "
            "that waited behind a long scan.",
    sections=(
        Section("How old a command may be", "", (
            Field("age.side_effect_max_sec",
                  "Commands that change a paper book, cost money or post in public",
                  "Opening, closing or deleting a paper trade, resetting the paper "
                  "account, applying a Rescue adjustment, the auto-close switches, "
                  "a Claude briefing, a post to X. Older than this, the command "
                  "is refused.",
                  kind="int", unit="seconds", min=30, max=3600, step=30),
            Field("age.replay_max_sec", "Every other command",
                  "Older than this, a command is treated as the queue's history "
                  "being replayed after a restart and is not run. Commands that "
                  "only re-read a local store run at any age.",
                  kind="int", unit="seconds", min=60, max=86400, step=60),
        )),
        Section("Commands that were never run", "", (
            Field("dead_letters.keep", "How many to keep",
                  "A command a service could not run is kept so you can see what "
                  "was lost; the count shows on its System Status card. Each "
                  "queue keeps the newest this-many.",
                  kind="int", unit="commands", min=1, max=100000, step=10),
            # Bounds mirror shared.service_limits.DEAD_FIELD_KB_MIN / _MAX
            # (pinned by tests/test_config_schema.py). No restart: the bus reads
            # it each time it keeps a command.
            Field("dead_letters.max_field_kb", "How much of each one to keep",
                  "The list is for you to see what was lost, not a copy to run "
                  "again. Most commands are a few hundred bytes and are kept "
                  "whole. One that carries a whole document, such as a blog "
                  "draft, is cut at this size, ends with a note of how large it "
                  "was, and is marked as cut. A change applies to the next "
                  "command that is kept.",
                  kind="int", unit="KB", min=1, max=4096, step=16, restart=()),
        )),
        # Bounds mirror shared.service_limits.stream_keep_bounds(<stream>):
        # 10..100000, and 10..500 for the one queue whose commands carry a
        # document (pinned per stream by tests/test_config_schema.py). No
        # restart: the bus reads the cap at every enqueue through the
        # mtime-cached loader, in whichever process is sending. The named
        # queue has an entry of its own so it can say why it is small;
        # the wildcard catches any other stream given a cap by hand in
        # config/local, which would otherwise be in force and shown nowhere.
        Section("How many commands each queue holds",
                "A queue holds its newest commands, whether or not they have "
                "been run. Each new command trims the queue to about this many, "
                "oldest first. So this is how far back you can look at what was "
                "asked, and also the most a service can fall behind: if a "
                "service is stopped or busy while more than this many commands "
                "arrive, the oldest ones still waiting are lost. They are never "
                "run and nothing reports it. A change applies to the next "
                "command.", (
            Field("stream_keep.default", "Every queue not named below",
                  "Commands are small, so a thousand of them is little memory. "
                  "A queue of small commands can run up to about a hundred "
                  "over this number before it is trimmed. Keep it well above "
                  "the number of commands that could arrive while a service "
                  "restarts.",
                  kind="int", unit="commands", min=10, max=100000, step=50),
            Field("stream_keep.cmd:blog", "The Blog page's uploads and Publish",
                  "Kept small on purpose: an upload carries a whole document, "
                  "up to the largest one the Site blog settings allow. At 50 "
                  "that is about 25 MB of the server's memory; at 500, the "
                  "most allowed here, about 250 MB. More than this many sent "
                  "while the blog service is stopped, and the oldest are lost.",
                  kind="int", unit="commands", min=10, max=500, step=10),
            Field("stream_keep.*", "",
                  "A queue given its own number by hand in the settings file, "
                  "shown under the queue's own name.",
                  kind="int", unit="commands", min=10, max=100000, step=10),
        ), restart=()),
        Section("Threads", "", (
            Field("pool.workers", "Threads for scheduled work",
                  "How many scheduled jobs (scans, the one-minute collection, "
                  "refreshes) one service can run at the same moment. Each "
                  "command queue has its own thread outside this number, so a "
                  "click is never waiting for one of these.",
                  kind="int", unit="threads", min=2, max=256, step=1),
        )),
        Section("When a service is unhealthy", "", (
            Field("health.tick_stale_sec", "Longest a scheduler may be silent",
                  "A service whose scheduler has not run for this long shows as "
                  "offline on System Status and counts on the status badge, even "
                  "though its process still answers. Keep it well above 120.",
                  kind="int", unit="seconds", min=150, max=86400, step=30),
            Field("health.proxy_check_sec", "Ask the proxy whether it is up every",
                  "The web app checks the proxy this often for the banner every "
                  "page shows when it is down.",
                  kind="int", unit="seconds", min=5, max=300, step=5),
            Field("health.restart_reset_sec", "Healthy run that restores the restart budget",
                  "A scheduler that fails is restarted up to ten times. After "
                  "running this long without failing it gets all ten back.",
                  kind="int", unit="seconds", min=60, max=604800, step=60),
        )),
        Section("Redis", "Every process talks to Redis; a call that waits past "
                "these limits gives up instead of freezing its caller.", (
            Field("redis.socket_timeout_sec", "Redis reply limit",
                  "How long one call to Redis may wait for its answer before it "
                  "gives up. Keep it above 1 second. Restart to apply.",
                  kind="float", unit="s", min=2, max=60, step=0.5),
            Field("redis.connect_timeout_sec", "Redis connect limit",
                  "How long opening a connection to Redis may take. Restart to "
                  "apply.", kind="float", unit="s", min=0.5, max=30, step=0.5),
        )),
        Section("Gamma history in memory", "The options service keeps each "
                "symbol's session of one-minute gamma grids in memory, so a "
                "Gamma snapshot reads only the newest minute.", (
            Field("gamma_history.idle_min", "Drop a symbol not rebuilt for",
                  "A symbol a visitor picked is dropped from memory this long "
                  "after its last rebuild, and read back in full if it is "
                  "asked for again. $SPX, SPY and QQQ are rebuilt every minute "
                  "in the session. 0 keeps every symbol until the next session.",
                  kind="int", unit="min", min=0, max=1440, step=5),
            Field("gamma_history.pack", "Keep the grids packed",
                  "Hold each kept minute as four numbers a strike rather than a "
                  "dictionary, about a tenth of the memory. The Gamma page is the "
                  "same either way.", kind="bool"),
        )),
        Section("Freeze log", "This app and the public website each run every "
                "page, timer and click on one thread. When something holds it, "
                "every tab waits; with this on, the log says where it was stuck.", (
            Field("loop_watch.enabled", "Log where a freeze is stuck",
                  "A freeze longer than the limit below writes the stuck "
                  "thread's calls to logs/webgui.log (the website's go to the "
                  "journal).", kind="bool"),
            Field("loop_watch.stall_ms", "Log a freeze of at least", "",
                  kind="int", unit="ms", min=100, max=60000, step=100),
            Field("loop_watch.beat_ms", "Check the thread every", "",
                  kind="int", unit="ms", min=20, max=1000, step=10),
            Field("loop_watch.samples", "Samples of one long freeze",
                  "A long freeze is sampled again each time it lasts another "
                  "limit's worth, up to this many times.",
                  kind="int", min=1, max=20, step=1),
            Field("loop_watch.frames", "Calls written per sample", "",
                  kind="int", min=5, max=200, step=5),
        ), restart=(WEBGUI,)),
        # Shown, not edited: the caps are written into the systemd units, so a
        # change takes effect only when a promote rewrites them, never on the
        # restart this page offers. Bounds mirror shared.service_limits
        # (MEMORY_MB_MIN / _MAX).
        Section("Memory caps",
                "The most memory three processes may use. At the first number "
                "the process is slowed down; at the second it is stopped and "
                "started again. Change these in config/local/services.toml; "
                "they take effect at the next promote.", (
            Field("memory.options_svc_high_mb", "Options service: slow down at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
            Field("memory.options_svc_max_mb", "Options service: restart at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
            Field("memory.webgui_high_mb", "This app: slow down at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
            Field("memory.webgui_max_mb", "This app: restart at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
            Field("memory.webgui_live_high_mb", "The public website: slow down at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
            Field("memory.webgui_live_max_mb", "The public website: restart at", "",
                  kind="int", unit="MB", min=256, max=4096, step=128),
        ), readonly=True),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The Desk's Market read scorecard — config/market_read.toml
# ─────────────────────────────────────────────────────────────────────────────
_MARKET_READ = ConfigFile(
    name="market_read.toml", title="Market read", icon="fact_check",
    summary="The Desk's Market read: six readings, each marked a tailwind, a "
            "headwind or neutral for stocks. Changes apply at the next reading.",
    # The market service reads this file on every reading.
    restart=(),
    caution="Every threshold here is a starting guess. None has been measured "
            "against what the market did next.",
    sections=(
        Section("Schedule", "", (
            Field("enabled", "Market read on",
                  "Off stops new readings and takes the panel off the Desk "
                  "within a few seconds.", kind="bool"),
            Field("public", "Show it on the public Desk",
                  "Off = it appears in this app only. Applies within a few "
                  "seconds. The Flow row also needs Flow Alerts' own public "
                  "switch for the estimate.", kind="bool"),
            Field("interval_min", "A new reading every",
                  "On the clock, from the first one after the 08:30 Central open "
                  "to the 15:00 close.", kind="choice", choices=(15, 30), unit="min"),
            Field("stale_after_sec", "Ignore a source older than",
                  "A row whose source is older than this reads No reading.",
                  kind="int", unit="sec", min=60, max=3600, step=30),
            Field("dashboard_stale_after_sec", "Ignore Market Dashboard tiles older than",
                  "The tiles are republished every 3 seconds in the session, so "
                  "this can be much shorter.",
                  kind="int", unit="sec", min=10, max=3600, step=10),
            Field("retry_sec", "After a failed reading, retry after", "",
                  kind="int", unit="sec", min=5, max=600, step=5),
            Field("glow_min", "Glow the Desk's buttons for",
                  "The Market read and Market report buttons glow for this long "
                  "after a new reading or report. 0 = never. Applies at the next "
                  "reading.", kind="int", unit="min", min=0, max=60, step=1),
        )),
        Section("Direction", "The S&P 500 and Nasdaq 100 indexes, on the day.", (
            Field("direction.move_pct", "Both up or both down by at least", "",
                  kind="float", unit="%", min=0, max=5, step=0.05),
        )),
        Section("Breadth", "Advancing and declining funds and stocks on the Market "
                "Dashboard's equity frames.", (
            _pct("breadth.strong_share", "Tailwind when advancing at least", ""),
            _pct("breadth.weak_share", "Headwind when advancing at most", ""),
            Field("breadth.min_tiles", "Needs at least this many tiles with a price",
                  "Fewer reads No reading, so a quote outage cannot pass for a tape.",
                  kind="int", min=1, max=80, step=1),
        )),
        Section("Structure", "Price against the dealer gamma flip and the ceiling.", (
            Field("structure.symbols", "Symbols read",
                  "They must agree for the row to lean either way.", kind="symbols"),
            Field("structure.room_pct", "Tailwind with at least this room to the ceiling",
                  "While price is above the flip.",
                  kind="float", unit="%", min=0, max=5, step=0.05),
            Field("structure.near_pct", "Headwind within this of the ceiling",
                  "While dealers are long gamma. Below the flip is always a "
                  "headwind. Must be below the room above, or both revert.",
                  kind="float", unit="%", min=0, max=5, step=0.05),
            Field("structure.stale_after_sec", "Ignore dealer levels older than",
                  "By the collector's last snapshot. The Desk's dealer panel "
                  "greys its levels at the same age.",
                  kind="int", unit="sec", min=60, max=3600, step=30),
        )),
        Section("Volatility", "The VIX and its one-day and three-month versions.", (
            Field("volatility.vix_move_pct", "A VIX move of at least",
                  "Down by this, and below the three-month, is a tailwind. Up by "
                  "this on a day stocks are up is a headwind.",
                  kind="float", unit="%", min=0, max=20, step=0.25),
        )),
        Section("Flow", "The bought and sold estimate, pooled over today's flagged "
                "contracts. An estimate.", (
            Field("flow.lean_pts", "A lean of at least",
                  "Bought minus sold, in points of volume. Calls leaning bought "
                  "(and puts not) is a tailwind; the reverse is a headwind.",
                  kind="float", unit="points", min=0, max=50, step=0.5),
            Field("flow.min_contracts", "Needs at least this many flagged contracts",
                  "Fewer reads No reading.", kind="int", min=1, max=200, step=1),
        )),
        Section("Volume", "Traded volume, for the Volume row and the daily market "
                "reports. Heavy volume went with wider moves later and did not "
                "predict direction, so a chip says what has happened.", (
            Field("volume.enabled", "Fetch traded volume",
                  "Off stops the fetch. The Volume row then reads No reading and "
                  "the reports say the figures are not available.", kind="bool"),
            Field("volume.symbols", "Symbols read",
                  "Read from five-minute bars. They must agree for the row to "
                  "lean either way.", kind="symbols"),
            Field("volume.sector_symbols", "Sector funds",
                  "For the share of dollars traded in rising sectors. A fact in "
                  "the text; it decides no chip.", kind="symbols"),
            Field("volume.baseline_sessions", "Usual is the median of",
                  "That many earlier sessions, by the same time of day. At most "
                  "9: Schwab serves ten days of bars, today included.",
                  kind="int", unit="sessions", min=1, max=9, step=1),
            Field("volume.min_sessions", "Needs at least this many sessions",
                  "Fewer reads No reading.", kind="int", unit="sessions",
                  min=1, max=9, step=1),
            Field("volume.min_bars", "Needs at least this many finished bars today",
                  "Fewer reads No reading. Each bar is five minutes.",
                  kind="int", min=1, max=78, step=1),
            Field("volume.heavy_ratio", "Heavy at or above",
                  "Times the usual volume by this time of day. Must be above "
                  "light, or both revert.", kind="float", unit="times",
                  min=0.5, max=5, step=0.05),
            Field("volume.light_ratio", "Light at or below",
                  "Times the usual volume by this time of day.", kind="float",
                  unit="times", min=0.1, max=2, step=0.05),
            _pct("volume.up_share_strong", "Tailwind when heavy and at least",
                 "This share of the volume came in rising bars."),
            _pct("volume.up_share_weak", "Headwind when heavy and at most",
                 "This share of the volume came in rising bars. Must be below "
                 "the share above, or both revert."),
            Field("volume.min_sectors", "Needs at least this many sector funds",
                  "Fewer leaves the sector share out.", kind="int", min=1, max=50, step=1),
            Field("volume.refresh_min", "Fetch every",
                  "In the session. Each fetch costs one bar series per symbol "
                  "and one quote call.", kind="int", unit="min", min=5, max=30, step=5),
            Field("volume.settle_sec", "Wait after the mark",
                  "So the bar has closed. At least 60: Schwab refuses calls in "
                  "the minute after the hour and half hour.",
                  kind="int", unit="sec", min=60, max=240, step=10),
            Field("volume.stale_after_sec", "Ignore volume older than",
                  "The Volume row reads No reading past this.",
                  kind="int", unit="sec", min=60, max=3600, step=30),
        )),
        Section("Homepage weather card", "The card at the top right of neuralstrike.co, "
                "drawn from each reading. It follows the public switch above.", (
            Field("weather.enabled", "Show the weather card",
                  "Off hides the card on the homepage within a few seconds.", kind="bool"),
            Field("weather.min_readings", "Fog with fewer rows read than",
                  "Of the seven rows. Too few readings shows Fog instead of a sky.",
                  kind="int", min=1, max=7, step=1),
            Field("weather.storm_headwinds", "Severe storm at this many headwinds",
                  "A Stressed regime also makes a storm when headwinds outnumber "
                  "tailwinds.", kind="int", min=1, max=7, step=1),
            Field("weather.clear_tailwinds", "Clear skies at this many tailwinds",
                  "And no headwind at all.", kind="int", min=1, max=7, step=1),
            Field("weather.refetch_sec", "An open homepage re-reads the card every",
                  "", kind="int", unit="sec", min=60, max=3600, step=30),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Net Premium & Flow — config/net_premium.toml
# ─────────────────────────────────────────────────────────────────────────────
_NET_PREMIUM = ConfigFile(
    name="net_premium.toml", title="Net Premium & Flow", icon="stacked_line_chart",
    summary="How the Net Premium board, its lit line and the session replay behave. "
            "The website follows after a restart of webgui_live on System Status.",
    restart=(WEBGUI,),
    sections=(
        Section("Board", "Symbols are plotted by clicking their row.", (
            Field("board.max_plotted", "Most symbols plotted",
                  "At this many, the other rows stop responding.",
                  kind="int", min=1, max=30, step=1),
        )),
        Section("Lit line", "One plotted line is drawn heavier: the symbol whose "
                "skew moved most.", (
            Field("spotlight.window_min", "Measured over",
                  "The last minutes of the session the move is measured over.",
                  kind="int", unit="min", min=5, max=420, step=5),
            Field("spotlight.margin_pts", "Lead needed to take over",
                  "Another symbol must have moved this many skew points more.",
                  kind="float", unit="pts", min=0, max=100, step=1),
        )),
        Section("Change of side", "When a symbol counts as having changed from "
                "call-led to put-led, or back.", (
            Field("side_change.settle_readings", "Readings on the new side",
                  "In a row, one a minute.", kind="int", min=1, max=30, step=1),
            Field("side_change.skip_min", "Ignore the first",
                  "The first few contracts swing the skew from end to end.",
                  kind="int", unit="min", min=0, max=120, step=5),
        )),
        Section("Replay", "The Replay session button on both tabs.", (
            Field("replay.play_sec", "Length",
                  "How long a replay of the whole session takes.",
                  kind="int", unit="s", min=4, max=60, step=1),
            Field("replay.hold_sec", "New data waits at most",
                  "Keep it above the length, or new data cuts a replay short.",
                  kind="int", unit="s", min=5, max=120, step=1),
            Field("replay.min_readings", "Readings needed",
                  "Below this many there is no Replay button.",
                  kind="int", min=3, max=120, step=1),
        )),
        Section("Flow Alerts headline", "The sentence Flow Alerts opens with counts "
                "contract alerts only: Outsized bet and Unusual volume.", (
            Field("alerts_headline.min_alerts", "Alerts needed",
                  "Below this many it names no side. A change of side needs this "
                  "many both before and after.",
                  kind="int", min=2, max=200, step=1),
            Field("alerts_headline.turn_points", "A change of side needs",
                  "How far the calls' share must move between the two parts of the day.",
                  kind="int", unit="points", min=5, max=100, step=1),
            Field("alerts_headline.lead_share", "A lead needs",
                  "One side's share of the day's contract alerts. Below it the page "
                  "says calls and puts are about even.",
                  kind="int", unit="%", min=51, max=100, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Approve a sign-in from the phone — config/login_push.toml
# ─────────────────────────────────────────────────────────────────────────────
_LOGIN_PUSH = ConfigFile(
    name="login_push.toml", title="Sign-in from the phone", icon="phonelink_lock",
    summary="Leave the code empty at sign-in and approve it on your phone "
            "instead, through the ntfy app. Needs NTFY_TOPIC in the server's "
            ".env; without it the code is required as before.",
    restart=(WEBGUI,),
    sections=(
        Section("Approval push", "The push goes to the ntfy topic named by "
                "NTFY_TOPIC. Approving happens in the app on a phone that is "
                "already signed in.", (
            Field("enabled", "Approve sign-ins from the phone",
                  "Off makes the authenticator code required again.", kind="bool"),
            Field("server", "ntfy server",
                  "Where the push is published. https only.", kind="text"),
            Field("ttl_sec", "Approval waits for",
                  "After this the waiting sign-in lapses and must be started "
                  "again.", kind="int", unit="s", min=10, max=3600, step=10),
            Field("max_pending", "Approvals waiting at once",
                  "A sign-in past this many is refused, so a password holder "
                  "cannot flood your phone.", kind="int", min=1, max=50, step=1),
            Field("publish_timeout_sec", "Push send timeout",
                  "How long the app waits for ntfy before falling back to the "
                  "code.", kind="float", unit="s", min=0.5, max=30, step=0.5),
            Field("priority", "Push priority",
                  "ntfy priority, 1 (lowest) to 5 (highest). 4 makes the phone "
                  "sound and show it at the top.", kind="int", min=1, max=5, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The Trade detail panel's ThinkorSwim order — config/tos_order.toml
# ─────────────────────────────────────────────────────────────────────────────
_TOS_ORDER = ConfigFile(
    name="tos_order.toml", title="ThinkorSwim order", icon="content_copy",
    summary="The bracket the Trade detail panel's Copy ThinkorSwim order button "
            "puts on the clipboard: an opening limit that triggers a profit "
            "target (a percentage of the fill) and a stop (fixed at a "
            "percentage of the trade price, or a trailing stop that follows "
            "the mark). Read on every click.",
    restart=(),
    sections=(
        Section("Order", "Change the size in ThinkorSwim when it differs.", (
            Field("quantity", "Spreads per order",
                  "A covered call orders 100 shares for each.", kind="int",
                  min=1, max=1000, step=1),
            Field("exit_tif", "Exits last",
                  "GTC keeps the profit target and stop working until filled "
                  "or cancelled; DAY ends them at the close. The opening order "
                  "is always a DAY order.", kind="choice", choices=("GTC", "DAY")),
            Field("stop_type", "Stop",
                  "fixed: the stop sits at the stop percentage from the "
                  "trade price and never moves. trailing: the stop follows the "
                  "trade's mark by the trail below.", kind="choice",
                  choices=("fixed", "trailing")),
        )),
        Section("Debit trades", "Bought: the target is a rise in the "
                "trade's price, the stop a fall.", (
            Field("debit.target_pct", "Take profit above the debit",
                  "70 sells at 1.7 times what was paid; 100 at double.", unit="%",
                  min=1, max=1000, step=5),
            Field("debit.trail_pct", "Trailing stop below the highest mark",
                  "50 stops out when the trade falls to half the highest mark "
                  "it reached after the fill. Under 100.", unit="%",
                  min=1, max=99, step=5),
            Field("debit.stop_pct", "Fixed stop below the debit",
                  "50 stops out at half what was paid. Used when the stop is "
                  "fixed, and by Send Live Order for a single option. Under 100.",
                  unit="%", min=1, max=99, step=5),
        )),
        Section("Credit trades", "Sold: the target is a fall in the "
                "trade's price, the stop a rise.", (
            Field("credit.target_pct", "Take profit below the credit",
                  "50 buys back at half the credit received. Under 100.",
                  unit="%", min=1, max=99, step=5),
            Field("credit.trail_pct", "Trailing stop above the lowest mark",
                  "100 stops out when the trade costs double the lowest mark "
                  "it reached after the fill.", unit="%", min=1, max=1000, step=5),
            Field("credit.stop_pct", "Fixed stop above the credit",
                  "100 stops out when the trade costs double the credit. Used "
                  "when the stop is fixed, and by Send Live Order for a single "
                  "option.", unit="%", min=1, max=1000, step=5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Live orders to the Schwab account — config/live_orders.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by the proxy on every request (shared/live_orders_config.py).
_LIVE_ORDERS = ConfigFile(
    name="live_orders.toml", title="Live orders", icon="send",
    summary="Sending a trade idea to the Schwab account as a real order, which "
            "ThinkorSwim then shows. Off refuses everything; preview lets Schwab "
            "check an order and places nothing; live lets the ticket's Send place "
            "one. Read on every request.",
    restart=(),
    caution="Live places real orders in your Schwab account. Each one still needs "
            "a preview, your authenticator code and a final confirm on the ticket.",
    sections=(
        # The switch, the code rule and the two hard ceilings are shown, never
        # written (audit SE-201): the authenticator code guards the Send click,
        # so anything a signed-in session could change here would walk round
        # it. They are set by hand in config/local/live_orders.toml on the box.
        Section("Switch and limits", "Set by hand in config/local/live_orders.toml "
                "on the box; this page shows them and never changes them. Off "
                "refuses every request.", (
            Field("mode", "Live orders",
                  "off: nothing is sent. preview: Schwab checks an order and "
                  "places nothing. live: the ticket's Send places it.",
                  kind="choice", choices=("off", "preview", "live")),
            Field("totp", "Ask for the authenticator code",
                  "daily: before the first Send of each Central day in each "
                  "browser. every_send: before every Send.",
                  kind="choice", choices=("daily", "every_send")),
            Field("max_contracts", "Most contracts in one order",
                  "An order of more is refused, whatever was typed.",
                  kind="int", min=1, max=1000, step=1),
            Field("max_risk_usd", "Most risk in one order",
                  "An order whose max loss is more is refused.",
                  kind="money", min=1, max=1000000),
        ), readonly=True),
        Section("Size", "The Contracts box on the ticket.", (
            Field("default_risk_usd", "Open the box at up to this much risk",
                  "The most contracts whose max loss fits; 1 when one contract "
                  "risks more. A larger size may still be typed, and shows in the "
                  "warning colour.", kind="money", min=1, max=100000),
        )),
        Section("Ticket", "", (
            Field("max_drift_pct", "Warn when the price has moved",
                  "From the idea's price to the live mid.", unit="%",
                  min=0.5, max=100, step=0.5),
            Field("ticket_ttl_sec", "A preview is good for",
                  "Send needs a newer one after this.", kind="int", unit="s",
                  min=15, max=900, step=15),
            Field("max_command_age_sec", "Refuse a request older than",
                  "A live-order request that waited this long is not acted on.",
                  kind="int", unit="s", min=5, max=300, step=5),
            Field("status_poll_sec", "Refresh a working order every", "",
                  kind="int", unit="s", min=2, max=60, step=1),
            Field("attach_exits", "Send the exits with the order",
                  "Off: the opening order goes alone, and once it fills the app "
                  "offers the stop and take-profit as ThinkorSwim text priced off "
                  "the fill. On: the take-profit (and a single option's stop) ride "
                  "on the order, priced off the limit.", kind="bool"),
        )),
        Section("Prompt", "How a new trade idea is offered. In the app only.", (
            Field("prompt.banner", "Show the New trade idea banner", "", kind="bool"),
            Field("prompt.banner_max_age_min", "No banner for an idea older than", "",
                  kind="int", unit="min", min=1, max=390, step=1),
        )),
        Section("Fills", "After a Send: the order is read until it fills, then every "
                "page shows an Order filled banner with the exits to copy. In the "
                "app only.", (
            Field("fills.poll_sec", "Read a sent order every",
                  "Until Schwab says it is filled, cancelled or rejected.",
                  kind="int", unit="s", min=2, max=120, step=1),
            Field("fills.banner", "Show the Order filled banner", "", kind="bool"),
            Field("fills.banner_max_age_min", "No banner for a fill older than", "",
                  kind="int", unit="min", min=1, max=1440, step=1),
        )),
        Section("Price steps", "The step an option price must move in. Schwab's "
                "preview names a price that is off it.", (
            Field("ticks.under_3", "Step under $3", "", unit="$",
                  min=0.01, max=1, step=0.01),
            Field("ticks.from_3", "Step at $3 and up", "", unit="$",
                  min=0.01, max=1, step=0.01),
            Field("ticks.penny_under_3", "Penny symbols: step under $3", "",
                  unit="$", min=0.01, max=1, step=0.01),
            Field("ticks.penny_from_3", "Penny symbols: step at $3 and up", "",
                  unit="$", min=0.01, max=1, step=0.01),
            Field("ticks.penny", "Penny symbols",
                  "Quoted in pennies under $3 and nickels above.", kind="symbols"),
        )),
        # The accounts are written by hand in config/local/live_orders.toml and
        # never through this page: shown read-only, by alias. The last four
        # digits are deliberately not catalogued, so the page never draws them.
        Section("Accounts", "Set in config/local/live_orders.toml by hand. "
                "Pages show the name only.", (
            Field("accounts.*.alias", "Name", "", kind="text", optional=True),
            Field("accounts.*.default", "Selected first", "", kind="bool",
                  optional=True),
        ), readonly=True),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The Gamma Archive — config/gex_archive.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by tools/archive_gex.py each night, so a saved change needs no restart.
_GEX_ARCHIVE = ConfigFile(
    name="gex_archive.toml", title="Gamma Archive", icon="inventory_2",
    summary="What is kept of each session in the store that is never purged. A "
            "change applies to the next session; those already held stay as they are.",
    restart=(),
    sections=(
        Section("What is kept",
                "Finer settings cost disk. The shipped ones take about 54 MB a "
                "session, about 14 GB a year.", (
            Field("enabled", "Archive each session",
                  "Off stops new sessions being archived, and a session the "
                  "5-session purge then reaches is gone for good.", kind="bool"),
            Field("grid_interval_min", "Keep a row every",
                  "Per symbol and view.", kind="int", unit="min", min=1, max=60, step=1),
            _pct("strike_band", "Strikes kept each side of spot", "", lo=1.0, hi=100.0),
            Field("term_interval_min", "Keep the expiry table every",
                  "The per-expiry $SPX table.", kind="int", unit="min", min=5, max=60, step=5),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Model Health — config/model_health.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read per run by options_svc's model_health, so a saved change needs no restart.
_MODEL_HEALTH = ConfigFile(
    name="model_health.toml", title="Model Health", icon="monitoring",
    summary="How the app's stated chances are scored each night. It only "
            "reports: nothing here changes a chance, a rule or another page.",
    restart=(),
    sections=(
        Section("The nightly score",
                "Runs as the last step of the 16:20 Opening Scalp job.", (
            Field("enabled", "Score every trading night",
                  "Off skips the nightly run. Recompute on the page still works.",
                  kind="bool"),
            Field("min_days", "Days before a verdict",
                  "With fewer days of results, a model reads Too few days.",
                  kind="int", unit="days", min=1, max=500, step=1),
            Field("bootstrap_draws", "Resamples for the interval",
                  "Whole days are resampled this many times for the 95% "
                  "interval. More is steadier and slower.",
                  kind="int", min=100, max=20000, step=100),
        )),
        Section("Drift",
                "Whether a model's inputs still look like the ones it saw before.", (
            Field("recent_sessions", "Recent window",
                  "The last this-many sessions, compared with the ones before.",
                  kind="int", unit="sessions", min=1, max=60, step=1),
            Field("min_reference_sessions", "Least earlier history",
                  "With fewer earlier sessions, drift reads too little history.",
                  kind="int", unit="sessions", min=1, max=250, step=1),
            Field("psi_moved", "Moved from",
                  "Population stability index at which an input reads moved.",
                  kind="float", min=0.0, max=5.0, step=0.01),
            Field("psi_shifted", "Shifted from",
                  "Population stability index at which an input reads shifted.",
                  kind="float", min=0.0, max=5.0, step=0.01),
            Field("drift_permutations", "Session shuffles",
                  "The recent sessions are swapped with earlier ones this many "
                  "times to see how far chance alone moves the index.",
                  kind="int", min=20, max=5000, step=10),
            Field("drift_p", "Flag below this chance",
                  "An input is flagged only when fewer than this share of the "
                  "shuffles moved as far as the real recent sessions did.",
                  kind="float", min=0.001, max=0.5, step=0.005),
        )),
        Section("Range forecast",
                "A shadow forecast of how far each symbol still travels, scored "
                "against recent realised volatility and the implied move. Nothing "
                "uses it.", (
            Field("range.enabled", "Score the range forecast",
                  "Off leaves the Range forecast table empty.", kind="bool"),
            Field("range.horizons_min", "Horizons",
                  "Minutes ahead, in multiples of 5. 0 is the rest of the session.",
                  kind="numbers", unit="min", min=0, max=390),
            Field("range.first", "First forecast", "Central time of the first forecast.",
                  kind="time"),
            Field("range.last", "Last forecast", "Central time of the last forecast.",
                  kind="time"),
            Field("range.step_min", "Between forecasts", "",
                  kind="int", unit="min", min=5, max=120, step=5),
            Field("range.min_train_days", "Days before a fit",
                  "A day is forecast only once this many earlier days can be fitted on.",
                  kind="int", unit="days", min=10, max=500, step=1),
            Field("range.min_days", "Days before a verdict",
                  "Scored days needed before a verdict.",
                  kind="int", unit="days", min=1, max=500, step=1),
            Field("range.ridge", "Ridge penalty",
                  "How strongly the fit is held back from large weights. 0 is plain "
                  "least squares.", kind="float", min=0.0, max=1e6, step=0.5),
            Field("range.floor", "Smallest value logged",
                  "Keeps a flat stretch finite.", kind="float", min=1e-12, max=1e-3,
                  step=1e-8),
            Field("range.volume_sessions", "Volume history",
                  "Earlier sessions averaged for the usual volume at each time.",
                  kind="int", unit="sessions", min=5, max=120, step=1),
            Field("range.live.enabled", "Forecast during the session",
                  "Makes the forecast every 15 minutes of the session, for the "
                  "Expected Move page and the market reports. Off stops it; the "
                  "nightly scoring carries on.", kind="bool"),
            Field("range.live.max_lag_min", "Oldest bar read",
                  "No forecast when the newest closed bar is older than this.",
                  kind="int", unit="min", min=5, max=60, step=5),
            Field("range.symbols.*", "Volatility index",
                  "The index read as each symbol's implied move.", kind="text"),
            Field("range.volume_from.*", "Volume from",
                  "For a symbol whose bars carry no volume, the symbol read instead.",
                  kind="text"),
        )),
        Section("Trade replay",
                "One fixed exit rule that labels every past trade a win or a loss, "
                "whatever rules were running then. The exit chance and the entry "
                "chance learn from it. It never closes a trade.", (
            Field("replay.target_frac", "A win at",
                  "Share of the credit gained first. Keep it at or under where the "
                  "profit trail arms, or the app closed trades before it could be "
                  "tested.", kind="float", min=0.05, max=1.0, step=0.05),
            Field("replay.stop_frac", "A loss at",
                  "Multiple of the credit lost first. Keep it at or under the money "
                  "stop.", kind="float", min=0.25, max=5.0, step=0.25),
            Field("replay.first_mark_max_min", "First mark within",
                  "A trade first marked later than this after entry is left out: only "
                  "the end of its life was recorded.",
                  kind="int", unit="min", min=5, max=1440, step=5),
        )),
        Section("Entry chance",
                "A shadow score of the chance, at entry, that a trade reaches its "
                "profit line before its loss line, against the usual win rate and "
                "against the app's own score. Nothing uses it.", (
            Field("entry.enabled", "Score the entry chance",
                  "Off leaves the Entry chance table empty.", kind="bool"),
            Field("entry.types", "Scanner types",
                  "SWING, 0DTE or INCOME; each is scored on its own.",
                  kind="symbols"),
            Field("entry.ideas", "Score the trade ideas",
                  "Adds the trade ideas as a population of their own.", kind="bool"),
            Field("entry.idea_target_frac", "An idea wins at",
                  "Share of the idea's own profit target.",
                  kind="float", min=0.1, max=1.0, step=0.05),
            Field("entry.min_train_days", "Days before a fit",
                  "Entry days of closed trades needed before the first fit.",
                  kind="int", unit="days", min=5, max=120, step=1),
            Field("entry.min_days", "Days before a verdict",
                  "Scored days needed before a verdict.",
                  kind="int", unit="days", min=10, max=250, step=1),
            Field("entry.penalty", "Weight penalty",
                  "How strongly the fit is held back from large weights.",
                  kind="float", min=1e-6, max=1e3, step=0.5),
        )),
        Section("Stated chances",
                "Each chance the app states against the event it is about, and "
                "whether a correction learned on earlier trades would have been "
                "closer. It only reports: no chance on any page changes.", (
            Field("stated.enabled", "Score the stated chances",
                  "Off leaves the Stated chances table empty.", kind="bool"),
            Field("stated.min_train_days", "Days before a correction",
                  "Days with a known outcome needed before the first correction.",
                  kind="int", unit="days", min=5, max=120, step=1),
            Field("stated.min_days", "Days before a verdict",
                  "Scored days needed before a verdict.",
                  kind="int", unit="days", min=10, max=250, step=1),
            Field("stated.penalty", "Pull towards no change",
                  "How strongly the correction is held towards changing nothing.",
                  kind="float", min=1e-6, max=1e3, step=0.5),
        )),
        Section("Exit chance",
                "A shadow score of the chance an open captured signal still reaches "
                "its profit line, against how far it has already travelled. "
                "Nothing uses it.", (
            Field("exit.enabled", "Score the exit chance",
                  "Off leaves the Exit chance table empty.", kind="bool"),
            Field("exit.types", "Scanner types",
                  "SWING, 0DTE or INCOME; each is scored on its own.",
                  kind="symbols"),
            Field("exit.thin_min", "One mark per",
                  "Neighbouring marks repeat one another; one per this many minutes "
                  "of each trade is kept.", kind="int", unit="min", min=5, max=240,
                  step=5),
            Field("exit.min_train_days", "Days before a fit",
                  "Entry days of closed trades needed before the first fit.",
                  kind="int", unit="days", min=5, max=120, step=1),
            Field("exit.min_days", "Days before a verdict",
                  "Scored days needed before a verdict.",
                  kind="int", unit="days", min=10, max=250, step=1),
            Field("exit.penalty", "Weight penalty",
                  "How strongly the fit is held back from large weights.",
                  kind="float", min=1e-6, max=1e3, step=0.5),
            Field("exit.buckets", "Distance buckets",
                  "Edges of profit or loss as a share of the credit, for the rate it "
                  "is judged against.", kind="numbers", min=-10, max=10),
        )),
        Section("Alert quality",
                "For each flow alert type, how often the next half hour ran wider "
                "than that symbol's usual range at that time of day, against the "
                "same symbol's other times that day. Nothing uses it.", (
            Field("alerts.enabled", "Score the alerts",
                  "Off leaves the Alert quality table empty.", kind="bool"),
            Field("alerts.types", "Alert types scored",
                  "uoa, big_delta, hiro_surge, hiro_flip, crossover, gamma_flip. "
                  "Gamma flip is left out until the gamma regime study has read.",
                  kind="phrases"),
            Field("alerts.horizon_min", "Range measured over",
                  "Minutes after the alert whose high-to-low range is measured.",
                  kind="int", unit="min", min=5, max=120, step=5),
            Field("alerts.history_sessions", "Usual range from",
                  "Earlier sessions whose median is the usual range.",
                  kind="int", unit="sessions", min=5, max=60, step=1),
            Field("alerts.min_history", "Sessions needed first",
                  "Earlier sessions a time of day needs before an alert there is "
                  "scored.", kind="int", unit="sessions", min=3, max=60, step=1),
            Field("alerts.min_days", "Days before a verdict",
                  "Scored days needed before a verdict.",
                  kind="int", unit="days", min=5, max=250, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The nightly backup — config/backup.toml
# ─────────────────────────────────────────────────────────────────────────────
# Read by tools/backup_local.py on each run, so a saved change needs no restart.
_BACKUP = ConfigFile(
    name="backup.toml", title="Nightly backup", icon="backup",
    summary="How the nightly backup's Google Drive copy is compressed. A change "
            "applies to the next night's backup.",
    restart=(),
    sections=(
        Section("Compression",
                "The shipped level makes a night's backup about 30 percent "
                "smaller in about 20 seconds.", (
            Field("offsite.zstd_level", "Compression level",
                  "1 is fastest, 19 is smallest. Above 3 saves little and runs "
                  "much slower.", kind="int", min=1, max=19, step=1),
            Field("offsite.zstd_threads", "Compression threads",
                  "The server has 4 cores and is running the trading stack at "
                  "the same time.", kind="int", min=1, max=16, step=1),
        )),
    ),
)

_ON_BOX = (" Acts on the server where it is set; prod's override is never copied "
           "to the standby.")

# The intraday copy's cadences and time limits are written into systemd units.
_UNITS = " Takes effect when that server's units are installed again."
_HOURLY = (" The count starts again each hour, so a value that does not divide 60 "
           "also runs sooner at the turn of the hour.")

_STANDBY = ConfigFile(
    name="standby.toml", title="Warm standby", icon="content_copy",
    summary="The nightly copy of the stack to the second server, and the two "
            "servers' addresses. Which server this is lives in a file on the "
            "machine itself, not here.",
    restart=(),
    sections=(
        Section("Nightly sync", "When the standby is refreshed and what makes "
                "it refuse a bad copy. Each value acts on the server where it is "
                "set: the standby's sync reads the standby's own copy, and prod's "
                "morning check reads prod's. config/local/standby.toml is never "
                "copied from prod to the standby, so changing a value here on prod "
                "does not change the standby.", (
            Field("sync.at", "Sync time (Central)",
                  "After prod's 20:00 weeknight backup and before the morning "
                  "reports. Read by the standby's timer: set it on the standby." + _ON_BOX,
                  kind="time"),
            Field("sync.max_age_h", "Oldest copy accepted",
                  "Past this age the sync fails and prod's morning check alerts. A takeover "
                  "only warns." + _ON_BOX, kind="int",
                  unit="hours", min=1, max=1440, step=1),
            Field("sync.max_shrink_pct", "Largest shrink accepted",
                  "A store that lost more than this share of its size since "
                  "the last copy is not promoted." + _ON_BOX, kind="int", unit="percent",
                  min=1, max=100, step=1),
            Field("sync.keep", "Copies kept",
                  "Generations kept on the standby." + _ON_BOX, kind="int", min=1,
                  max=60, step=1),
            Field("sync.connect_timeout_sec", "Connection timeout",
                  "How long the pull (and prod's morning check) waits for each "
                  "server address before trying the next." + _ON_BOX, kind="int",
                  unit="seconds", min=1, max=300, step=1),
            Field("sync.generations", "Copies folder",
                  "Where the standby keeps them." + _ON_BOX, kind="text"),
            Field("sync.shrink_stores", "Stores checked for shrinking",
                  "Paths under the checkout." + _ON_BOX, kind="phrases"),
        )),
        Section("Start fence", "The check every stack service waits for at start. "
                "Its unit gives it 30 seconds in all and a fence that runs out of "
                "time holds the stack, so these stay small.", (
            Field("fence.lookup_timeout_s", "Lookup timeout",
                  "How long one DNS lookup of the app name may take.", kind="int",
                  unit="seconds", min=1, max=10, step=1),
            Field("fence.lookup_retry_s", "Lookup retry window",
                  "A failed lookup is tried again until this much time has "
                  "passed (at boot the network can come up a few seconds late). "
                  "0 tries once.", kind="int", unit="seconds", min=0, max=15, step=1),
            Field("fence.lookup_pause_s", "Pause between lookups", "", kind="int",
                  unit="seconds", min=1, max=5, step=1),
            Field("fence.peer_probe_timeout_s", "Peer probe timeout",
                  "How long the fence waits for the other server's proxy health "
                  "address. A proxy answering there holds this server's stack; "
                  "no answer, or a gateway error (nothing behind the address), is "
                  "no evidence.", kind="int", unit="seconds", min=1,
                  max=8, step=1),
        )),
        Section("Morning check", "Prod's daily read of the standby's status file.", (
            Field("watch.status_max_age_h", "Oldest status accepted",
                  "Alert when the standby last wrote its status longer ago than "
                  "this: its sync has not run at all.", kind="int", unit="hours",
                  min=1, max=1440, step=1),
        )),
        Section("Intraday copy", "What changes during the day, copied to the "
                "standby on top of the last nightly copy. The prod-side values "
                "are read on prod. Pull every, Sets kept, Prod silent after, "
                "Clock margin and Rows the nightly check may differ are read on "
                "the standby: set those there.", (
            Field("intraday.mode", "Mode",
                  "off: nothing runs. measure: the copy is built, pulled and "
                  "checked, but a takeover does not use it. on: a takeover uses "
                  "it. Set it on prod; the standby reads it from the copy.",
                  kind="choice", choices=("off", "measure", "on")),
            Field("intraday.interval_min", "Refresh every",
                  "How often prod refreshes the copy." + _HOURLY + _UNITS, kind="int",
                  unit="minutes", min=1, max=60, step=1),
            Field("intraday.pull_interval_min", "Pull every",
                  "How often the standby fetches the copy." + _HOURLY + _ON_BOX
                  + _UNITS,
                  kind="int",
                  unit="minutes", min=1, max=30, step=1),
            Field("intraday.watch_every_min", "Check every",
                  "How often prod checks that the copy is up to date. The Status "
                  "page calls a reading older than two of these stopped."
                  + _HOURLY + _UNITS,
                  kind="int", unit="minutes", min=1, max=60, step=1),
            Field("intraday.copy_start_sec", "Refresh starts at second",
                  "The second of the minute a refresh starts, so that the "
                  "minute's gamma rows are already written." + _UNITS,
                  kind="int", unit="seconds", min=0, max=59, step=1),
            Field("intraday.copy_timeout_s", "Time limit for a refresh",
                  "A refresh running longer is stopped and prod sends an alert."
                  + _UNITS, kind="int", unit="seconds", min=60, max=3300, step=1),
            Field("intraday.pull_timeout_s", "Time limit for a pull",
                  "A pull running longer is stopped. The next one carries on "
                  "from what it fetched." + _ON_BOX + _UNITS, kind="int",
                  unit="seconds", min=300, max=7200, step=1),
            Field("intraday.offsite_timeout_s", "Time limit for a Drive copy",
                  "A Drive copy running longer is stopped and prod sends an "
                  "alert." + _UNITS, kind="int", unit="seconds", min=300,
                  max=3300, step=1),
            Field("intraday.large_store_mb", "Large store above",
                  "A store above this size is copied less often.", kind="int",
                  unit="MB", min=1, max=100000, step=1),
            Field("intraday.large_every_n_runs", "Copy a large store every",
                  "A large store is copied once in this many refreshes.",
                  kind="int", unit="runs", min=1, max=100, step=1),
            Field("intraday.rederive_window_min", "Gamma minutes checked again",
                  "How far back each refresh looks for gamma minutes that were "
                  "worked out again after they were copied.", kind="int",
                  unit="minutes", min=0, max=1440, step=1),
            Field("intraday.keep_sets", "Sets kept",
                  "How many days of copies the standby holds while its nightly "
                  "sync is failing." + _ON_BOX, kind="int", min=1, max=30, step=1),
            Field("intraday.store_timeout_s", "Time limit for one store",
                  "A store not copied within this is left for the next refresh.",
                  kind="int", unit="seconds", min=5, max=900, step=1),
            Field("intraday.backup_pages", "Pages per copy step",
                  "How much of a store is copied before pausing.", kind="int",
                  unit="pages", min=100, max=1000000, step=1),
            Field("intraday.backup_sleep_ms", "Pause between copy steps",
                  "The wait after each step, so that a copy leaves the disk to "
                  "the services. A longer pause makes each copy take longer.",
                  kind="int", unit="milliseconds", min=0, max=1000, step=1),
            Field("intraday.max_consecutive_skips", "Skips before an alert",
                  "Refreshes in a row one store may be left out before prod "
                  "sends an alert.", kind="int", min=1, max=100, step=1),
            Field("intraday.min_free_gb", "Least free disk space",
                  "Below this, a refresh writes nothing and prod sends an alert.",
                  kind="int", unit="GB", min=1, max=500, step=1),
            Field("intraday.stale_min", "Standby copy too old after",
                  "Prod alerts when the standby's copy is older than this.",
                  kind="int", unit="minutes", min=5, max=720, step=1),
            Field("intraday.peer_silent_min", "Prod silent after",
                  "The standby alerts when prod has not answered for this long."
                  + _ON_BOX, kind="int", unit="minutes", min=2, max=720, step=1),
            Field("intraday.clock_skew_min", "Clock margin",
                  "The standby refuses a copy dated further ahead of its own "
                  "clock than this." + _ON_BOX, kind="int", unit="minutes",
                  min=1, max=120, step=1),
            Field("intraday.apply_lock_wait_s", "Takeover waits for a pull",
                  "How long a takeover waits for a running pull to finish. After "
                  "that it starts from the nightly copy alone. 0 tries once."
                  + _ON_BOX, kind="int", unit="seconds", min=0, max=1800, step=1),
            Field("intraday.offsite_every_min", "Drive copy every",
                  "How often prod uploads the copy to Drive. 0 means no Drive "
                  "copy. An hour or more is rounded down to whole hours. Under "
                  "an hour, the count starts again each hour, so a value that "
                  "does not divide 60 also runs sooner at the turn of the hour."
                  + _UNITS, kind="int", unit="minutes", min=0,
                  max=1440, step=1),
            Field("intraday.offsite_max_mb", "Largest Drive copy",
                  "A larger packed copy is not uploaded, and prod sends an alert.",
                  kind="int", unit="MB", min=50, max=20000, step=1),
            Field("intraday.offsite_lock_wait_s", "Drive copy waits for a refresh",
                  "How long the Drive copy waits while the copy is being "
                  "refreshed. After that it is left for the next time. 0 tries "
                  "once.", kind="int", unit="seconds", min=0, max=600, step=1),
            Field("intraday.proof_tolerance_rows",
                  "Rows the nightly check may differ",
                  "The standby compares the day's copy with the nightly one and "
                  "alerts past this many rows." + _ON_BOX, kind="int",
                  unit="rows", min=0, max=1000000, step=1),
        )),
        Section("Servers", "Read-only here: each server's addresses are "
                "written by hand in its own config/local/standby.toml, which is "
                "not in the repository (blank means not set; the morning check "
                "alerts until they are).", (
            Field("boxes.*.ssh", "SSH names", "", kind="phrases", optional=True),
            Field("boxes.*.public_ip", "Public address", "", kind="text",
                  blank_ok=True),
            Field("boxes.*.proxy_health", "Proxy health URL", "", kind="text",
                  blank_ok=True),
            Field("boxes.*.mail_hosts", "Mail host names",
                  "Only on a server that also runs a mail server: the names its "
                  "web side answers to, served by this stack's Caddy.",
                  kind="phrases", optional=True),
            Field("boxes.*.mail_http_port", "Mail web port",
                  "The loopback port the mail server's web side listens on.",
                  kind="int", min=1024, max=65535, step=1, optional=True),
        ), readonly=True),
        Section("Neighbour apps", "Copied with the stack. Read-only here: a "
                "list in config/local would replace the whole shipped list.", (
            Field("neighbours.*.name", "Name", "", kind="text"),
            Field("neighbours.*.dir", "Folder", "", kind="text"),
            Field("neighbours.*.exclude", "Left out", "", kind="phrases",
                  optional=True),
            Field("neighbours.*.units", "Service units", "", kind="phrases",
                  optional=True),
            Field("neighbours.*.files", "Extra files", "", kind="phrases",
                  optional=True),
        ), readonly=True),
    ),
)

_SOCIAL_CARDS = ConfigFile(
    name="social_cards.toml", title="Social cards", icon="image",
    summary="The preview images drawn for each blog entry and each trade idea: "
            "how the title is fitted, how many hashtags the caption carries, and "
            "the first day a card is listed for posting. Also how the pictures for "
            "market reports and blog entries are made.",
    restart=(),
    sections=(
        Section("Cards", "", (
            Field("cards.jpeg_quality", "JPEG quality",
                  "The quality of the JPEG copy made beside each PNG.",
                  kind="int", min=50, max=100, step=1),
            Field("cards.listed_from", "Listed from",
                  "The first day (YYYY-MM-DD, Central) a card is listed. Earlier "
                  "posts keep their cards but are not offered for posting.",
                  kind="text"),
        )),
        Section("Blog title and summary", "How a blog entry's words are fitted "
                "to the card.", (
            Field("blog.title_max_px", "Largest title", "The size tried first.",
                  kind="int", unit="px", min=20, max=120, step=1),
            Field("blog.title_min_px", "Smallest title",
                  "A title that still does not fit at this size is cut with an "
                  "ellipsis.", kind="int", unit="px", min=16, max=120, step=1),
            Field("blog.title_max_lines", "Title lines", "", kind="int",
                  min=1, max=8, step=1),
            Field("blog.summary_px", "Summary size", "", kind="int", unit="px",
                  min=12, max=60, step=1),
            Field("blog.summary_max_lines", "Summary lines", "", kind="int",
                  min=1, max=8, step=1),
        )),
        Section("Caption", "", (
            Field("caption.max_hashtags", "Hashtags", "The most a caption carries.",
                  kind="int", min=0, max=15, step=1),
        )),
        Section("Report and blog pictures", "Each market report and blog entry gets a "
                "picture made from what it says. Claude plans it, a second Claude looks "
                "at it and checks it against the text, and a picture that does not pass "
                "is made again with the notes. A market report has one fixed "
                "layout, and its figures are read from the report by the app.", (
            Field("pictures.enabled", "Make pictures",
                  "Off: every report and entry gets the plain card.", kind="bool"),
            Field("pictures.model", "Maker's model", "", kind="text"),
            Field("pictures.check_model", "Checker's model", "", kind="text"),
            Field("pictures.rounds", "Tries",
                  "How many pictures the checker may look at before the plain card is used.",
                  kind="int", min=1, max=6, step=1),
            Field("pictures.timeout_sec", "Longest answer",
                  "How long one question to Claude may take.", kind="int", unit="s",
                  min=30, max=900, step=10),
            Field("pictures.max_text_chars", "Text read",
                  "The most of a report or entry that is read.", kind="int",
                  unit="characters", min=5000, max=200000, step=1000),
            Field("pictures.hold_min", "Longest wait",
                  "A report's page, and a new entry's place in the Blog list, wait this "
                  "long for the picture and then go ahead with the plain card.",
                  kind="int", unit="min", min=1, max=40, step=1),
        )),
        Section("Company logos", "The logo on a trade idea card, from Wikimedia Commons, "
                "public domain files only. Without one the card shows the company's name.", (
            Field("logos.enabled", "Show logos", "", kind="bool"),
            Field("logos.keep_days", "Keep a logo", "Then it is looked up again.",
                  kind="int", unit="days", min=1, max=365, step=1),
            Field("logos.retry_days", "Try again",
                  "How long a company with no logo is left alone.", kind="int",
                  unit="days", min=1, max=365, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# Facebook and Instagram posting — config/meta_post.toml
# ─────────────────────────────────────────────────────────────────────────────
_META_POST = ConfigFile(
    name="meta_post.toml", title="Facebook and Instagram", icon="share",
    summary="How the trade ideas and market reports are posted to the Facebook "
            "Page and the Instagram account: which posts, how many a day, the "
            "hashtags and the caption's wording. The account ids, the access "
            "token and the on and dry-run switches are in "
            "shared/notifications.json, not here.",
    restart=(OPTIONS,),
    sections=(
        Section("What posts", "", (
            Field("kinds.trade_idea", "Trade ideas", "Post each hourly trade idea.",
                  kind="bool"),
            Field("kinds.report", "Market reports", "Post each market report.",
                  kind="bool"),
        )),
        Section("Facebook", "", (
            Field("facebook.enabled", "Post to Facebook", "", kind="bool"),
            Field("facebook.daily_cap", "Posts a day",
                  "The most posts in a Central day.", kind="int", min=0, max=100, step=1),
            Field("facebook.max_tags", "Hashtags",
                  "The most a post carries, the symbol's own and #neuralstrike included.",
                  kind="int", min=0, max=10, step=1),
        )),
        Section("Instagram", "", (
            Field("instagram.enabled", "Post to Instagram", "", kind="bool"),
            Field("instagram.daily_cap", "Posts a day",
                  "The most posts in a Central day. Instagram allows 100.",
                  kind="int", min=0, max=100, step=1),
            Field("instagram.max_tags", "Hashtags",
                  "The most a caption carries, the symbol's own and #neuralstrike included. "
                  "Instagram allows 5.", kind="int", min=0, max=5, step=1),
            Field("instagram.max_chars", "Caption length",
                  "A longer caption is cut in its text, never in the address or "
                  "the hashtags. Instagram allows 2,200.",
                  kind="int", unit="characters", min=300, max=2200, step=10),
        )),
        Section("Hashtags", "Added after the symbol's own tag, in order, up to "
                "each network's limit.", (
            Field("hashtags.instagram.trade_idea", "Instagram, trade ideas", "",
                  kind="phrases"),
            Field("hashtags.instagram.report", "Instagram, market reports", "",
                  kind="phrases"),
            Field("hashtags.facebook.trade_idea", "Facebook, trade ideas", "",
                  kind="phrases"),
            Field("hashtags.facebook.report", "Facebook, market reports", "",
                  kind="phrases"),
        )),
        Section("Instagram caption", "Instagram does not make a link in a caption "
                "work, so the caption writes the page's address out and points at "
                "the profile's link.", (
            Field("caption.link_line_idea", "Trade idea line",
                  "{address} is the trade's page, written without https://.",
                  kind="text"),
            Field("caption.link_line_report", "Market report line",
                  "{address} is the report's page.", kind="text"),
            Field("caption.bio_line", "Profile link line",
                  "Empty for none.", kind="text", blank_ok=True),
        )),
        Section("Graph API", "Meta's API. Change the version when Meta retires "
                "the one set here.", (
            Field("graph.version", "Version", "For example v26.0.", kind="text"),
            Field("graph.timeout_sec", "Request deadline", "", kind="int",
                  unit="seconds", min=5, max=120, step=1),
            Field("graph.ig_poll_tries", "Instagram checks",
                  "How often an uploaded image is checked before it is published.",
                  kind="int", min=1, max=20, step=1),
            Field("graph.ig_poll_sec", "Seconds between checks", "", kind="int",
                  unit="seconds", min=1, max=30, step=1),
        )),
    ),
)


# ─────────────────────────────────────────────────────────────────────────────
# The Macro Board's ETF hover card — config/etf_holdings.toml
# ─────────────────────────────────────────────────────────────────────────────
_ETF_HOLDINGS = ConfigFile(
    name="etf_holdings.toml", title="Fund holdings", icon="pie_chart",
    summary="The top holdings a fund tile on the Macro Board shows on hover, "
            "each with its price and move from the previous close.",
    # The market service reads this file on every refresh.
    restart=(),
    caution="The lists are kept by hand: Schwab does not publish what a fund "
            "holds. Update the date below when you check them.",
    sections=(
        Section("Card", "", (
            Field("enabled", "Holdings card on",
                  "Off takes the card off every tile within a refresh; the tile "
                  "then shows its one-line name again.", kind="bool"),
            Field("top_n", "Holdings shown per fund", "", kind="int",
                  min=1, max=10, step=1),
            Field("as_of", "Lists last checked",
                  "Printed on every card. Change it when you update the lists.",
                  kind="date"),
            Field("rth_refresh_sec", "Reprice during the session every",
                  "One quote request for every holding at once.",
                  kind="int", unit="sec", min=3, max=3600, step=1),
            Field("offhours_refresh_sec", "Reprice outside the session every", "",
                  kind="int", unit="sec", min=15, max=86400, step=15),
            Field("stale_after_h", "Show no move for a line idle longer than",
                  "A thin over-the-counter line can report a large move against "
                  "a close months old. Past this, the card shows the day it last "
                  "traded instead.", kind="int", unit="hours", min=1, max=720, step=1),
        )),
        Section("Funds", "Each fund's holdings, largest first, by the ticker "
                "Schwab quotes. A foreign company is its US ADR or OTC line.", (
            Field("funds.*", "", "", kind="symbols"),
        )),
        Section("Names", "The name printed beside each ticker.", (
            Field("names.*", "", "", kind="text"),
        )),
        Section("Notes", "A line printed on a fund's card instead of, or above, "
                "its holdings.", (
            Field("notes.*", "", "", kind="text"),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The Macro Board's new highs / lows — config/new_highs.toml
# ─────────────────────────────────────────────────────────────────────────────
_PORTFOLIO = ConfigFile(
    name="portfolio.toml", title="Portfolio", icon="account_balance_wallet",
    summary="How often your positions are read again from Schwab, the order "
            "the Portfolio page's Holdings tab shows your "
            "accounts in, the notice when an option trade nears its stop, and the "
            "Progress column.",
    # The portfolio service reads this file on every account fetch.
    restart=(),
    sections=(
        Section("Refresh", "How often your positions are read again from "
                "Schwab. A trade you open or close shows at the next read; the "
                "page's Refresh button reads at once. Prices do not wait for "
                "it: they arrive on the streams.", (
            Field("refresh.positions_sec", "In market hours, every",
                  "Each read is a few Schwab requests. The price streams "
                  "restart only when a position opens or closes.",
                  kind="int", unit="s", min=30, max=3600, step=30),
            Field("refresh.offhours_sec", "Outside market hours, every",
                  "Evenings, weekends and holidays, when little changes.",
                  kind="int", unit="s", min=60, max=86400, step=60),
            Field("refresh.accounts_sec", "Account list kept for",
                  "The list of your linked accounts is read again after this "
                  "long, or at once when a read fails. A newly linked account "
                  "shows within this time.",
                  kind="int", unit="s", min=60, max=86400, step=60),
        )),
        Section("Holdings", "One card per account, in Schwab's own order.", (
            Field("holdings.last", "Accounts shown last",
                  "An account whose name holds one of these as a whole word, "
                  "in any letter case, is shown after the others: IRA matches "
                  "Roth IRA. The names are the ones you gave your accounts for "
                  "live orders. Leave it empty to keep Schwab's order.",
                  kind="phrases", optional=True),
            Field("holdings.combine", "Show a butterfly, iron condor or backspread as one row",
                  "Two spreads that are one trade become one row: a debit and "
                  "a credit spread sharing their short strike is a butterfly, "
                  "a put and a call credit spread an iron condor. Short one "
                  "and long two further out is a backspread. Progress, "
                  "the stop notices and Rescue then read it as one trade, and "
                  "a stop order on just one of the two spreads no longer "
                  "matches it.", kind="bool"),
            Field("holdings.lots_lookback_days", "Fills read to split a shared leg",
                  "A contract held in two spreads is split between them by "
                  "when each part was opened, at its own price. This many days "
                  "of the account's fills are read to tell; a contract opened "
                  "earlier is split by contract count.",
                  kind="int", unit="days", min=1, max=365, step=1),
        )),
        Section("Stop notices", "A push when an open option trade in a Schwab "
                "account is close to its stop, a second when it is through "
                "it, and one when a stop order fills. It only tells you: "
                "nothing is sent to Schwab. The stop is "
                "your working stop order at Schwab, read from the account. "
                "Regular session only. The channels are the Portfolio stop row on Settings → "
                "General.", (
            Field("stop_alerts.enabled", "Send stop notices", "", kind="bool"),
            Field("stop_alerts.skip", "Accounts not watched",
                  "An account whose name holds one of these as a whole word is "
                  "left out. Leave it empty to watch every account.",
                  kind="phrases", optional=True),
            Field("stop_alerts.stop", "Which stop",
                  "schwab is your working stop order at Schwab: the app reads "
                  "each watched account's orders and takes the stop order "
                  "whose legs are exactly the trade's. The others are worked "
                  "out from the price the trade opened at and the ThinkorSwim "
                  "order percentages: fixed sits at the stop percentage, "
                  "trailing follows the best mark seen by the trail "
                  "percentage (an estimate), thinkorswim is whichever of the "
                  "two your ThinkorSwim orders use.",
                  kind="choice",
                  choices=("schwab", "thinkorswim", "fixed", "trailing")),
            Field("stop_alerts.fallback", "A trade with no stop order",
                  "Only with Which stop on schwab. A trade with no working "
                  "stop order is judged against this computed stop, and the "
                  "notice says so. none leaves it unjudged.",
                  kind="choice",
                  choices=("none", "thinkorswim", "fixed", "trailing")),
            Field("stop_alerts.near_pct", "Close to the stop",
                  "The first notice goes out when this much or less of the "
                  "way from the opening (or best) price to the stop is left.",
                  kind="float", unit="%", min=1, max=90, step=1),
            Field("stop_alerts.interval_sec", "Check every",
                  "The marks arrive on the option stream; a check makes no "
                  "Schwab call, except that the orders are read once more "
                  "before a notice goes out.", kind="int", unit="s", min=2, max=300, step=1),
            Field("stop_alerts.confirm_sec", "Hold before a notice",
                  "The mark must stay close to, or through, the stop this "
                  "long. 0 sends on the first check.",
                  kind="int", unit="s", min=0, max=600, step=5),
            Field("stop_alerts.orders_sec", "Read the orders every",
                  "How often each watched account's orders are read from "
                  "Schwab in the session: one request per account. A stop you "
                  "place or move is picked up at the next read. Outside the "
                  "session they are read as often as the positions are.",
                  kind="int", unit="s", min=15, max=900, step=5),
            Field("stop_alerts.orders_lookback_days", "Orders entered within",
                  "A stop order entered longer ago than this is not found. "
                  "Schwab limits how far back its order list goes.",
                  kind="int", unit="days", min=1, max=365, step=1),
        )),
        Section("Trade progress", "The Progress column of each account's "
                "Options table, which says how every open option trade is doing: where its "
                "price stands between the price it opened at, its target "
                "(the ThinkorSwim order page's target percentage) and its "
                "stop (the one the stop notice uses). It describes; it "
                "recommends nothing.", (
            Field("progress.enabled", "Show Trade progress", "", kind="bool"),
            Field("progress.near_target_pct", "Near target from",
                  "This much of the way from the opening price to the target.",
                  kind="float", unit="%", min=1, max=99, step=1),
            Field("progress.flat_pct", "Little change under",
                  "Under this much of the way to the target or to the stop, "
                  "the trade has hardly moved.",
                  kind="float", unit="%", min=0, max=50, step=1),
            Field("progress.at_risk_pct", "At risk from",
                  "This much of the way from the opening price to the stop.",
                  kind="float", unit="%", min=1, max=99, step=1),
            Field("progress.late_dte", "Little time left",
                  "A losing trade with this many days or fewer to expiration "
                  "is At risk whatever the distance to its stop.",
                  kind="int", unit="days", min=0, max=60, step=1),
            Field("progress.notify", "Push when the progress changes",
                  "One push when a trade's progress changes to one of the "
                  "words below, in the regular session, for the accounts the "
                  "stop notice watches. A trade first seen already At risk "
                  "is pushed too. The channels are the Portfolio trade "
                  "progress row on Settings → General.", kind="bool"),
            Field("progress.notify_verdicts", "Push for these",
                  "Any of: Target reached, Near target, On track, Little "
                  "change, Behind, At risk, Past its stop. Past its stop is "
                  "left out as shipped because the stop notice already says "
                  "it. Each is sent once per trade per session.",
                  kind="phrases", optional=True),
            Field("progress.notify_hold_sec", "Hold before the push",
                  "The new progress must stay this long, so a price sitting "
                  "on a line does not send.",
                  kind="int", unit="s", min=0, max=3600, step=5),
        )),
        Section("Rescue button", "A Rescue button at the far right of an "
                "option trade's row on the Holdings tab. It opens the rescue "
                "choices for that trade, each with a ThinkorSwim order to "
                "copy. Nothing is sent to Schwab.", (
            Field("rescue.enabled", "Show the Rescue button", "", kind="bool"),
            Field("rescue.verdicts", "Show it when the progress is",
                  "Any of: Target reached, Near target, On track, Little "
                  "change, Behind, At risk, Past its stop.",
                  kind="phrases", optional=True),
        )),
        Section("Chance thermometer", "The Review button shows the largest of "
                "three chances: assignment, the stop reached first, the target "
                "reached first. Estimates from the trade's own option prices.", (
            Field("chances.enabled", "Show the chances",
                  "Off, the button reads Review.", kind="bool"),
            Field("chances.refresh_sec", "Work them out again every",
                  "At once when the trade's stop or target moves.",
                  kind="int", unit="s", min=5, max=3600, step=5),
        )),
        Section("Scheduled summary", "One push listing every open option "
                "trade and how it is doing, worst first, with its open profit "
                "or loss. Trading days only, for the accounts the stop notice "
                "watches. The channels are the Portfolio summary row on "
                "Settings → General.", (
            Field("digest.enabled", "Send the summary", "", kind="bool"),
            Field("digest.after_open_min", "Minutes after the open",
                  "One number per summary: 30 is 09:00 Central.",
                  kind="numbers", unit="min", min=0, max=390),
            Field("digest.before_close_min", "Minutes before the close",
                  "One number per summary, counted from the day's own close: "
                  "30 is 14:30 Central, or 11:30 on a half day.",
                  kind="numbers", unit="min", min=0, max=390),
            Field("digest.grace_min", "Send late by up to",
                  "A summary that could not be sent on time (a restart, Schwab "
                  "not answering) still goes out this late, then is skipped.",
                  kind="int", unit="min", min=1, max=120, step=1),
        )),
        Section("Review button", "A Review button on every option trade's "
                "row on the Holdings tab. The app prices the moves for the "
                "trade and Claude picks from them; every figure is the app's. "
                "One Claude call per click. Nothing is sent to Schwab.", (
            Field("review.enabled", "Show the Review button", "", kind="bool"),
            Field("review.model", "Claude model", "The current Sonnet. A larger "
                  "model costs more per click.", kind="text"),
            Field("review.engine", "Run it on", "claude_code: your Claude "
                  "subscription, falling back to the API key; api: the API key "
                  "only.", kind="choice", choices=("claude_code", "api")),
            Field("review.max_picks", "Moves Claude may pick", "",
                  kind="int", min=1, max=5, step=1),
            Field("review.news_days", "Headlines from the last", "",
                  kind="int", unit="days", min=1, max=14, step=1),
            Field("review.news_max", "At most this many headlines", "",
                  kind="int", min=0, max=10, step=1),
            Field("review.roll_steps", "Roll toward the price by up to",
                  "Spread widths for a spread, steps for a single option.",
                  kind="int", unit="widths", min=1, max=3, step=1),
        )),
        Section("Coming up", "What is ahead for each open option trade: an "
                "earnings report before it expires, an ex-dividend date for a "
                "trade short a call, a short leg that could be assigned, and "
                "a pin on expiration day. It only tells. The channels are the "
                "Portfolio trade events row on Settings → General.", (
            Field("events.enabled", "Watch for these", "", kind="bool"),
            Field("events.notify", "Push a warning",
                  "One push per warning (an assignment or pin: once per "
                  "session), in the regular session, for the accounts the "
                  "stop notice watches.", kind="bool"),
            Field("events.earnings_days", "Earnings warning from",
                  "Warn when the report is this many days away or fewer.",
                  kind="int", unit="days", min=0, max=60, step=1),
            Field("events.dividend_days", "Dividend warning from",
                  "Warn when the ex-dividend date is this close and a short "
                  "call could be assigned for it.",
                  kind="int", unit="days", min=0, max=60, step=1),
            Field("events.assign_dte", "Assignment: days left",
                  "Warn about a short leg in the money with this many days or "
                  "fewer left.", kind="int", unit="days", min=0, max=60, step=1),
            Field("events.assign_time_value", "Assignment: time value left",
                  "Warn about a short leg in the money with this much time "
                  "value or less, per share, whatever the days left.",
                  kind="money", min=0, max=50, step=0.01),
            Field("events.pin_pct", "Pin distance",
                  "On expiration day, warn when the stock is within this much "
                  "of a short strike.",
                  kind="float", unit="%", min=0, max=10, step=0.1),
            Field("events.notify_hold_sec", "Hold before the push",
                  "A warning must hold this long before it is pushed.",
                  kind="int", unit="s", min=0, max=3600, step=5),
            Field("events.price_max_age_sec", "Oldest stock price used",
                  "In the session, a stock price older than this is treated "
                  "as no price.", kind="int", unit="s", min=30, max=86400, step=30),
            Field("events.calendar_sec", "Re-read the calendars every",
                  "The earnings and dividend calendars are local files.",
                  kind="int", unit="s", min=10, max=86400, step=10),
            Field("events.calendar_max_age_days", "Oldest calendar used",
                  "A calendar not refreshed for longer than this is treated "
                  "as knowing no dates.",
                  kind="int", unit="days", min=1, max=60, step=1),
            Field("events.no_earnings", "Funds",
                  "These report no earnings, so nothing is said about theirs.",
                  kind="symbols"),
        )),
    ),
)

_NEW_HIGHS = ConfigFile(
    name="new_highs.toml", title="New highs / lows", icon="trending_up",
    summary="How many US-listed stocks made a new 52, 13 and 4-week high and "
            "low today, shown in the Macro Board's top bar.",
    # The market service reads this file on every refresh.
    restart=(),
    caution="TradingView's screener address is unofficial: it can change or "
            "stop answering without notice.",
    sections=(
        Section("Counts", "13 wk is TradingView's 3-month window and 4 wk its "
                "1-month window.", (
            Field("enabled", "New highs / lows on",
                  "Off takes the counts off the board within a refresh.", kind="bool"),
            Field("exchanges", "Exchanges counted",
                  "AMEX is NYSE American. Each company's main listing counts once.",
                  kind="phrases"),
            Field("min_price", "Count only stocks priced at least",
                  "Most new lows are stocks under $5. 0 counts every price.",
                  kind="money", min=0, max=1000, step=1),
            Field("rth_refresh_sec", "Refresh during the session every",
                  "Each refresh is 7 small requests to TradingView.",
                  kind="int", unit="sec", min=15, max=3600, step=15),
            Field("data_delay_min", "TradingView's figures run behind by",
                  "Without a TradingView sign-in its screener is 15 minutes late: "
                  "until then it has no bar for today and every count reads 0. "
                  "The refreshes start this long after the open and run this long "
                  "past the close. 0 starts at the open.",
                  kind="int", unit="min", min=0, max=60, step=1),
            Field("after_close_min", "Settle the day this long after the delayed close",
                  "One last refresh once the delayed figures reach the close, then "
                  "the counts hold until the next open. Keep it under Breadth's "
                  "settle time, which records the day's counts.",
                  kind="int", unit="min", min=0, max=120, step=1),
            Field("timeout_sec", "Wait for each answer up to", "",
                  kind="int", unit="sec", min=2, max=60, step=1),
            Field("retry_sec", "Try a failed refresh again after", "",
                  kind="int", unit="sec", min=15, max=3600, step=15),
            Field("list_max", "List the stocks behind each count, up to",
                  "Hover a count for its sectors, click a sector for its stocks. "
                  "0 lists none.", kind="int", unit="stocks", min=0, max=5000, step=100),
            Field("url", "Screener address", "", kind="text"),
        )),
        Section("Public board", "", (
            Field("public.show", "Show on the public Macro Board",
                  "Off takes the counts off the public site only.", kind="bool"),
        )),
        Section("Industry → sector", "Hover a count for its stocks by sector: the "
                "11 GICS sectors. TradingView gives each stock an industry; each "
                "row here names the sector that industry is counted in. An "
                "industry with no row is listed as Unclassified.", (
            Field("gics.*", "", "", kind="sector", choices=GICS_SECTORS),
        )),
    ),
)

_MARKET_CHARTS = ConfigFile(
    name="market_charts.toml", title="Tile charts", icon="candlestick_chart",
    summary="The TradingView chart that opens when you hover a Macro Board tile: "
            "whether it shows, how it looks, and which symbol each tile draws.",
    # market_svc reads this file on every poll.
    restart=(),
    caution="TradingView's free widget runs about 15 minutes behind, stocks and "
            "funds included. Futures and CBOE indices never embed: they show "
            "text and Expand only.",
    sections=(
        Section("Chart", "", (
            Field("enabled", "Chart on hover", "Off turns the hover chart off.",
                  kind="bool"),
            Field("interval", "Minutes per bar", "",
                  kind="choice", choices=("1", "5", "15", "30", "60")),
            Field("theme", "Theme", "", kind="choice", choices=("dark", "light")),
            Field("hover_delay_ms", "Open after the pointer rests for",
                  "0 opens at once.", kind="int", unit="ms", min=0, max=5000, step=50),
            Field("timezone", "Clock", "A time zone name, such as America/Chicago.",
                  kind="text"),
        )),
        Section("Link only", "Tiles whose chart opens only through Expand: "
                "TradingView's free widget refuses these symbols (exchange "
                "licensing), though tradingview.com charts them. Same keys as "
                "Symbols.", (
            Field("link_only", "Expand only", "One tile key per line.",
                  kind="phrases"),
        )),
        Section("Symbols", "Per tile: the TradingView name its chart draws. The "
                "key is the tile's name, or the root for a future (/ES). A "
                "stock or ETF needs no row. Blank means no chart.", (
            Field("symbols.*", "", "", kind="text", blank_ok=True),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The overnight reading — config/overnight.toml
# ─────────────────────────────────────────────────────────────────────────────
_OVERNIGHT = ConfigFile(
    name="overnight.toml", title="Overnight reading", icon="nights_stay",
    summary="The line the Desk and the Sentiment page show from the overnight "
            "start to the open: the move since the close, how wide the night has "
            "been, and which way it went.",
    # The market service reads this file at each refresh.
    restart=(),
    sections=(
        Section("The reading", "It feeds nothing: not the sentiment score, the "
                "trend, the regime, an alert or a paper trade. When the night starts "
                "is the pre-market and overnight times under Sessions.", (
            Field("enabled", "Overnight reading on",
                  "Off takes the line down within a minute.", kind="bool"),
            Field("stocks", "Shown beside /ES", "", kind="symbols"),
            Field("refresh_min", "New reading every", "",
                  kind="int", unit="min", min=1, max=60, step=1),
            Field("settle_sec", "Wait after the clock mark",
                  "So the last bar is complete, and past the first minute of the "
                  "hour, when Schwab refuses calls.",
                  kind="int", unit="sec", min=0, max=240, step=10),
            Field("retry_sec", "Try a failed refresh again after", "",
                  kind="int", unit="sec", min=15, max=3600, step=15),
            Field("stale_after_min", "Grey a reading older than", "",
                  kind="int", unit="min", min=5, max=240, step=5),
            Field("stock_max_age_min", "Leave out a stock not traded for",
                  "Many funds do not trade overnight and still quote their evening price.",
                  kind="int", unit="min", min=5, max=720, step=5),
            Field("futures.bars_roll_days", "Futures bars change contract",
                  "Days before expiry that Schwab's /ES bars move to the next "
                  "contract. No /ES move is shown that night.",
                  kind="int", unit="days", min=0, max=30, step=1),
        )),
        Section("Night's range", "Quiet, Usual or Wide against the nights before, "
                "read to the same hour.", (
            Field("range.nights", "Compare with this many nights", "",
                  kind="int", unit="nights", min=5, max=60, step=1),
            Field("range.min_nights", "No word with fewer than", "",
                  kind="int", unit="nights", min=3, max=60, step=1),
            _pct("range.quiet_below", "Quiet when wider than less than",
                 "Of the nights compared with. Must be below Wide."),
            _pct("range.wide_above", "Wide when wider than more than",
                 "Of the nights compared with."),
        )),
        Section("Path", "Rising, Falling or Sideways.", (
            _pct("path.share", "Net move at least this share of the range",
                 "Less than this is Sideways."),
            Field("path.min_move_pct", "And at least", "A smaller move is Sideways.",
                  kind="float", unit="%", min=0, max=5, step=0.05),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The daily breadth history — config/breadth.toml
# ─────────────────────────────────────────────────────────────────────────────
_BREADTH = ConfigFile(
    name="breadth.toml", title="Breadth history", icon="stacked_line_chart",
    summary="The daily record of market breadth: advancers and decliners, up and "
            "down volume, new highs and lows. Kept forever.",
    # The market service reads this file at each check.
    restart=(),
    sections=(
        Section("Each session", "The day is written from the closing quotes, then "
                "corrected from Schwab's daily history the next morning.", (
            Field("enabled", "Breadth history on",
                  "Off stops the daily row and its correction. The history stays.",
                  kind="bool"),
            Field("settle_min", "Write the day this long after the close",
                  "Later than the new highs and lows settle, so the day's counts are final.",
                  kind="int", unit="min", min=11, max=120, step=1),
            Field("correct_at", "Correct the previous session from", "Central time.",
                  kind="time"),
            Field("correct_until", "Stop trying to correct it at", "Central time.",
                  kind="time"),
            Field("retry_min", "Try a failed write again after", "",
                  kind="int", unit="min", min=5, max=240, step=5),
            Field("tolerance_pct", "Flag a correction that moves a value by more than",
                  "Counted on the Status card, so a quote that was not the close is seen.",
                  kind="float", unit="%", min=0.1, max=50, step=0.1),
            Field("min_issues", "Need at least this many advancers and decliners",
                  "Fewer at the close is a broken feed, not a real session.",
                  kind="int", unit="stocks", min=0, max=5000, step=100),
        )),
        Section("Loading history", "", (
            Field("history_years", "Years of history to load", "Schwab serves 20.",
                  kind="int", unit="years", min=1, max=20, step=1),
            Field("timeout_sec", "Wait for each history answer up to", "",
                  kind="int", unit="sec", min=5, max=120, step=1),
        )),
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
# The X accounts feed — config/xfeed.toml
# ─────────────────────────────────────────────────────────────────────────────
# xfeed_svc re-reads the file (mtime-cached) on every poller tick, so a saved
# change applies on the next tick with no restart - EXCEPT [fxembed]: the
# FxEmbed client is built once from a config snapshot (runtime.get), so those
# keys need an xfeed_svc restart.
_XFEED = ConfigFile(
    name="xfeed.toml", title="X feed", icon="alternate_email",
    summary="How the X accounts feed polls the FxEmbed API, what its page shows, "
            "and what it sends to Discord.",
    restart=(),
    sections=(
        Section("FxEmbed API", "The public service the feed reads each account's posts from.", (
            Field("fxembed.base_url", "API address", "", kind="text"),
            Field("fxembed.user_agent", "User-Agent", "Sent with every request.", kind="text"),
            Field("fxembed.timeout_s", "Request timeout", "", kind="int", unit="s", min=1, max=120, step=1),
            Field("fxembed.not_found_retries", "Retries on a 404",
                  "A 404 for a real account is retried this many times before it is counted.",
                  kind="int", min=0, max=10, step=1),
            Field("fxembed.retry_delay_s", "Delay between retries", "", kind="float", unit="s", min=0, max=30, step=0.1),
            Field("fxembed.max_body_kb", "Largest answer read",
                  "Past this the poll counts as an error instead of reading on.",
                  kind="int", unit="KB", min=64, max=65536, step=64),
        ), restart=(XFEED,)),
        Section("Poller", "How often and how patiently the accounts are read.", (
            Field("poller.interval_s", "Poll every", "Below 30 seconds is read as 30.",
                  kind="int", unit="s", min=30, max=3600, step=1),
            Field("poller.account_gap_s", "Gap between accounts", "", kind="float", unit="s", min=0, max=60, step=0.1),
            Field("poller.page_gap_s", "Gap between pages", "", kind="float", unit="s", min=0, max=60, step=0.1),
            Field("poller.max_pages", "Most pages per account", "", kind="int", min=1, max=100, step=1),
            Field("poller.backoff_s", "Backoff after a failure",
                  "Seconds waited after the first, second and later failures in a row.",
                  kind="numbers", unit="s", min=1, max=3600),
            Field("poller.not_found_limit", "Not-found limit",
                  "Consecutive not-found polls before an account is marked missing.",
                  kind="int", min=1, max=20, step=1),
            Field("poller.live_slack_min", "Old-post slack", "", kind="int", unit="min", min=0, max=1440, step=1),
            Field("poller.recent_factor", "Live window", "An account's new posts are live (marked NEW) when its "
                  "last good poll is within this many times the gap between two of its polls: the "
                  "interval plus how long the last pass over every account took.",
                  kind="int", unit="intervals", min=1, max=20, step=1),
            Field("poller.tick_s", "Scheduler tick", "", kind="int", unit="s", min=1, max=60, step=1),
        )),
        Section("Views", "What the service publishes to the page.", (
            Field("views.latest_rows", "Latest posts", "", kind="int", unit="rows", min=10, max=5000, step=10),
            Field("views.query_limit_max", "Largest query", "", kind="int", unit="rows", min=10, max=10000, step=10),
            Field("views.top_tickers", "Top tickers", "", kind="int", min=1, max=50, step=1),
            Field("views.answer_ttl_s", "Answer kept for", "", kind="int", unit="s", min=10, max=3600, step=1),
            Field("views.group_name_max", "Longest group name", "", kind="int", unit="chars", min=5, max=100, step=1),
        )),
        Section("Page", "How the X Feed page behaves.", (
            Field("page.new_highlight_s", "Highlight new posts for", "", kind="int", unit="s", min=0, max=3600, step=1),
            Field("page.answer_poll_s", "Check for an answer every", "", kind="float", unit="s", min=0.05, max=5, step=0.05),
            Field("page.answer_timeout_s", "Give up waiting after", "", kind="int", unit="s", min=1, max=120, step=1),
        )),
        Section("Public site", "Which accounts the public X Feed (live.neuralstrike.co/x-feed) shows. "
                "The private page always shows every account.", (
            Field("public.enabled", "Publish posts",
                  "Off: the public page shows no posts at all.", kind="bool"),
            Field("public.groups", "Groups shown",
                  "Account group names, any case. * is every watched account.", kind="phrases"),
            Field("public.ungrouped", "Also accounts in no group",
                  "Used only when Groups shown names groups rather than *.", kind="bool"),
        )),
        Section("Retention", "How long the feed keeps the posts it has read.", (
            Field("retention.posts_days", "Keep posts for",
                  "Older posts are deleted for good, at most once an hour. "
                  "0 keeps every post.",
                  kind="int", unit="days", min=0, max=36500, step=1),
        )),
        Section("Discord", "The feed's new posts, the same ones the app gets on each poll, sent "
                "to a Discord channel, each once, as a link Discord draws the post from. Never an "
                "account's first page when it is added. The channel's webhook is set on the server, "
                "in shared/notifications.json as routes.x_feed.discord; with none there nothing is "
                "sent. Settings → General → X feed posts → Discord also stops it.", (
            Field("discord.enabled", "Send to Discord", "Ships off.", kind="bool"),
            Field("discord.groups", "Groups sent",
                  "Account group names, any case. * is every watched account.", kind="phrases"),
            Field("discord.ungrouped", "Also accounts in no group",
                  "Used only when Groups sent names groups rather than *.", kind="bool"),
            Field("discord.types", "Kinds of post",
                  "Any of post, reply (an account replying to its own thread) and repost.",
                  kind="phrases"),
            Field("discord.link_host", "Link address",
                  "The FxEmbed host each link is written on: fixupx.com or fxtwitter.com. "
                  "Discord draws the post from it.", kind="text"),
            Field("discord.max_per_poll", "Most posts from one poll",
                  "From one account's poll; the rest are not sent.", kind="int", min=1, max=100, step=1),
            Field("discord.send_gap_s", "Gap between posts",
                  "Discord allows a webhook about 30 messages a minute.",
                  kind="float", unit="s", min=0.5, max=60, step=0.5),
            Field("discord.max_retries", "Retries",
                  "After a rate limit (429), a server error or no answer.", kind="int", min=0, max=10, step=1),
            Field("discord.timeout_s", "Request timeout", "", kind="int", unit="s", min=1, max=60, step=1),
            Field("discord.queue_max", "Most posts waiting",
                  "Past it a new post is not sent.", kind="int", min=1, max=5000, step=1),
            Field("discord.max_age_min", "Oldest post sent",
                  "A post that appeared longer ago than this is not sent: after an outage the "
                  "catch-up's old posts stay in the app only. 0 sends them all.",
                  kind="int", unit="min", min=0, max=10080, step=5),
            Field("discord.keep_days", "Sent record kept for",
                  "The record that stops a post being sent twice.",
                  kind="int", unit="days", min=1, max=3650, step=1),
        )),
    ),
)

# Symbol Snapshot — config/symbol_snapshot.toml
# ─────────────────────────────────────────────────────────────────────────────
# The page and its data route read it per request; trade_svc and market_svc
# resolve it in their loops, so [refresh] and [scope] apply after a restart.
_SYMBOL_SNAPSHOT = ConfigFile(
    name="symbol_snapshot.toml", title="Symbol Snapshot", icon="dashboard",
    summary="Which held symbols get a tile on the Symbol page, when their "
            "stored company figures refresh, and how often a board updates.",
    restart=("trade_svc", "market_svc"),
    sections=(
        Section("Scope", "Every symbol the app holds gets a tile, except these.", (
            Field("scope.exclude", "Symbols left out",
                  "Held symbols with no tile and no board.", kind="symbols"),
        )),
        Section("Tiles", "Which kinds of held symbol get a tile. A kind left "
                "out has no tile; its board still opens from a link elsewhere "
                "in the app.", (
            Field("tiles.kinds", "Kinds shown",
                  "Any of stock, fund, index, future. Ships as stock only.",
                  kind="phrases", restart=()),
        )),
        Section("Stored figures", "Company profile, financials and price "
                "performance are pulled once per trading day, so opening a "
                "board makes no Schwab call.", (
            Field("refresh.enabled", "Daily refresh",
                  "Off leaves the stored figures as they are.", kind="bool"),
            Field("refresh.at", "Refresh at", "Central time, trading days.",
                  kind="time"),
            Field("refresh.retry_min", "Retry after",
                  "Wait after a pull that stored nothing.", kind="int",
                  unit="min", min=1, max=1440, step=1),
            Field("refresh.financials_after_days", "Financials refetched after",
                  "A stock's filed financials are fetched again once this old.",
                  kind="int", unit="days", min=1, max=365, step=1),
            Field("performance.periods_days", "Performance periods",
                  "Trading-day periods on the price performance card a fund "
                  "or an index shows.", kind="numbers", unit="days",
                  min=1, max=2520),
        )),
        Section("Board", "What one symbol's board shows and how often it asks "
                "for new figures.", (
            Field("board.poll_sec", "Update every", "", kind="int", unit="s",
                  min=1, max=3600, step=1, restart=()),
            Field("board.signals_shown", "Signals on the price stage",
                  "Best score first.", kind="int", min=0, max=6, step=1,
                  restart=()),
            Field("board.alerts_shown", "Flow alerts listed", "Newest first.",
                  kind="int", min=0, max=6, step=1, restart=()),
            Field("board.revenue_years", "Years of revenue drawn",
                  "Besides the trailing twelve months.", kind="int", min=1,
                  max=10, step=1, restart=()),
        )),
        Section("Gamma terrain", "The board's stage drawn as a terrain: price "
                "across, days to expiration into the depth, net dealer gamma "
                "as the height. Built from the chains each scan already "
                "fetches, so it adds no Schwab call.", (
            Field("terrain.enabled", "Draw the terrain",
                  "Off keeps the flat stage with its four upright panes.",
                  kind="bool", restart=("options_svc",)),
            Field("terrain.band_pct", "Price span",
                  "The terrain covers the price plus and minus this.",
                  kind="int", unit="%", min=5, max=50, step=1,
                  restart=("options_svc",)),
            Field("terrain.bins", "Price steps", "Across that span.",
                  kind="int", min=21, max=121, step=2,
                  restart=("options_svc",)),
            Field("terrain.max_dte", "Farthest expiration",
                  "The scan fetches chains out to 45 days.", kind="int",
                  unit="days", min=7, max=60, step=1,
                  restart=("options_svc",)),
            Field("terrain.keep_hours", "Kept for",
                  "A terrain older than this is dropped. A weekend is about "
                  "66 hours.", kind="int", unit="h", min=1, max=240, step=1,
                  restart=("options_svc",)),
            Field("terrain.smooth_bins", "Smoothing",
                  "How far each strike's gamma is spread when drawn. 0 draws "
                  "it raw.", kind="int", min=0, max=6, step=1, restart=()),
            Field("terrain.smooth_rows", "Smoothing between expirations",
                  "How far the mesh is eased from one expiration to the "
                  "next. 0 joins them with straight lines.", kind="int",
                  min=0, max=4, step=1, restart=()),
        )),
        Section("Earnings record", "How many of a stock's last quarters beat "
                "the estimate, from Alpha Vantage. The daily refresh asks for "
                "a few stocks a day, one at a time.", (
            Field("earnings.refresh_per_day", "Stocks asked for a day",
                  "0 asks none and keeps what is stored.", kind="int", min=0,
                  max=20, step=1),
            Field("earnings.pause_sec", "Wait between two stocks", "",
                  kind="int", unit="s", min=0, max=120, step=1),
            Field("earnings.record_quarters", "Quarters counted", "",
                  kind="int", min=2, max=8, step=1),
        )),
        Section("Bull and bear case", "One Claude call per symbol after the "
                "close, on the Claude subscription. Code writes the facts and "
                "checks the answer; a refused answer is not stored.", (
            Field("case.enabled", "Nightly case",
                  "Off keeps the cases already stored.", kind="bool"),
            Field("case.at", "Run at", "Central time, trading days.",
                  kind="time"),
            Field("case.model", "Model", "The model tier asked, such as sonnet.",
                  kind="text"),
            Field("case.kinds", "Kinds given a case",
                  "Any of stock, fund, index.", kind="phrases"),
            Field("case.retries", "Asked again after a refused answer", "",
                  kind="int", min=0, max=3, step=1),
            Field("case.line_chars", "Longest line", "What one card line may "
                  "hold.", kind="int", unit="characters", min=40, max=240, step=5),
            Field("case.reason_chars", "Longest reason", "", kind="int",
                  unit="characters", min=40, max=300, step=5),
            Field("case.headlines", "Headlines given",
                  "From the public news view, newest first.", kind="int",
                  min=0, max=20, step=1),
            Field("case.headline_hours", "Headline age limit", "", kind="int",
                  unit="h", min=1, max=720, step=1),
            Field("case.posts", "X posts given",
                  "Posts naming the symbol, from the public accounts only.",
                  kind="int", min=0, max=20, step=1),
            Field("case.post_hours", "Post age limit", "", kind="int",
                  unit="h", min=1, max=720, step=1),
            Field("case.timeout_sec", "Longest one call may run", "",
                  kind="int", unit="s", min=30, max=900, step=10),
            Field("case.pause_sec", "Wait between two symbols", "", kind="int",
                  unit="s", min=0, max=600, step=1),
            Field("case.plain_terms", "Names that hold digits",
                  "Read as names in a line, not as figures the facts must "
                  "carry (S&P 500, 10-K).", kind="phrases"),
        )),
        Section("Price line", "The line on a tile: the last finished session, "
                "then the pre-market, session or post-market of now.", (
            Field("line.bar_min", "Minutes per point", "5, 10, 15 or 30.",
                  kind="int", unit="min", min=5, max=30, step=5),
            Field("line.premarket_from", "Pre-market drawn from",
                  "Central time. Schwab's pre-market bars begin at 06:00.",
                  kind="time"),
            Field("line.publish_sec", "Republished every", "", kind="int",
                  unit="s", min=15, max=3600, step=15),
            Field("line.fetch_batch", "Symbols fetched at a time",
                  "Bars are fetched once per symbol after a start and after "
                  "each close.", kind="int", min=0, max=20, step=1),
            Field("line.retry_min", "Retry a failed symbol after", "",
                  kind="int", unit="min", min=1, max=1440, step=1),
        )),
        Section("Logos", "The company logo on a tile and a board, from "
                "Wikimedia Commons. With none, the ticker's letters.", (
            Field("logos.enabled", "Logos", "", kind="bool"),
            Field("logos.px", "Stored picture size", "Its longest side.",
                  kind="int", unit="px", min=32, max=512, step=8),
            Field("logos.pause_sec", "Wait after a lookup",
                  "Wikimedia refuses lookups that follow each other closely.",
                  kind="int", unit="s", min=0, max=120, step=1),
            Field("logos.sites", "Companies' own icons",
                  "For a company with no public domain logo: its ticker, a "
                  "space, and the https address of its icon.", kind="phrases"),
        )),
    ),
)

# Stock Calls Review: config/stock_review.toml. Read at each Saturday run by
# tools/weekly_stock_review.py, so a saved change needs no restart.
_STOCK_REVIEW = ConfigFile(
    name="stock_review.toml", title="Stock Calls Review", icon="fact_check",
    summary="How the weekly review scores each Blog stock call. Confidence is a "
            "score of how well a call is holding up, not a measured chance. It "
            "only reports: nothing here changes a signal or a trade.",
    restart=(),
    sections=(
        Section("The confidence score",
                "50 is neutral. Each part adds or takes points in the call's "
                "own direction.", (
            Field("score.since_points", "Points for the return since the call",
                  "Measured against the benchmark.",
                  kind="float", min=0, max=50, step=1),
            Field("score.since_cap_pct", "Return that earns all of those points",
                  "", kind="float", min=1, max=200, step=1),
            Field("score.month_points", "Points for the last month's return",
                  "Measured against the benchmark.",
                  kind="float", min=0, max=50, step=1),
            Field("score.month_cap_pct", "Monthly return that earns all of those points",
                  "", kind="float", min=1, max=200, step=1),
            Field("score.trend_points", "Points for the price against its average",
                  "", kind="float", min=0, max=50, step=1),
            Field("score.trend_cap_pct", "Gap from the average that earns all of those points",
                  "", kind="float", min=1, max=100, step=1),
            Field("score.trend_days", "Sessions in the average",
                  "", kind="int", min=2, max=250, step=1),
            Field("score.holding", "Holding up at or over",
                  "", kind="float", min=0, max=100, step=1),
            Field("score.failing", "Not working under",
                  "", kind="float", min=0, max=100, step=1),
        )),
        Section("Looking back", "", (
            Field("windows.week_sessions", "Sessions in a week",
                  "", kind="int", min=1, max=10, step=1),
            Field("windows.month_sessions", "Sessions in a month",
                  "", kind="int", min=2, max=30, step=1),
        )),
        Section("Prices", "", (
            Field("fetch.benchmark", "Benchmark",
                  "What every call is measured against.", kind="text"),
            Field("fetch.years", "Years of daily prices to read",
                  "Enough to reach the oldest call.",
                  kind="int", min=1, max=10, step=1),
            Field("fetch.pause_sec", "Pause between price requests",
                  "", kind="float", min=0, max=10, step=0.1),
            Field("fetch.timeout_sec", "Time limit for one request",
                  "", kind="int", min=1, max=120, step=1),
            Field("fetch.min_priced_pct", "Fewest calls priced to write a review",
                  "Under this share nothing is written and the run fails.",
                  kind="float", min=0, max=100, step=5),
        )),
    ))

# Each chart pattern's own file, found by its folder (``pattern_catalogue``).
PATTERNS = _pattern_files(PATTERN_SETTINGS_DIR, ConfigFile, Section, Field)

FILES = (_COMMANDS, _SCANNER, _PAPER, _TRADE_MGMT, _FLOW, _NOTIFY, _NET_PREMIUM, _LOGIN_PUSH, _TOS_ORDER, _LIVE_ORDERS, _SESSIONS, _SYMBOLS, _NEWS, _BLOG, _XFEED, _SECTORS, _MOMENTUM, _SENTIMENT,
         _FINDER_PUBLIC, _LIVE_SITE, _RESCUE_PUBLIC, _TOOLS_PUBLIC, _GAMMA_PUBLIC, _REPORTS_PUBLIC, _GAMMA_HEAT, _GEX_ARCHIVE, _MODEL_HEALTH, _STOCK_REVIEW, _BACKUP, _STANDBY, _SOCIAL_CARDS, _META_POST, _FEED, _SCALP, _EDGE, _SWING_MODEL, _PATTERN_LAB, *PATTERNS, _LISTED_STOCKS, _SYMBOL_SNAPSHOT, _COMMISSIONS, _MARKETDATA, _FEEDS,
         _MARKET_READ, _ETF_HOLDINGS, _NEW_HIGHS, _MARKET_CHARTS, _OVERNIGHT, _PORTFOLIO, _BREADTH, _PORTS, _ENVS)
EDITABLE = tuple(f for f in FILES if f.editable)
BY_NAME = {f.name: f for f in FILES}

# The Configuration tab's left menu: every editable file under ONE category, in
# the order the menu shows them. The chart patterns (found by folder) and the
# read-only files get their own categories in ``nav_groups``. A new file is
# added here too: ``test_config_schema.py`` fails on one that is in no category.
NAV_GROUPS = (
    ("Trading", (
        "scanner.toml", "paper.toml", "trade_mgmt.toml", "commissions.toml",
        "portfolio.toml", "scalp.toml", "live_orders.toml", "tos_order.toml")),
    ("Alerts & notifications", (
        "flow_alerts.toml", "notify.toml")),
    ("Market hours & symbols", (
        "sessions.toml", "symbols.toml", "sectors.toml", "etf_holdings.toml",
        "listed_stocks.toml")),
    ("Market screens", (
        "gamma_heat.toml", "net_premium.toml", "sentiment.toml", "momentum.toml",
        "market_read.toml", "new_highs.toml", "market_charts.toml",
        "overnight.toml", "symbol_snapshot.toml")),
    ("Market data", (
        "marketdata.toml", "feeds.toml", "feed.toml", "gex_archive.toml",
        "breadth.toml")),
    ("News & social", (
        "news.toml", "xfeed.toml", "blog.toml", "social_cards.toml",
        "meta_post.toml")),
    ("Public website", (
        "live_site.toml", "finder_public.toml", "rescue_public.toml",
        "tools_public.toml", "gamma_public.toml", "reports_public.toml",
        "edge.toml")),
    ("Research & models", (
        "model_health.toml", "stock_review.toml", "swing_model.toml",
        "pattern_lab.toml")),
    ("Server & services", (
        "services.toml", "backup.toml", "standby.toml", "login_push.toml")),
)
NAV_PATTERNS = "Chart patterns"
NAV_OTHER = "Other"
NAV_READONLY = "System (read-only)"


def nav_groups():
    """``[(category, [ConfigFile, ...])]`` for the Configuration menu. PURE.

    Every file appears exactly once. An editable file ``NAV_GROUPS`` does not
    name is still reachable, under "Other", so a forgotten entry costs a tidy
    menu and never a setting; an empty category is left out."""
    patterns = set(id(c) for c in PATTERNS)
    out, placed = [], set()
    for caption, names in NAV_GROUPS:
        cfgs = [BY_NAME[n] for n in names
                if n in BY_NAME and BY_NAME[n].editable and n not in placed]
        placed.update(c.name for c in cfgs)
        out.append((caption, cfgs))
    out.insert(len(out) - 1, (NAV_PATTERNS, list(PATTERNS)))
    out.append((NAV_OTHER, [c for c in EDITABLE
                            if c.name not in placed and id(c) not in patterns]))
    out.append((NAV_READONLY, [c for c in FILES if not c.editable]))
    return [(caption, cfgs) for caption, cfgs in out if cfgs]

# Appearance lives in its own editor (Settings -> Appearance).
NOT_HERE = {"theme.toml": "Settings → Appearance",
            "stock_calls.toml": "a list of the Blog's calls, edited by hand",
            "env.local.example.toml": "a template, not a setting"}


# ── pure helpers ─────────────────────────────────────────────────────────────
def split_key(key):
    """``'iv_rank."0-DTE"'`` -> ``['iv_rank', '0-DTE']``; quotes protect dots."""
    out, cur, quoted = [], "", False
    for ch in key:
        if ch == '"':
            quoted = not quoted
        elif ch == "." and not quoted:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _matches(pattern, parts):
    pp = split_key(pattern)
    return len(pp) == len(parts) and all(a == "*" or a == b for a, b in zip(pp, parts))


def locate(cfg: ConfigFile, parts):
    """``(section, field)`` for a key path, exact entries before wildcards."""
    wild = None
    for sec in cfg.sections:
        for f in sec.fields:
            if split_key(f.key) == list(parts):
                return sec, f
            if wild is None and "*" in f.key and _matches(f.key, parts):
                wild = (sec, f)
    return wild or (None, None)


def is_readonly(cfg: ConfigFile, parts) -> bool:
    """True when the key path ``parts`` may be shown but never written.

    A path the catalogue locates is read-only when its section is. A path it
    does NOT locate (a hand-written key with no field) is read-only when its
    top-level table belongs to read-only sections only - so an unknown key under
    ``feeds`` cannot become writable by falling outside the catalogue."""
    parts = list(parts)
    sec, fld = locate(cfg, parts)
    if fld is not None:
        return bool(sec.readonly)
    tops = {}
    for s in cfg.sections:
        for f in s.fields:
            tops.setdefault(split_key(f.key)[0], set()).add(bool(s.readonly))
    return bool(parts) and tops.get(parts[0]) == {True}


def restart_for(cfg: ConfigFile, section: Section | None, fld: Field | None):
    if fld is not None and fld.restart is not None:
        return fld.restart
    if section is not None and section.restart is not None:
        return section.restart
    return cfg.restart


def humanize(name):
    """A slot or group name for display: ``h0835`` -> ``08:35``, ``premarket``
    -> ``Premarket``."""
    s = str(name)
    if len(s) == 5 and s[0] == "h" and s[1:].isdigit():
        return f"{s[1:3]}:{s[3:]}"
    return s.replace("_", " ").capitalize()


def to_display(fld: Field, value):
    """The number shown in the editor (a fraction becomes a percent)."""
    if fld.kind == "fraction" and isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(value * 100.0, 6)
    if fld.kind == "ladder" and isinstance(value, list):
        return [[round(a * 100.0, 6), round(b * 100.0, 6)] for a, b in value]
    return value


def _num(raw):
    if isinstance(raw, bool):
        raise ValueError("not a number")
    v = float(raw)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError("not a finite number")
    return v


def _bounded(fld, v):
    if fld.min is not None and v < fld.min:
        raise ValueError(f"must be at least {fld.min:g}{_u(fld)}")
    if fld.max is not None and v > fld.max:
        raise ValueError(f"must be at most {fld.max:g}{_u(fld)}")
    return v


def _u(fld):
    return "" if not fld.unit else (fld.unit if fld.unit == "%" else f" {fld.unit}")


_API_KEY_RE = re.compile(r"(?i)api_key")


def _refuse_api_key(fld, text):
    """A calendar source's address or headers must never carry an API key:
    whatever is saved here lands in config/local and its changes.jsonl."""
    if fld.key.startswith("calendar.sources.") and _API_KEY_RE.search(text):
        raise ValueError("no API key here: the FRED key belongs in FRED_API_KEY "
                         "in the stack .env, never in this file")


# Mirrors shared.blog_inbox.USER_AGENT_CHARS and its printable-ASCII rule (this
# module stays import-free; tests/test_config_schema.py pins the two together).
_BLOG_USER_AGENT_CHARS = (20, 300)


def _refuse_unusable_user_agent(fld, text):
    """The blog service reads a User-Agent that could not be a request header
    as the shipped one, with no sign on this page. Refused here instead."""
    if fld.key != "fonts.user_agent":
        return
    low, high = _BLOG_USER_AGENT_CHARS
    if not low <= len(text) <= high:
        raise ValueError(f"must be {low} to {high} characters")
    if not all(" " <= ch <= "~" for ch in text):
        raise ValueError("plain letters, digits and punctuation only, on one line")


# Lists of GRADES ("Weak", "Marginal") among the symbols-kind fields: a grade
# is capitalised the way the scorer writes it, where a symbol is upper-cased.
_GRADE_LISTS = ("single_leg.excluded_grades", "single_leg.long_excluded_grades",
                "structures.excluded_grades")


def parse(fld: Field, raw, *, shipped=None):
    """Editor value -> the value stored in TOML, or ``ValueError`` with a
    sentence the page shows beside the field. ``shipped`` keeps an int an int."""
    k = fld.kind
    if k == "text" and fld.blank_ok and (raw is None or str(raw).strip() == ""):
        return ""
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if fld.optional:
            return None
        raise ValueError("a value is required")
    if k == "bool":
        return bool(raw)
    if k in ("int",):
        v = _bounded(fld, _num(raw))
        if v != int(v):
            raise ValueError("must be a whole number")
        return int(v)
    if k in ("float", "money"):
        v = _bounded(fld, _num(raw))
        if isinstance(shipped, int) and not isinstance(shipped, bool) and v == int(v):
            return int(v)
        return float(v)
    if k == "fraction":
        v = _bounded(fld, _num(raw))
        return round(v / 100.0, 10)
    if k == "time":
        s = str(raw).strip()
        try:
            hh, mm = s.split(":")
            h, m = int(hh), int(mm)
        except Exception:
            raise ValueError("use HH:MM, e.g. 08:30") from None
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError("not a clock time")
        return f"{h:02d}:{m:02d}"
    if k == "date":
        import datetime as _dt
        s = str(raw).strip()
        try:
            _dt.date.fromisoformat(s)
        except Exception:
            raise ValueError("use YYYY-MM-DD") from None
        return s
    if k == "dates":
        # A list of YYYY-MM-DD, de-duplicated and in order; empty is allowed.
        import datetime as _dt
        items = raw if isinstance(raw, (list, tuple)) else str(raw).replace(",", " ").split()
        out = set()
        for it in items:
            s = str(it).strip()
            try:
                if len(s) != 10:
                    raise ValueError
                _dt.date.fromisoformat(s)
            except ValueError:
                raise ValueError(f"{s!r}: use YYYY-MM-DD") from None
            out.add(s)
        return sorted(out)
    if k == "text":
        s = str(raw).strip()
        if not s:
            raise ValueError("a value is required")
        _refuse_api_key(fld, s)
        _refuse_unusable_user_agent(fld, s)
        return s
    if k in ("choice", "sector"):
        if raw not in fld.choices:
            raise ValueError("pick one of the listed values")
        return raw
    if k == "symbols":
        items = raw if isinstance(raw, (list, tuple)) else str(raw).replace(",", " ").split()
        out = []
        for it in items:
            t = str(it).strip().upper() if fld.key not in _GRADE_LISTS \
                else str(it).strip().capitalize()
            if t and t not in out:
                out.append(t)
        return out
    if k == "phrases":
        # Only strings survive, ints included in the skip: the loader
        # (news_config._tiers) keeps only strings, so a str()-ed 11 or None
        # would be a phrase the editor shows and the service never matches.
        # Each item is split on commas too, so a pasted "a, b" is two phrases.
        items = raw if isinstance(raw, (list, tuple)) else [str(raw)]
        out, seen = [], set()
        for it in items:
            if not isinstance(it, str):
                continue
            for part in it.split(","):
                t = " ".join(part.split())
                if t and t.casefold() not in seen:
                    seen.add(t.casefold())
                    out.append(t)
        return out
    if k == "numbers":
        items = raw if isinstance(raw, (list, tuple)) else str(raw).replace(",", " ").split()
        vals = []
        for x in items:
            try:
                v = _num(x)
            except (TypeError, ValueError):
                raise ValueError("enter numbers only") from None
            vals.append(_bounded(fld, v))
        if not vals:
            raise ValueError("at least one number is needed")
        return vals
    if k == "pair":
        try:
            lo, hi = (_num(x) for x in raw)
        except Exception:
            raise ValueError("enter two numbers") from None
        for v in (lo, hi):
            _bounded(fld, v)
        if lo >= hi:
            raise ValueError("the low end must be below the high end")
        return [lo, hi]
    if k == "ladder":
        rungs = []
        for r in raw:
            a, b = (_num(x) for x in r)
            if not (0 <= a <= 100 and 0 <= b <= 100):
                raise ValueError("rungs are percents between 0 and 100")
            if b >= a:
                raise ValueError("a rung must lock LESS than the peak that arms it")
            rungs.append([round(a / 100.0, 10), round(b / 100.0, 10)])
        if not rungs:
            raise ValueError("a ladder needs at least one rung")
        peaks = [r[0] for r in rungs]
        if peaks != sorted(peaks) or len(set(peaks)) != len(peaks):
            raise ValueError("rungs must rise, one per peak")
        return rungs
    return raw


def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _hhmm(s):
    """Minutes after midnight for ``"HH:MM"``, else None."""
    try:
        hh, mm = s.split(":")
        return int(hh) * 60 + int(mm)
    except (AttributeError, ValueError):
        return None


def _scalp_schedule_errors(first, last, step, time_stop):
    """The intraday slot schedule's own rules, as ``shared.scalp_config.
    schedule_problem`` applies them (Tier 1 does not import that module; the
    loader would read a schedule breaking them as its defaults, with no sign
    here): not before 08:45, no slot at 08:36, and the last slot's entry (its
    minute floored to 5) plus the time stop not past the 15:00 close."""
    start, end = _hhmm(first), _hhmm(last)
    if start is None or end is None or start > end:
        return []
    out = []
    step = int(step) if _real(step) and step >= 1 else None
    if step and start <= 8 * 60 + 36 <= end and (8 * 60 + 36 - start) % step == 0:
        out.append("Intraday calls: no call may fall at 08:36, the morning call's "
                   "time.")
    if start < 8 * 60 + 45:
        out.append("Intraday calls: the first call may not be before 08:45.")
    if step and _real(time_stop):
        final = start + (end - start) // step * step
        if final - final % 5 + time_stop > 15 * 60:
            out.append("Intraday calls: the last call's entry plus the time stop "
                       "runs past the 15:00 close. End earlier or shorten the time "
                       "stop.")
    return out


# ── cross-field checks: (file, message) pairs over a flat {path-tuple: value} ─
def cross_check(name, values):
    """Sentences for combinations that each pass alone but not together."""
    g = lambda *p: values.get(tuple(p))  # noqa: E731
    errs = []
    if name == "sessions.toml":
        pairs = [(("windows", w, "start"), ("windows", w, "end"))
                 for w in ("scan", "market_snapshot")]
        pairs += [(("sessions", s, "start"), ("sessions", s, "end"))
                  for s in ("gth", "regular", "curb")]
        pairs.append((("windows", "collection", "start"),
                      ("windows", "collection", "stop")))
        for a, b in pairs:
            va, vb = values.get(a), values.get(b)
            if isinstance(va, str) and isinstance(vb, str) and va >= vb:
                errs.append(f"{humanize(a[1])}: the start must be before the end.")
        close = g("early_close", "time")
        opens = g("sessions", "regular", "start") or "08:30"
        ends = g("sessions", "regular", "end") or "15:00"
        if isinstance(close, str) and not (str(opens) < close <= str(ends)):
            errs.append("Half days: the early close must be after the regular open "
                        "and not after the regular close.")
        pre = g("day_phases", "premarket_start")
        post = g("day_phases", "postmarket_end")
        night = g("day_phases", "overnight_start")
        if all(isinstance(v, str) for v in (pre, post, night)) and not (
                pre < str(opens) and str(ends) <= post <= night):
            # the loader would put all three back to the shipped values, silently
            errs.append("Market pill: pre-market must start before the regular "
                        "open, and post-market must end at or after the regular "
                        "close and not after the overnight start.")
    if name == "trade_mgmt.toml":
        st, gb = g("protect", "trail_start"), g("protect", "trail_giveback")
        if _real(st) and _real(gb) and st > 0 and gb >= st:
            # the loader would put both back to the shipped values, silently
            errs.append("Profit trail: the give-back must be smaller than the start.")
        w, c = g("rescue", "money_warn_mult"), g("rescue", "money_critical_mult")
        if None not in (w, c) and w >= c:
            errs.append("The rescue warning loss must be smaller than the critical "
                        "loss.")
        w, t = g("rescue", "proximity_watch_pct"), g("rescue", "proximity_tested_pct")
        if None not in (w, t) and t >= w:
            errs.append("\"Tested\" must be closer to the strike than \"watch\".")
    if name == "news.toml":
        hi, med = g("impact", "high_at"), g("impact", "med_at")
        if _real(hi) and _real(med) and med >= hi:
            # the loader would drop BOTH to its defaults, with no sign here
            errs.append("Impact: High must be above Med.")
        bands = [g("impact", "form4", k) for k in ("small_usd", "large_usd",
                                                     "huge_usd")]
        if all(_real(b) for b in bands) and not (bands[0] < bands[1] < bands[2]):
            errs.append("Impact: insider buy sizes must rise: small below large "
                        "below very large.")
    if name == "marketdata.toml":
        fresh = g("collection", "fresh_max_age_sec")
        slack = g("collection", "carry_slack_sec")
        if _real(fresh) and _real(slack) and fresh + slack > 60:
            # the collector would clamp the first, with no sign here
            errs.append("Collector: the oldest chain treated as new plus the "
                        "slack must not exceed 60 seconds.")
    if name == "scalp.toml":
        cuts = g("confirm", "cuts")
        if (isinstance(cuts, (list, tuple)) and len(cuts) == 2
                and all(_real(c) for c in cuts) and not cuts[0] < 0 < cuts[1]):
            # the loader would read the defaults, with no sign here
            errs.append("Confirmation: the low cut must be below zero and the "
                        "high one above it.")
        first, last = g("intraday", "start"), g("intraday", "end")
        if isinstance(first, str) and isinstance(last, str) and first > last:
            errs.append("Intraday calls: the first call must not be after the last.")
        errs += _scalp_schedule_errors(first, last, g("intraday", "interval_min"),
                                       g("trade", "time_stop_min"))
        spans = [(g("intraday", "blocks", b, "start"), g("intraday", "blocks", b, "end"))
                 for b in ("morning", "midday", "afternoon")]
        if all(isinstance(t, str) for s in spans for t in s) and (
                any(lo > hi for lo, hi in spans)
                or any(a[1] >= b[0] for a, b in zip(spans, spans[1:]))):
            errs.append("Intraday blocks: each must start before it ends, and "
                        "morning, midday and afternoon must follow in order "
                        "without overlapping.")
    if name == "flow_alerts.toml":
        lo, hi = g("big_delta", "delta_lo"), g("big_delta", "delta_hi")
        if None not in (lo, hi) and lo >= hi:
            errs.append("Big delta: the low delta bound must be below the high one.")
    return errs
