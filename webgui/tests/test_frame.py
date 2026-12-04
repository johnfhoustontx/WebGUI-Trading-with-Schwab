"""The app's frame (``webgui/frame.py``): the rail, header and tab strip that
both Tier-1 processes build with (docs/plans/2026-12-04-one-site-design.md).

The private app's frame is pinned by ``test_shell.py``, which still reaches it
through ``main``; this file pins the seam itself and, from Task 3 on, the
frame's public mode.
"""
import ast
import pathlib

_WEBGUI = pathlib.Path(__file__).resolve().parents[1]


def test_logout_route_matches_the_login_page():
    import frame
    import login_page
    assert frame.LOGOUT_ROUTE == login_page.LOGOUT_ROUTE


_MOVED = (
    "OPTIONS_CHILDREN", "SENTIMENT_CHILDREN", "OPTIONS_RAIL", "MARKET_NEWS_CHILDREN",
    "STRATEGY_TOOLS_CHILDREN", "TRADE_CHILDREN", "FLAT_NAV", "MORE_CHILDREN",
    "SETTINGS_CHILDREN", "SYSTEM_RAIL", "SYSTEM_DANGER_ROUTE", "SYSTEM_SECTION",
    "_NAV_GROUPS", "_sec_group", "_sec_page", "NAV_SECTIONS", "_group_children",
    "_NAV_LABEL", "breadcrumb_trail", "nav_pin_tooltip", "window_title",
    "market_status_parts", "market_pill_parts", "mount_market_pill",
    "_PILL_REFRESH_SEC", "NAV_WIDTH_RAIL", "NAV_WIDTH_OPEN", "drawer_width",
    "_NAV_CSS", "_help_tooltip", "_count_badge", "_set_badge", "_alert_dot",
    "_set_alert", "_nav_icon", "_nav_section_header",
)


def test_main_reexports_the_moved_names():
    """Pages and tests have reached for these through ``main`` for months; the
    move must leave each one the SAME object there."""
    import frame
    import main
    for name in _MOVED:
        assert getattr(main, name) is getattr(frame, name), name


def test_the_market_hours_window_has_one_home():
    """The header pill (in the frame) and the scanner chime (in ``alerts``)
    read the same 08:00-15:00 CT gate, from a module the seam may import --
    ``alerts`` imports the scanner page, which the frame never may."""
    import alerts
    import market_hours
    assert alerts.in_market_hours is market_hours.in_market_hours
    assert alerts.CT is market_hours.CT
    tree = ast.parse((_WEBGUI / "market_hours.py").read_text(encoding="utf-8"))
    imported = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in (n.names if isinstance(n, ast.Import) else [n])}
    assert imported <= {"datetime", "zoneinfo", "shared"}, imported
