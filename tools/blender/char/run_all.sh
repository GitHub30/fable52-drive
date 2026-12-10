#!/bin/bash
# Full Akari character pipeline. Stages can be selected: run_all.sh 1 2 3 ...
#   1 base human (MPFB)          2 landmark fit of the head to the reference portrait
#   3 portrait warp/bake/compose 4 skin materials       5 clothes
#   6 textures + hair            7 seated driving pose   8 UMSH export      9 round-trip check + previews
# Environment (all optional):
#   BLENDER     Blender 4.2 executable                     (default: blender on PATH, else /opt/blender/blender)
#   CHAR_PY     host python with mediapipe/opencv/numpy    (default: /tmp/char/venv/bin/python)
#   FACE_MODEL  MediaPipe face_landmarker.task             (default: /tmp/char/mp/face_landmarker.task)
#   CHAR_PHOTO  reference portrait   (default: tools/art/ref/akari_face_clean.jpg, Nano Banana 3, see gen_refs.sh)
#   CHAR_WORK / CHAR_TEX / CHAR_PREV  scratch dirs         (default: /tmp/char/{work,tex,prev})
#   CHAR_OUT    output dir for akari.umsh/json             (default: web/assets/models)
#   CHAR_TEXOUT output dir for chr_*.webp                  (default: web/assets/tex)
#   MPFB_DATA   MPFB user data dir with the CC0 MakeHuman system assets
# Setup (once): MPFB 2.0.x from extensions.blender.org installed into the user_default repository, the
# makehuman_system_assets_cc0.zip pack unpacked into MPFB_DATA, and a venv with mediapipe + opencv-python-headless.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../../.." && pwd)"
export CHAR_WORK=${CHAR_WORK:-/tmp/char/work} CHAR_TEX=${CHAR_TEX:-/tmp/char/tex} CHAR_PREV=${CHAR_PREV:-/tmp/char/prev}
export CHAR_OUT=${CHAR_OUT:-$REPO/web/assets/models} CHAR_TEXOUT=${CHAR_TEXOUT:-$REPO/web/assets/tex}
if [ -z "$BLENDER" ]; then BLENDER=$(command -v blender || echo /opt/blender/blender); fi; export BLENDER
export CHAR_PY=${CHAR_PY:-/tmp/char/venv/bin/python}; PY=$CHAR_PY
export MPFB_DATA=${MPFB_DATA:-$HOME/.config/blender/4.2/extensions/.user/user_default/mpfb/data}; U=$MPFB_DATA
PHOTO=${CHAR_PHOTO:-$REPO/tools/art/ref/akari_face_clean.jpg}
mkdir -p "$CHAR_WORK" "$CHAR_TEX" "$CHAR_PREV"
run() { "$BLENDER" -b -P "$HERE/$1" -- "${@:2}" 2>&1 | grep -vE "^\[(INFO|DEBUG|WARN)|^OBJ import|^Info:|^WARNING: Could not register|^Blender|^Read|^Fra:|^Saved:| Time:" || true; }
STAGES="${@:-1 2 3 4 5 6 7 8 9}"
for s in $STAGES; do case $s in
 1) run 01_base.py ;;
 2) "$HERE/02_fit.sh" "$PHOTO" 3 ;;
 3) $PY "$HERE/03_warp_photo.py" "$PHOTO" "$CHAR_WORK/photo.npy" "$CHAR_WORK/fit_3.npy" "$CHAR_WORK/photo_warped.png"
    run 03_face_bake.py
    $PY -I "$HERE/03_compose.py" "$CHAR_WORK" "$U" "$CHAR_TEX" 2>&1 | grep -v libpng ;;
 4) run 04_skin.py ;;
 5) run 05_clothes.py ;;
 6) $PY -I "$HERE/06_textures.py" "$CHAR_WORK" "$U" "$CHAR_TEX"; run 06_hair.py ;;
 7) run 07_pose.py ;;
 8) run 08_export.py
    # textures: 1024x1024 sRGB WebP (quality 82) into the site
    $PY -I -c 'import sys, glob, os; from PIL import Image
for p in sorted(glob.glob(os.path.join(sys.argv[1], "chr_*.png"))):
    im = Image.open(p); im = im.convert("RGBA" if im.mode in ("RGBA", "LA") else "RGB").resize((1024, 1024), Image.LANCZOS)
    out = os.path.join(sys.argv[2], os.path.basename(p)[:-4] + ".webp"); im.save(out, "WEBP", quality=82, method=6)
    print("webp", out, os.path.getsize(out))' "$CHAR_TEX" "$CHAR_TEXOUT" ;;
 9) run 09_roundtrip.py ;;
esac; done
