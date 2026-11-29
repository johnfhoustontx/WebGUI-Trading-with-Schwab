"""Rename the debit spreads on the trade ideas the public site already holds (one-off).

Since 2026-11-29 the app names the two debit verticals *Call Debit Spread* and
*Put Debit Spread*. An idea posted before that was stored under the old name
(Bull Call Spread, Bear Put Spread) in three places the Trade Ideas page reads,
and the name is drawn into its card. For every such idea this:

    ideas.json     renames ``label``, the caption (``alt``) and ``card.label``
    the card       redraws the PNG, its JPEG and its WebP from the stored ``card``
    the trade page rewrites the idea's own page (``t/<id>/``) and its images,
                   and the pages of ideas that have already left ``ideas.json``

An idea with no stored ``card`` is renamed in text and keeps its old image: there
is nothing to redraw it from. Nothing else about an idea changes, and a second run
finds nothing to do.

``--write`` has no lock against ``options_svc``, which rewrites ``ideas.json`` on
every post and results pass. Run it outside market hours, when no idea is posting.
It re-reads ``ideas.json`` just before it writes, so a row added meanwhile is kept.

    .venv/bin/python -m tools.rename_idea_spreads                  # dry run
    .venv/bin/python -m tools.rename_idea_spreads --root DIR       # a copy of deploy/site
    .venv/bin/python -m tools.rename_idea_spreads --write          # replace the files
"""
import argparse
import copy
import datetime as _dt
import json
import logging
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import repo_paths  # noqa: E402,F401 - puts the repo on the path / checks the clock
from services.options_svc import site_ideas, trade_idea_card, trade_pages  # noqa: E402
from shared import card_draw, social_cards  # noqa: E402

log = logging.getLogger(__name__)

#: old name -> the name the app gives the structure now.
RENAMES = {"Bull Call Spread": "Call Debit Spread",
           "Bear Put Spread": "Put Debit Spread"}


def renamed(text):
    """``text`` with each old name replaced; anything that is not a string as is."""
    if not isinstance(text, str):
        return text
    for old, new in RENAMES.items():
        text = text.replace(old, new)
    return text


def rename_row(row) -> bool:
    """Rename ``row``'s ``label``, ``alt`` and ``card.label`` in place. True when
    anything changed."""
    changed = False
    for key in ("label", "alt"):
        new = renamed(row.get(key))
        if new != row.get(key):
            row[key], changed = new, True
    card = row.get("card")
    if isinstance(card, dict):
        new = renamed(card.get("label"))
        if new != card.get("label"):
            card["label"], changed = new, True
    return changed


def _draw(row):
    """The card of ``row`` as PNG bytes from its stored ``card``, or None."""
    card = row.get("card")
    if not isinstance(card, dict):
        return None
    try:
        when = _dt.datetime.fromisoformat(str(row.get("posted")))
    except (TypeError, ValueError):
        return None
    png = trade_idea_card.render_trade_idea_png(card, now=when)
    return png if png and site_ideas._png_size(png) == (2400, 1260) else None


def _ideas(manifest):
    for d in (manifest or {}).get("days") or []:
        for i in d.get("ideas") or []:
            if isinstance(i, dict) and isinstance(i.get("full"), str):
                yield i


def _manifest_pass(root, manifest, write, quality):
    """Rename and redraw the ideas in the manifest. ``{full: redrawn?}`` for the
    rows that were (or, on a dry run, would be) renamed."""
    done = {}
    for i in _ideas(manifest):
        new = copy.deepcopy(i)
        if not rename_row(new):
            continue
        name = f"{i['full']} ({i.get('symbol', '')})"
        if not write:
            print(f"rename {name}")
            done[i["full"]] = False
            continue
        png = _draw(new)
        jpg = card_draw.jpeg_from_png(png, quality) if png else None
        if png and jpg:
            site_ideas._write_atomic(root / i["full"], png)
            site_ideas._write_atomic(root / (i["full"][:-len(".png")] + ".jpg"), jpg)
            web = site_ideas.webp_copy(png)
            if web and str(i.get("img", "")).endswith(".webp"):
                site_ideas._write_atomic(root / i["img"], web)
            if i.get("page"):
                trade_pages.write(root, new, png)
        done[i["full"]] = bool(png and jpg)
        print(f"done   {name}" + ("" if done[i["full"]] else ": text only, the card did not draw"))
    return done


def _page_pass(root, in_manifest, write):
    """Rename the trade pages whose idea has left the manifest. The count."""
    count = 0
    folder = root / trade_pages.TRADE_DIR
    for path in sorted(folder.iterdir()) if folder.is_dir() else ():
        pid = path.name
        if not trade_pages._ID_RE.match(pid) or pid in in_manifest:
            continue
        row = trade_pages.read_row(root, pid)
        if row is None or not rename_row(row):
            continue
        count += 1
        if not write:
            print(f"rename {trade_pages.TRADE_DIR}/{pid}/")
            continue
        # The page's row points its images at its own folder; ``write`` wants the
        # idea's own card path, which is the page id again.
        row["full"] = f"{site_ideas.IDEAS_DIR}/{pid[:10]}/{pid[11:]}.png"
        png = _draw(row)
        if png and trade_pages.write(root, row, png):
            print(f"done   {trade_pages.TRADE_DIR}/{pid}/")
        else:
            trade_pages.rewrite(root, pid, trade_pages.page_row(row, pid))
            print(f"done   {trade_pages.TRADE_DIR}/{pid}/: text only, the card did not draw")
    return count


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=None, help="the site folder (default deploy/site)")
    ap.add_argument("--write", action="store_true", help="replace the files (default: dry run)")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.root) if args.root else site_ideas.SITE_ROOT
    manifest = site_ideas.read_manifest(root)
    if not manifest:
        print(f"no ideas.json under {root}", file=sys.stderr)
        return 1
    quality = social_cards.config()["cards"]["jpeg_quality"]

    done = _manifest_pass(root, manifest, args.write, quality)
    in_manifest = {trade_pages.page_id(i) for i in _ideas(manifest)}
    pages = _page_pass(root, in_manifest, args.write)

    if done and args.write:
        with site_ideas._LOCK:
            path = root / site_ideas.MANIFEST
            fresh = site_ideas._read_manifest(path) or manifest
            for i in _ideas(fresh):
                if i["full"] in done:
                    rename_row(i)
            site_ideas._write_atomic(path, json.dumps(fresh, indent=1).encode("utf-8"))
    print(f"{len(done)} idea(s) and {pages} older page(s) "
          f"{'renamed' if args.write else 'to rename'}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main())
