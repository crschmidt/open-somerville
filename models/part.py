#!/usr/bin/env python3
"""Look at and change a building's reading.json without writing code. PY is sources/models/venv/bin/python.

    PY models/part.py ROW list ["porch*"]                  every part of the draft or the model: size, height, who says so
    PY models/part.py ROW show NAME                        one part in full
    PY models/part.py ROW set NAME KEY=VALUE [...]         change fields: z='[2, 2.9]' material=trim out=null
    PY models/part.py ROW add '{"type": "block", ...}'     add a part, or replace the added part of that name. Also a list
    PY models/part.py ROW drop NAME [NAME ...]             leave parts out. A * works here and in list
    PY models/part.py ROW put KEY VALUE                    any other key: put colors.trim '"#e0ddd5"', put marks[2] '[612, 340, "A.fl"]'
    PY models/part.py ROW cut KEY                          remove one: cut marks[2], cut paint

`set`, `add` and `drop` write to "parts", "set" and "drop" in reading.json, whichever is right for that part. A window named
"front A window 2" comes from an entry in "openings", so change it with `put`. Nothing is built until model.py apply.
Several changes to one part go in one command. For a whole new reading, write reading.json itself.
"""
import fnmatch
import json
import re
import sys

import numpy as np

import kit

LISTS = ("marks", "edges", "openings", "bays", "dormers", "parts", "drop", "paint", "blank", "notes", "unresolved")


def value(text):
    try:
        return json.loads(text)
    except ValueError:
        if text[:1] in '[{"':
            sys.exit(f"Not valid JSON: {text}")
        return text


def extent(p):
    q = p.get("area") or p.get("line")
    if not q:
        return " ".join(f"{k} {p[k]}" for k in ("on", "wall", "at", "box", "px") if k in p)
    q = np.array(q, float) if np.ndim(q[0]) else np.array(q, float).reshape(2, 2).T
    return "x {:g} to {:g}, y {:g} to {:g}".format(q[:, 0].min(), q[:, 0].max(), q[:, 1].min(), q[:, 1].max())


def height(p):
    for k in ("z", "top"):
        if k in p:
            return f"{k} {json.dumps(p[k])}"
    return ""


def names(d, r):
    """The parts as they will be drafted: the kit's draft with this reading's drop, set and parts applied, and what made each."""
    spec = json.loads((d / "spec.json").read_text())
    out = {p["name"]: (p, "added" if p["name"] in {q["name"] for q in r.get("parts", [])} else "draft") for p in spec["parts"]}
    out.update({p["name"]: (p, "added") for p in r.get("parts", [])})
    return out


def find(have, wanted):
    got = [n for n in have if fnmatch.fnmatch(n, wanted)] or [n for n in have if n == wanted]
    if not got:
        close = [n for n in have if any(w in n for w in wanted.replace("*", " ").split())]
        sys.exit(f"No part named {wanted!r}." + (f" Close: {', '.join(close[:8])}" if close else ""))
    return got


def walk_to(r, path, make):
    """The container and last key of a path like paint[0].color."""
    keys = [int(k[1:-1]) if k[0] == "[" else k for k in re.findall(r"\[\d+\]|[^.\[\]]+", path)]
    at = r
    for k, following in zip(keys, keys[1:]):
        if make and isinstance(at, dict) and k not in at:
            at[k] = [] if isinstance(following, int) else {}
        try:
            at = at[k]
        except (KeyError, IndexError, TypeError):
            sys.exit(f"{path} is not in the reading.")
    return at, keys[-1]


def main(a):
    if len(a) < 2:
        sys.exit(__doc__)
    row, what, *rest = a
    d = kit.WORK / row
    f = d / "reading.json"
    if not (d / "spec.json").exists():
        sys.exit(f"Nothing drafted for {row}. Run model.py start first.")
    r = json.loads(f.read_text()) if f.exists() else {"pixels": "photo"}
    have = names(d, r)
    if what == "list" and len(rest) <= 1:
        for n in find(have, rest[0]) if rest else have:
            p, made = have[n]
            gone = "  DROPPED" if n in r.get("drop", []) and made == "draft" else ""
            changed = f"  set {sorted(r['set'][n])}" if n in r.get("set", {}) else ""
            print(f"{n:<28} {p['type']:<8} {extent(p)}  {height(p)}  {p.get('material', '')}  {p.get('from', '')}, {made}{changed}{gone}")
        return
    if what == "show" and len(rest) == 1:
        for n in find(have, rest[0]):
            print(json.dumps(have[n][0]))
        return
    if what == "set" and len(rest) >= 2:
        name = find(have, rest[0])
        if len(name) > 1:
            sys.exit("Set one part at a time.")
        name, new = name[0], {}
        for t in rest[1:]:
            k, eq, v = t.partition("=")
            if not eq:
                sys.exit(f"{t} is not KEY=VALUE.")
            new[k] = value(v)
        unknown = sorted(set(new) - set(have[name][0]))
        mine = next((p for p in r.get("parts", []) if p["name"] == name), None)
        at = mine if mine is not None else r.setdefault("set", {}).setdefault(name, {})
        for k, v in new.items():
            if v is None and mine is not None:
                at.pop(k, None)
            else:
                at[k] = v
        said = f"{name}: {json.dumps(at)}"
        if unknown:
            said = f"note: {', '.join(unknown)} is new on this part, so check the spelling in the kit's SPEC.md\n" + said
    elif what == "add" and len(rest) == 1:
        new = value(rest[0])
        new = new if isinstance(new, list) else [new]
        if any(not isinstance(p, dict) or not {"type", "name", "from"} <= set(p) for p in new):
            sys.exit('Each part needs "type", "name" and "from". The kit\'s SPEC.md lists what "from" can be.')
        fresh = {p["name"] for p in new}
        old = [p["name"] for p in r.get("parts", []) if p["name"] in fresh]
        r["parts"] = [p for p in r.get("parts", []) if p["name"] not in fresh] + new
        said = f"added {', '.join(sorted(fresh))}" + (f" (replaced {', '.join(old)})" if old else "")
    elif what == "drop" and rest:
        gone = [n for w in rest for n in find(have, w)]
        added = {n for n in gone if have[n][1] == "added"}
        r["parts"] = [p for p in r.get("parts", []) if p["name"] not in added]
        r["drop"] = list(dict.fromkeys(r.get("drop", []) + [n for n in gone if n not in added]))
        said = f"dropped {', '.join(gone)}"
    elif what == "put" and len(rest) == 2:
        at, k = walk_to(r, rest[0], True)
        v = value(rest[1])
        if isinstance(at, list):
            if not isinstance(k, int) or k > len(at):
                sys.exit(f"{rest[0]}: that list has {len(at)} entries. Use [{len(at)}] to add one.")
            at[k:k + 1] = [v]
        elif at is r and k in LISTS and not isinstance(v, list):
            sys.exit(f"{k} is a list.")
        else:
            at[k] = v
        said = f"{rest[0]} = {json.dumps(v)}"
    elif what == "cut" and len(rest) == 1:
        at, k = walk_to(r, rest[0], False)
        try:
            said = f"removed {rest[0]}: {json.dumps(at.pop(k))}"
        except (KeyError, IndexError, TypeError):
            sys.exit(f"{rest[0]} is not in the reading.")
    else:
        sys.exit(__doc__)
    temp = f.with_suffix(".part")
    temp.write_text(json.dumps(r, indent=1, allow_nan=False) + "\n")
    temp.replace(f)
    print(said[:600])


if __name__ == "__main__":
    main(sys.argv[1:])
