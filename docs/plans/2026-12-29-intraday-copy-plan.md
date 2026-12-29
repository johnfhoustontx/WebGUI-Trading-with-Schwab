# Intraday Copy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every few minutes prod writes a rolling copy of everything it changed since the last nightly backup; the standby pulls it, a takeover applies it, and Drive holds an hourly encrypted copy.

**Architecture:** Prod builds `~/backups/intraday/` (whole snapshots of the small stores, changed plain files, and the new `gex_history.db` rows as immutable hourly SQLite pieces). The standby pulls that folder with its existing read-only rsync key into `~/standby/intraday/<BASE>/` and applies nothing until a takeover. Everything ships behind `config/standby.toml [intraday] mode = "off"`.

**Tech Stack:** Python 3.11 stdlib (`sqlite3`, `subprocess`, `fcntl`), rsync over ssh, `tar | zstd | age`, rclone, systemd user units from the two existing generators. No new dependency.

**Spec:** [docs/plans/2026-12-29-intraday-copy-design.md](2026-12-29-intraday-copy-design.md). Read it first; this plan argues from it.

## Global Constraints

- No new package. `requirements.lock` does not change.
- Every source store is opened read-only (`file:...?mode=ro`). No tool takes `paper_lock.BOOK_LOCK` or any application lock, and none adds an index or a table to a live store.
- Prod never writes to the standby. The standby reads prod only through the existing `rrsync -ro ~/backups` key; prod reads the standby only through the existing `cat ~/standby/status.json` key. No new key.
- Nothing on the standby calls Schwab, the proxy, Claude, X or Meta.
- Every interval, limit and list is in `config/standby.toml [intraday]`, read through `shared/standby_config.intraday_settings()`, with a `webgui/config_schema.py` entry (`webgui/tests/test_config_schema.py` fails otherwise).
- Tools take every path as an argument (`db_path=None` resolved at call time). Tests run on `tmp_path`, with rsync, git, rclone and ssh faked; nothing opens a live store or the network (the root `conftest.py` guards both).
- Units come only from `deploy/systemd/generate_units.py` (prod side) and `deploy/systemd/standby_units.py` (standby side). No `.service` file is committed.
- A guard of 15 lines or more that swallows an exception leaves a trace (a journal line and a counted entry in `STATE.json` or `status.json`).
- Write test files with the editor, never a heredoc. Run `tools/tests` from the repo root: `.venv/bin/python -m pytest tools/tests -q -rf` (compare the failing SET, not the count).
- Commits use `feat:` / `fix:` / `test:` / `docs:` prefixes, one per task.
- Work in this worktree; it reaches prod only through `tools/promote.sh`, outside the collection window.

## Review Focus

1. **Prod's disk fills while a set is being built.** Expected: the run stops before writing, keeps the previous complete set, and alerts; it never takes the trading stack's disk. Test in Task 5 (`min_free_gb`).
2. **`gex_history.db` is busy, missing or mid-migration when the run reads it.** Expected: the gamma export is skipped this run and counted; the small stores and files are still copied. Test in Task 5.
3. **The 20:00 backup runs while an intraday run is in flight, or finishes between two runs.** Expected: the base changes only on a generation that carries `BACKUP_OK`, the new set is built beside the old one, and the standby never sees a set whose pieces and `BASE` disagree. Tests in Tasks 5 and 6.
4. **Rows written outside a weekday session** (futures gamma from Sunday 17:00 on a Friday base; a holiday). Expected: pieces are named by date AND hour, so two days' 17:00 hours never collide. Test in Task 3.
5. **A pull is killed halfway, or two sets are on the standby.** Expected: a leftover `.incoming` folder is reused or cleared by the next pull and never applied; a takeover applies only accepted sets, oldest base first. Tests in Tasks 6 and 7.

---

## File structure

| File | Responsibility |
|---|---|
| `shared/standby_config.py` (modify) | `intraday_settings()` and its defaults |
| `config/standby.toml`, `webgui/config_schema.py` (modify) | the `[intraday]` table and its catalogue entries |
| `tools/backup_local.py` (modify) | extract `swept_files(root)` so the nightly and intraday sweeps are one function |
| `tools/intraday_set.py` (create) | the set's layout: names, which stores and files belong, the pull's allow-list, `STATE.json` read and write. Pure, no I/O beyond the paths it is given |
| `tools/intraday_gex.py` (create) | `GEX_TABLES`, export of pieces, merge of pieces |
| `tools/intraday_copy.py` (create) | prod's 5-minute run |
| `tools/standby_status.py` (create) | the one locked read-merge-write of `~/standby/status.json` |
| `tools/standby_sync.py` (modify) | use `standby_status`; `RsyncRemote` intraday methods; prune sets; call the proof |
| `tools/intraday_pull.py` (create) | the standby's 2-minute pull and the "prod is silent" push |
| `tools/intraday_apply.py` (create) | apply held sets to a checkout |
| `tools/standby_failover.py` (modify) | `takeover` and `drill` call apply; `become_standby` clears the stale set |
| `tools/intraday_proof.py` (create) | the nightly comparison |
| `tools/intraday_offsite.py` (create) | the hourly Drive copy |
| `tools/intraday_watch.py` (create) | prod's in-session check of the standby, and the Status view |
| `deploy/systemd/generate_units.py`, `standby_units.py`, `deploy/standby/provision.sh` (modify) | the units |
| `webgui/pages/status.py`, `webgui/page_help.py` (modify) | the "Intraday copy" line |

Tests: `shared/tests/test_standby_config.py`, `tools/tests/test_intraday_*.py` (one per tool), `tools/tests/test_standby_sync.py`, `tools/tests/test_standby_failover.py`, `tools/tests/test_backup_local.py`, `tests/test_standby_units.py`, `webgui/tests/test_status.py`, `webgui/tests/test_config_schema.py`. All sit in suites CI already runs; no new CI row.

---

### Task 1: Settings

**Files:**
- Modify: `shared/standby_config.py`, `config/standby.toml`, `webgui/config_schema.py`
- Test: `shared/tests/test_standby_config.py`, `webgui/tests/test_config_schema.py` (existing guard)

**Interfaces:**
- Produces: `standby_config.intraday_settings() -> dict` with exactly these keys and defaults (bounds in brackets; a value outside them is its default):

| key | default | bounds |
|---|---|---|
| `mode` | `"off"` | one of `INTRADAY_MODES = ("off", "measure", "on")` |
| `interval_min` | 5 | 1..60 |
| `pull_interval_min` | 2 | 1..30 |
| `large_store_mb` | 200 | 1..100000 |
| `large_every_n_runs` | 3 | 1..100 |
| `rederive_window_min` | 90 | 0..1440 |
| `keep_sets` | 4 | 1..30 |
| `store_timeout_s` | 60 | 5..900 |
| `backup_pages` | 2000 | 100..1000000 |
| `backup_sleep_ms` | 20 | 0..1000 |
| `max_consecutive_skips` | 3 | 1..100 |
| `min_free_gb` | 10 | 1..500 |
| `stale_min` | 20 | 5..720 |
| `peer_silent_min` | 10 | 2..720 |
| `offsite_every_min` | 60 | 0..1440 (0 = no Drive copy) |
| `offsite_max_mb` | 1500 | 50..20000 |
| `proof_tolerance_rows` | 0 | 0..1000000 |

