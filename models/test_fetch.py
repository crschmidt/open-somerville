#!/usr/bin/env python3
"""Test models/fetch.py against a made-up site on this computer. Asks nothing of the real one.   python3 models/test_fetch.py"""
import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import fetch

SECRETS = ("DOE JANE", "9 ELSEWHERE RD", "$812,300", "12345/678", "ROE RICHARD", "$455,000")
PAGE = """<html><h2><span id="MainContent_lblTab1Title">1 TEST ST</span></h2><span id="MainContent_lblLocation">1 TEST ST</span>
<span id="MainContent_lblPid">%s</span><span id="MainContent_lblGenOwner">DOE JANE</span><span id="MainContent_lblBldCount">1</span>
<table><tr><td>Owner</td><td><span id="MainContent_lblOwner">DOE JANE</span></td></tr><tr><td><span id="MainContent_lblAddr1">9 ELSEWHERE RD</span></td></tr></table>
<table id="MainContent_grdSales"><tr><th>Owner</th><th>Sale Price</th></tr><tr><td>ROE RICHARD</td><td>$455,000</td></tr></table>
<table id="MainContent_ctl02_tblBldg"><tr><td>Year Built:</td><td><span id="MainContent_ctl02_lblYearBuilt">1900</span></td></tr>
<tr><td>Replacement Cost</td><td><span id="MainContent_ctl02_lblRcn">$812,300</span></td></tr></table>
<span id="MainContent_ctl02_lblHeading">Building 1 : Section 1</span>
<table id="MainContent_ctl02_grdCns"><tr><th>Field</th><th>Description</th></tr><tr><td>Stories:</td><td>2 &amp; attic</td></tr>
<tr><td>Owner Note</td><td>DOE JANE</td></tr><tr><td>Odd</td><td>$812,300</td></tr><tr><td>Exterior Wall 2</td><td></td></tr></table>
<img id="MainContent_ctl02_imgPhoto" src="/photos//\\00\\01.jpg"><img id="MainContent_ctl02_imgSketch" src="ParcelSketch.ashx?pid=1&amp;bid=2">
<table id="MainContent_ctl02_grdSub"><tr><th>Code</th><th>Description</th><th>Gross</th><th>Living</th></tr><tr><td>BAS</td><td>First Floor</td><td>1,048</td><td>1,048</td></tr>
<tr><td></td><td></td><td>1,048</td><td>1,048</td></tr></table>
<table id="MainContent_grdOb"><tr><th>Code</th><th>Description</th><th>Size</th><th>Value</th><th>Bldg #</th></tr><tr><td>FGR1</td><td>GARAGE</td><td>400 S.F.</td><td>$455,000</td><td>1</td></tr></table>
<table id="MainContent_grdXf"><tr><td>No Data for Extra Features</td></tr></table></html>"""
hits = []


class Fake(BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append((time.monotonic(), self.path))
        pid = self.path.rsplit("=", 1)[-1]
        code, body = 200, PAGE % ("1" if pid == "7" else pid)
        if "photos" in self.path:
            body = b"\xff\xd8\xffphoto"
        elif "Sketch" in self.path:
            body = b"\x89PNGsketch"
        elif pid == "3":
            code = 403
        elif pid in ("4", "8", "9", "10", "11", "12", "13"):
            code = 302
        elif pid == "5":
            body = body.replace("/photos//\\00\\01.jpg", "/login.html")
        self.send_response(code)
        to = {"8": "/town/Error.aspx?code=1", "9": "/town/Error.aspx", "10": "/town/Error.aspx", "11": "/Error.aspx", "12": "http://example.com/town/Error.aspx", "13": "/town/Login.aspx?to=Error.aspx"}
        self.send_header("Location", to.get(pid, "/elsewhere"))
        self.end_headers()
        self.wfile.write(body.encode() if isinstance(body, str) else body)

    def log_message(self, *_):
        pass


def stops(f, word):
    try:
        f()
    except fetch.Stop as e:
        assert word in str(e), f"stopped for another reason: {e}"
    else:
        raise AssertionError(f"did not stop: {word}")


def main():
    r = fetch.parse(PAGE % 1)
    text = json.dumps(r)
    assert not [s for s in SECRETS if s in text], "a page's private part was kept"
    b = r["buildings"][0]
    assert b["attributes"] == [["Stories", "2 & attic"]] and b["areas"] == [["BAS", "First Floor", 1048.0, 1048.0]] and b["year_built"] == "1900"
    assert r["outbuildings"] == [dict(code="FGR1", description="GARAGE", size="400 S.F.", building="1")] and r["extra_features"] == []
    assert {"lblOwner", "grdSales", "ctl02_lblRcn", "grdOb: Value", "ctl02_grdCns: Owner Note"} <= set(r["skipped"])

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/town/"
    where = dict(snapshot="s", source_row="1", struct_id="x", loc_id="l")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        site = lambda most=100: fetch.Site(root, "t", most, wait=0.2, hosts=("127.0.0.1",), scheme="http")  # noqa: E731
        with site() as s:
            seen = {}
            fetch.account(s, base, 1, where, seen)
            fetch.account(s, base, 2, where, seen)
            assert len(hits) == 4, "a picture already here was asked for again"
            stops(lambda: site().__enter__(), "Another fetch")
            for pid, word in ((3, "403"), (4, "302: Found, to /elsewhere"), (5, "not a picture"), (7, "not that account"), (11, "302"), (12, "302"), (13, "302")):
                stops(lambda: fetch.account(s, base, pid, where, {}), word)
                assert fetch.newest(pid, root) is None, "a stopped account left a record"
            stops(lambda: s.get("http://example.com/"), "Not an address")
            stops(lambda: s.get(base + "Parcel.aspx?Pid=8"), "302")  # only account() may take it for a missing account
            get = lambda _, pid: fetch.account(s, base, pid, where, {})  # noqa: E731
            fetch.each([("1", 8), ("1", 9), ("1", 1), ("1", 10)], get)
            stops(lambda: fetch.each([("1", 8), ("1", 9), ("1", 10), ("1", 1)], get), "3 accounts in a row")
            assert not [p for p in (8, 9, 10) if fetch.newest(p, root)], "a missing account left a record"
            assert fetch.absent(root / "requests.jsonl") == {"8", "9", "10"}
        gaps = [b[0] - a[0] for a, b in zip(hits, hits[1:])]
        assert min(gaps) >= 0.2, f"requests {min(gaps):.2f} s apart"
        assert not [p for _, p in hits if "elsewhere" in p], "a redirect was followed"
        with site(most=len(hits)) as s:
            stops(lambda: s.get(base), "has made them")
        fetch.archive(root)
        fetch.verify(root)
        assert len((root / "index.csv").read_text().splitlines()) == 5
        everything = b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file()).decode("latin1")
        assert not [s for s in SECRETS if s in everything], "a private part reached the disk"
        next(root.glob("images/*/*.jpg")).write_bytes(b"changed")
        stops(lambda: fetch.verify(root), "images/")
    print("fetch.py: all tests pass")


if __name__ == "__main__":
    main()
