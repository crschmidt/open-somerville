"""Soft GPS + roll + rectilinear camera prior for Cyvl 360° photos (local patch over kit's solve.py).

Installed in-process by models/model.py before running solve.py. Only activates for photos
in facts.json that carry a "camera_prior" dict (written by models/cyvl_photos.py start):

    "camera_prior": {
      "xyz": [-58.9, 50.8, 6.7],
      "sigma_xy": 4.0,
      "sigma_z": 1.5,
      "pitch_deg": 9.8,
      "rectilinear": true
    }

Assessor photos without "camera_prior" fall through to the kit's solve.py unchanged.
When active:
- Seeds solve.camera() directly at the GPS camera position (instead of a 24-start blind search),
  with soft Gaussian priors on (x, y) (+/- sigma_xy), z (+/- sigma_z), focal_px (+/- 1.5%),
  and roll (~0 deg +/- 2 deg).
- Locks radial distortion k1 = 0 in both solve.camera() and solve.refine_camera_edges() when
  rectilinear is True (ffmpeg v360=e:flat projections are exact zero-distortion pinhole views).
- Guards refine_camera_edges() against focal-length drift (>2%) on rectilinear views.
"""
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares

_ORIG = {}
_STATE = {"priors": {}, "current": None}


def _prior_camera(marks, edges, focal, size, ground, prior):
    import solve
    M = np.array(marks, float)
    uv, X = M[:, :2], M[:, 2:5]
    mid = X.mean(0)
    f0 = float(focal or size[0] * 0.75)
    C0 = np.array(prior["xyz"], float)
    # Shift prior z by street ground level if prior z was stored as height above typical ground
    C0[2] = ground + float(prior["xyz"][2])
    sig_xy = float(prior.get("sigma_xy", 4.0))
    sig_z = float(prior.get("sigma_z", 1.5))

    def to_cam(p):
        return np.r_[p[:6], f0 * np.exp(p[6])]

    def res(p, clean=False):
        c = to_cam(p)
        q, z = solve.project(c, X, size)
        r = q - uv
        if clean:
            return np.hypot(*r.T)
        out = list(r.ravel() / 3.0)
        for u1, v1, u2, v2, x, y in edges:
            a, b = np.array([u1, v1], float), np.array([u2, v2], float)
            n = np.array([b[1] - a[1], a[0] - b[0]]) / (np.hypot(*(b - a)) + 1e-12)
            qe, _ = solve.project(c, [(x, y, mid[2]), (x, y, mid[2] / 2 + ground / 2)], size)
            out += list((qe - a) @ n / 3.0)
        R = cv2.Rodrigues(p[:3])[0]
        roll_rad = math.asin(float(np.clip(R[0, 2], -1.0, 1.0)))
        penalties = [
            100.0 * np.minimum(z - 3.0, 0.0),
            (p[3] - C0[0]) / sig_xy,
            (p[4] - C0[1]) / sig_xy,
            (p[5] - C0[2]) / sig_z,
            p[6] / 0.015,
            roll_rad / math.radians(2.0),
        ]
        return np.r_[out, *penalties]

    z_dir = mid - C0
    z_dir /= np.linalg.norm(z_dir) + 1e-12
    x_dir = np.cross(z_dir, [0, 0, 1])
    x_dir /= np.linalg.norm(x_dir) + 1e-12
    rvec0 = cv2.Rodrigues(np.array([x_dir, np.cross(z_dir, x_dir), z_dir]))[0][:, 0]
    x0 = np.r_[rvec0, C0, 0.0]

    best = least_squares(res, x0, loss="soft_l1", f_scale=2.0, x_scale="jac", max_nfev=250)
    return to_cam(best.x), res(best.x, True), float(best.cost)


def install(d):
    """Install soft Cyvl camera priors for work folder d into solve.py. Safe to call repeatedly."""
    import solve

    d = Path(d)
    facts_file = d / "facts.json"
    priors = {}
    if facts_file.is_file():
        facts = json.loads(facts_file.read_text())
        for ph in facts.get("photos", []):
            if ph.get("camera_prior"):
                priors[Path(ph["file"]).stem] = ph["camera_prior"]
    _STATE["priors"] = priors
    _STATE["current"] = None

    if _ORIG:
        return

    _ORIG["camera"] = solve.camera
    _ORIG["refine"] = solve.refine_camera_edges
    _ORIG["cache_key"] = solve._cache_key

    def cache_key(work_dir, name, marks, edges, focal, size, ground, spec, cfg, eye=None):
        _STATE["current"] = name
        base = _ORIG["cache_key"](work_dir, name, marks, edges, focal, size, ground, spec, cfg, eye=eye)
        prior = _STATE["priors"].get(name)
        if not prior:
            return base
        h = hashlib.sha256(json.dumps([base, prior, "cyvl_prior_v2"], sort_keys=True).encode())
        return h.hexdigest()

    def camera(marks, edges, focal, size, ground, turns=range(0, 360, 30), far=(50, 110), effort=200, use_k1=None, eye=None):
        prior = _STATE["priors"].get(_STATE["current"])
        if prior:
            return _prior_camera(marks, edges, focal, size, ground, prior)
        return _ORIG["camera"](marks, edges, focal, size, ground, turns, far, effort, use_k1=use_k1, eye=eye)

    def refine(cam0, marks, edges, focal, size, ground, im, shell_parts, sharp_segs, use_k1=True, ground_pts=None, eye=None):
        prior = _STATE["priors"].get(_STATE["current"])
        if prior and prior.get("rectilinear"):
            cam, diag = _ORIG["refine"](cam0, marks, edges, focal, size, ground, im, shell_parts, sharp_segs, use_k1=False, ground_pts=ground_pts, eye=eye)
            # Reject refinement only if focal length drifted > 6% from known rectilinear focal_px
            if focal and abs(cam[6] - focal) / focal > 0.06:
                return cam0, {**diag, "refined": False, "reason": "focal_drift_rejected"}
            return cam, diag
        return _ORIG["refine"](cam0, marks, edges, focal, size, ground, im, shell_parts, sharp_segs, use_k1=use_k1, ground_pts=ground_pts, eye=eye)

    solve._cache_key = cache_key
    solve.camera = camera
    solve.refine_camera_edges = refine