- [ ] **Step 1: Write the failing tests** in `shared/tests/test_standby_config.py`:

```python
def test_intraday_defaults(monkeypatch):
    monkeypatch.setattr(standby_config, "load", lambda: {})
    s = standby_config.intraday_settings()
    assert s["mode"] == "off" and s["interval_min"] == 5 and s["pull_interval_min"] == 2
    assert s["rederive_window_min"] == 90 and s["keep_sets"] == 4 and s["min_free_gb"] == 10
    assert set(s) == set(standby_config.DEFAULTS["intraday"])

def test_intraday_bad_values_fall_back(monkeypatch):
    monkeypatch.setattr(standby_config, "load", lambda: {"intraday": {
        "mode": "ON", "interval_min": 0, "stale_min": True, "offsite_every_min": 0}})
    s = standby_config.intraday_settings()
    assert s["mode"] == "off" and s["interval_min"] == 5 and s["stale_min"] == 20
    assert s["offsite_every_min"] == 0          # 0 is a real value: no Drive copy
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest shared/tests/test_standby_config.py -q -rf`. Expected: both fail with `AttributeError: intraday_settings`.
- [ ] **Step 3: Implement** `DEFAULTS["intraday"]`, `INTRADAY_MODES`, `INTRADAY_BOUNDS` and `intraday_settings()` beside `watch_settings()`, using the existing `_table` and `_int`.
- [ ] **Step 4: Add the `[intraday]` table** to `config/standby.toml` exactly as the design's Configuration block, plus `min_free_gb = 10`, each line with a comment. Add one `Section("Intraday copy", ...)` to the `standby.toml` entry in `webgui/config_schema.py` with a `Field` per key; the section text says the prod-side values are read on prod and `pull_interval_min` / `keep_sets` / `peer_silent_min` on the standby (reuse the existing `_ON_BOX` wording).
- [ ] **Step 5: Run** `shared/tests/test_standby_config.py` and `webgui/tests/test_config_schema.py`. Expected: pass.
- [ ] **Step 6: Commit** `feat(standby): the intraday copy's settings`.

---

### Task 2: The set's layout and membership

**Files:**
- Create: `tools/intraday_set.py`
- Modify: `tools/backup_local.py` (extract the data-tree sweep from `main`)
- Test: `tools/tests/test_intraday_set.py`, `tools/tests/test_backup_local.py`

**Interfaces:**
- Produces in `backup_local`: `swept_files(root: Path) -> list[Path]`, the plain files of `DATA_TREES` under `root` (no `.db`, `.db-wal`, `.db-shm`, nothing under `SWEEP_EXCLUDE`), sorted. `main` uses it; behaviour unchanged.
- Produces in `intraday_set`:
  - constants `DIR = "intraday"`, `BASE = "BASE"`, `GIT_HEAD = "GIT_HEAD"`, `STATE = "STATE.json"`, `DELETED = "DELETED.txt"`, `DB_DIR = "db"`, `FILES_DIR = "files"`, `GEX_DIR = "gex"`, `NEIGHBOURS_DIR = "neighbours"`, `GEX_STORE = "options-scanner/gex_history.db"`, `PARTIAL = ".partial"`.
  - `small_stores(root: Path) -> list[Path]`: `backup_local.db_paths(root)` minus every `backup_local.linkable` path and minus `GEX_STORE`.
  - `plain_files(root: Path) -> list[Path]`: the `EXTRA_FILES` that exist plus `backup_local.swept_files(root)`.
  - `changed_since(src: Path, base_copy: Path) -> bool`: true when `base_copy` is missing, or size or `st_mtime_ns` differ.
  - `allowed_set_path(rel: PurePosixPath) -> bool`: true for `BASE`, `GIT_HEAD`, `STATE.json`, `DELETED.txt`; for `db/<p>` and `files/<p>` when `standby_sync.allowed_path(p)`; for `gex/<name>` when `PIECE_RE` matches; for `neighbours/...` under the same rule `standby_sync` applies to a generation's neighbours. False for anything else, any `..`, any absolute path, any `-wal` / `-shm`.
  - `PIECE_RE = re.compile(r"^(live|closed-\d{8}-\d{2}(\.\d+)?)\.db$")`.
  - `read_state(folder: Path) -> dict | None` (None when absent or unreadable) and `write_state(folder: Path, state: dict) -> None` (temp file, then `os.replace`).

- [ ] **Step 1: Write the failing tests** (`tools/tests/test_intraday_set.py`), building a scratch checkout under `tmp_path` with one small store, `options-scanner/gex_history.db`, `options-scanner/gex_archive.db`, `shared/tokens.json`, `webgui/data/settings.json` and `webgui/data/voice/x.mp3`:

```python
def test_membership_is_the_nightly_sweep_minus_named_exceptions(checkout):
    stores = {p.relative_to(checkout).as_posix() for p in iset.small_stores(checkout)}
    nightly = {p.relative_to(checkout).as_posix() for p in bl.db_paths(checkout)}
    assert stores == nightly - {"options-scanner/gex_history.db", "options-scanner/gex_archive.db"}
    files = {p.relative_to(checkout).as_posix() for p in iset.plain_files(checkout)}
    assert files == {"shared/tokens.json", "webgui/data/settings.json"}

@pytest.mark.parametrize("rel,ok", [
    ("STATE.json", True), ("db/options-scanner/data/signals.db", True),
    ("gex/live.db", True), ("gex/closed-20261229-14.db", True), ("gex/closed-20261229-14.2.db", True),
    ("files/shared/tokens.json", True), ("files/tools/evil.py", False),
    ("gex/closed-14.db", False), ("db/x.db-wal", False), ("../x", False), ("tools/x.py", False)])
def test_allowed_set_path(rel, ok):
    assert iset.allowed_set_path(pathlib.PurePosixPath(rel)) is ok
```

  Add to `test_backup_local.py`: `swept_files` on the same scratch checkout returns `webgui/data/settings.json` and not the `.mp3`, and a run of `main` still copies the same files as before (the existing generation test must stay green).
- [ ] **Step 2: Run** both files. Expected: import errors.
- [ ] **Step 3: Implement** `swept_files` (move the loop body out of `main`), then `intraday_set.py`.
- [ ] **Step 4: Run** `tools/tests/test_intraday_set.py tools/tests/test_backup_local.py -q -rf`. Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): the intraday set's layout and membership`.

