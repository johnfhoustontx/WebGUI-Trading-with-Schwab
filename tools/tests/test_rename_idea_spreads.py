"""``tools/rename_idea_spreads.py`` -- stored trade ideas take the new spread names."""
import io
import json
import pathlib
import shutil

import repo_paths
from services.options_svc import trade_pages
from tools import rename_idea_spreads as r

POSTED = "2026-11-27T11:40:21-06:00"
FULL = "ideas/2026-11-27/1140-ORCL.png"
PID = "2026-11-27-1140-ORCL"


def _leg(side, kind, strike):
    return {"side": side, "kind": kind, "strike": strike, "qty": 1}


def _row(**over):
    legs = [_leg("long", "put", 110.0), _leg("short", "put", 101.0)]
    row = {
        "time": "11:40", "symbol": "ORCL", "label": "Bear Put Spread", "grade": "Strong",
        "alt": "Trade idea: ORCL Bear Put Spread · Dec 4 +110P / -101P · Grade Strong",
        "img": FULL[:-4] + ".webp", "full": FULL, "jpg": FULL[:-4] + ".jpg",
        "legs": legs, "type": "BEAR_PUT", "expiration": "2026-12-04",
        "entry_cash": -408.6, "max_loss": 408.6, "max_profit": 491.4, "spot": 106.4,
        "approx": False, "posted": POSTED, "shape": "wide",
        "card": {"symbol": "ORCL", "type": "BEAR_PUT", "label": "Bear Put Spread",
                 "bias": "bearish",
                 "legs": [dict(leg, expiration="2026-12-04") for leg in legs],
                 "expiration": "2026-12-04", "dte": 7, "spot": 106.4, "grade": "Strong",
                 "score": 79.0, "pop_pct": 50.6, "entry_cash": -408.6,
                 "max_profit": 491.4, "max_loss": 408.6, "breakevens": [105.91],
                 "em": 12.9377},
    }
    row.update(over)
    return row


def _site(tmp_path, rows):
    for row in rows:
        for rel in (row["full"], row["img"], row["jpg"]):
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"OLD")
    manifest = {"updated": POSTED, "days": [{"date": "2026-11-27", "ideas": rows}]}
    (tmp_path / "ideas.json").write_text(json.dumps(manifest), encoding="utf-8")
    shutil.copy(pathlib.Path(repo_paths.SITE_ROOT) / "ideas.html", tmp_path / "ideas.html")
    return tmp_path


def _ideas(site):
    return json.loads((site / "ideas.json").read_text(encoding="utf-8"))["days"][0]["ideas"]


def test_renamed_swaps_both_names_and_leaves_everything_else():
    assert r.renamed("AAPL Bull Call Spread") == "AAPL Call Debit Spread"
    assert r.renamed("Trade idea: ORCL Bear Put Spread · Dec 4") == \
        "Trade idea: ORCL Put Debit Spread · Dec 4"
    assert r.renamed("Iron Condor") == "Iron Condor"
    assert r.renamed(None) is None


def test_rename_row_covers_the_label_the_caption_and_the_card():
    row = _row()
    assert r.rename_row(row) is True
    assert row["label"] == row["card"]["label"] == "Put Debit Spread"
    assert "ORCL Put Debit Spread" in row["alt"] and "Bear" not in json.dumps(row)
    assert row["type"] == "BEAR_PUT"                # the code is not a name
    assert r.rename_row(row) is False               # a second run finds nothing


def test_a_dry_run_writes_nothing(tmp_path, capsys):
    site = _site(tmp_path, [_row()])
    before = (site / "ideas.json").read_text(encoding="utf-8")
    assert r.main(["--root", str(site)]) == 0
    out = capsys.readouterr().out
    assert "rename" in out and "1140-ORCL" in out and "1 idea(s)" in out
    assert (site / "ideas.json").read_text(encoding="utf-8") == before
    assert (site / FULL).read_bytes() == b"OLD"


