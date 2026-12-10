#!/bin/bash
# Iterative landmark fit of the head to the reference portrait. usage: 02_fit.sh <photo.png> [iterations]
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; WORK=${CHAR_WORK:-/tmp/char/work}; PY=${CHAR_PY:-/tmp/char/venv/bin/python}
MODEL=${FACE_MODEL:-/tmp/char/mp/face_landmarker.task}; BL=${BLENDER:-$(command -v blender || echo /opt/blender/blender)}; N=${2:-3}
$PY "$HERE/landmarks.py" "$MODEL" "$1" "$WORK/photo.npy" 2>&1 | grep -E "landmarks|NO FACE"
for k in $(seq 0 $N); do
  $BL -b -P "$HERE/02_fit_step.py" -- $k 2>&1 | grep -E "FIT|RENDERED|Error|Traceback|line "
  $PY "$HERE/landmarks.py" "$MODEL" "$WORK/fit_$k.png" "$WORK/fit_$k.npy" 2>&1 | grep -E "landmarks|NO FACE"
done
