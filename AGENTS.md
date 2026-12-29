# Working in Open Somerville

- This repository holds Somerville's values, data and pages. Shared code comes from the commit in [engine.json](engine.json). Do not edit `.engine/`. Fix shared code where it lives, or add a patch to `engine-patches/` and list it in [docs/SHARED.md](docs/SHARED.md).
- A file that would be wrong in another city belongs here. A file that would be right in any city belongs in the shared code.
- Read the source itself. Record its address, publisher, date, digest and terms in `city/`. Never guess a missing date.
- Never read or publish owner names, mailing addresses, values, sales or deeds.
- `atlas.html`, `map/`, `streets/`, `transit/`, `walk/` and most of `data/walk/`, and `models/glb/`, are built and not checked in. `data/` and `inputs/` are made from downloads and are checked in. Change the source or the tool and rebuild with `tools/build.py`, or `tools/build.py --data` when a source changed. Never edit any of them by hand.
- The state's parcel download has owner names in its assessor table, and the OpenStreetMap extract has phone numbers and emails. Neither is ever checked in, whole or cut down with those parts in it.
- A push to `main` publishes the site.
- A finished building model is a record in `models/specs/`, named by building row. Its GLB in `models/glb/` is built from the record by `models/rebuild.py` and not checked in. Photos stay out of the repository. A measured base shape is a record in a tile file in `models/shapes/`, changed only with `models/shape_tiles.py`. Run `tools/walk.py --models` after a change to either.
- Only `models/fetch.py` may ask the assessor's site for anything, and only for a batch the owner approved. Its archive, `sources/assessor/`, is never checked in.
- A building is a snapshot and a source row. A row alone changes meaning in the next edition.
- Run `python3 tools/check.py` before you share a change. Say what you did not verify.
- Commit, push or publish only when the owner asks.
