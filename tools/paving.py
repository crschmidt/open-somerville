"""Paved ground on private lots, from the City's impervious surface polygons.

    .venv/bin/python tools/paving.py --fetch  # once: ask the City's map server for the layer, into sources/city/
    .venv/bin/python tools/paving.py --data   # data/paving.json.gz, from that download and the building outlines

The City draws every hard surface inside a lot line as one shape: roofs, driveways, walks and patios
together, with nothing saying which is which. This takes the roofs out with the outlines the Walk draws,
joins what the lot lines cut apart, drops specks and strips too thin to be a surface, and smooths the
ragged edges. What is left is ground the City calls hard. It is not a list of driveways.

The layer has no names in it. Only its shapes and row numbers are asked for.
"""
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT, load  # noqa: E402
from zoning import city_layer  # noqa: E402

OUT = ROOT / "data/paving.json.gz"
PAGE = 1000
SEAM = 0.5      # ft: closes the cut along a lot line
THIN = 1.5      # ft: a strip under twice this wide is an edge left beside a wall, not a surface
SPECK = 60      # sq ft: a smaller piece is dropped
HOLE = 25       # sq ft: a smaller hole is filled
EASE = 0.8      # ft an edge may move when it is smoothed
TILE = 1000     # ft, the Walk's tile
MARGIN = 60     # ft of ground round a tile that is worked out with it


def pack(obj):
    return gzip.compress(json.dumps(obj, separators=(",", ":")).encode(), compresslevel=9, mtime=0)


def fetch():
    """Every polygon in row order, a page at a time, saved as one file. Prints what city/layers.json needs."""
    import ssl
    import certifi
    layer, trust = city_layer("ImperviousSurface"), ssl.create_default_context(cafile=certifi.where())

    def ask(url, **query):
        with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(dict(query, f='json'))}", timeout=120, context=trust) as r:
            answer = json.load(r)
        if "error" in answer:
            raise SystemExit(f"The City's server refused: {answer['error']}")
        return answer
    about = ask(layer["url"])
    count = ask(layer["url"] + "/query", where="1=1", returnCountOnly="true")["count"]
    rows, last = [], -1
    while True:
        page = ask(layer["url"] + "/query", where=f"OBJECTID>{last}", orderByFields="OBJECTID", outFields="OBJECTID",
                   outSR=2249, geometryPrecision=2, resultRecordCount=PAGE)["features"]
        if not page:
            break
        rows += [[f["attributes"]["OBJECTID"], f["geometry"]["rings"]] for f in page if f.get("geometry")]
        last = page[-1]["attributes"]["OBJECTID"]
        print(len(rows), "of", count, flush=True)
    edited = time.strftime("%Y-%m-%d", time.gmtime(about["editingInfo"]["dataLastEditDate"] / 1000))
    raw = pack(dict(url=layer["url"], edited=edited, crs="EPSG:2249", rows=rows))
    path = ROOT / layer["path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    print(json.dumps(dict(sha256=hashlib.sha256(raw).hexdigest(), rows=len(rows), said=count, edited=edited,
                          retrieved=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), indent=1))


def outlines_of(rows):
    """The City's polygons. An Esri hole is only a ring inside another, so each ring flips what it covers."""
    import shapely
    from shapely.geometry import Polygon
    out = []
    for _, rings in rows:
        rings = [shapely.make_valid(Polygon(r)) for r in rings if len(r) > 3]
        if rings:
            shape = rings[0]
            for r in rings[1:]:
                shape = shape.symmetric_difference(r)
            out.append(shape)
    return out


def tile_surfaces(job):
    """The hard ground outside the buildings in one tile, as clean polygons cut at its edges. A margin round
    the tile is worked out too, so a surface that crosses an edge comes out the same on both sides."""
    import shapely
    from shapely.geometry import Polygon, box
    key, (x, y), hard, buildings = job
    hard, buildings = shapely.from_wkb(hard), shapely.from_wkb(buildings)
    square = dict(join_style="mitre", mitre_limit=2)
    whole = shapely.union_all(shapely.buffer(hard, SEAM, **square)).buffer(-SEAM, **square)
    ground = whole.difference(shapely.union_all(buildings)).buffer(-THIN, **square).buffer(THIN, **square)
    cell, out = box(x, y, x + TILE, y + TILE), []
    for p in shapely.get_parts(ground):
        if p.geom_type != "Polygon" or p.area < SPECK:
            continue
        p = Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= HOLE]).simplify(EASE)
        out += [q for q in shapely.get_parts(shapely.make_valid(p).intersection(cell)) if q.geom_type == "Polygon" and q.area >= 1]
    return key, shapely.to_wkb(out)


def data():
    import numpy as np
    import shapely
    from shapely.geometry import box
    layer = city_layer("ImperviousSurface")
    raw = (ROOT / layer["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != layer["sha256"]:
        raise SystemExit(f"{layer['path']} is not the edition city/layers.json names")
    rows = json.loads(gzip.decompress(raw))["rows"]
    assert len(rows) == layer["rows"]
    import outlines
    outlines.use()
    massgis, structures = load("massgis", "massgis.structures")
    flat_rings = load("massgis.atlas")[0].rings
    city, town = massgis.town("somerville")
    buildings = structures.load(city, town)[3]
    hard = np.asarray(outlines_of(rows), dtype=object)
    buildings = np.asarray(buildings, dtype=object)
    x0, y0 = city.grid.origin
    a, b, c, d = shapely.total_bounds(hard)
    hard_tree, building_tree, jobs = shapely.STRtree(hard), shapely.STRtree(buildings), []
    for i in range(math.floor((a - x0) / TILE), math.floor((c - x0) / TILE) + 1):
        for j in range(math.floor((b - y0) / TILE), math.floor((d - y0) / TILE) + 1):
            x, y = x0 + i * TILE, y0 + j * TILE
            around = box(x - MARGIN, y - MARGIN, x + TILE + MARGIN, y + TILE + MARGIN)
            near = hard[np.sort(hard_tree.query(around))]
            if len(near):
                jobs.append((f"{i}_{j}", (x, y), shapely.to_wkb(near), shapely.to_wkb(buildings[np.sort(building_tree.query(around))])))
    tiles, area = {}, 0.0
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        for key, found in pool.map(tile_surfaces, jobs):
            for q in shapely.from_wkb(found):
                area += q.area
                tiles.setdefault(key, []).extend(flat_rings(q, (x0, y0)))
    tiles = {k: v for k, v in tiles.items() if v}
    doc = dict(about="Ground inside lot lines that the City of Somerville maps as impervious, less the buildings. It does not say "
                     "whether a piece is a driveway, a walk or a patio. Made by tools/paving.py.",
               credit="City of Somerville impervious surfaces, 2025 edition", source=layer["page"], sha256=layer["sha256"], edition=layer["edition"], origin=[x0, y0],
               unit="tenths of a US survey foot", tile_ft=TILE, tiles={k: sorted(tiles[k]) for k in sorted(tiles)})
    OUT.write_bytes(pack(doc))
    print(f"data/paving.json.gz: {sum(map(len, tiles.values())):,} pieces in {len(tiles)} tiles, "
          f"{area / 43560:,.0f} acres, {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    if "--fetch" in sys.argv:
        fetch()
    elif "--data" in sys.argv:
        data()
    else:
        raise SystemExit(__doc__)
