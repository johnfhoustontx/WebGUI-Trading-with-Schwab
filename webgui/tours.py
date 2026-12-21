"""Narrated page tours: what each tour points at, and what the narrator says.

Pure data, like ``pages.guide``: no bus, no settings, no network. A tour is a
list of ``Step``s; each step names a ``data-tour`` mark (``ui_kit.tour_mark``)
and the sentence or two spoken while the spotlight sits on it.

The spoken words are pre-recorded by ``tools/build_tour_audio.py`` into
``webgui/static/tour/`` (one mp3 per distinct line, plus ``manifest.json``),
because the public origin must never call out at runtime (see
``live_screens.PUBLIC_PINS``). ``tests/test_tours.py`` fails when a line here
has changed without the audio being rebuilt.

Writing rules, the same as the guide's: plain English, no jargon left
unexplained, describe what a part IS and how to READ it, never a value (the
data changes) and never advice to trade. A tour only points; it never clicks.
"""
from __future__ import annotations

import hashlib
import urllib.parse
from dataclasses import dataclass

# The voice and pace every clip is recorded in. Aria is the Desk's default
# spoken-alert voice (``voice.DEFAULT_VOICE``), so the tours sound like the rest
# of the app; the rate is the natural one, slower than the alerts' +8%, because
# this is teaching, not alerting.
VOICE = "en-US-AriaNeural"
RATE = "+0%"

# Where the recorded clips and the manifest live, as served URLs. ``/static`` is
# mounted on both origins (main.py and live_main.py).
STATIC_URL = "/static/tour"


@dataclass(frozen=True)
class Step:
    key: str     # the data-tour mark the spotlight moves to
    text: str    # what the narrator says, and what the caption shows


# Every tour opens with the parts every page shares. "menu" is marked twice in
# frame.py (the rail, and the phone's menu button); the engine uses whichever is
# visible.
OPENING = (
    Step("menu",
         "This is the menu. Every page on the site is listed here, grouped under "
         "headings such as Markets and Strategy. Point at it to see the page names, "
         "or on a phone, tap the menu button at the top left."),
    Step("trail",
         "Up here, the page trail shows where you are in the menu, so you always "
         "know which page you're looking at."),
    Step("market",
         "On the right, the market status tells you whether the stock market is "
         "open or closed, and how long until it next opens or closes. All times on "
         "this site are Central time."),
)

# The last step of every tour: where to go from here.
CLOSING_KEY = "tour-button"


def _closing(page_words: str) -> Step:
    return Step(CLOSING_KEY,
                f"That's {page_words}. You can replay this tour at any time with "
                "this button, and every other page has a tour of its own.")


