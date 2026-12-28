"""Find tree crowns in the 2021 USGS laser scan, for the Walk.

    python3 tools/fetch_lidar.py --open          # once, after tools/fetch_lidar.py
    python3 tools/canopy.py [--workers 5]        # data/walk/green/canopy.json.gz

The finding is Medford's code with its rules (medford_walk/canopy.py in the shared code). Only the
reading is ours: each 500 m cell is cut from the blocks with a margin, and a crown belongs to the cell
that holds its top. No Somerville tree inventory is used, so no species is known.
"""
import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT, load  # noqa: E402
import heights  # noqa: E402

LIDAR = ROOT / "sources/lidar"
OUT = ROOT / "data/walk/green/canopy.json.gz"
CELL_M, MARGIN_M = 500, 20  # the widest search from a top is 12 m
_state = {}


def start():
    C, S = load("medford_walk.canopy", "lidar_spike")
    import shapefile
    import shapely
    from pyproj import Transformer
    from shapely.geometry import shape
    # Our buildings, and the state's outlines for the neighbours in the same file.
    polys = [b["g"] for b in heights.buildings()]
    polys += [shapely.make_valid(S.reproject(shape(s.shape.__geo_interface__), S.mass_to_utm)) for s in shapefile.Reader(
        str(ROOT / "sources/massgis/structures/structures_poly_274")).iterShapeRecords() if s.record["TOWN_ID"] != 274]
    cube = json.loads((LIDAR / "ept.json").read_text())["bounds"]
    squares = []
    for path in sorted([*(LIDAR / "blocks").glob("*.laz"), *(LIDAR / "open").glob("*.laz")]):
        d, x, y, _ = map(int, path.stem.split("-"))
        s = (cube[3] - cube[0]) / 2 ** d
        squares.append((path, cube[0] + x * s, cube[1] + y * s, cube[0] + (x + 1) * s, cube[1] + (y + 1) * s))
    town = next(S.reproject(shape(r.shape.__geo_interface__), S.mass_to_utm) for r in shapefile.Reader(
        str(ROOT / "sources/massgis/townssurvey_shp.zip/TOWNSSURVEY_POLYM.shp")).iterShapeRecords() if r.record["TOWN_ID"] == 274)
    _state.update(C=C, tree=shapely.STRtree(polys), squares=squares, town=town,
                  to_web=Transformer.from_crs(6348, 3857, always_xy=True), to_utm=Transformer.from_crs(3857, 6348, always_xy=True))


