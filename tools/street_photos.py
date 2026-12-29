"""Cyvl's street photos: where each was taken and which way it looks, in small tiles for the Walk.

    .venv/bin/python tools/street_photos.py --fetch  # once: Cyvl's photo lists, into sources/cyvl/
    .venv/bin/python tools/street_photos.py --rear   # once: ask which rear photos are served, into sources/cyvl/rear.txt
    .venv/bin/python tools/street_photos.py --data   # data/street-photos/, from those files

--data reads Parquet files, so it needs pyarrow (pip install pyarrow). Nothing else here does.

The photos are not in this repository. The Walk links to them at Cyvl's address, which is in city/street-photos.json
with the camera values and the credit. There are three kinds: 360 photos, and a front and a rear camera.

Which way a photo looks. Cyvl gives every video frame of the front and rear cameras a full pose. The 360 list gives
only a `bearing`, which is not a compass bearing: it counts anticlockwise from east. The 360 camera is bolted beside the
front camera, so its direction is the front camera's pose at the same moment, turned by one fixed angle (`mount`). That
angle was measured by matching 360 photos with front photos taken within 0.04 seconds. A photo with no frame beside it
in time has only its bearing, corrected by how far the bearings were off that day where the pose is known. It is marked, and its
tilt comes from the slope of the ground.

Where a photo was taken. Cyvl's camera positions are on the satellites' own frame (WGS84), and this project's grid is on
NAD83. In Somerville the two are 4 ft apart, and the usual conversion ignores it. `datum_ft` is that step, east and
north, from pyproj's EPSG:7912 to EPSG:6319 at 2025.9. It is for the cameras only: the items Cyvl found are already on
NAD83. 307 items marked in photos put the cameras 0.9 ft east and 3.8 ft south of the plain conversion, and 24 building
corners put them 2.2 ft east and 2.4 ft south.

city/street-photos-left-out.json lists photos the Walk must not show, as digests of their names. To leave out another:

    .venv/bin/python tools/street_photos.py --leave-out NAME

then run --data and the build. The photos on either side are then one step apart. A name can also be a video frame that
is no photo here, because the photos of single items are drawn on such frames. A digest hides a name only from a casual
reader: Cyvl's full list of photos is public, so anyone can compare.
"""
import datetime
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ROOT  # noqa: E402

OUT = ROOT / "data/street-photos"
CITY = json.loads((ROOT / "city/street-photos.json").read_text())
LEAVE = ROOT / "city/street-photos-left-out.json"
LEFT_OUT = json.loads(LEAVE.read_text())  # {about, says, photos: [digest]}
SOURCES = {x["name"]: x for x in json.loads((ROOT / "city/layers.json").read_text())}
REAR = ROOT / "sources/cyvl/rear.txt"
KINDS = ("360", "front", "rear")
TILE = 1000        # ft, the Walk's tile
APART = 0.6        # seconds: a frame further from a photo than this says nothing about it
BESIDE = 1.3       # seconds: a rear photo is asked for beside each front photo that is served
LINKED = 120       # ft: photos further apart than this are not one step along a street
ACROSS = 300       # ft: the same, where the photos between them are left out
ABREAST = 16       # requests at a time


def pack(obj):
    return gzip.compress(json.dumps(obj, separators=(",", ":")).encode(), compresslevel=9, mtime=0)


