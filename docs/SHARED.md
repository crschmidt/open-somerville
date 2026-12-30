# What Cambridge, Medford and Somerville share

Measured on December 28, 2026 from Open Cambridge `8ba1fb78`, OpenMedford `ea11a70f` and this repository.

## The short version

- The three cities can share one body of code. Somerville is the test: it runs Medford's builders, atlas and Walk from a pinned commit, with no copy of Medford's or Cambridge's data.
- The shared code is small and the data is large. A full copy of OpenMedford is 503 MB, and all of its Python and JavaScript source is about 13 MB of that. Somerville's checkout of the shared code is 76 MB, most of it downloaded viewer packages.
- The two older projects are already drifting. Seven files conflicted when Medford last took in Cambridge's changes.

## Shared by all three today

| Part | Where it is now | How each city uses it |
| --- | --- | --- |
| City profile: grid, sources, dates, digests | `cities/` in OpenMedford | One file per city |
| Overlap rule for buildings, parcels and zones | `cross()` in `build.py` | Same function in all three |
| State plane grid (EPSG 2249), local feet from a city origin | the profile | Same grid, own origin |
| Rules for records: keep the source, digest, row and date; never guess | `AGENTS.md`, `evidence/README.md` | Same rules |
| MassGIS layers, the 2021 USGS laser scan, the MBTA feed | public sources | Same files or same survey. |

Cambridge's own repository does not have `cities/` yet. Nate offered it in [burhanazeem/open-cambridge#253](https://github.com/burhanazeem/open-cambridge/issues/253).

## Shared by Medford and Somerville

Cambridge publishes its own parcels, buildings and 3D models, so it does not need these. Any other Massachusetts town probably does.

| Part | Where it is now | State |
| --- | --- | --- |
| Parcels, structures, overlaps and atlas from state data | `massgis/` | Works for Somerville unchanged |
| Atlas page | `viewer/city-atlas.*` | Works with two small patches in [engine-patches](../engine-patches/) |
| Building heights from the laser scan | `medford/lidar_spike.py`, `lidar_heights.py` | The measuring is reusable. File names and the town number are fixed to Medford, so [tools/heights.py](../tools/heights.py) replaces the reading |

## Shared by all three: the Walk

Somerville now runs Medford's Walk through [patch 0003](../engine-patches/0003-walk-takes-a-city.patch). The table was measured before that.

| Walk code | Modules | Size |
| --- | ---: | ---: |
| Cambridge's Walk, everything it loads from `viewer/` | 711 | 8.9 MB |
| Medford's Walk, its own modules | 48 | 0.8 MB |
| Used by both | 42 | 0.5 MB |

The 42 are the real shared Walk: movement, bikes, terrain, trees, paving, windows, storefront parts, lighting and vehicles. Medford changed none of them. Cambridge has changed 14 since Medford forked, and its own Walk grew from 385 modules to 711. Medford also added two general ones that Cambridge does not have, `street-sound.mjs` and `street-people.mjs`. Thirteen of the 42 mention a Cambridge or Medford place by name, usually once to six times, so they need a look before they move.

**Medford's Walk is the better base for a new town.** It draws any town from outlines, heights and street data. Much of Cambridge's draws particular places. Patch 0003 moves everything true of Medford alone into one file, `medford/walk/src/city.mjs`, and lets its builders (`medford_walk/`, `medford_streets/`) take a town. Another city replaces that one file: Somerville's is [city/walk.json](../city/walk.json). With the patch, all 95 of Medford's Walk tests pass, and its ground, feel, fronts and skyline files rebuild byte for byte. Two of the tests had to be updated. Medford's street, sign and tile builds were not rerun, because that needs source files that were not downloaded here.

## Not shared, and should stay that way

Building models, place-by-place scenes, historical journeys, evidence records, tree lists, zoning rules, home pages, and every data file.

## How to split code from data

**Rule:** a file that would be wrong in another city is data, even if it is a script. A shared file never names a city.

