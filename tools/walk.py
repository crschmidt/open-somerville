"""Build the Walk: its street, ground and transit data, then the tiles and the page in walk/.

    python3 tools/walk.py --fetch     # once: the ground raster (the other downloads are in docs/SOURCES.md)
    python3 tools/walk.py --data      # data/osm/, data/layers/, data/paving.json.gz and the shop names, from sources/
    python3 tools/walk.py             # the tiles, models and page, from what is checked in
    python3 tools/walk.py --models    # only the finished building models and base shapes, after a change in models/
    python3 tools/walk.py --scenes    # only the list of street models in scenes/, after a change there
    python3 tools/walk.py --page      # only the page, after a change to city/walk.json

The builders and the page's code are Medford's, from the shared code with patch 0003. This file gives
them Somerville's settings and the order. Everything in walk/ and data/walk/ is built. Never edit it.
Only the shop names and tree crowns in data/walk/ are checked in, because they come from downloads.
"""
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ENGINE, ROOT, load  # noqa: E402
sys.path.insert(1, str(ROOT / "models"))
import shape_tiles  # noqa: E402
import outlines  # noqa: E402
import paving  # noqa: E402

CITY = json.loads((ROOT / "city/walk.json").read_text())
RASTER = ROOT / "sources/terrain/dem.bsq"
FEED = ROOT / "sources/mbta/MBTA_GTFS.zip"
LAYERS = ROOT / "data/layers"
BASIS = "99th percentile of USGS 2021 laser scan returns on the building, above the ground beside it"


def settings():
    """Point the shared builders at Somerville. Must run before a builder is imported."""
    outlines.use()
    streets, sources, walk = load("medford_streets", "medford_streets.sources", "medford_walk")
    o = CITY["osm"]
    streets.TOWN, streets.OSM_OUT = "somerville", ROOT / "data/osm"
    sources.OSM_SOURCE_ID, sources.OSM_RAW, sources.OSM_SHA256 = o["id"], ROOT / o["path"], o["sha256"]
    sources.OSM_TIMESTAMP, sources.OSM_RETRIEVED, sources.OSM_ELEMENTS = o["timestamp"], o["retrieved"], o["elements"]
    sources.OSM_BOUNDARY_RELATION, sources.OSM_QUERY, sources.OSM_TOWN = o["boundary_relation"], o["query"], CITY["name"]
    sources.OSM_PLACES = tuple((key, name, [(kind, n)]) for key, name, kind, n in CITY["places"])
    walk.TOWN, walk.DATA, walk.OUT = "somerville", CITY["data"], ROOT / "data/walk"
    walk.HEIGHTS = "data/walk/heights.csv"
    walk.PAVING = "data/paving.json.gz"
    walk.START = dict(place=CITY["start"]["key"], heading_deg=CITY["heading"], eye_ft=5.5)


def run(module, *args, city=True):
    """Run a shared module's own command."""
    sys.argv = [module.__name__, *args, *(["--city", "somerville"] if city else [])]
    print("==", module.__name__, flush=True)
    module.main()


