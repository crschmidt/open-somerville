"""Measure a height for each Somerville structure from the 2021 USGS laser scan.

    python3 tools/fetch_lidar.py               # once: the scan, about 1.4 GB
    python3 tools/heights.py [--workers 4]     # every 500 m cell, then data/lidar-heights.csv
    python3 tools/heights.py --cell NAME       # one cell, kept for the full run
    python3 tools/heights.py --check           # one row per structure, height or reason
    python3 tools/heights.py --medford         # measure one Medford cell and compare with Medford's own results

The measuring is Medford's code with its frozen rules, run from the shared code: height is the 99th
percentile of building returns above the median ground 1 to 5 m outside the outline. Only the
reading is ours, because this scan comes from the USGS bucket and not as whole tiles. Nothing is
tuned here. Finished cells are kept in sources/lidar/cells/, so an interrupted run carries on.
Somerville publishes no building heights, so --medford is the check on accuracy.
"""
import csv
import json
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ENGINE, ROOT, load  # noqa: E402
import outlines  # noqa: E402

LIDAR = ROOT / "sources/lidar"
CELLS = LIDAR / "cells-city-2024"  # one folder per building layer
OUT = ROOT / "data/lidar-heights.csv"
CELL_M, TILE_M = 500, 1500
FIELDS = ["snapshot", "source_row", "struct_id", "unit", "height_m", "height_ft", "roof_class", "stop_reason", "flags",
          "sourcedate", "area_m2", "shift_dx_m", "shift_dy_m", "ground_navd88_m", "ground_points", "building_points",
          "height_p90_m", "height_p99_m", "height_building_max_m"]
_state = {}