# Page-specific steps, keyed by the PRIVATE route (frame.build's ``active``),
# which is the same key ``live_screens`` and ``pages.guide`` use.
_PAGES: dict[str, tuple[Step, ...]] = {
    "/desk": (
        Step("desk-header",
             "This is the Desk, the home page, and the best place to start each "
             "day. The Updated time shows how fresh the numbers are. Market read "
             "opens a short summary of what the market is doing right now, and "
             "Trade idea shows the system's latest idea when it has one. Once the "
             "day's written report is out, a Market report button appears here "
             "too."),
        Step("desk-gauges",
             "These dials are a quick read on the whole market. Sentiment shows "
             "whether the overall mood is bullish or bearish. Trend shows which way "
             "prices have been heading, and Momentum shows whether that move is "
             "speeding up or slowing down. The Regime boxes on the right name the "
             "kind of market we're in, such as calm, choppy or trending. Click any "
             "of them to open the full sentiment page."),
        Step("desk-bullbear",
             "The Bull and Bear map splits the market into its sectors, such as "
             "technology, energy and banks. Each chip shows whether that sector "
             "leans bullish or bearish, so you can see which parts of the market "
             "are driving the mood above. Click it to open the full map."),
        Step("desk-dealer",
             "Dealer positioning shows how the big options dealers are placed in "
             "the main stock indexes. Above a level called the flip, dealers tend "
             "to calm price moves down. Below it, they tend to make moves bigger. "
             "The ceiling and floor are prices where dealers are likely to push "
             "back. Click a row for the full chart."),
        Step("desk-board",
             "The Opportunity board lists the stocks the system finds most "
             "interesting right now, each marked buy, neutral or sell. Think of it "
             "as where to start looking, not as a list of trades to make."),
        Step("desk-flow",
             "Flow alerts show the newest unusually large options trades: which "
             "stock, calls or puts, and how big. Big, unusual trades can be an "
             "early clue to what traders expect next."),
        Step("desk-news",
             "Headlines shows the latest market news. Click a story to read the "
             "original article."),
        _closing("the Desk"),
    ),
    "/options/matrix": (
        Step("opportunity-header",
             "This is the Opportunity Board: one row for every stock the "
             "system follows, so you can scan the whole list without "
             "opening each page. The Updated time shows when the board "
             "was last refreshed. It turns amber if the board falls "
             "behind its usual schedule."),
        Step("opportunity-summary",
             "This line counts the board. On the left is how many stocks "
             "are listed and which trading session they cover. On the "
             "right, the Buy, Neutral and Sell chips count how many "
             "stocks carry each overall verdict, a quick read on whether "
             "the list leans one way."),
        Step("opportunity-board",
             "Each row is one stock: its price and move today, its trend "
             "arrows, and whether call and put trading is heating up or "
             "cooling off. P/C is the ratio of put to call trading, and "
             "Vs flip says whether the price is above or below the level "
             "where options dealers switch from calming moves to "
             "enlarging them. Signal is the overall verdict. Score is how "
             "much is going on altogether; the board is sorted by it, and "
             "any heading sorts it another way."),
        _closing("the Opportunity Board"),
    ),
    "/options/flow": (
        Step("flow-filters",
             "These are the filters for today's flow alerts. The Symbol "
             "box narrows the list to one stock. Each Alert type chip is "
             "one kind of alert, with today's count beside it: a premium "
             "shift, where money swings between calls and puts; unusual "
             "volume, where a contract trades far more than usual; an "
             "outsized bet; and a hedging flip. Click a chip to hide that "
             "kind, and All to bring every kind back."),
        Step("flow-table",
             "Each row is one alert, newest first. Time and Age say when "
             "it fired, so you can tell fresh news from this morning's. "
             "What traded names the contract, and, when it is shown, the "
             "bought or sold bar estimates which way the trading leaned. "
             "Green alerts lean bullish, meaning a rise, and red lean "
             "bearish, meaning a fall. Summary puts the alert in one "
             "plain sentence. The list starts fresh each day."),
        Step("flow-followup",
             "Previous session looks back at yesterday's flagged "
             "contracts, the morning after. If the number of open "
             "contracts rose, the trading mostly opened new positions; if "
             "it fell, it mostly closed old ones. Open the section to see "
             "each contract. It is an estimate."),
        _closing("Flow Alerts"),
    ),
    "/options/scanner": (
        Step("signals-tabs",
             "Option Signals shows the trade ideas the system found "
             "today. These small tabs choose how far out the trades are. "
             "0-DTE holds trades expiring within a few days, Swing holds "
             "trades lasting days to weeks, and Directional holds simple "
             "bets on the price going up or down."),
        Step("signals-header",
             "The Updated time shows when the last scan ran, and turns "
             "amber if scans have fallen behind. Why no trade explains "
             "the other side: for each stock, where it stopped on the way "
             "through the last scan, so a short list reads as a careful "
             "scan rather than a broken one."),
        Step("signals-status",
             "This line says what the scan found and when. The Only clear "
             "switch hides any idea that has a block or a caution against "
             "it, or whose data hasn't loaded, leaving only the cleanest "
             "ideas."),
        Step("signals-table",
             "Each row is one trade idea, best first, scored from 0 to "
             "100 for quality. The checkboxes above the table switch "
             "kinds of trade on or off, such as credit spreads or "
             "butterflies. Bias is the direction the trade favours, PoP "
             "is its estimated probability of profit, and Checks shows "
             "whether it passed the system's safety checks. Seen since "
             "and Score trend show how long the idea has been live and "
             "which way its score is moving."),
        Step("signals-detail",
             "Trade detail explains one idea. Choose a row and it shows "
             "the score as a bar, any dealbreakers right under it, the "
             "trade's risk and reward, and every check it passed or "
             "failed. The arrow at the top folds the panel away to give "
             "the table more room."),
        _closing("Option Signals"),
    ),
    "/options/scalp": (
        Step("opening-scalp-glance",
             "Each trading morning at 08:36 Central, after the first five "
             "minutes, the system reads how the market opened for the S&P "
             "500, SPY and QQQ, then updates that read every 15 minutes. "
             "Read this table first: one row per symbol, the direction "
             "now, the trade that fits it, how often that trade usually "
             "wins on mornings like this, and the room before dealer "
             "levels push back. The round icons are every call since the "
             "open, oldest on the left."),
        Step("opening-scalp-symbol",
             "Every symbol has a section like this one, closed until you "
             "open it. Inside are its latest 15-minute call and its 08:36 "
             "call in full, with the morning's inputs, such as overnight "
             "futures and the volatility index, and what moved the chance "
             "of the trade working. It is a reading, not an order."),
        Step("opening-scalp-calls",
             "This section lists all of today's calls in order, so you "
             "can see how the read changed through the morning."),
        Step("opening-scalp-context",
             "Context links to today's written market report, for "
             "background. Nothing in it was fed into the win rates above."),
        Step("opening-scalp-scorecard",
             "The scorecard is the honest record. It grades past calls "
             "for each symbol, and shows how often each trade actually "
             "won beside the rate it was published with. A win means the "
             "trade gained half its entry price before losing half, "
             "within an hour, as modelled rather than as a real fill."),
        _closing("the Opening Scalp"),
    ),
    "/trade/board": (
        Step("rank-board-summary",
             "The Rank Board ranks every stock the system follows by "
             "whether its model expects it to beat or lag the S&P 500 "
             "over the next 20 trading days. This line names the model, "
             "how many stocks it scored, and the day the ranking was made "
             "for. Hide gated leaves only the stocks that passed every "
             "safety check."),
        Step("rank-board-long",
             "Long candidates are the model's favourite buys, the stocks "
             "it expects to do better than the market. Score is the "
             "model's raw reading. Band and Hit show how stocks with "
             "similar scores have done in the past, and Exp shows their "
             "average result against the S&P. Read the Gates column last: "
             "a stock can rank at the top and still be held back by a "
             "safety check, such as an earnings report coming. A gated "
             "stock is a ranking, not a trade."),
        Step("rank-board-short",
             "Short candidates are the stocks the model expects to do "
             "worse than the market. In a rising market, that means "
             "lagging the index, not necessarily falling. DTC, days to "
             "cover, shows how long it would take short sellers to buy "
             "back their shares; a high number means a sharp rise is "
             "possible."),
        Step("rank-board-book",
             "The model paper book follows the board's own picks with "
             "pretend money, so the ranking builds a real record over "
             "time. Each row is one position: its side, when it opened, "
             "its profit or loss, and whether it is still open."),
        _closing("the Rank Board"),
    ),
    "/market": (
        Step("macro-header",
             "This is the Market Dashboard, a board of coloured tiles for "
             "the whole market on one screen. The Updated time here shows "
             "how fresh the prices are, and the tiles refresh by "
             "themselves every few seconds."),
        Step("macro-breadth",
             "Advancing and Declining count how many of the stock tiles "
             "are up and how many are down today. It tells you how broad "
             "the day's move is: a rise with most tiles up is stronger "
             "than one carried by a few big names."),
        Step("macro-new-highs",
             "New highs and New lows count the stocks that set a fresh "
             "high or low today, over the last 52, 13 and 4 weeks. More "
             "new highs than new lows is a sign of a healthy market. "
             "Point at a number to see which sectors the stocks are in."),
        Step("macro-skin",
             "These two buttons change only how the board looks. "
             "Instrument is the plain view, and Heat lattice fills each "
             "tile with colour by how far it has moved. The data is the "
             "same either way."),
        Step("macro-board",
             "The board is grouped into frames, such as stock indexes, "
             "sectors, the biggest companies, bonds, commodities, "
             "currencies and fear gauges like the VIX. Some frames "
             "re-order themselves so the day's biggest gainer comes first "
             "and the biggest loser last."),
        Step("macro-tile",
             "Each tile shows a name, its latest price and its change "
             "today. Green is good for the market and red is bad, so for "
             "fear gauges such as the VIX the colours flip: VIX rising is "
             "red. A tile flashes when its price changes. Point at a tile "
             "for a description, a chart, or a fund's top holdings."),
        _closing("the Market Dashboard"),
    ),
    "/sentiment": (
        Step("sentiment-status",
             "This is the Sentiment page, the market's mood in one place. "
             "This line says which part of the trading day we are in and "
             "when the next reading is due. Readings are taken every "
             "couple of minutes while the market is open."),
        Step("sentiment-mood",
             "Market Sentiment scores the market's mood from 0 to 10. "
             "High means calm and supportive, low means stress and fear. "
             "The needle is today, and the W and M marks on the dial are "
             "the past week's and month's average, so you can see whether "
             "today is better or worse than normal. Model confidence "
             "shows how much the parts of the score agree."),
        Step("sentiment-trend",
             "Market Trend shows which way prices have been heading, read "
             "over a day, a week and a month. The word under the dial "
             "names the trend, and the box at the bottom explains in a "
             "sentence what that kind of trend usually means."),
        Step("sentiment-signals",
             "Signals shows whether the mood is speeding up or slowing "
             "down. The dial is Momentum, and the boxes compare today "
             "with yesterday. The bars below show how fast the score has "
             "changed over three and five days, and how unusual today is "
             "next to the past month. A red Divergence box appears when "
             "the parts of the score disagree."),
        Step("sentiment-regime",
             "The Regime boxes name the kind of market we are in: calm, "
             "choppy, trending, breaking out or stressed. The lit box is "
             "today's. Open the section under it to see how close the "
             "other types are and the clues behind the call."),
        Step("sentiment-details",
             "Press and hold Components to see the parts that make up the "
             "sentiment score, each with its own score and weight, so you "
             "can see what is pulling it up or down. Press and hold Trend "
             "Detail for the trend's own breakdown, including the week "
             "and month."),
        Step("sentiment-daily",
             "These two charts show sentiment and trend through each of "
             "the last five trading days, one reading every two minutes. "
             "The line changes colour with the reading, so you can see "
             "how the mood shifted during the day."),
        _closing("the Sentiment page"),
    ),
    "/sentiment/bullbear": (
        Step("bullbear-clocks",
             "This is the Bull and Bear map: where the market is strong "
             "and where it is weak. These two lines date its two parts. "
             "The scores are worked out once a night, while today's moves "
             "are live prices."),
        Step("bullbear-headline",
             "The headline counts how many of the eleven sectors are "
             "rising and leading the market. The chips under it count "
             "every sector by its four possible states, so you can see "
             "the balance at a glance. It is a count, not a forecast."),
        Step("bullbear-tree",
             "This is the map itself, a tree with one row per sector. "
             "Click a sector to open the industries inside it, and an "
             "industry to see its stocks. Each row says whether it is "
             "rising or falling, and whether it is leading or lagging the "
             "S&P 500. Today is the day's move, and Breadth shows how "
             "many of its members share the trend."),
        Step("bullbear-notes",
             "This note explains the two scores. Trend measures how "
             "steadily prices have climbed or fallen over recent months, "
             "and vs SPY is how much better or worse it did than the S&P "
             "500. Both are scored once a night; only Today is live."),
        _closing("the Bull and Bear map"),
    ),
    "/sentiment/sectors": (
        Step("sectors-controls",
             "This is Sector Performance: how each part of the stock "
             "market has done over the last day, week and month. Expand "
             "all opens every sector to show the industries inside it, "
             "and Collapse closes them again."),
        Step("sectors-regime",
             "This line gives the overall read. Risk-on means money is "
             "going into growth sectors, risk-off means it is moving to "
             "safer ones, and the numbers beside it compare the two "
             "groups. On the right is the share of sectors that are up, "
             "and the market's move with bigger companies counting for "
             "more."),
        Step("sectors-grid",
             "The grid is a heat map. Green is up and red is down, and "
             "the brighter the colour, the bigger the move. Very small "
             "moves stay dark on purpose. Click a sector to open its "
             "industries, or a Day, Week or Month heading to sort by it. "
             "P/C is the put to call ratio, which turns amber when "
             "traders are buying a lot of protection."),
        _closing("Sector Performance"),
    ),
    "/sentiment/rotation": (
        Step("rotation-verdict",
             "This is Sector Rotation, which asks whether money is moving "
             "into the riskier parts of the market or into the safer "
             "ones. The verdict here says Risk-on, money moving into "
             "growth, or Risk-off, money hiding in safer sectors."),
        Step("rotation-gauge",
             "This gauge compares cyclical sectors, the ones that do well "
             "when the economy grows, with defensive ones like utilities. "
             "Left is risk-off and right is risk-on, and the coloured "
             "marks are the trigger lines a move must cross to count."),
        Step("rotation-spread",
             "The spread is the gap between the two groups, set against "
             "its trigger. The sentence under it says whether the signal "
             "has not fired, has only just fired, or has been in place "
             "for a while."),
        Step("rotation-flow",
             "This band shows where the S&P 500's weight is moving. "
             "Sectors money is leaving sit on one side and sectors it is "
             "moving into on the other, and each block's width is that "
             "sector's share of the index."),
        Step("rotation-quadrants",
             "These four panels sort the sectors by strength against the "
             "S&P 500 and by whether that strength is growing. Leading is "
             "strong and strengthening, Weakening is strong but fading, "
             "Lagging is weak and getting weaker, and Improving is weak "
             "but turning up. The bar on each sector shows its momentum."),
        _closing("Sector Rotation"),
    ),
    "/sentiment/rrg": (
        Step("rrg-verdict",
             "This is the Relative Rotation Graph, a map of every sector "
             "against the S&P 500. This strip gives the overall read, "
             "risk-on or risk-off, with the numbers it rests on."),
        Step("rrg-plot",
             "Left to right is a sector's strength against the S&P 500, "
             "and bottom to top is whether that strength is growing. Top "
             "right is Leading, top left Improving, bottom left Lagging "
             "and bottom right Weakening. Sectors tend to travel "
             "clockwise around the centre, so a sector in Improving is "
             "one to watch."),
        Step("rrg-key",
             "A bigger dot means a bigger share of the S&P 500. The tail "
             "behind each dot shows its last five readings, oldest "
             "faintest, so you can see which way it is travelling."),
        _closing("the Relative Rotation Graph"),
    ),
    "/sentiment/momentum": (
        Step("momentum-picker",
             "This is the Momentum page: which parts of the market are "
             "really moving, read as numbered steps from top to bottom. "
             "It is worked out once a night, not live. Level switches the "
             "page between sub-industries and single stocks."),
        Step("momentum-regime",
             "Step one asks whether momentum is worth following today at "
             "all. The lit card is today's condition: Favorable means "
             "steady trends, Neutral means choppy, and Suppressed means a "
             "risk of sharp reversals."),
        Step("momentum-dispersion",
             "Dispersion measures how differently stocks are moving, from "
             "0, where everything moves together, to 100, a wide spread. "
             "Momentum works best when there is a real gap between "
             "winners and losers."),
        Step("momentum-agree",
             "Step two compares three levels: sectors, sub-industries and "
             "stocks. The bright part of each bar is the names in their "
             "level's top quarter. On the right, Align counts the stocks "
             "whose sub-industry and sector are both strong too. Click a "
             "name to see its breakdown below."),
        Step("momentum-quadrants",
             "Step three sorts the names into four groups by strength and "
             "by whether that strength is building. Leading is strong and "
             "rising, Improving is weak but turning up, Weakening is "
             "strong but slowing, and Lagging is weak and falling. The "
             "strongest names in each are listed."),
        Step("momentum-score",
             "Step four takes one name apart. The score is built from "
             "five parts: trend, strength against the S&P 500, "
             "acceleration, how smooth the climb was, and how many "
             "members join in. Each bar shows how far that part is above "
             "or below the average."),
        Step("momentum-ranks",
             "Step five follows the top names' ranks over recent "
             "sessions. A line climbing steadily is more convincing than "
             "one that jumped in a single day."),
        Step("momentum-leaderboard",
             "Full leaderboard opens the complete ranked table for this "
             "level. Under it, four short notes spell out what this page "
             "cannot see, such as today's news or an upcoming earnings "
             "date."),
        _closing("the Momentum page"),
    ),
    "/options/gamma": (
        Step("gamma-header",
             "This is Dealer Positioning. It shows where the big options "
             "dealers would have to buy or sell to stay balanced. Their "
             "buying and selling can hold a price in place or push it "
             "further, so these levels often act as floors and ceilings. "
             "The Updated time shows how fresh the numbers are."),
        Step("gamma-views",
             "These tabs measure the same dealer positions four ways. "
             "Gamma is the place to start: it shows where dealers' "
             "hedging calms moves down or makes them bigger. Charm shows "
             "how that shifts as time passes, Delta shows which way "
             "dealers lean overall, and Vanna shows how it shifts when "
             "volatility, the size of swings traders expect, changes. "
             "Point at a tab for a longer explanation."),
        Step("gamma-controls",
             "Pick any symbol here. The page opens on the S&P 500 index, "
             "and the short line beside the controls says whether your "
             "symbol is live or still loading. The switches and pickers "
             "change how the charts are drawn: Level movement traces "
             "where the key levels sat through the day, Spot sets how the "
             "price is drawn, and Value, Show and Scale change what the "
             "heat map's colours mean. Point at any of them for a short "
             "explanation."),
        Step("gamma-chart",
             "This chart has one bar for each strike price, the prices "
             "options are written at. A longer bar means more dealer "
             "exposure there, and its colour tells you whether their "
             "hedging tends to calm moves or make them bigger. The lines "
             "mark today's price, the flip, and the walls. Above the flip "
             "dealers tend to calm moves; below it they tend to make them "
             "bigger. The call wall often acts as a ceiling, the put wall "
             "as a floor."),
        Step("gamma-heatmap",
             "The heat map shows the same exposure through the day. Time "
             "runs left to right, and the strike prices up the side line "
             "up with the bars beside it. Stronger colour means more "
             "exposure. The price drawn over it shows where the market "
             "actually traded, so you can watch it move toward a strong "
             "level or bounce off one. On symbols with options expiring "
             "today, a small hedge pressure strip sits underneath."),
        Step("gamma-status",
             "This small line is the data's health check. The coloured "
             "word says whether collection is running, followed by the "
             "market session, when the data was last scanned and when it "
             "will be scanned next, and a short summary of the tab you "
             "are on."),
        Step("gamma-projection",
             "Open this for a guide to the close projection, shown only "
             "on symbols with options expiring today. As those options "
             "run out of time, dealers' hedging drifts even if the price "
             "stands still. The amber outlines, the projected flip line "
             "and the hedge pressure strip show where that drift would "
             "leave things by the close. It's a baseline if nothing else "
             "happens, not a forecast."),
        _closing("Dealer Positioning"),
    ),
    "/options/net-premium-flow": (
        Step("net-premium-flow-header",
             "This is Net Premium and Flow. It shows where the money in "
             "options is going today: whether more is being spent on "
             "calls, which are bets on a rise, or on puts, which are bets "
             "on a fall."),
        Step("net-premium-flow-views",
             "These two tabs show the same idea two ways. Net Premium, "
             "where the page opens, plots many symbols at once. Flow "
             "follows one symbol through the day: its price, the money in "
             "its calls and in its puts, and the difference between the "
             "two."),
        Step("net-premium-flow-symbols",
             "On the Net Premium tab, these boxes choose which symbols to "
             "plot. The group tabs, Indices and Broad, SPDR Sectors and "
             "Mega-caps, only filter the list, so your picks stay ticked "
             "when you switch groups. Select all, Only this group and "
             "Clear all change the picks quickly, and each symbol keeps "
             "its own colour."),
        Step("net-premium-flow-chart",
             "The chart draws one line per symbol. Above zero means more "
             "money in calls, below zero more in puts. Switch Dollars to "
             "Skew percent to compare a big name with a small one on the "
             "same scale. Premium here is today's trading valued at "
             "current option prices, so read it as a picture of where the "
             "money sits, not as a count of buying and selling."),
        _closing("Net Premium and Flow"),
    ),
    "/options/expected-move": (
        Step("expected-move-header",
             "This is Expected Move. It draws how far the options market "
             "expects a stock to move by a date you choose, as a cone "
             "around its price chart. Nothing is placed anywhere; it only "
             "draws."),
        Step("expected-move-controls",
             "Type a symbol and load it, then pick an expiration date, "
             "and the cone is drawn. You can also choose a strike price, "
             "as a put or a call, to see where it sits against the cone. "
             "Look-back sets how much price history the chart shows, and "
             "Draw draws it again with your choices."),
        Step("expected-move-chart",
             "The chart shows the daily price, and the two lines fanning "
             "out to the right are the cone: the upper and lower edges of "
             "the move the market expects by that date. They come from "
             "implied volatility, the size of swings option prices are "
             "betting on. A wider cone means bigger expected swings, and "
             "prices outside it are ones the market thinks are unlikely "
             "to be reached."),
        _closing("Expected Move"),
    ),
    "/options/calculator": (
        Step("calculator-header",
             "This is the Calculator. It shows what an options trade "
             "would make or lose before you would ever place it, and "
             "nothing is placed anywhere. Rate my trade gives a quick "
             "verdict on the trade you build, and Open in Simulator "
             "carries it over to the Simulator to try what-ifs."),
        Step("calculator-entry",
             "Start here. Type a ticker and press Enter or Load, and the "
             "symbol's real strike prices load, with its current price "
             "shown as Spot. Choose a Strategy, such as a single option, "
             "a spread or an iron condor, and pick an expiration date "
             "from the strip. When live prices are shown, a chain of "
             "option prices appears too: clicking a bid sells that option "
             "and clicking an ask buys it."),
        Step("calculator-legs",
             "These are the legs, the separate options that make up your "
             "trade. Each row is one option: bought or sold, a call or a "
             "put, its strike, its expiration and its price. Change any "
             "of them and the results follow. Where no live prices are "
             "shown, type what you would pay or receive for each leg."),
        Step("calculator-assumptions",
             "The pricing assumptions are tucked away here because you "
             "rarely need them: the stock price, the implied volatility, "
             "which is the size of swings option prices are betting on, "
             "the interest rate, a what-if change in volatility, the "
             "number of contracts, and how many strikes the matrix shows."),
        Step("calculator-results",
             "This is where the results appear once every leg has a "
             "price. Six cards show what you pay or collect up front, the "
             "most you could lose, the most you could make, the return on "
             "that risk, the breakeven prices, and the chance of "
             "finishing with a profit."),
        Step("calculator-matrix",
             "The P/L matrix shows profit or loss at each stock price, "
             "down the side, on each date up to expiration, across the "
             "top. Green cells make money and red cells lose it, and "
             "today's price is marked, so you can see how the trade does "
             "as the price moves and time passes."),
        _closing("the Calculator"),
    ),
    "/options/simulator": (
        Step("simulator-header",
             "This is the Simulator, a what-if tool for an options trade: "
             "what it would be worth if the price moved, or as time "
             "passed. Nothing is placed anywhere. Build a trade here, or "
             "bring one over from the Calculator."),
        Step("simulator-entry",
             "Start here. Type a ticker and press Enter or Load, then "
             "choose a Strategy, such as a spread or an iron condor, and "
             "an expiration date from the strip. The trade's pieces land "
             "on real strike prices for that symbol."),
        Step("simulator-legs",
             "These are the legs, the separate options that make up the "
             "trade. Each row is one option: bought or sold, a call or a "
             "put, its strike and its expiration. Change any of them and "
             "everything below is worked out again."),
        Step("simulator-position",
             "The Position tiles sum up the trade: what you pay or "
             "collect to open it, the most it could make, the most it "
             "could lose, and its breakeven, the price where it stops "
             "losing money."),
        Step("simulator-whatif",
             "This is the what-if chart. The curve shows the trade's "
             "profit or loss across a range of stock prices, in the green "
             "above zero and the red below. Move the Price change slider "
             "to shift the price, and the Time passed slider to step "
             "forward in days. The readout says what the trade would be "
             "worth there."),
        _closing("the Simulator"),
    ),
    "/options/swing": (
        Step("finder-scan",
             "This is the Strategy Finder. Type a stock's ticker symbol "
             "here, such as SPY, and press Scan. The system builds every "
             "options strategy it can for that one stock and ranks them, "
             "best first. The sentence at the top of the page lists the "
             "fixed filters every scan uses, and scans run only during "
             "set hours on trading days."),
        Step("finder-summary",
             "This strip sums up the last scan: the stock and its price, "
             "which way the system thinks it is heading, how sure it is, "
             "and whether volatility is high or low. Vol Rank compares "
             "how big a move option prices expect today with their own "
             "recent range, so a high number means options are dear. The "
             "counts say how many strategies were found and when the scan "
             "ran."),
        Step("finder-chips",
             "These chips sort the results into families, such as "
             "spreads, straddles or calendars, and each shows how many "
             "ideas of that kind were found. Choosing one narrows the "
             "list to that family; All shows everything again. A chip "
             "only changes what is shown, never the scan itself."),
        Step("finder-picks",
             "The top picks are the best idea from each family, one card "
             "each. A card names the strategy, its score and grade, the "
             "expiration date and the options it uses. The small picture "
             "shows profit or loss at each price on that date, the red "
             "and green bar compares the most it can lose with the most "
             "it can make, and the thin bar shows the chance it ends with "
             "a profit."),
        Step("finder-table",
             "The ranked list holds every strategy the scan found, "
             "highest score first. Each row gives the strikes, meaning "
             "the prices written into the options, the expiration, the "
             "cost, the most it can make and lose, and its probability of "
             "profit. Click a column heading to sort by it, and use the "
             "page arrows to see more rows."),
        _closing("the Strategy Finder"),
    ),
    "/options/rescue": (
        Step("rescue-controls",
             "This page helps with an options trade that has gone against "
             "you. Start here: pick the kind of trade you hold, such as a "
             "put spread, type the stock's symbol and press Load. That "
             "fills in the expiration dates and strike prices you can "
             "choose from. Expiry sets the date your trade ends, and "
             "Contracts sets how many you hold."),
        Step("rescue-legs",
             "Each row here is one leg of your trade, meaning one option "
             "in it. Set whether it is a call or a put, whether you "
             "bought it, which is long, or sold it, which is short, its "
             "date, its strike price, how many, and the premium, the "
             "price per share you received or paid."),
        Step("rescue-compute",
             "When the trade is laid out, this button prices it against "
             "the market and works out ways to repair it. Nothing is "
             "placed anywhere; the answer is advice only, and rescues run "
             "only during set hours on trading days."),
        Step("rescue-advice",
             "The answer appears here as a ranked list of cards, best "
             "first: for example roll the trade to a later date, widen "
             "it, close it, or leave it alone. Each card shows what the "
             "change costs or pays after commission, the worst and best "
             "case it leaves you with, and the reasons behind it. A "
             "warning badge flags a choice that makes the worst case "
             "bigger."),
        _closing("the Rescue page"),
    ),
    "/options/income": (
        Step("income-header",
             "This is the Income Window: trades that collect money up "
             "front, with 30 to 45 days to run, ranked across the whole "
             "watch list. The Updated time shows when the board was last "
             "confirmed. The scan runs once each morning, so it does not "
             "change during the day."),
        Step("income-status",
             "The status line counts the ideas on today's board and how "
             "many stocks were scanned. If it says some were too cheap to "
             "sell, option prices on those stocks were low compared with "
             "their past, so the scan left them out on purpose."),
        Step("income-table",
             "Each row is one idea: a put spread, a call spread, a "
             "cash-secured put, which means being ready to buy the "
             "shares, or a covered call on shares already owned. Credit "
             "is the money collected, Capital is the cash it ties up, and "
             "Return on capital compares the two, so different trades can "
             "be ranked fairly. PoP is the probability of profit, and "
             "Earnings says whether a company report lands before the "
             "trade ends. Best ideas come first; click a heading to sort."),
        _closing("the Income Window"),
    ),
    "/options/captured": (
        Step("captured-table",
             "Captured Signals are trade ideas the system wrote down so "
             "it can check, over time, whether they worked. Newest are "
             "first. Action says what to do now: green to take profit, "
             "red to cut the loss, amber to hold. Entry is what the idea "
             "took in, Mark is what it would cost to close now, and Open "
             "P/L, profit or loss, is the difference. Stop and Target are "
             "the levels where it closes."),
        Step("captured-footer",
             "This footer sums up the day: how many ideas were captured "
             "and closed today, the profit or loss already booked by "
             "today's closes, and the open profit or loss on everything "
             "still running. A dash means the ideas have not been priced "
             "yet."),
        Step("captured-detail",
             "The trade detail panel shows one idea in full. Click any "
             "row and its score, warnings and numbers appear here. The "
             "arrow at the top folds the panel away to give the table "
             "more room."),
        Step("captured-tracked",
             "Tracked structures are other kinds of trades the scanner "
             "records just to measure how they turn out. They are not "
             "trades: none holds money. Entry and Now are prices per "
             "share, and Open result is the profit or loss for one "
             "contract so far."),
        Step("captured-results",
             "Tracked results by structure scores each kind once its rows "
             "have closed: how many closed, the share that were winners, "
             "the total result, and the average return on the money at "
             "risk. Over time it shows which kinds of trade tend to work."),
        _closing("Captured Signals"),
    ),
    "/options/paper": (
        Step("paper-trades",
             "The Paper Ledger records option trades taken with pretend "
             "money. This first frame, Trades, holds hand-entered trades "
             "and a daily SPY trade. Each row shows the strikes, the "
             "expiration, how many contracts, the Entry, positive for "
             "money taken in and negative for money paid, the most it can "
             "lose, and its profit or loss. Status says whether it is "
             "still open."),
        Step("paper-ideas",
             "Trade ideas are the system's hourly ideas, booked here so "
             "their results can be compared with the trades beside them. "
             "They read the same way, column for column."),
        Step("paper-shadow",
             "Shadow ideas are ideas booked quietly, never posted, to "
             "test other ways of picking trades against the hourly ones. "
             "A frame with no rows is not shown at all."),
        Step("paper-summary",
             "P/L by account totals the ledger, one line for each kind of "
             "trade plus a total. Realized is profit or loss already "
             "locked in by closed trades, Open is on trades still "
             "running, and Win rate is the share of closed trades that "
             "made money."),
        Step("paper-detail",
             "The trade detail panel shows one trade in full. Click any "
             "row in the ledger and its numbers appear here. The arrow at "
             "the top folds the panel away to give the tables more room."),
        _closing("the Paper Ledger"),
    ),
    "/options/shares": (
        Step("shares-header",
             "This page lists the shares the practice account owns. Some "
             "option trades end by turning into 100 shares for each "
             "contract, and those shares land here. The Updated time "
             "shows when the list was last confirmed."),
        Step("shares-status",
             "The status line counts the lots, meaning separate purchases "
             "of shares, the total number of shares, and what they cost "
             "altogether. When the account holds no shares, it says so "
             "here."),
        Step("shares-table",
             "Each row is one lot. How acquired says whether the shares "
             "came from an option being assigned, which means exercised, "
             "or were bought by hand. Cost basis is the price paid per "
             "share. Mark and Unrealized stay blank on purpose, because "
             "nothing here re-prices the shares. Covering call names a "
             "call already sold against those shares; blank means none."),
        _closing("the Shares page"),
    ),
    "/news": (
        Step("news-filters",
             "This is Market News, the latest market headlines in one "
             "list. Type a ticker or a word in this box to narrow the "
             "list. The All, High, Med and Low picker shows only stories "
             "of that importance, and each source chip, with its story "
             "count, hides or shows that source. These filters only "
             "change what you see; they never change the news itself."),
        Step("news-trending",
             "Most mentioned shows the tickers named in the most recent "
             "stories, each with how many stories mention it. Click one "
             "to see only its headlines, and click it again to clear. On "
             "the right, the count tells you how many stories are showing "
             "out of the whole list."),
        Step("news-headlines",
             "Each line is one story: the time it was published in "
             "Central time, how likely it is to move markets, the "
             "headline, the tickers it names and where it came from. High "
             "stories have a red edge, medium ones an amber edge. Click a "
             "headline to read the full story on its own site."),
        Step("news-next",
             "Next on the calendar is the very next scheduled event or "
             "economic data release, such as a jobs report or an interest "
             "rate decision, with a countdown to when it happens."),
        Step("news-calendar",
             "The economic calendar lists what is coming up, grouped by "
             "day with today first. A badge tells each kind apart, such "
             "as FOMC for the Federal Reserve's rate meetings, a speech, "
             "a data release, a dividend or a new listing. Items marked "
             "High are the ones most likely to move markets."),
        Step("news-sec",
             "SEC filings are official papers companies must file with "
             "the regulator, newest first. The chips pick a kind: insider "
             "buys, where a company's own executives buy its shares, "
             "offerings, where a company sells new shares, and "
             "registrations. Each line shows the form, the company and "
             "when it was filed."),
        _closing("Market News"),
    ),
    "/news/x": (
        Step("x-feed-header",
             "This is the X Feed: posts from the market accounts the "
             "system follows on X, formerly Twitter, gathered into one "
             "list. The status here shows whether the feed is live and "
             "how often it checks for new posts. If it turns red, new "
             "posts have stopped arriving for now."),
        Step("x-feed-trending",
             "Most mentioned shows the stock tickers, written with a "
             "dollar sign on X, that come up most in the posts shown, "
             "each with its count. Beside it, the count tells you how "
             "many posts are showing."),
        Step("x-feed-posts",
             "Each line is one post, newest first, with its time and a "
             "word for its kind: a post, a repost of someone else's, or a "
             "reply. Brand new posts are marked New in green. Click a "
             "line to open the whole post with its pictures, and from "
             "there you can open it on X."),
        Step("x-feed-accounts",
             "The accounts panel lists every account this feed follows, "
             "grouped by topic, with when each was last checked. Click a "
             "group to see the accounts in it."),
        _closing("the X Feed"),
    ),
    "/symbol": (
        Step("ticker-subject",
             "This is the Ticker page, everything the system knows about "
             "one stock in one place. Type a ticker in this box and press "
             "Enter. Beside it are the price and today's change. The tag "
             "shows how well the site covers the stock: Scanned means it "
             "is followed closely all day, and Not covered means this "
             "site does not follow it, not that something is wrong."),
        Step("ticker-structure",
             "Structure shows where the big options dealers are "
             "positioned in this stock. The bar runs from the put wall, a "
             "likely floor, to the call wall, a likely ceiling, with "
             "today's price and the flip marked on it. Above the flip, "
             "dealers tend to calm moves; below it, they tend to make "
             "them bigger. Net GEX, short for gamma exposure, sums up "
             "which way that pull runs."),
        Step("ticker-volatility",
             "Volatility is how much the price is expected to swing. Vol "
             "Rank shows where today's expected swing sits against this "
             "stock's own past, from 0, quiet, to 100, wild. IV versus HV "
             "compares the swing options prices expect with the swing the "
             "stock actually had recently. Expected move turns that into "
             "a typical up or down range for a day and a week."),
        Step("ticker-context",
             "Context places the stock in the bigger picture: what kind "
             "of market we're in, its sector and industry, and its spot "
             "on the Bull and Bear map, which says whether it is rising "
             "or falling and leading or lagging the market. The last line "
             "gives its next earnings date, when the company reports its "
             "results."),
        Step("ticker-signals",
             "Today's signals lists any option setups the scanner found "
             "in this stock today. The tag says which list it came from: "
             "0-DTE options expire today, while Swing ones last days to "
             "weeks. The score rates the setup, and the small line shows "
             "how its score has moved since it was first seen. A quiet "
             "day simply shows none."),
        Step("ticker-flow",
             "Flow alerts are today's unusually large options trades in "
             "this stock, newest first: the time, whether they were calls "
             "or puts, and how big they were."),
        Step("ticker-news",
             "In the news gathers the latest headlines and company "
             "filings that name this stock, newest first, with the time "
             "and the source. Click a headline to read the full story."),
        _closing("the Ticker page"),
    ),
}