def cells():
    import shapely
    x0, y0, x1, y1 = _state["town"].bounds
    return [(i, j) for i in range(int(x0 // CELL_M), int(x1 // CELL_M) + 1) for j in range(int(y0 // CELL_M), int(y1 // CELL_M) + 1)
            if _state["town"].intersects(shapely.box(i * CELL_M, j * CELL_M, (i + 1) * CELL_M, (j + 1) * CELL_M))]


def crowns(cell):
    """The crowns whose tops stand in one cell: (east, north, height, crown, returns, clearance) in metres."""
    import laspy
    import numpy as np
    import shapely
    i, j = cell
    box = (i * CELL_M - MARGIN_M, j * CELL_M - MARGIN_M, (i + 1) * CELL_M + MARGIN_M, (j + 1) * CELL_M + MARGIN_M)
    xs, ys = _state["to_web"].transform([box[0], box[2]] * 2, [box[1]] * 2 + [box[3]] * 2)
    parts = []
    for path, x0, y0, x1, y1 in _state["squares"]:
        if x0 < max(xs) and x1 > min(xs) and y0 < max(ys) and y1 > min(ys):
            las = laspy.read(path)
            c = np.asarray(las.classification)
            near = np.isin(c, (2, 3, 4, 5)) & (las.x > min(xs)) & (las.x < max(xs)) & (las.y > min(ys)) & (las.y < max(ys))
            x, y = _state["to_utm"].transform(np.asarray(las.x)[near], np.asarray(las.y)[near])
            m = (x >= box[0]) & (x <= box[2]) & (y >= box[1]) & (y <= box[3])
            parts.append((x[m], y[m], np.asarray(las.z)[near][m], c[near][m], np.asarray(las.gps_time)[near][m]))
    x, y, z, c, t = (np.concatenate(p) for p in zip(*parts))
    name = f"{i * CELL_M}_{j * CELL_M}"
    if not len(x):
        return [], dict(tile=name, points=0, vegetation_returns=0, flown=[], tops=0)
    head = laspy.LasHeader(point_format=6, version="1.4")
    head.offsets, head.scales = [box[0], box[1], 0], [0.001] * 3
    las = laspy.LasData(head)
    las.x, las.y, las.z, las.classification, las.gps_time = x, y, z, c, t
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{name}.las"
        las.write(str(path))
        tops, info = _state["C"].tile_tops(path, _state["tree"])
    tops = [p for p in tops if p[0] // CELL_M == i and p[1] // CELL_M == j]
    kept = [p for p in tops if p[4] >= _state["C"].MIN_SUPPORT and _state["town"].contains(shapely.Point(p[0], p[1]))]
    far = _state["C"].CLEAR_MAX / _state["C"].FT
    out = []
    for p in kept:
        point = shapely.Point(p[0], p[1])
        k = _state["tree"].query_nearest(point, max_distance=far)
        out.append((*p, _state["tree"].geometries[k[0]].distance(point) if len(k) else far))
    return out, dict(info, tile=name, tops=len(tops))


def main():
    workers = int(sys.argv[sys.argv.index("--workers") + 1]) if "--workers" in sys.argv else 5
    start()
    C, todo = _state["C"], cells()
    from pyproj import Transformer
    rows, infos = [], []
    to_ft = Transformer.from_crs(6348, 2249, always_xy=True)
    with ProcessPoolExecutor(workers, initializer=start) as pool:
        for found, info in pool.map(crowns, todo):
            infos.append(info)
            print(info["tile"], len(found), "crowns", flush=True)
            for x, y, h, w, _, clear in found:
                e, n = to_ft.transform(x, y)
                rows.append([round((e - 765000) * 10), round((n - 2966000) * 10), round(h * C.FT * 10), round(w * C.FT * 10), 0,
                             round(min(clear * C.FT, C.CLEAR_MAX) * 10)])
    rows.sort()
    method = C.__doc__.split("Method, per 1.5 km USGS tile:")[1].split("  5. Tops outside")[0].strip()
    doc = dict(
        title="Somerville tree crowns from the 2021 USGS lidar",
        credit="U.S. Geological Survey, 3D Elevation Program lidar point cloud, project " + C.PROJECT,
        source="https://s3-us-west-2.amazonaws.com/usgs-lidar-public/MA_CentralEastern_1_2021/",
        license="USGS 3DEP data are in the public domain", flown=sorted({d for i in infos for d in i["flown"]}), season="leaf off",
        crs="EPSG:2249", origin=[765000, 2966000], unit="0.1 US survey foot", method=method,
        limits=["Crowns are found in cells of 500 m, not whole survey tiles. Tops with few returns are dropped as wires, signs or roof edges.",
                "Leaf-off returns miss small and thin crowns, and neighbouring crowns can merge.",
                "The scan is from spring 2021. Trees planted or cut since are wrong here.", "No species is known."],
        tiles=infos, missing=[], fields=C.FIELDS,
        counts=dict(crowns=len(rows), linked_to_city=0, dropped_sparse=sum(i["tops"] for i in infos) - len(rows)),
        rows=rows, city_clear_fields=["OBJECTID", "clear"], city_clear=[])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(gzip.compress((json.dumps(doc, separators=(",", ":")) + "\n").encode(), mtime=0))
    print(len(rows), "crowns in", len(infos), "cells")


if __name__ == "__main__":
    main()
