"""How to Use This App: a plain-English tour of the site, for a first visit.

One page, top to bottom: what the site is, how to get around it, what the
colours mean, a suggested first visit, every page with what it is for and how
to use it, and the handful of trading words the pages use.

PURE CONTENT: it reads nothing from the bus and writes nothing, so it is the
same page on both origins. The one thing it asks the shell is where each page
lives HERE (``shell.route_for``): the public site publishes most pages at a
different address and some not at all, and a page this origin does not serve
is left out of the tour rather than drawn as a dead link.

The text is written for the PUBLIC site's visitor - the pages as they appear
there (no Refresh, no paper-trade buttons). In the private app the same pages
carry more controls; their hover help (``page_help``) covers those. The pages
only the private app serves (Paper Account, three Trade Analyzer screens and
the ACCOUNT section) are described too: the website leaves them out by the
rule above.

⚠ This is a manual (see CLAUDE.md, "The manuals rot silently"). A change that
renames a page, moves it in the menu or removes a control it mentions must
update the text here in the same commit.
"""
from dataclasses import dataclass

import frame
import screen_names
import shell
import tours
from nicegui import ui

from pages import ui_kit as kit
from pages.options import theme

ROUTE = "/guide"


@dataclass(frozen=True)
class PageGuide:
    """One page in the tour: the PRIVATE route (its address in the app, which
    ``shell.route_for`` maps to this origin), what it is, and how to use it."""
    route: str
    what: str
    how: tuple[str, ...]


@dataclass(frozen=True)
class MenuSection:
    """One heading of the left-hand menu and the pages under it."""
    caption: str
    intro: str
    pages: tuple[PageGuide, ...]


INTRO = (
    "This site is a live window on the NeuralStrike options-trading system. It "
    "watches the US stock and options markets all day and turns what it sees into "
    "gauges, boards, alerts and trade ideas. You can look at everything, and the "
    "tools let you test trades of your own, but nothing here places a real trade: "
    "every position you see is paper money (a practice account). All times are "
    "US Central (CT) on a 24-hour clock, so 15:00 is 3 pm."
)

# The tutorial: how to move around the site, in the order you meet each part.
GETTING_AROUND = (
    ("The menu on the left",
     "The column of pictures down the left edge is the menu. Each picture is a "
     "page. Rest your mouse on the menu and it slides open to show the names; "
     "click one to go there. On a phone the menu is hidden: tap the three-line "
     "button at the top left to open it (in the owner's private app, tap the "
     "logo)."),
    ("The menu headings",
     "The pages are filed under headings. The first few rows have no heading: "
     "they are the places to start. MARKETS holds the pages about the whole "
     "market, STRATEGY the pages that find, test and track trades, and HELP holds "
     "this guide. The owner's private app also has ACCOUNT, for the real "
     "portfolio and the reports. The small number beside a heading is how many "
     "pages it holds."),
    ("Tabs across the top",
     "Some menu rows open a group of related pages. A group shows a row of tabs "
     "across the top of the page - for example Calculator, Simulator and Expected "
     "Move. Click a tab to switch between them. A few pages also have a second, "
     "smaller row of tabs that switches between views of the same page."),
    ("The top bar",
     "The logo at the top left takes you to the main neuralstrike.co website "
     "(in the owner's private app it pins the menu open instead). "
     "Beside it, the trail of words (such as \"Markets > Dealer Positioning\") "
     "tells you where you are. On the right, the round play button starts a "
     "narrated tour of the page you are on, a countdown shows the time to the "
     "market's close, or to its next opening, and the coloured pill says what the "
     "market is doing now: green while it is open (08:30 to 15:00), amber in the "
     "overnight, pre-market and after-hours sessions, and grey when it is closed."),
    ("The pages keep themselves up to date",
     "You never need to reload. The numbers refresh on their own as new data "
     "arrives, and an \"Updated\" time near the top of a page says how fresh they "
     "are. Outside market hours many numbers stay still: they are the last "
     "session's."),
    ("Clicking around inside a page",
     "Click a column heading to sort a table by it. Click a ticker symbol that "
     "has a dotted underline to open the Symbol page for that stock. Rest your "
     "mouse on a chart or a coloured mark to see its exact value."),
    ("The main website",
     "At the bottom of the menu are links to the rest of neuralstrike.co: the "
     "Home page, the daily Market Report, Trade Ideas, the Blog, a Glossary of "
     "trading words, and the Community. Those open the website rather than a "
     "page of this app."),
)

