"""Evacuate neighbouring at-risk towns together, so towns that share a road compete for it.

A cluster is a set of towns whose regions (town plus the 2 km buffer) overlap,
joined transitively. Two named clusters are added that the overlap rule
misses (NAMED). Each cluster is solved once, with the union of its towns as
the polygon and their summed demand, and every member gets three 90% times
on the joint network (town.member_times):
  first     the town goes first: alone on the cluster's roads
  last      the town gives way: the others lose nothing to it
  together  the cluster: every town 90% out at once, nobody favoured
and is compared with its solo time. Solo times are rerun here with the current
code (results/towns.csv comes from an earlier base run whose road network
differs slightly, see README) and the towns.csv value is kept alongside.

Usage:
  python src/clusters.py run      # solve every cluster, resumable (results/raw/clusters.jsonl)
  python src/clusters.py solo     # every member town alone (results/raw/clusters_solo.jsonl)
  python src/clusters.py table    # write results/clusters.csv and print the README numbers
"""
import json
import multiprocessing as mp
import sys
import time
import traceback

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from common import RESULTS, blocks, network, places
from town import Scenario, solve

RAW = RESULTS / "raw" / "clusters.jsonl"
SOLO = RESULTS / "raw" / "clusters_solo.jsonl"
SC = Scenario()
DT = 1        # the solo runs' time step (all but one town), so cluster and solo minutes compare
# Clusters the overlap rule misses. Paradise is outside the at-risk set (risk to homes
# fell to the 80th percentile after the 2018 Camp Fire) but sits on the Skyway below
# Magalia; it joins by the same overlap rule. Big Bear is 10 km from Running Springs
# along SR-18, so the Rim of the World towns and Big Bear are joined across the gap:
# the region is their convex hull.
NAMED = {
    "skyway": {"add": ["0655520"], "seed": "0645120", "hull": False},   # Paradise, Magalia
    "rim-big-bear": {"towns": ["0617162", "0639444", "0663316", "0606434", "0606406"], "hull": True},
}


def towns_table():
    return pd.read_csv(RESULTS / "towns.csv", dtype={"geoid": str}).set_index("geoid")


def overlap_groups(geoids):
    """Connected groups (two or more towns) of overlapping buffered regions."""
    p = places().set_index("GEOID").loc[list(geoids)]
    g = gpd.GeoDataFrame(geometry=p.geometry.buffer(SC.buffer_m).values, crs=p.crs)
    pairs = gpd.sjoin(g, g, predicate="intersects")
    pairs = pairs[pairs.index < pairs.index_right]
    n = len(g)
    m = coo_matrix((np.ones(len(pairs)), (pairs.index.to_numpy(), pairs.index_right.to_numpy())), shape=(n, n))
    _, label = connected_components(m, directed=False)
    groups = pd.Series(p.index).groupby(label).apply(list)
    return [sorted(gr) for gr in groups if len(gr) > 1]


def clusters():
    """{id: (kind, [geoid, ...], hull)}, overlap clusters numbered slowest first."""
    solo = towns_table()
    groups = overlap_groups(solo.index)
    groups.sort(key=lambda gr: -solo.loc[gr, "clearance90_min"].max())
    out = {f"o{i + 1:02d}": ("overlap", gr, False) for i, gr in enumerate(groups)}
    for key, spec in NAMED.items():
        if "towns" in spec:
            out[key] = ("named", spec["towns"], spec["hull"])
        else:
            gr = next(gr for gr in overlap_groups(list(solo.index) + spec["add"]) if spec["seed"] in gr)
            out[key] = ("named", gr, spec["hull"])
    return out


def clean(r):
    return {k: (v.item() if isinstance(v, np.generic) else v) for k, v in r.items()}


def work(args):
    cid, kind, geoids, hull = args
    nodes, edges = network()
    b = blocks()
    p = places().set_index("GEOID")
    polys = {g: p.geometry[g] for g in geoids}
    union = shapely.union_all(list(polys.values()))
    t0 = time.time()
    try:
        r = solve(cid, union, nodes, edges, b, SC, want_bottleneck=False, dt_override=DT,
                  region=shapely.convex_hull(union) if hull else None, members=polys)
        for m in r["members"]:
            m["geoid"] = m.pop("name")
            m["name"] = p.NAME[m["geoid"]]
        r.update(cluster=cid, kind=kind, hull=hull, seconds=time.time() - t0)
    except Exception as e:                    # keep going; record the failure
        r = {"cluster": cid, "kind": kind, "error": repr(e), "trace": traceback.format_exc()[-800:]}
    return clean(r)


def work_solo(geoid):
    """One member town alone, with the current code (results/towns.csv may predate it)."""
    nodes, edges = network()
    p = places().set_index("GEOID")
    t0 = time.time()
    try:
        r = solve(p.NAME[geoid], p.geometry[geoid], nodes, edges, blocks(), SC, want_bottleneck=False)
        r.update(geoid=geoid, seconds=time.time() - t0)
    except Exception as e:
        r = {"geoid": geoid, "error": repr(e), "trace": traceback.format_exc()[-800:]}
    return clean(r)


