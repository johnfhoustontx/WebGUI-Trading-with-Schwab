"""The public site at neuralstrike.co, checked as a tree of files.

``deploy/caddy/tests/test_caddyfile.py`` asserts the EDGE serves this directory
and nothing above it. These tests assert what is IN it -- which the Caddy suite
cannot see, and which a browser only reveals to whoever looks at the live page.

Three failure modes motivate the file, all of them silent:

* **a renamed or missing image.** The pages reference images by path. Nothing breaks at deploy time; the page simply shows a broken image to
  every visitor until somebody scrolls to that screen.
* **a leaked reference to the app.** The public site must not name the app's
  hostname, its port, or a loopback address. The Caddy config is already pinned;
  the HTML was not.
* **an off-origin request creeping back.** The fonts are self-hosted precisely so the
  site calls nobody. The design's stylesheet shipped its own Google Fonts
  ``@import``, which is exactly how such a thing returns.

Run with ``.venv/bin/python -m pytest deploy/site``.
"""
import ast
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

import repo_paths  # noqa: E402

SITE = pathlib.Path(repo_paths.SITE_ROOT)

# ⚠ EVERY page belongs here. A page left out is not partially checked, it is
# UNCHECKED -- no link resolution, no app-host guard, no origin guard. The
# glossary shipped with none of them until it was added.
# live.html is not one: it is a forward to the app since 2026-12-05, checked
# on its own in section C4.
PAGES = ("index.html", "glossary.html", "report.html", "ideas.html",
         "blog.html")

# The site calls nobody. Empty on purpose, and widening it is a decision:
# every entry is a third party learning the IP of everyone who loads the page.
ALLOWED_ORIGINS: tuple[str, ...] = ()

# Where a visitor may be CHOOSING to go. Five are the community block on the
# landing page; the sixth is the public live origin, which the menu's Go to App
# button opens.
#
# ⚠ This is not the same permission as ALLOWED_ORIGINS above. A link is followed
# only when someone clicks it; an origin in that list is fetched on their behalf
# the moment the page loads. Adding to this list costs a visitor nothing until
# they act, which is why it may hold six entries while the other holds none.
# The live origin is here for exactly that reason: the menu LINKS to it and
# no page loads anything from it.
ALLOWED_OUTBOUND = (
    "https://discord.gg/",
    "https://t.me/",
    "https://x.com/",
    "https://www.facebook.com/",
    "https://www.instagram.com/",
    f"https://{repo_paths.LIVE_HOST}",
)

# References that are RUNTIME STATE rather than files in this repo, and so
# cannot be resolved on disk here.
#
# ⚠ An exemption, never a deletion of the check.
# `reports/`: the market reports are uploaded into the served
# root after each scheduled run and gitignored for the same promote reason. What
# pins those paths instead is test_the_report_page_frames_the_latest_report.
# `ideas/` too: the trade idea cards are written by services/options_svc/site_ideas.py
# after each post, and only ideas.js (never the markup) names a card.
# `blog/` last: each entry's page, its framed document, the typefaces and the
# entry sitemap are written by services/blog_svc/sitewriter.py when the operator
# publishes, and only blog.js (never the markup) names an entry. What pins those
# paths instead is test_the_blog_script_links_an_entry_where_the_service_writes_it
# and test_the_blog_script_and_the_service_agree_on_what_a_slug_is.
GENERATED_REF_PREFIXES = ("reports/", "ideas/", "blog/")


# Attributes that make the browser fetch something or follow somewhere.
REF_RE = re.compile(r'(?:href|src)="([^"]+)"')
# url(...) inside a stylesheet -- how the @font-face faces are reached.
CSS_URL_RE = re.compile(r'url\(["\']?([^)"\']+)["\']?\)')

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


def _text(name):
    return (SITE / name).read_text(encoding="utf-8")


def _markup(name):
    """The document with its comments removed.

    These files carry long explanatory comments that quote the very markup and
    CSS they are explaining -- ``<section class="ns-screen">``, the removed
    ``@import`` line. A structural check reading raw text counts those quotes as
    real, so structure is asserted against this and never against ``_text``.

    ⚠ The reverse holds for the leak checks: a hostname or a port sitting in a
    comment is still published to the internet, so those read ``_text``.
    """
    return HTML_COMMENT_RE.sub("", _text(name))


def _css(name):
    return CSS_COMMENT_RE.sub("", _text(name))


def _refs(text):
    """Every href/src in a document, in source order."""
    return REF_RE.findall(text)


@pytest.fixture(scope="module")
def pages():
    """Comment-free, because most assertions here are structural.
    The leak checks below deliberately re-read the raw file instead."""
    return {name: _markup(name) for name in PAGES}


# --- A. the tree is there at all --------------------------------------------

def test_every_page_exists():
    """Not vacuous: without this, a missing page makes the rest of this module
    silently assert nothing at all."""
    for name in PAGES:
        assert (SITE / name).is_file(), f"{name} is missing from {SITE}"


def test_the_placeholder_is_gone():
    """The one-pager this replaced was scaffolding with REPLACE-ME copy in it.
    Shipping that to the internet is the failure this catches."""
    for name in PAGES:
        assert "REPLACE-ME" not in _text(name), f"{name} still carries placeholder copy"


# --- B. every internal reference resolves -----------------------------------

def test_every_internal_reference_resolves_to_a_file(pages):
    """THE ONE THAT CATCHES A RENAMED SCREENSHOT.

    A broken href is invisible until a visitor clicks it and a broken <img> is
    invisible until one scrolls to it, so neither shows up in any other check
    here -- and by then it is on the public internet.

    ``GENERATED_REF_PREFIXES`` are skipped: those files are written on the
    serving box, not committed. See it for why, and for what pins them instead.
    """
    for name, text in pages.items():
        for ref in _refs(text):
            if ref.startswith(("#", "http://", "https://", "mailto:", "data:")):
                continue
            if ref.startswith(GENERATED_REF_PREFIXES):
                continue
            target = ref.split("#", 1)[0].split("?", 1)[0]
            # A leading "/" is root-absolute, and this site IS served at the
            # root -- `/favicon.ico` is a path browsers request by convention,
            # so it has to be declared that way rather than relatively.
            assert (SITE / target.lstrip("/")).is_file(), (
                f"{name} references missing {target}")


def test_the_stylesheets_own_urls_resolve():
    """The @font-face faces are reached from CSS, not from any page, so the
    check above cannot see them -- and a missing font degrades to system-ui,
    which looks *almost* right and so goes unnoticed."""
    for sheet in ("assets/site.css", "assets/nocturne.css"):
        for ref in CSS_URL_RE.findall(_css(sheet)):
            if ref.startswith(("http://", "https://", "data:", "#")):
                continue      # "#..." is an SVG fragment, checked just below
            assert (SITE / "assets" / ref).is_file(), f"{sheet} references missing {ref}"


def test_every_svg_fragment_the_css_paints_with_exists():
    """``fill: url(#id)`` names an element in the SAME DOCUMENT, not a file.

    The hero mark's rule is painted with a gradient defined inside that page's
    inline SVG, so the rule only works on a page that carries the gradient. A
    fragment that resolves nowhere does not error -- SVG paints the shape with
    NOTHING, and the element silently disappears.
    """
    frags = {r[1:] for r in CSS_URL_RE.findall(_css("assets/site.css"))
             if r.startswith("#")}
    assert frags, "no SVG fragments referenced; drop this test with them"
    for frag in frags:
        owners = [n for n in PAGES if f'id="{frag}"' in _markup(n)]
        assert owners, f"site.css paints with url(#{frag}), which no page defines"


def test_every_anchor_target_exists(pages):
    """An in-page link to a section that was renamed scrolls nowhere."""
    for name, text in pages.items():
        ids = set(re.findall(r'\bid="([^"]+)"', text))
        for ref in _refs(text):
            if ref.startswith("#") and len(ref) > 1:
                assert ref[1:] in ids, f"{name} links to #{ref[1:]}, which has no element"


# --- C. the Gallery, retired 2026-10-24 --------------------------------------

def test_the_gallery_is_retired_and_nothing_links_to_it(pages):
    """The Live Desk showed every published screen live, so the Gallery's
    pictures of the private app went, with the daily recapture behind them.
    Its address answers with a redirect to live.html (deploy/caddy, pinned in
    test_a_retired_page_redirects_to_its_replacement), which forwards to the
    app, so no page may link to it: a link would be a redirect on every click,
    and a sign the page is back."""
    assert not (SITE / "gallery.html").exists()
    assert not (SITE / "assets/gallery.js").exists()
    for name, text in pages.items():
        assert "gallery.html" not in text, f"{name} still links the Gallery"
    assert "gallery" not in _text("sitemap.txt")
    assert ".ns-gallery" not in _css("assets/site.css")


# --- C2. the mark, which exists in six copies -----------------------------

# The two optical sizes. LARGE is the site's nav and hero; SMALL is the favicon
# and the app's 28px header slot, drawn heavier so a 1-device-pixel rule
# survives at 16px. They are DIFFERENT DRAWINGS on purpose -- scaling one to
# both sizes is the mistake optical sizing exists to prevent.
MARK_LARGE = ("M20 11 L32 23 L44 11", "M20 53 L32 41 L44 53")
MARK_SMALL = ("M22 12 L32 23.5 L42 12", "M22 52 L32 41 L42 52")

MARK_LARGE_FILES = ("index.html", "report.html", "ideas.html", "blog.html",
                    "assets/mark.svg")
MARK_SMALL_FILES = ("assets/favicon.svg",)


