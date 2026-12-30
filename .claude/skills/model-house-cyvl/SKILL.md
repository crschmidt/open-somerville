---
name: model-house-cyvl
description: Token-efficient workflow for modeling a Somerville building in 3D from Cyvl 360° street photos and LiDAR, with automated geometry audit and blind visual review.
---

# Model a Somerville house from Cyvl 360° photos

`PY` is `sources/models/venv/bin/python`, `KIT` is `sources/models/kit/building-models`, `DIR` is `sources/models/work/<row>`.

## Token-efficiency rules (follow strictly)

- **Never read kit source files** (`KIT/*.py`, `models/*.py`). Only read `KIT/READING.md` and `KIT/SPEC.md` if you are unsure of a JSON key.
- **Batch every independent read and command.** Inspect all 3 projected Cyvl views (`read.png`, `read-1.png`, `read-2.png`, plus `front-ref.png` if present) and `laser.png` in one parallel turn. Run all `laser.py box` queries in one shell call.
- **Use `models/cyvl_workflow.py` with `run_workflow`** to automate prep, modeling, deterministic geometry audit, close-up rendering, blind visual review, and save.

## Key rules that prevent model flaws

1. **Check all 3 angles before drafting (`read.png`, `read-1.png`, `read-2.png`):**
   - **Watch for 360° camera stitch seams (`yaw ≈ ±90°`):** Cyvl's roof-mounted GoPro Max 360° camera stitches its front and rear lenses at `yaw ≈ ±90°` (perpendicular to the street), which can produce a vertical blurry/ghosted band or apparent duplication of a column, railing, or opening on a straight-on view. Always cross-check any feature sitting near a blurry vertical seam against the other two 3/4 views before modeling it.
   - Look for **chamfered / 3-sided front or side bays** (do not flatten an angled corner bay into a 90° box).
   - Count **exact window panes and groupings** (e.g. `panes: 2` × 3 pairs = 6 panes on a sun porch, not 4).
   - Check the **porch layout**: exact door count (1 vs 2), column positions, steps aligned to the door, lattice under *both* sides of the porch if present, and small porch wall windows.
   - Sample **true sunlit colors**: foundation (red brick vs stone vs concrete), front door color, siding shade, and gable trim.
2. **Put `photo-1` axis-aligned openings in `spec["openings"]` with `"photo": "photo-1"`, NOT raw `spec["parts"]`:**
   - Entries in `spec["openings"]` get `auto: True`, automatic wall-surface snapping, and `shorthand.py`'s `off_wall()` check.
   - Reserve `spec["parts"]` for **angled-wall openings** placed with `KIT/photo.py`'s `placed(cam, parts, part, "photo-1")` (which sets `box` and `turn`) and guessed back doors/windows.
3. **Zoom and triangulate before trusting occluded or tight corners:**
   - Run one batched `PY KIT/photo.py DIR --photo photo-1 zoom ...` on the front porch and any narrow side wall so you don't include a corner downspout or a neighbor's house window in a `px` box.
   - For any bay corner, porch column, or fence post visible in 2+ solved photos, run `PY models/triangulate.py DIR photo-0:u0,v0 photo-1:u1,v1` to get its exact 3D `(x, y, z)` directly from ray intersection.
4. **Zero audit warnings before review:**
   - `gate.json` passes on every camera (`off_the_wall == 0`, `odd_size == 0`, `buried == 0`).
   - `watertight True`, `loose pieces none`.
   - Zero `overhanging()` warnings (no opening edge sticks past its host wall).
   - Zero `doubled()` warnings and zero `backs.py` `<<` flags left unexplained.
5. **Preserve Cyvl attribution:**
   - Never commit photos (`sources/cyvl/`, `sources/models/work/` are git-ignored).
   - Keep `Data by Cyvl, CC BY 4.0, https://openstreet3d.org` in `spec.notes` and `sources.photos`.

## Running the reusable workflow

Invoke `run_workflow` with `ScriptPath` set to `<repo>/models/cyvl_workflow.py` and `Args`:

```json
{"row": "101853", "fresh": true, "count": 3, "solve_all": true, "model": "inherit", "reviewer_model": "inherit", "max_rounds": 2, "save": true}
```

Or pass `"rows": ["101853", "103050"]` to fan out in parallel across multiple buildings.
