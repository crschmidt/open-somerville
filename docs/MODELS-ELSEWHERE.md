# Model a building in another city

How to use this project's modeling kit somewhere else: one assessor photo and the public USGS laser scan in, one 3D model of a real building out. It covers one building. [models/WORKFLOW.md](../models/WORKFLOW.md) is the working manual for Somerville, written mostly for AI agents. You need it only after the setup here.

**The short version.** [Set it up](#set-it-up) once, save a photo of the house's front, and run one command:

```sh
sources/models/venv/bin/python models/model.py start --osm "109 Rock Island Rd, Quincy, MA" --photo front.jpg
```

It finds the outline and the street on OpenStreetMap, gets the laser points from USGS, and drafts the walls and roof. Then you, or an AI agent, [read the photo](#model-it) to add the doors, windows and porches.

**What has been tried.** On December 29, 2026, we modeled one house in Quincy, Massachusetts, from start to finish: a 1915 bungalow, with a roof 0.07 ft off the laser at the median. That used outlines from the state. The command above came later. It drafted the same house as well, and we saved our finished model on top of its data. We also ran it for 20 houses in Quincy, Chicago, Seattle and Portland, Maine, as far as the draft and with no photos. 16 roofs came out within 0.4 ft of the laser at the median. 1 in Seattle and 3 in Portland did not. We then finished one more with this command: a two-story house in St. Charles, Illinois, 0.06 ft off the laser at the median, from a street-level picture and no assessor's data. Please tell us how yours goes.

## What you get

- A GLB of the building, in meters with y up, and a JSON record it can be built from again.
- A label on every part: `laser`, `photo`, `record`, `reported` (a person told us) or `guess`. The back of a house is nearly always the laser's shape with guessed doors and windows, because no photo shows it.
- Scores against the laser and the photo.

Putting the models on a map is separate work. See [Show them](#show-them).

## Check these first

Any one of the first four can stop you.

| You need | Check |
| --- | --- |
| The house on OpenStreetMap, drawn as a building | Look on [openstreetmap.org](https://www.openstreetmap.org/). If it is missing, you can add it there |
| A laser scan, with the ground labeled | USGS has one of most places. The command says what it found |
| A photo of the building's front, with some roof corners in view | Your assessor's website is the usual place. Your own photo from the sidewalk works too |
| The right to use the photos | Read your assessor's terms, and ask. Somerville's answer is in [SOURCES.md](SOURCES.md) and says nothing about your city |
| An assessor's sketch and floor areas | Optional, but they settle wall sizes and which parts are porches |
| Someone, or an AI model, to read the photo | It took an agent about 10 minutes. We use Claude Opus. A smaller model did visibly worse |

## Set it up

Needs Python 3.13, Git 2.25 or later and [uv](https://docs.astral.sh/uv/).

**1. Clone this repository and install.** It is about 80 MB.

```sh
git clone https://github.com/crschmidt/open-somerville.git yourcity-models
cd yourcity-models
python3 models/kit.py
uv venv --python 3.13 sources/models/venv
uv pip install --python sources/models/venv/bin/python -r sources/models/kit/building-models/requirements.txt
```

**2. Check that it works.** Before you change anything, build a finished Somerville house from its record. It needs no photo or laser data.

```sh
sources/models/venv/bin/python models/rebuild.py 106240
```

It says "1 models built" and writes `models/glb/106240.glb`, which you can [open](#show-them).

**3. Take Somerville out.** If its models stay, `save` stops at the first one, because it is not in your tables. The last folder publishes our website on each push to `main`.

```sh
git rm -rq models/specs models/shapes models/batches data city inputs .github
rm -rf models/glb
git remote rename origin somerville
```

The rest can stay. `tools/`, `engine.json` and `engine-patches/` build our map, and nothing here runs them. Keep [LICENSE](../LICENSE): the code is MIT. `.gitignore` already leaves out `sources/` and `models/glb/`, where downloads and built models go. Change `AGENTS.md` before an AI agent works in your copy: its rules are for Somerville.

## Get the photo

Save it by hand, and the assessor's sketch and first floor area if there are any.

- Read the site's terms first. Google's restrict what you may make from Street View, so check them before you use or share a model made from it.
- A photo straight from a camera works best. A street-level picture from a map site is stitched together and slightly warped. In St. Charles, heights near the ground came out about 1 ft low, so we took door sills from the laser and only the sides from the picture.
- Keep the photo out of your repository. It can show people and license plates, and the original file can hold the place it was taken. Link to it instead.
- An assessor's page often names the owner and shows sales and values. None of that belongs in a model.

## Model it

It goes best with a free-standing house whose front and one side show. Rows, mansards and houses behind trees are harder. `PY` is `sources/models/venv/bin/python`.

First see whether it finds the right building and street:

```sh
PY models/gather_osm.py "109 Rock Island Rd, Quincy, MA" --find
```

It prints a link to the building on OpenStreetMap. Then start. Only the address is required:

```sh
PY models/model.py start --osm "109 Rock Island Rd, Quincy, MA" --photo front.jpg --photo-url https://example.org/front.jpg --sketch sketch.jpg --first-floor 1072 --wall "vinyl siding"
```

It takes under a minute, and sends the address to OpenStreetMap and the place to USGS. [gather_osm.py](../models/gather_osm.py) does the finding. When it gets something wrong:

| Trouble | Use |
| --- | --- |
| It does not know the address, or finds the wrong place | `--at LAT,LON` in place of the address |
| It says the spot is not on a building. Many towns have no house numbers on OpenStreetMap, so it guesses a spot along the street, often between two houses | Compare your photo with the houses on either side, on a map with aerial photos: the number of floors, and which side the garage is on. Then use `--building` |
| It picks a garage, or the house next door | `--building` and the number from the building's OpenStreetMap link |
| The front faces another street, as on a corner | `--street "Example Rd"` |
| It picks an old scan | `--scan` and a name from its list |
| It moves the outline to the wrong place | `--as-drawn` |

It moves the outline, 8 ft at most, to sit on the laser's roof, because maps are often traced from photos taken at a slant. In our tests that was usually 2 to 5 ft. Many scans do not label buildings: it says so, and takes the points over the outline as the roof, so trees over the house can spoil the draft.

**Stop here and check the draft** in `read.png` and the printed lines:

- The street is at the bottom of the plan. If not, use `--street`.
- The roof's median miss is under about 0.3 ft. A large miss on a plain roof usually means trees, or an outline that is wrong. The four bad drafts in our test were off by 0.7 to 1.9 ft.
- It printed no `CHECK`.

To start again, move the folder it made in `sources/models/work/` somewhere else.

Then read the photo into `reading.json`. The method is [the model-house page](../.claude/skills/model-house/SKILL.md), which a person or an agent can follow, with the kit's `READING.md` and `SPEC.md` beside it. Then:

```sh
PY models/model.py apply <row> --by-hand      # or --model ID --thinking LEVEL, if an AI read the photo
PY models/model.py save <row> --by-hand
```

`apply` builds the model and scores it. Look at `review.png` and the full `views.png` even if it passes. The scores miss what a person sees at once: a bare back, a roof that stops short. In Quincy a notch in the back of the roof passed with 99.3% of points within 1 ft. No score catches a house turned back to front.

Two settings go in the work folder's `spec.json` by hand, and `model.py finish <row>` builds with them. Set them last, because `apply` refuses to run over a `spec.json` that was edited:

- `"slice": 5` for a one-story house. The floor area check cuts the model 11 ft up, which is above its walls.
- `"margin": 30` for more ground around the house, when a fence stands far in front of it.

[lot.py](../models/lot.py), which draws the lot line on the photo for placing fences, reads Somerville's parcels and will not work.

`<row>` is the building's OpenStreetMap number. `save` writes `models/specs/<row>.json` and builds `models/glb/<row>.glb` from it. Commit the record and not the GLB.

## If OpenStreetMap is not enough

If the house is missing there or badly drawn, and your city has a better outline, write your own version of `gather_osm.py`. Everything after it reads only the folder it makes, `sources/models/work/<row>/`: `facts.json`, `points.npy`, `photo-0.png`, and `sketch-0.png` if there is one. Run it once and look at those files to see what yours has to write.

- The outline, the neighbors and the points share one frame, in US survey feet: x runs from the street to the back, y is + on the left seen from the street, and z is up from typical ground. **This is the easiest thing to get wrong.**
- It also adds the building to `data/footprints.csv` and `data/building-parcel-overlaps.csv`, which the scripts use to check that a model still belongs to its building.
- `check()` in `models/model.py` accepts any grid only when `snapshot` is `osm`. Change that for your own.
- [find_scan.py](../models/find_scan.py) lists the USGS scans over a spot and what they label. Ask your city or state whether it has a copy with buildings labeled.

## Show them

**One house by itself, with no map.** `apply` already draws `views.png`, four views of the model. To turn it around in a browser, use the kit's own offline viewer:

```sh
PY sources/models/kit/building-models/pack.py sources/models/work/<row>
```

Then open `package/viewer.html` in that work folder. It is one file that needs no server, holds no photo, and has a button that colors each part by its source. It needs the work folder, and downloads its two libraries the first time. Do not share the `record.json` beside it: the kit writes Cambridge's website into its links. Use the one in `models/specs/`.

With only a GLB, open it in Blender or a web viewer such as [glTF Viewer](https://gltf-viewer.donmccurdy.com/).

**On a map.** Turn the GLB by `frame.x_axis_deg` and move it to `frame.origin` and `frame.z0_navd88_ft` in the record. Its `ground` part is only a slab to stand on, so leave that out.

Credit OpenStreetMap contributors where you show the model, under its [license](https://www.openstreetmap.org/copyright).

Our atlas and Walk can draw them, but that means setting up the shared code for your city as well. [SHARED.md](SHARED.md) says what that takes.

## Tell us

If you try this, open an issue on [Open Somerville](https://github.com/crschmidt/open-somerville/issues) and say where it broke. Changes to the kit itself belong in [Open Cambridge](https://github.com/burhanazeem/open-cambridge). The ones we would offer are at the end of [WORKFLOW.md](../models/WORKFLOW.md).
