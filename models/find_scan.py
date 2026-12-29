#!/usr/bin/env python3
"""Which USGS laser scans cover a place in the United States, and do they label buildings? For setting up another city.

    uv run --with laspy,lazrs,numpy,pyproj,shapely models/find_scan.py 42.3876 -71.0995     # latitude, longitude

Reads the public USGS bucket and saves nothing. Choose a spot among houses: it counts the points in a square about 300 ft wide
by their label. The kit needs ground (class 2) and building (class 6). docs/MODELS-ELSEWHERE.md says what to do without the second.
"""
import io
import json
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import laspy
import numpy as np
from pyproj import Transformer
from shapely.geometry import Point, shape

LIST = "https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson"
HALF = 60  # half the square, in the scans' web Mercator meters


def get(url):
    for wait in (1, 4, 15, None):
        try:
            return urllib.request.urlopen(url, timeout=60).read()
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def covering(lat, lon):
    """The scans over a spot: name and url."""
    return [f["properties"] for f in json.loads(get(LIST))["features"] if shape(f["geometry"]).buffer(0).contains(Point(lon, lat))]


def blocks(base, x, y, half):
    """Names of the blocks that reach into a square. A scan is a tree of blocks: each level adds points to the ones above it."""
    cube = json.loads(get(base + "ept.json"))["bounds"]

    def near(key):
        d, i, j, _ = map(int, key.split("-"))
        s = (cube[3] - cube[0]) / 2 ** d
        return abs(cube[0] + (i + .5) * s - x) < s / 2 + half and abs(cube[1] + (j + .5) * s - y) < s / 2 + half

    found, pages = set(), ["0-0-0-0"]
    while pages:
        page = pages.pop()
        for key, n in json.loads(get(f"{base}ept-hierarchy/{page}.json")).items():
            if near(key) and n > 0:
                found.add(key)
            elif near(key) and n == -1 and key != page:
                pages.append(key)
    return sorted(found)


def points(base, x, y, half, pool):
    """Every point in the square: web Mercator x and y, height as the scan has it, class, return number."""
    def one(key):
        p = laspy.read(io.BytesIO(get(f"{base}ept-data/{key}.laz")))
        q = np.c_[p.x, p.y, p.z, p.classification, p.return_number]
        return q[(abs(q[:, 0] - x) < half) & (abs(q[:, 1] - y) < half)]
    return np.vstack([np.empty((0, 5)), *pool.map(one, blocks(base, x, y, half))])


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    lat, lon = map(float, sys.argv[1:])
    x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    area = (2 * HALF * np.cos(np.radians(lat))) ** 2  # in real square meters
    scans = covering(lat, lon)
    if not scans:
        sys.exit("No scan in the list covers this spot.")
    with ThreadPoolExecutor(8) as pool:
        for scan in scans:
            seen = Counter(points(scan["url"].removesuffix("ept.json"), x, y, HALF, pool)[:, 3].astype(int).tolist())
            print(f"{scan['name']}\n  {scan['url']}\n  {seen.total() / area:.0f} points per square meter. Ground {seen[2]:,}, building {seen[6]:,}"
                  f"{'' if seen[6] else '  << no building labels here'}. All classes: {dict(sorted(seen.items()))}", flush=True)


if __name__ == "__main__":
    main()
