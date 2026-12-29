#!/usr/bin/env python3
"""The kit's build.py, unedited, with a few things added. PY is sources/models/venv/bin/python.

    PY models/builder.py WORK_FOLDER      model.glb and parts.pkl, as model.py finish runs it

Colors for some parts only. A key "MATERIAL on NAME" in "colors" paints that material on that part alone:

    "colors": {"door": "#7a2b22", "door on front A door 2": "#1d1e20", "frame on front A window*": "#ffffff",
               "trim on porch rail*": "#b89c7c", "lattice on back lattice": "#5b4636"}

NAME is a part's name, and * works. A later key wins. It is for door, frame, trim, shutter, deck, lattice and the like.
Walls, roofs and glass keep their own ways, because the Walk draws those by the name of their material.

Doors on angled walls. "turn" on a door does what it does on a window. model.py apply writes it: see "on" in the
model-house skill.

Openings too small for their trim. A window too narrow or low for a casing is built without one, and "glass_from" on a
door is held low enough to leave some glass. Each says so. The kit alone stops with an error about an empty shape.

Fences and yard walls. A part of type "fence" follows a line on the ground:

    {"type": "fence", "name": "front fence", "from": "photo", "style": "picket", "line": [[-37, 20], [-37, 4]], "h": 3}

"style" is picket, iron, chain, board or wall. "h" is feet above the ground, which it follows. "z": [from, to] makes it
level instead, as for iron on top of a wall, and "from" may be "ground". Either can also be a list with one height for each
point of the line, for a slope measured in the photo. Optional: "material", "post" (feet between posts, 0 for none),
"gap" (feet from the middle of one picket or bar to the next), "wide" (a picket's width, 0.29), "thick", and for a wall
"cap" {"h", "out", "material"}.
Leave the way in open: end one fence there and start another. A pier is a block with "z": ["ground", top].

When the model is not watertight, or a piece is loose, this says which parts meet there.
rebuild.py uses the same class, so a saved record builds the same way.
"""
import fnmatch
import sys
from pathlib import Path

import numpy as np

import kit

FIXED = ("glass", "ground", "brick", "wood", "wall", "roof", "slate")


def tints(colors):
    """The "MATERIAL on NAME" keys, as (key, material, name)."""
    out = [(k, *k.split(" on ", 1)) for k in colors if " on " in k]
    for key, mat, _ in out:
        if mat in FIXED:
            raise SystemExit(f'colors: "{key}" is not possible for {mat}. For a wall use "paint", for a roof or trim block give the part its own "material"')
    return out


def fitted_window(p, b):
    """The window p, without its casing if the box b leaves no glass inside one."""
    panes = p.get("panes", 1)
    share = np.array(panes if np.ndim(panes) else [1.0] * panes, float)
    share = share.min() / share.sum()
    posts = p.get("post", 0.35) * (np.size(panes) - 1 if np.ndim(panes) else panes - 1)
    room = lambda c: min((b[1] - b[0] - 2 * c - posts) * share, b[3] - b[2] - (0.66 if c else 0))  # noqa: E731
    least = 0.33  # two frame edges of 0.16 ft
    if p.get("trim", "casing") == "casing" and room(0.36) < least:
        print(f'{p["name"]}: {b[1] - b[0]:.1f} by {b[3] - b[2]:.1f} ft is too small for a casing, so it has none')
        p = {**p, "trim": "none"}
    if p.get("trim", "casing") != "casing" and room(0) < least:
        raise SystemExit(f'{p["name"]}: {b[1] - b[0]:.1f} by {b[3] - b[2]:.1f} ft is too small for a window. Correct its box, or draw it as a thin block')
    return p


def fitted_door(p, b):
    """The door p, with its glass starting low enough to be there at all."""
    wide, high = b[1] - b[0], b[3] - b[2]
    if wide <= 1.05 or high <= 1.2:
        raise SystemExit(f'{p["name"]}: {wide:.1f} by {high:.1f} ft is too small for a door. Correct its box, or draw it as a thin block')
    most = 1 - 0.6 / high
    if p.get("glass_from", 0.55) > most:
        print(f'{p["name"]}: "glass_from" {p["glass_from"]} leaves no glass, so it is {most:.2f}. For a door with none, paint a thin block')
        p = {**p, "glass_from": most}
    return p


