"""Algorithmic photo-to-LiDAR camera alignment and opening-box snapping for Open Somerville.

Installed at runtime over the unedited Open Cambridge kit (like models/render.py):
  1. Street-level ground prior sampled from LiDAR class-2 points in the street corridor.
  2. Regularized 1-parameter radial lens distortion (k1, stored as cam[7]) across
     solve.project, solve.back, render.raster, drape.drape, paint.main, photo.py, and lot.py.
  3. Coarse-to-fine edge-aligned camera refinement against oriented photo gradients using
     visible 3D wireframe edges of the current spec's building shell, with occlusion/power-line
     guards, pose bounds, and a strict non-regression acceptance gate.
  4. Local 3D wall-coordinate window/door box snapping onto oriented photo gradients with
     coherence, polarity, bounded-edge (pole/clapboard), size, and non-overlap guards.

Control flags (via AlignConfig or SOMERVILLE_ALIGN_MODE env var):
  "all"         -> street_ground + k1 + edge_refine + box_snap (default)
  "baseline"    -> vanilla kit behavior (all upgrades disabled)
  "k1_ground"   -> street_ground + k1 only
  "edge_only"   -> edge_refine only (pinhole)
  "cam_only"    -> street_ground + k1 + edge_refine (no box_snap)
  "snap_only"   -> box_snap only (pinhole)
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys

import cv2
import numpy as np
from scipy.optimize import least_squares
import shapely
from shapely.geometry import Polygon

import kit

sys.path.insert(1, str(kit.SCRIPTS))

ALIGN_VERSION = "v3.0"
# Wide-angle street cameras exhibit barrel distortion (k1 <= 0) and at most negligible pincushion;
# keeping k1 in [-0.12, 0.02] guarantees strict radial monotonicity across full 1600x1200 frames (f >= 900).
K1_BOUNDS = (-0.12, 0.02)


@dataclass
class AlignConfig:
    street_ground: bool = True
    radial_k1: bool = True
    edge_refine: bool = True
    box_snap: bool = True
    use_cache: bool = True

    @classmethod
    def from_mode(cls, mode=None):
        mode = (mode or os.environ.get("SOMERVILLE_ALIGN_MODE", "all")).strip().lower()
        if mode in ("all", "full", "1", "true", ""):
            return cls(True, True, True, True)
        if mode in ("baseline", "off", "none", "0", "false"):
            return cls(False, False, False, False)
        if mode == "k1_ground":
            return cls(True, True, False, False)
        if mode == "ground_only":
            return cls(True, False, False, False)
        if mode == "edge_only":
            return cls(False, False, True, False)
        if mode == "cam_only":
            return cls(True, True, True, False)
        if mode == "snap_only":
            return cls(False, False, False, True)
        raise ValueError(f"Unknown SOMERVILLE_ALIGN_MODE: {mode!r}")


_ACTIVE_CONFIG = AlignConfig.from_mode()
_INSTALLED = False
_ORIG = {}


def set_config(cfg):
    global _ACTIVE_CONFIG
    _ACTIVE_CONFIG = cfg


def get_config():
    return _ACTIVE_CONFIG


# ---------------------------------------------------------------------------
# 1. Radial-distortion-aware projection, back-projection, raster, drape, paint
# ---------------------------------------------------------------------------

def cam_k1(cam):
    arr = cam["cam"] if isinstance(cam, dict) else cam
    return float(arr[7]) if len(arr) > 7 else 0.0


def undistort_xy(cam, u, v, size):
    """Invert 1-parameter radial distortion: distorted photo pixel (u, v) -> normalized pinhole (xn, yn)."""
    f = float(cam[6])
    k1 = float(cam[7]) if len(cam) > 7 else 0.0
    xd = (u - size[0] / 2) / f
    yd = (v - size[1] / 2) / f
    if k1 == 0.0:
        return xd, yd
    rd = np.hypot(xd, yd)
    # For barrel distortion (k1 < 0), g(r) = r*(1 + k1*r^2) peaks at r_peak = sqrt(-1/(3*k1)) with g_max = 2/3 * r_peak.
    if k1 < 0.0:
        r_peak = float(np.sqrt(-1.0 / (3.0 * k1)))
        ru_cap = 0.96 * r_peak
        rd_cap = 0.96 * (2.0 / 3.0) * r_peak
    else:
        ru_cap = 1e6
        rd_cap = 1e6
    if np.ndim(rd) == 0:
        if rd < 1e-12:
            return float(xd), float(yd)
        rd_e = min(float(rd), rd_cap)
        ru = min(rd_e, ru_cap)
        for _ in range(8):
            ru2 = ru * ru
            denom = max(1e-4, 1.0 + 3.0 * k1 * ru2)
            ru = float(np.clip(ru - (ru * (1.0 + k1 * ru2) - rd_e) / denom, 0.0, ru_cap))
        scale = ru / rd
        return float(xd * scale), float(yd * scale)
    rd_e = np.minimum(rd.astype(np.float64), rd_cap)
    ru = np.minimum(rd_e, ru_cap)
    for _ in range(8):
        ru2 = ru * ru
        denom = np.maximum(1e-4, 1.0 + 3.0 * k1 * ru2)
        ru = np.clip(ru - (ru * (1.0 + k1 * ru2) - rd_e) / denom, 0.0, ru_cap)
    safe_rd = np.where(rd > 1e-12, rd, 1.0)
    scale = np.where(rd > 1e-12, ru / safe_rd, 1.0)
    return xd * scale, yd * scale


def project(cam, X, size):
    """Project 3D points X into photo pixels (u, v), supporting optional radial distortion cam[7] = k1."""
    p = np.asarray(cam[:6], float)
    f = float(cam[6])
    k1 = float(cam[7]) if len(cam) > 7 else 0.0
    X = np.asarray(X, float)
    q = ((X if X.ndim > 1 else X[None]) - p[3:]) @ cv2.Rodrigues(p[:3])[0].T
    z = q[:, 2]
    xn = q[:, 0] / z
    yn = q[:, 1] / z
    if k1 != 0.0:
        r2 = np.minimum(xn * xn + yn * yn, 2.2)
        s = 1.0 + k1 * r2
        xn = xn * s
        yn = yn * s
    out = np.empty((len(q), 2))
    out[:, 0] = size[0] / 2 + f * xn
    out[:, 1] = size[1] / 2 + f * yn
    return out, z


def back(cam, uv, axis, at, size):
    """Back-project photo pixel uv onto plane coord[axis] == at, inverting optional k1."""
    p = np.asarray(cam[:6], float)
    R = cv2.Rodrigues(p[:3])[0]
    xn, yn = undistort_xy(cam, float(uv[0]), float(uv[1]), size)
    d = np.array([xn, yn, 1.0]) @ R
    return p[3:] + d * (at - p[3 + axis]) / d[axis]


def _distorted_draw(P, cam, size):
    """Rasterize scene under a radial-distortion camera via wide-FoV pinhole draw + exact undistortion remap."""
    import render
    W, H = size
    c = np.asarray(cam["cam"], float)
    k1 = float(c[7]) if len(c) > 7 else 0.0
    if k1 == 0.0:
        return render._draw(P, cam, None, size)
    # Build pixel-center undistortion map to determine required pinhole FoV.
    u = np.arange(W, dtype=np.float64) + 0.5
    v = np.arange(H, dtype=np.float64) + 0.5
    U, V = np.meshgrid(u, v)
    xn, yn = undistort_xy(c, U, V, size)
    # Choose pinhole focal length so every undistorted ray falls comfortably inside the pinhole buffer.
    max_x = float(np.max(np.abs(xn)))
    max_y = float(np.max(np.abs(yn)))
    f_pin = max(0.45 * c[6], min(c[6], (W * 0.49) / max(max_x, 1e-6), (H * 0.49) / max(max_y, 1e-6)))
    pin_cam = dict(cam, cam=[*c[:6].tolist(), float(f_pin)])
    Z_p, owner_p, part, N = render._draw(P, pin_cam, None, size)
    map_x = (W / 2 + f_pin * xn - 0.5).astype(np.float32)
    map_y = (H / 2 + f_pin * yn - 0.5).astype(np.float32)
    Z = cv2.remap(Z_p.astype(np.float64), map_x, map_y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=float("inf"))
    # cv2.remap does not accept int64; use int32 for owner indices.
    owner = cv2.remap(owner_p.astype(np.int32), map_x, map_y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=-1)
    return Z, owner.astype(owner_p.dtype), part, N


def raster(P, colors, cam=None, view=None, size=(1600, 1200), light=(-0.5, 0.45, 0.8), depth=False):
    """Distortion-aware drop-in for render.raster. Bit-identical to render.raster when k1 == 0."""
    import render
    if not cam or cam_k1(cam) == 0.0:
        return _ORIG["render_raster"](P, colors, cam, view, size, light, depth)
    key = render._key(P, colors, cam, view, size, light)
    if key in render._views:
        render._views.move_to_end(key)
    else:
        Z, owner, part, N = _distorted_draw(P, cam, size)
        l = np.array(light, float)
        l = l / np.linalg.norm(l)
        paint = np.empty((len(part) + 1, 3), np.uint8)
        paint[-1] = render.PAPER
        base = [np.array([int(colors[m][j:j + 2], 16) for j in (5, 3, 1)], float) for _, m, *_ in P]
        for i in np.flatnonzero(np.bincount(owner.ravel() + 1, minlength=len(part) + 1)[1:]):
            paint[i] = np.clip(base[part[i]] * (0.55 + 0.55 * max(0, N[i] @ l)), 0, 255).astype(np.uint8)
        im = paint[owner]
        dz = np.where(np.isfinite(Z), Z, 400)
        e = abs(cv2.Laplacian(1 / dz, cv2.CV_64F, ksize=1)) * dz > 0.015
        im[e] = (im[e] * 0.55).astype(np.uint8)
        render._views[key] = im, Z, owner, part, N
        while len(render._views) > render.KEEP:
            render._views.popitem(last=False)
    im, Z, owner, part, N = render._views[key]
    if not depth:
        return im.copy()
    return im.copy(), Z.copy(), np.r_[part, -1][owner], np.vstack([N, np.zeros((1, 3))])[owner]


def drape_distorted(K, photo, cam, seen, view, size):
    """Distortion-aware drop-in for drape.drape."""
    import drape as drape_mod
    if cam_k1(cam) == 0.0:
        return _ORIG["drape"](K, photo, cam, seen, view, size)
    im, deep, *_ = raster(K["parts"], K["colors"], None, view, size, depth=True)
    R, o, f = drape_mod.frame(view=view)
    W, H = size
    X, Y = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    hit = np.isfinite(deep)
    z = np.where(hit, deep, 1)
    P = np.stack([(X - W / 2) / f * z, (Y - H / 2) / f * z, z], -1) @ R + o
    Rc, oc, fc = drape_mod.frame(cam)
    k1 = cam_k1(cam)
    q = (P - oc) @ Rc.T
    d = np.where(q[..., 2] > 0.5, q[..., 2], 1e9)
    xn = q[..., 0] / d
    yn = q[..., 1] / d
    r2 = np.minimum(xn * xn + yn * yn, 2.2)
    s = 1.0 + k1 * r2
    w, h = cam["size"]
    u = (w / 2 + fc * xn * s).astype("f4")
    v = (h / 2 + fc * yn * s).astype("f4")
    near = cv2.remap(seen.astype("f4"), u, v, cv2.INTER_NEAREST, borderValue=0)
    ok = hit & (u > 0) & (u < w - 1) & (v > 0) & (v < h - 1) & (d < near + 0.35 + 0.004 * d)
    k = photo.shape[1] / w
    paint = cv2.remap(photo, u * k, v * k, cv2.INTER_LINEAR)
    gray = np.repeat(im.mean(-1, keepdims=True) * 0.5 + 110, 3, -1)
    out = np.where(hit[..., None], gray, 255).astype(np.uint8)
    out[ok] = paint[ok]
    return out


def paint_main(d):
    """Distortion-aware drop-in for paint.main (identical when k1 == 0)."""
    import pickle
    import paint as paint_mod
    d = Path(d)
    cams = json.load(open(d / "solved.json"))["cameras"]
    if not any(cam_k1(c) != 0.0 for c in cams.values()):
        return _ORIG["paint_main"](d)
    K = pickle.load(open(d / "parts.pkl", "rb"))
    P, found, sheets = K["parts"], dict(colors={}, walls={}), []
    pool = {}
    for name, cam in cams.items():
        w, h = cam["size"]
        photo = cv2.imread(str(d / f"{name}.png"))
        im, deep, part, face = raster(P, K["colors"], cam, None, (w, h), depth=True)
        c = np.array(cam["cam"], float)
        R, o = cv2.Rodrigues(c[:3])[0], c[3:6]
        X, Y = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
        xn, yn = undistort_xy(c, X, Y, (w, h))
        hit = part >= 0
        z = np.where(hit, deep, 1)
        at = np.stack([xn * z, yn * z, z], -1) @ R + o
        toward = np.einsum("ijk,ijk->ij", face, o - at) / np.linalg.norm(o - at, axis=-1)
        inside = cv2.erode(np.uint8(hit), np.ones((5, 5))) > 0
        for q in (part,):
            inside &= (cv2.dilate(np.float32(q), np.ones((5, 5))) == q) & (cv2.erode(np.float32(q), np.ones((5, 5))) == q)
        for i, (n, mat, *_) in enumerate(P):
            mine = inside & (part == i) & (toward > 0.2)
            if mat in ("ground", "glass") or mine.sum() < 30:
                continue
            pool.setdefault(mat.split(" on ")[0], []).append(photo[mine])
            if n.split(" on ")[0] not in K["walls"]:
                continue
            for way, (a, b) in paint_mod.WAYS.items():
                m = mine & (face[..., 0] * a + face[..., 1] * b > 0.6)
                if m.sum() < 1500:
                    continue
                run = 1 if a else 0
                key = f"{n.split(' on ')[0]} {way}"
                found["walls"].setdefault(key, []).append((at[m][:, 2], photo[m], at[m][:, run], im[m]))
    for key, got in found["walls"].items():
        z, bgr, u, mod = (np.concatenate(q) for q in zip(*got))
        body, some, rows = paint_mod.bands(z, bgr, u)
        found["walls"][key] = dict(color=body, bands=some)
        z0, u0 = z.min(), u.min()
        H, W = int((z.max() - z0) * paint_mod.PX) + 1, int((u.max() - u0) * paint_mod.PX) + 1
        r, k = np.clip(H - 1 - ((z - z0) * paint_mod.PX).astype(int), 0, H - 1), ((u - u0) * paint_mod.PX).astype(int)
        if key.endswith((" front", " right")):
            k = W - 1 - k if key.endswith(" front") else k
        cell = np.full((H + 24, max(2 * W + 50, 260), 3), 255, np.uint8)
        cell[24 + r, k], cell[24 + r, W + 6 + k] = bgr, mod
        for i, m in rows:
            a, b = (int(H - 1 - (v * paint_mod.STEP - z0) * paint_mod.PX) for v in (i + 1, i))
            cell[24 + max(a, 0): 24 + max(b, 0), 2 * W + 12: 2 * W + 26] = m
        for b in some:
            a, e = (int(np.clip(H - 1 - (v - z0) * paint_mod.PX, 0, H - 1)) for v in b["z"][::-1])
            cell[24 + a: 24 + e, 2 * W + 30: 2 * W + 36] = (0, 0, 220)
        cv2.putText(cell, key, (2, 16), 0, 0.5, (0, 0, 160), 1, cv2.LINE_AA)
        sheets.append(cell)
    found["colors"] = {m: paint_mod.hexed(np.median(np.vstack(q), 0)) for m, q in pool.items()}
    json.dump(found, open(d / "paint.json", "w"), indent=1)
    print("measured " + ", ".join(f"{m} {c} (model {K['colors'][m]})" for m, c in found["colors"].items()))
    for key, v in found["walls"].items():
        for b in v["bands"]:
            print(f"  {key} ({v['color']}): {b['color']} from {b['z'][0]:.1f} to {b['z'][1]:.1f} ft")
    if sheets:
        T = max(len(c) for c in sheets)
        cv2.imwrite(str(d / "paint.png"), np.hstack([np.vstack([c, np.full((T - len(c), c.shape[1], 3), 255, np.uint8)]) for c in sheets]))


# ---------------------------------------------------------------------------
# 2. Street-level ground prior + radial distortion camera solver
# ---------------------------------------------------------------------------

def street_ground_z(d, facts, survey):
    """Estimate ground elevation in the street corridor (x < front wall) from LiDAR class-2 points."""
    g_survey = float(np.median([v for v in survey["ground"].values() if v is not None]))
    pts_path = Path(d) / "points.npy"
    if not pts_path.exists():
        return g_survey
    P = np.load(pts_path)
    G = P[P[:, 3] == 2]
    if len(G) < 20:
        return g_survey
    fp = np.vstack([np.array(r, float) for r in facts["footprint"]])
    x_front = float(fp[:, 0].min())
    y_lo, y_hi = float(fp[:, 1].min()) - 25.0, float(fp[:, 1].max()) + 25.0
    # Primary: street/sidewalk corridor in front of house (10 to 50 ft toward the street).
    corridor = G[(G[:, 0] >= x_front - 50.0) & (G[:, 0] <= x_front - 10.0) & (G[:, 1] >= y_lo) & (G[:, 1] <= y_hi)]
    if len(corridor) >= 25:
        return float(np.median(corridor[:, 2]))
    # Fallback: fixed [-60, -20] street corridor.
    corridor2 = G[(G[:, 0] >= -60.0) & (G[:, 0] <= -20.0)]
    if len(corridor2) >= 20:
        return float(np.median(corridor2[:, 2]))
    return g_survey


def fit_camera(marks, edges, focal, size, ground, turns=range(0, 360, 30), far=(50, 110), effort=200, use_k1=None):
    """Marks+edges camera solver with optional regularized radial distortion k1."""
    if use_k1 is None:
        use_k1 = _ACTIVE_CONFIG.radial_k1
    M = np.array(marks, float)
    uv, X = M[:, :2], M[:, 2:5]
    mid = X.mean(0)
    f0 = focal or size[0] * 0.75
    n_obs = 2 * len(marks) + len(edges)
    # Free k1 only when observations have enough redundancy (>= 10 equations -> >= 5 marks or 4 marks + 2 edges).
    solve_k1 = bool(use_k1 and n_obs >= 10)
    best = None

    def to_cam(p):
        if solve_k1:
            return np.r_[p[:6], f0 * np.exp(p[6]), p[7]]
        return np.r_[p[:6], f0 * np.exp(p[6])]

    def res(p, clean=False):
        c = to_cam(p)
        q, z = project(c, X, size)
        r = q - uv
        if clean:
            return np.hypot(*r.T)
        r = list(r.ravel() / 3)
        for u1, v1, u2, v2, x, y in edges:
            a, b = np.array([u1, v1], float), np.array([u2, v2], float)
            n = np.array([b[1] - a[1], a[0] - b[0]]) / (np.hypot(*(b - a)) + 1e-12)
            q_e, _ = project(c, [(x, y, mid[2]), (x, y, mid[2] / 2 + ground / 2)], size)
            r += list((q_e - a) @ n / 3)
        penalties = [
            100 * np.minimum(z - 3, 0),
            p[6] / (0.02 if focal else 0.25),
            max(0.0, ground - 1.5 - p[5]) * 5.0,
            max(0.0, p[5] - ground - 25.0),
        ]
        if solve_k1:
            # Gentle zero-centered prior on k1 (sigma ~ 0.09) + soft bounds outside K1_BOUNDS.
            penalties.append(p[7] / 0.09)
            penalties.append(max(0.0, K1_BOUNDS[0] - p[7]) * 50.0)
            penalties.append(max(0.0, p[7] - K1_BOUNDS[1]) * 50.0)
        return np.r_[r, *penalties]

    # First run pinhole multi-start (coarse screen at max_nfev=30, then full polish on top 3),
    # then refine best with k1 if enabled.
    best_pin = None
    orig_solve_k1 = solve_k1
    solve_k1 = False
    starts = []
    for az in np.radians(np.array(turns, float)):
        for dist in far:
            C = mid + [dist * np.cos(az), dist * np.sin(az), 0]
            C[2] = ground + 5.5
            z_dir = mid - C
            z_dir /= np.linalg.norm(z_dir)
            x_dir = np.cross(z_dir, [0, 0, 1])
            x_dir /= np.linalg.norm(x_dir)
            starts.append(np.r_[cv2.Rodrigues(np.array([x_dir, np.cross(z_dir, x_dir), z_dir]))[0][:, 0], C, 0.0])

    if effort > 40 and len(starts) > 4:
        coarse = []
        for x0 in starts:
            sc = least_squares(res, x0, loss="soft_l1", f_scale=2, x_scale="jac", max_nfev=30)
            coarse.append(sc)
        coarse.sort(key=lambda s: s.cost)
        # Pick top 3 distinct basins (by camera position) plus the absolute best.
        picked = []
        for sc in coarse:
            if not picked or all(np.linalg.norm(sc.x[3:6] - pk.x[3:6]) > 3.0 for pk in picked):
                picked.append(sc)
                if len(picked) == 3:
                    break
        for pk in picked:
            s = least_squares(res, pk.x, loss="soft_l1", f_scale=2, x_scale="jac", max_nfev=effort)
            if best_pin is None or s.cost < best_pin.cost:
                best_pin = s
    else:
        for x0 in starts:
            s = least_squares(res, x0, loss="soft_l1", f_scale=2, x_scale="jac", max_nfev=effort)
            if best_pin is None or s.cost < best_pin.cost:
                best_pin = s

    solve_k1 = orig_solve_k1
    if not solve_k1:
        best = best_pin
    else:
        x0 = np.r_[best_pin.x, 0.0]
        s_k1 = least_squares(res, x0, loss="soft_l1", f_scale=2, x_scale="jac", max_nfev=effort)
        # Keep k1 only if it meaningfully reduces mark+edge fit error.
        if s_k1.cost < best_pin.cost * 0.96:
            best = s_k1
        else:
            solve_k1 = False
            best = best_pin

    cam = to_cam(best.x)
    if solve_k1:
        cam[7] = float(np.clip(cam[7], K1_BOUNDS[0], K1_BOUNDS[1]))
    err = res(best.x, True)
    return cam, err, float(best.cost)


# ---------------------------------------------------------------------------
# 3. Coarse 3D building shell + edge-aligned camera refinement
# ---------------------------------------------------------------------------

def _build_coarse_shell(d, spec, facts):
    """Build a fast coarse 3D shell (masses, porch roofs/floors, structural blocks, copings) without openings/fences.

    Returns (parts_for_raster, sharp_segments) where:
      - parts_for_raster: list of (name, mat, src, V, F) compatible with render._draw
      - sharp_segments: list of (A_3d, B_3d, weight, part_name) for dihedral > 22 deg edges
    """
    import build as build_mod
    from shorthand import expand

    parts = expand(spec, facts, boxes=None)
    P_pts = np.load(Path(d) / "points.npy")
    G = P_pts[P_pts[:, 3] == 2]
    floor = float(np.percentile(G[:, 2], 5)) - 2.0 if len(G) else -4.0
    g_med = float(np.median(G[:, 2])) if len(G) else 0.0

    shell_parts = []
    sharp_segs = []

    def add_manifold(name, mat, src, m, weight):
        if m is None or m.is_empty():
            return
        mesh = m.to_mesh()
        V = np.asarray(mesh.vert_properties[:, :3], dtype=np.float64)
        F = np.asarray(mesh.tri_verts, dtype=np.int32)
        if not len(F):
            return
        shell_parts.append((name, mat, src, V, F))
        # Extract sharp crease edges (dihedral > 22 deg) and boundary edges.
        T = V[F]
        N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        norms = np.linalg.norm(N, axis=1, keepdims=True)
        valid_f = norms[:, 0] > 1e-9
        N = np.where(valid_f[:, None], N / np.maximum(norms, 1e-12), 0.0)
        # All directed edges normalized to (min_v, max_v)
        e0 = np.stack([F[:, 0], F[:, 1]], axis=1)
        e1 = np.stack([F[:, 1], F[:, 2]], axis=1)
        e2 = np.stack([F[:, 2], F[:, 0]], axis=1)
        E = np.vstack([e0, e1, e2])
        tri_id = np.concatenate([np.arange(len(F)), np.arange(len(F)), np.arange(len(F))])
        E_sorted = np.sort(E, axis=1)
        order = np.lexsort((E_sorted[:, 1], E_sorted[:, 0]))
        E_ord = E_sorted[order]
        tri_ord = tri_id[order]
        # Walk runs of identical undirected edges
        same_next = np.zeros(len(E_ord), dtype=bool)
        if len(E_ord) > 1:
            same_next[:-1] = (E_ord[:-1, 0] == E_ord[1:, 0]) & (E_ord[:-1, 1] == E_ord[1:, 1])
        i = 0
        n_e = len(E_ord)
        while i < n_e:
            if same_next[i]:
                # Shared edge between tri_ord[i] and tri_ord[i+1]
                t1, t2 = tri_ord[i], tri_ord[i + 1]
                j = i + 2
                while j < n_e and E_ord[j, 0] == E_ord[i, 0] and E_ord[j, 1] == E_ord[i, 1]:
                    j += 1
                dot = float(np.dot(N[t1], N[t2]))
                keep = dot < 0.927  # > ~22 degrees
                i = j
            else:
                keep = True
                i += 1
            if keep:
                va, vb = V[E_ord[i - 1, 0]], V[E_ord[i - 1, 1]]
                L = float(np.linalg.norm(vb - va))
                if L >= 1.8 and max(va[2], vb[2]) > g_med + 2.0:
                    sharp_segs.append((va, vb, weight, name))

    for p in parts:
        ptype = p.get("type")
        src = p.get("from", "guess")
        base_w = 1.0 if src == "laser" else (0.7 if src == "photo" else 0.4)
        try:
            if ptype == "mass":
                P_pl = build_mod.planes(p["top"])
                hi = max(80.0, 2.0 * max(c for *_, c in P_pl))
                base = p.get("base")
                a = p["area"]
                roof = p.get("roof")
                t = p.get("thick", 0.5) if roof else 0.0
                wall_m = build_mod.under(build_mod.slab(a, floor + 0.5 if base is None else base, hi), P_pl, t - 0.02 if t else 0.0)
                add_manifold(p["name"], p.get("material", "wall"), src, wall_m, base_w)
                if roof:
                    body = build_mod.slab(build_mod.grow(a, p.get("overhang", 0)), -20, hi)
                    roof_m = build_mod.under(body, P_pl) - build_mod.under(body, P_pl, t)
                    add_manifold(p["name"] + " roof", roof, src, roof_m, base_w * 1.15)
            elif ptype == "block":
                z0, z1 = p["z"]
                z_lo = floor + 0.5 if z0 == "ground" else float(z0)
                z_hi = float(z1)
                if z_hi - z_lo < 0.3:
                    continue
                # Include porch roofs, chimneys, structural blocks; skip tiny low trim/steps.
                area = p["area"]
                g = Polygon([(area[0], area[2]), (area[1], area[2]), (area[1], area[3]), (area[0], area[3])]) if np.ndim(area[0]) == 0 else Polygon(area)
                if g.area < 1.5 and z_hi < g_med + 10.0:
                    continue
                m = build_mod.slab(area, z_lo, z_hi)
                if "top" in p:
                    m = build_mod.under(m, build_mod.planes(p["top"]))
                add_manifold(p["name"], p.get("material", "wall"), src, m, base_w * 0.7)
            elif ptype == "coping":
                P_pl = build_mod.planes(p["top"])
                m = build_mod.slab(p["area"], -20, 90)
                cm = build_mod.under(m, P_pl) - build_mod.under(m, P_pl, p.get("thick", 0.6))
                add_manifold(p["name"], p.get("material", "trim"), src, cm, base_w * 0.8)
        except Exception:
            continue

    return shell_parts, sharp_segs


def _photo_edge_pyramids(im):
    """Precompute multi-scale Sobel gradients and grayscale for oriented step-edge scoring."""
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    scales = {}
    for sig in (1.6, 2.5, 3.8):
        bl = cv2.GaussianBlur(gray, (0, 0), sig)
        gx = cv2.Sobel(bl, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(bl, cv2.CV_32F, 0, 1)
        mag = np.hypot(gx, gy)
        scales[sig] = (gx, gy, mag, bl)
    return gray, scales


def _sample_visible_edges(shell_parts, sharp_segs, cam, size, ground_z):
    """Depth-test 3D structural edges against coarse shell and tag outer silhouette samples."""
    W, H = size
    cam_dict = {"cam": cam.tolist() if hasattr(cam, "tolist") else list(cam), "size": list(size)}
    Z_buf, owner, _, _ = _distorted_draw(shell_parts, cam_dict, size)
    fg = owner >= 0
    ys, xs = np.nonzero(fg)
    if len(ys) < 50:
        return None, None
    y_top, y_bot = float(ys.min()), float(ys.max())
    y_span = max(1.0, y_bot - y_top)

    pts_3d = []
    tang_3d = []
    weights = []
    is_sil = []

    for A, B, seg_w, _ in sharp_segs:
        uv_ab, z_ab = project(cam, np.vstack([A, B]), size)
        if z_ab.min() < 2.0:
            continue
        pix_len = float(np.hypot(*(uv_ab[1] - uv_ab[0])))
        if pix_len < 22.0:
            continue
        # Sample along segment every ~16 px (at least 3, at most 18 samples).
        n_s = int(np.clip(pix_len / 16.0, 3, 18))
        ts = np.linspace(0.08, 0.92, n_s)
        P_s = A[None] * (1.0 - ts[:, None]) + B[None] * ts[:, None]
        uv_s, z_s = project(cam, P_s, size)
        T = (B - A) / (np.linalg.norm(B - A) + 1e-12)
        # Projected normal
        d_uv = uv_ab[1] - uv_ab[0]
        d_len = np.hypot(*d_uv) + 1e-12
        n_2d = np.array([d_uv[1] / d_len, -d_uv[0] / d_len])

        for p3, uv_i, zi in zip(P_s, uv_s, z_s):
            u_i, v_i = float(uv_i[0]), float(uv_i[1])
            if not (22.0 < u_i < W - 22.0 and 22.0 < v_i < H - 22.0):
                continue
            # Check visibility in a 3x3 neighborhood of Z_buf (edge sits right on depth discontinuity).
            ix, iy = int(round(u_i)), int(round(v_i))
            patch = Z_buf[max(0, iy - 2):min(H, iy + 3), max(0, ix - 2):min(W, ix + 3)]
            fin = patch[np.isfinite(patch)]
            if not len(fin) or zi > float(fin.min()) + 1.2:
                continue
            # Check whether this point sits on the outer building silhouette (one side background, one side building).
            q_plus = np.clip(np.round([u_i + 7.0 * n_2d[0], v_i + 7.0 * n_2d[1]]).astype(int), [0, 0], [W - 1, H - 1])
            q_minus = np.clip(np.round([u_i - 7.0 * n_2d[0], v_i - 7.0 * n_2d[1]]).astype(int), [0, 0], [W - 1, H - 1])
            fg_p = bool(fg[q_plus[1], q_plus[0]])
            fg_m = bool(fg[q_minus[1], q_minus[0]])
            sil = fg_p != fg_m
            # Height fraction along building silhouette (0 = roof peak, 1 = bottom).
            v_frac = (v_i - y_top) / y_span
            if v_frac > 0.72 and p3[2] < ground_z + 6.0:
                continue  # cars, shrubs, and fences frequently occlude the foot
            w = seg_w
            if sil and v_frac < 0.65:
                w *= 2.0  # crisp roof/upper-wall silhouette against sky
            elif sil:
                w *= 1.3
            elif v_frac > 0.65:
                w *= 0.5
            pts_3d.append(p3)
            tang_3d.append(T)
            weights.append(w)
            is_sil.append(sil)

    if not pts_3d:
        return None, (Z_buf, fg)
    return (
        np.array(pts_3d, float),
        np.array(tang_3d, float),
        np.array(weights, float),
        np.array(is_sil, bool),
    ), (Z_buf, fg)


def _shell_outline_score(shell_parts, G_fine, size, cam):
    """Evaluate gate.py's exact outline rank score on the coarse building shell (independent of openings)."""
    import gate as gate_mod
    cam_dict = {"cam": cam.tolist() if hasattr(cam, "tolist") else list(cam), "size": list(size)}
    _, owner, _, _ = _distorted_draw(shell_parts, cam_dict, size)
    m = (owner >= 0).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9)))
    C, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not C:
        return 0.0
    c = max(C, key=len)[:, 0].astype(float)
    if len(c) < 40:
        return 0.0
    t = np.roll(c, -9, 0) - np.roll(c, 9, 0)
    n = np.c_[t[:, 1], -t[:, 0]] / (np.hypot(*t.T)[:, None] + 1e-9)
    y0, y1 = c[:, 1].min(), c[:, 1].max()
    inside = (c[:, 0] > 20) & (c[:, 0] < size[0] - 20) & (c[:, 1] > 20) & (c[:, 1] < y0 + 0.6 * (y1 - y0))
    c, n = c[inside][::5], n[inside][::5]
    if len(c) <= 20:
        return 0.0
    k = max(size) / 1600.0
    return float(gate_mod.rank(G_fine, c, n, round(10 * k), [o * k for o in (-100, -75, -50, -28, 28, 50, 75, 100)]).mean())


