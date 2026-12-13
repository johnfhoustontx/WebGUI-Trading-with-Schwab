"""The sealed years open once for a pattern, and only after it passes on the recent ones."""
import json

import pytest

from research.patterns import seal


def rec(pattern="pullback", window="recent", passed=True, cfg="h1"):
    return {"pattern": pattern, "window": window, "adds_edge": passed, "config_hash": cfg}


TRIAL_1 = {"adds_edge": False, "config_hash": "h0"}      # written before the two fields

REFUSED = {
    "nothing run yet": [],
    "only trial 1": [TRIAL_1],
    "a fail": [rec(passed=False)],
    "a pass with other settings": [rec(cfg="h2")],
    "a pass by another pattern": [rec(pattern="bull_flag")],
    "a fail and then a pass": [rec(passed=False), rec()],
    "already opened": [rec(), rec(window="sealed", passed=False)],
    "already opened with other settings": [rec(), rec(window="sealed", cfg="h2")],
}


def write(tmp_path, records):
    path = tmp_path / "trials.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


@pytest.mark.parametrize("case", REFUSED)
def test_refused(tmp_path, case):
    why = seal.refusal(write(tmp_path, REFUSED[case]), "pullback", "h1")
    assert why and "sealed" in why


def test_a_missing_log_is_refused(tmp_path):
    assert seal.refusal(tmp_path / "none.jsonl", "pullback", "h1")


@pytest.mark.parametrize("others", [[], [TRIAL_1], [rec(passed=False, cfg="h2")],
                                    [rec(pattern="bull_flag", window="sealed")]])
def test_opened_by_a_pass_with_these_settings(tmp_path, others):
    assert seal.refusal(write(tmp_path, [*others, rec()]), "pullback", "h1") is None


def test_trial_1_counts_as_a_recent_bull_flag_run(tmp_path):
    path = write(tmp_path, [{**TRIAL_1, "adds_edge": True}])
    assert seal.refusal(path, "bull_flag", "h0") is None


def test_trial_1_s_fail_counts_whatever_the_settings_hash_to_now(tmp_path):
    """It was logged before the hash was per pattern, so its hash matches nothing."""
    path = write(tmp_path, [TRIAL_1, rec(pattern="bull_flag")])
    assert seal.refusal(path, "bull_flag", "h1")
    assert seal.refusal(write(tmp_path, [TRIAL_1, rec()]), "pullback", "h1") is None


def test_support_on_the_recent_years_is_read_from_every_run_of_those_settings(tmp_path):
    log = tmp_path / "trials.jsonl"
    assert seal.recent_support(log, "x", "h") is False

    def add(**r):
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"pattern": "x", "window": "recent", "config_hash": "h",
                                 "support": True, **r}) + "\n")
    add(config_hash="other")
    add(window="sealed")
    assert seal.recent_support(log, "x", "h") is False
    add()
    assert seal.recent_support(log, "x", "h") is True
    add(support=False)                                  # one no is enough
    assert seal.recent_support(log, "x", "h") is False
