"""The maker, the blind look and the check, with Claude's answers scripted."""
import threading

import pytest

from services import _degrade
from services.pictures import ask, prompts, studio, worker
from services.pictures.tests.conftest import SOURCE

SEEN = {"main_message": "Chip stocks fell", "trouble": []}


def _verdict(good):
    """An answer shaped like the judge's schema: every flag set for ``good``."""
    out = {}
    for key, spec in prompts.JUDGE_SCHEMA["properties"].items():
        if spec["type"] == "boolean":
            out[key] = good
        elif spec["type"] == "array":
            out[key] = [] if good else ["It is not about the text."]
        else:
            out[key] = ""
    return out


class Asker:
    def __init__(self, raw, verdicts):
        self.raw, self.verdicts, self.calls = raw, list(verdicts), []

    def __call__(self, system, text, schema, *, model, png=None, timeout=0):
        self.calls.append((system, text, png))
        if system == prompts.MAKER:
            return self.raw
        if system == prompts.BLIND_SYSTEM:
            return dict(SEEN)
        return _verdict(self.verdicts.pop(0))


@pytest.fixture
def fetch(bars):
    return lambda symbol, period: bars


def test_a_picture_that_passes_is_returned(raw, fetch):
    asker = Asker(raw, [True])
    assert studio.make("Chips fall", SOURCE, asker=asker, fetch=fetch).startswith(b"\x89PNG")
    assert [c[0] for c in asker.calls] == [prompts.MAKER, prompts.BLIND_SYSTEM, prompts.JUDGE_SYSTEM]


def test_the_blind_look_never_sees_the_text(raw, fetch):
    asker = Asker(raw, [True])
    studio.make("Chips fall", SOURCE, asker=asker, fetch=fetch)
    _system, text, png = asker.calls[1]
    assert png and "4.74" not in text and "Chips fall" not in text


def test_a_turned_down_picture_is_made_again_with_the_reasons(raw, fetch):
    asker = Asker(raw, [False, True])
    assert studio.make("Chips fall", SOURCE, asker=asker, fetch=fetch)
    second = [c for c in asker.calls if c[0] == prompts.MAKER][1]
    assert "It is not about the text." in second[1]


def test_when_none_passes_there_is_no_picture(raw, fetch):
    rounds = studio.settings()["rounds"]
    asker = Asker(raw, [False] * rounds)
    assert studio.make("Chips fall", SOURCE, asker=asker, fetch=fetch) is None
    assert sum(c[0] == prompts.JUDGE_SYSTEM for c in asker.calls) == rounds


def test_a_wrong_number_never_reaches_the_checker(raw, fetch):
    raw["hero"]["value"] = "-9.99%"
    asker = Asker(raw, [])
    assert studio.make("Chips fall", SOURCE, asker=asker, fetch=fetch) is None
    assert {c[0] for c in asker.calls} == {prompts.MAKER}


def test_claude_out_of_reach_is_no_picture_and_is_counted():
    def down(*_a, **_k):
        raise ask.CliUnusable("limit reached")
    before = _degrade.counts().get("pictures.claude", 0)
    assert studio.make("Chips fall", SOURCE, asker=down) is None
    assert _degrade.counts()["pictures.claude"] == before + 1


def test_a_test_run_never_asks_claude():
    assert studio.available() is False


def test_text_of_keeps_words_and_drops_code():
    got = studio.text_of("<style>x{}</style><h1>A &amp; B</h1><script>bad()</script><p>two\n words</p>")
    assert got == "A & B\ntwo words"


def test_the_worker_runs_one_job_per_key_and_survives_a_bad_one():
    go, done = threading.Event(), threading.Event()
    assert worker.submit("t:a", go.wait)
    assert worker.busy("t:a") and not worker.submit("t:a", go.wait)
    worker.submit("t:bad", lambda: 1 / 0)
    worker.submit("t:last", done.set)
    go.set()
    assert done.wait(5)
    assert not worker.busy("t:a")
