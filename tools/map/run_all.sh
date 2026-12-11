#!/bin/sh
# Re-run the complete Umeda map pipeline (downloads are cached under /tmp/umeda).
set -e
cd "$(dirname "$0")"
python3 fetch_osm.py
python3 fetch_plateau.py
python3 fetch_dem.py
python3 parse_plateau.py | tail -5
python3 prep_buildings.py | grep -v '^  '
python3 build_roads.py
python3 build_ground.py
python3 build_city.py
python3 build_infra.py
python3 build_meta.py
python3 fix_signals.py   # far-side signal placement (see the script)
python3 validate.py
