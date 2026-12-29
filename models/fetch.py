#!/usr/bin/env python3
"""Download assessor records and photos into sources/assessor/, slowly. The only code here that asks the assessor's site for anything.

    python3 models/fetch.py run banks-st              # every account in models/batches/banks-st.json not fetched yet
    python3 models/fetch.py run banks-st --limit 1    # only the next one
    python3 models/fetch.py index                     # write index.csv and the manifest again
    python3 models/fetch.py verify                    # every file against the manifest, and every record against its images

One process, one request at a time, WAIT seconds from the end of one to the start of the next. A lock stops a second copy.
It asks only for accounts in a batch the project's owner approved, and no more requests than the batch allows. It stops at the
first refusal, redirect, login page or anything else unexpected, and does not try again by itself. Run it again to go on.
One answer is not a stop: a redirect of an account's page to the site's own Error.aspx, which it sends for an account it does not
have. That account is noted in requests.jsonl, left out and never asked for again. MISSES of them in a row is a stop.

The page also shows owners, mailing addresses, values and sales. parse() takes only the fields named below. The page is never
written to disk or printed. What was left out is listed by the page's own element names, without its text.
Standard library only. The README it writes into the folder explains it to whoever gets a copy.
"""
import argparse
import csv
import fcntl
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "sources/assessor"
BATCHES = ROOT / "models/batches"
SITE = "https://gis.vgsi.com/somervillema/"
HOSTS = ("gis.vgsi.com", "images.vgsi.com")
WAIT = 2.0
MISSES = 3
UA = "somerville-building-study/0.2 (a short list of records, one request every 2 s)"

# What is kept of a page, by its element's name after MainContent_. Everything else is only listed in "skipped".
PARCEL = {"lblPid": "pid", "lblLocation": "location", "lblMblu": "mblu", "lblAcctNum": "account_number", "lblBldCount": "building_count"}
LAND = {"lblUseCode": "use_code", "lblUseCodeDescription": "use", "lblZone": "zone", "lblNbhd": "neighborhood",
        "lblAltApproved": "alternate_land_approved", "lblLndCategory": "category", "lblLndSize": "size_acres", "lblLndFront": "frontage", "lblDepth": "depth"}
BUILDING = {"lblHeading": "heading", "lblYearBuilt": "year_built", "lblBldArea": "living_area", "lblPctGood": "percent_good"}
COLUMNS = {"code": "code", "description": "description", "sub code": "sub_code", "sub description": "sub_description", "size": "size",
           "bldg #": "building", "year": "year", "year built": "year"}
NEVER = re.compile(r"(?i)owner|\bname\b|mail|cost|value|assess|apprais|price|sale|deed|book|rent|income|phone|e-?mail")


class Stop(SystemExit):
    """Something unexpected. Nothing more is asked of the site."""


# ---- the page

class Gone(Exception):
    """The site has no such account."""


