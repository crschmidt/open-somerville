"""inputs/: the parts of the source downloads that the pages are drawn from, small enough to check in.

    python3 tools/inputs.py        # write inputs/ again from sources/, after a source changes

A page build needs four sets of outlines and nothing else from the downloads. inputs/ keeps the files
that hold them, byte for byte as published, so their own digests in city/ still apply. It never holds
the assessor table, which has owner names. inputs/manifest.json gives each archive's digest and the
digest of the download it was cut from.

Builders read sources/ when the download is there and inputs/ when it is not.
"""
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import INPUTS, ROOT, load  # noqa: E402

PARTS = (".shp", ".shx", ".dbf", ".prj")
WHEN = (1980, 1, 1, 0, 0, 0)  # a fixed date, so the same source gives the same archive


def main():
    massgis, = load("massgis")
    _, town = massgis.town("somerville")
    city = next(x for x in json.loads((ROOT / "city/layers.json").read_text()) if x["name"] == "Buildings")
    wanted = [("parcels.zip", town.parcel_archive.path, town.parcel_archive.sha256, town.parcels.name),
              ("structures.zip", town.structure_archive.path, town.structure_archive.sha256, town.structures.name),
              ("towns.zip", town.boundary_archive.path, town.boundary_archive.sha256, town.boundary.name),
              ("city-buildings.zip", city["path"], city["sha256"], "Buildings")]
    INPUTS.mkdir(exist_ok=True)
    manifest = {}
    for name, source, digest, layer in wanted:
        raw = (ROOT / source).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest, f"{source} is not the edition city/ names"
        bundle, out = zipfile.ZipFile(io.BytesIO(raw)), io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for part in PARTS:
                info = zipfile.ZipInfo(layer + part, WHEN)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, bundle.read(layer + part), compresslevel=9)
        (INPUTS / name).write_bytes(out.getvalue())
        manifest[source] = dict(file=name, sha256=hashlib.sha256(out.getvalue()).hexdigest(), source_sha256=digest,
                                members=[layer + p for p in PARTS])
        print(f"inputs/{name}", f"{len(out.getvalue()):,} bytes of {len(raw):,}")
    (INPUTS / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")


if __name__ == "__main__":
    main()