COLOURS = (
    ("Green", "up, rising, or leaning bullish (good for buyers)."),
    ("Red", "down, falling, or leaning bearish (good for sellers)."),
    ("Amber", "take care: a warning, a stale number, or a market session outside "
              "regular hours."),
    ("Grey", "flat, closed, or no data yet."),
)

FIRST_VISIT = (
    ("/desk", "for the big picture of the day in one screen."),
    ("/market", "to see what stocks, bonds, oil, gold and the dollar are doing."),
    ("/options/matrix", "to see which stocks have the most going on right now."),
    ("/symbol", "to look up any one of those stocks in detail."),
    ("/options/scanner", "for the trade ideas the system found today."),
    ("/options/calculator", "to test a trade of your own before you would place it."),
)

START_HERE = MenuSection(
    "START HERE",
    "The rows at the very top of the menu, above the first heading.",
    (
        PageGuide("/desk",
                  "The home page: the whole day on one screen.",
                  ("Read it from top to bottom. The three dials at the top show the "
                   "market's mood (Sentiment), its direction (Trend) and whether "
                   "that direction is speeding up or slowing down (Momentum).",
                   "The coloured boxes beside the dials name today's market type - "
                   "calm, choppy, trending, breaking out, or stressed.",
                   "Lower down: where the big option dealers are positioned, the "
                   "stocks with the most going on, today's options alerts and the "
                   "latest headlines. Click a row to open the page it comes from.")),
        PageGuide("/market",
                  "A board of coloured tiles for the whole market: stock indexes, "
                  "sectors, the biggest companies, bonds, commodities, currencies "
                  "and the fear gauge (VIX).",
                  ("Green tiles are up today, red are down. For VIX and other fear "
                   "gauges the colours flip: VIX rising is red.",
                   "Some panels re-order themselves so the day's biggest gainer is "
                   "first and the biggest loser last.",
                   "The count of advancing and declining stocks at the top tells you "
                   "how broad the day's move is.")),
        PageGuide("/symbol",
                  "Everything the system knows about one stock, on one page.",
                  ("Type a ticker (for example AAPL) and press Enter.",
                   "You will see where the price sits between the levels where "
                   "option dealers tend to buy and sell, how much the stock is "
                   "expected to move in a day and a week, its sector and next "
                   "earnings date, and today's signals and news for it.",
                   "\"Not covered\" means the system does not follow that stock, "
                   "not that something is wrong.")),
    ),
)

