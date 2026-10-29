"""Shared loaders."""
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / "data" / "derived"
RESULTS = ROOT / "results"


@lru_cache(maxsize=None)
def network(region="california"):
    nodes = pd.read_parquet(DERIVED / f"{region}_nodes.parquet")
    edges = pd.read_parquet(DERIVED / f"{region}_edges.parquet")
    edges["osm_id"] = edges.osm_id.astype("int64")      # GDAL reads OSM ids as strings
    assert (nodes.node.to_numpy() == range(len(nodes))).all()
    return nodes, edges


@lru_cache(maxsize=None)
def blocks(state="ca"):
    return pd.read_parquet(DERIVED / f"{state}_blocks.parquet")


@lru_cache(maxsize=None)
def places(state="ca"):
    p = gpd.read_file(DERIVED / f"{state}_places.gpkg")
    pop = pd.read_csv(DERIVED / f"{state}_places_pop.csv", dtype={"GEOID": str})
    return p.merge(pop[["GEOID", "pop", "occupied"]], on="GEOID", how="left")


def place(name, state="ca"):
    p = places(state)
    hit = p[p.NAME == name]
    if len(hit) != 1:
        raise KeyError(f"{name}: {len(hit)} matches")
    return hit.geometry.iloc[0]
