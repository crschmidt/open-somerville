#!/usr/bin/env python3
"""Measure base shapes from the laser alone: the roofs, eaves and wall tops the Walk puts its own windows and doors on.

    PY models/shapes.py ROW [ROW ...]        measure, and save it in models/shapes/ where the fit is good enough. For a building
                                             with a finished model too, the Walk draws the model and the 3D atlas draws the shape
    PY models/shapes.py --street "Banks St" [--skip ROW ...]     every addressed building on one street without a finished model
    PY models/shapes.py --city FOLDER        every building in the city into FOLDER, one <row>.json each and results.jsonl with
                                             every score and refusal. Rows already in results.jsonl are skipped, so it can be stopped
    PY models/shapes.py check                every saved shape against data/

PY is sources/models/venv/bin/python. Nothing is downloaded and no photo is read. A shape is not a finished model
(models/specs/): it holds no window, door, material or color, and the Walk still makes those up as illustration.

The kit's draft.py does the drafting, unedited, with four things done differently, because here nobody corrects the draft:
the outline is first moved onto the laser's roof; the main roof is fitted to the points that agree and not to all of them;
side by side gables are told apart; and roofs well below the main one are cut out of it.
Drafts and scores are kept in sources/models/work/shapes/<row>/, which Git ignores.
"""
import contextlib
import hashlib
import io
import itertools
import json
import re
import shutil
import signal
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import shapely
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from shapely.affinity import translate
from shapely.geometry import LineString, Polygon, box

import kit
import shape_tiles

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(kit.SCRIPTS))
WORK = kit.WORK / "shapes"
FIT = 0.75          # the least share of roof returns within 1 ft of the shape
SEEN = 0.6          # the least share of the outline with roof returns over it
STANDS = 0.7        # the least share of the outline, where the City drew it, the walls must stand on. The Walk refuses less
STEEP = 2.5         # rise over run: a roof face steeper than this is a bad fit, seen as a spike or a flap down the wall
OVERHANG = 0.8
SMALL = 600         # square feet: a shed or a garage
LIMIT = 90          # seconds for one building
BATCH = 1000        # buildings for one set of workers


# ---- fitting

def on_roof(P):
    return P[(P[:, 3] == 6) & (P[:, 4] == 1) & (P[:, 2] > 6)][:, :3]


def mislabeled(P, g):
    """Which returns are the roof of a small structure the scan's publisher did not label as building, usually as vegetation.

    Only one or two smooth planes, low, over most of the outline, with nearly all that the laser hit first there on them. A tree is not."""
    from survey import planes
    first = (P[:, 4] == 1) & shapely.contains_xy(g.buffer(1), P[:, 0], P[:, 1])
    i = np.flatnonzero(first & np.isin(P[:, 3], (1, 3, 4, 5, 6)) & (P[:, 2] > 5) & (P[:, 2] < 18))
    if len(i) < 25:
        return i[:0]
    on = np.zeros(len(i), bool)
    for c, j in planes(P[i, :3], least=12)[0][:2]:
        if np.hypot(*c[:2]) < 0.9:
            on |= abs(P[i, :2] @ c[:2] + c[2] - P[i, 2]) < 0.35
    inside = first & shapely.contains_xy(g.buffer(-1), P[:, 0], P[:, 1])
    cells = np.unique(np.floor(P[i[on], :2] / 2), axis=0) * 2 + 1
    covered = shapely.contains_xy(g, cells[:, 0], cells[:, 1]).sum() * 4 / g.area
    share = inside[i[on]].sum() / max(1, inside.sum())
    return i[on] if on.sum() >= 25 and covered > 0.6 and share > 0.7 else i[:0]


