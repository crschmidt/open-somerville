#!/usr/bin/env python3
"""Model a Somerville building. WORKFLOW.md explains the steps. PY is sources/models/venv/bin/python.

    PY models/model.py start TARGET [the options of gather.py]     outline, laser, facts, photo, first draft, read.png
    PY models/model.py apply ROW --model ID --thinking LEVEL       your work/<row>/reading.json into the draft, then finish
    PY models/model.py finish ROW                                  camera, model, comparisons, scores, review.png
    PY models/model.py save ROW [--model ID --thinking LEVEL]      models/specs/<row>.json, and the GLB built from it
    PY models/model.py check                                       every saved record against data/

Use --by-hand in place of --model and --thinking if a person read the photo or changed spec.json.
The modeling is the Open Cambridge kit at the commit in kit.json, unedited. This file only calls it in order and writes
the saved record, because the kit's own save names Cambridge's assessor pages.
"""
import contextlib
import fnmatch
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import kit

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(kit.SCRIPTS))


def run(name, *args):
    """One kit script. Returns what it printed, and stops everything if it failed."""
    t = time.time()
    r = subprocess.run([sys.executable, str(kit.SCRIPTS / f"{name}.py"), *map(str, args)], capture_output=True, text=True,
                       env={**os.environ, "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"})
    out = (r.stdout + r.stderr).strip()
    if r.returncode:
        raise SystemExit(f"{name}.py stopped:\n{out}")
    return f"[{name} {time.time() - t:.0f} s]\n{out}\n"


def together(d, *names):
    with ThreadPoolExecutor(3) as pool:
        for out in pool.map(lambda n: run(n, d), names):
            print(out, flush=True)


def start(args):
    import gather
    sys.argv = ["gather.py", *args]
    d = gather.main()
    if d is None:
        return
    for name in ("survey", "draft"):
        print(run(name, d), flush=True)
    if json.loads((d / "facts.json").read_text())["photos"]:
        import photo
        run("sheet", d)
        photo.read_sheet(d)
        if not (d / "reading.json").exists():
            (d / "reading.json").write_text('{\n "pixels": "photo"\n}\n')
        print(f"Next: look at {d}/read.png and sketch-0.png, then fill in {d}/reading.json and keep its 'pixels' key. See the model-house skill.")
    else:
        print(f"No photo. The draft in {d}/spec.json has walls and roof only. See 'Without a photo' in WORKFLOW.md.")


def finish(row):
    d = kit.WORK / row
    built = run("solve", d), run("build", d)
    print(*built, sep="\n", flush=True)
    together(d, "look", "panes", "drape", "paint", "check")  # each reads the built model and writes its own files
    print(run("gate", d))
    import backs
    import review
    review.main(row)
    backs.main(row)
    if "watertight True" not in built[1]:
        print("The model is not watertight, and the gate does not check that. Find the part that only touches another and overlap or separate them.")


def in_sheet_pixels(d, r):
    """The kit reads marks and openings in the pixels of its own read.png. A reading says "photo" when it uses the photo's."""
    from sheet import shown
    unit = r.pop("pixels", "read.png")
    if unit not in ("photo", "read.png"):
        sys.exit('"pixels" in reading.json is "photo", or "read.png" for one made with the kit alone.')
    if unit == "read.png":
        return r
    name = r.get("photo", "photo-0") + ".png"
    size = next((p["size"] for p in json.loads((d / "facts.json").read_text())["photos"] if p["file"] == name), None)
    if not size:
        sys.exit(f"{name} is not one of this building's photos.")
    k = shown(*size)
    scale = lambda q: [v * k for v in q]  # noqa: E731
    for key, n in (("marks", 2), ("edges", 4)):
        r[key] = [[*scale(m[:n]), *m[n:]] for m in r.get(key, [])]
    for o in r.get("openings", []):
        o.update({kind: [scale(q) for q in o[kind]] for kind in ("px", "door") if kind in o})
    for o in r.get("bays", []) + r.get("dormers", []):
        o["px"] = scale(o["px"])
    return r


def named(d, r):
    """Let drop and set use * for several drafted parts, as part.py does. The kit takes exact names and skips others without a word."""
    if not r.get("drop") and not r.get("set"):
        return r
    import draft
    with contextlib.redirect_stdout(io.StringIO()):
        have = [p["name"] for p in draft.main(d, write=False)["parts"]]
    match = lambda w: [w] if w in have else fnmatch.filter(have, w)  # noqa: E731
    for key in ("drop", "set"):
        for w in r.get(key, []):
            if not match(w):
                print(f'"{key}" names {w!r}, which the draft does not have, so it does nothing.')
    r["drop"] = list(dict.fromkeys(n for w in r.get("drop", []) for n in match(w)))
    fields = {}
    for w, v in r.get("set", {}).items():
        for n in match(w):
            fields.setdefault(n, {}).update(v)
    r["set"] = fields
    return r


