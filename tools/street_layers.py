"""What a street scan found: signs, painted lines, street furniture, pavement scores and pavement damage, from Cyvl.

    .venv/bin/python tools/street_layers.py --join pages/ markings.geojson cells.parquet
                                               # once: the saved answers and two exports as one file, into sources/cyvl/
    .venv/bin/python tools/street_layers.py --data   # data/street-layers/, from that file

Cyvl drove the city from 17 to 24 November 2025 with cameras and a laser scanner, and software found these things in
the recording. Nobody has checked them on the street.

How the source was taken, on 2026-12-29. Cyvl answers questions through its MCP server, which this build cannot call,
so what is checked in is data/street-layers/. To take it again, ask the server for project "City of Somerville, MA
Pilot", 200 rows a page, and follow the cursor until has_more is false. Save every answer as one JSON file:

    list_signs               bbox -71.15,42.36,-71.06,42.43
    list_above_ground_assets the same box
    list_pavement_scores     the same box
    list_distresses          the same box, severity [medium, high]
    list_distresses          bbox NEAR below, severity [low, medium, high]

The box can be asked as columns side by side. A thing on the line between two then comes twice, so rows are joined by
their id. Ask for severity as a list: with one severity or none the server leaves most shapes out. --join takes the
kinds of asset SAID names and stops unless each has the count given there, and unless signs, scores and markings number
what get_project_overview counts. Two things came as exports: the painted lines and symbols (GeoJSON), and the outline
and photos of each inspected piece of street (distressInspectionCells.parquet, in Cyvl's public bundle; reading it
needs pyarrow).

Internal numbers are dropped. The rows hold no names of people. Comments on painted lines are what the paint says, such
as BUS or a parking space number.
"""
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT  # noqa: E402
from zoning import city_layer  # noqa: E402

OUT = ROOT / "data/street-layers"
SOURCE = "StreetScan"
NEAR = (-71.12831, 42.39186, -71.11616, 42.40086)  # 500 m each way from the Walk's start in Davis Square
ORIGIN, TILE = (765000, 2966000), 1000  # the Walk's grid
# How many there were of each on the day.
SAID = dict(signs=17321, scores=15751, markings=14681, assets=dict(
    TREE=8054, MANHOLE_COVER=3812, LUMINARIES=3792, UTILITY_POLE=3416, CURB=3376, SIDEWALK=3274, RAMP=3007, CATCH_BASIN=2046,
    HYDRANT=1063, PEDESTRIAN_PUSH_BUTTON=852, TRAFFIC_SIGNAL_POLE=798, TRAFFIC_SIGNAL=619, STAND_ALONE_PEDESTRIAN_HEAD=342,
    BIKE_RACK=266, FLASHING_BEACONS=130, GUARDRAILS=54))
# Photos no card links to. A thing seen in one keeps its place and record.
PHOTOS_LEFT_OUT = {d for p in sorted((ROOT / "city").glob("street-*-left-out.json")) for d in json.loads(p.read_text())["photos"]}

