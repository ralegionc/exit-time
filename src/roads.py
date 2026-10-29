"""OpenStreetMap roads to a directed, capacitated road graph.

Ways are split at every vertex shared with another way, which is how OSM
encodes intersections. Bridges and tunnels that cross without a shared node
stay unconnected. Output (metres, CRS per region below):
  data/derived/<region>_nodes.parquet  node, x, y
  data/derived/<region>_edges.parquet  u, v, length_m, highway, service,
                                       lanes_fwd, lanes_bwd, speed_kmh, access
Every row is one way segment between intersections. Direction is u -> v;
lanes_bwd = 0 means one-way.
"""
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import shapely
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("CPL_TMPDIR", str(ROOT / "data" / "tmp"))   # GDAL's OSM index stays on D:
(ROOT / "data" / "tmp").mkdir(parents=True, exist_ok=True)

DRIVABLE = ["motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
            "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
            "residential", "living_street", "road", "service", "track"]

CRS = {"california": "EPSG:3310", "hawaii": "ESRI:102007"}   # equal-area, metres

TAG = re.compile(r'"([^"]+)"=>"((?:[^"\\]|\\.)*)"')
WANT = {"oneway", "lanes", "lanes:forward", "lanes:backward", "maxspeed", "junction",
        "access", "motor_vehicle", "motorcar", "service", "area"}


def parse_tags(s):
    if not isinstance(s, str):
        return {}
    return {k: v for k, v in TAG.findall(s) if k in WANT}


def to_int(x):
    m = re.match(r"\s*(\d+)", str(x)) if x is not None else None
    return int(m.group(1)) if m else None


def to_kmh(x):
    if x is None:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mph)?", str(x))
    if not m:
        return None
    v = float(m.group(1))
    return v * 1.609344 if m.group(2) else v


def read_ways(pbf):
    where = "highway IN (%s)" % ",".join("'%s'" % h for h in DRIVABLE)
    df = pyogrio.read_dataframe(pbf, layer="lines", where=where,
                                columns=["osm_id", "highway", "other_tags"])
    tags = pd.DataFrame([parse_tags(s) for s in df["other_tags"]], index=df.index)
    for k in WANT:
        if k not in tags:
            tags[k] = None
    df = pd.concat([df.drop(columns="other_tags"), tags], axis=1)

    no_cars = lambda c: df[c].isin(["no"])                     # noqa: E731
    df = df[~(no_cars("access") | no_cars("motor_vehicle") | no_cars("motorcar"))]
    df = df[df["area"].ne("yes")]
    return df.reset_index(drop=True)


def directions(df):
    """Lanes per direction. OSM 'lanes' counts both directions together."""
    ow = df["oneway"].fillna("")
    junction = df["junction"].isin(["roundabout", "circular"])
    implied = df["highway"].isin(["motorway"]) | junction
    oneway = ow.isin(["yes", "true", "1"]) | (implied & ~ow.isin(["no", "false", "0"]))
    reverse = ow.eq("-1")
    oneway = oneway | reverse

    total = df["lanes"].map(to_int)
    fwd = df["lanes:forward"].map(to_int)
    bwd = df["lanes:backward"].map(to_int)
    lf = np.where(oneway, total.fillna(-1), np.where(fwd.notna(), fwd, np.floor(total.fillna(-2) / 2)))
    lb = np.where(oneway, 0, np.where(bwd.notna(), bwd, np.floor(total.fillna(-2) / 2)))
    default = df["highway"].map({"motorway": 2, "trunk": 1}).fillna(1).to_numpy()
    lf = np.where(lf < 1, default, lf)
    lb = np.where(oneway, 0, np.where(lb < 1, default, lb))
    return lf.astype(np.int16), lb.astype(np.int16), reverse.to_numpy()


def build(pbf, region):
    t0 = time.time()
    df = read_ways(pbf)
    print(f"{region}: {len(df):,} drivable ways read in {time.time() - t0:.0f}s", flush=True)

    lanes_fwd, lanes_bwd, reverse = directions(df)
    speed = df["maxspeed"].map(to_kmh).to_numpy(dtype=float)

    geom = df.geometry.values
    ll, way = shapely.get_coordinates(geom, return_index=True)
    lon = np.round(ll[:, 0] * 1e7).astype(np.int64)
    lat = np.round(ll[:, 1] * 1e7).astype(np.int64)
    key = (lon + 1_800_000_000) * 2_000_000_000 + (lat + 900_000_000)
    uniq, inv = np.unique(key, return_inverse=True)
    count = np.bincount(inv)

    first = np.r_[True, way[1:] != way[:-1]]
    last = np.r_[way[1:] != way[:-1], True]
    is_node = (count[inv] >= 2) | first | last

    x, y = Transformer.from_crs(4326, CRS[region], always_xy=True).transform(ll[:, 0], ll[:, 1])
    step = np.hypot(np.diff(x), np.diff(y))
    step = np.r_[0.0, np.where(first[1:], 0.0, step)]
    cum = np.cumsum(step)

    pos = np.flatnonzero(is_node)
    same = way[pos[1:]] == way[pos[:-1]]
    a, b = pos[:-1][same], pos[1:][same]
    w = way[a]
    u, v = inv[a], inv[b]
    length = cum[b] - cum[a]
    flip = reverse[w]
    u, v = np.where(flip, v, u), np.where(flip, u, v)

    used = np.unique(np.r_[u, v])
    remap = np.full(len(uniq), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    first_pos = np.zeros(len(uniq), dtype=np.int64)
    first_pos[inv[::-1]] = np.arange(len(inv))[::-1]
    nodes = pd.DataFrame({"node": np.arange(len(used)),
                          "x": x[first_pos[used]], "y": y[first_pos[used]]})
    edges = pd.DataFrame({
        "u": remap[u], "v": remap[v], "length_m": length.astype(np.float32),
        "highway": df["highway"].to_numpy()[w], "service": df["service"].to_numpy()[w],
        "lanes_fwd": lanes_fwd[w], "lanes_bwd": lanes_bwd[w],
        "speed_kmh": speed[w].astype(np.float32), "access": df["access"].to_numpy()[w],
        "osm_id": df["osm_id"].to_numpy()[w],
    })
    edges = edges[edges["u"] != edges["v"]]
    out = ROOT / "data" / "derived"
    out.mkdir(parents=True, exist_ok=True)
    nodes.to_parquet(out / f"{region}_nodes.parquet", index=False)
    edges.to_parquet(out / f"{region}_edges.parquet", index=False)
    print(f"{region}: {len(nodes):,} nodes, {len(edges):,} edges in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    region = sys.argv[1] if len(sys.argv) > 1 else "hawaii"
    build(str(ROOT / "data" / "raw" / f"{region}-latest.osm.pbf"), region)
