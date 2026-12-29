"""A report's picture is made before its page, off the command lane."""
import pathlib
import time

import pytest

import repo_paths
from services.options_svc import handlers, report_pages, report_pictures
from services.options_svc.tests.test_x_report_pages import (  # noqa: F401 -- report_env is a fixture
    REPORT, _card_png, _cmd, report_env)
from shared import social_cards

PID = "2026-09-22-4-midday"


@pytest.fixture
def studio(monkeypatch):
    """Pictures on, the worker's jobs held in a list, ``make`` scripted."""
    got = {"jobs": [], "png": _card_png(), "asked": [], "reports": []}
    monkeypatch.setattr(report_pictures.studio, "available", lambda: True)
    monkeypatch.setattr(report_pictures.studio, "make_report",
                        lambda title, page: got["reports"].append((title, page)) or got.get("own"))
    monkeypatch.setattr(report_pictures.studio, "make",
                        lambda title, text, **k: got["asked"].append((title, text, k)) or got["png"])
    monkeypatch.setattr(report_pictures.worker, "submit", lambda key, fn: got["jobs"].append(fn) or True)
    return got


def test_the_page_waits_for_the_picture(report_env, studio, monkeypatch):  # noqa: F811
    used = []
    real = report_pages.write
    monkeypatch.setattr(report_pages, "write", lambda root, report, png, **k: used.append(png) or real(root, report, png, **k))
    handlers.handle_command(report_env["bus"], _cmd())
    assert not (report_env["root"] / "r").exists() and not report_env["texts"]
    (job,) = studio["jobs"]
    job()
    assert used == [studio["png"]]
    assert (report_env["root"] / "r" / PID / "index.html").is_file()
    assert f"/r/{PID}/" in report_env["texts"][0]
    title, _text, kw = studio["asked"][0]
    assert title == REPORT["headline"] and kw["eyebrow"] == "MIDDAY REPORT · SEP 22"


def test_a_report_uses_the_report_layout_first(report_env, studio):  # noqa: F811
    studio["own"] = _card_png()
    handlers.handle_command(report_env["bus"], _cmd())
    studio["jobs"][0]()
    assert studio["reports"][0][0] == REPORT["headline"] and not studio["asked"]
    assert (report_env["root"] / "r" / PID / "card.jpg").is_file()


def test_no_picture_means_the_plain_card(report_env, studio):  # noqa: F811
    studio["png"] = None
    handlers.handle_command(report_env["bus"], _cmd())
    studio["jobs"][0]()
    assert (report_env["root"] / "r" / PID / "card.jpg").is_file()
    assert report_env["texts"]


def test_the_time_a_picture_takes_does_not_age_the_report(report_env, studio, monkeypatch):  # noqa: F811
    handlers.handle_command(report_env["bus"], _cmd())
    now = time.time()
    monkeypatch.setattr(handlers.time, "time", lambda: now + 50 * 60)
    studio["jobs"][0]()
    assert report_env["texts"]


def test_a_restart_part_way_picks_the_report_up(report_env, studio):  # noqa: F811
    bus = report_env["bus"]
    handlers.handle_command(bus, _cmd())
    handlers.start_report_pictures(bus)              # the first job died with the process
    assert len(studio["jobs"]) == 2
    studio["jobs"][1]()
    assert report_env["texts"]
    handlers.start_report_pictures(bus)
    assert len(studio["jobs"]) == 2                  # done: nothing left to pick up


def test_a_report_whose_page_is_up_is_not_made_again(report_env, studio):  # noqa: F811
    handlers.handle_command(report_env["bus"], _cmd())
    studio["jobs"][0]()
    handlers.handle_command(report_env["bus"], _cmd())
    assert len(studio["jobs"]) == 1


def test_the_reports_are_listed_for_the_social_page(report_env):  # noqa: F811
    handlers.handle_command(report_env["bus"], _cmd())
    page = report_env["root"] / "r" / PID / "index.html"
    assert page.is_file()
    (row,) = report_pictures.cards()
    assert row["key"] == f"report:{PID}" and social_cards.KEY_RE.fullmatch(row["key"])
    assert row["jpg"] == f"r/{PID}/card.jpg" and row["png"] is None
    assert row["title"] and REPORT["headline"][:20] in row["title"]
    assert f"https://{repo_paths.SITE_HOST}/r/{PID}/" in row["x_text"]
    assert "Full report on our website." in row["meta_text"] and "#stockmarket" in row["meta_text"]
    env = report_env["bus"].cache_get(report_pictures.CACHE_CARDS)
    assert [r["key"] for r in env.payload["cards"]] == [row["key"]]


def test_the_wording_is_the_watchers():
    """The row's post is what ``x-poster`` writes for the same report."""
    js = (pathlib.Path(repo_paths.REPO_ROOT) / "x-poster" / "src" / "feeds.js").read_text(encoding="utf-8")
    for tag in ("$SPY", "$QQQ", "#StockMarket", "#investing", "Full report ", "on our website. The address is on the picture."):
        assert tag in js
