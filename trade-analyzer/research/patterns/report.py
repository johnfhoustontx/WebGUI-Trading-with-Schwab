"""What a run says: metrics, the verdict fixed before the first run, the trial log,
the Markdown report and the regime sanity plot."""
import hashlib
import html
import itertools
import json
import pathlib

import numpy as np
import pandas as pd

from research.patterns import pairs, seal
from research.patterns.regime import LABELS

UPPER_BOUND = ("These figures are an upper bound: the universe holds only stocks "
               "that survived.")
SHORT_COSTS = ("The trades are sold short, and each is measured against shorting the index over "
               "the same days. The fee to borrow the shares and the dividends a short seller "
               "owes are not charged, so the profit shown is overstated.")
SHORT_MISSING = ("Companies that failed are missing from the universe. A short would have gained "
                 "on them, so this works the other way.")
CHECK_WORDS = {
    "positive_expectancy": "Positive expectancy after costs",
    "positive_excess": "Positive mean excess return over the index",
    "beats_control": "Matched trades beat the control threshold",
    "enough_trades": "Enough matched trades",
}
COLOURS = {"trend_up_quiet": "#2e9e6b", "trend_up_volatile": "#d9a21b",
           "range": "#8a94a6", "trend_down": "#c8503c"}


def metrics(ledger):
    """One variant's figures. A win is a trade that made money after costs; the
    drawdown is on cumulative net R in exit order, starting from zero."""
    if len(ledger) == 0:
        return {"n": 0, **dict.fromkeys(("win_rate", "avg_r", "expectancy_r",
                                         "max_drawdown_r", "mean_ret", "mean_excess_ret"))}
    r = ledger["r_net"]
    curve = np.concatenate([[0.0], ledger.sort_values(["exit_date", "symbol"])["r_net"].cumsum()])
    return {"n": len(ledger), "win_rate": float((r > 0).mean()),
            "avg_r": float(ledger["r_gross"].mean()), "expectancy_r": float(r.mean()),
            "max_drawdown_r": float((np.maximum.accumulate(curve) - curve).max()),
            "mean_ret": float(ledger["ret"].mean()),
            "mean_excess_ret": float(ledger["excess_ret"].mean())}


def by_group(ledger, key):
    """``metrics`` per value of a column name, or of a Series lined up to it."""
    return {str(k): metrics(g) for k, g in ledger.groupby(key)}


def verdict(all_three, matched, controls, vcfg):
    """The four checks, all of which must hold. No reading is a failed check.
    ``matched`` is the metrics of the trades the control could be drawn for; the
    comparison and the trade count read only those."""
    draws = controls["mean_r_net"].dropna()
    bar = float(np.percentile(draws, vcfg["control_percentile"])) if len(draws) else None
    exp, excess = all_three["expectancy_r"], all_three["mean_excess_ret"]
    like = matched["expectancy_r"]
    checks = {
        "positive_expectancy": exp is not None and exp > 0,
        "positive_excess": excess is not None and excess > 0,
        "beats_control": like is not None and bar is not None and like > bar,
        "enough_trades": matched["n"] >= vcfg["min_trades"],
    }
    return {"checks": checks, "control_threshold": bar, "adds_edge": all(checks.values())}


def support(r_net, versus, values, at, splits, needed_pct):
    """Does a feature add weight to a signal? Trades at or above ``at`` against the rest, each
    set against the stocks it was compared with. ``more`` is yes when their lead is larger by
    more than in ``needed_pct`` percent of random splits of the same sizes."""
    r_net, versus, values = (np.asarray(a, dtype=float) for a in (r_net, versus, values))
    known = np.isfinite(versus) & np.isfinite(values)
    r_net, versus, strong = r_net[known], versus[known], values[known] >= at
    lead = r_net - versus

    def side(mask):
        if not mask.any():
            return {"n": 0, "r": None, "versus": None, "lead": None}
        return {"n": int(mask.sum()), "r": float(r_net[mask].mean()),
                "versus": float(versus[mask].mean()), "lead": float(lead[mask].mean())}
    out = {"at": at, "needed_pct": needed_pct, "strong": side(strong), "weak": side(~strong),
           "beats_random_pct": None, "more": False}
    if strong.any() and not strong.all():
        gap, rng = out["strong"]["lead"] - out["weak"]["lead"], np.random.default_rng(0)
        drawn = (rng.permutation(strong) for _ in range(splits))
        out["beats_random_pct"] = float(np.mean(
            [gap > lead[s].mean() - lead[~s].mean() for s in drawn]) * 100)
        out["more"] = bool(gap > 0 and out["beats_random_pct"] >= needed_pct)
    return out