def table(name, columns=None):
    """One of Cyvl's lists, checked against the edition city/layers.json names."""
    import pyarrow.parquet as parquet
    layer = SOURCES[name]
    path = ROOT / layer["path"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != layer["sha256"]:
        raise SystemExit(f"{layer['path']} is not the edition city/layers.json names")
    t = parquet.read_table(path, columns=columns)
    assert t.num_rows == layer["rows"]
    return {c: t[c].to_numpy(zero_copy_only=False) for c in t.column_names}


def fetch():
    import ssl
    import urllib.request
    import certifi
    trust = ssl.create_default_context(cafile=certifi.where())
    for name in ("CyvlPanoramas", "CyvlFrontPhotos", "CyvlFrames", "CyvlCameras"):
        path = ROOT / SOURCES[name]["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(SOURCES[name]["url"], timeout=300, context=trust) as r:
            raw = r.read()
        if hashlib.sha256(raw).hexdigest() != SOURCES[name]["sha256"]:
            raise SystemExit(f"{path.name} on the server is not the edition city/layers.json names. Nothing was saved over the old one")
        path.write_bytes(raw)
        print(path.name, len(raw), "bytes, the edition city/layers.json names", flush=True)


def rear():
    """Ask for the header of the rear frame nearest in time to each served front photo, then the next nearest if that one
    is refused. Cyvl does not list its rear photos, and most frames are not served. The answers are kept, so a run that
    stopped goes on where it was."""
    from concurrent.futures import ThreadPoolExecutor
    import http.client
    import ssl
    import threading
    from urllib.parse import urlsplit
    import certifi
    import numpy as np
    trust, own = ssl.create_default_context(cafile=certifi.where()), threading.local()
    base = urlsplit(CITY["kinds"]["rear"]["photo"])

    def ask(name):
        for attempt in range(4):
            try:
                if not getattr(own, "line", None):
                    own.line = http.client.HTTPSConnection(base.netloc, timeout=15, context=trust)
                own.line.request("HEAD", base.path.replace("{id}", name))
                answer = own.line.getresponse()
                answer.read()
                if answer.status in (200, 403, 404):
                    return name, answer.status
            except OSError:
                own.line = None
            except http.client.HTTPException:
                own.line = None
            time.sleep(1 + attempt)
        return name, 0
    frames, front = table("CyvlFrames", ["frame_id", "facing", "timestamp_us"]), table("CyvlFrontPhotos", ["timestamp"])["timestamp"]
    mine = frames["facing"] == "rear"
    order = np.argsort(frames["timestamp_us"][mine], kind="stable")
    names, t = frames["frame_id"][mine][order], frames["timestamp_us"][mine][order]
    beside = []
    for at, k in zip(front, np.searchsorted(t, front)):
        near = [j for j in range(max(0, k - 4), min(len(t), k + 4)) if abs(t[j] - at) < BESIDE * 1e6]
        beside.append([names[j] for j in sorted(near, key=lambda j: abs(t[j] - at))])
    known = dict(line.split() for line in REAR.read_text().splitlines()) if REAR.is_file() else {}
    with REAR.open("a") as out, ThreadPoolExecutor(ABREAST) as pool:
        for turn in range(max(map(len, beside))):
            left = [b for b in beside if len(b) > turn and not any(known.get(n) == "200" for n in b[:turn])]
            for name, status in pool.map(ask, dict.fromkeys(b[turn] for b in left if b[turn] not in known)):
                if status:
                    known[name] = str(status)
                    out.write(f"{name} {status}\n")
            print("turn", turn + 1, "asked beside", len(left), "front photos,", sum(v == "200" for v in known.values()), "rear photos found", flush=True)


class Ground:
    """The Walk's ground, read the way it draws it closely enough for a slope."""
    def __init__(self):
        import numpy as np
        doc = json.loads((ROOT / "data/layers/terrain.json").read_text())
        self.g, self.v = doc["grid"], np.asarray(doc["values"], float) / 10

    def at(self, x, y):
        import numpy as np
        g, v = self.g, self.v
        c, r = np.clip((x - g["west"]) / g["step"], 0, v.shape[1] - 1.001), np.clip((g["north"] - y) / g["step"], 0, v.shape[0] - 1.001)
        a, b = c.astype(int), r.astype(int)
        s, t = c - a, r - b
        return (v[b, a] * (1 - s) + v[b, a + 1] * s) * (1 - t) + (v[b + 1, a] * (1 - s) + v[b + 1, a + 1] * s) * t


def angles(ahead, right):
    """Heading clockwise from grid north, tilt up and lean to the right, in degrees, of a camera's two axes (east, north, up)."""
    import numpy as np
    heading, tilt = np.arctan2(ahead[:, 0], ahead[:, 1]), np.arcsin(np.clip(ahead[:, 2], -1, 1))
    level = np.c_[np.cos(heading), -np.sin(heading), np.zeros(len(heading))]
    up = np.cross(level, ahead)
    lean = -np.arctan2((right * up).sum(1), (right * level).sum(1))
    return np.degrees(heading) % 360, np.degrees(tilt), np.degrees(lean)


def photos():
    """Every served photo as columns: kind, id, time, x, y, heading, tilt, lean, how its direction is known, and whether
    the next one follows it."""
    import numpy as np
    from pyproj import Transformer
    x0, y0 = (o - d for o, d in zip(CITY["origin"], CITY["datum_ft"]))
    ll, utm = Transformer.from_crs(4326, CITY["epsg"], always_xy=True), Transformer.from_crs(CITY["frames_epsg"], CITY["epsg"], always_xy=True)
    axes = [f"pose_{r}{c}" for r in range(3) for c in range(3)]
    f = table("CyvlFrames", ["frame_id", "facing", "timestamp_us", "cam_x", "cam_y", "cam_z", "utm_epsg", *axes])
    assert set(f["utm_epsg"]) == {CITY["frames_epsg"]}
    fx, fy = utm.transform(f["cam_x"], f["cam_y"])
    nx, ny = utm.transform(f["cam_x"], f["cam_y"] + 10)
    turn = np.arctan2(nx - fx, ny - fy)  # from the frames' grid north to ours
    pose = np.stack([f[a] for a in axes], 1).reshape(-1, 3, 3)
    c, s = np.cos(turn), np.sin(turn)
    ours = np.zeros_like(pose)  # rows: east, north, up. Columns: right, down, ahead
    ours[:, 0], ours[:, 1], ours[:, 2] = c[:, None] * pose[:, 0] + s[:, None] * pose[:, 1], -s[:, None] * pose[:, 0] + c[:, None] * pose[:, 1], pose[:, 2]
    fx, fy = fx - x0, fy - y0
    ground = Ground()
    is_front = f["facing"] == "front"
    order = np.flatnonzero(is_front)[np.argsort(f["timestamp_us"][is_front], kind="stable")]
    clock = f["timestamp_us"][order]
    out = {k: [] for k in ("kind", "id", "t", "x", "y", "h", "p", "o", "posed", "follows")}

    def add(kind, ids, t, x, y, h, p, o, posed, follows):
        for k, v in zip(out, (np.full(len(ids), KINDS.index(kind)), ids, t, x, y, h, p, o, posed, follows)):
            out[k].append(np.asarray(v))

    def beside(t):
        """The front camera at moment t, between the two frames round it, and whether they are close enough."""
        k = np.clip(np.searchsorted(clock, t), 1, len(clock) - 1)
        a, b = order[k - 1], order[k]
        w = np.clip((t - clock[k - 1]) / (clock[k] - clock[k - 1]), 0, 1)[:, None, None]
        m = ours[a] * (1 - w) + ours[b] * w
        u, _, v = np.linalg.svd(m)
        return u @ v, np.maximum(clock[k] - t, t - clock[k - 1]) < APART * 1e6

    def from_bearing(bearing, x, y, own):
        """Direction from a list's bearing, and tilt from the slope the car stands on."""
        h = np.radians((90 - bearing - CITY["bearing_zero"]) % 360)
        e, n = np.sin(h), np.cos(h)
        run = 15
        rise = lambda a, b: np.arctan2(ground.at(x + a * run, y + b * run) - ground.at(x - a * run, y - b * run), 2 * run)  # noqa: E731
        return (np.degrees(h) + own[0]) % 360, np.degrees(rise(e, n)) + own[1], -np.degrees(rise(n, -e)) + own[2]

    def steps(ids, following, x, y):
        """Whether each photo's next one in the list is the row after it here, one step along the street."""
        near = np.r_[np.hypot(np.diff(x), np.diff(y)) < LINKED, False]
        return near & (np.append(ids[1:], "") == following)

    def steady(posed, pose, far, t):
        """The bearings' directions, less how far the ones with a pose were off on the same day. The cameras were not
        mounted quite the same way each day: on the first one the bearings are 4.5 degrees off."""
        zone = ZoneInfo(CITY["zone"])
        day = np.array([datetime.datetime.fromtimestamp(v / 1e6, zone).toordinal() for v in t])
        h, off = far[0].copy(), (far[0] - pose[0] + 180) % 360 - 180
        for d in set(day[~posed]):
            same = posed & (day == d)
            if same.sum() > 50:
                h[day == d] -= np.median(off[same])
        return (h % 360, *far[1:])

    def against(kind, posed, pose, far):
        """Where both are known, how far the bearing's direction is from the pose's. The middle should be 0."""
        for name, a, b in zip(("heading", "tilt", "lean"), pose, far):
            off = ((b - a + 180) % 360 - 180)[posed]
            print(kind, name, "from the bearing less the pose, degrees at 5, 25, 50, 75, 95%:", np.percentile(off, [5, 25, 50, 75, 95]).round(1).tolist())

    # 360 photos: the front camera's pose at that moment, turned by the mount.
    d = table("CyvlPanoramas", ["id", "lon", "lat", "bearing", "timestamp", "next_id"])
    d = {k: v[np.argsort(d["timestamp"], kind="stable")] for k, v in d.items()}
    x, y = ll.transform(d["lon"], d["lat"])
    x, y, t = x - x0, y - y0, d["timestamp"].astype("int64")
    m, posed = beside(t)
    m = m @ np.asarray(CITY["mount"])
    h, p, o = angles(m[:, :, 2], m[:, :, 0])
    far = from_bearing(d["bearing"].astype(float), x, y, CITY["resting"]["360"])
    far = steady(posed, (h, p, o), far, t)
    against("360", posed, (h, p, o), far)
    add("360", d["id"], t, x, y, *(np.where(posed, a, b) for a, b in zip((h, p, o), far)), posed, steps(d["id"], d["next_id"], x, y))

    # Front photos: their own frame's pose, where there is one.
    d = table("CyvlFrontPhotos", ["id", "lon", "lat", "bearing", "timestamp", "next_id"])
    d = {k: v[np.argsort(d["timestamp"], kind="stable")] for k, v in d.items()}
    x, y = ll.transform(d["lon"], d["lat"])
    x, y, t = x - x0, y - y0, d["timestamp"].astype("int64")
    where = {n: i for i, n in enumerate(f["frame_id"])}
    row = np.array([where.get(n, -1) for n in d["id"]])
    posed = row >= 0
    h, p, o = angles(ours[row][:, :, 2], ours[row][:, :, 0])
    far = from_bearing(d["bearing"].astype(float), x, y, CITY["resting"]["front"])
    far = steady(posed, (h, p, o), far, t)
    against("front", posed, (h, p, o), far)
    add("front", d["id"], t, np.where(posed, fx[row], x), np.where(posed, fy[row], y),
        *(np.where(posed, a, b) for a, b in zip((h, p, o), far)), posed, steps(d["id"], d["next_id"], x, y))

    # Rear photos: the frames that are served. Every one has a pose.
    served = [line.split()[0] for line in REAR.read_text().splitlines() if line.endswith(" 200")]
    row = np.array(sorted((where[n] for n in set(served)), key=lambda i: f["timestamp_us"][i]))
    h, p, o = angles(ours[row][:, :, 2], ours[row][:, :, 0])
    video = np.array([n.split("_")[0] for n in f["frame_id"][row]])
    follows = np.r_[(np.hypot(np.diff(fx[row]), np.diff(fy[row])) < LINKED) & (video[1:] == video[:-1]), False]
    add("rear", f["frame_id"][row], f["timestamp_us"][row], fx[row], fy[row], h, p, o, np.ones(len(row), bool), follows)
    return {k: np.concatenate(v) for k, v in out.items()}


def digest(name):
    return hashlib.sha256(name.encode()).hexdigest()


def leave_out(names):
    """Add photos to the list of ones not shown."""
    known = {*table("CyvlPanoramas", ["id"])["id"], *table("CyvlFrontPhotos", ["id"])["id"], *table("CyvlFrames", ["frame_id"])["frame_id"]}
    if not names or not known.issuperset(names):
        raise SystemExit("Give the names of photos or video frames, without .jpg. Nothing was changed")
    LEAVE.write_text(json.dumps(dict(LEFT_OUT, photos=sorted({*LEFT_OUT["photos"], *map(digest, names)})), indent=1) + "\n")
    print("Now run --data and the build")


def without(d, digests):
    """The photos less the ones left out. Where every step across a gap was a step along the street, the gap is one step."""
    import numpy as np
    names, frames = [digest(n) for n in d["id"]], table("CyvlFrames", ["frame_id"])["frame_id"]
    assert {*names, *map(digest, frames)}.issuperset(digests), "a digest in city/street-photos-left-out.json is of no photo or frame"
    keep = np.flatnonzero(~np.isin(names, digests))
    ends = np.r_[0, np.cumsum(~d["follows"])]  # how many rows before each one have nothing after them
    d = dict(d, follows=np.r_[ends[keep[1:]] == ends[keep[:-1]], False])
    d = {k: v[keep] if k != "follows" else v for k, v in d.items()}
    d["follows"] &= np.r_[np.hypot(np.diff(d["x"]), np.diff(d["y"])) < ACROSS, False]
    return d


def data():
    import numpy as np
    d = photos()
    d = without(d, LEFT_OUT["photos"])
    head = np.array([n.replace(str(t), "*") for n, t in zip(d["id"], d["t"])])
    assert all("*" in n for n in head), "a photo's name does not hold its time"
    keys = np.stack([np.floor(d["x"] / TILE), np.floor(d["y"] / TILE)], 1).astype(int)
    if OUT.is_dir():
        for old in OUT.glob("*.json.gz"):
            old.unlink()
    OUT.mkdir(parents=True, exist_ok=True)
    tiles = []
    for i, j in sorted(set(map(tuple, keys.tolist()))):
        rows = np.flatnonzero((keys[:, 0] == i) & (keys[:, 1] == j))
        runs, run = np.unique(head[rows], return_inverse=True)
        whole = lambda a, by=1: np.rint(a[rows] * by).astype("int64")  # noqa: E731
        gaps = lambda a: np.diff(a, prepend=0).tolist()  # noqa: E731
        raw = pack(dict(tile=[i, j], runs=runs.tolist(), run=run.tolist(), kind=d["kind"][rows].tolist(), n=gaps(rows), t=gaps(d["t"][rows]),
                        x=whole(d["x"], 10).tolist(), y=whole(d["y"], 10).tolist(), h=whole(d["h"], 10).tolist(), p=whole(d["p"], 10).tolist(),
                        o=whole(d["o"], 10).tolist(), f=(d["posed"][rows] + 2 * d["follows"][rows]).tolist()))
        name = f"{i}_{j}.json.gz"
        (OUT / name).write_bytes(raw)
        tiles.append(dict(tile=[i, j], file=name, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), count=len(rows)))
    day = lambda t: datetime.datetime.fromtimestamp(t / 1e6, datetime.timezone.utc).date().isoformat()  # noqa: E731
    count = {k: int((d["kind"] == n).sum()) for n, k in enumerate(KINDS)}
    index = dict(about="Where Cyvl's street photos were taken and which way they look. The photos are at Cyvl's address. Made by tools/street_photos.py.",
                 origin=CITY["origin"], unit=dict(x="tenths of a US survey foot", h="tenths of a degree clockwise from grid north", p="tenths of a degree up",
                                                  o="tenths of a degree leaning right", t="microseconds since 1970, UTC"),
                 fields="n: a photo's number, as steps. The next photo along the street is n + 1 when f has 2. f has 1 when the direction is a full pose",
                 sources={n: SOURCES[n]["sha256"] for n in ("CyvlPanoramas", "CyvlFrontPhotos", "CyvlFrames")},
                 first=day(d["t"].min()), last=day(d["t"].max()), count=count, left_out=len(LEFT_OUT["photos"]), posed={k: int(d["posed"][d["kind"] == n].sum()) for n, k in enumerate(KINDS)}, tiles=tiles)
    (OUT / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    print(f"data/street-photos: {count} in {len(tiles)} tiles, {sum(t['bytes'] for t in tiles):,} bytes. Left out: {len(LEFT_OUT['photos'])}")


def manifest():
    """What the Walk's manifest says about the photos, or None when this city has none."""
    if not (OUT / "index.json").is_file():
        return None
    index = json.loads((OUT / "index.json").read_text())
    return dict(path="data/street-photos", index_sha256=hashlib.sha256((OUT / "index.json").read_bytes()).hexdigest(), count=index["count"], first=index["first"],
                tiles=index["tiles"], left_out={k: LEFT_OUT[k] for k in ("says", "photos")}, **{k: CITY[k] for k in ("credit", "label", "page", "license", "zone", "camera_ft", "within", "heights", "drawn", "kinds")})


if __name__ == "__main__":
    if "--leave-out" in sys.argv:
        raise SystemExit(leave_out(sys.argv[sys.argv.index("--leave-out") + 1:]))
    for flag, step in (("--fetch", fetch), ("--rear", rear), ("--data", data)):
        if flag in sys.argv:
            step()
            break
    else:
        raise SystemExit(__doc__)