STYLES = dict(picket=("trim", 8, 0.5), iron=("metal", 6, 0.42), chain=("metal", 8, 0.6), board=("deck", 0, 0), wall=("concrete", 0, 0))


def fence(s, p, hull, total):
    """One "fence" part, stretch by stretch, as a solid whose top follows the ground or is level."""
    style, line = p.get("style"), np.array(p.get("line", []), float)
    if style not in STYLES:
        raise SystemExit(f'{p["name"]}: "style" must be one of {", ".join(STYLES)}')
    if line.ndim != 2 or line.shape[1] != 2 or len(line) < 2 or (np.hypot(*np.diff(line, axis=0).T) < 0.5).any():
        raise SystemExit(f'{p["name"]}: "line" must be two or more [x, y] points, at least 0.5 ft apart')
    if ("h" in p) == ("z" in p):
        raise SystemExit(f'{p["name"]}: give "h", feet above the ground, or "z", [from, to]')
    mat, apart, gap = STYLES[style]
    mat, apart, gap = p.get("material", mat), p.get("post", apart), p.get("gap", gap)
    cap = p.get("cap")
    if cap and style != "wall":
        raise SystemExit(f'{p["name"]}: only a wall has a "cap"')
    for v in p.get("z", []):
        if isinstance(v, list) and len(v) != len(line):
            raise SystemExit(f'{p["name"]}: a list in "z" needs one height for each of the {len(line)} points of the line')
    wide = p.get("wide", 0.29)
    if style == "picket" and gap < wide + 0.08:
        raise SystemExit(f'{p["name"]}: "gap" {gap} is from middle to middle, so pickets {wide} ft wide would touch. Pickets 3.5 in wide with 2.5 in between are "gap": 0.5')
    on = "z" in p and p["z"][0] != "ground"  # it stands on something
    out, caps = [], []
    for n, (A, B) in enumerate(zip(line[:-1], line[1:])):
        L = np.hypot(*(B - A))
        u = (B - A) / L
        side = np.array([-u[1], u[0]])
        bays = max(1, round(L / (apart or 6)))
        at = np.linspace(0, L, bays + 1)
        earth = np.array([s.ground(*(A + u * d)) for d in at])
        given = lambda v, d: v[n] + (v[n + 1] - v[n]) * d / L if isinstance(v, list) else v  # noqa: B023, E731
        low = lambda d: given(p["z"][0], d) if on else float(np.interp(d, at, earth))  # noqa: E731
        high = lambda d: given(p["z"][1], d) if "z" in p else low(d) + p["h"]  # noqa: E731

        def solid(pts, t0, t1):  # an outline of (along, z), from t0 to t1 across the line
            return hull([np.r_[A + u * d + side * t, z] for d, z in pts for t in (t0, t1)])

        def bar(d0, d1, z, tall, t0, t1):  # between two places along, its bottom at the height z(d)
            return solid([(d0, z(d0)), (d1, z(d1)), (d1, z(d1) + tall), (d0, z(d0) + tall)], t0, t1)

        def stick(d, wide, t, z0, z1, point=0):
            e = [(d - wide / 2, z0), (d + wide / 2, z0), (d + wide / 2, z1 - point), (d - wide / 2, z1 - point)]
            return solid([*e, (d, z1)] if point else e, -t, t)

        foot = (lambda d: low(d) - 0.05) if on else (lambda d: max(low(d) - 1.2, s.floor + 0.5))  # noqa: E731
        spans = list(zip(at[:-1], at[1:]))
        if style in ("wall", "board"):
            t = p.get("thick", 0.8 if style == "wall" else 0.12) / 2
            ends = [(a - (t if n and not i else 0), b + (t if n < len(line) - 2 and i == bays - 1 else 0)) for i, (a, b) in enumerate(spans)]
            rise = cap["h"] if cap else 0
            for a, b in ends:
                out.append(solid([(a, foot(a)), (b, foot(b)), (b, high(b) - rise), (a, high(a) - rise)], -t, t))
                if cap:
                    e = cap.get("out", 0.1)
                    caps.append(bar(a, b, lambda d: high(d) - rise - 0.02, rise + 0.02, -t - e, t + e))
            if style == "wall":
                continue
        thin = dict(picket=(0.17, 0.17), iron=(0.07, 0.07), chain=(0.08, 0.08), board=(0.17, 0.17))[style]
        if apart or style == "board":
            top = 0.25 if style in ("picket", "board") else 0.12
            out += [stick(d, 2 * thin[0], thin[1], foot(d), high(d) + top) for d in at[1 if n else 0:]]
        if style == "board":
            continue
        for a, b in spans:
            tall = min(high(a) - low(a), high(b) - low(b))
            if style == "picket":
                out += [bar(a, b, lambda d, k=k: low(d) + tall * k, 0.28, -0.13, 0.0) for k in (0.2, 0.72)]
                m = max(1, round((b - a) / gap))
                out += [stick(a + (b - a) * (i + 0.5) / m, wide, 0.045, low(a + (b - a) * (i + 0.5) / m) + 0.2, high(a + (b - a) * (i + 0.5) / m), 0.18) for i in range(m)]
            elif style == "iron":
                out += [bar(a, b, z, 0.09, -0.055, 0.055) for z in (lambda d: high(d) - 0.35, lambda d: low(d) + 0.25)]
                m = max(1, round((b - a) / gap))
                out += [stick(a + (b - a) * i / m, 0.06, 0.03, low(a + (b - a) * i / m) + 0.1, high(a + (b - a) * i / m)) for i in range(1, m)]
            else:  # chain link: a coarse mesh between two pipes, each way in its own plane
                out.append(bar(a, b, lambda d: high(d) - 0.12, 0.12, -0.06, 0.06))
                out.append(bar(a, b, lambda d: low(d) + 0.12, 0.06, -0.06, 0.06))
                full, w = tall - 0.2, 0.05
                for k, (t0, t1) in ((1, (-0.05, -0.01)), (-1, (0.01, 0.05))):
                    for c in np.arange(a - full if k > 0 else a, b if k > 0 else b + full, gap):
                        d0, d1 = sorted((np.clip(c, a, b), np.clip(c + k * full, a, b)))
                        if d1 - d0 > 0.15:
                            z = lambda d: low(d) + 0.15 + (d - c) * k  # noqa: B023, E731
                            out.append(solid([(d0, z(d0)), (d1, z(d1)), (d1, z(d1) + w), (d0, z(d0) + w)], t0, t1))
    s.add(p["name"], mat, p["from"], total(out))
    if caps:
        s.add(p["name"] + " cap", cap.get("material", mat), p["from"], total(caps))