def test_every_copy_of_the_mark_is_the_same_drawing():
    """THE MARK LIVES IN SIX FILES AND NOTHING MAKES THEM AGREE.

    It cannot be one shared file: an <img> gets no stylesheet, so the favicon,
    the social card and the app header need literal colours, while the site's
    nav and hero inline the geometry to take the page's accent from CSS. The
    duplication buys that, and this is the rent.

    A mark that drifts between surfaces does not look broken anywhere -- it
    looks slightly different in the tab than in the header, which nobody
    reports and everybody half-notices.
    """
    for name in MARK_LARGE_FILES:
        text = _text(name)
        for path_d in MARK_LARGE:
            assert path_d in text, f"{name} does not carry the large mark path {path_d!r}"
        for path_d in MARK_SMALL:
            assert path_d not in text, f"{name} carries the SMALL mark; it should be large"

    for name in MARK_SMALL_FILES:
        text = _text(name)
        for path_d in MARK_SMALL:
            assert path_d in text, f"{name} does not carry the small mark path {path_d!r}"


def test_the_apex_clears_the_rule():
    """THE GAP IS THE MEANING, and the first draw did not have one.

    The chevrons converge ON a level; they do not touch it. Drawn first with the
    apexes ~2 units off the rule, the stroke width closed the gap and the mark
    rendered as an X struck through -- a cancel icon. Every test passed; only
    the render showed it.

    Checked as arithmetic rather than by eye: apex + half the stroke width must
    stay clear of the rule's edge.
    """
    import re as _re
    for name, (rule_y, rule_h) in ((("assets/mark.svg"), (30.75, 2.5)),
                                   (("assets/favicon.svg"), (30.0, 4.0))):
        text = _text(name)
        paths = _re.findall(r'<path d="M\d+ [\d.]+ L32 ([\d.]+) L\d+ [\d.]+"[^>]*?'
                            r'stroke-width="([\d.]+)"', text, _re.S)
        assert len(paths) == 2, f"{name}: expected 2 chevrons, found {len(paths)}"
        for apex_s, w_s in paths:
            apex, half = float(apex_s), float(w_s) / 2
            if apex < rule_y:                      # the upper chevron
                clearance = rule_y - (apex + half)
            else:                                  # the lower one
                clearance = apex - half - (rule_y + rule_h)
            assert clearance >= 2.0, (
                f"{name}: a chevron clears the rule by only {clearance:.2f} units. "
                f"Below ~2 the stroke closes the gap and the mark reads as an X.")


def test_the_app_and_the_site_draw_the_same_mark():
    """The web GUI's header mark and the site's are one drawing in one palette
    since audit UI-03 (byte-identical copies, pinned in test_site_tokens.py);
    this keeps the SHAPE pinned to the geometry every other copy draws.

    ⚠ It takes the LARGE drawing. `.brand-mark` renders at 44px, which is well
    inside large territory; it shipped briefly with the small variant because a
    comment claimed the header slot was 28px and nobody measured it. At 44 the
    small variant's heavier strokes read as clumsy.
    """
    app = (pathlib.Path(repo_paths.REPO_ROOT) / "webgui/static/img/neuralstrike-mark.svg")
    assert app.is_file(), "the app's header mark is missing"
    text = app.read_text(encoding="utf-8")
    for path_d in MARK_LARGE:
        assert path_d in text, f"the app mark does not carry {path_d!r}"
    for path_d in MARK_SMALL:
        assert path_d not in text, (
            "the app mark uses the SMALL drawing, but it renders at 44px")


def test_the_social_card_exists_and_is_the_right_shape():
    """og:image is the brand's most-seen surface: every link pasted into Discord
    or Telegram renders from it. 1200x630 is what the crawlers expect, and the
    declared dimensions have to match the file or the card is letterboxed."""
    from struct import unpack
    png = pathlib.Path(SITE / "assets/social.png")
    assert png.is_file(), "no social card"
    head = png.read_bytes()[:24]
    # Bytes 1-3 of a PNG are the ASCII letters "PNG" -- checked that way
    # rather than against the full 8-byte signature, whose escapes have
    # been mangled by shell quoting three times in this session.
    # Bytes 1-3 of a PNG are the ASCII letters "PNG". Compared that way
    # rather than against the full 8-byte signature, whose escapes were
    # mangled by shell quoting three times while this was written.
    assert head[1:4] == b"PNG", "not a PNG"
    w, h = unpack(">II", head[16:24])
    assert (w, h) == (1200, 630), f"social card is {w}x{h}, expected 1200x630"

    page = _markup("index.html")
    assert f'content="{w}"' in page and f'content="{h}"' in page, (
        "og:image:width/height do not match the file")


def test_the_landing_page_declares_a_social_preview():
    """Without these every link to the site previews as a bare URL.

    ⚠ Matched as a WHOLE property value, closing quote included. A substring
    test cannot see `og:image` go missing, because `og:image:width` and
    `og:image:alt` both contain it -- the guard's first draft passed with the
    image tag deleted, which mutation testing caught and reading it did not.
    """
    for name in PAGES:      # every page since audit UI-17/22, not two of five
        page = _markup(name)
        for tag in ("og:type", "og:site_name", "og:title", "og:description",
                    "og:image", "og:url", "og:image:width", "og:image:height",
                    "og:image:alt", "twitter:card"):
            attr = "name" if tag.startswith("twitter:") else "property"
            assert page.count(f'{attr}="{tag}"') == 1, f"{name}: {tag} not exactly once"
        assert "https://neuralstrike.co/assets/social.png" in page, (
            "og:image must be absolute -- a crawler resolves it against nothing")
        url = re.search(r'property="og:url"\s+content="([^"]+)"', page).group(1)
        assert url in ("https://neuralstrike.co/", f"https://neuralstrike.co/{name}"), (
            f"{name}: og:url {url} is not this page")


def test_the_retired_tagline_is_gone():
    """\"AI option signals\" is the phrase every signal-selling account uses, and
    the site's own community section promises no signal-selling."""
    for name in PAGES:
        assert "AI option signals" not in _text(name), (
            f"{name} still carries the retired tagline")


def test_the_site_answers_the_icon_paths_browsers_ask_for_unprompted():
    """A BROWSER REQUESTS THESE WHETHER OR NOT THE PAGE MENTIONS THEM.

    The site declared only an SVG favicon, which Chrome, Firefox and Edge take
    happily. ⚠ Safari does not support SVG favicons at all: it falls back to
    ``/favicon.ico``, which this static tree answered with **404**, so the site
    had no icon there. And an iPhone home-screen shortcut asks for
    ``/apple-touch-icon.png`` -- without one it saves a screenshot thumbnail
    instead of the mark.

    Both live at the ROOT because that is where the request goes, declared or
    not. Checked as files on disk, since Caddy serves this tree literally.
    """
    for name in ("favicon.ico", "apple-touch-icon.png"):
        assert (SITE / name).is_file(), (
            f"/{name} is not in the served root; browsers asking for it get a 404")


def test_the_apple_touch_icon_is_opaque_and_full_bleed():
    """iOS masks the corners itself and composites onto BLACK.

    A transparent icon therefore shows black behind the mark, and a
    pre-rounded one shows its own corners inside Apple's squircle. 180x180 is
    what current iPhones request.
    """
    from struct import unpack

    png = SITE / "apple-touch-icon.png"
    head = png.read_bytes()[:26]
    # Bytes 1-3 of a PNG are the ASCII letters "PNG". Compared that way
    # rather than against the full 8-byte signature, whose escapes were
    # mangled by shell quoting three times while this was written.
    assert head[1:4] == b"PNG", "not a PNG"
    w, h = unpack(">II", head[16:24])
    assert (w, h) == (180, 180), f"apple-touch-icon is {w}x{h}, expected 180x180"
    colour_type = head[25]
    assert colour_type in (0, 2), (
        f"apple-touch-icon has an alpha channel (colour type {colour_type}); "
        f"iOS composites transparency onto black")


def test_the_favicon_ico_carries_the_small_sizes():
    """The point of the format is that the browser picks a size instead of
    scaling one bitmap. A single-size .ico is a .png with extra steps."""
    from PIL import Image

    with Image.open(SITE / "favicon.ico") as im:
        sizes = {tuple(s) for s in im.info.get("sizes", ())}
    for want in ((16, 16), (32, 32)):
        assert want in sizes, f"favicon.ico has no {want[0]}px entry; has {sorted(sizes)}"


def test_every_page_declares_all_three_icons():
    """One of the three is enough for any given browser, and no single one is
    enough for all of them."""
    for name in PAGES:
        markup = _markup(name)
        assert 'href="assets/favicon.svg"' in markup, f"{name} lost the SVG icon"
        assert 'href="/favicon.ico"' in markup, f"{name} lost the .ico fallback"
        assert 'rel="apple-touch-icon"' in markup, f"{name} lost the iOS icon"


# --- C3. the glossary, which has one source and two artifacts ---------------

GLOSSARY_MD = (pathlib.Path(repo_paths.REPO_ROOT)
               / "docs" / "manuals" / "glossary" / "glossary.md")


def _glossary_terms_from_source():
    """Every bolded term at the start of a definition line in the markdown."""
    md = GLOSSARY_MD.read_text(encoding="utf-8")
    return {m.group(1).strip() for m in
            re.finditer(r"^\*\*([^*]+)\*\*\s+[\u2014-]\s+", md, re.M)}


def _glossary_terms_on_page():
    """The rendered terms, UNESCAPED so they compare against the markdown.

    The page is correctly escaped -- "P&L attribution" ships as "P&amp;L
    attribution" -- so a raw string comparison reports a drift that is only the
    escaping. Normalising here rather than loosening the assertion keeps the
    test able to see a real divergence.
    """
    import html as _html

    return {_html.unescape(t) for t in
            re.findall(r"<dt>([^<]+)</dt>", _markup("glossary.html"))}


def test_the_site_glossary_carries_every_term_in_the_source():
    """ONE SOURCE, TWO ARTIFACTS, TWO DIFFERENT BUILDERS.

    ``docs/manuals/glossary/glossary.md`` feeds both the app's fifth manual
    (via ``build_docs.py``) and this site page (via a one-shot generator). Edit
    the markdown and rebuild only the manual, and the public page silently keeps
    saying the old thing -- with nothing failing, because each artifact is
    internally consistent.

    Compared as a SET of terms rather than byte-for-byte: the two renderings are
    deliberately different documents -- one is a printable reference, the other a
    web page with its own navigation -- so only the content they share can be
    pinned.
    """
    source = _glossary_terms_from_source()
    assert len(source) > 80, f"only {len(source)} terms parsed; the format changed"

    missing = source - _glossary_terms_on_page()
    assert not missing, (
        f"{len(missing)} term(s) in glossary.md are not on the site page — "
        f"run tools/generate_glossary_page.py. e.g. {sorted(missing)[:5]}")


