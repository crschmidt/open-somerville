"""Somerville, Massachusetts. Values for the somerville-2026-12-28 snapshot.

Every URL, digest, date and count was read from the downloaded file on 2026-12-28 UTC. See
docs/SOURCES.md. The City's own public domain layers are in city/layers.json, because the shared
profile type has no place for them yet.
"""
from cities import Archive, Boundary, Grid, Layer, Profile, Terrain, Town, Transit

S3 = "https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/shapefiles/"
L3 = S3 + "l3parcels/L3_SHP_M274_SOMERVILLE.zip"
STRUCTURES = S3 + "structures/structures_poly_274.zip"
TOWNS = S3 + "state/townssurvey_shp.zip"
MASSGIS = "EPSG:26986"
INSIDE = "L3_SHP_M274_Somerville/M274"

PROFILE = Profile(
    name="somerville",
    title="Somerville",
    # City Hall's parcel (93 Highland Ave) is LOC_ID F_765246_2966210, which names its place in
    # EPSG 2249 feet. Rounded to 1,000 ft.
    grid=Grid(crs="EPSG:2249", unit="US survey foot", origin=(765000, 2966000)),
    town=Town(
        town_id=274,
        snapshot="somerville-2026-12-28",
        out="data",
        page="atlas.html",
        parcel_archive=Archive(
            url=L3, sha256="e9992a59482163dce46efbb5f8fb28ac0c0ae2bba03331c76c875a1123d97be8",
            path="sources/massgis/L3_SHP_M274_SOMERVILLE.zip",
            retrieved="2026-12-28T17:23:57Z", modified="2025-02-28T16:41:06Z",
            title="MassGIS Level 3 parcels, Somerville, CY25_FY25"),
        parcels=Layer(name=INSIDE + "TaxPar_CY25_FY25", crs=MASSGIS, rows=13414,
                      sha256="fe6c04c142c17b9927adf1b46041b8344bdbcdd6380052065eb6ecad63147fc1",
                      download=L3, title="Tax parcels CY25_FY25"),
        assessor=Layer(name=INSIDE + "Assess_CY25_FY25", crs="none", rows=19013,
                       sha256="7264afaf4871c0d0b94daf440deb010afbd36119d9fa142a95848910b7051ac0",
                       download=L3, title="Assessor table FY2025"),
        use_codes=Layer(name=INSIDE + "UC_LUT_CY25_FY25", crs="none", rows=658,
                        sha256="8bf5807f9739978bbba445c19b69695a0c56811ebe767781534ca634d892d7a8",
                        download=L3, title="Use code descriptions"),
        fiscal_year=2025,
        structure_archive=Archive(
            url=STRUCTURES, sha256="f588c1dd9783ca72e3a2a1ef67c9254aacc335cb75199db7252e3ec591a6b3d2",
            path="sources/massgis/structures_poly_274.zip",
            retrieved="2026-12-28T17:23:57Z", modified="2026-05-21T03:41:27Z",
            title="MassGIS Building Structures (2-D), Somerville extract"),
        structures=Layer(name="structures_poly_274", crs=MASSGIS, rows=14792, date="2026-05-20",
                         sha256="a05b67d50b2ac0494b9c01977ce7abb0cf9e1e3233aa4c0eb7eb05d1c843f939",
                         download=STRUCTURES, title="Building Structures (2-D)"),
        town_rows=16662,  # buildings after tools/outlines.py joins the City's outlines; 14,606 are in the state file
        hosted="https://services1.arcgis.com/hGdibHYSPO59RG1h/ArcGIS/rest/services/Building_Structures/FeatureServer/0",
        # The same statewide file Medford uses, with the same digest.
        boundary_archive=Archive(
            url=TOWNS, sha256="fa28c827471a88698ec0bfc7ce11b6957cfbf93f4e1e15c980e8d04410a9537d",
            path="sources/massgis/townssurvey_shp.zip",
            retrieved="2026-12-28T17:23:57Z", modified="2024-05-20T19:20:35Z",
            title="MassGIS Massachusetts Municipalities (survey based)"),
        boundary=Layer(name="TOWNSSURVEY_POLYM", crs=MASSGIS, rows=351, date="2024-04-15",
                       sha256="2277c95307fd418cc4cd2bcf6030132b4ec44b635ab0dff9b89f9152188d6d8f",
                       download=TOWNS, title="Municipalities (multi-part polygons)"),
        parcel_credit="City of Somerville, CDM Smith, MassGIS.",
        structure_credit="Rolta, MassGIS, City of Boston.",
        boundary_credit="MassGIS Massachusetts Municipalities.",
    ),
    # Ground from the same USGS survey as the building heights. The town spans local east -10,154 to
    # 6,633 ft and north -4,935 to 11,619 ft. The grid adds about 900 ft on each side and the raster 300 ft more.
    terrain=Terrain(
        project="MA_CentralEastern_2021_B21",
        acquired=("2021-03-20", "2021-04-24"),
        raster={"west": -11425, "north": 12925, "step": 10, "cols": 1936, "rows": 1911},
        # A point every 25 ft, where the Walk already cuts its streets, and a narrow average, so front yards, steps and
        # yard walls meet the ground. Medford has a point every 125 ft and a 90 ft average.
        grid={"west": -11125, "north": 12625, "step": 25, "cols": 751, "rows": 741},
        average_ft=20,
        # The laser's ground has no bridge decks. Near a bridge the wide average keeps a street from dropping into the cut.
        bridges_ft=(40, 120),
        # The water itself is about 5 ft below zero and the lowest dry ground about 10, so nothing is filled as a pit.
        pit_ft=-12.0,
    ),
    # Every line that runs through the city. The Red Line is in a tunnel here (city/walk.json, tunnels), and
    # the four commuter lines pass through without a stop.
    transit=Transit(
        municipality="Somerville",
        rail_routes=("Red", "Orange", "Green-D", "Green-E", "CR-Fitchburg", "CR-Lowell", "CR-Haverhill", "CR-Newburyport"),
        boundary=Boundary(
            url=TOWNS, commit="", commit_date="",
            publisher="MassGIS (Bureau of Geographic Information)",
            license="Not stated in the package. Metadata use limit: a cartographic product, not a legal boundary",
        ),
    ),
)
