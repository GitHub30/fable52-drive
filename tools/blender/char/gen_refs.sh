#!/bin/bash
# Nano Banana 3 (gemini-nano-banana-3) source images for Akari, written to tools/art/ref/ (committed, so the pipeline
# itself does not need the API). Needs GEMINI_IMAGE_KEY in the environment (never stored in the repo).
#   akari_face_clean.jpg : hair-free, evenly lit front portrait derived from akari_face.png (face/skin texture source)
#   chr_src_hair.jpg / chr_src_knit.jpg / chr_src_denim.jpg : texture sources for chr_hair / chr_knit / chr_denim
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; REF="$HERE/../../art/ref"; PY=${CHAR_PY:-/tmp/char/venv/bin/python}
T=$(mktemp -d); G="$HERE/gemini_img.py"
$PY -I "$G" "$T/face.png" "Edit this photo of an original fictional Japanese woman in her early 20s: keep exactly the same face, identity, expression, head position, scale, framing and camera. Change only the hair: all hair pulled tightly straight back into a ponytail tied behind the head, NO bangs, no loose strands in front of the face, forehead, temples and both ears fully visible and uncovered. Soft, even, shadowless frontal studio lighting, neutral grey background, natural healthy skin texture, minimal makeup. Photorealistic, passport-style front portrait, same crew-neck cream knit sweater." "$REF/akari_face.png"
$PY -I "$G" "$T/hair.png" "Flat, top-down macro texture photo of straight, smooth, dark brown East Asian hair laid perfectly parallel, all strands running exactly vertically from top to bottom of the frame, filling the entire square image edge to edge, no scalp, no background visible, even soft lighting with a subtle natural sheen, natural dark chocolate brown color with a few slightly lighter strands, no curls, no gaps. Seamless texture, orthographic, square."
$PY -I "$G" "$T/knit.png" "Seamless tileable texture, flat orthographic close-up photo of a fine-gauge cream / off-white (ecru) cotton-cashmere stockinette knit sweater fabric, small regular V-shaped knit stitches in straight vertical columns, about 24 stitch columns across the image, perfectly even soft diffuse lighting, no folds, no shadows, no seams, fills the entire square frame."
$PY -I "$G" "$T/denim.png" "Seamless tileable texture, flat orthographic close-up photo of medium-wash indigo blue denim jeans fabric with a visible diagonal 3/1 twill weave and subtle natural fading, perfectly even soft diffuse lighting, no folds, no seams, no stitching, no pockets, fills the entire square frame."
$PY -I -c 'import sys; from PIL import Image
t, r = sys.argv[1:3]
Image.open(t + "/face.png").convert("RGB").resize((1024, 1024)).save(r + "/akari_face_clean.jpg", quality=92)
for n in ("hair", "knit", "denim"): Image.open(t + "/%s.png" % n).convert("RGB").resize((1024, 1024)).save(r + "/chr_src_%s.jpg" % n, quality=92)' "$T" "$REF"
rm -rf "$T"
