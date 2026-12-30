"""Reusable Cyvl 360° house-modeling + deterministic-audit + blind-review workflow.

Run via `run_workflow(ScriptPath="<repo>/models/cyvl_workflow.py", Args={...})`.

Args:
  count (int): number of Cyvl 360° angles to project (default 3)
  solve_all (bool): require solving all projected photo-N cameras in spec["photos"] (default True)
  rows (list[str]): optional list of building rows to model in parallel
  fresh (bool): if True, remove existing sources/models/work/<row> before starting (default False)
  model (str): modeler agent tier ("inherit", "pro", "flash"; default "inherit")
  reviewer_model (str): blind reviewer agent tier (default "inherit")
  max_rounds (int): max review->fix iterations after initial build (default 2)
  save (bool): run model.py save + walk/make/check on approval (default True)
  model_id (str): model ID string recorded in made_with (default "gemini-3-pro")
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(WORKSPACES[0]) if WORKSPACES else Path.cwd()
PY = str(ROOT / "sources/models/venv/bin/python")
VENV_PY = str(ROOT / ".venv/bin/python")
KIT = ROOT / "sources/models/kit/building-models"
WORK = ROOT / "sources/models/work"


def sh(cmd, check=True):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"Command failed ({r.returncode}): {' '.join(map(str, cmd))}\n{r.stdout}\n{r.stderr}")
    return (r.stdout + "\n" + r.stderr).strip()


def prep_row(row: str, fresh: bool, count: int = 3) -> dict:
    """Zero-token deterministic prep: Cyvl photos + survey/draft + low_roofs + laser draw + part list."""
    d = WORK / row
    if fresh and d.exists():
        shutil.rmtree(d)
    start_out = sh([PY, "models/cyvl_photos.py", "start", f"row:{row}", "--count", str(count)])
    low_out = sh([PY, str(KIT / "low_roofs.py"), str(d)])
    sh([PY, str(KIT / "laser.py"), str(d), "draw"])
    parts_out = sh([PY, str(KIT / "part.py"), str(d), "list"])
    reads = ["read.png"] + sorted(p.name for p in d.glob("read-*.png"))
    photos = sorted(p.name for p in d.glob("photo-*.png"))
    if (d / "front-ref.png").is_file():
        reads.append("front-ref.png")
        photos.append("front-ref.png")
    return {
        "dir": str(d),
        "reads": reads,
        "photos": photos,
        "start_out": start_out[-2500:],
        "low_roofs": low_out[-1200:],
        "parts_list": parts_out[-2000:],
    }


def render_closeup(row: str) -> str:
    """Render close-up street-level front-left and front-right views of the built model (0 tokens)."""
    d = WORK / row
    out = d / "closeup.png"
    code = f"""
import json, pickle, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, {str(KIT)!r})
import render
d = Path({str(d)!r})
data = pickle.load(open(d / "parts.pkl", "rb"))
P, colors = data["parts"], data["colors"]
xs = [V[:, 0] for *_, V, _ in P if len(V)]
ys = [V[:, 1] for *_, V, _ in P if len(V)]
zs = [V[:, 2] for *_, V, _ in P if len(V)]
x0 = float(min(a.min() for a in xs))
yc = float(np.mean([min(a.min() for a in ys), max(a.max() for a in ys)]))
zc = min(15.0, float(max(a.max() for a in zs)) * 0.45)
views = [
    ([x0 - 34, yc + 22, 10.5], [x0 + 8, yc, zc], 950),
    ([x0 - 34, yc - 22, 10.5], [x0 + 8, yc, zc], 950),
]
imgs = [render.raster(P, colors, view=v, size=(900, 720)) for v in views]
cv2.imwrite(str(d / "closeup.png"), np.hstack(imgs))
"""
    sh([PY, "-c", code])
    return str(out)


def deterministic_audit(row: str, expected_photos: list[str] | None = None) -> dict:
    """Zero-token geometry, gate, overhang, doubled, overlap, door-railing, and multi-camera audit."""
    d = WORK / row
    expected_cams = [Path(p).stem for p in (expected_photos or []) if p.startswith("photo-")]
    code = f"""
import contextlib, io, json, sys
import numpy as np
from pathlib import Path
sys.path.insert(0, {str(ROOT / "models")!r})
import model
import triangulate
d = Path({str(d)!r})
expected_cams = {expected_cams!r}
gate = json.loads((d / "gate.json").read_text()) if (d / "gate.json").is_file() else {{"pass": False, "why": ["gate.json missing"]}}
backs = json.loads((d / "backs.json").read_text()) if (d / "backs.json").is_file() else {{}}
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    model.doubled(d)
    model.overhanging(d)
    model.overlapping_openings(d)
    model.blocked_doors(d)
