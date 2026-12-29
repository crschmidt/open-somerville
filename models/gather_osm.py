#!/usr/bin/env python3
"""Step 1 for a building anywhere in the United States: outline and street from OpenStreetMap, laser points from USGS.

    PY models/model.py start --osm "35 Example St, Springfield, IL" --photo front.jpg      # this, then the draft
    PY models/gather_osm.py "35 Example St, Springfield, IL" --find                        # only say what it finds
    PY models/gather_osm.py --at 42.26203,-70.95560 --photo front.jpg                      # when the address is not found

Use it in a copy of this repository without Somerville's data. docs/MODELS-ELSEWHERE.md says how. It takes the place of gather.py:
it writes facts.json, points.npy and the pictures to sources/models/work/<row>/, and adds the building to the tables in data/.
The row is the building's OpenStreetMap number.

It asks OpenStreetMap's Nominatim for the address and Overpass for the map around it, and USGS for the laser points and one ground
height. So those services see the address. The photo and sketch are yours to save: this asks no assessor's site for anything.
Answers are kept in sources/osm/ and sources/lidar/, and used again. Credit OpenStreetMap contributors where you show the model.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import shapely
import shapely.affinity
from pyproj import Transformer
from pyproj.aoi import AreaOfInterest
from pyproj.database import query_crs_info
from shapely.geometry import LineString, Point, Polygon

import find_scan
import gather
import kit

ROOT = kit.ROOT
FOOT = 3937 / 1200  # US survey feet in a meter
REACH = 45  # feet of laser points kept around the outline, as in gather.py
AGENT = {"User-Agent": "building-model-kit/0.1 (one building at a time)"}
TABLES = {"footprints.csv": ["snapshot", "source_row", "struct_id", "x_ft", "y_ft"], "building-parcel-overlaps.csv": ["source_row", "loc_id", "rank"]}


def ask(url, data=None):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, data, AGENT), timeout=60).read()
    except OSError as e:
        sys.exit(f"{urllib.parse.urlparse(url).hostname} did not answer: {e}. Wait a minute and try again.")


def kept(path, get):
    """An answer from an earlier run, or a new one."""
    if not path.exists():
        raw = get()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return path.read_bytes()


# ---- OpenStreetMap

def locate(address):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(dict(q=address, format="jsonv2", limit=5, countrycodes="us", addressdetails=1))
    name = hashlib.sha256(address.lower().encode()).hexdigest()[:12]
    found = json.loads(kept(ROOT / f"sources/osm/address-{name}.json", lambda: ask(url)))
    if not found:
        sys.exit("OpenStreetMap does not know that address. Find the house on openstreetmap.org, right-click it, and give --at LAT,LON.")
    best = found[0]
    if "house_number" not in best.get("address", {}):
        sys.exit(f"OpenStreetMap knows the street but not the house number: {best['display_name']}. Find the house on openstreetmap.org and give --at LAT,LON.")
    return float(best["lat"]), float(best["lon"]), best["display_name"]


def around(lat, lon):
    """Buildings within 80 m and named streets within 150 m."""
    q = (f"[out:json][timeout:50];(way(around:80,{lat:.6f},{lon:.6f})[building];relation(around:80,{lat:.6f},{lon:.6f})[building];);out meta geom;"
         f"way(around:150,{lat:.6f},{lon:.6f})[highway][name];out meta geom;")

    def get():
        d = json.loads(ask("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": q}).encode()))
        if "remark" in d:
            sys.exit(f"Overpass stopped early: {d['remark']}. Try again.")
        for e in d["elements"]:  # who edited the map is not needed
            for k in ("user", "uid", "changeset"):
                e.pop(k, None)
        return json.dumps(d).encode()
    return json.loads(kept(ROOT / f"sources/osm/around-{lat:.5f},{lon:.5f}.json", get))["elements"]


def grid(lat, lon):
    """The state plane zone in feet. Where two cover the spot, the smaller."""
    here = AreaOfInterest(lon, lat, lon, lat)
    zones = [z for z in query_crs_info("EPSG", "PROJECTED_CRS", here, contains=True) if re.fullmatch(r"NAD83 / .* \((ftUS|ft)\)", z.name)]
    if not zones:
        sys.exit("No state plane zone in feet covers this spot. This works only in the United States, and not in Alaska.")

    def size(z):
        b = z.area_of_use
        return (b.east - b.west) * (b.north - b.south)
    return min(zones, key=lambda z: ("ftUS" not in z.name, size(z)))


def outline(e, to):
    """A building's shape on the grid, without courtyards."""
    def line(pts):
        return [to(p["lon"], p["lat"]) for p in pts]
    if e["type"] == "way":
        return gather.valid(Polygon(line(e["geometry"]))) if len(e["geometry"]) > 3 else Polygon()
    rings = shapely.polygonize([LineString(line(m["geometry"])) for m in e["members"] if m.get("role") == "outer" and len(m.get("geometry", ())) > 1])
    return gather.valid(shapely.union_all(list(rings.geoms)))


