"""The nightly proof: what the day's intraday set held against what the new
nightly generation holds, and the pruning of sets that are no longer needed.

The sets are built by the real export, so a change to the pieces is proved here
too. Design: docs/plans/2026-12-29-intraday-copy-design.md, section 5.
"""
import datetime as dt
import json
import pathlib
import shutil
import sqlite3
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from repo_paths import OPTIONS_SCANNER  # noqa: E402

if str(OPTIONS_SCANNER) not in sys.path:
    sys.path.insert(0, str(OPTIONS_SCANNER))

import gex_history_db as gh  # noqa: E402
from shared import standby_config  # noqa: E402
from shared.market_calendar import CT  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_gex as ig  # noqa: E402
from tools import intraday_proof as proof  # noqa: E402
from tools import intraday_pull as ip  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import standby_status  # noqa: E402
from tools import standby_sync as ss  # noqa: E402
from tools import standby_watch as sw  # noqa: E402

DAY = dt.date(2026, 12, 29)
BASE = "prod_2026-12-28_2000"
RESTORED = "prod_2026-12-29_2000"
VIEWS = ("gex", "charm", "dex", "vanna", "prem")
NIGHT = dt.datetime(2026, 12, 29, 22, 15)
PAPER = "options-scanner/data/paper_account.db"


def at(hour, minute):
    return dt.datetime.combine(DAY, dt.time(hour, minute))


def ts(hour, minute):
    return int(at(hour, minute).replace(tzinfo=CT).timestamp())


def iso(stamp):
    return dt.datetime.fromtimestamp(stamp, CT).isoformat()


def add_minute(conn, stamp):
    conn.executemany(
        "INSERT INTO snapshots (symbol, view, ts, net_total, gex_json) "
        "VALUES ('SPY', ?, ?, 1.0, ?)", [(v, stamp, b"G1") for v in VIEWS])
    conn.execute("INSERT INTO hiro_minutes VALUES ('SPY', ?, 1.0, 0.3, 2.0, 3.0)",
                 (stamp,))
    conn.execute("INSERT INTO gex_term_snapshots VALUES "
                 "(?, 'SPX', '2026-12-31', 6900.0, 2.0, -1.0, 1.0, 6905.0)",
                 (iso(stamp),))
    conn.commit()


def sql(path, statement, *args):
    conn = sqlite3.connect(path)
    try:
        got = conn.execute(statement, args).fetchall()
        conn.commit()
        return got
    finally:
        conn.close()


def store(path, size=20_000):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x BLOB)")
    conn.execute("INSERT INTO t VALUES (?)", (b"x" * size,))
    conn.commit()
    conn.close()


def build(root, *, mode="on", base=BASE):
    """``(set folder, generation folder)`` made from one source store: the
    generation is a copy of it, the set is its export from the base mark."""
    source = root / "source.db"
    conn = sqlite3.connect(source)
    gh.init_schema(conn)
    for stamp in (ts(9, 0), ts(9, 30), ts(10, 0), ts(10, 30), ts(11, 0)):
        add_minute(conn, stamp)
    conn.close()
    folder = root / "home" / "standby" / "intraday" / base
    marks = {"snapshots": ts(9, 0), "gex_term_snapshots": iso(ts(9, 0)),
             "hiro_minutes": ts(9, 0), "day": DAY.isoformat()}
    block = ig.export(source, folder / iset.GEX_DIR, marks=marks, now=at(11, 2),
                      recheck_min=0, prior=None)
    iset.write_state(folder, {"base": base, "mode": mode, "gex": block,
                              "run_at": at(11, 2).isoformat()})
    store(folder / iset.DB_DIR / PAPER)
    generation = root / "gens" / RESTORED
    (generation / iset.GEX_STORE).parent.mkdir(parents=True)
    shutil.copy2(source, generation / iset.GEX_STORE)
    store(generation / PAPER)
    return folder, generation


def drop_from_pieces(folder, stamp):
    """Delete one minute's snapshot rows (5 views) from every piece."""
    for piece in (folder / iset.GEX_DIR).glob("*.db"):
        sql(piece, "DELETE FROM snapshots WHERE ts = ?", stamp)


