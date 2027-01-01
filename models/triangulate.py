#!/usr/bin/env python3
"""Multi-view 3D ray triangulation and cross-camera opening reprojection check.

    PY models/triangulate.py DIR photo-0:u0,v0 photo-1:u1,v1 [photo-2:u2,v2 ...]
    PY models/triangulate.py DIR --check-openings

Uses the calibrated cameras in DIR/solved.json (including optional radial distortion k1) to:
1. Intersect rays from 2+ views into exact building-frame feet (x, y, z), printing ray miss
   in feet and pixel reprojection error per view. Ideal for chamfered bay corners, porch
   columns, recessed entries, and yard fences where LiDAR is sparse.
2. Reproject every solved 3D opening into all other unoccluded solved cameras and score its
   projected edges with gate.rank(), catching wrong-plane openings, neighbor windows, and
   phantom doors with zero LLM tokens.
"""
import json
import pickle
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402

sys.path.insert(0, str(kit.SCRIPTS))


def ray(cam_entry, u, v):
    """Return (origin, unit_dir) in building feet for pixel (u, v) in a solved camera."""
    import solve
    c = np.asarray(cam_entry["cam"], float)
    R = cv2.Rodrigues(c[:3])[0]
    o = c[3:6]
    f = float(c[6])
    k1 = float(c[7]) if len(c) > 7 else 0.0
    W, H = cam_entry["size"]
    if k1 != 0.0 and hasattr(solve, "undistort_xy"):
        xn, yn = solve.undistort_xy(c, float(u), float(v), (W, H))
        xn, yn = float(xn), float(yn)
    else:
        xn, yn = (u - W / 2.0) / f, (v - H / 2.0) / f
    d_cam = np.array([xn, yn, 1.0], float)
    d = R.T @ d_cam
    d /= np.linalg.norm(d)
    return o, d


def triangulate_rays(rays):
    """Least-squares 3D intersection of >= 2 (origin, unit_dir) rays. Returns (X, rms_ft, per_ray_ft)."""
    A = np.zeros((3, 3), float)
    b = np.zeros(3, float)
    I = np.eye(3)
    for o, d in rays:
        P = I - np.outer(d, d)
        A += P
        b += P @ o
    X = np.linalg.solve(A, b)
    dists = [float(np.linalg.norm((X - o) - np.dot(X - o, d) * d)) for o, d in rays]
    return X, float(np.sqrt(np.mean(np.square(dists)))), dists


def triangulate_cli(d, obs_args):
    import solve
    d = Path(d)
    cams = json.loads((d / "solved.json").read_text())["cameras"]
    obs = []
    for item in obs_args:
        if ":" not in item or "," not in item:
            sys.exit(f"Expected photo-N:u,v, got {item!r}")
        name, uv = item.split(":", 1)
        u, v = map(float, uv.split(",", 1))
        if name not in cams:
            sys.exit(f"Camera {name!r} not in {d / 'solved.json'} (have: {', '.join(cams)})")
        obs.append((name, u, v, ray(cams[name], u, v)))
    if len(obs) < 2:
        sys.exit("Need at least two photo-N:u,v observations to triangulate.")
    X, rms_ft, dists = triangulate_rays([o[3] for o in obs])
    print(f"3D point: x={X[0]:.2f}, y={X[1]:.2f}, z={X[2]:.2f} ft  (ray RMS miss {rms_ft:.2f} ft)")
    for (name, u, v, _), dist in zip(obs, dists):
        uv_hat, z = solve.project(cams[name]["cam"], X[None], cams[name]["size"])
        px_err = float(np.hypot(uv_hat[0, 0] - u, uv_hat[0, 1] - v))
        print(f"  {name}: ({u:.1f}, {v:.1f}) -> proj ({uv_hat[0, 0]:.1f}, {uv_hat[0, 1]:.1f})  {px_err:.1f} px, {dist:.2f} ft from ray (depth {z[0]:.1f} ft)")
    if rms_ft > 1.0:
        print("  << WARNING: rays miss by >1.0 ft — check that both clicks mark the exact same 3D corner.")
    return X


