"""One building layer from two sets of outlines: the City's 2024 set, and MassGIS where it adds something.

    python3 tools/outlines.py        # print the counts; tools/make.py --data writes the tables

The rule, in order:
  1. The City's outline is used wherever it draws a building in the city.
  2. A state outline from photos newer than the City's file is used where the two disagree. The City
     outlines it contradicts are left out. If the City's outline is the larger and the state's other
     outlines fill it, the state outline is only a part of that building, and the City's stays.
     Where a City outline is left out, the older state outlines it covered come back.
  3. Where the City draws nothing, a state outline the state added after its 2011 base set is kept,
     because the City's file leaves out some buildings that stand. One from 2011 or before is left out.
Every outline of both sets gets a row in data/outlines.csv saying whether it is used, and why.

A row is a source and a number. State outlines keep their row in the state file. City outlines are
100000 plus their row in the City file, so the two never meet. STRUCT_ID is the state's own; the
City's file has none, so its outlines are called city-<row>.
"""
from collections import Counter
from functools import lru_cache
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT, load  # noqa: E402
from zoning import city_file, city_layer  # noqa: E402

CITY_ROW = 100000
CITY_TYPE = "CITY_OUTLINE"
EDITION = "2024-07-05"
STATE_ROWS = 14606          # state outlines counted in Somerville
SAME = 0.5                  # shared area over joint area: the two sets draw the same building
MOSTLY = 0.5                # share of one outline inside another
TOUCH = 0.1                 # below this share two outlines are neighbours, not rivals
_state_load = None


def address(rec):
    pairs = [(rec["AddNum" + n].strip(), rec["Street" + n].strip()) for n in ("", "2", "3")]
    return "; ".join(f"{a} {b}".strip() for a, b in pairs if b)