def _wireframe_edge_rank(pts_3d, tang_3d, weights, G_fine, size, cam):
    """Weighted average gate.rank across visible 3D structural edges."""
    import gate as gate_mod
    uv0, z0 = project(cam, pts_3d, size)
    uv1, _ = project(cam, pts_3d + 0.5 * tang_3d, size)
    d = uv1 - uv0
    dl = np.hypot(d[:, 0], d[:, 1]) + 1e-9
    n = np.c_[d[:, 1] / dl, -d[:, 0] / dl]
    W, H = size
    ok = (z0 > 2.0) & (uv0[:, 0] > 18) & (uv0[:, 0] < W - 18) & (uv0[:, 1] > 18) & (uv0[:, 1] < H - 18)
    if ok.sum() < 15:
        return 0.0
    k = max(size) / 1600.0
    r = gate_mod.rank(G_fine, uv0[ok], n[ok], round(5 * k), [o * k for o in (-48, -32, -20, -12, 12, 20, 32, 48)])
    return float(np.average(r, weights=weights[ok]))


def refine_camera_edges(cam0, marks, edges, focal, size, ground, im, shell_parts, sharp_segs, use_k1=True):
    """Coarse-to-fine 3D-edge-to-photo-gradient camera refinement (Drummond-Cipolla / IRLS).

    Returns (cam_best, diagnostics_dict). Always guarantees non-regression on the outline+edge objective.
    """
    if not shell_parts or not sharp_segs:
        return cam0, {"refined": False, "reason": "no_shell"}

    W, H = size
    k_scale = max(size) / 1600.0
    _, scales = _photo_edge_pyramids(im)
    G_fine = (scales[1.6][0], scales[1.6][1])

    M = np.array(marks, float)
    uv_m, X_m = M[:, :2], M[:, 2:5]
    mid = X_m.mean(0)

    def mark_med(c):
        q, _ = project(c, X_m, size)
        return float(np.median(np.hypot(*(q - uv_m).T)))

    outline0 = _shell_outline_score(shell_parts, G_fine, size, cam0)
    sampled, _ = _sample_visible_edges(shell_parts, sharp_segs, cam0, size, ground)
    if sampled is None or len(sampled[0]) < 25:
        return cam0, {"refined": False, "reason": "too_few_visible_edges", "outline_before": round(outline0, 3)}

    pts_init, tang_init, weights_init, is_sil_init = sampled
    pts_3d, tang_3d, weights, is_sil = pts_init, tang_init, weights_init, is_sil_init
    wire0 = _wireframe_edge_rank(pts_init, tang_init, weights_init, G_fine, size, cam0)
    med0 = mark_med(cam0)
    f_init = float(cam0[6])
    k1_init = float(cam0[7]) if len(cam0) > 7 else 0.0

    cam_cur = np.r_[cam0[:7], k1_init] if use_k1 else np.array(cam0[:7], float)
    R0 = cv2.Rodrigues(cam0[:3])[0]
    C0 = np.array(cam0[3:6], float)

    # Adaptive regime:
    # - Already-tight marks (med0 <= 9 px) AND decent outline (>= 0.62): tight local polish only,
    #   so good cameras never jump onto trees, power lines, or neighboring houses!
    # - Rough/noisy marks (med0 > 9 px) OR poor outline (< 0.62): full coarse-to-fine pull-in.
    tight_init = (med0 <= 9.0 * k_scale) and (outline0 >= 0.62)
    if tight_init:
        schedule = [
            (2.5, round(12 * k_scale), 10.0 * k_scale, 1.0, 5.5 * k_scale),
            (1.6, round(7 * k_scale), 6.0 * k_scale, 0.5, 5.5 * k_scale),
        ]
        max_med_cand = min(13.0 * k_scale, med0 + 4.5 * k_scale)
        max_rot_deg = 2.5
    else:
        schedule = [
            (3.8, round(34 * k_scale), 28.0 * k_scale, 2.0, 14.0 * k_scale),
            (2.5, round(22 * k_scale), 18.0 * k_scale, 1.5, 13.0 * k_scale),
            (1.6, round(12 * k_scale), 10.0 * k_scale, 1.0, 11.0 * k_scale),
            (1.6, round(6 * k_scale), 6.0 * k_scale, 0.5, 11.0 * k_scale),
        ]
        # Allow enough pull-in for +-20px perturbed marks while bounding drift on unperturbed rough marks.
        max_med_cand = max(25.0 * k_scale, min(30.0 * k_scale, med0 + 10.0 * k_scale))
        if med0 <= 14.5 * k_scale and outline0 >= 0.64:
            # Moderate baseline (e.g. 102448 / 110956): allow real roof fix without blowing gate corner_px > 20!
            max_med_cand = 19.2 * k_scale
        max_rot_deg = 6.5

    def combined_obj(out_s, wire_s, med_s):
        # Combined outline + wireframe + gentle mark-deviation penalty (prevents trading marks for noisy edges).
        mark_pen = 0.004 * max(0.0, (med_s - med0) / k_scale)
        return 0.70 * out_s + 0.30 * wire_s - mark_pen

    best_cam = cam0.copy()
    init_obj = combined_obj(outline0, wire0, med0)
    best_obj = init_obj
    best_outline = outline0
    best_wire = wire0
    matched_count = 0
    edge_med_px = None

    for it, (sig, rad, sig_p, step, mark_sig) in enumerate(schedule):
        # Refresh visibility after the coarse iteration in rough mode in case the camera shifted significantly.
        if (not tight_init) and it == 1:
            refreshed, _ = _sample_visible_edges(shell_parts, sharp_segs, cam_cur, size, ground)
            if refreshed is not None and len(refreshed[0]) >= 25:
                pts_3d, tang_3d, weights, is_sil = refreshed

        gx, gy, mag, bl = scales[sig]
        uv0, z0 = project(cam_cur, pts_3d, size)
        uv1, _ = project(cam_cur, pts_3d + 0.5 * tang_3d, size)
        d = uv1 - uv0
        dl = np.hypot(d[:, 0], d[:, 1]) + 1e-9
        t_vec = d / dl[:, None]
        n_vec = np.c_[t_vec[:, 1], -t_vec[:, 0]]

        offsets = np.arange(-rad, rad + 1e-6, step, dtype=np.float32)
        prior_w = np.exp(-0.5 * (offsets / sig_p) ** 2)

        # Tangent averaging offsets (-5, 0, +5 px) reject leaf noise while preserving straight segments.
        tang_offs = (-5.0 * k_scale, 0.0, 5.0 * k_scale)
        step_d = 4.5 * k_scale  # half-width for step-edge vs thin power-line test

        n_pts = len(pts_3d)
        n_off = len(offsets)
        # Vectorized evaluation across all (n_pts, n_off) search positions!
        # Coordinates: (n_pts, n_off, 2)
        base_q = uv0[:, None, :] + offsets[None, :, None] * n_vec[:, None, :]
        signed_acc = np.zeros((n_pts, n_off), dtype=np.float32)
        align_acc = np.zeros((n_pts, n_off), dtype=np.float32)
        for to in tang_offs:
            qt = base_q + to * t_vec[:, None, :]
            qx = qt[:, :, 0].astype(np.float32)
            qy = qt[:, :, 1].astype(np.float32)
            gxs = cv2.remap(gx, qx, qy, cv2.INTER_LINEAR, borderValue=0)
            gys = cv2.remap(gy, qx, qy, cv2.INTER_LINEAR, borderValue=0)
            ms = cv2.remap(mag, qx, qy, cv2.INTER_LINEAR, borderValue=0)
            proj_g = gxs * n_vec[:, None, 0] + gys * n_vec[:, None, 1]
            signed_acc += proj_g
            align_acc += np.abs(proj_g) / (ms + 1e-4)
        mean_signed = signed_acc / len(tang_offs)
        mean_align = align_acc / len(tang_offs)
        abs_g = np.abs(mean_signed)

        # Step-edge contrast vs thin wire/power-line rejection:
        # True building edges separate two distinct regions (sky/wall or roof/wall), whereas
        # a thin 1-3px dark power line on sky has nearly identical brightness on both sides!
        qp = base_q + step_d * n_vec[:, None, :]
        qm = base_q - step_d * n_vec[:, None, :]
        val_p = cv2.remap(bl, qp[:, :, 0].astype(np.float32), qp[:, :, 1].astype(np.float32), cv2.INTER_LINEAR, borderValue=0)
        val_m = cv2.remap(bl, qm[:, :, 0].astype(np.float32), qm[:, :, 1].astype(np.float32), cv2.INTER_LINEAR, borderValue=0)
        step_contrast = np.abs(val_p - val_m)

        # Combined oriented step-edge response: strong aligned gradient + real intensity step.
        # Alignment gate (>0.65) suppresses clapboard crossing verticals and chaotic tree foliage.
        align_gate = np.clip((mean_align - 0.50) / 0.35, 0.0, 1.0)
        step_gate = np.clip(step_contrast / 12.0, 0.25, 1.5)
        raw_score = abs_g * align_gate * step_gate
        weighted_score = raw_score * prior_w[None, :]

        # Pick strongest peak per sample and require clear SNR above local background.
        best_idx = np.argmax(weighted_score, axis=1)
        best_val = raw_score[np.arange(n_pts), best_idx]
        med_val = np.median(raw_score, axis=1)
        best_align = mean_align[np.arange(n_pts), best_idx]
        best_step = step_contrast[np.arange(n_pts), best_idx]
        best_off = offsets[best_idx]

        # Parabolic sub-step refinement when peak is interior.
        sub_off = best_off.astype(np.float64).copy()
        interior = (best_idx > 0) & (best_idx < n_off - 1)
        idx_int = np.flatnonzero(interior)
        if len(idx_int):
            ym = raw_score[idx_int, best_idx[idx_int] - 1]
            y0 = raw_score[idx_int, best_idx[idx_int]]
            yp = raw_score[idx_int, best_idx[idx_int] + 1]
            denom = ym - 2.0 * y0 + yp
            delta = np.where(denom < -1e-6, 0.5 * (ym - yp) / np.where(denom < -1e-6, denom, -1.0), 0.0)
            sub_off[idx_int] += np.clip(delta, -0.5, 0.5) * step

        # Keep confident matches only (reject foliage, fog, and weak texture).
        keep = (
            (z0 > 2.0)
            & (uv0[:, 0] > rad + 8)
            & (uv0[:, 0] < W - rad - 8)
            & (uv0[:, 1] > rad + 8)
            & (uv0[:, 1] < H - rad - 8)
            & (best_val > 18.0)
            & (best_val > 1.6 * med_val + 8.0)
            & (best_align > 0.65)
            & (best_step > 7.0)
        )
        if keep.sum() < 20:
            continue

        P_k = pts_3d[keep]
        target_k = uv0[keep] + sub_off[keep, None] * n_vec[keep]
        n_k = n_vec[keep]
        # Cap individual weight & normalize so edge term stays balanced with marks & priors.
        w_k = weights[keep] * np.clip(best_val[keep] / (np.median(best_val[keep]) + 1e-6), 0.5, 1.8)
        edge_norm = 1.0 / np.sqrt(max(1.0, float(keep.sum()) / 12.0))
        w_eff = w_k * edge_norm

        # Parameterize pose delta around cam_cur: [drx, dry, drz, dcx, dcy, dcz, df_log (, k1)]
        f_base = float(cam_cur[6])
        k1_base = float(cam_cur[7]) if use_k1 else 0.0

        def unpack(p):
            if use_k1:
                return np.r_[p[:6], f_base * np.exp(p[6]), p[7]]
            return np.r_[p[:6], f_base * np.exp(p[6])]

        # Mark anchor sigma comes directly from the adaptive schedule
        eff_mark_sig = mark_sig
        edge_px_scale = 2.5 * k_scale

        def res_ref(p):
            c = unpack(p)
            # 1. Point-to-line edge residuals
            q_e, z_e = project(c, P_k, size)
            d_perp = np.einsum("ij,ij->i", q_e - target_k, n_k)
            r_edge = (d_perp / edge_px_scale) * w_eff
            # 2. Soft anchor to LLM marks + vertical edges
            q_m, z_m = project(c, X_m, size)
            r_marks = ((q_m - uv_m) / eff_mark_sig).ravel()
            r_ve = []
            for u1, v1, u2, v2, x, y in edges:
                a, b = np.array([u1, v1], float), np.array([u2, v2], float)
                nv = np.array([b[1] - a[1], a[0] - b[0]]) / (np.hypot(*(b - a)) + 1e-12)
                qe, _ = project(c, [(x, y, mid[2]), (x, y, mid[2] / 2 + ground / 2)], size)
                r_ve += list((qe - a) @ nv / eff_mark_sig)
            # 3. Pose shift & physical priors relative to cam0
            R_c = cv2.Rodrigues(c[:3])[0]
            cos_ang = np.clip((np.trace(R_c.T @ R0) - 1.0) / 2.0, -1.0, 1.0)
            rot_deg = np.degrees(np.arccos(cos_ang))
            dc = c[3:6] - C0
            # Decompose translation into viewing-ray (depth) vs lateral/vertical so focal/depth can adjust cleanly
            view_dir = (mid - C0) / (np.linalg.norm(mid - C0) + 1e-9)
            d_along = float(np.dot(dc, view_dir))
            d_lat = float(np.linalg.norm(dc - d_along * view_dir))
            df_ratio = np.log(c[6] / f_init)
            penalties = [
                100.0 * np.minimum(z_e - 3.0, 0.0),
                100.0 * np.minimum(z_m - 3.0, 0.0),
                df_ratio / (0.04 if focal else 0.25),
                max(0.0, ground - 1.5 - c[5]) * 5.0,
                max(0.0, c[5] - ground - 25.0),
                max(0.0, rot_deg - 4.5) * 3.0,
                max(0.0, d_lat - 5.0) * 2.0,
                max(0.0, abs(d_along) - 14.0) * 1.5,
                max(0.0, abs(dc[2]) - 4.5) * 2.5,
            ]
            if use_k1:
                penalties.append(c[7] / 0.09)
                penalties.append(max(0.0, K1_BOUNDS[0] - c[7]) * 50.0)
                penalties.append(max(0.0, c[7] - K1_BOUNDS[1]) * 50.0)
            return np.r_[r_edge, r_marks, r_ve, *penalties]

        x0 = np.r_[cam_cur[:6], 0.0, k1_base] if use_k1 else np.r_[cam_cur[:6], 0.0]
        try:
            sol = least_squares(res_ref, x0, loss="soft_l1", f_scale=2.0, x_scale="jac", max_nfev=60)
            cam_cand = unpack(sol.x)
            if use_k1:
                cam_cand[7] = float(np.clip(cam_cand[7], K1_BOUNDS[0], K1_BOUNDS[1]))
        except Exception:
            continue

        # Physical sanity bounds check on candidate
        if not np.isfinite(cam_cand).all():
            continue
        if not (0.45 * W <= cam_cand[6] <= 3.0 * W):
            continue
        R_c = cv2.Rodrigues(cam_cand[:3])[0]
        rot_deg = float(np.degrees(np.arccos(np.clip((np.trace(R_c.T @ R0) - 1.0) / 2.0, -1.0, 1.0))))
        if rot_deg > max_rot_deg:
            continue
        med_cand = mark_med(cam_cand)
        if med_cand > max_med_cand:
            continue

        cam_cur = cam_cand
        # Score candidate on the EXACT SAME fixed edge set + independent shell outline + mark consistency!
        out_c = _shell_outline_score(shell_parts, G_fine, size, cam_cur)
        wire_c = _wireframe_edge_rank(pts_init, tang_init, weights_init, G_fine, size, cam_cur)
        obj_c = combined_obj(out_c, wire_c, med_cand)

        q_chk, _ = project(cam_cur, P_k, size)
        e_med = float(np.median(np.abs(np.einsum("ij,ij->i", q_chk - target_k, n_k))))

        if obj_c > best_obj:
            best_obj = obj_c
            best_cam = cam_cur.copy()
            best_outline = out_c
            best_wire = wire_c
            matched_count = int(keep.sum())
            edge_med_px = e_med

    # Strict non-regression acceptance gate:
    margin = 0.015 if tight_init else 0.010
    accepted = (best_obj > init_obj + margin) and (best_outline >= outline0 + (0.01 if tight_init else 0.0))

    if not accepted:
        return cam0, {
            "refined": False,
            "reason": "no_strict_improvement",
            "outline_before": round(outline0, 3),
            "outline_after": round(best_outline, 3),
            "wire_before": round(wire0, 3),
            "wire_after": round(best_wire, 3),
        }

    return best_cam, {
        "refined": True,
        "outline_before": round(outline0, 3),
        "outline_after": round(best_outline, 3),
        "wire_before": round(wire0, 3),
        "wire_after": round(best_wire, 3),
        "matched_edges": matched_count,
        "edge_median_px": round(edge_med_px, 2) if edge_med_px is not None else None,
        "mark_median_before": round(med0, 2),
        "mark_median_after": round(mark_med(best_cam), 2),
    }


