"""The public site's menu off the site's own pages (``shared/site_nav.py``):
on the live screens, and inside the documents the site frames.

Three promises: the menu IS the site's menu (taken from blog.html, styled by
the site's own declarations); every address in it is a page on the public site
-- save its one Go to App button, which is exactly the website's Desk, and
never the private app's; and a framed document shows ONE logo whether it is
framed or opened on its own.
"""
import datetime as dt
import html
import json
import pathlib
import re
import subprocess
import sys

import pytest

import repo_paths
from shared import site_nav

_SITE = pathlib.Path(repo_paths.SITE_ROOT)
_HOST = repo_paths.SITE_HOST


_APP = f"https://{repo_paths.LIVE_HOST}/desk"


def _hrefs(markup):
    return re.findall(r'href="([^"]*)"', markup)


def _site_hrefs(markup):
    """Every address but the Go to App button's."""
    return [h for h in _hrefs(markup) if h != _APP]


def test_the_menu_is_built_from_the_sites_own_page():
    nav = site_nav.site_nav_html("The Desk")
    assert nav, "the site's menu could not be read -- every other test is vacuous"
    assert 'class="ns-lockup"' in nav and 'class="ns-mark"' in nav
    assert 'class="ns-brand"' in nav


def test_every_address_is_a_page_on_the_public_site():
    hrefs = _site_hrefs(site_nav.site_nav_html("The Desk"))
    assert len(hrefs) >= 5, hrefs
    for href in hrefs:
        assert href.startswith(f"https://{_HOST}/"), href
        assert repo_paths.LIVE_HOST not in href, href
        assert not href.startswith(f"https://app."), href


def test_the_menu_button_goes_to_the_app():
    """The Live Desk button became Go to App (2026-12-05): the website's Desk,
    whose own menu reaches every screen the Live Desk grid did."""
    assert site_nav.APP_URL == _APP
    nav = site_nav.site_nav_html("The Desk")
    button = re.search(r'<a class="btn btn-primary" href="([^"]*)"[^>]*>([^<]+)</a>', nav)
    assert button and button.groups() == (_APP, "Go to App")
    assert _hrefs(nav).count(_APP) == 1
    assert "live.html" not in nav


def test_the_logo_goes_to_the_home_page():
    nav = site_nav.site_nav_html("The Desk")
    lockup = re.search(r'<a class="ns-lockup" href="([^"]*)"', nav)
    assert lockup and lockup.group(1) == f"https://{_HOST}/"


def test_every_address_resolves_to_a_page_the_site_ships():
    for href in _site_hrefs(site_nav.site_nav_html("The Desk")):
        page = href[len(f"https://{_HOST}/"):].partition("#")[0] or "index.html"
        assert (_SITE / page).is_file(), href


def test_no_item_is_marked_unless_one_is_asked_for():
    """The Live Desk was the item a live screen marked; it is gone, and a live
    screen is in the app, which is no item of the site's menu."""
    assert 'aria-current' not in site_nav.site_nav_html("The Desk")


def test_the_menu_is_not_pinned_over_the_screen():
    assert "ns-nav-sticky" not in site_nav.site_nav_html("The Desk")


def test_the_screen_is_named_in_the_sites_breadcrumb_escaped():
    nav = site_nav.site_nav_html("Sector & Industry")
    assert f'<span class="ns-crumb">{html.escape("Sector & Industry")}</span>' in nav
    assert nav.index("ns-crumb") < nav.index("ns-spacer"), "the name must follow the logo"
    assert "ns-crumb" not in site_nav.site_nav_html("")


@pytest.mark.parametrize("host", ["", "localhost", "evil.com/x", "a b.co", "x.co:8100"])
def test_a_bad_host_draws_no_menu(host):
    assert site_nav.site_nav_html("The Desk", site_host=host) == ""


def _page_with(tmp_path, nav):
    page = tmp_path / "blog.html"
    page.write_text(f"<html><body>{nav}</body></html>", encoding="utf-8")
    return page


_NAV = ('<nav class="ns-nav" aria-label="Site">'
        '<a class="ns-lockup" href="{first}">x</a>'
        '<span class="ns-spacer"></span>'
        f'<a class="btn" href="{_APP}">Go to App</a></nav>')