warnings = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
issues = []
if not gate.get("pass"):
    issues.append("gate failed: " + "; ".join(gate.get("why", [])))
for k in ("off_the_wall", "odd_size", "buried"):
    if gate.get(k):
        issues.append(f"{{k}}: {{', '.join(gate[k])}}")
issues.extend(warnings)
solved = json.loads((d / "solved.json").read_text()) if (d / "solved.json").is_file() else {{"boxes": {{}}, "cameras": {{}}}}
for cam_name in expected_cams:
    if cam_name not in solved.get("cameras", {{}}):
        issues.append(f"camera '{{cam_name}}' was not solved in spec['photos'] / solved.json")
mv_warnings = triangulate.multiview_check(d)
cam_warnings = []
per_cam = gate.get("photos") or ({{next(iter(solved.get("cameras", {{}})), "photo-0"): gate}} if solved.get("cameras") else {{}})
for cname, stats in per_cam.items():
    o_val, c_val = stats.get("outline"), stats.get("corner_px")
    if (o_val is not None and o_val < 0.65) or (c_val is not None and c_val > 12.0):
        cam_warnings.append(
            f"{{cname}}: outline={{o_val}}, corner_px={{c_val}} — check compare.png for missing roof/dormer/bay/stoop geometry or shifted marks (run photo.py --photo {{cname}} marks) unless clearly explained by tree/pole/neighbor occlusion."
        )
print(json.dumps({{"ok": not issues, "gate": gate, "issues": issues, "multiview_warnings": mv_warnings, "camera_warnings": cam_warnings}}))
"""
    raw = sh([PY, "-c", code])
    return json.loads(raw.splitlines()[-1])


MODELER_SYSTEM = f"""You are a lean, expert Somerville 3D building modeler using the Open Cambridge kit and Cyvl 360° street photos.

Rules to minimize tokens and maximize accuracy:
- NEVER read Python source code (`{KIT}/*.py`, `models/*.py`). Only read `{KIT}/READING.md` or `{KIT}/SPEC.md` if needed.
- Batch all image reads in parallel and batch all `laser.py box` queries in one shell call.
- Inspect `read.png`, `read-1.png`, `read-2.png` (and `front-ref.png` if present), and `laser.png` BEFORE writing `reading.json`.
- Watch for Cyvl's GoPro Max 360° dual-lens stitch seam at `yaw ≈ ±90°` (a vertical blurry/ghosted band that can duplicate or smear a column/opening on a straight-on view): always cross-check any feature near a blurry seam against the other two 3/4 views.
- Check for chamfered/3-sided front or side bays, exact window pane groupings (e.g. 3 pairs = 6 panes), exact door count and color, porch lattice on both sides, small porch windows, and true foundation/siding colors.
- Put `photo-1` axis-aligned openings under `spec["openings"]` with `"photo": "photo-1"` (NOT raw `spec["parts"]`, which skips `off_wall()`). Only put angled-wall windows placed via `{KIT}/photo.py`'s `placed()` and guessed back openings in `spec["parts"]`.
- Use `{PY} {KIT}/photo.py DIR --photo photo-1 zoom U0 V0 U1 V1 ...` on the front porch or tight corners so downspouts or neighbor windows are never included in `px` (note: before the first `apply`/`finish`, pass pixel boxes `U0 V0 U1 V1` to `photo.py zoom`; part-name zooms and `triangulate.py` require a solved camera in `solved.json` first). For exact 3D coordinates of a bay corner, porch column, or fence post seen in 2+ solved photos, use `{PY} models/triangulate.py DIR photo-0:u0,v0 photo-1:u1,v1`. Do NOT assume a two-family house has two front doors: zoom in on the front porch to verify exact door count (1 vs 2), mailboxes, and whether a dark opening behind the railing is a door or a window.
- Always include `"Data by Cyvl, CC BY 4.0, https://openstreet3d.org"` in `notes`, and document unseen walls/guesses in `unresolved`.
- Do NOT run `model.py save` or git commands; stop once `model.py finish` passes the gate with zero `overhanging`/`doubled`/`Not watertight` warnings.
"""

MODELER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ready", "blocked"]},
        "summary": {"type": "string"},
        "rounds": {"type": "integer"},
        "rebuttals": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Evidence-backed pushback on any false visual claim from the reviewer (cite zoom-*.png filenames).",
        },
    },
    "required": ["status", "summary"],
}

REVIEWER_SCHEMA = {
    "type": "object",
    "properties": {
        "approved": {"type": "boolean"},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["approved", "issues"],
}


async def model_one(row: str) -> dict:
    fresh = bool(args.get("fresh", False))
    model_tier = args.get("model", "inherit")
    reviewer_tier = args.get("reviewer_model", "inherit")
    max_rounds = int(args.get("max_rounds", 2))
    do_save = bool(args.get("save", True))
    model_id = args.get("model_id", "gemini-3-pro")

    count = int(args.get("count", 3))
    solve_all = bool(args.get("solve_all", True))
    phase(f"Prep {row}")
    prep = prep_row(row, fresh=fresh, count=count)
    d = prep["dir"]
    log(f"Prepared {d} (reads: {', '.join(prep['reads'])})")

    phase(f"Model {row}")
    modeler = agent(MODELER_SYSTEM, role=f"Modeler {row}", model=model_tier)
    read_list = ", ".join(f"`{d}/{n}`" for n in prep["reads"])
    photo_list = ", ".join(f"`{d}/{n}`" for n in prep["photos"])
    extra_cams = [Path(p).stem for p in prep["photos"] if p.startswith("photo-") and p != "photo-0.png"]
    cam_step = (
        f"3. Add marks and edges for ALL additional cameras ({', '.join(extra_cams)}) under `spec[\"photos\"]` so the model is solved and gate-validated against every view, "
        f"and add openings under `spec[\"openings\"]` with `\"photo\": \"photo-1\"` (or `\"photo-2\"` where clearer; avoid placing marks right on a blurry `yaw ≈ ±90°` stitch seam), "
        f"plus any angled-wall windows via `photo.placed()`, then run `{PY} models/model.py finish {row}`."
        if solve_all and extra_cams
        else f"3. Add `photo-1` marks/edges under `spec[\"photos\"][\"photo-1\"]` and `photo-1` openings under `spec[\"openings\"]` with `\"photo\": \"photo-1\"` (plus any angled-wall windows via `photo.placed()`), then run `{PY} models/model.py finish {row}`."
    )
    first_prompt = f"""Model Somerville building row `{row}` in `{d}` from scratch.