# The sign each code stands for, in plain words. A code not listed here is shown as its group and the code.
SIGNS = {
    "D1-1": "Direction sign", "D11-1": "Bike route", "D3-1": "Street name", "D9-2": "Hospital", "M1-1": "Interstate route",
    "M3-1": "North", "M3-2": "East", "M3-3": "South", "M3-4": "West", "M4-14": "Begin", "M4-6": "End", "M4-8": "Detour",
    "M6-1": "Direction arrow", "M6-3": "Direction arrow", "M6-4": "Direction arrow", "OM1": "Object marker", "OM3": "Object marker",
    "OM4": "End of road marker", "R1-1": "Stop", "R1-2": "Yield", "R1-3": "All way", "R1-5": "Yield here to pedestrians",
    "R1-6": "Yield to pedestrians, in the street", "R10-11": "No turn on red", "R10-12": "Left turn yield on green",
    "R10-15": "Turning vehicles yield to pedestrians", "R10-3": "Push button to cross", "R10-6a": "Stop here on red",
    "R10-7": "Do not block intersection", "R12-1": "Weight limit", "R15-1": "Railroad crossing", "R15-2P": "Number of tracks",
    "R2-1": "Speed limit", "R2-6bP": "Fine", "R3-1": "No right turn", "R3-17": "Bike lane", "R3-2": "No left turn", "R3-3": "No turns",
    "R3-4": "No U-turn", "R3-5L": "Left turn only", "R3-5R": "Right turn only", "R3-7L": "Left lane must turn left",
    "R3-7R": "Right lane must turn right", "R3-8": "Lane directions", "R4-7": "Keep right", "R5-1": "Do not enter", "R5-1a": "Wrong way",
    "R5-2": "No trucks", "R5-3": "No motor vehicles", "R6-1L": "One way", "R6-1R": "One way", "R6-2L": "One way", "R6-2R": "One way",
    "R7-1": "No parking any time", "R7-107": "No parking, bus stop", "R7-108": "Parking time limit", "R7-2": "No parking at some hours",
    "R7-203": "Emergency snow route", "R7-21": "Pay parking", "R7-4": "No standing", "R7-5": "Parking time limit",
    "R7-6": "No parking, loading zone", "R7-8": "Reserved parking, disabled", "R8-3": "No parking", "R8-3a": "No parking", "S1-1": "School",
    "S4-3P": "School", "W1-1L": "Turn ahead", "W1-1R": "Turn ahead", "W1-2L": "Curve ahead", "W1-2R": "Curve ahead",
    "W1-4L": "Reverse curve ahead", "W1-4R": "Reverse curve ahead", "W1-6R": "Sharp turn arrow", "W1-8L": "Curve chevron",
    "W1-8R": "Curve chevron", "W10-1": "Railroad crossing ahead", "W11-1": "Bicycles", "W11-15": "Bicycles and pedestrians",
    "W11-2": "Pedestrians", "W12-2": "Low clearance", "W13-1P": "Advisory speed", "W14-1": "Dead end", "W14-2": "No outlet",
    "W15-1": "Playground", "W16-7P": "Arrow", "W16-8P": "Next street name", "W16-9P": "Ahead", "W17-1": "Speed hump", "W2-6": "Rotary",
    "W20-1": "Road work ahead", "W3-1": "Stop ahead", "W3-3": "Signal ahead", "W4-4P": "Cross traffic does not stop",
    "W40-1": "Watch for children", "W41-3": "Slow", "W6-3": "Two-way traffic", "W9-12": "Slow, children",
    "other_bus_stop": "Bus stop", "Other-mutcd": "Other sign", "transportation_guide": "Transportation guide"}
GROUPS = {"Regulatory": "Rules", "Warning": "Warning", "Guide": "Guide", "Marker": "Route marker", "School": "School",
          "Other": "Other", "Other-mutcd": "Other"}
CONDITIONS = {"Cant Verify": "Could not be seen well", "No Survey": "Not rated", "Under Construction": "Under construction"}
DAMAGE = {"alligator_cracking": "Alligator cracking", "bleeding_flushing": "Bleeding", "block_cracking": "Block cracking",
          "bumps_sags": "Bump or sag", "delamination": "Delamination", "depressions": "Depression", "edge_cracking": "Edge cracking",
          "lt_cracking": "Long or cross crack", "patching": "Patch", "potholes": "Pothole", "raveling": "Raveling", "rutting": "Rutting",
          "sealant": "Sealed crack", "unpaved": "Unpaved", "weathering": "Weathering"}
PAINT = {"NO LINES": "No painted lines on this street", "BIKE LANE GREEN": "Green bike lane", "BIKE LANE GREEN STRIPED": "Green striped bike lane",
         "FLEXPOLE": "Flexible posts", "BRICK OR PATTERNED CONCRETE": "Brick or patterned crosswalk", "HANDICAP": "Disabled parking symbol",
         "BIKE WITH ARROWS": "Shared lane bike symbol", "DOUBLE ARROW LT & RT": "Left and right arrow", "TEXT": "Painted words",
         "OTHER": "Other symbol", "RAILROAD CROSSING - RR": "Railroad crossing symbol", "SCHOOL": "School, painted", "STOP": "Stop, painted",
         "YIELD": "Yield, painted", "LANE": "Lane, painted", "NO PARKING": "No parking, painted", "BIKE": "Bike symbol", "BIKE SYMBOL": "Bike symbol"}

