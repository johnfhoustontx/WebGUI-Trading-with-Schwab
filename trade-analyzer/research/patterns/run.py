"""The pattern research pipeline's command line. Run by hand; never by a service.

    python trade-analyzer/research/patterns/run.py fetch         # needs the proxy
    python trade-analyzer/research/patterns/run.py regime-plot
    python trade-analyzer/research/patterns/run.py ablation

``fetch`` freezes one snapshot of daily bars; the other two read the newest one
(or ``--snapshot PATH``) and need no network. Every ``ablation`` is a trial and
is logged as one.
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
from research.patterns import (bars, bull_flag, config, regime, report,  # noqa: E402,F401
                               signals, trend, variants)                 # (bull_flag registers)
from research.patterns.simulate import simulate                          # noqa: E402

PATTERN = "bull_flag"
PATTERN_VARIANTS = ("pattern_only", "all_three")
SECONDARY = {"pattern stop": {"stop_mode": "pattern"},
             "measured move": {"target_mode": "measured_move"}}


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


def fetch(cfg, source, out_dir, universe, today):
    index = cfg["data"]["index_symbol"]
    symbols = sorted({*universe, *universe.values(), index})
    snap = bars.build_snapshot(source, symbols, cfg, today)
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


def ablation(snap, cfg, out_dir, universe):
    index_frame, stocks, labels = _layers(snap, cfg, universe)
    start = pd.Timestamp(snap.meta["trade_start"])
    trends, found = {}, {}
    for s, frame in stocks.items():
        sector = snap.bars.get(universe[s])
        trends[s] = trend.features(frame, index_frame["close"],
                                   None if sector is None else sector["close"], cfg["trend"])
        found[s] = signals.detect(PATTERN, s, frame, cfg)

    def trades(entries, **modes):
        """Signals from the warm-up are left out here, for every variant alike."""
        return simulate([e for e in entries if e.date >= start], stocks, trends,
                        labels, index_frame, cfg, **modes)

    cells, secondary, ledgers = {}, {}, {}
    for name in variants.VARIANTS:
        entries = variants.entries_for(name, found, trends, labels, stocks, cfg)
        ledgers[name], skipped = trades(entries)
        cells[name] = _cell(ledgers[name], skipped)
        if name in PATTERN_VARIANTS:
            for title, modes in SECONDARY.items():
                secondary[f"{name}, {title}"] = _cell(*trades(entries, **modes))
    controls, matched = variants.control_sets(ledgers["all_three"], stocks, trends, labels,
                                              found, index_frame, cfg)
    matched = report.metrics(ledgers["all_three"][matched])
    verdict = report.verdict(cells["all_three"]["primary"], matched, controls, cfg["verdict"])

    log = out_dir / "trials.jsonl"
    run = {"meta": snap.meta, "config_hash": config.config_hash(cfg),
           "git_commit": _git_commit(), "trials_before": report.count_trials(log),
           "variants": cells, "secondary": secondary, "controls": controls, "matched": matched,
           "verdict": verdict,
           "ledger_hashes": {k: report.ledger_hash(v) for k, v in ledgers.items()}}
    for name, ledger in ledgers.items():
        _write_csv(out_dir / f"ledger-{name}.csv", ledger)
    _write_csv(out_dir / "controls.csv", controls)
    _write(out_dir / "report.md", report.render_report(run))
    report.append_trial(log, {
        "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "git_commit": run["git_commit"], "config_hash": run["config_hash"],
        "snapshot": f"{snap.meta['key']}-{snap.meta['fetched']}",
        "adds_edge": verdict["adds_edge"],
        "variants": {k: {f: c["primary"][f] for f in ("n", "expectancy_r", "mean_excess_ret")}
                     for k, c in cells.items()}})
    print("The bull flag adds edge on the primary run." if verdict["adds_edge"]
          else "No measured edge on the primary run.")
    return 0


def main(argv=None, *, source=None, out_dir=None, universe=None, today=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    for name in ("regime-plot", "ablation"):
        sub.add_parser(name).add_argument("--snapshot", type=pathlib.Path)
    args = parser.parse_args(argv)

    cfg = config.load()
    out_dir = pathlib.Path(out_dir or PATTERN_LAB_DATA)
    if universe is None:
        from research.universe import EXPANDED as universe
    if args.command == "fetch":
        return fetch(cfg, source or bars.SchwabBars(), out_dir, universe,
                     today or datetime.date.today())
    path = args.snapshot or bars.latest_snapshot(out_dir)
    if path is None:
        print(f"No snapshot in {out_dir}: run the fetch command first.")
        return 1
    print(f"reading {path}")
    snap = bars.load_snapshot(path)
    if "trade_start" not in snap.meta:
        print("This snapshot has no warm-up bars: fetch again.")
        return 1
    command = regime_plot if args.command == "regime-plot" else ablation
    return command(snap, cfg, out_dir, universe)


if __name__ == "__main__":
    sys.exit(main())