SHORT = {"STREET": "ST", "ROAD": "RD", "AVENUE": "AVE", "DRIVE": "DR", "LANE": "LN", "COURT": "CT", "PLACE": "PL", "TERRACE": "TER", "CIRCLE": "CIR", "BOULEVARD": "BLVD",
         "PARKWAY": "PKWY", "HIGHWAY": "HWY", "SQUARE": "SQ", "TRAIL": "TRL", "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W", "NORTHEAST": "NE", "NORTHWEST": "NW",
         "SOUTHEAST": "SE", "SOUTHWEST": "SW"}


def plain(street):
    """Rock Island Road and ROCK ISLAND RD are one street."""
    return " ".join(SHORT.get(w, w) for w in gather.plain(street).split())


# ---- laser

def scan_points(lat, lon, g, back, scan=None):
    """Points around the outline on the grid, with heights in feet, from the best scan: one that labels buildings, then the densest."""
    x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    half = (max(g.bounds[2] - g.bounds[0], g.bounds[3] - g.bounds[1]) / 2 + REACH + 15) / FOOT / np.cos(np.radians(lat))
    scans = [s for s in find_scan.covering(lat, lon) if scan in (None, s["name"])]
    if not scans:
        sys.exit("No USGS scan covers this spot" + (f" with the name {scan}." if scan else "."))
    best = None
    with ThreadPoolExecutor(8) as pool:
        for s in scans:
            f = ROOT / f"sources/lidar/{s['name']}-{lat:.5f},{lon:.5f}-{half:.0f}.npy"
            if not f.exists():
                f.parent.mkdir(parents=True, exist_ok=True)
                np.save(f, find_scan.points(s["url"].removesuffix("ept.json"), x, y, half, pool))
            p = np.load(f)
            e, n = back(p[:, 0], p[:, 1])
            over = shapely.contains_xy(g, e, n)
            roof, ground = int((over & (p[:, 3] == 6)).sum()), int((p[:, 3] == 2).sum())
            print(f"  scan {s['name']}: {len(p):,} points here, {ground:,} ground, {roof:,} labeled building on the outline")
            rank = (ground > 0, roof > 0.3 * over.sum(), int(over.sum()))
            if best is None or rank > best[0]:
                best = rank, s, np.c_[e, n, p[:, 2:]], over
    rank, s, p, over = best
    if not rank[0]:
        sys.exit("No scan here labels the ground, so heights above it cannot be worked out.")
    # Most scans have heights in meters and a few in feet. USGS's own ground height says which.
    url = "https://epqs.nationalmap.gov/v1/json?" + urllib.parse.urlencode(dict(x=round(lon, 6), y=round(lat, 6), units="Feet", wkid=4326))
    known = float(json.loads(kept(ROOT / f"sources/lidar/ground-{lat:.5f},{lon:.5f}.json", lambda: ask(url)))["value"])
    low = float(np.median(p[p[:, 3] == 2, 2]))
    if abs(low * FOOT - known) > 12 and abs(low - known) < 12:
        print("  This scan's heights are in feet already.")
    else:
        p[:, 2] *= FOOT
        if abs(low * FOOT - known) > 12:
            print(f"  CHECK THE HEIGHTS: the scan's ground is {low * FOOT:.0f} ft and USGS says {known:.0f} ft. The scan may use other units.")
    return s, p, over, rank[1]