def test_the_site_glossary_invents_nothing():
    """The other direction. A term on the page that is not in the source means
    the page was hand-edited, and the next regeneration will silently drop it."""
    source = _glossary_terms_from_source()
    extra = _glossary_terms_on_page() - source
    assert not extra, (
        f"the site glossary shows {len(extra)} term(s) absent from glossary.md; "
        f"a regeneration would lose them: {sorted(extra)[:5]}")


def test_the_glossary_is_a_definition_list_not_bold_paragraphs():
    """A glossary's shape IS a definition list, and that is what a screen reader
    announces and what find-in-page matches. Rendering it as paragraphs of
    <strong> loses both and looks identical."""
    page = _markup("glossary.html")
    assert page.count("<dt>") == page.count("<dd>"), "unbalanced <dt>/<dd>"
    assert page.count("<dt>") > 80, "the definitions are not marked up as terms"


def test_the_glossary_is_listed_as_a_manual_too():
    """It is a page on the site AND the app's fifth manual. The app registry is
    also the serving whitelist, so a built-but-unlisted manual is unreachable."""
    reg = (pathlib.Path(repo_paths.REPO_ROOT)
           / "webgui" / "pages" / "manuals.py").read_text(encoding="utf-8")
    assert '"glossary"' in reg, "the glossary is not registered in the app"
    built = (pathlib.Path(repo_paths.REPO_ROOT)
             / "docs" / "manuals" / "glossary" / "glossary.html")
    assert built.is_file(), "the glossary manual has not been built"


# --- C4. the Live Desk, retired 2026-12-05 ------------------------------------

# Where the menu's one button goes: the website's Desk, which wears the app's
# own menu, so every screen the old grid tiled is one click from it.
APP_URL = f"https://{repo_paths.LIVE_HOST}/desk"

# The grid's classes. Gone from the stylesheet with the page, or a later
# reader takes them for something a page still draws.
RETIRED_CLASSES = (".ns-desk-", ".ns-wall", ".ns-live-tile", ".ns-live-cap",
                   ".ns-live-group", ".ns-live-sub", ".ns-ico")


def test_the_live_desk_page_forwards_to_the_app():
    """live.html was the Live Desk: a grid of pictures of the public screens.
    The website now carries the app's menu, which reaches every one of them,
    so the page is a forward to the Desk. It stays a FILE because posts,
    bookmarks and search results link it, and a forward written here needs no
    change at the edge. Nothing on it runs, loads or is indexed."""
    markup = _markup("live.html")
    assert f'<meta http-equiv="refresh" content="0; url={APP_URL}">' in markup
    assert f'<link rel="canonical" href="{APP_URL}">' in markup
    assert f'<a href="{APP_URL}">' in markup, "no link for a browser that ignores the refresh"
    assert '<meta name="robots" content="noindex">' in markup
    for tag in ("<script", "<img", "<iframe", "<form"):
        assert tag not in markup, f"the forwarding page carries {tag}"
    assert repo_paths.APP_HOST not in _text("live.html")


def test_the_live_desk_grid_is_gone_and_nothing_links_the_forward():
    """The grid's script and its styles went with it, and no page links the
    forward: a link would be a second hop on every click."""
    assert not (SITE / "assets/live.js").exists()
    for name, text in ((n, _markup(n)) for n in PAGES):
        assert "live.html" not in text, f"{name} still links live.html"
    assert "live.html" not in _text("sitemap.txt")
    css = _css("assets/site.css")
    for cls in RETIRED_CLASSES:
        assert cls not in css, f"site.css still styles {cls}"


def test_the_menu_button_goes_to_the_app():
    """"Live Desk" became "Go to App" on 2026-12-05, on every page at once:
    the one primary button in the menu, and it opens the website's Desk."""
    for name in PAGES:
        buttons = re.findall(
            r'<a class="btn btn-primary" href="([^"]+)"[^>]*>([^<]+)</a>', _nav(name))
        assert buttons == [(APP_URL, "Go to App")], f"{name}: {buttons}"


from shared import site_nav  # noqa: E402 - the one disclaimer

FOOTER = f'<footer class="ns-foot ns-live-foot"> {site_nav.FOOTER_TEXT} </footer>'


def test_every_footer_carries_the_one_disclaimer_verbatim():
    """The 2026-09-26 rewrite reduced five phrasings of "paper only, no orders"
    to one sentence, reused byte-for-byte -- the same rule the app keeps in
    ``webgui/pages/copy.py``: two surfaces wording one condition differently
    read as a defect, not a style. report.html frames a document that carries
    its own footer, and the glossary is a reference page; the pages that make
    the claim make it identically."""
    for name in PAGES:      # all five since audit UI-17/22 (2026-12-06)
        markup = " ".join(_markup(name).split())
        assert markup.count("<footer") == 1, f"{name}: not exactly one footer"
        assert FOOTER in markup, f"{name} does not carry the one footer verbatim"


def test_the_footer_says_the_site_places_no_orders():
    """The owner's wording (2026-12-06): the private app can send live orders
    now, so the old "no orders are transmitted to any broker" would be false of
    the product. The sentence is about the SITE, which places none."""
    assert site_nav.DISCLAIMER == ("Educational and simulation software, not "
                                   "investment advice. This site places no orders.")
    for name in PAGES:
        assert "transmitted to any broker" not in _text(name), name
    css = _css("assets/site.css")
    assert "gl-foot" not in css, "the glossary's own footer class came back"
    for name in PAGES:      # the footer is styled by site.css alone
        assert not re.search(r"<footer[^>]*style=", _markup(name)), name


def test_the_app_is_the_primary_call_to_action():
    """One primary button in the home page's menu, and it is the way into the
    app -- structurally, on the class, rather than on copy a later edit would
    break.

    ⚠ Reads ``_markup``, not ``_text``: a comment that names an href while
    explaining the history would otherwise pass for the wrong reason."""
    nav = _nav("index.html")
    app = re.search(rf'<a[^>]*href="{re.escape(APP_URL)}"[^>]*>', nav)
    assert app, "no link to the app in the index nav"
    assert "btn-primary" in app.group(0), "Go to App is not the primary button"
    assert nav.count("btn-primary") == 1, "more than one primary button"


# --- D. the site never points at the app ------------------------------------

def test_no_page_names_the_app_host():
    """Noise reduction rather than a security control -- the subdomain is in
    Certificate Transparency regardless -- but the public face should not point
    at the door. The Caddy half of this is
    test_the_app_host_is_not_advertised_by_the_public_block.

    Reads the RAW file, comments included: a hostname sitting in a comment is
    served to the internet exactly like one in an href."""
    for name in PAGES:
        text = _text(name)
        assert repo_paths.APP_HOST not in text, f"{name} names {repo_paths.APP_HOST}"


def test_no_page_names_a_loopback_address_or_the_app_port():
    """Raw text again, for the reason above."""
    for name in PAGES:
        text = _text(name)
        assert "127.0.0.1" not in text, f"{name} names a loopback address"
        assert "localhost" not in text, f"{name} names localhost"
        assert str(repo_paths.NICEGUI_PORT) not in text, f"{name} names the app port"


# --- E. nothing off-origin --------------------------------------------------

def test_no_page_reaches_an_external_origin(pages):
    """The fonts are self-hosted so this site fetches nothing from anyone. An
    outbound LINK a visitor chooses to click is a different thing from a
    resource the page loads on their behalf, and only the latter is banned."""
    for name, text in pages.items():
        for ref in _refs(text):
            if not ref.startswith(("http://", "https://")):
                continue
            if ref.startswith(ALLOWED_OUTBOUND):
                continue
            assert ref.startswith(ALLOWED_ORIGINS or ("\0",)), (
                f"{name} loads or links {ref}, which is not an allowed origin")


def test_no_stylesheet_imports_a_remote_font():
    """The design system's sheet shipped with its own Google Fonts @import.
    Removing it is what makes the site call nobody; this is what keeps it
    removed when the sheet is next refreshed from the design bundle."""
    for sheet in ("assets/site.css", "assets/nocturne.css"):
        live = _css(sheet)
        # nocturne.css imports the site's own tokens.css and fonts.css (for
        # pages written before UI-03); any other @import may be remote.
        for target in re.findall(r"@import\s+([^;]+);", live):
            assert target.strip() in ('url("tokens.css")', 'url("fonts/fonts.css")'), (
                f"{sheet} imports {target}, which may be remote")
        for host in ("googleapis", "gstatic"):
            assert host not in live, f"{sheet} reaches {host}"
            # A commented-out URL is one uncomment away from being live again,
            # so it may only appear alongside a note saying it was REMOVED.
            if host in _text(sheet):
                assert "REMOVED" in _text(sheet), (
                    f"{sheet} mentions {host} without recording that it was removed")


def test_the_fonts_are_actually_present_and_are_woff2():
    """Self-hosting is only self-hosting if the files shipped. A woff2 whose
    bytes are an HTML error page renders as a silent fallback to system-ui."""
    fonts = sorted((SITE / "assets" / "fonts").glob("*.woff2"))
    assert fonts, "no self-hosted fonts, so the pages fall back to system-ui"
    for f in fonts:
        assert f.read_bytes()[:4] == b"wOF2", f"{f.name} is not a woff2 file"


def test_outbound_links_are_safe(pages):
    """A target=_blank without noopener hands the opened tab a handle on this
    one. Both community links open in a new tab."""
    for name, text in pages.items():
        for tag in re.findall(r"<a\b[^>]*>", text):
            if 'target="_blank"' in tag:
                assert "noopener" in tag, f"{name} has a target=_blank without noopener"


