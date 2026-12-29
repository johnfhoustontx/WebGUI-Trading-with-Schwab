"""Tests for the System Status pure builders (webgui/pages/status.py)."""
import datetime as _dt

import pytest

from pages import status

_NOW = _dt.datetime(2026, 6, 19, 12, 0, 0, tzinfo=_dt.timezone.utc)


def _iso(seconds_ago):
    return (_NOW - _dt.timedelta(seconds=seconds_ago)).isoformat()


# --- component_targets --------------------------------------------------------
def test_component_targets_covers_every_tier():
    keys = [t["key"] for t in status.component_targets()]
    for expected in ("memurai", "proxy", "sentiment", "options", "portfolio",
                     "trade", "market", "webgui"):
        assert expected in keys, f"{expected} missing from {keys}"


def test_component_targets_have_required_fields():
    for t in status.component_targets():
        assert set(t) >= {"key", "label", "tier", "kind", "url"}
        assert t["kind"] in {"memurai", "proxy", "service", "self", "auth",
                             "peer", "tasty"}


def test_memurai_is_tier3_and_proxy_tier1():
    by_key = {t["key"]: t for t in status.component_targets()}
    assert by_key["memurai"]["tier"] == "Tier 3"
    assert by_key["proxy"]["tier"] == "Tier 1"
    assert by_key["sentiment"]["tier"] == "Tier 2"


# --- status wording / colors --------------------------------------------------
def test_status_word():
    assert status.status_word(True) == "Online"
    assert status.status_word(False) == "Offline"
    assert status.status_word(None) == "Checking…"


def test_status_color():
    assert status.status_color(True) == "positive"
    assert status.status_color(False) == "negative"
    assert status.status_color(None) == "grey"


# --- overall rollup -----------------------------------------------------------
def test_overall_all_up():
    res = [{"label": "A", "up": True}, {"label": "B", "up": True}]
    ov = status.overall_status(res)
    assert ov["all_up"] is True
    assert ov["color"] == "positive"
    assert "operational" in ov["text"]


def test_overall_some_down_lists_them():
    res = [{"label": "A", "up": True}, {"label": "B", "up": False},
           {"label": "C", "up": False}]
    ov = status.overall_status(res)
    assert ov["all_up"] is False
    assert ov["color"] == "negative"
    assert ov["down"] == ["B", "C"]
    assert "2 components down" in ov["text"]
    assert "B" in ov["text"] and "C" in ov["text"]


def test_overall_singular_grammar():
    ov = status.overall_status([{"label": "A", "up": True},
                                {"label": "B", "up": False}])
    assert "1 component down" in ov["text"]


def test_overall_all_checking_is_grey():
    ov = status.overall_status([{"label": "A", "up": None}])
    assert ov["color"] == "grey"
    assert ov["all_up"] is False


def test_overall_ignores_still_checking_components():
    # One known-up, one still-checking → treated as all up.
    ov = status.overall_status([{"label": "A", "up": True},
                                {"label": "B", "up": None}])
    assert ov["all_up"] is True


# --- age_text -----------------------------------------------------------------
def test_age_text_missing():
    assert status.age_text(None, _NOW) == "—"
    assert status.age_text("not-a-date", _NOW) == "—"


def test_age_text_buckets():
    assert status.age_text(_iso(10), _NOW) == "10s ago"
    assert status.age_text(_iso(120), _NOW) == "2m ago"
    assert status.age_text(_iso(2 * 3600), _NOW) == "2h ago"
    assert status.age_text(_iso(3 * 86400), _NOW) == "3d ago"


def test_age_text_handles_naive_timestamp_as_utc():
    naive = (_NOW.replace(tzinfo=None) - _dt.timedelta(seconds=30)).isoformat()
    assert status.age_text(naive, _NOW) == "30s ago"


def test_age_text_future_clamps_to_zero():
    assert status.age_text(_iso(-50), _NOW) == "0s ago"


# --- is_stale -----------------------------------------------------------------
def test_is_stale_scheduled():
    assert status.is_stale(_iso(5), _NOW, scheduled=True) is False
    assert status.is_stale(_iso(10_000), _NOW, scheduled=True) is True
    assert status.is_stale(None, _NOW, scheduled=True) is True


def test_is_stale_on_demand_never_flags():
    assert status.is_stale(_iso(10_000), _NOW, scheduled=False) is False
    assert status.is_stale(None, _NOW, scheduled=False) is False


# --- freshness_row ------------------------------------------------------------
def test_freshness_row_present_fresh():
    row = status.freshness_row("Sentiment", "sentiment:composite", 12,
                               _iso(30), _NOW, scheduled=True)
    assert row["present"] is True
    assert row["stale"] is False
    assert row["version"] == 12
    assert row["view"] == "cache:sentiment:composite"
    assert row["age"] == "30s ago"


def test_freshness_row_absent():
    row = status.freshness_row("Trade", "trade:analysis", None, None,
                               _NOW, scheduled=False)
    assert row["present"] is False
    assert row["version"] == "—"
    assert row["age"] == "no data yet"
    assert row["stale"] is False


def test_freshness_row_stale_scheduled():
    # _NOW is 12:00 UTC = 07:00 CT, i.e. BEFORE the 08:00 open — and options:scan
    # only publishes during the session, so its age says nothing at that hour.
    # Use an in-session instant for the "a wedged scanner is caught" case.
    # NB the 17th, not _NOW's 19th: 2026-06-19 is Juneteenth, an NYSE holiday, so
    # the session gate correctly refuses it. (The first attempt used it and this
    # test caught it — which is the calendar working.)
    in_session = _dt.datetime(2026, 6, 17, 16, 0, 0, tzinfo=_dt.timezone.utc)  # Wed 11:00 CT
    row = status.freshness_row(
        "Options", "options:scan", 99,
        (in_session - _dt.timedelta(seconds=10_000)).isoformat(),
        in_session, scheduled=True)
    assert row["present"] is True
    assert row["stale"] is True


def test_freshness_row_does_not_flag_the_scanner_outside_the_session():
    """The weekend "degraded" report. The scanner autoscans 08:00-15:15 CT on
    trading days, so on a Sunday its newest write is legitimately ~43h old
    (measured in prod) — real age, not a fault. The board, the nav badge and the
    drawer's status card all read it as one dead component until this landed."""
    sunday = _dt.datetime(2026, 6, 21, 17, 0, 0, tzinfo=_dt.timezone.utc)  # 12:00 CT Sun
    row = status.freshness_row(
        "Options", "options:scan", 99,
        (sunday - _dt.timedelta(days=2)).isoformat(), sunday, scheduled=True)
    assert row["present"] is True
    assert row["stale"] is False
    # A view that publishes round the clock is STILL checked on that same Sunday —
    # the gate is per-view, not a blanket off-hours amnesty.
    other = status.freshness_row(
        "Sentiment", "sentiment:composite", 5,
        (sunday - _dt.timedelta(hours=6)).isoformat(), sunday, scheduled=True)
    assert other["stale"] is True


# --- restart_spec -------------------------------------------------------------
def _target(key, kind):
    return {"key": key, "kind": kind, "label": key, "tier": "x", "url": "x"}


def test_restart_spec_proxy():
    spec = status.restart_spec(_target("proxy", "proxy"))
    assert spec["kind"] == "unit"
    assert spec["name"] == "proxy"


def test_restart_spec_service_names_the_unit_verbatim():
    """`name` IS the unit suffix, so it must be `options_svc`, not `options`.
    restart_command interpolates it with no translation table -- a mapping here
    would be a second list of component names free to drift from this one."""
    spec = status.restart_spec(_target("options", "service"))
    assert spec["kind"] == "unit"
    assert spec["name"] == "options_svc"


def test_restart_spec_market_service():
    spec = status.restart_spec(_target("market", "service"))
    assert spec["kind"] == "unit"
    assert spec["name"] == "market_svc"


def test_restart_spec_news_service():
    spec = status.restart_spec(_target("news", "service"))
    assert spec == {"kind": "unit", "title": "news_svc :8216", "name": "news_svc"}


def test_restart_spec_blog_service():
    spec = status.restart_spec(_target("blog", "service"))
    assert spec == {"kind": "unit", "title": "blog_svc :8217", "name": "blog_svc"}


def test_restart_spec_redis_is_never_restartable(monkeypatch):
    """Redis is a SYSTEM unit; `systemctl --user` cannot reach it, and one server
    serves both environments. Read-only in prod as well as dev now -- previously
    only dev withheld it."""
    for is_dev in (True, False):
        monkeypatch.setattr(status, "IS_DEV", is_dev)
        assert status.restart_spec(_target("memurai", "memurai")) is None


def test_restart_spec_self_restarts_webgui():
    spec = status.restart_spec(_target("webgui", "self"))
    assert spec["kind"] == "unit"
    assert spec["name"] == "webgui"


def test_every_component_target_is_restartable_except_auth(monkeypatch):
    # Every card has a Restart action now (incl. the webgui, which relaunches
    # itself). Only the auth card is excepted — its action is Authorize (a link
    # to /auth), not a process restart.
    #
    # Pinned to PROD explicitly. repo_paths now forces the whole prod identity
    # under pytest (name included), so this holds without the patch — but the
    # proxy and Memurai cards ARE withheld in a dev checkout (borrowed / shared
    # — see below), and stating the environment beats depending on a guard two
    # modules away for a test whose whole subject is environment ownership.
    monkeypatch.setattr(status, "IS_DEV", False)
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    for t in status.component_targets():
        spec = status.restart_spec(t)
        if t["kind"] in ("auth", "memurai", "tasty"):
            # auth's action is Authorize, not a restart; redis is a SYSTEM unit
            # `systemctl --user` cannot reach, shared by both environments.
            # tastytrade is a feed inside the proxy, not a process.
            assert spec is None
        else:
            assert spec is not None, f"{t['key']} should be restartable"


# --- environment ownership: don't offer a restart this checkout doesn't own ---
def test_proxy_restart_withheld_when_not_owned(monkeypatch):
    # Dev borrows PROD's proxy on :8100 (one rotating OAuth refresh token, so
    # only one proxy can exist) — restarting it from here bounces the LIVE
    # stack's market data. Same hazard tools/stop_all.py guards against.
    monkeypatch.setattr(status, "OWNS_PROXY", False)
    assert status.restart_spec(_target("proxy", "proxy")) is None


