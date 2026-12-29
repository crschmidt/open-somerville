#!/usr/bin/env python3
"""render.py must give what the kit's own functions give, to the last bit. PY is sources/models/venv/bin/python.

    PY models/test_render.py              shapes made up here
    PY models/test_render.py ROW [...]    and the built models in these work folders, which are only read
"""
import json
import pickle
import sys
import tempfile
from pathlib import Path

import numpy as np

import kit

sys.path.insert(1, str(kit.SCRIPTS))
import check  # noqa: E402
import look  # noqa: E402
import solve  # noqa: E402

raster, top, project, camera = look.raster, check.top, solve.project, solve.camera  # before render.py replaces them
import render  # noqa: E402

COLORS = dict(wall="#8b8c7f", roof="#706f6e", ground="#7e8a70")


def same(a, b, what):
    a, b = (v if isinstance(v, tuple) else (v,) for v in (a, b))
    for x, y in zip(a, b, strict=True):
        assert x.dtype == y.dtype and np.array_equal(x, y), what


def scene(seed):
    """Boxes that touch, cross and repeat, so that surfaces tie, and slivers, on a slab larger than the picture."""
    import trimesh
    r = np.random.default_rng(seed)
    out = [("ground", "ground", "laser", trimesh.creation.box((300, 300, 1)))]
    for i in range(25):
        size = r.choice([0.05, 0.3, 2, 12, 30], 3)
        m = trimesh.creation.box(size)
        m.apply_translation(np.round(r.uniform(-15, 15, 3)) + [0, 0, 12])
        out += [(f"{i} {k}", "wall" if i % 2 else "roof", "photo", m) for k in range(1 + (i % 5 == 0))]
    return [(n, m, s, np.array(q.vertices), np.array(q.faces)) for n, m, s, q in out]


def compare(P, colors, cam, points, name):
    shots = [(None, v, (700, 500)) for v in look.views(P).values()] + ([(cam, None, tuple(cam["size"]))] if cam else [])
    for c, v, size in shots:
        same(raster(P, colors, c, v, size, depth=True), render.raster(P, colors, c, v, size, depth=True), f"{name}: a picture differs")
        same(raster(P, colors, c, v, size), render.raster(P, colors, c, v, size), f"{name}: a remembered picture differs")
    for n, _, _, V, F in P:
        same(top(V, F, points), render.top(V, F, points), f"{name}: heights over {n} differ")


def cameras():
    c = np.array([1.6, 0.1, -0.1, -60, 5, 5.5, 1200.0])
    X = np.array([[0, -12, 0], [0, 12, 0], [0, -12, 20], [0, 12, 20], [0, 0, 32], [30, 12, 20], [-6, 3, 1.0]])
    R = solve.cv2.Rodrigues(np.array([[0, -1, 0], [0, 0, -1], [1, 0, 0]], float))[0][:, 0]
    c[:3] = R
    uv, z = project(c, X, (1600, 1200))
    same(project(c, X, (1600, 1200)), render.project(c, X, (1600, 1200)), "project differs")
    same(project(c, X[0], (1600, 1200)), render.project(c, X[0], (1600, 1200)), "project differs for one point")
    marks = np.c_[uv.round(), X].tolist()
    ask = marks, [[*uv[0], *uv[2], 0, -12]], None, (1600, 1200), 0.0, (150, 180), (60,), 60
    want = camera(*ask)
    with tempfile.TemporaryDirectory() as d:
        solve.project = render.project
        render.remember_camera(Path(d))
        for when in ("first", "remembered"):
            if when == "remembered":
                render.remember_camera(Path(d))  # as a new run reads it
            got = solve.camera(*ask)
            same(want[:2], got[:2], f"the camera differs, {when}")
            assert want[2] == got[2], f"the camera's cost differs, {when}"
        assert len(json.loads((Path(d) / "cameras.json").read_text())) == 1
        moved = [[marks[0][0] + 9, *marks[0][1:]], *marks[1:]]
        assert not np.array_equal(solve.camera(moved, *ask[1:])[0], want[0]), "a moved mark got the old camera"


def main(rows):
    for seed in range(3):
        compare(scene(seed), COLORS, None, np.random.default_rng(seed).uniform(-20, 20, (500, 2)), f"scene {seed}")
    cameras()
    for row in rows:
        d = kit.WORK / row
        K, P = pickle.loads((d / "parts.pkl").read_bytes()), np.load(d / "points.npy")
        cam = next(iter(json.loads((d / "solved.json").read_text())["cameras"].values()), None)
        compare(K["parts"], K["colors"], cam, P[P[:, 3] == 6][:3000, :2], row)
    print(f"render.py gives what the kit gives: 3 made-up scenes, a camera and {len(rows)} houses")


if __name__ == "__main__":
    main(sys.argv[1:])