---

### Task 3: Export the gamma pieces

**Files:**
- Create: `tools/intraday_gex.py`
- Test: `tools/tests/test_intraday_gex.py`

**Interfaces:**
- Produces:
  - `GEX_TABLES: dict[str, Rule]` where `Rule = namedtuple("Rule", "kind key fmt fingerprint")`:

    | table | kind | key | fmt | fingerprint (SQL aggregate) |
    |---|---|---|---|---|
    | `snapshots` | `append` | `ts` | `epoch` | `count(*), total(net_total), total(length(gex_json))` |
    | `gex_term_snapshots` | `append` | `timestamp_ct` | `text_ct` | `count(*), total(net_gex_usd)` |
    | `hiro_minutes` | `append` | `ts` | `epoch` | `count(*), total(impact)` |
    | `flow_contract_days` | `whole_from` | `session_date` | `date` | none |

  - `unnamed_tables(conn) -> list[str]`: user tables in the store that `GEX_TABLES` does not name (ignore `sqlite_%`).
  - `base_marks(gex_copy: Path) -> dict`: for each `append` table the max key in the generation's copy (None for an empty table), plus `"day"`, the CT date of the newest `snapshots.ts` as `YYYY-MM-DD` (today's date when empty).
  - `export(src: Path, gex_dir: Path, *, marks: dict, now: datetime, recheck_min: int, prior: dict | None) -> dict`: writes pieces and returns the `gex` block for `STATE.json`: `{"pieces": {name: {"hour": "YYYYMMDD-HH", "fp": {table: [..]}}}, "last": {table: key}, "rows": {table: n}}`.
  - `class GexBusy(Exception)`: raised when the source cannot be read within the timeout the caller set on the connection.

Rules the tests pin:
- An hour is a Central clock hour, named `YYYYMMDD-HH`. `text_ct` keys are already Central text; `epoch` keys are converted with the process's local zone (the process runs in Central; `repo_paths` enforces it).
- The current hour (the hour of `now`) goes to `live.db`; every earlier hour after the base mark goes to `closed-<hour>.db`, written once to `.partial` and renamed.
- `flow_contract_days` rows with `session_date >= marks["day"]` go whole into `live.db` every run.
- All reads happen in ONE `BEGIN` on a read-only connection.
- Re-derive check: for each closed hour that overlaps `[now - recheck_min, now]`, the fingerprint is recomputed; when it differs from `prior["pieces"][name]["fp"]`, the hour is written again as `closed-<hour>.<n>.db` with the next free `n`, and the older file is left in place.
- The pieces are created with the SOURCE's own `CREATE TABLE` text (read from `sqlite_master`), so a column a promote added is carried.
- `snapshots` is read per `(symbol, view)` with `ts > ?`, using the primary key; the tool creates no index.

- [ ] **Step 1: Write the failing tests.** A fixture builds a scratch `gex_history.db` with `gex_history_db.init_schema` (import the module the way `tools/archive_gex.py` does) and a helper `add_minute(conn, ts, symbols=("SPY",))` that inserts one `snapshots` row per view, one `hiro_minutes` row, and one term row.

```python
def test_every_table_has_a_rule(gex):
    assert ig.unnamed_tables(sqlite3.connect(gex)) == []

def test_an_unnamed_table_is_reported(gex):
    c = sqlite3.connect(gex); c.execute("CREATE TABLE new_thing (a)"); c.commit()
    assert ig.unnamed_tables(c) == ["new_thing"]

def test_hours_before_now_are_closed_and_the_current_hour_is_live(gex, tmp_path):
    # base mark 13:59; minutes at 14:05, 14:40, 15:10; now = 15:12
    state = ig.export(gex, out, marks=marks_1359, now=at(15, 12), recheck_min=90, prior=None)
    assert sorted(p.name for p in out.iterdir()) == ["closed-20261229-14.db", "live.db"]
    assert rows(out / "closed-20261229-14.db", "snapshots") == 2 * VIEWS
    assert rows(out / "live.db", "snapshots") == 1 * VIEWS
    assert state["last"]["snapshots"] == ts(15, 10)

def test_a_closed_piece_is_never_rewritten(gex, tmp_path):
    s1 = ig.export(gex, out, marks=marks_1359, now=at(15, 12), recheck_min=0, prior=None)
    before = (out / "closed-20261229-14.db").stat().st_mtime_ns
    ig.export(gex, out, marks=marks_1359, now=at(15, 17), recheck_min=0, prior=s1)
    assert (out / "closed-20261229-14.db").stat().st_mtime_ns == before

def test_a_late_rederive_makes_a_numbered_piece(gex, tmp_path):
    s1 = ig.export(gex, out, marks=marks_1359, now=at(15, 12), recheck_min=90, prior=None)
    update_net_total(gex, ts(14, 40), 123.0)            # the raw feed's catch-up
    ig.export(gex, out, marks=marks_1359, now=at(15, 17), recheck_min=90, prior=s1)
    assert (out / "closed-20261229-14.1.db").is_file() and (out / "closed-20261229-14.db").is_file()

def test_the_same_clock_hour_on_two_days_does_not_collide(gex, tmp_path):
    # Friday base; futures rows Sunday 17:05 and Monday 17:05; now = Monday 18:00
    names = sorted(p.name for p in export_weekend(gex, out).iterdir())
    assert "closed-20261227-17.db" in names and "closed-20261228-17.db" in names

def test_flow_days_from_the_base_day_are_whole_in_live(gex, tmp_path): ...
    # a row dated the base day, updated after the base: live.db holds its NEW values

def test_a_new_column_is_carried(gex, tmp_path):
    # ALTER snapshots ADD COLUMN extra REAL on the source; the piece has the column and its values

def test_a_killed_run_leaves_no_partial_as_a_piece(gex, tmp_path, monkeypatch):
    # os.replace raises on the first closed piece: no closed-*.db exists, only *.partial
```

- [ ] **Step 2: Run** `tools/tests/test_intraday_gex.py`. Expected: import error.
- [ ] **Step 3: Implement** `GEX_TABLES`, `unnamed_tables`, `base_marks`, `export`. The hour bucket of an epoch key: `datetime.fromtimestamp(ts).strftime("%Y%m%d-%H")`.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): export gex_history's new rows as hourly pieces`.

---

### Task 4: Merge the gamma pieces

**Files:**
- Modify: `tools/intraday_gex.py`
- Test: `tools/tests/test_intraday_gex.py`

