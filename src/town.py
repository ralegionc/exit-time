"""Turn one town into an evacuation problem and solve it.

A town is a polygon (a Census place, or a study area from a published
evacuation study). The model region is that polygon plus a buffer. Every
occupied home inside the polygon sends `veh_per_hh` vehicles from the road
node nearest its Census block. A vehicle is safe once it drives out of the
buffered region.
"""
from collections import defaultdict
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree

from flow import Network, bottleneck, clearance_steps, first_ok, group_arrivals, static_rate

# Effective evacuation capacity, vehicles per hour per lane. Freeway values follow
# HCM-style planning practice for evacuations; the arterial value matches the
# 1,200 vphpl used in published California evacuation studies. All are assumptions
# varied in the sensitivity runs.
LANE_CAP = {"motorway": 1900, "motorway_link": 1300, "trunk": 1600, "trunk_link": 1200,
            "primary": 1200, "primary_link": 1000, "secondary": 1000, "secondary_link": 900,
            "tertiary": 900, "tertiary_link": 800, "unclassified": 700, "residential": 600,
            "road": 600, "living_street": 400, "service": 400, "track": 200}
# Free-flow speeds in mph when OSM has no maxspeed.
SPEED_MPH = {"motorway": 65, "motorway_link": 35, "trunk": 55, "trunk_link": 35, "primary": 45,
             "primary_link": 30, "secondary": 40, "secondary_link": 30, "tertiary": 35,
             "tertiary_link": 25, "unclassified": 30, "residential": 25, "road": 25,
             "living_street": 15, "service": 15, "track": 10}
# homes join public streets only: not freeways, ramps, service lanes or dirt tracks
NO_LOAD = {"motorway", "motorway_link", "trunk_link", "service", "track"}
SPREAD_K = 3                                 # street nodes a block's vehicles are spread over
SKIP_SERVICE = {"driveway", "parking_aisle", "drive-through", "parking"}


@dataclass
class Scenario:
    buffer_m: float = 2000.0
    veh_per_hh: float = 1.5
    homes: str = "occupied"                  # or "all" (every housing unit, peak season)
    cap_scale: float = 1.0                   # multiplies every lane capacity
    include_track: bool = False
    depart_min: float = 0.0                  # 0 = everyone leaves at once, else linear over this
    closed_osm: tuple = ()                   # OSM way ids closed (blocked by fire)
    safe_highways: tuple = ()                # entering these classes counts as safe (e.g. a freeway)
    closed_boundary: bool = False            # only safe_highways lead out; other exits are shut
    vehicles_total: float = 0.0              # if set, rescale demand to this many vehicles
    lane_cap: dict = field(default_factory=lambda: dict(LANE_CAP))
    scale: int = 10                          # vehicles are counted in tenths


def arcs_for_region(nodes, edges, region, sc):
    """Directed arcs inside `region`, with arcs that leave it sent to the sink."""
    minx, miny, maxx, maxy = region.bounds
    box = nodes[(nodes.x >= minx) & (nodes.x <= maxx) & (nodes.y >= miny) & (nodes.y <= maxy)]
    inside = pd.Series(shapely.contains_xy(region, box.x.to_numpy(), box.y.to_numpy()), index=box.node)
    e = edges[edges.u.isin(box.node) | edges.v.isin(box.node)]
    e = e[~(e.highway.eq("service") & e.service.isin(SKIP_SERVICE))]
    if not sc.include_track:
        e = e[e.highway.ne("track")]
    in_u = e.u.map(inside).astype("boolean").fillna(False).to_numpy(bool)
    in_v = e.v.map(inside).astype("boolean").fillna(False).to_numpy(bool)

    hw = e.highway.to_numpy()
    lane = np.array([sc.lane_cap[h] for h in hw]) * sc.cap_scale
    mph = np.array([SPEED_MPH[h] for h in hw]) * 1.609344
    kmh = np.where(np.isfinite(e.speed_kmh.to_numpy()) & (e.speed_kmh.to_numpy() > 5), e.speed_kmh.to_numpy(), mph)
    minutes = e.length_m.to_numpy() / 1000 / kmh * 60
    rows = []
    for a, b, ia, ib, lanes in [(e.u, e.v, in_u, in_v, e.lanes_fwd), (e.v, e.u, in_v, in_u, e.lanes_bwd)]:
        ln = lanes.to_numpy()
        ok = ia & (ln > 0)                   # arcs must start inside the region
        rows.append(pd.DataFrame({
            "tail": a.to_numpy()[ok], "head": np.where(ib[ok], b.to_numpy()[ok], -1),
            "vph": (ln * lane)[ok], "minutes": minutes[ok], "lanes": ln[ok],
            "highway": hw[ok], "osm_id": e.osm_id.to_numpy()[ok]}))
    arcs = pd.concat(rows, ignore_index=True)
    safe = arcs.highway.isin(sc.safe_highways)
    if sc.closed_boundary:
        arcs, safe = arcs[(arcs["head"] != -1) | safe], safe[(arcs["head"] != -1) | safe]
    arcs.loc[safe, "head"] = -1
    return arcs.reset_index(drop=True), inside[inside].index.to_numpy()