def test_proxy_restart_offered_when_owned(monkeypatch):
    # Non-vacuity partner: pins that the guard is conditional, not a blanket
    # removal. (Cannot fail if the guard is deleted — see the guard test above.)
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    spec = status.restart_spec(_target("proxy", "proxy"))
    assert spec is not None
    assert spec["name"] == "proxy"


def test_proxy_label_says_whether_this_checkout_owns_it(monkeypatch):
    # A dev operator seeing no Restart button must be able to tell WHY.
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    owned = {t["key"]: t for t in status.component_targets()}["proxy"]
    assert owned["owned"] is True
    assert "market data" in owned["label"]

    monkeypatch.setattr(status, "OWNS_PROXY", False)
    borrowed = {t["key"]: t for t in status.component_targets()}["proxy"]
    assert borrowed["owned"] is False
    assert "shared" in borrowed["label"] and "prod" in borrowed["label"]
    assert borrowed["label"] != owned["label"]


def test_memurai_restart_withheld_in_dev(monkeypatch):
    # One Redis server serves both environments (separated by logical DB), so
    # restarting the Windows service from dev takes prod's Redis down too.
    monkeypatch.setattr(status, "IS_DEV", True)
    assert status.restart_spec(_target("memurai", "memurai")) is None


def test_everything_else_stays_restartable_in_prod(monkeypatch):
    """Non-vacuity partner for the Redis guard: withholding Redis must not
    withhold everything. If this ever equals the empty set the guards have
    over-fired and the Status page has no working buttons at all."""
    monkeypatch.setattr(status, "IS_DEV", False)
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    restartable = {t["key"] for t in status.component_targets()
                   if status.restart_spec(t) is not None}
    assert restartable == {"proxy", "sentiment", "options", "portfolio",
                           "trade", "market", "news", "blog", "xfeed", "webgui",
                           "webgui_live"}
    assert "driver" not in {t["key"] for t in status.component_targets()}


def test_dev_can_still_restart_everything_it_owns(monkeypatch):
    # The guards must not over-fire. Dev owns its services (offset ports)
    # and its own web GUI; leaving an operator unable to restart ANYTHING would
    # be a worse outcome than the cross-environment hazard being fixed.
    monkeypatch.setattr(status, "IS_DEV", True)
    monkeypatch.setattr(status, "OWNS_PROXY", False)
    restartable = {t["key"] for t in status.component_targets()
                   if status.restart_spec(t) is not None}
    # webgui_live is here on purpose. The two withheld cards above are
    # withheld because the RESOURCE is shared -- one proxy holding one rotating
    # OAuth token, one Redis server behind two logical DBs. The public live
    # screens share nothing: dev binds its own offset port and runs its own
    # process, so this button reaches only this checkout.
    assert restartable == {"sentiment", "options", "portfolio", "trade",
                           "market", "news", "blog", "xfeed", "webgui", "webgui_live"}


# --- restart_command ----------------------------------------------------------
def test_restart_command_is_a_systemctl_user_restart():
    spec = status.restart_spec(_target("proxy", "proxy"))
    assert status.restart_command(spec) == [
        "systemctl", "--user", "restart", f"trading-{status.ENV_NAME}-proxy"]


def test_restart_command_uses_the_spec_name_verbatim():
    """`options` the card key vs `options_svc` the unit. Getting this wrong
    restarts nothing and reports success, because systemctl exits 0 for a unit
    it does not know about only when... it does not. It errors -- but the button
    would still have named the wrong thing."""
    spec = status.restart_spec(_target("options", "service"))
    cmd = status.restart_command(spec)
    assert cmd[-1] == f"trading-{status.ENV_NAME}-options_svc"


def test_restart_command_is_user_scoped_never_system(monkeypatch):
    """`--user` is what keeps this working with NO polkit rule. Dropping it
    would need root for a network-facing app. (The public website's system
    unit, once installed, is the one exception, pinned below.)"""
    import repo_paths
    monkeypatch.setattr(repo_paths, "live_is_system_unit", lambda: False)
    for tgt in status.component_targets():
        spec = status.restart_spec(tgt)
        if spec is None:
            continue
        cmd = status.restart_command(spec)
        assert cmd[:3] == ["systemctl", "--user", "restart"], cmd


def test_the_system_unit_website_restarts_through_its_one_sudoers_grant(monkeypatch):
    """Audit SE-09. The argv must be EXACTLY what the sudoers rule names
    (deploy/systemd/generate_units.sudoers_text): sudo matches it word for word.
    Every other unit stays a user restart."""
    import repo_paths
    monkeypatch.setattr(repo_paths, "live_is_system_unit", lambda: True)
    live = status.restart_command(status.restart_spec(_target("peer", "peer")))
    unit = f"trading-{status.ENV_NAME}-webgui_live.service"
    assert live == ["sudo", "-n", "/usr/bin/systemctl", "restart", unit]
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from deploy.systemd import generate_units
    assert " ".join(live[2:]) in generate_units.sudoers_text("x")
    other = status.restart_command(status.restart_spec(_target("proxy", "proxy")))
    assert other[:3] == ["systemctl", "--user", "restart"]


def test_restart_command_carries_no_windows_machinery():
    for tgt in status.component_targets():
        spec = status.restart_spec(tgt)
        if spec is None:
            continue
        joined = " ".join(status.restart_command(spec)).lower()
        for banned in (".bat", "cmd", "powershell", "taskkill", "start-service"):
            assert banned not in joined, (banned, joined)


def test_restart_command_none_passthrough():
    assert status.restart_command(None) is None


# --- Schwab Authorization -----------------------------------------------------
def test_auth_target_present_and_links_to_auth_page():
    by_key = {t["key"]: t for t in status.component_targets()}
    assert "schwab_auth" in by_key
    t = by_key["schwab_auth"]
    assert t["kind"] == "auth"
    assert t["url"].endswith("/auth")
    assert status.AUTH_URL.endswith(":8100/auth")


def test_auth_link_is_the_browser_facing_url_not_the_server_one():
    """The button opens in the VIEWER's browser, where 127.0.0.1 is the viewer's
    own device. It must come from PROXY_PUBLIC_URL (the tailnet address on the
    VPS), never from PROXY_URL, which is where the SERVER reaches the proxy."""
    import inspect
    src = inspect.getsource(status)
    assert 'AUTH_URL = f"{PROXY_PUBLIC_URL}/auth"' in src
    assert 'f"{PROXY_URL}/auth"' not in src


def test_auth_status_proxy_down_is_unknown():
    up, detail = status.auth_status({"up": False})
    assert up is None
    assert "proxy down" in detail
    # None-health also unknown (never raises).
    assert status.auth_status(None)[0] is None


def test_auth_status_no_token_needs_auth():
    up, detail = status.auth_status({"up": True, "has_token": False})
    assert up is False
    assert "authorization required" in detail


def test_auth_status_refresh_expired_needs_reauth():
    up, detail = status.auth_status({
        "up": True, "has_token": True, "refresh_token_expired": True,
        "token_expired": True})
    assert up is False
    assert "re-authorization required" in detail


def test_auth_status_access_expired_but_refresh_ok_is_authorized():
    # Access token expired but refresh valid → proxy auto-refreshes → still up.
    up, detail = status.auth_status({
        "up": True, "has_token": True, "refresh_token_expired": False,
        "token_expired": True})
    assert up is True
    assert "auto-refresh" in detail


def test_auth_status_fully_valid_is_authorized():
    up, detail = status.auth_status({
        "up": True, "has_token": True, "refresh_token_expired": False,
        "token_expired": False})
    assert up is True
    assert "authorized" in detail


def test_auth_is_not_restartable():
    # The auth card's action is Authorize (a link), not a process restart.
    auth_target = {"key": "schwab_auth", "kind": "auth"}
    assert status.restart_spec(auth_target) is None


def test_render_merges_auth_into_proxy_card(monkeypatch):
    """The Schwab Authorization probe renders MERGED into the schwab-proxy card
    (Authorize + Restart side by side) rather than as a card of its own.

    ⚠ RE-AIMED for the Phase 6 kit migration, not weakened. The old version
    presence-asserted ``w-[280px]`` and ``justify-end`` in the source; the fixed
    280px slot went with the migration (inside a ``no-wrap`` row it overflowed a
    375px phone), so the layout half moved to
    ``test_every_cards_buttons_line_up_in_one_column``, which asks the RENDERED
    page instead of grepping for a class literal."""
    import inspect

    src = inspect.getsource(status.render)
    assert "merged into the schwab-proxy card" in src
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    cards = _cards(host)
    labels = [t for c in cards for t in _texts(c)]
    assert "Schwab Authorization (OAuth)" not in labels, \
        "the auth probe grew a card of its own"
    assert any("Auth: authorized" in str(t) for t in labels), \
        "the auth detail is nowhere on the page"
    assert len(cards) == len([r for r in _SWEEP if r["kind"] != "auth"])


# --- degrade counts surfaced from /health ------------------------------------

def test_service_detail_reports_degrades_when_present():
    """A silent swallowed exception becomes a number here.

    services/_degrade counts them and _scaffold puts the total on /health; a
    counter nobody can see is not observability, so the service card says
    "healthy - 12 degraded" and the operator has somewhere to start."""
    assert status.service_detail({"up": True, "degrades_total": 12}) == \
        "healthy - 12 degraded"
    assert status.service_detail({"up": True, "degrades_total": 1}) == \
        "healthy - 1 degraded"


def test_service_detail_is_plain_healthy_at_zero():
    """Zero is the normal case; showing "- 0 degraded" on every card is noise."""
    assert status.service_detail({"up": True, "degrades_total": 0}) == "healthy"
    assert status.service_detail({"up": True}) == "healthy"


def test_service_detail_tolerates_junk():
    """An older service predating the counter, or a garbled payload, must not
    break the card."""
    for junk in ({"up": True, "degrades_total": None},
                 {"up": True, "degrades_total": "lots"},
                 {"up": True, "degrades_total": -3}):
        assert status.service_detail(junk) == "healthy"


