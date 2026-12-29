"""The kit's slow functions, made fast. model.py, photo.py and laser.py use this. Nothing here changes a result.

The kit draws one triangle at a time in Python, solves the camera from the start on every run, and starts a new Python for
each step. install() replaces these functions inside the kit's modules. The kit's files stay as they are:

    look.raster      many small triangles at once, and a view that several steps ask for is drawn once
    check.top        all triangles at once
    solve.project    the same arithmetic with less wrapping
    solve.camera     remembered in the work folder, for as long as the marks and what they stand for do not change

Every number is worked out with the same operations in the same order, so the pictures and scores are the same to the last
bit. PY models/test_render.py compares them with the kit's own.
"""
import hashlib
import json
import sys
from collections import OrderedDict
from importlib.metadata import version

import cv2
import numpy as np

import kit

sys.path.insert(1, str(kit.SCRIPTS))
PAPER = (244, 240, 236)
BATCH = 200_000  # pixels worked on at once, which bounds the memory
KEEP = 4  # views remembered. The photo's own is the one that is asked for again
_views = OrderedDict()


def _frame(cam, view):
    if cam:
        c = np.array(cam["cam"])
        return cv2.Rodrigues(c[:3])[0], c[3:6], c[6]
    o = np.array(view[0], float)
    z = np.array(view[1], float) - o
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z]), o, view[2]


def _triangles(P, cam, view, size):
    """Every triangle that faces the camera and touches the picture, in the kit's order: its part, normal, corners in pixels,
    corner distances and pixel box."""
    W, H = size
    R, o, f = _frame(cam, view)
    out = []
    for k, (_, _, _, V, F) in enumerate(P):
        if not len(F):
            continue
        q = (V - o) @ R.T
        d = q[:, 2]
        safe = np.where(d > 0.5, d, 1e9)
        uv = np.c_[W / 2 + f * q[:, 0] / safe, H / 2 + f * q[:, 1] / safe]
        N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        N = N / (np.linalg.norm(N, axis=1)[:, None] + 1e-12)
        keep = (np.einsum("ij,ij->i", N, V[F[:, 0]] - o) < 0) & (d[F].min(1) > 0.5)
        t = F[keep]
        out.append((np.full(len(t), k), N[keep], uv[t], d[t]))
    part, N, uv, d = (np.concatenate(v) for v in zip(*out))
    lo = np.maximum(np.floor(uv.min(1)), 0).astype(int)
    hi = np.minimum(np.ceil(uv.max(1)), [W - 1, H - 1]).astype(int)
    a, b, c = uv[:, 0], uv[:, 1], uv[:, 2]
    D = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    ok = (lo <= hi).all(1) & ~(abs(D) < 1e-9)
    return part[ok], N[ok], uv[ok], d[ok], lo[ok], hi[ok], D[ok]


def _spans(uv, D, lo, hi):
    """The pixels to test, row by row: triangle, y, first x and last x. A pixel wider than the triangle on each side, so that
    the kit's own test, made later on each pixel, still decides."""
    tall = hi[:, 1] - lo[:, 1] + 1
    i = np.repeat(np.arange(len(D)), tall)
    y = lo[i, 1] + np.arange(len(i)) - np.repeat(np.cumsum(tall) - tall, tall)
    (ax, ay), (bx, by), (cx, cy) = (uv[:, k].T for k in range(3))
    Y, first, last = y + 0.5 - ay[i], lo[i, 0].astype(float), hi[i, 0].astype(float)
    # s, u and w are each (X * slope + rise * Y) / D + level, and each must be at least -1e-6
    for slope, rise, level in ((cy - ay, ax - cx, 0), (ay - by, bx - ax, 0), (by - cy, cx - bx, 1)):
        tilt = slope / D
        flat = abs(tilt) < 1e-12
        tilt = np.where(flat, 1, tilt)[i]
        edge = (-1e-6 - level - (rise / D)[i] * Y) / tilt + ax[i] - 0.5
        first = np.where(~flat[i] & (tilt > 0), np.maximum(first, np.floor(edge) - 1), first)
        last = np.where(~flat[i] & (tilt < 0), np.minimum(last, np.ceil(edge) + 1), last)
    some = first <= last
    return i[some], y[some], first[some].astype(int), last[some].astype(int)


