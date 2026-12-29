# The intraday copy: design

**Date:** 2026-12-29
**Status:** approved by the operator 2026-12-29. Built, on the branch, not
promoted; it ships off (`mode = "off"`). The two questions under "Open for the
operator" are still open; the design works either way. The operator's steps are
in the runbook, [section 13](../dev-prod-environments.md), "The intraday copy".

## Why

The operator asked (2026-12-29): "a design to ensure that gamma collection and
other data is not lost if either VPS2 or VPS3 go down", and then chose a
**continuous copy** over a faster takeover or a second collector, adding: "I need
you to also back up other data that is also updated intraday".

Today the only copies of prod's data are the weeknight 20:00 backup, the
standby's 22:15 sync of it, the Drive archive and the workstation pull. All four
are nightly. If prod fails at 14:55, the whole session is gone: the minute gamma
history, the flow alert record, the paper books' changes, the scalp bars, the
idea verdicts, the day's reports and cards. On the day this was written vps2 was
unreachable during the session.

This design adds a copy that runs every few minutes, so a failed prod costs
minutes of collected data, not a day.

## What it does not fix

Schwab serves no past option chain. While prod is down nothing collects, so the
minutes of the outage itself are never recovered. The operator set that aside by
choosing the continuous copy (a second collector on the standby was option C,
not chosen). The gap is as long as the outage plus the takeover.

## Goals

1. At any moment, a second box holds every store and file prod has written, at
   most `interval_min` + `pull_interval_min` old (defaults 5 + 2 minutes).
2. A takeover on the standby starts from that copy, not from last night's.
3. If the STANDBY is the box that is down, protection does not fall back to
   nightly: an encrypted copy of the same set goes to Google Drive hourly.
4. A copy that has stopped reaches the operator's phone within the session, not
   the next morning.
5. Every night proves the day's copy: the standby compares what the intraday
   copy held with the nightly generation that replaces it.
6. The roles stay symmetric. The box that holds `role = "prod"` makes the copy;
   the box that holds `role = "standby"` pulls it.

## Non-goals

- Collecting while prod is down (above).
- Automatic failover. Unchanged from the standby design.
- Copying Redis. Unchanged from the standby design: a dump carries the `cmd:*`
  streams, and a fresh consumer group replays them (paper trades, X posts, a
  live order). What is lost is listed under "Known losses".
- Copying the raw chain store (`services/feed_svc/data/raw`, about 1 GB a
  session). It stays excluded, as in the nightly backup: what is derived from it
  is in `gex_history.db`, which is copied. (*my call*)
- The standby's own data (Mailcow's mail on vps3). See "Open for the operator".

## Anti-goals (a failure even if it "works")

- The copy slowing or blocking the one-minute collection, or holding a paper
  book's lock.
- Prod able to write anything on the standby. The standby still pulls, through
  the read-only key it has.
- A half-written store being restored at a takeover.
- The intraday copy replacing a NEWER store with an older one (after a missed
  night, or on a box that has already been promoted).
- A takeover that refuses to start because the intraday copy is damaged. Old
  data beats none: it falls back to the nightly store, loudly.

## Constraints

- **One Schwab sign-in.** Nothing on the standby may call Schwab or run the
  proxy.
- **No passwordless sudo.** Every new unit is a `systemd --user` unit from
  `generate_units.py` (prod side) or the standby's own unit pair.
- **The standby's key on prod can only read `~/backups`** (`rrsync -ro`), and
  prod's key on the standby can only `cat ~/standby/status.json`. The design
  uses both as they are and adds no new key.
