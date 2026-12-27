"""Draw the hourly trade idea as a glass card over the stock's own price chart.

Drawn with the generated pictures' kit (``services/pictures/kit.py``), at 2x
natively: this card is reposted, and an upscaled image goes soft exactly where a
social feed zooms in.

It is 1200 x 630 layout px in three columns. Instagram's profile grid crops a post
to its centre strip (``card_draw.GRID_STRIP``), so the MIDDLE column holds what must
read on its own there -- ticker, strategy, payoff, grade -- and the two WINGS hold
the figures, which the feed, the site, X, Discord and Telegram show whole. The
company's logo and name sit in the left wing (``services/pictures/logos.py``).

``extras`` (``look_up``) is what the card shows that is not the trade: the logo,
the plain name and the stock's daily bars. Without them the same card is drawn
with the name alone, or with neither.

The brand hexes are literals here for the reason card_kit gives: Tier 2 does not
read the web GUI's theme, and a post that fails because a colour file moved would
be a poor trade. The faces fall back to Pillow's own when a font file is missing
-- an ugly card beats no post.

CONTRACT: **never raises.** A card that cannot be drawn returns None, and the push
falls back to its text caption.
"""
import datetime as _dt
import io
import logging

from services.options_svc import card_kit as K
from services.options_svc import trade_idea as T
from services.pictures import kit
from shared import card_draw as D
from shared.card_draw import SCALE  # noqa: F401 -- SCALE is read by report_card and the tests

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1200, 630          # 40:21; the middle 472 px survive Instagram's 3:4 grid crop
PAD = 44

BRAND_TITLE = (238, 241, 246)      # [brand].a_from, the mark's chevrons
BRAND_ACCENT = (107, 134, 255)     # [brand].b_from, the mark's rule
POS = K.TONES["pos"]
NEG = K.TONES["neg"]
FLAT = K.TONES["flat"]
GRADE_TONE = {"Strong": POS, "Good": BRAND_ACCENT, "Marginal": (224, 183, 78)}
BIAS_TONE = {"bullish": POS, "bearish": NEG}

# What the card draws and nothing else: the site stores exactly these beside the JPEG.
CARD_FIELDS = ("symbol", "type", "label", "bias", "legs", "expiration", "dte", "spot",
               "grade", "score", "pop_pct", "entry_cash", "max_profit", "max_loss",
               "breakevens", "em")
_LEG_FIELDS = ("kind", "side", "strike", "expiration", "qty")

# Layout px of the three columns; the middle one sits inside the grid strip.
MID = (384, 816)
LEFT = (PAD, 344)
RIGHT = (856, WIDTH - PAD)
CX = WIDTH / 2


def card_facts(idea):
    """The fields the card draws, as plain data. ``render_trade_idea_png`` of this is
    byte-identical to its render of ``idea`` itself."""
    out = {k: idea.get(k) for k in CARD_FIELDS}
    out["legs"] = [{k: lg[k] for k in _LEG_FIELDS if k in lg}
                   for lg in (idea.get("legs") or [])]
    return out


LAB = "#aebfd8"
SOFT = "#c0cde2"
PALE = "#f3f7ff"
UP, DOWN = "#4be08d", "#ff7272"
_BAR_PERIOD = "3 months"


def look_up(symbol):
    """``{"logo", "name", "bars"}`` for ``extras``. Never raises; any may be None."""
    out = {"logo": None, "name": None, "bars": None}
    try:
        from services.pictures import bars, logos
        out["logo"], out["name"] = logos.identity(str(symbol))
        out["bars"] = (bars.fetch(str(symbol), _BAR_PERIOD) or {}).get("rows")
    except Exception:  # noqa: BLE001 -- the card is drawn without them
        log.warning("trade idea card: extras for %s failed", symbol, exc_info=True)
    return out


def card_facts(idea):
    """The fields the card draws, as plain data. ``render_trade_idea_png`` of this is
    byte-identical to its render of ``idea`` itself."""
    out = {k: idea.get(k) for k in CARD_FIELDS}
    out["legs"] = [{k: lg[k] for k in _LEG_FIELDS if k in lg}
                   for lg in (idea.get("legs") or [])]
    return out