# Pages whose tour needs the page filled in from the address first: the tour
# button and the guide's link add this query so every section is showing.
SAMPLE_QUERY: dict[str, str] = {
    "/symbol": "symbol=SPY",
}


def tour_mark(element, key: str):
    """Mark ``element`` as the part of the page a tour step named ``key``
    points at (an invisible ``data-tour`` attribute; nothing else changes).
    Returns the element, so it wraps a builder call in place."""
    element.props(f'data-tour="{key}"')
    return element


def tour_for(route: str) -> tuple[Step, ...]:
    """The whole tour for ``route`` (opening + page steps), or ``()``."""
    page = _PAGES.get(route)
    return OPENING + page if page else ()


def tour_href(route: str, href: str) -> str:
    """``href`` (this origin's address for ``route``) with the query that opens
    the page with its tour offered, plus any sample input the tour needs."""
    query = {**dict(urllib.parse.parse_qsl(SAMPLE_QUERY.get(route, ""))), "tour": "1"}
    return f"{href}?{urllib.parse.urlencode(query)}"


def routes() -> tuple[str, ...]:
    """Every route that has a tour."""
    return tuple(_PAGES)


def clip_id(text: str, voice: str = VOICE, rate: str = RATE) -> str:
    """The file stem a line is recorded under. Voice and rate are part of the
    key, so changing either re-records everything rather than mixing voices."""
    return hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]


def manifest() -> dict:
    """What ``tour.js`` reads: per route, the steps with their clip files."""
    return {
        "voice": VOICE,
        "rate": RATE,
        "tours": {
            route: [{"key": s.key, "text": s.text, "clip": f"{clip_id(s.text)}.mp3"}
                    for s in tour_for(route)]
            for route in routes()
        },
        "query": dict(SAMPLE_QUERY),
    }
