"""The pattern research pipeline's command line. Run by hand; never by a service.

    python trade-analyzer/research/patterns/run.py fetch         # needs the proxy
    python trade-analyzer/research/patterns/run.py regime-plot
    python trade-analyzer/research/patterns/run.py ablation --pattern pullback

``fetch`` freezes one snapshot of daily bars; the other two read the newest one
(or ``--snapshot PATH``) and need no network. Every ``ablation`` is a trial, is
logged as one, and writes to a folder of its own. ``--window sealed`` is the older
years, which open once per pattern and only after it passes (``seal.py``).
"""
import argparse
import datetime
import pathlib
import subprocess
import sys

_ROOT = pathlib.Path(__file__).resolve().parents[3]
for _p in (str(_ROOT / "trade-analyzer"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pandas as pd                                                     # noqa: E402

from repo_paths import PATTERN_LAB_DATA                                  # noqa: E402
from research.patterns import (bars, chance, config, pairs, regime,      # noqa: E402
                               report, rules, seal, signals, trend, variants)
from research.patterns.simulate import simulate                          # noqa: E402

LOG = "trials.jsonl"
PATTERN_VARIANTS = ("pattern_only", "all_three")


def _git_commit():
    """The code's commit, marked ``-dirty`` when tracked files differ from it."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=_ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        return commit + ("-dirty" if git("status", "--porcelain", "-uno") else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path}")


def _write_csv(path, frame):
    _write(path, frame.to_csv(index=False, float_format="%.10g", lineterminator="\n"))


def _reaches_sealed(trade_start, cfg):
    """Say so when a recent window would trade in the sealed years. Warm-up bars from
    them are fine: they never trade."""
    end = cfg["sealed"]["end"]
    if pd.Timestamp(trade_start) > pd.Timestamp(end):
        return False
    print(f"Trades from {pd.Timestamp(trade_start).date()} would reach the sealed years, which "
          f"end on {end}. Lower data.years, and fetch again if this file was made with more.")
    return True


def fetch(cfg, source, out_dir, universe, today, window):
    index = cfg["data"]["index_symbol"]
    symbols = sorted({*universe, *universe.values(), index})
    snap = bars.build_snapshot(source, symbols, cfg, today, window)
    meta = snap.meta
    print(f"{meta['symbols_returned']} of {meta['symbols_requested']} symbols from "
          f"{meta['source']}; trades from {meta['trade_start']}, after up to "
          f"{meta['warmup_bars']} bars of warm-up")
    for symbol, why in sorted(meta["dropped"].items()):
        print(f"  left out {symbol}: {why}")
    if index not in snap.bars:
        print(f"The index {index} did not arrive, so nothing was saved.")
        return 1
    print(f"{index}: {meta['first'][index]} to {meta['last'][index]}")
    print(f"wrote {bars.save_snapshot(snap, out_dir)}")
    return 0


def _layers(snap, cfg, universe):
    index_frame = snap.bars[cfg["data"]["index_symbol"]]
    stocks = {s: snap.bars[s] for s in sorted(universe) if s in snap.bars}
    labels = regime.classify(index_frame, stocks, cfg["regime"])
    blank = int(labels[snap.meta["trade_start"]:].isna().sum())
    if blank:
        print(f"WARNING: {blank} sessions since {snap.meta['trade_start']} have no market "
              "label, so nothing trades on them. Raise data.warmup_bars and fetch again.")
    return index_frame, stocks, labels


def regime_plot(snap, cfg, out_dir, universe):
    index_frame, _, labels = _layers(snap, cfg, universe)
    _write(out_dir / "regime.html", report.regime_plot_html(
        index_frame["close"][snap.meta["trade_start"]:], labels))
    return 0


def _cell(ledger, skipped):
    return {"primary": report.metrics(ledger),
            "by_regime": report.by_group(ledger, "regime_at_entry"),
            "by_year": report.by_group(ledger, ledger["exit_date"].dt.year)
            if len(ledger) else {},
            "skipped": skipped["reason"].value_counts().to_dict()}


def ablation(snap, cfg, out_dir, universe, pattern):
    index_frame, stocks, labels = _layers(snap, cfg, universe)
    start = pd.Timestamp(snap.meta["trade_start"])
    plain = rules.for_pattern(pattern, cfg)
    trends, found, turns = {}, {}, {}
    for s, frame in stocks.items():
        sector = snap.bars.get(universe[s])
        trends[s] = trend.features(frame, index_frame["close"],
                                   None if sector is None else sector["close"], cfg["trend"])
        found[s] = signals.detect(pattern, s, frame, cfg)
        turns[s] = signals.turns(pattern, frame, cfg)

    def trades(entries, **modes):
        """Signals from the warm-up are left out here, for every variant alike."""
        entries = [e for e in entries if e.date >= start]
        if move := modes.pop("move", None):
            entries = move(entries, stocks, cfg)
        return simulate(entries, stocks, trends, labels, index_frame, cfg,
                        **{"rules": plain, **modes})

    cells, secondary, ledgers = {}, {}, {}
    for name in variants.VARIANTS:
        entries = variants.entries_for(name, found, trends, labels, stocks, cfg, plain)
        ledgers[name], skipped = trades(entries)
        cells[name] = _cell(ledgers[name], skipped)
        if name in PATTERN_VARIANTS:
            for title, modes in rules.secondary(pattern, cfg).items():
                secondary[f"{name}, {title}"] = _cell(*trades(entries, **modes))
    controls, matched = variants.control_sets(ledgers["all_three"], stocks, trends, labels,
                                              found, index_frame, cfg, plain, turns=turns)
    compared = ledgers["all_three"][matched]
    matched = report.metrics(compared)
    verdict = report.verdict(cells["all_three"]["primary"], matched, controls, cfg["verdict"])

    half, supported = pairs.halves()[pattern], None
    if said := half.pair.support:
        versus = variants.pool_means(compared, stocks, trends, labels, found, index_frame, cfg,
                                     plain, turns=turns)
        ratio = (compared[f"pat_{said.feature}"] if len(compared)
                 else pd.Series(dtype=float))            # no trade, no feature column
        supported = {"words": said.words.format(**cfg[half.table]), **report.support(
            compared["r_net"], versus, ratio, cfg[half.table][said.at],
            cfg["chance"]["support_splits"], cfg["verdict"]["control_percentile"])}

    log, window = out_dir / LOG, snap.meta.get("window", "recent")
    before, own_hash = report.count_trials(log), config.config_hash(cfg, pattern)
    if supported:
        supported["recent"] = seal.recent_support(log, pattern, own_hash)
    tests = report.tests_so_far(log) | ({(pattern, own_hash)} if window == "recent" else set())
    folder = out_dir / f"trial-{before + 1:03d}-{pattern}-{window}"
    folder.mkdir(exist_ok=True)          # left by a run that broke before it was logged
    run = {"pattern": pattern, "window": window, "rules": plain, "settings": cfg[half.table],
           "meta": snap.meta, "config_hash": own_hash,
           "git_commit": _git_commit(), "trials_before": before,
           "tests": len(tests), "lucky_pass_pct": cfg["chance"]["lucky_pass_pct"],
           "variants": cells, "secondary": secondary, "controls": controls, "matched": matched,
           "verdict": verdict, "support": supported,
           "likeness": variants.likeness(compared, stocks, trends, found, plain, cfg, turns),
           "chance": {"found": sum(s.date >= start for sigs in found.values() for s in sigs),
                      "shuffled": chance.counts(pattern, stocks, start, cfg)},
           "ledger_hashes": {k: report.ledger_hash(v) for k, v in ledgers.items()}}
    # Rendered before anything is written: a sealed run that breaks here is not logged, so
    # it must leave no result behind to read.
    text = report.render_report(run)
    for name, ledger in ledgers.items():
        _write_csv(folder / f"ledger-{name}.csv", ledger)
    _write_csv(folder / "controls.csv", controls)
    _write(folder / "report.md", text)
    report.append_trial(log, {
        "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "pattern": pattern, "window": window,
        "git_commit": run["git_commit"], "config_hash": run["config_hash"],
        "snapshot": f"{snap.meta['key']}-{snap.meta['fetched']}",
        "adds_edge": verdict["adds_edge"],
        **({"support": supported["more"]} if supported else {}),
        "variants": {k: {f: c["primary"][f] for f in ("n", "expectancy_r", "mean_excess_ret")}
                     for k, c in cells.items()}})
    print(report.headline(run))
    return 0


def main(argv=None, *, source=None, out_dir=None, universe=None, today=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("fetch", "regime-plot", "ablation"):
        command = sub.add_parser(name)
        command.add_argument("--pattern", choices=list(pairs.halves()), default="bull_flag")
        command.add_argument("--window", choices=("recent", "sealed"), default="recent")
        if name != "fetch":
            command.add_argument("--snapshot", type=pathlib.Path)
    args = parser.parse_args(argv)

    cfg = config.load()
    out_dir = pathlib.Path(out_dir or PATTERN_LAB_DATA)
    if universe is None:
        from research.universe import EXPANDED as universe
    if args.window == "sealed":
        why = seal.refusal(out_dir / LOG, args.pattern,
                           config.config_hash(cfg, args.pattern))
        if why:
            print(why)
            return 1
    if args.command == "fetch":
        today = today or datetime.date.today()
        start, _ = bars.trade_window(args.window, cfg, today)
        if args.window == "recent" and _reaches_sealed(start, cfg):
            return 1
        return fetch(cfg, source or bars.SchwabBars(), out_dir, universe, today, args.window)
    path = args.snapshot or bars.latest_snapshot(out_dir, args.window)
    if path is None:
        print(f"No {args.window} snapshot in {out_dir}: run the fetch command first.")
        return 1
    print(f"reading {path}")
    snap = bars.load_snapshot(path)
    if "trade_start" not in snap.meta:
        print("This snapshot has no warm-up bars: fetch again.")
        return 1
    held = snap.meta.get("window", "recent")
    if held != args.window:
        print(f"This snapshot holds the {held} years, not the {args.window} ones.")
        return 1
    if held == "recent" and _reaches_sealed(snap.meta["trade_start"], cfg):
        return 1
    if args.command == "regime-plot":
        return regime_plot(snap, cfg, out_dir, universe)
    return ablation(snap, cfg, out_dir, universe, args.pattern)


if __name__ == "__main__":
    sys.exit(main())
