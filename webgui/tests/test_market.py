import pytest

from pages import market


# ── price / change text (unchanged data contract) ────────────────────────────
def test_tile_text_formats_last_and_change():
    t = {"display": "VIX", "last": 16.13, "change": None, "change_pct": 3.6,
         "value_only": False}
    txt = market.tile_text(t)
    assert txt["last"] == "16.13"
    assert "3.6" in txt["change"] and "%" in txt["change"]


def test_tile_text_negative_change_signs():
    t = {"display": "SPX", "last": 7503.85, "change": -1.5, "change_pct": -0.8,
         "value_only": False}
    txt = market.tile_text(t)
    assert txt["last"] == "7503.85"
    assert "+" not in txt["change"]
    assert "-1.50" in txt["change"] and "-0.80%" in txt["change"]


def test_tile_text_value_only_hides_change():
    t = {"display": "$TICK", "last": 300.0, "change": None, "change_pct": None,
         "value_only": True}
    txt = market.tile_text(t)
    assert txt["last"] == "300" and txt["change"] == ""


def test_tile_text_no_data():
    assert market.tile_text({"last": None, "change_pct": None})["last"] == "—"


def test_tile_text_net_prem_and_basket():
    call = {"net_prem": True, "skew_pct": 49.0, "net_m": 2983.3}
    assert market.tile_text(call) == {"last": "Call 49.00%", "change": "+$2.98B"}
    mag = {"basket": True, "avg_pct": 0.34, "breadth_text": "8/10 up"}
    assert market.tile_text(mag) == {"last": "+0.34%", "change": "8/10 up"}


# ── direction (polarity-aware, keyed on color_state NOT raw pct) ──────────────
def test_tile_direction_is_semantic_not_raw_pct():
    # A red VIX on an up move is risk_off_* → "dn", NOT "up".
    assert market.tile_direction({"color_state": "risk_off_strong"}) == "dn"
    assert market.tile_direction({"color_state": "risk_on_mild"}) == "up"
    assert market.tile_direction({"color_state": "flat"}) == "flat"
    assert market.tile_direction({"color_state": "no_data"}) == "flat"
    assert market.tile_direction({}) == "flat"


# ── magnitude + heat/wash bucketing ──────────────────────────────────────────
def test_tile_magnitude_scales_and_caps():
    ceil = market._MC["sat_ceiling"]
    assert market.tile_magnitude({"change_pct": 0.0}) == 0.0
    assert market.tile_magnitude({"change_pct": ceil}) == 1.0
    assert market.tile_magnitude({"change_pct": ceil * 4}) == 1.0     # capped
    assert 0 < market.tile_magnitude({"change_pct": ceil / 2}) < 1
    # basket uses avg_pct
    assert market.tile_magnitude({"basket": True, "avg_pct": ceil}) == 1.0
    # no pct (internals/external) → color_state intensity tier fallback
    assert market.tile_magnitude({"color_state": "risk_off_strong"}) == 1.0
    assert market.tile_magnitude({"color_state": "risk_on_mild"}) == 0.5
    assert market.tile_magnitude({"color_state": "flat"}) == 0.0


def test_wash_and_heat_classes_are_finite_no_var_no_spaces():
    for d in ("up", "dn"):
        w = market.wash_class(d, 1.0)
        h = market.heat_class(d, 1.0)
        for cls in (w, h):
            assert cls.startswith("[--") and cls.endswith("]")
            assert "var(" not in cls and " " not in cls      # JIT-safe
    assert market.wash_class("flat", 0.0) == "[--wash:transparent]"
    assert "rgba(20,30,48" in market.heat_class("flat", 0.0)       # dim slate
    # hotter magnitude → higher alpha
    lo = market.wash_class("up", 0.1)
    hi = market.wash_class("up", 1.0)
    assert lo != hi


def test_dir_color_and_border_and_change_classes():
    assert market.dir_color_class("up").startswith("[--c:")
    assert market.dir_color_class("dn") != market.dir_color_class("up")
    assert market.border_class("up") != market.border_class("dn")
    assert " " not in market.border_class("up")
    assert market.change_text_class("up") == market._T["MB_UP"]
    assert market.change_text_class("flat") == market._T["MB_FLAT"]


# ── descriptor line: skew where present, else description ─────────────────────
def test_descriptor_line_prefers_skew_else_description():
    assert market.descriptor_line({"prem_skew_pct": 42.9}) == "Call 42.90%"
    assert market.descriptor_line({"prem_skew_pct": -22.0}) == "Put 22.00%"
    assert market.descriptor_line({"prem_skew_pct": None}) == "—"   # flagged, no data
    # no skew → the description, uppercased
    assert market.descriptor_line({"description": "20Y TSY"}) == "20Y TSY"
    assert market.descriptor_line({"description": "iShares 20+ yr"}) == "ISHARES 20+ YR"
    # long descriptions truncate with an ellipsis
    long = market.descriptor_line({"description": "x" * 40})
    assert len(long) <= market._DESC_MAX and long.endswith("…")
    assert market.descriptor_line({}) == ""


