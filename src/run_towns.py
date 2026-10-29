"""Solve every at-risk California town: base, worst single exit closure, sensitivity.

Results stream to results/raw/<run>.jsonl so an interrupted run resumes where it
stopped. Usage:
  python src/run_towns.py base         # base + N-1 for all towns (closures here closed whole ways)
  python src/run_towns.py n1           # single-exit closures, blocked at the town line
  python src/run_towns.py sensitivity  # the PLAN.md sensitivity scenarios
"""
import json
import multiprocessing as mp
import sys
import time
import traceback
from dataclasses import replace

import numpy as np

from common import RESULTS, blocks, network, places
from town import Scenario, solve

RISK_MIN, POP_MIN, POP_MAX = 0.90, 500, 50_000
BASE = {}                                     # base rows by geoid, read by the n1 run

SENSITIVITY = {
    "veh1.0": Scenario(veh_per_hh=1.0), "veh2.0": Scenario(veh_per_hh=2.0),
    "cap0.75": Scenario(cap_scale=0.75), "cap1.25": Scenario(cap_scale=1.25),
    "buffer1km": Scenario(buffer_m=1000), "buffer5km": Scenario(buffer_m=5000),
    "all_housing": Scenario(homes="all"), "depart60": Scenario(depart_min=60),
}


def towns():
    p = places()
    sel = p[(p.RISK_NATIONAL_RANK >= RISK_MIN) & (p["pop"] >= POP_MIN) & (p["pop"] <= POP_MAX)]
    return sel.sort_values("pop", ascending=False)       # slow ones first


def clean(d):
    return {k: (v.item() if isinstance(v, np.generic) else v) for k, v in d.items()}


def work(args):
    run, geoid, name, wkb = args
    import shapely
    poly = shapely.from_wkb(wkb)
    nodes, edges = network()
    b = blocks()
    out, t0 = [], time.time()
    try:
        if run == "base":
            base = solve(name, poly, nodes, edges, b, Scenario())
            base.update(scenario="base", geoid=geoid, seconds=time.time() - t0)
            out.append(base)
            for rank, (osm, vph) in enumerate(base.get("top_exits", [])):
                t1 = time.time()
                r = solve(name, poly, nodes, edges, b, Scenario(closed_osm=(osm,)), want_bottleneck=False)
                r.update(scenario=f"close{rank + 1}", geoid=geoid, closed=osm, closed_vph=vph,
                         seconds=time.time() - t1)
                out.append(r)
        elif run == "n1":
            base = BASE[geoid]
            for rank, (osm, vph) in enumerate(base.get("top_exits", [])):
                t1 = time.time()
                r = solve(name, poly, nodes, edges, b, Scenario(closed_osm=(osm,)), want_bottleneck=False)
                r.update(scenario=f"close{rank + 1}", geoid=geoid, closed=osm, closed_vph=vph,
                         seconds=time.time() - t1)
                out.append(r)
        else:
            for label, sc in SENSITIVITY.items():
                t1 = time.time()
                r = solve(name, poly, nodes, edges, b, sc, want_bottleneck=False)
                r.update(scenario=label, geoid=geoid, seconds=time.time() - t1)
                out.append(r)
    except Exception as e:                    # keep going; record the failure
        out.append({"name": name, "geoid": geoid, "scenario": run, "error": repr(e),
                    "trace": traceback.format_exc()[-800:]})
    return [clean(r) for r in out]


def load_base():
    rows = [json.loads(l) for l in (RESULTS / "raw" / "base.jsonl").read_text(encoding="utf-8").splitlines()]
    return {r["geoid"]: r for r in rows if r["scenario"] == "base"}


def init(run):
    if run == "n1":
        BASE.update(load_base())


def main(run):
    raw = RESULTS / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    path = raw / f"{run}.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(l)["geoid"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()}
    sel = towns()
    jobs = [(run, g, n, geom.wkb) for g, n, geom in zip(sel.GEOID, sel.NAME, sel.geometry) if g not in done]
    print(f"{run}: {len(sel)} towns, {len(jobs)} to do", flush=True)
    t0 = time.time()
    with mp.Pool(6, initializer=init, initargs=(run,)) as pool, open(path, "a", encoding="utf-8") as f:
        for i, rows in enumerate(pool.imap_unordered(work, jobs), 1):
            for r in rows:
                f.write(json.dumps(r) + "\n")
            f.flush()
            r0 = rows[0]
            print(f"[{i}/{len(jobs)} {time.time() - t0:.0f}s] {r0['name']}: "
                  f"{r0.get('clearance_min', r0.get('error'))}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "base")
