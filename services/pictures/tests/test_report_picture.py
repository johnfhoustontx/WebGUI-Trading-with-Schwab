"""A market report's picture: figures read by code, words held to the report."""
import copy

import pytest

from services.pictures import ask, prompts, report_facts, report_plan, report_scene, studio
from services.pictures.tests.test_studio import _verdict


def _tile(name, value, delta):
    return f'<div class="hn"><div class="lab">{name}</div><div class="hv">{value}</div><div class="hc">{delta}</div></div>'


def _stock(ticker, name, last, move):
    return (f'<tr><th class="tk"><b>{ticker}</b> {name}</th><td>Chips</td><td>{last}</td><td><i></i></td>'
            f"<td>{move}</td><td>+86.5%</td></tr>")


SIX = ('<html><style>.x{}</style><body><div class="slotchip" data-label="Pre-market">Pre-market &middot; '
       'Tue 29 Dec 2026 &middot; 07:44 CT</div><h1>Narrow pullback, chips still lag: the Nasdaq-100 trails again.</h1>'
       '<div class="ns-thesis">The Nasdaq-100 will close behind the S&amp;P 500. Confidence: 64%.</div>'
       + _tile("S&amp;P 500 futures", "7,475.25", "▼ −0.07%") + _tile("Nasdaq-100 futures", "28,108.50", "▼ −0.27%")
       + _tile("Big Ten average", "−0.27%", "2 of 10 up") + _tile("Chip stocks (SMH)", "447.63", "▼ −0.90%")
       + _tile("Equal-weight S&amp;P 500 (RSP)", "217.90", "▲ +0.08%") + _tile("VIX", "15.80", "▲ +2.40%")
       + '<div class="dk"><div class="lab">Sentiment</div><div class="dkv">4.77 / 10</div>'
         '<div class="dkn">Leans Bearish. Five-day average 7.07.</div></div>'
         '<div class="dk"><div class="lab">Regime</div><div class="dkv">Trending</div>'
         '<div class="dkn">49.0% model confidence.</div></div>'
         '<table><tr class="ns-call" data-confidence="64"><th class="cn">The Nasdaq-100 closes today behind the '
         'S&amp;P 500.</th></tr></table><h3>The Big Ten pre-market: 2 of 10 higher</h3><table>'
       + _stock("MSFT", "Microsoft", "$465.20", "+0.32%").replace("Chips", "Platform")
       + _stock("AAPL", "Apple", "$344.07", "+0.09%").replace("Chips", "Consumer")
       + _stock("NVDA", "NVIDIA", "$141.84", "−0.01%") + _stock("AVGO", "Broadcom", "$400.86", "−0.81%")
       + _stock("AMD", "AMD", "$477.70", "−1.33%")
       + '</table><table><tr><td>Tue Dec 29, 12:00 p.m. CT</td><td>The Treasury sells $44 billion of 7-year notes.'
         '</td><td>Why</td><td><span class="wt watch">Watch</span></td></tr></table>'
         '<div class="rt">Cuba escalation</div><div class="rt">China&#x27;s chip-law countermeasures</div></body></html>')

WEEKLY = ('<div class="slotchip">Weekly review &middot; 08:00 CT</div><div>Sat 26 Dec 2026</div>'
          '<h1>Stocks gained for the holiday week, while the predictions earned a C.</h1>'
          '<p class="dek">A chip-law selloff gave way to a rally.</p>'
          + "".join(f'<div class="kpi"><div class="klab">{n}</div><div class="kval">{v}</div><div class="kdel">{d}</div>'
                    f'<div class="knote">{t}</div></div>' for n, v, d, t in (
                        ("The S&amp;P 500", "7,430.93", "+1.78%", ""), ("The Nasdaq-100", "28,003.51", "+0.64%", ""),
                        ("The VIX, Wall Street’s fear gauge", "14.90", "-2.34 points", ""),
                        ("Headline grade (the early calls)", "C", "", "Our calls hit 79.1% of the time.")))
          + "<ul><li>Sentiment: Neutral, 6.15 on a scale of 0 to 10. It averaged 7.80 over the last five sessions.</li>"
            "<li>Market regime: Trending.</li></ul>"
            '<div class="conf"><div class="ccall">The S&amp;P 500 closes above 7,380.</div><div class="cval">60%</div></div>'
          + "".join(f'<div class="brow"><div class="blab"><b>{n}</b><span>{t}</span></div><div class="bval">{c}</div></div>'
                    for n, t, c in (("Energy stocks", "XLE", "+3.27%"), ("Chip stocks", "SMH", "&minus;4.79%"),
                                    ("Oil", "USO", "&minus;0.34%"))))