# ── Skin-B (Heat Lattice) legibility ─────────────────────────────────────────
# The lattice paints the whole tile with the heat fill, which at full magnitude
# is rgba(0,229,160,.36) over the void -- bright enough that the board's dark
# text ramp collapses onto it. Measured live on 2026-08-28 the skew line
# ("Call 31%") sat at 1.08:1 and the symbol at 2.2:1, i.e. not readable at all.
# These pin the PROPERTY (contrast + reading order), never the hexes, so a
# palette edit that re-breaks it fails here instead of shipping.
def _srgb(hexstr):
    h = hexstr.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(fg_hex, bg_rgb):
    a, b = _luminance(_srgb(fg_hex)), _luminance(bg_rgb)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _hottest_tile_bg(direction):
    """The Skin-B tile background at full magnitude, composited over the void —
    parsed out of `heat_class` so the test follows the real alpha ramp."""
    cls = market.heat_class(direction, 1.0)
    nums = cls[cls.index("(") + 1:cls.index(")")].split(",")
    r, g, b, alpha = (float(n) for n in nums)
    void = _srgb(market._MC["void"])
    return tuple(alpha * c + (1 - alpha) * void[i]
                 for i, c in enumerate((r, g, b)))


def test_lattice_text_ramp_is_legible_on_the_hottest_tile():
    from pages.options.theme import THEME
    m = THEME["macro"]
    for direction in ("up", "dn"):           # green is the worse of the two
        bg = _hottest_tile_bg(direction)
        desc = _contrast(m["lattice_desc"], bg)
        sym = _contrast(m["lattice_sym"], bg)
        price = _contrast(m["txt"], bg)
        assert desc >= 4.5, f"{direction} descriptor {desc:.2f}:1"
        assert sym >= 4.5, f"{direction} symbol {sym:.2f}:1"
        # reading order must survive the lift: price > symbol > descriptor
        assert price > sym > desc


def test_lattice_ramp_is_scoped_to_skin_b_and_hooks_the_real_classes():
    from pages.options.theme import MACRO_CSS, THEME
    m = THEME["macro"]
    for sel, colour in ((".mb-sym", m["lattice_sym"]),
                        (".mb-desc", m["lattice_desc"])):
        rule = f".macro-board.macro-b .mb-tile {sel}{{color:{colour}}}"
        assert rule in MACRO_CSS
    # Skin A keeps the dark ramp — the lift must not leak out of the lattice.
    assert ".macro-a .mb-tile .mb-desc" not in MACRO_CSS


# ── breadth counts over the four equity frames ───────────────────────────────
def test_breadth_counts_only_the_equity_frames():
    # The rail's advance/decline is a read on the EQUITY tape, so it counts only
    # the four stock frames — a red VIX or a bid Treasury is not a decline.
    payload = {"categories": [
        {"category": "Broad Market",
         "tiles": [{"color_state": "risk_on_strong"},
                   {"color_state": "risk_on_mild"},
                   {"color_state": "flat"}]},
        {"category": "Sectors",
         "tiles": [{"color_state": "risk_off_mild"},
                   {"color_state": "no_data"}]},
        {"category": "Volatility",       # excluded frame
         "tiles": [{"color_state": "risk_off_strong"},
                   {"color_state": "risk_on_strong"}]},
        {"category": "Fixed Income / Credit",   # excluded frame
         "tiles": [{"color_state": "risk_off_strong"}]},
    ]}
    assert market.breadth_counts(payload) == (2, 1)


# ⚠ Mirrored, to the letter, in services/market_svc/tests/test_market_read.py
# (BREADTH_PIN). Two tiers cannot import each other, so the same payload is
# counted on each side: the Macro Board's meter and the Desk's Market read must
# print the same two numbers.
BREADTH_PIN = {"categories": [
    {"category": "Sectors", "tiles": [
        {"display": "XLK", "color_state": "risk_on_strong"},
        {"display": "XLE", "color_state": "risk_off_mild"},
        {"display": "XLU", "color_state": "flat"},
        {"display": "XLB", "color_state": "no_data"}]},
    {"category": "Top 10", "tiles": [
        {"display": "BIG10", "color_state": "risk_on_mild", "basket": True},
        {"display": "NVDA", "color_state": "risk_on_mild"},
        {"display": "AAPL", "color_state": "risk_off_strong"}]},
    {"category": "Broad Market", "tiles": [
        {"display": "SPY", "color_state": "risk_on_mild"}]},
    {"category": "Volatility", "tiles": [
        {"display": "VIX", "color_state": "risk_off_strong"}]}]}


def test_breadth_counts_what_the_market_read_counts_on_the_same_payload():
    assert market.breadth_counts(BREADTH_PIN) == (3, 2)


def test_breadth_categories_are_the_four_requested_and_real_frames():
    from services.market_svc import symbols
    assert market.BREADTH_CATEGORIES == (
        "Broad Market", "Top 10", "Sectors", "Industries")
    # a typo here would silently count nothing at all
    assert set(market.BREADTH_CATEGORIES) <= set(symbols.CATEGORY_ORDER)


def test_iyt_counts_in_the_advance_decline_meter_from_the_producer():
    # Driven from market_svc's own build_dashboard, not a hand-written payload:
    # IYT only reaches the meter if the service files it under a counted frame.
    from services.market_svc import compute
    for pct, expected in ((1.2, (1, 0)), (-1.2, (0, 1))):
        raw = {"IYT": {"assetMainType": "EQUITY",
                       "quote": {"lastPrice": 70.0, "netPercentChange": pct}}}
        payload = compute.build_dashboard(raw, sector_pcr=None, proxy_up=True)
        thematic = next(c for c in payload["categories"]
                        if c["category"] == "Industries")
        assert "IYT" in [t["display"] for t in thematic["tiles"]]
        assert market.breadth_counts(payload) == expected


def test_breadth_counts_skip_the_basket_composite():
    # BIG10 is the AVERAGE of the ten constituents sitting beside it in the same
    # frame — counting it too would double-count the mega-caps.
    payload = {"categories": [{"category": "Top 10", "tiles": [
        {"color_state": "risk_on_strong", "basket": True},
        {"color_state": "risk_on_strong"},
        {"color_state": "risk_off_mild"},
    ]}]}
    assert market.breadth_counts(payload) == (1, 1)


