"""Build zone summaries from the same 2 m cells as analyze.py."""
import json
import numpy as np
import requests
import rasterio
from fiona.io import ZipMemoryFile
from rasterio.features import rasterize, geometry_mask
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
from analyze import (get_boundary, tf, LL, CRS, WEB, OUT, HOURS, THRESHOLD,
                     BUFFER, RES, HEADERS, local_mask, stats, write_json, fc, feature)

ROOT = "https://nlftp.mlit.go.jp/ksj/gml/data/L03-b/L03-b-21/"
URLS = [ROOT + f"L03-b-21_{tile}-jgd2011_GML.zip" for tile in (5339, 5439)]
KEYS = ["canopy_pct"] + [f"shade_{h:02}" for h in HOURS]


def land_use(bound):
    cells = []
    for url in URLS:
        print(url, flush=True)
        response = requests.get(url, headers=HEADERS, timeout=(30, 180))
        response.raise_for_status()
        with ZipMemoryFile(response.content) as archive:
            for layer in archive.listlayers():
                with archive.open(layer=layer) as src:
                    fields = {k.lower(): k for k in src.schema["properties"]}
                    field = fields.get("l03b_002") or fields.get("土地利用種別")
                    if not field:
                        raise ValueError(fields)
                    for row in src.filter(bbox=bound.bounds):
                        code = str(row.properties[field]).strip().zfill(4)
                        if code not in {"0100","0200","0500","0600","0700","0901","0902",
                                        "1000","1100","1400","1500","1600"}:
                            raise ValueError(code)
                        cells.append((shape(row.geometry), 1 if code == "0500" else 2))
    return cells


def build():
    town = get_boundary()
    bound = tf(town, LL, CRS)
    cells = land_use(town)
    forest = unary_union([g for g, code in cells if code == 1]).intersection(town)
    write_json(WEB/"forest.geojson", fc([feature(forest, {"year": 2021, "code": "0500"})]))
    with rasterio.open(OUT/"canopy_height_2m.tif") as src:
        arr = src.read(1)
        tr = src.transform
        assert src.crs == CRS and src.res == (RES, RES)
    shadows = []
    for h in HOURS:
        with rasterio.open(OUT/f"tree_shadow_{h:02}_2m.tif") as src:
            assert src.transform == tr and src.shape == arr.shape and src.crs == CRS
            shadows.append(src.read(1) == 1)
    zones = rasterize([(tf(g, LL, CRS), code) for g, code in cells],
                      out_shape=arr.shape, transform=tr, dtype="uint8")
    inside = geometry_mask([mapping(bound)], arr.shape, tr, invert=True)
    assert not np.any(inside & (zones == 0)), "Missing land-use coverage"
    zones[~inside] = 0
    roads = json.loads((WEB/"roads.geojson").read_text())["features"]
    summary = json.loads((WEB/"summary.json").read_text())
    kinds = sorted({f["properties"]["highway"] for f in roads})
    assert len(kinds) <= 19
    bits = np.zeros(arr.shape, dtype="uint32")
    data = dict(types=kinds, keys=KEYS, cellArea=RES**2, sources=URLS,
                created=summary["created_utc"], regions=[])
    for code in (0, 1, 2):
        mask = inside if not code else zones == code
        data["regions"].append(dict(town=stats(arr, mask, shadows), rows=[], groups=[]))
    for f in roads:
        line = tf(shape(f["geometry"]), LL, CRS)
        g = line.buffer(BUFFER, cap_style=2).intersection(bound)
        sl, mask = local_mask(g, tr, arr.shape)
        bits[sl][mask] |= 1 << kinds.index(f["properties"]["highway"])
        for code, region in enumerate(data["regions"]):
            part = mask & ((zones[sl] == code) if code else inside[sl])
            region["rows"].append(stats(arr[sl], part, [s[sl] for s in shadows])
                                  if part.any() else None)
    # Each road cell contributes once to the group for its exact set of types.
    for code, region in enumerate(data["regions"]):
        use = (bits != 0) & ((zones == code) if code else inside)
        ids = bits[use]
        valid = arr[use] >= 0
        def counts(subset):
            return np.bincount(ids[subset], minlength=1 << len(kinds))
        columns = [counts(slice(None)), counts(valid), counts(valid & (arr[use] >= THRESHOLD))]
        columns.extend(counts(valid & s[use]) for s in shadows)
        region["groups"] = [[int(i)] + [int(c[i]) for c in columns]
                            for i in np.flatnonzero(columns[0])]
        assert region["groups"]
        print(code, region["town"], np.sum(region["groups"], axis=0)[1:])
    total, a, b = data["regions"]
    def sums(region):
        return np.sum(region["groups"], axis=0)[1:]
    assert np.array_equal(sums(total), sums(a) + sums(b))
    assert total["town"]["samples"] == a["town"]["samples"] + b["town"]["samples"]
    _, valid, *nums = sums(total)
    assert valid == summary["overall"]["samples"]
    for key, n in zip(KEYS, nums):
        assert round(float(n / valid * 100), 2) == summary["overall"][key]
    write_json(WEB/"areas.json", data)


if __name__ == "__main__":
    build()
