#!/usr/bin/env python3
"""A short text view of one model, so nobody has to read its long JSON.

  python3 models/brief.py <row>           what a reviewer needs: fit, colors, notes, openings, and one line per part
  python3 models/brief.py <row> --slips   only the slips that reviewers find most often

It reads the work folder's last build, or the saved record if there is none. It changes nothing. The slips are questions, not
faults: a house can have no trim, and its windows can sit at different heights. The photo decides.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent / "sources" / "models" / "work"
EDGE = re.compile(r"fascia|rake|eave|cornice|gutter|soffit|frieze", re.I)


def load(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def read(row, work=WORK):
    """The model's spec, opening boxes, fit and gate."""
    d = work / row
    saved = load(HERE / "specs" / f"{row}.json")
    if (d / "solved.json").is_file() and (d / "spec.json").is_file():
        solved = load(d / "solved.json")
        return dict(spec=load(d / "spec.json"), boxes=solved.get("boxes", {}), cameras=solved.get("cameras", {}),
                    gate=load(d / "gate.json"), check=load(d / "check.json"))
    if not saved:
        sys.exit(f"Row {row} has no build in {d} and no saved record.")
    return dict(spec=saved["spec"], boxes=saved.get("build", {}).get("boxes", {}), cameras=saved.get("cameras", {}),
                gate=saved.get("gate", {}), check=saved.get("check", {}))


def bounds(area):
    """x0, x1, y0, y1 of a box or an outline."""
    if not area:
        return None
    if isinstance(area[0], (list, tuple)):
        xs, ys = [p[0] for p in area], [p[1] for p in area]
        return min(xs), max(xs), min(ys), max(ys)
    return tuple(area[:4]) if len(area) >= 4 else None


def bare_roofs(spec):
    """Sloped or overhanging roofs with no fascia, rake or cornice part beside them."""
    parts = spec.get("parts", [])
    edges = [b for p in parts if p.get("type") in ("block", "coping") and EDGE.search(p.get("name", "")) and (b := bounds(p.get("area")))]
    bare = []
    for p in parts:
        b = bounds(p.get("area"))
        over = p.get("overhang") or 0
        if p.get("type") != "mass" or not b or not (max(over) if isinstance(over, list) else over):
            continue
        near = 2.5  # an edge part lies under the overhang, just outside the walls
        if not any(e[0] <= b[1] + near and e[1] >= b[0] - near and e[2] <= b[3] + near and e[3] >= b[2] - near for e in edges):
            bare.append(p["name"])
    return bare


def uneven(boxes):
    """Front windows on one floor, alike in height, whose heads differ. Steep side walls are left out: they are too rough."""
    front = [(n, b) for n, b in boxes.items() if re.match(r"front .*window", n)]
    out = []
    for i, (n, a) in enumerate(front):
        for m, b in front[i + 1:]:
            tall, short = max(a[3] - a[2], b[3] - b[2]), min(a[3] - a[2], b[3] - b[2])
            same_floor = min(a[3], b[3]) - max(a[2], b[2]) > short / 2
            if same_floor and tall - short < 1 and 0.5 < abs(a[3] - b[3]) < 2:
                out.append(f"{n} and {m}: heads {abs(a[3] - b[3]):.1f} ft apart")
    return out


def slips(spec, boxes):
    said = []
    if bare := bare_roofs(spec):
        said.append("Roofs with no fascia, rake or cornice part: " + ", ".join(bare) + ". Does the photo show white edges there?")
    if level := uneven(boxes):
        said.append("Front windows not level: " + "; ".join(level[:6]) + ("; and more" if len(level) > 6 else "") + ". Is the photo like that?")
    deck = [p["name"] for p in spec.get("parts", []) if p.get("type") == "block" and p.get("material") == "deck"
            and isinstance(p.get("z"), list) and isinstance(p["z"][0], (int, float)) and p["z"][0] > 8]
    if deck:
        said.append("Upper decks whose edge is deck-colored: " + ", ".join(deck) + ". Is that edge white in the photo?")
    return said


def num(v):
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(num(q) for q in v) + "]"
    return str(v)


def line(p):
    skip = ("type", "name", "from", "note")
    return f"{p.get('type')} | {p.get('name')} | {p.get('from', 'guess')} | " + " ".join(
        f"{k}={num(v) if not isinstance(v, dict) else json.dumps(v, separators=(',', ':'))}" for k, v in p.items() if k not in skip)


def brief(m):
    spec = m["spec"]
    out = [f"== {spec.get('title', '')}", "gate " + json.dumps(m["gate"]), "fit " + json.dumps(m["check"])]
    for name, c in m["cameras"].items():
        out.append(f"camera {name}: corners miss {c.get('median_px') or 0:.1f} px, eye {c.get('eye_ft')} ft")
    for key in ("material", "colors", "paint", "windows", "openings"):
        if spec.get(key):
            out.append(f"{key} " + json.dumps(spec[key], separators=(",", ":")))
    for key in ("notes", "unresolved"):
        out += [f"== {key}", *("- " + s for s in spec.get(key, []))]
    out.append("== opening sizes, feet along the wall and up")
    out += [f"{n}: {num([round(v, 1) for v in b])}" for n, b in m["boxes"].items()]
    out += ["== parts", *map(line, spec.get("parts", []))]
    return out


def main():
    args = [a for a in sys.argv[1:] if a != "--slips"]
    if len(args) != 1 or not args[0].isdigit():
        sys.exit(__doc__)
    m = read(args[0])
    if "--slips" not in sys.argv:
        print("\n".join(brief(m)))
    print("== common slips to check against the photo", *(slips(m["spec"], m["boxes"]) or ["none found"]), sep="\n")


if __name__ == "__main__":
    main()
