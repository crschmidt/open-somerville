#!/usr/bin/env python3
"""The queue of houses to model, so several people or agents can work at once and never on the same one.

    python3 models/jobs.py add BATCH            # its houses that have a photo in sources/assessor/ and no saved model
    python3 models/jobs.py claim [ROW]          # take the next one, or this one: makes its branch and worktree, and says what to do
    python3 models/jobs.py submit ROW           # in its worktree, after one commit: check it and hand it over for review
    python3 models/jobs.py done ROW [--keep]    # reviewed: remove the worktree, keep the branch, and clean its work folder unless --keep
    python3 models/jobs.py clean [ROW ...]      # what cleaning would delete, for these finished houses or all. With --delete, delete it
    python3 models/jobs.py back ROW WHY         # to the queue again
    python3 models/jobs.py block ROW WHY        # cannot be modeled now
    python3 models/jobs.py list

A job is one file in sources/models/queue/<state>/<row>.json. Taking one renames the file, which only one process can do.
Each house gets the branch model/<row>-<address> with one commit that adds or changes only models/specs/<row>.json. The worktrees share
this checkout's sources/ through a link, and each building has its own folder in it, so nothing is downloaded or copied.
Not named queue.py, which would hide Python's own module.
"""
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fetch  # noqa: E402

STATES = ("queued", "claimed", "review", "done", "blocked")
HOME = (HERE.parent / "sources").resolve().parent  # the main checkout, also when run in a worktree
QUEUE = HOME / "sources/models/queue"
WORK = HOME / "sources/models/work"
KEPT = "review.png"  # the one picture a cleaned folder keeps
MADE = ("points.npy", "parts.pkl", "model.glb")  # what goes besides pictures: gather.py and model.py finish make them again