def reach_sink(arcs):
    """Nodes with a directed path to the sink (-1)."""
    into = defaultdict(list)
    for t, h in zip(arcs["tail"].to_numpy(), arcs["head"].to_numpy()):
        into[h].append(t)
    seen, stack = {-1}, [-1]
    while stack:
        for t in into[stack.pop()]:
            if t not in seen:
                seen.add(t)
                stack.append(t)
    seen.discard(-1)
    return seen


def contract(arcs, keep):
    """Remove zero-supply nodes that only pass traffic through.

    A node with no supply and one predecessor/successor set {p, q} is replaced
    by direct arcs p -> q (capacity min, time sum). Cul-de-sacs with no supply
    are dropped. Waiting at the removed node is equivalent to waiting upstream,
    so the flow over time is unchanged.
    """
    arcs = {i: (int(t), int(h), float(c), float(m), i)
            for i, (t, h, c, m) in enumerate(arcs[["tail", "head", "vph", "minutes"]].itertuples(index=False))}
    out_, in_ = defaultdict(set), defaultdict(set)
    for i, (t, h, *_rest) in arcs.items():
        out_[t].add(i)
        in_[h].add(i)
    origin = {i: [i] for i in arcs}          # contracted arc -> original arc ids
    next_id = len(arcs)

    def drop(x):
        for i in list(out_[x]) + list(in_[x]):
            t, h = arcs[i][0], arcs[i][1]
            out_[t].discard(i)
            in_[h].discard(i)
            del arcs[i]
        out_.pop(x, None)
        in_.pop(x, None)

    queue = list(set(out_) | set(in_))
    while queue:
        x = queue.pop()
        if x == -1 or x in keep or (x not in out_ and x not in in_):
            continue
        pred = {arcs[i][0] for i in in_[x]} - {x}
        succ = {arcs[i][1] for i in out_[x]} - {x}
        nbrs = pred | succ
        if not in_[x] or not out_[x] or len(nbrs) == 1:
            # nothing enters, nothing leaves, or a cul-de-sac that only leads back
            drop(x)
            queue += list(nbrs)
            continue
        if len(nbrs) != 2 or len(in_[x]) > 2 or len(out_[x]) > 2:
            # parallel arcs would multiply on every contraction (2 x 2, 4 x 2, ...) along a chain
            continue
        new = []
        for i in in_[x]:
            for j in out_[x]:
                p, q = arcs[i][0], arcs[j][1]
                if p != q and p != x and q != x:
                    new.append((p, q, min(arcs[i][2], arcs[j][2]), arcs[i][3] + arcs[j][3], origin[i] + origin[j]))
        drop(x)
        for p, q, c, m, o in new:
            arcs[next_id] = (p, q, c, m, next_id)
            origin[next_id] = o
            out_[p].add(next_id)
            in_[q].add(next_id)
            next_id += 1
        queue += list(nbrs)
    rows = [(t, h, c, m, origin[i]) for i, (t, h, c, m, _) in arcs.items()]
    return pd.DataFrame(rows, columns=["tail", "head", "vph", "minutes", "origin"])


