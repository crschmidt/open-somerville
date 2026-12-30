#!/usr/bin/env python3
"""Find and project Cyvl 360° street photos for modeling a Somerville building.

    PY models/cyvl_photos.py fetch                              # download panoramicImagery.parquet (~2 MB)
    PY models/cyvl_photos.py find "19 Banks St"                 # list nearby 360° photos and angles
    PY models/cyvl_photos.py extract row:103099 --out /tmp/v    # download & project flat rectilinear views
    PY models/cyvl_photos.py start "19 Banks St"                # extract top 2 angles + run model.py start + credit Cyvl

Uses Cyvl's public 360° panorama list (CC BY 4.0, https://openstreet3d.org) and ffmpeg's
v360=e:flat filter to render undistorted perspective views aimed straight at the building.
"""
import argparse
import csv
import datetime
import gzip
import hashlib
import json
import math
from pathlib import Path
import ssl
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PARQUET = ROOT / "sources/cyvl/panoramicImagery.parquet"
PARQUET_URL = (
    "https://dcygqrjfsypox.cloudfront.net/"
    "0e9ad4538ce0a1b7876a5bcfd6275a942b2f92472dfa4b85e93f424eb4a62eda/"
    "hackathon/parquet/layers/panoramicImagery.parquet"
)
PARQUET_SHA256 = "ab18a492d9ca1d44f9f3b85014a6578f5f24e6de026a94c4bc7fcfaba7ec86e7"
PHOTO_URL = (
    "https://dcygqrjfsypox.cloudfront.net/"
    "0e9ad4538ce0a1b7876a5bcfd6275a942b2f92472dfa4b85e93f424eb4a62eda/"
    "images360/{id}.jpg"
)
CREDIT = "Data by Cyvl, CC BY 4.0, https://openstreet3d.org"
LICENSE = "CC BY 4.0"
ORIGIN = (765000.0, 2966000.0)
DATUM_FT = (1.78, -3.86)  # WGS84 -> NAD83 step in Somerville (EPSG:2249 US survey ft)
BEARING_ZERO = 1.36       # grid convergence offset in degrees


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_parquet():
    import certifi
    PARQUET.parent.mkdir(parents=True, exist_ok=True)
    if PARQUET.is_file() and sha256_file(PARQUET) == PARQUET_SHA256:
        print(f"Already up to date: {PARQUET}")
        return
    ctx = ssl.create_default_context(cafile=certifi.where())
    print(f"Downloading {PARQUET_URL} ...")
    with urllib.request.urlopen(PARQUET_URL, timeout=120, context=ctx) as r:
        raw = r.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PARQUET_SHA256:
        sys.exit(f"SHA-256 mismatch for {PARQUET.name}: got {digest}, expected {PARQUET_SHA256}")
    PARQUET.write_bytes(raw)
    print(f"Saved {PARQUET} ({len(raw):,} bytes)")


