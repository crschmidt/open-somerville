#!/usr/bin/env python3
"""Measure base shapes from the laser alone: the roofs, eaves and wall tops the Walk puts its own windows and doors on.

    PY models/shapes.py ROW [ROW ...]        measure, and save models/shapes/<row>.json where the fit is good enough. For a building
                                             with a finished model too, the Walk draws the model and the 3D atlas draws the shape
    PY models/shapes.py --street "Banks St" [--skip ROW ...]     every addressed building on one street without a finished model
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
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import shapely
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from shapely.affinity import translate
from shapely.geometry import LineString, Polygon, box

import kit

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(kit.SCRIPTS))
OUT, WORK = HERE / "shapes", kit.WORK / "shapes"
FIT = 0.75          # the least share of roof returns within 1 ft of the shape
SEEN = 0.6          # the least share of the outline with roof returns over it
OVERHANG = 0.8


# ---- fitting

def on_roof(P):
    return P[(P[:, 3] == 6) & (P[:, 4] == 1) & (P[:, 2] > 6)][:, :3]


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
        dx, dy = shift(g, q) if len(q) >= 60 else (0, 0)
        g = translate(g, dx, dy)
        facts["footprint"] = [np.round(g.exterior.coords, 2).tolist()]
        (d / "facts.json").write_text(json.dumps(facts, indent=1))
        q = q[shapely.contains_xy(g.buffer(-0.3), q[:, 0], q[:, 1])]
        if len(q) < 60:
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
        spec["parts"] = lower(unseen(spec["parts"], P, draft), q, g, draft, fit)
    (d / "spec.json").write_text(json.dumps(spec, indent=1))
    # score: every roof return, except those within 2 ft of the rim, where the laser also hits walls
    s = q[shapely.contains_xy(g.buffer(-2), q[:, 0], q[:, 1])]
    e = abs(height(spec["parts"], s, draft) - s[:, 2])
    e = np.where(np.isfinite(e), e, 99)
    cells = np.unique(np.floor(q[:, :2] / 3), axis=0) * 3 + 1.5
    seen = min(1.0, shapely.contains_xy(g, cells[:, 0], cells[:, 1]).sum() * 9 / g.area)
    fit_ = dict(returns=len(s), median_ft=round(float(np.median(e)), 2), within_1ft=round(float(np.mean(e < 1)), 3),
                over_3ft=round(float(np.mean(e > 3)), 3), seen=round(float(seen), 2), inset_ft=2)
    why = [f"{fit_['within_1ft']:.0%} of returns within 1 ft"] if fit_["within_1ft"] < FIT else []
    why += [f"roof returns over {seen:.0%} of the outline"] if seen < SEEN else []
    record = dict(
        about="A base shape measured from the laser alone. walls: [x, y, top, x, y, top, open], base null for the ground. roof: faces of "
              "[x, y, z, 1 where the edge to the next point is an eave or rake]. chimneys: [x, x, y, y, bottom, top]. Feet in the building's frame.",
        address=facts["address"], snapshot=facts["snapshot"], row=facts["row"], struct_id=facts["struct_id"], units="US survey feet",
        frame=facts["frame"], source=facts["laser"], outline=facts["outline"], outline_moved_ft=[dx, dy], measured=time.strftime("%Y-%m-%d"),
        made_with=dict(kit=kit.PIN["commit"], shapes=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]),
        check=fit_, **geometry(spec["parts"], draft))
    (d / "shape.json").write_text(json.dumps(record))
    return row, facts["address"], record, "; ".join(why)


def text(record):
    """Indented like the other records, with each wall and face on one line."""
    s = json.dumps(record, indent=1)
    s = re.sub(r"\[\s+(-?[\d.]+(?:,\s+-?[\d.]+)*)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m[1]) + "]", s)
    return s + "\n"


def check():
    """The promises the Walk relies on."""
    foot = {r["source_row"]: r for r in kit.read("footprints.csv")}
    saved = sorted(OUT.glob("*.json"), key=lambda f: int(f.stem))
    for f in saved:
        r, b = json.loads(f.read_text()), foot.get(f.stem)
        if not b or str(r["row"]) != f.stem or r["struct_id"] != b["struct_id"] or r["snapshot"] != b["snapshot"]:
            sys.exit(f"{f.name}: row, struct_id or snapshot is not in data/footprints.csv")
        if r["check"]["within_1ft"] < FIT or r["check"]["seen"] < SEEN:
            sys.exit(f"{f.name}: the fit is below the limit")
    print(len(saved), "base shapes agree with data/")


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    if args == ["check"]:
        return check()
    kit.ready()
    if args[0] == "--street":
        rest = args[2:]
        skip = set(rest[1:]) if rest[:1] == ["--skip"] else set()
        end = " " + args[1].upper()
        rows = [r["source_row"] for r in kit.read("outlines.csv") if r["used"] == "yes" and r["city_address"].upper().endswith(end)]
        rows = [r for r in rows if r not in skip and not (HERE / "specs" / f"{r}.json").exists()]
    else:
        rows = args
    OUT.mkdir(exist_ok=True)
    with ProcessPoolExecutor(8) as pool:
        for row, address, record, why in pool.map(measure, rows):
            f = OUT / f"{row}.json"
            c = record["check"] if record else {}
            if record and not why:
                f.write_text(text(record))
            else:
                f.unlink(missing_ok=True)
            print(f"{row} {address}: " + (f"{c['median_ft']} ft off at the median, {c['within_1ft']:.0%} within 1 ft, {c['over_3ft']:.0%} over 3 ft, "
                  f"{len(record['sections'])} parts, moved {record['outline_moved_ft']}. " if record else "") + (f"NOT SAVED: {why}" if why or not record else "saved"), flush=True)
    check()


if __name__ == "__main__":
    main()
