"""Fetch the pinned shared code into .engine/ and point it at this repository.

    python3 tools/engine.py            # fetch the commit in engine.json, apply our patches, install the viewer packages
    python3 tools/engine.py --check    # say whether .engine/ is that commit with those patches

The other tools call load(). The shared code finds a city by looking in its own cities/ folder and
writes under its own root. load() adds this repository's city/ folder to the first and replaces the
second, so the shared code runs unchanged and every output lands here.
"""
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / ".engine"
INPUTS = ROOT / "inputs"
STAMP = ENGINE / ".open-somerville-engine"
CONFIG = json.loads((ROOT / "engine.json").read_text())


def wanted():
    """What .engine/ should hold: the commit, the folders and the exact patches."""
    h = hashlib.sha256(json.dumps([CONFIG["repository"], CONFIG["commit"], CONFIG["paths"]]).encode())
    for p in CONFIG["patches"]:
        h.update((ROOT / p).read_bytes())
    return f"{CONFIG['commit']} {h.hexdigest()}"


def ready():
    return STAMP.is_file() and STAMP.read_text() == wanted()


def fetch():
    def git(*args):
        subprocess.run(["git", "-C", str(ENGINE), *args], check=True)
    ENGINE.mkdir(exist_ok=True)
    STAMP.unlink(missing_ok=True)
    if not (ENGINE / ".git").is_dir():
        git("init", "-q")
        git("remote", "add", "origin", CONFIG["repository"])
    git("remote", "set-url", "origin", CONFIG["repository"])
    git("config", "remote.origin.promisor", "true")
    git("config", "remote.origin.partialclonefilter", "blob:none")
    git("sparse-checkout", "set", "--no-cone", *CONFIG["paths"])
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", CONFIG["commit"])
    git("checkout", "-q", "--force", "--detach", CONFIG["commit"])
    git("clean", "-fdq")  # files an earlier patch added; .engine/ holds nothing of ours
    for p in CONFIG["patches"]:
        git("apply", str(ROOT / p))
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--silent"], cwd=ENGINE / "viewer", check=True)
    STAMP.write_text(wanted())


def checked_in(path):
    """The bytes of the archive in inputs/ that stands in for a source download, checked against its digest."""
    entry = json.loads((INPUTS / "manifest.json").read_text())[path]
    raw = (INPUTS / entry["file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise SystemExit(f"inputs/{entry['file']} differs from inputs/manifest.json")
    return raw, entry["source_sha256"]


def archives(common):
    """Let the shared reader use inputs/ when a download is not here. The edition must be the one the profile names."""
    shared = common.archive

    def archive(entry, refresh=False):
        if refresh or (ROOT / entry.path).is_file() or not (INPUTS / "manifest.json").is_file():
            return shared(entry, refresh)
        try:
            raw, source = checked_in(entry.path)
        except KeyError:
            return shared(entry, refresh)
        if source != entry.sha256:
            raise SystemExit(f"inputs/ was cut from another edition of {entry.title}. Run tools/inputs.py")
        return zipfile.ZipFile(io.BytesIO(raw))
    archive.checked_in = True
    if not hasattr(shared, "checked_in"):
        common.archive = archive


def load(*modules):
    """Import shared modules with this repository as their root. Returns them in order."""
    if not ready():
        raise SystemExit("The shared code is missing or out of date. Run python3 tools/engine.py")
    if str(ENGINE) not in sys.path:
        sys.path[:0] = [str(ENGINE), str(ENGINE / "medford")]
    import cities
    folder = str(ROOT / "city")
    if folder not in cities.__path__:
        cities.__path__.append(folder)
        shared = cities.available
        cities.available = lambda: sorted({*shared(), *(p.stem for p in (ROOT / "city").glob("*.py"))})
    if importlib.util.find_spec("shapely"):  # a tool that reads no outlines may run without the build libraries
        common = importlib.import_module("massgis.common")
        common.ROOT = ROOT
        archives(common)
    out = []
    for name in modules:
        module = importlib.import_module(name)
        if hasattr(module, "ROOT"):
            module.ROOT = ROOT
        out.append(module)
    return out


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(0 if ready() else "The shared code is missing or out of date. Run python3 tools/engine.py")
    if not ready():
        fetch()
    print("Shared code ready:", CONFIG["commit"][:12], "with", len(CONFIG["patches"]), "patches")
