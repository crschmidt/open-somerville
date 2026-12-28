"""Overlay the City's zoning map on the tax parcels.

    python3 tools/zoning.py

Writes data/zoning-parcels.csv, one row per parcel and district with their shared area, and
data/zoning-validation.json. Every positive overlap is kept, slivers included, and none is chosen
as the only answer. The assessor's own zoning code stays in data/parcels.csv, so the two can be
compared. This is the City's published map, not a legal zoning determination.
"""
import hashlib
import json
import ssl
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import INPUTS, ROOT, checked_in, load  # noqa: E402

SHOWN_PCT = 1.0  # overlaps under this share of a parcel are kept in the table, not shown on the page


def city_layer(name):
    layer = next(l for l in json.loads((ROOT / "city/layers.json").read_text()) if l["name"] == name)
    return layer


def city_file(layer):
    """The bytes of one of the City's files, downloaded once and checked against city/layers.json."""
    path = ROOT / layer["path"]
    if not path.is_file() and (INPUTS / "manifest.json").is_file():
        try:
            raw, source = checked_in(layer["path"])
        except KeyError:  # not one a page is drawn from
            pass
        else:
            assert source == layer["sha256"], f"inputs/ was cut from another edition of {layer['name']}. Run tools/inputs.py"
            return raw
    if not path.is_file():
        import certifi
        path.parent.mkdir(parents=True, exist_ok=True)
        # The City's server needs a newer certificate list than some Python builds carry.
        trust = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(layer["url"], timeout=90, context=trust) as response:
            path.write_bytes(response.read())
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != layer["sha256"]:
        raise SystemExit(f"The City's {layer['name']} file differs from city/layers.json. Review the new edition.")
    return raw


def main():
    cities, massgis, common = load("cities", "massgis", "massgis.common")
    import io
    import zipfile
    import numpy as np
    import shapely
    from shapely.geometry import shape
    from build import cross
    city, town = massgis.town("somerville")
    layer = city_layer("Zoning")
    raw = city_file(layer)
    bundle = zipfile.ZipFile(io.BytesIO(raw))
    files = {e: bundle.read("Zoning" + e) for e in (".shp", ".shx", ".dbf", ".prj")}
    assert all(m in files[".prj"].decode() for m in cities.prj_markers(layer["crs"]))
    r = common.reader(files)
    assert len(r) == layer["rows"]
    zones = [(z["ZONECODE"], z["ZONEDESC"]) for z in r.iterRecords(fields=["ZONECODE", "ZONEDESC"])]
    zgeoms = np.asarray([shapely.make_valid(shape(s.__geo_interface__)) for s in r.iterShapes()], dtype=object)
    pr = common.reader(common.members(common.archive(town.parcel_archive), town.parcels))
    pgeoms, _ = common.shapes(pr, town.parcels, city.grid)
    parcels = common.read_csv(ROOT / town.out / "parcels.csv")
    rows, none, same, other = [], 0, 0, []
    for p, g, hits in zip(parcels, pgeoms, cross(pgeoms, zgeoms)):
        area = {}
        for j, _, sq in hits:
            area[zones[j]] = area.get(zones[j], 0) + sq
        ranked = sorted(area.items(), key=lambda kv: (-kv[1], kv[0]))
        none += not ranked
        for rank, ((code, name), sq) in enumerate(ranked, 1):
            rows.append(dict(snapshot=town.snapshot, parcel_source_row=p["source_row"], loc_id=p["loc_id"], rank=rank,
                             zone_code=code, zone_name=name, intersection_sqft=f"{sq:.2f}",
                             parcel_share_pct=f"{100 * sq / g.area:.4f}"))
        if p["zoning"] and ranked:
            if p["zoning"] == ranked[0][0][0]:
                same += 1
            else:
                other.append((p["zoning"], ranked[0][0][0]))
    digest = common.write_csv(ROOT / town.out / "zoning-parcels.csv", rows)
    pairs = {}
    for a, b in other:
        pairs[f"{a} in the assessor table, {b} on the map"] = pairs.get(f"{a} in the assessor table, {b} on the map", 0) + 1
    checks = dict(snapshot=town.snapshot, source=layer["page"], source_sha256=layer["sha256"], edition=layer["edition"],
                  license=layer["license"], parcels=len(parcels), rows=len(rows), parcels_outside_every_district=none,
                  assessor_code_equals_largest_district=same, assessor_code_differs=len(other),
                  most_common_differences=dict(sorted(pairs.items(), key=lambda kv: -kv[1])[:12]),
                  file_sha256={"zoning-parcels.csv": digest})
    common.write_json(ROOT / town.out / "zoning-validation.json", checks)
    print(checks)


if __name__ == "__main__":
    main()