# --- F. the pages are real HTML ---------------------------------------------

def test_each_page_carries_its_own_content_without_scripting(pages):
    """The design's bundled build rendered a BLANK PAGE with JavaScript off --
    a ~700 KB runtime and no server-rendered markup. Rebuilding the pages was
    the whole point; this is the assertion that says so."""
    for name, text in pages.items():
        assert "<h1" in text or "<h2" in text, f"{name} has no heading in its source"
        assert "<nav" in text, f"{name} has no navigation in its source"


def test_no_page_carries_a_form_or_an_input(pages):
    """This tree is a file server. There is nowhere to POST, so a form could
    only lie about what it does with what it collects -- which is why the
    design's email capture was removed rather than pointed somewhere."""
    for name, text in pages.items():
        assert "<form" not in text, f"{name} has a form and no backend to receive it"
        assert "<input" not in text, f"{name} has an input and no backend to receive it"


def test_every_image_declares_its_size(pages):
    """Without width/height the page reflows as each screenshot arrives."""
    for name, text in pages.items():
        for tag in re.findall(r"<img\b[^>]*>", text):
            assert "width=" in tag and "height=" in tag, f"{name} has an unsized image: {tag[:70]}"
            assert "alt=" in tag, f"{name} has an image with no alt text: {tag[:70]}"


# --- C5. the market glow, which is decoration with a data dependency --------

GLOW_SCRIPTS = ('<script src="assets/market-clock.js" defer>',
                '<script src="assets/market-glow.js" defer>',
                '<script src="assets/blog-new.js" defer>')


def _scripts_besides_the_glow(markup):
    """Every <script> opening tag on a page except the menu's own three.

    The pages that pin "runs nothing" still pin it for everything else: the
    market glow (two files, for the Go to App button) and the "new" tag on Blog
    (one) are the scripts each page carries on purpose, because the menu is on
    every page, and the exception names the three files exactly rather than
    excusing anything under ``assets/``."""
    return [tag for tag in re.findall(r"<script\b[^>]*>", markup)
            if tag not in GLOW_SCRIPTS]


def test_the_live_link_can_be_glowed():
    """Structural: the CSS rule and the class the script toggles must agree.

    Two files that never import each other, joined by a string. Rename the
    class in one and the glow simply never appears -- there is no error, no
    console warning, and the button looks exactly like the un-glowed state it
    is supposed to leave when the market shuts.
    """
    css = _css("assets/site.css")
    assert ".ns-market-open" in css
    js = _text("assets/market-glow.js")
    assert "ns-market-open" in js, "the script and the stylesheet disagree on the class"


def test_the_glow_is_green():
    """The one thing the request actually specifies -- and it must assert the
    COLOUR, not merely that a glow exists.

    ⚠ This test shipped asserting only ``box-shadow or filter``, under this same
    name and docstring. A red glow would have passed it. That is worse than a
    weak test: the name and the docstring both promised the colour, so a reader
    would reasonably stop looking. Rewritten to read the hue it claims.

    The rule builds every shade from one ``--ns-open`` custom property, so the
    channel check has exactly one place to look -- and pinning the property
    rather than the literal means a re-theme that keeps the variable keeps the
    test honest.
    """
    css = _css("assets/site.css")
    rule = re.search(r"\.ns-market-open\s*\{[^}]*\}", css)
    assert rule, "no .ns-market-open rule to check"
    body = rule.group(0)
    assert "box-shadow" in body or "filter" in body, "the glow has no glow"

    hexes = re.findall(r"#([0-9a-fA-F]{6})", body)
    assert hexes, "the glow colour is not a hex literal this test can read"
    r, g, b = (int(hexes[0][i:i + 2], 16) for i in (0, 2, 4))
    assert g > r and g > b, (
        f"#{hexes[0]} is not green: red={r} green={g} blue={b}")


def test_the_glow_script_does_not_reach_off_origin():
    """The site makes zero third-party requests and that is pinned.

    ``test_no_page_reaches_an_external_origin`` reads the HTML and cannot see
    inside a script, which is the one place an off-origin fetch would now be
    easiest to add and hardest to notice.
    """
    for name in ("assets/market-glow.js", "assets/blog-new.js"):
        js = _text(name)
        assert "http://" not in js and "https://" not in js, name


def test_the_clock_data_loads_before_the_glow_logic():
    """ORDER IS THE WHOLE CONTRACT BETWEEN THE TWO FILES.

    ``market-clock.js`` is generated data and ``market-glow.js`` is the logic
    that reads ``window.NS_MARKET_CLOCK`` from it. Both are ``defer``, which
    runs them in DOCUMENT ORDER -- so listing the logic first leaves it reading
    an undefined global. It degrades silently by design (a missing clock must
    never break the page), which is exactly why nothing would report the swap:
    the button would simply never light up again.

    EVERY page, not only the home page: each carries the same menu button
    (Live Desk until 2026-12-05, Go to App since), and until 2026-10-20 only
    index.html loaded the scripts, so the button went dark the moment a
    visitor clicked anywhere else in the menu.
    """
    for name in PAGES:
        markup = _markup(name)
        srcs = [r for r in _refs(markup) if r.endswith(".js")]
        assert "assets/market-clock.js" in srcs, f"{name} does not load the clock data"
        assert "assets/market-glow.js" in srcs, f"{name} does not load the glow logic"
        assert srcs.index("assets/market-clock.js") < srcs.index("assets/market-glow.js"), (
            f"{name}: market-glow.js is loaded before the data it reads")
        for tag in re.findall(r"<script\b[^>]*>", markup):
            if "market-" in tag:
                assert "defer" in tag, (
                    f"{name}: {tag} is not deferred, so it runs before the nav exists")


def test_every_page_has_the_link_the_glow_selects():
    """The script finds its button with ``nav a.btn-primary`` and says nothing
    when there is none. A class, not the address: the button goes to the live
    origin, and a script naming an address is what the off-origin check above
    refuses."""
    assert "'nav a.btn-primary'" in _text("assets/market-glow.js")
    for name in PAGES:
        assert _nav(name).count('class="btn btn-primary"') == 1, (
            f"{name}: not exactly one primary menu button for the glow to light")


# --- C6. the "new" tag on the menu's Blog link --------------------------------

def test_every_page_loads_the_new_tag_script_deferred():
    """Every page carries the menu, so every page carries the tag. Deferred,
    or it runs before the menu it marks exists."""
    for name in PAGES:
        tags = [t for t in re.findall(r"<script\b[^>]*>", _markup(name)) if "blog-new" in t]
        assert tags == ['<script src="assets/blog-new.js" defer>'], name


def test_every_page_has_the_link_the_new_tag_selects():
    """The script finds Blog with ``nav a[href="blog.html"]`` and says nothing
    when there is none."""
    js = _text("assets/blog-new.js")
    assert "'nav a[href=\"blog.html\"]'" in js
    for name in PAGES:
        navs = re.findall(r"<nav\b.*?</nav>", _markup(name), re.S)
        assert any('href="blog.html"' in nav for nav in navs), name


def test_the_new_tag_script_and_the_stylesheet_and_the_live_menu_agree():
    """Three files joined by strings: the classes the script adds, the rules
    that draw them, and the classes the live screens' menu writes. Renamed in
    one, the tag silently never appears."""
    from shared import site_nav
    js, css = _text("assets/blog-new.js"), _css("assets/site.css")
    for cls in (site_nav.NEW_CLASS, site_nav.NEW_LINK_CLASS):
        assert f'"{cls}"' in js, cls
    assert ".ns-navlink.ns-has-new" in css and re.search(r"(^|\s)\.ns-new\s*\{", css, re.M)
    assert f'var TEXT = "{site_nav.NEW_TEXT}"' in js
    assert f'var LABEL = "{site_nav.NEW_LABEL}"' in js


def test_the_new_tag_script_reads_the_window_and_never_decides_it():
    """The window is ``blog.json``'s ``new_until``, decided by the blog
    writer. A number of hours here would be a second copy of the setting."""
    js = _text("assets/blog-new.js")
    assert 'fetch("blog.json"' in js and "new_until" in js
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js
    assert not re.search(r"\b48\b|3600|86400", js)


# --- G. the market report ----------------------------------------------------

def _nav(name):
    m = re.search(r"<nav\b.*?</nav>", _markup(name), re.S)
    assert m, f"{name} has no <nav>"
    return m.group(0)


def test_the_report_page_frames_the_latest_report():
    """report.html is a frame around ONE generated file, and the file name is the
    contract with the publisher that uploads it (tools outside this repo write
    ``reports/latest.html``). Renaming either side leaves a page that loads a
    404 inside a perfectly good nav, which no other test here would notice --
    the reference check skips ``reports/`` because the file is not committed."""
    markup = _markup("report.html")
    frames = re.findall(r"<iframe\b[^>]*>", markup)
    assert len(frames) == 1, f"report.html should frame exactly one document, has {len(frames)}"
    # The fragment hides the site bar the report carries for its own page
    # (shared/site_nav.py), so the frame shows one logo, this page's.
    assert 'src="reports/latest.html#ns-framed"' in frames[0]
    assert "title=" in frames[0], "the report frame has no accessible title"
    assert 'href="reports/latest.html"' in markup, (
        "no plain link to the report, so a reader whose frame fails has no way in")


def test_the_report_page_runs_nothing():
    """The frame scrolls on its own. A script here could only be something that
    crept in -- the same rule as every page's menu, and the same exception."""
    assert _scripts_besides_the_glow(_markup("report.html")) == []


def test_the_market_report_is_in_every_destination_nav():
    """The menu item IS the feature: a report page reachable only by typing its
    URL is not published. Scoped to the <nav>: a link buried in a paragraph is
    not navigation, and a whole-document search passes on body prose."""
    for name in ("index.html", "glossary.html"):
        assert 'href="report.html"' in _nav(name), f"{name}'s nav has no Market report link"
    for page in ("report.html", "ideas.html"):
        nav = _nav(page)
        for dest in ("glossary.html", "index.html"):
            assert f'href="{dest}"' in nav, f"{page}'s nav has no way to {dest}"
    assert 'href="report.html"' in _nav("ideas.html")


