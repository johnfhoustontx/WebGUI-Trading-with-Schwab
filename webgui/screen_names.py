"""Every screen's ONE name (audit UI-01, 2026-12-06).

A screen used to carry two to four names: the rail said "Market Dashboard"
where the header and the website said "Macro Board", the app's "Market
Scanner" was the site's "Option Signals", "Dealer Positioning" was "Gamma".
Each name now lives here once, keyed by the route the PRIVATE app serves, and
the rail (``frame``), the browser title, the page header (``kit.header``) and
the public screen's title (``live_screens.Screen.title``) all read it.

PURE DATA, no imports: ``live_screens`` is pure data too and reads this, and
so does every page through ``name``. ``webgui/tests/test_screen_names.py``
fails on a page header that spells a screen's name itself.

The owner chose the four names that disagreed (2026-12-06): Macro Board,
Option Signals, Dealer Positioning, Income Window.
"""

NAMES = {
    # The landing block.
    "/desk": "Desk",
    "/market": "Macro Board",
    "/symbol": "Symbol",
    # Options.
    "/options/scanner": "Option Signals",
    "/options/income": "Income Window",
    "/options/captured": "Captured Signals",
    "/options/paper": "Paper Ledger",
    "/options/portfolio": "Paper Account",
    "/options/shares": "Shares",
    "/options/rescue": "Rescue",
    # Trend & Sentiment.
    "/sentiment": "Sentiment",
    "/sentiment/bullbear": "Bull / Bear Map",
    "/sentiment/sectors": "Sector & Industry",
    "/sentiment/rotation": "Sector Rotation",
    "/sentiment/rrg": "RRG",
    "/sentiment/momentum": "Momentum",
    # Markets.
    "/options/gamma": "Dealer Positioning",
    "/options/net-premium-flow": "Net Premium & Flow",
    "/options/matrix": "Opportunity Board",
    "/options/flow": "Flow Alerts",
    "/options/scalp": "Opening Scalp",
    # Market News.
    "/news": "Headlines",
    "/news/x": "X Feed",
    # Strategy Tools.
    "/options/calculator": "Calculator",
    "/options/simulator": "Simulator",
    "/options/expected-move": "Expected Move",
    # Trade Analyzer.
    "/trade": "Overview",
    "/trade/evidence": "Evidence",
    "/trade/board": "Rank Board",
    "/trade/plan": "Trade Plan",
    # The rest of the rail.
    "/options/swing": "Strategy Finder",
    "/portfolio": "Portfolio",
    "/eod": "EOD Report",
    "/blog": "Blog",
    "/social": "Social Cards",
    "/model-health": "Model Health",
    "/manuals": "User Manuals",
    # Help.
    "/guide": "How to Use This App",
    "/status": "System Status",
    "/settings": "Settings",
    "/terminate": "Stop All Services",
    "/logout": "Sign out",
}


def name(route: str) -> str:
    """The screen at ``route``'s one name. A route with none raises KeyError:
    a misspelt route must fail at import, not show an empty header."""
    return NAMES[route]