1. **Now: pin and fetch.** [engine.json](../engine.json) names a repository, a commit and the folders needed. [tools/engine.py](../tools/engine.py) fetches only those. A Walk or atlas improvement reaches a city when it moves the pin, rebuilds and checks. Nothing is merged by hand.
2. **Next: one home for the shared code.** Land `cities/` in Open Cambridge (issue 253), then `massgis/`, the atlas page and the lidar method. Medford and Somerville both point there. Cambridge's outputs should stay byte for byte the same, which is the check Nate proposed.
3. **Then: the Walk.** Take patch 0003 into OpenMedford, then move the Walk and its builders to shared names, with the 42 modules beside them. Somerville already uses it this way, so the line between code and data has been tried.
4. **Later, if it helps: a separate repository** for the shared code, with every city depending on it, Cambridge included. By then it is a move, not a rewrite.

Starting with step 4 would be a mistake. It needs all three owners to agree and stops Cambridge's daily work, before anyone knows where the line falls.

## What Somerville had to work around

Each of these is a small change to the shared code that would help the next town.

| Problem | Fix here | Better fix |
| --- | --- | --- |
| Shared builders look for cities and write files only in their own repository | `tools/engine.py` redirects both | A setting for the city's folder |
| The atlas page says heights have unconfirmed terms and links to a parcel map. Both are true only of Medford | Patch 0001 | Take the patch |
| A long town was cut off in the opening view. Medford is nearly square, so it did not show | Patch 0002 | Take the patch |
| A profile has no place for a city's own public layers | [city/layers.json](../city/layers.json) | A section in the profile type |
| The lidar scripts name Medford's files and town number | `tools/heights.py`, `tools/canopy.py` | Read them from the profile |
| The Walk named Medford in its code, and took heights only from the City's own layers | Patch 0003 | Take the patch |
| The parcel map page named the City as the source of heights and MassGIS as the only source of outlines | Patch 0004 | Take the patch |
| Medford's Walk could not draw a finished building model, and Cambridge's loader is tied to its own Walk | Patch 0005: `medford_walk/models.py` packs a model, `medford/walk/src/models.mjs` draws it. It does nothing in a town with no models | Take the patch |
| The Walk made up every roof and eave from an outline and one height | Patch 0006: `medford_walk/shapes.py` packs roofs and wall tops measured from the laser scan into one file for each walk tile, `shapes.mjs` loads a tile's file when the Walk draws that tile, and `fronts.mjs` puts the Walk's own windows and doors on them. Without shapes, all 16,662 Somerville buildings are planned and drawn exactly as before | Take the patch |
| The atlas drew every building as a flat-topped block | Patch 0007: the page still starts with blocks. A town may list files of measured shapes by map tile (`meta.shapes`, and `t`, each building's tile), as `tools/make.py` does, and `viewer/atlas-tiles.mjs` loads the ones on screen once a roof is big enough to see. Finished models (`m`) go in the page's data. Without them the page draws as before | Take the patch |
| The atlas had no tree layer | Patch 0012: when a town embeds flat `[east, north, width, ...]` crown tuples (`c`) and `meta.trees` metadata, as `tools/make.py` reads from `data/walk/green/canopy.json.gz`, `viewer/city-atlas.*` draws them as anti-aliased flat 2D green dots sized by crown width with a **Trees** toggle, legend swatch and source note. Without them the page and controls are unchanged | Take the patch |
| In dense streets without a City tree inventory, the Walk dropped lidar-only street trees whose crown tops overhung the road or sidewalk (31.3% of Somerville crowns) and pinched tight-clearance crowns into narrow, high-base poles | Patch 0013: `standOff()` in `medford/walk/src/green-plan.mjs` moves each blocked lidar-only trunk to the nearest clear ground edge (preferring unpaved ground, avoiding buildings, within half a crown width capped at 22 ft) and passes `shift` and `lean` to `fit()` so the crown leans back toward its recorded top while the inspector card notes the shift; `fit()` lowers the clamped crown-base cap (16 ft max instead of 28 ft), raises the width floor and keeps wood branches spread across the crown; `viewer/green.js` adds more branches for mature crowns. Geometry mode still draws raw unshifted lidar tops | Take the patch |
| The Walk took OpenStreetMap's `width` tag as pavement. Here it is nearly always the width between property lines, so cars parked on the sidewalks. Medford's own sidewalk outlines hid this | Patch 0008: without City sidewalks, `medford/walk/src/street-widths.mjs` works out each street's width from the OpenStreetMap sidewalk lines beside it, and cars keep off those lines. A street with no sidewalk line takes a usual width for its class, or its tag when that is less | Take the patch |
| The Walk's ground had a point every 125 ft, each a 180 ft wide average, so front yards were often more than 1 ft off and hid low yard walls. A finer grid alone made the houses worse, because each stood on the ground at its middle | Patch 0009: a profile may name a narrower average (`average_ft`) and the ground to leave smooth around bridges (`bridges_ft`), which have no deck in the laser's ground. With a point every 25 ft or closer, finished models and measured shapes stand at their surveyed height, the lawn just outside a lot line is level with the yard, and yard walls lose most of the dark foot made for house fronts. The drawn ground is split along the same diagonals as the street pieces laid on it. Medford's grid file stays as it is, but its drawn ground changes slightly between posts. Its Walk was not run | Take the patch |
| The Walk did not show which parts of a building were measured, read from a photo or guessed. A model's record says so for each part, but packing threw it away | Patch 0010: `medford_walk/models.py` keeps each part's source, and **Show sources** in Display (`?sources=1` in a link) draws every building in flat colors by source, with a key. A building with no finished model is colored by rule in `sources.mjs`: laser roofs, walls on the map's outline, and what the Walk makes up. The rules must be kept true when the Walk's drawing changes. With the switch off, all 58 models have the same shapes and paint as before | Take the patch |
| The Walk drew every house lot as lawn, because Medford's City layers hold driveways and most towns have none | Patch 0011: a town may name a file of paved ground cut into the Walk's tiles (`PAVING`), as [tools/paving.py](../tools/paving.py) makes. It travels in each tile, is drawn as asphalt in Illustrated and as a record in Geometry, and keeps shrubs and mulch beds off it. Illustrated carries a wide paved front on from the lot line to the sidewalk. A town without one builds the same tiles as before. Medford's own build was not run | Take the patch |
| The Walk makes up every street front, and had no way to show one that was modeled whole | Patch 0014: a town may list street scenes in its manifest (`scenes`), as `tools/walk.py --scenes` does. `medford/walk/src/scenes.mjs` loads a scene's GLB near the walker, stands it on leveled ground that meets the Walk's own at the open ends, and leaves out the made-up ground, buildings, trees, lamps, signals and parked cars it replaces. Cars, people and the walker go round what stands on it. A town with no scenes gets the same Walk as before | Take the patch |
| A town may have better outlines than the state's, and the shared code reads only the state's | [tools/outlines.py](../tools/outlines.py) joins the two. Patches 0001, 0003 and 0004 let the pages name both | A second outline source in the profile |
| The street and transit pages name Medford in their text | [tools/pages.py](../tools/pages.py) changes the words as it copies them, and stops if they are not found | Read them from the profile |
| The Walk had no way to show things recorded on the street: signs, poles, painted lines, pavement scores | Patch 0015: a town may name an index of street layers in its manifest (`streetLayers`), as [tools/street_layers.py](../tools/street_layers.py) makes. Display then has a switch for each layer, with its count and color, and a click opens a card with the record and its photo. All are off until switched on, and `?layers=signs,curbs` in a link turns some on. The index holds every title, color and note, so the shared code names no town or publisher. A town without one gets no switches and asks for nothing. Medford's own build was not run | Take the patch |
| Finished building model cards did not display per-photo source credits (such as CC BY 4.0 street photography) | Patch 0016: `medford_walk/models.py` forwards unique `credit` strings from `sources.photos` as `photo_credits`, and `ui.mjs` displays them alongside the photo count and date in the Model card line. Models without photo credits render unchanged | Take the patch |
| The transit map builds every parcel outline again on each scroll event, about 350 ms a time | `tools/pages.py` keeps the path and redraws once a frame | Take the change |
| The Walk drew every rail line at street level | A list of underground routes in patch 0003 | Take the patch |

## Decisions for people, not code

- Burhan Azeem owns Open Cambridge. Steps 2 and 3 need his yes on issue 253.
- Nate Aune owns OpenMedford. Taking the patches and making the Walk take a city are his call.
- [Pull request 283](https://github.com/burhanazeem/open-cambridge/pull/283) by mterwiesch draws Somerville as scenery beyond the Cambridge line, from the same state outlines and laser scan. The two should share building heights in time instead of measuring twice.