def test_breadth_counts_ignore_an_unnamed_category():
    assert market.breadth_counts(
        {"categories": [{"tiles": [{"color_state": "risk_on_strong"}]}]}) == (0, 0)


# ── change detection signature (flash only on real change) ───────────────────
def test_tile_signature_changes_only_with_displayed_value():
    a = {"last": 100.0, "change": 1.0, "change_pct": 1.0}
    b = {"last": 100.0, "change": 1.0, "change_pct": 1.0}
    c = {"last": 100.5, "change": 1.5, "change_pct": 1.5}
    assert market.tile_signature(a) == market.tile_signature(b)   # identical → no flash
    assert market.tile_signature(a) != market.tile_signature(c)   # moved → flash


def test_accent_map_covers_categories_with_fallback():
    assert market.accent_of("Top 10") == "#00E5A0"
    assert market.accent_of("Volatility") == "#FFB627"
    assert market.accent_of("Unknown Category") == market._MC["cyan"]


# ── order / rank (unchanged) ─────────────────────────────────────────────────
def test_order_class_maps_payload_position():
    assert market.order_class(0) == "order-1"
    assert market.order_class(11) == "order-12"
    assert market.order_class(12) == "order-[13]"
    assert len({market.order_class(i) for i in range(15)}) == 15


# ── render wiring: change detection, flash, off-loop read ────────────────────
def test_render_flashes_only_changed_tiles_off_loop():
    import inspect
    src = inspect.getsource(market.render)
    # change detection: compare signature, flash only movers
    assert "tile_signature(" in src and 'h["sig"]' in src
    # reflow-retrigger of the CSS flash (spec §6)
    assert "void e.offsetWidth" in src and "classList.add('fl')" in src
    # in-place re-rank, not rebuild
    assert 'remove=h["order"]' in src
    # payload read off the event loop
    assert "async def _poll" in src and "run.io_bound(bus_client.read" in src
    # skin persistence
    assert 'app_settings.set("macro_skin"' in src


# ── the Macro Board on the page kit (Phases 3 & 4, Task 7) ───────────────────
# THE TRAP IN THIS MIGRATION: every rule in ``MACRO_CSS`` is scoped under
# ``.macro-board`` / ``.macro-a|b``, so the wrapper classes are what the DATA
# effects hang off. Dropping them as "chrome" would kill the ignition bar, the
# price flare, the magnitude wash, the heat fill and the lattice bloom at once.
def _board_payload():
    """A ``market:dashboard`` payload shaped like ``market_svc``'s output."""
    return {"categories": [
        {"category": "Volatility", "tiles": [
            {"display": "VIX", "last": 16.13, "change": 0.4, "change_pct": 3.6,
             "color_state": "risk_off_mild", "description": "CBOE VIX"}]},
        {"category": "Broad Market", "tiles": [
            {"display": "SPY", "last": 640.2, "change": 1.2, "change_pct": 0.19,
             "color_state": "risk_on_mild", "description": "S&P 500 ETF"},
            {"display": "QQQ", "last": 570.1, "change": -0.8, "change_pct": -0.14,
             "color_state": "risk_off_mild", "description": "Nasdaq 100 ETF"}]},
    ]}


def _render_market(monkeypatch, payload=None):
    """Build the page against the auto-index client and return ONLY the
    elements THIS render built.

    The auto-index client is shared by every test in the session, so a plain
    ``elements.values()`` would also hand back controls another page's render
    left behind, and these assertions would then pass whatever this page did
    (rule 10 of the plan, paid for on Task 1)."""
    import bus_client
    from nicegui import ui
    from pages import market as M
    monkeypatch.setattr(bus_client, "read_full",
                        lambda _v: (payload, 1) if payload else (None, None))
    monkeypatch.setattr(bus_client, "read", lambda _v: payload)
    monkeypatch.setattr(bus_client, "read_version",
                        lambda _v: 1 if payload else None)
    before = set(ui.context.client.elements)
    with ui.card():
        M.render()
    return [e for i, e in ui.context.client.elements.items() if i not in before]


def _classes(elements):
    return [" ".join(getattr(e, "_classes", []) or []) for e in elements]


def test_the_macro_frame_is_the_kit_and_carries_no_surface_of_its_own():
    """The page loses its own ground, its three faces and its text ladder.

    ``stale=True`` is honest here: ``market:dashboard`` is the scheduled view
    ``status.py`` already marks ``True``, and it is the page's only view."""
    import inspect
    src = inspect.getsource(market.render)
    assert "kit.page()" in src
    assert 'kit.header(screen_names.name("/market"), view=VIEW, stale=True)' in src
    # A ground, a text step, a face and a border are surface WHEREVER they live
    # — in the frame or in a module-level helper (the db39442 lesson).
    whole = inspect.getsource(market)
    for token in ("MACRO_FONT_HEAD_HTML", "MB_MONO", "MB_TITLE", "MB_SYM",
                  "MB_TXT", "MB_DIM", "MB_FAINT", "MB_EDGE", "MB_PANEL_BG",
                  "MB_TILE_BG", "MB_CYAN"):
        assert token not in whole, f"{token} is a page-scoped surface value"


