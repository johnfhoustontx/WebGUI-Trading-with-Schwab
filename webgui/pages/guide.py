"""How to Use This App: a plain-English tour of the site, for a first visit.

Top to bottom: what the site is beside a search box, a suggested first visit, a
small picture of the screen whose parts explain themselves, what the colours
mean, a tile for every page with its details beside the tiles (under the tile
on a narrow window), and the handful of trading words the pages use. A search
narrows the tiles and the words and hides the rest.

The layout is the owner's own design of 2026-12-26. Its copy of the menu and
the top bar is not drawn: the app's frame is already around this page.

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
from frame_geometry import HEADER_PX
from nicegui import ui

from pages import ui_kit as kit
from pages.options import theme
from pages.ui_guard import guard

ROUTE = "/guide"


@dataclass(frozen=True)
class PageGuide:
    """One page in the tour: the PRIVATE route (its address in the app, which
    ``shell.route_for`` maps to this origin), a one-line summary for its tile,
    what it is, and how to use it."""
    route: str
    short: str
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
    "tools let you test trades of your own."
)
PAPER_ONLY = "Nothing here places a real trade."
PAPER_NOTE = (
    "Every position you see is paper money (a practice account). All times are "
    "US Central (CT) on a 24-hour clock, so 15:00 is 3 pm."
)
DISCLAIMER = ("Educational and simulation software, not investment advice. This "
              "site places no orders.")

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
    ("Green", "Up, rising, or leaning bullish (good for buyers)."),
    ("Red", "Down, falling, or leaning bearish (good for sellers)."),
    ("Amber", "Take care: a warning, a stale number, or a market session outside "
              "regular hours."),
    ("Grey", "Flat, closed, or no data yet."),
)

FIRST_VISIT = (
    ("/desk", "For the big picture of the day in one screen."),
    ("/market", "To see what stocks, bonds, oil, gold and the dollar are doing."),
    ("/options/matrix", "To see which stocks have the most going on right now."),
    ("/symbol", "To look up any one of those stocks in detail."),
    ("/options/scanner", "For the trade ideas the system found today."),
    ("/options/calculator", "To test a trade of your own before you would place it."),
)

START_HERE = MenuSection(
    "START HERE",
    "The rows at the very top of the menu, above the first heading.",
    (
        PageGuide("/desk",
                  "The whole day on one screen",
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
                  "Stocks, bonds, oil, gold, the dollar",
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
                  "Look up any one stock",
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
                  "Likely floors and ceilings",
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
                  "Is money going to calls or puts?",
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
                  "Scan every stock at a glance",
                  "A one-glance grid of every stock the system follows, so you can "
                  "scan the whole list without opening each page.",
                  ("Each row is one stock: its price and move today, whether call "
                   "and put activity is heating up or cooling off, and one overall "
                   "verdict (buy, neutral or sell).",
                   "Score is how much is going on in that stock altogether; the "
                   "board is sorted by it. Click any heading to sort another way.",
                   "Click a symbol to open its Symbol page.")),
        PageGuide("/options/flow",
                  "Today's unusual options activity",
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
                  "News, calendar and filings",
                  "Market News: the latest headlines on the left; the economic "
                  "calendar, what is coming next and company filings on the right.",
                  ("Type a ticker or a word in the box to filter the headlines.",
                   "HIGH, MED and LOW mark how much a story is likely to move "
                   "markets; the picker can show only the high-impact ones.",
                   "Click a headline to read the full story on its own site. The X "
                   "Feed tab at the top shows posts from the market accounts the "
                   "system follows on X.")),
        PageGuide("/news/x",
                  "Posts from market accounts on X",
                  "Posts from the market accounts the system follows on X "
                  "(Twitter), newest first, in one list.",
                  ("Each line is one post with its time and account. Click it to "
                   "read the whole post.",
                   "The list on the right shows which accounts are followed.")),
        PageGuide("/sentiment",
                  "The market's mood, 0 to 10",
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
                  "Where it is strong and weak",
                  "Where the market is strong and where it is weak, as a tree: the "
                  "eleven sectors, the industries inside each, and the stocks "
                  "inside those.",
                  ("Click a row to open the level below it.",
                   "Each row says whether it is rising or falling and whether it is "
                   "leading or lagging the market.")),
        PageGuide("/sentiment/sectors",
                  "Heat map by day, week, month",
                  "How each part of the stock market has done over the last day, "
                  "week and month, painted as a heat map.",
                  ("Green is up and red is down; the brighter the colour, the bigger "
                   "the move. Very small moves stay dark on purpose.",
                   "Click a sector to open the industries inside it.")),
        PageGuide("/sentiment/rotation",
                  "Risk-on or risk-off?",
                  "Is money moving into the riskier parts of the market or into the "
                  "safer ones?",
                  ("The one-word verdict at the top says Risk-on (money moving "
                   "into growth) or Risk-off (money hiding in safer sectors).",
                   "The gauge shows how strong that shift is: left is risk-off, "
                   "right is risk-on.")),
        PageGuide("/sentiment/rrg",
                  "Where each sector is heading",
                  "A map of every sector against the S&P 500, showing which way "
                  "each one is heading.",
                  ("Top right is Leading, top left Improving, bottom left Lagging "
                   "and bottom right Weakening.",
                   "Sectors tend to travel clockwise around the centre, so a sector "
                   "in Improving is one to watch.")),
        PageGuide("/sentiment/momentum",
                  "What is really moving",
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
                  "What a trade could make or lose",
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
                  "\"What if?\" for a trade",
                  "\"What if?\" for a trade: what it would be worth if the price "
                  "moved, or time passed.",
                  ("Load a ticker and pick a Strategy, or bring a trade over from "
                   "the Calculator.",
                   "Move the price and date sliders to see how the trade's value "
                   "changes.")),
        PageGuide("/options/expected-move",
                  "How far a stock may travel",
                  "Draws how far the market expects a stock to move by a chosen "
                  "date, as a cone around the price chart.",
                  ("Pick a symbol and an expiration date.",
                   "Prices outside the cone are ones the market thinks are unlikely "
                   "to be reached. A wider cone means the market expects bigger "
                   "swings.")),
        PageGuide("/options/scanner",
                  "Today's trade ideas, scored",
                  "Option Signals: the trade ideas the system found today, each "
                  "scored from 0 to 100 for quality.",
                  ("The small tabs at the top choose how far out the trades are: "
                   "0-DTE (expiring within a few days), Swing (days to weeks) and "
                   "Directional (a simple bet on up or down).",
                   "Higher scores are better. Click a row to see why it was chosen, "
                   "its risk and reward, and the checks it passed.")),
        PageGuide("/options/income",
                  "Trades that pay up front",
                  "Trades that collect money up front, 30 to 45 days out, ranked "
                  "across the whole watch list. Found once each morning.",
                  ("Each row is one idea - a put spread, a call spread, or a "
                   "cash-secured put - with what it pays and what it risks.",
                   "Read it as a menu of ideas, best first.")),
        PageGuide("/options/captured",
                  "Did past ideas work?",
                  "Trade ideas the system wrote down so it can check, over time, "
                  "whether they worked.",
                  ("Newest first. Each row shows how the idea is doing now.",
                   "Click a heading to sort.")),
        PageGuide("/options/paper",
                  "Practice trades and results",
                  "The practice ledger: option trades taken with pretend money, "
                  "with their profit or loss.",
                  ("Each row is one trade: its prices, expiration, size and result.",
                   "Click a row to see its details.")),
        PageGuide("/options/portfolio",
                  "The account the system trades",
                  "The practice account the system trades by itself. It opens and "
                  "closes its own positions; trades sent by hand are on the Paper "
                  "Ledger.",
                  ("The cards at the top show the account's value, cash, profit "
                   "or loss and how many positions are open.",
                   "It works once an hour, on the hour, from 09:00 to 14:00, so a "
                   "target reached at 09:15 is acted on at 10:00. A position that "
                   "reaches its expiration is settled just after the close.")),
        PageGuide("/options/shares",
                  "Shares the practice account owns",
                  "The shares the practice account owns. Some option trades end by "
                  "turning into 100 shares per contract; those shares land here.",
                  ("Each row shows how the shares were acquired, what they cost and "
                   "what they are worth now.",)),
        PageGuide("/options/rescue",
                  "Repair a trade gone wrong",
                  "Help with a trade that has gone against you.",
                  ("Enter the trade - the symbol, its strikes and expiration - and "
                   "the page ranks ways to repair it: roll it to a later date, "
                   "narrow it, or close it.",
                   "Each choice shows what it costs and the risk you would be left "
                   "with.")),
        PageGuide("/options/scalp",
                  "The 08:36 read of the open",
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
                  "Best strategies for one stock",
                  "Strategy Finder: pick one stock and it ranks every options "
                  "strategy it can build for it, best first.",
                  ("Type a ticker and click Scan (or press Enter).",
                   "The top picks appear first, then the full ranked list. The "
                   "chips filter the list to one kind of strategy.")),
        PageGuide("/trade",
                  "A read on one stock",
                  "Trade Analyzer's first screen: a read on one stock over the "
                  "next one to eight weeks, and over the longer term.",
                  ("Type a ticker in the bar at the top and press Enter. The same "
                   "bar and the same stock are shared by all four Trade Analyzer "
                   "tabs.",
                   "The short-term read leads with what to do (buy, sell short, "
                   "stand aside and so on) and how confident the model is.")),
        PageGuide("/trade/evidence",
                  "Why the read says what it says",
                  "Why the read on the Overview says what it says, and how often "
                  "reads like it have been right.",
                  ("Each bar is one thing the model looks at, scored against "
                   "today's other stocks.",)),
        PageGuide("/trade/board",
                  "Every stock, best to worst",
                  "Rank Board: every stock the system follows, ranked, with its "
                  "favourite buys and its favourite sells side by side.",
                  ("Read the GATES column: a stock can rank at the top and still be "
                   "held back by a safety check (an earnings report coming, for "
                   "example). A gated stock is a ranking, not a trade.",)),
        PageGuide("/trade/plan",
                  "Entry, stop and target",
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
                  "The real Schwab holdings",
                  "The real Schwab holdings, with live profit and loss. This is "
                  "the one page that shows real money rather than practice "
                  "trades.",
                  ("The tabs at the top switch between Holdings, Sectors and "
                   "Performance.",
                   "On Holdings each account has a card: its shares and its "
                   "options, with a spread shown as one row.")),
        PageGuide("/eod",
                  "How the day went",
                  "The end-of-day report: what the scanner found and how each "
                  "practice book did today, this week and this month.",
                  ("Read the tiles at the top first, then the table for each "
                   "book.",)),
        PageGuide("/blog",
                  "Put an entry on the website",
                  "Puts an entry on the public website's Blog, or takes one off.",
                  ("Upload an HTML file to make a draft. Nothing is public until "
                   "you press Publish.",)),
        PageGuide("/social",
                  "Picture cards to share",
                  "The picture card of every blog entry and posted trade idea, "
                  "ready for sharing.",
                  ("Newest first. Each row shows the card, what it is and when "
                   "it was published.",)),
        PageGuide("/model-health",
                  "Were the forecasts right?",
                  "A check on the system's own forecasts: have the chances it "
                  "stated matched what happened?",
                  ("Each row is one stated chance. A lower Brier score is "
                   "better.",
                   "It only reports. Nothing here changes a signal or a "
                   "setting.")),
        PageGuide("/manuals",
                  "The five full manuals",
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


def page_icon(route: str) -> str:
    """The picture the menu draws for this page: its own, else its group's,
    else the Material icon its menu row names."""
    for key in (route, *frame.breadcrumb_trail(route)):
        if key in frame.NAV_ART:
            return frame.nav_art(key, "")
    rows = frame.OPTIONS_RAIL + frame.FLAT_NAV + [
        row for _label, _icon, children in frame._NAV_GROUPS for row in children]
    return next(icon for r, _label, icon in rows if r == route)


def _hit(query: str, *texts: str) -> bool:
    return query in " ".join(texts).lower()


def find_pages(section: MenuSection, query: str) -> list[tuple[PageGuide, str]]:
    """The served pages of ``section`` that ``query`` matches (all of them for
    a blank one), the pages whose NAME matches first."""
    q = query.strip().lower()
    pages = served(section)
    if not q:
        return pages
    found = [(p, href) for p, href in pages
             if _hit(q, screen_names.name(p.route), p.short, p.what,
                     menu_path(p.route), *p.how)]
    return sorted(found, key=lambda f: not _hit(q, screen_names.name(f[0].route)))


def find_words(query: str) -> list[tuple[str, str]]:
    q = query.strip().lower()
    return [w for w in GLOSSARY if not q or _hit(q, *w)]


SEARCH_PROMPT = "What do you want to do?"
TRIES = ("earnings", "gamma", "sector", "risk", "news")
PAGES_NOTE = "In the order the menu lists them. Pick one to see how it works."
NO_PAGES = "No page matches that. Try a shorter word, such as “news” or “dealer”."


def pages_note(query: str, count: int) -> str:
    if not query.strip():
        return PAGES_NOTE
    return f"{count} page matches" if count == 1 else f"{count} pages match"


# ── the look ────────────────────────────────────────────────────────────────
_P = theme.THEME["palette"]
_S = theme.THEME["semantic"]
_BODY = f"text-sm leading-relaxed text-[{_P['text']}]"
_H2 = f"text-[22px] leading-tight font-semibold {theme.LABEL}"
_NAME = f"text-sm font-semibold leading-snug {theme.LABEL}"
# A raw <button>: these are tiles and list rows with content inside them, not
# action buttons, so the kit's four kinds do not apply.
_RAW = "text-left cursor-pointer font-[inherit]"
_TILE = f"{_RAW} rounded-xl border-[1.5px] hover:border-[{_P['focus']}]"
_TILE_ON = f"border-[{_P['focus']}] bg-[{_P['btn_hover']}]"
_TILE_OFF = f"border-[{_P['card_border']}] bg-[{_P['card_bg']}]"
_NUM = ("flex-none w-6 h-6 rounded-full text-center text-[13px] leading-6 "
        "font-bold")
_NUM_ON = f"bg-[{_P['focus']}] text-[{_P['page_bg3']}]"
_NUM_OFF = f"bg-[{_P['btn_border']}] text-[{_P['title']}]"
_RULE = f"border-[{_P['card_border']}]"
_GO = (f"rounded-[10px] px-4 py-2.5 text-sm font-semibold !no-underline "
       f"bg-[{_P['primary']}] hover:bg-[{_P['primary_hover']}] !text-[{_P['page_bg3']}]")
_GO_2 = (f"rounded-[10px] px-4 py-2.5 text-sm font-semibold !no-underline border "
         f"border-[{_P['btn_border']}] hover:bg-[{_P['btn_hover']}] !text-[{_P['focus']}]")
# The details sit beside the tiles from this width up, and under the picked
# tile below it. Both are drawn and CSS shows one, so no width reaches Python.
# Never a bare ``hidden``: Quasar owns that class and marks it !important.
_PANEL_TOP = f"top-[{HEADER_PX + 20}px]"   # clear of the fixed top bar
_WIDE_ONLY = "max-[1143px]:hidden"
_NARROW_ONLY = "min-[1144px]:hidden"
_COLOUR_BAR = {"Green": theme.FILL_POS, "Red": theme.FILL_NEG,
               "Amber": f"bg-[{_S['warning']}]", "Grey": f"bg-[{_S['neutral']}]"}
_COLOUR_TEXT = {"Green": theme.TXT_POS, "Red": theme.TXT_NEG,
                "Amber": theme.TXT_WARN, "Grey": theme.TXT_NEUTRAL}


def _heading(text: str, note: str = ""):
    """A section's heading and the sentence beside it, which it returns."""
    with ui.row().classes("w-full items-baseline gap-x-4 gap-y-1"):
        ui.label(text).classes(_H2).props("role=heading aria-level=2")
        return ui.label(note).classes(f"text-sm {theme.MUTED}")


