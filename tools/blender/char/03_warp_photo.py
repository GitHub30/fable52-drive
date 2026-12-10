"""Warp the reference portrait into the fit-render's pixel space (TPS on MediaPipe landmarks) so that it can be
camera-projected onto the fitted head.  usage: python 03_warp_photo.py photo.png photo.npy render.npy out.png"""
import sys, os, numpy as np, cv2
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
# region mask: face oval (MediaPipe FACE_OVAL ring), slightly inset at the sides, extended up the forehead
OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
        172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
poly = lr[OVAL].copy(); c = poly.mean(0)
v = poly - c
up = np.clip(-(v[:, 1]) / (np.abs(v[:, 1]).max()), 0, 1)
poly = c + v * (0.97 + 0.10 * up[:, None] ** 2)
mask = np.zeros((OUT, OUT), np.uint8)
cv2.fillPoly(mask, [np.round(poly * OUT / R).astype(np.int32)], 255)
mask = cv2.GaussianBlur(cv2.erode(mask, np.ones((25, 25), np.uint8)), (0, 0), 14)
cv2.imwrite(sys.argv[4], np.dstack([warped, mask]))
cv2.imwrite(sys.argv[4].replace(".png", "_prev.jpg"), cv2.resize((warped * (mask[..., None] / 255.0)).astype(np.uint8), (512, 512)))
print("warped", sys.argv[4])
