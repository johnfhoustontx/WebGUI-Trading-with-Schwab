"""Cut the Symbol Snapshot's pictures and typefaces out of the reference board.

The owner's reference file (docs/plans/assets/symbol-snapshot-reference.html)
carries its two statue pictures and six Barlow font files inline, as base64.
The board serves them as files instead, so a browser caches them once and the
page never loads a typeface from another site. Run once, and again only if the
reference file changes:

    python tools/extract_snapshot_assets.py

It writes webgui/static/snapshot/ and prints each file with its size. Barlow is
under the SIL Open Font License.
"""
import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "plans" / "assets" / "symbol-snapshot-reference.html"
TARGET = ROOT / "webgui" / "static" / "snapshot"

_FONT = re.compile(r"@font-face\{font-family:'([^']+)';font-weight:(\d+);[^}]*?"
                   r"url\(data:font/woff2;base64,([A-Za-z0-9+/=]+)\)")
_CASE = re.compile(r'<section aria-label="(Bull|Bear) case"[^>]*>\s*'
                   r'<img src="data:image/webp;base64,([A-Za-z0-9+/=]+)"')


def assets(html: str) -> dict:
    """``{file name: bytes}`` for the eight files the board serves."""
    out = {}
    for family, weight, data in _FONT.findall(html):
        name = family.lower().replace(" ", "-")
        out[f"{name}-{weight}.woff2"] = base64.b64decode(data)
    for which, data in _CASE.findall(html):
        out[f"{which.lower()}.webp"] = base64.b64decode(data)
    return out


def main() -> int:
    found = assets(SOURCE.read_text(encoding="utf-8"))
    if len(found) != 8:
        print(f"expected 8 files, found {len(found)}: {sorted(found)}")
        return 1
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, data in sorted(found.items()):
        (TARGET / name).write_bytes(data)
        print(f"{name}  {len(data):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