def _swap(element, on: bool, on_classes: str, off_classes: str) -> None:
    element.classes(remove=off_classes if on else on_classes,
                    add=on_classes if on else off_classes)


def _raw_button(classes: str, on_click):
    return ui.element("button").props("type=button").classes(
        classes).on("click", guard(on_click))


def _detail(page: PageGuide, href: str, *, title: bool) -> None:
    """One page's details. ``title`` is off under a tile, which names it."""
    if title:
        with ui.row().classes("w-full items-center gap-4 no-wrap"):
            ui.icon(page_icon(page.route)).classes("text-[48px] flex-none")
            with ui.column().classes("gap-0.5 min-w-0"):
                ui.label(screen_names.name(page.route)).classes(_H2).props(
                    "role=heading aria-level=3")
                ui.label(menu_path(page.route)).classes(f"text-[13px] {theme.MUTED}")
    else:
        ui.label(menu_path(page.route)).classes(f"text-[13px] {theme.MUTED}")
    ui.label(page.what).classes(f"text-[17px] leading-normal {theme.LABEL}")
    with ui.row().classes("gap-2.5"):
        kit.link("Open this page", href).classes(_GO)
        if tours.tour_for(page.route):
            kit.link("Watch the tour", tours.tour_href(page.route, href)).classes(_GO_2)
    ui.label("How to use it").classes(_NAME)
    for step in page.how:
        with ui.row().classes("w-full no-wrap gap-2 items-start"):
            ui.label("•").classes(f"flex-none text-sm leading-relaxed {theme.MUTED}")
            ui.label(step).classes(_BODY)


