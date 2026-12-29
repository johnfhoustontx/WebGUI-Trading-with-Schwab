"""Make the picture for one report or blog document, without publishing anything.

    .venv/bin/python -m tools.make_picture FILE.html --title "..." [--eyebrow "MARKET CLOSE · DEC 24"] --out DIR

Prints each round's plan, what the blind look said and what the checker found, and
writes every round's picture into DIR. It uses the Claude subscription, as the app does.
"""
import argparse
import json
import pathlib
import sys

_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from services.pictures import studio  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("file")
    p.add_argument("--title", required=True)
    p.add_argument("--eyebrow")
    p.add_argument("--report", action="store_true", help="FILE is a market report's page: use the report layout")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    raw = pathlib.Path(a.file).read_text(encoding="utf-8")
    text = studio.text_of(raw) if "<" in raw[:2000] else raw
    trail = []
    if a.report:
        png = studio.make_report(a.title, raw, trail=trail)
    else:
        png = studio.make(a.title, text, eyebrow=a.eyebrow, extra=a.eyebrow or "", trail=trail)
    for step in trail:
        im = step.pop("image", None)
        if im is not None:
            im.save(out / f"round-{step['round']}.png")
        print(json.dumps(step, ensure_ascii=False, indent=1))
    if png:
        (out / "picture.png").write_bytes(png)
    print("PASSED" if png else "NO PICTURE")
    return 0 if png else 1


if __name__ == "__main__":
    sys.exit(main())