def digests(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


# --- compare ------------------------------------------------------------------

def test_a_set_from_the_same_source_agrees(tmp_path):
    folder, generation = build(tmp_path)
    assert proof.compare(folder, generation, tolerance_rows=0) == []


def test_rows_the_set_lacks_are_named_with_both_numbers(tmp_path):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    got = proof.compare(folder, generation, tolerance_rows=0)
    assert got and got[0].startswith("snapshots:")
    assert "holds 25 rows" in got[0] and "hold 20" in got[0]
    assert "5 of the backup's rows are missing" in got[0]


def test_the_tolerance_hides_a_small_difference(tmp_path):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    assert proof.compare(folder, generation, tolerance_rows=5) == []
    assert proof.compare(folder, generation, tolerance_rows=4) != []


def test_extra_rows_are_counted_and_are_not_a_difference(tmp_path):
    # A re-derive or the purge removed them on prod after they were exported.
    folder, generation = build(tmp_path)
    sql(generation / iset.GEX_STORE, "DELETE FROM snapshots WHERE ts IN (?, ?)",
        ts(10, 0), ts(11, 0))
    got = proof.check(folder, generation, tolerance_rows=0)
    assert got["differences"] == []
    line = next(x for x in got["compared"] if x.startswith("snapshots:"))
    assert "missing 0" in line and "extra 10" in line


def test_missing_and_extra_do_not_cancel(tmp_path):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    sql(generation / iset.GEX_STORE, "DELETE FROM snapshots WHERE ts = ?", ts(10, 30))
    got = proof.compare(folder, generation, tolerance_rows=0)
    assert got and "5 of the backup's rows are missing" in got[0]


def test_the_compared_range_is_stated(tmp_path):
    folder, generation = build(tmp_path)
    # Rows outside the range: before the pieces' first key, after the set's last.
    conn = sqlite3.connect(generation / iset.GEX_STORE)
    add_minute(conn, ts(8, 0))
    add_minute(conn, ts(12, 0))
    conn.close()
    got = proof.check(folder, generation, tolerance_rows=0)
    assert got["differences"] == []
    line = next(x for x in got["compared"] if x.startswith("snapshots:"))
    assert "from 2026-12-29 09:00:00 to 2026-12-29 11:00:00" in line
    assert "backup 25" in line and "set 25" in line


def test_rows_lost_from_the_start_of_the_range_are_found(tmp_path):
    # The range starts at the pieces' own first key, so the set's own count of
    # what prod exported is what catches a loss there.
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(9, 0))
    got = proof.compare(folder, generation, tolerance_rows=0)
    assert got and "prod counted 25" in got[0] and "hold 20" in got[0]


def test_a_set_that_lost_every_gamma_piece_differs(tmp_path):
    folder, generation = build(tmp_path)
    shutil.rmtree(folder / iset.GEX_DIR)
    got = proof.compare(folder, generation, tolerance_rows=0)
    assert any("prod counted 25" in line for line in got)


def test_gamma_that_prod_never_copied_differs(tmp_path):
    folder, generation = build(tmp_path)
    shutil.rmtree(folder / iset.GEX_DIR)
    state = iset.read_state(folder)
    iset.write_state(folder, {**state, "gex": {"skipped": "database is locked"}})
    got = proof.compare(folder, generation, tolerance_rows=0)
    assert got == ["the set holds no gamma rows: prod skipped them "
                   "(database is locked)"]


def test_a_store_that_shrank_is_a_difference(tmp_path):
    folder, generation = build(tmp_path)
    (generation / PAPER).unlink()
    store(generation / PAPER, size=10)
    store(folder / iset.DB_DIR / "options-scanner/data/signals.db")
    got = proof.compare(folder, generation, tolerance_rows=0, max_shrink_pct=20)
    assert any(PAPER in line and "shrank" in line for line in got)
    assert any("signals.db is missing" in line for line in got)


def test_compare_writes_to_neither_side(tmp_path):
    folder, generation = build(tmp_path)
    before = digests(folder), digests(generation)
    proof.compare(folder, generation, tolerance_rows=0)
    assert (digests(folder), digests(generation)) == before


# --- pruning ------------------------------------------------------------------

def test_pruning_keeps_the_restored_base_and_drops_older_ones(tmp_path):
    sets = tmp_path / "intraday"
    older = ("prod_2026-12-24_2000", BASE)
    for name in (*older, RESTORED, "prod_2026-12-30_2000", BASE + ".incoming", "notes"):
        (sets / name).mkdir(parents=True)
    aside = tmp_path / "intraday.applied-2026-12-20" / "prod_2026-12-19_2000"
    aside.mkdir(parents=True)
    assert proof.prune_sets(sets, RESTORED) == list(older)
    assert sorted(p.name for p in sets.iterdir()) == sorted(
        [RESTORED, "prod_2026-12-30_2000", BASE + ".incoming", "notes"])
    assert aside.is_dir()