Prep is already done. Inspect {read_list}, and `{d}/laser.png` in parallel.

Prep output:
{prep['start_out']}

Low roofs:
{prep['low_roofs'] or '(none)'}

Drafted parts:
{prep['parts_list']}

Workflow:
1. Read the images in parallel, then run one batched `{PY} {KIT}/laser.py {d} box ...` call to measure walls, porch, bays, dormers, and back decks.
2. Write `{d}/reading.json` (keeping `"pixels": "photo"`), run `{PY} models/model.py apply {row} --model "{model_id}" --thinking unknown`.
{cam_step}
4. Iterate until `gate` passes on all solved cameras, `watertight True`, `loose pieces none`, and zero `overhanging`/`doubled`/overlap/railing-door warnings.
"""
    res = await modeler(first_prompt, MODELER_SCHEMA)
    log(f"Modeler initial pass: {res['status']} — {res['summary']}")
    if res["status"] != "ready":
        del modeler
        return {"row": row, "approved": False, "reason": res["summary"]}

    approved = False
    last_issues = []
    rebuttals = []
    for attempt in range(1, max_rounds + 2):
        phase(f"Audit & Review {row} (#{attempt})")
        audit = deterministic_audit(row, expected_photos=prep["photos"] if solve_all else None)
        closeup = render_closeup(row)
        log(f"Deterministic audit ok={audit['ok']} issues={audit['issues']}")

        zooms = sorted(p.name for p in Path(d).glob("zoom-*.png"))
        zoom_line = (
            f"\n- Zoomed crops made by the builder: " + ", ".join(f"`{d}/{z}`" for z in zooms)
            if zooms
            else ""
        )
        rebuttal_block = (
            "\n\nBuilder notes/rebuttals from zoomed crops (verify against the zoom images before disagreeing):\n"
            + "\n".join(f"- {r}" for r in rebuttals)
            if rebuttals
            else ""
        )
        reviewer_prompt = f"""You are a blind visual reviewer for Somerville 3D building model row `{row}`. You did NOT build this model. Do NOT edit any files.

Inspect these images in parallel:
- Real photos: {photo_list}{zoom_line}
- Model comparisons & close-ups: `{d}/compare.png`, `{d}/views.png`, `{closeup}`

Deterministic audit result:
{json.dumps(audit, indent=1)}{rebuttal_block}