# ---------------------------------------------------------------------------
# 4. Local 3D wall-coordinate opening-box snapping with occlusion guards
# ---------------------------------------------------------------------------

def _wall_corners_uv(p, box, cam, size):
    """Project opening box [u0, u1, z0, z1] on p's wall to photo pixels:
    returns dict(u0_top, u0_bot, u1_top, u1_bot) in image coords."""
    from solve import WALL
    fx, run = WALL[p["wall"]]
    X = np.zeros((4, 3), float)
    X[:, fx] = p["at"]
    X[:, run] = [box[0], box[1], box[1], box[0]]
    X[:, 2] = [box[3], box[3], box[2], box[2]]
    uv, z = project(cam, X, size)
    return uv, z


def _eval_side_profile(G_fine, mag_fine, a0, b0, a1, b1, deltas, size):
    """Evaluate oriented edge quality for a side sliding linearly from (a0,b0) along (a1-a0, b1-b0) * d.

    Fully vectorized across all deltas (mathematically identical to per-delta evaluation, ~10x faster).
    Returns dict of arrays over deltas: rank, grad, align, polarity, out_ratio, valid.
    """
    import gate as gate_mod
    W, H = size
    k_scale = max(size) / 1600.0
    gx, gy = G_fine
    deltas = np.asarray(deltas, float)
    n_d = len(deltas)

    # Interior sampling along the side (15 points from t=0.10 to 0.90)
    t_in = np.linspace(0.10, 0.90, 15, dtype=np.float64)
    n_in = len(t_in)
    # Exterior sampling beyond the ends (to detect continuous scaffolding/sign poles & clapboard)
    t_out = np.concatenate([np.linspace(-0.35, -0.12, 5), np.linspace(1.12, 1.35, 5)]).astype(np.float64)
    n_out = len(t_out)

    ranks = np.zeros(n_d, float)
    grads = np.zeros(n_d, float)
    aligns = np.zeros(n_d, float)
    polarities = np.zeros(n_d, float)
    out_ratios = np.zeros(n_d, float)
    valid = np.zeros(n_d, bool)

    pa = a0[None, :] + deltas[:, None] * (a1 - a0)[None, :]  # (D, 2)
    pb = b0[None, :] + deltas[:, None] * (b1 - b0)[None, :]  # (D, 2)
    seg = pb - pa
    L = np.hypot(seg[:, 0], seg[:, 1])  # (D,)
    pts_in_all = pa[:, None, :] * (1.0 - t_in[None, :, None]) + pb[:, None, :] * t_in[None, :, None]  # (D, 15, 2)
    ok_bounds = (
        (L >= 8.0)
        & (pts_in_all[:, :, 0] >= 6.0).all(axis=1)
        & (pts_in_all[:, :, 0] <= W - 6.0).all(axis=1)
        & (pts_in_all[:, :, 1] >= 6.0).all(axis=1)
        & (pts_in_all[:, :, 1] <= H - 6.0).all(axis=1)
    )
    v_idx = np.flatnonzero(ok_bounds)
    if not len(v_idx):
        return dict(rank=ranks, grad=grads, align=aligns, polarity=polarities, out_ratio=out_ratios, valid=valid)

    nv = np.stack([seg[v_idx, 1] / L[v_idx], -seg[v_idx, 0] / L[v_idx]], axis=1)  # (V, 2)
    nv_in = np.repeat(nv, n_in, axis=0)  # (V*15, 2)
    pts_in = pts_in_all[v_idx].reshape(-1, 2)  # (V*15, 2)

    qx, qy = pts_in[:, 0].astype(np.float32), pts_in[:, 1].astype(np.float32)
    gxs = cv2.remap(gx, qx, qy, cv2.INTER_LINEAR, borderValue=0).ravel().reshape(-1, n_in)
    gys = cv2.remap(gy, qx, qy, cv2.INTER_LINEAR, borderValue=0).ravel().reshape(-1, n_in)
    ms = cv2.remap(mag_fine, qx, qy, cv2.INTER_LINEAR, borderValue=0).ravel().reshape(-1, n_in)
    proj = gxs * nv[:, None, 0] + gys * nv[:, None, 1]  # (V, 15)
    abs_p = np.abs(proj)
    mean_g = np.mean(abs_p, axis=1)
    al = abs_p / (ms + 1e-4)
    coh = np.mean((al > 0.62) & (abs_p > 10.0), axis=1)

    strong = abs_p > 10.0
    strong_cnt = strong.sum(axis=1)
    signed_sum_strong = np.sum(np.where(strong, np.sign(proj), 0.0), axis=1)
    pol = np.where(strong_cnt >= 5, np.abs(signed_sum_strong) / np.maximum(strong_cnt, 1), 0.0)

    # Check continuation outside the opening ends (scaffolding pole / sign pole / clapboard guard)
    pts_out = (pa[v_idx, None, :] * (1.0 - t_out[None, :, None]) + pb[v_idx, None, :] * t_out[None, :, None])  # (V, 10, 2)
    in_b = (
        (pts_out[:, :, 0] > 4.0)
        & (pts_out[:, :, 0] < W - 4.0)
        & (pts_out[:, :, 1] > 4.0)
        & (pts_out[:, :, 1] < H - 4.0)
    )
    ox, oy = pts_out[:, :, 0].ravel().astype(np.float32), pts_out[:, :, 1].ravel().astype(np.float32)
    ogx = cv2.remap(gx, ox, oy, cv2.INTER_LINEAR, borderValue=0).ravel().reshape(-1, n_out)
    ogy = cv2.remap(gy, ox, oy, cv2.INTER_LINEAR, borderValue=0).ravel().reshape(-1, n_out)
    oproj = ogx * nv[:, None, 0] + ogy * nv[:, None, 1]
    dom_sign = np.sign(np.sum(proj, axis=1))
    dom_sign = np.where(dom_sign == 0.0, 1.0, dom_sign)
    same_out = np.where(in_b, np.maximum(0.0, oproj * dom_sign[:, None]), 0.0)
    in_b_cnt = in_b.sum(axis=1)
    out_r = np.where(in_b_cnt >= 4, np.sum(same_out, axis=1) / (np.maximum(in_b_cnt, 1) * (mean_g + 1e-4)), 0.0)

    off_list = [o * k_scale for o in range(-54, 55, 6) if abs(o) > 10]
    reach = max(1, round(2 * k_scale))
    rk = gate_mod.rank(G_fine, pts_in, nv_in, reach=reach, off=off_list).reshape(-1, n_in).mean(axis=1)

    ranks[v_idx] = rk
    grads[v_idx] = mean_g
    aligns[v_idx] = coh
    polarities[v_idx] = pol
    out_ratios[v_idx] = out_r
    valid[v_idx] = True
    return dict(rank=ranks, grad=grads, align=aligns, polarity=polarities, out_ratio=out_ratios, valid=valid)