- **`gex_history.db` is 2.4 GB and written every minute** in the session. A
  whole-file snapshot of it every few minutes is not affordable (measured sizes
  below; SQLite's online backup restarts when another connection writes).
- **Configurable by default**: every interval, limit and list goes in
  `config/standby.toml` with a `config_schema.py` entry.
- **The suite cannot open a live store or the network**; the tools take their
  paths as arguments.

## What changes during a day (measured on the 2026-12-28 generation)

| Data | Size | Written | How it is copied |
|---|---|---|---|
| `options-scanner/gex_history.db` | 2,388 MB (5 sessions, about 480 MB a session) | every minute in the session; every 5 minutes overnight when futures gamma is on | **new rows only** (the delta, below) |
| `services/options_svc/data/scalp.db` | 288 MB | 5-minute bars, the calls, live range forecasts | whole snapshot when changed |
| every other `*.db` the nightly backup takes (paper account, Ledger, `signals.db`, `trades.db`, `alert_log.db`, `idea_context.db`, `live_orders.db`, `news.db`, `xfeed.db`, `momentum.db`, `breadth.db`, `iv_history.db`, `symbol_profile.db`, `blog.db`, the proxy's call counts, ...) | under 200 MB together | through the day | whole snapshot when changed |
| `gex_archive.db`, `gex_archive_months/*.db` | 2,554 MB | once, after the close | not in the intraday copy; the nightly generation carries them |
| the plain files of `DATA_TREES` (trade idea cards, site reports, blog documents, `webgui/data`, `config/local`, `entries.json`, ...) | small | through the day | changed files |
| `EXTRA_FILES` (`shared/tokens.json`, `proxy_tokens.json`, `webgui_auth.json`, `sentiment_bridge.json`, `ideas.json`, `operator_toggles.json`, `.env`, ...) | small | tokens about every 30 minutes; the rest rarely | changed files |
| the neighbours (`cos-hub`'s store, the market reports' output) | small | through the day | as the nightly backup takes them, when changed |

The rule for "which stores": **the same sweep as the nightly backup**
(`backup_local.db_paths`, `DATA_TREES`, `EXTRA_FILES`, `SWEEP_EXCLUDE`,
`DB_EXCLUDE`, the neighbours), minus `LINK_UNCHANGED` (the archive) and with
`gex_history.db` handled by the delta. A store added tomorrow is in the intraday
copy without anyone remembering it. A test pins that the intraday set equals the
nightly set minus those named exceptions.

## Approaches

| | What it is | Loss if prod dies | Trade-off |
|---|---|---|---|
| **1. Snapshots plus a gamma delta** (chosen) | Every few minutes prod snapshots the small stores and appends the new gamma rows to a small file; the standby pulls the folder | minutes | One new merge step at takeover, with its own tests |
| 2. Whole snapshots of everything | The nightly method, run more often | 30 to 60 minutes | No merge, but a 2.4 GB snapshot of a store written every minute restarts and competes with the collector for the disk |
| 3. Litestream | A separate program ships each store's write log within seconds | seconds | A new outside binary takes over checkpointing on every live store, the paper books included; a second, untested restore path |

The operator picked **1** on 2026-12-29, with the hourly Drive copy.

## Design

Written for today's roles (vps2 prod, vps3 standby). Every tool reads the role
from `~/.config/neuralstrike/box.toml`, so each statement holds with the boxes
swapped.

### 1. On prod: `tools/intraday_copy.py`

A timer, `trading-prod-intraday-copy.timer`, generated by `generate_units.py`,
every `[intraday] interval_min` (5) minutes at second `copy_start_sec` (40),
around the clock, starting two minutes past the 5-minute marks (02:40, 07:40),
because the gamma poll is heaviest on those marks. It is NOT part of `trading-prod.target`: a promote does not
stop it, and it reads stores whether the stack is up or not. It exits at once
unless the box's role is `prod` and `[intraday] mode` is not `off`. Runs never
overlap (a lock file, through `tools/file_lock.py`; a run that finds the lock
held says so and exits 0).

Each run writes into ONE rolling folder, `~/backups/intraday/`, which the
standby's existing read-only key can already read:

```
~/backups/intraday/
  BASE                  the nightly generation this set sits on top of (its name)
  GIT_HEAD              the commit prod is running now (a promote after BASE moves it)
  STATE.json            written LAST: mode, run time, each store's size and check
                        result, the delta's pieces and last ts per table, skips, failures
  db/<rel path>.db      a consistent snapshot of each small store
  files/<rel path>      the plain files that differ from BASE's copy, same layout
                        as a generation
  DELETED.txt           plain files BASE holds that prod no longer has
  gex/closed-<YYYYMMDD>-<HH>.db
                        the gamma rows of each finished hour since BASE: never
                        written again (dated, so a weekend's futures hours and
                        Monday's never share a name)
  gex/live.db           the current hour's rows, rebuilt whole each run
  neighbours/...        as files/: only what differs from BASE
```

`files/` and `neighbours/` hold only what CHANGED since `BASE`, not a mirror:
the market reports' folder alone is about 0.7 GB, and a mirror would put it in
every Drive upload. (*builder-check finding; my call*)

- **Small stores.** A store is snapshotted only when it changed since the last
  run (modification time of the file and of its `-wal`). The snapshot is taken
  with the online backup API into `<name>.partial`, given `PRAGMA quick_check`,
  and renamed over the previous one. A reader therefore sees the old complete
  snapshot or the new complete one, never a half. A store larger than
  `[intraday] large_store_mb` (200) is snapshotted every
  `large_every_n_runs` (3) runs, so `scalp.db` moves every 15 minutes. A
  neighbour's store copy carries its source's write time, in the nightly backup
  too, which is how an unchanged one is recognised.
- **Plain files.** A file whose size or modification time differs from BASE's
  copy (or that BASE lacks) is copied to `.partial` and renamed. A file BASE
  holds and prod no longer has is named in `DELETED.txt`. SQLite's `-wal`,
  `-shm` and `-journal` files are never copied, here or by the nightly backup. A
  file that vanishes mid-run is skipped. A neighbour folder that is missing is a
  failure, never a list of deletions. Files are created readable by their owner
  only.
- **The gamma delta.** See section 2.
- **Never blocks the stack.** Every source is opened read-only. The tool takes
  no application lock and never `paper_lock.BOOK_LOCK`. The online backup is
  given a page budget per step with a sleep between steps
  (`[intraday] backup_pages`, `backup_sleep_ms`), and a store that cannot be
  snapshotted within `store_timeout_s` is skipped this run, recorded in
  `STATE.json`, and tried again next run.
- **A new nightly generation resets the set.** `BASE` is the newest generation
  by date of the box's own clean ones and the ones it synced as a standby. When
  that changes, the run starts a new set on top of it: new gamma pieces
  beginning a recheck window before that generation's last gamma `ts`, and
  `BASE` rewritten. The new set is built beside the old one and swapped in with a
  rename, so the standby can always pull a complete set.
- **A box with no generation of its own** (a standby just promoted: its
  generations are in `~/standby/generations`, and its first own backup may be
  three days away over a weekend) uses the last `SYNCED` generation as `BASE`.
  The first run after a takeover therefore re-exports the rows the takeover
  merged, and protection resumes within one interval. (*builder-check finding;
  my call: a full backup in the middle of a session would fight the collector.*)
- **Health.** The run's result is one journal line and `STATE.json`. A run with
  any failure exits non-zero and fires the existing failure push
  (`OnFailure=`), rate-limited by the notifier as today. Per-store skips do not
  push by themselves; `max_consecutive_skips` (3) for one store does.

### 2. The gamma delta (`gex/closed-<YYYYMMDD>-<HH>.db`, `gex/live.db`)

`gex_history.db` holds four tables today. Each one is given a rule in ONE table
in code (`intraday_gex.GEX_TABLES`), and a test fails when the schema has a
table that rule set does not name. A run that meets such a table copies no gamma
and fails:

| Kind | Tables | What goes in the delta |
|---|---|---|
| append-only by time | `snapshots` (key `symbol, view, ts`), `gex_term_snapshots`, `hiro_minutes` | rows by their time key, in hourly pieces |
| updated in place | `flow_contract_days` | the whole of every session date on or after BASE's day (the earlier of its newest snapshot's Central date and its newest flow session), in `live.db`, replaced each run |
| never copied | none | a future one is named with a reason, as `DB_EXCLUDE` is |

- **Pieces, never a file appended in place** (*builder-check finding; my call*).
  The standby's rsync is not coordinated with the writer, and a SQLite file
  copied mid-write can pass `quick_check` and still be wrong. So: `live.db`
  holds the current hour and is rebuilt whole each run into `.partial` and
  renamed (about 70 MB at most); when an hour ends its rows are written once to
  `closed-<YYYYMMDD>-<HH>.db` and that file is never opened for writing again. Every file
  the standby can see is complete, and a closed piece is sent once.
- Each run opens `gex_history.db` read-only and reads in ONE read transaction,
  so a minute is whole or absent. `snapshots` has no index on `ts` alone: the
  export seeks per `(symbol, view)`, and adds no index to the live store.
- The export starts `rederive_window_min` (90) minutes before the base's last
  minute and includes that minute, so a minute half written when the nightly
  snapshot was taken is completed. The `rows` figure in `STATE.json` counts the
  whole exported range, rows the base already holds included.
- A late re-derive of an older minute (the raw feed's catch-up writes minutes
  after the fact) can touch an hour already closed. Each run compares each
  recent hour's fingerprint (row count and totals) with what its piece held, and
  rebuilds one that no longer matches under a new name
  (`closed-<YYYYMMDD>-<HH>.<n>.db`). An hour older than the window is compared by
  row count alone, on every run, so a late row is never lost; a changed value
  with the same count waits for the nightly.
- Pieces are merged in the order (date, hour, n), the unnumbered piece first and
  `live.db` last (name order would be wrong: `.1.db` sorts before `.db`), every
  piece with `INSERT OR REPLACE`. A row a re-derive or the store's purge removed
  on prod stays in the merged store; the nightly proof counts such rows as
  `extra`.
- The pieces carry the table definitions of the code that wrote them. The
  merge (section 4) runs the checkout's own `init_schema` first, so a column a
  promote added exists before the rows go in.

### 3. On the standby: the pull

A second unit pair, `standby-intraday.service` + `.timer`, every
`pull_interval_min` (2) minutes. It refuses on a promoted box, exactly as the
nightly sync does.

**What switches it on is prod's set, not a local setting** (*builder-check
finding; my call*). The operator's mode lives in prod's
`config/local/standby.toml`, which the sync never copies to the standby. So the
pull runs whenever prod's `intraday/STATE.json` exists, and reads the mode from
it. The standby's own unit pair is installed once by hand on the standby
(`provision.sh` gains it; a printed command for the box that already exists),
like every other standby unit.