def demand(blocks, polygon, nodes, load_nodes, sc):
    """Vehicles per load node from the blocks whose point falls in `polygon`.

    Node ids equal row positions in `nodes`, as written by roads.py.
    """
    minx, miny, maxx, maxy = polygon.bounds
    b = blocks[(blocks.x >= minx) & (blocks.x <= maxx) & (blocks.y >= miny) & (blocks.y <= maxy)]
    b = b[shapely.contains_xy(polygon, b.x.to_numpy(), b.y.to_numpy())]
    homes = b["occupied" if sc.homes == "occupied" else "housing"].to_numpy()
    xy = np.c_[nodes.x.to_numpy()[load_nodes], nodes.y.to_numpy()[load_nodes]]
    # a block is not a point: share its vehicles among its nearest street nodes
    # (those within twice the nearest distance plus 150 m), so one driveway
    # never carries a whole subdivision
    k = min(SPREAD_K, len(load_nodes))
    dist, idx = cKDTree(xy).query(b[["x", "y"]].to_numpy(), k=k)
    dist, idx = dist.reshape(len(b), k), idx.reshape(len(b), k)
    w = (dist <= 2 * dist[:, [0]] + 150).astype(float)
    w /= w.sum(axis=1, keepdims=True)
    amount = (homes * sc.veh_per_hh)[:, None] * w
    veh = pd.Series(amount.ravel(), index=np.asarray(load_nodes)[idx.ravel()])
    veh = veh[veh > 0].groupby(level=0).sum()
    return veh, int(b["pop"].sum()), int(homes.sum())


def member_times(net, sups, T):
    """90% times, in steps, for the towns of a cluster evacuated together.

    `sups` is (towns, n), each town's vehicles per node, and T is the joint 100%
    clearance step, by which every town's 90% is reachable. Per town:
      first: the town alone on the cluster's roads (it goes first, the rest wait);
      last: the town gives way: by then the others get out as many vehicles as
            they could without it, each up to its own 90%.
    For the cluster, together: every town has 90% out at once, nobody favoured.
    first <= last <= together for every town; if a town shares no road with the
    rest, its first and last times are equal. The searches assume a feasible
    time stays feasible later.
    """
    need = np.ceil(0.9 * sups.sum(axis=1) - 1e-9).astype(np.int64)
    k = len(sups)
    first = np.array([clearance_steps(net, s, hi=T, frac=0.9) for s in sups])
    together = first_ok(lambda t: group_arrivals(net, sups, t, need) >= need.sum(), int(first.max()), T)
    last = []
    for i in range(k):
        rest = np.arange(k) != i

        def gives_way(t):
            others = group_arrivals(net, sups[rest], t, need[rest])
            return group_arrivals(net, sups, t, need, pool=rest, pool_cap=others) >= need[i] + others

        last.append(first_ok(gives_way, int(first[i]), together))
    return first, np.array(last), together