# How each layer is drawn: a pin at a height, a disc on the ground, a line of a width, or an area. The widths of lines are
# for reading, not measured. `note` stands under its switch.
LAYERS = [
    dict(key="signs", title="Signs", group="On the street", draw="pin", height=7, color="#1f6fd1", one="Sign"),
    dict(key="trees", title="Trees", group="On the street", draw="pin", height=5, color="#2f9e44", one="Tree", asset="TREE"),
    dict(key="poles", title="Utility poles", group="On the street", draw="pin", height=9, color="#8a5a2b", one="Utility pole", asset="UTILITY_POLE"),
    dict(key="lights", title="Street lights", group="On the street", draw="pin", height=11, color="#e0a100", one="Street light", asset="LUMINARIES"),
    dict(key="hydrants", title="Hydrants", group="On the street", draw="pin", height=3, color="#d62828", one="Hydrant", asset="HYDRANT"),
    dict(key="racks", title="Bike racks", group="On the street", draw="pin", height=3, color="#0c8599", one="Bike rack", asset="BIKE_RACK"),
    dict(key="guardrails", title="Guardrails", group="On the street", draw="line", width=0.7, color="#495057", one="Guardrail", asset="GUARDRAILS"),
    dict(key="signals", title="Traffic signals", group="Crossings and signals", draw="pin", height=14, color="#7048e8", one="Traffic signal", asset="TRAFFIC_SIGNAL"),
    dict(key="signalpoles", title="Signal poles", group="Crossings and signals", draw="pin", height=9, color="#9c7ae0", one="Signal pole", asset="TRAFFIC_SIGNAL_POLE"),
    dict(key="walksignals", title="Pedestrian signals", group="Crossings and signals", draw="pin", height=8, color="#c2459b", one="Pedestrian signal",
         asset="STAND_ALONE_PEDESTRIAN_HEAD"),
    dict(key="pushbuttons", title="Push buttons", group="Crossings and signals", draw="pin", height=3.5, color="#e8590c", one="Push button", asset="PEDESTRIAN_PUSH_BUTTON"),
    dict(key="beacons", title="Flashing beacons", group="Crossings and signals", draw="pin", height=10, color="#f08c00", one="Flashing beacon", asset="FLASHING_BEACONS"),
    dict(key="ramps", title="Curb ramps", group="Crossings and signals", draw="disc", radius=1.6, color="#e64980", one="Curb ramp", asset="RAMP"),
    dict(key="markings", title="Painted lines", group="On the ground", draw="line", width=0.6, color="#00a3d7", one="Painted line",
         by="paint", colors={"White": "#00a3d7", "Yellow": "#ffb400", "Green": "#12b886", "None": "#868e96"},
         note="White paint is drawn blue here so it stands out. Grey marks a street with no painted lines."),
    dict(key="symbols", title="Painted symbols", group="On the ground", draw="disc", radius=1.5, color="#3b5bdb", one="Painted symbol"),
    dict(key="curbs", title="Curbs", group="On the ground", draw="line", width=0.6, color="#f76707", one="Curb", asset="CURB"),
    dict(key="sidewalks", title="Sidewalks", group="On the ground", draw="line", width=1.4, color="#5c940d", one="Sidewalk", asset="SIDEWALK",
         by="kind", colors={"No Sidewalk": "#c92a2a"}, note="Red marks a street edge with no sidewalk."),
    dict(key="manholes", title="Manhole covers", group="On the ground", draw="disc", radius=1.2, color="#343a40", one="Manhole cover", asset="MANHOLE_COVER"),
    dict(key="basins", title="Catch basins", group="On the ground", draw="disc", radius=1.2, color="#1098ad", one="Catch basin", asset="CATCH_BASIN"),
    dict(key="pavement", title="Pavement condition", group="Pavement", draw="area", opacity=0.45, color="#74b816", one="Pavement",
         by="rating", colors={"Good": "#2b8a3e", "Satisfactory": "#74b816", "Fair": "#fcc419", "Poor": "#fd7e14", "Very Poor": "#f03e3e",
                              "Serious": "#c2255c", "Failed": "#5f0f40"},
         note="Scores run from 0 to 100, best. Street with no colour was not scored."),
    dict(key="damage", title="Pavement damage", group="Pavement", draw="area", opacity=0.75, fade=60, color="#fd7e14", one="Pavement damage",
         by="severity", colors={"Low": "#ffd43b", "Medium": "#fd7e14", "High": "#d00000"},
         note="Low severity is shown only in the square that reaches 500 m each way from Davis Square. Elsewhere only medium and "
              "high are, so unmarked pavement there can still have light damage."),
]
# The rows of a card, in order: the field in a tile, and what the card calls it.
FACTS = dict(code="Code", group="Group", rating="Rating", score="Score, 0 to 100", severity="Severity", condition="Condition", place="Place",
             material="Material", domes="Warning bumps", wings="Sloped sides", arms="Arms", paint="Paint", says="Says", length="Length, ft",
             area="Area, sq ft", street="Street")