def ledger_hash(ledger):
    text = ledger.to_csv(index=False, float_format="%.10g", lineterminator="\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def append_trial(path, record):
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


def count_trials(path):
    path = pathlib.Path(path)
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


# The settings mark trial 1 has today. Its own record holds a mark of the whole file.
TRIAL_1 = "6d2f2b290217a020"


def tests_so_far(path):
    """Every pattern and settings run on the recent years. The same pair run again is the
    same test."""
    return {(r["pattern"], TRIAL_1 if r["old"] else r["config_hash"]) for r in seal.trials(path)
            if r["window"] == "recent"}


# ── the Markdown report ──────────────────────────────────────────────────────
def _num(v, scale=1.0, unit=""):
    return "-" if v is None or not np.isfinite(v) else f"{v * scale:.2f}{unit}"


def _table(first, rows):
    out = [f"| {first} | Trades | Win rate | Average R | Expectancy (net R) | "
           "Max drawdown (R) | Mean return | Mean excess over index |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, m in rows:
        out.append(
            f"| {name} | {m['n']} | {_num(m['win_rate'], 100, '%')} | {_num(m['avg_r'])} | "
            f"{_num(m['expectancy_r'])} | {_num(m['max_drawdown_r'])} | "
            f"{_num(m['mean_ret'], 100, '%')} | {_num(m['mean_excess_ret'], 100, '%')} |")
    return [*out, ""]


def headline(run):
    """The result in one sentence. One window alone never confirms an edge."""
    name, passed = run["pattern"].replace("_", " "), run["verdict"]["adds_edge"]
    if run["window"] == "sealed":
        if not passed:
            return f"Not confirmed: the {name} failed on the sealed years."
        if pairs.halves()[run["pattern"]].side < 0:
            bound = ", with borrowing costs left out"
        else:
            bound = "" if run["meta"]["survivorship_free"] else ", as an upper bound"
        return f"Edge measured for the {name} on both windows{bound}."
    if not passed:
        return f"No measured edge for the {name}."
    return (f"The {name} passed on the recent years. Not confirmed until the sealed "
            "years are run.")


def _compared_with(run, name):
    if run["rules"].control_turned:
        half = pairs.halves()[run["pattern"]]
        what = half.pair.ordinary_words[0 if half.side > 0 else 1].format(**run["settings"])
        return (f"stocks that {what} on that day or in the "
                f"{run['rules'].quiet_bars} sessions before it, with no {name} of their own")
    return f"stocks with no recent {name}"


def _biases(run):
    """What is wrong with the figures by construction, and which way it leans."""
    half, free = pairs.halves()[run["pattern"]], run["meta"]["survivorship_free"]
    if half.side < 0:
        return [SHORT_COSTS + ("" if free else " " + SHORT_MISSING), ""]
    if free:
        return []
    return [UPPER_BOUND, "", *([half.pair.note, ""] if half.pair.note else [])]


def _lucky_passes(run):
    n = run["tests"]
    said = "1 test has" if n == 1 else f"{n} different tests have"
    return (f"{said} now been run on the recent years. Luck alone would be expected to pass "
            f"about {n * run['lucky_pass_pct'] / 100:.1f} of them, so a pass counts only if "
            "the sealed years agree.")


def _luck(chance):
    counts = chance["shuffled"]
    said = f"Signals found: {chance['found']}."
    if counts:
        said += (f" With each stock's days shuffled: lowest {min(counts)}, average "
                 f"{np.mean(counts):.0f}, highest {max(counts)} of {len(counts)}.")
    return said


def _alike(like):
    if like["pool_size"] is None:
        return []
    return [f"Average daily range as a percent of price: {like['pattern_atr_pct']:.2f} for "
            f"the matched trades, {like['pool_atr_pct']:.2f} for the stocks they were "
            f"compared with, a typical {like['pool_size']:g} for each trade. The further "
            "apart the two figures, the less a narrow result means.", ""]


def _support(run):
    s = run["support"]
    if s is None:
        return []
    name = s["words"].split(",")[0].capitalize()
    if not run["verdict"]["adds_edge"]:
        said = "The pattern failed, so this counts for nothing, however good it looks."
    elif s["more"] and run["window"] == "recent":
        said = f"{name} counts as support on these years. The sealed years must agree."
    elif s["more"] and s["recent"]:
        said = f"{name} counts as support: it held on the recent years and on these."
    elif s["more"]:
        said = f"{name} does not count as support: it did not hold on the recent years."
    else:
        said = f"{name} does not count as support."
    share = ("One side is empty, so there is nothing to compare."
             if s["beats_random_pct"] is None else
             "The difference between the two leads is larger than in "
             f"{s['beats_random_pct']:.2f}% of random splits of the same trades; "
             f"{s['needed_pct']:g}% is needed.")
    rows = [f"| {label} | {g['n']} | {_num(g['r'])} | {_num(g['versus'])} | {_num(g['lead'])} |"
            for label, g in ((f"{s['at']:.2f} or more", s["strong"]),
                             (f"under {s['at']:.2f}", s["weak"]))]
    return ["## What supports a signal (the verdict does not read this)", "",
            f"The matched trades, split by {s['words']}. No trade was taken or left out because "
            "of it. The lead is their net R less that of the stocks they were compared with.", "",
            f"| {name} | Trades | Expectancy (net R) | Compared stocks (net R) | Lead |",
            "|---|---:|---:|---:|---:|", *rows, "", f"{share} {said}", ""]


def render_report(run):
    meta, v, controls = run["meta"], run["verdict"], run["controls"]
    first, last = meta["first"].values(), meta["last"].values()
    name = run["pattern"].replace("_", " ")
    out = [f"# {name.capitalize()} ablation", "",
           f"Source: {meta['source']}, fetched {meta['fetched']}, adjusted: "
           f"{meta['adjusted']}. {meta['symbols_returned']} of "
           f"{meta['symbols_requested']} symbols, {min(first, default='-')} to "
           f"{max(last, default='-')}. Trades are taken from "
           f"{meta['trade_start']}; earlier bars only warm up the averages and the "
           "market label.", ""]
    out += _biases(run)
    if "dividend" not in meta["adjusted"]:
        out += ["Returns leave out dividends, for the stocks and the index alike.", ""]
    out += [f"**{headline(run)}**", ""]
    out += [f"- {CHECK_WORDS[k]}: {'yes' if ok else 'no'}" for k, ok in v["checks"].items()]
    draws = controls["mean_r_net"].dropna()
    out += ["", f"This run follows {run['trials_before']} earlier trials. The more "
            "trials, the more likely one passes by chance. " + _lucky_passes(run), "",
            "## The variants on the primary run", "",
            *_table("Variant", [(k, c["primary"]) for k, c in run["variants"].items()]),
            *([] if run["rules"].market_filter else [
                "The market label is not a filter for this pattern, so regime_trend repeats "
                "trend_only.", ""]),
            _luck(run["chance"]), "",
            "## The matched control", "",
            f"{len(controls)} random sets of similar {_compared_with(run, name)}, each on "
            "its trade's own date. Their mean net R: median "
            f"{_num(draws.median() if len(draws) else None)}, "
            f"lowest {_num(draws.min() if len(draws) else None)}, highest "
            f"{_num(draws.max() if len(draws) else None)}. The pattern must beat "
            f"{_num(v['control_threshold'])}; its {run['matched']['n']} matched trades "
            f"made {_num(run['matched']['expectancy_r'])}. "
            f"{run['variants']['all_three']['primary']['n'] - run['matched']['n']} trades "
            "had too few similar stocks and are left out of both sides."
            + (" A set may also pick the trade itself, because with so few similar stocks "
               "the sets would otherwise vary too little."
               if run["rules"].draw_the_trade else ""), "",
            *_alike(run["likeness"]),
            *_support(run),
            "## Other rules (the verdict does not read these)", "",
            *_table("Variant", [(k, c["primary"]) for k, c in run["secondary"].items()])]
    for variant, cell in run["variants"].items():
        out += [f"## {variant}: by regime at entry and by exit year", "",
                *_table("Regime", cell["by_regime"].items()),
                *_table("Year", cell["by_year"].items())]
        if cell["skipped"]:
            out += ["Signals not traded: " + ", ".join(
                f"{k} {n}" for k, n in sorted(cell["skipped"].items())) + ".", ""]
    out += ["## Reproducing this run", "",
            f"- Config {run['config_hash']}, code {run['git_commit']}, snapshot "
            f"{meta['key']} of {meta['fetched']}"]
    out += [f"- Ledger {k}: {h}" for k, h in run["ledger_hashes"].items()]
    if meta["dropped"]:
        out += ["- Symbols left out: " + ", ".join(
            f"{s} ({why})" for s, why in sorted(meta["dropped"].items()))]
    return "\n".join(out) + "\n"


# ── the regime sanity plot ───────────────────────────────────────────────────
def regime_plot_html(index_close, regime):
    """One self-contained page: the index over bands coloured by regime, and the
    days each label held per year."""
    width, height = 1200, 420
    labels = regime.reindex(index_close.index)
    lo, hi = float(index_close.min()), float(index_close.max())
    step, span = width / max(len(index_close), 1), (hi - lo) or 1.0

    bands, pos = [], 0
    for label, group in itertools.groupby(labels.where(labels.notna(), "")):
        n = len(list(group))
        if label:
            bands.append(f'<rect x="{pos * step:.2f}" y="0" width="{n * step:.2f}" '
                         f'height="{height}" fill="{COLOURS[label]}" fill-opacity="0.3"/>')
        pos += n
    points = " ".join(f"{(i + 0.5) * step:.2f},{height - (p - lo) / span * height:.2f}"
                      for i, p in enumerate(index_close))
    legend = " ".join(f'<span style="border-left:1em solid {COLOURS[x]};padding:0 1em 0 .4em">'
                      f"{html.escape(x)}</span>" for x in LABELS)
    days = pd.crosstab(labels.index.year, labels.to_numpy()).reindex(columns=LABELS, fill_value=0)
    head = "".join(f"<th>{x}</th>" for x in LABELS)
    body = "".join(f"<tr><td>{year}</td>" + "".join(f"<td>{n}</td>" for n in row) + "</tr>"
                   for year, row in zip(days.index, days.to_numpy()))
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>Market regime</title>"
            "<style>body{font-family:sans-serif;margin:2em}td,th{padding:.3em 1em;"
            "text-align:right}</style></head><body><h1>Index by market regime</h1>"
            f"<p>{legend}</p><svg viewBox=\"0 0 {width} {height}\" width=\"100%\">"
            f"{''.join(bands)}<polyline points=\"{points}\" fill=\"none\" stroke=\"#111\" "
            f"stroke-width=\"1.5\"/></svg><p>{index_close.index[0].date()} to "
            f"{index_close.index[-1].date()}, {lo:.2f} to {hi:.2f}</p>"
            f"<h2>Days per regime</h2><table><tr><th>Year</th>{head}</tr>{body}</table>"
            "</body></html>")
