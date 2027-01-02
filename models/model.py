#!/usr/bin/env python3
"""Model a Somerville building. WORKFLOW.md explains the steps. PY is sources/models/venv/bin/python.

    PY models/model.py start TARGET [the options of gather.py]     outline, laser, facts, photo, first draft, read.png
    PY models/model.py start --osm "ADDRESS" [see gather_osm.py]   the same for a building in another city, from OpenStreetMap
    PY models/model.py apply ROW --model ID --thinking LEVEL       your work/<row>/reading.json into the draft, then finish
    PY models/model.py finish ROW                                  camera, model, comparisons, scores, review.png
    PY models/model.py save ROW [--model ID --thinking LEVEL]      models/specs/<row>.json, and the GLB built from it
    PY models/model.py check                                       every saved record against data/

Use --by-hand in place of --model and --thinking if a person read the photo or changed spec.json.
The modeling is the Open Cambridge kit at the commit in kit.json, unedited. This file only calls it in order, in one
process, and writes the saved record, because the kit's own save names Cambridge's assessor pages.
"""
import contextlib
import fnmatch
import hashlib
import importlib
import io
import json
import os
import re
import runpy
import subprocess
import sys
import time
import traceback
from pathlib import Path

for _n in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):  # read when numpy loads. Ten agents share the processors
    os.environ[_n] = "2"

import numpy as np  # noqa: E402

import kit  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(kit.SCRIPTS))


def run(name, *args):
    """One kit script, in this process: loading its libraries again would take longer than most of them run. Returns what it
    printed, and stops everything if it failed."""
    import render
    t, out, failed = time.time(), io.StringIO(), False
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            render.install()
            if name == "solve":
                import solve
                _local("cyvl_prior").install(Path(args[0]))
                if not solve.get_config().enabled:
                    render.remember_camera(Path(args[0]))
            if name == "apply":  # it has no main() to call
                was, sys.argv = sys.argv, ["apply.py", *map(str, args)]
                try:
                    runpy.run_path(str(kit.SCRIPTS / "apply.py"), run_name="__main__")
                finally:
                    sys.argv = was
            else:
                importlib.import_module(name).main(*args)
        except SystemExit as e:
            failed = e.code not in (None, 0)
            if isinstance(e.code, str):
                print(e.code)
        except Exception:
            failed = True
            traceback.print_exc()
    if failed:
        raise SystemExit(f"{name}.py stopped:\n{out.getvalue().strip()}")
    return f"[{name} {time.time() - t:.1f} s]\n{out.getvalue().strip()}\n"


def _local(name):
    """Load a Somerville-specific script from models/ even though kit.SCRIPTS is first on sys.path."""
    import importlib.util
    key = f"somerville_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def start(args):
    name = "gather"
    if args[:1] == ["--osm"]:  # any address in the United States, from OpenStreetMap
        name, args = "gather_osm", args[1:]
    sys.argv = [f"{name}.py", *args]
    d = _local(name).main()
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


def porches_fit(d):
    """Stop with a reason where a "porches" entry leaves too little floor. The kit drops strips under 1.9 ft and then fails on the empty shape."""
    import shapely
    from shorthand import shape
    spec = json.loads((d / "spec.json").read_text())
    for name, o in spec.get("porches", {}).items():
        area = o.get("area") or next((p["area"] for p in spec["parts"] if p["name"] == name), None)
        if not area:
            continue
        solid = shapely.union_all([shape(p["area"]) for p in spec["parts"] if p["type"] == "mass" and "base" not in p and p["name"] != name] or [shapely.Polygon()])
        if shape(area).difference(solid).buffer(-0.95, join_style=2).is_empty:
            sys.exit(f'porches: "{name}" is under 1.9 ft deep outside the walls, or inside them. Draw its floor as a block and its railing as a rail')


def doubled(d):
    """Guessed windows that landed on openings given by hand, and which wall to put in "blank"."""
    from shorthand import expand
    spec, facts, solved = (json.loads((d / f"{n}.json").read_text()) for n in ("spec", "facts", "solved"))
    parts = expand(spec, facts, solved["boxes"])
    mine = [(p, p.get("box") or solved["boxes"].get(p["name"])) for p in parts if p["type"] in ("window", "door") and not p.get("hidden") and "turn" not in p]
    out = {}
    for g in (p for p in parts if p["type"] == "fill"):
        for p, b in mine:
            if b and p["wall"] == g["wall"] and abs(p["at"] - g["at"]) < 1 and b[2] < g["z"][1] and b[3] > g["z"][0] and any(c - g["width"] / 2 < b[1] and c + g["width"] / 2 > b[0] for c in g["centers"]):
                out.setdefault(g["name"].rsplit(" ", 1)[0], []).append(p["name"])
    for wall, names in out.items():
        print(f'Guessed windows on "{wall}" overlap yours ({", ".join(dict.fromkeys(names))}). Put "{wall}" in "blank".')


