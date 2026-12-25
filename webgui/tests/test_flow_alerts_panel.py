"""The Flow Alerts fragment: the grid, the list, the chosen symbol, yesterday,
and the script that drives them."""
import json
import re

import pytest
from test_flow_alerts_model import FIELDS, FULL, HALF, alerts, contracts, raw, row
from test_flow_panels import _dompurify_allowlist

from pages.options import flow_alerts_model as m
from pages.options import flow_alerts_panel as fp
from pages.options import flow_alerts_picks as pk
from pages.options import theme

SHARE = {"bought": .25, "sold": .35, "unlabelled": .4, "volume": 2645}


def build(got, sides=None, before=None, *, day=HALF, state="ready", linked=True, uid="fx", **picks):
    p = {**pk.start(), **picks}
    pk.settle(p, got, m.columns_of(day))
    return fp.panel(got, sides or {}, before, day=day, state=state, picks=p, linked=linked, uid=uid)


def day(n=30):
    """``n`` symbols; S00 leads with four alerts of every kind of side."""
    rows = [raw("uoa", "call", "08:40", f"S{i:02d}") for i in range(n)]
    return alerts(*rows, raw("big_delta", "put", "10:10", "S00"), raw("crossover", None, "10:20", "S00"),
                  raw("hiro_surge", None, "11:40", "S00"))


def buttons(html, prefix):
    return re.findall(rf'<button [^>]*id="fx-{prefix}\d[^"]*"[^>]*>', html)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ── the grid ─────────────────────────────────────────────────────────────────
def test_one_row_per_symbol_and_the_rest_behind_a_button():
    html, data = build(day())
    assert len(buttons(html, "s")) == fp.GRID_ROWS and "Show all 30 symbols" in html
    assert len(data["syms"]) == 30
    html, _ = build(day(), more=frozenset({"grid"}))
    assert len(buttons(html, "s")) == 30 and 'aria-expanded="true"' in html
    assert "Show all" not in build(day(18))[0]


def test_the_all_row_adds_up_to_the_alerts_with_a_time():
    got = day() + alerts(raw(when=None))
    html, _ = build(got)
    said = [int(n) for n in re.findall(r'id="fx-t\d+"[^>]*><span>(\d*)</span>', html) if n]
    assert sum(said) == sum(a.ts is not None for a in got) == len(got) - 1


def test_a_full_day_labels_whole_hours_and_speaks_every_half_hour():
    html, _ = build(alerts(raw(day=FULL), day=FULL), day=FULL)
    heads = re.findall(r'<th scope="col" aria-label="([^"]*)"[^>]*>(?:<span[^>]*>)?([^<]*)<', html)
    assert len(heads) == 15 and all(spoken for spoken, _t in heads)
    assert [t for _s, t in heads if t] == ["Pre-open", "09:00", "10:00", "11:00", "12:00",
                                           "13:00", "14:00", "15:00"]
    half = re.findall(r'<th scope="col" aria-label="[^"]*"[^>]*>(?:<span[^>]*>)?([^<]*)<',
                      build(day())[0])
    assert len(half) == 9 and all(half)


def test_empty_cells_are_not_buttons():
    html, _ = build(alerts(raw()))
    assert len(buttons(html, "c")) == 1 and html.count("<td></td>") == 8 + 1


def test_a_cell_says_its_side_in_words():
    got = alerts(raw("uoa", "put", "11:30"), raw("uoa", "put", "11:31"), raw("hiro_flip", None, "11:40"))
    html, _ = build(got)
    assert 'aria-label="QQQ, 11:30 to 12:00: 1 hedging, 2 puts"' in html


def test_the_chosen_row_is_marked():
    html, data = build(day(), symbol="S03")
    on = [b for b in buttons(html, "s") if 'aria-pressed="true"' in b]
    assert len(on) == 1 and data["sym"] == "S03"
    assert f'id="fx-s{data["syms"].index("S03")}"' in on[0]


# ── the chosen symbol ────────────────────────────────────────────────────────
def side_of(html):
    return html[html.index('id="fx-chosen"'):]