def apply(row, who):
    d = kit.WORK / row
    f = d / "reading.json"
    if not who:
        import made
        sys.exit(made.WHO)
    flags = ["--by-hand"] if who["by"] == "person" else ["--model", who["model"], "--thinking", who["thinking"]]
    wrapped = d / "readings.json"  # the kit takes readings of many buildings in one file
    wrapped.write_text(json.dumps({row: named(d, in_sheet_pixels(d, json.loads(f.read_text())))}, indent=1))
    print(run("apply", wrapped, row, *flags))
    finish(row)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(row, who):
    import identity
    import made
    import pack
    import rebuild
    d = kit.WORK / row
    facts = json.loads((d / "facts.json").read_text())
    identity.require_row(facts, identity.source_rows())
    identity.require_local_photos(d, facts)
    made.sign(d, who)
    rec = pack.record(d)
    rec["sources"]["outline"] = facts["outline"]
    for a, b in zip(rec["sources"]["assessor"], facts["assessor"], strict=True):
        a["url"] = b["url"]
    rec["made_with"]["kit"]["repository"] = kit.PIN["repository"]
    rec["made_with"]["somerville"] = {"gather.py": facts.get("gathered_with", "an earlier version, digest not kept"), "model.py": digest(HERE / "model.py")[:12]}
    out = {}
    for k, v in rec.items():
        out[k] = v
        if k == "row":
            out["struct_id"] = facts["struct_id"]
    out["build"] = rebuild.inputs(d)
    out["built"] = rebuild.size((d / "model.glb").read_bytes())
    f = HERE / "specs" / f"{row}.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(out, indent=1, allow_nan=False) + "\n")
    for p in made.problems(out):
        print("Before sharing:", p)
    print(f"{f.relative_to(kit.ROOT)} {f.stat().st_size // 1024} KB. No photo inside.")
    subprocess.run([sys.executable, str(HERE / "rebuild.py"), row], check=True)  # proves the record is enough
    check()


def check():
    """The promises the Walk relies on. Uses only the standard library and the saved records."""
    foot = {r["source_row"]: r for r in kit.read("footprints.csv")}
    specs = sorted((HERE / "specs").glob("*.json"), key=lambda f: int(f.stem))
    for f in specs:
        r = json.loads(f.read_text())
        b = foot.get(f.stem)
        bad = []
        if not b or str(r["row"]) != f.stem or r["struct_id"] != b["struct_id"] or r["snapshot"] != b["snapshot"]:
            bad.append("row, struct_id or snapshot is not in data/footprints.csv")
        elif max(abs(r["frame"]["origin"][0] - float(b["x_ft"])), abs(r["frame"]["origin"][1] - float(b["y_ft"]))) > 200:
            bad.append("the origin is far from the building")
        if set(r["frame"]) != {"epsg", "origin", "x_axis_deg", "z0_navd88_ft"} or r["frame"]["epsg"] != 2249:
            bad.append("unexpected frame")
        if set(r.get("build", ())) != {"boxes", "footprint", "neighbors", "ground"} or "built" not in r:
            bad.append("it cannot be built from the record alone. Save it again")
        if any("owner" in k.lower() for k in keys(r)):
            bad.append("an owner field")
        m = r["check"]["model"]
        print(f"{f.stem} {r['address']}: roof {m['median_ft']} ft off at the median, {m['within_1ft']:.1%} within 1 ft, "
              f"gate {'pass' if r['gate']['pass'] else 'STOP: ' + '; '.join(r['gate']['why'])}. {'; '.join(bad) or 'record complete'}")
        if bad:
            sys.exit(1)


def keys(v):
    if isinstance(v, dict):
        for k, w in v.items():
            yield k
            yield from keys(w)
    elif isinstance(v, list):
        for w in v:
            yield from keys(w)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("start", "apply", "finish", "save", "check"):
        sys.exit(__doc__)
    what, args = sys.argv[1], sys.argv[2:]
    if what == "check":
        return check()
    kit.ready()
    if what == "start":
        return start(args)
    import made
    who, rest = made.flags(args)
    if len(rest) != 1 or not (kit.WORK / rest[0] / "facts.json").is_file():
        sys.exit("Give one building row that has been started.")
    dict(apply=apply, save=save, finish=lambda row, _: finish(row))[what](rest[0], who)


if __name__ == "__main__":
    main()