def wall_hits(s, h, g):
    """Which returns near the rim, well under the shape, are on a wall: those around them are at many heights. A porch roof is level."""
    low = np.flatnonzero(~shapely.contains_xy(g.buffer(-4.5), s[:, 0], s[:, 1]) & (h - s[:, 2] > 1.5) & np.isfinite(h))
    out = np.zeros(len(s), bool)
    if len(low):
        tree = cKDTree(s[low, :2])
        for k, near in zip(low, tree.query_ball_point(s[low, :2], 2.0)):
            z = s[low[near], 2]
            out[k] = len(near) < 4 or np.subtract(*np.percentile(z, [80, 20])) > 1.5
    return out


def towers(parts, g, draft):
    """A small structure without the parts that stand far above the rest of it: the edge of the house beside it."""
    masses = [p for p in parts if p["type"] == "mass"]
    if g.area >= SMALL or len(masses) < 2:
        return parts
    tops = {id(p): float(height([p], np.array(Polygon(p["area"]).buffer(0).representative_point().coords), draft)[0]) for p in masses}
    main = max(masses, key=lambda p: Polygon(p["area"]).buffer(0).area)
    return [p for p in parts if id(p) not in tops or tops[id(p)] < tops[id(main)] + 8]


def shift(g, q, most=3.0, step=0.25):
    """The move that puts the outline on the roof: most returns inside, least empty outline."""
    q = q[shapely.contains_xy(g.buffer(most + 1), q[:, 0], q[:, 1])]
    cells = np.unique(np.floor(q[:, :2] / 1.0), axis=0) + 0.5
    best = (-1, 0, 0)
    for dx in np.arange(-most, most + step, step):
        for dy in np.arange(-most, most + step, step):
            n = shapely.contains_xy(g, cells[:, 0] - dx, cells[:, 1] - dy).sum() - 0.02 * np.hypot(dx, dy) * len(cells) / 10
            if n > best[0]:
                best = (n, float(dx), float(dy))
    return best[1:]


def robust(draft):
    """A stand-in for the kit's fit(): the roof most points agree on. Gables beside it do not pull it."""
    def fit(q, r, kinds=draft.COST, most=500):
        i = (q[:, 0] > r[0] + 1) & (q[:, 0] < r[1] - 1) & (q[:, 1] > r[2] + 1) & (q[:, 1] < r[3] - 1)
        q = q[i]
        if len(q) < 14:
            return None
        if len(q) > most:
            q = q[np.random.default_rng(0).choice(len(q), most, False)]
        x, y, z = q[:, 0] - (r[0] + r[1]) / 2, q[:, 1] - (r[2] + r[3]) / 2, q[:, 2]
        hx, hy = (r[1] - r[0]) / 2, (r[3] - r[2]) / 2
        best = None
        for sw in (0, 1):
            u, v, a, b = (y, x, hy, hx) if sw else (x, y, hx, hy)
            for k in kinds:
                if (sw and k in ("flat", "shed", "mansard")) or k in ("mansard", "gambrel") and min(hx, hy) < 8:
                    continue
                for s in draft.starts(k, z, b):
                    f = least_squares(lambda p: draft.height(k, p, u, v, a, b) - z, s, loss="cauchy", f_scale=0.25, max_nfev=60)
                    if k == "gable" and not (abs(f.x[2]) < 0.6 * b and 0.1 < abs(f.x[1]) < 2.5):
                        continue
                    e = abs(draft.height(k, f.x, u, v, a, b) - z)
                    c = 1 - float(np.mean(e < 0.5)) + 2 * draft.COST[k]
                    if best is None or c < best["rank"]:
                        best = dict(rank=c, score=float(np.mean(np.minimum(e, 3))), kind=k, swap=sw, p=f.x.tolist(), n=len(q))
        return best
    return fit


def clusters(p, reach=2.3):
    T, todo = cKDTree(p[:, :2]), set(range(len(p)))
    while todo:
        s = todo.pop()
        got, edge = [s], [s]
        while edge:
            for i in T.query_ball_point(p[edge.pop(), :2], reach):
                if i in todo:
                    todo.remove(i)
                    got.append(i)
                    edge.append(i)
        yield np.array(got)