def test_pruning_does_not_follow_a_symlink(tmp_path):
    outside = tmp_path / "outside"
    (outside / "keep").mkdir(parents=True)
    sets = tmp_path / "intraday"
    sets.mkdir()
    try:
        (sets / BASE).symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this box cannot make a symlink")
    assert proof.prune_sets(sets, RESTORED) == []
    assert (outside / "keep").is_dir()


def test_pruning_against_no_generation_removes_nothing(tmp_path):
    (tmp_path / "intraday" / BASE).mkdir(parents=True)
    assert proof.prune_sets(tmp_path / "intraday", "nonsense") == []
    assert (tmp_path / "intraday" / BASE).is_dir()


# --- the night ----------------------------------------------------------------

def night(tmp_path, generation, previous=BASE):
    return proof.nightly(tmp_path / "home", generation, NIGHT, lambda: previous)


def failed_sets(standby):
    """The sets moved to the archive for failing their proof."""
    return sorted(standby.glob("intraday.applied-*/*.failed-proof"))


def test_the_night_records_ok_and_prunes(tmp_path):
    folder, generation = build(tmp_path)
    entry = night(tmp_path, generation)
    assert (entry["result"], entry["base"], entry["detail"]) == ("ok", BASE, [])
    assert entry["at"] == NIGHT.isoformat()
    assert any(line.startswith("snapshots:") for line in entry["compared"])
    assert not folder.exists()


def test_the_night_records_the_first_five_differences(tmp_path, monkeypatch):
    _folder, generation = build(tmp_path)
    monkeypatch.setattr(proof, "check", lambda *a, **k: {
        "differences": [f"d{i}" for i in range(8)], "compared": []})
    entry = night(tmp_path, generation)
    assert entry["result"] == "differs" and entry["detail"] == ["d0", "d1", "d2",
                                                                "d3", "d4"]


def test_the_night_takes_its_tolerance_from_config(tmp_path, monkeypatch):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    settings = {**standby_config.intraday_settings(), "proof_tolerance_rows": 5}
    monkeypatch.setattr(standby_config, "intraday_settings", lambda: settings)
    assert night(tmp_path, generation)["result"] == "ok"


def test_no_sets_folder_records_nothing(tmp_path):
    def asked():
        raise AssertionError("the peer is not asked on a box without sets")
    assert proof.nightly(tmp_path, tmp_path / "gens" / RESTORED, NIGHT, asked) is None


def test_no_set_on_an_earlier_base_is_none(tmp_path):
    folder, generation = build(tmp_path, base=RESTORED)
    entry = night(tmp_path, generation)
    assert (entry["result"], entry["base"]) == ("none", None)
    assert folder.is_dir()


def test_a_set_with_mode_off_is_none(tmp_path):
    _folder, generation = build(tmp_path, mode="off")
    assert night(tmp_path, generation)["result"] == "none"


def test_a_measure_set_is_proved(tmp_path):
    _folder, generation = build(tmp_path, mode="measure")
    assert night(tmp_path, generation)["result"] == "ok"


def test_a_proof_that_cannot_run_says_why_and_still_prunes(tmp_path, capsys):
    folder, generation = build(tmp_path)
    (folder / iset.STATE).write_text("not json", encoding="utf-8")
    entry = night(tmp_path, generation)
    assert entry["result"] == "error" and entry["errors"] == 1
    assert iset.STATE in entry["detail"][0]
    assert "could not run" in capsys.readouterr().out
    assert not folder.exists()
    assert [p.name for p in failed_sets(tmp_path / "home" / "standby")] == [
        BASE + ".failed-proof"]


def test_a_busy_lock_skips_the_proof_and_the_pruning(tmp_path):
    folder, generation = build(tmp_path)
    with file_lock.locked(tmp_path / "home" / "standby" / ip.LOCK) as held:
        assert held
        entry = night(tmp_path, generation)
    assert entry["result"] == "none" and "in use" in entry["detail"][0]
    assert folder.is_dir()


