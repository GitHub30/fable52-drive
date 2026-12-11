"""Compose the skin atlases (host python: numpy + cv2).
  chr_skin_face : magnified MakeHuman head island (colour matched) + projected portrait + mouth/socket/eye/teeth/tongue boxes
  chr_skin_body : hands + neck/upper chest patch of the MakeHuman skin (same colour transform)
usage: python 03_compose.py WORK USERDATA OUTDIR"""
import sys, os, json, numpy as np, cv2
WORK, U, OUT = sys.argv[1:4]
lay = json.load(open(os.path.join(WORK, "atlas_layout.json"))); BOX = lay["box"]; SRC = lay["src"]
# extra boxes for separate head parts (Blender UV space, v up); consumed by 04_assemble.py
BOX.update({"eye": (0.79, 0.44, 0.995, 0.645), "teeth": (0.79, 0.225, 0.995, 0.43), "tongue": (0.79, 0.01, 0.995, 0.215)})
json.dump({"box": BOX, "src": SRC}, open(os.path.join(WORK, "atlas_layout2.json"), "w"), indent=1)
N = 2048
skin = cv2.imread(os.path.join(U, "skins/young_asian_female/young_lightskinned_female_diffuse3.png")).astype(np.float32)
SH, SW = skin.shape[:2]
prgb = cv2.imread(os.path.join(WORK, "proj_rgb.png")).astype(np.float32)
pm = cv2.imread(os.path.join(WORK, "proj_mask.png"), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255.0
# ONE skin tone for face, neck, hands and arms: the de-lit portrait was normalised to it by 03_warp_photo.py
tone_p = os.path.join(WORK, "skin_tone.json")
TARGET = (np.array(json.load(open(tone_p))["srgb"][::-1], np.float32) if os.path.exists(tone_p)
          else np.median(prgb[pm > 0.97], 0))     # (BGR)
print("target skin tone BGR", TARGET, "portrait median", np.median(prgb[pm > 0.97], 0))
# MakeHuman's skin has strong low-frequency colour differences between islands (tanned/stubbled head, pale torso).
# Flatten them: keep the fine detail (pores, creases, nails) but force the large-scale tone to the portrait's.
bgc = skin[4, 4].copy()
content = (np.abs(skin - bgc).sum(2) > 6).astype(np.float32)
def flatten(img, sigma, strength):
    low = cv2.GaussianBlur(img * content[..., None], (0, 0), sigma); w = cv2.GaussianBlur(content, (0, 0), sigma)[..., None]
    low = low / np.maximum(w, 1e-3)
    flat = TARGET * (img + 4) / (low + 4)
    out = img * (1 - strength) + flat * strength
    return np.where(content[..., None] > 0, out, TARGET)
skin_head = np.clip(flatten(skin, 28, 1.0), 0, 255).astype(np.float32)
skin_body = np.clip(flatten(skin, 60, 1.0), 0, 255).astype(np.float32)   # same tone as the head
skin_raw = skin

def box_px(b):
    return int(round(b[0] * N)), int(round((1 - b[3]) * N)), int(round(b[2] * N)), int(round((1 - b[1]) * N))  # x0,y0,x1,y1 (image)

def sample_affine(dst, b, s, img, pad=6):
    """fill box b of dst from src-uv rect s of img (uv v-up)"""
    x0, y0, x1, y1 = box_px(b)
    xs = np.arange(x0 - pad, x1 + pad); ys = np.arange(y0 - pad, y1 + pad)
    u = s[0] + (xs + 0.5 - x0) / (x1 - x0) * (s[2] - s[0]); v = s[3] - (ys + 0.5 - y0) / (y1 - y0) * (s[3] - s[1])
    h, w = img.shape[:2]
    mx = np.tile((u * w - 0.5).astype(np.float32), (len(ys), 1)); my = np.tile(((1 - v) * h - 0.5).astype(np.float32)[:, None], (1, len(xs)))
    patch = cv2.remap(img, mx, my, cv2.INTER_AREA if (s[2]-s[0])*w > (x1-x0) else cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    Y0, X0 = max(ys[0], 0), max(xs[0], 0)
    dst[Y0:ys[-1] + 1, X0:xs[-1] + 1] = patch[Y0 - ys[0]:, X0 - xs[0]:][:dst.shape[0] - Y0, :dst.shape[1] - X0]

# ---------------- face atlas
skin = skin_head
face = np.zeros((N, N, 3), np.float32); face[:] = TARGET
# head island with inverse radial magnification
b = BOX["head"]; s = SRC["head"][0]; cu, cv_ = SRC["head_center"]; a = SRC["head_mag"]
x0, y0, x1, y1 = box_px(b)
gx, gy = np.meshgrid(np.arange(0, N) + 0.5, np.arange(0, N) + 0.5)
u = (gx - x0) / (x1 - x0); v = (y1 - gy) / (y1 - y0)
du, dv = u - cu, v - cv_
r = np.sqrt(du * du + dv * dv) + 1e-12
with np.errstate(divide='ignore', invalid='ignore'):
    Ru = np.where(du > 0, (1 - cu) / du, np.where(du < 0, -cu / du, 1e9)); Rv = np.where(dv > 0, (1 - cv_) / dv, np.where(dv < 0, -cv_ / dv, 1e9))
R = np.minimum(Ru, Rv) * r
g = np.clip(r / R, 0, 1.2)
t = g / (a - (a - 1) * g)
uu = cu + du / r * R * t; vv = cv_ + dv / r * R * t
su = s[0] + uu * (s[2] - s[0]); sv = s[1] + vv * (s[3] - s[1])
head = cv2.remap(skin, (su * SW - 0.5).astype(np.float32), ((1 - sv) * SH - 0.5).astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
inbox = (gx >= x0 - 6) & (gx < x1 + 6)
face[inbox] = head[inbox]
sample_affine(face, BOX["mouth"], SRC["mouth"][0], skin_raw)
sample_affine(face, BOX["socket"], SRC["socket"][0], skin_raw)
# MakeHuman's inner mouth / socket lining is a very saturated red: tone it to a dark natural flesh colour
for k in ("mouth", "socket"):
    bx0, by0, bx1, by1 = box_px(BOX[k]); reg = face[max(by0 - 6, 0):by1 + 6, bx0 - 6:bx1 + 6]
    red = np.clip((reg[..., 2] - reg[..., 1] * 1.6) / 60.0, 0, 1)[..., None]
    reg[:] = reg * (1 - red) + (reg * np.array([0.55, 0.5, 0.62], np.float32)) * red

# MakeHuman's head texture has fairly strong forehead creases / pores: soften them (only where the portrait
# does not cover the face) so the forehead reads as young, smooth skin
SOFT = float(os.environ.get("HEAD_SOFTEN", "0.65"))
x0h, y0h, x1h, y1h = box_px(BOX["head"])
reg = face[y0h:y1h, x0h:x1h]
reg[:] = reg * (1 - SOFT) + cv2.GaussianBlur(reg, (0, 0), 3.0) * SOFT
m = pm[..., None]
face = face * (1 - m) + prgb * m

# eyes / teeth / tongue boxes
eye = cv2.imread(os.path.join(U, "eyes/materials/brown_eye.png"), cv2.IMREAD_UNCHANGED).astype(np.float32)[..., :3]
# darker, less red iris (dark-brown Japanese eyes) while keeping the sclera: darken where saturation is high
hsv = cv2.cvtColor(eye.astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.float32)
sat = np.clip((hsv[..., 1] - 60) / 80, 0, 1)[..., None]
dark = eye * np.array([0.30, 0.29, 0.27], np.float32)
eye = eye * (1 - sat) + dark * sat
eye = eye * np.array([1.0, 0.985, 0.97], np.float32)      # slightly less pink sclera
sample_affine(face, BOX["eye"], (0, 0, 1, 1), eye, pad=0)
teeth = cv2.imread(os.path.join(U, "teeth/teeth_base/teeth.png"), cv2.IMREAD_UNCHANGED).astype(np.float32)
ta = teeth[..., 3:] / 255.0; teeth = teeth[..., :3] * ta + np.array([90, 90, 150], np.float32) * (1 - ta)
sample_affine(face, BOX["teeth"], (0, 0, 1, 1), teeth, pad=0)
tongue = cv2.imread(os.path.join(U, "tongue/tongue01/tongue01_diffuse.png")).astype(np.float32)
sample_affine(face, BOX["tongue"], (0, 0, 1, 1), tongue, pad=0)
cv2.imwrite(os.path.join(OUT, "chr_skin_face.png"), cv2.resize(np.clip(face, 0, 255).astype(np.uint8), (1024, 1024), interpolation=cv2.INTER_AREA))

# ---------------- body atlas
body = np.zeros((N, N, 3), np.float32); body[:] = TARGET
for k in ("hand_L", "hand_R", "torso"):
    sample_affine(body, BOX[k], SRC[k][0], skin_body)
cv2.imwrite(os.path.join(OUT, "chr_skin_body.png"), cv2.resize(np.clip(body, 0, 255).astype(np.uint8), (1024, 1024), interpolation=cv2.INTER_AREA))
print("composed")