# ── the sections ────────────────────────────────────────────────────────────
def _first_visit() -> None:
    first = [(r, why, shell.route_for(r)) for r, why in FIRST_VISIT]
    first = [(r, why, href) for r, why, href in first if href is not None]
    if not first:
        return
    with ui.column().classes("w-full gap-5"):
        _heading("A good first visit")
        with ui.element("div").classes(
                "w-full grid gap-x-5 gap-y-6 "
                "grid-cols-[repeat(auto-fit,minmax(170px,1fr))]"):
            for i, (route, why, href) in enumerate(first, start=1):
                with kit.link("", href).classes("!no-underline flex flex-col gap-3"):
                    with ui.row().classes("w-full items-center gap-3 no-wrap"):
                        ui.icon(page_icon(route)).classes("text-[44px] flex-none")
                        if i < len(first):
                            ui.element("span").classes(
                                f"grow h-0.5 bg-[{_P['btn_border']}]")
                    with ui.column().classes("gap-0.5"):
                        with ui.row().classes("gap-2 no-wrap items-baseline"):
                            ui.label(f"{i}").classes(
                                f"text-[17px] font-semibold text-[{_P['focus']}]")
                            ui.label(screen_names.name(route)).classes(
                                f"text-[17px] font-semibold {theme.LABEL}")
                        ui.label(why).classes(_BODY)


