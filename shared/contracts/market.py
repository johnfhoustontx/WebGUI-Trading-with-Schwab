from typing import Literal

from pydantic import NonNegativeInt, field_validator, model_validator

from .envelope import _Base


class MarketDashboard(_Base):
    """Market-dashboard payload (cache:market:dashboard).

    The single view market_svc publishes each poll tick. ``categories`` is an
    ORDERED list (frame layout order) of ``{"category": str, "tiles": [tile, …]}``
    where each tile is a display-ready dict:
    ``{display, description, category, last, change, change_pct, value_only,
       color_state, polarity}``. Like the other domain contracts this
    validates the envelope container shape, not each sparse tile.

    Staleness is not carried per-tile: a proxy-down / missing quote renders as a
    grey ``no_data`` tile, and overall publish freshness is surfaced by the
    ``/status`` data-freshness table (via the bus envelope version/ts).
    """

    categories: list[dict] = []
    proxy_up: bool = False
    errors: list = []
    # Hover-chart settings (enabled, interval, theme, hover_delay_ms, timezone).
    chart: dict = {}


class SummaryCall(_Base):
    """One forward call off the report's page 1."""

    call: str
    confidence: int          # stated, 0..100
    invalidated_if: str = ""


class MarketSummary(_Base):
    """Market summary payload (cache:market:summary).

    The highlights of the latest published NeuralStrike market report, which
    market_svc reads off ``deploy/site/reports/latest.html`` whenever the
    report is replaced (``services/market_svc/report_summary.py``) — no Claude
    call of its own. It feeds the Desk's Market report button and dialog (which
    report it is, and where it lives) and is the whole
    of the webgui ticker (headline, highlights, then the report's stamp). Defensive: no report yet means an empty
    payload, and both surfaces stay quiet rather than inventing a line.
    """

    # The report's verdict title.
    headline: str = ""
    # Its section headlines, in report order — at most five.
    highlights: list[str] = []
    slot: str = ""           # premarket / open / first_hour / midday / close
    slot_label: str = ""     # the report's own name for the slot, e.g. "Market close"
    report_date: str = ""    # YYYY-MM-DD the report was written for
    as_of: str = ""          # the report's own time stamp, e.g. "16:20 CT"
    report_url: str = ""     # the full report on the public site
    # The report page itself, versioned by its own stamp: what the Desk's
    # Market report dialog frames.
    frame_url: str = ""
    # Unix seconds latest.html was written: when the report was PUBLISHED, which
    # the Desk's button glows on. 0 = not known (a payload from before this).
    published_ts: int = 0
    # The six-page report's page 1 (since 2026-12-19), read aloud by the Chief of
    # Staff app: its highest-conviction call, the reads behind it, and what
    # proves it wrong. "" for a report in the older section layout.
    thesis: str = ""
    why: str = ""
    wrong_if: str = ""
    # Its forward calls, in report order. [] for an older report.
    calls: list[SummaryCall] = []


class MarketRead(_Base):
    """The Desk's Market read (cache:market:read).

    Seven rows, each a ``tailwind`` / ``headwind`` / ``neutral`` / ``none``
    verdict for stocks with the numbers it was decided from, taken on a clock
    slot in the regular session (``services/market_svc/market_read.py``). Like
    the other domain contracts this validates the envelope's shape, not each
    row's sparse ``facts``.

    ``none`` is "no reading" (an input was missing or stale) and is never the
    same thing as ``neutral``. ``public`` is true only when the operator's
    switch is: a reader on the public origin shows the view only then.
    """

    # False = the operator switched the Market read off: an EMPTY reading
    # published once, so no screen keeps showing the last one.
    enabled: bool = True
    date: str = ""                 # the CT session date, YYYY-MM-DD
    ts: int = 0                    # unix seconds the reading was taken
    slot: str = ""                 # "HH:MM" Central, the clock slot
    interval_min: int = 15
    # Minutes the Desk's two header buttons glow after an update; 0 = never.
    glow_min: float = 5
    next_slot: str | None = None   # None after the close reading
    final: bool = False            # the reading taken at the close
    public: bool = False
    tally: dict = {}               # {verdict code: count}
    rows: list[dict] = []          # [{key, verdict, facts, prev, estimate?, public?}]
    history: list[dict] = []       # [{slot, verdicts: {key: code}}] for the day


class MarketVolume(_Base):
    """Traded volume and what it says (cache:market:volume).

    Built by ``services/market_svc/volume_read.py``. The Desk's Market read takes
    its Volume row from it, and the daily market reports print its ``statements``
    word for word. A figure that is not available is ``None``, never 0.

    ``date`` is the CT day the view was built on; ``session_date`` is the session
    its figures describe, which is an EARLIER one when ``phase`` is
    ``before_open`` or ``closed``.
    """

    enabled: bool = True
    date: str = ""                 # the CT day it was built, YYYY-MM-DD
    ts: int = 0                    # unix seconds it was built
    phase: str = ""                # session | after_close | before_open | closed
    session_date: str | None = None
    through: str | None = None     # "HH:MM" Central: the end of the last whole bar
    # [{symbol, pace, up_share, word, bars, baseline_sessions}]
    symbols: list[dict] = []
    sectors: dict | None = None    # {up_share, funds}
    range_hint: str | None = None  # "wider" | "narrower", in the session only
    statements: list[str] = []     # the view as plain sentences


