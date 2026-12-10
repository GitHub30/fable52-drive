#!/bin/bash
# Full character pipeline (see README in this folder). Stages can be selected: run_all.sh 1 2 3 ...
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; export CHAR_WORK=${CHAR_WORK:-/tmp/char/work}; export CHAR_TEX=${CHAR_TEX:-/tmp/char/tex}
BL=${BLENDER:-$HOME/blender/blender}; PY=${CHAR_PY:-/tmp/char/venv/bin/python}
U=$HOME/.config/blender/4.2/extensions/.user/user_default/mpfb/data
PHOTO=${CHAR_PHOTO:-/tmp/char/gen/face_clean1.png}
mkdir -p "$CHAR_WORK" "$CHAR_TEX"
run() { "$BL" -b -P "$HERE/$1" -- "${@:2}" 2>&1 | grep -vE "^\[(INFO|DEBUG|WARN)|^OBJ import|^Info:|^WARNING: Could not register|^Blender|^Read|^Fra:|^Saved:| Time:" || true; }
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
 8) run 08_export.py ;;
 9) run 09_roundtrip.py ;;
esac; done