def _getting_around() -> None:
    """A small drawing of the screen beside the seven explanations. Picking a
    part of the drawing, or a title, opens that part's explanation."""
    parts, numbers, titles, texts = {}, {n: [] for n in range(1, 8)}, {}, {}

    def pick(n: int) -> None:
        for k in range(1, len(GETTING_AROUND) + 1):
            on = k == n
            _swap(parts[k], on, _TILE_ON, _TILE_OFF)
            parts[k].props(f"aria-pressed={'true' if on else 'false'}")
            titles[k].props(f"aria-expanded={'true' if on else 'false'}")
            for number in numbers[k]:
                _swap(number, on, _NUM_ON, _NUM_OFF)
            texts[k].set_visibility(on)

    def number(n: int) -> None:
        numbers[n].append(ui.label(f"{n}").classes(f"{_NUM} {_NUM_OFF}"))

    def part(n: int, classes: str):
        parts[n] = _raw_button(f"{_TILE} {_TILE_OFF} w-full min-w-0 p-2 sm:p-3 {classes}",
                               lambda: pick(n)).props(
            f'aria-label="{GETTING_AROUND[n - 1][0]}"')
        return parts[n]

    def sample(text: str, classes: str = "") -> None:
        ui.label(text).classes(f"text-[13px] text-[{_P['text']}] {classes}")

    def bar(classes: str) -> None:
        ui.element("span").classes(f"h-2 rounded {classes}")

    with ui.column().classes("w-full gap-4"):
        _heading("Getting around", "Click any part of the screen to see what it does.")
        with ui.element("div").classes("w-full flex flex-wrap gap-x-8 gap-y-7"):
            with ui.element("div").classes(
                    "grow-[6] shrink basis-[300px] min-w-0 flex flex-col flex-nowrap "
                    "gap-2 p-2.5 "
                    f"rounded-2xl border border-[{_P['btn_border']}] bg-[{_P['page_bg2']}]"):
                with part(4, "flex flex-wrap items-center gap-x-3 gap-y-2"):
                    number(4)
                    ui.element("img").classes("w-6 h-6").props(
                        'src=/static/img/neuralstrike-mark.svg alt=""')
                    sample("Markets › Dealer Positioning", "grow")
                    ui.icon("play_circle").classes(f"text-[22px] text-[{_P['focus']}]")
                    sample("To close 02:14:08")
                    ui.label("Market open").classes(
                        f"px-2.5 py-0.5 {theme.BADGE_POS}")
                with ui.element("div").classes("grow flex flex-nowrap gap-2"):
                    with ui.element("div").classes(
                            "flex-none w-[38%] max-w-[190px] min-w-0 flex flex-col "
                            "flex-nowrap gap-2"):
                        with part(1, "grow flex flex-col flex-nowrap gap-2"):
                            number(1)
                            for route in ("/desk", "/market", "/symbol"):
                                with ui.element("span").classes("flex flex-nowrap items-center gap-2"):
                                    ui.icon(page_icon(route)).classes(
                                        "text-[20px] flex-none")
                                    sample(screen_names.name(route))
                        with part(2, "flex flex-nowrap items-center gap-2"):
                            number(2)
                            sample("MARKETS", "grow min-w-0 font-semibold")
                            sample("6", "max-sm:hidden")
                        with part(7, "flex flex-wrap items-center gap-2"):
                            number(7)
                            for stem in ("home", "market-report", "blog"):
                                ui.icon(frame._ART_URL.format(stem)).classes("text-[20px]")
                    with ui.element("div").classes("grow basis-0 min-w-0 flex flex-col flex-nowrap gap-2"):
                        with part(3, "flex flex-wrap items-center gap-x-4 gap-y-1.5"):
                            number(3)
                            sample("Calculator",
                                   f"font-semibold border-b-2 border-[{_P['focus']}]")
                            sample("Simulator")
                        with part(5, "flex items-center gap-2.5"):
                            number(5)
                            sample("Updated 12:45")
                        with part(6, "grow flex flex-col flex-nowrap gap-3.5"):
                            number(6)
                            with ui.element("span").classes(
                                    "w-full grid items-center gap-x-2 gap-y-3.5 "
                                    "grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)]"):
                                for head in ("Symbol", "Score ▾", "Today"):
                                    sample(head, "font-semibold")
                                for symbol, score, day in (
                                        ("AAPL", "w-[92%]", f"w-[62%] {theme.FILL_POS}"),
                                        ("NVDA", "w-[71%]", f"w-[38%] {theme.FILL_NEG}"),
                                        ("SPY", "w-[48%]", f"w-[24%] {theme.FILL_POS}")):
                                    sample(symbol, "justify-self-start border-b-2 "
                                                   f"border-dotted border-[{_P['focus']}]")
                                    bar(f"{score} bg-[{_P['focus']}]")
                                    bar(day)
            # The height the longest explanation needs, so opening one does
            # not move the page under the reader's mouse.
            with ui.element("div").classes(
                    "grow-[5] shrink basis-[300px] min-w-0 min-h-[440px]"):
                for n, (title, text) in enumerate(GETTING_AROUND, start=1):
                    with ui.element("div").classes(f"border-b {_RULE}"):
                        titles[n] = _raw_button(
                            f"{_RAW} w-full min-h-[44px] py-1.5 flex flex-nowrap "
                            "items-center gap-3.5",
                            lambda n=n: pick(n))
                        with titles[n]:
                            number(n)
                            ui.label(title).classes(_NAME)
                        texts[n] = ui.label(text).classes(f"{_BODY} pb-3.5 pl-[38px]")
    pick(1)


