"""Warp the reference portrait into the fit-render's pixel space (TPS on MediaPipe landmarks) so that it can be
camera-projected onto the fitted head.  usage: python 03_warp_photo.py photo.png photo.npy render.npy out.png"""
import sys, os, json, numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tps import TPS, similarity
photo = cv2.imread(sys.argv[1]); lp = np.load(sys.argv[2])[:, :2]; lr = np.load(sys.argv[3])[:, :2]
R = 1024; OUT = 2048
use = np.arange(468)
sim = similarity(lr[use], lp[use])            # render px -> photo px (far field)
ring = np.array([[x, y] for x in np.linspace(-200, R + 200, 9) for y in np.linspace(-200, R + 200, 9)
                 if not (150 < x < R - 150 and 250 < y < R - 150)], np.float64)
src = np.vstack([lr[use], ring]); dst = np.vstack([lp[use], sim(ring)])
t = TPS(src, dst, smooth=0.0005)
gy, gx = np.mgrid[0:OUT, 0:OUT].astype(np.float64) * (R / OUT)
m = t(np.stack([gx.ravel(), gy.ravel()], 1)).astype(np.float32)
sc = photo.shape[1] / 1024.0
warped = cv2.remap(photo, m[:, 0].reshape(OUT, OUT) * sc, m[:, 1].reshape(OUT, OUT) * sc, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
# PHOTO_HAS_BANGS=1: for a portrait with bangs (tools/art/ref/akari_face.png). The default reference
# (akari_face_clean.jpg, Nano Banana 3) has the forehead free, so the whole face oval is used.
BANGS = os.environ.get("PHOTO_HAS_BANGS", "0") == "1"
# bangs touch her left brow in the reference: rebuild the brow band of the image-right half from the mirrored
# image-left half (render space is symmetric about the head's midline), feathered across the midline / eye line
if BANGS and os.environ.get("MIRROR_BROWS", "1") == "1":
    k = OUT / R
    mid = lr[[168, 6, 197, 195, 5], 0].mean() * k
    eye_top = lr[[159, 386], 1].min() * k
    gy2, gx2 = np.mgrid[0:OUT, 0:OUT].astype(np.float32)
    mir = cv2.remap(warped, (2 * mid - gx2).astype(np.float32), gy2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    wx = np.clip((gx2 - mid - 20 * k) / (25 * k), 0, 1)
    wy = np.clip((eye_top - 6 * k - gy2) / (10 * k), 0, 1)
    w = (wx * wy)[..., None]
    warped = (warped * (1 - w) + mir * w).astype(warped.dtype)
# region mask: face oval (MediaPipe FACE_OVAL ring), slightly inset at the sides, extended up the forehead
OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
        172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
poly = lr[OVAL].copy(); c = poly.mean(0)
v = poly - c
up = np.clip(-(v[:, 1]) / (np.abs(v[:, 1]).max()), 0, 1)
poly = c + v * (float(os.environ.get("OVAL_SCALE", "0.95")) + 0.10 * up[:, None] ** 2)
mask = np.zeros((OUT, OUT), np.uint8)
cv2.fillPoly(mask, [np.round(poly * OUT / R).astype(np.int32)], 255)
mask = cv2.GaussianBlur(cv2.erode(mask, np.ones((25, 25), np.uint8)), (0, 0), 14)
# the reference has bangs over the forehead: keep the photo only from just above the brows downward (forehead and
# temples come from the colour-matched MakeHuman skin; the hair cards cover that zone anyway)
BROWS = [70, 63, 105, 66, 107, 336, 296, 334, 293, 300]
top = lr[BROWS, 1].min() - float(os.environ.get("BROW_MARGIN", "6"))
yy = (np.arange(OUT, dtype=np.float32)[:, None] + 0.5) * R / OUT
ramp = np.clip((yy - top) / 14.0, 0, 1)
ramp = ramp * ramp * (3 - 2 * ramp)
# temples (above eye level) outside the brow ends: side hair in the reference
xx = (np.arange(OUT, dtype=np.float32)[None, :] + 0.5) * R / OUT
xl, xr = lr[[70, 300], 0].min() + 4, lr[[70, 300], 0].max() - 4
eye_y = lr[[33, 263], 1].mean()
side = np.clip(np.minimum(xx - xl, xr - xx) / 12.0 + 1, 0, 1) if xl < xr else 1.0
upper = np.clip((eye_y - yy) / 20.0, 0, 1)
ramp = ramp * (1 - upper * (1 - side))
if BANGS:
    mask = (mask.astype(np.float32) * ramp).astype(np.uint8)

# ---- de-lighting: the photo is an albedo source, but it carries the studio lighting (darker, warmer face sides
# and jaw, shadows under nose / chin, a white-balance cast). Divide the low-frequency colour of the SKIN by itself
# and multiply by one target skin tone shared with the body atlas (written to skin_tone.json for 03_compose.py):
# pores, freckles, lid creases and the features (eyes, brows, lips, nostrils, excluded from the estimate and so
# measured against the surrounding skin) are kept, baked shading and colour shifts are removed.
def poly_mask(idx, dil):
    m_ = np.zeros((OUT, OUT), np.uint8)
    cv2.fillPoly(m_, [np.round(lr[idx] * OUT / R).astype(np.int32)], 255)
    return cv2.dilate(m_, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dil + 1, 2 * dil + 1)))
