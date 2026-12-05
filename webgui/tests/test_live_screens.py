"""The published screen table. Pure data, so the route guard, the capture
script and the static grid all read ONE source."""
import ast
import importlib
import inspect
import pathlib

import pytest

FORBIDDEN = {"/terminate", "/settings", "/status", "/driver", "/manuals",
             "/options/paper", "/options/captured", "/options/portfolio",
             "/options/shares", "/eod", "/trade"}

_LIVE_SCREENS = pathlib.Path(__file__).resolve().parents[1] / "live_screens.py"


def test_there_are_exactly_twenty_seven_screens():
    # 22 -> 24 on 2026-09-21: the public Calculator and Simulator, published
    # deliberately (each is a write surface, gated in test_live_commands.py).
    # 24 -> 16 on 2026-09-22: nine pinned Gamma screens became ONE public Gamma
    # page with a dropdown; their routes redirect (RETIRED_ROUTES).
    # 16 -> 17 on 2026-09-26: the public Market News screen (/news), a pure
    # reader of cache:news:feed_public (tests/test_news_live.py).
    # 17 -> 18 on 2026-10-07: Option Signals (/signals), the Market Scanner
    # less everything that is the owner's (tests/test_scanner_public.py).
    # 18 -> 19 on 2026-10-24: the public Expected Move (/expected-move), the
    # third Strategy Tool, writing on the Calculator's stream (test_em_live.py).
    import live_screens
    # 19 -> 20 on 2026-11-24: the public X Feed (/news/x), a pure reader of
    # cache:xfeed:latest_public and accounts_public (tests/test_xfeed_live.py).
    # 20 -> 23 on 2026-12-04: Symbol, Opening Scalp and Trade Analyzer's Rank
    # Board, read-only (test_symbol_page.py, test_live_commands.py).
    # 23 -> 27 the same day: the Options group's Income, Captured Signals,
    # Paper Ledger and Shares, read-only (test_live_commands.py).
    assert len(live_screens.SCREENS) == 27


def test_option_signals_is_the_scanner_with_no_tile_and_no_pin():
    """The page decides what to leave out from the PROCESS's origin
    (``shell.is_public``), so the entry carries no ``public=True`` to forget."""
    import live_screens
    s = next(x for x in live_screens.SCREENS if x.slug == "signals")
    assert (s.route, s.title, s.module, s.private_route) == (
        "/signals", "Option Signals", "options.scanner", "/options/scanner")
    assert s.tile is False and s.parent == ""
    assert s.kwargs == {} and s.settings == {}


def test_option_signals_leads_the_tools():
    """The Live Desk's tool cards list it first (the owner's instruction,
    from when it led the site's Tools menu); the cards follow this table's
    order, so the table keeps it first."""
    import live_screens
    tools = [s.slug for s in live_screens.SCREENS if not s.tile and not s.parent]
    assert tools[0] == "signals"


def test_the_retired_routes_redirect_to_a_published_screen_and_are_not_one():
    import live_screens
    routes = {s.route for s in live_screens.SCREENS}
    assert set(live_screens.RETIRED_ROUTES).isdisjoint(routes)
    assert set(live_screens.RETIRED_ROUTES.values()) <= routes
    assert set(live_screens.RETIRED_ROUTES) & FORBIDDEN == set()


def test_no_screen_publishes_a_control_surface():
    """THE GUARD THAT MATTERS. Every route here is served unauthenticated on a
    public origin, so a route added carelessly is a control surface on the
    internet -- /terminate stops the whole stack."""
    import live_screens
    routes = {s.route for s in live_screens.SCREENS}
    assert routes & FORBIDDEN == set(), f"published a control surface: {routes & FORBIDDEN}"


def test_routes_and_slugs_are_unique():
    """A duplicate slug would make two screens overwrite one capture file."""
    import live_screens
    routes = [s.route for s in live_screens.SCREENS]
    slugs = [s.slug for s in live_screens.SCREENS]
    assert len(set(routes)) == len(routes)
    assert len(set(slugs)) == len(slugs)


def test_every_route_starts_with_a_slash_and_every_slug_is_url_safe():
    import re
    import live_screens
    for s in live_screens.SCREENS:
        assert s.route.startswith("/")
        assert re.fullmatch(r"[a-z0-9-]+", s.slug), f"{s.slug} is not URL-safe"


def test_the_pins_name_real_settings_keys():
    """A typo'd pin key would silently do nothing and the screen would publish
    the wrong default -- and a typo in an ORIGIN pin is the same failure with a
    worse blast radius, since those are the ones that exist to switch something
    dangerous off."""
    import app_settings
    import live_screens
    for s in live_screens.SCREENS:
        for key in s.settings:
            assert key in app_settings.DEFAULTS, f"{s.slug} pins unknown key {key}"
    for key in live_screens.PUBLIC_PINS:
        assert key in app_settings.DEFAULTS, f"PUBLIC_PINS names unknown key {key}"


