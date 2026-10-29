"""End-to-end checks of town.solve on a synthetic town with known answers."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from town import Scenario, solve  # noqa: E402

TOWN = box(-1000, -1000, 1000, 1000)


def straight_town(exits=("west", "east"), homes=400):
    """One two-lane residential street along y = 0 through a 2 km square town.

    osm 1 runs west out of town, osm 2 is the middle, osm 3 runs east out of town.
    """
    xs = [-4000, -1500, -500, 0, 500, 1500, 4000]
    nodes = pd.DataFrame({"node": range(len(xs)), "x": np.array(xs, float), "y": 0.0})
    rows = []
    for i in range(len(xs) - 1):
        osm = 1 if xs[i + 1] <= -500 else 3 if xs[i] >= 500 else 2
        if osm == 1 and "west" not in exits or osm == 3 and "east" not in exits:
            continue
        rows.append(dict(u=i, v=i + 1, length_m=float(xs[i + 1] - xs[i]), highway="residential", service=None,
                         lanes_fwd=1, lanes_bwd=1, speed_kmh=np.nan, access=None, osm_id=osm))
    edges = pd.DataFrame(rows)
    blocks = pd.DataFrame({"block": ["b"], "x": [0.0], "y": [10.0], "pop": [homes * 2],
                           "housing": [homes], "occupied": [homes]})
    return nodes, edges, blocks


def test_two_exits_split_the_load():
    nodes, edges, blocks = straight_town()
    r = solve("t", TOWN, nodes, edges, blocks, Scenario(veh_per_hh=1.5))
    assert r["vehicles"] == pytest.approx(600)
    assert r["exit_roads"] == 2 and r["exit_lanes"] == 2
    # 600 vehicles over two 600 veh/h lanes is 30 min, plus a few minutes of driving
    assert 30 <= r["clearance_min"] <= 40
    assert r["cut_vph"] == pytest.approx(1200)


def test_blocking_one_exit_doubles_the_wait_and_strands_nobody():
    nodes, edges, blocks = straight_town()
    base = solve("t", TOWN, nodes, edges, blocks, Scenario(veh_per_hh=1.5), want_bottleneck=False)
    shut = solve("t", TOWN, nodes, edges, blocks, Scenario(veh_per_hh=1.5, closed_osm=(3,)), want_bottleneck=False)
    assert shut["stranded_vehicles"] == 0
    assert 60 <= shut["clearance_min"] <= 72
    assert shut["clearance_min"] > 1.7 * base["clearance_min"]


def test_single_exit_town_is_cut_off():
    nodes, edges, blocks = straight_town(exits=("west",))
    r = solve("t", TOWN, nodes, edges, blocks, Scenario(veh_per_hh=1.5, closed_osm=(1,)), want_bottleneck=False)
    assert r.get("error") == "every home cut off"
    assert r["stranded_vehicles"] == pytest.approx(600)


def test_bottleneck_is_on_the_exit_roads():
    nodes, edges, blocks = straight_town()
    r = solve("t", TOWN, nodes, edges, blocks, Scenario(veh_per_hh=1.5))
    # the two 600 veh/h lanes leaving town are the min cut
    assert r["bottleneck_exit_share"] == pytest.approx(1)
