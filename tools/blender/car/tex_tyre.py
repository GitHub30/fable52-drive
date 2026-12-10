#!/usr/bin/env python3
"""Generate web/assets/tex/car_tyre.webp (plain python3 + numpy + Pillow, NOT Blender).

Layout (image coordinates, v = 0 at the top):
  TOP HALF    v 0..0.5 : tread, u = circumference (tiles), v = across the tread, linear in the
                         lateral position x in [-TW, +TW]  (the groove positions below MUST match
                         build_wheel.py: GROOVES / GW / TW).
  BOTTOM HALF v 0.5..1 : sidewall, u = circumference (tiles), v 0.5 = shoulder, v 1 = bead.
A 4 px guard band on each side of every half is left for filtering (build_wheel maps to
v 0.004..0.496 and 0.504..0.996).

The texture is a bright MODULATION map (rubber ~ 0.75), it gets multiplied with the near-black
`tyre` material colour in the engine.
"""
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "web", "assets", "tex", "car_tyre.webp"))

S = 1024
HALF = S // 2
GUARD = 4
TW = 0.084                                  # half tread width mapped onto the top half (m)
GROOVES = (-0.053, -0.020, 0.020, 0.053)    # circumferential groove centres (m)
GW = 0.0045                                 # groove half width (m)
NB = 12                                     # tread blocks per texture repeat

rng = np.random.default_rng(7)


def tile_noise(h, w, beta=1.6, seed=0):
    """periodic fractal noise, zero mean / unit std"""
    r = np.random.default_rng(seed)
    f = np.fft.fft2(r.standard_normal((h, w)))
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    k = np.sqrt(fx * fx + fy * fy)
    k[0, 0] = 1.0
    f = f / k ** beta
    f[0, 0] = 0
    n = np.real(np.fft.ifft2(f))
    return (n - n.mean()) / n.std()


def sstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def band(x, c, hw, soft):
    """1 inside |x-c| < hw, soft falloff"""
    return 1.0 - sstep(hw - soft, hw + soft, np.abs(x - c))


def per(u, n, phase=0.0):
    """distance (in u units) to the nearest of n evenly spaced lines; periodic in u"""
    t = (u * n - phase) % 1.0
    return np.minimum(t, 1.0 - t) / n


u = (np.arange(S) + 0.5) / S
U = np.broadcast_to(u[None, :], (HALF, S))

# ------------------------------------------------------------------ tread (top half)
row = np.arange(HALF) + 0.5
xf = np.clip((row - GUARD) / (HALF - 2 * GUARD), 0.0, 1.0)
X = np.broadcast_to(((xf - 0.5) * 2 * TW)[:, None], (HALF, S))      # metres across the tread
PXM = (2 * TW) / (HALF - 2 * GUARD)                                  # metres per pixel (v)
UM = 1.0 / S                                                         # u units per pixel

tread = np.full((HALF, S), 0.76)
tread += 0.035 * tile_noise(HALF, S, 1.2, 1) + 0.02 * tile_noise(HALF, S, 0.4, 2)
cut = np.zeros((HALF, S))        # 1 = void (groove / slot / sipe)

# circumferential grooves (also real geometry)
for g in GROOVES:
    cut = np.maximum(cut, band(X, g, GW, PXM * 1.2))

aX = np.abs(X)
# shoulder blocks: straight lateral slots (symmetric in u so both sidewalls can continue them)
sh = sstep(GROOVES[3] + GW - PXM, GROOVES[3] + GW + PXM, aX)
d = per(U, NB, 0.5)
cut = np.maximum(cut, sh * (1.0 - sstep(3.2 * UM, 5.0 * UM, d)))
# thin sipe in the middle of every shoulder block (stops short of the groove)
d = per(U, NB, 0.0)
cut = np.maximum(cut, 0.8 * sstep(0.060, 0.063, aX) * (1.0 - sstep(0.8 * UM, 1.8 * UM, d)))

# intermediate ribs: angled slots (directional V) + one fine sipe between them
lo, hi = GROOVES[2] + GW, GROOVES[3] - GW
mid = sstep(lo - PXM, lo + PXM, aX) * (1.0 - sstep(hi - PXM, hi + PXM, aX))
skew = (aX - lo) / (hi - lo) * (0.55 / NB)
d = per(U + skew, NB, 0.25)
# slot opens to the outer groove only
reach = sstep(0.30, 0.38, (aX - lo) / (hi - lo))
cut = np.maximum(cut, mid * reach * (1.0 - sstep(2.6 * UM, 4.2 * UM, d)))
d = per(U + skew, NB, 0.75)
cut = np.maximum(cut, 0.8 * mid * (1.0 - sstep(0.7 * UM, 1.7 * UM, d)))

# centre rib: short notches alternating from both edges + fine sipes
ce = GROOVES[2] - GW
cen = 1.0 - sstep(ce - PXM, ce + PXM, aX)
side = np.where(X > 0, 0.0, 0.5)
d = per(U + 0.25 * X / ce / NB, NB, side)
notch = sstep(0.45 * ce, 0.55 * ce, aX)
cut = np.maximum(cut, cen * notch * (1.0 - sstep(2.0 * UM, 3.4 * UM, d)))
d = per(U + 0.25 * X / ce / NB, NB, side + 0.5)
cut = np.maximum(cut, 0.7 * cen * (1.0 - sstep(0.6 * UM, 1.6 * UM, d)))

