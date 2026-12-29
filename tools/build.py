"""Build every page, from what is checked in. This is what GitHub runs on a push.

    python3 tools/engine.py                      # once, or after engine.json or a patch changes
    python3 models/kit.py                        # once, or after models/kit.json changes
    .venv/bin/python tools/build.py              # the Walk, atlas, parcel map, street map and transit map
    .venv/bin/python tools/build.py --site _site # and copy what a visitor needs into a new folder
    .venv/bin/python tools/build.py --data       # first make the checked-in data again from sources/

A page build downloads no source data. --data needs the files in sources/ (docs/SOURCES.md) and changes
data/ and inputs/. Commit those. Everything else it writes is ignored by git.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SITE = ("index.html", "atlas.html", "LICENSE", "city", "data", "docs", "map", "scenes", "streets", "transit", "walk")


def run(name, *args):
    print(f"=== tools/{name}.py", *args, flush=True)
    subprocess.run([sys.executable, str(ROOT / "tools" / f"{name}.py"), *args], check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", action="store_true", help="make data/ and inputs/ again from sources/ first")
    parser.add_argument("--site", type=Path, help="copy the finished site into this new folder")
    args = parser.parse_args()
    if args.site and args.site.exists():
        raise SystemExit(f"{args.site} is already there. Name a new folder.")
    if args.data:
        for name in ("make", "walk", "pages"):
            run(name, "--data")
        run("inputs")
    for name in ("walk", "make", "pages", "check"):  # the atlas links to the Walk only when the Walk is there
        run(name)
    if args.site:
        args.site.mkdir(parents=True)
        for name in SITE:
            if (ROOT / name).is_dir():
                shutil.copytree(ROOT / name, args.site / name, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
            else:
                shutil.copy2(ROOT / name, args.site / name)
        (args.site / ".nojekyll").touch()
        print(args.site, f"{sum(p.stat().st_size for p in args.site.rglob('*') if p.is_file()):,} bytes")


if __name__ == "__main__":
    main()