def test_the_board_wrapper_still_carries_the_classes_the_effects_hang_off(
        monkeypatch):
    """THE TRAP, pinned. ``.macro-board`` and the skin class scope EVERY rule in
    ``MACRO_CSS`` — the ignition bar, the price flare, the Skin-A magnitude
    wash, the Skin-B heat fill and the lattice bloom. They are not chrome; they
    are what the data effects hang off.

    Passes before and after the migration by design — the guard on what must
    NOT change, not a red-then-green test."""
    els = _render_market(monkeypatch, _board_payload())
    wrappers = [c for c in _classes(els) if "macro-board" in c]
    assert wrappers, "the board wrapper lost .macro-board"
    assert any("macro-a" in c or "macro-b" in c for c in wrappers), \
        "the board wrapper lost its skin class"
    joined = " ".join(_classes(els))
    for hook in ("mb-tile", "mb-ig", "mb-px", "mb-sym", "mb-desc", "mb-panel"):
        assert hook in joined, f"{hook} is a MACRO_CSS selector hook"


def test_the_streaming_claim_and_the_naive_local_clock_are_gone(monkeypatch):
    """Two honesty fixes the header makes for free. The static "STREAMING" pill
    and its pulsing dot claimed a stream the page cannot back; the SESSION clock
    rendered naive machine-local ``%H:%M:%S`` — the only clock in the app that
    is neither Central nor a data stamp. The kit stamp says the true thing."""
    import inspect
    # ``render``'s own source, not the module's: the docstring NAMES what was
    # removed and why, which is the record, not a claim on screen.
    src = inspect.getsource(market.render)
    for gone in ("STREAMING", "SESSION", "_tick_clock", "mb-dot",
                 '"%H:%M:%S"'):
        assert gone not in src, f"{gone} is a claim the page cannot back"
    els = _render_market(monkeypatch, _board_payload())
    texts = {str(getattr(e, "text", "")) for e in els}
    assert "STREAMING" not in texts and "SESSION" not in texts
    assert not any("mb-dot" in c for c in _classes(els))
    assert inspect.getsource(market.render).count("ui.timer(") == 1, \
        "the 1 s clock timer goes with the clock"


def test_the_skin_toggle_is_a_control_bar_segmented_picker_that_persists(
        monkeypatch):
    """The two skin buttons stay RAW ``ui.button``s with a written reason in the
    guard's ALLOWED — a segmented picker is mutually exclusive by construction
    and ``kit.button``'s four kinds have no selected state. They move out of the
    page's own rail into a ``kit.control_bar()``."""
    import inspect
    from nicegui import ui
    src = inspect.getsource(market.render)
    assert "kit.control_bar()" in src
    assert 'app_settings.set("macro_skin"' in src   # the literal line 265 pins
    els = _render_market(monkeypatch, _board_payload())
    buttons = [e for e in els if isinstance(e, ui.button)]
    assert len(buttons) == 2, f"expected the two skin buttons, got {buttons}"
    assert buttons[0].parent_slot is buttons[1].parent_slot, \
        "a segmented picker is one control, in one slot"
    assert set(buttons[0]._classes) != set(buttons[1]._classes), \
        "the selected half must be painted differently from the other"
    assert not any("tracking-[.18em]" in " ".join(b._classes) for b in buttons), \
        "the page's own tracked display face goes with the rest of it"


def test_the_cold_cache_line_is_the_apps_one_empty_state():
    import inspect
    src = inspect.getsource(market.render)
    assert "kit.empty(_copy.WAITING_MARKET)" in src


def test_the_category_accent_moves_onto_the_label_rule_it_still_has():
    """The clip-path-era left accent bar (``.mb-panel::before``) is chrome and
    goes; the 14 category hues are the frame's identity and survive on the
    hairline the label row already draws, so ``accent_of`` stays live rather
    than becoming a pure function nothing calls."""
    import inspect
    src = inspect.getsource(market.render)
    assert "accent_of(name)" in src
    assert "--mb-acc" not in src, "the accent bar's custom property is dead"


# ── the MACRO_CSS split: chrome out, data effects in ─────────────────────────
def test_macro_css_keeps_every_data_effect():
    from pages.options.theme import MACRO_CSS
    for rule in ("@keyframes mbig",            # the ignition bar
                 "@keyframes mbpx",            # the price flare
                 "@keyframes mblat",           # the Skin-B bloom
                 ".macro-board .mb-tile.fl .mb-ig{animation:mbig",
                 ".macro-board .mb-tile.fl .mb-px{animation:mbpx",
                 ".macro-board.macro-a .mb-tile{background-image:linear-gradient",
                 "background:var(--heat,",     # the Skin-B heat fill
                 ".macro-board.macro-b .mb-tile.fl{animation:mblat",
                 "@media (prefers-reduced-motion:reduce)"):
        assert rule in MACRO_CSS, f"{rule} is a data effect, not chrome"


def test_macro_css_drops_the_chrome_the_app_surface_now_carries():
    from pages.options.theme import MACRO_CSS
    for gone in ("radial-gradient",      # the page ground
                 "clip-path",            # the rail / panel / tile notches
                 "mb-rail",              # the rail's own gradient face
                 "::before",             # the left accent bar
                 "mb-shear",             # the sheared breadth bar
                 "mb-dot",               # the pulsing STREAMING dot
                 "@keyframes mbbp"):
        assert gone not in MACRO_CSS, f"{gone} is chrome the app surface carries"