def test_the_published_reports_are_never_committed():
    """Uploads land in the served root on prod. Un-ignored, the first one dirties
    the checkout and the next promote refuses to run -- during the session the
    reports are being written for."""
    import subprocess

    probe = "deploy/site/reports/latest.html"
    res = subprocess.run(["git", "check-ignore", "-q", probe],
                         cwd=repo_paths.REPO_ROOT, capture_output=True)
    assert res.returncode == 0, f"{probe} is not gitignored"


def test_the_report_is_in_the_sitemap():
    assert "https://neuralstrike.co/report.html" in _text("sitemap.txt")


# --- F. the Tools menu, retired 2026-10-24 ----------------------------------
def test_no_page_carries_a_tools_menu():
    """The Tools dropdown listed the interactive public screens. The website's
    own menu lists them all now, so a second list here would be a second thing
    to keep in step: the menu reaches the live origin by its one button only."""
    for name in PAGES:
        nav = _nav(name)
        assert "ns-menu" not in nav and "<details" not in nav, f"{name} has a Tools menu"
        live = re.findall(rf'href="(https://{re.escape(repo_paths.LIVE_HOST)}[^"]*)"', nav)
        assert live == [APP_URL], f"{name}'s menu links {live}"
    assert ".ns-menu" not in _css("assets/site.css")


# ── Trade ideas (ideas.html + the home page strip) ──────────────────────────
def test_the_generated_trade_ideas_are_never_committed():
    """services/options_svc/site_ideas.py writes the cards and ideas.json into
    this served tree on prod after every post. Tracked, the first post would
    dirty prod's tree and tools/promote.sh refuses a dirty tree."""
    import subprocess
    root = pathlib.Path(repo_paths.REPO_ROOT)
    for rel in ("deploy/site/ideas/2026-09-29/1435-MU.png",
                "deploy/site/ideas/2026-09-29/1435-MU.webp",
                "deploy/site/ideas.json"):
        out = subprocess.run(["git", "check-ignore", "-q", rel], cwd=root)
        assert out.returncode == 0, f"{rel} is not gitignored"


def test_every_page_carries_the_same_menu():
    """ONE menu, the operator's rule (2026-09-29): every page's <nav> is
    byte-identical once ``aria-current`` is removed. Before it, six pages held
    six menus -- different order, each page leaving itself out, the glossary with
    no links at all, and the right-hand button "Live screens" on one page and
    "Back to overview" on the rest -- because each was hand-edited on its own."""
    def bare(name):
        return re.sub(r'\s+aria-current="page"', "", _nav(name))
    first = bare(PAGES[0])
    for name in PAGES[1:]:
        assert bare(name) == first, f"{name}'s menu differs from {PAGES[0]}'s"


def test_the_menu_marks_the_page_you_are_on_and_nothing_else():
    """The current page is MARKED, not left out -- the item stays where it
    always is, so the menu never shifts under the reader's hand."""
    for name in PAGES:
        marked = re.findall(r'href="([^"]+)"\s+aria-current="page"', _nav(name))
        assert marked == [name], f"{name} marks {marked}"


def test_the_home_strip_starts_hidden_and_the_script_fills_it():
    """The cards are generated state: on a fresh deploy, or before the first
    post, there is nothing to show -- so the strip ships HIDDEN and ideas.js
    unhides it only once it has a card. Never an empty frame on the landing page."""
    markup = _markup("index.html")
    strips = re.findall(r"<section[^>]*data-ideas-strip[^>]*>", markup)
    assert len(strips) == 1, "index.html needs exactly one trade ideas strip"
    assert re.search(r"\shidden(\s|>|=)", strips[0]), "the strip must ship hidden"
    assert '<script src="assets/ideas.js" defer></script>' in markup


def test_the_ideas_page_mounts_the_script():
    markup = _markup("ideas.html")
    assert "data-ideas-page" in markup
    assert '<script src="assets/ideas.js" defer></script>' in markup


def test_ideas_js_reads_the_manifest_safely():
    """Always revalidated (the Caddy rule is installed by hand, and a stale
    manifest shows yesterday's trades as today's), dated in Central time like
    the posts, and drawn with textContent -- the manifest is data, never markup."""
    js = _text("assets/ideas.js")
    assert re.search(r'fetch\(\s*"ideas\.json"\s*,\s*\{\s*cache:\s*"no-cache"', js)
    assert "America/Chicago" in js
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js


def test_idea_card_shape_follows_the_row():
    """A card the service drew at 1200x630 says so (``shape == "wide"``): the page
    sets that height and a class that gives the image its 40:21 box. A row from
    before the redraw (no shape) keeps the old 1200x675."""
    js = _text("assets/ideas.js")
    body = re.search(r"function card\(idea, eager\)\s*\{(.*?)\n  \}", js, re.S).group(1)
    assert 'idea.shape === "wide"' in body
    assert "img.height = 630" in body and "img.height = 675" in body
    assert '"ns-card-wide"' in body
    css = _css("assets/site.css")
    assert re.search(r"\.ns-idea-card img\.ns-card-wide\s*\{[^}]*aspect-ratio:\s*40\s*/\s*21", css)


def test_ideas_js_knows_the_trade_page():
    """A trade's own page (services/options_svc/trade_pages.py) mounts ONE card
    from its own trade.json, named by the element, and the list links each card
    to that page when the row has one, in the same tab."""
    js = _text("assets/ideas.js")
    assert "[data-idea-page]" in js
    assert "dataset.src" in js
    assert r"/^t\/\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9-]+\/$/" in js
    body = re.search(r"function card\(idea, eager\)\s*\{(.*?)\n  \}", js, re.S).group(1)
    assert "PAGE_LINK.test(str(idea.page))" in body


def test_trade_page_ref_accepts_the_page_images():
    """On its own page a card's images are the page folder's, not ideas/<day>/
    (which is pruned after keep_days)."""
    js = _text("assets/ideas.js")
    assert r"/^t\/\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9-]+\/card\.(jpg|webp)$/" in js


def test_the_generated_trade_and_report_pages_are_never_committed():
    import subprocess
    root = pathlib.Path(repo_paths.REPO_ROOT)
    for rel in ("deploy/site/t/2026-11-23-0930-SPY/index.html",
                "deploy/site/t/sitemap.txt",
                "deploy/site/r/2026-11-23-3-midday/index.html"):
        out = subprocess.run(["git", "check-ignore", "-q", rel], cwd=root)
        assert out.returncode == 0, f"{rel} is not gitignored"


def test_robots_names_the_trade_and_report_sitemaps():
    robots = _text("robots.txt")
    assert "Sitemap: https://neuralstrike.co/t/sitemap.txt" in robots
    assert "Sitemap: https://neuralstrike.co/r/sitemap.txt" in robots


def test_the_sitemap_lists_the_ideas_page():
    assert "https://neuralstrike.co/ideas.html" in _text("sitemap.txt").split()


def test_an_open_result_is_labelled_as_an_expiry_payoff_not_a_mark():
    """An idea the Paper Ledger does not hold is measured from the STOCK price
    only. With no model, its open number is what the trade would pay AT EXPIRY at
    today's price - a long option also carries time value - so the words must
    say so, and no line may present it as a current value."""
    js = _text("assets/ideas.js")
    assert "At the close of today" in js
    # What a visitor can read is the script's string literals, not its comments.
    shown = " ".join(re.findall(r'"([^"\n]*)"', js)).lower()
    for word in ("unrealized", "current value", "now worth", "mark"):
        assert word not in shown, word


def test_a_ledger_result_is_shown_as_the_ledger_has_it():
    """An idea booked into the Paper Ledger shows that row's status and P&L
    (``site_ideas.ledger_result``, ``basis: "ledger"``): never labelled
    "modelled", a hand close has its own words, and a single-option result the
    quotes switch withholds (``withheld``, no ``pnl``) still renders its status
    and never joins the dollar total."""
    js = _text("assets/ideas.js")
    assert 'r.basis === "ledger"' in js and "Closed by hand" in js
    assert "r.withheld" in js
    result_of = re.search(r"function resultOf\(idea\)\s*\{(.*?)\n  \}", js, re.S).group(1)
    assert "withheld" in result_of
    rec = re.search(r"function record\(days\)\s*\{(.*?)\n  \}", js, re.S).group(1)
    assert "num(r.pnl)" in rec                    # a withheld result adds nothing


def test_each_card_shows_whether_the_trade_is_open_or_closed():
    """A lock icon on every card with a result: unlocked "Open" while the result
    is live, locked "Closed" once it reached any of the final states site_ideas
    never revisits (``_FINAL``: target, stop, trailing stop, expiry, by hand).
    The list is read from site_ideas itself, so a new exit state cannot be
    left without a badge, as the trailing stop was. Not the P&L green/red."""
    js = _text("assets/ideas.js")
    assert '"Open"' in js and '"Closed"' in js
    states = re.search(r"function stateOf\(idea\)\s*\{(.*?)\n  \}", js, re.S)
    assert states, "ideas.js needs stateOf(idea)"
    body = states.group(1)
    assert 'r.status === "open"' in body
    src = (pathlib.Path(repo_paths.REPO_ROOT) / "services" / "options_svc" / "site_ideas.py").read_text(encoding="utf-8")
    final = re.search(r"^_FINAL = (\(.*?\))$", src, re.M)
    assert final, "site_ideas.py needs _FINAL"
    finals = ast.literal_eval(final.group(1))
    assert "trail" in finals
    for state in finals:
        assert f'r.status === "{state}"' in body, state
    css = _text("assets/site.css")
    for cls in (".ns-idea-status.is-open", ".ns-idea-status.is-closed"):
        assert cls in css, cls
    rule = re.search(r"\.ns-idea-status\.is-(?:open|closed)\s*\{[^}]*\}", css).group(0)
    assert "--ns-up" not in rule and "--ns-down" not in rule
    # Open glows and breathes; the breathing stops for reduced motion.
    open_rule = re.search(r"\.ns-idea-status\.is-open\s*\{[^}]*\}", css).group(0)
    assert "box-shadow" in open_rule and "animation: ns-open-glow" in open_rule
    assert "@keyframes ns-open-glow" in css
    assert re.search(r"prefers-reduced-motion: reduce\)\s*\{\s*\.ns-idea-status\.is-open"
                     r"\s*\{\s*animation: none", css)