def _put(c, x, y, s, size, paint=PALE, weight=600, **kw):
    return c.text(x, y, s, size, paint, weight, family="inter", **kw)


def _fit(c, s, size, weight, max_w, floor=12, family="inter"):
    while size > floor and c.width(s, size, weight, family) > max_w:
        size -= 1
    return size


def _glass(c, x, y, w, h, bright=False):
    """One small glass tile with a lit top edge."""
    box = kit.rect(x, y, w, h, 11)
    m, at = c._mask(box)
    c.shadow(m, at, 0, 8, 8, (0, 0, 0), 0.35)
    c.fill(box, ("#36629f", "#1e3a68", "v") if bright else ("#405880", "#1a2a46", "v"),
           alpha=0.72 if bright else 0.55)
    c.stroke(box, 1.4, "#5f97dd" if bright else "#4b678f")
    m, at = c._mask([([(x + w * 0.2, y), (x + w * 0.8, y)], False)], stroke=2.4)
    c.shadow(m, at, 0, 0, 4, "#6ab4ff", 0.9)
    c.line([(x + w * 0.24, y), (x + w * 0.76, y)], 1.8, "#cfe8ff")


def _pill(c, x, y, s, tone, size=14, pad=11, h=26):
    w = c.width(s, size, 700, "inter", 0.04) + 2 * pad
    box = kit.rect(x, y, w, h, h / 2)
    c.fill(box, D.mix(kit.rgb(tone), (14, 26, 46), 0.3))
    c.stroke(box, 1.4, tone)
    _put(c, x + pad, y + h / 2 - size * 0.56, s, size, tone, 700, ls=0.04)
    return w


def _screens(c, bars, blur, alpha):
    spots = ((-150, 130), (-150, 370), (170, 190), (170, 410), (760, 170), (760, 400), (1068, 130), (1068, 370))

    def draw(s):
        for x, y in spots:
            s.fill(kit.rect(x, y, 290, 196, 4), "#0a1626")
            s.stroke(kit.rect(x, y, 290, 196, 4), 3, "#20344f")
            if bars:
                s.candles(bars[-36:], x + 8, x + 282, y + 16, y + 180)
    c.layer(draw, blur=blur, alpha=alpha)


def _ground(c, bars):
    _screens(c, bars, 0.6, 0.95)
    box = kit.rect(32, 40, 1134, 556, 20)
    m, at = c._mask(box)
    c.shadow(m, at, 0, 14, 16, (0, 0, 0), 0.6)
    c.shadow(m, at, 0, 0, 15, "#4682d2", 0.3)
    c.fill(box, ("#10203a", "#0c182c", "v"))
    c.clip(box, lambda s: (_screens(s, bars, 3.2, 0.3), s.halo(600, 40, 520, 330, "#36689f", 0.5)))
    c.stroke(box, 2, "#5c7ba6")


def _header(c, now, label="TRADE IDEA"):
    """The lockup at the left, ``label`` centred and the date at the right."""
    x, y = 62, 68
    for pts, w, colour in (([(4, 32), (60, 32)], 2.0, "#7d95ff"), ([(20, 11), (32, 23), (44, 11)], 2.6, PALE),
                           ([(20, 53), (32, 41), (44, 53)], 3.2, PALE)):
        c.line([(x + a / 2, y + b / 2) for a, b in pts], w, colour)
    x += 45
    x += c.text(x, 74, "NEURAL", 19, PALE, 800, family="montserrat", ls=0.14) + 2.7
    c.text(x, 74, "STRIKE", 19, "#8b9fff", 800, family="montserrat", ls=0.14)
    lab = label.upper()
    size = _fit(c, lab, 22, 700, 380)
    _put(c, MID[0], 74, lab, size, "#7fc2ff", 700, align="center", w=432, ls=0.12,
         effects=((0, 0, 8, "#5aaaff", 0.8),))
    when = f"{now:%a %b} {now.day}  ·  {now:%H:%M} CT".upper()
    _put(c, 810, 78, when, 15, SOFT, 600, align="right", w=326, ls=0.05)