Check strictly for concrete visual or structural defects:
1. Any window or door sticking out past a wall corner, floating, or belonging to a neighboring house.
2. Wrong door count, wrong door placement vs porch steps/railings, or missing porch lattice/windows. Note: Cyvl's GoPro Max 360° camera has a stitch seam at `yaw ≈ ±90°` that blurs/ghosts straight-on views, and dark shaded porch bays or angled bay windows behind railings can look like doors at low zoom—only flag a door/window count mismatch if it is unmistakably clear in the zoomed crops or multiple unblurred views.
3. Flattened bays (e.g. a real 3-sided/chamfered bay modeled as a flat 90° box) or clearly wrong window pane groupings (e.g. 4 panes instead of 3 pairs = 6).
4. Major roof, dormer, or back-deck mismatch, or clearly wrong foundation/door/siding colors.
5. Any deterministic audit `issues` above, plus inspect any `multiview_warnings` (dismiss if occluded by a tree/pole; flag if wrong-plane or phantom) and any `camera_warnings` (`outline < 0.65` or `corner_px > 12`: inspect `compare.png`'s red wireframe on that camera for missing roof/dormer/bay/stoop geometry or shifted marks, and flag it unless occlusion clearly explains it).

Approve ONLY if there are no clear defects. Otherwise return `approved: false` with a concise, actionable `issues` list (only real, verifiable defects — no nitpicks smaller than a window frame).
"""
        verdict = await agent(reviewer_prompt, REVIEWER_SCHEMA, role=f"Reviewer {row} #{attempt}", model=reviewer_tier)
        combined_issues = list(dict.fromkeys(audit["issues"] + verdict["issues"]))
        approved = audit["ok"] and verdict["approved"] and not combined_issues
        last_issues = combined_issues
        log(f"Reviewer #{attempt}: approved={verdict['approved']} issues={combined_issues}")

        if approved or attempt > max_rounds:
            break

        phase(f"Fix {row} (#{attempt})")
        cam_tip = (
            "\n\nCamera alignment warnings (inspect `compare.png` for missing roof/dormer/bay/stoop geometry or run "
            f"`{PY} {KIT}/photo.py {d} --photo <cam> marks` to find and fix shifted marks):\n"
            + "\n".join(f"- {w}" for w in audit.get("camera_warnings", []))
            if audit.get("camera_warnings")
            else ""
        )
        fix_prompt = (
            f"The independent audit/review found these issues on row `{row}`:\n"
            + "\n".join(f"- {iss}" for iss in combined_issues)
            + cam_tip
            + f"\n\nYou MUST fix every deterministic audit issue (gate, overlapping openings, overhanging openings, porch door behind railing, missing solved camera). "
            f"For subjective visual claims from the reviewer (such as door count or occluded features), zoom in with `{PY} {KIT}/photo.py {d} --photo photo-1 zoom ...` to verify: "
            f"if the zoomed crop proves the reviewer misread a shadow, angled bay window, or 360° stitch seam, DO NOT introduce a wrong feature just to appease the reviewer—push back in `rebuttals` citing the `zoom-*.png` filename so the next reviewer can inspect the same crop. "
            f"Fix all genuine issues in `{d}/spec.json` (keeping axis-aligned openings in `spec['openings']` with `\"photo\": \"photo-N\"`), "
            f"and run `{PY} models/model.py finish {row}` until all genuine issues and audit warnings are gone."
        )
        res = await modeler(fix_prompt, MODELER_SCHEMA)
        rebuttals = res.get("rebuttals") or []
        log(f"Modeler fix #{attempt}: {res['status']} — {res['summary']}" + (f" | rebuttals={rebuttals}" if rebuttals else ""))

    del modeler

    if approved and do_save:
        phase(f"Save {row}")
        save_out = sh([PY, "models/model.py", "save", row, "--model", model_id, "--thinking", "unknown"])
        log(save_out.splitlines()[0] if save_out else f"Saved {row}")

    return {"row": row, "approved": approved, "issues": last_issues}


rows = args.get("rows") or ([str(args["row"])] if "row" in args else [])
if not rows:
    raise SystemExit("Pass Args={'row': '<row>'} or Args={'rows': ['<row>', ...]}")

results = await parallel(rows, model_one) if len(rows) > 1 else [await model_one(rows[0])]

if args.get("save", True) and any(r["approved"] for r in results):
    phase("Rebuild Walk & Check")
    sh([VENV_PY, "tools/walk.py", "--models"])
    sh([VENV_PY, "tools/make.py"])
    check_out = sh(["python3", "tools/check.py"])
    log(check_out.splitlines()[-1])

usage = tokens_used()
log(f"Workflow tokens: total={usage['total_tokens']:,} (in={usage['input_tokens']:,}, out={usage['output_tokens']:,}, cache_read={usage['cache_read_tokens']:,})")
print(json.dumps({"results": results, "tokens": usage}, indent=1))