def ground_and_transit():
    terrain, boundary, shapes, bus, cities = load("layers.terrain", "layers.boundary", "layers.shapes", "layers.bus", "cities")
    LAYERS.mkdir(parents=True, exist_ok=True)
    retrieved = CITY["osm"]["retrieved"]
    run(terrain, str(RASTER), "--write", "--date", retrieved, "--bridges", str(ROOT / "data/osm"))
    run(boundary)
    shapes.use(cities.load("somerville"))
    outline = LAYERS / "boundary.geojson"
    print("== rail and bus", flush=True)
    rail = shapes.build(FEED, outline, checked=retrieved)
    was = "rail-depth.json in the same folder gives the MassGIS grade along each rapid transit shape. "
    assert was in rail["meaning"]
    rail["meaning"] = rail["meaning"].replace(was, "The Red Line is underground through Somerville. ")
    lines = bus.build(FEED, outline, checked=retrieved)
    for name, data in (("service-shapes", rail), ("bus-routes", lines)):
        (LAYERS / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(shapes.summary(rail))
    print([s["name"] for s in rail["stations"]], len(lines["routes"]), "bus routes,", len(lines["stops"]), "stops")


def tiles():
    build, fronts, ground, feel, skyline = load(*(f"medford_walk.{m}" for m in ("build", "fronts", "ground", "feel", "skyline")))
    print("== tiles", flush=True)
    files = build.assemble(city_on=False)
    out, n = io.StringIO(), 0
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["source_row", "struct_id", "height_ft"])
    with (ROOT / "data/lidar-heights.csv").open(newline="") as stream:
        for r in csv.DictReader(stream):
            if r["height_ft"]:
                n += 1
                w.writerow([r["source_row"], r["struct_id"], f"{float(r['height_ft']):.1f}"])
    files["heights.csv"] = out.getvalue().encode()
    manifest = json.loads(files["manifest.json"])
    manifest["heights"] = dict(path="data/walk/heights.csv", sha256=hashlib.sha256(files["heights.csv"]).hexdigest(),
                               bytes=len(files["heights.csv"]), count=n, basis=BASIS, credit="USGS 3DEP laser scan, 2021")
    files["manifest.json"] = (json.dumps(manifest, indent=1, ensure_ascii=False) + "\n").encode()
    build.write(files)
    for m in (fronts, ground, feel, skyline):
        m.OUT.parent.mkdir(parents=True, exist_ok=True)
        m.main([])


def street_layers():
    """Name data/street-layers/ (tools/street_layers.py) in the manifest. The Walk reads it only when someone switches a layer on."""
    path, index = ROOT / "data/walk/manifest.json", ROOT / "data/street-layers/index.json"
    manifest, text = json.loads(path.read_text()), index.read_bytes()
    about = json.loads(text)
    manifest["streetLayers"] = dict(path="data/street-layers/index.json", sha256=hashlib.sha256(text).hexdigest(), bytes=len(text),
                                    count=about["count"], credit=about["credit"], edition=about["source"]["edition"])
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print("== street layers", about["count"], "things in", len(about["tiles"]), "tiles", flush=True)


def models():
    """data/walk/models/ and data/walk/shapes/: the finished models and the measured base shapes in models/, packed and
    named in the manifest when there are any. The shapes are one file for each tile."""
    subprocess.run([sys.executable, str(ROOT / "models/rebuild.py")], check=True, cwd=ROOT)  # models/glb/, from the records
    packer, shaper = load("medford_walk.models", "medford_walk.shapes")
    path = ROOT / "data/walk/manifest.json"
    manifest = json.loads(path.read_text())
    folder = ROOT / "data/walk/models"
    index = packer.pack(ROOT / "models/specs", ROOT / "models/glb", folder, ROOT / "data/walk/tiles", manifest["origin"], manifest["snapshot"])
    manifest.pop("models", None)
    if index["rows"]:
        text = (folder / "index.json").read_bytes()
        manifest["models"] = dict(path="data/walk/models/index.json", sha256=hashlib.sha256(text).hexdigest(),
                                  bytes=len(text), count=len(index["rows"]))
    shapes = shaper.pack(shape_tiles.stored(), ROOT / "data/walk/shapes", ROOT / "data/walk/tiles", manifest["origin"], manifest["snapshot"])
    manifest.pop("shapes", None)
    count = sum(t["count"] for t in shapes)
    if shapes:
        manifest["shapes"] = dict(path="data/walk/shapes", count=count, bytes=sum(t["bytes"] for t in shapes), tiles=shapes)
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print("== models", len(index["rows"]), "and base shapes", count, "in", len(shapes), "tiles", flush=True)