def _middle_head(c, idea):
    """Ticker, ``<label> · $<spot>`` and the bias pill, centred in the strip."""
    width = MID[1] - MID[0]
    sym = str(idea["symbol"])
    size = _fit(c, sym, 100, 800, width)
    _put(c, MID[0], 154 - size * 0.55, sym, size, ("#ffffff", "#dfe6f2", "v"), 800, align="center", w=width,
         effects=((0, 12, 10, (0, 0, 0), 0.6), (2, 5, 0, "#66748c", 1), (2, 4, 0, "#77859d", 1),
                  (2, 3, 0, "#8794aa", 1), (1, 2, 0, "#aeb9ca", 1), (0, 1, 0, "#cfd7e3", 1)))
    label = str(idea["label"])
    dot, spot = ("  ·  ", f"${idea['spot']:,.2f}") if idea.get("spot") is not None else ("", "")
    size = _fit(c, label + dot + spot, 27, 600, width, 14)
    x = CX - c.width(label + dot + spot, size, 600, "inter") / 2
    y = 226 - size * 0.56
    x += _put(c, x, y, label, size, "#f0f5ff")
    if spot:
        x += _put(c, x, y, dot, size, "#a9b8d0")
        _put(c, x, y, spot, size, "#a9b8d0")
    bias = str(idea.get("bias") or "neutral").upper()
    tone = {"bullish": UP, "bearish": DOWN}.get(bias.lower(), SOFT)
    w = c.width(bias, 15, 700, "inter", 0.04) + 28
    _pill(c, CX - w / 2, 247, bias, tone, 15, 14, 28)


def _company(c, extras, top, floor):
    """The logo and the company's name in the space the legs leave."""
    x, w = 62, 292
    name, raw = str(extras.get("name") or "").strip(), extras.get("logo")
    room = floor - top
    if raw:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im = im.convert("RGBA")
        words = 30 if name and room >= 104 else 0
        size = min(116, room - words)
        if size >= 44:
            pad = size * 0.13
            # A wide logo (most are a word) gets a wide tile, not a tiny strip.
            ratio = im.width / im.height
            tw = min(w - 40, max(size, (size - 2 * pad) * ratio + 2 * pad))
            k = min((tw - 2 * pad) / im.width, (size - 2 * pad) / im.height)
            y = top + (room - words - size) / 2
            box = kit.rect(x + (w - tw) / 2, y, tw, size, size * 0.2)
            m, at = c._mask(box)
            c.shadow(m, at, 0, 0, 11, "#6eaaff", 0.45)
            c.solid(box, "#ffffff", "#8fa3c2", 4, edge="#86aee0", edge_width=1.4)
            im = im.resize((max(1, int(im.width * k * SCALE)), max(1, int(im.height * k * SCALE))),
                           Image.Resampling.LANCZOS)
            c.im.paste(im, (int((x + w / 2) * SCALE - im.width / 2), int((y + size / 2) * SCALE - im.height / 2)), im)
            if words:
                fs = _fit(c, name, 18, 600, w)
                _put(c, x, y + size + 13, name, fs, "#e6eefc", align="center", w=w)
            return
    if name and room >= 34:
        size, lines = c.fit(name, range(34, 15, -1), 700, w, min(room, 84), lh=1.12, most=2, family="inter")
        c.block(x, top + (room - len(lines) * size * 1.12) / 2, w, lines, size, "#e6eefc", 700, lh=1.12,
                family="inter")