def _draw(P, cam, view, size):
    """For each pixel its distance and the number of the triangle it shows, or -1; with each triangle's part and normal.
    The kit draws in order and a later triangle must be strictly nearer, so between equals the lower number wins."""
    W, H = size
    part, N, uv, d, lo, hi, D = _triangles(P, cam, view, size)
    Z = np.full(H * W, np.inf)
    owner = np.full(H * W, len(D))
    ax, ay, bx, by, cx, cy = uv.reshape(-1, 6).T
    e1, e2, e3, e4 = cy - ay, cx - ax, bx - ax, by - ay
    tri, row, first, last = _spans(uv, D, lo, hi)
    ends = np.cumsum(last - first + 1)
    start = 0
    while start < len(tri):
        stop = max(start + 1, np.searchsorted(ends, (ends[start - 1] if start else 0) + BATCH, side="right"))
        g, n = slice(start, stop), (last - first + 1)[start:stop]
        start = stop
        wide = lambda v: np.repeat(v, n)  # noqa: B023, E731
        i = tri[g]
        x = np.arange(n.sum()) + wide(first[g] - (np.cumsum(n) - n))
        X, Y, Di = x + 0.5 - wide(ax[i]), row[g] + 0.5 - ay[i], wide(D[i])
        s = (X * wide(e1[i]) - wide(e2[i] * Y)) / Di
        u = (wide(e3[i] * Y) - X * wide(e4[i])) / Di
        w = 1 - s - u
        iz = w / wide(d[i, 0]) + s / wide(d[i, 1]) + u / wide(d[i, 2])
        m = np.flatnonzero((s >= -1e-6) & (u >= -1e-6) & (w >= -1e-6) & (iz > 0))
        z, p, i = 1 / iz[m], (wide(row[g] * W) + x)[m], wide(i)[m]
        old = Z[p]
        m = z <= old
        z, p, i, old = z[m], p[m], i[m], old[m]
        np.minimum.at(Z, p, z)
        win = np.flatnonzero((z == Z[p]) & ((z < old) | (i < owner[p])))[::-1]  # backward, so the lowest number is written last
        owner[p[win]] = i[win]
    owner[owner == len(D)] = -1
    return Z.reshape(H, W), owner.reshape(H, W), part, N


def _key(P, colors, cam, view, size, light):
    h = hashlib.blake2b(repr((colors, cam and [float(v) for v in cam["cam"]], view, tuple(size), tuple(light))).encode())
    for name, material, _, V, F in P:
        h.update(repr((name, material, V.shape, F.shape, V.dtype, F.dtype)).encode())
        h.update(np.ascontiguousarray(V))
        h.update(np.ascontiguousarray(F))
    return h.digest()


def raster(P, colors, cam=None, view=None, size=(1600, 1200), light=(-0.5, 0.45, 0.8), depth=False):
    """look.raster, with the same arguments and the same answer."""
    key = _key(P, colors, cam, view, size, light)
    if key in _views:
        _views.move_to_end(key)
    else:
        Z, owner, part, N = _draw(P, cam, view, size)
        l = np.array(light)
        l = l / np.linalg.norm(l)
        paint = np.empty((len(part) + 1, 3), np.uint8)
        paint[-1] = PAPER  # where owner is -1
        base = [np.array([int(colors[m][j:j + 2], 16) for j in (5, 3, 1)], float) for _, m, *_ in P]
        for i in np.flatnonzero(np.bincount(owner.ravel() + 1, minlength=len(part) + 1)[1:]):
            paint[i] = np.clip(base[part[i]] * (0.55 + 0.55 * max(0, N[i] @ l)), 0, 255).astype(np.uint8)
        im = paint[owner]
        dz = np.where(np.isfinite(Z), Z, 400)
        e = abs(cv2.Laplacian(1 / dz, cv2.CV_64F, ksize=1)) * dz > 0.015
        im[e] = (im[e] * 0.55).astype(np.uint8)
        _views[key] = im, Z, owner, part, N
        while len(_views) > KEEP:
            _views.popitem(last=False)
    im, Z, owner, part, N = _views[key]
    if not depth:
        return im.copy()
    return im.copy(), Z.copy(), np.r_[part, -1][owner], np.vstack([N, np.zeros((1, 3))])[owner]