def test_the_net_prem_pin_matches_the_requested_screen():
    """SPY, QQQ and BIG10 in Dollars. BIG10 is a SYMBOL inside the `indices`
    group in config/symbols.toml, not a group of its own."""
    import live_screens
    np = next(s for s in live_screens.SCREENS if s.slug == "net-premium")
    assert np.settings["gamma_netprem_group"] == "indices"
    assert np.settings["gamma_netprem_symbols"] == ["SPY", "QQQ", "BIG10"]
    assert np.settings["gamma_netprem_mode"] == "dollars"


def test_the_public_macro_board_opens_on_the_instrument_skin():
    """The owner's choice (2026-12-04): /macro opens on Instrument (skin A),
    not the Heat Lattice. A visitor can still switch; the frozen store keeps
    the switch from being saved."""
    import live_screens
    macro = next(s for s in live_screens.SCREENS if s.slug == "macro")
    assert macro.settings == {"macro_skin": "A"}


def test_no_two_screens_pin_the_same_key_to_different_values():
    """SETTINGS_PINS is process-wide -- app_settings is a module singleton, not
    per-request state. Two screens disagreeing about a key would silently
    last-wins, and one of them would publish the wrong view."""
    import collections
    import live_screens
    seen = collections.defaultdict(set)
    for s in live_screens.SCREENS:
        for k, v in s.settings.items():
            seen[k].add(repr(v))
    clashes = {k: v for k, v in seen.items() if len(v) > 1}
    assert clashes == {}, f"screens disagree on {clashes}"


def test_settings_pins_is_the_union_of_every_screen_s_pin_and_the_origin_s():
    """Non-vacuity for the clash test above: the union is what the entrypoint
    freezes, so a pin that never reaches it is a screen publishing a default.

    ``PUBLIC_PINS`` is applied LAST, so an origin rule wins over a screen that
    named the same key -- and the collision test below refuses that case
    outright, so the ordering is a backstop rather than a policy."""
    import live_screens
    assert live_screens.SETTINGS_PINS == {
        **{k: v for s in live_screens.SCREENS for k, v in s.settings.items()},
        **live_screens.PUBLIC_PINS}
    assert live_screens.SETTINGS_PINS, "no pins at all - the freeze would be vacuous"


def test_no_screen_pin_collides_with_a_public_pin():
    """The screen-vs-screen clash test one level up.

    ``SETTINGS_PINS`` merges two dicts into one process-wide store, so a screen
    naming a ``PUBLIC_PINS`` key would either be silently overridden or -- with
    the merge written the other way round -- silently switch an origin rule back
    on. Neither is visible in a rendered page. A screen that genuinely needs one
    of these keys is a decision about the ORIGIN, so it belongs in
    ``PUBLIC_PINS``."""
    import live_screens
    offenders = {s.slug: sorted(set(s.settings) & set(live_screens.PUBLIC_PINS))
                 for s in live_screens.SCREENS
                 if set(s.settings) & set(live_screens.PUBLIC_PINS)}
    assert offenders == {}, (
        f"these screens pin an origin-level key: {offenders}. Move the decision "
        "to live_screens.PUBLIC_PINS.")


# --- what a public origin may leave on its defaults -------------------------

# Every ``app_settings.DEFAULTS`` key, judged against ONE question: served
# unauthenticated to anyone, does this default SPEND MONEY, MAKE AN OUTBOUND
# NETWORK CALL, or WRITE something the owner owns? Answering "no" for a key is
# the review; the completeness test below is what forces the next key added to
# ``DEFAULTS`` to be reviewed at the only moment anyone would look at it.
PUBLIC_UNSAFE_DEFAULTS = {
    # ``webgui/voice.py`` synthesizes through ``edge_tts`` -- a network call to
    # a Microsoft endpoint -- and writes mp3s into ``webgui/data/voice/``. The
    # Desk takes that path on every new flow alert, and prewarms up to 32 clips
    # on the first build with no market-hours gate.
    "voice_enabled": False,
}