1. `rsync -a --delete --partial` of prod's `intraday/` into
   `~/standby/intraday/<BASE>.incoming/`, tailnet first, then the public
   address, with the copy already held as the basis, or the newest set held when
   there is none on this base yet. It holds
   `~/standby/intraday.lock` (shared with the apply and the nightly proof); a
   busy lock makes the run do nothing. It reads prod's `STATE.json` before and
   after the fetch and takes the set only if `run_at` did not move. When it did
   move, the fetched folder is kept, so that the next pull sends only the rest and
   a slow link still ends with a complete set.
2. Checks it before accepting: `STATE.json` present and newer than the one held,
   its `run_at` no further ahead of the standby's clock than `clock_skew_min`;
   every entry a regular file or folder; `BASE` and `STATE.json` agreeing; every
   gamma piece they name present;
   every path inside the allow-list (the same list the nightly sync uses, plus
   the `gex/` pieces, `GIT_HEAD` and `DELETED.txt`); `quick_check` on each
   store and piece that changed; the shrink rule (`max_shrink_pct`) on the main
   stores against the copy already held; `GIT_HEAD` is a commit on
   `origin/main` (it runs `git fetch` when the commit is new, so a takeover
   needs no network for the code, and changes nothing in the checkout).
3. Accepts by rename into `~/standby/intraday/<BASE>/`. A refused pull leaves
   the last accepted copy in place and is recorded. What it fetched is deleted,
   unless the reason was only that prod wrote meanwhile; every check runs on the
   whole folder each time.