def bounds(c, out=0.4):
    x0, x1 = np.percentile(c[:, 0], [2, 98]) + [-out, out]
    y0, y1 = np.percentile(c[:, 1], [2, 98]) + [-out, out]
    return [float(v) for v in (x0, x1, y0, y1)]


def over(W, q, env):
    return np.max([np.where((q[:, 0] > r[0]) & (q[:, 0] < r[1]) & (q[:, 1] > r[2]) & (q[:, 1] < r[3]), env(P, q[:, 0], q[:, 1]), -99) for r, P in W], axis=0)


def reach(r, g, near, inset=0.0, sides=(0, 1, 2, 3)):
    """Move the sides of a rectangle out to the outline where they nearly touch it."""
    for k, axis, side in ((0, 0, -1), (1, 0, 1), (2, 1, -1), (3, 1, 1)):
        if k not in sides:
            continue
        # the outline straight out from the middle of this side
        m = [(r[0] + r[1]) / 2, (r[2] + r[3]) / 2]
        m[axis] = r[k]
        far = list(m)
        far[axis] += side * 60
        hit = LineString([m, far]).intersection(g)
        hit = max(getattr(hit, "geoms", [hit]), key=lambda h: h.length)
        if 0 < hit.length < near:
            r[k] = float(r[k] + side * (hit.length - inset))
    return r


def extras(draft, fit, g):
    """A stand-in for the kit's extras(): what stands above the main roofs, with a wide cluster cut where that fits clearly better."""
    def best_cut(c, r, depth=2):
        f = fit(c, [r[0] - 1, r[1] + 1, r[2] - 1, r[3] + 1], ("flat", "shed", "gable"))
        whole = [(r, f)]
        if depth == 0 or f is None:
            return whole
        ax = 0 if r[1] - r[0] > r[3] - r[2] else 1
        a, b = r[2 * ax], r[2 * ax + 1]
        best = (f["score"] - 0.12, whole)
        for t in np.arange(a + 6, b - 6 + 0.01, 1.0):
            lo, hi = c[c[:, ax] < t], c[c[:, ax] >= t]
            if min(len(lo), len(hi)) < 20:
                continue
            rs = [bounds(lo), bounds(hi)]
            fs = [fit(s, [q[0] - 1, q[1] + 1, q[2] - 1, q[3] + 1], ("flat", "shed", "gable")) for s, q in zip((lo, hi), rs)]
            if None in fs:
                continue
            n = (fs[0]["score"] * len(lo) + fs[1]["score"] * len(hi)) / len(c)
            if n < best[0]:
                best = (n, list(zip(rs, fs)))
        return best[1]

    def find(q, W):
        top = over(W, q, draft.env)
        i = (q[:, 2] - top > 1.0) & (top > 0)
        up, base, out = q[i], top[i], []
        if len(up) < 5:
            return out
        for j in clusters(up):
            c, rise = up[j], up[j, 2] - base[j]
            if len(c) < 5:
                continue
            r = bounds(c)
            w, d = r[1] - r[0], r[3] - r[2]
            if max(w, d) < 6.5 and w * d < 30 and np.percentile(rise, 80) > 2:
                out.append(("chimney", r, float(np.percentile(c[:, 2], 90)), float(base[j].min())))
            elif len(c) >= 14 and min(w, d) > 3 and len(c) / (w * d) > 0.35:
                for s, f in best_cut(c, r):
                    if f and f["score"] < 0.8 and min(s[1] - s[0], s[3] - s[2]) > 3:
                        here = (c[:, 0] > s[0]) & (c[:, 0] < s[1]) & (c[:, 1] > s[2]) & (c[:, 1] < s[3])
                        if f["kind"] == "gable":  # out along the ridge only: wider would lift the roof beside it
                            s = reach(list(s), g, 4.0, OVERHANG, (2, 3) if f["swap"] else (0, 1))
                        out.append(("dormer", s, draft.as_planes(s, f), float(base[j][here].min())))
        return out
    return find


