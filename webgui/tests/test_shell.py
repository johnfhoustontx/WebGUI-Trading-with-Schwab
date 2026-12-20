"""Tests for webgui/main.py — the NiceGUI nav shell.

These import the module (which runs the @ui.page decorators) and inspect the
NiceGUI page registry; they do NOT start the server.

The rail, header and tab strip moved to ``frame.py`` on 2026-12-04 (the one
site design). Tests that read that code's SOURCE read ``frame.build``; tests
that patch a name the frame reads patch it on ``frame``.
"""
from nicegui import Client

import frame


def test_shell_registers_all_pages():
    """The shell registers the Options child routes plus the flat feature pages."""
    import main  # noqa: F401  -- importing registers the @ui.page routes

    routes = set(Client.page_routes.values())
    expected = (
        "/options/scanner", "/options/paper", "/options/captured", "/options/portfolio",
        "/options/shares",
        "/options/calculator", "/options/swing", "/options/income", "/options/gamma",
        "/options/simulator", "/options/expected-move", "/options/rescue",
        "/options/matrix", "/options/flow", "/options/scalp",
        "/options/net-premium-flow",
        "/sentiment", "/sentiment/bullbear", "/sentiment/sectors", "/sentiment/rotation", "/sentiment/rrg",
        "/sentiment/momentum",
        "/trade", "/trade/evidence", "/trade/board", "/trade/plan",
        "/portfolio", "/settings",
        "/eod", "/eod/detail", "/eod/weekly", "/send-order", "/live-orders", "/social", "/model-health", "/blog", "/status", "/manuals", "/terminate",
        "/market", "/desk", "/symbol", "/news", "/news/x",
    )
    for path in expected:
        assert path in routes, f"missing page route {path}; have {sorted(routes)}"


def test_root_redirects_to_the_desk():
    """`/` is a redirect, not a second render — rendering the Desk at both paths
    would give one page two URLs, and the shell keys the active nav item and the
    breadcrumb off the route, so `/` would highlight nothing.

    Pinned because nothing else in the suite asserts the landing target: the
    redirect moved Market Dashboard → Desk on 2026-08-18 and could silently move
    again."""
    import inspect
    import main
    src = inspect.getsource(main._root_to_desk)
    assert 'RedirectResponse(url="/desk")' in src


def test_shell_imports_proxy_for_banner():
    """The shell wires the proxy health helper for the down-banner."""
    import main

    assert hasattr(main, "proxy")
    assert callable(main.proxy.health)


def test_cached_health_memoizes_within_ttl(monkeypatch):
    """cached_health() probes the proxy at most once per TTL window."""
    import main

    calls = {"n": 0}
    monkeypatch.setattr(main.proxy, "health",
                        lambda *a, **k: (calls.__setitem__("n", calls["n"] + 1),
                                         {"up": True})[1])
    main._health_cache.update(data=None, ts=0.0)  # cold

    first = main.cached_health()
    second = main.cached_health()
    assert first == {"up": True} and second == {"up": True}
    assert calls["n"] == 1  # second read served from cache

    # Expire the TTL -> next call re-probes.
    main._health_cache["ts"] -= main.health_ttl_sec() + 1
    main.cached_health()
    assert calls["n"] == 2


def test_the_proxy_is_asked_every_15_seconds_by_default(monkeypatch):
    """Audit API-05: every 4 s was 21,229 health requests a day. The interval is
    ``config/services.toml [health] proxy_check_sec`` (5 to 300)."""
    import main
    assert main.health_ttl_sec() == 15.0
    monkeypatch.setattr(main, "_services_load", lambda: {"health": {"proxy_check_sec": 30}})
    assert main.health_ttl_sec() == 30.0
    for bad in (2, 0, "15", True, None, 1000, float("nan")):
        monkeypatch.setattr(main, "_services_load",
                            lambda b=bad: {"health": {"proxy_check_sec": b}})
        assert main.health_ttl_sec() == 15.0, bad


def test_nav_css_carries_only_what_tailwind_cannot_express():
    """The nav's layout/typography lives in ``.classes()`` (Tailwind-first). What
    stays in _NAV_CSS is only what a utility class genuinely CANNOT express:
    ancestor-state selectors (the rail's :hover/:focus-within/.nav-pinned label
    fade), rgba washes (the JIT won't emit rgba arbitraries), and Quasar-internal
    or teleported DOM (.q-tab, .q-tooltip).

    So this guard is deliberately NOT "no .nav-* selector may appear" — _NAV_CSS
    legitimately styles .nav-label/.nav-title/.nav-icon under exactly those
    ancestor-state and rgba rules. It bans the things that DID move out and must
    not creep back, and pins the Quasar-internal rules that must stay."""
    import main
    css = main._NAV_CSS
    assert "a.nav-link:hover" not in css           # moved to hover:bg-* utility
    assert ".help-fab {" not in css and ".help-fab{" not in css  # position moved
    assert ".nicegui-expansion-content" not in css  # no expandable sub-menus anymore
    assert ".compact-tabs .q-tab" in css           # small-padding tab strips
    assert ".q-tooltip.help-tip" in css            # teleported tooltip stays


def test_group_children_maps_routes_to_their_group():
    """The top tab strip shows the active route's group; flat + rail pages have none."""
    import main
    opts = main._group_children("/options/rescue")
    assert ("/options/scanner", "Option Signals", "radar") in opts  # Options group
    assert main._group_children("/sentiment/rotation") == main.SENTIMENT_CHILDREN
    # Market Dashboard left the group on 2026-12-05 for a rail row of its own.
    assert main._group_children("/market") is None
    more = main._group_children("/manuals")                        # Settings child
    assert ("/eod", "EOD Report", "summarize") in more             # merged into More
    assert [r for r, _l, _i in main.MORE_CHILDREN] == ["/eod", "/blog", "/social", "/model-health"]
    assert ("/social", "Social Cards", "share") in more
    assert all(r != "/x" for r, _l, _i in main.MORE_CHILDREN)      # Post to X moved into it
    # Trade Analyzer became a GROUP in Phase 5 — the single-symbol card and the
    # ranked cross-section are peer tabs of one workflow, not one page hiding
    # inside the other.
    assert main._group_children("/trade") == main.TRADE_CHILDREN
    assert main._group_children("/trade/board") == main.TRADE_CHILDREN
    # Market News became a group on 2026-11-13: Headlines | X Feed.
    assert main._group_children("/news") == main.MARKET_NEWS_CHILDREN
    assert main._group_children("/news/x") == main.MARKET_NEWS_CHILDREN
    # Strategy Finder left the Options strip for its own rail row (2026-09-13).
    assert main._group_children("/options/swing") is None
    # Rail pages are standalone: promoted OUT of the Options tab strip.
    for route, _label, _icon in main.OPTIONS_RAIL:
        assert main._group_children(route) is None, route


def test_watcher_tick_rewarns_health_through_ttl_cache():
    """The 2s watcher must re-warm the proxy health via the TTL-gated
    cached_health, NOT the unconditional _refresh_health — otherwise every open
    tab makes a proxy HTTP GET every 2s, bypassing the memoization."""
    import inspect
    import main

    src = inspect.getsource(main._layout)
    assert "run.io_bound(cached_health)" in src
    assert "run.io_bound(_refresh_health)" not in src


def test_freshness_facts_uses_one_batched_meta_read(monkeypatch):
    """_freshness_facts runs on every 2s watcher tick — it must probe all views in
    ONE pipelined read_metas call (tiny :ver/:ts keys), never per-view read_meta
    full-payload deserializes."""
    import datetime as dt
    import main

    calls = {"metas": 0, "meta": 0}

    def fake_read_metas(views):
        calls["metas"] += 1
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        return {v: (1, now) for v in views}

    monkeypatch.setattr(main.bus_client, "read_metas", fake_read_metas)
    monkeypatch.setattr(
        main.bus_client, "read_meta",
        lambda v: (_ for _ in ()).throw(AssertionError("read_meta must not be used")))

    facts = main._freshness_facts(dt.datetime.now(dt.timezone.utc))
    assert calls["metas"] == 1
    assert set(facts) == set(main._HEALTH_VIEWS)
    assert all(v is False for v in facts.values())  # fresh ts -> not stale


def test_recompute_badges_uses_passed_scan(monkeypatch):
    """_recompute_badges(scan) must not re-read options:scan from the bus."""
    import main

    reads = []
    real_read = main.bus_client.read

    def tracking_read(view):
        reads.append(view)
        return {} if view == "options:scan" else real_read(view)

    monkeypatch.setattr(main.bus_client, "read", tracking_read)
    monkeypatch.setattr(main.bus_client, "read_version", lambda v: None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))

    main._recompute_badges(scan={"signals": []})
    assert "options:scan" not in reads  # used the passed scan, no extra read


def test_acknowledge_scanner_reads_scan_once(monkeypatch):
    """Navigating to `/` (Scanner) must read the (large) options:scan payload ONCE
    — _acknowledge reuses the read it already did for _recompute_badges instead of
    each reading it (was 2-3 reads per navigation)."""
    import main

    reads = []
    real_read = main.bus_client.read

    def tracking_read(view):
        reads.append(view)
        return {} if view == "options:scan" else real_read(view)

    monkeypatch.setattr(main.bus_client, "read", tracking_read)
    monkeypatch.setattr(main.bus_client, "read_version", lambda v: None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))

    main._acknowledge("/options/scanner")
    assert reads.count("options:scan") == 1


def test_captured_badge_survives_reprice_but_fires_on_new_signal(monkeypatch):
    """After opening Captured, a reprice-republish (version bumps, SAME signal ids)
    must NOT re-raise the badge — that was the "keeps showing" bug (the badge was
    version-based, so every 5-min reprice re-fired it). Only a genuinely NEW
    captured signal (a new signal_id) fires it again."""
    import main

    state = {"payload": {"signals": [{"signal_id": "s1"}, {"signal_id": "s2"}]},
             "ver": 1}
    monkeypatch.setattr(main.bus_client, "read",
                        lambda v: state["payload"] if v == "options:captured" else {})
    monkeypatch.setattr(main.bus_client, "read_version",
                        lambda v: state["ver"] if v == "options:captured" else None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))

    # Open Captured -> acknowledge the current ids -> badge clears.
    main._acknowledge("/options/captured", scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 0

    # A reprice: SAME ids, version bumps 1 -> 2. Badge must STAY cleared.
    state["ver"] = 2
    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 0     # was 1 (the bug)

    # A genuinely NEW capture: new id s3, version bumps -> badge re-raises.
    state["payload"] = {"signals": [{"signal_id": "s1"}, {"signal_id": "s2"},
                                    {"signal_id": "s3"}]}
    state["ver"] = 3
    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 1


def test_captured_badge_is_not_raised_by_a_webgui_restart(monkeypatch):
    """The acknowledged ids live in process memory, so every restart (each promote
    restarts the webgui, several a day) used to forget them: with any captured
    signal still open the badge showed 1 until the page was opened again, with
    nothing new captured. The first read after a start seeds the seen set from the
    view; only a capture that arrives AFTER it raises the badge."""
    import main

    state = {"payload": {"signals": [{"signal_id": "s1"}, {"signal_id": "s2"}]},
             "ver": 7}
    monkeypatch.setattr(main.bus_client, "read",
                        lambda v: state["payload"] if v == "options:captured" else {})
    monkeypatch.setattr(main.bus_client, "read_version",
                        lambda v: state["ver"] if v == "options:captured" else None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))
    # A freshly started process: nothing acknowledged, nothing read yet.
    monkeypatch.setitem(main._ALERT_STATE, "captured_acked", None)
    monkeypatch.setitem(main._ALERT_STATE, "captured_keys", set())
    monkeypatch.setitem(main._ALERT_STATE, "captured_keys_ver", None)

    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 0     # was 1 (the bug)

    # A capture after the start still raises it.
    state["payload"] = {"signals": [{"signal_id": "s1"}, {"signal_id": "s2"},
                                    {"signal_id": "s3"}]}
    state["ver"] = 8
    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 1


def test_captured_badge_seed_waits_for_a_published_view(monkeypatch):
    """A start before the view exists (no version) must not seed an EMPTY seen
    set, or the first publish would raise the badge for every open signal."""
    import main

    state = {"payload": None, "ver": None}
    monkeypatch.setattr(main.bus_client, "read",
                        lambda v: state["payload"] if v == "options:captured" else {})
    monkeypatch.setattr(main.bus_client, "read_version",
                        lambda v: state["ver"] if v == "options:captured" else None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))
    monkeypatch.setitem(main._ALERT_STATE, "captured_acked", None)
    monkeypatch.setitem(main._ALERT_STATE, "captured_keys", set())
    monkeypatch.setitem(main._ALERT_STATE, "captured_keys_ver", None)

    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 0
    assert main._ALERT_STATE["captured_acked"] is None    # still unseeded

    state.update(payload={"signals": [{"signal_id": "s1"}]}, ver=1)
    main._recompute_badges(scan={"signals": []})
    assert main._NAV_BADGES["/options/captured"] == 0


