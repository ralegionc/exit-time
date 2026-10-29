"""Road shapes for the figures (the solver only needs the graph).

  data/derived/ca_major_roads.gpkg  motorway, trunk and primary roads statewide
  data/derived/ca_town_roads.gpkg   every drivable way within 3 km of a study town
"""
import time

import geopandas as gpd
import shapely

from common import DERIVED, ROOT
from roads import read_ways
from run_towns import towns

MAJOR = ["motorway", "trunk", "primary", "motorway_link", "trunk_link"]


def main():
    t0 = time.time()
    ways = read_ways(str(ROOT / "data" / "raw" / "california-latest.osm.pbf"))
    ways = gpd.GeoDataFrame(ways[["osm_id", "highway", "service", "geometry"]], geometry="geometry", crs=4326).to_crs(3310)
    ways["osm_id"] = ways.osm_id.astype("int64")
    print(f"{len(ways):,} ways in {time.time() - t0:.0f}s", flush=True)

    ways[ways.highway.isin(MAJOR)].to_file(DERIVED / "ca_major_roads.gpkg", driver="GPKG")

    zone = shapely.union_all(towns().geometry.buffer(3000).values)
    tree = shapely.STRtree(ways.geometry.values)
    hit = tree.query(zone, predicate="intersects")
    ways.iloc[sorted(hit)].to_file(DERIVED / "ca_town_roads.gpkg", driver="GPKG")
    print(f"{len(hit):,} ways near towns, done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