cut = np.clip(cut, 0, 1)
# block-edge wear: slightly lighter rim around the voids, darker voids
ci = Image.fromarray((cut * 255).astype(np.uint8))
blur = np.asarray(ci.filter(ImageFilter.GaussianBlur(3.0)), dtype=np.float64) / 255.0
tread += 0.07 * np.clip(blur * 2.0, 0, 1) * (1 - cut)
tread = tread * (1 - cut) + 0.20 * cut
# guard rows fade toward the neutral rubber tone
tread[:GUARD] = tread[GUARD]
tread[-GUARD:] = tread[-GUARD - 1]

# ------------------------------------------------------------------ sidewall (bottom half)
srow = np.clip((row - GUARD) / (HALF - 2 * GUARD), 0.0, 1.0)        # 0 shoulder .. 1 bead
SV = np.broadcast_to(srow[:, None], (HALF, S))
side = np.full((HALF, S), 0.70)
side += 0.03 * tile_noise(HALF, S, 1.3, 3) + 0.015 * tile_noise(HALF, S, 0.3, 4)

# shoulder slots continue over the shoulder and fade out
d = per(U, NB, 0.5)
slot = (1.0 - sstep(3.2 * UM, 5.0 * UM, d)) * (1.0 - sstep(0.07, 0.13, SV))
side = side * (1 - slot) + 0.22 * slot
# small "wear indicator" triangles under every 3rd slot
d = per(U, NB // 3, 0.5)
tri = (np.abs(SV - 0.16) < 0.018) & (d < (SV - 0.142) / 0.036 * 9 * UM)
side[tri] += 0.14

# fine concentric ridges below the shoulder
rid = sstep(0.19, 0.21, SV) * (1.0 - sstep(0.29, 0.31, SV))
side += rid * 0.075 * np.sin(SV * (HALF - 2 * GUARD) * 2 * np.pi / 5.0)
# two raised rings framing the lettering band
for c in (0.335, 0.745):
    side += 0.16 * band(SV, c, 0.006, 0.004)
# radial serration band near the rim protector
ser = sstep(0.775, 0.79, SV) * (1.0 - sstep(0.865, 0.88, SV))
side += ser * 0.085 * np.sign(np.sin(U * 2 * np.pi * 128))
# rim protector rib (lighter crest, darker below)
side += 0.10 * band(SV, 0.905, 0.012, 0.012) - 0.10 * sstep(0.94, 0.99, SV)


def text_mask(items, stretch=1.27):
    """draw embossed generic markings in the lettering band.  items: (text, u0, u1, v_centre,
    height_fraction)."""
    m = Image.new("L", (S, HALF), 0)
    for text, u0, u1, vc, hf in items:
        hp = int(hf * HALF)                       # final glyph height in px (rows)
        fs = max(8, int(hp / stretch * 1.3))
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", fs)
        except Exception:
            font = ImageFont.load_default(fs)
        tmp = Image.new("L", (4 * S, 3 * fs), 0)
        dr = ImageDraw.Draw(tmp)
        dr.text((8, fs // 2), text, fill=255, font=font)
        bb = tmp.getbbox()
        tmp = tmp.crop(bb)
        tw = int((u1 - u0) * S)
        th = hp
        # keep the natural aspect when the slot is wider than needed
        nat = int(tmp.size[0] * (th / tmp.size[1]) / stretch)
        tw2 = min(tw, nat)
        tmp = tmp.resize((tw2, th), Image.LANCZOS)
        x0 = int(u0 * S) + (tw - tw2) // 2
        y0 = int(GUARD + vc * (HALF - 2 * GUARD) - th / 2)
        m.paste(tmp, (x0, y0), tmp)
    return m


marks = [
    ("195/55 R16 87V", 0.035, 0.52, 0.545, 0.20),
    ("RADIAL", 0.60, 0.80, 0.475, 0.105),
    ("TUBELESS", 0.60, 0.80, 0.625, 0.085),
    ("▲", 0.84, 0.88, 0.545, 0.10),
    ("M+S", 0.895, 0.975, 0.545, 0.10),
]
tm = text_mask(marks)
t = np.asarray(tm, dtype=np.float64) / 255.0
sh_ = np.asarray(tm.filter(ImageFilter.GaussianBlur(2.2)), dtype=np.float64) / 255.0
sh_ = np.roll(sh_, (3, 2), axis=(0, 1))
side -= 0.16 * np.clip(sh_ - t, 0, 1)             # soft drop shadow -> embossed look
side += 0.20 * t
side[:GUARD] = side[GUARD]
side[-GUARD:] = side[-GUARD - 1]

img = np.concatenate([tread, side], axis=0)
img = np.clip(img, 0.0, 1.0)
rgb = np.stack([img * 0.985, img * 0.99, img], axis=-1)           # very slightly cool
os.makedirs(os.path.dirname(OUT), exist_ok=True)
Image.fromarray((rgb * 255 + 0.5).astype(np.uint8), "RGB").save(OUT, "WEBP", quality=82, method=6)
print("wrote", OUT, os.path.getsize(OUT), "bytes")