def test_the_tile_is_still_the_ignition_bars_containing_block():
    """The SECOND trap, one rule over. ``.mb-tile``'s notch is chrome — but the
    same rule carries ``position:relative`` and ``overflow:hidden``, and
    ``.mb-ig`` is ``position:absolute``. Delete the whole rule as "the notch"
    and the ignition bar positions against the PAGE instead of the tile, and the
    price flare's glow is no longer clipped to it."""
    from pages.options.theme import MACRO_CSS
    assert ".macro-board .mb-tile{position:relative;overflow:hidden}" in MACRO_CSS
    assert ".macro-board .mb-ig{position:absolute" in MACRO_CSS


def test_skin_b_still_suppresses_the_ignition_bar_so_one_effect_fires():
    """Must-not-change. ``.macro-b .mb-ig{display:none}`` is not chrome: it is
    what routes a changed tile to the lattice bloom INSTEAD of the ignition bar.
    Without it both fire on Heat Lattice."""
    from pages.options.theme import MACRO_CSS
    assert ".macro-board.macro-b .mb-ig{display:none}" in MACRO_CSS


def test_the_lattice_panel_still_carries_no_ground_of_its_own():
    """Must-not-change. ``/macro`` is the PUBLIC screen and it is pinned to skin
    B (``live_screens.SCREENS``), so the lattice's continuous field of tiles is
    what the public site shows. A transparent panel is that skin's identity, not
    the notch chrome that used to sit around it."""
    from pages.options.theme import MACRO_CSS
    assert (".macro-board.macro-b .mb-panel{background:transparent !important;"
            "border-color:transparent !important}") in MACRO_CSS


def test_the_price_flare_ends_on_the_colour_the_price_actually_wears(monkeypatch):
    """Must-not-change, and the reason ``MB_TXT`` could not simply be dropped.
    ``@keyframes mbpx`` has no ``animation-fill-mode``, so at 100% the element
    reverts to its class colour — which means the keyframe's terminus and the
    price label's resting class must name the SAME colour, or the flare ends in
    a one-frame snap."""
    import re
    from pages.options.theme import MACRO_CSS
    end = re.search(r"@keyframes mbpx\{.*?100%\{color:(#[0-9A-Fa-f]{6})",
                    MACRO_CSS)
    assert end, "the price flare lost its terminus"
    els = _render_market(monkeypatch, _board_payload())
    price = next(e for e in els if "mb-px" in (getattr(e, "_classes", []) or []))
    assert f"text-[{end.group(1)}]" in price._classes, (
        f"the flare ends on {end.group(1)} but the price label wears "
        f"{[c for c in price._classes if c.startswith('text-[#')]}")


# ── the ETF hover card (2026-11-12) ──────────────────────────────────────────
_HOLD = {"enabled": True, "ts": 1_762_965_720, "as_of": "2026-11-10",
         "funds": {"XLK": {"rows": [
             {"symbol": "NVDA", "name": "NVIDIA", "last": 186.2, "change_pct": 1.25},
             {"symbol": "AAPL", "name": "Apple", "last": None, "change_pct": None}],
             "note": ""},
             "USO": {"rows": [], "note": "Holds oil futures, not stocks"}}}


def test_a_fund_tile_gets_its_card_and_others_get_none():
    assert market.fund_card(_HOLD, "XLK")["rows"][0]["symbol"] == "NVDA"
    assert market.fund_card(_HOLD, "USO")["note"]
    assert market.fund_card(_HOLD, "VIX") is None
    assert market.fund_card(None, "XLK") is None


def test_a_switched_off_view_gives_no_cards():
    off = {**_HOLD, "enabled": False}
    assert market.fund_card(off, "XLK") is None
    assert market.card_shape(off) == {}


def test_card_shape_is_the_symbol_lists():
    assert market.card_shape(_HOLD) == {"XLK": ("NVDA", "AAPL"), "USO": ()}
    assert market.card_shape(None) == {}


def test_holding_text_prints_two_decimals_and_a_dash_for_no_quote():
    rows = _HOLD["funds"]["XLK"]["rows"]
    assert market.holding_text(rows[0]) == {
        "symbol": "NVDA", "name": "NVIDIA", "last": "186.20", "change": "+1.25%"}
    assert market.holding_text(rows[1])["last"] == "—"
    assert market.holding_text(rows[1])["change"] == "—"


@pytest.mark.parametrize("pct,want", [(1.2, "up"), (-0.4, "dn"), (0, "flat"),
                                      (None, "flat")])
def test_a_holding_is_coloured_by_its_own_move(pct, want):
    assert market.holding_direction({"change_pct": pct}) == want


def test_the_footer_says_when_the_lists_and_prices_were_taken():
    # 1_762_965_720 is 10:42 Central
    assert market.card_footer(_HOLD) == "Holdings as of 2026-11-10 · prices 10:42 CT"
    assert market.card_footer({"ts": 0, "as_of": ""}) == ""
    assert market.card_footer(None) == ""


def test_a_stale_holding_shows_the_day_it_last_traded():
    row = {"symbol": "SSNLF", "name": "Samsung", "last": 154.2, "change_pct": None,
           "stale": True, "traded": "2026-04-14"}
    assert market.holding_text(row)["change"] == "last Apr 14"
    assert market.holding_text(row)["last"] == "154.20"
    assert market.holding_direction(row) == "flat"


def test_a_line_with_no_trade_on_record_says_so():
    row = {"symbol": "FUISF", "last": None, "change_pct": None, "stale": True,
           "traded": None}
    assert market.holding_text(row)["change"] == "no trades"
    assert market.holding_text(row)["last"] == "—"


# ── sector names (2026-11-14) ───────────────────────────────────────────────
def test_a_named_tile_is_headed_by_its_name_and_keeps_its_symbol_below():
    t = {"display": "XLE", "label": "Energy",
         "description": "Energy Select Sector SPDR"}
    assert market.tile_heading(t) == "Energy"
    assert market.descriptor_line(t) == "XLE"


