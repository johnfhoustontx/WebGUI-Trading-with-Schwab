"""The X poller, ported line for line from the Node feed's ``src/poller.js``.

Baseline on add (page 1 becomes hidden ``baseline`` rows), then posts going
forward only: catch-up after downtime follows the cursor until it reaches known
territory (up to ``max_pages``; an unfinished catch-up leaves a visible gap),
reposts below the known frontier are never back-filled, and a post counts as
live only on page 1 of a recent poll and within ``live_slack_min`` of the last
good check.

Node constants come from the ``[poller]`` config section: ``3 * intervalMs`` is
``recent_factor * (interval + the last cycle's length)``, ``OLD_POST_SLACK_MS`` is ``live_slack_min``,
``NOT_FOUND_LIMIT`` is ``not_found_limit``, ``maxPages`` is ``max_pages``,
``PAGE_GAP_MS`` / ``ACCOUNT_GAP_MS`` are ``page_gap_s`` / ``account_gap_s`` and
the backoff steps are ``backoff_s``.

⚠ The live window is the one place this departs from the Node rule. Node's
window was ``recent_factor * interval``, but an account is checked once per
CYCLE, which is the interval plus the cycle itself, and a cycle over 30
accounts had grown to about 126 s: each account was checked about every 186 s,
past the 180 s window, and from 2026-11-24 10:30 no post was live (none marked
NEW, all sorted at their posting time). The window now adds the length of the
last cycle that ran to its end (``Poller._cycle_ms``), so adding accounts
cannot close it.

``Poller`` replaces ``createPoller`` minus its timers (the scheduler loop owns
those). ``run_cycle`` runs in a worker thread while ``add_account`` may run in a
command thread, so each handle has its own lock: a cycle holds an account's lock
only while polling that account, and an add never waits behind other accounts.
"""
import logging
import threading
import time

from services import _degrade
from services.xfeed_svc import _trace, config
from services.xfeed_svc.mapping import map_status, scrub

log = logging.getLogger("xfeed_svc.poller")

AREA = "xfeed.poller"
INTERNAL_ERROR = "internal error"

_MIN_INTERVAL_S = 30


def _now_ms() -> int:
    return int(time.time() * 1000)


def _interval_s(cfg) -> int:
    return max(_MIN_INTERVAL_S, int(cfg["interval_s"]))


def backoff_ms(fail_count: int, steps_s=(60, 120, 300)) -> int:
    steps = list(steps_s)
    i = min(max(int(fail_count), 1), len(steps)) - 1
    return int(steps[i] * 1000)


def assign_sort_times(items, *, live, first_seen_at, last_ok_at):
    """Sort times for new items, given in timeline order (newest first).

    Live items sort at the moment they were first seen; caught-up items at their
    real time. Caught-up reposts borrow the time of the nearest newer original
    post, clamped to [last_ok_at, first_seen_at].
    """
    if live:
        return [first_seen_at for _ in items]
    lo = last_ok_at if last_ok_at is not None else 0
    out = []
    for i, p in enumerate(items):
        if p["type"] != "repost":
            out.append(p["created_at"])
            continue
        t = None
        j = i - 1
        while j >= 0 and t is None:
            if items[j]["type"] != "repost":
                t = items[j]["created_at"]
            j -= 1
        j = i + 1
        while j < len(items) and t is None:
            if items[j]["type"] != "repost":
                t = items[j]["created_at"]
            j += 1
        if t is None:
            t = lo
        out.append(min(max(t, lo), first_seen_at))
    return out


def _fetch_page(fx, handle, cursor=None, with_replies=True):
    """Fetch one page. Page 1 tries the with-replies timeline and falls back to
    the plain timeline; later pages must stay on whichever timeline served page 1
    (cursors are not interchangeable)."""
    if cursor:
        return fx.fetch_statuses(handle, cursor=cursor, with_replies=with_replies), with_replies
    r = fx.fetch_statuses(handle, with_replies=True)
    if r["status"] == "ok":
        return r, True
    plain = fx.fetch_statuses(handle, with_replies=False)
    return (plain, False) if plain["status"] == "ok" else (r, True)


def _map_all(results, handle):
    return [p for p in (map_status(s, handle) for s in results) if p]


def _profile_from(results, handle):
    for s in results:
        author = s.get("author") or {}
        if (author.get("screen_name") or "").lower() == handle:
            return scrub({"display_name": author.get("name"), "avatar_url": author.get("avatar_url") or None})
    for s in results:
        rt = s.get("reposted_by") or {}
        if (rt.get("screen_name") or "").lower() == handle:
            return scrub({"display_name": rt.get("name"), "avatar_url": rt.get("avatar_url") or None})
    return {"display_name": handle, "avatar_url": None}


