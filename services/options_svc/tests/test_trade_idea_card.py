"""The trade idea card at 1200x630: what sits in the Instagram grid strip, and what
moves to the wings.

The strip (x 363.75-836.25 of 1200) is all a profile-grid thumbnail shows, so the
ticker, the strategy line and the grade must land inside it, and the figures that
do not fit there must still all be printed -- in the wings.
"""
import io

import pytest

from services.options_svc import trade_idea as T
from services.options_svc import trade_idea_card as C
from services.options_svc.tests.test_trade_idea import NOW, long_call, long_put, pcs
from shared import card_draw as D


def ic_idea():
    return T.normalize(pcs(type="IC", call_short=775.0, call_long=780.0))


def _texts(canvas):
    return [d[0] for d in canvas.drawn]


def _entries(canvas, text):
    return [d for d in canvas.drawn if d[0] == text]


def test_png_is_2400_by_1260():
    Image = pytest.importorskip("PIL.Image")
    png = C.render_trade_idea_png(ic_idea(), now=NOW)
    assert Image.open(io.BytesIO(png)).size == (2400, 1260)
    assert (C.WIDTH, C.HEIGHT) == (1200, 630)


def test_essentials_inside_the_strip():
    pytest.importorskip("PIL.Image")
    idea = ic_idea()
    c = C.layout(idea, NOW)
    wanted = [idea["symbol"], idea["label"], f"${idea['spot']:,.2f}", idea["grade"],
              f"{idea['score']:.0f}"]
    for text in wanted:
        hits = _entries(c, text)
        assert hits, f"{text!r} was not drawn"
        for _s, x0, _y0, x1, _y1 in hits:
            assert D.in_strip(x0, x1), (text, x0, x1)


def test_header_label_defaults_to_trade_idea_and_can_be_named():
    """The scanner-signal push draws this same card under its own header word."""
    pytest.importorskip("PIL.Image")
    assert _entries(C.layout(ic_idea(), NOW), "TRADE IDEA")
    c = C.layout(ic_idea(), NOW, label="Scanner signal")
    assert _entries(c, "SCANNER SIGNAL") and not _entries(c, "TRADE IDEA")


def test_wings_hold_the_rest():
    pytest.importorskip("PIL.Image")
    c = C.layout(ic_idea(), NOW)
    for text in ("$378", "$122", "78%", "738.78 / 776.22"):
        hits = _entries(c, text)
        assert hits, f"{text!r} was not drawn"
        for _s, x0, _y0, x1, _y1 in hits:
            assert x0 >= 856 or x1 <= 344, (text, x0, x1)


def test_every_figure_today_is_still_printed():
    pytest.importorskip("PIL.Image")
    idea = ic_idea()
    printed = set(_texts(C.layout(idea, NOW)))
    for lg in idea["legs"]:
        assert T.strike_text(lg["strike"]) in printed
    for text in ("$378", "$122", "78%", "738.78 / 776.22", "Good", "70"):
        assert text in printed, text


@pytest.mark.parametrize("row", [pcs(), pcs(type="IC", call_short=775.0, call_long=780.0),
                                 long_put(), long_call()],
                         ids=["2 legs", "4 legs", "1 leg put", "1 leg debit call"])
def test_leg_counts_fit(row):
    pytest.importorskip("PIL.Image")
    idea = T.normalize(row)
    c = C.layout(idea, NOW)
    rows_bottom = 154 + 48 * len(idea["legs"]) - 8
    expiry = T.expiry_text(idea["expiration"])
    notes = [d for d in c.drawn if d[0].startswith(expiry)]
    assert notes, "no expiry line"
    for _s, x0, y0, x1, y1 in notes:
        assert y0 >= rows_bottom - 1 and y1 < 440 and x1 <= 344
    strikes = [d for d in c.drawn if d[0] in {T.strike_text(lg["strike"]) for lg in idea["legs"]}
               and d[1] < 344]
    assert strikes and max(d[4] for d in strikes) <= rows_bottom


def test_card_facts_render_identically():
    pytest.importorskip("PIL.Image")
    idea = ic_idea()
    facts = C.card_facts(idea)
    assert set(facts) == set(C.CARD_FIELDS)
    assert C.render_trade_idea_png(idea, now=NOW) == C.render_trade_idea_png(facts, now=NOW)


# ── what the card shows that is not the trade ───────────────────────────────
def _logo(size):
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGBA", size, (230, 20, 20, 255)).save(buf, "PNG")
    return buf.getvalue()


BARS = [[100 + i, 103 + i, 98 + i, 101 + i] for i in range(60)]


def _red(c):
    """How many logo-red pixels the left wing holds."""
    wing = c.im.convert("RGB").crop((124, 400, 708, 860)).resize((146, 115))
    return sum(1 for r, g, b in wing.getdata() if r > 200 and g < 60 and b < 60)


@pytest.mark.parametrize("size", [(500, 60), (300, 300), (60, 400)], ids=["wide", "square", "tall"])
@pytest.mark.parametrize("row", [pcs(), long_put()], ids=["2 legs", "1 leg"])
def test_the_logo_and_the_name_are_drawn(size, row):
    c = C.layout(T.normalize(row), NOW, extras={"logo": _logo(size), "name": "Comcast", "bars": BARS})
    ((_s, x0, y0, x1, y1),) = _entries(c, "Comcast")
    assert 62 <= x0 and x1 <= 354 and y1 <= 434
    assert _red(c) > 20


def test_without_a_logo_the_name_stands_alone():
    c = C.layout(T.normalize(pcs()), NOW, extras={"name": "TeraWulf"})
    assert _entries(c, "TeraWulf") and _red(c) == 0
    assert not _entries(C.layout(T.normalize(pcs()), NOW), "TeraWulf")


def test_four_legs_leave_no_room_and_nothing_overlaps():
    c = C.layout(ic_idea(), NOW, extras={"logo": _logo((300, 300)), "name": "Comcast"})
    for _s, _x0, _y0, _x1, y1 in _entries(c, "Comcast"):
        assert y1 <= 436


def test_a_bad_logo_or_bars_never_costs_the_card():
    for extras in ({"logo": b"not an image", "name": "X"}, {"bars": [["a"]]}, {"bars": 3}):
        assert C.render_trade_idea_png(ic_idea(), now=NOW, extras=extras)


def test_look_up_never_raises(monkeypatch):
    from services.pictures import logos
    monkeypatch.setattr(logos, "identity", lambda s: 1 / 0)
    assert C.look_up("SPY") == {"logo": None, "name": None, "bars": None}