def test_the_side_list_is_newest_first_with_one_open():
    html, data = build(day())
    side = side_of(html)
    assert re.findall(r"(\d\d:\d\d), \w+", side) == ["11:40", "10:20", "10:10", "08:40"]
    assert side.count('aria-expanded="true"') == 1
    assert data["open"] in data["side"]
    assert "236,197 contracts traded" in side       # the biggest is the outsized bet
    assert "4 alerts: 1 on calls, 2 on puts, 1 on hedging" in text(side)


def test_a_closed_alert_stays_closed():
    assert 'aria-expanded="true"' not in side_of(build(day(), open=pk.CLOSED)[0])


def test_both_bars_only_when_there_is_volume():
    got = alerts(raw("big_delta"))
    both = side_of(build(got, {got[0].id: (SHARE, SHARE)})[0])
    assert "Whole session, estimate" in both
    assert "Since the alert, estimate, of 2,645 contracts" in both
    assert both.count("nknown 40.0%") == 4            # each bar in words, and its label
    one = side_of(build(got, {got[0].id: (SHARE, None)})[0])
    assert "Whole session" in one and "Since the alert" not in one
    assert "estimate" not in side_of(build(got)[0])


def test_a_picked_half_hour_shows_only_its_alerts_and_a_way_back():
    html, data = build(day(), symbol="S00", cell=("S00", "1000"))
    side = side_of(html)
    assert len(data["side"]) == 2 and data["cell"] == "S00|1000"
    assert "10:00 to 10:30: 2 of 4" in text(side)
    assert 'id="fx-all"' in side and "Show all 4" in side
    assert len(re.findall(r'<button [^>]*id="fx-c[^>]*aria-pressed="true"', html)) == 1


def test_the_gamma_link_only_where_linked():
    assert "Dealer Positioning" in build(day())[0]
    assert "Dealer Positioning" not in build(day(), linked=False)[0]


# ── the list ─────────────────────────────────────────────────────────────────
def test_the_list_view_has_the_desks_headings():
    html, data = build(day(), view="time")
    heads = [text(h).strip(" ↓↑") for h in re.findall(r"<th scope=\"col\".*?</th>", html)]
    assert heads == ["Time", "Symbol", "Alert type", "What traded", "Size", "How unusual",
                     "Bought / sold (est.)"]
    assert html.count("aria-sort=") == 1 and 'aria-sort="descending"' in html
    assert len(buttons(html, "l")) == len(data["ids"]) == fp.LIST_ROWS
    assert "Show all 33" in html and 'id="fx-o-' not in html
    assert "min-width:820px" in html


def test_the_list_expands():
    html, data = build(day(), view="time", more=frozenset({"list"}))
    assert len(buttons(html, "l")) == len(data["ids"]) == 33


# ── filters and states ───────────────────────────────────────────────────────
def test_hidden_alerts_are_said():
    assert "33 alerts in 30 symbols, Thu Dec 24" in build(day())[0]
    assert "2 of 33 alerts shown, Thu Dec 24" in build(day(), side="put")[0]
    assert "3 of 33 alerts shown" in build(day(), saved=("uoa",))[0]


def test_no_match_keeps_the_controls():
    html, _ = build(alerts(raw("uoa", "call")), side="put")
    assert fp.NO_MATCH in html and 'id="fx-d-all"' in html and 'id="fx-k-hedging"' in html
    assert "1 alert so far today" in html and 'id="fx-chosen"' not in html


def test_filters_do_not_change_the_headline():
    got = alerts(*contracts(12, 8, "10:00"))
    assert "Calls lead the alerts" in build(got, side="put")[0]


def test_waiting_and_quiet_read_differently():
    waiting, quiet = (build([], state=s)[0] for s in ("waiting", "quiet"))
    assert fp._copy.WAITING_OPTIONS.split("…")[0][:20] in waiting
    assert fp.QUIET in quiet and fp.QUIET not in waiting


def test_the_caveat_is_always_on_screen():
    for html, _ in (build(day()), build(day(), view="time"), build([], state="waiting"),
                    build(alerts(raw("uoa", "call")), side="put")):
        assert fp.CAVEAT in html


