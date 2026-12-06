"""The three pub/sub channels a process OUTSIDE this repo reads stay published.

Audit DC-401 (2026-12-06) removed every ``events:*`` publish, because no page
subscribes: the webgui learns of a change by probing ``:ver`` counters. Three
were kept, because the cos-hub on the prod box (``~/cos-hub/src/cos/link.py``,
Redis user ``cos``) subscribes to them, and ``PUBSUB NUMSUB`` showed it listening.
Nothing in this repo reads them, so nothing else here would fail if they went:
this test is the only thing that holds them.

It reads source rather than importing the services, because each service suite
runs on its own and their folders collide when imported together.
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]

# (file, constant, channel) — the channel string is the contract cos-hub holds.
KEPT = [
    ("services/options_svc/handlers.py", "EVENT_FLOW_ALERTS", "events:options:flow_alerts"),
    ("services/sentiment_svc/handlers.py", "EVENT_REGIME", "events:sentiment:regime"),
    ("services/market_svc/handlers.py", "EVENT_SUMMARY", "events:market:summary"),
]


def _constants(tree):
    out = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)):
            out[node.targets[0].id] = node.value.value
    return out


def _event_keywords(tree):
    """Every ``event=<Name>`` keyword passed to a call, by the name it passes."""
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "event" and isinstance(kw.value, ast.Name):
                    names.append(kw.value.id)
    return names


def test_each_kept_channel_keeps_its_name():
    for path, const, channel in KEPT:
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        assert _constants(tree).get(const) == channel, (path, const)


def test_each_kept_channel_is_still_published_on_write():
    for path, const, _channel in KEPT:
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        assert const in _event_keywords(tree), f"{path} no longer publishes {const}"


def test_no_other_channel_is_published():
    """A new publish needs a reader first. Add one here only with the reader named."""
    kept = {const for _p, const, _c in KEPT}
    for path in sorted((ROOT / "services").rglob("*.py")):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        extra = set(_event_keywords(tree)) - kept
        assert not extra, f"{path.relative_to(ROOT)} publishes {sorted(extra)}"
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "publish"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "bus"):
                raise AssertionError(f"{path.relative_to(ROOT)}:{node.lineno} calls bus.publish")
