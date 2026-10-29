"""Tables and the PLAN.md hypothesis tests from results/raw/base.jsonl.

Writes results/towns.csv (one row per town), results/summary.json.
"""
import json

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.stats import spearmanr

from common import RESULTS, network, places

TOP = 30


def mainland_flags(sel):
    """True where the town's roads join California's main road component."""
    nodes, edges = network()
    n = len(nodes)
    g = coo_matrix((np.ones(len(edges)), (edges.u.to_numpy(), edges.v.to_numpy())), shape=(n, n))
    _, label = connected_components(g, directed=False)
    big = np.bincount(label).argmax()
    pts = sel.geometry.representative_point()
    _, k = cKDTree(np.c_[nodes.x, nodes.y]).query(np.c_[pts.x, pts.y])
    return label[k] == big


def load():
    rows = [json.loads(l) for l in (RESULTS / "raw" / "base.jsonl").read_text(encoding="utf-8").splitlines()]
    df = pd.DataFrame(rows)
    base = df[df.scenario == "base"].set_index("geoid")
    # closures from the n1 run (blocked at the town line); the base run's own closures
    # shut whole OSM ways and are superseded
    n1 = RESULTS / "raw" / "n1.jsonl"
    close = pd.DataFrame([json.loads(l) for l in n1.read_text(encoding="utf-8").splitlines()])
    close = close.assign(stranded_share=close.stranded_vehicles / close.geoid.map(base.vehicles))
    g = close.groupby("geoid")
    worst = pd.DataFrame({"clearance_min": g.clearance_min.max(), "clearance90_min": g.clearance90_min.max(),
                          "stranded_vehicles": g.stranded_vehicles.max(), "stranded_share": g.stranded_share.max(),
                          "closed": close.sort_values(["stranded_vehicles", "clearance90_min"], ascending=False)
                                         .groupby("geoid").closed.first()})
    t = base[["name", "pop", "homes", "vehicles", "exit_roads", "exit_lanes", "people_per_exit_lane",
              "people_per_exit_road", "exit_roads_major", "exit_lanes_major", "people_per_major_exit_lane", "cut_vph", "clearance_min", "clearance90_min", "bound_min", "dt_min",
              "bottleneck_exit_share", "bottleneck_inside_share", "bottleneck_downstream_share"]].copy()
    t["n1_clearance_min"] = worst.clearance_min.reindex(t.index)
    t["n1_stranded_vehicles"] = worst.stranded_vehicles.reindex(t.index).fillna(0)
    t["n1_stranded_share"] = worst.stranded_share.reindex(t.index).fillna(0)
    t["n1_closed_osm"] = worst.closed.reindex(t.index)
    t["n1_rise"] = t.n1_clearance_min / t.clearance_min - 1
    t["n1_clearance90_min"] = worst.clearance90_min.reindex(t.index)
    t["n1_rise90"] = t.n1_clearance90_min / t.clearance90_min - 1

    p = places().set_index("GEOID")
    sel = p.loc[t.index]
    t["risk_national_rank"] = sel.RISK_NATIONAL_RANK
    t["mainland"] = mainland_flags(sel)
    pts = sel.geometry.representative_point()
    t["x"], t["y"] = pts.x, pts.y
    return t.sort_values("clearance90_min", ascending=False)


def overlap(a, b, k=TOP):
    return len(set(a.nlargest(k).index) & set(b.nlargest(k).index)) / k


def tests(t):
    m = t[t.mainland & t.clearance_min.notna()]
    s = {"towns": int(len(t)), "towns_mainland": int(len(m)), "islands_excluded": t.loc[~t.mainland, "name"].tolist()}
    # every test on both the headline 90% time and the 100% time (PLAN.md, change 2)
    for tag, col, n1, rise in (("t90", "clearance90_min", "n1_clearance90_min", "n1_rise90"),
                               ("t100", "clearance_min", "n1_clearance_min", "n1_rise")):
        h1 = {}
        for key, ratio in (("lane_ratio", "people_per_exit_lane"), ("road_ratio", "people_per_exit_road"),
                           ("major_lane_ratio", "people_per_major_exit_lane"), ("vehicles_only", "vehicles")):
            h1[f"spearman_{key}"] = spearmanr(m[ratio], m[col]).statistic
            h1[f"top30_overlap_{key}"] = overlap(m[ratio], m[col])
        # pre-registered: people per exit lane at the town line; the public-roads-only count is
        # a fairer version of the ratio, so H1 needs both to hold
        h1["supported"] = bool(all(h1[f"spearman_{k}"] < 0.8 or h1[f"top30_overlap_{k}"] < 0.6
                                   for k in ("lane_ratio", "major_lane_ratio")))

        fragile = (m[rise] > 0.5) | (m.n1_stranded_vehicles > 0)
        h3 = {"share_rise_over_50pct": float((m[rise] > 0.5).mean()),
              "share_any_stranded": float((m.n1_stranded_vehicles > 0).mean()),
              "share_fragile": float(fragile.mean())}
        for label, ex in (("all", "exit_roads"), ("public", "exit_roads_major")):
            three = m[ex] >= 3
            h3[f"towns_3plus_{label}_exits"] = int(three.sum())
            h3[f"share_fragile_among_3plus_{label}_exits"] = float(fragile[three].mean())
        h3["supported"] = bool(h3["share_rise_over_50pct"] >= 0.25
                               and h3["share_fragile_among_3plus_all_exits"] >= 0.10)

        d = {"over_1h_open": int((m[col] > 60).sum()), "over_2h_open": int((m[col] > 120).sum()),
             "over_4h_open": int((m[col] > 240).sum()),
             "over_1h_n1": int((m[n1] > 60).sum()), "over_2h_n1": int((m[n1] > 120).sum()),
             "over_4h_n1": int((m[n1] > 240).sum()),
             "median_open_min": float(m[col].median()), "p90_open_min": float(m[col].quantile(0.9)),
             "max_open_min": float(m[col].max()), "slowest": m[col].idxmax() and m.loc[m[col].idxmax(), "name"]}
        s[tag] = {"H1": h1, "H3": h3, "descriptive": d}

    # towns limited only by driving time have no road that stays on the cut; leave them out
    has_b = (m.bottleneck_exit_share + m.bottleneck_inside_share + m.bottleneck_downstream_share) > 0.5
    s["H2"] = {"towns_with_bottleneck": int(has_b.sum()), "towns_travel_time_only": int((~has_b).sum()),
               "share_towns_exit_minority": float((m.loc[has_b, "bottleneck_exit_share"] < 0.5).mean()),
               "mean_exit_share": float(m.loc[has_b, "bottleneck_exit_share"].mean()),
               "mean_inside_share": float(m.loc[has_b, "bottleneck_inside_share"].mean()),
               "mean_downstream_share": float(m.loc[has_b, "bottleneck_downstream_share"].mean())}
    s["H2"]["supported"] = s["H2"]["share_towns_exit_minority"] > 0.5
    s["stranding"] = {"towns_with_stranded_homes": int((m.n1_stranded_vehicles > 0).sum()),
                      "towns_over_5pct_stranded": int((m.n1_stranded_share > 0.05).sum()),
                      "vehicles_stranded_total": float(m.n1_stranded_vehicles.sum()),
                      "people_in_study": int(m["pop"].sum())}
    return s