def overhanging(d):
    """Openings whose outer edges stick past every wall behind them (catches raw parts and narrow corner protrusions that off_wall misses)."""
    import shapely
    from shorthand import SIDE, expand, shape, top_at
    spec, facts, solved = (json.loads((d / f"{n}.json").read_text()) for n in ("spec", "facts", "solved"))
    parts = expand(spec, facts, solved["boxes"])
    walls = [(q, shape(q["area"]).buffer(0.25)) for q in parts if q["type"] in ("mass", "dormer") and "area" in q]
    for p in parts:
        if p["type"] not in ("window", "door") or p.get("hidden") or "turn" in p:
            continue
        b = p.get("box") or solved["boxes"].get(p["name"])
        if not b:
            continue
        u0, u1, z0, z1 = b
        ax, sg = SIDE[p["wall"]]
        bad = []
        for side, u in (("low edge", u0 + 0.15), ("high edge", u1 - 0.15)):
            x, y = (p["at"] - sg * 0.35, u) if ax == 0 else (u, p["at"] - sg * 0.35)
            pt = shapely.Point(x, y)
            if not any(q.get("base", -9) < z0 + 0.5 and geom.contains(pt) and top_at(q, x, y) > z1 - 0.8 for q, geom in walls):
                bad.append(f"{side} ({u:.1f})")
        if bad:
            print(f'Opening "{p["name"]}" sticks past its wall at {", ".join(bad)} (box {[round(v, 1) for v in b]}). Check its px or host wall.')


def overlapping_openings(d):
    """Openings whose 3D bounding boxes collide or overlap (e.g. colliding corner bay or sunroom frames)."""
    from shorthand import SIDE, expand
    spec, facts, solved = (json.loads((d / f"{n}.json").read_text()) for n in ("spec", "facts", "solved"))
    parts = expand(spec, facts, solved["boxes"])
    boxes3d = []
    for p in parts:
        if p["type"] not in ("window", "door") or p.get("hidden"):
            continue
        b = p.get("box") or solved["boxes"].get(p["name"])
        if not b:
            continue
        u0, u1, z0, z1 = b
        if "turn" in p:
            tx, ty, deg = p["turn"]
            rad = np.radians(deg)
            c, s = np.cos(rad), np.sin(rad)
            pts = [(tx + c * p["at"] - s * u, ty + s * p["at"] + c * u) for u in (u0, u1)]
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            bb = (min(xs) - 0.3, max(xs) + 0.3, min(ys) - 0.3, max(ys) + 0.3, z0, z1)
        else:
            ax, _ = SIDE[p["wall"]]
            bb = (p["at"] - 0.4, p["at"] + 0.4, u0, u1, z0, z1) if ax == 0 else (u0, u1, p["at"] - 0.4, p["at"] + 0.4, z0, z1)
        boxes3d.append((p["name"], bb))
    for i, (n1, a) in enumerate(boxes3d):
        for n2, b in boxes3d[i + 1 :]:
            if a[0] < b[1] and a[1] > b[0] and a[2] < b[3] and a[3] > b[2] and a[4] < b[5] and a[5] > b[4]:
                print(f'Overlapping openings: "{n1}" and "{n2}". Adjust their px/boxes or blank an auto-filled wall.')