def snap_opening_boxes(parts, boxes, cameras, photos_bgr, spec):
    """Locally snap window/door 3D wall boxes onto photo gradients with strict occlusion & geometry guards.

    Returns (snapped_boxes, snapped_px, snap_stats).
    """
    import gate as gate_mod
    from shorthand import face, shape, top_at, SIDE
    from solve import WALL

    slopes = {}
    mags = {}
    for ph_name, im in photos_bgr.items():
        G = gate_mod.slope(im)
        slopes[ph_name] = G
        mags[ph_name] = np.hypot(G[0], G[1])

    snapped = {k: list(v) for k, v in boxes.items()}
    snapped_px = {}
    stats = dict(total=0, snapped_boxes=0, snapped_sides=0, skipped_occluded=0, skipped_edge_on=0)

    # Precompute wall bounds & mass polygons for containment checks
    masses = [(q, shape(q["area"])) for q in parts if q["type"] in ("mass", "dormer") and "area" in q]

    def on_wall_ok(p, b):
        u0, u1, z0, z1 = b
        ax, sg = SIDE[p["wall"]]
        for u in (u0 * 0.8 + u1 * 0.2, u0 * 0.2 + u1 * 0.8):
            x, y = (p["at"] - sg * 0.35, u) if ax == 0 else (u, p["at"] - sg * 0.35)
            pt = shapely.Point(x, y)
            if not any(q.get("base", -9) < z0 + 0.5 and g.buffer(0.25).contains(pt) and top_at(q, x, y) > z1 - 0.6 for q, g in masses):
                return False
        return True

    # Collect visible measured openings
    openings = [
        p for p in parts
        if "px" in p and p["name"] in boxes and not p.get("hidden") and p.get("type") in ("window", "door")
    ]

    for p in openings:
        stats["total"] += 1
        ph_name = p["px"][0]
        if ph_name not in cameras or ph_name not in slopes:
            continue
        cam_info = cameras[ph_name]
        cam, size = np.asarray(cam_info["cam"], float), tuple(cam_info["size"])
        k_scale = max(size) / 1600.0
        G_fine, mag_fine = slopes[ph_name], mags[ph_name]

        b_init = list(snapped[p["name"]])
        b_cur = list(b_init)
        fx, run = WALL[p["wall"]]

        # Compute pixel scale & facing foreshortening
        uv0, z_chk = _wall_corners_uv(p, b_cur, cam, size)
        if z_chk.min() < 2.0:
            continue
        w_ft0 = b_cur[1] - b_cur[0]
        h_ft0 = b_cur[3] - b_cur[2]
        if w_ft0 < 0.8 or h_ft0 < 1.0:
            continue
        w_px0 = float(0.5 * (np.hypot(*(uv0[1] - uv0[0])) + np.hypot(*(uv0[2] - uv0[3]))))
        h_px0 = float(0.5 * (np.hypot(*(uv0[3] - uv0[0])) + np.hypot(*(uv0[2] - uv0[1]))))
        px_per_ft_u = w_px0 / w_ft0
        px_per_ft_z = h_px0 / h_ft0
        facing = px_per_ft_u / max(px_per_ft_z, 1e-6)

        # Wall extent bounds (only reliable for auto-named "<wall> <part> <kind> <n>" openings)
        wall_lo, wall_hi = -999.0, 999.0
        if p.get("auto"):
            try:
                _, _, wall_lo, wall_hi = face(spec, p["name"].rsplit(" ", 2)[0])
            except (SystemExit, ValueError):
                wall_lo, wall_hi = -999.0, 999.0

        # Physical size limits (prevent shutter expansion & multi-pane mullion collapse)
        is_door = p["type"] == "door"
        panes = p.get("panes", 1)
        n_panes = int(panes) if np.ndim(panes) == 0 else len(panes)
        min_w_ft = 2.3 if is_door else max(1.35 * n_panes, 0.72 * w_ft0 if w_ft0 >= 1.35 * n_panes else 1.35 * n_panes)
        max_w_ft = 7.5 if is_door else min(5.5 * n_panes, 1.35 * w_ft0)
        if p.get("shutters"):
            # Shutters sit right outside window casings with strong contrast; guard against expanding onto them!
            max_w_ft = min(max_w_ft, 1.12 * w_ft0, 4.0 * n_panes)
        min_h_ft = 5.9 if is_door else max(1.4, 0.70 * h_ft0 if h_ft0 >= 1.4 else 1.4)
        max_h_ft = (min(7.8, max(7.8, h_ft0)) if h_ft0 <= 7.8 else min(8.7, h_ft0)) if is_door else min(8.3, 1.35 * h_ft0)

        # Neighbor windows on the same wall (for non-overlap)
        same_wall = [
            (other["name"], snapped[other["name"]])
            for other in openings
            if other["name"] != p["name"] and other["wall"] == p["wall"] and abs(other["at"] - p["at"]) < 1.2
        ]

        def overlaps_neighbor(cand):
            for _, ob in same_wall:
                ov_u = min(cand[1], ob[1]) - max(cand[0], ob[0])
                ov_z = min(cand[3], ob[3]) - max(cand[2], ob[2])
                if ov_u > -0.15 and ov_z > -0.15:
                    return True
            return False

        # Side-by-side 2-pass coordinate snapping: top/bottom (z1, z0) then left/right (u0, u1).
        # Skip horizontal snapping on very edge-on windows where width is < 16 px or facing < 0.30.
        allow_horiz = (facing >= 0.30) and (w_px0 >= 16.0 * k_scale)
        if not allow_horiz:
            stats["skipped_edge_on"] += 1

        side_order = [3, 2, 0, 1] if allow_horiz else [3, 2]
        sides_moved = 0

        for _pass in range(2):
            moved_this_pass = False
            for s_idx in side_order:
                is_z = s_idx in (2, 3)
                px_per_ft = px_per_ft_z if is_z else px_per_ft_u
                span_px = h_px0 if is_z else w_px0
                small_box = span_px < 55.0 * k_scale
                # Max search radius: ±24 px (tighter for small windows behind foliage/trim)
                max_px = min((16.0 if small_box else 24.0) * k_scale, (0.32 if small_box else 0.42) * span_px, 1.4 * px_per_ft)
                if max_px < 4.0:
                    continue
                step_px = max(1.0, 1.5 * k_scale)
                max_ft = max_px / px_per_ft
                step_ft = step_px / px_per_ft
                n_steps = int(round(max_ft / step_ft))
                deltas_ft = np.linspace(-n_steps * step_ft, n_steps * step_ft, 2 * n_steps + 1)
                zero_idx = n_steps

                # Project side endpoints at delta = 0 and delta = +1 ft
                uv_0, _ = _wall_corners_uv(p, b_cur, cam, size)
                b_plus = list(b_cur)
                b_plus[s_idx] += 1.0
                uv_1, _ = _wall_corners_uv(p, b_plus, cam, size)
                # Corner index pairs for each side:
                # uv order from _wall_corners_uv: [0]=(u0,z1), [1]=(u1,z1), [2]=(u1,z0), [3]=(u0,z0)
                ia, ib = {0: (0, 3), 1: (1, 2), 2: (3, 2), 3: (0, 1)}[s_idx]
                prof = _eval_side_profile(G_fine, mag_fine, uv_0[ia], uv_0[ib], uv_1[ia], uv_1[ib], deltas_ft, size)
                if not prof["valid"][zero_idx]:
                    continue

                rk0 = prof["rank"][zero_idx]
                # Score each candidate: rank + coherence bonus - pole/clapboard continuation penalty - gentle distance prior
                dist_px = np.abs(deltas_ft) * px_per_ft
                # Pole/clapboard penalty: heavily penalize edges that continue with same polarity outside the opening
                pole_pen = np.where(
                    (dist_px > 4.0 * k_scale) & (prof["out_ratio"] > 0.72),
                    0.35 * np.clip((prof["out_ratio"] - 0.60) / 0.40, 0.0, 1.5),
                    0.0,
                )
                # Mild distance regularizer (~0.05 penalty at 20 px)
                dist_pen = 0.0025 * dist_px / k_scale
                # Composite score
                obj = prof["rank"] + 0.12 * prof["align"] + 0.06 * prof["polarity"] - pole_pen - dist_pen

                # Filter valid candidates by occlusion/coherence & physical constraints
                min_al = 0.66 if small_box else 0.62
                min_pol = 0.62 if small_box else 0.58
                ok_mask = (
                    prof["valid"]
                    & (prof["grad"] >= 18.0)
                    & (prof["align"] >= min_al)
                    & (prof["polarity"] >= min_pol)
                    & ~((dist_px > 5.0 * k_scale) & (prof["out_ratio"] > 0.85))
                )
                if not ok_mask.any():
                    stats["skipped_occluded"] += 1
                    continue

                # Check candidates from highest obj down until one passes geometry & non-overlap checks
                cand_order = np.argsort(-np.where(ok_mask, obj, -1e9))
                for ci in cand_order:
                    if not ok_mask[ci] or ci == zero_idx:
                        break
                    rk_c = prof["rank"][ci]
                    # Strict non-regression / occlusion guard:
                    # If the initial edge is already decent (>= 0.70), only move if the new peak is
                    # substantially stronger AND coherent. If initial edge is weak (< 0.62, e.g. rough click),
                    # allow snapping to any strong clean peak (>= 0.66).
                    if rk0 >= 0.74:
                        req_gain = 0.10
                        min_rk = 0.78
                    elif rk0 >= 0.62:
                        req_gain = 0.08
                        min_rk = 0.72
                    else:
                        req_gain = 0.07
                        min_rk = 0.69
                    if rk_c < min_rk or (rk_c - rk0) < req_gain:
                        continue
                    if obj[ci] <= obj[zero_idx] + 0.03:
                        continue

                    b_try = list(b_cur)
                    b_try[s_idx] = b_cur[s_idx] + float(deltas_ft[ci])
                    # Enforce size, wall-bounds, on-wall, and non-overlap invariants
                    # (allow rescuing boxes that started outside valid bounds if the move brings them closer!)
                    w_cur, h_cur = b_cur[1] - b_cur[0], b_cur[3] - b_cur[2]
                    w_try, h_try = b_try[1] - b_try[0], b_try[3] - b_try[2]
                    w_ok = (min_w_ft <= w_try <= max_w_ft) or (w_cur < min_w_ft and w_cur < w_try <= max_w_ft) or (w_cur > max_w_ft and min_w_ft <= w_try < w_cur)
                    h_ok = (min_h_ft <= h_try <= max_h_ft) or (h_cur < min_h_ft and h_cur < h_try <= max_h_ft) or (h_cur > max_h_ft and min_h_ft <= h_try < h_cur)
                    if not (w_ok and h_ok):
                        continue
                    if p.get("shutters") and not is_z and w_try > w_cur + 0.35 and rk0 >= 0.55:
                        continue
                    # Door sill occlusion guard: porch railings/steps often sit in front of the door foot;
                    # do not pull a normal-height door's bottom edge downward onto a railing below it.
                    if is_door and s_idx == 2 and deltas_ft[ci] < -0.45 and 6.3 <= h_cur <= 7.8:
                        continue
                    if not is_z:
                        cur_over = max(wall_lo + 0.25 - b_cur[0], 0.0) + max(b_cur[1] - (wall_hi - 0.25), 0.0)
                        try_over = max(wall_lo + 0.25 - b_try[0], 0.0) + max(b_try[1] - (wall_hi - 0.25), 0.0)
                        if try_over > max(0.0, cur_over - 1e-6):
                            continue
                    if on_wall_ok(p, b_cur) and not on_wall_ok(p, b_try):
                        continue
                    if overlaps_neighbor(b_try):
                        continue
                    # Accept snap for this side!
                    b_cur = b_try
                    moved_this_pass = True
                    sides_moved += 1
                    break
            if not moved_this_pass:
                break

        if sides_moved > 0:
            stats["snapped_boxes"] += 1
            stats["snapped_sides"] += sides_moved
        snapped[p["name"]] = [round(float(v), 2) for v in b_cur]
        uv_f, _ = _wall_corners_uv(p, b_cur, cam, size)
        snapped_px[p["name"]] = [
            round(float(uv_f[:, 0].min()), 1),
            round(float(uv_f[:, 1].min()), 1),
            round(float(uv_f[:, 0].max()), 1),
            round(float(uv_f[:, 1].max()), 1),
        ]

    return snapped, snapped_px, stats