def test_a_tile_with_no_name_is_headed_by_its_symbol():
    t = {"display": "SMH", "description": "Semiconductors"}
    assert market.tile_heading(t) == "SMH"
    assert market.descriptor_line(t) == "SEMICONDUCTORS"


# ── new highs / new lows (cache:market:new_highs) ────────────────────────────
def _nh_view(**over):
    counts = {"52w": {"highs": 90, "lows": 10},
              "13w": {"highs": 168, "lows": 24},
              "4w": {"highs": 266, "lows": 49}}
    v = {"enabled": True, "source": "TradingView", "universe": 3426,
         "session": "2026-11-27", "min_price": 5.0,
         "exchanges": ["NYSE", "NASDAQ", "AMEX"], "public": True, "counts": counts}
    v.update(over)
    return v


def test_new_highs_view_name():
    assert market.NEW_HIGHS_VIEW == "market:new_highs"


def test_new_highs_cells_full():
    # Two lines (the operator's layout, 2026-11-27): new highs on top, new lows
    # under them, one count per window, under the one title "All Stocks".
    cells = market.new_highs_cells(_nh_view(), "2026-11-27")
    assert cells["title"] == "All Stocks"
    assert cells["labels"] == ["52 wk", "13 wk", "4 wk"]
    assert cells["rows"] == [
        ("New highs", ["90", "168", "266"]),
        ("New lows", ["10", "24", "49"]),
    ]
    assert cells["stale"] is False
    assert "3,426" in cells["hover"]
    assert "$5 and up" in cells["hover"]
    assert "NYSE, NASDAQ and NYSE American" in cells["hover"]
    assert "13 wk is 3 months" in cells["hover"]
    assert "TradingView" in cells["hover"]
    # The definition, said where the numbers are read.
    assert "today" in cells["hover"]
    assert "not traded today" in cells["hover"]


def test_new_highs_cells_hover_names_the_delay():
    # The view carries TradingView's delay (config/new_highs.toml data_delay_min).
    hover = market.new_highs_cells(_nh_view(delay_min=15), "2026-11-27")["hover"]
    assert "15 minutes behind" in hover
    assert "15 minutes after the open" in hover
    for none in ({}, {"delay_min": 0}, {"delay_min": True}, {"delay_min": "15"}):
        assert "behind" not in market.new_highs_cells(_nh_view(**none), "2026-11-27")["hover"]


def test_new_highs_cells_missing_count_is_dash():
    v = _nh_view()
    del v["counts"]["4w"]["lows"]
    cells = market.new_highs_cells(v, "2026-11-27")
    assert cells["rows"][1][1] == ["10", "24", "–"]
    assert cells["rows"][0][1][2] == "266"


def test_new_highs_cells_a_zero_is_a_zero():
    v = _nh_view()
    v["counts"]["52w"]["lows"] = 0
    assert market.new_highs_cells(v, "2026-11-27")["rows"][1][1][0] == "0"


def test_new_highs_cells_no_price_floor():
    hover = market.new_highs_cells(_nh_view(min_price=0.0), "2026-11-27")["hover"]
    assert "and up" not in hover and "of any price" in hover


def test_new_highs_cells_price_in_the_hover():
    v = _nh_view(min_price=7.5)
    assert "$7.50 and up" in market.new_highs_cells(v, "2026-11-27")["hover"]


def test_new_highs_cells_stale():
    assert market.new_highs_cells(_nh_view(), "2026-11-30")["stale"] is True


def test_a_view_from_before_the_change_is_not_drawn():
    # The old view carried rows (all stocks / $5 and up), counts that meant "at
    # a high". Until the service republishes, the group stays hidden rather
    # than showing dashes or the old numbers under the new labels.
    old = {"enabled": True, "session": "2026-11-27", "public": True,
           "rows": {"all": {"52w": {"highs": 121, "lows": 85}}}}
    assert market.new_highs_visible(old, False) is False


@pytest.mark.parametrize("view, public, want", [
    (None, False, False),
    ({"enabled": False}, False, False),
    (_nh_view(public=False), True, False),
    (_nh_view(public=True), True, True),
    (_nh_view(public=False), False, True),
    (_nh_view(), False, True),
])
def test_new_highs_visible(view, public, want):
    assert market.new_highs_visible(view, public) is want


# ── stale by date and by age (review findings 1 and 2) ───────────────────────
import datetime as _dt
from zoneinfo import ZoneInfo as _Zone

_CT = _Zone("America/Chicago")


def _ct(h, m, day=24):
    return _dt.datetime(2026, 11, day, h, m, tzinfo=_CT)


def _iso(when):
    return when.astimezone(_dt.timezone.utc).isoformat()


def test_new_highs_previous_session_says_as_of_the_close():
    cells = market.new_highs_cells(_nh_view(), "2026-11-30")
    assert cells["stale"] is True and cells["stale_label"] == "AS OF THE CLOSE"


def test_new_highs_aged_in_the_session_greys_with_its_time():
    v = _nh_view(session="2026-11-24", stale_after_sec=300)
    cells = market.new_highs_cells(v, "2026-11-24", ts=_iso(_ct(10, 0)), now=_ct(10, 6))
    assert cells["stale"] is True
    assert cells["stale_label"] == "AS OF 10:00 AM CT"


def test_new_highs_fresh_in_the_session():
    v = _nh_view(session="2026-11-24", stale_after_sec=300)
    cells = market.new_highs_cells(v, "2026-11-24", ts=_iso(_ct(10, 0)), now=_ct(10, 4))
    assert cells["stale"] is False and cells["stale_label"] == ""


