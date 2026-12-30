"""shared.public_reports: the public Symbol page's one request, its keys, its config."""
import pathlib
import subprocess
import sys

import pytest

from shared import public_reports as pr

REPO = pathlib.Path(__file__).resolve().parents[2]


def test_a_request_carries_one_validated_symbol_and_nothing_else():
    assert pr.STREAM == "cmd:reports_public"
    assert pr.request_command(" oklo ") == {"type": pr.COMMAND_TYPE,
                                            "args": {"symbol": "OKLO"}}


@pytest.mark.parametrize("raw", ["", None, "spy; flushall", "TOOLONGSYM", "../x", "*"])
def test_an_invalid_symbol_builds_no_request(raw):
    assert pr.request_command(raw) is None


def test_the_keys_are_never_the_owners():
    views = {pr.result_view("TSLA"), pr.answer_view("TSLA"), pr.STATUS_VIEW}
    assert len(views) == 3
    assert not views & {"trade:deepdive", "trade:deepdive_query"}


def test_every_outcome_has_words():
    assert set(pr.OUTCOME_TEXT) == set(pr.OUTCOMES)
    assert all(t.strip() for t in pr.OUTCOME_TEXT.values())


def test_a_bad_value_degrades_to_the_default(monkeypatch):
    monkeypatch.setattr(pr, "load", lambda: {
        "limits": {"daily_budget": True, "result_ttl_min": 0, "max_wait_sec": "x"},
        "visitor": {"reports_per_hour": -1}})
    assert pr.limits() == pr.DEFAULTS["limits"]
    assert pr.reports_per_hour() == pr.DEFAULTS["visitor"]["reports_per_hour"]


def test_the_shipped_file_matches_the_defaults():
    import tomllib
    shipped = tomllib.loads((REPO / "config" / "reports_public.toml")
                            .read_text(encoding="utf-8"))
    assert shipped == pr.DEFAULTS


# ── Tier 1 may import it ────────────────────────────────────────────────────

EXPECTED = {"repo_paths", "shared", "shared.config_toml", "shared.public_reports",
            "shared.symbols", "tzdata"}

PROBE = r"""
import sys
sys.path.insert(0, r"%s")
before = set(sys.modules)
import shared.public_reports
new = set(sys.modules) - before
print("NEW:" + ",".join(sorted(m for m in new
                              if m.split(".")[0] not in sys.stdlib_module_names
                              # CPython generates this one per platform at build time, so it is
                              # not in stdlib_module_names: on Linux, zoneinfo pulls in
                              # _sysconfigdata__linux_x86_64-linux-gnu. Without this every one
                              # of these probes failed on Linux and CI was red on every push.
                              and not m.startswith("_sysconfigdata"))))
""" % REPO


def test_public_reports_imports_only_config_and_the_symbol_allow_list():
    """Tier 1 imports this module, so its import set is pinned, in a FRESH
    interpreter so a transitive import cannot hide behind an earlier test's."""
    r = subprocess.run([sys.executable, "-c", PROBE], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    new = set(filter(None, r.stdout.strip()[len("NEW:"):].split(",")))
    stray = {m for m in new if m not in EXPECTED and m.split(".")[0] != "tzdata"}
    assert not stray, sorted(stray)
    assert {"shared.public_reports", "shared.symbols"} <= new