def slide(g, roof, others):
    """How far to move an outline so it sits on the roof points, 8 ft at most. The map is often traced from photos taken at a slant.
    Scored on a 1 ft grid by the overlap of the two shapes. Eaves leave some play, so it takes the middle of the best places."""
    reach = shapely.box(*g.buffer(12).bounds).difference(shapely.union_all([h.buffer(1) for h in others]) if others else Polygon())
    q = roof[shapely.contains_xy(reach, roof[:, 0], roof[:, 1])][:, :2]
    if len(q) < 100:
        return 0, 0
    low = np.floor(np.array(g.bounds[:2])) - 24
    n = np.ceil(np.array(g.bounds[2:]) - low).astype(int) + 24
    cells = np.zeros(n, bool)
    cells[tuple(np.floor(q - low).astype(int).T)] = True
    cells = cv2.morphologyEx(cells.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).astype(bool)
    x, y = np.meshgrid(*(np.arange(k) + .5 for k in n), indexing="ij")
    mine = shapely.contains_xy(g, x + low[0], y + low[1])
    score = {}
    for i in range(-8, 9):
        for j in range(-8, 9):
            if np.hypot(i, j) <= 8:
                m = np.roll(mine, (i, j), (0, 1))
                score[i, j] = (m & cells).sum() / (m | cells).sum()
    top = max(score.values())
    if top < 0.6:
        print(f"  CHECK THIS: the outline and the laser's roof overlap by only {top:.0%}. The outline may be wrong, or trees may cover the roof.")
    if top < 0.6 or top < score[0, 0] + 0.02:  # no roof to sit on, or nothing to gain
        return 0, 0
    return np.mean([k for k, v in score.items() if v > top - 0.005], axis=0)


# ---- the tables

def table(name):
    f = ROOT / "data" / name
    return list(csv.DictReader(f.open(newline="", encoding="utf-8"))) if f.exists() else []


def add(name, new):
    rows = [r for r in table(name) if r["source_row"] != str(new["source_row"])] + [new]
    (ROOT / "data").mkdir(exist_ok=True)
    with (ROOT / "data" / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, TABLES[name], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: int(r["source_row"])))


# ---- all of it

