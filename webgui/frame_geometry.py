"""The app frame's fixed sizes, in a module that imports NOTHING.

``frame.py`` builds the rail and the header and pulls in NiceGUI to do it. The
Live Desk's capture (``tools/capture_live_shots.py``) needs only these numbers,
to open the browser the frame's size larger than the page and crop the frame
off again, and loads this one file by path, so it must never grow an import
(``tools/tests/test_capture_live_shots.py`` pins that).
"""

# ── Nav rail geometry (2026-07-15) ──────────────────────────────────────────
# The drawer is an ICON RAIL that expands on hover. NAV_WIDTH_RAIL is the width
# Quasar lays out with (so the page's left offset is always the rail width);
# NAV_WIDTH_OPEN is what the ``_NAV_CSS`` hover rule widens the ASIDE to, and
# what ``_layout`` lays the drawer out at when PINNED. The open width is
# interpolated into that CSS rule from this constant — a test pins the two
# together, so changing it here is enough.
NAV_WIDTH_RAIL = 68
NAV_WIDTH_OPEN = 264

# The header bar's height, FIXED in ``_NAV_CSS`` (``.q-header``) so the capture
# can crop exactly this much off the top. Measured 2026-12-04 at 60px on both
# origins (8px padding + the 44px logo + 8px) before it was fixed, so fixing it
# moved nothing.
HEADER_PX = 60
