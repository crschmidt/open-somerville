#!/usr/bin/env python3
"""Ask the laser points of one building questions, without writing code. PY is sources/models/venv/bin/python.

    PY models/laser.py ROW box X0 X1 Y0 Y1 [Z0 Z1]      what is in a box: planes to paste into "top", levels, wall lines
    PY models/laser.py ROW box NAME                     the same, over a part of the built model, from 3 ft below it to 3 ft above
    PY models/laser.py ROW draw [X0 X1 Y0 Y1 [Z0 Z1]]   laser.png: from above, from the street and from the right side
    PY models/laser.py ROW score [all]                  every roof, floor and step of the built model against the laser

Building feet: x runs from the street to the back, y is + on the left seen from the street, z is up from typical ground.
Every label is read, because porches, decks and dark flat roofs often carry the one for vegetation. A plane is a fact about
the points. Whether it is a roof, a hedge or a parked van is for you to judge from the sketch and the photo.
"""
import json
import pickle
import sys

import numpy as np
import shapely
from shapely.geometry import Polygon

import kit

sys.path.insert(1, str(kit.SCRIPTS))
LABEL = {1: "none", 2: "ground", 3: "low veg", 4: "veg", 5: "high veg", 6: "building", 7: "noise", 18: "noise"}
NEAR = 1.5  # a return this close in height to a surface is taken as a hit on it, or on something at its height


def load(row):
    d = kit.WORK / row
    if not (d / "points.npy").exists():
        sys.exit(f"Nothing gathered for {row}. Run model.py start first.")
    P = np.load(d / "points.npy")
    return d, P[~np.isin(P[:, 3], (7, 18))]


def parts_of(d):
    f = d / "parts.pkl"
    if not f.exists():
        sys.exit("No built model yet. Run model.py apply first, or give the box in feet.")
    return [p for p in pickle.loads(f.read_bytes())["parts"] if p[1] != "ground"]


def within(P, box):
    x0, x1, y0, y1, *z = box
    keep = (P[:, 0] >= x0) & (P[:, 0] <= x1) & (P[:, 1] >= y0) & (P[:, 1] <= y1)
    return P[keep & (P[:, 2] >= z[0]) & (P[:, 2] <= z[1])] if z else P[keep]


def labels(q):
    return ", ".join(f"{LABEL.get(int(k), int(k))} {n}" for k, n in sorted(zip(*np.unique(q[:, 3], return_counts=True)), key=lambda t: -t[1]))


def span(v, lo=2, hi=98):
    return "{:.1f} to {:.1f}".format(*np.percentile(v, [lo, hi]))


def peaks(v, step=0.25, half=0.35, most=6):
    """Values many points share, strongest first: floors when v is height, walls when v is x or y."""
    if len(v) < 5:
        return []
    at = np.arange(v.min(), v.max() + step, step)
    n = np.array([np.sum(abs(v - a) < half) for a in at])
    out, floor = [], max(5, 1.6 * len(v) * 2 * half / max(np.ptp(v), 2 * half))  # clearly more than an even spread
    while len(n) and n.max() >= floor and len(out) < most:
        near = abs(v - at[n.argmax()]) < half
        m = float(np.median(v[near]))
        out.append((m, int(near.sum())))
        n[abs(at - m) < 1] = 0
    return out