def test_the_home_strip_states_the_record_and_it_ships_hidden():
    """One line under the strip's heading: how every idea the site keeps has
    done. Hidden until the script fills it, like the strip itself; the dollar
    figure is the CLOSED ideas only, since an open idea's value is an estimate."""
    markup = _markup("index.html")
    boxes = re.findall(r"<p[^>]*data-ideas-record[^>]*>", markup)
    assert len(boxes) == 1 and re.search(r"\shidden(\s|>|=)", boxes[0])
    js = _text("assets/ideas.js")
    assert "Closed so far: " in js and "trading days" in js


# ── Blog (blog.html + assets/blog.js; the entries themselves are generated) ──
# The page and its script are tracked. Everything they show is not: the manifest
# blog.json and each entry under blog/<slug>/ are written by
# services/blog_svc/sitewriter.py on the box that serves the site, when the
# operator publishes. So these tests pin the two halves this tree owns -- the
# page and the script -- and the CONTRACT with that writer: the menu it lifts
# out of blog.html, the classes it wraps a frame in, where it puts an entry and
# what it accepts as an entry's address.

# The service's own expression for the menu it copies (the plan's NAV_RE). It
# runs over the RAW file, comments included, which is why the first test below
# reads ``_text`` and not ``_markup``.
SERVICE_NAV_RE = re.compile(r'<nav class="ns-nav.*?</nav>', re.S)

# The classes the service writes into an entry page. They are defined HERE, in
# site.css, and written THERE: two files that never import each other, joined
# by strings. ``ns-blog-crumb`` is the only one that exists for the entry page
# alone; the rest are report.html's frame, reused.
SERVICE_CLASSES = ("ns-page-sub", "ns-live-page", "ns-live-main", "ns-report-main",
                   "ns-live-head", "ns-report-head", "ns-eyebrow", "ns-blog-crumb",
                   "ns-blog-hero",
                   "ns-report-links", "ns-report-frame", "ns-foot", "ns-live-foot")


def _blog_js():
    return _text("assets/blog.js")


def _blog_js_code():
    """blog.js without its comments, for the checks that are about what RUNS.

    Block comments and whole-line ``//`` comments only: a trailing ``//`` is left
    alone, since telling one from the ``//`` inside a string needs a parser, and
    the script has no need of either."""
    code = CSS_COMMENT_RE.sub("", _blog_js())
    return "\n".join(ln for ln in code.splitlines() if not ln.lstrip().startswith("//"))


def test_the_blog_is_in_every_menu_between_trade_ideas_and_the_glossary():
    """The menu item IS the feature, and its place is decided once: after Trade
    ideas, before the Glossary, on every page."""
    for name in PAGES:
        nav = re.sub(r'\s+aria-current="page"', "", _nav(name))
        assert '<a class="ns-navlink" href="blog.html">Blog</a>' in nav, (
            f"{name}'s menu has no Blog link")
        assert (nav.index('href="ideas.html"') < nav.index('href="blog.html"')
                < nav.index('href="glossary.html"')), f"{name}: Blog is out of place"


def test_the_blog_page_marks_itself_current():
    assert '<a class="ns-navlink" href="blog.html" aria-current="page">Blog</a>' in (
        _nav("blog.html"))


def test_the_blog_page_draws_from_the_manifest_and_says_so_when_empty():
    """The list ships EMPTY and the note ships HIDDEN: on a fresh deploy, or
    before the first entry, the script unhides the note. Never an empty frame,
    and never a sentence saying "no entries" above a list that then fills."""
    markup = _markup("blog.html")
    mains = re.findall(r"<main\b[^>]*>", markup)
    assert len(mains) == 1 and "data-blog-page" in mains[0], mains

    lists = re.findall(r"<div\b[^>]*data-blog-list[^>]*>", markup)
    assert len(lists) == 1 and 'class="ns-blog-list"' in lists[0], lists
    assert re.search(r"<div\b[^>]*data-blog-list[^>]*>\s*</div>", markup), (
        "the list must ship empty: its rows are generated, never committed")

    notes = re.findall(r"<p\b[^>]*data-blog-empty[^>]*>", markup)
    assert len(notes) == 1, notes
    assert re.search(r"\shidden(\s|>|=)", notes[0]), "the empty note must ship hidden"
    assert 'class="ns-live-note"' in notes[0]
    assert "No entries have been published yet." in markup

    assert '<script src="assets/blog.js" defer></script>' in markup
    assert _scripts_besides_the_glow(markup) == [
        '<script src="assets/blog.js" defer>'], "blog.html runs one script, its own"
    assert "<iframe" not in markup, "the list page frames nothing; an entry page does"


def test_the_blog_page_says_what_it_is_without_scripting():
    """The heading and the lede are in the source, as on ideas.html: with
    scripting off the page still says what the Blog is."""
    markup = _markup("blog.html")
    assert re.search(r'<p class="ns-eyebrow">Blog</p>', markup)
    assert re.search(r'<h1 class="ns-live-title">[^<]+</h1>', markup)
    lede = re.search(r'<p class="ns-live-lede">(.*?)</p>', markup, re.S)
    assert lede and len(" ".join(lede.group(1).split())) > 80, "blog.html has no lede"
    assert re.search(r"<title>NeuralStrike \S Blog</title>", markup)
    assert re.search(r'<meta name="description" content="[^"]{40,}">', markup)


def test_the_blog_page_carries_no_timestamp():
    """Same rule as the live grid: this file is served long after anything it
    could say. Each entry carries its own date, from the manifest."""
    markup = _markup("blog.html")
    assert not re.search(r"\b\d{4}-\d{2}-\d{2}\b", markup)
    assert not re.search(r"\b(?:updated|published|as of)\b\s*[:,]?\s*\d", markup, re.I)


def test_the_blog_script_builds_text_never_markup():
    """The manifest is DATA. A title is whatever was typed into the private
    Blog page, so it reaches the document through textContent and nothing that
    parses a string as HTML -- the same rule ideas.js keeps.

    Read from the RAW file, comments included, so the script cannot even quote
    the calls it must not make."""
    js = _blog_js()
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                   "DOMParser", "createContextualFragment", "srcdoc", "eval("):
        assert banned not in js, f"blog.js names {banned}"
    assert not re.search(r"\bnew\s+Function\b", js)
    assert "createElement" in js and "textContent" in js
    assert re.search(r'fetch\(\s*"blog\.json"\s*,\s*\{\s*cache:\s*"no-cache"', js), (
        "the manifest must always be revalidated: a stale one hides a new entry "
        "and keeps showing one that was unpublished")
    assert 'cache: "no-cache"' in js


def test_the_blog_script_reaches_nothing_off_origin():
    """One request, to the manifest beside the page, and nothing kept or
    scheduled: no other fetch, no storage, no timer. The HTML origin guard
    cannot see inside a script, so this is where an off-origin call would hide."""
    js = _blog_js()
    assert "http://" not in js and "https://" not in js
    code = _blog_js_code()
    # With the block comments and the whole-line comments gone, a "//" left over
    # is a protocol-relative address in a string, or a trailing comment that
    # could hide one from this check. The script needs neither.
    assert "//" not in code, "a protocol-relative address, or a trailing // comment"
    assert len(re.findall(r"\bfetch\(", code)) == 1, "blog.js makes exactly one request"
    for banned in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                   "localStorage", "sessionStorage", "indexedDB", "document.cookie",
                   "setInterval", "setTimeout", "requestAnimationFrame",
                   "importScripts", "import(", "window.open", "location.href",
                   "location.assign", "location.replace"):
        assert banned not in code, f"blog.js uses {banned}"


def test_the_blog_script_and_the_service_agree_on_what_a_slug_is():
    """A slug is a FOLDER NAME under the served root, and it exists twice: the
    service refuses anything else when it writes (``shared.blog_inbox.SLUG_RE``)
    and the script refuses anything else before it builds a link.

    How the two are compared, exactly: the script's literal must be
    ``var SLUG = /<source>/;`` with NO flags, and its source must end in ``$``.
    That ``$`` is swapped for ``\\Z`` and the result must equal the Python
    pattern string, character for character. The swap is sound because without
    the ``m`` flag a JavaScript ``$`` matches only at the very end of the input
    -- which is what Python spells ``\\Z``, and NOT what Python's own ``$`` means
    (that one also matches before a final newline; see the note in
    ``blog_inbox``)."""
    from shared import blog_inbox

    found = re.findall(r"var SLUG = /(.+)/([a-z]*);", _blog_js_code())
    assert len(found) == 1, f"expected one SLUG literal in blog.js, found {found}"
    source, flags = found[0]
    assert flags == "", f"a flag changes what the pattern accepts: /{flags}"
    assert source.endswith("$") and not source.endswith("\\$")
    assert source[:-1] + "\\Z" == blog_inbox.SLUG_RE.pattern
    # Non-vacuity: the pattern compared is the one the script actually applies.
    assert re.search(r"\bSLUG\.test\(", _blog_js_code())


def test_the_blog_script_links_an_entry_where_the_service_writes_it():
    """``blog/<slug>/`` -- the folder whose index.html is the entry's page.
    Relative, with no leading slash, like every other address on this site; the
    slug in it has passed ``SLUG`` (the test above), so the address cannot leave
    the blog folder."""
    code = _blog_js_code()
    hrefs = re.findall(r"\.href\s*=\s*([^;]+);", code)
    assert len(hrefs) == 1, f"blog.js sets {len(hrefs)} addresses, expected the card's"
    assert re.fullmatch(r'"blog/" \+ [\w.]+ \+ "/"', hrefs[0]), hrefs[0]
    assert "target" not in code, "an entry opens in the same tab: it is this site"


