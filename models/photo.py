#!/usr/bin/env python3
"""Read a photo closely, and go between its pixels and feet. PY is sources/models/venv/bin/python.

    PY models/photo.py ROW zoom U0 V0 U1 V1 [U0 V0 U1 V1 ...]   zoom-1.png and so on: up to six areas in one picture
    PY models/photo.py ROW zoom "front door" "porch*"           the same around parts of the built model, with its edges beside
    PY models/photo.py ROW feet x=-27.5 U,V [U,V ...]           pixels to feet on a plane, x=, y= or z=
    PY models/photo.py ROW wall NAME U0,V0,U1,V1 [...]          a window's pixels to its place on a part's wall, at any angle
    PY models/photo.py ROW pixel X,Y,Z [X,Y,Z ...]              feet to pixels
    PY models/photo.py ROW marks                                fit the camera again without each mark in turn: finds a wrong one

Pixels are photo pixels everywhere, 1600 on the photo's longer side: in these pictures, read.png, solved.json and reading.json.
Dark areas are brightened for reading. Do not take colors from these pictures. Add --photo photo-1 for another photo.
"""
import fnmatch
import json
import pickle
import re
import sys

import cv2
import numpy as np

import kit

sys.path.insert(1, str(kit.SCRIPTS))
WIDE, TALL = 780, 620  # one close-up. Two across is about what can be viewed without shrinking


def load(row, name):
    d = kit.WORK / row
    f = d / f"{name}-full.jpg"
    f = f if f.exists() else d / f"{name}.png"
    if not f.exists():
        sys.exit(f"{f} is missing.")
    im = cv2.imread(str(f))
    return d, im, max(im.shape[:2]) / 1600


def bright(c):
    """Lift a dark crop so its middle tone is readable, and leave a light one alone."""
    mid = np.median(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)) / 255
    g = np.clip(np.log(0.5) / np.log(np.clip(mid, 0.02, 0.98)), 0.45, 1.0)
    return (255 * (c / 255.0) ** g).astype(np.uint8)


def label(c, v, at):
    x, y = at
    cv2.rectangle(c, (x - 1, y - 10), (x + 8 * len(str(v)), y + 2), (0, 0, 0), -1)
    cv2.putText(c, str(v), at, 0, 0.4, (255, 255, 255), 1, cv2.LINE_AA)