def _colours() -> None:
    with ui.column().classes("w-full gap-4"):
        _heading("What the colours mean")
        with ui.element("div").classes(
                "w-full grid gap-x-7 gap-y-5 "
                "grid-cols-[repeat(auto-fit,minmax(230px,1fr))]"):
            for colour, meaning in COLOURS:
                with ui.column().classes("gap-0.5"):
                    ui.element("div").classes(
                        f"w-full h-1.5 mb-2.5 {_COLOUR_BAR[colour]}")
                    ui.label(colour).classes(
                        f"text-[17px] font-semibold {_COLOUR_TEXT[colour]}")
                    ui.label(meaning).classes(_BODY)


class _Tiles:
    """Every page as a tile, and the picked one's details."""

    def __init__(self) -> None:
        self.note = _heading("Every page, and how to use it")
        with ui.element("div").classes("w-full flex flex-nowrap items-start gap-7"):
            self.list = ui.column().classes("grow basis-0 min-w-0 gap-7")
            self.panel = ui.column().classes(
                f"{_WIDE_ONLY} flex-none w-[clamp(360px,29%,520px)] sticky {_PANEL_TOP} "
                f"gap-4 p-6 rounded-2xl border border-[{_P['btn_border']}] "
                f"bg-[{_P['page_bg1']}]").props('role=region aria-label="Page details"')
        self.found: dict[str, tuple[PageGuide, str]] = {}
        self.tiles: dict = {}
        self.under: dict = {}
        self.picked = FIRST_VISIT[0][0]
        self.under_open = True

    def show(self, query: str) -> None:
        """Draw the tiles ``query`` matches."""
        groups = [(s, find_pages(s, query)) for s in SECTIONS]
        self.found = {p.route: (p, href) for _s, pages in groups for p, href in pages}
        self.tiles, self.under = {}, {}
        self.note.set_text(pages_note(query, len(self.found)))
        self.list.clear()
        with self.list:
            for section, pages in groups:
                if pages:
                    self._group(section, pages)
            if not self.found:
                ui.label(NO_PAGES).classes(_BODY)
        self.under_open = True
        self._paint(self.picked if self.picked in self.found
                    else next(iter(self.found), None))

    def _group(self, section: MenuSection, pages) -> None:
        with ui.column().classes("w-full gap-2.5"):
            with ui.row().classes("items-baseline gap-x-3 gap-y-0.5"):
                ui.label(section.caption).classes(_NAME).props(
                    "role=heading aria-level=3")
                ui.label(section.intro).classes(f"text-sm {theme.MUTED}")
            with ui.element("div").classes(
                    "w-full grid gap-2 grid-cols-[repeat(auto-fill,minmax(250px,1fr))]"):
                for page, _href in pages:
                    self._tile(page)

    def _tile(self, page: PageGuide) -> None:
        route = page.route
        self.tiles[route] = _raw_button(
            f"{_TILE} {_TILE_OFF} min-h-[68px] px-3.5 py-2.5 flex flex-nowrap items-center "
            "gap-3.5",
            lambda: self.pick(route))
        with self.tiles[route]:
            ui.icon(page_icon(route)).classes("text-[30px] flex-none")
            with ui.element("span").classes("min-w-0"):
                ui.label(screen_names.name(route)).classes(_NAME)
                ui.label(page.short).classes(f"text-[13px] leading-snug {theme.MUTED}")
        self.under[route] = ui.column().classes(
            f"{_NARROW_ONLY} col-span-full gap-3 px-3.5 pt-2 pb-5")
        self.under[route].set_visibility(False)

    def pick(self, route: str) -> None:
        """Picking the open tile again closes the details under it; the panel
        of a wide window has no closed state."""
        self.under_open = not (route == self.picked and self.under_open)
        self._paint(route)

    def _paint(self, route) -> None:
        """Mark ``route`` picked and draw its details; None draws nothing."""
        for r, tile in self.tiles.items():
            on = r == route
            _swap(tile, on, _TILE_ON, _TILE_OFF)
            tile.props(f"aria-pressed={'true' if on else 'false'}")
            self.under[r].clear()
            self.under[r].set_visibility(on and self.under_open)
        self.panel.clear()
        self.panel.set_visibility(route is not None)
        if route is None:
            return
        self.picked = route
        with self.panel:
            _detail(*self.found[route], title=True)
        with self.under[route]:
            _detail(*self.found[route], title=False)


