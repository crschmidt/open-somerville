"""Build the tables in data/, and the atlas and parcel map pages from them.

    python3 tools/make.py --data   # the tables, from sources/; heights are used when data/lidar-heights.csv exists
    python3 tools/make.py          # the pages, from the tables and inputs/. Run tools/walk.py first: the atlas links to it and draws its base shapes and finished models

The shared code does the building. This file gives the order and the three things only
Somerville has: the City's building outlines, its zoning map, and heights measured from the laser scan.
"""
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT, load  # noqa: E402
import heights  # noqa: E402
import outlines  # noqa: E402
import parcel_map  # noqa: E402
import zoning  # noqa: E402

METHOD = ("Measured from the USGS laser scan flown in spring 2021: the 99th percentile of building returns above "
          "the ground beside the outline. The scan is older than any building finished since.")


def step(module, *args):
    """Run a shared module's own command for Somerville."""
    sys.argv = [module.__name__, "--city", "somerville", *args]
    print("==", module.__name__, flush=True)
    module.main()


def tables():
    outlines.use()
    massgis, parcels, overlaps = load("massgis", "massgis.parcels", "massgis.overlaps")
    city, town = massgis.town("somerville")
    step(parcels)
    measured = (ROOT / "data/lidar-heights.csv").is_file()
    print("== outlines", flush=True)
    outlines.build(city, town, heights=heights.join if measured else
                     lambda *_: dict(lidar_heights="none yet: data/lidar-heights.csv is missing"))
    step(overlaps)
    print("== zoning", flush=True)
    zoning.main()


def shapes(origin):
    """What the atlas needs to load the Walk's packed base shapes by map tile, and {row: which tile} for those that have one.

    The page starts with plain blocks and asks for a tile's file, data/walk/shapes/<i>_<j>.json.gz, when it is zoomed in on it."""
    manifest = ROOT / "data/walk/manifest.json"
    walk = json.loads(manifest.read_text()) if manifest.is_file() else {}
    if not walk.get("shapes"):
        return None, {}
    listed, rows = walk["shapes"], {}
    for n, tile in enumerate(listed["tiles"]):
        rows |= dict.fromkeys(json.loads(gzip.decompress((ROOT / listed["path"] / tile["file"]).read_bytes()))["rows"], n)
    assert len(rows) == listed["count"], "data/walk/shapes differs from its manifest. Run tools/walk.py --models"
    return dict(path=listed["path"], count=len(rows), tile_ft=walk["tile_ft"], shift=[round(a - b, 2) for a, b in zip(walk["origin"], origin)],
                tiles=[[*t["tile"], t["file"], t["sha256"][:12]] for t in listed["tiles"]]), rows


