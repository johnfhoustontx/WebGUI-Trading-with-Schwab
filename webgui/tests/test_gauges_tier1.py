"""Tier 1 may import shared.gauge3d, shared.desk_gauges and shared.regime_slabs
because they are pure: SVG and colour arithmetic over the readings.

They moved out of ``webgui/pages`` on 2026-12-10 so the pushed Market Snapshot
image (``services/options_svc/market_console.py``, Tier 2) draws the same dials
and slabs as ``/sentiment`` and the Desk from the same code. The rule is a
pinned import set per module, not a deny-list: any new import - forbidden or
merely unreviewed - fails here and has to be argued for.

Each probe runs in a FRESH interpreter so a transitive import cannot hide
behind a module some earlier test already loaded. A stdlib module may be
ABSENT from what an import loads (the interpreter can preload it), so each set
is an upper bound plus the module itself as the one required entry.
"""
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]

# If one of these legitimately gains an import, this set and CLAUDE.md's
# allow-list sentence for it change together.
EXPECTED = {
    "shared.gauge3d": {"math", "shared", "shared.gauge3d"},
    "shared.regime_slabs": {"colorsys", "shared", "shared.regime_slabs"},
    "shared.desk_gauges": {"math", "__future__", "shared", "shared.gauge3d",
                           "shared.console_read", "shared.numeric",
                           "shared.desk_gauges"},
}

PROBE = r"""
import sys
sys.path.insert(0, r"%s")
before = set(sys.modules)
import %s
new = set(sys.modules) - before
print("NEW:" + ",".join(sorted(new)))
"""


@pytest.mark.parametrize("module", sorted(EXPECTED))
def test_imports_only_its_pinned_set(module):
    r = subprocess.run([sys.executable, "-c", PROBE % (REPO, module)],
                       cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    line = r.stdout.strip()
    assert line.startswith("NEW:"), r.stdout
    new = set(filter(None, line[len("NEW:"):].split(",")))
    assert new <= EXPECTED[module], sorted(new - EXPECTED[module])
    assert module in new