MARKETS = MenuSection(
    "MARKETS",
    "Pages about the whole market rather than one trade.",
    (
        PageGuide("/options/gamma",
                  "Where the big option dealers would have to buy or sell to stay "
                  "balanced. Their buying and selling can hold a price in place or "
                  "push it further, so these levels often act as floors and "
                  "ceilings.",
                  ("Pick a symbol from the dropdown - it opens on the S&P 500 index.",
                   "The small tabs at the top (Gamma, Charm, Delta, Vanna) are "
                   "different ways of measuring the same dealer positions. Gamma "
                   "is the place to start.",
                   "The \"walls\" are the strongest levels: the call wall often acts "
                   "as a ceiling, the put wall as a floor. Above the \"flip\" price "
                   "dealers tend to calm moves down; below it they tend to make them "
                   "bigger.")),
        PageGuide("/options/net-premium-flow",
                  "Where the money in options is going today: is more being spent "
                  "on calls (bets on a rise) or on puts (bets on a fall)?",
                  ("Net Premium (the first tab) draws one line per symbol: above zero "
                   "means more money in calls, below zero more in puts. Click a "
                   "symbol on the Board to plot it or take it off.",
                   "Skew % compares a big name with a small one on the same scale; "
                   "Dollars shows the real money.",
                   "The Flow tab shows the same idea for one symbol through the day, "
                   "with its price above. Replay session plays the day back.")),
        PageGuide("/options/matrix",
                  "A one-glance grid of every stock the system follows, so you can "
                  "scan the whole list without opening each page.",
                  ("Each row is one stock: its price and move today, whether call "
                   "and put activity is heating up or cooling off, and one overall "
                   "verdict (buy, neutral or sell).",
                   "Score is how much is going on in that stock altogether; the "
                   "board is sorted by it. Click any heading to sort another way.",
                   "Click a symbol to open its Symbol page.")),
        PageGuide("/options/flow",
                  "Today's unusual options activity, stock by stock and half hour by half hour.",
                  ("The sentence at the top says whether calls or puts have led "
                   "the alerts, and whether that changed during the day.",
                   "Each number in the grid is how many alerts one stock had in "
                   "one half hour. Click it, or the stock, to read them beside "
                   "the grid.",
                   "An alert says something large traded, not which way. The "
                   "bought and sold bar is an estimate. The list starts fresh "
                   "each day.")),
        PageGuide("/news",
                  "Market News: the latest headlines on the left; the economic "
                  "calendar, what is coming next and company filings on the right.",
                  ("Type a ticker or a word in the box to filter the headlines.",
                   "HIGH, MED and LOW mark how much a story is likely to move "
                   "markets; the picker can show only the high-impact ones.",
                   "Click a headline to read the full story on its own site. The X "
                   "Feed tab at the top shows posts from the market accounts the "
                   "system follows on X.")),
        PageGuide("/news/x",
                  "Posts from the market accounts the system follows on X "
                  "(Twitter), newest first, in one list.",
                  ("Each line is one post with its time and account. Click it to "
                   "read the whole post.",
                   "The list on the right shows which accounts are followed.")),
        PageGuide("/sentiment",
                  "The market's mood as one score from 0 to 10. High means calm "
                  "and supportive; low means stress and fear.",
                  ("The needle is today. The W and M marks on the dial are the past "
                   "week's and month's average, so you can see if today is better "
                   "or worse than normal.",
                   "Below the dial, the parts that make up the score are listed, so "
                   "you can see what is pulling it up or down.",
                   "The tabs across the top open the other Trend & Sentiment pages "
                   "described next.")),
        PageGuide("/sentiment/bullbear",
                  "Where the market is strong and where it is weak, as a tree: the "
                  "eleven sectors, the industries inside each, and the stocks "
                  "inside those.",
                  ("Click a row to open the level below it.",
                   "Each row says whether it is rising or falling and whether it is "
                   "leading or lagging the market.")),
        PageGuide("/sentiment/sectors",
                  "How each part of the stock market has done over the last day, "
                  "week and month, painted as a heat map.",
                  ("Green is up and red is down; the brighter the colour, the bigger "
                   "the move. Very small moves stay dark on purpose.",
                   "Click a sector to open the industries inside it.")),
        PageGuide("/sentiment/rotation",
                  "Is money moving into the riskier parts of the market or into the "
                  "safer ones?",
                  ("The one-word verdict at the top says Risk-on (money moving "
                   "into growth) or Risk-off (money hiding in safer sectors).",
                   "The gauge shows how strong that shift is: left is risk-off, "
                   "right is risk-on.")),
        PageGuide("/sentiment/rrg",
                  "A map of every sector against the S&P 500, showing which way "
                  "each one is heading.",
                  ("Top right is Leading, top left Improving, bottom left Lagging "
                   "and bottom right Weakening.",
                   "Sectors tend to travel clockwise around the centre, so a sector "
                   "in Improving is one to watch.")),
        PageGuide("/sentiment/momentum",
                  "Which sectors, industries and stocks are really moving, and "
                  "whether today's market rewards following them.",
                  ("Read the numbered steps from top to bottom. Step 1 says whether "
                   "momentum is worth trading today at all.",
                   "It is worked out once a night, not live.")),
    ),
)

