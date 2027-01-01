# Modeling a Building from Cyvl 360° Street Photos

This guide explains how to find, project, and use Cyvl's November 2025 street-level 360° panoramas (CC BY 4.0, [openstreet3d.org](https://openstreet3d.org)) to build a finished 3D building model in `models/specs/<row>.json`—either instead of an assessor photo or to capture multiple sides of a house.

## Why 360° panoramas?

Cyvl's Somerville scan includes 38,469 equirectangular 360° photos (`5376 × 2688` JPEG), spaced roughly every 25–30 ft along every driven street. Compared to a single assessor photo or the front/rear dash cameras:

- **Every angle is available:** You can project a flat rectilinear view aimed directly at the front-left 3/4 corner, straight-on front, front-right 3/4 corner, and sometimes even the rear gable through a driveway gap on the parallel street behind.
- **No assessor-site scraping required:** Cyvl's `panoramicImagery.parquet` index and CloudFront JPEGs are public under CC BY 4.0.
- **Known capture date:** Every panorama carries an exact microsecond UTC timestamp (`2025-11-17` to `2025-11-24`), so the Walk's Model card shows the real photo date instead of "with no date."

## Prerequisites

1. The standard modeling environment from [models/WORKFLOW.md](../models/WORKFLOW.md) (`sources/models/venv`, `sources/lidar/`, and `sources/city/`).
2. `ffmpeg` with the `v360` filter (`brew install ffmpeg`).
3. `pyarrow` in `sources/models/venv` if you don't already have `data/street-photos/` tiles:

```sh
uv pip install --python sources/models/venv/bin/python pyarrow
```

## Step 1: Fetch the Cyvl 360° index (once)

```sh
sources/models/venv/bin/python models/cyvl_photos.py fetch
```

This downloads `sources/cyvl/panoramicImagery.parquet` (~2 MB, git-ignored) and checks its SHA-256 digest.

## Step 2: Find nearby 360° photos for a building

```sh
sources/models/venv/bin/python models/cyvl_photos.py find "19 Banks St"
# or by building row:
sources/models/venv/bin/python models/cyvl_photos.py find row:103099 --radius 180
```

This resolves the building's footprint centroid from `data/footprints.csv`, transforms Cyvl's WGS84 camera coordinates to EPSG:2249 (applying Somerville's `[1.78, -3.86]` ft WGS84→NAD83 shift), computes the exact compass bearing and relative yaw from each camera to the building, and stars (`*`) the top distinct viewing angles.

### Choosing good angles for camera calibration

- **Best primary photo (`photo-0`):** A **3/4 oblique view at 65–95 ft** (showing the full front elevation *and* one full side elevation). Depth along both `x` and `y` makes `solve.py`'s camera solver and edge alignment much more accurate than a straight-on shot.
- **Best second photo (`photo-1`):** The **opposite 3/4 view** (e.g., front-right if `photo-0` was front-left). Useful when a utility pole, tree, or bush hides part of the front, or when there is an angled corner bay or side wing on the other side.
- **When a 3rd photo helps:** Mostly on **corner lots** or wide-setback houses where a third street elevation is visible. On tight inner-street lots where neighbors are ~12 ft away, two photos already cover everything visible from the street.

## Step 3: Preview projected rectilinear views (optional)

Before starting a model, you can inspect the top 4 flat views:

```sh
sources/models/venv/bin/python models/cyvl_photos.py extract "19 Banks St" --count 4
```

Each 360° panorama is projected with `ffmpeg`:

```sh
ffmpeg -i pano.jpg \
  -vf "v360=e:flat:yaw=<rel_yaw>:pitch=<pitch>:h_fov=78:v_fov=56:w=1600:h=1152:interp=lanczos" \
  -q:v 2 view.jpg
```

- `yaw` is `(bearing_to_house - camera_heading)`, normalized to `[-180, 180]` (positive turns right).
- `pitch` is automatically tilted up (`4°`–`18°`) toward mid-height of the house from the 6.7 ft roof-mounted camera.
- Views and a `manifest.json` (with URLs, capture dates, SHA-256 digests, and CC BY 4.0 credit) are written to `sources/cyvl/views/<row>/`.

## Step 4: Start the model with automatic Cyvl attribution

```sh
sources/models/venv/bin/python models/cyvl_photos.py start "19 Banks St" --count 2
# On a corner lot or wide-setback building, prepare 3 or 4 angles:
sources/models/venv/bin/python models/cyvl_photos.py start "19 Banks St" --count 4
```

This single command:

1. Projects the best 3/4 view (`photo-0.jpg`) and runs `models/model.py start row:<row> --photo ...` (which surveys LiDAR, drafts the roof, and draws `read.png`).
2. Projects each additional distinct angle (`--count`, default `2`) as `photo-1.png`, `photo-2.png`, … inside `sources/models/work/<row>/`, along with a numbered pixel grid (`read-1.png`, `read-2.png`, …) for each.
3. Writes full provenance into `sources/models/work/<row>/facts.json` for every photo (`url`, `taken`, `sha256`, `credit: "Data by Cyvl, CC BY 4.0, https://openstreet3d.org"`, `license: "CC BY 4.0"`).

## Step 5: Model and solve (single- or dual-photo)

1. **First pass (`photo-0`):** Follow [.claude/skills/model-house/SKILL.md](../.claude/skills/model-house/SKILL.md) as usual—inspect `read.png` and `laser.png`, write `reading.json`, and iterate with:

   ```sh
   sources/models/venv/bin/python models/model.py apply <row> --model "<model>" --thinking unknown
   ```

2. **Optional second camera (`photo-1`):** You can include `"photo-1"` directly under `"more"` in `reading.json` before `apply`, or add `"photo-1"` marks and edges (read from `read-1.png`) under `spec["photos"]["photo-1"]` in `sources/models/work/<row>/spec.json` once `photo-0` fits cleanly. Add any pole-obscured or opposite-side openings under `spec["openings"]` with `"photo": "photo-1"` (so `shorthand.py` snaps them to the wall surface and runs `off_wall()` bounds checks—avoid adding plain axis-aligned openings directly to `spec["parts"]`, which bypasses `off_wall()`), and run:

   ```sh
   sources/models/venv/bin/python models/model.py finish <row>
   ```

   For an **angled wall** (such as a chamfered bay corner) seen in `photo-1`, use `sources/models/kit/building-models/photo.py`'s `placed(solved["cameras"]["photo-1"], spec["parts"], part, "photo-1")` helper to compute its `box` and `turn` and append that to `spec["parts"]`.

## Step 6: Save, check, and verify credit

```sh
sources/models/venv/bin/python models/model.py save <row> --model "<model>" --thinking unknown
sources/models/venv/bin/python models/model.py check
```

Because `models/model.py save` preserves `credit` and `license` on `sources.photos` and engine patch `0016-walk-credits-model-photo-sources.patch` forwards `photo_credits` into the Walk, clicking the finished building in the Walk will automatically display:

> **Model**  
> Illustration made *YYYY-MM-DD* from the outline and 2 photos taken 2025-11-20 (Data by Cyvl, CC BY 4.0, https://openstreet3d.org).

## Privacy and repository rules

- **Never commit raw photos or projected crops** (`sources/cyvl/` and `sources/models/work/` are git-ignored). Only `models/specs/<row>.json` is committed, and it contains only URLs, dates, digests, and geometry.
- **Always preserve CC BY 4.0 attribution** (`Data by Cyvl, CC BY 4.0, https://openstreet3d.org`) in `sources.photos` and `spec.notes`.