def height(parts, xy, draft):
    """The top of drafted parts at points, -inf where there is none."""
    z = np.full(len(xy), -np.inf)
    for p in parts:
        if p["type"] == "mass":
            i = shapely.contains_xy(Polygon(p["area"]).buffer(p.get("overhang", 0), join_style=2), xy[:, 0], xy[:, 1])
            t = p["top"]
            z[i] = np.maximum(z[i], draft.env(t["planes"], xy[i, 0], xy[i, 1]) if isinstance(t, dict) else t)
    return z


def unseen(parts, P, draft):
    """Leftover bits of outline with no roof returns. The kit guesses them nearly as tall as the roof beside them.

    A low roof is often labeled vegetation or not at all, so take what the laser hit first there. With too little, leave the bit out."""
    out = []
    for p in parts:
        if p["type"] == "mass" and p["from"] == "guess":
            i = shapely.contains_xy(Polygon(p["area"]).buffer(-0.5), P[:, 0], P[:, 1]) & (P[:, 4] == 1) & (P[:, 3] != 2) & (P[:, 2] > 6)
            if i.sum() < 8 or np.subtract(*np.percentile(P[i, 2], [75, 25])) > 3:
                continue
            p = {**p, "top": round(float(np.median(P[i, 2])), 1), "from": "laser"}
        out.append(p)
    return out


def lower(parts, q, g, draft, fit):
    """Cut roofs that lie below a drafted one out of it, as parts of their own: porches, ells and corners.

    A cut stays only if it brings more returns within a foot. Returns the parts."""
    from survey import planes
    walls = g.buffer(-OVERHANG, join_style=2)
    # A return on a wall under the eaves is not a low roof, so the rim is left out of the search.
    q = q[shapely.contains_xy(g.buffer(-1), q[:, 0], q[:, 1])]
    good = lambda some: int((abs(height(some, q, draft) - q[:, 2]) < 1).sum())  # noqa: E731
    have, n = good(parts), 0
    for least in (3, 1.5):
        low = q[height(parts, q, draft) - q[:, 2] > least]
        if len(low) < 30:
            continue
        flat = [(low[j], [[round(float(v), 3) for v in c]]) for c, j in planes(low, least=20)[0] if np.hypot(*c[:2]) < 1.6]
        for (c, top), near in itertools.product(flat + [(low[j], None) for j in clusters(low, 2.0)], (4.0, 8.0)):
            r = bounds(c, 0.3)
            if len(c) < 20 or min(r[1] - r[0], r[3] - r[2]) < 3.2:
                continue
            r = reach(r, g, near)
            if top is None:
                f = fit(c, [r[0] - 1, r[1] + 1, r[2] - 1, r[3] + 1], ("flat", "shed"))
                if not f or f["score"] > 1.2:
                    continue
                top = draft.as_planes(r, f)
            cut, new, holed = box(r[0], r[2], r[1], r[3]), [], False
            for p in parts:
                if p["type"] == "mass" and "base" not in p:
                    a = Polygon(p["area"]).buffer(0)
                    left = a.difference(cut)
                    left = max(getattr(left, "geoms", [left]), key=lambda s: s.area)
                    holed = holed or bool(left.interiors)
                    if left.area < 20:
                        continue
                    if left.area < a.area - 1:
                        p = dict(p, area=draft.ring(left))
                new.append(p)
            area = cut.intersection(walls)
            area = max(getattr(area, "geoms", [area]), key=lambda s: s.area)
            if holed or area.area < 15 or area.geom_type != "Polygon":  # holed: a low roof stands beside the main one, not inside it
                continue
            new.append(dict(type="mass", name=f"low {n + 1}", area=draft.ring(area), top=dict(planes=top), material="wood",
                            roof="roof", overhang=0.5, **{"from": "laser"}))
            if (now := good(new)) >= have + max(12, 0.01 * len(q)):
                parts, have, n = new, now, n + 1
    return parts