def install(build):
    """Make the kit's builder use this class. Safe to call again."""
    if hasattr(build.Building, "tinted"):
        return build
    plain_extent = build.extent

    def extent(p):
        if p["type"] != "fence" or not p.get("line"):
            return plain_extent(p)
        x, y = np.array(p["line"], float).T
        return [[x.min(), x.max(), y.min(), y.max()]]
    build.extent = extent

    class Building(build.Building):
        tinted = True

        def window(s, p, box_=None, tag=""):
            super().window(fitted_window(p, box_ or p.get("box") or s.boxes[p["name"]]), box_, tag)

        def fence(s, p):
            fence(s, p, build.hull, build.total)

        def door(s, p):
            p = fitted_door(p, p.get("box") or s.boxes[p["name"]])
            if "turn" not in p:
                return super().door(p)
            x, y, deg = p["turn"]
            plain = s.on
            s.on = lambda *a: plain(*a).rotate([0, 0, deg]).translate([x, y, 0])
            try:
                super().door(p)
            finally:
                del s.on

        def make(s):
            keys = tints(s.spec.get("colors", {}))
            super().make()
            names = sorted((p["name"] for p in s.spec["parts"]), key=len, reverse=True)
            used = set()
            for q in s.out if keys else ():
                part = next((n for n in names if q[0] == n or q[0].startswith(n + " ")), q[0])
                hit = [k for k, mat, name in keys if mat == q[1] and (fnmatch.fnmatchcase(part, name) or fnmatch.fnmatchcase(q[0], name))]
                if hit:
                    q[1] = hit[-1]
                    used.update(hit)
            for k, *_ in keys:
                if k not in used:
                    print(f'colors: "{k}" matches nothing, so it does nothing')
            build.last = s
            return s.out

    build.Building = Building
    return build