STRATEGY = MenuSection(
    "STRATEGY",
    "Pages that find trade ideas, let you test them, and track how they did.",
    (
        PageGuide("/options/calculator",
                  "Shows what an options trade would make or lose before you "
                  "place it.",
                  ("Type a ticker and press Enter. The live option prices load.",
                   "Choose a Strategy (a single option, a spread, an iron condor and "
                   "so on). Its pieces land on real prices; change any of them and "
                   "the numbers follow.",
                   "The chart shows profit and loss at each price on the "
                   "expiration date. Rate my trade gives a verdict on it. Open in "
                   "Simulator carries the same trade to the next tab.")),
        PageGuide("/options/simulator",
                  "\"What if?\" for a trade: what it would be worth if the price "
                  "moved, or time passed.",
                  ("Load a ticker and pick a Strategy, or bring a trade over from "
                   "the Calculator.",
                   "Move the price and date sliders to see how the trade's value "
                   "changes.")),
        PageGuide("/options/expected-move",
                  "Draws how far the market expects a stock to move by a chosen "
                  "date, as a cone around the price chart.",
                  ("Pick a symbol and an expiration date.",
                   "Prices outside the cone are ones the market thinks are unlikely "
                   "to be reached. A wider cone means the market expects bigger "
                   "swings.")),
        PageGuide("/options/scanner",
                  "Option Signals: the trade ideas the system found today, each "
                  "scored from 0 to 100 for quality.",
                  ("The small tabs at the top choose how far out the trades are: "
                   "0-DTE (expiring within a few days), Swing (days to weeks) and "
                   "Directional (a simple bet on up or down).",
                   "Higher scores are better. Click a row to see why it was chosen, "
                   "its risk and reward, and the checks it passed.")),
        PageGuide("/options/income",
                  "Trades that collect money up front, 30 to 45 days out, ranked "
                  "across the whole watch list. Found once each morning.",
                  ("Each row is one idea - a put spread, a call spread, or a "
                   "cash-secured put - with what it pays and what it risks.",
                   "Read it as a menu of ideas, best first.")),
        PageGuide("/options/captured",
                  "Trade ideas the system wrote down so it can check, over time, "
                  "whether they worked.",
                  ("Newest first. Each row shows how the idea is doing now.",
                   "Click a heading to sort.")),
        PageGuide("/options/paper",
                  "The practice ledger: option trades taken with pretend money, "
                  "with their profit or loss.",
                  ("Each row is one trade: its prices, expiration, size and result.",
                   "Click a row to see its details.")),
        PageGuide("/options/portfolio",
                  "The practice account the system trades by itself. It opens and "
                  "closes its own positions; trades sent by hand are on the Paper "
                  "Ledger.",
                  ("The cards at the top show the account's value, cash, profit "
                   "or loss and how many positions are open.",
                   "It works once an hour, on the hour, from 09:00 to 14:00, so a "
                   "target reached at 09:15 is acted on at 10:00. A position that "
                   "reaches its expiration is settled just after the close.")),
        PageGuide("/options/shares",
                  "The shares the practice account owns. Some option trades end by "
                  "turning into 100 shares per contract; those shares land here.",
                  ("Each row shows how the shares were acquired, what they cost and "
                   "what they are worth now.",)),
        PageGuide("/options/rescue",
                  "Help with a trade that has gone against you.",
                  ("Enter the trade - the symbol, its strikes and expiration - and "
                   "the page ranks ways to repair it: roll it to a later date, "
                   "narrow it, or close it.",
                   "Each choice shows what it costs and the risk you would be left "
                   "with.")),
        PageGuide("/options/scalp",
                  "Each trading morning at 08:36, a read of how the market opened "
                  "for the S&P 500, SPY and QQQ, and how often four quick same-day "
                  "trades have worked on mornings like it.",
                  ("Read the table at the top first: one row per symbol, its "
                   "direction now, and the trade that fits it.",
                   "After the 08:36 read a fresh one follows every 15 minutes, "
                   "from 08:51 to 13:51. The row of round marks shows every read "
                   "since the open.",
                   "It is a reading, not an order: you decide.")),
        PageGuide("/options/swing",
                  "Strategy Finder: pick one stock and it ranks every options "
                  "strategy it can build for it, best first.",
                  ("Type a ticker and click Scan (or press Enter).",
                   "The top picks appear first, then the full ranked list. The "
                   "chips filter the list to one kind of strategy.")),
        PageGuide("/trade",
                  "Trade Analyzer's first screen: a read on one stock over the "
                  "next one to eight weeks, and over the longer term.",
                  ("Type a ticker in the bar at the top and press Enter. The same "
                   "bar and the same stock are shared by all four Trade Analyzer "
                   "tabs.",
                   "The short-term read leads with what to do (buy, sell short, "
                   "stand aside and so on) and how confident the model is.")),
        PageGuide("/trade/evidence",
                  "Why the read on the Overview says what it says, and how often "
                  "reads like it have been right.",
                  ("Each bar is one thing the model looks at, scored against "
                   "today's other stocks.",)),
        PageGuide("/trade/board",
                  "Rank Board: every stock the system follows, ranked, with its "
                  "favourite buys and its favourite sells side by side.",
                  ("Read the GATES column: a stock can rank at the top and still be "
                   "held back by a safety check (an earnings report coming, for "
                   "example). A gated stock is a ranking, not a trade.",)),
        PageGuide("/trade/plan",
                  "The read turned into a plan: the kind of trade, where to get "
                  "in, the stop, the target and how long to hold.",
                  ("The highlighted row is the time stop: past it the read has "
                   "run out, whatever the price has done.",
                   "When a side is blocked the card says what would change that. "
                   "It is not an error.")),
    ),
)