def take_baseline(store, fx, handle, *, now, group_name=None) -> dict:
    """Add (or re-add) an account: everything currently on page 1 becomes the hidden baseline."""
    r, _ = _fetch_page(fx, handle)
    if r["status"] != "ok":
        return {"ok": False, "reason": "not_found" if r["status"] == "not_found" else r.get("error")}
    existing = store.get_account(handle)
    profile = _profile_from(r["results"], handle)
    if existing and profile["display_name"] == handle:
        profile["display_name"] = existing["display_name"]
        profile["avatar_url"] = existing["avatar_url"]
    store.upsert_account(handle, display_name=profile["display_name"], avatar_url=profile["avatar_url"],
                         now=now, group_name=group_name)
    store.insert_posts([{**p, "first_seen_at": now, "sort_at": p["created_at"], "origin": "baseline"}
                        for p in _map_all(r["results"], handle)])
    store.record_check(handle, now=now, ok=True, next_check_at=0)
    return {"ok": True, "account": store.get_account(handle)}


def live_window_ms(cfg, cycle_ms=0) -> int:
    """How recent an account's last good check must be for its new posts to be
    live: ``recent_factor`` times the time between two checks of one account,
    which is the interval plus the length of a cycle (``cycle_ms``, the last
    one that ran to its end; 0 before one has)."""
    cycle = cycle_ms if isinstance(cycle_ms, (int, float)) and cycle_ms > 0 else 0
    return int(cfg["recent_factor"] * (_interval_s(cfg) * 1000 + cycle))


def _changed(account, result) -> bool:
    """Whether one account's poll changed what a reader of the views sees.

    Publishing rebuilds every view over the whole posts table (about half a
    second at 30,000 posts), and it ran after EVERY polled account: 33 rebuilds a
    cycle, around the clock, with the market closed (the 2026-12-05 audit,
    DB-01). A poll that found nothing changes only the account's check times,
    which the publish at the end of the cycle carries. ``result`` is None when
    the poll faulted (the fault was recorded as a failed check)."""
    was_failing = (account.get("fail_count") or 0) > 0
    if result is None:
        return not was_failing
    if result.get("new_posts") or result.get("gap"):
        return True
    return (result.get("status") != "ok") != was_failing


_RETENTION_DEFAULT = 45
_RETENTION_MAX = 36_500
PRUNE_EVERY_MS = 3_600_000


def retention_days(full_cfg) -> int:
    """``[retention] posts_days``: a whole number of days, 0 = keep every post;
    anything else reads as 45."""
    sec = full_cfg.get("retention") if isinstance(full_cfg, dict) else None
    v = sec.get("posts_days") if isinstance(sec, dict) else None
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= _RETENTION_MAX:
        return _RETENTION_DEFAULT
    return v


