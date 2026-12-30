#!/usr/bin/env python3
"""Build models/glb/<row>.glb from models/specs/<row>.json alone. No photo, laser file or work folder is needed.

    python models/rebuild.py              # every model whose record, or the code that builds it, changed
    python models/rebuild.py 103050       # only these rows
    python models/rebuild.py --all        # every model again

Run python3 models/kit.py once first. tools/walk.py runs this before it packs the models. The GLBs are not checked in.

The builder is the kit's build.py, unedited, called through the kit's rebuild.py. Each record keeps in "build" what the
work folder had and the spec does not (boxes, footprint, neighbors, ground), and in "built" the size the model came out
when it was saved. A build that differs from it stops so somebody looks before it is published.
"""
import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402

sys.path.insert(0, str(kit.SCRIPTS))

SPECS, GLBS = kit.ROOT / "models/specs", kit.ROOT / "models/glb"
STAMP = GLBS / ".built.json"
LIBRARIES = ("numpy", "scipy", "shapely", "trimesh", "manifold3d", "mapbox_earcut")


def _kit_rebuild():
    import rebuild
    return rebuild


def inputs(d):
    return _kit_rebuild().inputs(d)


def glb(record):
    return _kit_rebuild().glb(record)


def size(data):
    return _kit_rebuild().size(data)


def differs(was, now):
    return _kit_rebuild().differs(was, now)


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
    code = hashlib.sha256(json.dumps([kit.PIN["tree"], Path(__file__).read_text(), sys.version, [version(n) for n in LIBRARIES]]).encode())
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