class Page(HTMLParser):
    """Text by element id, tables by id as rows of cells, and image addresses by id."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.span, self.table, self.image, self.open, self.tables, self.quiet = {}, {}, {}, [], [], 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        name = a.get("id", "").removeprefix("MainContent_")
        if tag in ("script", "style"):
            self.quiet += 1
        elif tag == "table":
            self.tables.append(self.table.setdefault(name, []))
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self.tables[-1][-1].append("")
        elif tag == "span":
            self.open.append(name)
            self.span.setdefault(name, "")
        elif tag == "img" and name:
            self.image[name] = a.get("src", "")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.quiet = max(0, self.quiet - 1)
        elif tag == "table" and self.tables:
            self.tables.pop()
        elif tag == "span" and self.open:
            self.open.pop()

    def handle_data(self, data):
        if self.quiet:
            return
        for name in self.open:
            self.span[name] += data
        if self.tables and self.tables[-1] and self.tables[-1][-1]:
            self.tables[-1][-1][-1] += data + " "


def tidy(s):
    return re.sub(r"\s+", " ", s).strip()


def parse(text):
    """The kept fields of one page. "photo" and "sketch" of each building are addresses as the page gives them."""
    page, used = Page(text), set()

    def take(names, prefix=""):
        out = {}
        for name, key in names.items():
            if prefix + name in page.span:
                used.add(prefix + name)
                out[key] = tidy(page.span[prefix + name])
        return out

    def grid(name):
        """A table with a heading row, as its allowed columns only. Money is dropped whatever its column is called."""
        rows = [[tidy(c) for c in r] for r in page.table.get(name, [])]
        used.add(name)
        if len(rows) < 2:
            return []
        head = [COLUMNS.get(c.lower()) for c in rows[0]]
        left.extend(f"{name}: {c}" for c, k in zip(rows[0], head) if not k)
        return [{k: v for k, v in zip(head, r) if k and "$" not in v} for r in rows[1:] if len(r) == len(head)]

    left, buildings = [], []
    record = take(PARCEL)
    record["land"] = take(LAND)
    numbers = sorted({m[1] for name in [*page.span, *page.table, *page.image] if (m := re.match(r"(ctl\d+)_", name))}, key=lambda c: int(c[3:]))
    for ctl in numbers:
        b = take(BUILDING, f"{ctl}_")
        if not b.get("heading") and f"{ctl}_grdCns" not in page.table:
            continue
        b["attributes"], b["areas"] = [], []
        used |= {f"{ctl}_grdCns", f"{ctl}_grdSub", f"{ctl}_tblBldg"}
        for r in page.table.get(f"{ctl}_grdCns", [])[1:]:
            r = [tidy(c) for c in r]
            if len(r) != 2 or not r[1]:
                continue
            if NEVER.search(r[0]) or "$" in r[1]:
                left.append(f"{ctl}_grdCns: {r[0]}")
            else:
                b["attributes"].append([r[0].rstrip(": "), r[1]])
        for r in page.table.get(f"{ctl}_grdSub", [])[1:]:
            r = [tidy(c) for c in r]
            if len(r) == 4 and re.fullmatch(r"[A-Z][A-Z0-9]{1,3}", r[0]):
                b["areas"].append([r[0], r[1], *(float(v.replace(",", "") or 0) for v in r[2:])])
        for kind in ("Photo", "Sketch"):
            b[kind.lower()] = page.image.get(f"{ctl}_img{kind}") or None
            used.add(f"{ctl}_img{kind}")
        buildings.append(b)
    record["buildings"] = buildings
    record["extra_features"], record["outbuildings"] = grid("grdXf"), grid("grdOb")
    record["skipped"] = sorted({n for n in [*page.span, *page.table] if n and n not in used and not re.search(r"(?i)label$|lbl$|^err|^legend|dummy|btn|button", n)} | set(left))
    return record


# ---- the site

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Site:
    """One request at a time. Hold it as a context: the lock lasts as long."""

    def __init__(self, archive, batch, most, wait=WAIT, hosts=HOSTS, scheme="https"):
        self.archive, self.batch, self.most, self.wait, self.hosts, self.scheme = archive, batch, most, wait, hosts, scheme
        self.log = archive / "requests.jsonl"
        self.opener = urllib.request.build_opener(NoRedirect)

    def __enter__(self):
        self.archive.mkdir(parents=True, exist_ok=True)
        self.lock = (self.archive / ".lock").open("a+")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("Another fetch is running. Only one may.") from None
        old = [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.is_file() else []
        self.made = sum(r["batch"] == self.batch for r in old)
        self.last = time.monotonic() - max(0, time.time() - max((r["ended"] for r in old), default=0))
        return self

    def __exit__(self, *_):
        self.lock.close()

    def get(self, url, missing_ok=False, gone_ok=False):
        """(bytes, Last-Modified, time), or None for a picture that is not there. Raises Gone for an account that is not, if gone_ok."""
        u = urllib.parse.urlparse(url)
        if u.scheme != self.scheme or u.hostname not in self.hosts:
            raise Stop(f"Not an address of the assessor's site, so not requested: {url}")
        if self.made >= self.most:
            raise Stop(f"Batch {self.batch} may make {self.most} requests and has made them.")
        time.sleep(max(0, self.last + self.wait - time.monotonic()))
        at, status, raw, when, why, gone = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), None, b"", None, "", False
        try:
            with self.opener.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                raw, status, when = r.read(), r.status, r.headers.get("Last-Modified")
        except urllib.error.HTTPError as e:
            status, why = e.code, str(e)
            if to := e.headers.get("Location"):  # where it pointed, without a query. It is not followed
                gone = gone_ok and status == 302 and urllib.parse.urljoin(url, to).partition("?")[0] == urllib.parse.urljoin(url, "Error.aspx")
                why += f", to {urllib.parse.urlparse(to)._replace(query='', fragment='').geturl()}"
        except OSError as e:
            why = str(e)
        self.last, self.made = time.monotonic(), self.made + 1
        with self.log.open("a") as f:
            f.write(json.dumps(dict(at=at, batch=self.batch, url=url, status=status, bytes=len(raw), ended=round(time.time(), 3), **({"error": why} if why else {}), **({"gone": True} if gone else {}))) + "\n")
        if gone:
            raise Gone(url)
        if status == 404 and missing_ok:
            return None
        if status != 200:
            raise Stop(f"The assessor's site did not send {url}: {why or status}. Stopped. Do not work around it.")
        return raw, when, at


# ---- the archive

def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(raw)
    part.replace(path)


def table(name):
    with (ROOT / "data" / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def accounts():
    """data/assessor.csv, with the newer accounts named in the batches in place of those they replaced. A newer account has no facts here yet."""
    known = {r["cama_id"]: r for r in table("assessor.csv")}
    newer = {pid: n for f in sorted(BATCHES.glob("*.json")) for pid, n in json.loads(f.read_text()).get("newer", {}).items()}
    made = {pid: {**dict.fromkeys(known[n["replaces"]], ""), "loc_id": known[n["replaces"]]["loc_id"], "cama_id": pid, "site_addr": n["site_addr"]} for pid, n in newer.items()}
    gone = {n["replaces"] for n in newer.values()}
    return {pid: r for pid, r in {**known, **made}.items() if pid not in gone}


def newest(pid, archive=ARCHIVE):
    """The latest saved record of an account, or None."""
    files = sorted((archive / "records" / str(pid)).glob("*.json"))
    return json.loads(files[-1].read_text()) if files else None


def records(archive):
    return [(p, json.loads(p.read_text())) for p in sorted((archive / "records").glob("*/*.json"), key=lambda p: (int(p.parent.name), p.name))]


def picture(site, page_url, src, seen):
    """Save one image unaltered, named by its digest. An address already in the archive is not asked for again."""
    url = urllib.parse.quote(urllib.parse.urljoin(page_url, src.replace("\\", "/")), safe=":/?=&%()+,")
    if url in seen:
        return seen[url]
    got = site.get(url, missing_ok=True)
    if got is None:
        seen[url] = dict(url=url, missing=True)
        return seen[url]
    raw, when, at = got
    kind = next((e for magic, e in ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG", "png"), (b"GIF8", "gif"), (b"BM", "bmp")) if raw.startswith(magic)), None)
    if not kind:
        raise Stop(f"{url} is not a picture. Stopped: the site may be asking for a login or a check.")
    file = f"images/{sha(raw)[:2]}/{sha(raw)}.{kind}"
    write(site.archive / file, raw)
    seen[url] = dict(url=url, file=file, sha256=sha(raw), bytes=len(raw), server_date=when, fetched=at)
    return seen[url]


def account(site, base, pid, building, seen):
    """Fetch one account: its page, then its pictures. The record is written last, so a stop leaves no half record."""
    url = f"{base}Parcel.aspx?Pid={pid}"
    raw, _, at = site.get(url, gone_ok=True)
    r = parse(raw.decode("utf8", "replace"))
    del raw
    if r.get("pid") != str(pid) or not r["buildings"] and r.get("building_count", "0") not in ("", "0"):
        raise Stop(f"The answer for account {pid} is not that account's page as expected. Stopped: look at why before going on.")
    for b in r["buildings"]:
        for kind in ("photo", "sketch"):
            if b[kind]:
                b[kind] = picture(site, url, b[kind], seen)
    r = dict(pid=str(pid), url=url, fetched=at, batch=site.batch, **building, **{k: v for k, v in r.items() if k != "pid"})
    write(site.archive / "records" / str(pid) / f"{at[:10]}.json", (json.dumps(r, indent=1, ensure_ascii=False) + "\n").encode())
    return r


README = """# Somerville assessor photos and building facts