def test_schwab_auth_state_sees_a_REJECTED_refresh_token():
    """Observed live 2026-08-22: the proxy answered `refresh_token_expired:
    false` for over an hour — from a locally stamped expiry — while Schwab was
    rejecting the token and no market data flowed. The Status page rendered
    "authorized — token valid" throughout.

    The proxy now reports Schwab's own verdict; the page has to read it, or the
    blindness just moves one layer up."""
    ok, note = status.auth_status({
        "up": True, "has_token": True,
        "refresh_token_expired": False,      # the stamp still says fine
        "refresh_token_rejected": True,      # Schwab disagrees
        "token_expired": True,
    })
    assert ok is False
    assert "re-auth" in note.lower() or "reauth" in note.lower()


def test_schwab_auth_state_unchanged_when_nothing_is_rejected():
    ok, note = status.auth_status({
        "up": True, "has_token": True, "refresh_token_expired": False,
        "refresh_token_rejected": False, "token_expired": False,
    })
    assert ok is True and "authorized" in note.lower()


def test_schwab_auth_state_tolerates_an_older_proxy_without_the_field():
    """A proxy that predates the rejection field must not read as rejected."""
    ok, _ = status.auth_status({
        "up": True, "has_token": True, "refresh_token_expired": False,
        "token_expired": False,
    })
    assert ok is True


# --- the public live screens: a peer, probed but never nagged about ----------
def test_the_live_screens_get_a_card_of_their_own():
    """It is a process on this box like any other, so it is probed and named.
    Its unit suffix is pinned against the generator by
    ``tests/test_systemd_units.py`` -- the seam that would otherwise surface
    only as a Restart button that errors."""
    by_key = {t["key"]: t for t in status.component_targets()}
    live = by_key["webgui_live"]
    assert live["kind"] == "peer"
    assert live["tier"] == "Tier 1"
    assert str(status.NICEGUI_LIVE_PORT) in live["url"]
    assert status.restart_spec(live)["name"] == "webgui_live"


def test_a_dead_live_process_never_reaches_the_apps_own_health_signal():
    """The rail badge, the drawer status card and the chime all come from
    ``alerts.unhealthy_keys`` over main.py's health fan-out, which iterates
    ``SERVICE_URLS`` -- the Tier-2 services. The live screens are a PEER of
    this app, not a dependency of it: the public origin going down must not put
    a warning on the trading UI's rail.

    Pinned as the structural fact that makes it true (the peer is not a Tier-2
    service key), because the alternative is discovering it the first time the
    public site falls over mid-session and the rail claims a service alert."""
    from repo_paths import SERVICE_PORTS, SERVICE_URLS
    peers = [t for t in status.component_targets() if t["kind"] == "peer"]
    assert peers, "no peer target at all -- this test would be vacuous"
    for t in peers:
        assert t["key"] not in SERVICE_PORTS
        assert t["key"] not in SERVICE_URLS


def test_the_live_probe_reads_alive_on_any_http_answer(monkeypatch):
    """The question a liveness probe asks is whether the process is speaking
    HTTP, not whether one route exists. ``/favicon.ico`` is registered by
    NiceGUI unconditionally today; a future version that moved it must report
    the truth rather than a false Offline.

    And it must be HTTP, never a TCP connect -- a dead accept loop stays bound
    and passes a connect, which is how a promote once left prod serving no UI.
    """
    seen = {}

    class _Resp:
        status_code = 404

    def _get(url, timeout=None):
        seen["url"] = url
        return _Resp()

    monkeypatch.setattr(status.requests, "get", _get)
    target = {"key": "webgui_live", "label": "L", "tier": "Tier 1",
              "kind": "peer", "url": "http://127.0.0.1:8501"}
    out = status._probe_one(target)
    assert out["up"] is True
    assert seen["url"].startswith("http://127.0.0.1:8501/")
    assert not seen["url"].endswith("/health")   # it serves no /health at all


def test_the_live_probe_reports_down_when_nothing_answers(monkeypatch):
    """Non-vacuity partner: 'any answer is up' must not degrade to 'always up'."""
    def _boom(url, timeout=None):
        raise ConnectionError("refused")

    monkeypatch.setattr(status.requests, "get", _boom)
    out = status._probe_one({"key": "webgui_live", "label": "L",
                             "tier": "Tier 1", "kind": "peer",
                             "url": "http://127.0.0.1:8501"})
    assert out["up"] is False
    assert "unreachable" in out["detail"]


# ── Phase 6, Task 6: the frame, the stamp and the toasts ─────────────────────
# ⚠ Every test above this line is against the PURE builders and touches no
# widget. None of them changed, and none of them may: ``status_word`` /
# ``status_color`` / ``status_icon`` / ``restart_spec`` / ``restart_command``
# are the page's behaviour, and this migration is presentation.
import inspect

from pages import ui_kit as kit
from pages.options import theme

# One of each KIND the page can draw, including the auth probe that merges into
# the proxy card.
_SWEEP = [
    {"key": "memurai", "label": "Memurai (Redis backbone)", "tier": "Tier 3",
     "kind": "memurai", "url": "redis://127.0.0.1:6379", "up": True,
     "detail": "PING ok"},
    {"key": "proxy", "owned": True, "label": "schwab-proxy (market data / auth)",
     "tier": "Tier 1", "kind": "proxy", "url": "http://127.0.0.1:8100",
     "up": True, "detail": "healthy"},
    {"key": "schwab_auth", "label": "Schwab Authorization (OAuth)",
     "tier": "Tier 1", "kind": "auth", "url": "http://127.0.0.1:8100/auth",
     "up": True, "detail": "authorized — token valid"},
    {"key": "options", "label": "options_svc (scan / gamma / paper)",
     "tier": "Tier 2", "kind": "service", "url": "http://127.0.0.1:8211",
     "up": True, "detail": "healthy"},
    {"key": "webgui", "label": "webgui (this app)", "tier": "Tier 1",
     "kind": "self", "url": "http://127.0.0.1:8500", "up": True,
     "detail": "serving this page"},
]
# The one restartable component, for the tests that need exactly one Restart
# button on the page.
_ONE_SERVICE = [_SWEEP[3]]


def _fresh_meta():
    return (7, _dt.datetime.now(_dt.timezone.utc).isoformat())


def _render_status(monkeypatch, results=None, meta=None):
    """Render the page over a pinned sweep and pinned bus metadata."""
    from nicegui import ui
    rows = list(results if results is not None else _SWEEP)
    monkeypatch.setattr(status, "_sweep", lambda: [dict(r) for r in rows])
    monkeypatch.setattr(status.bus_client, "read_meta",
                        lambda _view: meta or _fresh_meta())
    with ui.card() as host:
        status.render()
    return host


def _texts(el):
    return [getattr(e, "text", None) for e in el.descendants()]


def _labels(el):
    from nicegui import ui
    return [e for e in el.descendants() if isinstance(e, ui.label)]


def _buttons(el):
    from nicegui import ui
    return [b for b in el.descendants() if isinstance(b, ui.button)]


def _cards(host):
    from nicegui import ui
    return [c for c in host.descendants() if isinstance(c, ui.card)
            and c is not host]


def _fire(el, kind, args=None):
    """Fire an element's OWN registered listener - what the browser would send."""
    from nicegui.events import GenericEventArguments
    fired = [li.handler(GenericEventArguments(sender=el, client=el.client, args=args))
             for li in list(el._event_listeners.values())
             if li.type.split(".")[0] == kind and li.handler is not None]
    assert fired, f"no {kind} listener to fire"


def _click(host, text):
    btn = [b for b in _buttons(host) if b.text == text]
    assert btn, f"no {text!r} button on the page"
    _fire(btn[-1], "click")


def _restart(host):
    """Press Restart and confirm it. Task 7 put a confirm dialog behind every
    Restart; every caller goes through here, so that change landed in ONE
    place rather than in nine assertions."""
    _click(host, "Restart")
    _confirm(_dialog_with("Restart now"))


def _timer(host, name):
    from nicegui import ui
    found = [e for e in host.descendants()
             if isinstance(e, ui.timer)
             and getattr(e.callback, "__name__", "") == name]
    assert found, f"no ui.timer registered for {name}()"
    return found[-1]


def _run_timer(host, name):
    """Drive a page's timer the way the browser's first tick would."""
    import asyncio
    t = _timer(host, name)

    async def _drive():
        with t.parent_slot:
            result = t.callback()
            if inspect.isawaitable(result):
                await result

    asyncio.run(_drive())


def _said(monkeypatch):
    """Everything the page reports, in order: ``(kind, text)``. Both spellings,
    so a stray ``ui.notify`` is caught rather than missed."""
    seen = []
    monkeypatch.setattr(status.ui, "notify",
                        lambda msg="", **kw: seen.append((kw.get("type"), msg)))
    monkeypatch.setattr(kit, "toast", lambda kind, text: seen.append((kind, text)))
    return seen


def _scrims(host):
    """Each ``kit.region``'s spinner scrim - the element whose visibility
    ``show()``/``hide()`` toggles.

    ⚠ Identified by the scrim's OWN classes, not merely as "the spinner's
    parent". The pre-migration page had a bare ``ui.spinner`` sitting in a row
    whose ``.visible`` is always True, so a parent-of-the-spinner helper made
    every "is the wait on screen" assertion pass vacuously - caught by proving
    these tests red against the old page (rule 10), which is the whole reason
    that step exists."""
    from nicegui import ui
    out = []
    for s in host.descendants():
        if not isinstance(s, ui.spinner):
            continue
        parent = s.parent_slot.parent
        assert {"absolute", "inset-0"} <= set(parent.classes), \
            "a spinner that is not a region scrim: its visibility is nobody's wait"
        out.append(parent)
    return out


def test_the_frame_is_the_kit_and_carries_no_chrome_of_its_own():
    src = inspect.getsource(status.render)
    assert "kit.page()" in src
    assert 'kit.header(screen_names.name("/status"))' in src
    assert 'kit.section_title("Published data freshness")' in src
    # ⚠ The three raw Quasar fills are NOT grepped for here - the page's own
    # prose names them while explaining why they went, which is the manuals.py
    # lesson. They are asked of the RENDERED page instead, in
    # ``test_the_banner_drops_the_raw_quasar_palette``, which is the stronger
    # question anyway.
    for token in ("text-h5", "text-subtitle1 font-bold", "opacity-",
                  "ui.notify(", "ui.spinner(", "ui.separator(",
                  "text-orange", "text-negative"):
        assert token not in src, f"{token} is the page building its own chrome"


