#!/usr/bin/env python3
"""Step 1 for a Somerville building. Collect the outline, laser points, assessor facts and, if you have it, the photo.

    PY models/gather.py "17 Maple Ave"            # or row:103220, or pid:10317
    PY models/gather.py row:103220 --find         # only say which building it is, and stop
    PY models/gather.py row:103220 --page saved.html --photo saved.jpg
    PY models/gather.py row:103220 --archive      # this building's record, photo and sketch from sources/assessor/
    PY models/gather.py row:103220 --archive --pid 10317 --pid 10318    # condominium units in one building: each unit's record

Takes the place of the kit's gather.py, which reads Cambridge's own files. It writes the same things to
sources/models/work/<row>/: facts.json, points.npy, photo-0.png, and sketch-0.png if there is one.

This asks nothing of any website. fetch.py is the only code that does, and it fills sources/assessor/.
A saved page also shows owners, addresses, values and sales. fetch.parse() takes only the fields it names. A saved page
stays where you put it, so keep it in sources/ or delete it.
"""
import argparse
import csv
import functools
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from pathlib import Path

import laspy
import numpy as np
import shapefile
import shapely
from PIL import Image, ImageOps
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform

import fetch

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "sources/models/work"
LIDAR = ROOT / "sources/lidar"
CITY_ROW = 100000  # as in tools/outlines.py: a City outline is 100000 plus its row in the City file
LASER = "USGS 2021 Central Eastern Massachusetts lidar, Mar 20 - Apr 24, 2021"
# The assessor's field: the name the kit knows it by. The archive has more.
KEEP = {"Style": "Style", "Stories": "Number of Stories", "Occupancy": "Occupancy",
        "Exterior Wall 1": "Exterior Wall Type", "Exterior Wall 2": "Second Exterior Wall", "Roof Structure": "Roof Type", "Roof Cover": "Roof Material"}


# What is read once and kept, for a run over many buildings. Nothing may change what these return.