class MarketHoldings(_Base):
    """Each fund's top holdings, quoted (cache:market:holdings).

    Built by ``services/market_svc/holdings.py`` from ``config/etf_holdings.toml``
    for the Macro Board's ETF hover card. ``funds`` is keyed by the tile's
    display symbol: ``{fund: {"rows": [{symbol, name, last, change_pct, stale,
    traded}], "note": str}}``. A price or move with no quote is ``None``, never
    0; a ``stale`` row (no trade for ``stale_after_h``) has no move and carries
    the date it last ``traded``.
    ``as_of`` is the date the holding lists were last checked, by hand.
    """

    enabled: bool = True
    ts: int = 0                    # unix seconds the quotes were fetched
    as_of: str = ""                # YYYY-MM-DD the lists were checked
    funds: dict = {}


class MarketNewHighs(_Base):
    """New highs / new lows made TODAY across US-listed stocks
    (cache:market:new_highs).

    Built by ``services/market_svc/new_highs.py`` from TradingView's screener for
    the Macro Board's top bar. ``counts`` is ``{window: {"highs": n, "lows": n}}``
    with window ``52w`` / ``13w`` / ``4w``: how many of the ``universe`` stocks
    (priced at or above ``min_price``) traded today and set a high above, or a
    low below, the window's as of the day before. A refresh publishes every count
    or none, so a count here is always a real whole number. ``session`` is the
    trading date the counts belong to. ``public`` is the operator's switch for
    the public Macro Board. Published with ``skip_unchanged``, so it carries no
    timestamp.

    ⚠ Until 2026-11-27 the view carried ``rows`` (all stocks and $5 and up, each
    stock AT a high, today's included). A payload with ``rows`` is refused: its
    numbers mean something else and must not be republished as today's shape.
    """

    enabled: bool = True
    source: str = ""
    universe: NonNegativeInt = 0
    session: str = ""
    min_price: float = 0
    exchanges: list[str] = []
    public: bool = True
    # Seconds the counts may age in the session before the board greys them.
    stale_after_sec: NonNegativeInt = 0
    # Minutes TradingView's figures run behind the market (config/new_highs.toml
    # data_delay_min), for the board's hover; 0 for a view from before it.
    delay_min: NonNegativeInt = 0
    counts: dict = {}

    @model_validator(mode="before")
    @classmethod
    def _not_the_old_shape(cls, data):
        if isinstance(data, dict) and "rows" in data:
            raise ValueError("rows is the view from before the made-today rule")
        return data

    @field_validator("counts")
    @classmethod
    def _counts(cls, counts):
        for sides in counts.values():
            if not isinstance(sides, dict):
                raise ValueError("a window is a mapping of sides")
            for n in sides.values():
                # A bool or a numeric string is not a count; nor is 1.5.
                if isinstance(n, bool) or not isinstance(n, int) or n < 0:
                    raise ValueError("a count is a whole number, 0 or more")
        return counts


def _whole_number(n, what):
    # A bool or a numeric string is not a count; nor is 1.5.
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError(f"{what} is a whole number, 0 or more")


class MarketNewHighsDetail(_Base):
    """The stocks behind each new high / low count (cache:market:new_highs_detail).

    Built by ``services/market_svc/new_highs.py`` in the same refresh as
    ``MarketNewHighs`` and written just before it. ``lists`` is
    ``{window: {side: {"total": n, "listed": n, "sectors": [{"sector": name,
    "count": n, "stocks": [{symbol, name, industry, price, change_pct, level}]}]}}}``,
    the sectors most stocks first. A sector is one of the 11 GICS sectors (or
    ``Unclassified``), mapped from TradingView's industry by the service. ``total`` is the count the board shows;
    ``listed`` is how many stocks came with it (fewer only past the service's
    ``list_max``). ``session`` must match the counts' for the board to use it.
    Published with ``skip_unchanged``, so it carries no timestamp.
    """

    enabled: bool = True
    session: str = ""
    public: bool = True
    lists: dict = {}

    @field_validator("lists")
    @classmethod
    def _lists(cls, lists):
        for sides in lists.values():
            if not isinstance(sides, dict):
                raise ValueError("a window is a mapping of sides")
            for one in sides.values():
                if not isinstance(one, dict) or not isinstance(one.get("sectors"), list):
                    raise ValueError("a side carries its sectors")
                _whole_number(one.get("total"), "a total")
                _whole_number(one.get("listed"), "a listed count")
                for group in one["sectors"]:
                    if not isinstance(group, dict) or not isinstance(group.get("stocks"), list):
                        raise ValueError("a sector carries its stocks")
                    _whole_number(group.get("count"), "a sector count")
        return lists


class MarketOvernight(_Base):
    """The overnight reading (cache:market:overnight), 20:00 to the open.

    Built by ``services/market_svc/overnight.py`` from ``/ES`` 5-minute bars and
    the stocks' newest trades. ``active`` False is a reading taken down: the open,
    or the operator's switch. It is shown beside the closing readings and feeds
    nothing. Every instant is unix seconds.
    """

    active: bool = False
    session: str = ""              # the session ahead, YYYY-MM-DD
    as_of: NonNegativeInt = 0      # the last complete bar's end
    since: NonNegativeInt = 0      # the close the moves are measured from
    until: NonNegativeInt = 0      # the open: not shown from here on
    stale_after_sec: NonNegativeInt = 0
    # The futures changed contract tonight, so there is no futures move.
    rolled: bool = False
    moves: list[dict] = []         # [{symbol, pct, at}]
    range_pct: float | None = None
    range_word: Literal["Quiet", "Usual", "Wide"] | None = None
    nights: NonNegativeInt = 0     # nights it was compared with
    path: Literal["Rising", "Falling", "Sideways"] | None = None