def top(V, F, xy):
    """check.top: the highest of these triangles over each point, or -inf."""
    z = np.full(len(xy), -np.inf)
    T = np.asarray(V)[F]
    if not len(T) or not len(xy):
        return z
    lo, hi = T[:, :, :2].min(1), T[:, :, :2].max(1)
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    D = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    use = np.flatnonzero(~(abs(D) < 1e-6) & (hi >= xy.min(0)).all(1) & (lo <= xy.max(0)).all(1))
    each = max(1, 2_000_000 // len(xy))
    for k in range(0, len(use), each):
        g = use[k:k + each]
        i, j = np.nonzero((xy[:, 0] >= lo[g, 0, None]) & (xy[:, 0] <= hi[g, 0, None]) & (xy[:, 1] >= lo[g, 1, None]) & (xy[:, 1] <= hi[g, 1, None]))
        i = g[i]
        x, y = xy[j, 0], xy[j, 1]
        A, B, C, Di = a[i], b[i], c[i], D[i]
        s = ((x - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (y - A[:, 1])) / Di
        u = ((B[:, 0] - A[:, 0]) * (y - A[:, 1]) - (x - A[:, 0]) * (B[:, 1] - A[:, 1])) / Di
        m = (s >= 0) & (u >= 0) & (s + u <= 1)
        A, B, C, s, u = A[m], B[m], C[m], s[m], u[m]
        np.maximum.at(z, j[m], A[:, 2] + s * (B[:, 2] - A[:, 2]) + u * (C[:, 2] - A[:, 2]))
    return z


def project(cam, X, size):
    """solve.project."""
    p, f = np.array(cam[:6]), cam[6]
    X = np.asarray(X, float)
    q = ((X if X.ndim > 1 else X[None]) - p[3:]) @ cv2.Rodrigues(p[:3])[0].T
    z = q[:, 2]
    out = np.empty((len(q), 2))
    out[:, 0] = size[0] / 2 + f * q[:, 0] / z
    out[:, 1] = size[1] / 2 + f * q[:, 1] / z
    return out, z


class Here:
    """In place of the kit's pool of processes: starting them takes longer than drawing."""
    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def submit(self, f, *a, **k):
        from concurrent.futures import Future
        out = Future()
        out.set_result(f(*a, **k))
        return out


def install():
    """Put these in the kit's modules. Call it before any of them runs. Safe to call again."""
    import look
    if look.raster is raster:
        return
    import check
    import drape
    import gate
    import paint
    import panes
    import solve
    for m in (look, drape, gate, paint, panes):
        m.raster = raster
    look.ProcessPoolExecutor = Here
    check.top = top
    solve.project = panes.project = project


def remember_camera(d):
    """Keep solve.camera's answers in d/cameras.json, by everything they depend on. A changed mark, corner, kit or library asks again."""
    import solve
    plain = getattr(solve.camera, "plain", solve.camera)
    f = d / "cameras.json"
    code = [kit.PIN["tree"], sys.version, *(version(n) for n in ("numpy", "scipy", "opencv-python-headless"))]
    try:
        have = json.loads(f.read_text())
    except (OSError, ValueError):
        have = {}

    def camera(marks, edges, focal, size, ground, turns=range(0, 360, 30), far=(50, 110), effort=200):
        ask = [code, np.array(marks, float).tolist(), np.array(edges, float).tolist(), focal and float(focal), [float(v) for v in size], float(ground), list(map(float, turns)), list(map(float, far)), effort]
        key = hashlib.sha256(json.dumps(ask).encode()).hexdigest()
        if key not in have:
            cam, err, cost = plain(marks, edges, focal, size, ground, turns, far, effort)
            have[key] = [cam.tolist(), err.tolist(), cost]
            for old in list(have)[:-300]:  # trying other names for the corners can ask 130 times
                del have[old]
            part = f.with_suffix(".part")
            part.write_text(json.dumps(have))
            part.replace(f)
        cam, err, cost = have[key]
        return np.array(cam), np.array(err), cost
    camera.plain = plain
    solve.camera = camera