def _left(c, idea, extras):
    """The legs, the expiry line under them, the company and the breakeven tile."""
    x0, w = 62, 292
    _put(c, x0, 132, "LEGS", 15, LAB, ls=0.05)
    y = 154
    for lg in idea["legs"][:4]:
        _glass(c, x0, y, w, 40)
        long_ = lg["side"] == "long"
        sx = x0 + 10
        sx += _pill(c, sx, y + 7, "BUY" if long_ else "SELL", UP if long_ else DOWN) + 12
        sx += _put(c, sx, y + 9, f"{lg['qty']}×", 20, "#b9c7dc", 500) + 10
        _put(c, sx, y + 9, T.strike_text(lg["strike"]), 20, PALE, 700)
        _put(c, x0, y + 11, lg["kind"].upper(), 17, PALE, 700, align="right", w=w - 10)
        y += 48
    dte = idea.get("dte")
    note = T.expiry_text(idea["expiration"]) + (f" · {dte} DTE" if dte is not None else "")
    _put(c, x0, y + 5, note, 17, SOFT, 500)
    _company(c, extras, y + 34, 426)

    be = idea.get("breakevens") or []
    value = " / ".join(T.strike_text(b) for b in be[:2]) or "-"
    _glass(c, x0, 436, w, 92)
    _put(c, x0 + 18, 452, "BREAKEVEN", 15, LAB, ls=0.05)
    _put(c, x0 + 18, 482, value, _fit(c, value, 28, 700, w - 36), PALE, 700)


def _stats(c, idea):
    """The right wing: max risk, max profit, probability of profit."""
    pop = idea.get("pop_pct")
    for y, h, name, value, tone in (
            (132, 118, "MAX RISK", T.money(idea["max_loss"]), "#ff7a76"),
            (262, 118, "MAX PROFIT", T.money(idea["max_profit"]), "#4fe293"),
            (392, 136, "PROBABILITY OF PROFIT", f"{pop:.0f}%" if pop is not None else "-", "#ffffff")):
        _glass(c, 846, y, 290, h)
        _put(c, 864, y + 18, name, 15, LAB, ls=0.05)
        size = _fit(c, value, 44, 700, 254)
        _put(c, 864, y + 70 - size * 0.5, value, size, tone, 700, effects=((0, 0, 9, tone, 0.4),))


def _grade(c, idea):
    x0, x1 = MID
    grade = str(idea.get("grade") or "-")
    tone = {"Strong": UP, "Good": "#6cb4ff", "Marginal": "#e8c45e"}.get(grade, SOFT)
    _glass(c, x0, 460, x1 - x0, 80, True)
    _put(c, x0 + 18, 474, "GRADE", 14, "#c3d3ea", ls=0.05)
    _put(c, x0 + 18, 495, grade, 36, tone, 700, effects=((0, 0, 8, tone, 0.5),))
    if idea.get("score") is not None:
        s, tail = f"{idea['score']:.0f}", " / 100"
        tw = c.width(tail, 17, 500, "inter")
        _put(c, x1 - 18 - tw, 508, tail, 17, SOFT, 500)
        _put(c, x1 - 18 - tw - c.width(s, 39, 700, "inter"), 489, s, 39, PALE, 700)


def chart_window(idea):
    """``(lo, hi)`` price range for the payoff chart: every strike, the spot and the
    breakevens in view, with room either side so the shape reads."""
    marks = [lg["strike"] for lg in idea["legs"]] + list(idea.get("breakevens") or [])
    if idea.get("spot") is not None:
        marks.append(idea["spot"])
    lo, hi = min(marks), max(marks)
    centre = idea["spot"] if idea.get("spot") is not None else (lo + hi) / 2
    half = max(centre - lo, hi - centre, (idea.get("em") or 0.0) * 1.5, centre * 0.01)
    half *= 1.35
    return max(0.0, centre - half), centre + half