def test_acknowledge_reuses_injected_scan(monkeypatch):
    """When _layout has already read options:scan, it passes it to _acknowledge,
    which then does NOT re-read it."""
    import main

    reads = []
    real_read = main.bus_client.read

    def tracking_read(view):
        reads.append(view)
        return {} if view == "options:scan" else real_read(view)

    monkeypatch.setattr(main.bus_client, "read", tracking_read)
    monkeypatch.setattr(main.bus_client, "read_version", lambda v: None)
    monkeypatch.setattr(main.bus_client, "read_full", lambda v: (None, None))

    main._acknowledge("/options/scanner", scan={"signals": []})
    assert "options:scan" not in reads


# ── Health / staleness watcher (R4b / R8 / R9) ───────────────────────────────
def _reset_health_state(main):
    main._ALERT_STATE.update(
        alerted=set(), alerted_init=None, health_alerted=set(), health_init=None,
        flow_acked=set(), flow_init=None)
    main._svc_health_cache.update(data={}, ts=0.0)
    main._bus_outage.update(logged=False)
    main._NAV_BADGES.clear()


def test_probe_services_throttled_to_interval(monkeypatch):
    """The Tier-2 /health fan-out runs at most once per interval, NOT every tick."""
    import main

    calls = {"n": 0}

    class _Resp:
        status_code = 200

        def json(self):
            return {"up": True}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        return _Resp()

    import requests
    monkeypatch.setattr(requests, "get", fake_get)
    main._svc_health_cache.update(data={}, ts=0.0)

    n_svc = len(main._HEALTH_SERVICES)
    # First probe at t0 -> one GET per service.
    main._probe_services_health(1000.0)
    assert calls["n"] == n_svc
    # A tick 2s later reuses the cache -> no new GETs (throttled).
    main._probe_services_health(1002.0)
    assert calls["n"] == n_svc
    # Past the interval -> re-probes.
    main._probe_services_health(1000.0 + main._HEALTH_PROBE_INTERVAL_SEC + 1)
    assert calls["n"] == 2 * n_svc


def test_probe_services_health_never_raises(monkeypatch):
    """A dead service (connection error) maps to False, never propagates."""
    import main
    import requests

    def boom(url, timeout=None):
        raise requests.exceptions.ConnectionError("refused")

    monkeypatch.setattr(requests, "get", boom)
    main._svc_health_cache.update(data={}, ts=0.0)
    out = main._probe_services_health(5000.0)
    assert set(out.keys()) == set(main._HEALTH_SERVICES)
    assert all(v is False for v in out.values())


def test_is_view_stale_threshold(monkeypatch):
    import datetime as dt
    import main

    now = dt.datetime(2026, 6, 17, 15, 0, tzinfo=dt.timezone.utc)
    fresh = (now - dt.timedelta(seconds=10)).isoformat()
    old = (now - dt.timedelta(seconds=main.alerts.STALE_AFTER_SEC + 60)).isoformat()
    assert main._is_view_stale(fresh, now) is False
    assert main._is_view_stale(old, now) is True
    assert main._is_view_stale(None, now) is True          # no publish yet -> stale
    assert main._is_view_stale("garbage", now) is True     # unparseable -> stale

    # options:scan autoscans every 15 min → it has a longer per-view threshold, so a
    # 12-min-old scan is NOT stale for it, but IS for a default-threshold view. This
    # is the fix for the false "scanner stale" toast ~10 min after each scan.
    twelve_min = (now - dt.timedelta(minutes=12)).isoformat()
    assert main._is_view_stale(twelve_min, now, "options:scan") is False
    assert main._is_view_stale(twelve_min, now, "sentiment:composite") is True
    # ...but a genuinely wedged scanner (older than its 20-min threshold) still flags.
    dead_scan = (now - dt.timedelta(minutes=25)).isoformat()
    assert main._is_view_stale(dead_scan, now, "options:scan") is True


def test_watcher_seeds_health_then_alerts_on_transition(monkeypatch):
    """First tick seeds (no alert); a service going down after seeding fires once,
    then dedups while it stays down."""
    import main

    _reset_health_state(main)
    monkeypatch.setattr(main.bus_client, "read", lambda v: {})
    monkeypatch.setattr(main, "_recompute_badges", lambda scan=None: None)
    monkeypatch.setattr(main.app_settings, "load", lambda: {
        "alert_enabled": True, "alert_market_hours_only": False,
        "alert_min_score": 0, "alert_sound": "chime", "alert_volume": 0.6,
        "desktop_notifications": False})
    monkeypatch.setattr(main, "_freshness_facts", lambda now_utc: {})

    health = {"data": {"options": True}}
    monkeypatch.setattr(main, "_probe_services_health", lambda mono: health["data"])

    # Seed tick: everything up -> no alert, no badge.
    assert main._watcher_compute() is None
    assert main._NAV_BADGES.get("/status", 0) == 0

    # options_svc goes down -> transition -> health alert fires once.
    health["data"] = {"options": False}
    d = main._watcher_compute()
    assert d and d["health"] is not None and d["health"][3] == 1
    assert main._NAV_BADGES["/status"] == 1

    # Still down next tick -> deduped (no new alert), badge persists.
    d2 = main._watcher_compute()
    assert d2 is None or d2.get("health") is None
    assert main._NAV_BADGES["/status"] == 1

    # Recovers -> badge clears, and can alert again if it breaks later.
    health["data"] = {"options": True}
    assert main._watcher_compute() is None
    assert main._NAV_BADGES["/status"] == 0


def test_watcher_flow_alerts_seed_fire_and_toggle(monkeypatch):
    """The flow-alert branch: seed absorbs the backlog (no fire), a new id fires
    when enabled, and with the toggle off nothing fires but the acked set still
    advances (so re-enabling doesn't dump the backlog)."""
    import main

    _reset_health_state(main)
    monkeypatch.setattr(main, "_recompute_badges", lambda scan=None: None)
    monkeypatch.setattr(main, "_freshness_facts", lambda now_utc: {})
    monkeypatch.setattr(main, "_probe_services_health", lambda mono: {})

    settings = {"data": {
        "alert_enabled": True, "alert_market_hours_only": False,
        "alert_min_score": 0, "alert_sound": "chime", "alert_volume": 0.6,
        "desktop_notifications": False, "flow_alerts_enabled": True}}
    monkeypatch.setattr(main.app_settings, "load", lambda: settings["data"])

    flow = {"view": {"alerts": [{"id": "A", "type": "crossover", "side": "calls_over",
                                 "text": "seeded"}]}}
    # read_gated fetches through read_full; no :ver counter (read_version is the
    # empty fake bus's None) means every tick reads through, as before.
    monkeypatch.setattr(main.bus_client, "read_full",
                        lambda v: (flow["view"] if v == "options:flow_alerts" else {}, None))

    # Seed tick: the pre-existing alert "A" is absorbed, nothing fires.
    assert main._watcher_compute() is None
    assert main._ALERT_STATE["flow_acked"] == {"A"}

    # A new alert id "B" arrives -> flow fires, carrying the new alert dict.
    flow["view"] = {"alerts": [{"id": "A"}, {"id": "B", "type": "spike", "side": "put",
                                            "text": "IWM puts spiking"}]}
    d = main._watcher_compute()
    assert d and d["flow"] is not None
    _sound, _vol, _desk, new_flow = d["flow"]
    assert [a["id"] for a in new_flow] == ["B"]
    assert main._ALERT_STATE["flow_acked"] == {"A", "B"}

    # Toggle off: a further new id does NOT fire, but the acked set still advances.
    settings["data"]["flow_alerts_enabled"] = False
    flow["view"] = {"alerts": [{"id": "B"}, {"id": "C", "text": "off"}]}
    d2 = main._watcher_compute()
    assert d2 is None or d2.get("flow") is None
    assert "C" in main._ALERT_STATE["flow_acked"]


def test_guarded_compute_logs_once_on_bus_outage(monkeypatch, caplog):
    """A bus outage logs a single warning (not a traceback every tick) and returns
    None; recovery logs once and resumes."""
    import logging
    import main

    _reset_health_state(main)

    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise ConnectionError("memurai down")

    monkeypatch.setattr(main, "_watcher_compute", boom)
    with caplog.at_level(logging.WARNING, logger="webgui.watcher"):
        assert main._guarded_compute() is None
        assert main._guarded_compute() is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1                    # logged ONCE despite two outages
    assert main._bus_outage["logged"] is True
    assert calls["n"] == 2                        # still attempted each tick

    # Recovery: next successful compute resets the memo + logs once at INFO.
    monkeypatch.setattr(main, "_watcher_compute", lambda: {"scanner": None, "health": None})
    with caplog.at_level(logging.INFO, logger="webgui.watcher"):
        assert main._guarded_compute() == {"scanner": None, "health": None}
    assert main._bus_outage["logged"] is False


# ── Deep Slate shell helpers (Phase 2) ──────────────────────────────────────
def test_breadcrumb_trail_starts_at_a_section_for_every_page():
    """The whole point of the trail (2026-08-16): the FIRST crumb is always the
    section, so the breadcrumb means the same thing wherever you are.

    It previously did not. A rail page rendered as its own bare name while a
    grouped page rendered "Group › Page", which put "Dealer Positioning" (a page)
    and "Options" (a group) in the same slot."""
    import main
    # A page inside a group → three crumbs, the full path through the menu.
    assert main.breadcrumb_trail("/options/scanner") == ["Strategy", "Options", "Option Signals"]
    assert main.breadcrumb_trail("/sentiment/rotation") == [
        "Markets", "Trend & Sentiment", "Sector Rotation"]
    assert main.breadcrumb_trail("/eod") == ["Account", "More", "EOD Report"]
    assert main.breadcrumb_trail("/news/x") == ["Markets", "Market News", "X Feed"]
    assert main.breadcrumb_trail("/options/calculator") == [
        "Strategy", "Strategy Tools", "Calculator"]
    # A standalone rail page → two crumbs, NOT a bare page name.
    assert main.breadcrumb_trail("/options/gamma") == ["Markets", "Dealer Positioning"]
    assert main.breadcrumb_trail("/options/net-premium-flow") == [
        "Markets", "Net Premium & Flow"]
    assert main.breadcrumb_trail("/options/matrix") == ["Markets", "Opportunity Board"]
    assert main.breadcrumb_trail("/options/flow") == ["Markets", "Flow Alerts"]
    assert main.breadcrumb_trail("/options/scalp") == ["Strategy", "Opening Scalp"]
    assert main.breadcrumb_trail("/trade") == [
        "Strategy", "Trade Analyzer", "Overview"]
    assert main.breadcrumb_trail("/trade/board") == [
        "Strategy", "Trade Analyzer", "Rank Board"]
    assert main.breadcrumb_trail("/options/swing") == ["Strategy", "Strategy Finder"]
    assert main.breadcrumb_trail("/portfolio") == ["Account", "Portfolio"]
    # The bottom-pinned block is not a NAV_SECTIONS caption, so it names its own.
    assert main.breadcrumb_trail("/status") == ["System", "System Status"]
    assert main.breadcrumb_trail("/settings") == ["System", "Settings"]
    assert main.breadcrumb_trail("/terminate") == ["System", "Stop All Services"]
    # The pinned landing block has no caption above it, so the home page is the one
    # deliberate bare leaf — see test_desk_breadcrumb_is_just_its_own_name.
    assert main.breadcrumb_trail("/desk") == ["Desk"]
    # Non-vacuity: every single nav route must produce a trail that STARTS with a
    # section, which is the invariant a future page is most likely to break.
    # `_LANDING_ROUTES` is the explicit, enumerated exemption — a set rather than a
    # blanket "or len(trail) == 1", so a page that loses its section by accident
    # still fails here instead of being waved through as a second landing page.
    _LANDING_ROUTES = {"/desk", "/market", "/symbol"}
    sections = {c.title() for c, _e in main.NAV_SECTIONS if c} | {main.SYSTEM_SECTION}
    for route in main._NAV_LABEL:
        trail = main.breadcrumb_trail(route)
        if route not in _LANDING_ROUTES:
            assert trail[0] in sections, f"{route} has no section: {trail}"
        assert trail[-1] == main._NAV_LABEL[route], f"{route} ends wrong: {trail}"


def test_market_status_parts():
    import main
    from datetime import datetime
    # A Wednesday 10:00 CT (2026-07-08) is open; a Sunday is closed.
    open_dt = datetime(2026, 7, 8, 10, 0, tzinfo=main.alerts.CT)
    closed_dt = datetime(2026, 7, 5, 10, 0, tzinfo=main.alerts.CT)  # Sunday
    assert main.market_status_parts(open_dt) == ("MARKET OPEN", True)
    assert main.market_status_parts(closed_dt) == ("MARKET CLOSED", False)


def _pill_ct(y, m, d, hh, mm=0):
    import main
    from datetime import datetime
    return datetime(y, m, d, hh, mm, tzinfo=main.alerts.CT)


