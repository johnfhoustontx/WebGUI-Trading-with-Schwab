"""A market report's picture, made before its page goes on the site.

``market_svc`` hands over each new report on ``cmd:options`` (``x_post_report``).
The page (``report_pages``) and the posts that link it must carry the finished
picture, because the watcher and the networks read the page's image once. So
``hand_off`` gives the job to the picture worker's own thread and returns at once
- the command lane never waits on Claude - and the handler's usual work runs when
the picture is ready, or with the plain card when there is none.

The job in hand is kept on the bus (``PENDING_KEY``) so a restart part way does
not lose a report: ``resume`` hands it over again at start.

Also here: ``cards``, the report rows of the private Social Cards page.
"""
import datetime as _dt
import html
import logging
import pathlib
import re
import time

from services import _degrade
from services.options_svc import report_pages, site_ideas
from services.pictures import studio, worker
from shared import market_calendar, social_cards, social_posts

log = logging.getLogger(__name__)

PENDING_KEY = "cache:options:report_picture_pending"
CACHE_CARDS = f"cache:{social_cards.VIEW_REPORTS}"
KEEP_CARDS = 60
_OG_TITLE = re.compile(r'<meta property="og:title"\s+content="([^"]*)"')


def _read(path):
    return pathlib.Path(path).read_text(encoding="utf-8")


def _on_disk(report, root):
    """The page id of the report on disk when it is ``report``, else None."""
    pid = report_pages.page_id(_read(root / report_pages.REPORTS / "latest.txt"))
    if pid is None or (pid[:10], pid.split("-", 4)[4]) != (
            str(report.get("report_date") or ""), str(report.get("slot") or "")):
        return None
    return pid


def eyebrow(report):
    """``MARKET CLOSE · DEC 24``."""
    label = " ".join(str(report.get("slot_label") or "Market report").split())
    try:
        day = _dt.date.fromisoformat(str(report.get("report_date")))
        return f"{label} · {day:%b} {day.day}".upper()
    except ValueError:
        return label.upper()


def make(report, root):
    """The report's picture as PNG bytes, or None."""
    title, page = str(report.get("headline") or ""), _read(root / report_pages.REPORTS / "latest.html")
    png = studio.make_report(title, page)
    if png is not None:
        return png
    top = eyebrow(report)                        # a page in a form the report layout cannot read
    return studio.make(title, studio.text_of(page), eyebrow=top, extra=f"{top} {report.get('report_date') or ''}")


def _forget(bus, pid):
    env = bus.cache_get(PENDING_KEY)
    if env is not None and (env.payload or {}).get("pid") == pid:
        bus.cache_set(PENDING_KEY, {})


def hand_off(bus, args, finish, *, max_age_min=None):
    """Run ``finish(args, png)`` for one report: later, with its picture, or now
    and with None when there is no picture to make. Never raises."""
    pid = None
    try:
        args = args if isinstance(args, dict) else {}
        report, root = args.get("report"), site_ideas.SITE_ROOT
        if isinstance(report, dict) and str(report.get("headline") or "").strip() and studio.available():
            age = (time.time() - float(args.get("mtime") or 0)) / 60
            pid = _on_disk(report, root) if 0 <= age <= (max_age_min or 45) else None
            if pid and (root / report_pages.REPORT_DIR / pid / report_pages.PAGE).is_file():
                pid = None                       # its page is already up, picture and all
    except (OSError, TypeError, ValueError):
        pid = None
    if pid is None:
        finish(args, None)
        return

    def job():
        png = None
        try:
            png = make(report, root)
        except Exception:  # noqa: BLE001 -- a report posts with the plain card
            _degrade.degraded("options.report_picture")
        try:
            finish(args, png)
        finally:
            _forget(bus, pid)

    try:
        bus.cache_set(PENDING_KEY, {"pid": pid, "args": args})
    except Exception:  # noqa: BLE001 -- only a restart would miss it
        log.warning("report picture: could not note the job", exc_info=True)
    if worker.submit(f"report:{pid}", job):
        log.info("report picture: making one for %s", pid)


def resume(bus, finish):
    """Hand over again a report whose picture a restart cut short."""
    env = bus.cache_get(PENDING_KEY)
    args = (env.payload or {}).get("args") if env is not None else None
    if isinstance(args, dict):
        bus.cache_set(PENDING_KEY, {})
        hand_off(bus, args, finish)


# ── the Social Cards page ────────────────────────────────────────────────────

def cards(root=None):
    """One ``social_cards.row`` per report page that has its card, newest first.
    The title is the page's own (its last ``og:title``), the one the watcher posts."""
    folder = pathlib.Path(root or site_ideas.SITE_ROOT) / report_pages.REPORT_DIR
    try:
        ids = sorted((p.name for p in folder.iterdir() if report_pages._ID_RE.match(p.name)), reverse=True)
    except OSError:
        return []
    out = []
    for pid in ids[:KEEP_CARDS]:
        page, jpg = folder / pid / report_pages.PAGE, folder / pid / report_pages.CARD_JPG
        try:
            if not jpg.is_file():
                continue
            titles = _OG_TITLE.findall(_read(page))
            at = _dt.datetime.fromtimestamp(page.stat().st_mtime, market_calendar.CT).isoformat()
        except OSError:
            continue
        title = html.unescape(titles[-1]).strip() if titles else ""
        if not title:
            continue
        link, rel = report_pages.address(pid), f"{report_pages.REPORT_DIR}/{pid}/{report_pages.CARD_JPG}"
        out.append(social_cards.row(social_cards.report_key(pid), "report", at, title, title, link, None, rel,
                                    **social_posts.report_posts(title, link)))
    return out


def publish_cards(bus):
    """Never raises: a list that cannot be written costs nothing."""
    try:
        bus.cache_set(CACHE_CARDS, {"cards": cards()}, skip_unchanged=True)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.report_cards")