def near(points, tri, far=0.01):
    """Which points lie on these triangles."""
    import trimesh
    lo, hi = tri.min(1) - far, tri.max(1) + far
    out = np.zeros(len(points), bool)
    for i, p in enumerate(points):
        t = tri[((p >= lo) & (p <= hi)).all(1)]
        if len(t):
            c = trimesh.triangles.closest_point(t, np.repeat(p[None], len(t), 0))
            out[i] = np.linalg.norm(c - p, axis=1).min() < far
    return out


def places(points, reach=1.5):
    """Points gathered into spots, the largest first."""
    left, out = list(range(len(points))), []
    while left:
        spot, grow = [], [left.pop(0)]
        while grow:
            i = grow.pop()
            spot.append(i)
            close = [j for j in left if np.linalg.norm(points[j] - points[i]) < reach]
            grow += close
            left = [j for j in left if j not in close]
        out.append(spot)
    return sorted(out, key=len, reverse=True)


def faults(build, whole, most=5):
    """Lines that name the parts where the model is not closed, and the pieces that touch nothing."""
    out = []
    solid = [(n, m) for n, _, _, m in build.last.out]
    if not whole.is_watertight:
        count = np.bincount(whole.edges_unique_inverse)
        middle = whole.vertices[whole.edges_unique[count != 2]].mean(1)
        shown = np.linspace(0, len(middle) - 1, min(len(middle), 400)).astype(int)
        middle = middle[shown]
        spots, seen = places(middle), {}
        tri = {n: build.as_mesh(m).triangles for n, m in solid}
        for spot in spots:
            some = middle[spot[:12]]
            here = tuple(n for n, t in tri.items() if near(some, t).any())
            seen.setdefault(here, []).append(some.mean(0))
        out.append(f"Not watertight at {len(spots)} place{'s' * (len(spots) > 1)}. Parts that only share an edge there:")
        for here, at in list(seen.items())[:most]:
            x, y, z = at[0]
            more = f", and {len(at) - 1} more like it" if len(at) > 1 else ""
            out.append(f"  {' + '.join(here) or 'unknown'}{' (its own bars)' if len(here) == 1 else ''}   near x {x:.1f}, y {y:.1f}, z {z:.1f}{more}")
        if len(seen) > most:
            out.append(f"  and {len(seen) - most} other pairs")
        out.append("  Move or thicken one of each pair by 0.03 ft, so that they overlap or stand apart. For a lattice alone, change its height by 0.05 ft: its length does not help.")
    bodies = sorted(build.total([m for _, m in solid]).decompose(), key=lambda m: -m.volume())
    for b in [b for b in bodies[1:] if b.volume() > 0.01][:most]:  # smaller ones are crumbs of arithmetic
        q = np.array(b.bounding_box())
        here = [n for n, m in solid if (np.array(m.bounding_box())[:3] > q[:3] - .02).all() and (np.array(m.bounding_box())[3:] < q[3:] + .02).all()]
        out.append(f"Touches nothing: {', '.join(here[:4]) or 'a piece of a part'}, near x {(q[0] + q[3]) / 2:.1f}, y {(q[1] + q[4]) / 2:.1f}, z {q[2]:.1f} to {q[5]:.1f}")
    return out


def main(d):
    sys.path.insert(1, str(kit.SCRIPTS))
    import build
    install(build)
    whole = build.main(Path(d))
    print(*faults(build, whole), sep="\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
