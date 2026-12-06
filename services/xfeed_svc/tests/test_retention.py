"""The X Feed store keeps 45 days of posts and no raw copy (audit DB-04).

Each post carried FxEmbed's whole answer in ``raw``, which nothing read: 90 of
the store's 146 MB, about 2 GB a year. The owner chose to keep 45 days of posts
(2026-12-06); 0 keeps them all.
"""
import sqlite3

import pytest

from services.xfeed_svc import config, poller as poller_mod
from services.xfeed_svc.poller import Poller, poll_account, take_baseline
from services.xfeed_svc.store import Store
from services.xfeed_svc.tests.test_poller import CFG, MIN, StubFx, no_sleep, st
from services.xfeed_svc.tests.test_store import make_post

DAY = 86_400_000


@pytest.fixture
def repo():
    s = Store(":memory:")
    s.upsert_account("a", display_name="A", avatar_url=None, now=1)
    yield s
    s.close()


def _raw_values(repo):
    return [r[0] for r in repo._c.execute("SELECT raw FROM posts")]


def test_a_new_post_is_stored_without_its_raw_copy(repo):
    repo.insert_posts([make_post(raw={"id": "big"})])
    assert _raw_values(repo) == [None]


def test_the_shipped_retention_is_45_days():
    assert config.DEFAULTS["retention"]["posts_days"] == 45
    assert poller_mod.retention_days({"retention": {"posts_days": 45}}) == 45


@pytest.mark.parametrize("bad", [-1, "45", True, None, 1.5, 100_000])
def test_a_bad_retention_reads_as_45(bad):
    assert poller_mod.retention_days({"retention": {"posts_days": bad}}) == 45


def test_zero_keeps_everything():
    assert poller_mod.retention_days({"retention": {"posts_days": 0}}) == 0


def test_pruning_drops_posts_and_gaps_older_than_the_cutoff(repo):
    old = make_post(sort_at=10, first_seen_at=10)
    new = make_post(sort_at=500, first_seen_at=500)
    repo.insert_posts([old, new])
    repo.insert_gap(handle="a", from_at=1, to_at=20, now=20)
    repo.insert_gap(handle="a", from_at=400, to_at=600, now=600)
    assert repo.prune_posts(before=100) == 1
    kept = [r[0] for r in repo._c.execute("SELECT status_id FROM posts")]
    assert kept == [new["status_id"]]
    assert [r[0] for r in repo._c.execute("SELECT to_at FROM gaps")] == [600]


def test_a_row_stored_again_recently_is_not_pruned(repo):
    """An old post seen again (a pinned one) is stored again as a hidden row;
    it must not be deleted and stored again every hour."""
    repo.insert_posts([make_post(sort_at=10, first_seen_at=900, origin="baseline")])
    assert repo.prune_posts(before=100) == 0


def test_the_stored_raw_copies_are_dropped_once_and_the_file_compacted(tmp_path):
    path = tmp_path / "xfeed.db"
    s = Store(path)
    s.upsert_account("a", display_name="A", avatar_url=None, now=1)
    s.insert_posts([make_post(sort_at=5000, first_seen_at=5000)])
    s._c.execute("UPDATE posts SET raw = ?", ("x" * 200_000,))   # an old row's copy
    s._c.execute("PRAGMA wal_checkpoint(TRUNCATE)")               # into the main file
    before = path.stat().st_size
    assert s.drop_raw_once() is True
    assert _raw_values(s) == [None]
    assert path.stat().st_size < before
    assert s.drop_raw_once() is False                             # once only
    s.close()


def _baselined_long_ago(now):
    repo = Store(":memory:")
    take_baseline(repo, StubFx([[st(id="b1", created=now - 200 * DAY)]]), "acct",
                  now=now - 100 * DAY)
    repo._c.execute("UPDATE accounts SET last_ok_at = ?", (now - MIN,))
    return repo


def test_an_original_older_than_the_window_is_never_shown_as_new():
    """A pinned post from 60 days ago, pruned, then on page 1 again."""
    now = 1_000 * DAY
    repo = _baselined_long_ago(now)
    pinned = st(id="pin", created=now - 60 * DAY)
    fresh = st(id="new", created=now - 30_000)
    r = poll_account(repo, StubFx([[pinned, fresh]]), repo.get_account("acct"),
                     now=now, cfg=CFG, sleep=no_sleep, keep_from=now - 45 * DAY)
    assert [p["status_id"] for p in r["new_posts"]] == ["new"]
    origin = dict(repo._c.execute("SELECT status_id, origin FROM posts"))
    assert origin["pin"] == "baseline"


def test_without_a_window_the_old_rule_applies():
    now = 1_000 * DAY
    repo = _baselined_long_ago(now)
    pinned = st(id="pin", created=now - 60 * DAY)
    r = poll_account(repo, StubFx([[pinned]]), repo.get_account("acct"),
                     now=now, cfg=CFG, sleep=no_sleep)
    assert [p["status_id"] for p in r["new_posts"]] == ["pin"]


def test_the_poller_prunes_at_most_hourly(monkeypatch):
    repo = Store(":memory:")
    calls = []
    monkeypatch.setattr(repo, "prune_posts", lambda before: calls.append(before) or 0)
    monkeypatch.setattr(repo, "drop_raw_once", lambda: False)
    clock = [100 * DAY]
    p = Poller(repo, StubFx([]), load_cfg=lambda: {"poller": CFG,
                                                    "retention": {"posts_days": 45}},
               now_ms=lambda: clock[0], sleep=no_sleep)
    p.maintain()
    clock[0] += 30 * MIN
    p.maintain()
    clock[0] += 31 * MIN
    p.maintain()
    assert calls == [55 * DAY, 55 * DAY + 61 * MIN]


def test_retention_off_prunes_nothing(monkeypatch):
    repo = Store(":memory:")
    calls = []
    monkeypatch.setattr(repo, "prune_posts", lambda before: calls.append(before) or 0)
    p = Poller(repo, StubFx([]), load_cfg=lambda: {"poller": CFG,
                                                    "retention": {"posts_days": 0}},
               now_ms=lambda: 100 * DAY, sleep=no_sleep)
    p.maintain()
    assert calls == []


def test_a_poll_cycle_runs_the_housekeeping(monkeypatch):
    repo = Store(":memory:")
    ran = []
    p = Poller(repo, StubFx([]), load_cfg=lambda: {"poller": CFG},
               now_ms=lambda: 100 * DAY, sleep=no_sleep)
    monkeypatch.setattr(p, "maintain", lambda: ran.append(1))
    p.run_cycle(lambda: None)
    assert ran == [1]