def test_yesterday_is_absent_without_data():
    before = m.followup([row("closed", -.6, symbol=f"Y{i}") for i in range(9)], "2026-12-23")
    html, _ = build(day(), before=before)
    assert "one day on" in html and "Show all 9 contracts" in html
    assert len(re.findall(r">Y\d<", html)) == fp.BEFORE_ROWS
    assert "one day on" not in build(day())[0]


# ── the standing rules ───────────────────────────────────────────────────────
def everything(**over):
    got = day() + alerts(*(raw(k, symbol="$SPX") for k in FIELDS), raw(symbol="A<b>\"&"))
    sides = {a.id: (SHARE, SHARE) for a in got if a.kind in m.CONTRACT_KINDS}
    before = m.followup([row("closed", -.6), row(None), row("expired")], "2026-12-23")
    return [build(got, sides, before, more=frozenset(pk.PARTS), **{**picks, **over})
            for picks in ({}, {"view": "time"}, {"symbol": "$SPX", "cell": ("$SPX", "1000")},
                          *({"symbol": "$SPX", "open": a.id} for a in got if a.symbol == "$SPX"))]


def test_no_word_of_bullish_or_bearish():
    for html, _ in everything():
        assert not re.search("bull|bear|buyer|seller", html, re.I)


def test_nothing_is_a_live_region():
    for html, _ in everything():
        assert not re.search(r'aria-live|role="(status|alert|log|timer)"', html)


def test_no_text_is_under_12():
    for html, _ in everything():
        assert min(map(float, re.findall(r"font-size:([\d.]+)px", html))) >= 12


def test_emits_nothing_dompurify_strips():
    allowed = _dompurify_allowlist()
    for html, _ in everything():
        for tag, attrs in re.findall(r"<([a-zA-Z][\w-]*)([^>]*)>", re.sub(r'"[^"]*"', '""', html)):
            assert tag.lower() in allowed, tag
            for attr in re.findall(r"([\w-]+)=", attrs):
                assert attr.lower() in allowed or attr.startswith("aria-"), (tag, attr)
        assert "<style" not in html and " data-" not in html and "foreignObject" not in html


def test_markup_from_a_symbol_is_escaped():
    for html, _ in everything():
        assert "A<b>" not in html


def test_ids_are_unique():
    for html, _ in everything():
        ids = re.findall(r' id="([^"]+)"', html)
        assert len(ids) == len(set(ids))


def test_no_call_or_put_colour_is_written_into_the_modules():
    for module in (fp, m, pk):
        code = open(module.__file__, encoding="utf-8").read().lower()
        for literal in (*theme.FLOW_INKS.values(), "#4c9aff", "#f0693f"):
            assert literal.lower() not in code


def crowded(view):
    kinds = ["big_delta"] * 18 + ["uoa"] * 9 + ["crossover"] * 12 + ["hiro_surge"]
    # A step of 1.05 minutes from 08:10, so nearly every alert has its own minute.
    minutes = [490 + int(i * 1.05) for i in range(400)]
    got = alerts(*(raw(kinds[i % 40], None, f"{t // 60:02d}:{t % 60:02d}", f"SY{i * 11 % 90:02d}", FULL,
                       expiry="2026-12-28", dte=5) for i, t in enumerate(minutes)), day=FULL)
    before = m.followup([row("mixed", .1)] * 90, "2026-12-22")
    sides = {a.id: (SHARE, SHARE) for a in got if a.kind in m.CONTRACT_KINDS}
    return build(got, sides, before, day=FULL, view=view, more=frozenset(pk.PARTS))


@pytest.mark.parametrize("view", pk.VIEWS)
def test_everything_expanded_stays_under_200_kb(view):
    html, data = crowded(view)
    size = len(html.encode()) + len(json.dumps(data, separators=(",", ":")).encode())
    assert len(data["syms"]) == 90 and data["f"]
    assert size < 200_000, (len(html.encode()), size)


