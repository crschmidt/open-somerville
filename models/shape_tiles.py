#!/usr/bin/env python3
"""Keep the measured base shapes: one compressed file for each 1,000 ft tile of the Walk's grid. Standard library only.

    python3 models/shape_tiles.py add FOLDER [ROW ...]    add or replace every FOLDER/<row>.json, or only these rows
    python3 models/shape_tiles.py remove ROW [ROW ...]    take shapes out
    python3 models/shape_tiles.py unpack FOLDER [ROW ...] write shapes out again as FOLDER/<row>.json

From Python: put(records), remove(rows), and stored(), which yields every record as models/shapes.py made it.

models/shapes/<i>_<j>.json.gz holds the buildings whose x_ft and y_ft in data/footprints.csv lie in that tile:
  shared   the different sets of fields that many records have in common (SHARED), each once
  shapes   {row: [which set in shared, the record's other fields]}, by row
A file is written only when what it holds has changed, so other tiles do not show as changed in Git. Its bytes depend on
the records alone, not on the order they came in.
"""
import argparse
import csv
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FOLDER = HERE / "shapes"
TILE_FT = 1000  # tools/check.py compares it with the Walk's manifest
SHARED = ("about", "snapshot", "units", "source", "outline", "measured", "made_with")
ORDER = ("about", "address", "snapshot", "row", "struct_id", "units", "frame", "source", "outline", "outline_moved_ft", "measured",
         "made_with", "check", "sections", "roof", "chimneys")
NEEDED = {"snapshot", "row", "struct_id", "frame", "source", "measured", "made_with", "check", "sections", "roof", "chimneys"}


def dumps(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def places():
    """{row: (snapshot, struct_id, tile)} of every current building."""
    x0, y0 = json.loads((ROOT / "city/walk.json").read_text())["origin"]
    with (ROOT / "data/footprints.csv").open(newline="", encoding="utf-8") as stream:
        return {int(r["source_row"]): (r["snapshot"], r["struct_id"],
                                       f"{int((float(r['x_ft']) - x0) // TILE_FT)}_{int((float(r['y_ft']) - y0) // TILE_FT)}")
                for r in csv.DictReader(stream)}


def files(folder=FOLDER):
    return sorted(Path(folder).glob("*.json.gz"), key=lambda p: [int(n) for n in p.name.split(".")[0].split("_")])


def read(path):
    """{row: record} of one tile file, in today's format."""
    doc = json.loads(gzip.decompress(path.read_bytes()))
    out = {}
    for row, (which, own) in doc["shapes"].items():
        record = {**doc["shared"][which], "row": int(row), **own}
        out[int(row)] = {k: record[k] for k in (*(k for k in ORDER if k in record), *(k for k in record if k not in ORDER))}
    return out


def text(rows):
    """What a tile file holds, before it is compressed: one line for each shape."""
    shared, lines = [], []
    for row in sorted(rows):
        same = {k: rows[row][k] for k in SHARED if k in rows[row]}
        own = {k: v for k, v in rows[row].items() if k not in SHARED and k != "row"}
        if same not in shared:
            shared.append(same)
        lines.append(f'"{row}":{dumps([shared.index(same), own])}')
    return '{"shared":' + dumps(shared) + ',\n"shapes":{\n' + ",\n".join(lines) + "\n}}\n"


def write(path, rows):
    """Write a tile file, or delete it when it has no shapes left. Returns whether anything changed."""
    if not rows:
        path.unlink(missing_ok=True)
        return True
    raw = text(rows).encode()
    # Another zlib may compress the same text to other bytes, so the text decides.
    if path.is_file() and gzip.decompress(path.read_bytes()) == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    part.replace(path)
    return True


def stored(folder=FOLDER):
    """Every stored record, tile by tile and by row within one."""
    for path in files(folder):
        yield from read(path).values()


def put(records, folder=FOLDER):
    """Add records, or replace those of the same rows. Nothing is written if one is refused. Returns the tile files that changed.

    Each call rewrites every tile it touches, so give it many records at once."""
    now, tiles = places(), {}
    for r in records:
        row = r.get("row")
        if missing := NEEDED - r.keys():
            raise ValueError(f"Shape {row} has no {', '.join(sorted(missing))}")
        if row not in now or (r["snapshot"], r["struct_id"]) != now[row][:2]:
            raise ValueError(f"Shape {row} is of structure {r['struct_id']} in {r['snapshot']}, which is not in data/footprints.csv")
        tiles.setdefault(now[row][2], {})[row] = r
    changed = []
    for tile, new in sorted(tiles.items()):
        path = Path(folder) / f"{tile}.json.gz"
        if write(path, {**(read(path) if path.is_file() else {}), **new}):
            changed.append(path.name)
    return changed


def remove(rows, folder=FOLDER):
    """Take rows out. Returns those that were there. It looks in every tile, so a row of an older edition is found too."""
    rows, gone = {int(r) for r in rows}, set()
    for path in files(folder):
        have = read(path)
        if hit := rows & have.keys():
            write(path, {k: v for k, v in have.items() if k not in hit})
            gone |= hit
    return gone


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("add", "remove", "unpack"))
    parser.add_argument("rest", nargs="+", metavar="FOLDER or ROW")
    args = parser.parse_args()
    if args.command == "remove":
        gone = remove(args.rest)
        print("removed", len(gone), "shapes", *(f"\nnot there: {r}" for r in args.rest if int(r) not in gone))
        return
    folder, rows = Path(args.rest[0]), args.rest[1:]
    if args.command == "unpack":
        folder.mkdir(parents=True, exist_ok=True)
        want, n = {int(r) for r in rows}, 0
        for r in stored():
            if not want or r["row"] in want:
                (folder / f"{r['row']}.json").write_text(json.dumps(r) + "\n")
                n += 1
        print("wrote", n, "shapes to", folder)
        return
    paths = [folder / f"{r}.json" for r in rows] or sorted(folder.glob("*.json"))
    if not paths:
        raise SystemExit(f"{folder} has no <row>.json")
    records = []
    for p in paths:
        records.append(json.loads(p.read_text()))
        if str(records[-1].get("row")) != p.stem:
            raise SystemExit(f"{p} is of row {records[-1].get('row')}")
    try:
        changed = put(records)
    except ValueError as e:
        raise SystemExit(f"Nothing was written. {e}")
    print(len(records), "shapes given,", len(changed), "tile files changed,", sum(1 for _ in stored()), "shapes stored")


if __name__ == "__main__":
    main()
