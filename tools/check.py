"""Check the data and the built pages against each other. Standard library only, no downloads.

    python3 tools/check.py        # after tools/build.py, which also runs it
"""
import base64
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PERSONAL = ("own", "price", "ls_date", "ls_book", "ls_page", "reg_id", "_val", "phone", "email")


def rows(name):
    with (DATA / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def refs(value):
    """Every file the Walk's manifest names, with its digest."""
    if isinstance(value, dict):
        if "path" in value and "sha256" in value:
            yield value["path"], value["sha256"]
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from refs(item)


def walk(footprints, heights):
    """The Walk's files match its manifest, and its page is Somerville's. Returns the crown and tile counts."""
    manifest = json.loads((DATA / "walk/manifest.json").read_text())
    named = [*refs(manifest), *((f"data/walk/{t['file']}", t["sha256"]) for t in manifest["tiles"])]
    for name, digest in named:
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, f"{name} differs from the Walk's manifest"
    on_disk = {p.relative_to(DATA / "walk").as_posix() for p in (DATA / "walk/tiles").glob("*")}
    assert on_disk == {t["file"] for t in manifest["tiles"]}, "data/walk/tiles/ differs from the manifest"
    assert manifest["city"] is None and manifest["counts"]["buildings"] == len(footprints)
    drawn = {r["source_row"]: float(r["height_ft"]) for r in rows("walk/heights.csv") if r["height_ft"]}
    known = {f["source_row"]: float(f["height_ft"]) for f in footprints if f["height_ft"]}
    assert drawn.keys() == known.keys() and len(drawn) == manifest["heights"]["count"] == heights
    assert all(abs(drawn[k] - known[k]) < 0.06 for k in known), "the Walk's heights differ from footprints.csv"
    with gzip.open(DATA / "walk/green/canopy.json.gz") as stream:
        canopy = json.load(stream)
    assert not canopy["missing"] and canopy["origin"] == manifest["origin"]
    page, code = (ROOT / "walk/index.html").read_text(), (ROOT / "walk/app.js").read_bytes()
    assert "medford" not in page.lower(), "walk/index.html names Medford"
    assert f"app.js?v={hashlib.sha256(code).hexdigest()[:12]}" in page, "walk/index.html loads another app.js"
    return len(canopy["rows"]), len(manifest["tiles"])


def models(footprints):
    """Every finished building model belongs to a current building and is the one the Walk was given. Returns how many."""
    home, manifest = ROOT / "models", json.loads((DATA / "walk/manifest.json").read_text())
    saved = {p.stem: p for p in (home / "specs").glob("*.json")}
    index = json.loads((DATA / "walk/models/index.json").read_text())
    again = "Run tools/walk.py --models"
    assert index["snapshot"] == manifest["snapshot"] and index["rows"].keys() == saved.keys(), f"the Walk has other models than models/specs/. {again}"
    assert manifest.get("models", {}).get("count", 0) == len(saved), f"the Walk's manifest counts other models. {again}"
    assert {p.stem for p in (DATA / "walk/models").glob("*.bin")} == saved.keys(), f"data/walk/models/ differs from its index. {again}"
    ids = {f["source_row"]: f["struct_id"] for f in footprints}
    for row, path in saved.items():
        entry, record = index["rows"][row], json.loads(path.read_text())
        assert str(record["row"]) == row and record["struct_id"] == ids.get(row) == entry["id"], f"{path.name} is not of a current building"
        for file, digest in ((path, entry["record_sha256"]), (home / "glb" / f"{row}.glb", entry["glb_sha256"])):
            assert hashlib.sha256(file.read_bytes()).hexdigest() == digest, f"{file.name} changed. {again}"
        packed = (DATA / "walk/models" / f"{row}.bin").read_bytes()
        assert entry["file"].endswith(hashlib.sha256(packed).hexdigest()[:12]), f"{row}.bin differs from its index. {again}"
    photos = [p for p in home.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".heic")]
    assert not photos, f"photos stay out of models/: {photos[0].name if photos else ''}"
    return len(saved)


def shapes(footprints):
    """Every measured base shape belongs to a current building, and the Walk and the atlas have it. Returns how many."""
    home, manifest = ROOT / "models", json.loads((DATA / "walk/manifest.json").read_text())
    saved = {p.stem: json.loads(p.read_text()) for p in (home / "shapes").glob("*.json")}
    again = "Run tools/walk.py --models"
    assert manifest.get("shapes", {}).get("count", 0) == len(saved), f"the Walk has other base shapes than models/shapes/. {again}"
    atlas = json.loads((DATA / "atlas-validation.json").read_text())
    finished = len({p.stem for p in (home / "specs").glob("*.json")} - saved.keys())  # the atlas draws a shape before a model
    assert (atlas.get("shapes"), atlas.get("models")) == (len(saved), finished), "the atlas has other shapes or models than models/. Run tools/make.py"
    if not saved:
        return 0
    drawn = json.loads((DATA / "walk/shapes.json").read_text())
    ids = {f["source_row"]: f["struct_id"] for f in footprints}
    assert drawn["snapshot"] == manifest["snapshot"] and drawn["rows"].keys() == saved.keys(), f"the Walk has other base shapes than models/shapes/. {again}"
    for row, record in saved.items():
        assert str(record["row"]) == row and record["struct_id"] == ids.get(row) == drawn["rows"][row]["id"], f"models/shapes/{row}.json is not of a current building"
        assert record["snapshot"] == manifest["snapshot"] and len(record["roof"]) == len(drawn["rows"][row]["roof"]), f"models/shapes/{row}.json changed. {again}"
    return len(saved)