def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("address", nargs="?", default="", help="house number, street, town and state")
    a.add_argument("--at", help="LAT,LON of the house, when the address is not found or finds the wrong place")
    a.add_argument("--find", action="store_true", help="say which building it is, and stop")
    a.add_argument("--building", type=int, help="the OpenStreetMap number of the building, if the nearest is not it")
    a.add_argument("--street", help="the street the front faces, if not the one in the address")
    a.add_argument("--as-drawn", action="store_true", help="leave the outline where the map has it")
    a.add_argument("--scan", help="the USGS scan to use, by name")
    a.add_argument("--photo", type=Path, help="a photo of the front")
    a.add_argument("--photo-url", default="", help="where the photo came from")
    a.add_argument("--sketch", type=Path, help="the assessor's floor sketch")
    a.add_argument("--first-floor", type=float, help="its area in square feet, to check the model against")
    a.add_argument("--wall", help='what the walls are, such as "vinyl siding" or "brick"')
    a.add_argument("--page", default="", help="the address of the assessor's page, for the record's source")
    a = a.parse_args()
    if not a.address and not a.at:
        sys.exit("Give an address, or --at LAT,LON.")
    for f in (a.photo, a.sketch):
        if f and not f.is_file():
            sys.exit(f"No file at {f}.")
    if any(r["snapshot"] != "osm" for r in table("footprints.csv")):
        sys.exit("data/footprints.csv holds another city's buildings. Use a copy of this repository without them: see docs/MODELS-ELSEWHERE.md, 'Set it up'.")
    if a.at:
        try:
            lat, lon = map(float, a.at.split(","))
        except ValueError:
            sys.exit("--at is LAT,LON, such as 42.26203,-70.95560.")
    else:
        lat, lon, name = locate(a.address)
        print(f"{name}\n  at {lat:.5f},{lon:.5f}")
    zone = grid(lat, lon)
    epsg = int(zone.code)
    to = Transformer.from_crs(4326, epsg, always_xy=True).transform
    here = Point(to(lon, lat))
    found = around(lat, lon)
    shapes = [(e, outline(e, to)) for e in found if "building" in e["tags"]]
    near = sorted((v for v in shapes if v[1].area > 50), key=lambda v: (v[1].distance(here), v[1].area))
    if not near:
        sys.exit("OpenStreetMap draws no building here. You can draw it there, or write your own gather.py.")
    everything = near
    if a.building:
        near = [v for v in near if v[0]["id"] == a.building]
        if not near:
            sys.exit(f"Building {a.building} is not within 80 m.")
    e, g = near[0]
    row = e["id"] if e["type"] == "way" else int(f"900000{e['id']}")
    struct = f"{e['type']}/{e['id']}/v{e['version']}"
    tags = e["tags"]
    drawn = " ".join(tags.get(k, "") for k in ("addr:housenumber", "addr:street")).strip()
    print(f"building {e['id']}: {drawn or 'no address on the map'}, {g.area:.0f} sq ft, {g.distance(here):.0f} ft from the spot. https://www.openstreetmap.org/{e['type']}/{e['id']}")
    for v, h in near[1:4]:
        print(f"  also near: {v['id']}, {h.area:.0f} sq ft, {h.distance(here):.0f} ft from the spot")
    if g.distance(here) > 30 and not a.building:
        sys.exit("The spot is not on a building, so this could be the wrong one. Look on openstreetmap.org, then give --building or a better --at.")

    # a frame that looks at it from the street
    c = np.array(g.centroid.coords[0])
    said = a.address.split(",")[0].strip()
    street = plain(a.street or re.sub(r"^\S*\d\S*\s+", "", said) or tags.get("addr:street", ""))
    roads = [(w["tags"]["name"], LineString([to(p["lon"], p["lat"]) for p in w["geometry"]])) for w in found if "highway" in w["tags"] and len(w["geometry"]) > 1]
    if not roads:
        sys.exit("No named street within 150 m on OpenStreetMap.")
    miss, dist, road, name = min(((plain(n) != street, h.distance(g), h, n) for n, h in roads), key=lambda t: t[:2])
    print(f"  facing {name}, {dist:.0f} ft away")
    if miss:
        print(f"  CHECK THIS: no {street or 'street name'!r} near, so the front is taken to face {name}. If that is wrong, use --street.")
    p = road.interpolate(road.project(Point(c)))
    away = np.arctan2(c[1] - p.y, c[0] - p.x)
    sides = np.concatenate([np.diff(np.array(q.exterior.coords), axis=0) for q in gather.polygons(g)])
    th = np.angle((np.hypot(*sides.T) ** 2 * np.exp(4j * np.arctan2(sides[:, 1], sides[:, 0]))).sum()) / 4
    th += np.round((away - th) / (np.pi / 2)) * np.pi / 2
    turn = np.array([[np.cos(th), np.sin(th)], [-np.sin(th), np.cos(th)]])
    lean = abs(np.degrees((away - th + np.pi) % (2 * np.pi) - np.pi))
    if lean > 30:
        print(f"  CHECK THIS: the house stands {lean:.0f} degrees off the street, so the front could be another side.")
    if a.find:
        return None

    def loc(q):
        return (np.asarray(q, float)[:, :2] - c) @ turn.T

    def rings(h):
        return [loc(q.exterior.coords).round(1).tolist() for q in gather.polygons(h)]

    out = kit.WORK / str(row)
    if (out / "spec.json").exists():
        sys.exit(f"{out}/spec.json exists. Move that folder before starting again.")
    mid = Transformer.from_crs(epsg, 4326, always_xy=True).transform(*c)  # the building's own middle: the spot can be well away from it
    s, pts, over, labeled = scan_points(mid[1], mid[0], g, Transformer.from_crs(3857, epsg, always_xy=True).transform, a.scan)
    moved = [0, 0]
    ground = pts[(pts[:, 3] == 2) & ~shapely.contains_xy(g.buffer(3), pts[:, 0], pts[:, 1])]
    if not len(ground):
        sys.exit("No ground returns outside this building.")
    z0 = float(np.median(ground[:, 2]))
    if not a.as_drawn:
        roof = pts[pts[:, 3] == 6] if labeled else pts[(pts[:, 2] - z0 > 6) & (pts[:, 4] == 1) & ~np.isin(pts[:, 3], (2, 7, 18))]
        dx, dy = slide(g, roof, [h for v, h in everything if v is not e])
        if dx or dy:
            print(f"  The outline is moved {np.hypot(dx, dy):.1f} ft to sit on the laser's roof. Use --as-drawn to keep it where the map has it.")
            g, c = shapely.affinity.translate(g, dx, dy), c + (dx, dy)
            over = shapely.contains_xy(g, pts[:, 0], pts[:, 1])
            moved = [round(float(dx), 1), round(float(dy), 1)]
    if not labeled:
        pts[over & (pts[:, 2] - z0 > 6) & ~np.isin(pts[:, 3], (2, 7, 18)), 3] = 6
        print("  This scan does not label this building. Points over the outline and 6 ft up are taken as its roof. Trees above it count too, so check the draft.")
    pts = pts[shapely.contains_xy(shapely.box(*g.buffer(REACH).bounds), pts[:, 0], pts[:, 1])]

    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "points.npy", np.c_[loc(pts), pts[:, 2] - z0, pts[:, 3:]])
    pictures = {}
    for kind, f in (("photo", a.photo), ("sketch", a.sketch)):
        pictures[kind] = [dict(file=f"{kind}-0.png", url=a.photo_url if kind == "photo" else a.page, server_date=None,
                               **gather.save_image(f.read_bytes(), out, f"{kind}-0", kind == "photo"))] if f else []
    beside = [h for v, h in everything if v is not e and h.distance(g) < REACH]
    facts = dict(
        snapshot="osm", row=row, struct_id=struct, building_id=struct, lot="", address=said or drawn or f"Building {row}",
        assessor=[dict(pid="", url=a.page, exterior=[["Exterior Wall Type", a.wall]] if a.wall else [], areas=[["BAS", "First Floor", a.first_floor]] if a.first_floor else [])],
        photos=pictures["photo"], sketches=pictures["sketch"], footprint=rings(g), footprint_sqft=round(g.area),
        outline=dict(publisher="OpenStreetMap contributors", date=e["timestamp"][:10], moved_ft=moved),  # last edited there, not when the house was seen
        around=dict(porches=[], stairs=[], decks=[], miscstructures=[], neighbors=[r for h in beside for r in rings(h)]),
        city_peak_ft=None, street=name, street_found=not miss, frame=dict(epsg=epsg, origin=c.tolist(), x_axis_deg=float(np.degrees(th)), z0_navd88_ft=z0),
        checked=time.strftime("%Y-%m-%d"), laser=f"USGS lidar, {s['name']}" + ("" if labeled else ", roof points labeled from the outline"),
        gathered_with=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12])
    (out / "facts.json").write_text(json.dumps(facts, indent=1))
    add("footprints.csv", dict(snapshot="osm", source_row=row, struct_id=struct, x_ft=round(c[0], 2), y_ft=round(c[1], 2)))
    add("building-parcel-overlaps.csv", dict(source_row=row, loc_id="", rank=1))
    kit.index()
    print(f"-> {out}\n  row {row}, grid EPSG {epsg} ({zone.name}), {len(pts):,} laser points" + ("" if a.photo else ". No photo: the draft has walls and a roof only"))
    return out


if __name__ == "__main__":
    main()