RAW = {"main_point": "The Nasdaq-100 trails", "headline": "Narrow pullback: chips still lag",
       "subtitle": "The Nasdaq-100 trails the S&P 500 again", "thesis": "Nasdaq-100 trails the S&P 500 today",
       "focus": "Chip stocks (SMH)", "object": "chip", "sp_note": "", "nasdaq_note": "Behind again",
       "movers": ["AMD", "AVGO", "MSFT"],
       "risks": [{"title": "Cuba tension", "detail": ""}, {"title": "China chip-law response", "detail": ""},
                 {"title": "$44B 7-year note auction", "detail": "12:00 PM CT"}]}


@pytest.fixture
def facts():
    return report_facts.read(SIX)


def _check(facts, **change):
    raw = {**copy.deepcopy(RAW), **change}
    return report_plan.check(raw, studio.text_of(SIX) + " 12:00 PM", facts)


def test_the_figures_come_off_the_page(facts):
    assert (facts["label"], facts["date"], facts["as_of"]) == ("Pre-market", "Tue 29 Dec 2026", "07:44 CT")
    assert report_facts.index_tile(facts, "S&P 500")["value"] == "7,475.25"      # not the equal-weight fund
    assert report_facts.tile(facts, "chip") == {"name": "Chip stocks (SMH)", "value": "447.63", "change": "−0.90%",
                                                "note": ""}
    assert report_facts.tile(facts, "Big Ten") == {"name": "Big Ten average", "value": "", "change": "−0.27%",
                                                   "note": "2 of 10 up"}
    assert facts["desk"]["sentiment"] == {"value": 4.77, "shown": "4.77", "word": "Leans Bearish", "average": "7.07"}
    assert facts["movers"][-1] == {"ticker": "AMD", "name": "AMD", "last": "$477.70", "change": "−1.33%",
                                   "group": "Chips"}


def test_the_weekly_review_is_read_too():
    f = report_facts.read(WEEKLY)
    assert f["grade"] == {"letter": "C", "hit": "79.1"} and f["date"] == "Sat 26 Dec 2026"
    assert report_facts.tile(f, "VIX")["change"] == "−2.34 pts"
    assert report_facts.tile(f, "chip")["change"] == "−4.79%"
    assert f["desk"]["sentiment"]["value"] == 6.15 and f["calls"][0]["confidence"] == 60
    p = report_plan.plain(f)
    assert "−4.79%" not in [m["change"] for m in p["movers"]]      # the object is not said twice
    assert p["thesis"]["dial"] == ("C", 79.1) and p["headline"] == "Stocks gained for the holiday week"
    assert not report_scene.draw(p).cut


def test_a_page_that_is_not_a_report_is_refused():
    assert report_facts.read("<h1>Hello</h1>") is None
    assert studio.make_report("Hello", "<h1>Hello</h1>", asker=None, fetch=lambda *a: None) is None


def test_a_good_plan_passes_and_carries_the_reports_own_figures(facts):
    plan, wrong = _check(facts)
    assert not wrong
    assert plan["stamp"] == "PRE-MARKET • TUE 29 DEC 2026 • 07:44 CT"
    assert plan["thesis"]["dial"] == ("64%", 64) and plan["focus"]["change"] == "−0.90%"
    assert [m["change"] for m in plan["movers"]] == ["−1.33%", "−0.81%", "−0.01%"]
    assert plan["as_chips"] and plan["movers_note"] == "Chip stocks pre-market"
    assert [t["name"] for t in plan["cards"]] == ["VIX", "Equal-weight S&P 500 (RSP)"]
    s = report_scene.draw(plan)
    assert not s.cut
    said = {t for t, *_ in s.drawn}
    assert {"7,475.25", "28,108.50", "15.80", "217.90", "64%", "4.77 / 10", "SMH"} <= said


