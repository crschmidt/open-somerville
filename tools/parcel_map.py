"""Build the flat parcel map at map/ with the shared map page. tools/make.py runs this after the atlas.

The shared builder packs the parcels, structures and assessor records. The words about outlines
and heights are the atlas's own, so the two pages say the same thing.
"""
from engine import ENGINE, ROOT, load

PAGE = ENGINE / "medford/map"
WORDS = {
    "Medford": "Somerville",
    "M-09-13": "3-C-1",
    "85 George P Hassett Dr": "93 Highland Ave",
}


def assemble(meta, addresses):
    """The shared data file with the atlas's heights, notes and sources. addresses: source row to City address."""
    (build, common) = load("map.build", "massgis.common")
    build.CITY = "somerville"
    build.NOTICE = build.NOTICE.replace("Medford", "Somerville")
    data = build.assemble()
    heights = {int(r["source_row"]): r["height_ft"] for r in common.read_csv(ROOT / "data/footprints.csv")}
    for b in data["b"]:
        b[5] = build.number(heights[b[0]])
        b.append(addresses.get(b[0], ""))
    for key in ("heights", "outlines", "structures_from", "outline_note", "sources"):
        data["meta"][key] = meta.get(key)
    if data["meta"]["heights"]:
        data["meta"]["heights"]["missing"] = ("The method could not measure this structure in the 2021 laser scan. "
                                               "No height is not the same as a flat roof.")
    data["meta"]["counts"]["heights"] = sum(b[5] is not None for b in data["b"])
    return data


def write(data):
    (build,) = load("map.build")
    out = ROOT / "map"
    out.mkdir(exist_ok=True)
    text, _ = build.pack(data)
    (out / "data.js").write_text(text.replace("Medford parcel map", "Somerville parcel map").replace(
        "medford/map/build.py", "tools/make.py"), encoding="utf-8")
    for name in ("logic.js", "map.js", "map.css"):
        (out / name).write_bytes((PAGE / name).read_bytes())
    with (out / "map.css").open("a", encoding="utf-8") as css:  # two publishers make a longer credit than Medford's
        css.write("@media(max-width:760px){#bar{flex-wrap:nowrap}#bar #dist{white-space:nowrap}"
                  "#credit{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}\n")
    page = (PAGE / "index.html").read_text(encoding="utf-8")
    for old, new in WORDS.items():
        assert old in page, f"the shared map page no longer says {old}"
        page = page.replace(old, new)
    (out / "index.html").write_text(page, encoding="utf-8")
    return data["meta"]["counts"]


def build(meta, addresses):
    data = assemble(meta, addresses)
    assert {k: data["meta"]["counts"][k] for k in ("parcels", "structures", "heights")} == meta["counts"]
    return write(data)
