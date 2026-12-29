# Somerville sources

Checked December 28, 2026. Public downloads only, with no sign-in or key. Digests and row counts are in [city/somerville.py](../city/somerville.py), [city/layers.json](../city/layers.json) and [data/lidar-source.json](../data/lidar-source.json).

## Used now

| Source | Publisher | Edition | Count | Terms |
| --- | --- | --- | ---: | --- |
| Tax parcels and assessor table | MassGIS with the City | Fiscal year 2025, published February 28, 2025 | 13,414 parcels, 19,013 records | "In the public domain", not to be resold beyond copying costs |
| Building outlines | City of Somerville | July 5, 2024 | 16,719, of which 16,582 are used | Public Domain |
| More building outlines | MassGIS | May 20, 2026 | 14,606 in Somerville, of which 80 are used. 186 more in the file are counted in Medford, Cambridge or Boston | Use limit "None" |
| Town boundary | MassGIS | April 15, 2024 | 1 | Not a legal line |
| Zoning districts | City of Somerville | April 4, 2025, amended through December 12, 2024 | 1,469 | Public Domain |
| Paved ground on private lots (Walk) | City of Somerville, [Imperviousness Appeals Layers](https://services7.arcgis.com/Tco18eJkayyK2DZU/arcgis/rest/services/Imperviousness_Appeals_Layers/FeatureServer) | Last edited July 16, 2025. The date of the photos behind it is not stated | 53,575 polygons, made into 17,458 pieces | None stated. This project treats City data as public domain |
| Laser scan | USGS | Flown spring 2021 | 235,202,539 points read for heights. Tree crowns: 24,199 | Public domain |
| Streets, sidewalks, crossings, signals, shop names, parks, water (Walk) | OpenStreetMap contributors | December 28, 2026, 18:23 UTC | 36,290 elements | [Open Database License](https://www.openstreetmap.org/copyright). Credit required, and a database made from it must stay open |
| Ground height (Walk) | USGS 3DEP | Fetched December 28, 2026 | -10.0 to 146.4 ft, a point every 25 ft | Public domain |
| Routes, stations and stops (Walk) | MBTA schedule feed | Winter 2027, version D | 26 rail shapes, 6 stations, 14 bus routes, 205 stops | MassDOT developer terms |
| Where rail is underground or elevated (transit map) | MassGIS, `mbta_rapid_transit.zip` | November 2025 | | Use limit "None" |
| Sound effects (Walk) | OpenMedford | | AI-generated clips, not recordings | [Stability AI Community License](../walk/assets/audio/sfx/SOURCES.md). Read it before commercial use |
| Assessor photos (building models) | City of Somerville Assessor, served by Vision Government Solutions | Linked from each record in `models/specs/`. Fetched in the batches listed in `models/batches/` | One or more for each finished model | Public government records, not subject to rights restrictions. See below |
| Car models (Walk) | blender-vehicles | | 3 | [CC0](../walk/assets/tour/traffic/README.md) |
| Street photos (Walk) | Cyvl, [OpenStreet3D](https://openstreet3d.org) | Scanned November 17 to 24, 2025, edition June 12, 2026 | 38,433 360 photos, 22,829 front, 17,419 rear | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

The OpenStreetMap query is [city/somerville.overpassql](../city/somerville.overpassql). The extract's digest is in [city/walk.json](../city/walk.json). OpenStreetMap changes all the time, so running the query again gives a different file and digest. The MBTA feed is `MBTA_GTFS.zip` from cdn.mbta.com, saved in `sources/mbta/`. A later download is a later edition.

## Available and not used yet

| Source | Edition | Count | Terms |
| --- | --- | ---: | --- |
| City street centerlines | April 27, 2026 | 2,290 | Public Domain |
| City open space | files dated June 16, 2022 | 90 | Public Domain |
| City limits | files dated September 20, 2023 | 1 | Public Domain |
| City 1 ft contours, wards, fire stations, parking meters | listed on [data.somervillema.gov](https://data.somervillema.gov), not downloaded | not counted | Listed as Public Domain |
| City impervious surfaces, the older raster | [July 17, 2020](https://data.somervillema.gov/d/yswj-3fdd), from 2017 and 2019 photos | 1 ft cells | "Public data, no access constraints" |
| Permits, crashes, 311 | listed there, not downloaded | not counted | Mostly Open Database License. Read each one for personal details first |

The City states its terms. That is the main difference from [Medford's audit](https://www.openmedford.org/docs/medford/AUDIT.md), where 19 of 46 sources wait on an answer about reuse.

## What to know before relying on it

- **Outlines: the City's are used wherever the two sets differ, with 80 exceptions.** The state's are used for 63 buildings the City's file does not draw and the state added after 2011, for 15 drawn from photos newer than the City's file that show something else, and for 2 beside those. Another 208 state outlines, all from 2011 or before, are left out because the City draws no building there. Some of those may still stand. [data/outlines.csv](../data/outlines.csv) lists every outline from both sets and why it was used or not. The City does not say when it drew each outline: July 5, 2024 is the date it gives the file.
- **Heights are measured, not published.** No Somerville source gives heights to compare with. The method matched Medford's City heights within 0.156 m at the median. Reading the scan our way gave the same result as Medford's on a test cell of 148 Medford buildings, within 0.010 m. 14,704 of the 16,662 buildings have a height. The other 1,958 are drawn flat, and [data/lidar-heights.csv](../data/lidar-heights.csv) gives a reason for each. Most are small sheds: 99.2% of outlines of 60 square meters or more have a height. In one map cell, 2 buildings were left out because the scan and the outlines did not line up well enough. The 3,179 flat roofs are less certain. A building finished after spring 2021 has no height, or the height of what stood there before.
- **Ball Square station is not drawn.** The MBTA's feed lists it under Medford. MassGIS puts its station point 13.4 m inside Somerville. The transit map says so.
- **Rail grade is matched within 300 ft on the transit map.** The MBTA's and MassGIS's lines are up to 270 ft apart. The shared limit of 150 ft left part of the Red Line without a grade.
- **Sidewalk coverage is OpenStreetMap's.** 619 of 665 named streets have a mapped sidewalk. Not mapped does not mean there is none.
- **In the Walk, windows, wall finishes, colors, roofs, cars and people are illustration.** So are the lettering and sign boards on shops. The shop names are OpenStreetMap's and can be out of date. The Display panel lists what is drawn and not recorded, and Geometry mode shows only records.
- **A building model is illustration too.** It replaces the drawn front in the Walk's Illustrated mode only. Its card says which parts were measured, read from a photo or guessed. A model must match its building's row and ID and cover at least 70% of its outline. That does not catch a model turned back to front, so look at each one. It stands at its surveyed height.
- **The assessor photos behind the building models are public government records, not subject to rights restrictions.** That is this project's position. The site that serves them carries a general "All rights reserved" notice and gives no terms for the photos. The project publishes the models and links to the photos. It does not publish the photos themselves, because they can show people and license plates.
- **Paved ground is the City's map of hard surfaces, less the buildings.** The City draws roofs, driveways, walks and patios as one shape, so the Walk cannot say which is a driveway, and its asphalt is illustration. [tools/paving.py](../tools/paving.py) takes out the building outlines, drops pieces under 60 square feet and strips under 3 ft wide, and moves edges up to 0.8 ft to smooth them. The layer stops at the lot line. In Illustrated mode a paved front 7 ft wide or more is carried on to a sidewalk within 16 ft, which is a guess. Geometry mode stops at the lot line. Some recent buildings are missing from the layer, such as 21 Eastman Rd, so the ground around them can be old too. Lots with a commercial or industrial use are still paved whole, by use.
- **Bridges and Green Line viaducts are drawn at ground level.** No deck heights were read. Within 120 ft of a mapped bridge the ground is smoothed, so a street dips a little where it should cross level. Transit paths are approximate.
- **Street photos are not copied here.** The Walk links to them at Cyvl's address, 2 to 3 MB each. [data/street-photos/](../data/street-photos/) holds only where each was taken and which way it looks. The blurring of cars and people is Cyvl's. In about 100 photos looked at here, no license plate could be read, but the blurring missed some cars and many people, mostly in the 360 photos of Davis Square. 51 photos are left out of the Walk because of what it missed. Nearly all the rest were not looked at, so there are more, above all in the busy squares. [city/street-photos-left-out.json](../city/street-photos-left-out.json) lists the ones left out as digests of their names. A digest hides a name only from a casual reader, since Cyvl's full list of photos is public. `tools/street_photos.py --leave-out NAME` adds one.
- **Which way a photo looks is measured for most and approximate for the rest.** 29,791 of the 360 photos and 18,275 of the front photos have a full camera pose. The others have only a bearing. It is corrected by how far the bearings were off that day where the pose is known, 4.5 degrees on November 17 and under 1 degree on the other days. Tried on videos the correction had not used, it was right to 0.4 degrees for half the photos and off by 5 degrees or more for one 360 photo in ten, 2.5 for a front photo. Photos with no pose may be worse. The viewer says when a direction is approximate. Cyvl's camera positions are on WGS84 and this project's grid is on NAD83, so they are moved 4 ft ([city/street-photos.json](../city/street-photos.json)). The items Cyvl found need no such move. With it, half of 307 items were within 1.4 ft sideways of their place in the photo, and eight in ten within 4.2 ft.
- **How high an item is marked in a photo is usual for its kind, not measured.** Cyvl gives no heights. The ones in [city/street-photos.json](../city/street-photos.json) are medians from 337 items Cyvl marked in photos whose pose is known. A signal with a pole at its own place is taken to be on a post, 12.5 ft up, and any other to be on an arm over the road, 19.5 ft up. The line under a mark goes down to the item's place on the ground, which is Cyvl's.
- **The list of rear photos is ours.** Cyvl does not list which are served, so [tools/street_photos.py](../tools/street_photos.py) asked beside each front photo. In Davis Square, where every one was asked for, that found 310 of 414, so about a quarter are probably missing elsewhere.
- **Signs, damage and other items marked in the photos were found by software.** Nobody checked them on the ground.
- **The Red Line is underground here.** Davis station and its departures are shown, with no train or track.
- **Tree crowns come from a leaf-off scan in 2021.** Trees planted or cut since are wrong, and no species is known.
- **Departures and moving trains ask the MBTA from the visitor's browser** when the visitor opens the board or turns on live vehicles.
- **Parcels are a year behind Medford's.** Fiscal year 2025 is the newest Somerville package MassGIS serves at that address.
- **Zoning is the City's published map, not a legal determination.** The largest district on each parcel matches the assessor's own code on 11,169 of the 11,294 parcels that have one. The other 125 are counted in [data/zoning-validation.json](../data/zoning-validation.json) and not resolved.
- **The recorded lot size** assumes the assessor's unit code "A" means acres, as in Medford's build.
- Owner names, mailing addresses, values, sale prices and deeds are in the state file and are never read.
- Nothing has been checked on the ground, and no one from the City has reviewed it.