def broken(record):
    """What is plainly wrong with a shape that the score does not see, because few returns are there."""
    for face in record["roof"]:
        p = np.array(face, float)[:, :3]
        n = np.cross(p, np.roll(p, -1, axis=0)).sum(0)
        if np.linalg.norm(n) > 8 and np.hypot(n[0], n[1]) > STEEP * abs(n[2]):
            return ["a roof face is nearly upright"]
        if p[:, 2].min() < 2:
            return ["a roof comes down to the ground"]
    return []


# ---- the shape the Walk draws

def pieces(top, area):
    """[(plane, polygon)]: the part of an area each roof plane covers. The lowest plane wins."""
    P = [tuple(p) for p in top["planes"]] if isinstance(top, dict) else [(0, 0, top)]
    out = []
    for i, (a, b, c) in enumerate(P):
        g = area
        for j, (d, e, f) in enumerate(P):
            if i == j:
                continue
            u, v, w = d - a, e - b, f - c  # keep where a x + b y + c <= d x + e y + f
            n = np.hypot(u, v)
            if n < 1e-6:
                if w < 0 or (w == 0 and j < i):
                    g = Polygon()
                continue
            at, nx, ny = -w / n, u / n, v / n
            far = 500
            m = np.array([nx, ny]) * at
            t = np.array([-ny, nx]) * far
            g = g.intersection(Polygon([m - t, m + t, m + t + np.array([nx, ny]) * far, m - t + np.array([nx, ny]) * far]))
        out += [((a, b, c), s) for s in getattr(g, "geoms", [g]) if s.geom_type == "Polygon" and s.area > 0.2]
    return out


