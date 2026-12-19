"""The market summary, read off the latest published market report: the
ticker's text, and which report the Desk's Market report dialog opens.

The five daily NeuralStrike market reports are written outside this repo and
uploaded into ``deploy/site/reports/`` (see CLAUDE.md, "The public live
screens"): ``latest.html`` is the rendered report and ``latest.txt`` is
``"<day> <n> <slot> <as_of>"``. This module turns that page into the summary
payload (``cache:market:summary``) — the report's verdict headline, its section
headlines as up to ``MAX_HIGHLIGHTS`` highlights, a link to the full report, and
the address of the report itself for the Desk to frame.

It makes NO Claude call. Until 2026-09-16 market_svc wrote its own sentence with
a change-driven Claude call; the report already says it, at more depth, so the
summary now quotes it.

The report's markup is the contract with its renderer (``render.build`` in the
report tooling): ``<div class="slotchip">`` holds "<label> · <as_of>", ``<h1>``
the verdict, each ``<section class="sec">`` one ``<h2>`` headline. A report that
does not parse publishes nothing, so the last good summary stays.

The six-page format (``sixpage.build``, since 2026-12-19) adds to that contract:
the slot chip carries ``data-label`` and ``data-as-of`` (its text also names the
date); page 1's ``ns-thesis``, ``ns-why`` and ``ns-wrong_if`` elements hold the
thesis lines; and each ``<tr class="ns-call" data-confidence="58">`` is one call,
its ``<th>`` the call and its ``ns-invalid`` cell what invalidates it. Such a
report's highlights are those lines and calls rather than its page titles, and
the payload carries them as ``thesis``, ``why``, ``wrong_if`` and ``calls``
(what the Chief of Staff app reads aloud).
"""
import logging
import re
from html.parser import HTMLParser

from repo_paths import SITE_HOST, SITE_ROOT
from shared import site_nav

log = logging.getLogger("market_svc.report_summary")

REPORTS_DIR = SITE_ROOT / "reports"
MAX_HIGHLIGHTS = 5
REPORT_URL = f"https://{SITE_HOST}/report.html"
# The report ITSELF. ``report.html`` is the site's page around it, and is a
# frame around this file; the Desk's Market report dialog frames this directly.
FRAME_URL = f"https://{SITE_HOST}/reports/latest.html"
_VERSION_PART = re.compile(r"[A-Za-z0-9_-]+")


def frame_url(day, slot):
    """``FRAME_URL`` carrying the report's own stamp as a version.

    The file name never changes, so a dialog left open across a new report
    would otherwise go on showing the old one under the new report's name: a
    changed address is what reloads the frame. The stamp comes off a file, so
    it joins the address only when both parts are plain tokens.

    It ends ``#ns-framed`` (``shared.site_nav.framed_src``): the report carries
    the site's top bar for when it is opened on its own page, and that fragment
    is what hides the bar inside a frame."""
    if _VERSION_PART.fullmatch(day or "") and _VERSION_PART.fullmatch(slot or ""):
        return site_nav.framed_src(f"{FRAME_URL}?v={day}-{slot}")
    return site_nav.framed_src(FRAME_URL)


def _squash(text):
    return " ".join(str(text or "").split())


