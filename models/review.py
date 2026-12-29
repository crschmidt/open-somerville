#!/usr/bin/env python3
"""One picture and one page of numbers for a built model. model.py finish ends with this. PY is sources/models/venv/bin/python.

    PY models/review.py ROW [--quick]      writes review.png and prints the summary. --quick leaves out the laser scores

review.png: the photo with the model's edges in red and the openings (green measured, red guessed) on top, then the model
from four sides and the photo painted on it, then windows and colors. Open a picture of its own only for a closer look.
"""
import json
import sys

import cv2
import numpy as np

import kit

WIDE = 1560  # larger pictures are shrunk when an agent views them


def level(cells, wide=WIDE, most=720):
    """Pictures side by side at one height, filling the width."""
    h = min(most, int((wide - 6 * (len(cells) - 1)) / sum(c.shape[1] / c.shape[0] for c in cells)))
    out = np.full((h, wide, 3), 255, np.uint8)
    x = 0
    for c in cells:
        w = min(wide - x, int(c.shape[1] * h / c.shape[0]))
        out[:, x:x + w] = cv2.resize(c, (w, h), interpolation=cv2.INTER_AREA)
        x += w + 6
    return out


def picture(d):
    im = {n: cv2.imread(str(d / f"{n}.png")) for n in ("compare", "openings", "views", "drape", "windows", "paint")}
    rows = []
    if im["compare"] is not None:
        first = im["compare"][:im["compare"].shape[0] // max(1, len(json.loads((d / "solved.json").read_text())["cameras"]))]
        w = first.shape[1] // 3  # photo, edges on the photo, model
        front = [first[:, w:2 * w]] + ([im["openings"]] if im["openings"] is not None else [first[:, 2 * w:]])
        if first.shape[0] > w:  # a tall photo leaves room for the model itself
            front.insert(1, first[:, 2 * w:])
        rows.append(level(front))
    if im["views"] is not None:
        rows.append(level([im["views"]] + ([im["drape"]] if im["drape"] is not None else [])))
    small = [im[n] for n in ("windows", "paint") if im[n] is not None]
    if small:
        rows.append(level(small[:1], most=360))
    if not rows:
        return
    cv2.imwrite(str(d / "review.png"), np.vstack([q for r in rows for q in (r, np.full((6, WIDE, 3), 255, np.uint8))]))


def main(row, quick=False):
    d = kit.WORK / row
    load = lambda n: json.loads((d / n).read_text()) if (d / n).exists() else {}  # noqa: E731
    picture(d)
    check, gate, solved = load("check.json"), load("gate.json"), load("solved.json")
    print("SUMMARY")
    m, a = check["model"], check["first_floor"]
    print(f"  roof labeled building: {m['median_ft']} ft off at the median, {m['within_1ft']:.1%} within 1 ft, {m['over_3ft']:.1%} over 3 ft, {m['covered']:.0%} covered")
    print(f"  first floor: model {a['model_sqft']} sq ft, assessor {a['assessor_sqft']} (enclosed porches are extra)")
    for name, c in solved.get("cameras", {}).items():
        print(f"  {name}: corners {c['median_px']:.1f} px off, eye at x {c['cam'][3]:.0f}, y {c['cam'][4]:.0f}, z {c['cam'][5]:.1f}")
    print("  gate: " + ("pass" if gate["pass"] else "STOP, " + "; ".join(gate["why"]))
          + "".join(f", {k.replace('_', ' ')} {gate[k]}" for k in ("outline", "boxes", "door_ft", "sill_ft") if gate.get(k) is not None))
    for k in ("off_the_wall", "odd_size", "buried"):
        if gate.get(k):
            print(f"  {k.replace('_', ' ')}: {', '.join(gate[k])}")
    if not quick:
        import laser
        laser.score(row)
    print(f"Look at {d}/review.png. Larger: compare, openings, drape, views, windows, paint .png beside it.")


if __name__ == "__main__":
    a = [v for v in sys.argv[1:] if v != "--quick"]
    if len(a) != 1:
        sys.exit(__doc__)
    main(a[0], "--quick" in sys.argv)
