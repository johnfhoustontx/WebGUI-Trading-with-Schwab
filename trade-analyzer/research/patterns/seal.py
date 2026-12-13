"""The gate on the sealed years: opened once per pattern, after a pass on the recent ones.

The trial log decides, so nothing here can be switched. It guards against a mistake,
not against someone editing the log or the sealed dates.
"""
import json
import pathlib


def trials(path):
    """Every record of the log, trial 1's filled in."""
    path = pathlib.Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    # Trial 1 was written before a trial named its pattern and its window, and its
    # hash covered the whole file, so it can match no later one: see ``refusal``.
    records = [json.loads(x) for x in lines if x.strip()]
    return [{"pattern": "bull_flag", "window": "recent", "old": "pattern" not in r, **r}
            for r in records]


def refusal(log_path, pattern, config_hash):
    """Why the sealed years stay shut for this pattern, or None when they may open.

    A fail on the same settings keeps them shut even after a later pass: fetching the
    bars again must not turn a no into a yes."""
    mine = [r for r in trials(log_path) if r["pattern"] == pattern]
    if any(r["window"] == "sealed" for r in mine):
        return f"The sealed years were already opened for {pattern}, and they open only once."
    same = [r for r in mine if r["old"] or r["config_hash"] == config_hash]
    if not same:
        return (f"The sealed years stay shut: {pattern} has not been run on the recent "
                "years with these settings.")
    if not all(r["adds_edge"] for r in same):
        return (f"The sealed years stay shut: {pattern} did not pass on the recent years "
                "with these settings.")
    return None


def recent_support(log_path, pattern, config_hash):
    """Did the pattern's supporting feature hold on the recent years, in every run of these
    settings? The sealed report needs it: support must hold on both windows."""
    said = [r.get("support", False) for r in trials(log_path)
            if (r["pattern"], r["window"], r["config_hash"]) == (pattern, "recent", config_hash)]
    return bool(said) and all(said)