def test_the_page_description_moved_to_the_hover_help():
    """The standard gives a page ONE header line and no description line - the
    hover help already explains it. Checked against ``page_help`` so the
    sentence is not simply deleted."""
    import page_help
    help_text = page_help.HELP_MD["/status"]
    assert "public live screens" in help_text
    assert "publishing" in help_text, \
        "the freshness table's own sentence landed nowhere"
    src = inspect.getsource(status.render)
    assert "Live health of every tier" not in src
    assert "actively publishing" not in src


def test_the_naive_machine_local_clock_is_gone():
    """``state["checked_at"] = datetime.now()`` rendered ``%H:%M:%S`` with no
    zone - the only clock in the app that was neither Central nor a data stamp.
    The header's own stamp replaces it, in CT like every other one."""
    src = inspect.getsource(status.render)
    for gone in ("%H:%M:%S", "Last checked", "checked_at", "checked_lbl"):
        assert gone not in src, f"{gone} survived"


def test_the_header_stamp_is_hand_driven_and_reads_the_sweeps_own_clock(monkeypatch):
    """``kit.header``'s stamp is bound to a bus view's ``:ts`` side key, and
    this page's freshness is a PROBE - no view publishes "the stack was last
    swept at". So the page shows the stamp itself and sets it from the sweep.

    Before the first sweep it must say ``Waiting for data``, never a made-up
    time; afterwards ``Updated <clock> CT``."""
    host = _render_status(monkeypatch)
    waiting = [lbl for lbl in _labels(host) if lbl.text == kit.WAITING_TEXT]
    assert waiting, "the stamp is hidden or absent before the first sweep"
    assert waiting[0].visible, "the hand-driven stamp was never made visible"
    _run_timer(host, "_refresh")
    stamped = [str(t) for t in _texts(host) if str(t).startswith("Updated ")]
    assert stamped, f"no stamp after the sweep: {_texts(host)}"
    assert stamped[0].endswith(" CT")
    assert kit.WAITING_TEXT not in _texts(host)


def test_the_kit_itself_is_not_edited_for_this_page():
    """Decision 1 of the phase plan. ``kit.set_stamp`` must still leave
    visibility alone, or every migrated page's hidden stamp would start
    showing to buy this one page a convenience."""
    assert "stamp.set_visibility(view is not None)" in inspect.getsource(kit.header)
    set_stamp = inspect.getsource(kit).split("def set_stamp(", 1)[1] \
        .split("@guard_async", 1)[0]
    assert "set_visibility" not in set_stamp


def test_a_failed_sweep_leaves_the_last_good_stamp_alone(monkeypatch):
    """A stamp that advanced on a sweep that never completed would report a
    health check that did not happen."""
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    first = [str(t) for t in _texts(host) if str(t).startswith("Updated ")][0]

    def _boom():
        raise OSError("bus down")

    monkeypatch.setattr(status, "_sweep", _boom)
    try:
        _run_timer(host, "_refresh")
    except OSError:
        pass
    after = [str(t) for t in _texts(host) if str(t).startswith("Updated ")]
    assert after and after[0] == first


def test_the_components_sit_in_a_region_whose_spinner_a_repaint_cannot_delete(
        monkeypatch):
    """⚠ This page never had the cleared-container spinner bug the other five
    had: its spinner was already a SIBLING of both cleared containers, which is
    the one thing it got right. ``kit.region`` keeps that property - the scrim
    lives on ``outer`` and only ``content`` is cleared - so this pins what was
    already true rather than claiming a fix.

    What IS new is that BOTH blocks a repaint replaces have one: the component
    cards and the freshness table are cleared and rebuilt on every sweep, and
    only the cards had any wait over them before."""
    host = _render_status(monkeypatch)
    before = _scrims(host)
    assert len(before) == 2, \
        f"expected a region over each repainted block, found {len(before)}"
    _run_timer(host, "_refresh")
    assert len(_scrims(host)) == 2, "a repaint deleted a region's spinner"


def test_refresh_holds_its_own_button_while_the_sweep_runs(monkeypatch):
    """``kit.set_busy`` replaces the hand-rolled disable()/enable() pair and the
    bare ``ui.spinner`` beside the button: one spelling, and a backstop that
    releases it if the answer never comes."""
    host = _render_status(monkeypatch)
    btn = [b for b in _buttons(host) if b.text == "Refresh"][0]
    seen = {}

    def _slow():
        seen["enabled"] = btn.enabled
        seen["loading"] = "loading" in btn._props
        return [dict(r) for r in _SWEEP]

    monkeypatch.setattr(status, "_sweep", _slow)
    _run_timer(host, "_refresh")
    assert seen["enabled"] is False, "the sweep ran with Refresh still clickable"
    assert seen["loading"] is True, "Refresh never showed its own spinner"
    assert btn.enabled is True, "Refresh was left disabled"


def test_the_freshness_probes_run_off_the_event_loop(monkeypatch):
    """Seven blocking ``read_meta`` calls, every 15 s, per open tab. ``_sweep``
    already crossed ``run.io_bound``; these did not. Asserts the THREAD, not
    the spelling."""
    import threading
    where = []

    def _meta(_view):
        where.append(threading.current_thread())
        return _fresh_meta()

    host = _render_status(monkeypatch)
    monkeypatch.setattr(status.bus_client, "read_meta", _meta)
    assert not where, "the freshness table was read on the event loop at build"
    _run_timer(host, "_refresh")
    assert where, "the freshness table was never read"
    assert all(t is not threading.main_thread() for t in where), \
        "read_meta still runs on the event loop"
    assert len(where) == len(status._FRESHNESS)


def test_the_freshness_table_wears_the_apps_own_colours(monkeypatch):
    """``text-orange`` and the ``opacity-*`` mutings were the page's own
    vocabulary; the palette's warning and muted tokens are the app's."""
    stale = (7, (_dt.datetime.now(_dt.timezone.utc)
                 - _dt.timedelta(days=30)).isoformat())
    host = _render_status(monkeypatch, meta=stale)
    _run_timer(host, "_refresh")
    assert any("STALE" in str(lbl.text) and theme.TXT_WARN in " ".join(lbl.classes)
               for lbl in _labels(host)), "a stale row is not amber"
    classes = [" ".join(lbl.classes) for lbl in _labels(host)]
    assert not [c for c in classes if "text-orange" in c or "opacity-" in c]


def test_the_banner_drops_the_raw_quasar_palette(monkeypatch):
    """``bg-green-2 text-green-10`` / ``bg-red-2`` / ``bg-grey-3`` was the only
    place in the app using Quasar's own palette. All up is a green line; a
    component down is the kit's one attention band."""
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    classes = " ".join(" ".join(e.classes) for e in host.descendants())
    for banned in ("bg-green-2", "text-green-10", "bg-red-2", "text-red-10",
                   "bg-grey-3", "text-grey-9"):
        assert banned not in classes, banned
    assert any(theme.TXT_POS in " ".join(lbl.classes)
               and "operational" in str(lbl.text) for lbl in _labels(host)), \
        "the all-up verdict is not drawn in the palette's positive colour"

    down = [dict(r) for r in _SWEEP]
    down[3] = dict(down[3], up=False, detail="HTTP 502")
    host = _render_status(monkeypatch, results=down)
    _run_timer(host, "_refresh")
    notices = [e for e in host.descendants()
               if set(kit.NOTICE.split()) <= set(e.classes)]
    assert notices, "a component down draws no notice band"
    assert any("1 component down" in str(t) for t in _texts(notices[0]))


def test_the_restart_wait_shows_on_the_region_and_never_as_a_toast(monkeypatch):
    """A toast reports an OUTCOME. "Restarting … ~15s" is work STARTED, which
    is a spinner.

    ⚠ On the REGION, not ``kit.set_busy`` on the Restart button:
    ``_paint_components`` rebuilds every card every 15 s and would take the
    button's busy timer with it, mid-wait."""
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")
    said = _said(monkeypatch)
    monkeypatch.setattr(status, "_do_restart", lambda _t: True)
    _restart(host)
    assert not said, f"the restart reported through a toast: {said}"
    scrims = [s for s in _scrims(host) if s.visible]
    assert scrims, "nothing on screen says the restart is running"
    messages = [str(t) for s in scrims for t in _texts(s)]
    assert any("Restarting" in m for m in messages), messages


def test_the_restart_spinner_survives_the_15s_auto_refresh(monkeypatch):
    """The auto-refresh can land a second after the click. Hiding the spinner
    there would take the wait off the screen eight seconds into a
    fifteen-second one."""
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")
    _said(monkeypatch)
    monkeypatch.setattr(status, "_do_restart", lambda _t: True)
    _restart(host)
    _run_timer(host, "_refresh")
    assert [s for s in _scrims(host) if s.visible], \
        "the auto-refresh took the restart wait off the screen"


def test_every_restart_outcome_is_a_kit_toast_with_the_right_kind(monkeypatch):
    """Three outcomes: a spawn that raised, a target that cannot be restarted,
    and the web app restarting itself (which kills this page)."""
    said = _said(monkeypatch)

    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")

    def _boom(_t):
        raise OSError("systemctl: no such unit")

    monkeypatch.setattr(status, "_do_restart", _boom)
    _restart(host)
    assert said[-1][0] == "error" and "no such unit" in said[-1][1]

    # ⚠ UNREACHABLE from the UI - the Restart button is only built where
    # ``restart_spec(target)`` is not None, so ``_do_restart`` cannot answer
    # False under it. Kept defensively and driven here, because it is the one
    # branch that would otherwise report a restart that never happened.
    monkeypatch.setattr(status, "_do_restart", lambda _t: False)
    _restart(host)
    assert said[-1][0] == "warn" and "can't be restarted" in said[-1][1]

    host = _render_status(monkeypatch, results=[_SWEEP[4]])
    _run_timer(host, "_refresh")
    monkeypatch.setattr(status, "_do_restart", lambda _t: True)
    _restart(host)
    assert said[-1][0] == "warn" and "disconnect" in said[-1][1]
    assert not [s for s in _scrims(host) if s.visible], \
        "the page that is about to die shows a wait that will never end"


