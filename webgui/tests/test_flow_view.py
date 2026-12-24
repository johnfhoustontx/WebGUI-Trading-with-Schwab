"""Tests for the Flow fragment: price above premium on one clock, the words, the
ladder and its two level lines, and what DOMPurify keeps."""
import datetime as dt
import json
import re
from zoneinfo import ZoneInfo

import pytest

from pages.options import flow_parts as parts
from pages.options import flow_replay as replay
from pages.options import flow_view as fv
from pages.options import net_prem_panel as npp
from pages.options.theme import FLOW_COLORS, FLOW_INKS

from test_flow_panels import _dompurify_allowlist

CT = ZoneInfo("America/Chicago")
FULL, HALF = dt.date(2026, 12, 23), dt.date(2026, 12, 24)


def at(hh, mm=0, day=FULL):
    return int(dt.datetime.combine(day, dt.time(hh, mm), CT).timestamp())


def rows(nets, start=None, spot=7400.0):
    """One reading a minute; ``nets`` in $M over $100M of puts."""
    t0 = at(8, 31) if start is None else start
    return [{"ts": t0 + i * 60, "spot": spot + i % 40, "call_prem": (100 + v) * 1e6,
             "put_prem": 100e6, "call_vol": 1200 + i, "put_vol": 900 + i}
            for i, v in enumerate(nets)]


STRIKES = [7380.0 + 10 * i for i in range(10)]


def ladder(flow, calls=7420.0, puts=7400.0):
    return [{"ts": r["ts"], "rows": [[k, 9e6 if k == calls else 1e6,
                                     8e6 if k == puts else 2e6] for k in STRIKES]}
            for r in flow]


def panel(flow, lad=(), dte=0, now=None, symbol="$SPX"):
    return fv.panel(flow, lad, symbol, dte, now=now or at(9, 31), uid="fl")


def node(html, node_id):
    found = re.search(rf'<[^>]*\bid="{re.escape(node_id)}"[^>]*>', html)
    return found and found.group(0)


def said(html, node_id):
    """The text of a leaf element."""
    return re.search(rf'\bid="{re.escape(node_id)}"[^>]*>([^<]*)<', html).group(1)


def attr(tag, name):
    return float(re.search(rf'\s{name}="(-?[\d.]+)"', tag).group(1))


FLOW = rows([20 + i % 7 for i in range(60)])


# ── two plots ────────────────────────────────────────────────────────────────
def test_price_and_premium_never_share_a_plot():
    svg, geom = fv.chart(fv.series_of(FLOW), [None] * 60, "fl")
    assert fv.PRICE[1] < fv.PREMIUM[0]
    assert all(fv.PRICE[0] <= y <= fv.PRICE[1] for y in geom["y_price"])
    assert all(fv.PREMIUM[0] <= y <= fv.PREMIUM[1]
               for y in (*geom["y_call"], *geom["y_put"]))


def test_a_missing_price_breaks_its_line():
    flow = rows([10] * 20)
    flow[8]["spot"] = None
    series = fv.series_of(flow)
    svg, geom = fv.chart(series, [None] * 20, "fl")
    assert geom["y_price"][8] is None and series["spot"][8] is None
    price = re.search(r'<path d="(M[^"]*)" fill="none" stroke="[^"]*" stroke-width="2"', svg)
    assert price.group(1).count("M") == 2


def test_the_fill_splits_at_the_crossing():
    svg, _geom = fv.chart(fv.series_of(rows([20, 20, -20, -20])), [None] * 4, "fl")
    fills = re.findall(r'<path d="([^"]*)" fill="(#\w+)" fill-opacity', svg)
    assert [colour for _d, colour in fills] == [FLOW_INKS["call_fill"], FLOW_INKS["put_fill"]]
    # Both areas end on the crossing, half way between readings 1 and 2.
    middle = f"{(fv.X0 + fv.X1) / 2:.1f}"
    assert all(middle in d for d, _colour in fills)


