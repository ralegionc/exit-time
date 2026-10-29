"""Quickest evacuation on a road network.

The road network is a directed graph. Each arc has a capacity (vehicles per
time step) and a transit time (whole time steps). Vehicles start at source
nodes, either all at once or on a release schedule, and are safe once they
reach the single sink node. Clearance time is the first step T by which every
vehicle can be at the sink.

Feasibility of a given T is a max-flow on the time-expanded network
(Ford and Fulkerson 1958): one copy of every node per step, road arcs that
jump forward by their transit time, and unlimited holdover arcs that let
vehicles queue at a node. T is found by binary search. Queues are unlimited
and drivers follow the system-optimal routing, so the result is a lower bound
on real clearance time for the assumed demand and capacities.
"""
from dataclasses import dataclass

import numpy as np
from ortools.graph.python import max_flow


@dataclass
class Network:
    """Static network. Node ids are 0..n-1 and `sink` is one of them."""
    n: int
    tail: np.ndarray        # int, arc start node
    head: np.ndarray        # int, arc end node
    cap: np.ndarray         # int, vehicles per step
    tau: np.ndarray         # int, transit time in steps (>= 0)
    sink: int

    def __post_init__(self):
        self.tail = np.asarray(self.tail, dtype=np.int64)
        self.head = np.asarray(self.head, dtype=np.int64)
        self.cap = np.asarray(self.cap, dtype=np.int64)
        self.tau = np.asarray(self.tau, dtype=np.int64)
        keep = (self.tail != self.head) & (self.cap > 0) & (self.tail != self.sink)
        self.tail, self.head = self.tail[keep], self.head[keep]
        self.cap, self.tau = self.cap[keep], self.tau[keep]
        if (self.tau < 0).any():
            raise ValueError("negative transit time")


def _release_matrix(supply, release):
    """Vehicles entering at each source node and step, shape (n, steps).

    `release` is None (everyone leaves at step 0) or a 1-D array of cumulative
    fractions per step ending at 1.0, shared by all sources.
    """
    supply = np.asarray(supply, dtype=np.int64)
    if release is None:
        return supply[:, None]
    release = np.asarray(release, dtype=float)
    if abs(release[-1] - 1.0) > 1e-9 or (np.diff(release) < -1e-12).any():
        raise ValueError("release must be cumulative and end at 1")
    cum = np.floor(supply[:, None] * release[None, :] + 1e-9).astype(np.int64)
    cum[:, -1] = supply
    return np.diff(cum, axis=1, prepend=0)


def _expand(net, rel, T):
    """Arc lists of the time-expanded graph for horizon T (layers 0..T)."""
    n = net.n
    total = int(rel.sum())
    big = total + 1                          # acts as infinite capacity
    S, K = (T + 1) * n, (T + 1) * n + 1
    rows, cols, caps = [], [], []

    # road arcs: (u, t) -> (v, t + tau) for t + tau <= T
    for tau in np.unique(net.tau):
        if tau > T:
            continue
        sel = np.flatnonzero(net.tau == tau)
        t = np.arange(T - tau + 1)
        rows.append((t[:, None] * n + net.tail[sel][None, :]).ravel())
        cols.append(((t[:, None] + tau) * n + net.head[sel][None, :]).ravel())
        caps.append(np.broadcast_to(net.cap[sel], (len(t), len(sel))).ravel())

    # holdover arcs: (v, t) -> (v, t + 1)
    t = np.arange(T)
    v = np.arange(n)
    rows.append((t[:, None] * n + v[None, :]).ravel())
    cols.append(((t[:, None] + 1) * n + v[None, :]).ravel())
    caps.append(np.full(T * n, big, dtype=np.int64))

    # release arcs: S -> (s, t)
    src, step = np.nonzero(rel[:, : T + 1])
    rows.append(np.full(len(src), S))
    cols.append(step * n + src)
    caps.append(rel[src, step])

    # sink at the final layer
    rows.append(np.array([T * n + net.sink]))
    cols.append(np.array([K]))
    caps.append(np.array([big]))
    return (np.concatenate(rows).astype(np.int32), np.concatenate(cols).astype(np.int32),
            np.concatenate(caps).astype(np.int64), S, K)


def _maxflow(tails, heads, caps, S, K, cut=False):
    """Push-relabel max flow (OR-tools). Optionally the source side of a min cut."""
    smf = max_flow.SimpleMaxFlow()
    smf.add_arcs_with_capacity(tails, heads, caps)
    status = smf.solve(int(S), int(K))
    if status != smf.OPTIMAL:
        raise RuntimeError(f"max flow failed with status {status}")
    if not cut:
        return int(smf.optimal_flow())
    return int(smf.optimal_flow()), np.asarray(smf.get_source_side_min_cut(), dtype=np.int64)