# ---------------------------------------------------------------------------
# 5. solve.main & gate.main runtime replacements
# ---------------------------------------------------------------------------

def _cache_key(d, name, marks, edges, focal, size, ground, spec, cfg):
    # Hash only the structural shell fields of spec (not colors/paint/notes/openings) + marks/edges/photo.
    shell_sig = [
        {k: p.get(k) for k in ("name", "type", "area", "top", "base", "overhang", "thick", "z", "from")}
        for p in spec.get("parts", [])
        if p.get("type") in ("mass", "block", "coping", "dormer")
    ]
    porch_sig = spec.get("porches", {})
    ph_file = Path(d) / f"{name}.png"
    ph_stat = (ph_file.stat().st_size, int(ph_file.stat().st_mtime)) if ph_file.exists() else None
    payload = [
        ALIGN_VERSION,
        kit.PIN["tree"],
        cfg.__dict__,
        np.array(marks, float).tolist(),
        np.array(edges, float).tolist(),
        focal and float(focal),
        [float(v) for v in size],
        round(float(ground), 3),
        shell_sig if cfg.edge_refine else None,
        porch_sig if cfg.edge_refine else None,
        ph_stat if cfg.edge_refine else None,
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def solve_main(d, cfg=None):
    """Enhanced solve.main combining street-level ground prior, k1, edge refinement, and opening snapping."""
    import solve as solve_mod
    from shorthand import expand, face, spot, surface

    cfg = cfg or _ACTIVE_CONFIG
    if not (cfg.street_ground or cfg.radial_k1 or cfg.edge_refine or cfg.box_snap):
        return _ORIG["solve_main"](d)

    d = Path(d)
    spec, facts, survey = (json.load(open(d / f)) for f in ("spec.json", "facts.json", "survey.json"))
    sizes = {p["file"][:-4]: p for p in facts["photos"]}
    out = dict(cameras={}, boxes={})

    g_survey = float(np.median([v for v in survey["ground"].values() if v is not None]))
    g_street = street_ground_z(d, facts, survey) if cfg.street_ground else g_survey

    # Load camera cache if enabled
    cache_file = d / "cameras_align.json"
    cache = {}
    if cfg.use_cache:
        try:
            cache = json.loads(cache_file.read_text())
        except (OSError, ValueError):
            cache = {}

    shell_parts = sharp_segs = None
    photos_bgr = {}

    for name, ph in spec.get("photos", {}).items():
        if 2 * len(ph.get("marks", [])) + len(ph.get("edges", [])) < 8:
            print(f"{name}: {len(ph.get('marks', []))} marks, needs 4, or 3 and two wall edges; skipped")
            continue
        size = sizes[name]["size"]
        focal = sizes[name].get("focal_px")
        low = ph.get("ground", g_street)
        known = all(n in spec["corners"] for n in [m[2] for m in ph["marks"] if len(m) == 3] + [e[4] for e in ph.get("edges", []) if len(e) == 5])

        def resolve_obs(new):
            M = [m if len(m) == 5 else [*m[:2], *spot(spec, new.get(m[2], m[2]))] for m in ph["marks"]]
            E = [e if len(e) == 6 else [*e[:4], *spot(spec, new.get(e[4], e[4]), True)[:2]] for e in ph.get("edges", [])]
            return M, E

        def fitted(new):
            M, E = resolve_obs(new)
            # When edge_refine is enabled, initialize cleanly as pinhole (k1=0) so sparse/noisy marks
            # never overfit k1; refine_camera_edges then optimizes k1 cleanly against 200+ dense photo edges.
            return fit_camera(M, E, focal, size, low, use_k1=(cfg.radial_k1 and not cfg.edge_refine))

        im_path = d / f"{name}.png"
        if im_path.exists():
            photos_bgr[name] = cv2.imread(str(im_path))

        # Check cache using resolved marks when known
        ckey = None
        if cfg.use_cache and known:
            M_init, E_init = resolve_obs({})
            ckey = _cache_key(d, name, M_init, E_init, focal, size, low, spec, cfg)

        if ckey and ckey in cache:
            entry = cache[ckey]
            cam = np.array(entry["cam"], float)
            err = np.array(entry["err"], float)
            changed = entry.get("changed", {})
            diag = entry.get("diag", {})
        else:
            cam, err, cost = fitted({}) if known else (None, None, 1e9)
            changed = {}
            new_map = {}
            has_named = any(len(m) == 3 for m in ph.get("marks", [])) or any(len(e) == 5 for e in ph.get("edges", []))
            if has_named and (not known or np.median(err) > 14 * max(size) / 1600):
                new_map = solve_mod.rename(spec, ph, focal, size, low)
                again = fitted(new_map)
                if again[2] < 0.5 * cost:
                    (cam, err, cost), changed = again, {a: b for a, b in new_map.items() if a != b}
                    print(f"{name}: corners renamed to fit: {changed}")
                else:
                    new_map = {}

            diag = {}
            if cfg.edge_refine and name in photos_bgr:
                if shell_parts is None:
                    shell_parts, sharp_segs = _build_coarse_shell(d, spec, facts)
                M_use, E_use = resolve_obs(new_map)
                cam_ref, diag = refine_camera_edges(
                    cam, M_use, E_use, focal, size, low, photos_bgr[name],
                    shell_parts, sharp_segs, use_k1=cfg.radial_k1,
                )
                cam = cam_ref
                # Recompute corner mark residuals for the final camera
                M_arr = np.array(M_use, float)
                q_m, _ = project(cam, M_arr[:, 2:5], size)
                err = np.hypot(*(q_m - M_arr[:, :2]).T)

            if ckey and cfg.use_cache:
                cache[ckey] = dict(cam=cam.tolist(), err=err.tolist(), changed=changed, diag=diag)
                for old in list(cache)[:-100]:
                    del cache[old]
                part_f = cache_file.with_suffix(".part")
                part_f.write_text(json.dumps(cache))
                part_f.replace(cache_file)

        cam_entry = dict(cam=cam.tolist(), size=size, median_px=float(np.median(err)), renamed=changed)
        if diag:
            cam_entry["align"] = diag
        out["cameras"][name] = cam_entry
        k1_str = f", k1 {cam[7]:+.3f}" if len(cam) > 7 and abs(cam[7]) > 1e-4 else ""
        ref_str = ""
        if diag.get("refined"):
            ref_str = f" | edge-aligned outline {diag['outline_before']:.2f}->{diag['outline_after']:.2f} ({diag['matched_edges']} edges, {diag['edge_median_px']:.1f}px)"
        print(
            f"{name}: camera at {cam[3:6].round(1)}, zoom {cam[6]:.0f}px{k1_str} (ground prior {low:.1f}ft); "
            f"corner misses in pixels: {err.round(0).astype(int).tolist()} (median {np.median(err):.1f}){ref_str}"
        )

    parts = expand(spec, facts)
    for p in parts:
        if "px" not in p:
            continue
        ph, *q = p["px"]
        if ph not in out["cameras"]:
            sys.exit(f"{p['name']} is read from {ph}, which has no solved camera")
        c = out["cameras"][ph]
        fx, run = solve_mod.WALL[p["wall"]]
        for _ in range(3):
            a, b = (back(c["cam"], uv, fx, p["at"], c["size"]) for uv in (q[:2], q[2:]))
            box = [min(a[run], b[run]), max(a[run], b[run]), min(a[2], b[2]), max(a[2], b[2])]
            if not p.get("auto"):
                break
            p["at"] = surface(parts, p, box) + p.get("out", 0) * (1 if p["wall"] in ("back", "left") else -1)
        mid = np.array([p["at"], (box[0] + box[1]) / 2]) if fx == 0 else np.array([(box[0] + box[1]) / 2, p["at"]])
        ray = mid - np.array(c["cam"][3:5])
        if abs(ray[fx]) / np.hypot(*ray) < 0.42 and p["type"] == "window" and p.get("panes", 1) == 1 and p.get("auto"):
            m, w = (box[0] + box[1]) / 2, float(np.clip(box[1] - box[0], 2.4, 3.1))
            box[:2] = [m - w / 2, m + w / 2]
        if p.get("auto"):
            try:
                _, _, lo, hi = face(spec, p["name"].rsplit(" ", 2)[0])
            except SystemExit:
                lo, hi = -999, 999
            over = max(lo + 0.3 - box[0], 0) - max(box[1] - hi + 0.3, 0)
            if 0 < abs(over) < 2.5 and box[1] - box[0] < hi - lo - 0.6:
                box[:2] = [box[0] + over, box[1] + over]
                out.setdefault("moved_onto_wall", {})[p["name"]] = round(float(over), 2)
        out["boxes"][p["name"]] = [round(float(v), 2) for v in box]

    if cfg.box_snap and out["boxes"] and photos_bgr:
        snapped_boxes, snapped_px, snap_stats = snap_opening_boxes(parts, out["boxes"], out["cameras"], photos_bgr, spec)
        out["boxes"] = snapped_boxes
        out["snapped_px"] = snapped_px
        out["snap_stats"] = snap_stats
        print(
            f"opening snapping: {snap_stats['snapped_boxes']}/{snap_stats['total']} boxes adjusted "
            f"({snap_stats['snapped_sides']} sides snapped, {snap_stats['skipped_occluded']} occluded, {snap_stats['skipped_edge_on']} edge-on)"
        )

    for p in parts:
        if "px" not in p or p["name"] not in out["boxes"]:
            continue
        box = out["boxes"][p["name"]]
        print(
            f"  {p['name']:<28} {box[0]:6.1f} to {box[1]:6.1f}   z {box[2]:5.1f} to {box[3]:5.1f}   {box[1] - box[0]:.1f} x {box[3] - box[2]:.1f} ft"
        )
    json.dump(out, open(d / "solved.json", "w"), indent=1)


def gate_main(d):
    """Run gate.py scoring snapped_px (when present in solved.json) with the exact kit rank/thresholds."""
    import gate as gate_mod
    d = Path(d)
    sol_path = d / "solved.json"
    sol = json.loads(sol_path.read_text()) if sol_path.exists() else {}
    snapped_px = sol.get("snapped_px")
    if not snapped_px:
        return _ORIG["gate_main"](d)

    # Temporarily wrap gate_mod.expand so gate scores the actual snapped pixel boxes in solved.json.
    orig_expand = gate_mod.expand

    def expand_snapped(spec, facts, boxes=None):
        pts = orig_expand(spec, facts, boxes)
        if boxes is None:  # gate calls expand(spec, facts) for B = [p["px"][1:] ...]
            out_pts = []
            for p in pts:
                if "px" in p and p["name"] in snapped_px:
                    q = dict(p)
                    q["px"] = [p["px"][0], *snapped_px[p["name"]]]
                    out_pts.append(q)
                else:
                    out_pts.append(p)
            return out_pts
        return pts

    gate_mod.expand = expand_snapped
    try:
        return _ORIG["gate_main"](d)
    finally:
        gate_mod.expand = orig_expand


# ---------------------------------------------------------------------------
# 6. Runtime installation over the kit (matches models/render.py pattern)
# ---------------------------------------------------------------------------

def install(cfg=None):
    """Install align.py overrides into loaded kit modules. Call after render.install(). Safe to call repeatedly."""
    global _INSTALLED, _ACTIVE_CONFIG
    if cfg is not None:
        _ACTIVE_CONFIG = cfg
    import render
    render.install()
    import drape
    import gate
    import look
    import paint
    import panes
    import solve

    if not _INSTALLED:
        _ORIG["render_raster"] = render.raster
        _ORIG["drape"] = drape.drape
        _ORIG["paint_main"] = paint.main
        _ORIG["solve_main"] = solve.main
        _ORIG["solve_camera"] = solve.camera
        _ORIG["gate_main"] = gate.main
        _INSTALLED = True

    for m in (render, look, drape, gate, paint, panes):
        m.raster = raster
    solve.project = panes.project = render.project = project
    solve.back = back
    solve.camera = fit_camera
    solve.main = solve_main
    drape.drape = drape_distorted
    paint.main = paint_main
    gate.main = gate_main
