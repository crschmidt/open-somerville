#!/usr/bin/env python3
"""The lot line around a house, for placing fences and yard walls. PY is sources/models/venv/bin/python.

    PY models/lot.py ROW        its corners in the house's feet, the ground there, and lot.png: the line drawn on the photo

The line is the state's parcel map, in inputs/parcels.zip. Most front fences stand on it or just inside it, but it can be
a foot or two off, and the photo decides. On lot.png the red line is the ground and the yellow one is 3 ft up. The labels
are x,y. A line that is plainly off from the fence's foot moves the fence, not the camera.
"""
import io
import json
import sys
import zipfile

import cv2
import numpy as np

import kit

NAME = "L3_SHP_M274_Somerville/M274TaxPar_CY25_FY25."


def rings(facts):
    """The outlines of the house's lot, in its own frame."""
    import shapefile
    with zipfile.ZipFile(kit.ROOT / "inputs/parcels.zip") as z:
        part = {k: io.BytesIO(z.read(NAME + k)) for k in ("shp", "shx", "dbf")}
    a = np.radians(facts["frame"]["x_axis_deg"])
    turn = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    out = []
    for r in shapefile.Reader(**part).iterShapeRecords():
        if r.record["LOC_ID"] == facts["lot"]:
            q = (np.array(r.shape.points) * 3937 / 1200 - facts["frame"]["origin"]) @ turn.T
            out += [q[i:j] for i, j in zip(r.shape.parts, [*r.shape.parts[1:], len(q)])]
    return out


def main(row):
    d = kit.WORK / row
    facts = json.loads((d / "facts.json").read_text())
    lots = rings(facts) if facts.get("lot") else []
    if not lots:
        sys.exit("No lot is known for this building. Place the fence by the photo alone.")
    P = np.load(d / "points.npy")
    G = P[P[:, 3] == 2][:, :3]

    def ground(q):
        near = G[np.hypot(*(G[:, :2] - q).T) < 3]
        return float(np.median(near[:, 2])) if len(near) else None
    for q in lots:
        q = q[np.r_[True, np.hypot(*np.diff(q, axis=0).T) > 0.3]]
        far = np.hypot(*q.T) > 120
        if far.any():
            print(f"A large lot: {far.sum()} of its {len(q)} corners are over 120 ft away and not listed.")
            q = q[~far]
        print("Lot line, x,y and ground z:", "  ".join(f"{x:.1f},{y:.1f} ({'unknown' if (z := ground((x, y))) is None else f'{z:.1f}'})" for x, y in q))
    front = min(facts["footprint"][0], key=lambda c: c[0])[0]
    print(f"The house's outline starts at x {front:.1f}. The street side is the lot line with the lowest x.")
    f = d / "solved.json"
    cams = json.loads(f.read_text())["cameras"] if f.exists() else {}
    if "photo-0" not in cams:
        return print("No camera yet, so no picture. Run this again after model.py apply.")
    import align
    align.install()
    from photo import label, load
    from solve import project
    cam = cams["photo-0"]
    _, im, _ = load(row, "photo-0")
    im = cv2.resize(im, tuple(cam["size"]), interpolation=cv2.INTER_AREA)
    W, H = cam["size"]
    for q in lots:
        last = None
        for A, B in zip(q[:-1], q[1:]):
            L = np.hypot(*(B - A))
            for t in np.arange(0, L, 1.0) if L > 0.3 else ():
                xy = A + (B - A) * t / L
                z = ground(xy)
                if z is None:
                    last = None
                    continue
                uv, depth = project(cam["cam"], np.array([[*xy, z], [*xy, z + 3]]), cam["size"])
                here = uv.astype(int) if (depth > 1).all() and (abs(uv) < 6000).all() else None
                if here is not None and last is not None:
                    cv2.line(im, tuple(map(int, last[0])), tuple(map(int, here[0])), (0, 0, 255), 2, cv2.LINE_AA)
                    cv2.line(im, tuple(map(int, last[1])), tuple(map(int, here[1])), (0, 255, 255), 2, cv2.LINE_AA)
                if here is not None and int(t) % 5 == 0 and 0 < here[0][0] < W - 60 and 12 < here[0][1] < H:
                    cv2.line(im, tuple(map(int, here[0])), tuple(map(int, here[1])), (255, 255, 0), 1, cv2.LINE_AA)
                    label(im, f"{xy[0]:.0f},{xy[1]:.0f}", tuple(map(int, here[0])))
                last = here
    cv2.imwrite(str(d / "lot.png"), im)
    print(d / "lot.png")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    kit.ready()
    sys.path.insert(1, str(kit.SCRIPTS))
    main(sys.argv[1])
