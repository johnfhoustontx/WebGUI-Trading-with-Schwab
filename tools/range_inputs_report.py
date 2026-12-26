"""Print whether another input would make the range forecast closer, as Markdown.

Reads the stores and writes nothing. Run on a box, or against a backup:

    .venv/bin/python tools/range_inputs_report.py [--scalp scalp.db] [--sentiment market_state.db]

Dealer positioning is listed as waiting, never tested, until the declared gamma
regime study has been read (docs/plans/2026-12-26-range-inputs-study-design.md).
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from services.options_svc import model_health, range_inputs  # noqa: E402
from shared import model_health_config as cfg  # noqa: E402

WORDS = {"beats": "Closer with it", "does_not_beat": "Worse with it",
         "matches": "No clear difference", "too_few_days": "Too few days",
         "no_data": "No results yet"}


def report(entries, min_days) -> str:
    lines = ["# Range forecast: would another input help?", "",
             "Pinball loss with the added inputs minus the loss without them, the same "
             "rows, each day forecast from earlier days. Below zero the inputs helped.", "",
             "| Symbol | Horizon | Added | Result | Difference (95%) | Loss without | Days |",
             "|---|---|---|---|---|---|---|"]
    for e in entries:
        d = e["diff"]
        span = "-" if not d else f"{d['mean']:+.4f} ({d['lo']:+.4f} to {d['hi']:+.4f})"
        base = "-" if e["loss_base"] is None else f"{e['loss_base']:.4f}"
        horizon = "rest of session" if e["horizon"] == 0 else f"{e['horizon']} min"
        word = WORDS[model_health.verdict(e["days"], min_days, d)]
        lines.append(f"| {e['symbol']} | {horizon} | {e['group']} | {word} | {span} | "
                     f"{base} | {e['days']} |")
    lines += ["", *(f"{name}: {why}." for name, why in range_inputs.WAITING.items())]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scalp", default=None, metavar="PATH")
    ap.add_argument("--sentiment", default=None, metavar="PATH")
    a = ap.parse_args(argv)
    print(report(range_inputs.evaluate(a.scalp, a.sentiment), cfg.range_min_days()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
