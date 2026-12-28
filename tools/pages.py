"""Build the street map (streets/) and the transit map (transit/) with Medford's pages.

    python3 tools/pages.py --data     # their data, from sources/, after tools/walk.py --data
    python3 tools/pages.py            # both pages, from what is checked in
    python3 tools/pages.py streets    # one of them

The pages are copied from the shared code with the words below changed. Every change must match, so
a new version of a page that says something else stops the build instead of naming the wrong city.
"""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import ENGINE, ROOT, load  # noqa: E402
import walk  # noqa: E402

RAPID = Path("sources/massgis/mbta_rapid_transit.zip")
START = walk.CITY["start"]
HOME = '<a href="../">Open Somerville</a>'


def copy(source, out, changes):
    """Copy a page's files. changes: file name to (old, new) pairs, applied before Medford becomes Somerville."""
    out.mkdir(exist_ok=True)
    for name, pairs in changes.items():
        text = (ENGINE / source / name).read_text(encoding="utf-8")
        for old, new in pairs:
            assert text.count(old) == 1, f"{source}/{name} has {text.count(old)} of {old!r}, not 1"
            text = text.replace(old, new)
        text = text.replace("Medford", "Somerville")
        assert "medford" not in text.lower(), f"a Medford name is left in {out.name}/{name}"
        (out / name).write_text(text, encoding="utf-8")


def between(name, start, end):
    """The one stretch of a shared file from start up to end."""
    text = (ENGINE / name).read_text(encoding="utf-8")
    at = text.index(start)
    return text[at:text.index(end, at)]


def coverage_data():
    coverage, = load("medford_streets.coverage")
    coverage.OSM_OUT, coverage.markdown = ROOT / "data/osm", lambda *_: ""
    coverage.DOC = Path(os.devnull)  # the shared report describes Medford's audit
    print("== sidewalk coverage", flush=True)
    coverage.build()


def streets():
    page = "medford/streets/index.html"
    copy("medford/streets", ROOT / "streets", {
        "streets.css": [],
        "model.mjs": [("City of Medford GIS: reuse terms unconfirmed", "")],
        "streets.js": [
            ("// Medford street map. Reads the OpenStreetMap set (data/medford/osm/) and the City of Medford\n"
             "// set (data/medford/city/streetscape/) from this server",
             "// Built by tools/pages.py. Reads the OpenStreetMap set (data/osm/) from this server"),
            ('"../../data/medford/osm/"', '"../data/osm/"'),
            ('const CITY_BASE = "../../data/medford/city/streetscape/";\n', ""),
            (between("medford/streets/streets.js", '    S.city.manifest = await readJson(CITY_BASE', "  } catch (e) {\n    S.city.absent"),
             '    throw new Error("no City set");\n'),
            ('". City set not built."', '"."'),
            ('$("square").addEventListener("click", () => {\n    const p = places.find((x) => x.key === "medford-square");',
             f'$("square").addEventListener("click", () => {{\n    const p = places.find((x) => x.key === "{START["key"]}");'),
            ('if (!restore()) {\n    const p = places.find((x) => x.key === "medford-square");',
             f'if (!restore()) {{\n    const p = places.find((x) => x.key === "{START["key"]}");'),
        ],
        "index.html": [
            ('<p class="kicker">Open records · Medford, MA</p>', f'<p class="kicker">{HOME} · <a href="../atlas.html">3D atlas</a> · <a href="../map/">Parcel map</a></p>'),
            ('<fieldset id="citySet">', '<fieldset id="citySet" hidden>'),
            ('<p class="notice city">City of Medford GIS: reuse terms unconfirmed</p>\n', ""),
            (between(page, "        Each set comes from one source", "      </p>\n      <div class=\"row tools\">"),
             "        Only mapped features are drawn: a street with no mapped sidewalk shows none, which says nothing about\n"
             '        the ground. See <a href="../docs/SOURCES.md">sources and limits</a>.\n'),
            ('class="ghost">Medford Square<', f'class="ghost">{START["name"]}<'),
            (between(page, '<span id="creditCity">', "\n"), '<span id="creditCity" hidden></span>'),
            (between(page, " The data files are listed in", "</p></noscript>"), ""),
        ],
    })
    print("streets/ built")


def grades(build, platforms, *args):
    """The MassGIS grade along each line, without the shared code's estimated depths and heights. The page
    does not show them, and there is no assumed platform height for the Orange Line to make them with."""
    platforms.setdefault("Orange", 0)  # only so the build runs; everything it touches is dropped here
    data = build(*args)
    data["meaning"] = "grade follows the MassGIS MBTA rapid transit arcs. Depths and heights are not estimated here."
    for key in ("assumptions", "stations"):
        del data[key]
    data["shapes"] = [{k: v for k, v in s.items() if k not in ("depth_ft", "height_ft")} for s in data["shapes"]]
    return data


