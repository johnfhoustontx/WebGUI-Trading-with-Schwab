"""The public site's colour and font tokens, from the app's theme (audit UI-03).

One visual system: the site wears the app's palette, typeface and wordmark.
``render_tokens`` takes the parsed TRACKED ``config/theme.toml`` (sections ->
keys) and returns the text of ``deploy/site/assets/tokens.css``, one ``:root``
block that ``nocturne.css``, ``site.css`` and the live screens' site menu
(``shared/site_nav.py``) read.

It reads the tracked file only, never the operator's ``config/local/`` layer:
a personal tweak in Settings -> Appearance must never reach the public site.
A mapped key that is missing raises ``KeyError`` naming it, because a silent
fallback would publish a colour nobody chose.

The tonal ramps are built in OKLCH (Björn Ottosson's OKLab), on the lightness
scale and chroma profile the site's hand-made ramps used before UI-03, so each
step keeps the visual weight it had. Stdlib only.

Design: docs/plans/2026-12-06-one-visual-system-design.md.
"""
import math
import re

# The nine OKLCH lightness steps (100 .. 900) of the ramps nocturne.css shipped
# before UI-03 (its accent ramp, read back to OKLCH and rounded).
LIGHTNESS = (0.971, 0.930, 0.869, 0.779, 0.680, 0.579, 0.480, 0.381, 0.290)
# Each step's chroma as a share of the source colour's: the accent ramp's shape
# (from #9184d9's ramp) and the neutral ramp's (from #9397ab's).
ACCENT_CHROMA = (0.118, 0.271, 0.520, 0.919, 1.005, 1.003, 0.836, 0.646, 0.377)
NEUTRAL_CHROMA = (0.410, 0.645, 0.846, 0.965, 1.000, 0.992, 0.828, 0.644, 0.380)
# The section bands (deck-scale fills): the lightness and the ABSOLUTE chroma
# of #262a60 / #353b80 / #4c5397, so they stay as saturated as they were
# designed; only the hue follows the accent.
SECTION = ((0.314, 0.094), (0.387, 0.115), (0.470, 0.109))

# (section, key) for every value read, in the order the table in the design.
MAPPED_KEYS = (
    ("palette", "page_bg2"), ("palette", "card_bg"), ("palette", "title"),
    ("palette", "muted"), ("palette", "primary_hover"),
    ("menu", "accent"), ("semantic", "positive"), ("semantic", "negative"),
    ("typography", "family"),
    ("brand", "font_family"), ("brand", "font_weight"), ("brand", "tracking"),
)

_HEX3 = re.compile(r"#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])")
_HEX6 = re.compile(r"#[0-9a-fA-F]{6}")


def _hex(value, where):
    """``#RGB`` / ``#RRGGBB`` in any case -> lowercase ``#rrggbb``."""
    v = str(value).strip()
    m = _HEX3.fullmatch(v)
    if m:
        v = "#" + "".join(c * 2 for c in m.groups())
    if not _HEX6.fullmatch(v):
        raise ValueError(f"{where}: not a #rrggbb colour: {value!r}")
    return v.lower()


# ── sRGB <-> OKLCH ──────────────────────────────────────────────────────────

def _to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def oklch(hex_colour):
    """``#rrggbb`` -> ``(L, C, h°)``."""
    h = _hex(hex_colour, "oklch").lstrip("#")
    r, g, b = (_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def _linear_rgb(L, C, hue):
    a, b = C * math.cos(math.radians(hue)), C * math.sin(math.radians(hue))
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def _in_gamut(rgb):
    return all(-1e-6 <= c <= 1 + 1e-6 for c in rgb)


def from_oklch(L, C, hue):
    """OKLCH -> ``#rrggbb``, lowering chroma until the colour fits sRGB."""
    if not _in_gamut(_linear_rgb(L, C, hue)):
        lo, hi = 0.0, C
        for _ in range(40):
            mid = (lo + hi) / 2
            if _in_gamut(_linear_rgb(L, mid, hue)):
                lo = mid
            else:
                hi = mid
        C = lo
    rgb = (min(1.0, max(0.0, c)) for c in _linear_rgb(L, C, hue))
    return "#" + "".join(f"{round(_from_linear(c) * 255):02x}" for c in rgb)


def oklch_ramp(hex_colour, lightness, chroma_profile):
    """Nine ``#rrggbb`` steps at ``lightness``, chroma = the source's chroma x
    each step's share, hue = the source's."""
    _L, C, hue = oklch(hex_colour)
    return [from_oklch(L, C * k, hue) for L, k in zip(lightness, chroma_profile)]


# ── the tokens ─────────────────────────────────────────────────────────────

def _get(theme, section, key):
    try:
        value = theme[section][key]
    except (KeyError, TypeError):
        raise KeyError(f"{section}.{key} is missing from config/theme.toml") from None
    if not isinstance(value, str) or not value.strip():
        raise KeyError(f"{section}.{key} is empty in config/theme.toml")
    return value.strip()


HEADER = ("/* GENERATED by tools/build_site_tokens.py from config/theme.toml "
          "(shared/site_tokens.py).\n"
          "   Do not edit: change theme.toml, rerun the tool, commit both. */\n")


def render_tokens(theme):
    """The full text of ``tokens.css`` for the parsed tracked ``theme.toml``."""
    v = {f"{s}.{k}": _get(theme, s, k) for s, k in MAPPED_KEYS}
    col = {k: _hex(v[k], k) for k in v
           if k.split(".")[0] in ("palette", "menu", "semantic")}
    accent, accent2 = col["menu.accent"], col["palette.primary_hover"]
    title = col["palette.title"]
    hue = oklch(accent)[2]
    font = v["typography.family"]
    brand = v["brand.font_family"]
    brand_stack = brand if "," in brand else f"{brand}, {font}"

    lines = [
        f"--color-bg: {col['palette.page_bg2']};",
        f"--color-surface: {col['palette.card_bg']};",
        f"--color-text: {title};",
        f"--color-accent: {accent};",
        f"--color-accent-2: {accent2};",
        f"--color-divider: color-mix(in srgb, {title} 16%, transparent);",
        f"--color-up: {col['semantic.positive']};",
        f"--color-down: {col['semantic.negative']};",
        "",
    ]
    for name, src, profile in (("neutral", col["palette.muted"], NEUTRAL_CHROMA),
                               ("accent", accent, ACCENT_CHROMA),
                               ("accent-2", accent2, ACCENT_CHROMA)):
        for step, value in zip(range(100, 1000, 100), oklch_ramp(src, LIGHTNESS, profile)):
            lines.append(f"--color-{name}-{step}: {value};")
        lines.append("")
    for suffix, (L, C) in zip(("", "-glow", "-ghost"), SECTION):
        lines.append(f"--color-section{suffix}: {from_oklch(L, C, hue)};")
    lines += [
        "",
        f"--font-heading: {font};",
        "--font-heading-weight: 500;",
        f"--font-body: {font};",
        "--font-mono: 'IBM Plex Mono', ui-monospace, monospace;",
        f"--font-brand: {brand_stack};",
        f"--font-brand-weight: {v['brand.font_weight']};",
        f"--brand-tracking: {v['brand.tracking']};",
    ]
    body = "\n".join(f"  {ln}" if ln else "" for ln in lines)
    return f"{HEADER}\n:root {{\n{body}\n}}\n"