def test_every_cards_buttons_line_up_in_one_column(monkeypatch):
    """The layout half of the auth-merge test, asked of the RENDERED page.

    Right edges align because the button slot is LAST, right-justified and does
    not shrink, while the label column grows to push it flush right - not
    because of any one width literal. ⚠ The old fixed ``w-[280px]`` slot inside
    a ``no-wrap`` row overflowed a 375px phone, which is why the literal went."""
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    slots = 0
    for card in _cards(host):
        buttons = _buttons(card)
        if not buttons:
            continue
        slot = buttons[-1].parent_slot.parent
        assert "justify-end" in slot.classes, slot.classes
        assert "shrink-0" in slot.classes, slot.classes
        assert buttons[-1].text == "Restart", \
            "Restart is not the rightmost button, so it moves card to card"
        slots += 1
    assert slots >= 2, "too few button slots to be checking alignment at all"


def test_the_card_row_can_wrap_so_it_fits_a_phone(monkeypatch):
    """375px. A ``no-wrap`` row holding an icon, a growing label column, a
    status column and a fixed 280px button slot cannot fit one, and the failure
    is a horizontally scrolling card rather than anything that looks broken."""
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    checked = 0
    for card in _cards(host):
        buttons = _buttons(card)
        if not buttons:
            continue
        row = buttons[-1].parent_slot.parent.parent_slot.parent
        assert "no-wrap" not in row.classes, \
            "the card's own row still refuses to wrap"
        assert "flex-wrap" in row.classes
        checked += 1
    assert checked >= 2


# ── Phase 6, Task 7: Restart gets a confirm ──────────────────────────────────
# Most components are restartable — every service, the proxy only
# when this checkout owns it, this web app and the public live screens — and
# every one of them bounces a live process. ⚠ ``restart_spec``'s ten tests and
# ``restart_command``'s five are PURE and untouched: if one of them breaks,
# behaviour changed, not presentation.
def _dialogs():
    """Dialogs live on the client LAYOUT (NiceGUI 3.x), not in the page slot."""
    from nicegui import context, ui
    return [e for e in context.client.layout.descendants()
            if isinstance(e, ui.dialog)]


def _dialog_with(confirm_text):
    """The most recently built dialog offering ``confirm_text``.

    ⚠ Scoped by RECENCY: the client layout is shared by the whole test module,
    so ``[-1]`` is what keeps a test reading its own render."""
    from nicegui import ui
    found = [d for d in _dialogs()
             if any(isinstance(e, ui.button) and e.text == confirm_text
                    for e in d.descendants())]
    assert found, f"no confirm dialog offering {confirm_text!r}"
    return found[-1]


def _confirm(dlg):
    """Run a confirm dialog's action (the test_appearance.py recipe verbatim):
    its ``run`` is a COROUTINE function that nicegui would only DEFER here, so
    drive the dialog's own keydown.enter listener inside a slot context."""
    import asyncio
    (run_,) = [li.handler for li in dlg._event_listeners.values()
               if li.type == "keydown.enter"]

    async def _drive(slot):
        with slot:
            await run_(None)

    asyncio.run(_drive(dlg.parent_slot))


def test_restart_body_names_what_each_restart_costs():
    """PURE. Three sentences, and the two special ones are special for a
    reason: restarting THIS web app takes the page down with it, and
    restarting the proxy while the market is live takes market data away from
    every service at once."""
    svc = {"kind": "service", "key": "options", "label": "options_svc"}
    assert status.restart_body(svc) == status.RESTART_BODY
    assert status.restart_body(svc, market_busy=True) == status.RESTART_BODY

    web = {"kind": "self", "key": "webgui", "label": "webgui (this app)"}
    assert status.restart_body(web) == status.RESTART_SELF_BODY
    assert status.restart_body(web, market_busy=True) == status.RESTART_SELF_BODY

    prox = {"kind": "proxy", "key": "proxy", "label": "schwab-proxy"}
    assert status.restart_body(prox) == status.RESTART_BODY
    assert status.restart_body(prox, market_busy=True) == \
        status.RESTART_PROXY_BUSY_BODY
    assert len({status.RESTART_BODY, status.RESTART_SELF_BODY,
                status.RESTART_PROXY_BUSY_BODY}) == 3, "a sentence was copied"


def test_the_market_hours_warning_is_the_configuration_tabs_own_predicate():
    """Borrowed rather than restated: ``market_busy`` is "a restart now costs
    live work" — regular hours OR the gamma collection window — and a second
    copy here would be free to drift from the one Settings already shows."""
    src = inspect.getsource(status)
    assert "market_busy" in src
    assert "is_regular_hours" not in src, "a second copy of the predicate"
    from pages import config_editor
    assert callable(config_editor.market_busy)


def test_a_restart_asks_before_it_bounces_anything(monkeypatch):
    """Every destructive action confirms. Nothing pinned that a Restart did
    NOT, so adding this breaks nothing — and most cards carry one."""
    spawned = []
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")
    monkeypatch.setattr(status, "_do_restart", lambda t: spawned.append(t) or True)
    _click(host, "Restart")
    assert not spawned, "Restart bounced the service before anyone confirmed"
    _confirm(_dialog_with("Restart now"))
    assert spawned and spawned[0]["key"] == "options"


def test_cancelling_a_restart_bounces_nothing(monkeypatch):
    from nicegui import ui
    spawned = []
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")
    monkeypatch.setattr(status, "_do_restart", lambda t: spawned.append(t) or True)
    _click(host, "Restart")
    dlg = _dialog_with("Restart now")
    (cancel,) = [b for b in dlg.descendants()
                 if isinstance(b, ui.button) and b.text == "Cancel"]
    _fire(cancel, "click")
    assert not spawned


def test_the_dialogs_way_out_comes_before_the_restart(monkeypatch):
    """Cancel then confirm, the app's one order, and the solid red is INSIDE
    the dialog while the card's own button is the outline."""
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")
    _click(host, "Restart")
    dlg = _dialog_with("Restart now")
    assert [b.text for b in _buttons(dlg)] == ["Cancel", "Restart now"]
    (go,) = [b for b in _buttons(dlg) if b.text == "Restart now"]
    assert set(theme.BTN_DANGER_SOLID.split()) <= set(go.classes)
    (card_btn,) = [b for b in _buttons(host) if b.text == "Restart"]
    assert set(theme.BTN_DANGER.split()) <= set(card_btn.classes)
    assert set(theme.BTN_DANGER_SOLID.split()) - set(card_btn.classes), \
        "the card's button is the solid red one"


def test_one_dialog_is_built_at_page_level_and_retitled_per_click(monkeypatch):
    """⚠ NOT inside ``comps``: that column is cleared and rebuilt every 15 s,
    and a dialog deletes itself with its slot. Built once and retitled is also
    what stops one being left behind in the page on every click."""
    before = {id(d) for d in _dialogs()}
    host = _render_status(monkeypatch)
    new = [d for d in _dialogs() if id(d) not in before]
    # Two since 2026-10-11: the restart confirm, and the Schwab sign-in. Each
    # is built once at page level, for the same reason.
    assert len(new) == 2, f"render() built {len(new)} dialogs, expected 2"
    sign_in = [d for d in new
               if any(str(e.text) == status.SIGN_IN_TITLE for e in _labels(d))]
    assert len(sign_in) == 1
    (dlg,) = [d for d in new if d is not sign_in[0]]
    _run_timer(host, "_refresh")
    _run_timer(host, "_refresh")          # two repaints of the card column
    assert ({id(d) for d in _dialogs() if id(d) not in before}
            == {id(dlg), id(sign_in[0])}), \
        "a repaint deleted or duplicated a page-level dialog"

    def _title():
        found = [str(e.text) for e in _labels(dlg)
                 if str(e.text).startswith("Restart ")]
        assert found, "the dialog carries no title naming what it restarts"
        return found[0]

    titles = []
    for btn in [b for b in _buttons(host) if b.text == "Restart"][:2]:
        _fire(btn, "click")
        titles.append(_title())
    assert len(titles) == 2 and len(set(titles)) == 2, \
        f"the dialog was not retitled per click: {titles}"
    for t in titles:
        assert t.endswith("?")


def test_restarting_the_web_app_says_the_page_will_disconnect(monkeypatch):
    """The one restart that takes the page you clicked from down with it."""
    host = _render_status(monkeypatch, results=[_SWEEP[4]])
    _run_timer(host, "_refresh")
    _click(host, "Restart")
    dlg = _dialog_with("Restart now")
    assert status.RESTART_SELF_BODY in [str(e.text) for e in _labels(dlg)]
    assert "disconnect" in status.RESTART_SELF_BODY


def test_restarting_the_proxy_while_the_market_is_live_names_the_cost(monkeypatch):
    """Every service reads market data through the proxy, so this one restart
    is the whole stack's outage — and the dialog says so only when it is true."""
    proxy_card = [dict(r) for r in _SWEEP if r["kind"] in ("proxy", "auth")]
    monkeypatch.setattr(status, "_market_busy", lambda: True)
    host = _render_status(monkeypatch, results=proxy_card)
    _run_timer(host, "_refresh")
    _click(host, "Restart")
    assert status.RESTART_PROXY_BUSY_BODY in \
        [str(e.text) for e in _labels(_dialog_with("Restart now"))]

    monkeypatch.setattr(status, "_market_busy", lambda: False)
    host = _render_status(monkeypatch, results=proxy_card)
    _run_timer(host, "_refresh")
    _click(host, "Restart")
    assert status.RESTART_BODY in \
        [str(e.text) for e in _labels(_dialog_with("Restart now"))]