def blocked_doors(d):
    """Doors blocked by a porch railing, buried below a landing/steps, or overhanging the edge of their steps."""
    from shorthand import SIDE, expand, shape
    spec, facts, solved = (json.loads((d / f"{n}.json").read_text()) for n in ("spec", "facts", "solved"))
    parts = expand(spec, facts, solved["boxes"])
    rails = [p for p in parts if p.get("type") == "rail" and len(p.get("line", [])) == 2]
    steps = [p for p in parts if p.get("type") == "steps"]
    blocks = [(p, shape(p["area"]).bounds) for p in parts if p.get("type") == "block" and "area" in p and isinstance(p.get("z"), list) and isinstance(p["z"][1], (int, float))]
    for p in parts:
        if p.get("type") != "door" or p.get("hidden") or "turn" in p:
            continue
        b = p.get("box") or solved["boxes"].get(p["name"])
        if not b:
            continue
        u0, u1, z0, _ = b
        yc = (u0 + u1) / 2.0
        ax, sg = SIDE[p["wall"]]
        if p["wall"] == "front":
            for r in rails:
                (x1, y1, rz1), (x2, y2, _) = r["line"]
                if abs(x1 - x2) < 0.8 and 0.5 < (p["at"] - x1) < 6.0 and abs(rz1 - z0) < 2.0:
                    lo, hi = min(y1, y2), max(y1, y2)
                    if lo + 0.3 < yc < hi - 0.3:
                        print(f'Front door "{p["name"]}" (center y={yc:.1f}) sits directly behind porch railing "{r["name"]}" (y={lo:.1f}..{hi:.1f}).')
        # Check landings / porch floor blocks immediately outside the door
        for blk, (bx0, by0, bx1, by1) in blocks:
            b_u0, b_u1 = (by0, by1) if ax == 0 else (bx0, bx1)
            b_near = (bx1 if sg < 0 else bx0) if ax == 0 else (by1 if sg < 0 else by0)
            b_far = (bx0 if sg < 0 else bx1) if ax == 0 else (by0 if sg < 0 else by1)
            outside = (b_far < p["at"] - 0.3 and b_near >= p["at"] - 1.0) if sg < 0 else (b_far > p["at"] + 0.3 and b_near <= p["at"] + 1.0)
            if not outside or b_u1 < u0 or b_u0 > u1:
                continue
            bz = blk["z"][1]
            if bz > z0 + 0.35 and bz < z0 + 4.0:
                print(f'Door "{p["name"]}" (sill z={z0:.1f}) is buried by "{blk["name"]}" (top z={bz:.1f}).')
            if (u0 < b_u0 - 0.35 or u1 > b_u1 + 0.35) and abs(bz - z0) < 1.5:
                print(f'Door "{p["name"]}" (span {u0:.1f}..{u1:.1f}) overhangs landing "{blk["name"]}" ({b_u0:.1f}..{b_u1:.1f}).')
        # Check steps immediately outside the door
        for st in steps:
            if st.get("wall") != p["wall"]:
                continue
            s0, s1 = min(st["span"]), max(st["span"])
            dist = (p["at"] - st["at"]) * (-sg)
            if -0.5 <= dist <= 4.5 and s1 > u0 and s0 < u1:
                if st["z"] > z0 + 0.35 and st["z"] < z0 + 4.0:
                    print(f'Door "{p["name"]}" (sill z={z0:.1f}) is buried by steps "{st["name"]}" (top z={st["z"]:.1f}).')
                if u0 < s0 - 0.35 or u1 > s1 + 0.35:
                    print(f'Door "{p["name"]}" (span {u0:.1f}..{u1:.1f}) overhangs steps "{st["name"]}" ({s0:.1f}..{s1:.1f}).')


def finish(row):
    d = kit.WORK / row
    porches_fit(d)
    built = run("solve", d), run("build", d)
    print(*built, sep="\n", flush=True)
    for name in ("look", "panes", "drape", "paint", "check", "gate"):  # the photo's view is drawn once for all of them
        print(run(name, d), flush=True)
    import backs
    import review
    review.main(d)
    backs.main(d)
    doubled(d)
    overhanging(d)
    overlapping_openings(d)
    blocked_doors(d)
    if why := re.search(r"^(Not watertight|Touches nothing).*", built[1], re.M | re.S):
        print("The gate does not check this:", why[0], sep="\n")


def in_sheet_pixels(d, r):
    """The kit reads marks and openings in the pixels of its own read.png. A reading says "photo" when it uses the photo's."""
    from sheet import shown
    unit = r.pop("pixels", "read.png")
    if unit not in ("photo", "read.png"):
        sys.exit('"pixels" in reading.json is "photo", or "read.png" for one made with the kit alone.')
    if unit == "read.png":
        return r
    photos = {p["file"]: p["size"] for p in json.loads((d / "facts.json").read_text())["photos"]}

    def convert(entry, default_name):
        photo = entry.get("photo", default_name)
        name = f"{photo}.png" if isinstance(photo, str) else ""
        size = photos.get(name)
        if not size:
            if default_name is None:
                return  # apply.py checks and reports invalid photo names in "more"
            sys.exit(f"{name} is not one of this building's photos.")
        k = shown(*size)
        scale = lambda q: [v * k for v in q]  # noqa: E731
        for key, n in (("marks", 2), ("edges", 4)):
            if key in entry:
                entry[key] = [[*scale(m[:n]), *m[n:]] for m in entry[key]]
        for o in entry.get("openings", []):
            o.update({kind: [scale(q) for q in o[kind]] for kind in ("px", "door") if kind in o})
        for o in entry.get("bays", []) + entry.get("dormers", []):
            o["px"] = scale(o["px"])

    convert(r, "photo-0")
    for m in r.get("more", []):
        if isinstance(m, dict):
            convert(m, None)
    return r