# Reviewed and safe as they stand. The reasoning, grouped:
#   * read only by pages this origin does not publish (``pages/settings.py``);
#   * ``ticker_enabled`` / ``ticker_speed`` -- the marquee IS mounted here since
#     2026-09-21, and both keys only choose whether and how fast to draw it. It
#     reads only ``cache:market:summary`` and enqueues nothing; everything it
#     shows is quoted from the published market report, not a Claude call
#     (market_svc stopped calling Claude for it on 2026-09-16);
#   * or read by a published page purely to CHOOSE WHAT TO DRAW
#     (``macro_skin``, the ``gamma_*`` display knobs -- ``gamma_heat_value``,
#     which number a heatmap cell holds, among them --
#     ``alert_market_hours_only`` as a gate, the remaining ``voice_*`` keys
#     which are inert once ``voice_enabled`` is off -- the two per-section
#     switches ``voice_board``/``voice_flow`` included: each
#     can only NARROW what ``voice_enabled`` allows, so none can turn a
#     synthesis on);
#   * or nav chrome this process has none of (``nav_pinned``);
#   * or ``chain_grid_columns`` -- read only by the Calculator/Simulator entry
#     panel, neither published here, purely to choose which chain columns to
#     draw (and its write is a no-op on a frozen store);
#   * or ``flow_hidden_kinds`` -- the Flow Alerts page's switched-off alert
#     types, read purely to choose which rows to draw; on this origin it is
#     the default (nothing hidden) and a visitor's chip click writes nothing;
#   * or ``portfolio_sort`` -- the Portfolio tables' last sort, read only by
#     the Portfolio page (never published here) purely to choose the row order
#     (and its write is a no-op on a frozen store).
# Cross-process WRITES are refused a second way regardless: the bus is
# read-only and ``live_main`` calls none of main's ``sync_*`` helpers.
PUBLIC_SAFE_DEFAULTS = {
    "alert_enabled", "alert_sound", "alert_volume", "alert_market_hours_only",
    "alert_min_score", "desktop_notifications", "flow_alerts_enabled",
    "voice_name", "voice_volume", "voice_board", "voice_flow",
    "captured_autoclose_enabled",
    "manual_paper_lifecycle_enabled", "ticker_enabled", "ticker_speed",
    "nav_pinned", "gamma_level_tracks", "gamma_spot_style",
    "gamma_spot_interval", "gamma_heat_value", "gamma_heat_scale",
    "gamma_heat_frame", "gamma_heat_show", "gamma_heat_contours", "gamma_well",
    "gamma_heat_smooth",
    "gamma_ridge",
    "gamma_netprem_group",
    "gamma_netprem_mode",
    "gamma_netprem_symbols", "macro_skin", "chain_grid_columns",
    "flow_hidden_kinds", "portfolio_sort",
}


def test_every_app_settings_default_is_reviewed_for_the_public_origin():
    """THE ONE THAT CATCHES THE NEXT ONE.

    ``voice_enabled`` was missed because nothing asked the question: it defaults
    True, and the design doc and plan for this origin never mention voice at
    all. A specific "voice is pinned off" assertion would not have caught it
    before it was written, and will not catch the next default like it.

    So this asserts COMPLETENESS instead -- every key in ``DEFAULTS`` sits in
    exactly one of the two lists above. A new setting fails this test the day it
    is added, and the failure names the question to answer."""
    import app_settings
    reviewed = set(PUBLIC_UNSAFE_DEFAULTS) | PUBLIC_SAFE_DEFAULTS
    unreviewed = set(app_settings.DEFAULTS) - reviewed
    stale = reviewed - set(app_settings.DEFAULTS)
    assert not unreviewed, (
        f"new app_settings default(s) {sorted(unreviewed)}: served "
        "unauthenticated to anyone, does this default spend money, make an "
        "outbound network call, or write something the owner owns? Add it to "
        "PUBLIC_UNSAFE_DEFAULTS (and pin it in live_screens.PUBLIC_PINS) or to "
        "PUBLIC_SAFE_DEFAULTS with the reason.")
    assert not stale, f"these keys no longer exist in DEFAULTS: {sorted(stale)}"
    assert not (set(PUBLIC_UNSAFE_DEFAULTS) & PUBLIC_SAFE_DEFAULTS)


def test_every_public_unsafe_default_is_pinned_to_its_safe_value():
    import live_screens
    for key, safe in PUBLIC_UNSAFE_DEFAULTS.items():
        assert live_screens.SETTINGS_PINS.get(key) == safe, (
            f"{key} is unsafe on a public origin and is not pinned to {safe!r}")


def test_each_unsafe_default_really_is_the_dangerous_one():
    """Non-vacuity: a pin that merely restates the default proves nothing, and
    would go on passing after someone flipped ``DEFAULTS`` the other way."""
    import app_settings
    for key, safe in PUBLIC_UNSAFE_DEFAULTS.items():
        assert app_settings.DEFAULTS[key] != safe, (
            f"{key} already defaults to {safe!r} -- either the classification is "
            "stale or the pin is doing nothing")


def test_the_desk_voice_is_off_on_the_public_origin():
    """The instance, named, because the completeness test above reads as
    bookkeeping and this is the thing that was actually wrong: a public visitor
    opening /desk drove ``edge_tts`` synthesis calls whose audio ``/voice`` is
    not even mounted to serve."""
    import live_screens
    assert live_screens.SETTINGS_PINS["voice_enabled"] is False