def test_new_highs_after_the_close_age_is_no_staleness():
    # Nothing refreshes between the close and the next open: the settled counts
    # are current all evening.
    v = _nh_view(session="2026-11-24", stale_after_sec=300)
    cells = market.new_highs_cells(v, "2026-11-24", ts=_iso(_ct(15, 10)), now=_ct(19, 0))
    assert cells["stale"] is False


def test_new_highs_no_stale_age_means_no_age_check():
    v = _nh_view(session="2026-11-24")          # stale_after_sec absent
    cells = market.new_highs_cells(v, "2026-11-24", ts=_iso(_ct(9, 0)), now=_ct(14, 0))
    assert cells["stale"] is False


def test_the_poll_rechecks_the_counts_every_tick():
    """A tab left open over a weekend must grey Friday's counts on its own: the
    view does not change outside the session, so the poll re-paints from the
    view's :ts every tick instead of only on a new version."""
    import inspect
    src = inspect.getsource(market.render)
    assert "read_meta, NEW_HIGHS_VIEW" in src
    poll = src[src.index("async def _poll"):]
    assert "_paint_new_highs()" in poll[:poll.index("v = await run.io_bound(bus_client.read_version, VIEW)")]


# ── hover a count: its sectors; click a sector: its stocks (2026-11-27) ──────
def _stock(sym, change, level, price=10.0, industry="Regional Banks"):
    return {"symbol": sym, "name": f"{sym} Inc.", "industry": industry,
            "price": price, "change_pct": change, "level": level}


def _nh_detail(**over):
    d = {"enabled": True, "session": "2026-11-27", "public": True, "lists": {
        "4w": {"highs": {"total": 266, "listed": 266, "sectors": [
            {"sector": "Financials", "count": 69,
             "stocks": [_stock("BK", 2.3, 90.4, 90.1, "Investment Managers"),
                        _stock("AFL", 1.4, 110.5, industry="Life/Health Insurance")]},
            {"sector": "Health Care", "count": 52,
             "stocks": [_stock("ABT", 0.5, 131, industry="Medical Specialties")]},
        ]}, "lows": {"total": 49, "listed": 49, "sectors": []}},
        "52w": {"lows": {"total": 6000, "listed": 5000, "sectors": [
            {"sector": "Financials", "count": 5000, "stocks": []}]}},
    }}
    d.update(over)
    return d


def test_sectors_for_a_count_most_first():
    got = market.new_highs_sectors(_nh_detail(), _nh_view(), "4w", "highs")
    assert got["title"] == "4 WK NEW HIGHS"
    assert got["total"] == "266"
    assert got["rows"] == [("Financials", "69"), ("Health Care", "52")]
    assert got["note"] == ""


def test_sectors_none_made_one():
    got = market.new_highs_sectors(_nh_detail(), _nh_view(), "4w", "lows")
    assert got["rows"] == [] and got["total"] == "49"


def test_sectors_say_when_the_list_was_cut():
    got = market.new_highs_sectors(_nh_detail(), _nh_view(), "52w", "lows")
    assert got["note"] == "Sectors of the first 5,000 of 6,000."


@pytest.mark.parametrize("detail", [
    None,
    {"enabled": False},
    _nh_detail(session="2026-11-26"),     # not the session the counts are from
])
def test_no_sectors_without_matching_lists(detail):
    assert market.new_highs_sectors(detail, _nh_view(), "4w", "highs") is None


def test_no_sectors_for_a_list_never_published():
    assert market.new_highs_sectors(_nh_detail(), _nh_view(), "13w", "highs") is None


def test_stocks_of_a_sector():
    got = market.new_highs_stocks(_nh_detail(), "4w", "highs", "Financials")
    assert got["title"] == "Financials: 4 wk new highs (69)"
    assert got["level_label"] == "Day high"
    assert got["rows"][0] == {"id": "BK", "symbol": "BK", "name": "BK Inc.",
                              "industry": "Investment Managers",
                              "price": 90.1, "change_pct": 2.3, "level": 90.4}
    assert [r["symbol"] for r in got["rows"]] == ["BK", "AFL"]


def test_the_stock_list_names_each_ones_industry():
    # The popup groups by GICS sector; the table says which industry within it.
    assert [k for k, _ in market._NH_STOCK_COLUMNS] == [
        "symbol", "name", "industry", "price", "change_pct", "level"]
    assert dict(market._NH_STOCK_COLUMNS)["industry"] == "Industry"


def test_a_list_from_before_industries_shows_none():
    # A lists view published before the industry map has no industry: blank.
    d = _nh_detail()
    del d["lists"]["4w"]["highs"]["sectors"][0]["stocks"][0]["industry"]
    got = market.new_highs_stocks(d, "4w", "highs", "Financials")
    assert got["rows"][0]["industry"] == ""


def test_stocks_of_a_low_say_day_low():
    d = _nh_detail()
    d["lists"]["4w"]["lows"]["sectors"] = [
        {"sector": "Utilities", "count": 1, "stocks": [_stock("ED", -1.0, 95.0)]}]
    got = market.new_highs_stocks(d, "4w", "lows", "Utilities")
    assert got["level_label"] == "Day low"
    assert got["title"] == "Utilities: 4 wk new lows (1)"


def test_stocks_of_an_unknown_sector_are_none():
    assert market.new_highs_stocks(_nh_detail(), "4w", "highs", "Mining") is None
    assert market.new_highs_stocks(None, "4w", "highs", "Financials") is None