def test_the_confirm_is_a_gate_in_front_of_the_handler_not_a_rewrite(monkeypatch):
    """The three toasts and the region wait are still exactly what lands behind
    it, and a reported failure closes the dialog rather than leaving a second
    Restart sitting under the reader's cursor."""
    said = _said(monkeypatch)
    host = _render_status(monkeypatch, results=_ONE_SERVICE)
    _run_timer(host, "_refresh")

    def _boom(_t):
        raise OSError("systemctl: no such unit")

    monkeypatch.setattr(status, "_do_restart", _boom)
    _restart(host)
    assert said[-1][0] == "error" and "no such unit" in said[-1][1]
    assert not _dialog_with("Restart now").value, \
        "the dialog stayed open over a reported failure"


# --- AR-06: the card says when the scheduler last ran, and why a service is down

def test_a_healthy_card_says_when_the_scheduler_last_ran():
    assert status.service_detail({"up": True, "scheduler_last_tick_age_s": 18.4}) == \
        "healthy · scheduler ran 18 s ago"
    assert status.service_detail({"up": True, "degrades_total": 3,
                                  "scheduler_last_tick_age_s": 200}) == \
        "healthy - 3 degraded · scheduler ran 3 min ago"


def test_a_service_with_no_scheduler_reading_says_nothing_about_it():
    for body in ({"up": True}, {"up": True, "scheduler_last_tick_age_s": None},
                 {"up": True, "scheduler_last_tick_age_s": float("nan")},
                 {"up": True, "scheduler_last_tick_age_s": True}):
        assert status.service_detail(body) == "healthy"


def test_a_service_that_says_why_it_is_down_gets_its_own_words():
    assert status.unhealthy_detail(200, {"up": False,
                                         "reason": "scheduler has not run for 900 s"}) == \
        "scheduler has not run for 900 s"
    assert status.unhealthy_detail(503, {}) == "HTTP 503"
    assert status.unhealthy_detail(200, {"up": False}) == "HTTP 200"


def test_the_card_says_how_many_commands_were_never_run():
    assert status.service_detail({"up": True, "dead_letters": 3}) == \
        "healthy · 3 commands not run"
    assert status.service_detail({"up": True, "dead_letters": 1}) == \
        "healthy · 1 command not run"
    for none in (0, None, True, -2, "3"):
        assert status.service_detail({"up": True, "dead_letters": none}) == "healthy"


# --- AR-12: the Redis card says whether Redis keeps anything across a restart --

def test_the_redis_card_names_its_persistence():
    assert status.redis_detail(True, "snapshots") == "PING ok · saved to disk (snapshots)"
    assert status.redis_detail(True, "append-only file") == \
        "PING ok · saved to disk (append-only file)"


def test_no_persistence_is_said_plainly():
    assert status.redis_detail(True, "none") == \
        "PING ok · NOT saved to disk: a restart empties it"


def test_an_unknown_persistence_is_not_reported_as_fine():
    assert status.redis_detail(True, "unknown") == "PING ok"
    assert status.redis_detail(False, "snapshots") == "no PING response"


# ── the proxy card states the market-data store (audit CQ-100) ───────────────
def test_the_proxy_card_states_the_store_mode():
    assert status.proxy_detail({"up": True}) == "healthy"          # older proxy
    assert status.proxy_detail(
        {"up": True, "market_store": {"mode": "shadow", "faults": 0}}
    ) == "healthy · market data store: shadow"


def test_the_proxy_card_counts_store_faults():
    assert status.proxy_detail(
        {"up": True, "market_store": {"mode": "on", "faults": 1}}
    ) == "healthy · market data store: on · 1 store fault"
    assert status.proxy_detail(
        {"up": True, "market_store": {"mode": "on", "faults": 12}}
    ) == "healthy · market data store: on · 12 store faults"


def test_the_proxy_card_survives_a_garbled_store_block():
    for junk in (None, 5, "x", {"mode": 3}, {"mode": "on", "faults": "many"},
                 {"mode": "on", "faults": True}):
        text = status.proxy_detail({"up": True, "market_store": junk})
        assert text.startswith("healthy") and "fault" not in text


def test_a_proxy_that_is_down_keeps_its_own_detail():
    assert status.proxy_detail({"up": False, "status_code": 500}) == "HTTP 500"
    assert status.proxy_detail({"up": False}) == "unreachable"


# --- the Sign in to Schwab dialog, driven ---------------------------------------
async def _press_and_settle(btn, click):
    """Fire a button's click and wait for the handler it started. NiceGUI runs
    an async ``on_click`` as a background task, so the call returns at once."""
    import asyncio

    from nicegui import core
    # With no running app NiceGUI DEFERS such a task to startup, which never
    # comes in a test. Lend it this loop for the length of the click.
    was, core.loop = core.loop, asyncio.get_running_loop()
    try:
        with btn.parent_slot:
            result = click(None)
            if inspect.isawaitable(result):
                await result
        pending = [task for task in asyncio.all_tasks()
                   if task is not asyncio.current_task()]
        if pending:
            await asyncio.gather(*pending)
    finally:
        core.loop = was


def _sign_in_dialog(monkeypatch, exchange):
    """Render the page with the proxy stubbed, press Re-authorize, and return
    ``(dialog, calls)``. ``exchange`` is what ``proxy.auth_exchange`` answers."""
    import asyncio

    async def inline(fn, *a, **k):          # run.io_bound, without a thread
        return fn(*a, **k)

    calls = []

    def auth_exchange(pasted):
        calls.append(pasted)
        return exchange

    monkeypatch.setattr(status.run, "io_bound", inline)
    monkeypatch.setattr(status.proxy, "auth_info", lambda: {
        "auth_url": "https://api.schwabapi.com/v1/oauth/authorize?client_id=k",
        "callback_url": "https://127.0.0.1:8182"})
    monkeypatch.setattr(status.proxy, "auth_exchange", auth_exchange)
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    (btn,) = [b for b in _buttons(host) if b.text == "Re-authorize"]
    (click,) = [li.handler for li in btn._event_listeners.values()
                if li.type == "click"]

    asyncio.run(_press_and_settle(btn, click))
    return _dialog_with("Authorize"), calls


def _paste_box(dlg):
    from nicegui import ui
    (box,) = [e for e in dlg.descendants() if isinstance(e, ui.input)]
    return box


def test_the_sign_in_dialog_opens_with_the_three_steps_and_schwabs_link(monkeypatch):
    dlg, calls = _sign_in_dialog(monkeypatch, (True, ""))
    assert dlg.value is True
    texts = [str(e.text) for e in _labels(dlg)]
    for line in (status.SIGN_IN_TITLE, status.SIGN_IN_STEP_1, status.SIGN_IN_STEP_2,
                 status.SIGN_IN_STEP_3, status.SIGN_IN_PASTE_LABEL):
        assert line in texts, line
    assert [b.text for b in _buttons(dlg)] == ["Log in to Schwab",
                                               status.SIGN_IN_PASTE_BUTTON,
                                               "Cancel", "Authorize"]
    assert calls == []                      # opening it signs nobody in


def _press_paste(dlg, args):
    """Press Paste and sign in as the browser would: its js_handler has read
    the clipboard and emits ``args``."""
    import asyncio
    from types import SimpleNamespace
    (btn,) = [b for b in _buttons(dlg) if b.text == status.SIGN_IN_PASTE_BUTTON]
    (click,) = [li.handler for li in btn._event_listeners.values()
                if li.type == "click"]
    asyncio.run(_press_and_settle(btn, lambda _e: click(SimpleNamespace(args=args))))


def test_paste_and_sign_in_signs_in_with_what_was_copied(monkeypatch):
    said = _said(monkeypatch)
    dlg, calls = _sign_in_dialog(monkeypatch, (True, ""))
    _press_paste(dlg, {"text": "https://127.0.0.1:8182/?code=C0.abc%40&session=s"})
    assert calls == ["https://127.0.0.1:8182/?code=C0.abc%40&session=s"]
    assert dlg.value is False
    assert _paste_box(dlg).value == ""
    assert any(status.SIGN_IN_DONE in str(s) for s in said)


def test_a_refused_clipboard_says_how_to_paste_by_hand(monkeypatch):
    dlg, calls = _sign_in_dialog(monkeypatch, (True, ""))
    _press_paste(dlg, {"text": None})
    assert calls == []
    assert dlg.value is True
    assert status.SIGN_IN_CLIPBOARD_REFUSED in [str(e.text) for e in _labels(dlg)]


def test_authorize_with_an_empty_box_asks_for_the_address_and_calls_nothing(
        monkeypatch):
    dlg, calls = _sign_in_dialog(monkeypatch, (True, ""))
    _confirm(dlg)
    assert calls == []
    assert dlg.value is True                # still open
    assert status.SIGN_IN_PASTE_EMPTY in [str(e.text) for e in _labels(dlg)]


def test_a_good_paste_signs_in_and_closes_the_dialog(monkeypatch):
    said = _said(monkeypatch)
    dlg, calls = _sign_in_dialog(monkeypatch, (True, ""))
    box = _paste_box(dlg)
    box.value = "  https://127.0.0.1:8182/?code=C0.abc%40&session=s  "
    _confirm(dlg)
    assert calls == ["https://127.0.0.1:8182/?code=C0.abc%40&session=s"]
    assert dlg.value is False
    assert box.value == ""                  # the one-time code is not kept
    assert any(status.SIGN_IN_DONE in str(s) for s in said)


def test_a_refused_paste_stays_open_and_says_why_and_what_next(monkeypatch):
    dlg, calls = _sign_in_dialog(
        monkeypatch, (False, "Auth code exchange failed (400): invalid_grant"))
    _paste_box(dlg).value = "https://127.0.0.1:8182/?code=old"
    _confirm(dlg)
    assert calls == ["https://127.0.0.1:8182/?code=old"]
    assert dlg.value is True
    shown = [str(e.text) for e in _labels(dlg)]
    assert status.sign_in_failure_text(
        "Auth code exchange failed (400): invalid_grant") in shown


def test_no_login_link_means_no_dialog_and_a_plain_error(monkeypatch):
    import asyncio

    async def inline(fn, *a, **k):
        return fn(*a, **k)

    said = _said(monkeypatch)
    before = {id(d) for d in _dialogs()}
    monkeypatch.setattr(status.run, "io_bound", inline)
    monkeypatch.setattr(status.proxy, "auth_info", lambda: None)
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    (btn,) = [b for b in _buttons(host) if b.text == "Re-authorize"]
    (click,) = [li.handler for li in btn._event_listeners.values()
                if li.type == "click"]

    asyncio.run(_press_and_settle(btn, click))
    mine = [d for d in _dialogs() if id(d) not in before]
    assert not any(d.value for d in mine)
    assert any(status.SIGN_IN_NO_LINK in str(s) for s in said)



