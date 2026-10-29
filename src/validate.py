"""Known-answer checks against published evacuation studies (PLAN.md V1-V5)
and the time-step convergence check. Writes results/validation.csv."""
import sys

import geopandas as gpd
import pandas as pd
from shapely.ops import unary_union

from common import DERIVED, RESULTS, blocks, network, place
from town import Scenario, solve

FREEWAY = dict(safe_highways=("motorway",), closed_boundary=True)


def cases():
    yield dict(case="V1 Mill Valley west of US-101", polys=["Mill Valley", "Tamalpais-Homestead Valley", "Alto"],
               sc=Scenario(buffer_m=3000, vehicles_total=11372 * 1.5, **FREEWAY),
               published_90=3.7 * 60, published_100=None, source="arXiv 2307.07108 (SUMO, no signals)")
    yield dict(case="V2 Portola Valley", polys=["Portola Valley"], sc=Scenario(veh_per_hh=1.9),
               published_90=82.5, published_100=187.5, source="Fehr & Peers 2022 via Almanac")
    yield dict(case="V3 Waikoloa Village, Hawaii", polys=["Waikoloa Village"], state="hi",
               sc=Scenario(veh_per_hh=1.5), published_90=None, published_100=275,
               source="KLD 2026 for Hawaii County, last vehicle 4 h 35 (with departure delays)")
    yield dict(case="V4 Laguna Beach", polys=["Laguna Beach"], sc=Scenario(veh_per_hh=1.5),
               published_90=None, published_100=260, source="city egress study, 4 h 20 average (second-hand)")


def hi_place(name):
    p = gpd.read_file(DERIVED / "hi_places.gpkg")
    return p[p.NAME == name].geometry.iloc[0]


def run():
    rows = []
    for c in cases():
        state = c.get("state", "ca")
        nodes, edges = network("hawaii" if state == "hi" else "california")
        b = blocks(state)
        get = hi_place if state == "hi" else place
        poly = unary_union([get(n) for n in c["polys"]])
        r = solve(c["case"], poly, nodes, edges, b, c["sc"], want_bottleneck=False)
        rows.append({k: c[k] for k in ("case", "source", "published_90", "published_100")} |
                    {k: r.get(k) for k in ("vehicles", "clearance90_min", "clearance_min", "cut_vph", "dt_min")})
        print(rows[-1], flush=True)
    df = pd.DataFrame(rows)
    pub = df.published_90.where(df.published_90.notna(), df.published_100)
    ours = df.clearance90_min.where(df.published_90.notna(), df.clearance_min)
    df["ratio_ours_to_published"] = ours / pub
    df["lower_bound_ok"] = (ours <= pub) & (ours >= pub / 5)
    df.loc[df.case.str.startswith("V1"), "lower_bound_ok"] = (df.ratio_ours_to_published - 1).abs() <= 0.30
    df.to_csv(RESULTS / "validation.csv", index=False)
    print(df[["case", "ratio_ours_to_published", "lower_bound_ok"]].to_string())
    return df


def convergence(n=20, seed=0):
    """Clearance with the default step versus half that step."""
    from run_towns import towns
    nodes, edges = network()
    b = blocks()
    sel = towns().sample(n, random_state=seed)
    rows = []
    for g, name, poly in zip(sel.GEOID, sel.NAME, sel.geometry):
        a = solve(name, poly, nodes, edges, b, Scenario(), want_bottleneck=False)
        half = solve(name, poly, nodes, edges, b, Scenario(), want_bottleneck=False, dt_override=a["dt_min"] / 2)
        rows.append({"geoid": g, "name": name, "dt": a["dt_min"], "clear": a["clearance_min"],
                     "clear_half_dt": half["clearance_min"]})
        print(rows[-1], flush=True)
    df = pd.DataFrame(rows)
    df["rel_change"] = (df.clear_half_dt - df.clear) / df.clear
    df.to_csv(RESULTS / "convergence.csv", index=False)
    print(df.rel_change.abs().describe())
    return df


if __name__ == "__main__":
    {"cases": run, "convergence": convergence}[sys.argv[1] if len(sys.argv) > 1 else "cases"]()