def named(d, r):
    """Let drop, set and blank use * for several parts, and let blank take a part's name for all its walls. The kit takes exact
    names and skips others without a word."""
    if not r.get("drop") and not r.get("set") and not r.get("blank"):
        return r
    import draft
    with contextlib.redirect_stdout(io.StringIO()):
        have = [p["name"] for p in draft.main(d, write=False)["parts"]]
    if r.get("blank"):
        walls = [f"{w} {n}" for n in dict.fromkeys(have + [p["name"] for p in r.get("parts", []) if "name" in p]) for w in ("front", "back", "left", "right")]
        full = []
        for b in r["blank"]:
            got = [w for w in walls if w == b or w.split(" ", 1)[1] == b] or fnmatch.filter(walls, b)
            if not got:
                print(f'"blank" names {b!r}, which is no wall or part, so it does nothing. A wall is a side and a part, such as "left A".')
            full += got or [b]
        r["blank"] = list(dict.fromkeys(full))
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


def on_walls(d, r):
    """Take out the windows and doors given as {"on": part, "px": [...]}, with their pixels in the photo's own."""
    from sheet import shown
    later = [p for p in r.get("parts", []) if "on" in p]
    for p in later:
        if p.get("type") not in ("window", "door") or np.shape(p.get("px")) != (4,) or not p.get("name"):
            sys.exit(f'{p.get("name", p)}: a part with "on" is a window or a door with a "name" and "px": [left, top, right, bottom].')
    if later:
        r["parts"] = [p for p in r["parts"] if "on" not in p]
        if r.get("pixels") != "photo":
            sizes = {p["file"]: p["size"] for p in json.loads((d / "facts.json").read_text())["photos"]}
            default_photo = r.get("photo", "photo-0")
            scaled = []
            for p in later:
                name = p.get("photo", default_photo) + ".png"
                if name not in sizes:
                    sys.exit(f"{name} is not one of this building's photos.")
                k = shown(*sizes[name])
                scaled.append({**p, "px": [v / k for v in p["px"]]})
            later = scaled
    return later


def apply(row, who):
    d = kit.WORK / row
    f = d / "reading.json"
    if not who:
        import made
        sys.exit(made.WHO)
    flags = ["--by-hand"] if who["by"] == "person" else ["--model", who["model"], "--thinking", who["thinking"]]
    wrapped = d / "readings.json"  # the kit takes readings of many buildings in one file
    reading = json.loads(f.read_text())
    later = on_walls(d, reading)
    r = named(d, in_sheet_pixels(d, reading))

    def give():
        wrapped.write_text(json.dumps({row: r}, indent=1))
        return run("apply", wrapped, row, *flags)
    said = give()
    if later:  # these need the camera, and the camera needs the marks
        import photo
        default_photo = r.get("photo", "photo-0")
        run("solve", d)
        parts, cams = photo.expanded(d), {}
        got = []
        for p in later:
            pname = p.get("photo", default_photo)
            if pname not in cams:
                cams[pname] = photo.camera(d, pname)
            got.append(photo.placed(cams[pname], parts, {k: v for k, v in p.items() if k != "photo"}, pname))
        r = {**r, "parts": r.get("parts", []) + [q for q, _ in got]}
        said = give() + "\nplaced on walls:\n" + "\n".join("  " + s for _, s in got)
    print(said)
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
    reading, spec = d / "reading.json", d / "spec.json"
    if reading.exists() and reading.stat().st_mtime > spec.stat().st_mtime + 1:
        sys.exit(f"{reading} was changed after the last build, so the model doesn't have that change. Build it again, then save")
    made.sign(d, who)
    rec = pack.record(d)
    rec["sources"]["outline"] = facts["outline"]
    for a, b in zip(rec["sources"]["photos"], facts["photos"], strict=True):
        for k in ("credit", "license"):
            if b.get(k):
                a[k] = b[k]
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
    check(row)


def check(only=None):
    """The promises the Walk relies on, for every saved record or one row. Uses only the standard library and the records."""
    foot = {r["source_row"]: r for r in kit.read("footprints.csv")}
    specs = sorted((HERE / "specs").glob(f"{only or '*'}.json"), key=lambda f: int(f.stem))
    for f in specs:
        r = json.loads(f.read_text())
        b = foot.get(f.stem)
        bad = []
        if not b or str(r["row"]) != f.stem or r["struct_id"] != b["struct_id"] or r["snapshot"] != b["snapshot"]:
            bad.append("row, struct_id or snapshot is not in data/footprints.csv")
        elif max(abs(r["frame"]["origin"][0] - float(b["x_ft"])), abs(r["frame"]["origin"][1] - float(b["y_ft"]))) > 200:
            bad.append("the origin is far from the building")
        if set(r["frame"]) != {"epsg", "origin", "x_axis_deg", "z0_navd88_ft"} or (r["frame"]["epsg"] != 2249 and r["snapshot"] != "osm"):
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
