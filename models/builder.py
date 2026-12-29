#!/usr/bin/env python3
"""The kit's build.py, unedited, with two things added. PY is sources/models/venv/bin/python.

    PY models/builder.py WORK_FOLDER      model.glb and parts.pkl, as model.py finish runs it

Colors for some parts only. A key "MATERIAL on NAME" in "colors" paints that material on that part alone:

    "colors": {"door": "#7a2b22", "door on front A door 2": "#1d1e20", "frame on front A window*": "#ffffff",
               "trim on porch rail*": "#b89c7c", "lattice on back lattice": "#5b4636"}

NAME is a part's name, and * works. A later key wins. It is for door, frame, trim, shutter, deck, lattice and the like.
Walls, roofs and glass keep their own ways, because the Walk draws those by the name of their material.

Doors on angled walls. "turn" on a door does what it does on a window. model.py apply writes it: see "on" in the
model-house skill.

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


def install(build):
    """Make the kit's builder use this class. Safe to call again."""
    if hasattr(build.Building, "tinted"):
        return build

    class Building(build.Building):
        tinted = True

        def door(s, p):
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