def pack(obj):
    return gzip.compress(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode(), compresslevel=9, mtime=0)


def join(pages, markings, cells):
    """The saved answers as one row for each thing, in lon and lat, checked against what Cyvl says there is."""
    import pyarrow.parquet as pq
    import shapely
    from shapely.geometry import box, shape
    near, rows, taken = box(*NEAR), defaultdict(dict), []
    for path in sorted(Path(pages).glob("*.json")):
        page = json.loads(path.read_text())
        taken.append(page["provenance"]["retrieved_at"])
        for f in page["features"]:
            if f["geometry"] and f.get("id"):
                rows[page["provenance"]["layer"]][f["id"]] = f
    inside, dropped = {}, 0
    for f in rows["distress_details"].values():
        # One record has no shape. Low severity is kept where all of it was asked for, so the edge of that square is exact.
        if not f["geometry"].get("coordinates") or f["properties"]["severity"] == "low" and not shape(f["geometry"]).intersects(near):
            dropped += 1
        else:
            inside[f["id"]] = f
    assets = [f for f in rows["above_ground_assets"].values() if f["properties"]["asset_type"] in SAID["assets"]]
    kinds = Counter(f["properties"]["asset_type"] for f in assets)
    painted = json.loads(Path(markings).read_text())["features"]
    assert kinds == SAID["assets"], kinds
    assert (len(rows["signs"]), len(rows["pavement_scores"]), len(painted)) == (SAID["signs"], SAID["scores"], SAID["markings"])
    table = pq.read_table(cells, columns=["inspect_id", "image", "geometry"]).to_pydict()
    outline = {i: (json.loads(shapely.to_geojson(shapely.from_wkb(g))), im) for i, im, g in zip(*table.values())}
    assert rows["pavement_scores"].keys() <= outline.keys()

    def slim(fs, *names):
        return sorted(([f["geometry"], *(f["properties"].get(n) for n in names)] for f in fs), key=lambda r: json.dumps(r, sort_keys=True))
    doc = dict(
        project="City of Somerville, MA Pilot", taken=[min(taken), max(taken)], crs="OGC:CRS84",
        signs=slim(rows["signs"].values(), "mutcd", "category", "condition", "image_url"),
        assets=slim(assets, "asset_type", "Type", "Condition", "Material", "Truncated Domes", "Wings", "image_url"),
        markings=slim(painted, "category", "type", "color", "condition", "comment", "image_url"),
        scores=sorted(([outline[i][0], *(f["properties"][n] for n in ("condition_score", "condition_label", "address_st", "area_sqft")), outline[i][1][0]]
                       for i, f in rows["pavement_scores"].items()), key=lambda r: json.dumps(r, sort_keys=True)),
        damage=slim(inside.values(), "distress_type", "severity", "length_ft", "area_sq_ft", "street_name", "image"))
    raw = pack(doc)
    path = ROOT / city_layer(SOURCE)["path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    counts = {k: len(v) for k, v in doc.items() if isinstance(v, list) and k != "taken"}
    print(json.dumps(dict(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), rows=sum(counts.values()), counts=counts,
                          damage_left_out=dropped, taken=doc["taken"]), indent=1))