# ── the script ───────────────────────────────────────────────────────────────
def data_of(js):
    return json.loads(re.search(r"D=(\{.*?\});\n", js, re.S).group(1))


def test_script_data_is_json():
    for html, data in everything():
        js = fp.script("fx", data)
        assert data_of(js) == json.loads(json.dumps(data))
        assert not re.search(r"__[A-Z_]+__", js.replace(json.dumps(data, separators=(",", ":")), ""))


def test_a_symbol_cannot_break_out_of_the_script():
    got = alerts(*(raw(symbol="</script><script>x()") for _ in range(12)))
    assert "</script" not in fp.script("fx", build(got)[1])


@pytest.mark.parametrize("state", ("waiting", "quiet", "ready"))
def test_script_runs_in_every_state(state):
    html, data = build(alerts(*(raw() for _ in range(9))) if state == "ready" else [], state=state)
    assert "fx-play" not in html and data["f"] is None
    assert fp.script("fx", data).startswith("(function(){")
    assert "fx-play" in build(alerts(*(raw() for _ in range(10))))[0]
    untimed = alerts(*(raw(when=None) for _ in range(20)))
    assert "fx-play" not in build(untimed)[0]


def test_every_event_name_is_wired():
    js = fp.script("fx", build(day())[1])
    names = [v for k, v in vars(pk).items() if k.endswith("_EVENT")]
    assert len(names) == 11
    for name in names:
        assert json.dumps(name) in js


def test_replay_steps_match_the_model():
    got = day()
    html, data = build(got)
    f, cols = data["f"], m.columns_of(HALF)
    rows = m.grid(got, cols, "count")
    cells, looks = {}, {}
    for _minute, r, c, side, _kind, tone in f["steps"]:
        cells.setdefault((r, c), [0, 0, 0])[side] += 1
        looks[r, c] = f["tones"][tone]
    for (r, c), counts in cells.items():
        assert tuple(counts) == rows[r].cells[c]
        tone = fp._p.cell_tone(*counts)
        assert looks[r, c] == (tone["background"], tone["ink"], tone["shadow"])
    assert len(f["steps"]) == len(got)
    assert f["rest"][1] in html and f["heads"][-1][1] == "puts over calls, premium shift"
    last = {}
    for _i, r, _side, what, size in f["big"]:
        last[r] = (what, size)
    assert last == {i: (m.words(r.biggest)["what"], fp._size(m.words(r.biggest)))
                    for i, r in enumerate(rows[:fp.GRID_ROWS])}
    assert len(f["am"]) == len(data["side"])


def test_a_capped_list_replays_the_whole_day_and_not_only_its_last_rows():
    assert crowded("time")[1]["f"]["win"] is None       # every row is on the page already
    many = day(60)
    _html, data = build(many, view="time")
    win = data["f"]["win"]
    assert len(win) == len(many) > fp.LIST_ROWS == len(data["ids"])
    assert [row[1] for row in win[:fp.LIST_ROWS]] == data["ids"]
    assert [row[0] for row in win] == sorted((row[0] for row in win), reverse=True)
    first = win[0]
    w = m.words(next(a for a in many if a.id == first[1]))
    assert first[3] in m.TYPE_LABEL.values() and first[5:] == [w["what"], fp._size(w), w["odd"]]
    assert build(many, view="time", sort=("size", True))[1]["f"]["win"] is None
    assert build(many)[1]["f"]["win"] is None


def test_a_half_days_headings_have_room_on_a_phone():
    """Every half hour is labelled there, and "Pre-open" is 50px wide."""
    html, _ = build(day())
    least = int(re.search(r'class="fa-g".*?min-width:(\d+)px', html).group(1))
    assert (least - sum(fp.GRID_FIXED)) / 9 >= 52


def test_hovers_name_the_bar_and_drop_the_dollar():
    html, _ = build(alerts(raw(symbol="$SPX")))
    label = re.search(r'id="fx-c\d+-\d+" [^>]*aria-label="([^"]*)"', html).group(1)
    assert label.startswith("SPX, ")
    assert "[role=img][aria-label]" in fp._BODY_JS      # the estimate's figures, on hover
