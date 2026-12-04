"""Pure helpers for the Macro Board tile popup's TradingView chart.

Stdlib only (Tier 1): the page obeys these rules and draws the popup; the
webgui suite has no page-test fixture, so the open/close rules live here.
"""
from urllib.parse import quote, urlencode

_DEFAULTS = {
    "enabled": False,
    "interval": "5",
    "theme": "dark",
    "hover_delay_ms": 500,
    "timezone": "America/Chicago",
}
_INTERVALS = ("1", "5", "15", "30", "60")
_THEMES = ("dark", "light")


def chart_settings(payload: dict | None) -> dict:
    """The payload's ``chart`` block cleaned; off with defaults when absent or junk."""
    out = dict(_DEFAULTS)
    block = payload.get("chart") if isinstance(payload, dict) else None
    if not isinstance(block, dict):
        return out
    if isinstance(block.get("enabled"), bool):
        out["enabled"] = block["enabled"]
    if block.get("interval") in _INTERVALS:
        out["interval"] = block["interval"]
    if block.get("theme") in _THEMES:
        out["theme"] = block["theme"]
    delay = block.get("hover_delay_ms")
    if isinstance(delay, int) and not isinstance(delay, bool) and 0 <= delay <= 5000:
        out["hover_delay_ms"] = delay
    tz = block.get("timezone")
    if isinstance(tz, str) and tz.strip():
        out["timezone"] = tz.strip()
    return out


def chart_url(symbol: str, settings: dict) -> str:
    params = [
        ("symbol", symbol),
        ("interval", settings["interval"]),
        ("theme", settings["theme"]),
        ("timezone", settings["timezone"]),
        ("style", "1"),
        ("hide_top_toolbar", "1"),
        ("hide_side_toolbar", "1"),
        ("saveimage", "0"),
        ("locale", "en"),
        ("range", "1D"),
    ]
    return "https://s.tradingview.com/widgetembed/?" + urlencode(params, quote_via=quote)


def expand_url(symbol: str, settings: dict) -> str:
    """The full chart on tradingview.com, in the board's interval and theme
    (the site honours ``theme=`` from the link over a saved preference)."""
    params = [("symbol", symbol), ("interval", settings["interval"]),
              ("theme", settings["theme"])]
    return "https://www.tradingview.com/chart/?" + urlencode(params, quote_via=quote)


def popup_has_chart(tile: dict, settings: dict) -> bool:
    return bool(settings.get("enabled")) and bool(tile.get("chart_symbol"))


def popup_embeds_chart(tile: dict, settings: dict) -> bool:
    """The free widget draws it. False for a symbol it refuses (``chart_embed``
    False): that popup is its text plus Expand. An older payload embeds."""
    return popup_has_chart(tile, settings) and bool(tile.get("chart_embed", True))


class PopupState:
    """Hover open/close rules: one popup at a time, delayed open, grace close."""

    def __init__(self) -> None:
        self._counter = 0
        self._tokens: dict[str, int] = {}   # latest live token per key
        self._on_tile: set[str] = set()
        self._inside: set[str] = set()
        self._open: str | None = None

    @property
    def open_key(self) -> str | None:
        return self._open

    def enter(self, key: str) -> int:
        self._counter += 1
        self._tokens[key] = self._counter
        self._on_tile.add(key)
        return self._counter

    def due(self, key: str, token: int) -> str | None:
        """None: do not open (stale token, pointer gone, or ``key`` already open).
        "": opened, nothing to close. Else: opened; caller closes the returned key."""
        if key not in self._on_tile or self._tokens.get(key) != token:
            return None
        if self._open == key:
            return None  # already showing: nothing to open
        previous = self._open or ""
        if previous:
            self._inside.discard(previous)
        self._open = key
        return previous

    def leave(self, key: str) -> None:
        self._on_tile.discard(key)
        self._tokens.pop(key, None)

    def set_inside(self, key: str, inside: bool) -> None:
        if inside:
            self._inside.add(key)
        else:
            self._inside.discard(key)

    def should_close(self, key: str) -> bool:
        return (self._open == key and key not in self._on_tile
                and key not in self._inside)

    def closed(self, key: str) -> None:
        if self._open == key:
            self._open = None
        self._inside.discard(key)