def sensitivity(t):
    """How rankings and H1 move under each PLAN.md sensitivity scenario."""
    path = RESULTS / "raw" / "sensitivity.jsonl"
    if not path.exists():
        return None
    df = pd.DataFrame([json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()])
    m = t[t.mainland]
    rows = [{"scenario": "base", "median_t90_min": m.clearance90_min.median(),
             "towns_over_1h": int((m.clearance90_min > 60).sum()), "spearman_with_base": 1.0,
             "top30_overlap_with_base": 1.0,
             "h1_spearman_ratio": spearmanr(m.people_per_major_exit_lane, m.clearance90_min).statistic,
             "h1_top30_overlap": overlap(m.people_per_major_exit_lane, m.clearance90_min)}]
    for sc, g in df.groupby("scenario", sort=False):
        v = g.set_index("geoid").clearance90_min.reindex(m.index)
        ok = v.notna()
        rows.append({"scenario": sc, "median_t90_min": v.median(), "towns_over_1h": int((v > 60).sum()),
                     "spearman_with_base": spearmanr(v[ok], m.clearance90_min[ok]).statistic,
                     "top30_overlap_with_base": overlap(v[ok], m.clearance90_min[ok]),
                     "h1_spearman_ratio": spearmanr(m.people_per_major_exit_lane[ok], v[ok]).statistic,
                     "h1_top30_overlap": overlap(m.people_per_major_exit_lane[ok], v[ok])})
    out = pd.DataFrame(rows)
    out.to_csv(RESULTS / "sensitivity_summary.csv", index=False)
    return out


def atlas_picks(t):
    """Six towns for the street-level atlas, each showing a different failure."""
    m = t[t.mainland]
    picks = [m.clearance90_min.idxmax()]                                 # slowest with all roads open
    cut = m[m.n1_stranded_vehicles > 0]
    if len(cut):
        picks.append(cut.n1_stranded_vehicles.idxmax())                  # most vehicles cut off by one closure
    picks.append((m.n1_rise90.where(m.n1_stranded_vehicles == 0)).idxmax())  # largest slow-down from one closure
    rank_flow = m.clearance90_min.rank(ascending=False)
    rank_ratio = m.people_per_major_exit_lane.rank(ascending=False)
    picks.append((rank_ratio - rank_flow).where(rank_flow <= 30).idxmax())  # ratio says fine, flow says slow
    picks.append((rank_flow - rank_ratio).where(rank_ratio <= 10).idxmax())  # ratio says worst, flow says fast
    for g in m.sort_values("clearance90_min", ascending=False).index:
        if len(dict.fromkeys(picks)) >= 6:
            break
        picks.append(g)
    return list(dict.fromkeys(picks))[:6]


def main():
    t = load()
    t.to_csv(RESULTS / "towns.csv")
    picks = atlas_picks(t)
    (RESULTS / "atlas_picks.json").write_text(json.dumps(picks), encoding="utf-8")
    s = tests(t)
    sens = sensitivity(t)
    if sens is not None:
        s["sensitivity"] = sens.round(3).to_dict(orient="records")
        print(sens.round(2).to_string())
    (RESULTS / "summary.json").write_text(json.dumps(s, indent=2, default=float), encoding="utf-8")
    print(json.dumps(s, indent=2, default=float))
    cols = ["name", "pop", "vehicles", "clearance90_min", "clearance_min", "n1_clearance90_min", "n1_stranded_share",
            "people_per_major_exit_lane", "exit_roads_major", "bottleneck_exit_share"]
    print(t[t.mainland][cols].head(TOP).to_string())


if __name__ == "__main__":
    main()
