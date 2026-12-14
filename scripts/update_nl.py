#!/usr/bin/env python3
"""Build data/places.json for the Netherlands from OpenStreetMap.

Liquor stores (slijterijen: shop=alcohol, wine shops: shop=wine), plus named
cafes/pubs, bars and nightclubs, for the whole country in one Overpass request.

    python scripts/update_nl.py              # rebuild data/places.json
    python scripts/update_nl.py --out FILE   # write somewhere else (testing)

If the download fails or looks short, the existing file is left alone.
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
QUERY = """[out:json][timeout:300];
area["ISO3166-1"="NL"]["admin_level"="2"]->.nl;
(
  nwr["shop"~"^(alcohol|wine)$"](area.nl);
  nwr["amenity"~"^(pub|bar|nightclub)$"]["name"](area.nl);
);
out center tags;"""
OSM_KIND = {"pub": "p", "bar": "b", "nightclub": "c"}
BOX = (50.7, 3.2, 53.7, 7.3)  # south, west, north, east: European Netherlands (same as REGION in app.js)


def download():
    body = urllib.parse.urlencode({"data": QUERY}).encode()
    last = None
    for url in OVERPASS:
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, body, {"User-Agent": "liquor-compass-nl/1.0"})
                with urllib.request.urlopen(req, timeout=400) as res:
                    data = json.load(res)
                if "error" in data.get("remark", "").lower():
                    raise RuntimeError(data["remark"])
                if not data["elements"]:
                    raise RuntimeError("empty result")  # some mirrors lack area data
                return data["elements"]
            except Exception as err:  # noqa: BLE001
                last = err
                print(f"  {url.split('/')[2]}: {err}", file=sys.stderr)
                if any(code in str(err) for code in ("429", "502", "503", "504")) and attempt < 2:
                    time.sleep(30)
                    continue
                break
    raise SystemExit(f"Download failed: {last}")


def place(el):
    t = el.get("tags", {})
    lat = el.get("lat", el.get("center", {}).get("lat"))
    lon = el.get("lon", el.get("center", {}).get("lon"))
    if lat is None or lon is None:
        return None
    kind = "s" if t.get("shop") in ("alcohol", "wine") else OSM_KIND.get(t.get("amenity"))
    if not kind:
        return None
    name = (t.get("name") or t.get("brand") or "").strip()
    branch = (t.get("branch") or "").strip()
    if name and branch and branch.lower() not in name.lower():
        name = f"{name} {branch}"
    if not name:
        name = "Slijterij" if t.get("shop") == "alcohol" else "Wijnhandel"
    return [round(lat, 5), round(lon, 5), " ".join(name.split()), kind]


def metres(a, b):
    dlat, dlon = radians(b[0] - a[0]), radians(b[1] - a[1])
    h = sin(dlat / 2) ** 2 + cos(radians(a[0])) * cos(radians(b[0])) * sin(dlon / 2) ** 2
    return 2 * 6371e3 * asin(sqrt(h))


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "data" / "places.json"
    # Only the European part: the NL area also covers Bonaire, Sint Eustatius and Saba.
    s, w, n, e = BOX
    places = [p for p in map(place, download()) if p and s <= p[0] <= n and w <= p[1] <= e]

    # The same place mapped twice (a point and a building outline): keep one.
    kept = []
    for p in sorted(places, key=lambda p: (p[0], p[1])):
        if any(q[2].lower() == p[2].lower() and q[3] == p[3] and metres(q, p) < 60 for q in kept[-40:]):
            continue
        kept.append(p)

    try:
        previous = len(json.loads(out.read_text(encoding="utf-8"))["places"])
    except (OSError, ValueError, KeyError):
        previous = 0
    if len(kept) < 1000 or (previous and len(kept) < previous * 0.8):
        raise SystemExit(f"Only got {len(kept)} places (had {previous}); keeping the old {out.name}.")

    rows = ",\n".join("  " + json.dumps(p, ensure_ascii=False) for p in kept)
    out.write_text(
        '{"updated":"' + date.today().isoformat() + '",\n'
        '"credits":["© OpenStreetMap contributors (ODbL)"],\n'
        '"places":[\n' + rows + "\n]}\n",
        encoding="utf-8",
    )
    # Fallback list the app reads if places.json is missing: liquor stores only.
    shops = ",\n".join("  " + json.dumps(p[:3], ensure_ascii=False) for p in kept if p[3] == "s")
    (out.parent / "shops.json").write_text(
        '{"updated":"' + date.today().isoformat() + '",\n'
        '"credits":["© OpenStreetMap contributors (ODbL)"],\n'
        '"shops":[\n' + shops + "\n]}\n",
        encoding="utf-8",
    )
    counts = {k: sum(1 for p in kept if p[3] == k) for k in "spbc"}
    print(f"{len(kept)} places: {counts['s']} liquor/wine shops, {counts['p']} cafes/pubs, "
          f"{counts['b']} bars, {counts['c']} clubs -> {out}")


if __name__ == "__main__":
    main()