def solve(name, polygon, nodes, edges, blocks, sc=Scenario(), want_bottleneck=True, dt_override=None,
          region=None, members=None):
    """Clearance times for the homes inside `polygon`.

    `region` is the area a vehicle must leave, before the buffer (default
    `polygon`). For a cluster of towns, `polygon` is their union, `members`
    maps each town's name to its own polygon, and the result gains each
    member's times inside the joint problem (see member_times).
    """
    if members and (sc.depart_min or sc.vehicles_total):
        raise ValueError("member times assume everyone leaves at once with census demand")
    region = (polygon if region is None else region).buffer(sc.buffer_m)
    arcs, inside = arcs_for_region(nodes, edges, region, sc)
    ok = reach_sink(arcs)
    loadable = set(arcs.loc[~arcs.highway.isin(NO_LOAD), "tail"]) & ok
    load_nodes = np.array(sorted(loadable & set(inside)))
    if len(load_nodes) == 0:
        return {"name": name, "error": "no road can reach outside the region"}
    # homes join the open network; a closure applied afterwards can strand them
    veh, pop, homes = demand(blocks, polygon, nodes, load_nodes, sc)
    if sc.vehicles_total:                    # match a published study's demand exactly
        veh = veh * (sc.vehicles_total / veh.sum())
    stranded = 0.0
    if sc.closed_osm:
        # the road is blocked where it crosses the town line (both directions), not along its
        # whole length: homes along it inside town can still drive to another exit
        xs, ys = nodes.x.to_numpy(), nodes.y.to_numpy()
        a_in = shapely.contains_xy(polygon, xs[arcs["tail"]], ys[arcs["tail"]])
        hd = arcs["head"].to_numpy()
        b_in = np.zeros(len(arcs), dtype=bool)
        b_in[hd >= 0] = shapely.contains_xy(polygon, xs[hd[hd >= 0]], ys[hd[hd >= 0]])
        blocked = arcs.osm_id.isin(sc.closed_osm).to_numpy() & (a_in != b_in)
        arcs = arcs[~blocked].reset_index(drop=True)
        ok = reach_sink(arcs)
        cut_off = ~veh.index.isin(list(ok))
        stranded = float(veh[cut_off].sum())
        veh = veh[~cut_off]
        if veh.sum() == 0:
            return {"name": name, "pop": pop, "homes": homes, "stranded_vehicles": stranded,
                    "error": "every home cut off"}

    live = arcs[arcs["tail"].isin(ok) & (arcs["head"].isin(ok) | (arcs["head"] == -1))].reset_index(drop=True)

    # exits as the people-per-exit ratios count them: roads crossing the town line outward
    nx_, ny_ = nodes.x.to_numpy(), nodes.y.to_numpy()
    t_in = shapely.contains_xy(polygon, nx_[live["tail"]], ny_[live["tail"]])
    h = live["head"].to_numpy()
    h_in = np.zeros(len(live), dtype=bool)
    h_in[h >= 0] = shapely.contains_xy(polygon, nx_[h[h >= 0]], ny_[h[h >= 0]])
    crossing = t_in & ~h_in
    exits = live[crossing]
    res = {"name": name, "pop": pop, "homes": homes, "vehicles": float(veh.sum()),
           "exit_roads": int(exits.osm_id.nunique()), "exit_lanes": int(exits.lanes.sum()),
           "exit_vph": float(exits.vph.sum())}
    res["people_per_exit_lane"] = pop / max(res["exit_lanes"], 1)
    res["people_per_exit_road"] = pop / max(res["exit_roads"], 1)
    # the fairer ratio: public roads only, no service lanes or tracks crossing a ragged town line
    major = exits[~exits.highway.isin(["service", "track"])]
    res["exit_roads_major"] = int(major.osm_id.nunique())
    res["exit_lanes_major"] = int(major.lanes.sum())
    res["people_per_major_exit_lane"] = pop / max(res["exit_lanes_major"], 1)
    res["stranded_vehicles"] = stranded
    # closure candidates: the three largest public exit roads, then any others
    cap_major = major.groupby("osm_id").vph.sum().sort_values(ascending=False)
    cap_other = exits[~exits.osm_id.isin(cap_major.index)].groupby("osm_id").vph.sum().sort_values(ascending=False)
    top = pd.concat([cap_major, cap_other]).head(3)
    res["top_exits"] = [(int(k), float(v)) for k, v in top.items()]
    small = contract(live, set(veh.index))
    ids = pd.Index(sorted(set(small["tail"]) | set(small["head"]) - {-1}))
    sink = len(ids)
    index = pd.Series(np.arange(len(ids)), index=ids)
    tail = index.loc[small["tail"]].to_numpy()
    head = np.where(small["head"] == -1, sink, index.reindex(small["head"]).fillna(sink).to_numpy()).astype(int)
    supply = np.zeros(sink + 1)
    supply[index.loc[veh.index].to_numpy()] = veh.to_numpy()

    # lower bound: the whole demand pushed through the min cut at full rate
    static = Network(n=sink + 1, tail=tail, head=head, cap=np.round(small.vph.to_numpy()).astype(int),
                     tau=np.zeros(len(small), dtype=int), sink=sink)
    cut_vph = static_rate(static, np.flatnonzero(supply > 0))
    res["cut_vph"] = float(cut_vph)
    bound_min = res["vehicles"] / max(cut_vph, 1e-9) * 60

    # time step: about 200 layers at the expected answer, never coarser than 5 min
    dt = float(np.clip(np.ceil((bound_min + 30 + sc.depart_min) / 200), 1, 5))
    if dt_override:
        dt = float(dt_override)
    cap = np.maximum(np.round(small.vph.to_numpy() * dt / 60 * sc.scale), 1).astype(int)
    tau = np.round(small.minutes.to_numpy() / dt).astype(int)
    net = Network(n=sink + 1, tail=tail, head=head, cap=cap, tau=tau, sink=sink)
    sup = np.round(supply * sc.scale).astype(np.int64)
    release = None
    if sc.depart_min > 0:
        k = int(np.ceil(sc.depart_min / dt))
        release = np.arange(1, k + 1) / k
    hi = int((bound_min + 60 + sc.depart_min) / dt)
    T = clearance_steps(net, sup, release=release, hi=hi)
    T90 = clearance_steps(net, sup, release=release, hi=T, frac=0.9)
    res.update({"dt_min": dt, "clearance_min": T * dt, "clearance90_min": T90 * dt,
                "bound_min": bound_min, "nodes": int(sink + 1), "arcs": int(len(small))})
    if members:
        sups, rows = [], []
        for mname, mpoly in members.items():
            v, mpop, mhomes = demand(blocks, mpoly, nodes, load_nodes, sc)
            v = v[v.index.isin(veh.index)]   # less any homes a closure cut off
            s = np.zeros(sink + 1)
            s[index.loc[v.index].to_numpy()] = v.to_numpy()
            sups.append(np.round(s * sc.scale).astype(np.int64))
            rows.append({"name": mname, "pop": mpop, "homes": mhomes, "vehicles": float(v.sum())})
        first, last, together = member_times(net, np.array(sups), T)
        for r, f, l in zip(rows, first, last):
            r.update(first90_min=float(f * dt), last90_min=float(l * dt))
        res.update(members=rows, together90_min=float(together * dt))
    if want_bottleneck and T > 0:
        share = bottleneck(net, sup, T, release=release)
        hot = np.flatnonzero(share > 0.5)
        orig = set()
        for i in hot:
            orig.update(small.origin.iloc[i])
        osm = live.osm_id.iloc[sorted(orig)] if orig else pd.Series([], dtype=int)
        res["bottleneck_osm"] = sorted(set(osm.astype(int).tolist()))
        # where the binding roads sit: on the town line, inside town, or downstream
        where = {"exit": 0.0, "inside": 0.0, "downstream": 0.0}
        for i in hot:
            o = small.origin.iloc[i]
            kind = "exit" if crossing[o].any() else "inside" if t_in[o].all() else "downstream"
            where[kind] += small.vph.iloc[i]
        tot = sum(where.values()) or 1.0
        for k, v in where.items():
            res[f"bottleneck_{k}_share"] = v / tot
        res["bottleneck_vph"] = float(small.vph.iloc[hot].sum())
    return res


def run_scenarios(name, polygon, nodes, edges, blocks, scenarios):
    out = []
    for label, sc in scenarios.items():
        r = solve(name, polygon, nodes, edges, blocks, sc, want_bottleneck=(label == "base"))
        r["scenario"] = label
        out.append(r)
    return out


__all__ = ["Scenario", "solve", "run_scenarios", "replace", "LANE_CAP"]