def test_write_renames_the_row_and_redraws_its_card(tmp_path):
    from PIL import Image
    other = _row(symbol="SPY", label="Iron Condor", type="IC",
                 alt="Trade idea: SPY Iron Condor", full="ideas/2026-11-27/0935-SPY.png",
                 img="ideas/2026-11-27/0935-SPY.webp", jpg="ideas/2026-11-27/0935-SPY.jpg")
    other["card"] = dict(other["card"], label="Iron Condor")
    site = _site(tmp_path, [_row(), other])
    assert r.main(["--root", str(site), "--write"]) == 0
    renamed, untouched = _ideas(site)
    assert renamed["label"] == renamed["card"]["label"] == "Put Debit Spread"
    assert "Put Debit Spread" in renamed["alt"]
    # nothing else about the idea moved
    assert {k: v for k, v in renamed.items() if k not in ("label", "alt", "card")} == {
        k: v for k, v in _row().items() if k not in ("label", "alt", "card")}
    with Image.open(io.BytesIO((site / FULL).read_bytes())) as im:
        assert im.size == (2400, 1260)
    assert (site / renamed["jpg"]).read_bytes()[:2] == b"\xff\xd8"
    assert (site / renamed["img"]).read_bytes()[:4] == b"RIFF"
    # an idea that never had an old name keeps its row and its files
    assert untouched == other
    assert (site / other["full"]).read_bytes() == b"OLD"
    # and a second run has nothing to do
    before = (site / FULL).read_bytes()
    assert r.main(["--root", str(site), "--write"]) == 0
    assert (site / FULL).read_bytes() == before


def test_an_idea_with_no_stored_card_is_renamed_in_text_only(tmp_path, capsys):
    row = _row()
    del row["card"]
    site = _site(tmp_path, [row])
    assert r.main(["--root", str(site), "--write"]) == 0
    assert _ideas(site)[0]["label"] == "Put Debit Spread"
    assert (site / FULL).read_bytes() == b"OLD"
    assert "text only" in capsys.readouterr().out


def test_the_ideas_own_page_is_rewritten(tmp_path):
    row = _row(page=f"t/{PID}/")
    site = _site(tmp_path, [row])
    folder = site / "t" / PID
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("ORCL Bear Put Spread", encoding="utf-8")
    assert r.main(["--root", str(site), "--write"]) == 0
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert "Put Debit Spread" in page and "Bear Put" not in page
    data = trade_pages.read_row(site, PID)
    assert data["label"] == "Put Debit Spread" and data["full"] == f"t/{PID}/card.jpg"
    assert (folder / "card.jpg").read_bytes()[:2] == b"\xff\xd8"


def test_a_page_whose_idea_left_the_manifest_is_renamed_too(tmp_path):
    site = _site(tmp_path, [])
    row = _row()
    folder = site / "t" / PID
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("ORCL Bear Put Spread", encoding="utf-8")
    (folder / "trade.json").write_text(
        json.dumps(trade_pages.page_row(row, PID)), encoding="utf-8")
    assert r.main(["--root", str(site), "--write"]) == 0
    assert "Bear Put" not in (folder / "index.html").read_text(encoding="utf-8")
    data = trade_pages.read_row(site, PID)
    assert data["label"] == data["card"]["label"] == "Put Debit Spread"
    assert data["full"] == f"t/{PID}/card.jpg"      # still its own folder's image


# ── the Paper Ledger's idea rows (--ledger) ──────────────────────────────────

def _ledger(tmp_path):
    import sqlite3
    path = tmp_path / "trades.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE trades (trade_id TEXT, idea_label TEXT, status TEXT, pnl REAL)")
    conn.executemany("INSERT INTO trades VALUES (?, ?, ?, ?)", [
        ("a", "Bear Put Spread", "OPEN", -30.1),
        ("b", "Bull Call Spread", "CLOSED", 120.0),
        ("c", "Iron Condor", "OPEN", 5.0),
        ("d", None, "OPEN", 0.0),                    # the operator's own trade
    ])
    conn.commit()
    conn.close()
    return path


def _rows(path):
    import sqlite3
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT * FROM trades ORDER BY trade_id").fetchall()
    finally:
        conn.close()


def test_the_ledger_dry_run_counts_and_changes_nothing(tmp_path, capsys):
    path = _ledger(tmp_path)
    before = _rows(path)
    assert r.main(["--ledger", "--db", str(path)]) == 0
    assert "2 Ledger row(s) to rename" in capsys.readouterr().out
    assert _rows(path) == before


def test_the_ledger_write_renames_the_label_and_nothing_else(tmp_path, capsys):
    path = _ledger(tmp_path)
    assert r.main(["--ledger", "--db", str(path), "--write"]) == 0
    assert "2 Ledger row(s) renamed" in capsys.readouterr().out
    assert _rows(path) == [
        ("a", "Put Debit Spread", "OPEN", -30.1),
        ("b", "Call Debit Spread", "CLOSED", 120.0),
        ("c", "Iron Condor", "OPEN", 5.0),
        ("d", None, "OPEN", 0.0)]
    assert r.rename_ledger(path, write=True) == 0          # a second run finds nothing


def test_a_missing_ledger_store_is_said_not_created(tmp_path, capsys):
    path = tmp_path / "none.db"
    assert r.rename_ledger(path, write=True) == 0
    assert not path.exists() and "no Ledger store" in capsys.readouterr().err