def test_junk_rows_cost_only_themselves():
    junk = [None, "x", {}, {"ts": 1}, {"ts": "a", "call_prem": 1, "put_prem": 1}]
    assert fv.series_of([*junk, *FLOW])["ts"] == [r["ts"] for r in FLOW]
    html, _payload = panel(FLOW, [None, {"ts": FLOW[-1]["ts"], "rows": [["a"], None, [1, 2, 3]]}])
    assert "Premium by strike" in html


# ── words ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("call,put,text", [
    (2000, 984.55, "$SPX: calls lead by $1.02B"), (10, 28.2, "$SPX: puts lead by $18.2M"),
    (10, 10, "$SPX: calls and puts are level")])
def test_headline_for_calls_puts_and_level(call, put, text):
    assert fv.lead(call, put, "$SPX") == text


def test_story_when_the_lead_never_changed():
    nets = [10] * 200
    nets[179] = 50                                    # 08:31 + 179 minutes is 11:30
    series = fv.series_of(rows(nets))
    assert fv.stories(series)[199] == ("Puts have not led at any point today. "
                                     "The gap was widest at 11:30.")
    flipped = fv.series_of(rows([-v for v in nets]))
    assert fv.stories(flipped)[199].startswith("Calls have not led at any point today.")


def test_story_counts_changes_and_names_the_last():
    series = fv.series_of(rows([10] * 60 + [-10] * 60 + [10] * 60))
    assert "The lead has changed hands twice, last at 10:31." in fv.stories(series)[179]
    assert "The lead has changed hands once, at 09:31." in fv.stories(series)[119]
    # As of an earlier reading, the later changes have not happened.
    assert "Puts have not led" in fv.stories(series)[50]


def test_story_never_denies_a_lead_it_only_ignored():
    """The first 15 minutes are not counted as a change, but they happened."""
    story = fv.stories(fv.series_of(rows([-10] * 5 + [10] * 100)))[104]
    assert "not led" not in story and "has not changed hands" in story


def test_story_with_no_lead_at_all():
    assert fv.stories(fv.series_of(rows([0] * 20)))[19] == "Neither side has led today."


def test_caveat_is_on_screen():
    for flow in (FLOW, []):
        assert parts.esc(parts.CAVEAT) in panel(flow)[0]


def test_never_says_traded_or_buying():
    text = re.sub(r"<[^>]+>", " ", panel(FLOW, ladder(FLOW))[0]).replace(parts.CAVEAT, "")
    assert not re.search(r"\b(traded|bought|sold|buying)\b", text, re.I)


def test_figures_are_the_latest_reading_not_a_sum():
    html, payload = panel(FLOW)
    last = FLOW[-1]
    assert said(html, "fl-fc") == "$" + f"{last['call_prem'] / 1e6:.0f}M"
    assert said(html, "fl-fu") == "$100M" and said(html, "fl-lp") == "Price at 09:30"
    assert payload["call"][-1] == last["call_prem"] / 1e6


def test_contracts_missing_reads_as_a_dash():
    assert said(panel(FLOW)[0], "fl-fv") == "1,259 / 959"
    bare = [{k: v for k, v in r.items() if not k.endswith("_vol")} for r in FLOW]
    assert said(panel(bare)[0], "fl-fv") == "—"


@pytest.mark.parametrize("dte,text", [(0, "0-DTE"), (3, "3-DTE"), (None, "Nearest expiry"),
                                      ("x", "Nearest expiry")])
def test_the_tenor(dte, text):
    assert fv.tenor(dte) == text


# ── the ladder and its two lines ─────────────────────────────────────────────
def test_level_lines_match_the_ladder():
    html, payload = panel(FLOW, ladder(FLOW))
    assert said(html, "fl-vt-call") == "7420.00 most calls"
    assert said(html, "fl-vt-put") == "7400.00 most puts"
    assert said(html, "fl-topc") == "7420.00" and said(html, "fl-topu") == "7400.00"
    assert "display:none" in node(html, "fl-v-both")
    lo, hi, top, bottom = payload["price"]
    for which, strike in (("call", 7420), ("put", 7400)):
        y = attr(node(html, f"fl-v-{which}"), "y1")
        assert y == pytest.approx(bottom - (strike - lo) / (hi - lo) * (bottom - top), abs=0.06)