**Interfaces:**
- Produces:
  - `piece_order(gex_dir: Path) -> list[Path]`: closed pieces by `(hour, n)` with the unnumbered file as `n = 0`, then `live.db` last.
  - `merge(gex_dir: Path, dest: Path, *, init_schema) -> dict[str, int]`: calls `init_schema(conn)` on `dest`, then for each piece in `piece_order`, one transaction: `INSERT OR REPLACE INTO t (cols) SELECT cols FROM piece.t` over the piece's own column list. Returns rows merged per table. Raises `MergeError(piece_name, reason)` when a piece has a column `dest` lacks after `init_schema`, or a piece fails `PRAGMA quick_check`; pieces merged before it stay merged.

- [ ] **Step 1: Write the failing tests.**

```python
def test_export_then_merge_reproduces_the_source(gex, tmp_path):
    base = copy_of(gex)                       # the "nightly generation" copy
    for step in range(6):                     # six runs: new minutes, one re-derive, one tally update
        mutate(gex, step); state = ig.export(gex, out, marks=marks, now=clock(step),
                                             recheck_min=90, prior=state)
    ig.merge(out, base, init_schema=gdb.init_schema)
    for table in ig.GEX_TABLES:
        assert dump(base, table) == dump(gex, table)

def test_numbered_piece_wins_over_the_original(gex, tmp_path): ...
    # after the re-derive test's export, merged net_total at 14:40 == 123.0

def test_a_piece_column_the_destination_lacks_stops_that_piece(gex, tmp_path):
    with pytest.raises(ig.MergeError): ig.merge(out_with_extra_col, base, init_schema=lambda c: None)

def test_a_damaged_piece_is_refused_and_earlier_pieces_stay(gex, tmp_path): ...
```

- [ ] **Step 2: Run.** Expected: fail on `merge`.
- [ ] **Step 3: Implement** with `ATTACH DATABASE ? AS piece` (opened `mode=ro&immutable=1` through a URI).
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): merge the gamma pieces into a restored store`.

---

### Task 5: Prod's run (`tools/intraday_copy.py`)

**Files:**
- Create: `tools/intraday_copy.py`
- Test: `tools/tests/test_intraday_copy.py`

**Interfaces:**
- Consumes: `intraday_set.*`, `intraday_gex.export / base_marks / unnamed_tables / GexBusy`, `backup_local.verify / last_clean_generation / write_git_head / backup_neighbour`, `standby_config.intraday_settings / read_identity`.
- Produces:
  - `snapshot_store(src: Path, dst: Path, *, pages: int, sleep_ms: int, timeout_s: int) -> int`: online backup to `dst.partial` with `Connection.backup(pages=pages, sleep=sleep_ms / 1000)` and a `progress` callback that raises `StoreTimeout` past `timeout_s`; `PRAGMA quick_check` on the result; `os.replace`. Returns bytes. On any failure the `.partial` is removed and the previous `dst` is untouched.
  - `pick_base(backups: Path, standby_generations: Path) -> Path | None`: the newest folder in `backups` carrying `BACKUP_OK`; when there is none, the newest in `standby_generations` carrying `SYNCED`; else None.
  - `run(now: datetime, *, identity, repo: Path, backups: Path, settings: dict, standby_generations: Path, free_gb=shutil.disk_usage, out=print) -> dict`: one run; returns the state it wrote. `main() -> int` exits 0 for a clean or skipped run and 1 for a failed one.
- `STATE.json` keys: `mode`, `base`, `git_head`, `run_at` (ISO, Central), `run_seconds`, `run_no` (int, counts from 1 per base), `stores` (`{rel: {"bytes": n, "at": iso, "result": "ok" | "unchanged" | "skipped: <why>", "skips": n}}`), `files` (count), `deleted` (count), `gex` (Task 3's block, or `{"skipped": "<why>"}`), `failures` (list of strings).

Rules the tests pin:
- Exits without touching anything when the identity is missing, the role is not `prod`, or `mode == "off"`.
- A lock file `backups/intraday.lock` (`fcntl.flock`, non-blocking): a second run exits 0 with `out("intraday copy: previous run still going")`.
- **Free space first:** when `free_gb(backups).free < min_free_gb` GiB the run writes nothing, returns `failures = ["disk: ..."]` and `main` exits 1 (the unit's `OnFailure=` push).
- **Base:** when `pick_base` differs from the set's `BASE`, the whole new set is built in `backups/intraday.next/` and swapped in (`intraday` → `intraday.prev`, `intraday.next` → `intraday`, then `intraday.prev` removed). No base at all: exit 0, `out("no generation to sit on")`.
- **Stores:** a store is snapshotted when `changed_since` its set copy's recorded `(size, mtime_ns, wal size)`; a store above `large_store_mb` only when `run_no % large_every_n_runs == 0` or it has no copy yet. A failed or timed-out snapshot records `skipped: <why>` and adds 1 to `skips`; a success resets it. `skips >= max_consecutive_skips` adds a failure line.
- **Files:** `plain_files` that `changed_since` the base generation's copy are copied (`.partial`, rename, mode 0600) under `files/`; a set file whose source is gone, or is no longer different from the base, is removed; `DELETED.txt` lists base files (within `allowed_path`, not stores) that the checkout no longer has.
- **Neighbours:** each `standby_config.neighbours()` spec goes through `backup_neighbour` into a scratch folder, and only the files that differ from the base generation's `neighbours/` are kept under the set's `neighbours/`.
- **Gamma:** `unnamed_tables` non-empty adds a failure line naming them and skips the export; `GexBusy`, a missing store or any `sqlite3.Error` records `gex: {"skipped": ...}` and the run goes on.
- `GIT_HEAD` is rewritten every run (`write_git_head`), so a promote after the base shows.
- `STATE.json` is written last. In `measure` mode it also records the collector's cost: `run_seconds` only (the poll timings are read from the journal at rollout, Task 13).

- [ ] **Step 1: Write the failing tests** on a scratch checkout, a scratch `backups/` holding one generation made by the real `backup_local.main(["--dest", ..., "--no-offsite"])`, and an `Identity("vps2", "prod", False)`:

```python
def test_off_does_nothing(env):            # mode off: no intraday folder
def test_not_prod_does_nothing(env):       # role standby
def test_first_run_builds_a_complete_set(env):
    s = ic.run(NOW, **env)
    d = env["backups"] / "intraday"
    assert (d / "BASE").read_text().strip() == GEN and (d / "STATE.json").is_file()
    assert s["failures"] == [] and (d / "gex" / "live.db").is_file()
    assert not list(d.rglob("*.partial"))
def test_unchanged_store_is_not_copied_again(env):      # second run: result "unchanged", mtime same
def test_changed_store_is_replaced_whole(env):          # write a row; the set copy has it
def test_large_store_waits_for_its_turn(env):           # large_store_mb=0-sized trick: only on run 3
def test_file_changed_since_base_is_in_files(env)
def test_file_equal_to_base_is_not(env)
def test_file_deleted_since_base_is_listed(env)
def test_low_disk_writes_nothing_and_fails(env):
    s = ic.run(NOW, **env, free_gb=lambda p: Usage(free=1 * 2**30))
    assert s["failures"] and not (env["backups"] / "intraday").exists()