def geometry(parts, draft):
    """Walls and roof faces, in the building's own frame, feet above typical ground. See 'about' in the record."""
    mass = [p for p in parts if p["type"] == "mass"]
    body = sorted((p for p in mass if "base" not in p), key=lambda p: -float(np.median(height([p], np.array(p["area"]), draft))) - 0.01 * Polygon(p["area"]).area)
    rings, taken = [], Polygon()
    for p in body:  # the taller part keeps the ground they share
        a = Polygon(p["area"]).buffer(0).difference(taken.buffer(0.02, join_style=2))
        a = max(getattr(a, "geoms", [a]), key=lambda s: s.area)
        if a.is_empty or a.area < 8 or a.buffer(-0.5).is_empty:
            continue
        a = shapely.geometry.polygon.orient(Polygon(a.exterior).simplify(0.15))
        rings.append((p, a))
        taken = taken.union(a)
    tops = lambda p, x, y: float(height([p], np.array([[x, y]]), draft)[0])  # noqa: E731
    sections, faces = [], []

    def z(plane, x, y):
        return plane[0] * x + plane[1] * y + plane[2]

    def roof(p, a):
        wide = a.buffer(p.get("overhang", 0), join_style=2)
        rim = wide.exterior.buffer(0.03)
        for plane, s in pieces(p["top"], wide):
            s = shapely.geometry.polygon.orient(s)
            xy = list(s.exterior.coords)[:-1]
            edge = [int(rim.contains(LineString([xy[i], xy[(i + 1) % len(xy)]]))) for i in range(len(xy))]
            faces.append([[round(x, 2), round(y, 2), round(z(plane, x, y), 2), e] for (x, y), e in zip(xy, edge)])

    def walls(p, a, others, base):
        """One wall for each straight run under one plane: [x, y, top, x, y, top, open]. Open: no other part stands against it."""
        crease = [s.exterior for _, s in pieces(p["top"], a.buffer(1, join_style=2))]
        out, xy = [], list(a.exterior.coords)
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            L = np.hypot(bx - ax, by - ay)
            if L < 0.05:
                continue
            ux, uy = (bx - ax) / L, (by - ay) / L
            line, cuts = LineString([(ax, ay), (bx, by)]), {0.0, float(L)}
            for c in crease:
                hit = line.intersection(c)
                cuts |= {float(line.project(h)) for h in getattr(hit, "geoms", [hit]) if h.geom_type == "Point"}
            beside = [o for _, o in others]
            near = LineString([(ax + uy * 0.4, ay - ux * 0.4), (bx + uy * 0.4, by - ux * 0.4)])
            for o in beside:
                hit = near.intersection(o)
                for h in getattr(hit, "geoms", [hit]):
                    if h.geom_type == "LineString" and h.length > 0.5:
                        cuts |= {float(line.project(shapely.Point(h.coords[0]))), float(line.project(shapely.Point(h.coords[-1])))}
            t = sorted(cuts)
            t = [v for i, v in enumerate(t) if i == 0 or v - t[i - 1] > 0.3 or v == t[-1]]
            if len(t) > 2 and t[-1] - t[-2] < 0.3:
                del t[-2]
            for s, e in zip(t, t[1:]):
                m = (s + e) / 2
                mid = shapely.Point(ax + ux * m + uy * 0.4, ay + uy * m - ux * 0.4)
                free = not any(o.contains(mid) for o in beside)
                P, Q = (ax + ux * s, ay + uy * s), (ax + ux * e, ay + uy * e)
                eps = 0.02  # just inside the run, so a crease does not decide its height
                env = lambda x, y: tops(dict(p, area=a.buffer(1).exterior.coords), x, y)  # noqa: E731
                zs, ze = env(P[0] + ux * eps, P[1] + uy * eps), env(Q[0] - ux * eps, Q[1] - uy * eps)
                out.append([round(P[0], 2), round(P[1], 2), round(zs, 2), round(Q[0], 2), round(Q[1], 2), round(ze, 2), int(free)])
        sections.append(dict(name=p["name"], base=base, walls=out))

    for p, a in rings:
        walls(p, a, [r for r in rings if r[0] is not p], None)
        roof(p, a)
    for p in mass:
        if "base" in p:
            a = shapely.geometry.polygon.orient(Polygon(p["area"]).buffer(0))
            walls(p, a, [], p["base"])
            roof(p, a)
    chimneys = [[*p["area"], *p["z"]] for p in parts if p["type"] == "block" and p["name"].startswith("chimney")]
    return dict(sections=sections, roof=faces, chimneys=chimneys)


# ---- one building