ACCOUNT = MenuSection(
    "ACCOUNT",
    "The owner's own pages. They are in the private app only.",
    (
        PageGuide("/portfolio",
                  "The real Schwab holdings, with live profit and loss. This is "
                  "the one page that shows real money rather than practice "
                  "trades.",
                  ("The tabs at the top switch between Holdings, Sectors and "
                   "Performance.",
                   "On Holdings each account has a card: its shares and its "
                   "options, with a spread shown as one row.")),
        PageGuide("/eod",
                  "The end-of-day report: what the scanner found and how each "
                  "practice book did today, this week and this month.",
                  ("Read the tiles at the top first, then the table for each "
                   "book.",)),
        PageGuide("/blog",
                  "Puts an entry on the public website's Blog, or takes one off.",
                  ("Upload an HTML file to make a draft. Nothing is public until "
                   "you press Publish.",)),
        PageGuide("/social",
                  "The picture card of every blog entry and posted trade idea, "
                  "ready for sharing.",
                  ("Newest first. Each row shows the card, what it is and when "
                   "it was published.",)),
        PageGuide("/model-health",
                  "A check on the system's own forecasts: have the chances it "
                  "stated matched what happened?",
                  ("Each row is one stated chance. A lower Brier score is "
                   "better.",
                   "It only reports. Nothing here changes a signal or a "
                   "setting.")),
        PageGuide("/manuals",
                  "Links to the five full manuals: the User Guide, the Reference "
                  "Guide, the Technical Reference, the API Reference and the "
                  "Options Glossary.",
                  ("Click a manual to open it in a new tab.",)),
    ),
)

SECTIONS = (START_HERE, MARKETS, STRATEGY, ACCOUNT)

GLOSSARY = (
    ("Ticker / symbol", "The short code for a stock or fund, such as AAPL for Apple. "
                        "Indexes start with a $, as in $SPX for the S&P 500 (the "
                        "site shows it without the $)."),
    ("Option", "A contract giving the right to buy or sell 100 shares at a set "
               "price before a set date."),
    ("Call / put", "A call gains when the price rises; a put gains when it falls."),
    ("Strike", "The set price in an option contract."),
    ("Expiration / DTE", "The date an option ends. DTE is days to expiration; "
                         "0-DTE means it ends today."),
    ("Premium", "The price paid for an option. Net premium compares the money spent "
                "on calls with the money spent on puts."),
    ("Spread", "A trade built from two or more options at once, which caps both "
               "the possible gain and the possible loss."),
    ("Credit / debit", "A credit trade pays you money up front; a debit trade "
                       "costs money up front."),
    ("Dealers", "The big firms on the other side of most option trades. They buy "
                "and sell shares to stay balanced, and that can move prices."),
    ("Gamma, walls and the flip", "Measures of where dealers' buying and selling "
                                  "will be strongest. Walls are the strongest levels; "
                                  "the flip is the price where their effect turns "
                                  "from calming the market to speeding it up."),
    ("Implied volatility (IV)", "How much the market expects a price to swing, read "
                                "from option prices. Higher IV means bigger expected "
                                "moves and dearer options."),
    ("Paper trade", "A practice trade with pretend money. Every position on this "
                    "site is a paper trade."),
    ("Sector / ETF", "A sector is a part of the market, such as Technology or "
                     "Energy. An ETF is a fund traded like a stock, such as SPY, "
                     "which holds the whole S&P 500."),
)