def resolve_building(target: str) -> dict:
    """Resolve 'row:103099' or an address like '19 Banks St' to its footprint & metadata."""
    footprints = {}
    with (DATA / "footprints.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            footprints[r["source_row"]] = r

    if target.lower().startswith("row:"):
        row = target.split(":", 1)[1].strip()
        fp = footprints.get(row)
        if not fp:
            sys.exit(f"Unknown building row: {row}")
        addr = target
        loc_id = None
        with (DATA / "building-parcel-overlaps.csv").open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["source_row"] == row and r.get("rank") == "1":
                    loc_id = r["loc_id"]
                    break
        if loc_id:
            with (DATA / "assessor.csv").open(newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r["loc_id"] == loc_id:
                        addr = r["site_addr"]
                        break
    else:
        needle = " ".join(target.upper().split())
        matches = []
        with (DATA / "assessor.csv").open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if needle in " ".join(r["site_addr"].upper().split()):
                    matches.append(r)
        if not matches:
            sys.exit(f"No assessor record matching {target!r}")
        exact = [m for m in matches if " ".join(m["site_addr"].upper().split()) == needle]
        chosen = exact[0] if exact else matches[0]
        loc_id = chosen["loc_id"]
        addr = chosen["site_addr"]
        overlaps = []
        with (DATA / "building-parcel-overlaps.csv").open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["loc_id"] == loc_id:
                    overlaps.append(r)
        if not overlaps:
            sys.exit(f"No footprint found for parcel {loc_id} ({addr})")
        overlaps.sort(key=lambda r: float(r["intersection_sqft"]), reverse=True)
        row = overlaps[0]["source_row"]
        fp = footprints[row]

    x_ft, y_ft = float(fp["x_ft"]), float(fp["y_ft"])
    return {
        "row": row,
        "struct_id": fp["struct_id"],
        "address": addr,
        "x": x_ft - ORIGIN[0],
        "y": y_ft - ORIGIN[1],
        "height_ft": float(fp["height_ft"]) if fp["height_ft"] else 30.0,
        "area_sqft": float(fp["gis_area_sqft"]) if fp["gis_area_sqft"] else 0.0,
    }


def load_panoramas_near(bx: float, by: float, radius: float) -> list[dict]:
    """Load 360° panoramas within `radius` ft of local (bx, by) from data/street-photos/ or Parquet."""
    tiles_index = DATA / "street-photos/index.json"
    out = []
    if tiles_index.is_file():
        tx0, ty0 = math.floor((bx - radius) / 1000), math.floor((by - radius) / 1000)
        tx1, ty1 = math.floor((bx + radius) / 1000), math.floor((by + radius) / 1000)
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                tf = DATA / "street-photos" / f"{tx}_{ty}.json.gz"
                if not tf.is_file():
                    continue
                d = json.loads(gzip.decompress(tf.read_bytes()))
                t = 0
                for i in range(len(d["x"])):
                    t += d["t"][i]
                    if d["kind"][i] != 0:  # 360° only
                        continue
                    px, py = d["x"][i] / 10.0, d["y"][i] / 10.0
                    dist = math.hypot(bx - px, by - py)
                    if dist > radius:
                        continue
                    pid = d["runs"][d["run"][i]].replace("*", str(t))
                    h = d["h"][i] / 10.0
                    brg = math.degrees(math.atan2(bx - px, by - py)) % 360
                    rel = (brg - h + 540) % 360 - 180
                    taken = datetime.datetime.fromtimestamp(t / 1e6, datetime.timezone.utc).date().isoformat()
                    out.append(dict(id=pid, x=px, y=py, h=h, dist=dist, brg=brg, rel=rel, t=t, taken=taken, url=PHOTO_URL.format(id=pid)))
        return out

    if not PARQUET.is_file():
        sys.exit(f"Missing {PARQUET}. Run: {sys.executable} models/cyvl_photos.py fetch")
    try:
        import pyarrow.parquet as pq
    except ImportError:
        sys.exit("Reading panoramicImagery.parquet requires pyarrow: pip install pyarrow")
    from pyproj import Transformer

    tbl = pq.read_table(PARQUET, columns=["id", "lon", "lat", "bearing", "timestamp"])
    tf = Transformer.from_crs(4326, 2249, always_xy=True)
    xs, ys = tf.transform(tbl["lon"].to_numpy(), tbl["lat"].to_numpy())
    xs = xs - (ORIGIN[0] - DATUM_FT[0])
    ys = ys - (ORIGIN[1] - DATUM_FT[1])
    ids = tbl["id"].to_pylist()
    bearings = tbl["bearing"].to_numpy()
    times = tbl["timestamp"].to_numpy()
    for i in range(len(ids)):
        px, py = float(xs[i]), float(ys[i])
        dist = math.hypot(bx - px, by - py)
        if dist > radius:
            continue
        h = (90.0 - float(bearings[i]) - BEARING_ZERO) % 360
        brg = math.degrees(math.atan2(bx - px, by - py)) % 360
        rel = (brg - h + 540) % 360 - 180
        t = int(times[i])
        taken = datetime.datetime.fromtimestamp(t / 1e6, datetime.timezone.utc).date().isoformat()
        out.append(dict(id=ids[i], x=px, y=py, h=h, dist=dist, brg=brg, rel=rel, t=t, taken=taken, url=PHOTO_URL.format(id=ids[i])))
    return out


def _nearby_blockers(building: dict, radius: float = 220.0) -> list[tuple[float, float, float]]:
    """Return (x, y, approx_radius_ft) of other tall buildings near `building` for line-of-sight filtering."""
    bx, by, row = building["x"], building["y"], str(building["row"])
    out = []
    with (ROOT / "data/footprints.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["source_row"] == row:
                continue
            x = float(r["x_ft"]) - ORIGIN[0]
            y = float(r["y_ft"]) - ORIGIN[1]
            if abs(x - bx) > radius or abs(y - by) > radius:
                continue
            h = float(r["height_ft"]) if r.get("height_ft") else 0.0
            area = float(r["published_area_sqft"]) if r.get("published_area_sqft") else 0.0
            if h >= 12.0 and area >= 250.0:
                out.append((x, y, max(8.0, 0.48 * math.sqrt(area))))
    return out


def _occluded(px: float, py: float, bx: float, by: float, blockers: list[tuple[float, float, float]]) -> bool:
    """True if the 2D ray from camera (px, py) to building (bx, by) passes through another building."""
    dx, dy = bx - px, by - py
    seg2 = dx * dx + dy * dy
    if seg2 < 1.0:
        return False
    for cx, cy, rad in blockers:
        t = ((cx - px) * dx + (cy - py) * dy) / seg2
        if 0.05 < t < 0.85:
            qx, qy = px + t * dx, py + t * dy
            if math.hypot(cx - qx, cy - qy) < rad:
                return True
    return False


def pick_best_angles(photos: list[dict], count: int = 4, building: dict | None = None) -> list[dict]:
    """Select well-spaced, unobstructed viewing angles around the building, prioritizing 55-85 ft street views."""
    if not photos:
        return []
    blockers = _nearby_blockers(building) if building else []
    bx = building["x"] if building else 0.0
    by = building["y"] if building else 0.0

    def score(p):
        d = p["dist"]
        dist_pen = abs(d - 70.0) + 2.5 * max(0.0, d - 85.0)
        # Slight bonus for 3/4 angles (~45-70° or 110-135° off travel direction) vs straight-on 90°
        ang = abs(abs(p["rel"]) - 90.0)
        oblique_bonus = -10.0 if 18.0 <= ang <= 45.0 else 0.0
        occ_pen = 500.0 if (building and _occluded(p["x"], p["y"], bx, by, blockers)) else 0.0
        return occ_pen + dist_pen + oblique_bonus

    ranked = sorted(photos, key=score)
    chosen = []
    for p in ranked:
        if len(chosen) >= count:
            break
        # Ensure angular separation (>= 15° in bearing around the building)
        if all(abs(((p["brg"] - c["brg"] + 540) % 360) - 180) >= 15.0 for c in chosen):
            chosen.append(p)
    return chosen


def project_view(photo: dict, building: dict, raw_dir: Path, out_path: Path, fov: float = 78.0, width: int = 1600):
    import certifi
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{photo['id']}.jpg"
    if not raw_path.is_file():
        ctx = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(photo["url"], timeout=60, context=ctx) as r:
            raw_path.write_bytes(r.read())
    # Aim at roughly mid-height of the building from the 6.7 ft roof camera
    mid_z = max(12.0, building["height_ft"] * 0.45)
    pitch = math.degrees(math.atan2(mid_z - 6.7, max(20.0, photo["dist"])))
    pitch = max(4.0, min(18.0, pitch))
    height = int(round(width * 0.72 / 2) * 2)
    vfov = round(fov * (height / width), 1)
    vf = f"v360=e:flat:yaw={photo['rel']:.1f}:pitch={pitch:.1f}:h_fov={fov:.1f}:v_fov={vfov:.1f}:w={width}:h={height}:interp=lanczos"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_path), "-vf", vf]
    if out_path.suffix.lower() in (".jpg", ".jpeg"):
        cmd += ["-q:v", "2"]
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True)
    return raw_path


