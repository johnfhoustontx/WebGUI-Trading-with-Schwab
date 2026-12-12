"""The gate on the sealed years: opened once per pattern, after a pass on the recent ones.

The trial log decides, so nothing here can be switched. It guards against a mistake,
not against someone editing the log.
"""
import json
import pathlib


def _trials(path, pattern):
    path = pathlib.Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    # Trial 1 was written before a trial named its pattern and its window.
    records = [{"pattern": "bull_flag", "window": "recent", **json.loads(x)}
               for x in lines if x.strip()]
    return [r for r in records if r["pattern"] == pattern]


def refusal(log_path, pattern, config_hash):
    """Why the sealed years stay shut for this pattern, or None when they may open.

    A fail on the same settings keeps them shut even after a later pass: fetching the
    bars again must not turn a no into a yes."""
    mine = _trials(log_path, pattern)
    if any(r["window"] == "sealed" for r in mine):
        return f"The sealed years were already opened for {pattern}, and they open only once."
    same = [r for r in mine if r["config_hash"] == config_hash]
    if not same:
        return (f"The sealed years stay shut: {pattern} has not been run on the recent "
                "years with these settings.")
    if not all(r["adds_edge"] for r in same):
        return (f"The sealed years stay shut: {pattern} did not pass on the recent years "
                "with these settings.")
    return None