def rows_of(doc):
    """(layer, name, geometry, facts, photo) for everything in the source."""
    by_asset = {la["asset"]: la for la in LAYERS if "asset" in la}
    one = {la["key"]: la["one"] for la in LAYERS}

    def state(c):
        return CONDITIONS.get(c, c)
    for g, code, group, condition, photo in doc["signs"]:
        name = SIGNS.get(code)
        yield "signs", (name or "Other sign"), g, dict(code=None if code in ("Other-mutcd", "other_bus_stop", "transportation_guide") else code,
                                                       group=GROUPS[group], condition=state(condition)), photo
    for g, asset, kind, condition, material, domes, wings, photo in doc["assets"]:
        la = by_asset[asset]
        facts, name = dict(condition=state(condition), material=material, domes=domes, wings=wings), la["one"]
        if asset == "SIDEWALK":
            name, facts["kind"] = {"No Sidewalk": "No sidewalk here", "Shared Path": "Shared path"}.get(kind, name), kind
        elif asset in ("CURB", "RAMP"):
            facts["place"] = {"Corner": "Corner", "Island": "Island", "Median": "Median", "Side Of Road": "Side of the road"}.get(kind, kind)
        elif asset == "LUMINARIES":
            facts["arms"] = {"Single": "One", "Double": "Two"}[kind]
        yield la["key"], name, g, facts, photo
    for g, category, kind, color, condition, says, photo in doc["markings"]:
        name = PAINT.get(kind) or kind.capitalize()
        facts = dict(paint={"Flex Pole": None, "Brick Or Other": None}.get(color, color or "None"), condition=state(condition), says=says)
        yield ("markings" if category == "striping" else "symbols"), name, g, facts, photo
    for g, score, label, street, area, photo in doc["scores"]:
        yield "pavement", one["pavement"] + ", " + label.lower(), g, dict(rating=label, score=round(score), street=street, area=round(area)), photo
    for g, kind, severity, length, area, street, photo in doc["damage"]:
        yield "damage", DAMAGE[kind], g, dict(severity=severity.capitalize(), length=round(length, 1), area=round(area, 1), street=street), photo


def flat(coords):
    """Points as the first one in tenths of a foot, then steps from each to the next, without repeats."""
    out, last = [], None
    for x, y in coords:
        p = (round((x - ORIGIN[0]) * 10), round((y - ORIGIN[1]) * 10))
        if last is None:
            out += p
        elif p != last:
            out += (p[0] - last[0], p[1] - last[1])
        last = p
    return out


def drawn(g, how):
    """A shape as the Walk reads it, and a point on it: [x, y], one line, a list of lines, or the rings of an area."""
    import shapely
    if how in ("pin", "disc"):
        return flat([(g.x, g.y)]), (g.x, g.y), None
    if how == "line":
        lines = [ln for ln in (flat(p.simplify(0.1).coords) for p in shapely.get_parts(g)) if len(ln) > 2]
        mid = g.interpolate(0.5, normalized=True) if g.geom_type == "LineString" else g.representative_point()
        return (lines[0] if len(lines) == 1 else lines), (mid.x, mid.y), g.length
    mended = shapely.make_valid(shapely.get_parts(g))  # one part at a time: some have a sliver beside a real area
    parts = [p for p in shapely.get_parts(shapely.get_parts(mended)) if p.geom_type == "Polygon" and p.area > 0.05]
    if not parts:  # a crack that comes out as a line: give it the width of a pencil mark
        parts = list(shapely.get_parts(shapely.union_all(shapely.buffer(mended, 0.15, quad_segs=1))))
    rings = []
    for p in parts:
        p = p.simplify(0.25)
        rings += [r for r in (flat(r.coords[:-1]) for r in (p.exterior, *p.interiors)) if len(r) >= 6]
    if not rings:
        p = max(parts, key=lambda q: q.area).envelope.buffer(0.1, join_style="mitre")
        rings = [flat(p.exterior.coords[:-1])]
    at = max(parts, key=lambda q: q.area).representative_point()
    return rings, (at.x, at.y), None


