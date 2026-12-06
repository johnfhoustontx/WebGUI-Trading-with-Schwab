"""One Dealer Positioning heatmap per process, not one per tab (audit IO-02 / EF-05)."""
import math

import pytest

from shared import gamma_heat_config as _heat_cfg

from pages.options import gamma
from pages.options import gamma_shared_fig as gf


@pytest.fixture(autouse=True)
def _clean():
    gf.reset()
    yield
    gf.reset()


def _rows(n=12, strikes=9):
    return [[1_765_000_000 + 60 * t, 600.0 + t * 0.1, None, None, None, None,
             {str(595.0 + k): {"call": 1e6 * (k - 4), "put": -5e5 * k, "net": 2e5 * (k - 4)}
              for k in range(strikes)}]
            for t in range(n)]


def _counting_build():
    calls = []

    def build(rows, view, legend=None, **kw):
        calls.append(view)
        legend["zmax"] = 7
        return {"series": [], "view": view, **kw}
    return build, calls


def test_the_rows_are_refloated_once_per_shared_list():
    raw = _rows()
    calls = []

    def refloat(r):
        calls.append(1)
        return gamma.refloat_rows(r)
    first = gf.rows(raw, refloat)
    assert gf.rows(raw, refloat) is first and len(calls) == 1
    assert gf.rows(list(raw), refloat) is not first and len(calls) == 2   # another list


def test_ten_tabs_at_one_version_build_one_figure():
    raw = _rows()
    build, calls = _counting_build()
    figs = []
    for _ in range(10):
        legend = {}
        figs.append(gf.figure(build, raw, raw, "GEX", legend, yrange=(1, 2)))
        assert legend == {"zmax": 7}             # filled on a hit as on a build
    assert calls == ["GEX"] and all(f is figs[0] for f in figs)


def test_any_other_argument_or_a_new_version_builds_again():
    raw = _rows()
    build, calls = _counting_build()
    gf.figure(build, raw, raw, "GEX", {}, show_tracks=False)
    gf.figure(build, raw, raw, "GEX", {}, show_tracks=True)     # a tab's own switch
    gf.figure(build, raw, raw, "DEX", {}, show_tracks=True)     # another view
    gf.figure(build, list(raw), raw, "GEX", {}, show_tracks=False)   # next version
    assert len(calls) == 4


def test_only_the_newest_entries_are_kept():
    build, calls = _counting_build()
    lists = [_rows(2) for _ in range(gf.KEEP + 3)]
    for raw in lists:
        gf.figure(build, raw, raw, "GEX", {})
    gf.figure(build, lists[0], lists[0], "GEX", {})
    assert len(calls) == gf.KEEP + 4 and len(gf._FIGS) == gf.KEEP


def test_no_rows_keeps_nothing():
    build, calls = _counting_build()
    gf.figure(build, [], [], "GEX", {})
    gf.figure(build, [], [], "GEX", {})
    assert len(calls) == 2 and not gf._FIGS


def _wavy(n=40, strikes=21):
    return [[1_765_000_000 + 60 * t, 600.0, None, None, None, None,
             {str(590.0 + k): {"call": 1.0, "put": 1.0,
                               "net": 1e6 * math.sin((k - 10) / 3 + t / 6)}
              for k in range(strikes)}]
            for t in range(n)]


def test_a_kept_heatmap_paints_its_contours_under_a_new_number():
    raw = _wavy()
    rows = gamma.refloat_rows(raw)
    contours = _heat_cfg.contours()
    first = gf.figure(gamma.heatmap_figure, raw, rows, "GEX", {},
                      gamma.renew_contour_builds, contours=contours)
    kept = [s["pointStart"] for s in first["series"] if s.get("type") == "scatter"]
    assert len(kept) == 2 and all(kept)          # the grid draws both signs' lines
    again = gf.figure(gamma.heatmap_figure, raw, rows, "GEX", {},
                      gamma.renew_contour_builds, contours=contours)
    renewed = [s["pointStart"] for s in again["series"] if s.get("type") == "scatter"]
    assert all(b > a for a, b in zip(kept, renewed))
    assert [s["pointStart"] for s in first["series"]
            if s.get("type") == "scatter"] == kept     # the kept one is unchanged
    assert [s["data"] for s in again["series"]] == [s["data"] for s in first["series"]]


def test_renew_changes_only_the_contour_numbers():
    fig = {"chart": {}, "series": [{"type": "heatmap", "data": [1]},
                                   {"type": "scatter", "pointStart": -7, "data": [[0, 1]]},
                                   {"type": "scatter", "pointStart": 0, "data": []}]}
    out = gamma.renew_contour_builds(fig)
    assert out["series"][0] is fig["series"][0] and out["series"][2] is fig["series"][2]
    assert out["series"][1]["pointStart"] > 0          # a fresh build number
    assert fig["series"][1]["pointStart"] == -7