def test_busy_gex_skips_gamma_and_keeps_the_rest(env, monkeypatch):
    monkeypatch.setattr(ig, "export", raise_(ig.GexBusy("locked")))
    s = ic.run(NOW, **env); assert "skipped" in s["gex"] and s["stores"]
def test_unnamed_gex_table_is_a_failure(env)
def test_three_skips_of_one_store_is_a_failure(env)
def test_new_generation_starts_a_new_set_swapped_whole(env):
    ic.run(NOW, **env); make_generation(env, later=True); ic.run(LATER, **env)
    assert (env["backups"] / "intraday" / "BASE").read_text().strip() == GEN2
    assert not (env["backups"] / "intraday.next").exists()
def test_generation_without_backup_ok_is_not_a_base(env)
def test_promoted_box_uses_the_last_synced_generation(env):   # empty backups, SYNCED in standby gens
def test_second_run_while_locked_exits_clean(env)
def test_killed_between_snapshot_and_state_keeps_the_old_state(env, monkeypatch)
def test_git_head_follows_a_promote(env)
```

- [ ] **Step 2: Run.** Expected: import error.
- [ ] **Step 3: Implement** `intraday_copy.py`. `main` resolves `repo = repo_paths.REPO_ROOT`, `backups = ~/backups`, `standby_generations = standby_config.sync_settings()["generations"]`, prints one summary line (`intraday copy: ok base=<gen> stores=<n changed>/<n> gex_rows=<n> <seconds>s`).
- [ ] **Step 4: Run** the file, then the whole `tools/tests` suite. Expected: pass, failing set unchanged.
- [ ] **Step 5: Commit** `feat(standby): prod's intraday copy run`.

---

### Task 6: The standby's pull

**Files:**
- Create: `tools/standby_status.py`, `tools/intraday_pull.py`
- Modify: `tools/standby_sync.py` (`_write_status` callers, `RsyncRemote`)
- Test: `tools/tests/test_standby_status.py`, `tools/tests/test_intraday_pull.py`, `tools/tests/test_standby_sync.py`