def unit_of(x, y):
    """The 500 m cell of a point, named as in Medford's file: survey tile, column, row."""
    tx, ty = int(x // TILE_M) * TILE_M, int(y // TILE_M) * TILE_M
    return f"19TCG{tx // 1000}{ty // 1000 % 1000}-c{int((x - tx) // CELL_M)}r{int((y - ty) // CELL_M)}"


def buildings():
    """Somerville's buildings from both sets of outlines, in the scan's coordinates, with their cell."""
    import shapely
    from pyproj import Transformer
    from shapely.ops import transform
    feet = Transformer.from_crs(2249, 6348, always_xy=True).transform
    _, kept, _, geoms, _ = outlines.merged()
    out = []
    for r, g in zip(kept, geoms):
        g = shapely.make_valid(transform(feet, g))
        date = outlines.EDITION if r["source_type"] == outlines.CITY_TYPE else r["imagery_date"]
        rec = dict(STRUCT_ID=r["struct_id"], SOURCETYPE=r["source_type"], SOURCEDATE=date.replace("-", "").ljust(8, "0"))
        out.append(dict(snapshot=r["snapshot"], source_row=r["source_row"], rec=rec, g=g, tile="",
                        unit=unit_of(g.centroid.x, g.centroid.y), city=(None, None)))
    return out


def structures(town_id, path, snapshot):
    """Another town's structures from its state file, for --medford."""
    H, S = load("lidar_heights", "lidar_spike")
    import shapefile
    import shapely
    from shapely.geometry import shape
    out = []
    for n, sr in enumerate(shapefile.Reader(str(path)).iterShapeRecords(), 1):
        if sr.record["TOWN_ID"] == town_id:
            g = shapely.make_valid(S.reproject(shape(sr.shape.__geo_interface__), S.mass_to_utm))
            out.append(dict(snapshot=snapshot, source_row=n, rec=sr.record.as_dict(), g=g, tile="",
                            unit=unit_of(g.centroid.x, g.centroid.y), city=(None, None)))
    return out


def quick_shift(S):
    """The shared best_shift with the same answer and less work: at a shift of d, only points within d
    of a wall can change sides, so the others are counted once. They were compared on whole cells."""
    import numpy as np
    import shapely

    def best_shift(allmass, x, y, c, search):
        roof = c == S.BUILDING
        near = S.inside(allmass.buffer(search * 1.5), x[roof], y[roof])
        x, y = x[roof][near], y[roof][near]
        walls = allmass.boundary
        shapely.prepare(walls)
        shapely.prepare(allmass)
        away = shapely.distance(walls, shapely.points(x, y))
        order = np.argsort(away)
        x, y, away = x[order], y[order], away[order]
        within = shapely.contains_xy(allmass, x, y)
        beyond = np.append(np.cumsum(within[::-1])[::-1], 0)  # how many from here on are inside, at any smaller shift
        best = (0, 0, -1)
        steps = np.arange(-search, search + 0.01, S.SHIFT_STEP_M)
        for dx in steps:
            for dy in steps:
                k = np.searchsorted(away, np.hypot(dx, dy) + 0.001)
                n = int(shapely.contains_xy(allmass, x[:k] - dx, y[:k] - dy).sum()) + int(beyond[k])
                if n > best[2]:
                    best = (dx, dy, n)
        return best, int(within.sum())
    return best_shift


def start(which, *folders):
    """Per process: the structures, a tree over them and the list of blocks with their squares."""
    H, S = load("lidar_heights", "lidar_spike")
    import shapely
    from pyproj import Transformer
    S.best_shift = quick_shift(S)
    S.FLIGHT_END = "20210424"  # last flight day of the project; it only sets a flag
    town = structures(*which) if which else buildings()
    cube = json.loads((LIDAR / "ept.json").read_text())["bounds"]
    size, squares = cube[3] - cube[0], []
    for path in sorted(p for folder in folders for p in Path(folder).glob("*.laz")):
        d, x, y, _ = map(int, path.stem.split("-"))
        s = size / 2 ** d
        squares.append((path, cube[0] + x * s, cube[1] + y * s, cube[0] + (x + 1) * s, cube[1] + (y + 1) * s))
    geoms = [s["g"] for s in town]
    _state.update(H=H, S=S, town=town, geoms=geoms, tree=shapely.STRtree(geoms), squares=squares,
                  to_web=Transformer.from_crs(6348, 3857, always_xy=True),
                  to_utm=Transformer.from_crs(3857, 6348, always_xy=True))


def points(bounds):
    """Every point of the scan inside bounds (EPSG 6348)."""
    import laspy
    import numpy as np
    H = _state["H"]
    xs, ys = _state["to_web"].transform([bounds[0], bounds[2]] * 2, [bounds[1]] * 2 + [bounds[3]] * 2)
    parts = []
    for path, x0, y0, x1, y1 in _state["squares"]:
        if x0 < max(xs) and x1 > min(xs) and y0 < max(ys) and y1 > min(ys):
            las = laspy.read(path)
            x, y = _state["to_utm"].transform(np.asarray(las.x), np.asarray(las.y))
            m = (x >= bounds[0]) & (x <= bounds[2]) & (y >= bounds[1]) & (y <= bounds[3])
            parts.append((x[m], y[m], np.asarray(las.z)[m], np.asarray(las.classification)[m]))
    return H.Points(*(np.concatenate(p) for p in zip(*parts)))


def measure(unit):
    from shapely.ops import unary_union
    H, S, geoms, tree = (_state[k] for k in ("H", "S", "geoms", "tree"))
    members = [s for s in _state["town"] if s["unit"] == unit]
    box = unary_union([s["g"] for s in members]).buffer(H.READ_BUFFER_M + S.SHIFT_SEARCH_M).bounds
    pts = points(box)
    rows, shift, _ = H.measure_unit(
        members, lambda s: [geoms[i] for i in tree.query(s["g"].buffer(H.NEAR_M), predicate="intersects")
                            if geoms[i] is not s["g"]], pts)
    H.finish_unit(rows, {})
    return unit, [{k: H.fmt(r.get(k)) for k in FIELDS} for r in rows], shift, len(pts.x)


def write(path, rows):
    part = path.with_suffix(".part")
    with part.open("w", newline="", encoding="utf-8") as stream:
        w = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    part.replace(path)


def read(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def check():
    rows, foot = read(OUT), read(ROOT / "data/footprints.csv")
    assert [(r["source_row"], r["struct_id"]) for r in rows] == [(f["source_row"], f["struct_id"]) for f in foot]
    assert all(bool(r["height_ft"]) != bool(r["stop_reason"]) for r in rows), "a height or a reason, never both"
    have = [r for r in rows if r["height_ft"]]
    big = [r for r in rows if float(r["area_m2"]) >= 60]
    why = {}
    for r in rows:
        if r["stop_reason"]:
            why[r["stop_reason"]] = why.get(r["stop_reason"], 0) + 1
    print(f"{len(rows)} structures, {len(have)} with a height, median {statistics.median(float(r['height_ft']) for r in have):.1f} ft, "
          f"tallest {max(float(r['height_ft']) for r in have):.0f} ft. Of {len(big)} outlines of 60 m2 or more, "
          f"{100 * sum(bool(r['height_ft']) for r in big) / len(big):.1f}% have one. No height: {why}")


def medford(unit="19TCG325695-c1r2"):
    """Measure one Medford cell from our copy of the scan and compare with Medford's published rows."""
    folder = ROOT / "sources/medford-check"
    start((176, folder / "structures_poly_176", "medford-2026-12-27"), folder / "blocks")
    _, rows, shift, n = measure(unit)
    theirs = {r["struct_id"]: r for r in read(ENGINE / "data/medford/lidar-heights.csv") if r["unit"] == unit}
    assert set(theirs) == {r["struct_id"] for r in rows}
    d = [abs(r["height_m"] - float(theirs[r["struct_id"]]["height_m"])) for r in rows
         if r["height_m"] != "" and theirs[r["struct_id"]]["height_m"]]
    same = sum((r["height_m"] == "") == (theirs[r["struct_id"]]["height_m"] == "") for r in rows)
    one = next(iter(theirs.values()))
    print(f"{unit}: {n} points, shift {shift} against {one['shift_dx_m']}, {one['shift_dy_m']}. {same} of {len(rows)} agree on "
          f"having a height. Of {len(d)} with both, median difference {statistics.median(d):.3f} m, largest {max(d):.3f} m")


def join(city, town, footprints, geoms):
    """Fill the height columns of the footprint rows. Passed to the shared structures builder."""
    rows = {int(r["source_row"]): r for r in read(OUT)}
    n = 0
    for f in footprints:
        r = rows[f["source_row"]]
        assert r["struct_id"] == f["struct_id"] and r["snapshot"] == f["snapshot"]
        if r["height_ft"]:
            n += 1
            f.update(height_ft=f"{float(r['height_ft']):.2f}", height_units="US survey foot",
                     height_basis="USGS 2021 lidar, 99th percentile of building returns above nearby ground",
                     height_source_date="2021")
    return dict(lidar_heights=f"{n} heights from data/lidar-heights.csv")


def main():
    if "--check" in sys.argv:
        return check()
    if "--medford" in sys.argv:
        return medford()
    workers = int(sys.argv[sys.argv.index("--workers") + 1]) if "--workers" in sys.argv else 4
    CELLS.mkdir(parents=True, exist_ok=True)
    units = sorted({s["unit"] for s in buildings()})
    if "--cell" in sys.argv:
        units = [sys.argv[sys.argv.index("--cell") + 1]]
    todo = [u for u in units if not (CELLS / (u + ".csv")).is_file()]
    print(len(units), "cells,", len(todo), "to measure", flush=True)
    with ProcessPoolExecutor(workers, initializer=start, initargs=(None, LIDAR / "blocks", LIDAR / "open")) as pool:
        for unit, rows, shift, n in pool.map(measure, todo):
            write(CELLS / (unit + ".csv"), rows)
            print(f"{unit}: {len(rows)} structures, {n} points, shift {shift[0]:+.2f} {shift[1]:+.2f} m", flush=True)
    if "--cell" in sys.argv:
        return
    rows = sorted((r for u in units for r in read(CELLS / (u + ".csv"))), key=lambda r: int(r["source_row"]))
    write(OUT, rows)
    print(len(rows), "structures written. Run tools/build.py --data, then tools/heights.py --check")


if __name__ == "__main__":
    main()