def test_the_blog_script_shows_an_entrys_card_where_the_service_draws_it():
    """``blog/<slug>/card.png``, beside the entry's page, and only when the
    manifest's ``card`` is exactly ``true``. The address is built from the slug
    that passed ``SLUG``, never read from the manifest, so it cannot leave the
    blog folder. The card repeats the title, which follows as text: alt is empty."""
    code = _blog_js_code()
    srcs = re.findall(r"\.src\s*=\s*([^;]+);", code)
    assert len(srcs) == 1, f"blog.js sets {len(srcs)} image addresses, expected the card's"
    assert re.fullmatch(r'"blog/" \+ [\w.]+ \+ "/card\.png"', srcs[0]), srcs[0]
    assert re.search(r"card:\s*r\.card\s*===\s*true", code)
    assert re.search(r'el\("img",\s*"ns-blog-card-img"\)', code)
    assert re.search(r'\.alt\s*=\s*""', code)
    assert re.search(r'\.loading\s*=\s*"lazy"', code)


def test_the_entry_image_and_the_list_entry_do_not_share_a_class():
    """``.ns-blog-card`` is the list's entry (a padded box); the picture at the top
    of an entry's page is ``.ns-blog-hero``. One name for both gave each the
    other's padding, background and fixed shape."""
    css = _css("assets/site.css")
    assert re.search(r"\.ns-blog-hero\s*\{[^}]*aspect-ratio:\s*40\s*/\s*21", css)
    for rule in re.findall(r"\.ns-blog-card\s*\{([^}]*)\}", css):
        assert "aspect-ratio" not in rule, "the list entry is not a fixed shape"


def test_the_blog_script_caps_the_tags_it_draws():
    assert re.search(r"var MAX_TAGS = 6;", _blog_js_code())
    assert re.search(r"\.slice\(0,\s*MAX_TAGS\)", _blog_js_code())


def test_the_blog_script_dates_an_entry_in_central_time_or_not_at_all():
    """The clock the site keeps (ideas.js names the same zone), and a date that
    does not parse draws NO date: never the words a failed parse prints."""
    js = _blog_js()
    assert "America/Chicago" in js and '"en-US"' in js
    assert "isNaN(" in js
    assert "Invalid Date" not in js


def test_every_class_the_blog_draws_with_is_defined_and_none_is_orphaned():
    """A class written by a script, or by a service in another folder, that the
    stylesheet does not define renders as unstyled text and reports nothing.

    Both directions. ``ns-blog-*`` in site.css that nothing writes is dead CSS
    that reads as a feature."""
    css = _css("assets/site.css")
    defined = set(re.findall(r"\.(ns-blog-[a-z-]+)", css))

    written = set(re.findall(r'"(ns-blog-[a-z-]+)"', _blog_js_code()))
    written |= set(re.findall(r'class="[^"]*?(ns-blog-[a-z-]+)', _markup("blog.html")))
    assert written, "nothing parsed; this test would then assert nothing"
    by_service = {c for c in SERVICE_CLASSES if c.startswith("ns-blog-")}

    assert written | by_service <= defined, (
        f"written but not styled: {sorted((written | by_service) - defined)}")
    assert defined <= written | by_service, (
        f"styled but written by nothing: {sorted(defined - written - by_service)}")


def test_the_stylesheet_defines_every_class_the_service_wraps_an_entry_in():
    """The entry page is generated outside this tree and styled from inside it.
    ``ns-blog-crumb`` is the compact title (the framed document carries its own
    large headline) and ``ns-report-frame`` is the frame."""
    css = _css("assets/site.css") + _css("assets/nocturne.css")
    for cls in SERVICE_CLASSES:
        assert re.search(rf"\.{re.escape(cls)}(?![\w-])", css), (
            f"the service writes .{cls}, which no stylesheet defines")
    crumb = re.search(r"\.ns-blog-crumb\s*\{([^}]*)\}", _css("assets/site.css"))
    assert crumb, "no .ns-blog-crumb rule"
    for prop in ("white-space: nowrap", "overflow: hidden", "text-overflow: ellipsis"):
        assert prop in crumb.group(1), f"the compact title is not held to one line: {prop}"


# The narrowest viewport, in px, at which the menu below fits on ONE row,
# measured in a browser (a vertical scrollbar present) for exactly the words in
# MENU_WORDS. Not derivable here: it is the rendered width of text.
# 905 with Gallery and the Tools menu; 775 once both went (measured
# 2026-10-24: 3px over at 770, clear at 780). Re-measured 2026-12-06 when the
# site moved from Inter to the app's IBM Plex and Montserrat wordmark (audit
# UI-03): one row needs 746px plus a 15px scrollbar, so 762. The wrap stays at
# 960, so the menu wraps earlier than it must -- loosening that is a choice,
# not a fix.
MENU_FITS_FROM = 765
MENU_WORDS = ["Market report", "Trade ideas", "Blog", "Glossary", "Community"]


def test_the_menu_wraps_before_it_stops_fitting():
    """A NEW WORD IN THE MENU MOVES A BREAKPOINT NOBODY THINKS TO MOVE.

    The menu wrapped at 700px and nowhere above it. Adding the Blog link was
    checked at a desktop width and at a phone width, where it looked right; at
    800 the Live screens button was off the right edge. Measured across widths,
    it had been off the edge from 701 to 852 since BEFORE this link (the menu
    never fitted a 768px tablet), and the new link stretched that to 905.

    A stylesheet cannot be rendered here, so this pins the two facts that were
    measured and makes them move together: the words the measurement was taken
    for, and the width the wrap must cover. Change the menu and the first
    assertion fails -- which is the moment to measure again, not to edit the
    list."""
    words = re.findall(r'<a class="ns-navlink"[^>]*>([^<]+)</a>', _nav("index.html"))
    assert words == MENU_WORDS, (
        "the menu changed: measure the width one row needs again, then move "
        "MENU_FITS_FROM and the wrap breakpoint in site.css with it")

    blocks = re.findall(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{(.*?)\n\}",
                        _css("assets/site.css"), re.S)
    wrapping = [int(w) for w, body in blocks
                if re.search(r"\.ns-nav\s*\{[^}]*flex-wrap:\s*wrap", body)]
    assert wrapping, "no media query wraps the menu"
    assert max(wrapping) >= MENU_FITS_FROM, (
        f"the menu wraps only below {max(wrapping)}px but needs {MENU_FITS_FROM}px "
        f"to fit on one row; between the two it runs off the right edge")
    # The break that makes it two clean rows travels with the wrap.
    for width, body in blocks:
        if int(width) == max(wrapping):
            assert re.search(r"\.ns-nav \.ns-spacer\s*\{[^}]*flex:\s*0 0 100%", body), (
                "the menu wraps without its break, so only the last item drops")


def test_an_entry_with_no_background_of_its_own_is_readable_in_its_frame():
    """SEEN IN A BROWSER, and invisible to everything else here. A document
    that sets no background is transparent inside a frame, so the FRAME's
    ground shows through it -- and ``.ns-report-frame`` is near-black, for the
    market report, which paints its own. An entry written as plain black text
    rendered as black on black.

    The entry frame is told from the report's by its ``sandbox`` attribute
    (the service always writes one; report.html's has none) and takes the
    browser's own page colour, ``Canvas``: what that document would have had
    behind it on a tab of its own.

    The second half keeps the fix from restyling the report: its frame carries
    no ``sandbox``, so the rule cannot reach it."""
    rule = re.search(r"\.ns-report-frame\[sandbox\]\s*\{([^}]*)\}", _css("assets/site.css"))
    assert rule, "no ground for a sandboxed (Blog entry) frame"
    assert re.search(r"background:\s*Canvas\s*;", rule.group(1)), rule.group(1)

    report_frames = re.findall(r"<iframe\b[^>]*>", _markup("report.html"))
    assert len(report_frames) == 1 and "sandbox" not in report_frames[0], report_frames


def test_the_service_can_lift_the_menu_out_of_the_blog_page():
    """THE ENTRY PAGES' MENU IS THIS FILE'S MENU. The service copies the block
    its expression finds in the RAW blog.html, byte for byte, into every entry
    page. If a comment in this file ever quoted the opening tag, that expression
    would start its match inside the comment and every entry would be published
    under a menu that begins with prose."""
    found = SERVICE_NAV_RE.findall(_text("blog.html"))
    assert len(found) == 1, f"the service's expression finds {len(found)} menus"
    assert found[0] == _nav("blog.html")
    assert "<!--" not in found[0]


def test_the_menu_survives_being_served_from_an_entry_page():
    """An entry page lives at ``blog/<slug>/`` and sets ``<base href="/">``, so
    every address in the copied menu is resolved from the site root. A plain
    relative path (what the menu uses) lands where it does today. A bare
    ``#fragment`` would point at the HOME page's fragment, and ``./`` or ``../``
    say outright that the author was thinking of one folder."""
    refs = _refs(_nav("blog.html"))
    assert refs, "no addresses parsed from the menu"
    for ref in refs:
        assert not ref.startswith(("#", "./", "../")), (
            f"the menu's {ref!r} would not survive <base href=\"/\">")


def test_the_blog_is_in_the_sitemap_and_robots_names_the_entry_sitemap():
    """The page is tracked, so it is in the tracked sitemap. The entries are
    not, so they are in a sitemap of their own that the service rewrites, and
    robots.txt is the one tracked file that can point a crawler at it."""
    assert "https://neuralstrike.co/blog.html" in _text("sitemap.txt").split()
    directives = [ln.strip() for ln in _text("robots.txt").splitlines()
                  if ln.strip() and not ln.lstrip().startswith("#")]
    assert "Sitemap: https://neuralstrike.co/sitemap.txt" in directives
    assert "Sitemap: https://neuralstrike.co/blog/sitemap.txt" in directives
    # It said the entry sitemap is absent until the first entry. The service
    # writes an empty one at its first start (the site writer's own suite pins
    # the empty file), so a crawler following this line is not sent to a 404.
    assert "absent until the first entry" not in _text("robots.txt")


