"""Bridge writer for downstream consumers (Options Scanner regime_filter,
Blueprint Analyzer, etc.).

This module is intentionally UI-free: it accepts a fully-built payload
dict and writes it to disk. The UI shell in ``sentiment_dashboard.py``
constructs the payload and calls :func:`write_bridge`.

The bridge file's one location is ``repo_paths.BRIDGE_PATH``
(``shared/sentiment_bridge.json``). The second copy this once wrote beside
itself, flagged ``deprecated_path``, had no reader and went on 2026-12-06
(audit DC-107).
"""
import json
import logging
import sys
import pathlib
from pathlib import Path
from typing import Optional, Union

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))  # repo root
from repo_paths import BRIDGE_PATH  # noqa: E402

BRIDGE_SCHEMA_VERSION = "4.2"

# Canonical, project-wide bridge location read by Options Scanner and
# Blueprint Analyzer. Lives outside the SentimentDashboard package so
# downstream tools don't have to import this repo to know where to look.
CANONICAL_PATH = BRIDGE_PATH

logger = logging.getLogger(__name__)


def _write_one(payload: dict, path: Path) -> Path:
    """Internal: write a payload dict to ``path`` as indented JSON.

    ⚠ Atomically: a temp file in the same folder, fsynced, then ``os.replace``d
    over the old one. ``regime_filter`` reads this file during a scan, and a read
    that landed between an ``open("w")`` truncating it and the dump finishing
    found no bridge, which turned the regime filter off for that scan (audit
    IO-14, 2026-12-05)."""
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def write_bridge(
    payload: dict,
    path: Optional[Union[str, Path]] = None,
) -> Path:
    """Write the bridge payload as JSON.

    Default behavior (no ``path`` arg) writes the canonical location.

    Tests can pass an explicit ``path`` to redirect writes to a tmp
    directory; in that case only that single path is written.

    Returns the canonical :class:`Path` written (or the override path
    when one was supplied).
    """
    if "schema_version" not in payload:
        payload = {**payload, "schema_version": BRIDGE_SCHEMA_VERSION}

    if path is not None:
        out = Path(path)
        _write_one(payload, out)
        logger.info(
            "Bridge written: score=%s regime=%s -> %s",
            payload.get("composite_score"),
            payload.get("regime"),
            out,
        )
        return out

    _write_one(payload, CANONICAL_PATH)
    logger.info(
        "Bridge written: score=%s regime=%s -> %s",
        payload.get("composite_score"),
        payload.get("regime"),
        CANONICAL_PATH,
    )
    return CANONICAL_PATH