def test_one_line_when_both_tops_are_one_strike():
    html, _payload = panel(FLOW, ladder(FLOW, calls=7410.0, puts=7410.0))
    assert said(html, "fl-vt-both") == "7410.00 most calls and puts"
    assert all("display:none" in node(html, f"fl-v-{w}") for w in ("call", "put"))


def test_a_far_strike_does_not_squash_the_price():
    near = fv.price_axis([7400, 7440], (7420, 7410))
    assert near[0] <= 7400 and near[1] >= 7440 and near[1] - near[0] <= 60
    far = fv.price_axis([7400, 7440], (7420, 7900))
    assert far == near
    # One that at most doubles the range is taken in.
    assert fv.price_axis([7400, 7440], (7420, 7470))[1] >= 7470
    html, _payload = panel(FLOW, [{"ts": r["ts"], "rows": [[7420, 9e6, 1e6], [7900, 1e6, 9e6]]}
                                  for r in FLOW])
    assert "display:none" in node(html, "fl-v-put")
    assert "display:none" not in node(html, "fl-v-call")
    assert said(html, "fl-topu") == "7900.00"         # the ladder still says it


def test_a_price_that_never_moved_still_has_an_axis():
    lo, hi, ticks = fv.price_axis([7400] * 5, None)
    assert lo < 7400 < hi and len(ticks) >= 3
    assert fv.price_axis([None], None) == (0.0, 1.0, [])


def test_no_level_lines_without_a_ladder():
    html, payload = panel(FLOW)
    assert all("display:none" in node(html, f"fl-v-{w}") for w in ("call", "put", "both"))
    assert payload["lad"] is None and parts.esc(fv.LADDER_EMPTY) in html


def test_ladder_is_highest_strike_first():
    html, payload = panel(FLOW, ladder(FLOW))
    shown = [float(said(html, f"fl-k{i}")) for i in range(payload["slots"])]
    assert shown == sorted(STRIKES, reverse=True)
    assert [r[0] for r in payload["lad"][0]] == shown


def test_the_two_largest_bars_are_full_strength_and_spot_is_shaded():
    html, payload = panel(FLOW, ladder(FLOW))         # the last price is 7419
    at_ = {float(said(html, f"fl-k{i}")): i for i in range(payload["slots"])}
    full = {k for k, i in at_.items() if "opacity:1" in node(html, f"fl-bc{i}")}
    assert full == {7420.0, 7400.0}
    shaded = {k for k, i in at_.items() if parts.RAISED in node(html, f"fl-s{i}")}
    assert shaded == {7420.0}


def test_a_minute_without_a_ladder_says_so():
    lad = ladder(FLOW)[:-1]
    html, payload = panel(FLOW, lad)
    assert payload["lad"][-1] is None and payload["lad"][-2]
    assert said(html, "fl-nolad") == "No strike ladder at 09:30."
    assert "display:none" not in node(html, "fl-nolad")
    assert "display:none" in node(html, "fl-lad")
    assert said(html, "fl-topc") == "—"


def test_the_word_wall_is_not_on_the_panel():
    html, payload = panel(FLOW, ladder(FLOW))
    assert not re.search(r"\bwalls?\b", html + fv.script("fl", payload), re.I)


# ── time ─────────────────────────────────────────────────────────────────────
def test_close_is_marked():
    flow = rows([20] * 264, start=at(8, 31, HALF))
    html, _payload = panel(flow, now=at(12, 54, HALF))
    assert html.count("Closed 12:00") == 2            # the plot and the feed's state
    assert html.count(parts.SHADE) == 2               # both plots
    assert parts.SHADE not in panel(FLOW)[0]


def test_high_and_low_are_named():
    html, _payload = panel(FLOW)
    assert said(html, "fl-high") == "High 7,439.00" and said(html, "fl-low") == "Low 7,400.00"
    assert "7,400.00 to 7,439.00" in html


# ── colour, size, safety ─────────────────────────────────────────────────────
def test_figures_are_never_the_raw_call_or_put_colour():
    html, payload = panel(FLOW, ladder(FLOW))
    everything = (html + json.dumps(payload)).lower()
    for side in ("call", "put"):
        if FLOW_COLORS[side].lower() != FLOW_INKS[f"{side}_fill"].lower():
            assert FLOW_COLORS[side].lower() not in everything
    assert FLOW_INKS["call_ink"].lower() in everything