def test_the_generated_blog_is_never_committed():
    """Written on the serving box when an entry is published. Tracked, the first
    entry would dirty prod's tree and tools/promote.sh refuses a dirty tree.

    The second half is the trap the ignore rule's own comment names: the page
    and its script sit one character away from the ignored paths and must stay
    TRACKED, or a promote ships a menu link to a page that is not there."""
    import subprocess
    root = pathlib.Path(repo_paths.REPO_ROOT)

    def ignored(rel):
        return subprocess.run(["git", "check-ignore", "-q", rel], cwd=root).returncode == 0

    for rel in ("deploy/site/blog.json",
                "deploy/site/blog/nuclear-stocks-thesis/index.html",
                "deploy/site/blog/nuclear-stocks-thesis/entry.html",
                "deploy/site/blog/fonts/0123456789abcdef0123.woff2",
                "deploy/site/blog/sitemap.txt"):
        assert ignored(rel), f"{rel} is not gitignored"
    for rel in ("deploy/site/blog.html", "deploy/site/assets/blog.js"):
        assert not ignored(rel), f"{rel} is ignored, so it would never reach prod"


# ── The market weather card (docs/plans/2026-11-19-market-weather-card-design.md) ──
# assets/weather.js draws it from weather.json, which market_svc writes after each
# Market read slot. The aside ships hidden and empty: with scripting off, or with no
# file, the hero is exactly as before.
def _weather_js():
    return (SITE / "assets" / "weather.js").read_text("utf-8")


def test_the_weather_card_ships_hidden_and_empty():
    html = (SITE / "index.html").read_text("utf-8")
    m = re.search(r'<aside class="ns-weather" data-weather[^>]*>(.*?)</aside>', html, re.S)
    assert m, "the weather card's aside is missing"
    assert " hidden" in m.group(0).split(">")[0]
    assert m.group(1).strip() == ""


def test_the_weather_card_sits_before_the_hero_mark():
    html = (SITE / "index.html").read_text("utf-8")
    assert html.index('class="ns-weather"') < html.index('class="ns-hero-mark"')


def test_the_weather_script_loads_after_the_clock():
    srcs = re.findall(r'<script src="([^"]+)" defer>', (SITE / "index.html").read_text("utf-8"))
    assert "assets/weather.js" in srcs
    assert srcs.index("assets/market-clock.js") < srcs.index("assets/weather.js")


def test_the_weather_script_reaches_only_its_own_file_and_the_desk():
    js = _weather_js()
    assert re.findall(r'https?://[^\s"\'<>]+', js) == ["https://live.neuralstrike.co/desk"]
    assert 'fetch("weather.json"' in js
    assert "app.neuralstrike" not in js


def test_the_weather_script_writes_no_file_text_as_html():
    sets = re.findall(r"\.innerHTML\s*=\s*([^;]+);", _weather_js())
    assert sets and all(s.strip().startswith("ICONS[") for s in sets)


def test_the_weather_script_announces_nothing():
    assert "aria-live" not in _weather_js()


def test_the_weather_toggle_keeps_keyboard_focus():
    # A toggle redraws the whole card, so the button that was pressed is replaced;
    # without putting focus on the new one a keyboard user lands on the page body.
    js = _weather_js()
    m = re.search(r"function \(\) \{ open = !open; redraw\(true\);(.*?)\}\);", js, re.S)
    assert m, "the toggle callback is missing"
    assert ".ns-wx-toggle" in m.group(1) and ".focus()" in m.group(1)


def test_both_clock_readers_end_a_half_day_at_its_early_close():
    """market-clock.js carries ``earlyCloses`` (date -> Eastern close) since
    2026-11-19; a reader that ignores it calls a half-day afternoon open."""
    for name in ("assets/market-glow.js", "assets/weather.js"):
        js = _text(name)
        assert "clock.earlyCloses[now.date]" in js, f"{name} ignores the half days"


def test_the_weather_card_opens_with_its_readings_shown():
    """The operator's call (2026-11-19): the card stays expanded. The toggle is
    kept so a visitor can still fold the six rows away."""
    assert re.search(r"var open = true;", _weather_js())


def test_the_weather_card_s_right_edge_is_the_menu_bar_s():
    """The card's right edge lines up with the Go to App button's. The menu bar
    runs the full width with its own side padding while the hero is a capped,
    centred .ns-wrap, so the hero drops the cap while the card shows and takes
    the menu bar's right padding from ONE variable both rules read."""
    css = _css("assets/site.css")
    assert re.search(r"--ns-nav-pad:\s*clamp\(16px, 3vw, 40px\)", css)
    nav = re.search(r"\n\.ns-nav \{(.*?)\}", css, re.S).group(1)
    assert "var(--ns-nav-pad)" in nav
    hero = re.search(r"\.ns-hero\.ns-hero--weather \{([^}]*max-width: none[^}]*)\}", css)
    assert hero and "padding-right: var(--ns-nav-pad)" in hero.group(1)


def _weather_icons():
    js = _weather_js()
    start = js.index("var ICONS = {")
    return js[start:js.index("};", start)]


def test_every_weather_icon_paint_resolves_inside_the_script():
    """The 3D icons (2026-11-20) paint with gradients, ``fill="url(#wx-...)"``.
    A fragment that resolves nowhere paints NOTHING, so the shape silently
    vanishes; and two icons defining one id would let a folded-away row's
    hidden copy win. Every reference has its own, unique definition."""
    js = _weather_js()
    refs = set(re.findall(r"url\(#([\w-]+)\)", js))
    ids = re.findall(r'\bid="([\w-]+)"', _weather_icons())
    assert refs, "the icons paint with no gradients"
    assert len(ids) == len(set(ids)), "an icon id is defined twice"
    assert refs <= set(ids), f"unresolved: {sorted(refs - set(ids))}"
    assert all(i.startswith("wx-") for i in ids)


def test_the_weather_icons_are_drawn_inline_and_need_nothing_else():
    icons = _weather_icons()
    for banned in ("href", "<image", "xmlns", "url(http", "data:"):
        assert banned not in icons, banned
    for key in ("clear", "fair", "overcast", "showers", "storm", "fog", "moon",
                "temperature", "coverage", "wind", "pressure", "umbrellas",
                "shelter", "chevron"):
        assert re.search(r"\n    %s: '<svg " % key, icons), key


def test_the_tally_bar_is_green_for_tailwinds_and_red_for_headwinds():
    """The operator's call (2026-11-20): a tailwind segment is pale green and a
    headwind pale red; neutral (grey) and no reading (an outline) are unchanged."""
    css = _css("assets/site.css")
    rule = lambda sel: re.search(sel + r"\s*\{([^}]*)\}", css).group(1)
    assert "var(--wx-tailwind)" in rule(r"\.ns-wx-bar\.is-tailwind")
    assert "var(--wx-headwind)" in rule(r"\.ns-wx-bar\.is-headwind")
    assert re.search(r"--wx-tailwind:\s*#7fd6a1;", css)
    assert re.search(r"--wx-headwind:\s*#f08c86;", css)
    assert "var(--wx-dim)" in rule(r"\n\.ns-wx-bar")
    assert "var(--color-neutral-700)" in rule(r"\.ns-wx-bar\.is-none")


def test_the_values_follow_the_bar_green_and_red():
    """The operator's call (2026-11-20): a warm (tailwind) value and the big
    temperature read in the bar's pale green, a cold (headwind) one in its pale
    red; a plain value keeps the text colour."""
    css = _css("assets/site.css")
    warm = re.search(r"\.ns-wx-temp\.is-warm, \.ns-wx-row-value\.is-warm \{([^}]*)\}", css)
    cold = re.search(r"\.ns-wx-temp\.is-cold, \.ns-wx-row-value\.is-cold \{([^}]*)\}", css)
    assert warm and "var(--wx-tailwind)" in warm.group(1)
    assert cold and "var(--wx-headwind)" in cold.group(1)


def test_the_thermometer_stays_neutral():
    """The operator's call (2026-11-20): green and red mean tailwind and headwind
    on this card, so the thermometer is one silver on every reading and never
    takes the tone."""
    assert 'class="ns-wx-liquid"' in _weather_icons()
    assert 'el("li", "ns-wx-row");' in _weather_js()
    css = _css("assets/site.css")
    assert re.search(r"\.ns-wx-liquid \{ fill: #c3c8da; \}", css)
    assert not re.search(r"is-(warm|cold) \.ns-wx-liquid", css)


def test_the_ideas_page_has_a_performance_tile_that_ships_hidden():
    """The closed ideas' realized P/L by period (Daily, Weekly, MTD, YTD), the
    rows of the app's End of Day report, drawn by ideas.js from the manifest's
    ``performance``. With no figures there is nothing to show, so it ships
    hidden; and the manifest is data, so every cell is textContent."""
    markup = _markup("ideas.html")
    box = re.findall(r"<section[^>]*data-ideas-performance[^>]*>", markup)
    assert len(box) == 1 and " hidden" in box[0]
    assert "data-ideas-performance-rows" in markup
    for head in ("Period", "Realized P/L", "Closed (W-L)", "Win %"):
        assert f'<th scope="col">{head}</th>' in markup
    js = _text("assets/ideas.js")
    fn = re.search(r"function renderPerformance\(perf\)\s*\{(.*?)\n  \}", js, re.S).group(1)
    assert "innerHTML" not in js
    assert "box.hidden = false" in fn
    labels = re.search(r"var PERIODS = (.*?);", js, re.S).group(1)
    assert [labels.index(w) for w in ('"Daily"', '"Weekly (WTD)"', '"MTD"', '"YTD"')] \
        == sorted(labels.index(w) for w in ('"Daily"', '"Weekly (WTD)"', '"MTD"', '"YTD"'))