**Interfaces:**
- Produces in `standby_status`: `update(home: Path, mutate: Callable[[dict], None]) -> dict`: under `fcntl.flock` on `~/standby/status.lock`, read `status.json` (`{}` when absent or unreadable), call `mutate(status)`, write it with the existing temp-then-replace, return it. `read(home) -> dict`.
- `standby_sync.run` changes: it builds its own keys as today and applies them with `standby_status.update(home, lambda s: s.update(own))`; `main`'s early-failure write too. The keys `intraday` and `intraday_proof` it finds are kept. `_write_status` and `_read_status` are removed in favour of the module.
- Produces on `RsyncRemote`: `intraday_state(self) -> str | None` (the text of `intraday/STATE.json`; None on rsync exit 23) and `fetch_intraday(self, dest: Path, basis: Path | None) -> int` (`rsync -a --no-links --delete --partial --stats --exclude=*.partial --exclude=*-wal --exclude=*-shm <target>:intraday/ <dest>/`, `--link-dest=basis` when given).
- Produces in `intraday_pull`: `run(now, *, identity, remote, home: Path, repo: Path, settings: dict, sync: dict, run_cmd=subprocess.run, send=None) -> dict` returning the `intraday` status block, and `main() -> int` (always 0 unless the tool itself crashes).
- `status.json["intraday"]` keys: `attempt_at`, `result` (`accepted` | `unchanged` | `refused` | `unreachable` | `idle`), `reason`, `accepted_state_at` (prod's `run_at` of the newest accepted set), `base`, `mode`, `sets` (list of held bases, oldest first), `unreachable_since` (ISO or null), `silent_alerted` (bool).

Rules the tests pin:
- Refuses (`result = "refused"`, reason "this box has been promoted") when `standby_sync._promoted`.
- `intraday_state()` None → `idle` ("prod publishes no intraday set"); nothing else happens. A `SyncError` from the remote → `unreachable`.
- Pulls into `~/standby/intraday/<BASE>.incoming/` with the accepted `<BASE>/` as basis (hard links); a leftover `.incoming` for the same base is reused, any other `.incoming` is deleted first.
- Accept checks, in order, each a `refused` with its reason: every path passes `intraday_set.allowed_set_path`; `STATE.json` parses and its `run_at` is newer than the accepted one (equal → `unchanged`, the incoming folder is dropped); `BASE` is not older than the oldest held base; `backup_local.verify`-style `quick_check` on every `db/` store and `gex/` piece whose size or mtime differs from the accepted copy; `standby_sync.shrink_refusals` on `db/` against the accepted set for `sync["shrink_stores"]`; `GIT_HEAD` matches `COMMIT_RE` and, when it differs from the last one seen, `git fetch origin` then `git merge-base --is-ancestor <commit> origin/main` succeeds (the checkout is not moved).
- Accept: `<BASE>/` → `<BASE>.old`, `.incoming` → `<BASE>/`, remove `.old`.
- More than `keep_sets` held sets: nothing is deleted; `result = "refused"`, reason names the count; `send` is called once (flag kept in the status block).
- **Prod silent:** on `unreachable`, `unreachable_since` is set once. When it is older than `peer_silent_min` and `now` is inside the collection window of a trading day and `silent_alerted` is false: `send("Prod has not answered", [...])`, set the flag. On the next reachable run with the flag set: `send("Prod answers again", [...])`, clear both. The window test goes through `shared.market_calendar`; use the predicate the options scheduler uses for `[windows.collection]` and add no new window constant.
- `send` defaults to `shared.notify.system_alert.send`; a send that raises is printed, never fatal.

- [ ] **Step 1: Write the failing tests.** `test_standby_status.py`: two `update` calls with disjoint keys keep both; an unreadable file starts from `{}`. `test_standby_sync.py`: a run over a status file holding `intraday` and `intraday_proof` keeps them. `test_intraday_pull.py` uses a `FakeRemote` whose `fetch_intraday` copies a scratch prod set built by Task 5's `run`:

```python
def test_idle_without_a_prod_set(env)
def test_first_pull_is_accepted(env):
    b = ip.run(NOW, **env)
    assert b["result"] == "accepted" and (env["home"] / "standby/intraday" / GEN / "STATE.json").is_file()
def test_same_state_is_unchanged(env)
@pytest.mark.parametrize("damage,word", [
    (plant("files/tools/evil.py"), "path"), (corrupt("db/options-scanner/data/signals.db"), "quick_check"),
    (shrink("db/options-scanner/data/signals.db"), "shrank"), (older_base, "older"),
    (bad_commit, "GIT_HEAD"), (commit_off_main, "origin/main")])
def test_refusals_keep_the_accepted_set(env, damage, word):
    ip.run(NOW, **env); before = snapshot(accepted(env)); damage(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and word in b["reason"] and snapshot(accepted(env)) == before
def test_a_new_base_is_held_beside_the_old_one(env):
    ip.run(NOW, **env); new_base(env); b = ip.run(LATER, **env); assert b["sets"] == [GEN, GEN2]
def test_a_killed_pull_is_not_a_set(env):          # fetch raises midway: only *.incoming exists, sets == []
def test_too_many_sets_alerts_once_and_deletes_nothing(env)
def test_promoted_box_refuses(env)
def test_silent_prod_pushes_once_in_the_window_and_once_on_return(env, sent)
def test_silent_prod_outside_the_window_does_not_push(env, sent)
def test_pull_keeps_the_syncs_keys(env):           # status.json result/generation untouched
```

- [ ] **Step 2: Run** the three files. Expected: fail.
- [ ] **Step 3: Implement** `standby_status.py`, switch `standby_sync` to it, add the two `RsyncRemote` methods, then `intraday_pull.py`.
- [ ] **Step 4: Run** `tools/tests -q -rf`. Expected: pass; `test_standby_sync.py` and `test_standby_watch.py` unchanged in outcome.
- [ ] **Step 5: Commit** `feat(standby): the standby pulls and checks the intraday set`.

---

### Task 7: Apply at a takeover

**Files:**
- Create: `tools/intraday_apply.py`
- Modify: `tools/standby_failover.py` (`takeover`, `drill`, `become_standby`, `main`'s arguments)
- Test: `tools/tests/test_intraday_apply.py`, `tools/tests/test_standby_failover.py`

**Interfaces:**
- Consumes: `intraday_set`, `intraday_gex.merge / MergeError`, `standby_sync.move_code / allowed_path / SKIP_RESTORE / _finished / SYNCED`, `restore_backup.integrity`.
- Produces:
  - `sets_to_apply(sets_root: Path, checkout_generation: str | None) -> list[Path]`: accepted set folders (name matches `standby_sync.GEN_RE`, holds `STATE.json`, `mode == "on"`) whose base is the checkout's generation or later, oldest first. With `checkout_generation=None`, all of them.
  - `apply(repo: Path, sets_root: Path, *, generations: Path, init_schema, run=subprocess.run, out=print, archive: bool = True) -> dict` returning `{"applied": [bases], "skipped": [(base, why)], "fell_back": [rel paths], "code": "moved to <commit>" | "unchanged" | "move failed: <why>", "current_to": iso | None}`. Never raises.
- `takeover(..., intraday: bool = True)`; CLI flag `--no-intraday`.

Rules the tests pin:
- The checkout's generation is the newest folder in `generations` carrying `SYNCED`.
- **Code first:** the newest applied set's `GIT_HEAD`, when it differs from `git rev-parse HEAD` of `repo`, goes through `standby_sync.move_code(commit, repo, run)`. If that raises, NOTHING is applied and `code` says why.
- For each set, oldest first: every `db/<rel>` is copied to `<repo>/<rel>.intraday`, checked with `restore_backup.integrity`, then `os.replace`d over the store, and the store's stale `-wal` / `-shm` are removed; a failed check deletes the `.intraday` file, leaves the nightly store and adds `<rel>` to `fell_back`. Every `files/<rel>` is copied over (0600) unless `rel` is in `SKIP_RESTORE`. Every path in `DELETED.txt` that passes `allowed_path` is unlinked. `neighbours/` goes over `home`'s folders by the same file rule `restore_neighbours` uses for plain files (no venv rebuild here).
- Gamma: `merge(set/gex, repo / GEX_STORE, init_schema=init_schema)`; a `MergeError` adds `options-scanner/gex_history.db (<piece>: <why>)` to `fell_back` and the takeover goes on with whatever merged.
- `current_to` is the newest applied set's `run_at`.
- `archive=True` moves each applied set to `~/standby/intraday.applied-<YYYY-MM-DD>/<BASE>/`.
- In `takeover`: called after the sync unit is stopped and BEFORE `standby_units.uninstall` (nothing has changed yet if it fails outright); its printout uses `out` and starts with `"  intraday copy: data is current to <time>"` or `"  intraday copy: none applied (<why>)"`, then one `!!` line per `fell_back` entry. It never changes `takeover`'s return value.
- In `drill`: `apply` runs against a scratch copy of only the files the sets touch (`repo=tmp`, `archive=False`) and prints the same lines; the standby's checkout and sets are unchanged.
- In `become_standby`: after the predemote backup succeeds, `~/backups/intraday`, `intraday.next`, `intraday.prev` are removed.

- [ ] **Step 1: Write the failing tests.**

```python
def test_same_base_applies_stores_files_and_gamma(env):
    r = ia.apply(**env)
    assert r["applied"] == [GEN] and r["fell_back"] == []
    assert dump(env["repo"] / "options-scanner/gex_history.db", "snapshots") == dump(PROD_GEX, "snapshots")
    assert read(env["repo"] / "shared/tokens.json") == NEW_TOKENS
def test_two_sets_apply_oldest_first(env)             # evening set's store wins; the day's gamma is all there
def test_older_base_is_skipped(env)
def test_measure_set_is_skipped(env)
def test_incoming_folder_is_never_applied(env)
def test_damaged_store_falls_back_and_the_rest_apply(env):
    corrupt(set_dir / "db/options-scanner/data/signals.db")
    r = ia.apply(**env); assert r["fell_back"] == ["options-scanner/data/signals.db"]
    assert integrity(env["repo"] / "options-scanner/data/signals.db") == "ok"
def test_later_commit_moves_the_code_first(env, fake_git)
def test_failed_code_move_applies_nothing(env, fake_git):
    r = ia.apply(**env); assert r["applied"] == [] and r["code"].startswith("move failed")
def test_new_column_merges_after_init_schema(env)
def test_deleted_file_is_removed_and_a_path_outside_the_allow_list_is_not(env)
def test_standby_toml_override_is_never_overwritten(env)
def test_applied_sets_are_archived(env)
# test_standby_failover.py
def test_takeover_applies_before_any_change_and_goes_on_when_apply_reports_fallbacks(...)
def test_takeover_no_intraday_skips_it(...)
def test_drill_leaves_checkout_and_sets_unchanged(...)
def test_become_standby_removes_the_stale_set(...)
```

- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement** `intraday_apply.py`, then the three call sites and the CLI flag. `init_schema` is passed in by the caller: `standby_failover` imports `gex_history_db` the way `tools/archive_gex.py` does and passes `gex_history_db.init_schema`.
- [ ] **Step 4: Run** `tools/tests -q -rf`. Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): a takeover applies the intraday copy`.

---

### Task 8: The nightly proof and the set pruning

**Files:**
- Create: `tools/intraday_proof.py`
- Modify: `tools/standby_sync.py` (`_sync`, after the restore and before `SYNCED` is written)
- Test: `tools/tests/test_intraday_proof.py`, `tools/tests/test_standby_sync.py`

**Interfaces:**
- Produces: `compare(set_dir: Path, generation: Path, *, tolerance_rows: int) -> list[str]`: one sentence per difference; `[]` when the set agrees with the generation. `prune_sets(sets_root: Path, restored: str) -> list[str]`: deletes every set whose base is OLDER than `restored` (the generation just restored) and returns their names; the set on `restored` itself is kept.

Rules the tests pin:
- For each `append` table: the rows in the set's pieces (deduplicated as `merge` would) are counted against the generation's `gex_history.db` rows with a key after the set's base mark and up to the set's `last` key. A count that differs by more than `tolerance_rows`, or a `last` key the generation does not hold, is a sentence naming the table and both numbers.
- For each `db/` store: the generation's store must not be SMALLER than the snapshot by more than `max_shrink_pct` (reuse `shrink_refusals`).
- A set whose `mode` is `off`, or no set on the previous base: `[]` and the proof is recorded as `"none"`.
- `_sync` writes `status["intraday_proof"] = {"result": "ok" | "differs" | "none", "base": ..., "detail": [first 5 sentences], "at": iso}` through the same status update, then calls `prune_sets`. A proof that differs does NOT fail the night (`result` stays `synced`).
- `standby_watch.assess` gains one check after its existing ones: `intraday_proof.result == "differs"` returns `"the intraday copy differed from the nightly backup: <first sentence>"`.

- [ ] **Step 1: Write the failing tests** (`ok` when the set came from the same source; `differs` when 3 rows are deleted from a piece; tolerance 5 hides it; `none` without a set; pruning keeps the restored base's set and drops older ones; the night stays `synced`; the watch line).
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tools/tests -q -rf`. Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): every night proves the day's intraday copy`.

