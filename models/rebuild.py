#!/usr/bin/env python3
"""Build models/glb/<row>.glb from models/specs/<row>.json alone. No photo, laser file or work folder is needed.

    python models/rebuild.py              # every model whose record, or the code that builds it, changed
    python models/rebuild.py 103050       # only these rows
    python models/rebuild.py --all        # every model again

Run python3 models/kit.py once first. tools/walk.py runs this before it packs the models. The GLBs are not checked in.

The builder is the kit's build.py, unedited, with the additions in builder.py. It reads a work folder, so each record keeps in "build" what that folder
had and the spec does not:
  boxes       each opening read from a photo, in feet on its wall: [from, to, bottom, top]
  footprint   the building's outline, in the record's frame
  neighbors   outlines within 45 ft, which decide where no window is guessed
  ground      the kit's smoothed ground: x and y as [first, last, count], and hundredths of a foot, a line for each x
"built" is the size the model came out when it was saved. A build that differs from it stops: the code or a library
changed the shape, and somebody should look before it is published.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from importlib.metadata import version
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import builder  # noqa: E402
import kit  # noqa: E402

SPECS, GLBS = kit.ROOT / "models/specs", kit.ROOT / "models/glb"
STAMP = GLBS / ".built.json"
FOOT = 0.3048006  # a US survey foot in meters, as the kit exports
LIBRARIES = ("numpy", "scipy", "shapely", "trimesh", "manifold3d", "mapbox_earcut")


def inputs(d):
    """What a record must keep of work folder d, so the model can be built without it."""
    sys.path.insert(1, str(kit.SCRIPTS))
    import build
    b, facts = builder.install(build).Building(d), json.loads((d / "facts.json").read_text())
    line = lambda v: [round(float(v[0]), 4), round(float(v[-1]), 4), len(v)]  # noqa: E731
    return dict(boxes=b.boxes, footprint=facts["footprint"], neighbors=facts["around"]["neighbors"],
                ground=dict(x=line(b.gx), y=line(b.gy), hundredths=[" ".join(map(str, r)) for r in np.round(b.gz * 100).astype(int).tolist()]))


def glb(record):
    """The model of one record, as the bytes of a GLB file."""
    sys.path.insert(1, str(kit.SCRIPTS))
    import build
    builder.install(build)
    # The saved ground is already smoothed. Its points are the builder's own grid, so they come back as they were.
    build.gaussian_filter = lambda z, *_: z
    saved = record["build"]
    g = saved["ground"]
    z = np.array([[int(v) for v in r.split()] for r in g["hundredths"]]) / 100
    x, y = np.meshgrid(np.linspace(*g["x"]), np.linspace(*g["y"]), indexing="ij")
    if z.shape != x.shape:
        raise SystemExit(f"Model {record['row']}: its ground is {z.shape}, not {x.shape}")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        np.save(d / "points.npy", np.c_[x.ravel(), y.ravel(), z.ravel(), np.full(z.size, 2), np.ones(z.size)])
        (d / "spec.json").write_text(json.dumps(record["spec"]))
        (d / "solved.json").write_text(json.dumps(dict(boxes=saved["boxes"])))
        (d / "facts.json").write_text(json.dumps(dict(footprint=saved["footprint"], around=dict(neighbors=saved["neighbors"]))))
        build.main(d)
        return (d / "model.glb").read_bytes()


def size(data):
    """Its box in feet and the area of each material in square feet, without the slab of ground."""
    import io
    import trimesh
    area, points = {}, []
    for m in trimesh.load(io.BytesIO(data), file_type="glb", process=False).dump():
        name = m.visual.material.name
        if name != "ground":
            area[name] = area.get(name, 0) + m.area / FOOT ** 2
            points.append(m.vertices / FOOT)
    p = np.vstack(points)
    x, y, z = p[:, 0], -p[:, 2], p[:, 1]  # glTF is y up
    return dict(box=[round(float(v), 2) for v in (x.min(), y.min(), z.min(), x.max(), y.max(), z.max())],
                sqft={k: round(float(v), 1) for k, v in sorted(area.items())})


def differs(was, now):
    """Why two sizes are not one shape, or nothing. Rounding, and other machines' arithmetic, stay well inside these limits."""
    if was["sqft"].keys() != now["sqft"].keys():
        return f"materials {sorted(was['sqft'])}, now {sorted(now['sqft'])}"
    if max(abs(a - b) for a, b in zip(was["box"], now["box"], strict=True)) > 0.05:
        return f"box {was['box']}, now {now['box']}"
    return "; ".join(f"{k} {a} sq ft, now {now['sqft'][k]}" for k, a in was["sqft"].items() if abs(a - now["sqft"][k]) > 0.5 + 0.005 * a)


def one(row):
    """Build one row's GLB. Returns (row, bytes, what is wrong)."""
    record = json.loads((SPECS / f"{row}.json").read_text())
    if "build" not in record or "built" not in record:
        return row, 0, "its record has no build inputs. Save it again with models/model.py save"
    with open(os.devnull, "w") as quiet:
        out, sys.stdout = sys.stdout, quiet
        try:
            data = glb(record)
        finally:
            sys.stdout = out
    if why := differs(record["built"], size(data)):
        return row, 0, f"it no longer builds as it was saved: {why}"
    part = GLBS / f"{row}.glb.part"
    part.write_bytes(data)
    part.replace(GLBS / f"{row}.glb")
    return row, len(data), ""


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("rows", nargs="*")
    a.add_argument("--all", action="store_true")
    a = a.parse_args()
    kit.ready()
    GLBS.mkdir(exist_ok=True)
    code = hashlib.sha256(json.dumps([kit.PIN["tree"], Path(__file__).read_text(), Path(builder.__file__).read_text(), sys.version, [version(n) for n in LIBRARIES]]).encode())
    want = {}
    for f in SPECS.glob("*.json"):
        key = code.copy()
        key.update(f.read_bytes())
        want[f.stem] = key.hexdigest()
    if unknown := set(a.rows) - want.keys():
        sys.exit(f"No record in models/specs/ for {', '.join(sorted(unknown))}.")
    have = json.loads(STAMP.read_text()) if STAMP.is_file() else {}
    fresh = {r for r in want if have.get(r) == want[r] and (GLBS / f"{r}.glb").is_file()}
    todo = sorted(a.rows or (want if a.all else want.keys() - fresh), key=int)
    have, wrong = {r: want[r] for r in fresh - set(todo)}, []
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1, len(todo) or 1)) as pool:
        for row, count, why in pool.map(one, todo):
            if why:
                wrong.append(f"Model {row}: {why}")
            else:
                have[row] = want[row]
    for f in GLBS.glob("*.glb"):  # of a record that is gone
        if f.stem not in want:
            f.unlink()
    STAMP.write_text(json.dumps(have, indent=1) + "\n")
    print(f"== {len(todo) - len(wrong)} models built from their records, {len(want) - len(todo)} left as they were", flush=True)
    if wrong:
        sys.exit("\n".join(wrong))


if __name__ == "__main__":
    main()