@functools.cache
def table(name):
    with (ROOT / "data" / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def plain(s):
    return re.sub(r"\W+", " ", s).upper().strip()


# ---- which building

def find(target):
    """The building's row in each table: (footprint, outline, parcel overlap, assessor accounts on its parcel)."""
    foot = {r["source_row"]: r for r in table("footprints.csv")}
    line = {r["source_row"]: r for r in table("outlines.csv")}
    over = {}
    for r in table("building-parcel-overlaps.csv"):
        if r["rank"] == "1":
            over[r["source_row"]] = r
    accounts = list(fetch.accounts().values())
    on = lambda loc: [r for r in over if over[r]["loc_id"] == loc]  # noqa: E731
    kind, _, value = target.partition(":")
    if kind == "row":
        rows = [value]
        if value not in foot:
            why = line.get(value, {}).get("reason", "no such outline")
            sys.exit(f"Row {value} is not a building in data/footprints.csv: {why}.")
    elif kind == "pid":
        rows = [r for a in accounts if a["cama_id"] == value for r in on(a["loc_id"])]
    else:
        key = plain(target)
        rows = [r for r in foot if key in [plain(x) for x in line[r]["city_address"].split(";")]]
        rows += [r for a in accounts if plain(a["site_addr"]) == key for r in on(a["loc_id"])]
        if not rows:
            near = [r for r in foot if key and key in plain(line[r]["city_address"])][:8]
            sys.exit("No building has exactly that address. " + ("Near: " + "; ".join(
                f"row:{r} {line[r]['city_address']}" for r in near) if near else "Look for it on the atlas."))
    rows = sorted(set(rows), key=lambda r: -float(foot[r]["gis_area_sqft"]))
    if len(rows) != 1:
        sys.exit("Several buildings match. Look at them on the atlas and choose a row:\n" + "\n".join(
            f"  row:{r}  {line[r]['city_address'] or '(no address)'}  {float(foot[r]['gis_area_sqft']):.0f} sq ft" for r in rows)
            if rows else "No building matches.")
    r = rows[0]
    lot = over.get(r)
    return foot[r], line[r], lot, [a for a in accounts if lot and a["loc_id"] == lot["loc_id"]]


def account(accounts, pid):
    if pid:
        accounts = [a for a in accounts if a["cama_id"] == pid]
        if not accounts:
            sys.exit(f"Assessor account {pid} is not on this building's parcel.")
    if len(accounts) > 1:
        sys.exit(f"{len(accounts)} assessor accounts are on this parcel. Choose one with --pid: " +
                 "; ".join(f"{a['cama_id']} {a['site_addr']} {a['style']}" for a in accounts[:12]))
    return accounts[0] if accounts else None


# ---- outlines and streets

@functools.cache
def city_reader(name):
    """One of the City's shapefiles, checked against city/layers.json."""
    layer = next(x for x in json.loads((ROOT / "city/layers.json").read_text()) if x["name"] == name)
    raw = (ROOT / layer["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != layer["sha256"]:
        sys.exit(f"{layer['path']} is not the edition in city/layers.json.")
    z = zipfile.ZipFile(io.BytesIO(raw))
    parts = {Path(n).suffix.lower(): z.read(n) for n in z.namelist() if Path(n).stem == name}
    return shapefile.Reader(**{e[1:]: io.BytesIO(parts[e]) for e in (".shp", ".shx", ".dbf")})


@functools.cache
def streets():
    return list(city_reader("Streets").iterShapeRecords())


def valid(g):
    return g if g.is_valid else shapely.make_valid(g)


@functools.cache
class Outlines:
    """The polygons behind data/footprints.csv, in EPSG 2249 feet."""

    def __init__(self):
        self.city = city_reader("Buildings")
        self.state = shapefile.Reader(str(ROOT / "sources/massgis/structures/structures_poly_274"))
        self.feet = Transformer.from_crs(26986, 2249, always_xy=True).transform

    def one(self, foot):
        n = int(foot["source_row"])
        if n > CITY_ROW:
            g = valid(shape(self.city.shape(n - CITY_ROW - 1).__geo_interface__))
        else:
            g = valid(transform(self.feet, shape(self.state.shape(n - 1).__geo_interface__)))
        if abs(g.area - float(foot["gis_area_sqft"])) > 1 or g.distance(Point(float(foot["x_ft"]), float(foot["y_ft"]))) > 0.1:
            sys.exit(f"The outline of row {n} does not match data/footprints.csv. Rebuild the tables first.")
        return g


def polygons(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"]


# ---- laser

@functools.lru_cache(64)
def block(path):
    las = laspy.read(path)
    return [np.array(v) for v in (las.x, las.y, las.z, las.classification, las.return_number)]


def laser(box):
    """Points in an EPSG 2249 box, from the blocks tools/fetch_lidar.py saved: easting, northing, NAVD88 ft, class, return."""
    to = Transformer.from_crs(2249, 3857, always_xy=True)
    back = Transformer.from_crs(3857, 2249, always_xy=True)
    q = to.transform_bounds(*box)
    cube = json.loads((LIDAR / "ept.json").read_text())["bounds"]
    size, out = cube[3] - cube[0], []
    for path in sorted([*(LIDAR / "blocks").glob("*.laz"), *(LIDAR / "open").glob("*.laz")]):
        d, x, y, _ = map(int, path.stem.split("-"))
        s = size / 2 ** d
        x0, y0 = cube[0] + x * s, cube[1] + y * s
        if x0 > q[2] or x0 + s < q[0] or y0 > q[3] or y0 + s < q[1]:
            continue
        x, y, z, kind, nth = block(path)
        i = (x >= q[0]) & (x <= q[2]) & (y >= q[1]) & (y <= q[3])
        e, n = back.transform(x[i], y[i])
        out.append(np.c_[e, n, z[i] * 3937 / 1200, kind[i], nth[i]])
    if not out:
        sys.exit("No laser blocks here. Run python3 tools/fetch_lidar.py.")
    return np.vstack(out)


# ---- the assessor's page

def facts_for_kit(page, who):
    """What the kit wants of a record from fetch.py: the few exterior facts and the floor areas. Stops if it is another property's."""
    if plain(page.get("location", "")) != plain(who["site_addr"]) or page.get("pid") not in (None, "", who["cama_id"]):
        sys.exit(f"The record is for {page.get('location')!r}, account {page.get('pid') or 'not shown'}. Expected {who['site_addr']}, account {who['cama_id']}.")
    if not page["buildings"]:
        sys.exit(f"The record of account {who['cama_id']} describes no building. Leave it out with --pid.")
    if len(page["buildings"]) > 1:
        print(f"The record describes {len(page['buildings'])} buildings. The facts and photo used are the first one's: check they are this building's.")
    b = page["buildings"][0]
    exterior = [[KEEP[k], v] for k, v in b["attributes"] if k in KEEP]
    if b.get("year_built"):
        exterior.append(["Year Built", b["year_built"]])
    return dict(pid=who["cama_id"], url=f"{fetch.SITE}Parcel.aspx?Pid={who['cama_id']}", exterior=exterior, areas=[a[:3] for a in b["areas"]]), b["photo"], b["sketch"]


def save_image(raw, out, name, photo):
    """A copy with no camera or place data, 1600 px at most, and what the kit needs to know about the original."""
    im = Image.open(io.BytesIO(raw))
    ex = im.getexif()
    sub = ex.get_ifd(0x8769)
    im = ImageOps.exif_transpose(im).convert("RGB")
    full = im.size
    if photo:
        im.save(out / f"{name}-full.jpg", quality=92)
        im.thumbnail((1600, 1600))
    im.save(out / f"{name}.png")
    f35 = sub.get(0xA405)
    return dict(size=im.size, full=full, taken=str(sub.get(0x9003) or "")[:10].replace(":", "-"), sha256=hashlib.sha256(raw).hexdigest(),
                focal_px=max(im.size) * float(f35) / 36 if f35 else None,
                prepared_sha256=hashlib.sha256((out / f"{name}.png").read_bytes()).hexdigest())


# ---- all of it

def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("target")
    a.add_argument("--pid", action="append", default=[], help="the assessor account, when the parcel has several. Repeat it for units of one building")
    a.add_argument("--find", action="store_true")
    a.add_argument("--archive", action="store_true", help="use what fetch.py saved in sources/assessor/")
    a.add_argument("--page", type=Path, help="a saved copy of the assessor's page")
    a.add_argument("--photo", type=Path, help="a saved photo")
    a.add_argument("--photo-url", default="", help="where the saved photo came from, if no page says")
    a.add_argument("--street", help="the street the front faces, if not the one in the address")
    a.add_argument("--out", type=Path, default=WORK)
    a = a.parse_args()
    foot, line, lot, accounts = find(a.target)
    row = foot["source_row"]
    address = line["city_address"] or (accounts[0]["site_addr"].title() if len(accounts) == 1 else f"Building {row}")
    print(f"row {row}, {foot['struct_id']}: {address}. {line['publisher']} outline, {float(foot['gis_area_sqft']):.0f} sq ft, "
          f"height {foot['height_ft'] or 'not measured'} ft. Parcel {lot['loc_id'] if lot else 'none'}, "
          f"{lot['footprint_share_pct'] + '% of the outline inside it' if lot else ''}")
    for r in accounts[:12]:
        print(f"  account {r['cama_id']}: {r['site_addr']}, {r['style']}, {r['stories']} stories, built {r['year_built']}. {fetch.SITE}Parcel.aspx?Pid={r['cama_id']}")
    if a.find:
        return
    out = a.out / row
    if (out / "spec.json").exists():
        sys.exit(f"{out}/spec.json exists. Move that folder before starting again.")
    whos = [account(accounts, p) for p in dict.fromkeys(a.pid)] or (
        [account(accounts, None)] if a.archive or a.page or len(accounts) == 1 else [])
    whos = [w for w in whos if w]
    if a.page and len(whos) > 1:
        sys.exit("A saved page is one account's. Give one --pid with --page.")
    if (a.archive or a.page) and not whos:
        sys.exit("This building has no assessor account to read.")
    out.mkdir(parents=True, exist_ok=True)

    # assessor facts and pictures
    records, photos, sketches = [], [], []
    for who in whos if a.archive or a.page else ():
        if a.archive:
            page = fetch.newest(who["cama_id"])
            if not page:
                sys.exit(f"Account {who['cama_id']} is not in sources/assessor/. It has to be in a batch that fetch.py ran.")
        else:
            page = fetch.parse(a.page.read_bytes().decode("utf8", "replace"))
        record, photo, sketch = facts_for_kit(page, who)
        if a.archive:
            for picture, kind, kept in ((photo, "photo", photos), (sketch, "sketch", sketches)):
                if not (picture or {}).get("file"):
                    print(f"Account {who['cama_id']} has no {kind}.")
                    continue
                if picture["sha256"] in [k["sha256"] for k in kept]:
                    print(f"Account {who['cama_id']} shows the same {kind}.")
                    continue
                raw = (fetch.ARCHIVE / picture["file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != picture["sha256"]:
                    sys.exit(f"{picture['file']} is not the file that was fetched. Run fetch.py verify.")
                name = f"{kind}-{len(kept)}"
                kept.append(dict(file=f"{name}.png", url=picture["url"], server_date=picture["server_date"], **save_image(raw, out, name, kind == "photo")))
        elif photo:
            a.photo_url = a.photo_url or photo
        if who["style"] and "Style" not in dict(record["exterior"]):
            record["exterior"].insert(0, ["Style", who["style"]])
        records.append(record)
    if a.photo:
        photos = [dict(file="photo-0.png", url=a.photo_url, server_date=None, **save_image(a.photo.read_bytes(), out, "photo-0", True))]
    if not records:  # the state's copy of the same assessor's table has a few of the facts
        records = [dict(pid=who["cama_id"], url="data/assessor.csv", areas=[], exterior=[
            [k, who[c]] for k, c in (("Style", "style"), ("Number of Stories", "stories"), ("Year Built", "year_built")) if who[c]])
            for who in whos] or [dict(pid="", url="data/assessor.csv", areas=[], exterior=[])]

    # the outline, and a frame that looks at it from the street
    lines = Outlines()
    g = lines.one(foot)
    c = np.array(g.centroid.coords[0])
    street = plain(a.street or re.sub(r"^\S*\d\S*\s+", "", address.split(";")[0]))
    near = []
    for s in streets():
        b = s.shape.bbox
        if b[0] < g.bounds[2] + 400 and b[2] > g.bounds[0] - 400 and b[1] < g.bounds[3] + 400 and b[3] > g.bounds[1] - 400:
            h = shape(s.shape.__geo_interface__)
            near.append((plain(s.record["Street"]) != street, h.distance(g), h, s.record["Street"]))
    if not near:
        sys.exit("No street within 400 ft. Check the building.")
    miss, dist, road, name = min(near, key=lambda t: t[:2])
    if miss:
        print(f"No {street!r} near. The front is taken to face {name}. If that is wrong, use --street.")
    p = road.interpolate(road.project(Point(c)))
    away = np.arctan2(c[1] - p.y, c[0] - p.x)
    e = np.concatenate([np.diff(np.array(q.exterior.coords), axis=0) for q in polygons(g)])
    th = np.angle((np.hypot(*e.T) ** 2 * np.exp(4j * np.arctan2(e[:, 1], e[:, 0]))).sum()) / 4
    th += np.round((away - th) / (np.pi / 2)) * np.pi / 2
    turn = np.array([[np.cos(th), np.sin(th)], [-np.sin(th), np.cos(th)]])
    loc = lambda q: (np.asarray(q, float)[:, :2] - c) @ turn.T  # noqa: E731
    ring = lambda h: [loc(q.exterior.coords).round(1).tolist() for q in polygons(h)]  # noqa: E731

    pts = laser(g.buffer(45).bounds)
    ground = pts[(pts[:, 3] == 2) & ~shapely.contains_xy(g.buffer(3), pts[:, 0], pts[:, 1])]
    if not len(ground):
        sys.exit("No ground returns outside this building. Check its elevation before modeling.")
    z0 = float(np.median(ground[:, 2]))
    np.save(out / "points.npy", np.c_[loc(pts), pts[:, 2] - z0, pts[:, 3:]])
    beside = [lines.one(f) for f in table("footprints.csv") if f["source_row"] != row and
              abs(float(f["x_ft"]) - c[0]) < 600 and abs(float(f["y_ft"]) - c[1]) < 600]
    beside = [h for h in beside if h.distance(g) < 45]
    shift = next(r for r in table("lidar-heights.csv") if r["source_row"] == row)
    facts = dict(
        snapshot=foot["snapshot"], row=int(row), struct_id=foot["struct_id"], building_id=foot["struct_id"], lot=lot["loc_id"] if lot else "",
        address=address, assessor=records, photos=photos, sketches=sketches,
        footprint=ring(g), footprint_sqft=round(g.area), outline=dict(publisher=line["publisher"], date=line["date"]),
        # The City publishes no porches, steps or decks, so the draft has none. Read them from the photo.
        around=dict(porches=[], stairs=[], decks=[], miscstructures=[], neighbors=[r for h in beside for r in ring(h)]),
        city_peak_ft=float(foot["height_ft"]) if foot["height_ft"] else None,  # ours, from the laser: the box the kit compares with
        outline_to_laser_shift_ft=[round(float(shift[k] or 0) * 3937 / 1200, 2) for k in ("shift_dx_m", "shift_dy_m")],
        street=name, street_found=not miss, frame=dict(epsg=2249, origin=c.tolist(), x_axis_deg=float(np.degrees(th)), z0_navd88_ft=z0),
        checked=time.strftime("%Y-%m-%d"), laser=LASER,
        gathered_with=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12])
    (out / "facts.json").write_text(json.dumps(facts, indent=1))
    print(f"-> {out}\n  photos {len(photos)}, sketches {len(sketches)}, laser points {len(pts)}, facing {name} at {dist:.0f} ft")
    for record in records:
        print(f"  record {record['pid']}:", "; ".join(": ".join(x) for x in record["exterior"]) or "none", "|", ", ".join(f"{x[0]} {x[2]:.0f}" for x in record["areas"]) or "no floor areas")
    return out


if __name__ == "__main__":
    main()