def test_every_module_resolves_and_accepts_its_kwargs():
    """A typo'd module path is a 500 on a PUBLIC page, and nothing else in this
    plan catches it -- the route registration only imports lazily at request
    time. Signature-checked rather than called: ``render()`` mounts widgets and
    needs a NiceGUI client."""
    import live_screens
    for s in live_screens.SCREENS:
        mod = importlib.import_module(f"pages.{s.module}")
        render = getattr(mod, "render", None)
        assert callable(render), f"pages.{s.module} has no render()"
        try:
            inspect.signature(render).bind(**s.kwargs)
        except TypeError as exc:            # pragma: no cover - the failure text
            pytest.fail(f"{s.slug}: pages.{s.module}.render{inspect.signature(render)} "
                        f"cannot take {s.kwargs}: {exc}")


def test_live_screens_imports_nothing_from_nicegui():
    """PURE DATA is the whole point: the capture script and the static-site
    build read this table, and neither should drag in the UI stack. Read as
    SOURCE, in the shape of ``test_shell_seam.test_no_page_imports_main``, so an
    import inside a function is caught too."""
    banned = {"nicegui", "pages", "main", "shell"}
    tree = ast.parse(_LIVE_SCREENS.read_text(encoding="utf-8"))
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names
                    if a.name.split(".")[0] in banned]
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in banned:
            bad.append(node.module)
    assert bad == [], f"live_screens.py must stay pure data; it imports {bad}"


def test_no_gamma_screen_reads_the_private_snapshot_slot():
    """A gamma screen pinning a VIEW but no SYMBOL reads ``options:gamma``.

    That key is the PRIVATE page's shared slot — whatever the owner last had
    open — so such a screen would publish the owner's current symbol on an
    unauthenticated origin, under a caption naming a view. The Net Prem screen
    is the one that may pin no symbol, and only because it draws nothing from a
    snapshot at all (``gamma.reads_snapshot``); every other view does.

    The cross-tier mirror cannot see this: it pairs SYMBOLS against what
    options_svc publishes, and a screen with no symbol is skipped there."""
    import live_screens
    from pages.options import gamma

    publics = [s for s in live_screens.SCREENS
               if s.module == "options.gamma" and s.kwargs.get("public")]
    assert [s.route for s in publics] == ["/gamma"]
    # The public Gamma page pins no symbol either, but reads the PUBLISHED key
    # of whichever symbol is on screen -- never the private slot.
    # tests/test_gamma_public_page.py drives that through the real render.
    for sym in ("$SPX", "NVDA"):
        assert gamma.snapshot_view(None) not in gamma.polled_views(
            sym, None, public=True)
    for s in live_screens.SCREENS:
        if (s.module != "options.gamma" or s.kwargs.get("symbol")
                or s.kwargs.get("public")):
            continue
        assert not gamma.reads_snapshot(s.kwargs.get("view")), (
            f"{s.slug} pins no symbol, so it would read "
            f"{gamma.snapshot_view(None)!r} — the private page's slot. Pin a "
            "symbol options_svc publishes (see PUBLISHED_GAMMA_HISTORY_VIEWS).")


# --- Symbol, Opening Scalp and the Rank Board (2026-12-04, read-only) --------

def test_the_three_read_only_screens_are_published_where_the_app_serves_them():
    import live_screens
    by_module = {s.module: s for s in live_screens.SCREENS}
    want = {"symbol": ("/ticker", "/symbol"),
            "options.scalp": ("/opening-scalp", "/options/scalp"),
            "trade_board": ("/rank-board", "/trade/board")}
    for module, (route, private) in want.items():
        s = by_module[module]
        assert (s.route, s.private_route) == (route, private), module
        # Reached from the rail, not drawn as a Live Desk picture.
        assert s.tile is False and s.kwargs == {} and s.settings == {}


def test_only_symbol_takes_a_symbol_from_the_address():
    """A dossier must be linkable (the Desk, the flow tape and the X Feed link
    to one), so ONE screen takes ``?symbol=``; every other route takes none."""
    import live_screens
    assert [s.slug for s in live_screens.SCREENS if s.symbol_param] == ["symbol"]


# --- the Options group's books (2026-12-04, read-only, the owner's decision) --

def test_the_options_books_are_published_where_the_app_serves_them():
    """The owner chose to publish the paper books read-only. Paper Account
    was not asked for and stays private."""
    import live_screens
    by_module = {s.module: s for s in live_screens.SCREENS}
    want = {"options.income": ("/income", "/options/income"),
            "options.captured": ("/captured-signals", "/options/captured"),
            "options.paper": ("/paper-ledger", "/options/paper"),
            "options.shares": ("/shares", "/options/shares")}
    for module, (route, private) in want.items():
        s = by_module[module]
        assert (s.route, s.private_route) == (route, private), module
        assert s.tile is False and s.kwargs == {} and s.settings == {}
    assert "options.account" not in by_module