@pytest.mark.parametrize("href", [
    "https://app.neuralstrike.co/settings", "//evil.com/x.html", "../index.html",
    "javascript:alert(1)", "/index.html", "#top", "blog/x/index.html",
    f"https://{repo_paths.LIVE_HOST}/settings", f"https://{repo_paths.LIVE_HOST}/",
    f"http://{repo_paths.LIVE_HOST}/desk", f"{_APP}?x=1"])
def test_a_menu_holding_anything_but_a_plain_site_page_is_refused(tmp_path, href):
    page = _page_with(tmp_path, _NAV.replace("{first}", href))
    assert site_nav.site_nav_html("The Desk", page=page) == ""


def test_a_plain_menu_in_a_scratch_page_is_accepted(tmp_path):
    """The partner of the refusal above: without it the refusal could pass on a
    builder that refuses everything."""
    page = _page_with(tmp_path, _NAV.replace("{first}", "index.html"))
    assert site_nav.site_nav_html("The Desk", page=page)


def test_site_links_follow_the_menu_in_order():
    """The site's links as data, for the app frame the live screens wear: the
    same menu the site's pages carry, so the two cannot drift apart."""
    links = site_nav.site_links()
    assert [label for label, _url in links] == [
        "Home", "Market report", "Trade ideas", "Blog", "Glossary", "Community"]
    site = f"https://{_HOST}/"
    for _label, url in links:
        assert url.startswith(site), url
    assert dict(links)["Home"] == site
    assert dict(links)["Community"] == f"{site}#community"


def test_site_links_leave_out_go_to_app():
    """The rows sit in the website's own menu: its reader is in the app."""
    assert all(url != _APP for _label, url in site_nav.site_links())


def test_site_links_are_empty_when_the_menu_cannot_be_read(tmp_path):
    assert site_nav.site_links(page=tmp_path / "missing.html") == []


def test_site_links_refuse_a_menu_with_a_foreign_address(tmp_path):
    page = _page_with(tmp_path, _NAV.replace("{first}", "https://evil.example/x"))
    assert site_nav.site_links(page=page) == []


def test_site_links_accept_a_plain_scratch_menu(tmp_path):
    """The partner of the refusal above."""
    page = _page_with(tmp_path, _NAV.replace("{first}", "index.html"))
    assert site_nav.site_links(page=page) == [("Home", f"https://{_HOST}/")]


def test_site_links_refuse_a_bad_host():
    assert site_nav.site_links(site_host="not a host") == []


def test_two_menus_or_none_draws_no_menu(tmp_path):
    one = _NAV.replace("{first}", "index.html")
    assert site_nav.site_nav_html("x", page=_page_with(tmp_path, one + one)) == ""
    assert site_nav.site_nav_html("x", page=_page_with(tmp_path, "<p>no menu</p>")) == ""
    assert site_nav.site_nav_html("x", page=tmp_path / "missing.html") == ""


# --- the styling is the site's own -------------------------------------------