def poll_account(store, fx, account, *, now, cfg, sleep=time.sleep, force_catchup=False, cycle_ms=0,
                 keep_from=None) -> dict:
    """Poll one account once. Returns the newly visible feed rows and any gap that was recorded.

    ``keep_from`` (ms) is the retention window's start: an original created
    before it is never new. It was pruned, so it is unseen again, and a pinned
    one would otherwise come back as a catch-up post (audit DB-04)."""
    handle = account["handle"]
    max_pages = int(cfg["max_pages"])
    old_post_slack_ms = cfg["live_slack_min"] * 60_000
    baseline_at = account["baseline_at"] if account.get("baseline_at") is not None else 0
    last_ok_at = account["last_ok_at"] if account.get("last_ok_at") is not None else baseline_at
    live = (not force_catchup and account.get("last_ok_at") is not None
            and now - account["last_ok_at"] < live_window_ms(cfg, cycle_ms))

    def fail(r):
        not_found = r["status"] == "not_found"
        streak = (account.get("not_found_streak") or 0) + 1 if not_found else 0
        if not_found:
            error = "not found" if streak >= cfg["not_found_limit"] else "not found (retrying)"
        else:
            error = r.get("error")
        store.record_check(handle, now=now, ok=False, error=error, not_found_streak=streak,
                           next_check_at=now + backoff_ms((account.get("fail_count") or 0) + 1, cfg["backoff_s"]))
        return {"new_posts": [], "gap": None, "status": r["status"]}

    # An item is "known" if we've stored it before, or it's an original post from before the last good check.
    def known(it):
        return it["seen"] or (it["post"]["type"] != "repost" and it["post"]["created_at"] < last_ok_at)

    items = []  # {post, page, seen} in timeline order across pages
    ids = set()
    cursor = None
    with_replies = True
    page = 0
    done = False

    while page < max_pages:
        if page > 0:
            sleep(cfg["page_gap_s"])
        r, res_with_replies = _fetch_page(fx, handle, cursor, with_replies)
        if page == 0:
            with_replies = res_with_replies
        if r["status"] != "ok":
            if page == 0:
                return fail(r)
            break  # keep earlier pages; the unfetched remainder becomes a visible gap below
        posts = [p for p in _map_all(r["results"], handle) if p["status_id"] not in ids]
        ids.update(p["status_id"] for p in posts)
        seen = store.seen_ids(handle, [p["status_id"] for p in posts])
        page_items = [{"post": p, "page": page, "seen": p["status_id"] in seen} for p in posts]
        items.extend(page_items)
        page += 1
        # Stop once this page reaches known territory at its bottom. A seen item higher up is not enough:
        # the with-replies timeline puts an old (seen) thread parent right above a new reply.
        bottom_original = next((it for it in reversed(page_items) if it["post"]["type"] != "repost"), None)
        if not page_items or (any(known(it) for it in page_items)
                              and (bottom_original is None or known(bottom_original))):
            done = True
            break
        if not r.get("cursor_bottom"):
            done = True
            break
        cursor = r["cursor_bottom"]

    gap = None
    if not done:
        originals = [it["post"]["created_at"] for it in items if it["post"]["type"] != "repost"]
        gap = store.insert_gap(handle=handle, from_at=last_ok_at,
                               to_at=min(originals) if originals else last_ok_at, now=now)

    # Unseen reposts are new only above the known frontier. Below it they are older timeline items that slid
    # onto the page (a deletion, a bigger page, or the plain-timeline fallback) and must not be back-filled.
    first_known = next((i for i, it in enumerate(items) if known(it)), -1)
    last_fresh_original = next(
        (i for i in range(len(items) - 1, -1, -1)
         if not items[i]["seen"] and items[i]["post"]["type"] != "repost"
         and items[i]["post"]["created_at"] >= last_ok_at), -1)
    frontier = max(float("inf") if first_known == -1 else first_known, last_fresh_original + 1)

    shown = []
    hidden = []
    for i, it in enumerate(items):
        if it["seen"]:
            continue
        p = it["post"]
        # older originals pre-date the account being added
        is_new = i < frontier if p["type"] == "repost" else p["created_at"] >= baseline_at
        if is_new and keep_from is not None and p["type"] != "repost" and p["created_at"] < keep_from:
            is_new = False
        (shown if is_new else hidden).append(it)

    def is_live(it):
        return (live and not gap and it["page"] == 0
                and (it["post"]["type"] == "repost" or it["post"]["created_at"] >= last_ok_at - old_post_slack_ms))

    live_items = [it["post"] for it in shown if is_live(it)]
    catch_items = [it["post"] for it in shown if not is_live(it)]
    live_times = assign_sort_times(live_items, live=True, first_seen_at=now, last_ok_at=last_ok_at)
    catch_times = assign_sort_times(catch_items, live=False, first_seen_at=now, last_ok_at=last_ok_at)
    rows = [
        *({**p, "first_seen_at": now, "sort_at": live_times[i], "origin": "live"} for i, p in enumerate(live_items)),
        *({**p, "first_seen_at": now, "sort_at": catch_times[i], "origin": "catchup"}
          for i, p in enumerate(catch_items)),
        *({**it["post"], "first_seen_at": now, "sort_at": it["post"]["created_at"], "origin": "baseline"}
          for it in hidden),
    ]
    store.insert_posts(rows)
    store.record_check(handle, now=now, ok=True, next_check_at=0)
    visible_ids = [row["status_id"] for row in rows if row["origin"] != "baseline"]
    return {"new_posts": store.get_posts(handle, visible_ids), "gap": gap, "status": "ok"}