def draw_grid(img_path: Path, out_path: Path):
    import cv2
    img = cv2.imread(str(img_path))
    h, w = img.shape[:2]
    grid = img.copy()
    for x in range(50, w, 50):
        col = (0, 0, 220) if x % 100 == 0 else (0, 210, 230)
        cv2.line(grid, (x, 0), (x, h), col, 1)
        if x % 100 == 0:
            cv2.putText(grid, str(x), (x + 3, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 3)
            cv2.putText(grid, str(x), (x + 3, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 1)
    for y in range(50, h, 50):
        col = (0, 0, 220) if y % 100 == 0 else (0, 210, 230)
        cv2.line(grid, (0, y), (w, y), col, 1)
        if y % 100 == 0:
            cv2.putText(grid, str(y), (5, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 3)
            cv2.putText(grid, str(y), (5, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 1)
    cv2.imwrite(str(out_path), grid)


def cmd_find(args):
    b = resolve_building(args.target)
    photos = load_panoramas_near(b["x"], b["y"], args.radius)
    photos.sort(key=lambda p: p["dist"])
    print(f"Building row:{b['row']} ({b['struct_id']}) — {b['address']} | height {b['height_ft']:.1f} ft | local ({b['x']:.1f}, {b['y']:.1f})")
    print(f"Found {len(photos)} Cyvl 360° panoramas within {args.radius:.0f} ft:\n")
    best_ids = {p["id"] for p in pick_best_angles(photos, count=args.count, building=b)}
    for p in photos:
        star = "*" if p["id"] in best_ids else " "
        print(f" {star} dist={p['dist']:5.1f}ft  brg={p['brg']:5.1f}°  yaw={p['rel']:+6.1f}°  taken={p['taken']}  {p['id']}")
    print("\n(* = recommended distinct angles for modeling)")


def cmd_extract(args):
    b = resolve_building(args.target)
    photos = load_panoramas_near(b["x"], b["y"], args.radius)
    chosen = pick_best_angles(photos, count=args.count, building=b)
    if not chosen:
        sys.exit(f"No Cyvl 360° photos found within {args.radius} ft of {b['address']}")
    out_dir = Path(args.out or (ROOT / "sources/cyvl/views" / b["row"]))
    raw_dir = ROOT / "sources/cyvl/raw"
    manifest = {"building": b, "credit": CREDIT, "license": LICENSE, "views": []}
    for i, p in enumerate(chosen):
        out_path = out_dir / f"view_{i}_{int(round(p['dist']))}ft_brg{int(round(p['brg']))}.jpg"
        project_view(p, b, raw_dir, out_path, fov=args.fov, width=args.width)
        manifest["views"].append({**p, "file": str(out_path), "sha256": sha256_file(out_path)})
        print(f"  [{i}] {out_path}  (dist={p['dist']:.1f} ft, brg={p['brg']:.0f}°, yaw={p['rel']:+.1f}°)")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"Wrote {len(chosen)} flat rectilinear views + manifest.json to {out_dir}")


def cmd_start(args):
    b = resolve_building(args.target)
    photos = load_panoramas_near(b["x"], b["y"], args.radius)
    chosen = pick_best_angles(photos, count=max(1, args.count), building=b)
    if not chosen:
        sys.exit(f"No Cyvl 360° photos found within {args.radius} ft of {b['address']}")
    raw_dir = ROOT / "sources/cyvl/raw"
    tmp_dir = ROOT / "sources/cyvl/views" / b["row"]
    p0_path = tmp_dir / "photo-0.jpg"
    project_view(chosen[0], b, raw_dir, p0_path, fov=args.fov, width=1600)
    print(f"Starting model for row:{b['row']} ({b['address']}) with photo-0 = {chosen[0]['id']} ({chosen[0]['dist']:.1f} ft)")
    subprocess.run([sys.executable, str(ROOT / "models/model.py"), "start", f"row:{b['row']}", "--photo", str(p0_path)], check=True)

    work = ROOT / "sources/models/work" / b["row"]
    facts = json.loads((work / "facts.json").read_text())
    ox, oy = facts["frame"]["origin"]
    ang = math.radians(facts["frame"]["x_axis_deg"])
    ca, sa = math.cos(ang), math.sin(ang)

    def _prior(p, fov):
        dx = (p["x"] + ORIGIN[0]) - ox
        dy = (p["y"] + ORIGIN[1]) - oy
        tx, ty = dx * ca + dy * sa, -dx * sa + dy * ca
        mid_z = max(12.0, b["height_ft"] * 0.45)
        pitch = max(4.0, min(18.0, math.degrees(math.atan2(mid_z - 6.7, max(20.0, p["dist"])))))
        return {
            "xyz": [round(tx, 2), round(ty, 2), 6.7],
            "sigma_xy": 4.0,
            "sigma_z": 1.5,
            "pitch_deg": round(pitch, 2),
            "rectilinear": True,
        }

    # Stamp full Cyvl CC BY 4.0 provenance, exact rectilinear focal length, and soft GPS pose prior on photo-0
    facts["photos"][0].update({
        "focal_px": round(800.0 / math.tan(math.radians(args.fov / 2)), 1),
        "camera_prior": _prior(chosen[0], args.fov),
        "url": chosen[0]["url"],
        "taken": chosen[0]["taken"],
        "sha256": sha256_file(work / "photo-0.png"),
        "credit": CREDIT,
        "license": LICENSE,
    })
    # Add any additional distinct angles as photo-1.png, photo-2.png, ... with gridded read-N.png
    extra_reads = []
    for idx, p in enumerate(chosen[1:], start=1):
        p_path = work / f"photo-{idx}.png"
        r_path = work / f"read-{idx}.png"
        fov_i = args.fov + 4
        project_view(p, b, raw_dir, p_path, fov=fov_i, width=1600)
        draw_grid(p_path, r_path)
        facts["photos"].append({
            "file": p_path.name,
            "size": [1600, 1152],
            "focal_px": round(800.0 / math.tan(math.radians(fov_i / 2)), 1),
            "camera_prior": _prior(p, fov_i),
            "url": p["url"],
            "taken": p["taken"],
            "sha256": sha256_file(p_path),
            "credit": CREDIT,
            "license": LICENSE,
        })
        extra_reads.append(r_path.name)
        print(f"Added photo-{idx} = {p['id']} ({p['dist']:.1f} ft, brg {p['brg']:.0f}°) + {r_path}")
    # Also project the closest straight-on view as front-ref.png (visual reference only, not solved as a 3rd camera)
    closest = min(photos, key=lambda p: p["dist"])
    if closest["id"] not in {c["id"] for c in chosen}:
        ref_path = work / "front-ref.png"
        project_view(closest, b, raw_dir, ref_path, fov=args.fov + 8, width=1400)
        extra_reads.append(ref_path.name)
        print(f"Added straight-on reference {ref_path.name} = {closest['id']} ({closest['dist']:.1f} ft, brg {closest['brg']:.0f}°)")
    (work / "facts.json").write_text(json.dumps(facts, indent=1) + "\n")
    extra_note = f" (and {', '.join(extra_reads)})" if extra_reads else ""
    print(f"Ready! Next: inspect {work / 'read.png'}{extra_note}, fill in {work / 'reading.json'}, then run model.py apply {b['row']}")


def main():
    ap = argparse.ArgumentParser(description="Find and project Cyvl 360° street photos for modeling a Somerville building.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("fetch", help="Download Cyvl's panoramicImagery.parquet into sources/cyvl/")

    p_find = sub.add_parser("find", help="List nearby Cyvl 360° photos for a building")
    p_find.add_argument("target", help='Address (e.g. "19 Banks St") or row:<N>')
    p_find.add_argument("--radius", type=float, default=170.0, help="Search radius in feet (default: 170)")
    p_find.add_argument("--count", type=int, default=4, help="Number of recommended angles to highlight (default: 4)")

    p_ext = sub.add_parser("extract", help="Download and project flat rectilinear views aimed at a building")
    p_ext.add_argument("target", help='Address (e.g. "19 Banks St") or row:<N>')
    p_ext.add_argument("--out", help="Output folder (default: sources/cyvl/views/<row>)")
    p_ext.add_argument("--radius", type=float, default=170.0)
    p_ext.add_argument("--count", type=int, default=4)
    p_ext.add_argument("--fov", type=float, default=78.0, help="Horizontal FOV in degrees (default: 78)")
    p_ext.add_argument("--width", type=int, default=1600, help="Output image width in pixels (default: 1600)")

    p_start = sub.add_parser("start", help="Extract top Cyvl views, run model.py start, and stamp CC BY 4.0 credits")
    p_start.add_argument("target", help='Address (e.g. "19 Banks St") or row:<N>')
    p_start.add_argument("--radius", type=float, default=170.0)
    p_start.add_argument("--count", type=int, default=3, help="Number of distinct angles to prepare (default: 3; left 3/4, straight-on, right 3/4)")
    p_start.add_argument("--fov", type=float, default=78.0)

    args = ap.parse_args()
    {"fetch": lambda _: fetch_parquet(), "find": cmd_find, "extract": cmd_extract, "start": cmd_start}[args.cmd](args)


if __name__ == "__main__":
    main()