def test_the_pill_is_unchanged_before_the_phases_begin():
    """Fri 2026-12-04: open 08:00 to 15:00 as it always was, grey otherwise,
    and never amber."""
    import main
    assert main.market_pill_parts(_pill_ct(2026, 12, 4, 8, 10)) == (
        "MARKET OPEN", "mkt-open")
    for hh in (2, 5, 16, 21):
        assert main.market_pill_parts(_pill_ct(2026, 12, 4, hh)) == (
            "MARKET CLOSED", "mkt-closed")
    # Sunday 2026-11-29 20:00 would be Overnight under the phases.
    assert main.market_pill_parts(_pill_ct(2026, 11, 29, 20)) == (
        "MARKET CLOSED", "mkt-closed")


def test_the_pill_names_the_phase_from_the_start_date():
    """Sunday evening 2026-12-06 is the first amber pill; Mon 12-07 runs the day."""
    import main
    want = [
        ((2026, 12, 6, 19, 59), ("MARKET CLOSED", "mkt-closed")),
        ((2026, 12, 6, 20, 0), ("OVERNIGHT", "mkt-extended")),
        ((2026, 12, 7, 2, 59), ("OVERNIGHT", "mkt-extended")),
        ((2026, 12, 7, 3, 0), ("PRE-MARKET", "mkt-extended")),
        ((2026, 12, 7, 8, 10), ("PRE-MARKET", "mkt-extended")),
        ((2026, 12, 7, 8, 30), ("MARKET OPEN", "mkt-open")),
        ((2026, 12, 7, 15, 0), ("MARKET OPEN", "mkt-open")),
        ((2026, 12, 7, 15, 1), ("POST-MARKET", "mkt-extended")),
        ((2026, 12, 7, 18, 59), ("POST-MARKET", "mkt-extended")),
        ((2026, 12, 7, 19, 0), ("MARKET CLOSED", "mkt-closed")),
        ((2026, 12, 7, 20, 0), ("OVERNIGHT", "mkt-extended")),
        ((2026, 12, 12, 10, 0), ("MARKET CLOSED", "mkt-closed")),   # Saturday
    ]
    for when, parts in want:
        assert main.market_pill_parts(_pill_ct(*when)) == parts, when


def test_the_pill_names_what_starts_next_only_where_the_countdown_does_not():
    """The countdown beside the pill counts to the regular open and the close.
    The pill adds the next start time only when it is a DIFFERENT instant, so
    the header never says the same time twice."""
    import main
    want = [
        ((2026, 12, 6, 19, 27), "OVERNIGHT 20:00"),       # countdown: Mon open
        ((2026, 12, 6, 20, 0), "PRE-MARKET 03:00"),
        ((2026, 12, 7, 3, 0), ""),                        # = the countdown's open
        ((2026, 12, 7, 8, 10), ""),
        ((2026, 12, 7, 10, 0), ""),                       # = the countdown's close
        ((2026, 12, 7, 15, 0), ""),
        ((2026, 12, 7, 16, 0), "ENDS 19:00"),
        ((2026, 12, 7, 19, 30), "OVERNIGHT 20:00"),
        ((2026, 12, 11, 19, 30), "OVERNIGHT SUN 20:00"),  # Friday: two days on
        ((2026, 12, 12, 10, 0), "OVERNIGHT SUN 20:00"),   # Saturday
        ((2026, 12, 24, 10, 0), ""),                      # half day: both say 12:00
        ((2026, 12, 24, 12, 30), "ENDS 19:00"),
    ]
    for when, text in want:
        assert main.market_pill_next(_pill_ct(*when)) == text, when


def test_the_pill_names_no_next_time_before_the_phases_begin():
    import main
    assert main.market_pill_next(_pill_ct(2026, 12, 4, 21)) == ""
    assert main.market_pill_next(_pill_ct(2026, 11, 29, 19)) == ""


def test_the_pill_s_next_time_can_be_switched_off(monkeypatch):
    import main
    monkeypatch.setattr(frame._market_calendar, "day_phase_next_shown",
                        lambda: False)
    assert main.market_pill_next(_pill_ct(2026, 12, 6, 19, 27)) == ""


def test_the_weekday_appears_past_the_configured_hours(monkeypatch):
    import main
    # Saturday 10:00 to Sunday 20:00 is 34 hours.
    monkeypatch.setattr(frame._market_calendar, "day_phase_weekday_after_h",
                        lambda: 48.0)
    assert main.market_pill_next(_pill_ct(2026, 12, 12, 10)) == "OVERNIGHT 20:00"


def test_a_failed_read_leaves_no_next_time(monkeypatch):
    import main

    def _boom(_now):
        raise RuntimeError("calendar unreadable")

    monkeypatch.setattr(frame._market_calendar, "next_day_phase", _boom)
    assert main.market_pill_next(_pill_ct(2026, 12, 6, 19, 27)) == ""


def test_every_phase_has_a_pill_and_every_pill_class_is_styled():
    import main
    from shared import market_calendar as mc
    assert set(main._PILL_BY_PHASE) == {p.value for p in mc.DayPhase}
    for _label, cls in main._PILL_BY_PHASE.values():
        assert f".{cls} .lbl" in main._NAV_CSS and f".{cls} .dot" in main._NAV_CSS


