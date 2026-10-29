"""Census blocks with occupied households, and places with wildfire risk.

Outputs (EPSG:3310):
  data/derived/ca_blocks.parquet  block, x, y, pop, housing, occupied
  data/derived/ca_places.gpkg     Census 2020 places joined to Wildfire Risk to
                                  Communities (USFS, April 2026 release)
"""
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW, OUT = ROOT / "data" / "raw", ROOT / "data" / "derived"


def occupied_by_block(state="ca"):
    """H1 occupancy from the PL 94-171 segment 2 file, block summary level 750."""
    z = zipfile.ZipFile(RAW / f"{state}2020.pl.zip")
    geo = pd.read_csv(z.open(f"{state}geo2020.pl"), sep="|", header=None, dtype=str,
                      usecols=[2, 7, 9], encoding="latin-1")
    geo.columns = ["sumlev", "logrecno", "geocode"]
    geo = geo[geo["sumlev"] == "750"]
    seg = pd.read_csv(z.open(f"{state}000022020.pl"), sep="|", header=None, dtype=str,
                      usecols=[4, 149, 150, 151], encoding="latin-1")
    seg.columns = ["logrecno", "h_total", "h_occupied", "h_vacant"]
    df = geo.merge(seg, on="logrecno", validate="one_to_one")
    for c in ["h_total", "h_occupied", "h_vacant"]:
        df[c] = df[c].astype(int)
    assert (df["h_total"] == df["h_occupied"] + df["h_vacant"]).all()
    return df.rename(columns={"geocode": "block"})[["block", "h_total", "h_occupied"]]


FIPS = {"ca": "06", "hi": "15"}
CRS = {"ca": "EPSG:3310", "hi": "ESRI:102007"}   # must match roads.py


def blocks(state="ca"):
    g = gpd.read_file(f"zip://{RAW / f'tl_2020_{FIPS[state]}_tabblock20.zip'}",
                      columns=["GEOID20", "POP20", "HOUSING20"])
    g = g.to_crs(CRS[state])
    pt = g.geometry.representative_point()
    df = pd.DataFrame({"block": g["GEOID20"], "x": pt.x, "y": pt.y,
                       "pop": g["POP20"].astype(int), "housing": g["HOUSING20"].astype(int)})
    occ = occupied_by_block(state)
    df = df.merge(occ, on="block", how="left", validate="one_to_one")
    assert df["h_total"].notna().all(), "block missing from PL file"
    assert (df["h_total"] == df["housing"]).all(), "TIGER and PL housing counts disagree"
    df["occupied"] = df["h_occupied"].astype(int)
    df = df.drop(columns=["h_total", "h_occupied"])
    df.to_parquet(OUT / f"{state}_blocks.parquet", index=False)
    print(f"{len(df):,} blocks, {df['pop'].sum():,} people, {df['occupied'].sum():,} occupied homes")


def places():
    p = gpd.read_file(f"zip://{RAW / 'tl_2020_06_place.zip'}").to_crs(3310)
    p = p[["GEOID", "PLACEFP", "NAME", "NAMELSAD", "LSAD", "geometry"]]
    w = pd.read_excel(RAW / "wrc_download_20260415.xlsx", sheet_name="Communities")
    w = w[w["STATEFP"] == 6].copy()
    w["PLACEFP"] = w["PLACEFP"].astype(int).map(lambda x: f"{x:05d}")
    w = w[["PLACEFP", "TOTAL_BUILDINGS", "BUILDINGS_FRACTION_DE", "BUILDINGS_FRACTION_IE",
           "RISK_STATE_RANK", "RISK_NATIONAL_RANK", "INSUFFICIENT_DATA"]]
    p = p.merge(w, on="PLACEFP", how="left", validate="one_to_one")
    print(f"{len(p):,} places, {p['RISK_NATIONAL_RANK'].notna().sum():,} with WRC risk")
    p.to_file(OUT / "ca_places.gpkg", driver="GPKG")


def places_plain(state):
    """Census places without wildfire risk (states outside the main study)."""
    p = gpd.read_file(f"zip://{RAW / f'tl_2020_{FIPS[state]}_place.zip'}").to_crs(CRS[state])
    p[["GEOID", "PLACEFP", "NAME", "NAMELSAD", "LSAD", "geometry"]].to_file(OUT / f"{state}_places.gpkg", driver="GPKG")


if __name__ == "__main__":
    import sys
    OUT.mkdir(parents=True, exist_ok=True)
    state = sys.argv[1] if len(sys.argv) > 1 else "ca"
    if state == "ca":
        places()
    else:
        places_plain(state)
    blocks(state)