---

### Task 9: The hourly Drive copy

**Files:**
- Create: `tools/intraday_offsite.py`
- Test: `tools/tests/test_intraday_offsite.py`, `tools/tests/test_backup_local.py`

**Interfaces:**
- Consumes: `backup_local.archive_command / age_recipient / zstd_level / zstd_threads / archive_stem / RCLONE_REMOTE`.
- Produces: `REMOTE_DIR = RCLONE_REMOTE + "/intraday"`, `NAME = "intraday.tar.zst.age"`, `run(now, *, identity, backups: Path, settings: dict, run_cmd=subprocess.run, out=print) -> tuple[bool, str]`, `main() -> int`.

Rules the tests pin:
- Does nothing (exit 0) unless role is `prod`, `mode` is `measure` or `on`, and `offsite_every_min > 0`.
- Skips when the set's `STATE.json` `run_at` equals the one recorded in `backups/intraday.offsite.json` at the last upload.
- Packs a hard-linked snapshot of the set (`cp -al intraday intraday.pack`, removed afterwards) so a 5-minute run swapping files mid-pack cannot tear the archive; output `backups/intraday.tar.zst.age.partial`.
- Larger than `offsite_max_mb`: not uploaded, `(False, "... MB over the limit")`, exit 1.
- `measure`: packs, records the size in `intraday.offsite.json`, uploads nothing.
- `on`: `rclone copyto <file> REMOTE_DIR/intraday.new.tar.zst.age`, `rclone check`-verified as `backup_local.upload` does, then `rclone deletefile --drive-use-trash=false REMOTE_DIR/NAME` (a missing file is fine), then `rclone moveto` the new name to `NAME`. The local archive is deleted after a verified upload.
- `archive_stem(NAME)` is `"intraday"` and `backup_local._generation_date("intraday")` is None, so the nightly rotation neither counts nor deletes it: pinned by a test in `test_backup_local.py`, together with `select_keep(["intraday", ...])` keeping it without spending a slot.

- [ ] **Step 1: Write the failing tests** with a fake `run_cmd` recording argv (unchanged set skips; over-limit refuses; measure uploads nothing; the three rclone calls in order with `--drive-use-trash=false`; a failed check leaves the old Drive file; the rotation test above).
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): an hourly encrypted Drive copy of the intraday set`.

---

### Task 10: Prod's in-session watch and the Status line

**Files:**
- Create: `tools/intraday_watch.py`
- Modify: `webgui/pages/status.py`, `webgui/page_help.py`
- Test: `tools/tests/test_intraday_watch.py`, `webgui/tests/test_status.py`

**Interfaces:**
- Consumes: `standby_watch.fetch_status`, `standby_config`, `shared.notify.system_alert.send`, `shared.bus.Bus`.
- Produces:
  - `assess(status_text: str | None, now: datetime, stale_min: int) -> str | None`: None when healthy; else one of `"standby did not answer"`, `"standby status unreadable"`, `"the standby has not pulled since <time>"` (its `intraday.accepted_state_at` older than `stale_min`), `"the standby refused the copy: <reason>"`.
  - `run(now, *, identity, settings, fetch, send, state_path: Path, publish) -> str | None`; `main() -> int` (always 0).
  - The cache view `cache:system:intraday_copy`, payload `{"mode", "last_run", "run_seconds", "standby_accepted", "standby_result", "offsite_at", "offsite_mb", "problem"}`; all times ISO Central; `problem` is `assess`'s sentence or null.

Rules the tests pin:
- Does nothing unless role is `prod` and `mode` is `measure` or `on`; outside the collection window of a trading day it publishes the view and sends nothing.
- One alert when a problem first appears (`TITLE = "The intraday copy is behind"`), none while it persists, one `"The intraday copy has caught up"` when it clears. The flag is in `logs/intraday_watch/state.json`.
- The Status page shows one line, "Intraday copy", built from the view through `bus_client.read`: mode; "last copy 14:55, standby has it to 14:55, Drive 14:00"; the problem sentence in the warning colour when set; "off" when the mode is off or the view is absent. Tailwind classes only, colours from the theme's state tokens; no `.style`.
- `page_help.py`'s Status entry gains two sentences saying what the line means and that a takeover uses this copy.

- [ ] **Step 1: Write the failing tests** (the four `assess` sentences and the healthy case; alert once, silence, recovery once; outside the window no send; not prod no-op; the Status line's three states rendered from a fake bus).
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** The publisher reads prod's own `~/backups/intraday/STATE.json` and `intraday.offsite.json` for the prod half and the standby's status for the other half.
- [ ] **Step 4: Run** `tools/tests` and `webgui/tests/test_status.py webgui/tests/test_ui_kit_guard.py webgui/tests/test_no_inline_style.py`. Expected: pass.
- [ ] **Step 5: Verify in a browser:** `tools/ui_harness.py` on the Status page with the view set to healthy, behind and absent; stop the harness after.
- [ ] **Step 6: Commit** `feat(status): the intraday copy's line and its in-session alert`.

