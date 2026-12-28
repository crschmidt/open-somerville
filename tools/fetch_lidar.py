"""Download the parts of the 2021 USGS laser scan that cover Somerville.

    python3 tools/fetch_lidar.py           # the blocks near buildings, for the heights
    python3 tools/fetch_lidar.py --open    # then the rest of the city, for trees in parks and yards

Reads the public USGS bucket, where the survey is cut into small blocks (Entwine format). Blocks go
to sources/lidar/blocks/, and data/lidar-source.json lists how many there are with one digest over
all of them. A block already on disk is kept. The --open blocks go to sources/lidar/open/ and
data/lidar-open-source.json, so the set the heights were measured from never changes.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
SCAN = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/MA_CentralEastern_1_2021/"
OUT = ROOT / "sources/lidar/blocks"
OPEN = ROOT / "sources/lidar/open"
MARGIN_M = 25  # around each building: the ground ring reaches 10 m and the alignment search 3 m


def get(url):
    for wait in (0, 1, 4, 15, 60):
        time.sleep(wait)
        try:
            return urllib.request.urlopen(url, timeout=60).read()
        except OSError as e:
            error = e
    raise error


def keys(cube, near):
    """Every block with points, at every depth, whose square (EPSG 3857) near() accepts."""
    size, known = cube[3] - cube[0], {}

    def hit(key):
        d, x, y, _ = map(int, key.split("-"))
        s = size / 2 ** d
        square = d, x, y
        if square not in known:
            known[square] = near(cube[0] + x * s, cube[1] + y * s, cube[0] + (x + 1) * s, cube[1] + (y + 1) * s)
        return known[square]
    found, todo, seen = {}, ["0-0-0-0"], set()
    with ThreadPoolExecutor(12) as pool:
        while todo:
            seen.update(todo)
            pages = list(pool.map(lambda k: json.loads(get(f"{SCAN}ept-hierarchy/{k}.json")), todo))
            todo = []
            for page in pages:
                for key, count in page.items():
                    if hit(key) and count == -1 and key not in seen:
                        todo.append(key)
                    elif hit(key) and count > 0:
                        found[key] = count
    return found


def near_buildings():
    from pyproj import Transformer
    import shapefile
    import shapely
    r = shapefile.Reader(str(ROOT / "sources/massgis/structures/structures_poly_274"))
    t = Transformer.from_crs(26986, 3857, always_xy=True)
    boxes = []
    for sr in r.iterShapeRecords(fields=["TOWN_ID"]):
        if sr.record["TOWN_ID"] == 274:
            x0, y0, x1, y1 = sr.shape.bbox
            xs, ys = t.transform([x0 - MARGIN_M, x1 + MARGIN_M] * 2, [y0 - MARGIN_M] * 2 + [y1 + MARGIN_M] * 2)
            boxes.append(shapely.box(min(xs), min(ys), max(xs), max(ys)))
    tree = shapely.STRtree(boxes)
    return lambda *square: len(tree.query(shapely.box(*square))) > 0


def in_town():
    from pyproj import Transformer
    import shapefile
    import shapely
    from shapely.geometry import shape
    from shapely.ops import transform
    t = Transformer.from_crs(26986, 3857, always_xy=True)
    r = shapefile.Reader(str(ROOT / "sources/massgis/townssurvey_shp.zip/TOWNSSURVEY_POLYM.shp"))
    town = next(transform(t.transform, shape(sr.shape.__geo_interface__)) for sr in r.iterShapeRecords()
                if sr.record["TOWN_ID"] == 274)
    shapely.prepare(town)
    return lambda *square: town.intersects(shapely.box(*square))


def main():
    rest = "--open" in sys.argv
    out, record = (OPEN, "lidar-open-source.json") if rest else (OUT, "lidar-source.json")
    raw = get(SCAN + "ept.json")
    want = keys(json.loads(raw)["bounds"], in_town() if rest else near_buildings())
    if rest:
        have = json.loads((OUT.parent / "blocks.json").read_text())
        want = {k: n for k, n in want.items() if k not in have}
    print(len(want), "blocks,", sum(want.values()), "points", flush=True)
    if "--list" in sys.argv:
        return
    out.mkdir(parents=True, exist_ok=True)

    def block(key):
        path = out / (key + ".laz")
        if not path.is_file():
            part = path.with_suffix(".part")
            part.write_bytes(get(f"{SCAN}ept-data/{key}.laz"))
            part.replace(path)
        data = path.read_bytes()
        return key, hashlib.sha256(data).hexdigest(), len(data)
    with ThreadPoolExecutor(12) as pool:
        got = sorted(pool.map(block, want))
    (ROOT / "data" / record).write_text(json.dumps(dict(
        publisher="U.S. Geological Survey, 3D Elevation Program", project="MA_CentralEastern_2021_B21",
        license="Public domain (USGS)", flown="2021-03-20 to 2021-04-24 (whole project)", url=SCAN + "ept.json",
        ept_sha256=hashlib.sha256(raw).hexdigest(), retrieved=time.strftime("%Y-%m-%d", time.gmtime()),
        blocks=len(got), points=sum(want.values()), bytes=sum(n for *_, n in got),
        digest_rule="SHA-256 over the sorted lines 'key sha256' of every block",
        blocks_sha256=hashlib.sha256("".join(f"{k} {h}\n" for k, h, _ in got).encode()).hexdigest()), indent=1) + "\n")
    if not rest:
        (OUT.parent / "ept.json").write_bytes(raw)
        (OUT.parent / "blocks.json").write_text(json.dumps({k: h for k, h, _ in got}))
    print("All blocks on disk:", round(sum(n for *_, n in got) / 1e9, 2), "GB", flush=True)


if __name__ == "__main__":
    main()