def _chart(c, idea):
    """The payoff at expiration, green over the zero line and red under it."""
    x0, y0, w, h = MID[0], 284, MID[1] - MID[0], 166
    _glass(c, x0, y0, w, h)
    _put(c, x0 + 16, y0 + 13, "PAYOFF AT EXPIRATION", 15, LAB, ls=0.05)
    px0, px1, py0, py1 = x0 + 20, x0 + w - 20, y0 + 42, y0 + h - 32
    lo, hi = chart_window(idea)
    n = 240
    prices = [lo + (hi - lo) * i / n for i in range(n + 1)]
    vals = [T.payoff(idea["legs"], idea["entry_cash"], p) for p in prices]
    vmax, vmin = max(vals + [0.0]), min(vals + [0.0])
    span = (vmax - vmin) or 1.0
    vmax, vmin = vmax + span * 0.04, vmin - span * 0.04

    def X(p):
        return px0 + (px1 - px0) * (p - lo) / ((hi - lo) or 1.0)

    def Y(v):
        return py0 + (py1 - py0) * (vmax - v) / (vmax - vmin)

    zero = Y(0.0)
    # Runs of one sign, each closed at the price where the payoff crosses zero.
    runs, cur, sign = [], [], 0
    for i, (p, v) in enumerate(zip(prices, vals)):
        s = (v > 0) - (v < 0)
        if s and sign and s != sign:
            p0, v0 = prices[i - 1], vals[i - 1]
            pm = p0 + (p - p0) * (-v0) / ((v - v0) or 1.0)
            cur.append((X(pm), zero))
            runs.append((sign, cur))
            cur = [(X(pm), zero)]
        sign = s or sign
        cur.append((X(p), Y(v)))
    runs.append((sign, cur))
    for sign, pts in runs:
        if len(pts) > 1:
            shape = [([(pts[0][0], zero)] + pts + [(pts[-1][0], zero)], True)]
            c.fill(shape, UP if sign > 0 else DOWN, alpha=0.32)
    c.line([(px0, zero), (px1, zero)], 1.3, "#8fa3c2")
    for sign, pts in runs:
        if len(pts) > 1:
            tone = UP if sign > 0 else DOWN if sign < 0 else SOFT
            c.line(pts, 3.4, tone, glow=tone)

    spot = idea.get("spot")
    if spot is not None and lo <= spot <= hi:
        sx, y = X(spot), py0 - 6
        while y < py1 + 4:
            c.line([(sx, y), (sx, min(y + 6, py1 + 4))], 1.5, "#d6e2f5")
            y += 11
        label = f"Spot {T.strike_text(spot)}"
        tw = c.width(label, 14, 600, "inter")
        _put(c, min(max(sx - tw / 2, px0), px1 - tw), y0 + h - 24, label, 14, "#e6eefc")
    for b in idea.get("breakevens") or []:
        if lo <= b <= hi:
            c.fill(kit.circle(X(b), zero, 5), "#ffffff")
    # Only the zero line is labelled. The drawn window's own extremes are NOT the
    # trade's max profit or loss (a long put's floor sits far off the left edge),
    # and a corner label beside a MAX PROFIT tile looks like the card contradicting
    # itself. It sits on the end where the payoff is under the line.
    at = px0 + 2 if vals[0] < 0 else px1 - 24
    if vals[0] >= 0 and vals[-1] >= 0:
        _put(c, at, zero + 5, "$0", 14, SOFT)
    else:
        _put(c, at, zero - 20, "$0", 14, SOFT)


def layout(idea, now, footer="neuralstrike.co", label="TRADE IDEA", extras=None):
    """Draw the card and return the scene, so a test reads ``drawn``. ``label``
    is the header's centred word: a new scanner signal's push draws the same card
    under "SCANNER SIGNAL"."""
    extras = extras if isinstance(extras, dict) else {}
    c = kit.Scene((6, 11, 22), glow="#16304f", centre=(0.5, 0.2))
    _ground(c, extras.get("bars"))
    _header(c, now, label)
    _middle_head(c, idea)
    _chart(c, idea)
    _grade(c, idea)
    _left(c, idea, extras)
    _stats(c, idea)
    _put(c, 62, 564, "Per contract, at expiration, after commissions.", 15, "#b4c2d8", 500)
    if footer:
        _put(c, 836, 563, footer, 16, "#c9d6ea", align="right", w=300)
    return c


def _render(idea, now, footer, label="TRADE IDEA", extras=None):
    return layout(idea, now, footer, label, extras).png()


def render_trade_idea_png(idea, *, now=None, footer="neuralstrike.co", label="TRADE IDEA", extras=None):
    """PNG bytes for one normalized idea, or None. Never raises. A logo or price
    chart that will not draw is left out rather than costing the card."""
    now = now or _dt.datetime.now()
    for more in ((extras, None) if extras else (None,)):
        try:
            return _render(idea, now, footer, label, more)
        except Exception as exc:  # noqa: BLE001 -- best-effort on the hourly tick
            log.warning("trade idea card render failed: %s", exc, exc_info=True)
    return None