def close_up(im, k, b, title="", lift=True):
    H, W = im.shape[:2]
    u0, v0, u1, v1 = b
    u0, v0, u1, v1 = max(0, u0), max(0, v0), min(W / k, u1), min(H / k, v1)
    if u1 - u0 < 4 or v1 - v0 < 4:
        sys.exit(f"{b} is outside the photo, or too small.")
    c = im[int(v0 * k):int(v1 * k), int(u0 * k):int(u1 * k)]
    s = min(WIDE / (u1 - u0), TALL / (v1 - v0))
    size = (int((u1 - u0) * s), int((v1 - v0) * s))
    c = cv2.resize(c, size, interpolation=cv2.INTER_AREA if s < k else cv2.INTER_CUBIC)
    c = bright(c) if lift else c
    lay = c.copy()
    step = next(q for q in (10, 20, 50, 100, 200) if q * s >= 45)
    lines = [(v, 0, int((v - u0) * s)) for v in range(int(-(-u0 // step) * step), int(u1), step)]
    lines += [(v, 1, int((v - v0) * s)) for v in range(int(-(-v0 // step) * step), int(v1), step)]
    for v, down, at in lines:
        cv2.line(lay, (0, at) if down else (at, 0), (size[0], at) if down else (at, size[1]), (0, 255, 255), 1)
    c = cv2.addWeighted(lay, 0.45, c, 0.55, 0)
    for v, down, at in lines:
        label(c, v, (2, at - 2) if down else (at + 2, 11))
    out = np.full((TALL + 20, WIDE, 3), 255, np.uint8)
    out[20:20 + size[1], :size[0]] = c
    cv2.putText(out, title or "u {:.0f} to {:.0f}, v {:.0f} to {:.0f}".format(u0, u1, v0, v1), (3, 14), 0, 0.45, (0, 0, 160), 1, cv2.LINE_AA)
    return out


def read_sheet(d):
    """The kit's read.png with its grid numbered in photo pixels, so that every tool and the reading share one scale."""
    from sheet import shown
    im, old = cv2.imread(str(d / "photo-0.png")), cv2.imread(str(d / "read.png"))
    s = shown(im.shape[1], im.shape[0])
    W = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA).shape[1]
    c = cv2.resize(im, (W, old.shape[0]), interpolation=cv2.INTER_AREA)
    lay = c.copy()
    marks = [(v, down, int(v * s)) for down, end in ((0, im.shape[1]), (1, im.shape[0])) for v in range(50, end, 50)]
    for v, down, at in marks:
        cv2.line(lay, (0, at) if down else (at, 0), (W, at) if down else (at, old.shape[0]), (0, 255, 255) if v % 100 else (0, 0, 255), 1)
    c = cv2.addWeighted(lay, 0.4, c, 0.6, 0)
    for v, down, at in marks:
        if v % 100 == 0:
            label(c, v, (2, at - 3) if down else (at + 2, 12))
    cv2.imwrite(str(d / "read.png"), np.hstack([c, old[:, W:]]))


def sheet(cells, path, across=2):
    cells = cells + [np.full_like(cells[0], 255)] * (-len(cells) % across)
    cv2.imwrite(str(path), np.vstack([np.hstack(cells[i:i + across]) for i in range(0, len(cells), across)]))
    print(path)


def fresh(d):
    """The next free name, so that earlier close-ups stay."""
    used = [int(m[1]) for f in d.glob("zoom-*.png") if (m := re.fullmatch(r"zoom-(\d+)\.png", f.name))]
    return d / f"zoom-{max(used, default=0) + 1}.png"


def camera(d, name):
    f = d / "solved.json"
    cams = json.loads(f.read_text())["cameras"] if f.exists() else {}
    if name not in cams:
        sys.exit(f"No camera for {name} yet. Put marks in reading.json and run model.py apply.")
    return cams[name]


def zoom(row, name, args):
    import align
    align.install()
    from look import edges
    from render import raster
    from solve import project
    d, im, k = load(row, name)
    if all(re.fullmatch(r"-?\d+(\.\d+)?", a) for a in args):
        v = [float(a) for a in args]
        if len(v) % 4 or not 1 <= len(v) // 4 <= 6:
            sys.exit("Give four numbers for each area, up to six areas.")
        return sheet([close_up(im, k, v[i:i + 4]) for i in range(0, len(v), 4)], fresh(d), 1 if len(v) == 4 else 2)
    cam = camera(d, name)
    K = pickle.loads((d / "parts.pkl").read_bytes())
    picked = [p for p in K["parts"] if any(fnmatch.fnmatch(p[0], a) for a in args)]
    if not picked:
        sys.exit("No part has that name. PY models/part.py ROW list shows them.")
    if len(picked) > 3 and len(args) == 1:  # many parts under one name: one area round them all
        picked = [(args[0], None, None, np.vstack([p[3] for p in picked]), None)]
    drawn = raster(K["parts"], K["colors"], cam, None, tuple(cam["size"]))
    ph = cv2.resize(im, tuple(cam["size"]), interpolation=cv2.INTER_AREA)
    red = edges(ph, drawn)
    cells = []
    for n, *_, V, _F in picked[:3]:
        uv, z = project(cam["cam"], V, cam["size"])
        uv = uv[z > 1]
        if not len(uv):
            continue
        (u0, v0), (u1, v1) = uv.min(0), uv.max(0)
        pad = max(30, 0.25 * max(u1 - u0, v1 - v0))
        b = (u0 - pad, v0 - pad, u1 + pad, v1 + pad)
        if b[0] >= cam["size"][0] - 4 or b[1] >= cam["size"][1] - 4 or b[2] <= 4 or b[3] <= 4:
            print(f"{n} is outside the photo")
            continue
        cells += [close_up(im, k, b, n), close_up(red, 1, b, f"{n}: the model's edges in red")]
    if cells:
        sheet(cells, fresh(d))


def points(args, n):
    try:
        out = [[float(v) for v in a.split(",")] for a in args]
    except ValueError:
        out = []
    if not out or any(len(p) != n for p in out):
        sys.exit(f"Give points as {n} numbers with commas and no spaces.")
    return out


def feet(row, name, args):
    import align
    align.install()
    from solve import back
    plane = re.fullmatch(r"([xyz])=(-?\d+(?:\.\d+)?)", args[0]) if args else None
    if not plane:
        sys.exit("Name a plane first: x=-27.5 for a wall facing the street, y=14 for a side, z=0 for the ground.")
    axis, at = "xyz".index(plane[1]), float(plane[2])
    c = camera(kit.WORK / row, name)
    eye = np.array(c["cam"][3:6])
    for uv in points(args[1:], 2):
        X = back(c["cam"], uv, axis, at, c["size"])
        ray = X - eye
        steep = abs(ray[axis]) / np.linalg.norm(ray)
        px = np.linalg.norm(back(c["cam"], [uv[0] + 1, uv[1] + 1], axis, at, c["size"]) - X)
        print(f"{uv[0]:g},{uv[1]:g} -> x {X[0]:.2f}  y {X[1]:.2f}  z {X[2]:.2f}   one pixel is {px:.2f} ft" + ("   << almost edge-on, so rough" if steep < 0.25 else ""))


def walls(parts, name):
    """The upright faces of a part, seen from above: (start, end, outward normal), and a test for a place inside another mass."""
    import shapely
    from shorthand import shape, top_at
    part = next((p for p in parts if p["name"] == name and "area" in p), None)
    if part is None:
        sys.exit(f"No part named {name!r} with an area. Parts with walls: " + ", ".join(p["name"] for p in parts if p["type"] == "mass"))
    others = [(p, shape(p["area"])) for p in parts if p["type"] == "mass" and p["name"] != name]

    def buried(x, y, z):
        return any(p.get("base", -9) < z < top_at(p, x, y) and g.contains(shapely.Point(x, y)) for p, g in others)
    g = shapely.geometry.polygon.orient(shape(part["area"]))
    P, out = np.array(g.exterior.coords), []
    for a, b in zip(P[:-1], P[1:]):
        e = b - a
        if np.hypot(*e) < 0.8:
            continue
        out.append((a, b, np.array([e[1], -e[0]]) / np.hypot(*e)))
    return out, buried


def on_wall(c, faces, buried, px):
    """Where an opening's pixels fall: the face its middle is on, and [from, to, bottom, top] about that face's middle.
    Returns (face, middle of the face, box, how squarely the camera sees it, feet past the end of the wall)."""
    import align
    import cv2
    K = np.array(c["cam"][:7])
    R, eye = cv2.Rodrigues(K[:3])[0], K[3:6]

    def ray(u, v):
        xn, yn = align.undistort_xy(c["cam"], float(u), float(v), c["size"])
        return np.array([xn, yn, 1.0]) @ R

    found = []
    for a, b, n in faces:
        if (eye[:2] - a) @ n <= 0:
            continue  # it faces away
        m, L = (a + b) / 2, np.hypot(*(b - a))
        # Along the wall as the kit turns a window: its own -x is the outward normal
        along = np.array([n[1], -n[0]])

        def hit(u, v):
            d = ray(u, v)
            t = ((m - eye[:2]) @ n) / (d[:2] @ n)
            X = eye + d * t
            return t, float((X[:2] - m) @ along), float(X[2])
        (_, p, z1), (_, q, z0) = hit(*px[:2]), hit(*px[2:])
        t, u, z = hit((px[0] + px[2]) / 2, (px[1] + px[3]) / 2)
        if t <= 0 or buried(*(m + along * np.clip(u, 0.2 - L / 2, L / 2 - 0.2) + n * 0.3), z):
            continue
        d = ray((px[0] + px[2]) / 2, (px[1] + px[3]) / 2)
        found.append((max(0, abs(u) - L / 2), t, (a, b, n), m, [min(p, q), max(p, q), min(z0, z1), max(z0, z1)], abs(d[:2] @ n) / np.linalg.norm(d), L))
    if not found:
        return None
    found.sort(key=lambda f: (round(f[0] * 2), f[1]))  # on the wall first, then the nearest
    over, _, face, m, box, square, L = found[0]
    return face, m, box, square, max(over, max(-L / 2 - box[0], box[1] - L / 2, 0))


def placed(c, parts, p, photo):
    """A window or door given as {"on": part, "px": [...]}, with its place worked out. Returns (part, a line about it)."""
    q = {k: v for k, v in p.items() if k not in ("on", "px")}
    got = on_wall(c, *walls(parts, p["on"]), p["px"])
    if got is None:
        sys.exit(f"{p['name']}: the camera sees no wall of {p['on']} there.")
    (_, _, n), m, box, square, over = got
    said = f"{p['name']}: {box[1] - box[0]:.1f} x {box[3] - box[2]:.1f} ft, sill {box[2]:.1f}"
    ax = int(abs(n[1]) > abs(n[0]))
    if abs(n[ax]) > 0.9995:  # a straight wall: an ordinary measured opening, which the checks can count
        q |= {"wall": (("back", "left") if n[ax] > 0 else ("front", "right"))[ax], "at": round(float(m[ax]), 2), "px": [photo, *p["px"]]}
        said += f", {q['wall']} wall at {q['at']}"
    else:
        q |= {"wall": "front", "at": 0, "box": [round(float(v), 2) for v in box], "seen": [photo, *p["px"]],
              "turn": [*(round(float(v), 3) for v in m), round(float(np.degrees(np.arctan2(n[1], n[0]))) - 180, 2)]}
        said += f", on the wall facing {np.degrees(np.arctan2(n[1], -n[0])):+.0f} degrees from the street (+ is left)"
    if over > 0.3:
        said += f"   << {over:.1f} ft past the end of that wall. Wrong pixels, wrong part, or a camera that is off"
    if square < 0.25:
        said += "   << almost edge-on, so its width is rough. Give a usual width by hand if it looks wrong"
    return q, said


def expanded(d):
    from shorthand import expand
    load = lambda n: json.loads((d / n).read_text())  # noqa: E731
    return expand(load("spec.json"), load("facts.json"), load("solved.json")["boxes"])


def wall(row, name, args):
    d = kit.WORK / row
    c, parts = camera(d, name), expanded(d)
    for i, px in enumerate(points(args[1:], 4)):
        q, said = placed(c, parts, {"type": "window", "name": f"{args[0]} window {i + 1}", "from": "photo", "on": args[0], "px": px}, name)
        print(said)
        print("  " + json.dumps(q))
    print('To use one, put {"type": "window", "name": ..., "from": "photo", "on": "' + args[0] + '", "px": [...]} in "parts". apply places it again whenever the camera moves.')


def pixel(row, name, args):
    import align
    align.install()
    from solve import project
    c = camera(kit.WORK / row, name)
    X = points(args, 3)
    uv, z = project(c["cam"], X, c["size"])
    for p, q, depth in zip(X, uv, z):
        off = depth < 0 or not (0 <= q[0] <= c["size"][0] and 0 <= q[1] <= c["size"][1])
        print(f"{p[0]:g},{p[1]:g},{p[2]:g} -> {q[0]:.0f},{q[1]:.0f}" + ("   outside the photo" if off else ""))


def marks(row, name):
    import align
    align.install()
    from shorthand import spot
    from solve import camera as fit, project
    d = kit.WORK / row
    spec, survey, facts = (json.loads((d / f).read_text()) for f in ("spec.json", "survey.json", "facts.json"))
    ph = spec.get("photos", {}).get(name)
    if not ph:
        sys.exit("No marks yet. Put them in reading.json and run model.py apply.")
    size, focal = next((p["size"], p.get("focal_px")) for p in facts["photos"] if p["file"] == f"{name}.png")
    default_g = align.street_ground_z(d, facts, survey) if align.get_config().street_ground else np.median([v for v in survey["ground"].values() if v is not None])
    ground = ph.get("ground", default_g)
    solved = camera(d, name)
    new = solved.get("renamed", {})  # solve.py may have taken a corner for another one
    M = [m if len(m) == 5 else [*m[:2], *spot(spec, new.get(m[2], m[2]))] for m in ph["marks"]]
    E = [e if len(e) == 6 else [*e[:4], *spot(spec, new.get(e[4], e[4]), True)[:2]] for e in ph.get("edges", [])]
    eye = np.array(solved["cam"][3:6])
    away = eye - np.mean([m[2:5] for m in M], 0)
    turn = float(np.degrees(np.arctan2(away[1], away[0])))
    far = (float(np.hypot(*away[:2])),)
    go = lambda A: fit(A, E, focal, size, ground, (turn - 20, turn, turn + 20), far, 150)  # noqa: E731
    cam, err, _ = go(M)
    print(f"all {len(M)} marks: median {np.median(err):.1f} px, worst {err.max():.0f}, eye {np.round(cam[3:6], 1).tolist()}")
    if 2 * (len(M) - 1) + len(E) < 8 or len(M) < 5:
        return print("Too few marks to leave one out. Add more.")
    print("leaving out one at a time: `lands` is how far the others put it from where you marked it")
    rows = []
    for i, m in enumerate(M):
        c, e, _ = go(M[:i] + M[i + 1:])
        q = project(c, m[2:5], size)[0][0]
        rows.append((float(np.median(e)), float(e.max()), float(np.hypot(*(q - m[:2]))), q, c, i))
    usual = np.median([r[2] for r in rows])
    for med, worst, lands, q, c, i in rows:
        m = ph["marks"][i]
        odd = lands > 25 and lands > 2.5 * usual and med < 0.75 * np.median(err)
        print(f"  {str(m[2] if len(m) == 3 else m[2:]):<24} at {m[0]:.0f},{m[1]:.0f}  the rest: median {med:.1f}, worst {worst:.0f}   "
              f"lands {lands:.0f} px off, at {q[0]:.0f},{q[1]:.0f}   eye z {c[5]:.1f}" + ("   << check this one first" if odd else ""))
    print("A mark far from all the others lands far off even when it is right. Look at it before you move or drop it.")


def main(a):
    name = "photo-0"
    if "--photo" in a:
        i = a.index("--photo")
        name = a[i + 1]
        a = a[:i] + a[i + 2:]
    if len(a) < 2:
        sys.exit(__doc__)
    row, what, *rest = a
    if what == "marks" and not rest:
        marks(row, name)
    elif what in ("zoom", "feet", "wall", "pixel") and rest:
        {"zoom": zoom, "feet": feet, "wall": wall, "pixel": pixel}[what](row, name, rest)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