def _rules(css):
    """``{selector: {property: value}}`` for each selector's FIRST rule."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@import[^;]*;", "", css)   # nocturne.css's own imports
    out = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sel = " ".join(sel.split())
        decls = {}
        for part in body.split(";"):
            prop, sep, value = part.partition(":")
            if sep:
                decls[prop.strip()] = " ".join(value.split())
        out.setdefault(sel, decls)
    return out


_SITE_CSS = _rules((_SITE / "assets" / "site.css").read_text(encoding="utf-8"))
_NOCTURNE = _rules((_SITE / "assets" / "nocturne.css").read_text(encoding="utf-8"))
_TOKENS = _rules((_SITE / "assets" / "tokens.css").read_text(encoding="utf-8"))
_OURS = _rules(site_nav.SITE_NAV_CSS)

_FROM_SITE = (".ns-nav", ".ns-spacer", ".ns-brand", ".ns-brand .ns-brand-b",
              ".ns-lockup", ".ns-mark", ".ns-mark-rule", ".ns-mark-fig", ".ns-crumb",
              ".ns-navlink", ".ns-navlink:hover", '.ns-navlink[aria-current="page"]',
              "a", "a:hover", ".ns-navlink.ns-has-new", ".ns-new")
_FROM_NOCTURNE = (".btn", ".btn-primary", ".btn-primary:hover", ".btn-primary:active")


@pytest.mark.parametrize("selector", _FROM_SITE)
def test_each_menu_rule_matches_site_css(selector):
    assert _OURS[f".ns-site-bar {selector}"] == _SITE_CSS[selector], selector


@pytest.mark.parametrize("selector", _FROM_NOCTURNE)
def test_each_button_rule_matches_nocturne(selector):
    assert _OURS[f".ns-site-bar {selector}"] == _NOCTURNE[selector], selector


def test_the_tokens_are_the_sites_tokens():
    ours = {k: v for k, v in _OURS[".ns-site-bar"].items() if k.startswith("--")}
    # tokens.css holds the colour and font tokens (generated from the app's
    # theme.toml, audit UI-03), nocturne.css the spacing and radii, and
    # site.css's own :root the menu's (--ns-nav-pad, which the hero reads too).
    root = {**_TOKENS[":root"], **_NOCTURNE[":root"], **_SITE_CSS[":root"]}
    assert ours, "no tokens were read -- this would be vacuous"
    for name, value in ours.items():
        assert root.get(name) == value, name


def test_the_menu_carries_the_apps_accent_not_the_old_violet():
    tokens = _OURS[".ns-site-bar"]
    assert tokens["--color-accent"] == _TOKENS[":root"]["--color-accent"]
    assert "#9184d9" not in site_nav.SITE_NAV_CSS.lower()


def test_an_unreadable_tokens_file_gives_an_empty_block(tmp_path):
    assert site_nav._token_block(tmp_path / "none.css") == ""


def test_a_tokens_file_without_a_root_block_gives_an_empty_block(tmp_path):
    f = tmp_path / "tokens.css"
    f.write_text("body { color: red; }", encoding="utf-8")
    assert site_nav._token_block(f) == ""


def test_the_menu_loads_no_google_font():
    assert not hasattr(site_nav, "FONT_HEAD_HTML")
    assert "fonts.googleapis.com" not in site_nav.SITE_NAV_CSS


def test_every_token_the_menu_uses_is_defined():
    used = set(re.findall(r"var\((--[a-z0-9-]+)\)", site_nav.SITE_NAV_CSS))
    defined = {k for k in _OURS[".ns-site-bar"] if k.startswith("--")}
    assert used <= defined, sorted(used - defined)


def test_the_menu_wraps_where_the_site_menu_wraps():
    site = (_SITE / "assets" / "site.css").read_text(encoding="utf-8")
    assert "@media (max-width: 960px)" in site
    assert "@media (max-width: 960px)" in site_nav.SITE_NAV_CSS


def test_current_marks_the_section_asked_for():
    nav = site_nav.site_nav_html(current=site_nav.BLOG)
    assert nav.count('aria-current="page"') == 1
    assert f'href="https://{_HOST}/blog.html" aria-current="page"' in nav


# --- the bar inside a framed document ------------------------------------------

_DOC = ("<!doctype html><html><head><title>t</title><style>body{padding:0 20px}</style>"
        "</head>\n<body class=\"x\">\n<header><div class=\"lockup\"><svg></svg>"
        "<span>NeuralStrike</span></div><span>Oct 29</span></header><h1>Headline</h1>"
        "</body></html>")


def test_a_document_gains_the_bar_at_the_top_of_its_body():
    out = site_nav.inject_into_document(_DOC, current=site_nav.REPORT)
    body = out[out.index("<body"):]
    bar = f'<div class="ns-site-bar ns-doc-bar" id="{site_nav.FRAMED_ID}">'
    assert body.index(bar) < body.index("<header>"), "the bar must come first"
    assert f'href="https://{_HOST}/report.html" aria-current="page"' in out
    assert f'<a class="ns-lockup" href="https://{_HOST}/"' in out, "the logo must go home"


def test_the_stylesheet_goes_in_the_head():
    out = site_nav.inject_into_document(_DOC, current=site_nav.REPORT)
    assert out.index(site_nav.DOCUMENT_CSS) < out.index("</head>")


def test_the_documents_own_logo_is_hidden_and_the_bar_hides_when_framed():
    css = site_nav.DOCUMENT_CSS
    assert ".lockup { visibility: hidden !important; }" in css
    assert f".ns-site-bar.ns-doc-bar:target {{ display: none; }}" in css
    assert site_nav.framed_src("reports/latest.html") == "reports/latest.html#ns-framed"
    # The injected bar's own lockup is .ns-lockup, which that rule does not match.
    assert 'class="lockup"' not in site_nav.site_nav_html(current=site_nav.BLOG)


def test_the_bar_takes_the_sites_own_font_files_by_root_path():
    """A Blog entry's policy allows fonts from the site's origin only."""
    urls = re.findall(r'url\("([^"]+)"\)', site_nav.DOCUMENT_CSS)
    assert urls and all(u.startswith("/assets/fonts/") for u in urls), urls
    assert '"NS Site Plex"' in site_nav.DOCUMENT_CSS
    assert '"NS Site Brand"' in site_nav.DOCUMENT_CSS
    for url in urls:
        assert (_SITE / url.lstrip("/")).is_file(), url


def test_injecting_twice_changes_nothing():
    once = site_nav.inject_into_document(_DOC, current=site_nav.BLOG)
    assert once != _DOC
    assert site_nav.inject_into_document(once, current=site_nav.BLOG) == once


@pytest.mark.parametrize("doc", ["", "<p>no head or body</p>", "<html><body></body></html>",
                                 "<body></body><head></head>", None])
def test_a_document_it_cannot_place_the_bar_in_is_left_alone(doc):
    assert site_nav.inject_into_document(doc, current=site_nav.BLOG) == doc


def test_a_document_is_left_alone_when_the_menu_cannot_be_built(tmp_path):
    """Never hide a document's logo without giving it the site's."""
    out = site_nav.inject_into_document(_DOC, current=site_nav.BLOG,
                                        page=tmp_path / "missing.html")
    assert out == _DOC


# repo_paths is imported BEFORE the baseline: what it pulls in (tzdata, for
# its Central-clock check on Windows) is its own, not this module's.
_PROBE = """
import sys
import repo_paths
before = set(sys.modules)
import shared.site_nav
print("NEW:" + ",".join(sorted(set(sys.modules) - before)))
"""


def test_it_imports_nothing_but_the_stdlib_and_repo_paths():
    """Tier 1 imports this module (the live screens' header)."""
    root = pathlib.Path(repo_paths.REPO_ROOT)
    r = subprocess.run([sys.executable, "-c", _PROBE], cwd=root,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    new = set(filter(None, r.stdout.strip()[len("NEW:"):].split(",")))
    ours = {m for m in new if m.split(".")[0] in ("shared", "services", "webgui",
                                                  "repo_paths", "requests", "redis")}
    assert ours == {"shared", "shared.site_nav"}, sorted(ours)
    third_party = {m for m in new - ours
                   if m.split(".")[0] not in sys.stdlib_module_names
                   and not m.startswith("_sysconfigdata")}
    assert not third_party, sorted(third_party)


# ── page_parts: what a generated page takes from a tracked one ──────────────

def test_page_parts_reads_the_tracked_ideas_page():
    parts = site_nav.page_parts(_SITE, "ideas.html")
    assert parts is not None
    assert 'aria-current' in parts["nav"]
    assert any('assets/site.css' in link for link in parts["styles"])
    assert parts["icons"] and parts["footer"]


def test_page_parts_refuses_a_page_with_two_menus(tmp_path):
    nav = '<nav class="ns-nav">x</nav>'
    (tmp_path / "two.html").write_text(
        f'<link rel="icon" href="a.svg"><link rel="stylesheet" href="assets/site.css">'
        f'{nav}{nav}<footer class="ns-foot ns-live-foot">f</footer>', encoding="utf-8")
    assert site_nav.page_parts(tmp_path, "two.html") is None


def test_page_parts_of_a_missing_page_is_none(tmp_path):
    assert site_nav.page_parts(tmp_path, "nope.html") is None


# ── the "new" tag on Blog ────────────────────────────────────────────────────

_UTC = dt.timezone.utc
_AT = dt.datetime(2026, 11, 24, 15, 0, tzinfo=_UTC)


def _blog_list(tmp_path, body):
    path = tmp_path / "blog.json"
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return path


def test_blog_is_new_before_new_until_and_not_from_it(tmp_path):
    path = _blog_list(tmp_path, {"entries": [], "new_until": "2026-11-24T15:00:00+00:00"})
    assert site_nav.blog_is_new(_AT - dt.timedelta(seconds=1), path=path) is True
    assert site_nav.blog_is_new(_AT, path=path) is False
    assert site_nav.blog_is_new(_AT + dt.timedelta(days=1), path=path) is False


@pytest.mark.parametrize("body", [
    "", "not json", "[]", {"entries": []}, {"new_until": None}, {"new_until": 5},
    {"new_until": "soon"}, {"new_until": "2026-12-01T00:00:00"},   # no offset
])
def test_anything_but_a_readable_new_until_is_not_new(tmp_path, body):
    assert site_nav.blog_is_new(_AT, path=_blog_list(tmp_path, body)) is False


def test_no_list_at_all_is_not_new(tmp_path):
    assert site_nav.blog_is_new(_AT, path=tmp_path / "missing.json") is False


@pytest.fixture
def window_open(tmp_path, monkeypatch):
    monkeypatch.setattr(site_nav, "BLOG_LIST", _blog_list(
        tmp_path, {"entries": [], "new_until": "2999-01-01T00:00:00+00:00"}))


def test_the_tag_goes_on_the_blog_link_and_nothing_else(window_open):
    nav = site_nav.site_nav_html("The Desk", mark_new=True)
    assert nav.count(site_nav.NEW_BADGE_HTML) == 1
    link = re.search(r'<a [^>]*href="https://[^"]*/blog\.html"[^>]*>(.*?)</a>', nav, re.S)
    assert link, "no Blog link in the menu"
    assert link.group(1) == "Blog" + site_nav.NEW_BADGE_HTML
    assert 'class="ns-navlink ns-has-new"' in link.group(0)
    assert 'aria-label="Blog, new entry"' in link.group(0)


def test_no_tag_unless_asked(window_open):
    nav = site_nav.site_nav_html("The Desk")
    assert "ns-new" not in nav and "ns-has-new" not in nav


def test_no_tag_once_the_window_has_passed(tmp_path, monkeypatch):
    monkeypatch.setattr(site_nav, "BLOG_LIST", _blog_list(
        tmp_path, {"entries": [], "new_until": "2000-01-01T00:00:00+00:00"}))
    nav = site_nav.site_nav_html("The Desk", mark_new=True)
    assert 'class="ns-navlink' in nav and "ns-has-new" not in nav


def test_the_tag_keeps_the_current_page_mark_on_blog(window_open):
    nav = site_nav.site_nav_html(current=site_nav.BLOG, mark_new=True)
    link = re.search(r'<a [^>]*href="https://[^"]*/blog\.html"[^>]*>', nav).group(0)
    assert 'aria-current="page"' in link and "ns-has-new" in link


def test_a_document_never_carries_the_tag(window_open):
    """A document is built once and kept, so a tag in it would outlive its
    window: ``inject_into_document`` never asks for one."""
    doc = "<html><head></head><body><p>x</p></body></html>"
    out = site_nav.inject_into_document(doc, current=site_nav.REPORT)
    assert "ns-doc-bar" in out, "no bar was injected -- this would be vacuous"
    assert site_nav.NEW_BADGE_HTML not in out and 'class="ns-navlink ns-has-new"' not in out


def test_the_tag_is_the_option_signals_new_badge():
    """The same tag the app puts on an unseen signal (scanner.py _SYMBOL_SLOT):
    the word, the blue and the size."""
    scanner = (pathlib.Path(repo_paths.REPO_ROOT) / "webgui" / "pages" / "options"
               / "scanner.py").read_text(encoding="utf-8")
    slot = re.search(r'<q-badge v-if="props.row._new" label="(\w+)"\s+class="([^"]*)"', scanner)
    assert slot, "the scanner's new badge moved; re-read it"
    assert slot.group(1) == site_nav.NEW_TEXT
    assert "bg-[#1565c0]" in slot.group(2) and "text-[10px]" in slot.group(2)
    rule = _OURS[".ns-site-bar .ns-new"]
    assert rule["background"] == "#1565c0" and rule["font-size"] == "10px"


def test_the_tag_slopes_down_to_the_right_and_glows():
    rule = _OURS[".ns-site-bar .ns-new"]
    angle = re.fullmatch(r"rotate\((\d+(?:\.\d+)?)deg\)", rule["transform"])
    assert angle and 0 < float(angle.group(1)) < 45, rule["transform"]
    assert "ns-new-glow" in rule["animation"]
    assert "@keyframes ns-new-glow" in site_nav.SITE_NAV_CSS
    assert "prefers-reduced-motion" in site_nav.SITE_NAV_CSS


# ── the Desk's Trade idea button: is the newest idea still new? ─────────────
# The window is ideas.json's ``new_until``, stamped by
# services/options_svc/site_ideas.publish from ``[site] new_glow_min``.

def _ideas(tmp_path, body):
    path = tmp_path / "ideas.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


_T = dt.datetime(2026, 12, 7, 15, 0, tzinfo=dt.timezone.utc)


def test_an_idea_is_new_until_its_window_ends(tmp_path):
    path = _ideas(tmp_path, {"days": [], "new_until": "2026-12-07T15:10:00+00:00"})
    assert site_nav.ideas_are_new(_T, path=path)
    assert not site_nav.ideas_are_new(_T + dt.timedelta(minutes=10), path=path)


def test_no_window_is_never_new(tmp_path):
    """No file, no stamp, a stamp with no offset or a file that does not parse
    is the quiet answer: no glow."""
    assert not site_nav.ideas_are_new(_T, path=tmp_path / "missing.json")
    assert not site_nav.ideas_are_new(_T, path=_ideas(tmp_path, {"days": []}))
    assert not site_nav.ideas_are_new(
        _T, path=_ideas(tmp_path, {"new_until": "2026-12-07T15:10:00"}))
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert not site_nav.ideas_are_new(_T, path=bad)


def test_a_new_post_is_seen_without_a_restart(tmp_path):
    """The Desk asks every second, so the file is read again only when it
    changes, and a change is read."""
    import os
    path = _ideas(tmp_path, {"new_until": "2026-12-07T14:00:00+00:00"})
    assert not site_nav.ideas_are_new(_T, path=path)
    path.write_text(json.dumps({"new_until": "2026-12-07T15:10:00+00:00"}), encoding="utf-8")
    later = path.stat().st_mtime + 5
    os.utime(path, (later, later))
    assert site_nav.ideas_are_new(_T, path=path)


def test_the_ideas_page_address_is_on_the_site():
    assert site_nav.IDEAS_URL == f"https://{repo_paths.SITE_HOST}/ideas.html"


# ── the Trade idea button's second line: when the newest idea posted ────────
# ideas.json runs newest first: the first day, and that day's first idea.

def test_the_latest_idea_is_the_first_day_and_its_first_idea(tmp_path):
    path = _ideas(tmp_path, {"days": [
        {"date": "2026-12-04", "ideas": [{"time": "14:40"}, {"time": "13:40"}]},
        {"date": "2026-12-03", "ideas": [{"time": "14:40"}]}]})
    assert site_nav.latest_idea(path=path) == ("2026-12-04", "14:40")


def test_no_readable_idea_is_none(tmp_path):
    assert site_nav.latest_idea(path=tmp_path / "missing.json") is None
    assert site_nav.latest_idea(path=_ideas(tmp_path, {"days": []})) is None
    assert site_nav.latest_idea(
        path=_ideas(tmp_path, {"days": [{"date": "2026-12-04", "ideas": []}]})) is None
    assert site_nav.latest_idea(
        path=_ideas(tmp_path, {"days": [{"date": "x", "ideas": [{"time": "14:40"}]}]})) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert site_nav.latest_idea(path=bad) is None


def test_a_new_idea_is_read_without_a_restart(tmp_path):
    import os
    path = _ideas(tmp_path, {"days": [{"date": "2026-12-04", "ideas": [{"time": "13:40"}]}]})
    assert site_nav.latest_idea(path=path) == ("2026-12-04", "13:40")
    path.write_text(json.dumps({"days": [{"date": "2026-12-04",
                                          "ideas": [{"time": "14:40"}]}]}), encoding="utf-8")
    later = path.stat().st_mtime + 5
    os.utime(path, (later, later))
    assert site_nav.latest_idea(path=path) == ("2026-12-04", "14:40")