def measure(row):
    import draft
    import gather
    d = WORK / row
    d.mkdir(parents=True, exist_ok=True)
    (d / "spec.json").unlink(missing_ok=True)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        sys.argv = ["gather.py", f"row:{row}", "--out", str(WORK)]
        gather.main()
        facts = json.loads((d / "facts.json").read_text())
        P = np.load(d / "points.npy")
        q = on_roof(P)
        g = max((Polygon(r).buffer(0) for r in facts["footprint"]), key=lambda s: s.area)
        least, relabeled = 60, False
        if g.area < SMALL:
            least = max(25, min(60, int(g.area / 4)))
            if shapely.contains_xy(g.buffer(-0.3), q[:, 0], q[:, 1]).sum() < least and len(i := mislabeled(P, g)):
                P[i, 3], relabeled = 6, True
                np.save(d / "points.npy", P)
                q = P[i, :3]
        dx, dy = shift(g, q) if len(q) >= least else (0, 0)
        drawn = shapely.union_all([Polygon(r).buffer(0) for r in facts["footprint"]])
        g = translate(g, dx, dy)
        facts["footprint"] = [np.round(g.exterior.coords, 2).tolist()]
        (d / "facts.json").write_text(json.dumps(facts, indent=1))
        q = q[shapely.contains_xy(g.buffer(-0.3), q[:, 0], q[:, 1])]
        if len(q) < least:
            return row, facts["address"], None, f"only {len(q)} roof returns: built or rebuilt since the scan, or hidden from it"
        fit = robust(draft)
        draft.fit, draft.split, draft.extras = fit, lambda q, r, depth=2: [(r, fit(q, r))], extras(draft, fit, g)
        try:
            spec = draft.main(d, write=False)
        except SystemExit as e:
            return row, facts["address"], None, str(e)
        for p in spec["parts"]:
            if p["type"] == "mass" and not hasattr(p["area"][0], "__len__"):  # a dormer comes as x, x, y, y
                x0, x1, y0, y1 = p["area"]
                p["area"] = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        spec["parts"] = towers(lower(unseen(spec["parts"], P, draft), q, g, draft, fit), g, draft)
    (d / "spec.json").write_text(json.dumps(spec, indent=1))
    # score: every roof return, except those within 2 ft of the rim and, a little farther in, those plainly on a wall
    s = q[shapely.contains_xy(g.buffer(-2), q[:, 0], q[:, 1])]
    if len(s) < 10:  # too narrow for that
        s = q
    h = height(spec["parts"], s, draft)
    e = np.where(np.isfinite(h), abs(h - s[:, 2]), 99)
    raw, wall = float(np.mean(e < 1)), wall_hits(s, h, g)
    e = e[~wall] if (~wall).sum() >= 10 else e
    cells = np.unique(np.floor(q[:, :2] / 3), axis=0) * 3 + 1.5
    seen = min(1.0, shapely.contains_xy(g, cells[:, 0], cells[:, 1]).sum() * 9 / g.area)
    fit_ = dict(returns=len(s), median_ft=round(float(np.median(e)), 2), within_1ft=round(float(np.mean(e < 1)), 3),
                over_3ft=round(float(np.mean(e > 3)), 3), seen=round(float(seen), 2), inset_ft=2,
                within_1ft_with_wall_hits=round(raw, 3), wall_hits=int(wall.sum()), **(dict(relabeled="vegetation or unlabeled returns read as roof") if relabeled else {}))
    why = [f"{fit_['within_1ft']:.0%} of returns within 1 ft"] if fit_["within_1ft"] < FIT else []
    why += [f"roof returns over {seen:.0%} of the outline"] if seen < SEEN else []
    record = dict(
        about="A base shape measured from the laser alone. walls: [x, y, top, x, y, top, open], base null for the ground. roof: faces of "
              "[x, y, z, 1 where the edge to the next point is an eave or rake]. chimneys: [x, x, y, y, bottom, top]. Feet in the building's frame.",
        address=facts["address"], snapshot=facts["snapshot"], row=facts["row"], struct_id=facts["struct_id"], units="US survey feet",
        frame=facts["frame"], source=facts["laser"], outline=facts["outline"], outline_moved_ft=[dx, dy], measured=time.strftime("%Y-%m-%d"),
        made_with=dict(kit=kit.PIN["commit"], shapes=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]),
        check=fit_, **geometry(spec["parts"], draft))
    ground = shapely.union_all([shapely.make_valid(Polygon([w[:2] for w in s["walls"]])) for s in record["sections"] if s["base"] is None])
    stands = ground.intersection(drawn).area / drawn.area
    why += [f"the walls stand on {stands:.0%} of the outline"] if stands < STANDS else []
    why += broken(record)
    (d / "shape.json").write_text(json.dumps(record))
    return row, facts["address"], record, "; ".join(why)


def timed(row, folder):
    """measure() for a long run: nothing it does can stop the run. Saves a good record and returns the line for results.jsonl."""
    def stop(*_):
        raise TimeoutError(f"over {LIMIT} seconds")
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(LIMIT)
    t = time.time()
    try:
        row, address, record, why = measure(row)
    except (Exception, SystemExit) as e:
        address, record, why = "", None, f"{type(e).__name__}: {str(e)[:200]}"
    signal.alarm(0)
    if record and not why:
        (Path(folder) / f"{row}.json").write_text(text(record))
    shutil.rmtree(WORK / row, ignore_errors=True)
    return dict(row=int(row), address=address, saved=bool(record and not why), why=why, seconds=round(time.time() - t, 1),
                **({"parts": len(record["sections"]), "moved": record["outline_moved_ft"], **record["check"]} if record else {}))