# ── the sign-in countdown clock (2026-11-08) ─────────────────────────────────
class _FrozenClock(_dt.datetime):
    """``datetime`` whose ``now`` is set by the test, so a tick can be driven
    across a deadline without sleeping."""
    at = None

    @classmethod
    def now(cls, tz=None):
        return cls.at


def _freeze(monkeypatch, at):
    import types
    _FrozenClock.at = at
    monkeypatch.setattr(status, "_dt", types.SimpleNamespace(
        datetime=_FrozenClock, timezone=_dt.timezone, timedelta=_dt.timedelta))


def _sweep_with_deadline(deadline):
    rows = [dict(r) for r in _SWEEP]
    for r in rows:
        if r["kind"] == "auth":
            r["expires_at"] = deadline.isoformat()
    return rows


def _clock_label(host):
    found = [lb for lb in _labels(host)
             if str(lb.text).startswith("Auth: ")]
    assert len(found) == 1, [lb.text for lb in found]
    return found[0]


_T0 = _dt.datetime(2026, 11, 8, 15, 0, 0, tzinfo=_dt.timezone.utc)


@pytest.mark.parametrize("left, text, colour", [
    (_dt.timedelta(days=6, hours=22, minutes=14, seconds=5),
     "Auth: 6d 22:14:05 left", "TXT_POS"),
    (_dt.timedelta(hours=5, minutes=59, seconds=12),
     "Auth: 05:59:12 left", "TXT_WARN"),
    (-_dt.timedelta(minutes=1), status.CLOCK_EXPIRED_TEXT, "TXT_NEG"),
])
def test_the_proxy_card_shows_the_sign_in_clock(monkeypatch, left, text, colour):
    _freeze(monkeypatch, _T0)
    host = _render_status(monkeypatch, results=_sweep_with_deadline(_T0 + left))
    _run_timer(host, "_refresh")
    label = _clock_label(host)
    assert label.text == text
    assert getattr(theme, colour).split()[0] in label._classes
    assert not any("lasts another" in str(t) for t in _texts(host))


def test_the_clock_ticks_and_turns_red_at_the_deadline(monkeypatch):
    """The 15-second sweep is not the clock: a page-level one-second timer
    moves it between sweeps, and the colour follows."""
    _freeze(monkeypatch, _T0)
    deadline = _T0 + _dt.timedelta(hours=6, seconds=1)
    host = _render_status(monkeypatch, results=_sweep_with_deadline(deadline))
    _run_timer(host, "_refresh")
    label = _clock_label(host)
    assert label.text == "Auth: 06:00:01 left"
    assert theme.TXT_POS.split()[0] in label._classes

    _FrozenClock.at = _T0 + _dt.timedelta(seconds=2)
    _run_timer(host, "_tick_auth_clock")
    assert label.text == "Auth: 05:59:59 left"
    assert theme.TXT_WARN.split()[0] in label._classes
    assert theme.TXT_POS.split()[0] not in label._classes

    _FrozenClock.at = deadline
    _run_timer(host, "_tick_auth_clock")
    assert label.text == status.CLOCK_EXPIRED_TEXT
    assert theme.TXT_NEG.split()[0] in label._classes


def test_a_rejected_sign_in_is_a_red_sentence_not_a_clock(monkeypatch):
    rows = [dict(r) for r in _SWEEP]
    for r in rows:
        if r["kind"] == "auth":
            r.update(up=False, expires_at=None,
                     detail="refresh token rejected by Schwab — "
                            "re-authorization required")
    host = _render_status(monkeypatch, results=rows)
    _run_timer(host, "_refresh")
    label = _clock_label(host)
    assert "rejected by Schwab" in label.text
    assert theme.TXT_NEG.split()[0] in label._classes
    _run_timer(host, "_tick_auth_clock")      # no clock: the tick leaves it
    assert "rejected by Schwab" in label.text


# ── an expired sign-in keeps its Authorize button (2026-11-08) ───────────────
def _dead_sign_in_rows():
    """The proxy and auth rows as the REAL probe builds them from the proxy's
    /health for an expired sign-in, after ``proxy.health`` has read its
    ``reauth_required`` status as ``up: False``."""
    health = {"up": False, "status": "reauth_required", "has_token": True,
              "token_expired": True, "refresh_token_expired": True,
              "refresh_token_rejected": False,
              "refresh_token_expires_at": "2026-11-08T14:00:00Z",
              "refresh_token_hours_left": 0.0}
    targets = [t for t in status.component_targets()
               if t["kind"] in ("proxy", "auth")]
    assert {t["kind"] for t in targets} == {"proxy", "auth"}
    return [status._probe_one(t, proxy_health=dict(health)) for t in targets]


def test_an_expired_sign_in_still_offers_authorize(monkeypatch):
    """Reported 2026-11-08: once the sign-in expired it could not be renewed
    from the app. The page read the proxy as down and drew no Authorize."""
    host = _render_status(monkeypatch, results=_dead_sign_in_rows())
    _run_timer(host, "_refresh")
    assert [b.text for b in _buttons(host)].count("Authorize") == 1
    auth = _clock_label(host)
    assert "refresh token expired" in auth.text
    assert theme.TXT_NEG.split()[0] in auth._classes
    texts = [str(t) for t in _texts(host)]
    assert "unreachable" not in texts
    assert "running · Schwab sign-in required" in texts


def test_an_expired_sign_in_is_still_a_component_down(monkeypatch):
    """The proxy card reads as running, but the dead sign-in still turns the
    banner: a credential that stops all market data must not render green."""
    verdict = status.overall_status(_dead_sign_in_rows())
    assert not verdict["all_up"]
    assert verdict["color"] == "negative"


# ── the "Data feeds" block (dual-feed market data) ───────────────────────────
def _feeds_health(**over):
    block = {
        "mode": "on",
        "router": {"schwab": {"down": False, "reason": None},
                   "tastytrade": {"down": False, "reason": None},
                   "owners": {"SPY": "schwab", "XLE": "tastytrade",
                              "XLF": "tastytrade", "$SPX": "schwab"},
                   "switches": {"SPY": 1}},
        "health": {"schwab": {"down": True, "reason": "5 failed calls in a row"},
                   "tastytrade": {"reason": None}},
        "feed": {"connected": True,
                 "sessions": [{"id": 0, "connected": True, "used": 1200,
                               "last_event_age_sec": 0.4},
                              {"id": 1, "connected": False, "used": 300,
                               "last_event_age_sec": None}]},
        "auth": {"ok": True, "reason": None, "next_try_in_sec": None},
        "warm": {"XLE": True, "XLF": False, "SPY": False},
        "shadow": {"XLE": {"warm": True, "both": 410, "only_schwab": 3,
                           "only_tasty": 5, "age_sec": 12.0},
                   "XLF": {"warm": False, "age_sec": 12.0}},
        "dropped": 0,
    }
    block.update(over)
    return {"up": True, "feeds": block}


def _text(view):
    return "\n".join(f"{r['label']}: {r['text']}" for r in view["rows"])


def test_status_shows_feeds_block():
    view = status.feeds_view(_feeds_health())
    assert view["off"] is False
    text = _text(view)
    assert "Mode: on" in text
    assert "Schwab: down" in text and "5 failed calls in a row" in text
    assert "tastytrade: up" in text
    assert "XLE, XLF" in text                       # owners grouped by feed
    assert "XLF (cold)" in text and "XLE (warm)" in text
    assert "1200" in text and "300" in text         # subscriptions per session
    assert "SPY 1" in text                          # switches per symbol
    assert "XLE" in text and "410" in text          # shadow summary
    # state words carry a tone from the existing set, never a colour of its own
    tones = {r["label"]: r["tone"] for r in view["rows"]}
    assert tones["Schwab"] == "neg" and tones["tastytrade"] == "pos"


def test_status_feeds_off_shows_off():
    for health in ({"up": True}, {"up": True, "feeds": {"mode": "off"}},
                   {"up": True, "feeds": None}, {"up": True, "feeds": "x"},
                   {"up": False}, None):
        view = status.feeds_view(health)
        assert view["off"] is True
        assert [r["text"] for r in view["rows"]] == ["Schwab only"]


def test_status_feeds_unavailable_is_said():
    view = status.feeds_view({"up": True, "feeds": {"mode": "on",
                                                    "error": "unavailable"}})
    assert view["off"] is False
    assert "unavailable" in _text(view)


def test_status_feeds_survive_garbled_blocks():
    for junk in ({"mode": "on", "router": 5, "health": [], "feed": "x",
                  "warm": None, "shadow": 3},
                 {"mode": "shadow"}):
        view = status.feeds_view({"up": True, "feeds": junk})
        assert view["rows"]


def test_status_feeds_carry_no_secret_or_url():
    text = _text(status.feeds_view(_feeds_health())).lower()
    assert "http" not in text and "token" not in text


def test_the_proxy_probe_carries_the_feeds_view(monkeypatch):
    target = next(t for t in status.component_targets() if t["kind"] == "proxy")
    out = status._probe_one(target, proxy_health=_feeds_health())
    assert out["feeds"]["off"] is False


def test_status_feeds_show_fallbacks_and_bad_greeks():
    """Final review: per-request fallbacks and Schwab's bad-Greeks chains are
    what shadow and on are watched for (flapping)."""
    h = _feeds_health(router={"owners": {}, "switches": {},
                              "fallbacks": {"SPY": 3, "XLE": 0}},
                      health={"schwab": {"down": False, "reason": None,
                                         "bad_greeks_events": 4},
                              "tastytrade": {"reason": None}},
                      health_dropped=2)
    view = status.feeds_view(h)
    text = _text(view)
    assert "Fallbacks: SPY 3" in text and "XLE" not in text.split("Fallbacks:")[1].split("\n")[0]
    assert "Schwab bad Greeks: 4 chains" in text
    assert "Health checks skipped: 2" in text
    tones = {r["label"]: r["tone"] for r in view["rows"]}
    assert tones["Fallbacks"] == "warn" and tones["Schwab bad Greeks"] == "warn"


