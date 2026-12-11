#!/usr/bin/env python3
"""Fetch raw OSM data for the Umeda bbox through Overpass (several mirrors), cached in /tmp/umeda/osm.json."""
import json, os, sys, time, urllib.request, urllib.parse
from common import CACHE, BBOX_FETCH

MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]
Q = """[out:json][timeout:300][bbox:{s},{w},{n},{e}];
(
  way[highway];
  way[building]; relation[building];
  way["building:part"]; relation["building:part"];
  way[railway]; node[railway];
  way[natural]; relation[natural]; node[natural=tree];
  way[waterway]; relation[waterway];
  way[leisure]; relation[leisure];
  way[landuse]; relation[landuse];
  way[man_made]; way[amenity]; way[bridge]; way[area];
  node[highway]; node[crossing];
  node[amenity=police]; node[tourism]; node[station]; node[public_transport];
  way[public_transport]; relation[type=building];
);
out body; >; out skel qt;
"""
def fetch(bb, depth=0):
    """One piece; after two rounds of failures on every mirror, the piece is split into quarters."""
    s, w, n, e = bb
    for rnd in range(2):
        for m in MIRRORS:
            try:
                print("trying", m, bb, flush=True)
                req = urllib.request.Request(m, data=urllib.parse.urlencode({"data": Q.format(s=s, w=w, n=n, e=e)}).encode(),
                                             headers={"User-Agent": "umeda-map-pipeline/1.0"})
                with urllib.request.urlopen(req, timeout=400) as r:
                    data = r.read()
                j = json.loads(data)
                if "remark" in j and "error" in j["remark"].lower():
                    raise RuntimeError(j["remark"][:200])
                return j["elements"]
            except Exception as ex:
                print("  failed:", ex, flush=True); time.sleep(5 + 10 * rnd)
    if depth >= 2:          # flaky mirrors: wait and try the piece again (a few times) before giving up
        for k in range(6):
            time.sleep(60 * (k + 1))
            for m in MIRRORS:
                try:
                    req = urllib.request.Request(m, data=urllib.parse.urlencode({"data": Q.format(s=s, w=w, n=n, e=e)}).encode(),
                                                 headers={"User-Agent": "umeda-map-pipeline/1.0"})
                    with urllib.request.urlopen(req, timeout=400) as r:
                        j = json.loads(r.read())
                    if "remark" in j and "error" in j["remark"].lower(): raise RuntimeError(j["remark"][:200])
                    return j["elements"]
                except Exception as ex:
                    print("  retry failed:", ex, flush=True)
        sys.exit("all Overpass mirrors failed")
    ms, mw = (s + n) / 2, (w + e) / 2
    out = []
    for q in ((s, w, ms, mw), (s, mw, ms, e), (ms, w, n, mw), (ms, mw, n, e)):
        out += fetch(q, depth + 1)
    return out

def main():
    """The bbox is fetched in ~2.5 km pieces (one query for the whole city times out) and merged by element id."""
    out = os.path.join(CACHE, "osm.json")
    pieces_only = "--parts" in sys.argv      # chunked city build: the pieces are read directly (osmlib.part_files)
    if os.path.exists(out) and os.path.getsize(out) > 100000:
        print("cached", out, os.path.getsize(out)); return
    s, w, n, e = BBOX_FETCH
    ny, nx = max(1, round((n - s) / 0.025)), max(1, round((e - w) / 0.03))
    seen = {}
    order = [(j, i) for j in range(ny) for i in range(nx)]
    if "--reverse" in sys.argv:          # a second fetcher working from the other end (pieces already done are skipped)
        order.reverse(); MIRRORS.append(MIRRORS.pop(0))
    for j, i in order:
        if True:
            bb = (s + (n - s) * j / ny, w + (e - w) * i / nx, s + (n - s) * (j + 1) / ny, w + (e - w) * (i + 1) / nx)
            part = os.path.join(CACHE, "osm_part_%d_%d.json" % (j, i))
            if os.path.exists(part):
                els = json.load(open(part))
            else:
                els = fetch(bb); json.dump(els, open(part, "w"))
            if pieces_only:
                print("part", j, i, len(els), "elements", flush=True); continue
            for el in els:
                k = (el["type"], el["id"])
                # 'out body' elements carry tags / members; prefer them over the bare 'skel' copies
                if k not in seen or len(el) > len(seen[k]):
                    seen[k] = el
            print("part", j, i, len(els), "elements; total", len(seen), flush=True)
    if pieces_only: print("ok (pieces)"); return
    json.dump({"elements": list(seen.values())}, open(out, "w"))
    print("ok", len(seen), "elements")
if __name__ == "__main__":
    main()