class Poller:
    """Runs one poll cycle on demand; the scheduler loop decides when."""

    def __init__(self, store, fx, *, load_cfg=config.load, now_ms=_now_ms, sleep=time.sleep):
        self._store = store
        self._fx = fx
        self._load_cfg = load_cfg
        self._now_ms = now_ms
        self._sleep = sleep
        # Handles polled OK (or baselined) since this Poller was created; each
        # handle is only touched under its own account lock.
        self._polled_since_start = set()
        self._locks = {}
        self._locks_guard = threading.Lock()
        self._cycle_guard = threading.Lock()
        self._stop = threading.Event()
        # The length of the last cycle that ran to its end (ms): widens the
        # live window (``live_window_ms``). 0 until one has.
        self._cycle_ms = 0

    def _cfg(self):
        return self._load_cfg()["poller"]

    def _keep_from(self, now):
        days = retention_days(self._load_cfg())
        return now - days * 86_400_000 if days else None

    def maintain(self) -> None:
        """Drop the stored raw copies once, and prune posts past the retention
        window at most hourly. Never raises: a fault is counted."""
        now = self._now_ms()
        last = getattr(self, "_last_prune", None)
        if last is not None and now - last < PRUNE_EVERY_MS:
            return
        self._last_prune = now
        try:
            self._store.drop_raw_once()
            keep_from = self._keep_from(now)
            if keep_from is not None:
                self._store.prune_posts(before=keep_from)
        except Exception as exc:  # noqa: BLE001 - housekeeping never stops a poll
            _degrade.degraded(AREA, detail=_trace.where("pruning old posts", exc), exc_info=False)

    def stop(self) -> None:
        """Ask a running cycle to finish: it polls no further account. Shutdown calls this."""
        self._stop.set()

    def resume(self) -> None:
        """Undo ``stop`` (a restarted loop in the same process)."""
        self._stop.clear()

    def interval_s(self) -> int:
        return _interval_s(self._cfg())

    def account_lock(self, handle) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(handle)
            if lock is None:
                lock = self._locks[handle] = threading.Lock()
            return lock

    def add_account(self, handle, group_name) -> dict:
        """Baseline under the handle's lock, then mark it polled so its next poll can be live."""
        with self.account_lock(handle):
            r = take_baseline(self._store, self._fx, handle, now=self._now_ms(), group_name=group_name)
            if r["ok"]:
                self._polled_since_start.add(handle)
            return r

    def _record_fault(self, account, exc) -> None:
        """An unexpected fault inside ``poll_account`` (its write rolled back): count
        it and record a failed check with a backoff, so the account shows an error
        and is not re-polled into the same fault every cycle. A fault while
        recording is counted too and never breaks the cycle."""
        _degrade.degraded(AREA, detail=_trace.where("polling an account", exc), exc_info=False)
        try:
            now = self._now_ms()
            self._store.record_check(
                account["handle"], now=now, ok=False, error=INTERNAL_ERROR, not_found_streak=0,
                next_check_at=now + backoff_ms((account.get("fail_count") or 0) + 1, self._cfg()["backoff_s"]))
        except Exception as exc2:
            _degrade.degraded(AREA, detail=_trace.where("recording a poll fault", exc2), exc_info=False)

    def run_cycle(self, on_change, on_new=None) -> None:
        """Poll every due account. ``on_change()`` follows each account whose poll
        changed what a reader sees (``_changed``: new posts, a gap, or the account
        going into or out of an error); an account polled with nothing new does not
        call it, because the caller publishes once more when the cycle ends;
        ``on_new(account, posts)`` gets an account's newly visible posts (the
        Discord feed), and a fault in it is counted and never stops the cycle."""
        if not self._cycle_guard.acquire(blocking=False):
            return  # a cycle is already running
        try:
            started = self._now_ms()
            due = [a for a in self._store.list_accounts(active_only=True)
                   if (a["next_check_at"] or 0) <= started]
            for i, due_account in enumerate(due):
                if i > 0:
                    self._sleep(self._cfg()["account_gap_s"])
                if self._stop.is_set():
                    return      # shutting down: no further account, no on_change for it
                handle = due_account["handle"]
                with self.account_lock(handle):
                    account = self._store.get_account(handle)
                    if not account or not account["active"]:
                        continue
                    force_catchup = handle not in self._polled_since_start or account["fail_count"] > 0
                    r = None
                    try:
                        polled_at = self._now_ms()
                        r = poll_account(self._store, self._fx, account, now=polled_at, cfg=self._cfg(),
                                         sleep=self._sleep, force_catchup=force_catchup,
                                         cycle_ms=self._cycle_ms,
                                         keep_from=self._keep_from(polled_at))
                        if r["status"] == "ok":
                            self._polled_since_start.add(handle)
                    except Exception as exc:
                        self._record_fault(account, exc)
                if on_new is not None and r and r.get("new_posts"):
                    try:
                        on_new(account, r["new_posts"])
                    except Exception as exc:
                        _degrade.degraded(AREA, detail=_trace.where("handing on new posts", exc), exc_info=False)
                if not _changed(account, r):
                    continue
                try:
                    on_change()
                except Exception:
                    log.exception("account update broadcast failed")
            # A cycle with no account due is not a cycle's length: keep the last one.
            if due:
                self._cycle_ms = max(0, self._now_ms() - started)
            self.maintain()     # the retention prune, at most hourly (audit DB-04)
        except Exception:
            log.exception("poll cycle failed")
        finally:
            self._cycle_guard.release()
