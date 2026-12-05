"""The twenty-seven screens published on the public live origin.

PURE DATA -- no NiceGUI import -- so the route registration, the thumbnail
capture script and the static grid on neuralstrike.co all read one source and
cannot disagree about what is published.

⚠ Every route here is served UNAUTHENTICATED. Adding one is publishing it.
``tests/test_live_screens.py`` refuses the known control surfaces, but that list
cannot be exhaustive: the question to ask of a new entry is not "is it on the
forbidden list" but "would I put this on a billboard".
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Screen:
    """One published screen.

    ⚠ ``frozen=True`` stops the ATTRIBUTES being rebound; it does not make the
    two dicts immutable. That is deliberate and sufficient here -- every field
    is read at startup and never written, and ``SETTINGS_PINS`` below builds a
    NEW dict rather than aliasing one -- but it means a caller that mutated
    ``s.settings`` would edit the table for the whole process. Nothing does; a
    ``MappingProxyType`` would buy immutability at the cost of making the
    literals below unreadable.
    """

    slug: str            # URL segment AND capture filename stem
    route: str           # the public route
    title: str           # the tile caption and the browser title
    module: str          # dotted path under `pages`
    private_route: str   # where the PRIVATE app serves this same page
    kwargs: dict = field(default_factory=dict)   # pins passed to render()
    settings: dict = field(default_factory=dict)  # app_settings pins for this screen
    # Drawn as a picture tile on neuralstrike.co/live.html (and so captured by
    # tools/capture_live_shots.py). False for the interactive tools: a capture
    # of an empty form sells nothing, so they are reached from the site's
    # Tools cards only (removed from the grid 2026-09-21 at the owner's ask;
    # the site's Tools menu that also listed them went 2026-10-24).
    tile: bool = True
    # The slug of the tile this screen is linked from instead, as a small
    # text link under that tile's caption (implies ``tile=False``). The four
    # extra $SPX Dealer Positioning views hang off the $SPX Gamma tile.
    parent: str = ""
    # The ONE screen whose route takes ``?symbol=`` (the dossier: the board,
    # the Desk and the flow tape link to a ticker's). ``live_main`` gives that
    # page function its one parameter; ``pages.symbol.render`` allow-lists it
    # through ``shared.symbols.clean_symbol``. Every other route takes none.
    symbol_param: bool = False


_NETPREM = {"gamma_netprem_group": "indices",
            "gamma_netprem_symbols": ["SPY", "QQQ", "BIG10"],
            "gamma_netprem_mode": "dollars"}

SCREENS = (
    Screen("desk", "/desk", "The Desk", "desk", "/desk"),
    Screen("opportunity", "/opportunity", "Opportunity Board", "options.matrix",
           "/options/matrix"),
    Screen("flow", "/flow", "Flow Alerts", "options.flow", "/options/flow"),
    # Skin A is Instrument (the owner's choice for /macro, 2026-12-04; it was
    # the Heat Lattice, B). The page reads it from app_settings, so this is a
    # settings pin rather than a render kwarg.
    Screen("macro", "/macro", "Macro Board", "market", "/market",
           settings={"macro_skin": "A"}),
    Screen("sentiment", "/sentiment", "Sentiment", "sentiment", "/sentiment"),
    Screen("bullbear", "/bullbear", "Bull / Bear Map", "sentiment_bullbear",
           "/sentiment/bullbear"),
    # Collapsed is already the page's build state (state["expanded"] = set()).
    Screen("sectors", "/sectors", "Sector & Industry", "sentiment_sectors",
           "/sentiment/sectors"),
    Screen("rotation", "/rotation", "Sector Rotation", "sentiment_rotation",
           "/sentiment/rotation"),
    Screen("rrg", "/rrg", "RRG", "sentiment_rrg", "/sentiment/rrg"),
    Screen("momentum", "/momentum", "Momentum", "sentiment_momentum",
           "/sentiment/momentum", kwargs={"level": "industry"}),
    # ⚠ THE TWO GAMMA SCREENS BOTH NAME /options/gamma, AND THIS ONE IS FIRST.
    # ``PUBLIC_ROUTES`` keeps the first, so a Dealer Positioning click-through
    # (the Flow Alerts tape) lands here rather than on Net Prem -- see the note
    # on ``_public_routes`` below.
    #
    # The PUBLIC GAMMA PAGE (2026-09-22): the app's dropdown over every symbol
    # options_svc collects, and its subtabs less Term and Net Prem. It replaced
    # nine pinned screens ($SPX GEX, SPY and QQQ GEX, $SPX Charm, DEX, Vanna and
    # Term, Premium Divergence on SPY and QQQ); their routes REDIRECT here
    # (``RETIRED_ROUTES``). It WRITES: a pick asks options_svc to keep the
    # symbol live (``bus_client.request_public_gamma`` on cmd:gamma_public, the
    # live ACL user's fifth write selector), which costs no Schwab call. Roadmap:
    # docs/plans/2026-09-21-public-gamma-any-symbol-roadmap.md.
    Screen("gamma", "/gamma", "Gamma", "options.gamma", "/options/gamma",
           kwargs={"public": True}),
    # Net Prem stays a screen of its own (decision D3): symbol-INDEPENDENT, so
    # the dropdown would mean nothing on it.
    Screen("net-premium", "/net-premium", "Net Prem", "options.gamma",
           "/options/gamma", kwargs={"view": "Net Prem"}, settings=_NETPREM),
    # OPTION SIGNALS (2026-10-07): the Market Scanner, first in the site's Tools
    # menu. A pure READER - the day's signals off cache:options:scan_day, which
    # options_svc publishes whoever is looking - and it writes nothing.
    # ⚠ No ``public=True`` here, deliberately: ``scanner.render`` reads the
    # PROCESS's origin (``shell.is_public``), so there is no keyword whose
    # absence would serve the owner's page. What it leaves out there: Run scan,
    # the Paper trade / Calculator / Expected Move footer, the paper-result
    # toasts, the "new" badges and the Paper book check line (the ledger caps
    # are refused in ``checks_feed.read_context``). Every visitor draws from
    # ONE build of the rows (``scanner_shared``).
    # Design: docs/plans/2026-10-07-public-option-signals-design.md.
    Screen("signals", "/signals", "Option Signals", "options.scanner",
           "/options/scanner", tile=False),
    # ⚠ THE ONE SCREEN THAT WRITES. A visitor's Scan puts one validated symbol
    # on cmd:finder_public (bus_client.request_public_scan; the live ACL user's
    # only write selector) and options_svc answers it. ``public=True`` hands off
    # to pages/options/finder_live.py before the private Finder builds anything.
    # Roadmap: docs/plans/2026-09-21-public-strategy-finder-roadmap.md.
    Screen("finder", "/finder", "Strategy Finder", "options.swing",
           "/options/swing", kwargs={"public": True}, tile=False),
    # The SECOND screen that writes: a visitor's strikes loads and rescue
    # requests go on cmd:rescue_public (bus_client.request_public_ladder /
    # request_public_rescue; the live ACL user's second write selector).
    # ``public=True`` hands off to pages/options/rescue_live.py before the
    # private page builds its at-risk board, which reads the owner's paper book.
    # Blueprint: docs/plans/2026-09-21-public-rescue-adhoc-roadmap.md.
    Screen("rescue", "/rescue", "Rescue my Sh*tty trade", "options.rescue",
           "/options/rescue", kwargs={"public": True}, tile=False),
    # The THIRD and FOURTH screens that write, and the two share their streams:
    # a visitor's chain and expiration loads go on cmd:tools_public, and the
    # pricing (the Calculator's P&L and implied IV, the Simulator's sweep) on
    # cmd:tools_public_math (bus_client.request_public_tool / request_public_math;
    # the live ACL user's tools and math write selectors). ``public=True``
    # hands off to pages/options/calc_live.py / sim_live.py before the private
    # page builds anything, so the owner's calc_* / sim_* commands and the
    # single-user shared_position / page_state stores never exist here; the
    # two hand a position across through TAB storage (public_handoff), one
    # visitor per browser tab.
    # Blueprint: docs/plans/2026-09-21-public-calculator-simulator-design.md.
    Screen("calculator", "/calculator", "Calculator", "options.calculator",
           "/options/calculator", kwargs={"public": True}, tile=False),
    Screen("simulator", "/simulator", "Simulator", "options.simulator",
           "/options/simulator", kwargs={"public": True}, tile=False),
    # The third Strategy Tool (2026-10-24), and the FIFTH screen that writes - on
    # the Calculator's own stream: a visitor's chain and expiration loads, and
    # the cone itself (``em``), go on cmd:tools_public through
    # bus_client.request_public_tool, so no new write selector was needed.
    # ``public=True`` hands off to pages/options/em_live.py before the private
    # page builds anything (the owner's em_chain / expected_move commands and
    # shared_position never exist here). The three tools share the frame's
    # Strategy Tools tab strip, and the Live Desk shows the three as ONE card,
    # Strategy Tools, opening the Calculator.
    Screen("expected-move", "/expected-move", "Expected Move",
           "options.expected_move", "/options/expected-move",
           kwargs={"public": True}, tile=False),
    # A pure READER - the one Tools screen that writes nothing. Reads
    # cache:news:feed_public (items from feeds flagged public in
    # config/news.toml, re-checked at every publish). ``public=True`` hands off to
    # pages/news_live.py before the private page builds its Refresh.
    # ⚠ The live ACL user's ``~cache:*`` read grant ALSO covers the private
    # cache:news:feed - a wildcard cannot exclude one key - so what keeps the
    # private feed off this origin is code, pinned by tests/test_news_live.py.
    # Design: docs/plans/2026-09-25-news-feed-design.md.
    Screen("news", "/news", "Market News", "news", "/news",
           kwargs={"public": True}, tile=False),
    # X FEED (2026-11-24): the watched X accounts' posts, a pure READER. It reads
    # cache:xfeed:latest_public and cache:xfeed:accounts_public, which xfeed_svc
    # writes with only the accounts config/xfeed.toml [public] names and no
    # account error text. No ``public=True``: ``xfeed.render`` hands off to
    # pages/xfeed_live.py on the PROCESS's origin (``shell.is_public``). As with
    # Market News, the ``~cache:*`` read grant also covers the private pair, so
    # what keeps it off this origin is code, pinned by tests/test_xfeed_live.py.
    # It and Market News share the frame's Market News tab strip.
    # ⚠ Its route is /x-feed, NOT the private /news/x: a public route equal to a
    # private one shadows it in the shared app's auth sweep, a set
    # tests/test_auth_covers_every_route.py holds closed.
    Screen("x-feed", "/x-feed", "X Feed", "xfeed", "/news/x", tile=False),
    # THREE READ-ONLY SCREENS (2026-12-04), each a READER that writes nothing
    # on this origin. Reached from the rail, so no Live Desk picture (tile).
    # ⚠ Their routes differ from the private ones on purpose: a public route
    # equal to a private one shadows it in the shared app's auth sweep, a set
    # tests/test_auth_covers_every_route.py holds closed.
    #
    # The SYMBOL DOSSIER: only what the app publishes for everyone. It looks
    # nothing up (no Schwab fetch) and reads no dossier (each is a ticker the
    # OWNER looked up), no paper book and only the news feed's public pair; a
    # symbol the app neither scans nor collects reads NOT COVERED. No Refresh,
    # no Find trades, no Expected Move (both hand-offs share one stash across
    # visitors), no Your position band. Gated on the process in pages/symbol.py.
    Screen("symbol", "/ticker", "Symbol", "symbol", "/symbol", tile=False,
           symbol_param=True),
    # OPENING SCALP: the 08:36 call off cache:options:scalp, with no Refresh.
    Screen("opening-scalp", "/opening-scalp", "Opening Scalp", "options.scalp",
           "/options/scalp", tile=False),
    # TRADE ANALYZER's RANK BOARD, the one symbol-independent screen of the four
    # (the other three show the owner's last analysis). No Rebuild, and the
    # trade shell builds no command bar here: no Symbol box (Enter is an
    # analyze) and no Deep Dive / AI Query (a paid Claude call each). The model
    # paper book it shows is the model's, not the owner's.
    Screen("rank-board", "/rank-board", "Rank Board", "trade_board",
           "/trade/board", tile=False),
    # THE OPTIONS GROUP'S BOOKS (2026-12-04, the owner's decision): Income,
    # Captured Signals, Paper Ledger and Shares, READ-ONLY. Paper money only;
    # Paper Account was not asked for and stays private. Each page draws none
    # of its commands (Refresh, Reprice, Close, Delete, Analyze, the Income
    # board's open-in-account button) and no Expected Move hand-off (a stash
    # every visitor would share): test_live_commands.py.
    Screen("income", "/income", "Income", "options.income", "/options/income",
           tile=False),
    Screen("captured-signals", "/captured-signals", "Captured Signals",
           "options.captured", "/options/captured", tile=False),
    Screen("paper-ledger", "/paper-ledger", "Paper Ledger", "options.paper",
           "/options/paper", tile=False),
    Screen("shares", "/shares", "Shares", "options.shares", "/options/shares",
           tile=False),
)


# Routes an earlier screen table published, and where each now REDIRECTS (a 308,
# registered by ``live_main``). Links to them were shared -- the tiles, anyone's
# bookmarks -- so they must not 404. No state
# rides the redirect: carrying the old route's symbol or view would be a deep
# link, which the public Gamma page does not take (decision D4), so each opens
# on $SPX GEX. Pure data, like the table above; ``tests/test_live_main.py``
# pins the route set to screens + these + the static mount.
RETIRED_ROUTES = {
    "/gamma/spy": "/gamma",
    "/gamma/qqq": "/gamma",
    "/charm": "/gamma",
    "/dex": "/gamma",
    "/vanna": "/gamma",
    "/term": "/gamma",
    "/premium-divergence/spy": "/gamma",
    "/premium-divergence/qqq": "/gamma",
}

def _public_routes() -> dict:
    """``{private route: the route THIS origin serves that page at}``.

    DERIVED, so there is no second table to keep in step: every Screen already
    names both ends, and ``tests/test_live_navigation.py`` reads ``main.py`` to
    check that ``private_route`` really is where the private app renders that
    module — the one field with no consequence on the private app, and so the
    one a typo would hide in until a visitor hit a 404.

    A private route that no screen names is simply ABSENT, which is the answer
    a caller needs: ``/options/paper`` and ``/options/captured``
    are the owner's positions and are deliberately unpublished, so a control
    pointing at one must not be drawn as a link rather than be given a
    stand-in. Nothing here ever resolves to the private app's own host.

    ⚠ FIRST WINS, and that is the one place this table's ORDER matters: ten
    screens render ``options.gamma`` under different pins, and a click asking
    for Dealer Positioning means the plain Gamma board, not Net Prem. Asserted
    in the tests rather than left to be discovered."""
    out: dict = {}
    for s in SCREENS:
        out.setdefault(s.private_route, s.route)
    return out


PUBLIC_ROUTES = _public_routes()


# Pins that belong to the ORIGIN rather than to any one screen.
#
# ⚠ ``voice_enabled`` DEFAULTS TRUE, and the Desk's spoken alerts are not a
# bundled sound file: ``webgui/voice.py`` synthesizes each phrase through
# ``edge_tts``, which is a NETWORK call to a Microsoft endpoint, and writes the
# mp3 into ``webgui/data/voice/``. Unpinned, this origin would drive outbound
# calls on anonymous traffic -- one per new flow alert per visitor on the live
# path (``desk.speak_phrases``), plus up to 32 on the FIRST Desk build
# (``desk._prewarm_clips``, which unlike the live path has no market-hours
# gate). ``/voice`` is not mounted in this process, so not one of those clips
# could ever be played.
#
# Here rather than in the Desk screen's own ``settings`` because the reason is
# the ORIGIN, not the screen: public, so nothing that spends money, calls out,
# or writes. A Desk-attached pin would read as "the Desk publishes voice off",
# implying some other screen could publish it on. These are applied LAST so an
# origin rule wins, and ``tests/test_live_screens.py`` refuses a screen that
# names one of these keys at all, so the two dicts cannot silently disagree.
PUBLIC_PINS = {"voice_enabled": False}

# The union of every screen's settings pins plus the origin's, which is what the
# live entrypoint freezes. ⚠ Pins are process-wide, not per-request:
# app_settings is a module singleton. That is fine only because no two screens
# pin the SAME key to DIFFERENT values -- asserted in tests/test_live_screens.py.
SETTINGS_PINS = {**{k: v for s in SCREENS for k, v in s.settings.items()},
                 **PUBLIC_PINS}