Copied from the City of Somerville Assessor's public database, which Vision Government Solutions hosts at
https://gis.vgsi.com/somervillema/. Made by models/fetch.py in the Open Somerville project.

- `index.csv`: one line for each picture of each account. Start here. `source_row`, `struct_id` and `snapshot` are the building in
  Open Somerville's data (a row alone changes meaning in another snapshot), `loc_id` is the MassGIS parcel, `pid` the assessor's account.
- `images/`: photos and floor sketches exactly as the site sent them, named by SHA-256. Two accounts can share one.
- `records/<pid>/<date>.json`: the building, land, feature and outbuilding facts of that account's page on that date (UTC).
- `requests.jsonl`: every request made, with its time and answer.
- `manifest-sha256.txt`: check a copy with `shasum -a 256 -c manifest-sha256.txt` in this folder.

Not here, on purpose: owners, mailing addresses, values, sales and deeds. The pages show them and were not kept. `skipped` in a
record names the page's elements that were left out, without their text.

`server_date` is the file's date on the server, not the date a photo was taken. The site gives no photo dates.
**Photos can show people and license plates, and a file can carry camera or location data.** The site says "All rights reserved" and
gives no terms for the photos. Open Somerville treats them as public government records and does not publish them. Decide for
yourself before sharing these files.
"""


def archive(root):
    """Write the README, index.csv and the manifest from what is there."""
    (root / "README.md").write_text(README)
    with (root / "index.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["pid", "snapshot", "source_row", "struct_id", "loc_id", "location", "building", "kind", "file", "sha256", "bytes", "url", "page_url", "server_date", "fetched"])
        for _, r in records(root):
            for n, b in enumerate(r["buildings"], 1):
                for kind in ("photo", "sketch"):
                    p = b[kind] or {}
                    if p.get("file"):
                        w.writerow([r["pid"], r["snapshot"], r["source_row"], r["struct_id"], r["loc_id"], r["location"], n, kind, p["file"], p["sha256"],
                                    p["bytes"], p["url"], r["url"], p["server_date"] or "", p["fetched"]])
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".") and p.suffix != ".part" and p.name != "manifest-sha256.txt")
    (root / "manifest-sha256.txt").write_text("".join(f"{sha(p.read_bytes())}  {p.relative_to(root)}\n" for p in files))


def verify(root):
    listed = dict(reversed(x.split("  ", 1)) for x in (root / "manifest-sha256.txt").read_text().splitlines())
    bad = [n for n, d in listed.items() if not (root / n).is_file() or sha((root / n).read_bytes()) != d]
    named = set()
    for path, r in records(root):
        for b in r["buildings"]:
            for p in (b["photo"], b["sketch"]):
                if p and p.get("file"):
                    named.add(p["file"])
                    if listed.get(p["file"]) != p["sha256"]:
                        bad.append(f"{path.name}: {p['file']}")
    loose = {n for n in listed if n.startswith("images/")} - named
    print(f"{len(records(root))} records, {len(named)} images, {sum((root / n).stat().st_size for n in listed if (root / n).is_file()):,} bytes. "
          f"{len(bad)} files wrong, {len(loose)} images no record names")
    if bad:
        raise Stop("\n".join(bad[:20]))


def absent(log):
    """Accounts the site has said it does not have."""
    old = [json.loads(x) for x in log.read_text().splitlines()] if log.is_file() else []
    return {r["url"].rpartition("Pid=")[2] for r in old if "/Parcel.aspx?Pid=" in r["url"] and (r.get("gone") or r.get("error", "").endswith("to /somervillema/Error.aspx"))}


def each(left, get):
    """Get every account in turn, past the ones the site does not have, unless too many come in a row."""
    row = 0
    for item in left:
        try:
            get(*item)
            row = 0
        except Gone:
            row += 1
            print(f"  {item[1]}: the site has no such account. Left out.", flush=True)
            if row >= MISSES:
                raise Stop(f"{row} accounts in a row are missing. That may mean something else is wrong. Stopped: look at why before going on.") from None


def run(name, limit=None):
    batch = json.loads((BATCHES / f"{name}.json").read_text())
    foot = {r["source_row"]: r for r in table("footprints.csv")}
    known = accounts()
    parcel = {r["source_row"]: r["loc_id"] for r in table("building-parcel-overlaps.csv") if r["rank"] == "1"}
    todo = [(row, pid) for row, b in batch["buildings"].items() for pid in b["accounts"]]
    for row, pid in todo:
        if row not in foot or pid not in known or known[pid]["loc_id"] != parcel.get(row):
            raise Stop(f"Batch {name}: account {pid} is not on the parcel of building {row}.")
    if not batch.get("approved"):
        raise Stop(f"Batch {name} has no approval from the project's owner.")
    with Site(ARCHIVE, name, batch["most_requests"]) as site:
        seen = {p["url"]: p for _, r in records(ARCHIVE) for b in r["buildings"] for p in (b["photo"], b["sketch"]) if p and p.get("file")}
        none = absent(ARCHIVE / "requests.jsonl")
        left = [(row, pid) for row, pid in todo if not newest(pid) and pid not in none]
        print(f"{sum(bool(newest(pid)) for _, pid in todo)} of {len(todo)} accounts are here, and the site does not have {sum(pid in none for _, pid in todo)}. Fetching {min(len(left), limit or len(left))}, {WAIT:g} s apart.", flush=True)

        def one(row, pid):
            r = account(site, SITE, pid, dict(snapshot=foot[row]["snapshot"], source_row=row, struct_id=foot[row]["struct_id"], loc_id=parcel[row]), seen)
            same = tidy(r.get("location", "")).upper() == tidy(known[pid]["site_addr"]).upper()
            pictures = [kind if (b[kind] or {}).get("file") else f"no {kind}" for b in r["buildings"] for kind in ("photo", "sketch")]
            print(f"  {pid} {r.get('location')}: {len(r['buildings'])} building, {', '.join(pictures) or 'no pictures'}"
                  f"{'' if same else '. ADDRESS DIFFERS from data/assessor.csv: ' + known[pid]['site_addr']}", flush=True)

        try:
            each(left[:limit], one)
        finally:
            archive(ARCHIVE)
        print(f"{site.made} of {site.most} requests made for this batch")
    verify(ARCHIVE)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", choices=["run", "index", "verify"])
    a.add_argument("batch", nargs="?")
    a.add_argument("--limit", type=int)
    a = a.parse_args()
    if a.what == "run":
        if not a.batch:
            sys.exit("Name a batch in models/batches/.")
        run(a.batch, a.limit)
    else:
        (archive if a.what == "index" else verify)(ARCHIVE)


if __name__ == "__main__":
    main()