k2 = OUT // R
FEAT = [([33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246], 7),
        ([263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466], 7),
        ([70, 63, 105, 66, 107, 55, 65, 52, 53, 46], 12), ([300, 293, 334, 296, 336, 285, 295, 282, 283, 276], 12),
        ([61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185], 10),
        ([129, 64, 98, 97, 2, 326, 327, 294, 358, 279, 49], 8)]
feat = np.zeros((OUT, OUT), np.uint8)
for idx, dil in FEAT: feat = np.maximum(feat, poly_mask(idx, dil * k2))
oval = np.zeros((OUT, OUT), np.uint8)
cv2.fillPoly(oval, [np.round(lr[OVAL] * OUT / R).astype(np.int32)], 255)
skinw = ((oval > 0) & (feat == 0)).astype(np.float32)
lin = (warped.astype(np.float32) / 255.0) ** 2.2
SIG = float(os.environ.get("DELIGHT_SIGMA", "18")) * k2           # render px (1024 space) -> about 1 cm on the face
low = cv2.GaussianBlur(lin * skinw[..., None], (0, 0), SIG) / np.maximum(cv2.GaussianBlur(skinw, (0, 0), SIG), 1e-4)[..., None]
tone_s = os.environ.get("SKIN_TONE", "")                          # sRGB 'r,g,b' (0..255); default: photo skin median
if tone_s:
    TONE = (np.array([float(x) for x in tone_s.split(",")][::-1], np.float32) / 255.0) ** 2.2   # -> BGR linear
else:
    TONE = np.median(lin[skinw > 0.5], 0)
    lum = TONE @ np.array([0.0722, 0.7152, 0.2126], np.float32)
    TONE = lum + (TONE - lum) * float(os.environ.get("SKIN_SAT", "0.85"))         # photo casts read too saturated
gain = np.clip(TONE[None, None] / np.maximum(low, 1e-4), 0.45, 2.2)
STR = float(os.environ.get("DELIGHT", "1.0"))
lin = lin * (1 + (gain - 1) * STR)
warped = np.clip(lin ** (1 / 2.2) * 255.0 + 0.5, 0, 255).astype(np.uint8)
tone_srgb = (TONE ** (1 / 2.2) * 255.0)[::-1]
json.dump({"srgb": [round(float(x), 1) for x in tone_srgb]}, open(os.path.join(os.path.dirname(sys.argv[4]), "skin_tone.json"), "w"))
print("skin tone sRGB", tone_srgb.round(1))
cv2.imwrite(sys.argv[4], np.dstack([warped, mask]))
cv2.imwrite(sys.argv[4].replace(".png", "_prev.jpg"), cv2.resize((warped * (mask[..., None] / 255.0)).astype(np.uint8), (512, 512)))
print("warped", sys.argv[4])
