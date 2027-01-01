"""Rebuild docs/zip_shapes.js, the ZIP outlines behind the website's rent map.

Only needed if HUD's list of ZIPs changes:  python build_map.py
Outlines are the Census Bureau's 2020 ZIP Code Tabulation Areas (public domain).
"""
import json
import math
from pathlib import Path

import requests

HERE = Path(__file__).parent
URL = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/PUMA_TAD_TAZ_UGA_ZCTA/MapServer/1/query"
GRID = 0.001                                # degrees per map unit, about 110 m
WEST, NORTH = -99, 37.2                     # the map's top-left corner
SQUASH = math.cos(math.radians(35.8))       # a degree of longitude is shorter than one of latitude


def ring_path(ring):
    """Snap a ring to the grid and write it as an SVG path. Neighbors snap alike, so no gaps open."""
    pts = []
    for lon, lat in ring:
        p = (round((lon - WEST) * SQUASH / GRID), round((NORTH - lat) / GRID))
        if pts and p == pts[-1]:
            continue
        if len(pts) > 1:  # drop the middle of three points in a straight line
            (ax, ay), (bx, by) = pts[-2:]
            if (bx - ax) * (p[1] - by) == (by - ay) * (p[0] - bx) and (bx - ax) * (p[0] - bx) + (by - ay) * (p[1] - by) > 0:
                pts.pop()
        pts.append(p)
    if len(pts) < 4:
        return ""  # too small to see
    steps = "".join(f"{b[0] - a[0]} {b[1] - a[1]} " for a, b in zip(pts, pts[1:-1]))
    return f"M{pts[0][0]} {pts[0][1]}l{steps.strip().replace(' -', '-')}z"


def main():
    cache = json.loads((HERE / "fmr_cache.json").read_text())
    shapes = {}
    for area, c in cache.items():
        zips, paths = sorted(c["zips"]), {}
        for i in range(0, len(zips), 20):
            r = requests.post(URL, timeout=90, data={
                "where": "ZCTA5 IN (%s)" % ",".join(f"'{z}'" for z in zips[i:i + 20]),
                "outFields": "ZCTA5", "outSR": 4326, "geometryPrecision": 5, "f": "json"})
            r.raise_for_status()
            reply = r.json()
            if "features" not in reply or reply.get("exceededTransferLimit"):
                raise SystemExit(f"Census sent an incomplete reply: {str(reply)[:300]}")
            for f in reply["features"]:
                paths[f["attributes"]["ZCTA5"]] = "".join(map(ring_path, f["geometry"]["rings"]))
        shapes[area] = dict(sorted(paths.items()))
        print(f"{area}: {len(paths)} of {len(zips)} ZIPs have an outline; none for {sorted(set(zips) - set(paths))}")
    out = HERE / "docs" / "zip_shapes.js"
    out.write_text("// Written by build_map.py from Census Bureau ZIP outlines; don't edit by hand\n"
                   f"const ZIP_SHAPES = {json.dumps(shapes, separators=(',', ':'))};\n", encoding="utf-8")
    print(f"Wrote {out.name}, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