def git(*args, at=HOME):
    r = subprocess.run(["git", "-C", str(at), *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def jobs(state):
    out = [json.loads(p.read_text()) for p in (QUEUE / state).glob("*.json")]
    return sorted(out, key=lambda j: (j["order"], j["row"]))


def where(row):
    return next((s for s in STATES if (QUEUE / s / f"{row}.json").is_file()), None)


def move(row, old, new, **more):
    """Rename first: of two processes, only one can. Then add to the note."""
    (QUEUE / new).mkdir(parents=True, exist_ok=True)
    try:
        (QUEUE / old / f"{row}.json").rename(QUEUE / new / f"{row}.json")
    except FileNotFoundError:
        return None
    path = QUEUE / new / f"{row}.json"
    job = json.loads(path.read_text()) | more
    job.setdefault("history", []).append([time.strftime("%Y-%m-%d %H:%M:%S"), new, more.get("why", "")])
    path.write_text(json.dumps(job, indent=1) + "\n")
    return job


def add(name):
    batch = json.loads((fetch.BATCHES / f"{name}.json").read_text())
    (QUEUE / "queued").mkdir(parents=True, exist_ok=True)
    for n, (row, b) in enumerate(batch["buildings"].items()):
        if where(row) or (HOME / f"models/specs/{row}.json").is_file():
            continue
        photo, plain = [], []
        for pid in b["accounts"]:
            r = fetch.newest(pid)
            has = r and r["buildings"] and (r["buildings"][0]["photo"] or {}).get("file")
            (photo if has else plain).append(pid)
        if not photo:
            print(f"  {row} {b['address']}: no photo, not queued")
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", b["address"].lower()).strip("-")
        job = dict(row=row, address=b["address"], accounts=photo + plain, with_photo=len(photo), batch=name, order=n, branch=f"model/{row}-{slug}")
        (QUEUE / "queued" / f"{row}.json").write_text(json.dumps(job, indent=1) + "\n")
    show()


def claim(row=None):
    for want in [row] if row else [j["row"] for j in jobs("queued")]:
        if job := move(want, "queued", "claimed"):
            break
    else:
        sys.exit("Nothing to claim." if not row else f"{row} is {where(row) or 'not in the queue'}.")
    tree = HOME / ".claude/worktrees" / f"model-{job['row']}"
    base = git("rev-parse", "HEAD")
    if not tree.exists():
        known = subprocess.run(["git", "-C", str(HOME), "rev-parse", "-q", "--verify", f"refs/heads/{job['branch']}"], capture_output=True).returncode == 0
        git("worktree", "add", "-q", str(tree), *([job["branch"]] if known else ["-b", job["branch"], base]))
        (tree / "sources").symlink_to(HOME / "sources")
    pids = " ".join(f"--pid {p}" for p in job["accounts"])
    print(json.dumps(job, indent=1))
    print(f"\ncd {tree}\nsources/models/venv/bin/python models/model.py start row:{job['row']} --archive {pids}")


def submit(row):
    state = where(row)
    if state != "claimed":
        sys.exit(f"{row} is {state or 'not in the queue'}, not claimed.")
    job = json.loads((QUEUE / "claimed" / f"{row}.json").read_text())
    tree = HOME / ".claude/worktrees" / f"model-{row}"
    base = git("merge-base", "HEAD", job["branch"])
    commits = git("rev-list", f"{base}..{job['branch']}").split()
    files = git("diff", "--name-only", base, job["branch"]).split()
    if git("status", "--porcelain", at=tree):
        sys.exit("The worktree has changes that are not committed.")
    if len(commits) != 1 or files != [f"models/specs/{row}.json"]:
        sys.exit(f"The branch must be one commit with only models/specs/{row}.json. It has {len(commits)}, with {files}.")
    record = json.loads(git("show", f"{job['branch']}:models/specs/{row}.json"))
    if "build" not in record or not record["spec"].get("unresolved"):
        sys.exit("The record lacks its build inputs, or says nothing under unresolved.")
    subprocess.run([str(HOME / "sources/models/venv/bin/python"), "models/rebuild.py", row], cwd=tree, check=True)
    move(row, "claimed", "review", commit=commits[0], gate=record["gate"])
    print(f"{row} {job['address']}: for review, {commits[0][:9]} on {job['branch']}. Gate {'pass' if record['gate']['pass'] else 'STOP: ' + '; '.join(record['gate']['why'])}")


def digests():
    """The pictures fetch.py saved, by digest. Work folders hold only copies of them."""
    folder = HOME / "sources/assessor"
    return {hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif")}


def spare(row, archive):
    """What a finished house's work folder can lose, or why it must stay as it is: ([paths], why not)."""
    d, record = WORK / row, HOME / f"models/specs/{row}.json"
    if where(row) not in ("done", None):
        return [], f"it is {where(row)} in the queue"
    if not record.is_file():
        return [], f"models/specs/{row}.json is not in the main checkout"
    if d.is_symlink() or not d.is_dir():
        return [], "it has no work folder"
    for name in (KEPT, "spec.json", "facts.json"):
        if not (d / name).is_file():
            return [], f"it has no {name}"
    if json.loads((d / "spec.json").read_text()) != json.loads(record.read_text())["spec"]:
        return [], "its spec.json differs from the saved record, so someone may still be editing it"
    facts = json.loads((d / "facts.json").read_text())
    for p in facts["photos"] + facts.get("sketches", []):
        if p["sha256"] not in archive:
            return [], f"the original of {p['file']} is not in sources/assessor/, so it could not be made again"
    return [p for p in sorted(d.iterdir()) if p.is_file() and p.name != KEPT and
            (p.name in MADE or p.suffix.lower() in (".png", ".jpg", ".jpeg"))], None


def clean(rows, delete=False):
    """Pictures and laser points go. review.png, the .json files, anything else and every subfolder stay."""
    everything = not rows
    rows = rows or sorted(p.stem for p in (HOME / "models/specs").glob("*.json") if (WORK / p.stem).is_dir())
    archive, total, houses = digests(), 0, 0
    for row in rows:
        if not re.fullmatch("[1-9][0-9]*", row):
            sys.exit(f"{row!r} is not a building row.")
        files, why = spare(row, archive)
        if why:
            print(f"{row}: left as it is, because {why}.")
            continue
        size = sum(p.stat().st_size for p in files)
        total, houses = total + size, houses + bool(files)
        if delete:
            for p in files:
                p.unlink()
        if files or not everything:
            print(f"{row}: {'deleted' if delete else 'would delete'} {len(files)} files, {size / 1e6:.1f} MB")
    print(f"{'Deleted' if delete else 'Would delete'} {total / 1e6:.0f} MB from {houses} houses.{'' if delete else ' Nothing is deleted without --delete.'}")


def done(row, keep=False):
    if not move(row, "review", "done"):
        sys.exit(f"{row} is {where(row)}, not in review.")
    tree = HOME / ".claude/worktrees" / f"model-{row}"
    if tree.exists():
        (tree / "sources").unlink(missing_ok=True)  # the link only: never the shared folder
        git("worktree", "remove", "--force", str(tree))
    if not keep:
        clean([row], delete=True)


def show():
    for state in STATES:
        for j in jobs(state):
            print(f"{state:8} {j['row']} {j['address']:18} {j['with_photo']} of {len(j['accounts'])} accounts with a photo  {j.get('why', '')}")


def main():
    what, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    flags, plain = [a for a in args if a.startswith("--")], [a for a in args if not a.startswith("--")]
    if what in ("add", "submit") and len(args) == 1:
        globals()[what](args[0])
    elif what == "done" and len(plain) == 1 and flags in ([], ["--keep"]):
        done(plain[0], keep=bool(flags))
    elif what == "clean" and flags in ([], ["--delete"]):
        clean(plain, delete=bool(flags))
    elif what == "claim" and len(args) < 2:
        claim(*args)
    elif what in ("back", "block") and len(args) == 2:
        row, why = args
        if not where(row) or not move(row, where(row), "queued" if what == "back" else "blocked", why=why):
            sys.exit(f"{row} is not in the queue.")
    elif what == "list":
        show()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
