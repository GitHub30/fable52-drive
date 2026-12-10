#!/usr/bin/env python3
"""Fetch raw OSM data for the Umeda bbox through Overpass (several mirrors), cached in /tmp/umeda/osm.json."""
import json, os, sys, time, urllib.request, urllib.parse
from common import CACHE, BBOX_FETCH

MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
s, w, n, e = BBOX_FETCH
Q = f"""[out:json][timeout:180][bbox:{s},{w},{n},{e}];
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
def main():
    out = os.path.join(CACHE, "osm.json")
    if os.path.exists(out) and os.path.getsize(out) > 100000:
        print("cached", out, os.path.getsize(out)); return
    for m in MIRRORS:
        try:
            print("trying", m, flush=True)
            req = urllib.request.Request(m, data=urllib.parse.urlencode({"data": Q}).encode(),
                                         headers={"User-Agent": "umeda-map-pipeline/1.0"})
            with urllib.request.urlopen(req, timeout=240) as r:
                data = r.read()
            j = json.loads(data)
            if len(j.get("elements", [])) < 1000:
                raise RuntimeError("too few elements: %d" % len(j.get("elements", [])))
            open(out, "wb").write(data)
            print("ok", len(data), "bytes", len(j["elements"]), "elements"); return
        except Exception as ex:
            print("  failed:", ex); time.sleep(3)
    sys.exit("all Overpass mirrors failed")
if __name__ == "__main__":
    main()