def parcel_map(parcels, footprints):
    """The flat map holds the same parcels, buildings and heights as the tables."""
    text = (ROOT / "map/data.js").read_text(encoding="utf-8")
    data = json.loads(gzip.decompress(base64.b64decode(re.search(r'= "([^"]+)";', text)[1])))
    assert [p[0] for p in data["p"]] == [p["loc_id"] for p in parcels], "map/data.js has other parcels"
    assert [(str(b[0]), b[1], b[5]) for b in data["b"]] == [
        (f["source_row"], f["struct_id"], float(f["height_ft"]) if f["height_ft"] else None) for f in footprints], \
        "map/data.js has other buildings or heights"
    assert "medford" not in (ROOT / "map/index.html").read_text().lower(), "map/index.html names Medford"


def streets():
    """The street map's sidewalk colors come from the same extract as its streets."""
    extract = json.loads((DATA / "osm/manifest.json").read_text())["extract_timestamp"]
    coverage = json.loads((DATA / "osm/sidewalk-coverage.json").read_text())
    assert coverage["extract_timestamp"] == extract and coverage["summary"]["names"] == len(coverage["streets"])
    assert all("medford" not in p.read_text().lower() for p in (ROOT / "streets").iterdir()), "streets/ names Medford"


def transit():
    """The transit map holds the layer files as they are, and the Red Line is underground all the way."""
    text = (ROOT / "transit/data.js").read_text()
    data = json.loads(text[text.index("{"):text.rindex(";")])
    for f in data["meta"]["files"].values():
        assert hashlib.sha256((ROOT / f["path"]).read_bytes()).hexdigest() == f["sha256"], f"{f['path']} differs from transit/data.js"
    grades = {r["id"]: {g for s in r["shapes"] for g in s["grade"] or []} for r in data["rail"]}
    assert grades["Red"] == {7} and all(None not in g for g in grades.values()), "a stretch of rail has no grade"
    assert all("medford" not in (ROOT / "transit" / n).read_text().lower() for n in ("index.html", "app.js")), "transit/ names Medford"


def inputs():
    """inputs/ holds what its manifest says, cut from the editions city/ names, and never the assessor table."""
    home, editions = ROOT / "inputs", (ROOT / "city/somerville.py").read_text() + (ROOT / "city/layers.json").read_text()
    manifest = json.loads((home / "manifest.json").read_text())
    assert {p.name for p in home.iterdir()} == {"manifest.json", *(e["file"] for e in manifest.values())}, "inputs/ has other files than its manifest"
    for entry in manifest.values():
        assert hashlib.sha256((home / entry["file"]).read_bytes()).hexdigest() == entry["sha256"], f"inputs/{entry['file']} differs from its manifest"
        assert entry["source_sha256"] in editions, f"inputs/{entry['file']} is from another edition. Run tools/inputs.py"
        with zipfile.ZipFile(home / entry["file"]) as z:
            assert z.namelist() == entry["members"] and not any("assess" in n.lower() for n in z.namelist())


def main():
    inputs()
    for path in sorted(DATA.glob("*-validation.json")):
        checks = json.loads(path.read_text())
        for name, digest in checks.get("file_sha256", {}).items():
            assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest, f"{name} differs from {path.name}"
    atlas = json.loads((DATA / "atlas-validation.json").read_text())
    page = (ROOT / atlas["page"]).read_bytes()
    assert hashlib.sha256(page).hexdigest() == atlas["page_sha256"], "atlas.html differs from its record"
    parcels, footprints, zoning = rows("parcels.csv"), rows("footprints.csv"), rows("zoning-parcels.csv")
    heights = sum(bool(f["height_ft"]) for f in footprints)
    assert atlas["counts"] == dict(parcels=len(parcels), structures=len(footprints), heights=heights)
    lidar = rows("lidar-heights.csv")
    assert [(r["source_row"], r["struct_id"]) for r in lidar] == [(f["source_row"], f["struct_id"]) for f in footprints]
    assert sum(bool(r["height_ft"]) for r in lidar) == heights
    drawn = rows("outlines.csv")
    assert [(r["source_row"], r["struct_id"]) for r in drawn if r["used"] == "yes"] == [
        (f["source_row"], f["struct_id"]) for f in footprints], "footprints.csv is not the outlines marked as used"
    assert len({r["source_row"] for r in drawn}) == len(drawn) and all(r["reason"] for r in drawn)
    ids = {p["loc_id"] for p in parcels}
    assert len(ids) == len(parcels) and {z["loc_id"] for z in zoning} <= ids
    for path in DATA.glob("*.csv"):
        with path.open(newline="", encoding="utf-8") as stream:
            for field in next(csv.reader(stream)):
                assert not any(p == field.lower() or (p != "own" and p in field.lower()) or field.lower().startswith("own")
                               for p in PERSONAL), f"{path.name} has a personal field: {field}"
    parcel_map(parcels, footprints)
    streets()
    transit()
    crowns, walk_tiles = walk(footprints, heights)
    modeled, measured = models(footprints), shapes(footprints)
    home = (ROOT / "index.html").read_text()
    for n in (len(parcels), len(footprints), heights, crowns):
        assert f"{n:,}" in home, f"index.html does not say {n:,}"
    for path in (ROOT / "index.html", *ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), ROOT / "walk/index.html"):
        for link in re.findall(r'href="([^":#]+)"|\]\(([^):#]+)\)', path.read_text()):
            target = link[0] or link[1]
            assert (path.parent / target).exists(), f"{path.name} links to {target}, which is missing"
    print(f"Open Somerville checks passed: {len(parcels):,} parcels, {len(footprints):,} buildings, {heights:,} heights, "
          f"{len(zoning):,} zoning overlaps, {walk_tiles} Walk tiles, {crowns:,} tree crowns, {modeled:,} building models, {measured:,} base shapes.")


if __name__ == "__main__":
    main()