def _pool_run(path, key, jobs, fn, workers):
    done = set()
    if path.exists():
        done = {json.loads(l)[key] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()}
    jobs = [j for j in jobs if (j[0] if isinstance(j, tuple) else j) not in done]
    print(f"{path.name}: {len(jobs)} to do", flush=True)
    t0 = time.time()
    with mp.Pool(workers) as pool, open(path, "a", encoding="utf-8") as f:
        for i, r in enumerate(pool.imap_unordered(fn, jobs), 1):
            f.write(json.dumps(r) + "\n")
            f.flush()
            print(f"[{i}/{len(jobs)} {time.time() - t0:.0f}s] {r[key]}: "
                  f"{r.get('together90_min', r.get('clearance90_min', r.get('error')))}", flush=True)


def run(workers=3):
    RAW.parent.mkdir(parents=True, exist_ok=True)
    p = places().set_index("GEOID")
    jobs = [(cid, kind, gr, hull) for cid, (kind, gr, hull) in clusters().items()]
    jobs.sort(key=lambda j: -p.loc[j[2], "pop"].sum())          # big ones first
    _pool_run(RAW, "cluster", jobs, work, workers)


def run_solo(workers=6):
    geoids = sorted({g for _, gr, _ in clusters().values() for g in gr})
    _pool_run(SOLO, "geoid", geoids, work_solo, workers)


def read(path):
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    bad = [r.get("cluster", r.get("geoid")) for r in rows if "error" in r]
    if bad:
        raise RuntimeError(f"{path.name}: failed {bad}")
    return rows


def table():
    towns = towns_table()
    solo = {r["geoid"]: r for r in read(SOLO)}
    out = []
    for r in read(RAW):
        names = " + ".join(m["name"] for m in sorted(r["members"], key=lambda m: -m["pop"]))
        for m in r["members"]:
            g = m["geoid"]
            out.append({
                "cluster": r["cluster"], "kind": r["kind"], "cluster_towns": names,
                "n_towns": len(r["members"]), "cluster_pop": r["pop"], "cluster_vehicles": r["vehicles"],
                "geoid": g, "name": m["name"], "pop": m["pop"], "vehicles": m["vehicles"],
                "in_at_risk_set": g in towns.index,
                "solo90_min": solo[g]["clearance90_min"],
                "solo90_towns_csv_min": towns.clearance90_min.get(g, np.nan),
                "first90_min": m["first90_min"], "last90_min": m["last90_min"],
                "together90_min": r["together90_min"], "pooled90_min": r["clearance90_min"],
                "cluster100_min": r["clearance_min"], "dt_min": r["dt_min"], "region": "convex hull" if r["hull"]
                else "union of towns"})
    t = pd.DataFrame(out)
    t["added_first_min"] = t.first90_min - t.solo90_min
    t["added_last_min"] = t.last90_min - t.solo90_min
    t["added_together_min"] = t.together90_min - t.solo90_min
    t = t.sort_values(["kind", "cluster", "pop"], ascending=[False, True, False])
    t.to_csv(RESULTS / "clusters.csv", index=False, encoding="utf-8")
    report(t)
    return t


def report(t):
    """The numbers quoted in the README section."""
    o = t[t.kind == "overlap"]
    d = (o.solo90_min - o.solo90_towns_csv_min).dropna()
    print("solo rerun minus towns.csv: %d of %d towns differ, median %.0f, range %.0f to %.0f min"
          % ((d != 0).sum(), len(d), d.median(), d.min(), d.max()))
    print("towns sharing a road (last > first): %d of %d" % ((o.last90_min > o.first90_min).sum(), len(o)))
    c = o.groupby("cluster").agg(together=("together90_min", "first"), slowest_solo=("solo90_min", "max"),
                                 slowest_first=("first90_min", "max"), towns=("cluster_towns", "first"),
                                 n=("n_towns", "first"))
    c["added"] = c.together - c.slowest_solo
    c["sharing"] = c.together - c.slowest_first
    print(f"{len(c)} overlap clusters, {len(o)} towns")
    print("cluster added over slowest solo, min: median %.0f, mean %.1f, >10 min: %d, >30 min: %d, max %.0f"
          % (c.added.median(), c.added.mean(), (c.added > 10).sum(), (c.added > 30).sum(), c.added.max()))
    print("  of which sharing (together minus slowest first): median %.0f, mean %.1f; region (first minus solo) "
          "for the slowest town: median %.0f" % (c.sharing.median(), c.sharing.mean(),
                                                  (c.slowest_first - c.slowest_solo).median()))
    print(c.sort_values("added", ascending=False).head(12).to_string())
    print("\nper town, added over solo (min): first median %.0f, last median %.0f, last > 10: %d, last > 30: %d, "
          "last > 60: %d; first > 10: %d" % (o.added_first_min.median(), o.added_last_min.median(),
                                              (o.added_last_min > 10).sum(), (o.added_last_min > 30).sum(),
                                              (o.added_last_min > 60).sum(), (o.added_first_min > 10).sum()))
    over = lambda s, h: int((s > h).sum())              # noqa: E731
    print("towns over 1 h: solo %d, first %d, last %d; over 2 h: solo %d, last %d"
          % (over(o.solo90_min, 60), over(o.first90_min, 60), over(o.last90_min, 60),
             over(o.solo90_min, 120), over(o.last90_min, 120)))
    cols = ["cluster", "name", "pop", "solo90_min", "first90_min", "last90_min", "together90_min"]
    print(o.sort_values("added_last_min", ascending=False)[cols].head(15).to_string(index=False))
    print("\nnamed clusters")
    print(t[t.kind == "named"][cols + ["pooled90_min"]].to_string(index=False))


if __name__ == "__main__":
    {"run": run, "solo": run_solo, "table": table}[sys.argv[1] if len(sys.argv) > 1 else "run"]()