def static_rate(net, sources):
    """Max steady flow per step from the source set to the sink (min-cut capacity)."""
    sources = np.asarray(sources, dtype=np.int64)
    S = net.n
    big = int(net.cap.sum()) + 1
    r = np.r_[net.tail, np.full(len(sources), S)]
    c = np.r_[net.head, sources]
    d = np.r_[net.cap, np.full(len(sources), big)]
    return _maxflow(r.astype(np.int32), c.astype(np.int32), d.astype(np.int64), S, net.sink)


def arrived_by(net, supply, T, release=None):
    """Vehicles that can be at the sink by step T."""
    rel = _release_matrix(supply, release)
    if rel.shape[1] > T + 1:                 # vehicles released after T cannot count
        rel = rel[:, : T + 1]
    return _maxflow(*_expand(net, rel, T))


def group_arrivals(net, supplies, T, cap, pool=None, pool_cap=0):
    """Vehicles at the sink by step T when each group of sources has its own cap.

    `supplies` is (groups, n): vehicles per node for each group (one town each),
    all leaving at step 0. Group k may send at most cap[k]. Groups flagged in
    `pool` also share one cap, `pool_cap`, between them. Every group meets its
    cap at once exactly when the result equals the sum of the caps (plus the
    pool cap in place of the pooled groups' own). One commodity is enough: with
    a single sink and one horizon, any flow splits into paths that each start
    in one group and arrive by T.
    """
    supplies = np.asarray(supplies, dtype=np.int64)
    k = len(supplies)
    r, c, d, S, K = _expand(net, supplies.sum(axis=0)[:, None], T)
    keep = r != S                            # drop the shared release arcs S -> (s, 0)
    r, c, d = [r[keep]], [c[keep]], [d[keep]]
    G, P = K + 1 + np.arange(k), K + 1 + k   # one node per group, one for the pool
    pool = np.zeros(k, dtype=bool) if pool is None else np.asarray(pool, dtype=bool)
    for g in range(k):
        s = np.flatnonzero(supplies[g])
        r.append(np.full(len(s), G[g]))
        c.append(s)                          # layer 0 copy of node s
        d.append(supplies[g, s])
    r.append(np.where(pool, P, S))
    c.append(G)
    d.append(np.asarray(cap, dtype=np.int64))
    if pool.any():
        r.append(np.array([S]))
        c.append(np.array([P]))
        d.append(np.array([pool_cap], dtype=np.int64))
    return _maxflow(np.concatenate(r).astype(np.int32), np.concatenate(c).astype(np.int32),
                    np.concatenate(d).astype(np.int64), S, K)


def first_ok(ok, lo, hi):
    """Smallest T in [lo, hi] with ok(T), given ok(hi) and ok monotone."""
    while lo < hi:
        mid = (lo + hi) // 2
        if ok(mid):
            hi = mid
        else:
            lo = mid + 1
    return hi


def clearance_steps(net, supply, release=None, hi=None, frac=1.0):
    """Smallest T at which a share `frac` of vehicles can be at the sink.

    With one sink, a single flow over time maximises arrivals at every step at
    once (Gale 1959), so the 90% time and the 100% time come from the same
    evacuation plan.
    """
    rel = _release_matrix(supply, release)
    total = int(rel.sum())
    if total == 0:
        return 0
    need = int(np.ceil(frac * total - 1e-9))
    last_release = int(np.flatnonzero(rel.sum(axis=0))[-1])

    def ok(T):
        return _maxflow(*_expand(net, rel[:, : T + 1], T)) >= need

    lo = last_release if frac >= 1 else 0    # nobody is out before they leave
    hi = hi or max(lo + 8, 2 * lo)
    while not ok(hi):
        lo, hi = hi + 1, hi * 2
        if hi > 1_000_000:
            raise RuntimeError("no finite clearance; is every source connected to the sink?")
    while lo < hi:
        mid = (lo + hi) // 2
        if ok(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def bottleneck(net, supply, T, release=None):
    """Share of time layers in which each static arc lies on the minimum cut.

    T is the clearance time. At T itself the flow equals the supply and the
    departure arcs form a trivial cut, so the cut is read at T - 1, the last
    horizon that falls short. Arcs from the source side to the sink side of
    the residual graph are saturated and form the cut. Holdover and release
    arcs are ignored, so the result names the roads that limit clearance.
    """
    T = max(T - 1, 0)
    rel = _release_matrix(supply, release)[:, : T + 1]
    r, c, d, S, K = _expand(net, rel, T)
    _, side = _maxflow(r, c, d, S, K, cut=True)
    reach = np.zeros(K + 1, dtype=bool)
    reach[side] = True

    n = net.n
    share = np.zeros(len(net.tail))
    for t in range(T + 1):
        live = net.tau <= T - t
        a = t * n + net.tail
        b = (t + net.tau) * n + net.head
        share += live & reach[a] & ~reach[np.minimum(b, K)]
    return share / (T + 1)
