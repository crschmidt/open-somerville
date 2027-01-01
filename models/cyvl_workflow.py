"""Reusable Cyvl 360° house-modeling + deterministic-audit + blind-review workflow.

Run via `run_workflow(ScriptPath="<repo>/models/cyvl_workflow.py", Args={...})`.

Args:
  count (int): number of Cyvl 360° angles to project (default 3)
  solve_all (bool): require solving all projected photo-N cameras in spec["photos"] (default True)
  rows (list[str]): optional list of building rows to model concurrently
  workers (int): number of concurrent worker slots pulling from the row queue (default 5; alias: batch_size)
  fresh (bool): if True, remove existing sources/models/work/<row> before starting (default False)
  model (str): modeler agent tier ("inherit", "pro", "flash"; default "inherit")
  reviewer_model (str): blind reviewer agent tier (default "inherit")
  max_rounds (int): max review->fix iterations after initial build (default 2)
  save (bool): run model.py save + walk/make/check on approval (default True)
  model_id (str): model ID string recorded in made_with (default "gemini-3-pro")
"""
import asyncio
from collections import deque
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


def _relabel_class5_and_finish_start(row: str, count: int) -> str:
    """Fallback when 2021 USGS LiDAR misclassified a building's roof as class 5 (high vegetation)."""
    code = f"""
import json, math, subprocess, sys
from pathlib import Path
import numpy as np
from matplotlib.path import Path as MPath
from shapely.geometry import Polygon

sys.path.insert(0, {str(ROOT / "models")!r})
import cyvl_photos as cp

work = Path({str(WORK / row)!r})
pts = np.load(work / "points.npy")
facts = json.loads((work / "facts.json").read_text())
poly = Polygon(facts["footprint"][0]).buffer(1.5)
inside = MPath(list(poly.exterior.coords)).contains_points(pts[:, :2])
c6_n = int((inside & (pts[:, 3] == 6)).sum())
c5_hi = inside & (pts[:, 3] == 5) & (pts[:, 2] >= 12.0)
if c6_n >= 30 or int(c5_hi.sum()) < 80:
    raise RuntimeError(f"Cannot recover roof points for {row}: class6={{c6_n}}, class5>=12ft={{int(c5_hi.sum())}}")
z_cap = float(np.percentile(pts[c5_hi, 2], 95)) + 3.0
mask = c5_hi & (pts[:, 2] <= z_cap)
pts[mask, 3] = 6
np.save(work / "points.npy", pts)
print(f"Relabeled {{int(mask.sum())}} class-5 points (z <= {{z_cap:.1f}} ft) to class 6")

subprocess.run([sys.executable, {str(KIT / "survey.py")!r}, str(work)], check=True)
subprocess.run([sys.executable, {str(KIT / "draft.py")!r}, str(work)], check=True)

b = cp.resolve_building("row:{row}")
photos = cp.load_panoramas_near(b["x"], b["y"], 170.0)
chosen = cp.pick_best_angles(photos, {count}, b)
raw_dir = cp.ROOT / "sources/cyvl/raw"
ox, oy = facts["frame"]["origin"]
ang = math.radians(facts["frame"]["x_axis_deg"])
ca, sa = math.cos(ang), math.sin(ang)
fov = 66.0

def _prior(p, fov_v):
    dx = (p["x"] + cp.ORIGIN[0]) - ox
    dy = (p["y"] + cp.ORIGIN[1]) - oy
    tx, ty = dx * ca + dy * sa, -dx * sa + dy * ca
    mid_z = max(12.0, b["height_ft"] * 0.45)
    pitch = max(4.0, min(18.0, math.degrees(math.atan2(mid_z - 6.7, max(20.0, p["dist"])))))
    return {{"xyz": [round(tx, 2), round(ty, 2), 6.7], "sigma_xy": 4.0, "sigma_z": 1.5, "pitch_deg": round(pitch, 2), "rectilinear": True}}

facts["photos"][0].update({{
    "focal_px": round(800.0 / math.tan(math.radians(fov / 2)), 1),
    "camera_prior": _prior(chosen[0], fov),
    "url": chosen[0]["url"],
    "taken": chosen[0]["taken"],
    "sha256": cp.sha256_file(work / "photo-0.png"),
    "credit": cp.CREDIT,
    "license": cp.LICENSE,
}})
facts["photos"] = facts["photos"][:1]
for idx, p in enumerate(chosen[1:], start=1):
    p_path = work / f"photo-{{idx}}.png"
    r_path = work / f"read-{{idx}}.png"
    fov_i = fov + 4
    cp.project_view(p, b, raw_dir, p_path, fov=fov_i, width=1600)
    cp.draw_grid(p_path, r_path)
    facts["photos"].append({{
        "file": p_path.name,
        "size": [1600, 1152],
        "focal_px": round(800.0 / math.tan(math.radians(fov_i / 2)), 1),
        "camera_prior": _prior(p, fov_i),
        "url": p["url"],
        "taken": p["taken"],
        "sha256": cp.sha256_file(p_path),
        "credit": cp.CREDIT,
        "license": cp.LICENSE,
    }})
closest = min(photos, key=lambda p: p["dist"])
if closest["id"] not in {{c["id"] for c in chosen}}:
    cp.project_view(closest, b, raw_dir, work / "front-ref.png", fov=fov + 8, width=1400)
(work / "facts.json").write_text(json.dumps(facts, indent=1) + "\\n")
"""
    return sh([PY, "-c", code])