def _words(box, query: str) -> None:
    words = find_words(query)
    box.set_visibility(bool(words))
    box.clear()
    with box:
        _heading("Words you will see")
        with ui.element("div").classes("w-full columns-[300px] gap-9"):
            for term, meaning in words:
                with ui.element("div").classes(
                        f"break-inside-avoid py-3 border-t {_RULE}"):
                    ui.label(term).classes(_NAME)
                    ui.label(meaning).classes(_BODY)


def _welcome(on_search) -> tuple:
    """The page's title and introduction beside the search box. Returns the
    search field and its Clear button."""
    with ui.element("div").classes("w-full flex flex-wrap items-end gap-x-14 gap-y-7"):
        with ui.column().classes("grow-[5] shrink basis-[300px] min-w-0 gap-3"):
            ui.label(screen_names.name(ROUTE)).classes(
                f"text-[38px] leading-[1.12] font-semibold {theme.LABEL}").props(
                "role=heading aria-level=1")
            ui.label(INTRO).classes(f"{_BODY} max-w-[82ch]")
            with ui.column().classes("gap-0 max-w-[82ch]"):
                ui.label(PAPER_ONLY).classes(_NAME)
                ui.label(PAPER_NOTE).classes(_BODY)
        with ui.column().classes("grow-[4] shrink basis-[280px] min-w-0 gap-3"):
            ui.label(SEARCH_PROMPT).classes(
                f"text-[17px] font-semibold {theme.LABEL}")
            field = kit.search_field(
                SEARCH_PROMPT, placeholder="Search pages and words",
                on_change=guard(lambda e: on_search(e.value or "")))
            with ui.row().classes("items-center gap-2"):
                ui.label("Try").classes(f"text-sm {theme.MUTED}")
                for word in TRIES:
                    with _raw_button(
                            f"{_RAW} min-h-[36px] px-3.5 rounded-full border "
                            f"border-[{_P['btn_border']}] hover:bg-[{_P['btn_hover']}]",
                            lambda word=word: field.set_value(word)):
                        ui.label(word).classes(f"text-sm text-[{_P['text']}]")
                clear = kit.button("Clear search", kind="quiet",
                                   on_click=lambda: field.set_value(""))
                clear.set_visibility(False)
    return field, clear


def render() -> None:
    """The guide, top to bottom. No ``kit.header``: the page's own large title
    takes its place, and there is no data to stamp with a time."""
    def search(query: str) -> None:
        blank = not query.strip()
        clear.set_visibility(not blank)
        idle.set_visibility(blank)
        tiles.show(query)
        _words(words, query)

    with kit.page().classes("!gap-12 pt-4"):
        _field, clear = _welcome(search)
        idle = ui.column().classes("w-full gap-12")
        with idle:
            _first_visit()
            _getting_around()
            _colours()
        with ui.column().classes("w-full gap-4"):
            tiles = _Tiles()
        words = ui.column().classes("w-full gap-4")
        if shell.is_public():
            ui.label(DISCLAIMER).classes(f"text-[13px] {theme.MUTED}")
        search("")