@pytest.mark.parametrize("change, said", [
    ({"headline": "Chips fall 13% in a rout"}, "13"),
    ({"headline": "A headline that is far too long to be read by anybody at all"}, "characters"),
    ({"focus": "VIX"}, "chip stands for"),
    ({"focus": "VIX", "object": "falling arrow"}, "wrong way"),
    ({"focus": "S&P 500 futures", "object": "falling arrow"}, "two roads"),
    ({"movers": ["AMD", "TSLA"], "focus": "Big Ten average", "object": "falling arrow"}, "movers"),
    ({"risks": RAW["risks"][:1]}, "3 or 4"),
])
def test_what_is_turned_down(facts, change, said):
    assert said in " ".join(_check(facts, **change)[1])


@pytest.mark.parametrize("a, b", [(-0.07, -0.27), (0.28, 0.29), (1.78, 0.64), (0.08, -0.01), (-0.4, 0.4), (0, 0),
                                  (0.5, -3.0)])
def test_the_roads_end_in_the_order_of_the_moves(a, b):
    _start, ya, yb = report_scene.ends(a, b)
    if a != b:
        assert (ya < yb) == (a > b)
    assert abs(ya - yb) >= report_scene.APART - 1e-6
    assert all(report_scene.HIGH - 1e-6 <= y <= report_scene.LOW + 1e-6 for y in (ya, yb))


def test_only_chip_stocks_stand_round_the_chip(facts):
    plan, wrong = _check(facts, focus="Big Ten average", object="falling arrow")
    assert not wrong and not plan["as_chips"]
    assert [m["ticker"] for m in plan["movers"]] == ["AMD", "AVGO", "MSFT"]
    assert plan["movers_note"] == "Big Ten stocks pre-market"
    assert not report_scene.draw(plan).cut


def test_a_sunday_report_marks_what_has_not_traded_since():
    f = report_facts.read(SIX.replace("Pre-market", "Sunday Globex"))
    assert report_facts.tile(f, "VIX")["note"] == report_facts.tile(f, "chip")["note"] == "last close"
    assert not report_facts.index_tile(f, "S&P 500")["note"]


def _asker(verdicts):
    left = list(verdicts)

    def ask_(system, text, schema, **kw):
        if system == prompts.REPORT_MAKER:
            return copy.deepcopy(RAW)
        if system == prompts.BLIND_SYSTEM:
            return {"subject": "", "message": "", "direction": "", "trouble": ""}
        return _verdict(left.pop(0))
    return ask_


def _bars(symbol, period):
    return {"rows": [[15, 16, 14, 15 + i % 3] for i in range(20)], "label": "Nov 28 to Dec 28"}


def test_a_report_gets_its_picture_with_and_without_claude(monkeypatch):
    drawn = []
    real = report_scene.draw
    monkeypatch.setattr(studio.report_scene, "draw", lambda p: drawn.append(p) or real(p))
    assert studio.make_report("T", SIX + "12:00 PM", asker=_asker([True]), fetch=_bars).startswith(b"\x89PNG")
    assert drawn[-1]["headline"] == RAW["headline"] and drawn[-1]["line"]["closes"][-1] == 15.8
    assert len(drawn[-1]["line"]["closes"]) == 21 and drawn[-1]["line"]["label"] == "Since Nov 28"

    def down(*a, **k):
        raise ask.CliUnusable("no token")
    assert studio.make_report("T", SIX, asker=down, fetch=lambda *a: None).startswith(b"\x89PNG")
    assert drawn[-1]["headline"] == "Narrow pullback, chips still lag" and drawn[-1]["line"] is None


def test_wording_that_never_passes_gives_way_to_the_reports_own(monkeypatch):
    drawn = []
    real = report_scene.draw
    monkeypatch.setattr(studio.report_scene, "draw", lambda p: drawn.append(p) or real(p))
    assert studio.make_report("T", SIX + "12:00 PM", asker=_asker([False] * 9), fetch=_bars)
    assert drawn[-1]["headline"] == "Narrow pullback, chips still lag"