def test_the_pill_reads_the_configured_start_date(monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(frame._market_calendar, "day_phases_from",
                        lambda: date(2027, 1, 1))
    assert main.market_pill_parts(_pill_ct(2026, 12, 7, 4)) == (
        "MARKET CLOSED", "mkt-closed")


def test_a_failed_read_leaves_the_pill_closed(monkeypatch):
    import main

    def _boom(_now):
        raise RuntimeError("calendar unreadable")

    monkeypatch.setattr(frame._market_calendar, "day_phase", _boom)
    assert main.market_pill_parts(_pill_ct(2026, 12, 7, 4)) == (
        "MARKET CLOSED", "mkt-closed")


def test_an_open_page_s_pill_follows_the_clock(monkeypatch):
    """The pill is drawn once per page, so without its timer a page opened in
    pre-market would say so all session."""
    import main
    from nicegui import ui
    now = {"parts": ("POST-MARKET", "mkt-extended"), "next": "ENDS 19:00"}
    monkeypatch.setattr(frame, "market_pill_parts", lambda: now["parts"])
    monkeypatch.setattr(frame, "market_pill_next", lambda: now["next"])
    before = set(ui.context.client.elements)
    with ui.card():
        pill, text, nxt = main.mount_market_pill()
    made = [e for k, e in ui.context.client.elements.items() if k not in before]
    timers = [e for e in made if isinstance(e, ui.timer)]
    assert len(timers) == 1 and timers[0].interval == main._PILL_REFRESH_SEC
    assert text.text == "POST-MARKET" and "mkt-extended" in pill.classes
    assert nxt.text == "ENDS 19:00" and nxt.visible
    now["parts"], now["next"] = ("MARKET CLOSED", "mkt-closed"), "OVERNIGHT 20:00"
    timers[0].callback()
    assert text.text == "MARKET CLOSED" and nxt.text == "OVERNIGHT 20:00"
    assert "mkt-closed" in pill.classes and "mkt-extended" not in pill.classes
    now["parts"], now["next"] = ("PRE-MARKET", "mkt-extended"), ""
    timers[0].callback()
    assert not nxt.visible            # the countdown already names the open


def test_the_ticker_resync_is_gone():
    """It existed only to re-assert the toggle's grip on market_svc's Claude
    call, retired 2026-09-10 — a startup hook with nothing left to sync."""
    import inspect

    import main
    assert not hasattr(main, "sync_ticker_setting")
    assert "sync_ticker_setting" not in inspect.getsource(main)


# ── manual-paper break-even lifecycle setting resync (Task 3) ───────────────
# Mirrors the ticker/captured-autoclose resync pattern: options_svc defaults
# this flag OFF on a missing key too, so a resync can't silently flip a user's
# explicit OFF back to ON — but a wiped Memurai must still be told the GUI's
# current (possibly ON) choice at startup.


def test_sync_manual_paper_lifecycle_setting_reasserts_the_flag(monkeypatch):
    import main

    sent = []
    monkeypatch.setattr(main.bus_client, "request",
                        lambda domain, cmd: sent.append((domain, cmd)))
    monkeypatch.setattr(main.app_settings, "get", lambda k: False)
    main.sync_manual_paper_lifecycle_setting()
    assert sent == [("options", {"type": "set_manual_paper_lifecycle",
                                 "args": {"enabled": False}})]

    sent.clear()
    monkeypatch.setattr(main.app_settings, "get", lambda k: True)
    main.sync_manual_paper_lifecycle_setting()
    assert sent == [("options", {"type": "set_manual_paper_lifecycle",
                                 "args": {"enabled": True}})]


def test_sync_manual_paper_lifecycle_setting_survives_a_down_bus(monkeypatch):
    import main

    def _boom(domain, cmd):
        raise RuntimeError("redis down")

    monkeypatch.setattr(main.bus_client, "request", _boom)
    monkeypatch.setattr(main.app_settings, "get", lambda k: True)
    main.sync_manual_paper_lifecycle_setting()  # startup must not fail


def test_sync_manual_paper_lifecycle_setting_registered_inside_the_main_guard():
    import inspect

    import main

    src = inspect.getsource(main)
    head, guard, tail = src.partition('if __name__ in {"__main__", "__mp_main__"}:')
    assert guard, "the __main__ guard moved — this test needs updating"
    assert "app.on_startup(" not in head
    assert "app.on_startup(sync_manual_paper_lifecycle_setting)" in tail


def test_reimporting_main_after_startup_does_not_raise():
    """The entry script runs as __main__, so anything that later does
    `import main` — a test, a tool, or a module doing it lazily inside a handler
    to dodge an import cycle — re-executes main.py as a SECOND module object,
    after NiceGUI has started. Any module-level `app.on_startup()` raises
    RuntimeError there and 500s every page, so lifecycle registration must live
    inside the __main__ guard.
    """
    import importlib.util
    import pathlib

    from nicegui import app as ng_app
    from nicegui.app.app import State

    main_py = pathlib.Path(__file__).resolve().parents[1] / "main.py"
    prev = ng_app._state
    ng_app._state = State.STARTED  # simulate "NiceGUI has already been started"
    try:
        spec = importlib.util.spec_from_file_location("main_reimport_probe", main_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # must not raise
    finally:
        ng_app._state = prev


def _drawer_items():
    """(label, icon) for every item the drawer actually renders — the NAV_SECTIONS
    entries plus the SYSTEM_RAIL block at the foot."""
    import main
    items = []
    for _caption, entries in main.NAV_SECTIONS:
        for entry in entries:
            # ("group", label, icon, children) | ("page", route, label, icon)
            items.append((entry[1], entry[2]) if entry[0] == "group"
                         else (entry[2], entry[3]))
    return items + [(label, icon) for _p, label, icon in main.SYSTEM_RAIL]


def test_drawer_icons_are_present_and_distinct():
    """The drawer is a 68px icon rail (hover-to-expand) whose collapsed state shows
    ONLY icons (_NAV_CSS fades the labels to opacity:0) — so each drawer item needs
    a non-empty, distinct icon. ``_nav_link``/``_nav_group_link`` render the
    ``icon`` arg; the dot is retired. Scope is the 20 drawer items (the 16
    NAV_SECTIONS entries — the pinned landing block's Desk, Market Dashboard and
    Symbol, plus the 13 workflow ones — + the 4 SYSTEM_RAIL rows at the foot);
    child-page icons
    are not rail affordances (the tab strip renders labels only)."""
    from collections import Counter

    items = _drawer_items()
    # Pinned count: all()/set-length are vacuously true on an empty list, so this
    # is the non-vacuity guard. A legitimate new drawer item should bump it.
    assert len(items) == 21, f"expected 21 drawer items, got {len(items)}: {items}"
    assert not [l for l, i in items if not i], \
        f"drawer items with no icon: {[l for l, i in items if not i]}"
    dupes = {i: [l for l, x in items if x == i]
             for i, n in Counter(i for _l, i in items).items() if n > 1}
    assert not dupes, f"drawer icons collide: {dupes}"
    by_label = dict(items)
    # The two curated changes (design doc 2026-07-15).
    assert by_label["Trend & Sentiment"] == "speed"
    assert by_label["Trade Analyzer"] == "query_stats"


def test_drawer_width_pinned_vs_rail():
    """Pinned = the full menu (Quasar offsets content to match). Unpinned = the
    68px icon rail; the CSS :hover rule widens it WITHOUT changing this number,
    which is exactly why hovering overlays instead of reflowing the page.

    The literals are the point — they are the supplied design's measurements
    (2026-08-16), so a silent drift in either constant should fail here rather
    than only show up as a clipped menu in a browser."""
    import main
    assert main.drawer_width(True) == main.NAV_WIDTH_OPEN == 264
    assert main.drawer_width(False) == main.NAV_WIDTH_RAIL == 68


def test_hamburger_pins_instead_of_toggling_the_drawer():
    """The rail is always visible, so the hamburger's job changed from show/hide
    to pin/unpin — and the pin must PERSIST (it's a preference, not per-page).

    Since 2026-12-04 the PHONE is the exception: while Quasar has the drawer in
    mobile mode the rail is a closed slide-out, and the logo opens it
    (``_open_phone_menu``, the one place that toggles). The browser says which
    with the click. On a wider window the logo still only pins."""
    import inspect
    import main
    src = inspect.getsource(frame.build)
    assert "drawer.toggle" not in src, "hamburger now pins, it does not hide the rail"
    assert "_logo_clicked(drawer, owner, " in src
    clicked = inspect.getsource(frame._logo_clicked)
    assert "owner.on_pin(drawer)" in clicked
    assert "drawer.toggle" not in clicked, "only _open_phone_menu toggles"
    phone, _sep, desktop = clicked.partition("elif owner is not None:")
    assert "mobile is True" in phone and "_open_phone_menu(drawer)" in phone
    assert "owner.on_pin(drawer)" in desktop
    assert "on_pin=_toggle_pin" in inspect.getsource(main._owner_hooks)
    assert "drawer_width(" in src, "the drawer's width comes from the pin state"
    assert 'app_settings.set("nav_pinned"' in inspect.getsource(main._toggle_pin)


def test_toggle_pin_flips_the_width_prop_the_class_and_the_setting(monkeypatch):
    """The BEHAVIOR the rail CSS depends on, not just its source text.

    test_nav_rail_css_widens_the_aside_not_the_content_div pins the CSS's premise
    — that .nav-pinned sits on the SAME element as .nav-drawer (the content div),
    so `.q-drawer:has(> .nav-drawer:not(.nav-pinned))` can opt the pinned drawer
    out of the hover rule. Nothing pinned that _toggle_pin actually puts it there:
    move the class to another element and the rail silently stops responding to
    the pin with a green suite. This closes that gap, and pins the persistence.

    NOTE: Quasar props serialize to STRINGS, so the width compares against
    str(NAV_WIDTH_*), not the int."""
    from nicegui import ui

    import main

    saved = {}
    monkeypatch.setattr(main.app_settings, "get", lambda k: saved.get(k, False))
    monkeypatch.setattr(main.app_settings, "set", saved.__setitem__)

    drawer = ui.element("div").classes("nav-drawer")

    main._toggle_pin(drawer)
    assert saved["nav_pinned"] is True, "the pin must persist — it's a preference"
    assert drawer._props["width"] == str(main.NAV_WIDTH_OPEN)
    # Same element as .nav-drawer — the :has(> .nav-drawer:not(.nav-pinned)) premise.
    assert "nav-pinned" in drawer.classes and "nav-drawer" in drawer.classes

    main._toggle_pin(drawer)
    assert saved["nav_pinned"] is False
    assert drawer._props["width"] == str(main.NAV_WIDTH_RAIL)
    assert "nav-pinned" not in drawer.classes


def test_the_retired_dot_is_gone_for_good():
    """The dot is retired repo-wide — the icon carries active state now. A negative
    source assertion is the cheap global guard against it creeping back."""
    import inspect
    import main
    assert "nav-dot" not in inspect.getsource(main)
    assert "nav-dot" not in inspect.getsource(frame)


def _nav_wrapper_of(badge):
    """The ``relative`` div ``_nav_icon`` mounts the icon + badge into."""
    return badge.parent_slot.parent


def _nav_link_of(badge):
    """The <a> ancestor of a mounted nav badge — wrapper -> row -> link. It is what
    carries .nav-active, which the icon accent is keyed off."""
    return _nav_wrapper_of(badge).parent_slot.parent.parent_slot.parent


def test_nav_link_mounts_a_dot_pair_and_registers_it_per_route():
    """A drawer row shows PRESENCE, not a count (2026-08-16): the number is
    unreadable at 68px and used to sit on top of the icon. Two dots are mounted
    because their POSITION differs by drawer state and one element cannot be
    both — the corner of the icon when collapsed, the right end of the row when
    open. Only the corner one may live inside the ``relative`` wrapper; it is
    position:absolute, so it anchors to the nearest positioned ancestor."""
    from nicegui import ui

    import main
    main._NAV_BADGES.clear()
    main._NAV_BADGES["/trade"] = 3
    main._alert_refs.clear()
    with ui.card():
        main._nav_link("/trade", "Trade Analyzer", "query_stats", "/trade")

    rail_dot, open_dot = main._alert_refs["/trade"]     # registration, per route
    assert "nav-alert-rail" in rail_dot.classes and "absolute" in rail_dot.classes
    assert "nav-alert-open" in open_dot.classes
    assert "ml-auto" in open_dot.classes, \
        "the open dot must be pushed clear of the label, to the row's right edge"
    # Presence is a CLASS, not set_visibility — the state rules in _NAV_CSS would
    # out-specify Tailwind's single-class .hidden.
    for dot in (rail_dot, open_dot):
        assert "nav-alert-on" in dot.classes
    # No number anywhere on the row: the exact count lives on the tab strip.
    assert not [c for c in open_dot.classes if c.isdigit()]

    wrapper = _nav_wrapper_of(rail_dot)                 # re-parenting guard
    assert "relative" in wrapper.classes
    icons = [c for c in wrapper.default_slot.children if isinstance(c, ui.icon)]
    assert [i._props["name"] for i in icons] == ["query_stats"], \
        "the icon is the rail's affordance and shares the corner dot's wrapper"
    assert "nav-active" in _nav_link_of(rail_dot).classes, \
        "the accent is keyed off the LINK (.nav-active .nav-icon) — it needs 3 " \
        "classes to out-specify theme's .nav-drawer .q-icon !important override"


def test_nav_link_dots_stay_off_at_zero_and_icon_idle_when_inactive():
    """The 0/inactive complement — neither dot may carry nav-alert-on, and a
    non-active item must NOT claim active state."""
    from nicegui import ui

    import main
    main._NAV_BADGES.clear()
    main._alert_refs.clear()
    with ui.card():
        main._nav_link("/trade", "Trade Analyzer", "query_stats", "/market")

    rail_dot, open_dot = main._alert_refs["/trade"]
    for dot in (rail_dot, open_dot):
        assert "nav-alert-on" not in dot.classes
    icons = [c for c in _nav_wrapper_of(rail_dot).default_slot.children
             if isinstance(c, ui.icon)]
    assert [i._props["name"] for i in icons] == ["query_stats"]
    assert "nav-active" not in _nav_link_of(rail_dot).classes


def test_set_alert_toggles_both_dots_without_stacking_classes():
    """The watcher repaints every 2 s, so the on/off write must be idempotent —
    an add-only toggle would leave nav-alert-on stuck after the count cleared."""
    from nicegui import ui

    import main
    main._NAV_BADGES.clear()
    main._alert_refs.clear()
    with ui.card():
        main._nav_link("/trade", "Trade Analyzer", "query_stats", "/market")
    dots = main._alert_refs["/trade"]

    main._set_alert(dots, 4)
    assert all("nav-alert-on" in d.classes for d in dots)
    main._set_alert(dots, 4)                     # repaint, same state
    assert all(d.classes.count("nav-alert-on") == 1 for d in dots)
    main._set_alert(dots, 0)
    assert all("nav-alert-on" not in d.classes for d in dots)


def test_nav_group_link_dot_lights_when_any_child_has_alerts():
    """A group row can only say 'something in here' — the per-page numbers are on
    the tab strip. The watcher still sums over the group's paths, so the registered
    shape stays (dots, paths)."""
    from nicegui import ui

    import main
    main._NAV_BADGES.clear()
    main._NAV_BADGES.update({"/": 2, "/options/captured": 5})
    main._group_alert_refs.clear()
    children = [("/", "Scanner", "radar"), ("/options/captured", "Captured", "bookmark")]
    with ui.card():
        main._nav_group_link("Options", "insights", children, "/")

    dots, paths = main._group_alert_refs["Options"]
    assert paths == ["/", "/options/captured"]
    assert all("nav-alert-on" in d.classes for d in dots), "2 + 5 across the paths"

    rail_dot, _open = dots
    wrapper = _nav_wrapper_of(rail_dot)
    assert "relative" in wrapper.classes
    icons = [c for c in wrapper.default_slot.children if isinstance(c, ui.icon)]
    # "Options" is in the 3D navigation set, so its picture replaces the
    # Material name passed in (frame.NAV_ART).
    assert [i._props["name"] for i in icons] == \
        ["img:/static/img/nav/options.png"]


def test_nav_rail_css_widens_the_aside_not_the_content_div():
    """.nav-drawer is NOT the <aside> — NiceGUI puts our classes on Quasar's inner
    .q-drawer__content div, while the inline width='64px' lives on the parent
    <aside class="q-drawer">. So the rail must widen the ASIDE, reached via :has();
    a rule on .nav-drawer targets a CHILD of the width-holder and can never win.
    !important is still required to beat the inline declaration."""
    import main
    css = main._NAV_CSS
    assert ".q-drawer:has(> .nav-drawer:not(.nav-pinned)):hover" in css
    assert ".nav-drawer:not(.nav-pinned):hover {" not in css, \
        "widening .nav-drawer targets the content div, not the aside's width"
    assert f"width: {main.NAV_WIDTH_OPEN}px !important" in css


def test_nav_rail_expands_on_keyboard_focus_too():
    """Labels sit at opacity:0 in the rail, so a keyboard user tabbing through the
    nav would read nothing without :focus-within."""
    import main
    css = main._NAV_CSS
    assert ".q-drawer:has(> .nav-drawer:not(.nav-pinned)):focus-within" in css
    assert ".nav-drawer:focus-within .nav-label" in css


def test_nav_active_icon_accent_outspecifies_the_menu_text_override():
    """theme.build_nav_css emits '.nav-drawer .q-icon{color:<[menu].text>!important}'
    (0,2,0) and _layout injects it AFTER _NAV_CSS, so the accent must be BOTH
    !important and 3 classes — keyed off the parent link's .nav-active. A marker
    class on the icon itself would be (0,2,0): a tie, and ties go to the later
    sheet, which is theme's."""
    import main
    from pages.options.theme import build_nav_css

    css = main._NAV_CSS
    assert ".nav-drawer .nav-active .nav-icon" in css   # 3 classes > theme's 2
    assert "!important" in css.split(".nav-drawer .nav-active .nav-icon")[1][:40]
    # Pin the claim to the REAL competing rule, not a comment about it: if the
    # [menu].text override ever gains a class, our accent must gain one too.
    rival = build_nav_css({"menu": {"header_bg": "", "drawer_bg": "", "hover_bg": "",
                                    "title": "", "text": "#98a1c0"}})
    assert ".nav-drawer .q-icon{color:#98a1c0!important;}" in rival, \
        "the rule our accent must out-specify — 2 classes, injected after _NAV_CSS"


# ── Brand identity: the NeuralStrike header lockup (2026-07-27) ─────────────
def test_brand_mark_src_requires_the_file_to_exist(tmp_path):
    """A configured mark URL is used ONLY when the asset is really on disk, so a
    missing file renders the wordmark alone instead of a broken-image icon."""
    import main

    from pages.options import theme

    # The FILENAME is DERIVED from the configured mark, never written down here.
    # This test is about the mechanism — present → URL, absent → "" — and pinning
    # the name made it fail when the mark moved from .png to .svg, which said
    # nothing at all about whether the mechanism still worked.
    url = theme.BRAND_MARK
    asset = tmp_path / url[len("/static/"):]
    asset.parent.mkdir(parents=True, exist_ok=True)

    # Configured + present → the URL is served.
    asset.write_bytes(b"<svg/>")
    assert main.brand_mark_src(tmp_path) == url
    # Configured + absent → no image (NOT a dangling src).
    asset.unlink()
    assert main.brand_mark_src(tmp_path) == ""


def test_brand_mark_src_rejects_paths_outside_static(monkeypatch, tmp_path):
    """Only /static/ URLs map to disk; anything else degrades to no image."""
    import main
    from pages.options import theme

    for bad in ("", "   ", "https://example.com/logo.png", "../../etc/passwd"):
        monkeypatch.setattr(theme, "BRAND_MARK", bad)
        assert main.brand_mark_src(tmp_path) == "", bad


def test_brand_lockup_html_renders_both_wordmark_halves(monkeypatch, tmp_path):
    """The lockup carries the two gradient halves as separate spans (each needs
    its own background-clip:text gradient) and escapes the configured name."""
    import main
    from pages.options import theme

    monkeypatch.setattr(theme, "BRAND_MARK", "")          # no image this time
    monkeypatch.setattr(theme, "BRAND_NAME_A", "Neural")
    monkeypatch.setattr(theme, "BRAND_NAME_B", "Strike")
    out = main.brand_lockup_html(tmp_path)
    assert '<span class="a">Neural</span>' in out
    assert '<span class="b">Strike</span>' in out
    assert "brand-word" in out
    assert "<img" not in out                               # no mark configured

    # A name from config is HTML-escaped, never injected raw.
    monkeypatch.setattr(theme, "BRAND_NAME_A", "<script>x</script>")
    assert "<script>" not in main.brand_lockup_html(tmp_path)


def test_brand_lockup_includes_the_mark_when_present(tmp_path):
    """With the asset on disk the lockup leads with the logo image."""
    import main

    from pages.options import theme

    url = theme.BRAND_MARK                       # derived, never pinned
    asset = tmp_path / url[len("/static/"):]
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_bytes(b"<svg/>")

    out = main.brand_lockup_html(tmp_path)
    assert 'class="brand-mark"' in out
    assert f'src="{url}"' in out


def test_brand_lockup_can_omit_the_mark(tmp_path):
    """_layout renders the wordmark only, because the logo became the menu's pin
    control and has to be a real element with a handler — it cannot live inside an
    inert HTML string."""
    import main

    from pages.options import theme

    url = theme.BRAND_MARK                       # derived, never pinned
    asset = tmp_path / url[len("/static/"):]
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_bytes(b"<svg/>")

    out = main.brand_lockup_html(tmp_path, mark=False)
    assert "<img" not in out
    assert "brand-word" in out, "the wordmark must still be there"


def test_the_logo_is_the_menu_control_and_the_hamburger_is_gone():
    """The logo replaced the hamburger (2026-08-16). A button, not a clickable
    div, so keyboard focus and activation come for free."""
    import inspect
    import main
    src = inspect.getsource(frame.build)
    assert "brand-mark-btn" in src
    assert '"click", _toggle_pin' in src
    assert 'brand_lockup_html(mark=False)' in src
    # In the APP the hamburger survives ONLY as the no-logo fallback, so the icon
    # may appear at most once in the owner's branch and must sit in its else.
    # (The website's branch, before ``elif _mark:``, has a phone-only menu
    # button of its own, since its logo is a link home.)
    owner_branch = src.split("elif _mark:", 1)[1]
    assert owner_branch.count('icon="menu"') == 1
    before, after = owner_branch.split('icon="menu"', 1)
    assert "else:" in before, \
        "the hamburger must be the fallback, not the primary control"


def test_a_missing_logo_still_leaves_a_way_to_pin_the_menu(monkeypatch):
    """brand_mark_src returns "" for a missing asset — a real path, not a
    defensive flourish — and without a fallback that would remove the ONLY
    control for the nav rail."""
    import inspect
    import main
    src = inspect.getsource(frame.build)
    # Both branches wire the same handler, carrying the same browser answer.
    assert src.count('"click", _toggle_pin, js_handler=_MOBILE_JS') >= 2


def test_header_padding_and_logo_size_keep_the_bar_at_its_measured_height():
    """The bar measured 60px = 16px padding x2 + 28px content, so the PADDING was
    what capped the logo. 8 + 44 + 8 is the same 60px with a 44px mark. Pinning
    the arithmetic here because the two numbers live in different files and
    drifting them silently either shrinks the logo or grows the bar."""
    import main
    from pages.options import theme

    assert ".q-header { padding-top: 8px; padding-bottom: 8px; }" in main._NAV_CSS
    assert "width: 44px; height: 44px" in theme.BRAND_CSS
    assert 8 + 44 + 8 == 60


def test_the_wordmark_tracking_comes_from_config_not_a_literal():
    """The lockup's letter-spacing is a [brand] key, like every other property
    of it. It was the ONE value hardcoded in build_brand_css, at .01em -- which
    is why the app's wordmark sat tight while the public site's ran wide, on the
    one axis nobody could reach without editing the function.

    ⚠ Asserting `BRAND_CSS contains ".14em"` would prove nothing: that is also
    the built-in default, so the test passes whether or not the config is read.
    This drives build_brand_css with a value the defaults do not contain.
    """
    from pages.options import theme

    css = theme.build_brand_css({**theme.THEME,
                                 "brand": {**theme.THEME["brand"], "tracking": "0.42em"}})
    assert "letter-spacing: 0.42em;" in css, "build_brand_css ignores [brand].tracking"


def test_the_wordmark_tracking_degrades_to_the_default():
    """A missing or blank key must not emit `letter-spacing: ;`, which would
    make the whole rule invalid and silently drop the uppercase transform's
    companion."""
    from pages.options import theme

    default = theme._DEFAULTS["brand"]["tracking"]
    for bad in ({}, {"tracking": ""}, {"tracking": "   "}):
        brand = {**theme.THEME["brand"], **bad}
        if not bad:
            brand.pop("tracking", None)
        css = theme.build_brand_css({**theme.THEME, "brand": brand})
        assert f"letter-spacing: {default};" in css, bad


def test_an_uppercase_wordmark_is_actually_tracked():
    """Capitals are drawn to sit inside lowercase words; set solid they read as
    cramped. Any value at or near zero undoes the text-transform above it."""
    from pages.options import theme

    assert "text-transform: uppercase;" in theme.BRAND_CSS
    import re
    m = re.search(r"letter-spacing: ([0-9.]+)em;", theme.BRAND_CSS)
    assert m, "the wordmark's tracking is not an em value"
    assert float(m.group(1)) >= 0.05, (
        f"tracking is {m.group(1)}em -- an uppercase wordmark needs the air")


def _contrast(a, b):
    """WCAG contrast ratio between two #rrggbb colours."""
    def lum(c):
        ch = []
        for i in (1, 3, 5):
            v = int(c[i:i + 2], 16) / 255
            ch.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    l1, l2 = sorted((lum(a), lum(b)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def test_the_favicon_ink_is_legible_on_every_route_colour():
    """THE PROPERTY, not the formula.

    ``_favicon_ink`` picks light or dark ink by a cheap luminance approximation.
    What matters is not that the approximation is any particular one, but that
    the ink it lands on is actually READABLE on that ground -- the palette spans
    Desk gold #f5c542 to Stop-All dark red #b71c1c, and it gains a colour every
    time a route does, at which point nobody re-checks the other twenty-nine.

    3:1 is the WCAG threshold for graphics and interface components, which is
    what a favicon is. Asserting the ratio rather than the branch means a future
    colour that defeats the approximation fails HERE, not in a tab.
    """
    import main

    worst = min(((_contrast(main._favicon_ink(c), c), r, c)
                 for r, c in main._TAB_COLOR.items()), key=lambda x: x[0])
    ratio, route, color = worst
    assert ratio >= 3.0, (
        f"{route} ({color}) gets ink {main._favicon_ink(color)} at only "
        f"{ratio:.2f}:1 -- the mark will not read in the tab")


def test_the_favicon_draws_the_mark_and_keeps_the_route_colour():
    """Both halves of the design at once.

    The COLOUR is the ground, because it exists so a dozen open tabs are tellable
    apart at 16px and only a full-bleed field does that. The MARK rides on top, so
    every tab is recognisably NeuralStrike. Losing either one silently defeats
    the other's purpose.
    """
    import main

    uri = main._favicon_uri("#42a5f5")
    assert "%2342a5f5" in uri or "#42a5f5" in uri, "the route colour is gone"
    # The SMALL optical variant -- the same drawing the public site's favicon
    # uses. URL-encoded in the data URI, so match on the encoded form.
    from urllib.parse import quote
    for path_d in ("M22 12 L32 23.5 L42 12", "M22 52 L32 41 L42 52"):
        assert quote(path_d) in uri, f"the favicon does not draw {path_d!r}"


def test_the_app_and_site_favicons_are_the_same_drawing():
    """The app generates its favicon per route; the public site ships a file.
    Different mechanisms, one mark -- or the tab icon changes meaning when you
    cross from the marketing site to the app."""
    import pathlib
    from urllib.parse import quote

    import main

    site = (pathlib.Path(main._REPO_ROOT) / "deploy/site/assets/favicon.svg"
            ).read_text(encoding="utf-8")
    uri = main._favicon_uri("#42a5f5")
    for path_d in ("M22 12 L32 23.5 L42 12", "M22 52 L32 41 L42 52"):
        assert path_d in site, f"the site favicon lost {path_d!r}"
        assert quote(path_d) in uri, f"the app favicon lost {path_d!r}"


def test_favicon_ink_degrades_on_a_malformed_colour():
    """Chrome must never break a page render. An unparseable colour takes the
    light ink, which suits the mostly mid-to-dark palette."""
    import main

    for bad in ("", "nope", "#ff", "rgb(1,2,3)", None):
        assert main._favicon_ink(bad if isinstance(bad, str) else "") == "#f2f4fb"


def test_every_page_is_registered_through_the_favicon_wrapper():
    """EVERY route goes through ``main._page``, never ``ui.page`` directly.

    ⚠ This is the fix for a real bug, not tidiness. The tab icon used to be
    injected with ``ui.add_head_html``, which emits a SECOND ``<link rel=icon>``
    AFTER NiceGUI's own -- and the browser kept NiceGUI's, so every tab showed
    the framework's logo while the header showed the brand. Passing
    ``favicon=`` to ``@ui.page`` REPLACES that link instead of competing with
    it; verified against a live server, which emits exactly one icon link and no
    ``favicon.ico``.

    A route registered with a bare ``@ui.page`` would silently opt out and get
    NiceGUI's logo back, on that page only -- which is how this would return.
    """
    import pathlib
    import re

    import main

    src = pathlib.Path(main.__file__).read_text(encoding="utf-8")
    # Strip comments and docstrings' prose mentions: only real decorators count.
    bare = re.findall(r"^@ui\.page\(", src, re.M)
    assert not bare, (
        f"{len(bare)} page(s) bypass main._page and will show NiceGUI's favicon")
    assert re.findall(r"^@_page\(", src, re.M), "no pages registered at all"


def test_the_wrapper_gives_every_route_a_favicon_that_draws_the_mark():
    """Including the four routes with no colour of their own, which inherit the
    Market Scanner's blue rather than falling back to no icon."""
    import pathlib
    import re
    from urllib.parse import quote

    import main

    src = pathlib.Path(main.__file__).read_text(encoding="utf-8")
    routes = re.findall(r'^@_page\("([^"]+)"\)', src, re.M)
    assert len(routes) >= 30, f"only found {len(routes)} routes"
    for route in routes:
        uri = main._favicon_uri(main._TAB_COLOR.get(route, "#42a5f5"))
        assert uri.startswith("data:image/svg+xml,"), route
        assert quote("M22 12 L32 23.5 L42 12") in uri, f"{route} has no mark"


def test_the_app_answers_favicon_ico_with_its_own_mark():
    """A BROWSER ASKS FOR /favicon.ico WHETHER OR NOT THE PAGE MENTIONS IT.

    Every page declares its own coloured SVG through ``_page``, and that is
    enough for Chrome, Firefox and Edge. ⚠ Safari does not support SVG favicons
    at all and falls back to ``/favicon.ico`` -- a path
    ``auth_middleware.OPEN_PATHS`` deliberately leaves open, and which NiceGUI
    answers with ITS OWN logo unless ``ui.run`` is handed a real FILE
    (``nicegui.favicon.create_favicon_route`` registers the route only when
    ``is_file``). Measured on prod before this landed: the bytes served there
    were byte-identical to ``nicegui/static/favicon.ico``.
    """
    import pathlib as _pl
    import re

    import main

    ico = _pl.Path(main._STATIC_DIR) / "img" / "favicon.ico"
    assert ico.is_file(), "the app has no favicon.ico to answer that request with"

    # It must be OURS, not the framework's.
    import nicegui
    theirs = _pl.Path(nicegui.__file__).parent / "static" / "favicon.ico"
    if theirs.is_file():
        assert ico.read_bytes() != theirs.read_bytes(), (
            "the app's favicon.ico IS NiceGUI's default")

    # And ui.run has to actually be handed it -- a file nobody passes is inert.
    # Sliced rather than regexed: the pattern needed an escaped newline, and
    # shell quoting mangled that into a real one three times while this file was
    # being written. Indexing needs no escapes.
    src = _pl.Path(main.__file__).read_text(encoding="utf-8")
    start = src.rindex("ui.run(")
    call = src[start:src.index(")", src.index("show=False", start))]
    assert "favicon=" in call, (
        "ui.run does not pass favicon=, so NiceGUI still owns /favicon.ico")


def test_the_app_ico_is_multi_size_and_draws_the_mark():
    """The point of the format is that the browser picks a size rather than
    scaling one bitmap."""
    import pathlib as _pl

    from PIL import Image

    import main

    ico = _pl.Path(main._STATIC_DIR) / "img" / "favicon.ico"
    with Image.open(ico) as im:
        sizes = {tuple(s) for s in im.info.get("sizes", ())}
    for want in ((16, 16), (32, 32)):
        assert want in sizes, f"favicon.ico has no {want[0]}px entry; has {sorted(sizes)}"

    # The accent pixel proves it is the app's palette, not the site's blurple.
    with Image.open(ico) as im:
        im.size = (48, 48)
        im.load()
        rgb = im.convert("RGB")
    px = {rgb.getpixel((x, 24)) for x in range(14, 34)}
    assert any(abs(r - 107) < 40 and abs(g - 134) < 40 and abs(b - 255) < 40
               for r, g, b in px), "the rule is not the app accent #6b86ff"


def test_brand_assets_are_shipped():
    """The header renders a real file, not a hopeful URL — so it must be in the
    repo. Whatever ``[brand].mark`` names has to be ON DISK: ``brand_mark_src``
    degrades a missing asset to no image at all, so the header would quietly
    lose its logo and nothing anywhere would fail."""
    import main
    from pages.options import theme

    url = theme.BRAND_MARK
    assert url.startswith("/static/"), url
    assert (main._STATIC_DIR / url[len("/static/"):]).is_file(), (
        f"[brand].mark points at {url}, which is not in the repo")

    # The retired artwork is deliberately KEPT, unreferenced. It is the revert
    # path for the 2026-09-07 rebrand — one line in config/theme.toml — and
    # deleting it would turn that edit into a redraw.
    assert (main._STATIC_DIR / "img" / "neuralstrike-mark.png").is_file()
    assert (main._STATIC_DIR / "img" / "neuralstrike-logo.jpg").is_file()


def test_voice_clips_are_served_from_the_directory_voice_writes_to():
    """``voice.clip_url`` hands the browser a URL nothing else validates.

    Three things have to line up or every Desk clip 404s in silence: the mount
    has to exist, its URL has to be the prefix ``clip_url`` builds, and the
    directory it serves has to be the one ``voice.ensure`` writes into. The
    mkdir is eager (not ``is_dir()``-guarded like /static) because this
    directory is BUILT at runtime — on a fresh clone the guard would skip the
    mount and clips would 404 until a restart.
    """
    from nicegui import app

    import main
    import voice

    assert main._VOICE_DIR.resolve() == voice.CACHE_DIR.resolve()
    assert main._VOICE_DIR.is_dir()
    routes = {getattr(r, "path", "") for r in app.routes}
    assert f"{voice.URL_PREFIX}/{{path:path}}" in routes


def test_app_name_comes_from_brand_config():
    """Browser titles + the breadcrumb fallback derive from [brand], so renaming
    the app is a config edit, not a code hunt."""
    import inspect

    import main
    from pages.options import theme

    assert theme.BRAND_NAME == "NeuralStrike"
    assert main.breadcrumb_trail("/no/such/route") == ["NeuralStrike"]
    src = inspect.getsource(main) + inspect.getsource(frame)
    assert "Schwab Trading" not in src, "stale app name left in main.py or frame.py"


def test_dev_lockup_carries_a_dev_chip(monkeypatch, tmp_path):
    """Two identical-looking tabs writing to different paper books is a mistake
    waiting to happen — dev's header says DEV.

    ⚠ ``IS_DEV`` is patched on ``shell``, not on ``main``. It is a BY-VALUE
    export, so the name that decides anything is the one in the module that
    read it — and the lockup moved to ``shell`` on 2026-09-09. Patching ``main``
    now sets an attribute nothing consults; this test caught the move, and its
    prod partner below would NOT have (under pytest the real flag is already
    False, so that one would have gone on passing while asserting nothing)."""
    import shell
    from pages.options import theme

    monkeypatch.setattr(theme, "BRAND_MARK", "")
    monkeypatch.setattr(shell, "IS_DEV", True)
    assert ">DEV<" in shell.brand_lockup_html(tmp_path)


def test_prod_lockup_has_no_dev_chip(monkeypatch, tmp_path):
    """Non-vacuity partner: the chip is conditional, not always painted.
    (Cannot fail if the chip is deleted — see the dev test above.)"""
    import shell
    from pages.options import theme

    monkeypatch.setattr(theme, "BRAND_MARK", "")
    monkeypatch.setattr(shell, "IS_DEV", False)
    assert "DEV" not in shell.brand_lockup_html(tmp_path)


def test_window_title_is_prefixed_in_dev(monkeypatch):
    """The browser tab title (and so the taskbar entry) names the environment."""
    import main
    from pages.options import theme

    monkeypatch.setattr(frame, "IS_DEV", True)
    assert main.window_title() == f"DEV · {theme.BRAND_NAME}"


def test_window_title_is_unchanged_in_prod(monkeypatch):
    """Non-vacuity partner: prod's title is EXACTLY the brand name, unprefixed."""
    import main
    from pages.options import theme

    monkeypatch.setattr(frame, "IS_DEV", False)
    assert main.window_title() == theme.BRAND_NAME


def test_ui_run_takes_its_title_from_window_title():
    """The chip is worthless if ui.run() still hard-codes the brand name."""
    import inspect

    import main

    src = inspect.getsource(main)
    assert "title=window_title()" in src


def test_brand_css_clips_gradients_to_the_wordmark_text():
    """Each half needs -webkit-background-clip:text FIRST (Chromium still wants
    the prefix) plus a transparent fill, else the gradient paints a block."""
    from pages.options.theme import build_brand_css

    css = build_brand_css({"brand": {"font_family": "Montserrat", "font_weight": "800",
                                     "a_from": "#C9A356", "a_to": "#FBEAA0",
                                     "b_from": "#2C6FB4", "b_to": "#35A3F5"}})
    assert "-webkit-background-clip: text" in css
    assert "-webkit-text-fill-color: transparent" in css
    assert "#C9A356" in css and "#35A3F5" in css
    assert "'Montserrat'" in css
    # A blank family must not emit a stray leading comma in the font stack.
    bare = build_brand_css({"brand": {"font_family": "", "font_weight": "800",
                                      "a_from": "#1", "a_to": "#2",
                                      "b_from": "#3", "b_to": "#4"}})
    assert "font-family: 'Segoe UI'" in bare


def test_strategy_tools_group_pairs_calculator_with_simulator():
    """Calculator + Simulator are the app's two modelling tools — they share the leg
    editor, the strategy templates, the page-state snapshot and a Copy-to-each-other
    button, so they live under ONE rail item with two tabs instead of straddling two
    nav levels (Calculator was a standalone rail page, Simulator an Options tab).
    Expected Move joined them as the third tab on 2026-10-24: it shares their
    position, and keeps its route so every hand-off still lands."""
    import main
    assert main.STRATEGY_TOOLS_CHILDREN == [
        ("/options/calculator", "Calculator", "calculate"),
        ("/options/simulator", "Simulator", "science"),
        ("/options/expected-move", "Expected Move", "candlestick_chart"),
    ]
    # It is a GROUP, so both pages get the tab strip (rail pages get none).
    for route, _l, _i in main.STRATEGY_TOOLS_CHILDREN:
        assert main._group_children(route) == main.STRATEGY_TOOLS_CHILDREN, route
    # ...and the breadcrumb reads "Strategy › Strategy Tools › <page>".
    assert main.breadcrumb_trail("/options/simulator") == [
        "Strategy", "Strategy Tools", "Simulator"]
    assert main.breadcrumb_trail("/options/expected-move") == [
        "Strategy", "Strategy Tools", "Expected Move"]


def test_strategy_tools_moved_out_of_their_old_homes():
    """Neither page may remain in its previous list, or it would render twice."""
    import main
    assert not [r for r, _l, _i in main.OPTIONS_CHILDREN if r == "/options/simulator"]
    assert not [r for r, _l, _i in main.OPTIONS_RAIL if r == "/options/calculator"]
    assert not [r for r, _l, _i in main.OPTIONS_CHILDREN
                if r == "/options/expected-move"]
    # The Options strip keeps its find -> analyze -> track -> repair workflow.
    assert [r for r, _l, _i in main.OPTIONS_CHILDREN] == [
        "/options/scanner", "/options/income", "/options/captured",
        "/options/paper", "/options/portfolio", "/options/shares", "/options/rescue"]
    # The rail keeps the standalone market-wide pages (Flow Alerts joined
    # 2026-08-09, Opening Scalp 2026-10-18). Market News joined on 2026-09-26
    # and left on 2026-11-13, when it became a tab group (Headlines | X Feed).
    # Net Premium & Flow joined on 2026-12-05, under Dealer Positioning.
    assert [r for r, _l, _i in main.OPTIONS_RAIL] == [
        "/options/gamma", "/options/net-premium-flow", "/options/matrix",
        "/options/flow", "/options/scalp"]


def test_strategy_tools_group_is_reachable_from_the_drawer():
    """A group only renders if _NAV_GROUPS carries it (that list drives
    _group_children + breadcrumb_parts) AND the drawer actually builds it — a
    group present in the data but never rendered is unreachable.

    Until 2026-08-16 this counted ``_nav_group_link(`` calls in ``_layout``'s
    source, which worked only while every group had its own hand-written call.
    The drawer now LOOPS over NAV_SECTIONS, so reachability is a property of that
    data instead: a group in _NAV_GROUPS but absent from NAV_SECTIONS is exactly
    the unreachable case the old count was standing in for."""
    import main
    assert any(label == "Strategy Tools" for label, _i, _c in main._NAV_GROUPS)
    placed = {e[1] for _c, entries in main.NAV_SECTIONS
              for e in entries if e[0] == "group"}
    missing = [label for label, _i, _c in main._NAV_GROUPS if label not in placed]
    assert not missing, f"groups never rendered in the drawer: {missing}"


def test_nav_sections_partition_the_rail_with_nothing_lost_or_doubled():
    """The regrouping's load-bearing guard.

    Moving ten items into three captioned lists is exactly the kind of edit that
    silently DROPS one (it renders nowhere and the page becomes reachable only by
    typing its URL) or DOUBLES one (it renders in two sections). Neither shows up
    in any other test, so assert the partition directly: NAV_SECTIONS covers every
    group and every standalone rail page, each exactly once."""
    import main

    groups = [e[1] for _c, entries in main.NAV_SECTIONS
              for e in entries if e[0] == "group"]
    pages = [e[1] for _c, entries in main.NAV_SECTIONS
             for e in entries if e[0] == "page"]

    assert sorted(groups) == sorted(l for l, _i, _c in main._NAV_GROUPS)
    assert sorted(pages) == sorted(
        p for p, _l, _i in main.OPTIONS_RAIL + main.FLAT_NAV)
    # ...each exactly once (sorted-equality above already implies it, but this
    # names the failure when it happens).
    assert len(set(groups)) == len(groups), f"a group is placed twice: {groups}"
    assert len(set(pages)) == len(pages), f"a page is placed twice: {pages}"
    # SYSTEM_RAIL is the footer block and must NOT also appear in a section.
    assert not [p for p, _l, _i in main.SYSTEM_RAIL if p in pages]


def test_strategy_finder_is_a_rail_row_between_options_and_trade_analyzer():
    """Strategy Finder moved OUT of the Options tab strip onto the main menu
    (2026-09-13), under the Options group and above Trade Analyzer. Opening
    Scalp took the row directly under Options on 2026-10-18 (the operator's
    call), so Strategy Finder now sits one row below it.

    Both halves are needed: present in the rail AND absent from the strip, or the
    page renders in two places and highlights neither."""
    import main
    caption, entries = next(s for s in main.NAV_SECTIONS if s[0] == "STRATEGY")
    names = [e[1] if e[0] == "group" else e[2] for e in entries]
    assert names == ["Strategy Tools", "Options", "Opening Scalp",
                     "Strategy Finder", "Trade Analyzer"]
    assert entries[2] == main._sec_page("/options/scalp")
    assert entries[3] == main._sec_page("/options/swing")
    assert not [r for r, _l, _i in main.OPTIONS_CHILDREN if r == "/options/swing"]


def test_nav_section_captions_and_their_derived_counts():
    """The captions are the design's three, in its order, and each count is
    DERIVED from the section's length rather than written down — a literal would
    go stale the first time a page moved.

    The leading ``None`` caption is the pinned landing block (Desk + its Live
    Mirror), which renders no header at all — see
    ``test_the_landing_block_is_pinned_above_every_caption``.
    """
    import inspect
    import main
    assert [c for c, _e in main.NAV_SECTIONS] == [
        None, "MARKETS", "STRATEGY", "ACCOUNT", "HELP"]
    assert [len(e) for _c, e in main.NAV_SECTIONS] == [3, 6, 5, 2, 1]
    # The renderer takes the count as an argument; the drawer passes len(entries).
    src = inspect.getsource(frame.build)
    assert "_nav_section_header(caption, len(entries), first=(_i == 0))" in src


def test_the_landing_block_is_pinned_above_every_caption():
    """The home page sits above the captions — the rail's mirror of the
    bottom-pinned SYSTEM_RAIL block — and renders no section header.

    Pinned because three separate things have to agree for this to look right and
    none of the others would fail on its own: the block must be first, its caption
    must be None (an empty string would render a blank 26px header box), and the
    drawer must skip the header rather than call it with None (which would raise
    on ``caption.title()``).
    """
    import inspect
    import main
    caption, entries = main.NAV_SECTIONS[0]
    assert caption is None, "the landing block must carry NO caption"
    assert entries == [main._sec_page("/desk"), main._sec_page("/market"),
                       main._sec_page("/symbol")]
    src = inspect.getsource(frame.build)
    assert "if caption is not None:" in src, (
        "the drawer must SKIP the header for a caption-less block")


def test_desk_breadcrumb_is_just_its_own_name():
    """No section sits above the landing page, so its trail is a bare leaf rather
    than an empty leading crumb plus a stray separator."""
    import main
    assert main.breadcrumb_trail("/desk") == ["Desk"]


def test_desk_is_a_rail_page_with_no_tab_strip():
    import main
    assert main._group_children("/desk") is None


def test_only_the_first_section_header_skips_the_separating_gap():
    """The gap is what groups the rail — with 2px between rows, a 26px caption box
    alone did not read as a break and STRATEGY looked like an eleventh item. It
    must NOT be applied above the first caption, where it would just push the whole
    menu down."""
    from nicegui import ui

    import main
    with ui.card():
        first = ui.element("div")
        with first:
            main._nav_section_header("MARKETS", 4, first=True)
        later = ui.element("div")
        with later:
            main._nav_section_header("STRATEGY", 4)

    assert "mt-4" not in first.default_slot.children[0].classes
    assert "mt-4" in later.default_slot.children[0].classes


def test_sec_helpers_refuse_an_unknown_group_or_route():
    """NAV_SECTIONS references items by name, so a typo must fail at IMPORT rather
    than quietly leave a page out of the menu."""
    import pytest

    import main
    with pytest.raises(KeyError):
        main._sec_group("No Such Group")
    with pytest.raises(KeyError):
        main._sec_page("/no/such/route")


def test_stop_all_services_is_a_danger_button_and_never_sits_last():
    """The one irreversible item in the rail must not look like — or sit among —
    the navigation rows it neighbours.

    Its POSITION reasoning inverted on 2026-09-06. It used to sit last so nothing
    could be overshot INTO it; the app is now used from a phone, where the bottom
    edge is the easiest thing to hit, so the last slot is the worst place for it.
    Sign out took that slot: overshooting the stop now costs a re-login, not a
    trading day.
    """
    import inspect
    import main
    assert main.SYSTEM_DANGER_ROUTE == "/terminate"
    assert main.SYSTEM_RAIL[-1][0] != main.SYSTEM_DANGER_ROUTE, (
        "the destructive item must not own the phone's easiest tap target")
    # Settings must come BEFORE it: aiming for Settings and overshooting should
    # not land on "stop the whole stack".
    assert [p for p, _l, _i in main.SYSTEM_RAIL] == [
        "/status", "/settings", "/terminate", "/logout"]
    src = inspect.getsource(frame.build)
    assert "_nav_danger_link(" in src, "the danger route gets its own renderer"
    # It claims no active state (a navy active wash under a rose outline reads as
    # a rendering bug) and carries no dot.
    danger = inspect.getsource(main._nav_danger_link)
    assert "nav-active" not in danger and "_alert_dot" not in danger


def test_the_rail_order_comment_states_the_reasoning_that_now_applies():
    """The comment above ``SYSTEM_DANGER_ROUTE`` argues for a POSITION, and the
    argument inverted when Sign out took the last slot. A comment left asserting
    the superseded rationale is worse than none: it is the only place the reader
    is told why the order is what it is, and it would now be telling them the
    opposite of the truth.
    """
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "frame.py").read_text(encoding="utf-8")
    assert "never sits mid-list where Settings is aimed for" not in src, (
        "the old last-slot rationale survived the reorder")
    # Scoped to the block that actually argues the position: a match anywhere in
    # a 2,300-line file would prove nothing about THIS comment.
    head, _sep, _rest = src.partition("SYSTEM_DANGER_ROUTE = ")
    block = head[head.rindex("\n\n"):]
    assert "overshoot" in block.lower(), (
        "the comment above SYSTEM_DANGER_ROUTE no longer says why the "
        f"destructive item sits where it does:\n{block}")


def test_sign_out_is_the_rails_last_item_and_reuses_the_one_logout_route():
    """Sign out is a rail row, and it points at the route that already exists.

    ``/logout`` was URL-only until 2026-09-06 — it worked and nothing on screen
    offered it. The row is deliberately the LAST item: on a phone the bottom edge
    is the easiest target, so the harmless control belongs there and the
    destructive one above it.

    The target is read from ``login_page.LOGOUT_ROUTE`` rather than restated, so
    a second logout path cannot appear by a literal drifting out of step with the
    ``@app.get`` that clears the cookies.
    """
    import main
    import login_page
    route, label, icon = main.SYSTEM_RAIL[-1]
    assert route == login_page.LOGOUT_ROUTE == "/logout"
    assert label == "Sign out"
    assert icon, "the collapsed 68px rail shows the icon and nothing else"


def test_sign_out_cannot_claim_the_active_wash():
    """A rail row that leaves the app must never highlight as "you are here".

    ``_nav_link`` washes on ``path == active`` and ``active`` is always the route
    of the shell page being rendered — so the guarantee is that ``/logout``
    renders no shell page at all. It is a raw ``@app.get`` returning a 303, which
    is what makes it un-highlightable by construction rather than by accident.
    """
    import main  # noqa: F401  -- importing registers the @ui.page routes

    assert "/logout" not in set(Client.page_routes.values()), (
        "/logout became a shell page — it would now claim the active wash, and "
        "the cookie-clearing redirect would stop being what the row does")


def test_sign_out_row_renders_no_alert_dot_and_navigates_in_place():
    """Nothing counts toward signing out, and the row is an ordinary in-place
    link — not a new tab. ``EXTERNAL_RAIL_ROUTES`` and ``_nav_link(new_tab=)``
    were deleted with the Live Mirror on 2026-09-02; this must not revive them."""
    import inspect

    from nicegui import ui

    import main
    assert not hasattr(main, "EXTERNAL_RAIL_ROUTES")
    assert "new_tab" not in inspect.signature(main._nav_link).parameters

    main._NAV_BADGES.clear()
    main._alert_refs.clear()
    with ui.card():
        holder = ui.element("div")
        with holder:
            main._nav_link("/logout", "Sign out", "logout", "/status")
    link = holder.default_slot.children[0]
    assert "nav-active" not in link.classes
    assert main._NAV_BADGES.get("/logout", 0) == 0


def test_stop_all_services_lines_up_with_every_other_drawer_row():
    """It is a nav row in LAYOUT and a danger button only in COLOUR. A footer whose
    three rows start at three different x-positions reads as broken rather than as
    emphasis, so the icon and label must sit on the shared columns: the same px-3
    link padding, the same 24px icon box, the same gap-3."""
    from nicegui import ui

    import main
    main._NAV_BADGES.clear()
    main._alert_refs.clear()
    with ui.card():
        plain = ui.element("div")
        with plain:
            main._nav_link("/settings", "Settings", "settings", "/")
        danger = ui.element("div")
        with danger:
            main._nav_danger_link("/terminate", "Stop All Services", "power")

    plain_link = plain.default_slot.children[0]
    danger_link = danger.default_slot.children[0]
    for cls in ("py-1", "rounded-[10px]", "items-center"):
        assert cls in plain_link.classes and cls in danger_link.classes, cls
    # box-sizing is border-box, so the 1px outline eats into the padding box —
    # 11 + 1 lands the glyph on the same column as the plain rows' 12.
    assert "px-3" in plain_link.classes
    assert "px-[11px]" in danger_link.classes
    # Centring is what threw the alignment off; it must not come back.
    assert "justify-center" not in danger_link.classes

    def _icon_box(link):
        row = link.default_slot.children[-1]
        return row.default_slot.children[0]

    assert "gap-3" in plain_link.default_slot.children[-1].classes
    assert "gap-3" in danger_link.default_slot.children[-1].classes
    # Same 24px box, so the two glyphs land on the same column...
    for cls in ("w-6", "h-6", "flex-none"):
        assert cls in _icon_box(plain_link).classes and cls in _icon_box(danger_link).classes

    # ...and the same glyph SIZE, or a smaller one centres inside that box 1px
    # off, which at this scale reads as a misalignment rather than a weight.
    def _glyph(box):
        return [c for c in box.default_slot.children if isinstance(c, ui.icon)][0]

    assert "text-[20px]" in _glyph(_icon_box(plain_link)).classes
    assert "text-[20px]" in _glyph(_icon_box(danger_link)).classes


def _mount_breadcrumb(active="/options/gamma"):
    """Build just the breadcrumb row the way ``_layout`` does, and return the
    (leaf-label, leaf-caret, last-trail-crumb) triple it registers."""
    from nicegui import ui

    import main
    trail = main.breadcrumb_trail(active)
    last = None
    with ui.card():
        for i, crumb in enumerate(trail):
            last = ui.label(crumb).classes(
                main._CRUMB_LEAF if i == len(trail) - 1 else main._CRUMB_CONTEXT)
        caret = ui.icon("chevron_right")
        leaf = ui.label("").classes(main._CRUMB_LEAF)
        caret.set_visibility(False)
        leaf.set_visibility(False)
    main._breadcrumb_leaf.clear()
    main._breadcrumb_leaf.update({"caret": caret, "label": leaf, "parent": last})
    return leaf, caret, last


def test_breadcrumb_leaf_shows_the_active_view_and_demotes_the_page_crumb():
    """A page's subtabs are a real level of the hierarchy: Dealer Positioning read
    identically in the header whether you were on Gamma or on Net Prem."""
    import main
    leaf, caret, page_crumb = _mount_breadcrumb("/options/gamma")
    # .classes is a LIST of individual names, so compare the distinguishing class
    # of each style rather than the joined token string.
    leaf_colour = "text-[#e6ecf9]"
    context_colour = "text-[#5d6a88]"
    assert leaf_colour in main._CRUMB_LEAF and context_colour in main._CRUMB_CONTEXT

    assert not leaf.visible and not caret.visible, "no leaf until a page sets one"
    assert leaf_colour in page_crumb.classes

    main.set_breadcrumb_leaf("Gamma")
    assert leaf.text == "Gamma" and leaf.visible and caret.visible
    # The page name is now context, not the thing you are looking at.
    assert context_colour in page_crumb.classes
    assert leaf_colour not in page_crumb.classes
    assert "font-semibold" not in page_crumb.classes

    # ...and clearing it hands the emphasis back, without stacking either class.
    main.set_breadcrumb_leaf("")
    assert not leaf.visible and not caret.visible
    assert leaf_colour in page_crumb.classes
    assert context_colour not in page_crumb.classes
    assert page_crumb.classes.count("font-semibold") == 1


def test_set_breadcrumb_leaf_is_a_no_op_without_a_header():
    """Pages call it unconditionally — standalone renders and tests have no
    header mounted, and that must not raise."""
    import main
    main._breadcrumb_leaf.clear()
    main.set_breadcrumb_leaf("Gamma")     # must not raise


def test_bind_breadcrumb_leaf_paints_the_initial_view_and_follows_changes():
    """Two failure modes at once: a crumb that only appears after the first click,
    and one that never updates."""
    from nicegui import ui

    import main
    leaf, _caret, _page = _mount_breadcrumb("/options/simulator")

    with ui.card():
        tabs = ui.tabs(value="Replay")
    main.bind_breadcrumb_leaf(tabs)
    assert leaf.text == "Replay", "the first render must already be correct"

    tabs.value = "What-if"
    assert leaf.text == "What-if"


def test_bind_breadcrumb_leaf_takes_an_initial_for_bare_tabs():
    """Four of the five subtab pages build a bare ui.tabs() and name the default on
    the tab_panels, which reaches tabs.value through a BINDING that has not
    propagated while the page is being built — so tabs.value is still None and the
    crumb would sit blank until the first click."""
    from nicegui import ui

    import main
    leaf, _caret, _page = _mount_breadcrumb("/portfolio")

    with ui.card():
        tabs = ui.tabs()
    assert tabs.value is None
    main.bind_breadcrumb_leaf(tabs, initial="Holdings")
    assert leaf.text == "Holdings"


def test_two_open_tabs_do_not_write_into_each_others_breadcrumb():
    """Caught in PROD, not by a test. `_breadcrumb_leaf` is module-level, so the
    second page build reassigns it — and unlike the badge refs, where every client
    writes the same numbers and the sharing is invisible, each page writes a
    DIFFERENT view name here. The promote script opens a tab on the Scanner, and
    Dealer Positioning's header then read "Markets > Dealer Positioning > 0-DTE".

    So bind_breadcrumb_leaf must CAPTURE its own header elements rather than look
    them up when the handler fires."""
    from nicegui import ui

    import main

    # Tab A: Dealer Positioning, showing Gamma.
    leaf_a, _c, _p = _mount_breadcrumb("/options/gamma")
    with ui.card():
        tabs_a = ui.tabs(value="GEX")
    main.bind_breadcrumb_leaf(tabs_a, lambda v: {"GEX": "Gamma"}.get(v, str(v)))
    assert leaf_a.text == "Gamma"

    # Tab B builds later and takes over the module-level refs...
    leaf_b, _c2, _p2 = _mount_breadcrumb("/options/scanner")
    with ui.card():
        tabs_b = ui.tabs(value="0-DTE")
    main.bind_breadcrumb_leaf(tabs_b)
    assert leaf_b.text == "0-DTE"

    # ...and now A switching view must still land on A's own header.
    tabs_a.value = "Charm"
    assert leaf_a.text == "Charm"
    assert leaf_b.text == "0-DTE", "tab A wrote into tab B's breadcrumb"

    # ...and B switching must not disturb A either.
    tabs_b.value = "Swing"
    assert leaf_b.text == "Swing"
    assert leaf_a.text == "Charm"


def test_view_name_reads_a_tab_element_as_well_as_a_string():
    """Rescue passes the tab OBJECT to ui.tab_panels, so the value can be the
    element rather than its name."""
    from nicegui import ui

    import main
    # Inside ui.tabs, as rescue.py builds it: NiceGUI 4 refuses a bare ui.tab.
    with ui.card(), ui.tabs():
        tab = ui.tab("At-Risk Board")
    assert main._view_name(tab) == "At-Risk Board"
    assert main._view_name("Swing") == "Swing"
    assert main._view_name(None) == ""


def test_every_page_with_subtabs_binds_the_breadcrumb_leaf():
    """The mechanism is only worth having if it is applied consistently — the ask
    was explicitly "make this consistent for all menu items". Any page that mounts
    into subtab_slot() owns a view level and must name it in the header, so a
    seventh subtab page added later fails here rather than silently skipping it."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1] / "pages"
    users = [p for p in root.rglob("*.py")
             if "subtab_slot()" in p.read_text(encoding="utf-8")]
    assert len(users) == 6, f"expected 6 subtab pages, found {[p.name for p in users]}"
    missing = [p.name for p in users
               if not re.search(r"bind_breadcrumb_leaf\(", p.read_text(encoding="utf-8"))]
    assert not missing, f"subtab pages that never name their view: {missing}"


def test_the_nav_column_never_wraps():
    """A latent bug the section gaps finally tripped: NiceGUI's column wraps and
    `h-full` caps the height, so once the items are taller than the drawer the
    overflow forms a SECOND COLUMN at 16 + 35 + 2 = 53px rather than scrolling.
    Measured: Stop All Services alone jumped to x=53 while every other row sat at
    16, and collapsed, its corner dot landed at x=82 — outside the 68px rail.
    Nothing about the row itself was wrong, which is what made it hard to find."""
    import inspect
    import main
    src = inspect.getsource(frame.build)
    assert "flex-nowrap" in src, \
        "the nav column must not wrap, or a tall menu breaks into two columns"


def test_window_title_tags_the_PAGE_title_not_just_the_default(monkeypatch):
    """The per-page title is what a browser tab actually shows.

    `_layout` calls `ui.page_title` on every page, which OVERRIDES the
    `ui.run(title=...)` default — so tagging only the ui.run title left every
    real page reading "Market Scanner" in BOTH environments. Caught in a live
    browser (document.title), not by the original test, which only checked that
    `ui.run` was handed `window_title()`.
    """
    import main

    monkeypatch.setattr(frame, "IS_DEV", True)
    assert main.window_title("Market Scanner") == "DEV · Market Scanner"
    monkeypatch.setattr(frame, "IS_DEV", False)
    assert main.window_title("Market Scanner") == "Market Scanner"


def test_layout_routes_the_page_title_through_window_title():
    """Source inspection: `_layout` runs per-request and cannot execute here.

    Without this, a future edit could set `ui.page_title(...)` directly again
    and silently restore the untagged-tab bug.
    """
    import inspect

    import main

    src = inspect.getsource(main._layout)
    assert "ui.page_title(window_title(" in src, (
        "_layout must pass the page label through window_title(), or dev tabs "
        "lose their prefix again"
    )


# ── Footer service-status card (2026-08-16) ─────────────────────────────────
def test_scanner_is_not_stale_outside_the_trading_session():
    """The weekend "Data feed degraded · 1". Measured in prod on a Sunday:
    options:scan was 156619s (43.5h) old against a 1200s threshold, because the
    autoscan only runs 08:00-15:15 CT on trading days. The age was real; treating
    it as a fault was not."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    import main
    CT = ZoneInfo("America/Chicago")
    ancient = (dt.datetime(2026, 7, 24, 15, 0, tzinfo=CT)).isoformat()   # Friday close

    sunday = dt.datetime(2026, 7, 26, 12, 0, tzinfo=CT)
    assert main._is_view_stale(ancient, sunday, "options:scan") is False

    # ...but a wedged scanner DURING the session must still be caught.
    wednesday = dt.datetime(2026, 7, 22, 12, 0, tzinfo=CT)
    stale_in_session = (wednesday - dt.timedelta(hours=3)).isoformat()
    assert main._is_view_stale(stale_in_session, wednesday, "options:scan") is True
    fresh = (wednesday - dt.timedelta(minutes=2)).isoformat()
    assert main._is_view_stale(fresh, wednesday, "options:scan") is False


def test_round_the_clock_views_still_flag_stale_on_a_weekend():
    """The coverage the narrow fix exists to keep. A blanket market-hours gate
    would have hidden a sentiment service that died on Friday night until Monday."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    import main
    CT = ZoneInfo("America/Chicago")
    sunday = dt.datetime(2026, 7, 26, 12, 0, tzinfo=CT)
    dead = (sunday - dt.timedelta(hours=6)).isoformat()
    for view in ("sentiment:composite", "options:gex_status", "portfolio:positions"):
        assert main._is_view_stale(dead, sunday, view) is True, view


def test_status_card_facts_reads_live_when_everything_is_up():
    import main
    f = main.status_card_facts(
        {"options": True, "sentiment": True, "market": True}, 0, 42.4)
    assert f["tone"] == "live"
    assert f["title"] == "Data feed live"
    assert f["detail"] == "3 services · 42 ms"
    assert f["count"] == 0


def test_status_card_facts_degrades_and_shows_the_up_fraction():
    """A degraded feed says so in three places at once — tone, title and the
    up/total fraction — because the dot is the only one of them a glance reads."""
    import main
    f = main.status_card_facts(
        {"options": True, "sentiment": False, "market": None}, 2, 8.0)
    assert f["tone"] == "warn"
    assert f["title"] == "Data feed degraded"
    assert f["detail"] == "1/3 services · 8 ms"
    assert f["count"] == 2


def test_status_card_reports_unknown_rather_than_live_without_a_probe():
    """The defect class this card had to be designed around: a defensive default
    that RENDERS as a confident measurement. No probe data must never come out as
    'Data feed live' — nor as a reassuring zero-warning green dot."""
    import main
    for empty in ({}, None):
        f = main.status_card_facts(empty, 0, 42.0)
        assert f["tone"] == "unknown"
        assert f["title"] == "Data feed unknown"
        assert f["detail"] == "no probe yet", "no latency is claimed either"
        assert f["count"] == 0
    # The seeded module state must start there too — the first paint of a page
    # happens before any tick has run.
    assert main._STATUS_CARD["tone"] == "unknown"


def test_status_card_omits_latency_it_could_not_measure():
    """None (every probed service timed out, so nothing was timed) and a garbage
    value both drop the figure rather than rendering 'None ms' or raising."""
    import main
    assert main.status_card_facts({"options": True}, 0, None)["detail"] == "1 services"
    assert main.status_card_facts({"options": True}, 0, "nope")["detail"] == "1 services"


def test_status_card_count_is_the_same_number_as_the_system_status_badge(monkeypatch):
    """Not merely equal today — the SAME computation. Two independent counts of
    'what is unhealthy' would eventually disagree, and the card would quietly
    contradict the badge three rows below it."""
    import main

    _reset_health_state(main)
    monkeypatch.setattr(main.bus_client, "read", lambda v: {})
    monkeypatch.setattr(main, "_recompute_badges", lambda scan=None: None)
    monkeypatch.setattr(main.app_settings, "load", lambda: {
        "alert_enabled": False, "alert_market_hours_only": False,
        "alert_min_score": 0, "alert_sound": "chime", "alert_volume": 0.6,
        "desktop_notifications": False})
    monkeypatch.setattr(main, "_freshness_facts", lambda now_utc: {})
    health = {"data": {"options": True, "sentiment": True}}
    monkeypatch.setattr(main, "_probe_services_health", lambda mono: health["data"])

    main._watcher_compute()                       # seed
    assert main._STATUS_CARD["count"] == main._NAV_BADGES["/status"] == 0
    assert main._STATUS_CARD["tone"] == "live"

    health["data"] = {"options": False, "sentiment": True}
    main._watcher_compute()
    assert main._STATUS_CARD["count"] == main._NAV_BADGES["/status"] == 1
    assert main._STATUS_CARD["tone"] == "warn"


def test_guarded_compute_drops_the_card_to_unknown_on_a_bus_outage(monkeypatch):
    """When the tick dies the card must not keep displaying its last good
    reading: 'Data feed live' over a dead backbone is the worst thing it could
    say, and it would say it indefinitely."""
    import main

    main._STATUS_CARD.update(main.status_card_facts({"options": True}, 0, 5.0))
    assert main._STATUS_CARD["tone"] == "live"

    def boom():
        raise RuntimeError("bus down")

    monkeypatch.setattr(main, "_watcher_compute", boom)
    assert main._guarded_compute() is None
    assert main._STATUS_CARD["tone"] == "unknown"


def test_probe_records_the_latency_of_services_that_answered(monkeypatch):
    """A timed-out service contributes the full HTTP timeout, which would turn the
    reported latency into a description of the failure rather than of the feed —
    saying which service is down is the count badge's job."""
    import main

    class _Resp:
        status_code = 200

        def json(self):
            return {"up": True}

    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        if "8210" in url or calls["n"] % 2 == 0:
            raise OSError("refused")
        return _Resp()

    monkeypatch.setitem(__import__("sys").modules, "requests",
                        type("M", (), {"get": staticmethod(fake_get)}))
    main._svc_health_cache.update({"data": {}, "ts": 0.0, "latency_ms": None})
    main._probe_services_health(10_000.0)
    lat = main._svc_health_cache["latency_ms"]
    assert lat is None or lat < main._HEALTH_HTTP_TIMEOUT * 1000, \
        "a refused/timed-out probe must not be counted into the mean"


# ── Collapsed-rail section dividers ────────────────────
def test_section_captions_swap_for_hairlines_in_the_collapsed_rail():
    """A caption is unreadable at 68px, so .nav-sep is the exact INVERSE of the
    .nav-title fade — visible by default, hidden under the same three 'drawer is
    open' selectors. Both rules must exist or the rail shows captions clipped to
    four letters (only .nav-title present) or nothing at all (only .nav-sep)."""
    import main
    css = main._NAV_CSS
    assert ".nav-drawer .nav-sep { opacity: 1;" in css
    for sel in ("nav-drawer.nav-pinned .nav-sep", ".nav-drawer:hover .nav-sep",
                ".nav-drawer:focus-within .nav-sep"):
        assert sel in css, f"the collapsed-rail divider never hides for {sel}"


def test_status_card_keeps_its_dot_when_the_rail_is_collapsed():
    """The card survives the collapse — the feed's health is the one footer fact
    worth seeing without opening anything — but only its DOT fits at 68px.

    So the CARD itself is never display:none (an earlier build dropped the whole
    thing and the rail said nothing about the feed at all); the text column and
    the count are what disappear, via display so they surrender their width
    rather than pushing the dot out of the rail."""
    import inspect

    import main
    css = main._NAV_CSS
    assert ".nav-drawer .nav-status-card { display: none; }" not in css, \
        "the card must stay visible in the rail; only its text collapses"
    assert ".nav-drawer .nav-status-text, .nav-drawer .nav-status-count " \
           "{ display: none; }" in css
    assert ".nav-drawer:hover .nav-status-text," in css
    # The dot rides the shared 24px icon box, so with the text gone it still
    # lines up with the icons above rather than floating mid-rail.
    src = inspect.getsource(main._status_card)
    assert "flex-none w-6 h-6" in src and "px-[11px]" in src


def test_status_count_presence_is_a_class_not_set_visibility():
    """Same specificity trap as the alert dots: NiceGUI's set_visibility toggles
    the single-class .hidden, which the two-class state rules out-specify — a zero
    count would pop back into view the moment the drawer opened."""
    import inspect

    import main
    css = main._NAV_CSS
    assert ".nav-status-count.nav-status-count-on" in css
    for fn in (main._status_card, main._apply_status_card):
        # ".set_visibility(" — the CALL, so the comment explaining why we avoid it
        # doesn't fail its own test.
        assert ".set_visibility(" not in inspect.getsource(fn)
    assert "nav-status-count-on" in inspect.getsource(main._apply_status_card)


def test_rail_colours_outspecify_the_menu_text_and_active_overrides():
    """Colours in the rail have to WIN a specificity fight, and they all
    lost when first written — caught in a live browser, not by any test here.

    ``theme.build_nav_css`` emits ``.nav-drawer a{color:<[menu].text>!important}``
    and ``_NAV_CSS`` itself emits ``.nav-drawer .nav-active .nav-label`` (3
    classes). A Tailwind ``text-[#…]`` utility is ONE class with no !important, so
    it loses to both: the danger button rendered in menu grey rather than rose
    (measured rgb(152,161,192)). The rail's AI pill had the same fault, and went
    with the Claude Trades page on 2026-09-22.

    The fix is a rule per case, each !important and at least 3 classes. This test
    pins the SHAPE, since the failure is invisible to a DOM-free assertion."""
    import re

    import main
    css = main._NAV_CSS
    for sel in (".nav-drawer .nav-danger .nav-icon",
                ".nav-drawer .nav-danger .nav-label"):
        assert sel in css, f"{sel} has no colour rule and will inherit menu grey"
    # Each of those rules must carry !important — without it the [menu].text
    # override wins regardless of class count.
    for block in re.findall(r"\.nav-drawer \.nav-danger[^{]*\{([^}]*)\}", css):
        assert "!important" in block, f"rule loses to [menu].text: {{{block}}}"
