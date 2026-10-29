"""Graph contraction must not change the answer."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flow import Network, clearance_steps  # noqa: E402
from town import contract, reach_sink  # noqa: E402


def to_net(arcs, supply):
    ids = sorted(set(arcs["tail"]) | set(arcs["head"]) - {-1})
    pos = {v: i for i, v in enumerate(ids)}
    sink = len(ids)
    tail = [pos[t] for t in arcs["tail"]]
    head = [sink if h == -1 else pos[h] for h in arcs["head"]]
    s = np.zeros(sink + 1, dtype=int)
    for v, q in supply.items():
        s[pos[v]] += q
    return Network(n=sink + 1, tail=tail, head=head, cap=arcs.vph.astype(int),
                   tau=arcs.minutes.astype(int), sink=sink), s


def street_grid(rng, k=5):
    """A k x k two-way grid with random lanes, a few one-way links, exits on one edge."""
    rows = []
    node = lambda i, j: i * k + j          # noqa: E731
    for i in range(k):
        for j in range(k):
            for di, dj in ((0, 1), (1, 0)):
                a, b = (i, j), (i + di, j + dj)
                if b[0] >= k or b[1] >= k:
                    continue
                c, m = int(rng.integers(2, 9)), int(rng.integers(1, 4))
                rows.append((node(*a), node(*b), c, m))
                if rng.random() > 0.15:
                    rows.append((node(*b), node(*a), c, m))
    for i in range(k):
        if rng.random() > 0.4:
            rows.append((node(i, k - 1), -1, int(rng.integers(3, 12)), 1))
    rows.append((node(0, k - 1), -1, 5, 1))
    return pd.DataFrame(rows, columns=["tail", "head", "vph", "minutes"])


@pytest.mark.parametrize("seed", range(10))
def test_contraction_preserves_clearance(seed):
    rng = np.random.default_rng(seed)
    arcs = street_grid(rng)
    ok = reach_sink(arcs)
    arcs = arcs[arcs["tail"].isin(ok) & (arcs["head"].isin(ok) | (arcs["head"] == -1))].reset_index(drop=True)
    homes = rng.choice(sorted(ok), size=4, replace=False)
    supply = {int(v): int(rng.integers(5, 60)) for v in homes}
    small = contract(arcs, set(supply))
    assert len(small) < len(arcs)
    a = clearance_steps(*to_net(arcs, supply))
    b = clearance_steps(*to_net(small, supply))
    assert a == b


def test_contraction_keeps_a_one_lane_bridge():
    # 0 -> 1 -> 2 -> exit, with 1 -> 2 the narrow bridge; node 0 has the homes
    arcs = pd.DataFrame({"tail": [0, 1, 2, 1, 2], "head": [1, 2, -1, 0, 1],
                         "vph": [10, 2, 10, 10, 2], "minutes": [1, 3, 1, 1, 3]})
    small = contract(arcs, {0})
    assert len(small) == 1
    assert small.vph.iloc[0] == 2 and small.minutes.iloc[0] == 5