def test_no_text_is_under_12():
    html, _payload = panel(FLOW, ladder(FLOW))
    sizes = [float(v) for v in re.findall(r'font-size(?:="|:)([\d.]+)', html)]
    assert len(sizes) > 20 and min(sizes) >= 12


def test_fragment_and_payload_stay_under_250_kb():
    flow = rows([300 + (i * 37 % 211) / 7 for i in range(440)], start=at(8, 0))
    lad = [{"ts": r["ts"], "rows": [[7380.5 + 10 * j, 1e6 * (i * 7 % 997 + j) / 3,
                                     1e6 * (i * 11 % 991 + j) / 3] for j in range(10)]}
           for i, r in enumerate(flow)]
    html, payload = panel(flow, lad)
    assert payload["slots"] == 10 and payload["heads"]
    assert len(html.encode()) + len(fv.script("fl", payload).encode()) < 250_000


def test_both_tabs_use_one_replay_script():
    body = "function play(){"
    assert replay.COMMON_JS.count(body) == 1
    assert body not in fv._BODY_JS and body not in npp._BODY_JS
    flow_js = fv.script("fl", panel(FLOW)[1])
    assert flow_js.count(body) == 1 and "requestAnimationFrame" in flow_js
    assert not re.findall(r"__[A-Z_]+__", flow_js)


def test_replay_heads_end_on_the_panels_own_headline():
    html, payload = panel(FLOW)
    assert payload["heads"][-1][:2] == [59, said(html, "fl-title")]
    detail = next(h[2] for h in reversed(payload["heads"]) if h[2])
    assert detail == said(html, "fl-detail")
    assert payload["heads"][0][0] == 0


def test_no_replay_below_ten_readings():
    html, payload = panel(rows([5] * 9))
    assert not node(html, "fl-play") and payload["heads"] == []
    assert node(panel(rows([5] * 10))[0], "fl-play")


@pytest.mark.parametrize("build", [
    lambda: panel(FLOW, ladder(FLOW))[0], lambda: panel(FLOW)[0], lambda: panel([])[0],
    lambda: panel(rows([20] * 264, start=at(8, 31, HALF)), now=at(12, 54, HALF))[0]])
def test_emits_nothing_dompurify_strips(build):
    allow = _dompurify_allowlist()
    out = build()
    tags = set(re.findall(r"<([a-zA-Z][\w-]*)", out))
    attrs = {a for a in re.findall(r'\s([a-zA-Z][\w-]*)="', out)
             if not a.startswith("aria-")}
    assert not sorted(n for n in tags | attrs if n.lower() not in allow)
    assert not re.search(r"\s(?:data-|on)[\w-]+=", out)
    assert "aria-live" not in out


def test_empty_state_keeps_the_frame():
    html, payload = panel([])
    assert payload is None and fv.script("fl", payload) == ""
    assert node(html, "fl-root") and "$SPX: no call or put premium" in html


def test_a_symbol_is_escaped():
    html, _payload = panel(FLOW, symbol='<img src=x onerror="1">')
    assert "<img" not in html


def test_each_story_is_what_that_reading_alone_would_say():
    """One pass, and no hindsight: a change is told only once it has settled."""
    nets = [5] * 40 + [-8] * 7 + [3] * 2 + [-9] * 30 + [12] * 60
    series = fv.series_of(rows(nets))
    told = fv.stories(series)
    for i in range(len(nets)):
        cut = {k: v[:i + 1] for k, v in series.items()}
        assert told[i] == fv.stories(cut)[-1], i


def test_the_session_is_read_once_for_every_story(monkeypatch):
    """It was read again for each replay step: 28 ms of a 49 ms paint."""
    calls, real = [], fv._m.settled_changes
    monkeypatch.setattr(fv._m, "settled_changes",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    fv.panel(rows([5] * 120), [], "$SPX", 0, now=0, uid="fl")
    assert len(calls) == 1