def test_status_feeds_quiet_when_nothing_flapped():
    text = _text(status.feeds_view(_feeds_health()))
    assert "Fallbacks" not in text and "bad Greeks" not in text
    assert "skipped" not in text


def test_status_shows_futures_lines():
    view = status.feeds_view(_feeds_health(futures={
        "/ES": {"state": "subscribed", "centre": 7370.0, "contracts": 412,
                "front": "/ESH7"},
        "/NQ": {"state": "waiting", "centre": None, "contracts": 0,
                "front": "/NQH7"},
        "/XX": {"state": "off", "centre": None, "contracts": 0, "front": None},
        "/YY": "junk"}))
    text = _text(view)
    assert "Futures /ES: subscribed · strikes centred on 7,370.00 · 412 contracts" in text
    assert "Futures /NQ: waiting" in text
    assert "/XX" not in text and "/YY" not in text      # off and garbled drop out
    tones = {r["label"]: r["tone"] for r in view["rows"]}
    assert tones["Futures /ES"] == "pos" and tones["Futures /NQ"] == "warn"


# ── the tastytrade card ──────────────────────────────────────────────────────
def test_tastytrade_card_up_says_what_it_carries():
    got = status.tasty_status(_feeds_health(feed={"connected": True, "sessions": [
        {"id": 0, "connected": True, "used": 15508, "waiting": 0},
        {"id": 1, "connected": True, "used": 15505, "waiting": 0},
        {"id": 2, "connected": False, "used": 0, "waiting": 0}]}))
    assert got["up"] is True
    assert got["detail"] == ("mode on · signed in · 2 connections · "
                             "31,013 subscriptions")


def test_tastytrade_card_counts_a_lost_connection_and_what_is_unsent():
    got = status.tasty_status(_feeds_health(feed={"connected": True, "sessions": [
        {"id": 0, "connected": True, "used": 1000, "waiting": 400},
        {"id": 1, "connected": False, "used": 500, "waiting": 500}]}))
    assert got["up"] is True
    assert "1 of 2 connections" in got["detail"]
    assert "900 still being sent" in got["detail"]


def test_tastytrade_card_down_gives_the_reason():
    down = [({"auth": {"ok": False, "reason": "access: HTTP 401"}}, "HTTP 401"),
            ({"feed": {"connected": False, "sessions": []}}, "no streaming"),
            ({"health": {"tastytrade": {"reason": "no data for XLE for 44 s"}}},
             "no data for XLE")]
    for over, words in down:
        got = status.tasty_status(_feeds_health(**over))
        assert got["up"] is False and words in got["detail"]
        assert status.overall_status([{"label": "tastytrade", **got}])["down"]


def test_tastytrade_card_says_when_the_credentials_are_refused():
    got = status.tasty_status(_feeds_health(auth={
        "ok": False, "stopped": True, "next_try_in_sec": None,
        "reason": "access: HTTP 400, Grant deactivated"}))
    assert got["up"] is False
    assert got["detail"] == (
        "tastytrade refused the credentials (HTTP 400, Grant deactivated). No more "
        "automatic tries: replace them on the server, then restart the gateway")


def test_tastytrade_card_off_or_unreadable_is_not_a_fault():
    for health, word in (({"up": True}, "Off"),
                         ({"up": True, "feeds": {"mode": "off"}}, "Off"),
                         ({"up": True, "feeds": {"mode": "on", "error": "x"}}, "Unknown"),
                         ({"up": True, "feeds": {"mode": "on"}}, "Unknown"),
                         ({"up": False}, "Unknown"), (None, "Unknown")):
        got = status.tasty_status(health)
        assert got["up"] is None and got["word"] == word, health


def test_tastytrade_probe_uses_the_shared_proxy_answer(monkeypatch):
    monkeypatch.setattr(status.proxy, "health",
                        lambda: pytest.fail("a second /health call"))
    target = _target("tastytrade", "tasty")
    assert status._probe_one(target, proxy_health=_feeds_health())["up"] is True
    assert status.restart_spec(target) is None


# ── restarting the tastytrade feed ───────────────────────────────────────────
_TASTY_DOWN = {"key": "tastytrade", "label": "tastytrade API", "tier": "Tier 1",
               "kind": "tasty", "url": "http://127.0.0.1:8100/health",
               "up": False, "detail": "sign-in failing: access: HTTP 503"}


def test_the_feed_restart_is_offered_only_while_it_runs(monkeypatch):
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    assert status.feed_restartable(_TASTY_DOWN)
    assert status.feed_restartable({**_TASTY_DOWN, "up": True})
    assert not status.feed_restartable({**_TASTY_DOWN, "up": None, "word": "Off"})
    assert not status.feed_restartable(_SWEEP[1]), "the proxy is not a feed"
    monkeypatch.setattr(status, "OWNS_PROXY", False)
    assert not status.feed_restartable(_TASTY_DOWN), "a borrowed proxy's feed"


def _restart_feed_answering(monkeypatch, answer):
    monkeypatch.setattr(status, "OWNS_PROXY", True)
    said, calls = _said(monkeypatch), []
    monkeypatch.setattr(status.proxy, "restart_tastytrade",
                        lambda: calls.append(1) or answer)
    monkeypatch.setattr(status, "_do_restart",
                        lambda _t: pytest.fail("restarted a systemd unit"))
    host = _render_status(monkeypatch, results=[_TASTY_DOWN])
    _run_timer(host, "_refresh")
    _click(host, "Restart")
    dlg = _dialog_with("Restart now")
    assert status.RESTART_FEED_BODY in [str(e.text) for e in _labels(dlg)]
    assert not calls, "it restarted before anyone confirmed"
    _confirm(dlg)
    assert [s for s in _scrims(host) if s.visible], "nothing shows the wait"
    _run_timer(host.client.layout, "_restart_feed")
    assert calls == [1]
    assert not [s for s in _scrims(host) if s.visible], "the wait never ended"
    assert kit.toast_args(*said[-1])        # a kind the kit really has
    return said


def test_restarting_the_feed_reports_success(monkeypatch):
    said = _restart_feed_answering(monkeypatch, (True, ""))
    assert said[-1] == ("ok", status.RESTART_FEED_DONE)


def test_restarting_the_feed_says_why_it_failed(monkeypatch):
    said = _restart_feed_answering(monkeypatch, (False, "HTTP 503"))
    assert said[-1][0] == "error" and "HTTP 503" in said[-1][1]


# --- the intraday copy's line -------------------------------------------------
_COPY_SUMMARY = "last copy 14:55, standby has it to 14:55, Drive 14:00"


def _copy_view(**over):
    now = _dt.datetime.now().isoformat(timespec="seconds")
    return {"mode": "on", "state": "ok", "summary": _COPY_SUMMARY,
            "checked_at": now, "fresh_for_min": 30, "problem": None, **over}


def _copy_row(monkeypatch, view):
    """The rendered line's texts and its dot's colour, over a fake bus."""
    from nicegui import ui
    from shared.bus.client import reset_fake_bus
    reset_fake_bus()
    status.bus_client.reset()      # its client holds the old store
    if view is not None:
        status.bus_client.bus().cache_set("cache:system:intraday_copy", view)
    host = _render_status(monkeypatch)
    _run_timer(host, "_refresh")
    (label,) = [e for e in _labels(host) if e.text == "Intraday copy"]
    row = label.parent_slot.parent
    (dot,) = [e for e in row.descendants() if isinstance(e, ui.icon)]
    return [e for e in _labels(row)], dot._props["color"]


def test_intraday_line_when_healthy(monkeypatch):
    labels, dot = _copy_row(monkeypatch, _copy_view())
    assert labels[1].text.startswith(f"on · {_COPY_SUMMARY} · checked ")
    assert len(labels) == 2 and dot == "positive"


def test_intraday_line_when_behind(monkeypatch):
    said = "the standby has not pulled since 10:15"
    labels, dot = _copy_row(monkeypatch,
                            _copy_view(state="problem", problem=said))
    assert labels[2].text == said
    assert status.theme.TXT_WARN.split()[0] in labels[2].classes
    assert dot == "negative"


@pytest.mark.parametrize("view", [None, "off"])
def test_intraday_line_when_off_or_absent(monkeypatch, view):
    if view == "off":
        view = _copy_view(mode="off", state="off", summary="off")
    labels, dot = _copy_row(monkeypatch, view)
    assert [e.text for e in labels] == ["Intraday copy", "off"]
    assert dot == "grey"


def test_intraday_line_dates_a_check_from_another_day():
    now = _dt.datetime(2026, 8, 18, 11, 0)
    line = status.intraday_line(
        {"mode": "measure", "state": "warning", "summary": "x",
         "checked_at": "2026-08-14T15:00:00", "fresh_for_min": 10000}, now)
    assert line == {"state": "warning", "text": "measuring · x · checked Fri 15:00",
                    "problem": ""}


@pytest.mark.parametrize("over", [{}, {"mode": "off", "state": "off",
                                      "summary": "off"}])
def test_a_reading_that_is_too_old_says_the_check_stopped(over):
    now = _dt.datetime(2026, 8, 18, 11, 0)
    view = _copy_view(checked_at="2026-08-18T10:15:00", **over)
    line = status.intraday_line(view, now)
    assert line["state"] == "warning"
    assert line["problem"] == "not checked since 10:15: the check itself has stopped"
    assert "checked 10:15" not in line["text"]


def test_a_reading_within_its_time_is_left_alone():
    now = _dt.datetime(2026, 8, 18, 11, 0)
    line = status.intraday_line(_copy_view(checked_at="2026-08-18T10:30:00"), now)
    assert line["state"] == "ok" and line["problem"] == ""


@pytest.mark.parametrize("over", [{"checked_at": None}, {"fresh_for_min": None}])
def test_a_reading_of_unknown_age_is_not_healthy(over):
    line = status.intraday_line(_copy_view(**over), _dt.datetime.now())
    assert line["state"] == "warning"
    assert "the check itself has stopped" in line["problem"]
