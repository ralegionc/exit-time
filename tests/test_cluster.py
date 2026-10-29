"""Towns evacuated together: a shared exit road must slow both, separate roads must not."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flow import Network, arrived_by, group_arrivals  # noqa: E402
from town import Scenario, solve  # noqa: E402

# two 2 km square towns 500 m apart, so their 2 km buffers overlap
A, B = box(-1000, -1000, 1000, 1000), box(1500, -1000, 3500, 1000)
SC = Scenario(veh_per_hh=1.5)


def road(xs, cut=()):
    """Two-way one-lane residential street along y = 0 through nodes at `xs`.

    Links that start at a node index in `cut` are left out.
    """
    nodes = pd.DataFrame({"node": range(len(xs)), "x": np.array(xs, float), "y": 0.0})
    edges = pd.DataFrame([dict(u=i, v=i + 1, length_m=float(xs[i + 1] - xs[i]), highway="residential",
                               service=None, lanes_fwd=1, lanes_bwd=1, speed_kmh=np.nan, access=None,
                               osm_id=i + 1) for i in range(len(xs) - 1) if i not in cut])
    blocks = pd.DataFrame({"block": ["a", "b"], "x": [0.0, 2500.0], "y": [10.0, 10.0],
                           "pop": [800, 400], "housing": [400, 200], "occupied": [400, 200]})
    return nodes, edges, blocks


def together(nodes, edges, blocks):
    return solve("A+B", A.union(B), nodes, edges, blocks, SC, want_bottleneck=False,
                 members={"A": A, "B": B})


def test_shared_exit_road_slows_both_towns():
    # the street dead-ends inside B at x = 2900; the only way out is west, through A
    nodes, edges, blocks = road([-8000, -3500, -1500, -700, 0, 700, 1250, 2000, 2500, 2900])
    solo_a = solve("A", A, nodes, edges, blocks, SC, want_bottleneck=False)
    solo_b = solve("B", B, nodes, edges, blocks, SC, want_bottleneck=False)
    joint = together(nodes, edges, blocks)
    a, b = joint["members"]
    assert (a["vehicles"], b["vehicles"]) == pytest.approx((600, 300))
    assert joint["vehicles"] == pytest.approx(900)
    # alone, 540 or 270 vehicles through one 600 veh/h lane plus a few minutes of driving
    assert 54 <= solo_a["clearance90_min"] <= 62
    assert 27 <= solo_b["clearance90_min"] <= 35
    # together, 810 vehicles share that lane
    assert 81 <= joint["together90_min"] <= 92
    assert joint["together90_min"] > max(solo_a["clearance90_min"], solo_b["clearance90_min"])
    assert joint["clearance90_min"] > max(solo_a["clearance90_min"], solo_b["clearance90_min"])
    # whichever town gives way waits for the other's traffic too
    assert a["last90_min"] > solo_a["clearance90_min"] + 20
    assert b["last90_min"] > solo_b["clearance90_min"] + 40
    for m in (a, b):
        assert m["first90_min"] <= m["last90_min"] <= joint["together90_min"]


def test_separate_exit_roads_add_nothing():
    # cut the street between the towns: A leaves west, B leaves east
    nodes, edges, blocks = road([-8000, -3500, -1500, -700, 0, 2500, 2900, 4000, 6000, 9000], cut=(4,))
    solo_a = solve("A", A, nodes, edges, blocks, SC, want_bottleneck=False)
    solo_b = solve("B", B, nodes, edges, blocks, SC, want_bottleneck=False)
    joint = together(nodes, edges, blocks)
    a, b = joint["members"]
    assert a["first90_min"] == a["last90_min"] == solo_a["clearance90_min"]
    assert b["first90_min"] == b["last90_min"] == solo_b["clearance90_min"]
    assert joint["together90_min"] == max(solo_a["clearance90_min"], solo_b["clearance90_min"])


def test_group_caps():
    # group 0 waits at node 0, group 1 at node 1; node 1 -> sink takes 3 per step, so by
    # step 4 there are 12 departure slots, of which group 0 (one step behind) can use 9
    net = Network(n=3, tail=[0, 1], head=[1, 2], cap=[9, 3], tau=[1, 1], sink=2)
    sups = np.array([[12, 0, 0], [0, 6, 0]])
    assert arrived_by(net, sups.sum(axis=0), 4) == 12
    assert group_arrivals(net, sups, 4, cap=[12, 6]) == 12
    assert group_arrivals(net, sups, 4, cap=[1, 6]) == 7
    assert group_arrivals(net, sups, 4, cap=[12, 0]) == 9
    assert group_arrivals(net, sups, 4, cap=[12, 6], pool=[False, True], pool_cap=2) == 11
    assert group_arrivals(net, sups, 4, cap=[12, 6], pool=[True, True], pool_cap=4) == 4