def scenes():
    """The street models in scenes/, named in the manifest when there are any. The Walk loads each file from there when someone comes near."""
    path = ROOT / "data/walk/manifest.json"
    manifest = json.loads(path.read_text())
    manifest.pop("scenes", None)
    keep = ("name", "sha256", "bytes", "at", "turn", "scale", "credit", "about", "rows", "outline", "open", "solids")
    records = [json.loads(p.read_text()) for p in sorted((ROOT / "scenes").glob("*.json"))]
    if records:
        manifest["scenes"] = [dict(path=f"scenes/{r['file']}", **{k: r[k] for k in keep}) for r in records]
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print("== street models", [r["name"] for r in records], flush=True)


def page():
    """walk/: Medford's page with Somerville's words, its styles, the bundled code and the files it loads."""
    out = ROOT / "walk"
    source = ENGINE / "medford/walk"
    (out / "assets").mkdir(parents=True, exist_ok=True)
    text = (source / "index.html").read_text()

    def sub(a, b, count=1):
        nonlocal text
        assert text.count(a) == count, f"The shared page changed: {a!r} is there {text.count(a)} times, not {count}"
        text = text.replace(a, b)
    lines = text.splitlines(keepends=True)
    text = "".join(line for line in lines if 'property="og:' not in line and 'name="twitter:' not in line)
    start, end = text.index("Structures are drawn from MassGIS outlines."), text.index("Transit lines and stations are approximate.")
    text = text[:start] + ("Structures are drawn from the City's 2024 outlines, with some from MassGIS. Heights were measured from the 2021 USGS "
                           "laser scan, so a newer building has no height or a wrong one. A street or path that is not drawn is not mapped, which says "
                           "nothing about the ground. Paved ground on private lots is the City's map of hard surfaces, which does not say "
                           "what each one is and can be years old. Tree crowns were found in the same scan. ") + text[end:]
    sub('href="README.md"', 'href="../docs/SOURCES.md"')
    sub("../home/mark.svg", "data:,")
    sub("City of Medford layers", "City of Somerville layers")
    sub("../index.html", "../atlas.html", 2)
    text = text.replace("Medford", "Somerville")
    assert "medford" not in text.lower(), "a Medford name is left in walk/index.html"
    (out / "walk.css").write_text((source / "walk.css").read_text())
    for folder in ("audio/sfx", "tour/traffic"):
        shutil.copytree(ENGINE / folder, out / "assets" / folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.py", "*.mjs"))
    keep = {k: CITY[k] for k in ("key", "name", "root", "assets", "data", "origin", "start", "map", "mapName", "cityLayers", "outlines", "paving", "tunnels", "views")}
    subprocess.run(["node", str(ROOT / "tools/bundle_walk.mjs"), str(ENGINE), str(out / "app.js"), json.dumps(keep)], check=True)
    digest = hashlib.sha256((out / "app.js").read_bytes()).hexdigest()[:12]
    head, tail = text.split("app.js?v=", 1)
    (out / "index.html").write_text(head + "app.js?v=" + digest + tail[tail.index('"'):])
    print("walk/app.js", (out / "app.js").stat().st_size, "bytes")


def main():
    if "--fetch" in sys.argv:
        terrain, cities = load("layers.terrain", "cities")
        terrain.use(cities.load("somerville"))
        RASTER.parent.mkdir(parents=True, exist_ok=True)
        terrain.fetch(RASTER)
        return
    if "--models" in sys.argv:
        return models()
    if "--scenes" in sys.argv:
        return scenes()
    if "--data" in sys.argv:
        settings()
        osm, signs = load("medford_streets.osm", "medford_walk.signs")
        print("== streets", flush=True)
        osm.build()
        ground_and_transit()
        paving.data()
        signs.OUT.parent.mkdir(parents=True, exist_ok=True)
        signs.main([])
        return
    if "--page" not in sys.argv:
        settings()
        tiles()
        street_layers()
        models()
        scenes()
        check, = load("medford_walk.check")
        print("== check", check.check(ROOT / "data/walk", expect_city=False), flush=True)
    page()


if __name__ == "__main__":
    main()
