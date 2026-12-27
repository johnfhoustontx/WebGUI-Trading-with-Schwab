"""The plan's rules (no number that is not in the text) and the drawing."""
import io

import pytest
from PIL import Image

from services.pictures import bars as bars_mod
from services.pictures import objects, plan, scene
from services.pictures.tests.conftest import SOURCE


def test_a_good_plan_has_no_problems(raw):
    made, wrong = plan.check(raw, SOURCE)
    assert wrong == []
    assert made["hero"]["value"] == "−4.74%"
    assert made["eyebrow"] == "BLOG · CHIPS"
    assert plan.check(raw, SOURCE, eyebrow="MARKET CLOSE")[0]["eyebrow"] == "MARKET CLOSE"


@pytest.mark.parametrize("change", [
    lambda p: p["hero"].update(value="-4.81%"),
    lambda p: p.update(verdict="70%: chips lag again"),
    lambda p: p["right"]["bars"][0].update(value="-9%"),
    lambda p: p.update(headline="Chip stocks lose 12 points"),
])
def test_a_number_that_is_not_in_the_text_is_turned_down(raw, change):
    change(raw)
    assert any("not in the text" in w for w in plan.check(raw, SOURCE)[1])


@pytest.mark.parametrize("change", [
    lambda p: p.update(palette="black"),
    lambda p: p.update(headline=""),
    lambda p: p.update(left=dict(p["right"])),
    lambda p: (p.pop("hero"), p.pop("verdict")),
    lambda p: p.update(headline="word " * 10),
])
def test_a_plan_that_breaks_a_rule_is_turned_down(raw, change):
    change(raw)
    assert plan.check(raw, SOURCE)[1]


def test_junk_is_turned_down_not_raised():
    for junk in (None, [], "x", {}, {"left": 3, "hero": "x", "tickers": 4}):
        assert plan.check(junk, SOURCE)[1]


def test_a_rounded_figure_is_allowed():
    assert plan.unsupported("4.7%", SOURCE) == []
    assert plan.unsupported("4.6%", SOURCE) == ["4.6"]


def test_the_picture_is_drawn_whole(raw, bars):
    made, _ = plan.check(raw, SOURCE)
    drawn = scene.draw(made, {"background": bars})
    assert drawn.cut == []
    with Image.open(io.BytesIO(drawn.png())) as im:
        assert im.size == (2400, 1260)


def test_words_that_do_not_fit_are_reported(raw, bars):
    raw["right"]["bars"][0]["label"] = "Semiconductormakers and"
    made, _ = plan.check(raw, SOURCE)
    assert scene.draw(made, {"background": bars}).cut


@pytest.mark.parametrize("name", sorted(objects.READY))
def test_every_ready_object_draws(raw, bars, name):
    raw["left"]["name"] = name
    made, wrong = plan.check(raw, SOURCE)
    assert wrong == []
    scene.draw(made, {"background": bars})


def test_bars_are_labelled_by_their_own_dates():
    day = 86_400_000
    start = 1_790_000_000_000
    candles = [{"open": 10, "high": 12, "low": 9, "close": 11, "datetime": start + i * day} for i in range(60)]
    got = bars_mod.shape(candles + [{"open": None}], "3 months")
    assert got["rows"] and " to " in got["label"]
    assert bars_mod.shape(candles[:2], "3 months") is None


def test_no_price_answer_is_no_bars():
    class Down:
        def get(self, *a, **k):
            raise OSError("down")
    assert bars_mod.fetch("SPY", "day", session=Down()) is None


def test_the_subject_is_not_said_twice(raw):
    raw["subject"] = "Chip stocks (SMH)"
    assert plan.check(raw, SOURCE)[0]["subject"] == ""
    raw["subject"] = "Semiconductors"
    assert plan.check(raw, SOURCE)[0]["subject"] == "Semiconductors"


def test_a_blog_entry_is_not_offered_gold():
    assert "gold" in plan.schema(blog=False)["properties"]["palette"]["enum"]
    assert "gold" not in plan.schema(blog=True)["properties"]["palette"]["enum"]
    assert "gold" in plan.SCHEMA["properties"]["palette"]["enum"]