4. **One folder per base, kept until that base is restored.** Between 20:00
   (prod's new generation) and 22:15 (the standby's sync) the standby holds the
   old base's finished set AND the new base's growing one. A set is deleted
   only when the nightly sync has restored a generation at or after the base
   that FOLLOWS it. After several failed nights it holds several sets, up to
   `[intraday] keep_sets` (4); past that the pull alerts instead of deleting.
   It never accepts a set on a base older than the oldest it holds.
5. Records its result in `~/standby/status.json` under an `intraday` key (last
   accepted `STATE` time, last attempt, result, reason), because that file is
   the one thing prod's key can read. Today the nightly sync rebuilds that file
   from scratch and the morning watch reads `checked_at` and `result` from it.
   So both writers change to read, merge their own keys and write under one
   lock file; the pull never touches the sync's keys, and the sync keeps the
   `intraday` and `intraday_proof` keys it finds.

Nothing is applied to the standby's checkout by the pull. The checkout stays
what the nightly sync made it; the nightly sync changes only in how it writes
`status.json`, in pruning the sets, and in the proof of section 5.

### 4. At a takeover: apply, then start

`standby_failover.py takeover` gains one step before it starts the stack,
`apply_intraday`:

1. **Which sets.** Every held set whose base is the checkout's generation or a
   later one, applied OLDEST BASE FIRST. A set on an older base is skipped (it
   would put older stores over newer ones). So a failure between prod's 20:00
   backup and the standby's 22:15 sync applies the finished day's set and then
   the evening's, and loses nothing. Only sets whose `STATE.json` says
   `mode = "on"` are applied; a `measure` set is unproven and is left alone.
