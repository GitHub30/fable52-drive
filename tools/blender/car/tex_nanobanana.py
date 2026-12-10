#!/usr/bin/env python3
"""Car textures from Nano Banana 3 (Gemini image model, see tools/art/gen.py) + post-processing.

    GEMINI_IMAGE_KEY=... python3 tools/blender/car/tex_nanobanana.py [gen] [post] [--force]

  gen   : request raw images (-> $ART_RAW/car_*.png, default /tmp/art/raw); existing raws are kept
          unless --force.  The key is read from the environment ONLY (never stored in the repo).
  post  : turn the raws into the engine textures in web/assets/tex/ (1024x1024 WebP, sRGB):
            car_seat_fabric, car_dash_grain, car_carpet : seamless, flattened MODULATION maps
                                                          (bright, mean ~0.8; the material colour tints them)
            car_displays : unique atlas, top half = instrument cluster, bottom half = centre screen
With no argument both steps run.  If a raw is missing, `post` fails loudly (no silent procedural
fallback; tex_interior.py is the separate, purely procedural generator).
"""
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools", "art"))
import gen  # noqa: E402   (call(), RAW, TOPDOWN)
import textures as tx  # noqa: E402   (flatten, seamless_stochastic, resize, lowpass)

TEX = os.path.join(ROOT, "web", "assets", "tex")
RAW = gen.RAW
S = 1024

JOBS = {
    "car_raw_seat_fabric": dict(aspect="1:1", prompt=gen.TOPDOWN + (
        "close-up of charcoal grey woven automotive seat upholstery fabric (fine twill / melange weave of "
        "dark and mid grey yarns), about 12 cm x 12 cm of fabric filling the frame, crisp thread detail, "
        "no seams, no stitching, no folds, no wrinkles.")),
    "car_raw_dash_grain": dict(aspect="1:1", prompt=gen.TOPDOWN + (
        "close-up of a soft-touch automotive dashboard surface: dark grey plastic with a fine leather-like "
        "pebble grain embossing, about 8 cm x 8 cm filling the frame, matte, uniform, no seams, no "
        "stitching, no scratches, no logos.")),
    "car_raw_carpet": dict(aspect="1:1", prompt=gen.TOPDOWN + (
        "close-up of dark charcoal needle-felt automotive floor carpet, about 15 cm x 15 cm filling the "
        "frame, fine fibrous texture, uniform, clean, no seams, no stains, no objects.")),
    "car_raw_cluster": dict(aspect="16:9", prompt=(
        "Flat orthographic screen-capture style image of an original, unbranded digital car instrument "
        "cluster display, filling the whole image edge to edge with a near-black background: a round "
        "speedometer on the left (0 to 180 km/h, white ticks and numerals, thin red needle near 40), a round "
        "tachometer on the right (0 to 8 x1000 r/min, red zone from 6), a small centre panel showing a large "
        "green letter D, an odometer and the outside temperature, a small fuel bar. Clean modern blue accent "
        "arcs. No brand names, no logos, no car manufacturer marks, no photo of a car, no bezel, no "
        "reflections, no perspective - just the flat display graphics.")),
    "car_raw_screen": dict(aspect="16:9", prompt=(
        "Flat orthographic screen-capture style image of an original, unbranded car infotainment navigation "
        "screen, filling the whole image edge to edge: dark night-mode city map of a dense Japanese downtown "
        "grid (grey streets, one wide beige avenue, a bright blue route line with a white arrow for the car "
        "position, a red destination pin), a small turn instruction panel in the top-left showing an arrow "
        "and '300 m', a thin top status bar with the time 15:30, a slim column of simple icon buttons on the "
        "left edge. Place names in Japanese such as 梅田 and 大阪駅. No brand names, no logos, no bezel, no "
        "reflections, no perspective - just the flat UI graphics.")),
}


def generate(force=False):
    os.makedirs(RAW, exist_ok=True)
    for name, job in JOBS.items():
        out = os.path.join(RAW, name + ".png")
        if os.path.exists(out) and not force:
            print("keep", out)
            continue
        print("generating", name, "...", flush=True)
        img = gen.call(job["prompt"], aspect=job.get("aspect"))     # raises with the exact API error
        img.convert("RGB").save(out)
        print("wrote", out, img.size)


def load(name):
    p = os.path.join(RAW, name + ".png")
    if not os.path.exists(p):
        raise SystemExit("missing raw %s - run the `gen` step (needs GEMINI_IMAGE_KEY)" % p)
    return np.asarray(Image.open(p).convert("RGB")).astype(np.float64)


def centre_square(a, frac=0.92):
    h, w = a.shape[:2]
    s = int(min(h, w) * frac)
    y0, x0 = (h - s) // 2, (w - s) // 2
    return a[y0:y0 + s, x0:x0 + s]


def modulation(name, raw, mean=0.80, contrast=1.0, sigma=40, tint=None):
    """seamless grey modulation map with the given mean (0..1) from a raw photo texture"""
    a = tx.resize(centre_square(raw))
    a = tx.flatten(a, sigma)                       # remove lighting drift
    a = tx.seamless_stochastic(a, 0.3)
    g = tx.lum(a) / 255.0
    g = (g - g.mean()) / (g.std() + 1e-6)
    g = mean + 0.09 * contrast * g
    rgb = np.stack([g, g, g], -1)
    if tint is not None:                           # keep a whisper of the yarn colour variation
        c = a / 255.0
        c = c / (c.mean((0, 1), keepdims=True) + 1e-6)
        rgb = rgb * (1 + tint * (c - 1))
    save(name, rgb)


def save(name, rgb):
    p = os.path.join(TEX, name + ".webp")
    Image.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB").save(p, "WEBP", quality=82, method=6)
    print("wrote", p, os.path.getsize(p), "bytes")


def fit(raw, w, h):
    """cover-fit a raw UI image into w x h (centre crop)"""
    im = Image.fromarray(raw.astype(np.uint8))
    s = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * s + 0.5), int(im.height * s + 0.5)), Image.LANCZOS)
    x0, y0 = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x0, y0, x0 + w, y0 + h))


def post():
    modulation("car_seat_fabric", load("car_raw_seat_fabric"), mean=0.80, contrast=1.3, tint=0.25)
    modulation("car_dash_grain", load("car_raw_dash_grain"), mean=0.82, contrast=1.0)
    modulation("car_carpet", load("car_raw_carpet"), mean=0.78, contrast=1.2)
    atlas = Image.new("RGB", (S, S), (6, 7, 9))
    atlas.paste(fit(load("car_raw_cluster"), S, S // 2), (0, 0))
    atlas.paste(fit(load("car_raw_screen"), S, S // 2), (0, S // 2))
    p = os.path.join(TEX, "car_displays.webp")
    atlas.save(p, "WEBP", quality=86, method=6)
    print("wrote", p, os.path.getsize(p), "bytes")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    steps = args or ["gen", "post"]
    if "gen" in steps:
        generate("--force" in sys.argv)
    if "post" in steps:
        post()