@lru_cache(1)
def merged():
    """(field names, used rows, excluded state rows, used polygons, a row for every outline)."""
    common, massgis, structures = load("massgis.common", "massgis", "massgis.structures")
    import io
    import zipfile
    import numpy as np
    import shapely
    from shapely.geometry import shape
    city, town = massgis.town("somerville")
    names, state, excluded, sg = (_state_load or structures.load)(city, town)
    assert len(state) == STATE_ROWS
    layer = city_layer("Buildings")
    bundle = zipfile.ZipFile(io.BytesIO(city_file(layer)))
    r = common.reader({e: bundle.read("Buildings" + e) for e in (".shp", ".shx", ".dbf", ".prj")})
    raw = [shape(s.__geo_interface__) for s in r.iterShapes()]
    recs = [x.as_dict() for x in r.iterRecords()]
    assert len(raw) == layer["rows"]
    cg = np.asarray([g if g.is_valid else shapely.make_valid(g) for g in raw], dtype=object)
    br = common.reader(common.members(common.archive(town.boundary_archive), town.boundary))
    ids = [x["TOWN_ID"] for x in br.iterRecords(fields=["TOWN_ID"])]
    line = common.shapes(br, town.boundary, city.grid)[0][ids.index(town.town_id)]
    inside = shapely.area(shapely.intersection(cg, line)) / shapely.area(cg) >= MOSTLY

    area_s, area_c = shapely.area(sg), shapely.area(cg)
    of_s, of_c = [{} for _ in sg], [{} for _ in cg]       # overlapping outlines: {other: shared area}
    js, cs = shapely.STRtree(cg).query(sg, predicate="intersects")
    for j, c, a in zip(js, cs, shapely.area(shapely.intersection(sg[js], cg[cs]))):
        if inside[c] and a > 0:
            of_s[j][c], of_c[c][j] = a, a
    cover_s = [min(1, sum(h.values()) / area_s[j]) for j, h in enumerate(of_s)]
    cover_c = [min(1, sum(h.values()) / area_c[c]) for c, h in enumerate(of_c)]

    use_c = {c: "City outline" for c in np.where(inside)[0]}
    out_c = {c: "mostly outside the city line" for c in np.where(~inside)[0]}
    use_s, out_s = {}, {}
    # The newest state outlines first: they decide which City outlines the rest are compared with.
    for j, s in sorted(enumerate(state), key=lambda t: t[1]["imagery_date"][:7] <= EDITION[:7]):
        rivals = {c: a for c, a in of_s[j].items() if max(a / area_s[j], a / area_c[c]) >= TOUCH}
        newer = s["imagery_date"][:7] > EDITION[:7]
        if rivals and not newer and all(c in out_c for c in rivals):
            use_s[j] = "beside a newer state outline, where the City's outline is set aside"
            continue
        if not rivals or cover_s[j] < TOUCH and not newer:
            if s["imagery_date"][:4] > "2011":
                use_s[j] = "the City draws no building here, and the state added this one after 2011"
            else:
                out_s[j] = "the City draws no building here, and this outline is from 2011 or before"
        elif not newer:
            out_s[j] = "the City's outline is used here"
        elif max(a / (area_s[j] + area_c[c] - a) for c, a in rivals.items()) >= SAME:
            out_s[j] = "the City's outline shows the same building"
        elif any(a / area_s[j] >= MOSTLY and a / area_c[c] < MOSTLY and cover_c[c] >= MOSTLY for c, a in rivals.items()):
            out_s[j] = "part of a larger building in the City's outlines"
        else:
            use_s[j] = "drawn from photos newer than the City's file, which shows something else"
            for c, a in rivals.items():
                if a / area_c[c] >= MOSTLY or cover_c[c] < MOSTLY:
                    use_c.pop(c, None)
                    out_c[c] = f"a newer state outline (row {s['source_row']}) shows something else"

    def other(hits, area, name):
        best = sorted(hits.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        return "|".join(f"{name(k)}:{100 * a / area:.0f}" for k, a in best if a / area >= 0.01)
    rows, kept, geoms = [], [], []
    for j, s in enumerate(state):
        rows.append(dict(snapshot=town.snapshot, source_row=s["source_row"], struct_id=s["struct_id"], publisher="MassGIS",
                         date=s["imagery_date"], area_sqft=f"{area_s[j]:.0f}", used="yes" if j in use_s else "no",
                         reason=use_s.get(j) or out_s[j], city_address="",
                         overlaps=other(of_s[j], area_s[j], lambda c: CITY_ROW + int(c) + 1)))
        if j in use_s:
            kept.append(s)
            geoms.append(sg[j])
    for c, rec in enumerate(recs):
        n = CITY_ROW + c + 1
        rows.append(dict(snapshot=town.snapshot, source_row=n, struct_id=f"city-{c + 1}", publisher="City of Somerville",
                         date=EDITION, area_sqft=f"{area_c[c]:.0f}", used="yes" if c in use_c else "no",
                         reason=use_c.get(c) or out_c[c], city_address=address(rec),
                         overlaps=other(of_c[c], area_c[c], lambda j: state[j]["source_row"])))
        if c not in use_c:
            continue
        g, flags = cg[c], []
        if not raw[c].is_valid:
            flags.append("geometry_repaired")
        if g.geom_type != "Polygon":
            flags.append("multipart")
        if not line.contains(g):
            flags.append("crosses_town_line")
        point = g.representative_point()
        kept.append(dict(
            snapshot=town.snapshot, source_row=n, struct_id=f"city-{c + 1}", source="City of Somerville", source_type=CITY_TYPE,
            imagery_date="", imagery=f"City of Somerville Buildings, edition {EDITION}", moved="",
            published_area_sqft=f"{rec['Shape_Area']:.2f}", gis_area_sqft=f"{g.area:.2f}", x_ft=f"{point.x:.2f}", y_ft=f"{point.y:.2f}",
            town_id=town.town_id, town_id2=0, town_id3=0, height_ft="", height_units="", height_basis="", height_source_date="",
            flags="|".join(flags)))
        geoms.append(g)
    return names, kept, excluded, np.asarray(geoms, dtype=object), rows


def use():
    """Make every shared builder read the merged layer instead of the state file alone."""
    global _state_load
    structures, = load("massgis.structures")
    if _state_load is None:
        _state_load = structures.load
        structures.load = lambda city, town: ([], [dict(r) for r in merged()[1]], merged()[2], merged()[3])


def build(city, town, heights):
    """data/footprints.csv, footprints-excluded.csv, outlines.csv and their counts."""
    common, structures = load("massgis.common", "massgis.structures")
    _, kept, excluded, geoms = structures.load(city, town)
    assert len(kept) == town.town_rows, f"{len(kept)} buildings, the profile expects {town.town_rows}"
    assert len({r["struct_id"] for r in kept}) == len({r["source_row"] for r in kept}) == len(kept)
    extra, rows, layer = heights(city, town, kept, geoms), merged()[4], city_layer("Buildings")
    out = common.out_dir(town)
    tables = {"footprints.csv": kept, "footprints-excluded.csv": excluded, "outlines.csv": rows}
    count = lambda who: dict(sorted(Counter(f"{r['used']}: {r['reason'].split(' (row')[0]}" for r in rows if r["publisher"] == who).items()))  # noqa: E731
    checks = dict(
        snapshot=town.snapshot, crs=city.grid.crs, unit=city.grid.unit, rows=len(kept),
        city_source=layer["page"], city_sha256=layer["sha256"], city_edition=layer["edition"], city_outlines=count("City of Somerville"),
        state_source=town.structure_archive.url, state_sha256=town.structure_archive.sha256, state_edition=town.structures.date,
        state_outlines=count("MassGIS"), state_rows_counted_in_another_town=len(excluded),
        rows_with_height=sum(bool(r["height_ft"]) for r in kept),
        flags=dict(sorted(Counter(f for r in kept for f in r["flags"].split("|") if f).items())),
        notes=["imagery_date is the date of the photo a state outline was drawn from, not a construction date. The City does not "
               "state one, so it is empty for City outlines. 2024-07-05 is the date the City gives its file.",
               f"source_row above {CITY_ROW} is a City outline: {CITY_ROW} plus its row in the City file."],
        file_sha256={name: common.write_csv(out / name, table) for name, table in tables.items()}, **extra)
    common.write_json(out / "footprints-validation.json", checks)
    print({k: v for k, v in checks.items() if k != "notes"})


if __name__ == "__main__":
    _, used, _, _, everything = merged()
    print(len(used), "buildings")
    for (who, yes, why), n in sorted(Counter((r["publisher"], r["used"], r["reason"].split(" (row")[0]) for r in everything).items()):
        print(f"{n:6} {who:19} {yes:3} {why}")