class _ReportParser(HTMLParser):
    """Collects the text of the slot chip, the ``h1`` and every ``h2``."""

    _WATCH = {"h1", "h2"}
    _THESIS = {"ns-thesis": "thesis", "ns-why": "why", "ns-wrong_if": "wrong_if"}
    # Elements with no end tag: counting them as nesting would never unwind.
    _VOID = {"br", "img", "wbr", "hr", "input", "meta", "link", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.headline = ""
        self.chip = ""
        self.sections = []
        self.chip_attrs = {}    # the six-page chip's data-label / data-as-of
        self.thesis = {}        # six-page: thesis / why / wrong_if
        self.calls = []         # six-page: [{call, confidence, invalidated_if}]
        self._call = None       # the call row being read
        self._field = None      # what the collected text is: "h1", "thesis", "call", ...
        self._tag = None        # the element whose text is being collected
        self._depth = 0         # nesting inside it (inline spans)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag in self._VOID:
            if self._tag is not None:
                self._buf.append(" ")
            return
        if self._tag is not None:
            self._depth += 1
            return
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "tr" and "ns-call" in classes:
            try:
                conf = int(a.get("data-confidence") or "")
            except ValueError:
                conf = None
            self._call = {"confidence": conf} if conf is not None and 0 <= conf <= 100 else None
            return
        field = next((self._THESIS[c] for c in classes if c in self._THESIS), None)
        if field is None and self._call is not None:
            if tag == "th" and "call" not in self._call:
                field = "call"
            elif tag == "td" and "ns-invalid" in classes:
                field = "invalidated_if"
        if field is None and not (tag in self._WATCH or (tag == "div" and "slotchip" in classes)):
            return
        if tag == "div" and "slotchip" in classes and not self.chip_attrs:
            self.chip_attrs = {"label": a.get("data-label") or "", "as_of": a.get("data-as-of") or ""}
        self._tag, self._field, self._depth, self._buf = tag, field or tag, 0, []

    def handle_endtag(self, tag):
        if tag == "tr" and self._tag is None and self._call is not None:
            if self._call.get("call"):
                self.calls.append({"call": self._call["call"], "confidence": self._call["confidence"],
                                   "invalidated_if": self._call.get("invalidated_if", "")})
            self._call = None
            return
        if self._tag is None or tag in self._VOID:
            return
        if self._depth:
            self._depth -= 1
            return
        text = _squash("".join(self._buf))
        if self._field in ("thesis", "why", "wrong_if"):
            self.thesis.setdefault(self._field, text)
        elif self._field in ("call", "invalidated_if"):
            if self._call is not None:
                self._call[self._field] = text
        elif self._tag == "h1" and not self.headline:
            self.headline = text
        elif self._tag == "h2" and text:
            self.sections.append(text)
        elif self._tag == "div" and not self.chip:
            self.chip = text
        self._tag = self._field = None

    def handle_data(self, data):
        if self._tag is not None:
            self._buf.append(data)


def parse_report(html_text, latest_txt=""):
    """The summary payload for one rendered report, or ``None`` when the page
    carries no headline (not a report, or a renderer this parser does not know).

    Highlights are the section headlines, in report order, capped at
    ``MAX_HIGHLIGHTS``; a report with no sections falls back to its headline so
    the frame is never empty while a report exists. Pure."""
    p = _ReportParser()
    try:
        p.feed(html_text or "")
        p.close()
    except Exception:  # noqa: BLE001 — a malformed page is "no report", never a crash.
        return None
    if not p.headline:
        return None

    parts = str(latest_txt or "").split()
    day = parts[0] if parts else ""
    slot = parts[2] if len(parts) > 2 else ""
    label, _, as_of = p.chip.partition("·")
    if p.chip_attrs.get("label"):
        label, as_of = p.chip_attrs["label"], p.chip_attrs.get("as_of", "")
    thesis = {k: p.thesis.get(k, "") for k in ("thesis", "why", "wrong_if")}
    if thesis["thesis"]:
        # The six-page report: its page 1 is the summary.
        highlights = [f"{name}: {thesis[k]}" for k, name in
                      (("thesis", "Thesis"), ("why", "Why"), ("wrong_if", "Wrong if")) if thesis[k]]
        highlights += [f"{c['call']} ({c['confidence']}%)" for c in p.calls]
        highlights = highlights[:MAX_HIGHLIGHTS]
    else:
        highlights = p.sections[:MAX_HIGHLIGHTS] or [p.headline]
    return {"headline": p.headline, "highlights": highlights,
            "slot": slot, "slot_label": label.strip(), "report_date": day,
            "as_of": as_of.strip(), "report_url": REPORT_URL,
            "frame_url": frame_url(day, slot), **thesis, "calls": p.calls}


def report_stamp(reports_dir=REPORTS_DIR):
    """A cheap change key for the published report — ``None`` when there is no
    report. Covers ``latest.txt`` too: the publisher renames it into place just
    after ``latest.html``, so a read between the two is corrected next poll."""
    stamp = []
    for name in ("latest.html", "latest.txt"):
        try:
            st = (reports_dir / name).stat()
        except OSError:
            if name == "latest.html":
                return None
            stamp.append(None)
            continue
        stamp.append((st.st_mtime_ns, st.st_size))
    return tuple(stamp)


def read_report(reports_dir=REPORTS_DIR):
    """The summary payload for the report on disk, or ``None``."""
    try:
        html_text = (reports_dir / "latest.html").read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        latest_txt = (reports_dir / "latest.txt").read_text(encoding="utf-8")
    except OSError:
        latest_txt = ""
    payload = parse_report(html_text, latest_txt)
    if payload is None:
        log.warning("latest market report did not parse - summary left as it was")
        return None
    # The file's own time, so a service restart republishing the same report
    # does not make it read as new (the Desk glows on this).
    try:
        payload["published_ts"] = int((reports_dir / "latest.html").stat().st_mtime)
    except OSError:
        payload["published_ts"] = 0
    return payload