def prep_row(row: str, fresh: bool, count: int = 3) -> dict:
    """Zero-token deterministic prep: Cyvl photos + survey/draft + low_roofs + laser draw + part list."""
    d = WORK / row
    if fresh and d.exists():
        shutil.rmtree(d)
    if not fresh and (d / "spec.json").is_file() and (d / "photo-1.png").is_file():
        start_out = f"(reusing existing prepped work dir {d})"
    else:
        try:
            start_out = sh([PY, "models/cyvl_photos.py", "start", f"row:{row}", "--count", str(count)])
        except RuntimeError as e:
            if "roof returns:" in str(e) and (d / "points.npy").is_file():
                start_out = _relabel_class5_and_finish_start(row, count)
            else:
                raise
    summary_out = sh([PY, str(KIT / "laser.py"), str(d), "summary"])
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
        "laser_summary": summary_out[-1200:],
        "low_roofs": low_out[-1200:],
        "parts_list": parts_out[-2000:],
    }


def render_closeup(row: str) -> str:
    """Render close-up street-level front-left and front-right views of the built model (0 tokens)."""
    d = WORK / row
    out = d / "closeup.png"
    code = f"""
import asyncio
from collections import deque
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
facts = json.loads((d / "facts.json").read_text()) if (d / "facts.json").is_file() else {{}}
active_cams = [Path(p["file"]).stem for p in facts.get("photos", []) if str(p.get("file", "")).startswith("photo-")]
for cam_name in (active_cams or expected_cams):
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
- Dropping unusable cameras: if a projected photo (`photo-1`, `photo-2`, or even `photo-0` when other views are clear) is looking at the wrong building, blocked by another building, or > ~60% occluded by a tree/truck so it cannot pass the gate's `outline` check despite accurate marks, drop it instead of spinning or returning `blocked`: remove its entry from `facts.json["photos"]` and `spec["photos"]` (and any `openings` referencing it), and record the dropped filename and reason in `spec["unresolved"]`. Keep at least 2 usable cameras whenever available; only return `status: "blocked"` if no camera has a usable view of the building.
- Check for chamfered/3-sided front or side bays, exact window pane groupings (e.g. 3 pairs = 6 panes), exact door count and color, porch lattice on both sides, small porch windows, and true foundation/siding colors.
- Window alignment & proportions: windows in the same story row, gable pair, or bay tier must share matching width, sill height, and head height unless `front-ref.png`/zoom clearly shows a different-sized window (e.g. small stair/bath window). Never let power lines, hedges, porch railings, or 360° blur shrink or shift one window's `px` box relative to its unobstructed twin — expand `px` (or match dimensions) to align with the twin.
- Dormers, cross-gables, and mansards: never leave a visible dormer, cross-gable, or bay face blank without verifying against `photo-0`/`photo-1`/`photo-2`. On mansard roofs, project dormers out to the mansard face/eave so the sloped mansard roof never clips the lower half of dormer windows.
- Put `photo-1` axis-aligned openings under `spec["openings"]` with `"photo": "photo-1"` (NOT raw `spec["parts"]`, which skips `off_wall()`). Only put angled-wall windows placed via `{KIT}/photo.py`'s `placed()` and guessed back openings in `spec["parts"]`.
- Use `{PY} {KIT}/photo.py DIR --photo photo-1 zoom U0 V0 U1 V1 ...` on the front porch or tight corners so downspouts or neighbor windows are never included in `px` (note: before the first `apply`/`finish`, pass pixel boxes `U0 V0 U1 V1` to `photo.py zoom`; part-name zooms and `triangulate.py` require a solved camera in `solved.json` first). For exact 3D coordinates of a bay corner, porch column, or fence post seen in 2+ solved photos, use `{PY} models/triangulate.py DIR photo-0:u0,v0 photo-1:u1,v1`. Do NOT assume a two-family house has two front doors: zoom in on the front porch to verify exact door count (1 vs 2), mailboxes, and whether a dark opening behind the railing is a door or a window.
- Always include `"Data by Cyvl, CC BY 4.0, https://openstreet3d.org"` in `notes`, and document unseen walls/guesses in `unresolved`.
- Anti-loop & iteration discipline (STRICT):
  - Never hill-climb camera `marks` or `spec.json` blindly: before editing marks on a camera, run `{PY} {KIT}/photo.py DIR --photo <cam> marks` and inspect `compare.png` to identify the specific outlier mark(s) or geometry mismatch.
  - Cap camera-mark tuning to at most 2 targeted edits per camera per pass. If metrics oscillate or stop improving after 2 edits, keep the best state, inspect `compare.png` and `views.png`, and stop — do NOT run repeated `edit_file` -> `model.py finish` loops chasing micro-improvements.
  - Once `model.py finish` passes the gate with zero audit warnings and `compare.png`/`views.png` look aligned (note: `edge-aligned` cameras often still report a larger `corner_px` against raw hand-clicked marks even when the wireframe fits), STOP immediately and return `status: "ready"`.
- Mandatory final self-check: once `model.py finish` passes the gate with zero warnings, read `views.png` and `compare.png` in parallel to verify (a) aligned window rows/pairs, (b) non-blank dormers/gables/bays, (c) unclipped mansard dormers, (d) accurate porch steps/posts/railings, and (e) aligned red wireframes on unobstructed cameras before returning `status: "ready"`.
- Do NOT run `model.py save` or git commands; stop once `model.py finish` passes the gate with zero `overhanging`/`doubled`/`Not watertight` warnings and the visual self-check is clean.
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


async def model_one(row: str, prep: dict) -> dict:
    model_tier = args.get("model", "inherit")
    reviewer_tier = args.get("reviewer_model", "inherit")
    max_rounds = int(args.get("max_rounds", 2))
    solve_all = bool(args.get("solve_all", True))
    model_id = args.get("model_id", "gemini-3-pro")

    d = prep["dir"]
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

Laser summary:
{prep['laser_summary'] or '(none)'}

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
        audit = await asyncio.to_thread(deterministic_audit, row, prep["photos"] if solve_all else None)
        closeup = await asyncio.to_thread(render_closeup, row)
        log(f"[{row}] Deterministic audit ok={audit['ok']} issues={audit['issues']}")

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
6. If the modeler dropped a `photo-N` camera (missing from `compare.png`/`solved.json` and noted in `spec["unresolved"]`), check the original `photo-N.png`: accept the drop if that view truly shows the wrong building, another structure blocking it, or > ~60% tree/truck occlusion; flag it only if the dropped photo was actually clear and usable.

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
            f"and run `{PY} models/model.py finish {row}` until all genuine issues and audit warnings are gone. "
            f"Do NOT loop on camera marks: run `photo.py --photo <cam> marks` once, make at most 2 targeted mark edits per camera, then inspect `compare.png`/`views.png` and finish once the gate passes and the reported issues are resolved."
        )
        res = await modeler(fix_prompt, MODELER_SCHEMA)
        rebuttals = res.get("rebuttals") or []
        log(f"Modeler fix #{attempt}: {res['status']} — {res['summary']}" + (f" | rebuttals={rebuttals}" if rebuttals else ""))

    del modeler
    return {"row": row, "approved": approved, "issues": last_issues}


rows = [str(r) for r in (args.get("rows") or ([args["row"]] if "row" in args else []))]
if not rows:
    raise SystemExit("Pass Args={'row': '<row>'} or Args={'rows': ['<row>', ...]}")

fresh = bool(args.get("fresh", False))
count = int(args.get("count", 3))
do_save = bool(args.get("save", True))
model_id = args.get("model_id", "gemini-3-pro")
n_workers = min(len(rows), max(1, int(args.get("workers", args.get("batch_size", 5)))))


async def safe_model_one(row: str, prep: dict) -> dict:
    try:
        return await model_one(row, prep)
    except BudgetExceeded:
        raise
    except Exception as e:
        log(f"[{row}] ERROR modeling: {e}")
        return {"row": row, "approved": False, "issues": [f"workflow error: {e}"]}


queue = deque(rows)
prep_lock = asyncio.Lock()
save_lock = asyncio.Lock()
results_by_row: dict[str, dict] = {}
done_count = 0


async def run_worker(slot: int):
    global done_count
    while queue:
        r = queue.popleft()
        try:
            async with prep_lock:
                prep = await asyncio.to_thread(prep_row, r, fresh, count)
            log(f"[slot {slot}] Prepared {r} ({', '.join(prep['reads'])})")
        except Exception as e:
            log(f"[slot {slot}] ERROR prepping {r}: {e}")
            results_by_row[r] = {"row": r, "approved": False, "issues": [f"prep error: {e}"]}
            done_count += 1
            continue

        res = await safe_model_one(r, prep)
        if do_save and res.get("approved"):
            try:
                async with save_lock:
                    save_out = await asyncio.to_thread(
                        sh, [PY, "models/model.py", "save", r, "--model", model_id, "--thinking", "unknown"]
                    )
                log(f"[slot {slot}] {save_out.splitlines()[0] if save_out else f'Saved {r}'}")
            except Exception as e:
                log(f"[slot {slot}] ERROR saving {r}: {e}")
                res["save_error"] = str(e)
        results_by_row[r] = res
        done_count += 1
        log(f"[slot {slot}] Finished {r} (approved={res.get('approved')}) — {done_count}/{len(rows)} complete")


phase(f"Worker Pool ({n_workers} slots, {len(rows)} buildings)")
if n_workers > 1:
    await parallel(range(1, n_workers + 1), run_worker)
else:
    await run_worker(1)

results = [results_by_row[r] for r in rows]

if do_save and any(r["approved"] and not r.get("save_error") for r in results):
    phase("Rebuild Walk & Check")
    sh([VENV_PY, "tools/walk.py", "--models"])
    sh([VENV_PY, "tools/make.py"])
    check_out = sh(["python3", "tools/check.py"])
    log(check_out.splitlines()[-1])

usage = tokens_used()
log(f"Workflow tokens: total={usage['total_tokens']:,} (in={usage['input_tokens']:,}, out={usage['output_tokens']:,}, cache_read={usage['cache_read_tokens']:,})")
print(json.dumps({"results": results, "tokens": usage}, indent=1))
