"""Known-answer tests for the quickest-flow solver."""
import math
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flow import Network, arrived_by, bottleneck, clearance_steps  # noqa: E402


def road(c, tau):
    return Network(n=2, tail=[0], head=[1], cap=[c], tau=[tau], sink=1)


@pytest.mark.parametrize("c,tau,N", [(10, 5, 95), (10, 0, 95), (7, 3, 7), (1, 12, 40), (25, 9, 1000)])
def test_single_road_closed_form(c, tau, N):
    # the first car arrives at step tau, then c per step
    assert clearance_steps(road(c, tau), [N, 0]) == tau + math.ceil(N / c) - 1


def test_arrivals_ramp_linearly():
    net = road(10, 5)
    assert arrived_by(net, [95, 0], 4) == 0
    assert arrived_by(net, [95, 0], 5) == 10
    assert arrived_by(net, [95, 0], 13) == 90
    assert arrived_by(net, [95, 0], 14) == 95


def test_parallel_roads_add():
    net = Network(n=2, tail=[0, 0], head=[1, 1], cap=[10, 5], tau=[4, 4], sink=1)
    assert clearance_steps(net, [150, 0]) == 4 + 10 - 1


def test_series_bottleneck_governs():
    net = Network(n=3, tail=[0, 1], head=[1, 2], cap=[20, 5], tau=[2, 3], sink=2)
    assert clearance_steps(net, [50, 0, 0]) == 5 + 10 - 1


def test_slow_release_sets_the_pace():
    # 2 cars per step for 50 steps through a road that takes 10 per step
    release = np.arange(1, 51) / 50
    assert clearance_steps(road(10, 5), [100, 0], release=release) == 49 + 5


def test_two_towns_share_a_bridge():
    # towns 0 and 1 each feed node 2, whose bridge to the sink takes 6 per step
    net = Network(n=4, tail=[0, 1, 2], head=[2, 2, 3], cap=[50, 50, 6], tau=[1, 1, 2], sink=3)
    assert clearance_steps(net, [60, 60, 0, 0]) == 3 + 20 - 1


def random_network(rng, n=9, m=22):
    tail = rng.integers(0, n - 1, m)
    head = rng.integers(1, n, m)
    return Network(n=n, tail=tail, head=head, cap=rng.integers(1, 9, m),
                   tau=rng.integers(0, 6, m), sink=n - 1)


def ford_fulkerson_value(net, source, T):
    """Max flow over time by temporally repeated flows: max (T+1)|f| - sum tau f."""
    g = nx.DiGraph()
    for u, v, c, t in zip(net.tail, net.head, net.cap, net.tau):
        u, v = int(u), int(v)
        if g.has_edge(u, v):                 # split parallel arcs through a dummy node
            d = ("p", len(g))
            g.add_edge(u, d, capacity=int(c), weight=int(t))
            g.add_edge(d, v, capacity=10**6, weight=0)
        else:
            g.add_edge(u, v, capacity=int(c), weight=int(t))
    g.add_edge(net.sink, source, capacity=10**6, weight=-(T + 1))
    return -nx.cost_of_flow(g, nx.min_cost_flow(g))


@pytest.mark.parametrize("seed", range(12))
def test_matches_ford_fulkerson(seed):
    rng = np.random.default_rng(seed)
    net = random_network(rng)
    supply = np.zeros(net.n, dtype=int)
    supply[0] = 10**5                        # more than the network can move
    for T in (0, 3, 7, 15):
        assert arrived_by(net, supply, T) == ford_fulkerson_value(net, 0, T)


@pytest.mark.parametrize("seed", range(8))
def test_more_capacity_never_hurts(seed):
    rng = np.random.default_rng(100 + seed)
    net = random_network(rng)
    supply = rng.integers(0, 40, net.n)
    supply[net.sink] = 0
    g = nx.DiGraph(list(zip(net.tail.tolist(), net.head.tolist())))
    for v in range(net.n - 1):              # keep only sources that can reach the sink
        if v not in g or net.sink not in g or not nx.has_path(g, v, net.sink):
            supply[v] = 0
    base = clearance_steps(net, supply)
    wider = Network(n=net.n, tail=net.tail, head=net.head, cap=net.cap * 2, tau=net.tau, sink=net.sink)
    assert clearance_steps(wider, supply) <= base
    extra = Network(n=net.n, tail=np.append(net.tail, 0), head=np.append(net.head, net.sink),
                    cap=np.append(net.cap, 3), tau=np.append(net.tau, 2), sink=net.sink)
    assert clearance_steps(extra, supply) <= base


def test_bottleneck_names_the_narrow_road():
    net = Network(n=3, tail=[0, 1], head=[1, 2], cap=[20, 5], tau=[2, 3], sink=2)
    share = bottleneck(net, [50, 0, 0], 14)
    assert share[1] > 0.5 and share[0] < 0.1