def _opening_corners_3d(p, b):
    """Return (4x3 corners, unit outward normal) in building feet for an opening p with box b."""
    from shorthand import SIDE
    u0, u1, z0, z1 = b
    if "turn" in p:
        tx, ty, deg = p["turn"]
        rad = np.radians(deg)
        c, s = np.cos(rad), np.sin(rad)
        ax, sg = SIDE[p["wall"]]
        pts_local = (
            [(p["at"], u, z) for u, z in ((u0, z0), (u1, z0), (u1, z1), (u0, z1))]
            if ax == 0
            else [(u, p["at"], z) for u, z in ((u0, z0), (u1, z0), (u1, z1), (u0, z1))]
        )
        C = np.array([[tx + c * x - s * y, ty + s * x + c * y, z] for x, y, z in pts_local], float)
        n_loc = np.array([sg, 0.0, 0.0] if ax == 0 else [0.0, sg, 0.0], float)
        n = np.array([c * n_loc[0] - s * n_loc[1], s * n_loc[0] + c * n_loc[1], 0.0], float)
        return C, n
    ax, sg = SIDE[p["wall"]]
    if ax == 0:
        C = np.array([[p["at"], u0, z0], [p["at"], u1, z0], [p["at"], u1, z1], [p["at"], u0, z1]], float)
        n = np.array([sg, 0.0, 0.0], float)
    else:
        C = np.array([[u0, p["at"], z0], [u1, p["at"], z0], [u1, p["at"], z1], [u0, p["at"], z1]], float)
        n = np.array([0.0, sg, 0.0], float)
    return C, n


def multiview_check(d, threshold=0.35):
    """Reproject solved 3D openings into all other unoccluded cameras and flag low edge alignment."""
    import gate
    import render
    import solve
    from shorthand import expand

    d = Path(d)
    solved = json.loads((d / "solved.json").read_text()) if (d / "solved.json").is_file() else {}
    cams = solved.get("cameras", {})
    if len(cams) < 2 or not (d / "parts.pkl").is_file():
        return []
    spec = json.loads((d / "spec.json").read_text())
    facts = json.loads((d / "facts.json").read_text())
    parts = expand(spec, facts, solved.get("boxes", {}))
    data = pickle.load(open(d / "parts.pkl", "rb"))
    P, colors = data["parts"], data["colors"]

    cam_data = {}
    for name, cam in cams.items():
        im = cv2.imread(str(d / f"{name}.png"))
        if im is None:
            continue
        _, Z, _, _ = render.raster(P, colors, cam=cam, size=tuple(cam["size"]), depth=True)
        cam_data[name] = (cam, gate.slope(im), Z)

    issues = []
    for p in parts:
        if p["type"] not in ("window", "door") or p.get("hidden"):
            continue
        b = p.get("box") or solved.get("boxes", {}).get(p["name"])
        if not b:
            continue
        src_cam = p["px"][0] if isinstance(p.get("px"), list) and p["px"] else None
        C, normal = _opening_corners_3d(p, b)
        center = C.mean(0)
        for cname, (cam, slopes, Z) in cam_data.items():
            if cname == src_cam:
                continue
            eye = np.asarray(cam["cam"][3:6], float)
            view_dir = eye - center
            view_dir /= np.linalg.norm(view_dir) + 1e-9
            if float(np.dot(normal, view_dir)) < 0.30:  # back-facing or steep grazing angle
                continue
            W, H = cam["size"]
            pts3d = np.vstack([C, center[None]])
            uv, depth = solve.project(cam["cam"], pts3d, (W, H))
            if (depth <= 5.0).any() or (uv[:, 0] < 20).any() or (uv[:, 0] > W - 20).any() or (uv[:, 1] < 20).any() or (uv[:, 1] > H - 20).any():
                continue
            # Visibility check against rendered model depth buffer (unoccluded by own walls/porch)
            xi = np.clip(np.round(uv[:, 0]).astype(int), 0, W - 1)
            yi = np.clip(np.round(uv[:, 1]).astype(int), 0, H - 1)
            z_buf = Z[yi, xi]
            if (depth - z_buf > 1.5).sum() >= 2:  # occluded by another part of the model
                continue
            q = uv[:4]
            edge_scores = []
            for a, b_pt in zip(q, np.roll(q, -1, 0)):
                if np.hypot(*(b_pt - a)) < 8.0:
                    continue
                n2 = np.array([b_pt[1] - a[1], a[0] - b_pt[0]])
                t = np.linspace(0.15, 0.85, 11)[:, None]
                edge_scores.append(float(gate.rank(slopes, a * (1 - t) + b_pt * t, np.tile(n2 / (np.hypot(*n2) + 1e-9), (11, 1))).mean()))
            if len(edge_scores) >= 3:
                score = float(np.mean(edge_scores))
                if score < threshold:
                    issues.append(f"multi-view check: '{p['name']}' scores only {score:.2f} in {cname} (possible wrong wall plane or phantom opening)")
    return issues


if __name__ == "__main__":
    kit.ready()
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    folder = sys.argv[1]
    if not Path(folder).exists() and (kit.WORK / folder).is_dir():
        folder = str(kit.WORK / folder)
    if sys.argv[2] == "--check-openings":
        bad = multiview_check(folder)
        print("\n".join(bad) if bad else "Multi-view opening check: OK")
    else:
        triangulate_cli(folder, sys.argv[2:])