2. **The code first.** If the newest applied set's `GIT_HEAD` differs from the
   checkout's commit (prod was promoted after the backup), the checkout moves
   to it, as the nightly sync does: a local `git checkout --detach` of a commit
   the pull already fetched, and `pip install -r requirements.lock` only if the
   lock changed (printed, because it adds minutes). If that move fails the
   takeover goes on with the nightly code and the nightly stores, applies no
   set, and says so: newer stores under older code is the one mix it refuses.
   (*builder-check finding; my call*)
3. Small stores and plain files: each is copied over the checkout's file, then
   integrity-checked; files named in `DELETED.txt` are removed. A store is
   checked before it is placed; one that fails is left at the nightly version and
   named in the printout. A file under `deploy/site/` is placed 0644, as the
   nightly restore does, because Caddy serves it as another user; every other file
   is 0600, and so are the copies in the set.
4. Gamma: `init_schema` on the checkout's `gex_history.db`, every piece
   checked, then one transaction with `INSERT OR REPLACE` from each piece in the
   order of section 2, then `quick_check`.
5. Prints, loudly, the age of the copy ("data is current to 2026-12-29 14:52 CT
   (6 minutes ago)") and every store that fell back. When the sets do not join up
   the first line says there is a gap and a line names it: between the restored
   generation and the first set's base, or between a set's last run and the next
   set's base when that is more than three refresh intervals. A store prod's last
   run had skipped is named with the time of the copy used.
6. Moves EVERY set to `~/standby/intraday.applied-<date>/`, an unapplied one
   marked with the reason, so the new prod's own first run starts clean and a
   second takeover applies nothing. Applying one later is a deliberate act with
   `tools/intraday_apply.py`.

It never stops the takeover. It first stops the pull's units and holds the
pull's lock, waiting up to `apply_lock_wait_s`. The code move needs no network
when the set's commit is already local and on the last fetched `origin/main`.
The units are rendered by the code that was in memory before the move, so the
takeover says to run `generate_units --install` afterwards. A `DELETED.txt` line
not spelled as prod writes paths is ignored and reported. `--no-intraday` applies
nothing and still moves the sets aside. The drill runs the same
step against a scratch copy of the checkout, so each monthly drill exercises
the merge without changing the standby.

`become-standby` on a returned old prod deletes its stale `~/backups/intraday/`
after the `predemote_<date>` backup it already takes, so the new standby never
serves an old set to anyone.

### 5. The nightly proof

After the 22:15 sync has restored the new generation, the standby compares it
with the set on the generation immediately before it (read from prod's list; if
that set is not held, the result is `none`). For each append table of
`gex_history.db`: the keys up to the set's last recorded one. Rows the
generation has that the set lacks (`missing`) beyond `proof_tolerance_rows` are a
difference; rows only the set has (`extra`) are counted and reported. For each
small store: the generation's copy must not be smaller than the set's by more
than `max_shrink_pct`. The result, `ok`, `differs`, `error` (could not run) or
`none`, goes to `status.json` under `intraday_proof`, and prod's morning watch
reports `differs` and `error`. A set that did not come out `ok` or `none` is kept
in the capped archive as `<base>.failed-proof`. Not compared: gamma rows after
the set's last recorded key, and `flow_contract_days`.

### 6. The Drive copy (for when the standby is the box that is down)

On prod, a unit of its own (`trading-prod-intraday-offsite.timer`, every
`[intraday] offsite_every_min` (60) minutes, at :09, between two refreshes,
because packing holds the set's lock; separate from the 5-minute run so
a slow upload never holds its lock) packs the set with `tar | zstd | age` and
the nightly's public key, and uploads it to its OWN Drive folder,
`gdrive:TradingBackups/intraday/intraday.tar.zst.age`, replacing the previous
one past the trash. One file is kept. It is in its own folder and carries no
date because the nightly rotation counts every dated archive in
`gdrive:TradingBackups` against its three slots (*builder-check finding*); the
workstation pull ignores it. It is skipped when the set has not changed since
the last upload. Late in a session it is an estimated 0.6 GB compressed (the
day's gamma rows, `scalp.db`, the small stores, the day's changed files; to be
measured in `measure` mode, which packs without uploading); `offsite_max_mb`
(1500) refuses a larger one and alerts, to protect the Drive quota. With no age
recipient nothing is uploaded. Between the delete of the old file and the rename
of the new one the name is briefly absent. `measure` packs and encrypts, records
the bytes and seconds in `~/backups/intraday.offsite.json`, and uploads nothing.
Restoring from it is the nightly restore plus `tools/intraday_apply.py` pointed
at the unpacked folder (runbook section 11).

### 7. Alerts

- **Prod watches the standby's pull.** A new timer on prod,
  `trading-prod-intraday-watch.timer`, every 15 minutes every day, reads the
  standby's `status.json` through the existing key. Inside the collection window
  it sends one Server alert, *The intraday copy is behind*, when something is
  behind (the last accepted set older than `[intraday] stale_min` (20), judged by
  its age and never by one refusal; prod's own run; the Drive copy), and one when
  all of it recovers. A standby that does not answer is pushed after two misses
  in a row. Only `mode = "on"` pushes; `measure` publishes the Status view alone.
- **The standby notices prod's silence.** When the pull has failed to reach
  prod for `peer_silent_min` (10) minutes inside the collection window, the
  standby sends one push, *Prod has not answered for N minutes*, and one when
  it answers again. It starts nothing. (*my call: it is the cheap half of the
  "faster takeover" option, and it uses the push the standby already sends for
  a failed sync.*)
- **Status page.** An "Intraday copy" line under the System Status cards: last
  run, last accepted by the standby, last Drive upload, mode. It warns *not
  checked since HH:MM* when the watch itself has stopped.

### 8. Rollout: `config/standby.toml [intraday] mode`

| mode | prod | standby |
|---|---|---|
| `off` (shipped) | nothing runs | nothing runs |
| `measure` | builds the set, records each run's seconds; packs for Drive without uploading | pulls and checks (the pull's read load on prod is part of what is measured), proves nightly; a takeover does not apply the set |
| `on` | builds, uploads hourly, the watch pushes | pulls, proves nightly; a takeover applies the set |

`measure` runs for at least one full session before `on`. Pass: no one-minute
poll slower than the week before by more than its normal spread (the software
records no poll times; compare by hand), no run longer than half the interval,
and a clean nightly proof.

The standby reads the mode from prod's set. The mode must still be set on BOTH
boxes: `config/local/standby.toml` is never copied between them, so a box that
takes over uses its own file, and without it makes no copy.

### Configuration (`config/standby.toml`, catalogued in `webgui/config_schema.py`)

```toml
[intraday]
mode = "off"                 # off | measure (build and check, a takeover ignores it) | on
interval_min = 5             # prod: how often the set is refreshed
pull_interval_min = 2        # standby: how often it pulls
watch_every_min = 15         # prod: how often the copy is checked
copy_start_sec = 40          # prod: the second of the minute a refresh starts, after that minute's gamma rows
copy_timeout_s = 1800        # prod: a refresh running longer is stopped and alerts
pull_timeout_s = 1800        # standby: a pull running longer is stopped; the next one carries on
offsite_timeout_s = 1800     # prod: a Drive copy running longer is stopped and alerts
large_store_mb = 200         # a store above this is snapshotted less often
large_every_n_runs = 3       # such a store is snapshotted every this many runs
rederive_window_min = 90     # gamma minutes checked again for a late re-derive
keep_sets = 4                # standby: sets held while nightly syncs are failing
store_timeout_s = 60         # a store not snapshotted within this is skipped until the next run
backup_pages = 2000          # online backup: pages per step
backup_sleep_ms = 20         # and the pause between steps
max_consecutive_skips = 3    # runs in a row one store may be skipped before an alert
min_free_gb = 10             # prod: below this free space a run writes nothing and alerts
stale_min = 20               # prod alerts when the standby's copy is older than this
peer_silent_min = 10         # standby alerts when prod has not answered for this long
clock_skew_min = 10          # standby refuses a set dated further ahead than this
apply_lock_wait_s = 240      # a takeover waits this long for a running pull before it applies nothing; 0 = one try
offsite_every_min = 60       # how often the set goes to Drive; 0 = no Drive copy
offsite_max_mb = 1500        # a packed set larger than this is not uploaded, and alerts
offsite_lock_wait_s = 60     # the Drive copy waits this long for a running refresh, then leaves it for next time; 0 = one try
proof_tolerance_rows = 0     # rows the nightly check may differ by before it alerts
```

### Known losses that remain

- The minutes of the outage itself (no collection).
- Up to `interval_min` + `pull_interval_min` of writes before the failure;
  up to 15 minutes for a store above `large_store_mb`.
- A few seconds at each hour boundary: prod has written the gamma pieces but not
  yet `STATE.json` when the pull's second read happens, so a takeover within
  that one pull cycle can lack the hour just closed.
- A changed value (same row count) in an hour older than the recheck window,
  until the nightly.
- A re-derive that changes only some columns (`flip`, `spot`, `atm_iv`,
  `call_prem`, `classified_vol`): the fingerprint does not see it.
- Rows a re-derive removed on prod stay in a merged store.
- Redis-only state: today's flow alert LIST (the alerts themselves are in
  `alert_log.db`), cooldown maps, the cached views (rebuilt by the services).
  Which other Redis keys are not rebuilt and have no store behind them has not
  been investigated, including any whose loss could repeat an outward action (an
  X or Meta post sent twice).
