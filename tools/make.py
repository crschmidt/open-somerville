"""Build the tables in data/, and the atlas and parcel map pages from them.

    python3 tools/make.py --data   # the tables, from sources/; heights are used when data/lidar-heights.csv exists
    python3 tools/make.py          # the pages, from the tables and inputs/. Run tools/walk.py first, so the atlas links to it

The shared code does the building. This file gives the order and the three things only
Somerville has: the City's building outlines, its zoning map, and heights measured from the laser scan.
"""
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
    path, raw = atlas.page(data, town)
    common.write_json(ROOT / "data/atlas-validation.json", dict(
        snapshot=town.snapshot, page=town.page, counts=meta["counts"], data_bytes=raw,
        page_sha256=common.sha256(path.read_bytes())))
    print(town.page, path.stat().st_size, "bytes", meta["counts"])
    print("== parcel map", flush=True)
    print("map/", parcel_map.build(meta, addresses))


if __name__ == "__main__":
    tables() if "--data" in sys.argv else pages()
