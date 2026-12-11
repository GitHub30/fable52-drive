#!/usr/bin/env python3
"""Chunked build of the whole-city map (Osaka-shi) after fetch_osm.py / fetch_plateau.py / fetch_dem.py.

The city does not fit in memory in one go, so it is cut into regions of R x R streaming tiles. Each region is built
with UMEDA_BBOX = its tiles plus a margin (so that geometry near its edges is complete) and UMEDA_CORE = its own tiles
(the only ones it writes), with its pickles in its own work dir:

  A  per region   parse_plateau, prep_buildings
  B  global       build_roads (whole network; building footprints from every region), build_areas (relations, sea)
  C  per region   build_ground, build_city, build_infra, build_meta (trees, lamps, signals, minimap tiles)
  D  global       build_meta --global (props / pois / overview minimap / map.json), fix_signals, validate

usage: run_city.py [--jobs N] [--from A|B|C|D] [--only r_i_j,...]
"""
import argparse, math, os, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from common import CACHE, OUT, TILE, MINX, MINZ, MAXX, MAXZ, xz2ll

HERE = os.path.dirname(os.path.abspath(__file__))
R = 6               # tiles per region edge (4.8 km)
MARGIN = 400.0      # metres of context around a region's own tiles

def regions():
    tx0, tx1 = math.floor(MINX / TILE), math.floor(MAXX / TILE)
    tz0, tz1 = math.floor(MINZ / TILE), math.floor(MAXZ / TILE)
    out = []
    for i, ax in enumerate(range(tx0, tx1 + 1, R)):
        for j, az in enumerate(range(tz0, tz1 + 1, R)):
            core = (ax, az, min(ax + R - 1, tx1), min(az + R - 1, tz1))
            x0 = max(core[0] * TILE - MARGIN, MINX); x1 = min((core[2] + 1) * TILE + MARGIN, MAXX)
            z0 = max(core[1] * TILE - MARGIN, MINZ); z1 = min((core[3] + 1) * TILE + MARGIN, MAXZ)
            s, w = xz2ll(x0, z1); n, e = xz2ll(x1, z0)
            out.append(dict(name=f"r_{i}_{j}", core=core, bbox=(s, w, n, e), work=os.path.join(CACHE, "regions", f"r_{i}_{j}")))
    return out

def run(cmd, env=None, log=None):
    t = time.time()
    e = dict(os.environ); e.update(env or {})
    with open(log, "a") if log else open(os.devnull, "w") as lf:
        lf.write("\n### " + " ".join(cmd) + "\n"); lf.flush()
        p = subprocess.run([sys.executable, "-u"] + cmd, cwd=HERE, env=e, stdout=lf if log else None, stderr=subprocess.STDOUT if log else None)
    print(f"  {' '.join(cmd):<28} {(env or {}).get('UMEDA_CORE', 'global'):<16} {'ok' if p.returncode == 0 else 'FAILED'}  {time.time() - t:6.0f} s", flush=True)
    if p.returncode: raise SystemExit(f"{cmd} failed (see {log})")

def region_env(r):
    os.makedirs(r["work"], exist_ok=True)
    return {"UMEDA_BBOX": ",".join("%.6f" % v for v in r["bbox"]), "UMEDA_CORE": ",".join(map(str, r["core"])), "UMEDA_WORK": r["work"]}

def per_region(rs, steps, jobs):
    def one(r):
        env = region_env(r); log = os.path.join(r["work"], "build.log")
        for s in steps: run(s, env, log)
    with ThreadPoolExecutor(jobs) as ex:
        for f in [ex.submit(one, r) for r in rs]: f.result()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--jobs", type=int, default=2); ap.add_argument("--from", dest="start", default="A")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    rs = regions()
    if a.only: rs = [r for r in rs if r["name"] in a.only.split(",")]
    print(len(rs), "regions of", R, "x", R, "tiles")
    glog = os.path.join(CACHE, "regions", "global.log"); os.makedirs(os.path.dirname(glog), exist_ok=True)
    order = "ABCD"
    if order.index(a.start) <= 0:
        if not os.path.exists(os.path.join(CACHE, "geoid.json")): run(["parse_plateau.py", "--geoid"], log=glog)
        per_region(rs, [["parse_plateau.py"], ["prep_buildings.py"]], a.jobs)
    if order.index(a.start) <= 1:
        allr = regions()
        run(["build_roads.py"], {"UMEDA_BLDG_PKLS": ":".join(os.path.join(r["work"], "buildings.pkl") for r in allr)}, glog)
        run(["build_areas.py"], log=glog)
    if order.index(a.start) <= 2:
        if not a.only:      # a fresh set of tiles (an earlier build may have had other tiles / formats)
            tdir = os.path.join(OUT, "tiles")
            if os.path.isdir(tdir): shutil.rmtree(tdir)
        per_region(rs, [["build_ground.py"], ["build_city.py"], ["build_infra.py"], ["build_meta.py"]], a.jobs)
    allr = regions()
    run(["build_meta.py", "--global"], {"UMEDA_REGIONS": ":".join(r["work"] for r in allr)}, glog)
    run(["fix_signals.py"], log=glog)
    run(["validate.py"], log=glog)
    print("done")

if __name__ == "__main__":
    main()