- The raw chain store.

### Tests

- The intraday set equals the nightly sweep minus the named exceptions.
- Every `gex_history.db` table has a rule; an unnamed table fails.
- Delta then merge reproduces the source: a store with rows added, rows
  re-derived inside the window and a tally row updated, exported over several
  runs and merged into a copy of the base, equals the source table by table.
- A run killed between the snapshot and the rename, and between the delta write
  and `STATE.json`, leaves a complete previous set.
- The pull refuses: a path outside the allow-list, a failed `quick_check`, a
  shrunk main store, an older base, a new base before its nightly sync.
- `apply_intraday`: same base applies; two sets apply oldest first; an older
  base is skipped; a `measure` set is skipped; a damaged store falls back and
  the takeover goes on; a set from a later commit moves the code first, and a
  failed move applies nothing; a piece with a column the checkout's table
  lacks merges after `init_schema`.
- A pull that lands while `live.db` is being replaced sees the old or the new
  file, never a part.
- `status.json`: the nightly sync keeps the `intraday` keys; the pull keeps the
  sync's.
- The Drive name never matches the nightly rotation's pattern.
- A promoted box with no generation of its own takes the last `SYNCED` one as
  its base.
- The watch alerts once when stale and once on recovery.
- All of it on scratch paths and fake rsync; nothing opens a live store or the
  network. New test files join an existing suite row in CI, or get a row.

