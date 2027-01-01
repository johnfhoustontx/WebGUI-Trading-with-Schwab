"""Stock Calls Review - the archive of the weekly reviews of the Blog's calls.

``tools/weekly_stock_review.py`` writes one standalone document per ISO week to
``webgui/data/stock_review/<YYYY-Www>/report.html`` on Saturday. This page lists
those weeks, newest first, and frames the chosen one; ``main._serve_stock_review``
serves the document raw (``ui.html`` would strip its ``<style>``).

The week's shape check and its label are the weekly idea review's own
(``pages/idea_review``), so the two archives cannot come to read a week apart.
The webgui never imports ``tools/``, so ``ARCHIVE_ROOT`` is resolved here and a
test pins that it is the folder the tool writes.
"""
from __future__ import annotations

from pathlib import Path

from nicegui import ui

import screen_names
from pages import idea_review
from pages import ui_kit as kit
from pages.options import theme
from pages.ui_guard import guard

ROUTE = "/stock-review"
ARCHIVE_ROOT = Path(__file__).resolve().parents[1] / "data" / "stock_review"
FILE_ROUTE = "/stock-review/file"
FRAME_TITLE = "Stock calls review"

EMPTY_TEXT = ("No review yet. The first one is written on Saturday morning, "
              "from the week's closing prices.")
NOTE = ("Written every Saturday from the week's closing prices. Confidence is a "
        "score of how well each Blog call is holding up, not a measured chance "
        "of profit. Informational only: nothing here changes a signal or a trade.")


def report_file(week, root=None) -> Path | None:
    """The ``report.html`` for ``week``, or None. ``week`` arrives from a URL,
    so its shape is checked BEFORE anything on disk is touched."""
    return idea_review.report_file(week, ARCHIVE_ROOT if root is None else root)


def archive_weeks(root=None) -> list[str]:
    """Weeks that hold a written review, newest first."""
    return idea_review.archive_weeks(ARCHIVE_ROOT if root is None else root)


def file_url(week: str) -> str:
    return f"{FILE_ROUTE}?week={week}"


def render() -> None:
    """A Week dropdown, an open-in-a-tab link, and the chosen review framed.
    The frame is sandboxed with no permissions: the document needs no script."""
    with kit.page():
        kit.header(screen_names.name(ROUTE))
        weeks = archive_weeks()
        if not weeks:
            kit.empty(EMPTY_TEXT)
            return
        ui.label(NOTE).classes(f"text-xs {theme.MUTED}")
        with ui.row().classes("w-full items-end gap-4 flex-wrap"):
            sel = kit.select_field(
                "Week", {w: idea_review.week_label(w) for w in weeks},
                value=weeks[0], width="w-72")
            link = kit.link("Open in a new tab", file_url(weeks[0]), new_tab=True)
        frame = ui.element("iframe").classes(
            "w-full h-[calc(100vh-240px)] min-h-[320px] border-0 rounded bg-white"
        ).props(f'sandbox="" title="{FRAME_TITLE}" referrerpolicy="no-referrer"')
        frame._props["src"] = file_url(weeks[0])

    @guard
    def _on_week(e) -> None:
        if e.value in weeks:
            frame._props["src"] = file_url(e.value)
            frame.update()
            link._props["href"] = file_url(e.value)
            link.update()

    sel.on_value_change(_on_week)