def data():
    import numpy as np
    import pyproj
    import shapely
    from shapely.geometry import shape
    layer = city_layer(SOURCE)
    raw = (ROOT / layer["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != layer["sha256"]:
        raise SystemExit(f"{layer['path']} is not the edition city/layers.json names")
    doc = json.loads(gzip.decompress(raw))
    # The plain change from lon and lat puts these on the City's lots and the state's laser scan with no shift. docs/SOURCES.md has the measure.
    to_feet = pyproj.Transformer.from_crs(4326, 2249, always_xy=True)
    how, tiles, places, photos = {la["key"]: la for la in LAYERS}, defaultdict(lambda: defaultdict(list)), Counter(), {}
    total = hidden = 0
    for key, name, g, facts, photo in rows_of(doc):
        g = shapely.transform(shape(g), lambda c: np.c_[to_feet.transform(c[:, 0], c[:, 1])])
        geometry, (x, y), length = drawn(g, how[key]["draw"])
        if length is not None:
            facts["length"] = round(length)
        folder, _, file = photo.rpartition("/")
        assert re.fullmatch(r"https://[a-z0-9]+\.cloudfront\.net/[A-Za-z0-9_/]+", folder) and re.fullmatch(r"[A-Za-z0-9_]+\.jpg", file), photo
        file = "" if hashlib.sha256(file[:-4].split("__")[0].encode()).hexdigest() in PHOTOS_LEFT_OUT else file[:-4]
        hidden += not file
        tile = f"{int((x - ORIGIN[0]) // TILE)}_{int((y - ORIGIN[1]) // TILE)}"
        tiles[tile][key].append((geometry, name, {k: v for k, v in facts.items() if v not in (None, "")}, photos.setdefault(folder + "/", len(photos)), file))
        places[key] += 1
        total += 1
    assert total == layer["rows"]
    if OUT.exists():
        for p in OUT.glob("*.json.gz"):
            p.unlink()
    OUT.mkdir(parents=True, exist_ok=True)
    listed = []
    for tile in sorted(tiles, key=lambda t: tuple(map(int, t.split("_")))):
        layers = {}
        for key in how:
            rows = sorted(tiles[tile].get(key, []), key=lambda r: json.dumps(r, sort_keys=True))
            if rows:
                names = sorted({k for r in rows for k in r[2]})
                layers[key] = dict(g=[r[0] for r in rows], name=[r[1] for r in rows], facts={k: [r[2].get(k) for r in rows] for k in names},
                                   folder=[r[3] for r in rows], photo=[r[4] for r in rows])
        body = pack(dict(tile=[int(v) for v in tile.split("_")], layers=layers))
        (OUT / f"{tile}.json.gz").write_bytes(body)
        listed.append(dict(tile=[int(v) for v in tile.split("_")], file=f"{tile}.json.gz", sha256=hashlib.sha256(body).hexdigest(), bytes=len(body),
                           count=sum(len(la["g"]) for la in layers.values())))
    index = dict(
        about="Things seen in a street scan, one file for each 1,000 ft tile. A thing is in the tile that holds its middle. Shapes are in tenths of a "
              "foot: the first point, then steps. Made by tools/street_layers.py.",
        credit=layer["credit"], page=layer["page"], license=layer["license"], seen="Cyvl, November 2025",
        how="Found by software in photos and a laser scan of the street. Nobody has checked it on the street.",
        source=dict(sha256=layer["sha256"], rows=layer["rows"], edition=layer["edition"], retrieved=layer["retrieved"]),
        origin=list(ORIGIN), unit="tenths of a US survey foot", tile_ft=TILE, photos=list(photos), photo_type=".jpg", photos_left_out=hidden, facts=FACTS,
        layers=[{**{k: v for k, v in la.items() if k != "asset"}, "count": places[la["key"]]} for la in LAYERS],
        count=total, bytes=sum(t["bytes"] for t in listed), tiles=listed)
    (OUT / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n")
    print(f"data/street-layers/: {total:,} things in {len(listed)} tiles, {index['bytes']:,} bytes, largest {max(t['bytes'] for t in listed):,}")
    print({la["title"]: la["count"] for la in index["layers"]})


if __name__ == "__main__":
    if "--join" in sys.argv:
        at = sys.argv.index("--join")
        join(*sys.argv[at + 1:at + 4])
    elif "--data" in sys.argv:
        data()
    else:
        raise SystemExit(__doc__)