def test_a_set_that_cannot_be_removed_keeps_the_nights_verdict(tmp_path, monkeypatch,
                                                              capsys):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))

    stuck = folder.parent / "prod_2026-12-24_2000"
    stuck.mkdir()

    def refuse(path, *a, **k):
        raise OSError("permission denied")
    monkeypatch.setattr(proof.shutil, "rmtree", refuse)
    entry = night(tmp_path, generation)
    assert entry["result"] == "differs" and "missing" in entry["detail"][0]
    assert "a set was not removed" in capsys.readouterr().out
    assert stuck.is_dir()


# --- the takeover's archive ------------------------------------------------------

def archives(standby, *days):
    for day in days:
        (standby / f"intraday.applied-{day}" / BASE).mkdir(parents=True)


def test_pruning_keeps_the_newest_archive_folders(tmp_path, monkeypatch):
    sets = tmp_path / "intraday"
    sets.mkdir()
    days = ("2026-09-30", "2026-10-02", "2026-11-05", "2026-12-20")
    archives(tmp_path, *days)
    (tmp_path / "intraday.applied-notes").mkdir()
    (tmp_path / "intraday.drill-x").mkdir()
    monkeypatch.setattr(standby_config, "intraday_settings", lambda: {"keep_sets": 2})
    assert proof.prune_sets(sets, RESTORED) == ["intraday.applied-2026-09-30",
                                                "intraday.applied-2026-10-02"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "intraday", "intraday.applied-2026-11-05", "intraday.applied-2026-12-20",
        "intraday.applied-notes", "intraday.drill-x"]


def test_archive_pruning_does_not_follow_a_symlink(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    (outside / "keep").mkdir(parents=True)
    standby = tmp_path / "standby"
    (standby / "intraday").mkdir(parents=True)
    archives(standby, "2026-12-20")
    try:
        (standby / "intraday.applied-2026-09-30").symlink_to(
            outside, target_is_directory=True)
    except OSError:
        pytest.skip("this box cannot make a symlink")
    monkeypatch.setattr(standby_config, "intraday_settings", lambda: {"keep_sets": 1})
    assert proof.prune_sets(standby / "intraday", RESTORED) == []
    assert (outside / "keep").is_dir()


def test_a_busy_lock_leaves_the_archive(tmp_path, monkeypatch):
    _folder, generation = build(tmp_path)
    standby = tmp_path / "home" / "standby"
    archives(standby, "2026-09-30", "2026-12-20")
    monkeypatch.setattr(standby_config, "intraday_settings",
                        lambda: {"keep_sets": 1, "proof_tolerance_rows": 0})
    with file_lock.locked(standby / ip.LOCK):
        night(tmp_path, generation)
    assert (standby / "intraday.applied-2026-09-30").is_dir()
    night(tmp_path, generation)
    assert not (standby / "intraday.applied-2026-09-30").exists()
    assert (standby / "intraday.applied-2026-12-20").is_dir()


# --- what prod's watch is told, from the night's own record ----------------------

def told(entry):
    status = {"result": "synced", "generation": RESTORED, "detail": "",
              "intraday_proof": entry}
    return sw.assess(json.dumps(status), NIGHT, 80)


def test_the_watch_reports_a_proof_that_could_not_run(tmp_path):
    folder, generation = build(tmp_path)
    (folder / iset.STATE).write_text("not json", encoding="utf-8")
    said = told(night(tmp_path, generation))
    assert said.startswith("the intraday proof could not run: ProofError:")
    assert iset.STATE in said and "differed" not in said


def test_the_watch_is_quiet_when_the_lock_was_busy(tmp_path):
    _folder, generation = build(tmp_path)
    with file_lock.locked(tmp_path / "home" / "standby" / ip.LOCK):
        entry = night(tmp_path, generation)
    assert told(entry) is None


@pytest.mark.parametrize("kw", [{"base": RESTORED}, {"mode": "off"}])
def test_the_watch_is_quiet_with_no_set_to_prove(tmp_path, kw):
    _folder, generation = build(tmp_path, **kw)
    assert told(night(tmp_path, generation)) is None


# --- which set is the previous night's ---------------------------------------------

def test_a_set_two_bases_back_is_not_proved(tmp_path):
    folder, generation = build(tmp_path, base="prod_2026-12-24_2000")
    entry = night(tmp_path, generation)
    assert (entry["result"], entry["base"]) == ("none", "prod_2026-12-24_2000")
    assert "prod_2026-12-24_2000" in entry["detail"][0] and BASE in entry["detail"][0]
    assert told(entry) is None
    assert not folder.exists() and not failed_sets(tmp_path / "home" / "standby")


def test_with_no_generation_before_the_new_one_nothing_is_proved(tmp_path):
    _folder, generation = build(tmp_path)
    assert night(tmp_path, generation, previous=None)["result"] == "none"


def test_the_previous_base_is_proved_among_older_ones(tmp_path):
    folder, generation = build(tmp_path)
    (folder.parent / "prod_2026-12-24_2000").mkdir()
    entry = night(tmp_path, generation)
    assert (entry["result"], entry["base"]) == ("ok", BASE)


def test_a_previous_base_that_cannot_be_asked_keeps_the_set(tmp_path):
    folder, generation = build(tmp_path)

    def asked():
        raise ss.SyncError("the peer did not answer")
    entry = proof.nightly(tmp_path / "home", generation, NIGHT, asked)
    assert entry["result"] == "error" and "did not answer" in entry["detail"][0]
    assert not folder.exists() and len(failed_sets(tmp_path / "home" / "standby")) == 1


# --- what becomes of the proved set ------------------------------------------------

def test_a_set_that_agreed_is_removed(tmp_path):
    folder, generation = build(tmp_path)
    assert night(tmp_path, generation)["result"] == "ok"
    assert not folder.exists() and not list((tmp_path / "home" / "standby")
                                            .glob("intraday.applied-*"))


def test_a_set_that_differed_is_kept_in_the_archive(tmp_path):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    assert night(tmp_path, generation)["result"] == "differs"
    (kept,) = failed_sets(tmp_path / "home" / "standby")
    assert kept.parent.name == "intraday.applied-2026-12-29"
    assert (kept / iset.STATE).is_file() and not folder.exists()
    why = (kept / "NOT_APPLIED.txt").read_text(encoding="utf-8")
    assert "failed its nightly proof" in why and "missing" in why


def test_the_failed_sets_are_capped_with_the_archive(tmp_path, monkeypatch):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))
    standby = tmp_path / "home" / "standby"
    archives(standby, "2026-09-30")
    settings = {**standby_config.intraday_settings(), "keep_sets": 1}
    monkeypatch.setattr(standby_config, "intraday_settings", lambda: settings)
    night(tmp_path, generation)
    assert [p.name for p in standby.glob("intraday.applied-*")] == [
        "intraday.applied-2026-12-29"]


