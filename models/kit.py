#!/usr/bin/env python3
"""Fetch the Open Cambridge building model scripts at the commit in models/kit.json. Run once, and after moving the pin.

    python3 models/kit.py                              # from GitHub
    python3 models/kit.py --from ../open-cambridge     # from a local clone that has the commit

The scripts go to sources/models/kit/ and are not edited. As a real checkout, they record their own commit in every
model. Two small files with Cambridge's names are written beside them,
which the scripts read to check that a row is the building it was:
the snapshot name, and each row's struct_id and largest parcel. Both come from data/ and are rewritten on each run.
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "sources/models"
KIT = HOME / "kit"
SCRIPTS = KIT / "building-models"
WORK = HOME / "work"
PIN = json.loads((ROOT / "models/kit.json").read_text())


def git(*args):
    r = subprocess.run(["git", "-C", str(KIT), *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def read(name):
    with (ROOT / "data" / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def index():
    """What the kit's identity.py reads, in the file names it expects."""
    foot = read("footprints.csv")
    parcel = {r["source_row"]: r["loc_id"] for r in read("building-parcel-overlaps.csv") if r["rank"] == "1"}
    (KIT / "layers").mkdir(exist_ok=True)
    (KIT / "data").mkdir(exist_ok=True)
    (KIT / "layers/catalog.json").write_text(json.dumps(dict(snapshot=foot[0]["snapshot"])))
    with (KIT / "data/building-dates.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["building_row", "building_id", "map_lot", "kind"])
        w.writerows([r["source_row"], r["struct_id"], parcel.get(r["source_row"], ""), "BLDG"] for r in foot)
    WORK.mkdir(parents=True, exist_ok=True)
    link = SCRIPTS / "work"  # the scripts look for building folders beside themselves
    if not link.is_symlink():
        link.symlink_to(WORK)


def ready():
    """Stop unless the scripts are the pinned ones, unedited."""
    if not (KIT / ".git").is_dir():
        sys.exit("Run python3 models/kit.py first.")
    if git("rev-parse", "HEAD") != PIN["commit"] or git("rev-parse", "HEAD:building-models") != PIN["tree"]:
        sys.exit("sources/models/kit is not at the commit in models/kit.json. Run python3 models/kit.py.")
    if git("diff", "--name-only", "HEAD", "--", "building-models"):
        sys.exit("The scripts in sources/models/kit were edited. Put the change in Open Cambridge, or undo it.")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--from", dest="source", default=PIN["repository"])
    source = a.parse_args().source
    pack = "git-upload-pack"
    if Path(source).is_dir():  # a local clone sends everything unless told it may leave files out
        source = str(Path(source).resolve())
        pack = "git -c uploadpack.allowFilter=true -c uploadpack.allowAnySHA1InWant=true upload-pack"
    if not (KIT / ".git").is_dir():
        KIT.mkdir(parents=True, exist_ok=True)
        git("init", "-q")
        git("config", "core.sparseCheckout", "true")
    (KIT / ".git/info/sparse-checkout").write_text("\n".join(PIN["paths"]) + "\n")
    git("config", "remote.origin.url", source)
    git("config", "remote.origin.uploadpack", pack)
    git("config", "remote.origin.promisor", "true")
    git("config", "remote.origin.partialclonefilter", "blob:none")
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", PIN["commit"])
    for name in ("layers/catalog.json", "data/building-dates.csv"):  # ours from an earlier run: index() writes them again
        (KIT / name).unlink(missing_ok=True)
    git("checkout", "-q", "--force", "--detach", PIN["commit"])
    ready()
    index()
    print(f"Kit at {PIN['commit'][:12]} in {SCRIPTS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
