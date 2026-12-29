# Open Somerville

An open 3D map of Somerville, Massachusetts: tax parcels, buildings and zoning districts, each with the public record it came from, and a street-level Walk. It is a sister to [Open Cambridge](https://github.com/burhanazeem/open-cambridge) and [Open Medford](https://github.com/natea/OpenMedford).

[Build the pages](#build-the-pages) first. Then `atlas.html`, the flat parcel map in `map/index.html` and `transit/index.html` open in a browser with no server and no network. The atlas then shows plain blocks: it needs a server to load the measured roofs as you zoom in. The Walk and the street map need a server:

```sh
python3 -m http.server 8274 --bind 127.0.0.1
```

Then open <http://localhost:8274/>, which links to all of them.

**First version.** Nothing has been checked on the ground. A building finished after spring 2021 has no height or a wrong one. See [sources and limits](docs/SOURCES.md).

## This repository holds Somerville, not the code

| Folder | What it holds |
| --- | --- |
| `city/` | Somerville's values: where each source is, its date, size and digest |
| `data/` | Tables and layers made from the downloaded sources |
| `inputs/` | The outlines the pages are drawn from, cut from the downloads without the assessor table |
| `models/` | Finished models of single buildings: a saved record for each, from which the build makes a GLB in `models/glb/`, not checked in. `models/shapes/` has roofs and wall tops measured from the laser scan, one compressed file for each map tile, for the atlas and for the Walk, which draws its own windows on them |
| `scenes/` | Models of whole streets, drawn in the Walk in place of the made-up street: a GLB for each and a record of where it stands and what it rests on |
| `tools/` | The order of the build, and the steps only Somerville has |
| `engine.json`, `engine-patches/` | Which commit of the shared code to use, and twelve patches to it |

The builders and the atlas viewer come from OpenMedford at a pinned commit. They are fetched into `.engine/` and are not kept here. [What the three cities share](docs/SHARED.md) explains why, and how the split could work for all of them.

**The pages are not checked in.** `atlas.html`, `map/`, `streets/`, `transit/`, `walk/` and most of `data/walk/` are built. A push to `main` builds them on GitHub, checks them and puts them on GitHub Pages ([.github/workflows/pages.yml](.github/workflows/pages.yml)). A pull request builds and checks them without publishing.

## Build the pages

Needs Python 3.13, Node and git. No source data is downloaded.

```sh
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
python3 tools/engine.py
python3 models/kit.py
.venv/bin/python tools/build.py
```

After changing one thing, `tools/walk.py --models`, `tools/walk.py --scenes`, `tools/walk.py --page`, `tools/make.py` or `tools/pages.py` rebuilds only that part. Then run `python3 tools/check.py`.

## Make the data again

Only when a source has a new edition:

```sh
.venv/bin/python tools/build.py --data
```

The MassGIS and City files download themselves and must match the digests in `city/`. Put four more in `sources/` first: the ground (`tools/walk.py --fetch`), `mbta_rapid_transit.zip` from MassGIS in `sources/massgis/`, and the OpenStreetMap extract and MBTA feed described in [docs/SOURCES.md](docs/SOURCES.md). Commit what changes in `data/` and `inputs/`.

A finished model needs `models/specs/<row>.json`. Then `.venv/bin/python tools/walk.py --models` builds its GLB, checks it against its building and packs it, and the Walk draws it in Illustrated mode.

To model a building in another city with the same scripts, see [docs/MODELS-ELSEWHERE.md](docs/MODELS-ELSEWHERE.md).

Heights and tree crowns are already in `data/`. To measure them again, run `tools/fetch_lidar.py` (about 1.4 GB) and `tools/heights.py`, then `tools/fetch_lidar.py --open` and `tools/canopy.py`.

## License

Code is under the [MIT License](LICENSE), from Open Cambridge. Source data keeps its publisher's terms, listed in [docs/SOURCES.md](docs/SOURCES.md).

An independent project. Not produced or endorsed by the City of Somerville or MassGIS.