---

### Task 11: The units

**Files:**
- Modify: `deploy/systemd/generate_units.py`, `deploy/systemd/standby_units.py`, `deploy/standby/provision.sh`
- Test: `tests/test_standby_units.py`, the existing generator tests

**Interfaces:**
- Produces in `generate_units`: `_intraday_units() -> dict` returning six units, added in `render_all` and to `timer_units()`:

| unit | runs | timer |
|---|---|---|
| `trading-<env>-intraday-copy.service` / `.timer` | `tools/intraday_copy.py` | `OnCalendar=*:0/<interval_min>`, `AccuracySec=10s`, no `Persistent` |
| `trading-<env>-intraday-offsite.service` / `.timer` | `tools/intraday_offsite.py` | `OnCalendar=*:07` when `offsite_every_min == 60`, else `*:0/<offsite_every_min>` offset by 2 minutes; the timer is omitted when it is 0 |
| `trading-<env>-intraday-watch.service` / `.timer` | `tools/intraday_watch.py` | `OnCalendar=Mon..Fri *:0/15` |

  Each service: `Type=oneshot`, no `PartOf`, no `[Install]`, the same `WorkingDirectory` / `TZ` / `EnvironmentFile` lines as `_standby_watch_units`, `TimeoutStartSec` 240 (copy), 3600 (offsite), `NOTIFY_TIMEOUT_SEC` (watch), `Nice=10` and `IOSchedulingClass=idle` on copy and offsite, and the copy and offsite services wrapped by `_with_failure_alert`. None carries the start fence: each script checks the role itself, as `standby_watch.py` does.
- Produces in `standby_units`: `INTRADAY_SERVICE = "standby-intraday.service"`, `INTRADAY_TIMER = "standby-intraday.timer"` (`OnCalendar=*:0/<pull_interval_min>`, `AccuracySec=10s`, `TimeoutStartSec=900`, no failure alert: an unreachable prod is recorded, not a unit failure). `render()` returns them; `activate` enables both timers; `uninstall` removes all four files, so `takeover` (which already calls `uninstall`) stops the pull.
- `provision.sh`: no new step (it already runs `standby_units --install`); its closing text gains one line naming the pull timer.

- [ ] **Step 1: Write the failing tests:** the six prod units render with the intervals from settings; no `PartOf=`; the offsite timer is absent at 0; `standby_units.render()` holds four units plus the notifier; `uninstall` removes four; no rendered unit contains a literal port or `/home/` path not from `repo_paths`; the existing "every stack service requires the fence" test still passes (these are not stack services: assert they are excluded the same way the backup and watch units are).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_standby_units.py tests -q -rf -k "units or standby"`. Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests -q -rf` and `tools/tests -q -rf`. Expected: pass.
- [ ] **Step 5: Commit** `feat(standby): the intraday copy's units`.

---

### Task 12: Documentation

**Files:**
- Modify: `docs/dev-prod-environments.md` (sections 11 and 13), `docs/plans/2026-11-22-warm-standby-design.md` (the "More often than daily" non-goal: one sentence pointing here), `docs/manuals/` Technical Reference (cadences) and User Guide (System Status), `docs/manuals/diagrams/make_diagrams.py` if a diagram shows the backup flow, `docs/CHANGELOG.md`, `CLAUDE.md` (one line), `tools/pull_backups.ps1` (only if Step 1 finds a problem)

- [ ] **Step 1: Check the workstation pull.** Read `tools/pull_backups.ps1` and confirm its "newest generation" pick and its prune match only `<env>_YYYY-MM-DD_HHMM` names, so `~/backups/intraday` is neither pulled as a generation nor deleted. If either is wrong, fix it and its test in this task.
- [ ] **Step 2: Runbook section 13** gains "The intraday copy": what runs where (add the three prod timers and the standby pull to the table), the modes, how to read `STATE.json` and the `intraday` block of `status.json`, what a takeover prints, `--no-intraday`, the alerts and what each means, and the one-time step on the box that is already a standby:

```bash
cd /home/administrator/dev && .venv/bin/python -m deploy.systemd.standby_units --install
```

- [ ] **Step 3: Runbook section 11** gains "Restoring with the Drive intraday archive": fetch `gdrive:TradingBackups/intraday/intraday.tar.zst.age`, decrypt and unpack beside the generation it names in `BASE`, restore that generation as today, then `.venv/bin/python tools/intraday_apply.py --sets <folder> --into <checkout>` (add that small CLI to `intraday_apply.main` in this task, with a test that it calls `apply` with `archive=False`).
- [ ] **Step 4: The manuals, the CHANGELOG entry and the CLAUDE.md line:** "The intraday copy (`tools/intraday_*.py`) follows the nightly sweep; a new `gex_history.db` table needs a rule in `intraday_gex.GEX_TABLES`, and `~/backups/intraday` is never a generation." Run `tests/test_claude_md_size.py`.
- [ ] **Step 5: Build the manuals** with `build_docs.py` and commit `docs: the intraday copy`.

---

### Task 13: Rollout (the operator's steps; nothing here is code)

- [ ] **Step 1:** Merge to `main`, push, and promote outside the collection window: `ssh vps2 'cd /home/administrator/dev && tools/promote.sh'`. The mode is `off`; the new timers fire and exit at once.
- [ ] **Step 2:** On vps3, after its next nightly sync has moved its checkout to the new commit, the operator runs the install command from Task 12 Step 2. Check `systemctl --user list-timers standby-intraday.timer`.
- [ ] **Step 3:** Set `[intraday] mode = "measure"` on prod (Settings → Configuration → Warm standby). For one full session record: each run's `run_seconds` from `STATE.json`; the one-minute poll timings from `journalctl --user -u trading-prod-options_svc` against the same weekday a week earlier; the pack size in `intraday.offsite.json`; the standby's `intraday` block; next morning, `intraday_proof`.
- [ ] **Step 4: Pass** (the design's rule): no poll slower than the week before by more than its normal spread, no run longer than half the interval, the pieces' row counts equal to the day's, a proof of `ok`, a pack under `offsite_max_mb`. If the run is too slow, raise `backup_sleep_ms` or `interval_min` and measure again.
- [ ] **Step 5:** Set `mode = "on"`. Confirm the Drive file exists and the Status line reads healthy. Run the monthly drill on vps3 and read its intraday lines.
- [ ] **Step 6:** Record the measured numbers in the design's "Known losses" and the runbook.

---

## Not in this plan

- The two questions the design leaves open for the operator (a backup of vps3's Mailcow mail; a different Drive cadence). The second is a config value; the first is separate work.
- The Redis-only key list (design, "Known losses"): a read-only investigation to do during Task 13's measure session, reported to the operator as a question if any key's loss could repeat an X or Meta post.