def models(origin, simple):
    """The Walk's packed finished models by building row, for the atlas, but those in simple, which it draws from their base shape.

    Tones say how a part differs from the building's height color: 1 as it is, less for darker, over 1 for lighter."""
    import numpy as np
    folder = ROOT / "data/walk/models"
    if not (folder / "index.json").is_file():
        return {}
    walk = json.loads((ROOT / "data/walk/manifest.json").read_text())["origin"]
    out = {}
    for row, e in json.loads((folder / "index.json").read_text())["rows"].items():
        if row in simple:
            continue
        raw = (folder / f"{row}.bin").read_bytes()
        n, corners = e["vertices"], sum(g[2] for g in e["groups"]) * 3
        v = np.frombuffer(raw, "<i2", n * 3)
        at = -(-n * 6 // 4) * 4
        f = np.frombuffer(raw, "<u4", corners, at)
        glass = np.frombuffer(raw, "<f4", e["panes"] * 7, at + corners * 4).reshape(-1, 7)
        assert at + corners * 4 + glass.nbytes == len(raw) and f.max() < n, f"model {row} is not packed as expected"
        parts, start = [], 0
        for kind, paint, count, _source in e["groups"]:
            bright = np.dot([int(paint[i:i + 2], 16) / 255 for i in (1, 3, 5)], [.299, .587, .114])
            parts.append([1 if kind != "paint" else 1.4 if bright > .6 else .7, f[start:start + count * 3].tolist()])
            start += count * 3
        basis = e["basis"]
        out[row] = dict(at=[round(o + w - a, 2) for o, w, a in zip(e["origin"], walk, origin)],
                        v=np.round(v * (100 / e["scale"])).astype(int).tolist(), parts=parts,
                        glass=[[round(float(x), 2) for x in p] for p in glass],
                        note=f"Finished model from the laser scan and photos. {basis.get('guess', 0)} of its {sum(basis.values())} parts are guesses. "
                             "Colors show height, not paint.")
    return out


def trees(origin):
    """Tree crowns from data/walk/green/canopy.json.gz, packed as flat [east, north, width, ...] in tenths of a foot."""
    path = ROOT / "data/walk/green/canopy.json.gz"
    if not path.is_file():
        return None, []
    with gzip.open(path) as stream:
        doc = json.load(stream)
    assert doc["unit"] == "0.1 US survey foot" and doc["fields"][:4] == ["east", "north", "height", "crown"], "unexpected canopy.json.gz format"
    dx = round((doc["origin"][0] - origin[0]) * 10)
    dy = round((doc["origin"][1] - origin[1]) * 10)
    crowns = [v for r in doc["rows"] for v in (r[0] + dx, r[1] + dy, r[3])]
    info = dict(count=len(doc["rows"]), credit=doc["credit"], source=doc["source"], license=doc["license"],
                flown=doc["flown"], season=doc["season"], limits=doc["limits"])
    return info, crowns


def pages():
    outlines.use()
    common, massgis, atlas = load("massgis.common", "massgis", "massgis.atlas")
    city, town = massgis.town("somerville")
    measured = (ROOT / "data/lidar-heights.csv").is_file()
    print("== atlas", flush=True)
    data = atlas.assemble(city, town)
    meta = data["meta"]
    addresses = {int(r["source_row"]): r["city_address"] for r in common.read_csv(ROOT / "data/outlines.csv")}
    for b in data["b"]:
        b.append(addresses[b[0]])
    settings = json.loads((ROOT / "city/walk.json").read_text())["outlines"]
    meta["structures_from"], meta["outlines"] = settings["from"], settings["types"]
    meta["outline_note"] = settings["note"]
    if measured:
        n = meta["counts"]["heights"]
        meta["heights"] = dict(
            basis="99th percentile of building returns above nearby ground", credit="the USGS 2021 lidar survey",
            note=METHOD, warning=None, terms="Public domain.",
            rule="A structure the method could not measure is drawn flat.",
            summary=f"{n:,} of {meta['counts']['structures']:,} structures have a height.", retrieved="2026-12-28",
            url="https://www.usgs.gov/3d-elevation-program")
    layer = zoning.city_layer("Zoning")
    drawn = zoning.city_layer("Buildings")
    meta["sources"].insert(1, dict(name="Buildings, City of Somerville", url=drawn["page"], modified=outlines.EDITION,
                                   retrieved=drawn["retrieved"][:10], credit="Public domain."))
    meta["sources"].append(dict(name=f"{layer['title']}, City of Somerville", url=layer["page"], modified="2025-04-04",
                                retrieved=layer["retrieved"][:10],
                                credit="Public domain. Amended through December 12, 2024. Not a legal zoning determination."))
    shown = {}
    for r in common.read_csv(ROOT / "data/zoning-parcels.csv"):
        if float(r["parcel_share_pct"]) >= zoning.SHOWN_PCT:
            shown.setdefault(int(r["parcel_source_row"]), []).append(
                [r["zone_code"], r["zone_name"], round(float(r["parcel_share_pct"]), 1)])
    for i, p in enumerate(data["p"], 1):
        p.append(shown.get(i))
    listed, tile = shapes(meta["origin"])
    if listed:
        meta["shapes"] = listed
        data["t"] = [tile.get(str(b[0]), -1) for b in data["b"]]
    data["m"] = models(meta["origin"], tile)
    canopy, crowns = trees(meta["origin"])
    if canopy:
        meta["trees"] = canopy
        data["c"] = crowns
    path, raw = atlas.page(data, town)
    common.write_json(ROOT / "data/atlas-validation.json", dict(
        snapshot=town.snapshot, page=town.page, counts=meta["counts"], shapes=len(tile), shape_tiles=[t[2:] for t in listed["tiles"]] if listed else [], models=len(data["m"]), trees=len(crowns) // 3, data_bytes=raw,
        page_sha256=common.sha256(path.read_bytes())))
    print(town.page, path.stat().st_size, "bytes", meta["counts"])
    print("== parcel map", flush=True)
    print("map/", parcel_map.build(meta, addresses))


if __name__ == "__main__":
    tables() if "--data" in sys.argv else pages()