def test_each_count_opens_its_sectors_on_hover():
    import inspect
    src = inspect.getsource(market.render)
    assert 'on("mouseenter"' in src
    assert "NEW_HIGHS_DETAIL_VIEW" in src
    assert market.NEW_HIGHS_DETAIL_VIEW == "market:new_highs_detail"


# ── hover a tile: its popup and TradingView chart (2026-12-04) ───────────────
def _market_tree():
    import ast
    import inspect
    return ast.parse(inspect.getsource(market))


def test_tiles_no_longer_use_tooltips():
    import inspect
    src = inspect.getsource(market)
    assert 'ui.tooltip(t.get("description"' not in src
    assert "delay=250" not in src


def test_chart_frame_is_built_only_on_open():
    import ast
    import inspect
    src = inspect.getsource(market)
    assert src.count('ui.element("iframe")') == 1
    tree = _market_tree()
    owners = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # The innermost function whose own body (not a nested def) holds it.
        for node in ast.walk(fn):
            if (isinstance(node, ast.Constant) and node.value == "iframe"
                    and fn.lineno <= node.lineno <= fn.end_lineno):
                inner = [f for f in ast.walk(fn)
                         if f is not fn
                         and isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                         and f.lineno <= node.lineno <= f.end_lineno]
                if not inner:
                    owners.append(fn.name)
    assert owners == ["_tile_open"]


def test_repaint_never_touches_popups():
    import ast
    tree = _market_tree()
    found = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in ("_update", "_paint_cards"):
            names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            consts = {n.value for n in ast.walk(fn)
                      if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            found[fn.name] = "popups" in names or "popups" in consts \
                or "popup_state" in consts
    assert found == {"_update": False, "_paint_cards": False}


def test_each_tile_with_a_chart_gets_a_popup_menu_and_expand(monkeypatch):
    """Built: one hover menu per tile, an Expand button only where the tile
    has a chart symbol and the payload's chart is on, and no chart frame
    until a popup opens."""
    from nicegui import ui
    payload = _board_payload()
    payload["chart"] = {"enabled": True, "interval": "5", "theme": "dark",
                        "hover_delay_ms": 500, "timezone": "America/Chicago"}
    payload["categories"][1]["tiles"][0]["chart_symbol"] = "AMEX:SPY"
    payload["categories"][1]["tiles"][1]["chart_symbol"] = "NASDAQ:QQQ"
    els = _render_market(monkeypatch, payload)
    menus = [e for e in els if isinstance(e, ui.menu)
             and "no-parent-event" in e.props]
    # three tiles, plus the six new highs / lows count menus
    assert len(menus) == 3 + 6
    expand = [e for e in els if isinstance(e, ui.button)
              and getattr(e, "text", "") == "Expand"]
    assert len(expand) == 2
    # A real link to the full chart, opened by the browser in a new tab.
    assert {e.props.get("href") for e in expand} == {
        "https://www.tradingview.com/chart/?symbol=AMEX%3ASPY&interval=5&theme=dark",
        "https://www.tradingview.com/chart/?symbol=NASDAQ%3AQQQ&interval=5&theme=dark"}
    assert {e.props.get("target") for e in expand} == {"_blank"}
    assert not [e for e in els if getattr(e, "tag", "") == "iframe"]


def test_no_chart_block_means_no_expand(monkeypatch):
    from nicegui import ui
    payload = _board_payload()
    payload["categories"][1]["tiles"][0]["chart_symbol"] = "AMEX:SPY"
    els = _render_market(monkeypatch, payload)
    assert not [e for e in els if isinstance(e, ui.button)
                and getattr(e, "text", "") == "Expand"]


def test_link_only_tile_has_expand_but_no_chart_slot(monkeypatch):
    """A tile the free widget refuses (chart_embed False) gets Expand only."""
    from nicegui import ui
    payload = _board_payload()
    payload["chart"] = {"enabled": True, "interval": "5", "theme": "dark",
                        "hover_delay_ms": 500, "timezone": "America/Chicago"}
    tile = payload["categories"][1]["tiles"][0]
    tile["chart_symbol"] = "CBOE:VIX"
    tile["chart_embed"] = False
    els = _render_market(monkeypatch, payload)
    expand = [e for e in els if isinstance(e, ui.button)
              and getattr(e, "text", "") == "Expand"]
    assert len(expand) == 1


def test_popup_listeners_sit_on_the_menu_and_close_precedes_iframe():
    import inspect
    src = inspect.getsource(market)
    assert "p[\"menu\"].on(\"mouseenter\"" in src
    assert "p[\"menu\"].on(\"mouseleave\"" in src
    assert "box.on(" not in src
    # The displaced popup is closed before the new frame is created.
    opener = src[src.index("def _tile_open"):src.index("def _tile_close")]
    assert opener.index("_tile_close(prev)") < opener.index('ui.element("iframe")')


def test_menu_leave_waits_and_rechecks_and_a_second_tap_dismisses():
    """The menu's leave mirrors the tile's (grace, then should_close), so the
    pointer moving popup -> own tile closes nothing; a tap on an open tile closes."""
    import inspect
    src = inspect.getsource(market)
    wire = src[src.index("def _tile_wire"):src.index("def _tile_open")]
    leave = wire[wire.index("async def box_leave"):wire.index("async def click")]
    assert "asyncio.sleep(_NH_LEAVE_SEC)" in leave and "should_close(key)" in leave
    click = wire[wire.index("async def click"):wire.index("def shown")]
    assert "open_key == key" in click and "_tile_close(key)" in click
