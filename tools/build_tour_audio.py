#!/usr/bin/env python
"""Record the page tours' narration into ``webgui/static/tour/``.

Run on the PC after editing ``webgui/tours.py``:

    .venv/Scripts/python tools/build_tour_audio.py

It writes ``manifest.json`` (what ``tour.js`` reads) and one mp3 per distinct
spoken line under ``audio/``, named by ``tours.clip_id`` so an unchanged line
is never re-recorded and a line shared by every tour (the opening) exists once.
Clips no tour uses any more are deleted. Commit the results: they ship as
ordinary static files, so the live site never calls a speech service itself.

The voice is edge-tts (Microsoft's neural voices), the engine behind the Desk's
spoken alerts. Needs edge-tts 7.4.2 or later: on 2026-12-20 Microsoft refused
7.2.8 (HTTP 403 at the websocket handshake). This script is the ONLY place tour audio is synthesized, and it
never runs on the server.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "webgui"))

import tours  # noqa: E402

OUT = ROOT / "webgui" / "static" / "tour"
AUDIO = OUT / "audio"
TIMEOUT_SEC = 60


async def _record(text: str, dest: pathlib.Path) -> None:
    import edge_tts

    tmp = dest.with_suffix(".part")
    try:
        await asyncio.wait_for(
            edge_tts.Communicate(text, tours.VOICE, rate=tours.RATE).save(str(tmp)),
            TIMEOUT_SEC)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true",
                    help="re-record every clip, not only new lines")
    args = ap.parse_args(argv)

    AUDIO.mkdir(parents=True, exist_ok=True)
    data = tours.manifest()
    wanted = {}
    for steps in data["tours"].values():
        for step in steps:
            wanted[step["clip"]] = step["text"]

    made = 0
    for name, text in sorted(wanted.items()):
        dest = AUDIO / name
        if dest.exists() and not args.force:
            continue
        asyncio.run(_record(text, dest))
        made += 1
        print(f"recorded {name}: {text[:60]}...")

    removed = 0
    for old in AUDIO.glob("*.mp3"):
        if old.name not in wanted:
            old.unlink()
            removed += 1

    (OUT / "manifest.json").write_text(
        json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(wanted)} clips ({made} recorded, {removed} removed); "
          f"manifest has {len(data['tours'])} tours")
    return 0


if __name__ == "__main__":
    sys.exit(main())