def transit_data():
    if not (ROOT / RAPID).is_file():
        raise SystemExit(f"{RAPID} is missing. It is MassGIS's MBTA rapid transit file; docs/SOURCES.md has the address.")
    os.chdir(ROOT)  # the layer files record the paths they are given
    out, feed = Path("data/layers"), walk.FEED.relative_to(ROOT)
    mbta, boundary, under, stopcheck, cities = load("layers.mbta", "layers.boundary", "layers.underground", "layers.stopcheck", "cities")
    city = cities.load("somerville")
    mbta.use(city)
    under.use(city)
    # The MBTA's and MassGIS's lines are up to 270 ft apart, at the Red Line's curve south of Davis and near Union Square.
    # The shared limit of 150 ft left those stretches without a grade, so the tunnel looked like surface track.
    under.MATCH_FT = 300.0

    def write(name, data):
        (out / name).write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    write("mbta-stations.json", mbta.read_feed(feed))
    walk.run(boundary, "--massgis", str(RAPID))
    write("rail-depth.json", grades(under.build, under.PLATFORM_ABOVE_RAIL_FT, feed, RAPID, out / "service-shapes.json"))
    write("stop-check.json", stopcheck.build(feed, out / "boundary.geojson", out / "service-shapes.json", out / "bus-routes.json"))


def transit():
    os.chdir(ROOT)
    out, (page,) = Path("data/layers"), load("layers.transit_page")
    walk.run(page)
    check = json.loads((out / "stop-check.json").read_text())
    drawn = {s["name"] for s in json.loads((out / "service-shapes.json").read_text())["stations"]}
    edge = [f" {n['name']} is not in the feed's Somerville list, though MassGIS puts its station point inside the city, "
            f"{n['distance_to_line_m']} m from the line." for n in json.loads((out / "station-boundary.json").read_text())["massgis_nodes"]
            if n["inside"] and n["name"] not in drawn]
    different = [*check["bus_stops"]["published_not_drawn"], *check["bus_stops"]["drawn_not_published"]]
    agree = ("The two lists agree record for record." if not different else
             f"They differ on {len(different)}: " + "; ".join(f"{d['name']} ({d['reason']})" for d in different).replace("`", "'") + ".") + "".join(edge)
    copy("medford/transit", ROOT / "transit", {
        "transit.css": [],
        "index.html": [('href="../atlas.html">Open Medford</a>', 'href="../">Open Somerville</a>')],
        "app.js": [
            (" (python3 -m layers.transit_page --city medford)", " (tools/pages.py)"),
            (" That part lies outside Medford, inside the 800 ft drawing margin.", ""),
            (" Green Line B and C trains, which reach Medford/Tufts only on atypical early morning patterns;", ""),
            ('"same four"', '"same stations"'),
            ("The two lists agree record for record.", agree),
            # Medford's page builds the outline of every parcel again on each scroll event, about 350 ms a time.
            # Keep one path in feet, as the parcel map does, and redraw at most once a frame.
            ("  function draw() {\n",
             "  const parcelPath = new Path2D();\n"
             "  for (const ring of parcels) { ring.forEach((p, i) => (i ? parcelPath.lineTo(p[0], p[1]) : parcelPath.moveTo(p[0], p[1]))); parcelPath.closePath(); }\n"
             "  let pending = 0;\n"
             "  function draw() { if (!pending) pending = requestAnimationFrame(() => { pending = 0; render(); }); }\n"
             "  function render() {\n"),
            (between("medford/transit/app.js", "      ctx.beginPath(); for (const ring of parcels)", "    }\n    ctx.beginPath(); for (const ring of boundary)"),
             "      const k = view.scale;\n"
             "      ctx.save(); ctx.transform(k, 0, 0, -k, W / 2 - view.cx * k, H / 2 + view.cy * k);\n"
             '      ctx.strokeStyle = k > 0.15 ? "#cdbf9f" : "#ddd2b8"; ctx.lineWidth = (k > 0.15 ? 0.8 : 0.4) / k;\n'
             "      ctx.stroke(parcelPath); ctx.restore();\n"),
        ],
    })
    print("transit/ built.", agree)


if __name__ == "__main__":
    walk.settings()
    if "--data" in sys.argv:
        coverage_data()
        transit_data()
        raise SystemExit
    for name in sys.argv[1:] or ("streets", "transit"):
        {"streets": streets, "transit": transit}[name]()