def layers(X, least, tol=0.25, steepest=1.6, most=8):
    """Planes among points that lie over each other. The kit's survey.planes compares neighbors on the plan, so the
    floors of a porch confuse it. This tries planes through three nearby points, and keeps one only if clearly more
    points lie on it than just above and below it. Fixed seed: the same box always gives the same answer."""
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    rng, out, X = np.random.default_rng(0), [], X.copy()
    while len(X) >= least and len(out) < most:
        T = cKDTree(X)
        best = (0, None)
        for i in rng.integers(len(X), size=600):
            near = T.query_ball_point(X[i], 7)
            if len(near) < 6:
                continue
            a, b, c = X[i], *X[rng.choice(near, 2, replace=False)]
            n = np.cross(b - a, c - a)
            if abs(n[2]) < 0.4 * np.linalg.norm(n) or abs(n[2]) < 1.0:  # a wall, or three points almost in a line
                continue
            w = np.r_[-n[:2] / n[2], 0]
            w[2] = a[2] - w[:2] @ a[:2]
            on = int((abs(X[:, :2] @ w[:2] + w[2] - X[:, 2]) < tol).sum())
            if on > best[0]:
                best = (on, w)
        if best[0] < least:
            break
        w = best[1]
        for _ in range(3):
            j = np.where(abs(X[:, :2] @ w[:2] + w[2] - X[:, 2]) < tol)[0]
            group = connected_components(cKDTree(X[j, :2]).sparse_distance_matrix(cKDTree(X[j, :2]), 2.8))[1] if len(j) else []
            j = j[group == np.bincount(group).argmax()] if len(j) else j  # one patch, not two that happen to line up
            if len(j) < least:
                break
            w = np.linalg.lstsq(np.c_[X[j, :2], np.ones(len(j))], X[j, 2], rcond=None)[0]
        if len(j) < least:
            X = np.delete(X, np.where(abs(X[:, :2] @ best[1][:2] + best[1][2] - X[:, 2]) < tol)[0][:max(1, best[0] // 2)], 0)
            continue
        close = np.array([len(v) > 0 for v in cKDTree(X[j, :2]).query_ball_point(X[:, :2], 1.5)])
        e = abs(X[:, :2] @ w[:2] + w[2] - X[:, 2])
        around = int((close & (e >= tol) & (e < 3 * tol)).sum())
        spread = np.linalg.svd(X[j, :2] - X[j, :2].mean(0), compute_uv=False)[1] / len(j) ** 0.5
        if len(j) > 1.2 * around and np.hypot(*w[:2]) < steepest and spread > 0.4:  # wide enough to be a surface, not a wall's foot
            out.append((w, X[j]))
        X = np.delete(X, j, 0)
    return sorted(out, key=lambda t: -len(t[1]))


def box(P, b):
    q = within(P, b)
    print(f"{len(q)} returns ({labels(q) if len(q) else 'none'})")
    if not len(q):
        return
    print(f"  x {span(q[:, 0])}   y {span(q[:, 1])}   z {span(q[:, 2])}   (2nd to 98th percentile)")
    for name, k in (("levels z", 2), ("lines x", 0), ("lines y", 1)):
        if at := peaks(q[:, k]):
            print(f"  {name}: " + ", ".join(f"{m:.1f} ({n})" for m, n in at))
    found = 0
    above = q[q[:, 3] != 2][:, :3]
    for c, a in layers(above, max(8, min(15, len(above) // 5))) if len(above) >= 8 else []:
        found += 1
        off = float(np.median(abs(a[:, :2] @ c[:2] + c[2] - a[:, 2])))
        print(f"  plane {[round(float(v), 3) for v in c]}  {len(a)} returns, {off:.2f} ft off, slope {np.hypot(*c[:2]):.2f}, "
              f"x {span(a[:, 0])}, y {span(a[:, 1])}, z {span(a[:, 2])}")
    if not found:
        print("  no plane stands out here. Try a smaller box, or draw")


def tops(V, F):
    """The faces of a part that look up, and their outline on the plan."""
    T = V[F]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    up = F[n[:, 2] > 0.35 * (np.linalg.norm(n, axis=1) + 1e-12)]
    shape = shapely.union_all([Polygon(t[:, :2]).buffer(0.01) for t in V[up]]) if len(up) else Polygon()
    return up, shape


def buried(V, up, shape, others):
    """Share of a surface with another part's solid right on top of it: a wall under its own roof, a floor inside the house."""
    x0, y0, x1, y1 = shape.bounds
    step = max(0.5, (shape.area / 150) ** 0.5)
    X, Y = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step))
    xy = np.c_[X.ravel(), Y.ravel()]
    xy = xy[shapely.contains_xy(shape, xy[:, 0], xy[:, 1])]
    if not len(xy):
        return 0.0
    from render import top
    z = top(V, up, xy) + 0.08
    hidden = np.zeros(len(xy), bool)
    px, py = xy.T
    for W, G in others:
        a, b, c = W[G].transpose(1, 2, 0)[..., None]  # each corner's x, y and z, a row for each face
        D = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        flat = abs(D) < 1e-9
        D = np.where(flat, 1, D)
        u = ((b[0] - a[0]) * (py - a[1]) - (px - a[0]) * (b[1] - a[1])) / D
        t = ((px - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (py - a[1])) / D
        over = ~flat & (t >= 0) & (u >= 0) & (t + u < 1) & (a[2] + t * (b[2] - a[2]) + u * (c[2] - a[2]) > z)
        crossed = over.sum(0)  # an odd number of faces above a point means it is inside
        hidden |= crossed % 2 == 1
    return float(hidden.mean())


def surfaces(d, P, least=8):
    """Each upward surface of at least `least` sq ft: how far it is from returns near its height, and what else is there."""
    from render import top
    parts = parts_of(d)
    first = P[(P[:, 4] == 1) & (P[:, 3] != 2)]
    body = [(n, m, s, V, *tops(V, F)) for n, m, s, V, F in parts if m not in ("glass", "frame")]
    solid = {n: (V, F, V.min(0), V.max(0)) for n, m, _, V, F in parts if m not in ("glass", "frame")}
    out = []
    for name, _, source, V, up, shape in body:
        if shape.area < least:
            continue
        x0, y0, x1, y1 = shape.bounds
        high = V[up][:, :, 2].min()
        others = [(W, G) for n, (W, G, lo, hi) in solid.items() if n != name and hi[2] > high and lo[0] < x1 and hi[0] > x0 and lo[1] < y1 and hi[1] > y0]
        if buried(V, up, shape, others) > 0.6:
            continue
        inside = shape.buffer(-0.35)
        near = lambda Q: Q[shapely.contains_xy(inside, Q[:, 0], Q[:, 1])]  # noqa: E731
        a = near(first)
        everything = near(P[P[:, 3] != 2])
        mine = top(V, up, a[:, :2]) if len(a) else np.array([])
        above = np.full(len(a), -np.inf)
        for other, _, _, W, up2, shape2 in body:
            if other != name and len(a) and shape2.intersects(shape):
                above = np.maximum(above, top(W, up2, a[:, :2]))
        open_sky = mine >= above - 0.05
        e = top(V, up, everything[:, :2]) - everything[:, 2] if len(everything) else np.array([])
        for other, _, _, W, up2, shape2 in body:  # a return belongs to the surface nearest it: a soffit does not claim the roof's
            if other != name and len(e) and shape2.area >= least and shape2.intersects(shape):
                e[abs(top(W, up2, everything[:, :2]) - everything[:, 2]) < abs(e) - 0.05] = np.inf
        hit = e[np.isfinite(e) & (abs(e) < NEAR)]
        seen, off = int(open_sky.sum()), abs((mine - a[:, 2])[open_sky])
        r = dict(part=name, source=source, sq_ft=round(shape.area), z=[round(float(v), 1) for v in (V[up][:, :, 2].min(), V[up][:, :, 2].max())],
                 hits=len(hit), median_ft=round(float(np.median(abs(hit))), 2) if len(hit) else None,
                 bias_ft=round(float(np.median(hit)), 2) if len(hit) else None,
                 open_returns=seen, open_near=round(float(np.mean(off < NEAR)), 2) if seen else None,
                 open_laser_z=round(float(np.median(a[open_sky][:, 2])), 1) if seen else None)
        r["look"] = trouble(r)
        out.append(r)
    return out


def trouble(r):
    if r["hits"] < 6:
        return "hardly measured" if r["source"] == "laser" else ""
    if r["median_ft"] > 0.45:
        return f"{'too high' if r['bias_ft'] > 0 else 'too low'} by about {abs(r['bias_ft'])} ft" if abs(r["bias_ft"]) > 0.3 else "wrong slope, or steps"
    if r["open_returns"] >= 15 and r["open_near"] < 0.4:
        return f"most first returns here are near z {r['open_laser_z']}: a tree above, or a wrong part"
    return ""


def score(row, everything=False):
    d, P = load(row)
    S = surfaces(d, P)
    (d / "surfaces.json").write_text(json.dumps(dict(near_ft=NEAR, surfaces=S), indent=1))
    show = [r for r in S if everything or r["look"] or r["hits"] >= 6]
    print(f"surfaces against returns within {NEAR} ft of them, any label. open: share of first returns that agree, where nothing is above")
    for r in sorted(show, key=lambda r: (not r["look"], -r["sq_ft"])):
        miss = f"{r['median_ft']:.2f} ft" if r["hits"] else "   -   "
        share = f"{r['open_near']:.0%} of {r['open_returns']}" if r["open_returns"] else "covered"
        print(f"  {r['part'][:30]:<30} {r['sq_ft']:>5} sq ft  z {r['z'][0]:>5} to {r['z'][1]:<5} {r['hits']:>5} hits  {miss}  open {share:<12} {r['source']:<6} {'<< ' + r['look'] if r['look'] else ''}")
    if len(S) > len(show):
        print(f"  {len(S) - len(show)} more have under 6 hits and are not marked laser. Add `all` to list them.")
    return S


def draw(row, b=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    d, P = load(row)
    facts = json.loads((d / "facts.json").read_text())
    rings = [np.array(r) for r in facts["footprint"]]
    if not b:
        xy = np.vstack(rings)
        b = [xy[:, 0].min() - 10, xy[:, 0].max() + 8, xy[:, 1].min() - 8, xy[:, 1].max() + 8]
    q = within(P, b)
    if not len(q):
        sys.exit("No returns in that box.")
    built = parts_of(d) if (d / "parts.pkl").exists() else []
    color = {6: "#c33", 2: "#b98", 1: "#36c"}
    c = np.array([color.get(int(k), "#4a4") for k in q[:, 3]])
    fig, ax = plt.subplots(1, 3, figsize=(21, 8))
    hi = np.percentile(q[:, 2], 99.5) + 2
    order = np.argsort(q[:, 2])
    s = ax[0].scatter(-q[order, 1], q[order, 0], c=q[order, 2], s=7, cmap="turbo", vmin=-1, vmax=hi)
    fig.colorbar(s, ax=ax[0], fraction=0.03, label="z")
    for r in rings:
        ax[0].plot(-r[:, 1], r[:, 0], "k", lw=1.5)
    for (i, flip, title), a in zip(((1, -1, "from the street: y across, left at left"), (0, 1, "from the right side: x across, street at left")), ax[1:]):
        a.scatter(flip * q[:, i], q[:, 2], c=c, s=5, lw=0)
        a.set_title(title)
        for *_, V, F in built:  # the model's own roofs, floors and steps, as thin lines
            up, shape = tops(V, F)
            if shape.area < 8:
                continue
            keep = [t for t in V[up] if b[0] - 1 <= t[:, 0].mean() <= b[1] + 1 and b[2] - 1 <= t[:, 1].mean() <= b[3] + 1 and np.ptp(t[:, 2]) < 0.05 and np.ptp(t[:, i]) > 2]
            for t in keep:
                a.plot(flip * t[[t[:, i].argmin(), t[:, i].argmax()], i], [t[0, 2]] * 2, color="#111", lw=0.7)
    ax[0].set_title("from above, colored by height, street at the bottom. y at the left is +")
    lim = [(-b[3], -b[2]), (-b[3], -b[2]), (b[0], b[1])]
    for a, l in zip(ax, lim):
        a.set_aspect("equal")
        a.set_xlim(l)
        step = 2 if l[1] - l[0] < 30 else 5
        t = np.arange(np.ceil(l[0] / step) * step, l[1], step)
        a.set_xticks(t)
        a.set_xticklabels([f"{abs(v) if v == 0 else (v if a is ax[2] else -v):g}" for v in t])
        a.grid(alpha=0.35)
        a.tick_params(labelsize=7)
    ax[0].set_ylim(b[0], b[1])
    for a in ax[1:]:
        z = b[4:] or (-3, hi)
        a.set_ylim(*z)
        a.set_yticks(np.arange(np.ceil(z[0] / 2) * 2, z[1], 1 if z[1] - z[0] < 16 else 2))
    fig.suptitle(f"{row}: red building, blue no label, green vegetation, brown ground" + (", black: the model's flat surfaces" if built else ""), fontsize=10)
    plt.tight_layout()
    fig.savefig(d / "laser.png", dpi=75)
    plt.close(fig)
    print(d / "laser.png")


def main(a):
    if len(a) < 2 or a[1] not in ("box", "draw", "score"):
        sys.exit(__doc__)
    row, what, *rest = a
    if what == "score":
        return score(row, rest == ["all"])
    try:
        b = [float(v) for v in rest]
    except ValueError:
        b = None
    if what == "draw":
        if b is None or len(b) not in (0, 4, 6):
            sys.exit(__doc__)
        return draw(row, b)
    d, P = load(row)
    if b is None:
        name = " ".join(rest)
        hit = [p for p in parts_of(d) if p[0] == name]
        if not hit:
            sys.exit(f"No part of the built model is named {name!r}.")
        lo, hi = hit[0][3].min(0), hit[0][3].max(0)
        up, _ = tops(hit[0][3], hit[0][4])
        low = hit[0][3][up][:, :, 2].min() if len(up) else lo[2]
        b = [lo[0], hi[0], lo[1], hi[1], low - 3, hi[2] + 3]
        print(f"{name}: x {lo[0]:.1f} to {hi[0]:.1f}, y {lo[1]:.1f} to {hi[1]:.1f}, top z {low:.1f} to {hi[2]:.1f}")
    if len(b) not in (4, 6) or b[0] >= b[1] or b[2] >= b[3]:
        sys.exit("A box is X0 X1 Y0 Y1, or with Z0 Z1 too, the smaller number first.")
    box(P, b)


if __name__ == "__main__":
    main(sys.argv[1:])