def several(rows, folder):
    return [timed(r, folder) for r in rows]


def city(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "results.jsonl"
    done = {json.loads(line)["row"] for line in log.read_text().splitlines()} if log.exists() else set()
    # Neighbors go to one worker together: they share laser blocks, which gather.py keeps.
    at = {r["source_row"]: (float(r["x_ft"]) // 500, float(r["y_ft"]) // 500) for r in kit.read("footprints.csv")}
    rows = sorted((r["source_row"] for r in kit.read("outlines.csv") if r["used"] == "yes" and int(r["source_row"]) not in done), key=at.get)
    print(len(done), "done before,", len(rows), "to do", flush=True)
    t, n, saved = time.time(), 0, 0
    # New workers for each batch keep memory down. max_tasks_per_child would too, but it hangs once every worker has reached it.
    for start in range(0, len(rows), BATCH):
        with ProcessPoolExecutor(7) as pool, log.open("a") as out:
            for x in as_completed([pool.submit(several, rows[i:min(i + 20, start + BATCH)], str(folder)) for i in range(start, min(start + BATCH, len(rows)), 20)]):
                for line in x.result():
                    out.write(json.dumps(line) + "\n")
                    n, saved = n + 1, saved + line["saved"]
                out.flush()
        print(f"{n} of {len(rows)}, {saved} saved, {(time.time() - t) / n * (len(rows) - n) / 60:.0f} min left", flush=True)
    print(f"finished: {saved} of {n} saved in {(time.time() - t) / 60:.0f} min", flush=True)


def text(record):
    """Indented like the other records, with each wall and face on one line."""
    s = json.dumps(record, indent=1)
    s = re.sub(r"\[\s+(-?[\d.]+(?:,\s+-?[\d.]+)*)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m[1]) + "]", s)
    return s + "\n"


def check():
    """The promises the Walk relies on."""
    foot = {r["source_row"]: r for r in kit.read("footprints.csv")}
    n = 0
    for n, r in enumerate(shape_tiles.stored(), 1):
        row, b = r["row"], foot.get(str(r["row"]))
        if not b or r["struct_id"] != b["struct_id"] or r["snapshot"] != b["snapshot"]:
            sys.exit(f"{row}: row, struct_id or snapshot is not in data/footprints.csv")
        if r["check"]["within_1ft"] < FIT or r["check"]["seen"] < SEEN:
            sys.exit(f"{row}: the fit is below the limit")
    print(n, "base shapes agree with data/")


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    if args == ["check"]:
        return check()
    kit.ready()
    if args[0] == "--city":
        return city(args[1])
    if args[0] == "--street":
        rest = args[2:]
        skip = set(rest[1:]) if rest[:1] == ["--skip"] else set()
        end = " " + args[1].upper()
        rows = [r["source_row"] for r in kit.read("outlines.csv") if r["used"] == "yes" and r["city_address"].upper().endswith(end)]
        rows = [r for r in rows if r not in skip and not (HERE / "specs" / f"{r}.json").exists()]
    else:
        rows = args
    good, failed = [], []
    with ProcessPoolExecutor(8) as pool:
        for row, address, record, why in pool.map(measure, rows):
            c = record["check"] if record else {}
            if record and not why:
                good.append(json.loads(text(record)))
            else:
                failed.append(row)
            print(f"{row} {address}: " + (f"{c['median_ft']} ft off at the median, {c['within_1ft']:.0%} within 1 ft, {c['over_3ft']:.0%} over 3 ft, "
                  f"{len(record['sections'])} parts, moved {record['outline_moved_ft']}. " if record else "") + (f"NOT SAVED: {why}" if why or not record else "saved"), flush=True)
    shape_tiles.put(good)
    shape_tiles.remove(failed)
    check()


if __name__ == "__main__":
    main()