### Documentation to change with the build

Runbook sections 11 and 13 (the copy, the pull, the takeover step, restoring
from the Drive intraday archive), the standby design's "More often than daily"
non-goal, the Technical Reference (cadences), `webgui/page_help.py` (Status),
the architecture diagram if it shows the backup flow, the CHANGELOG, and one
line in CLAUDE.md (the intraday set follows the nightly sweep; a new
`gex_history.db` table needs a rule).

## Left to the builder

- The online backup's step size and pause (`backup_pages`, `backup_sleep_ms`):
  shipped at 2000 and 20, to be tuned from the `measure` session.
- Not done: the Redis key list under "Known losses".
- Settled: the neighbours are copied by the nightly's own `backup_neighbour`,
  and the watch uses `standby_watch.fetch_status`.
- Never exercised by the tests, so the `measure` session is the test: real rsync
  through the read-only key, real rclone, age and Drive, real git and systemd on
  Linux, the refresh's run time on the 2.4 GB store, and the memory and time of
  the nightly proof on the standby.

## Open for the operator

1. **vps3's own data.** If vps3 is the box that fails, the trading data is safe
   (it is all on vps2). What lives ONLY on vps3 is Mailcow's mail. It is not in
   any backup this repo makes. Should a nightly Mailcow backup to vps2 or Drive
   be part of this work, a separate piece, or left as it is?
2. **The Drive copy's size.** An estimated 0.6 GB uploaded hourly late in a
   session, one file kept. Acceptable, or less often?

## Decided by the operator (2026-12-29)

- A continuous copy (not a faster takeover, not a second collector).
- Snapshots plus a gamma delta (approach 1), with an hourly Drive copy.
- Every other store and file that changes during the day is included.