def served(section: MenuSection) -> list[tuple[PageGuide, str]]:
    """The pages of ``section`` this origin serves, each with its address
    here. A page that lives nowhere on this origin is left out."""
    out = []
    for page in section.pages:
        href = shell.route_for(page.route)
        if href is not None:
            out.append((page, href))
    return out


def menu_path(route: str) -> str:
    """Where the page sits in the menu, as the header's own trail spells it:
    "In the menu: Strategy > Options > Income Window"."""
    return "In the menu: " + " > ".join(frame.breadcrumb_trail(route))


def _heading(text: str) -> None:
    kit.section_title(text, level=1)


def _para(text: str) -> None:
    ui.label(text).classes(f"text-sm {theme.LABEL} leading-relaxed")


def _numbered(items) -> None:
    for i, (title, body) in enumerate(items, start=1):
        with ui.row().classes("w-full no-wrap gap-3 items-start"):
            ui.label(f"{i}").classes(
                "flex-none w-6 h-6 rounded-full bg-white/[0.08] text-center "
                f"text-[12px] leading-6 font-semibold {theme.LABEL}")
            with ui.column().classes("gap-0 grow min-w-0"):
                ui.label(title).classes(f"text-sm font-semibold {theme.LABEL}")
                ui.label(body).classes(f"text-sm {theme.MUTED} leading-relaxed")


def _page_card(page: PageGuide, href: str) -> None:
    with kit.card(classes="w-full"):
        with ui.row().classes("w-full items-center gap-3 no-wrap"):
            kit.section_title(screen_names.name(page.route), level=2).classes("grow")
            if tours.tour_for(page.route):
                kit.link("Watch the tour", tours.tour_href(page.route, href)).classes(
                    "text-sm shrink-0")
            kit.link("Open this page", href).classes("text-sm shrink-0")
        ui.label(menu_path(page.route)).classes(f"text-[12px] {theme.MUTED}")
        ui.label(page.what).classes(f"text-sm {theme.LABEL} leading-relaxed")
        ui.label("How to use it").classes(f"text-[12px] uppercase {theme.MUTED} pt-1")
        for step in page.how:
            with ui.row().classes("w-full no-wrap gap-2 items-start"):
                ui.label("•").classes(f"flex-none {theme.MUTED}")
                ui.label(step).classes(f"text-sm {theme.MUTED} leading-relaxed")


def render() -> None:
    """The guide, top to bottom."""
    with kit.page(width="form"):
        kit.header(screen_names.name(ROUTE))
        with kit.card(classes="w-full"):
            _heading("What this site is")
            _para(INTRO)

        with kit.card(classes="w-full"):
            _heading("Getting around")
            _numbered(GETTING_AROUND)

        with kit.card(classes="w-full"):
            _heading("What the colours mean")
            for colour, meaning in COLOURS:
                with ui.row().classes("w-full no-wrap gap-2 items-start"):
                    ui.label(colour).classes(
                        f"flex-none w-16 text-sm font-semibold {theme.LABEL}")
                    ui.label(meaning).classes(f"text-sm {theme.MUTED}")

        first = [(r, why, shell.route_for(r)) for r, why in FIRST_VISIT]
        first = [(r, why, href) for r, why, href in first if href is not None]
        if first:
            with kit.card(classes="w-full"):
                _heading("A good first visit")
                for i, (route, why, href) in enumerate(first, start=1):
                    with ui.row().classes("w-full no-wrap gap-2 items-baseline"):
                        ui.label(f"{i}.").classes(f"flex-none text-sm {theme.MUTED}")
                        kit.link(screen_names.name(route), href).classes(
                            "text-sm font-semibold shrink-0")
                        ui.label(why).classes(f"text-sm {theme.MUTED}")

        _heading("Every page, and how to use it")
        _para("The pages in the order the menu lists them, under the menu's own "
              "headings.")
        for section in SECTIONS:
            pages = served(section)
            if not pages:
                continue
            kit.section_title(section.caption, level=2)
            ui.label(section.intro).classes(f"text-sm {theme.MUTED}")
            for page, href in pages:
                _page_card(page, href)

        with kit.card(classes="w-full"):
            _heading("Words you will see")
            for term, meaning in GLOSSARY:
                with ui.column().classes("gap-0 w-full"):
                    ui.label(term).classes(f"text-sm font-semibold {theme.LABEL}")
                    ui.label(meaning).classes(f"text-sm {theme.MUTED} leading-relaxed")