def test_a_set_that_cannot_be_moved_is_not_deleted(tmp_path, monkeypatch, capsys):
    folder, generation = build(tmp_path)
    drop_from_pieces(folder, ts(10, 0))

    def refuse(src, dst):
        raise OSError("in use")
    monkeypatch.setattr(proof.ic, "_rename", refuse)
    assert night(tmp_path, generation)["result"] == "differs"
    assert folder.is_dir()
    assert "could not be moved" in capsys.readouterr().out


def test_one_set_that_cannot_be_removed_does_not_stop_the_others(tmp_path, monkeypatch,
                                                                capsys):
    sets = tmp_path / "intraday"
    stuck, other = sets / "prod_2026-12-24_2000", sets / BASE
    stuck.mkdir(parents=True)
    other.mkdir()
    real = shutil.rmtree

    def refuse(path, *a, **k):
        if pathlib.Path(path) == stuck:
            raise OSError("permission denied")
        real(path, *a, **k)
    monkeypatch.setattr(proof.shutil, "rmtree", refuse)
    assert proof.prune_sets(sets, RESTORED) == [BASE]
    assert stuck.is_dir() and not other.exists()
    assert "prod_2026-12-24_2000" in capsys.readouterr().out


# --- the count of proofs that could not run ----------------------------------------

def test_the_error_count_carries_from_one_night_to_the_next(tmp_path):
    folder, generation = build(tmp_path)
    (folder / iset.STATE).write_text("not json", encoding="utf-8")
    home = tmp_path / "home"
    first = night(tmp_path, generation)
    standby_status.update(home, lambda s: s.update(intraday_proof=first))
    folder.mkdir()
    second = night(tmp_path, generation)
    assert (first["errors"], second["errors"]) == (1, 2)


# --- a set whose STATE.json says nothing about gamma -------------------------------

@pytest.mark.parametrize("block", [None, "junk", {}, {"last": "junk"}])
def test_pieces_with_rows_and_no_usable_gamma_block_cannot_be_proved(tmp_path, block):
    folder, generation = build(tmp_path)
    iset.write_state(folder, {**iset.read_state(folder), "gex": block})
    with pytest.raises(proof.ProofError):
        proof.compare(folder, generation, tolerance_rows=0)
