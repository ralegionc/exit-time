# Exit Time

How long would it take to drive everyone out of each wildfire-exposed town in
California, given the roads it actually has? And do the people-per-exit
ratios behind public "fewest ways out" rankings put the right towns at the
top?

This project solves an evacuation flow problem on the OpenStreetMap road
network for 365 California towns (2.47 million people), finds the roads that
set each town's clearance time, and tests what happens when one exit road is
blocked.

![Hours until 90% of households are out, 365 California towns](figures/hero_map.png)

## What it finds

**Most at-risk towns clear quickly on paper, a few do not.** With everyone
leaving at once and every road open, the median town gets 90% of its vehicles
out in 23 minutes. 42 towns need more than an hour and 6 need more than two.
The slowest is Los Osos (14,465 people, 2.8 h), then South Lake Tahoe (2.6 h),
Palm Springs (2.2 h), Lake of the Pines (2.2 h) and Hercules (2.1 h). These are
lower bounds: real evacuations add slow departures, signals, crashes and smoke.

**One blocked exit changes the picture.** When the worst of a town's three
largest exit roads is blocked where it crosses the town line, 64 towns need
more than an hour and 3 need more than four (Lake California 4.5 h, Los Osos
4.3 h, Coto de Caza 4.1 h). In Bethel Island and Diablo Grande a single
closure cuts off every home. In Soda Bay, Los Ranchos, Delleker and Cold
Springs it cuts off 70% to 98% of vehicles. 32 towns lose more than 5%.

**Exit ratios are a weak guide (H1, supported).** People per exit lane at the
town line, the measure used by the AP's 2019 California analysis and, in a
related form, by StreetLight Data's national list, ranks towns with a Spearman
correlation of 0.70 against flow clearance time. Only 14 or 15 of the 30
slowest towns (depending on which roads count as exits) are in the ratio's
worst 30. Town size alone does slightly better
(0.75). Fillmore is 8th worst by the ratio and 81st by flow; Bell Canyon is
3rd and about 50th. Going the other way, Lake of the Pines is 4th slowest by
flow and 103rd by ratio, and Palm Springs is 3rd and 65th.

![Exit ratio against flow clearance time](figures/ratio_vs_flow.png)

**The jam forms away from the exits (H2, supported).** In 82% of the 349
towns that have a binding bottleneck, most of its capacity sits on roads
inside town or past the town line, not on the exit roads a ratio counts. On
average 68% of the binding capacity is inside town, 21% on the town line and
12% downstream. The other 16 towns are small and limited only by driving
time.

![Where the binding roads sit, town by town](figures/bottleneck_location.png)

**Single closures slow fewer towns than predicted (H3, not supported).** I
predicted that losing the worst exit would raise clearance by more than half
in at least a quarter of towns. It does so in 16%. The second half of the
prediction held: among towns with three or more exit roads, 46% still either
slow by more than half or lose some homes' only way out, so counting exits
does not find these towns.

![The 25 slowest towns with one exit blocked](figures/single_closure.png)

Street-level view of six towns, with the roads on the minimum cut glowing:

![Six towns and the roads that set their clearance time](figures/town_atlas.png)

An interactive map with every town's numbers is in `docs/index.html`.

## Known answers

The solver is tested against closed-form cases and is exactly equal to
Ford and Fulkerson's temporally repeated flows on random graphs (`tests/`, 49
tests). The full model was checked against published evacuation studies
before the statewide run, with tolerances written in `PLAN.md` first:

| Case | Published | This model | Check |
|---|---|---|---|
| Mill Valley west of US-101, 17,058 vehicles ([SUMO study](https://arxiv.org/html/2307.07108)) | 90% out in 3.7 h (no signals) to 4.8 h (signals) | 4.0 h | within 30% of 3.7 h: pass (+8%) |
| Portola Valley, about 1.9 vehicles per home (Fehr & Peers 2022) | 90% out in 1 h 15 to 1 h 30 | 45 min | not longer, not under a fifth: pass |
| Waikoloa Village, Hawaii (KLD 2026) | last vehicle at 4 h 35, with surveyed departure delays | 2 h 9 | pass |
| Laguna Beach (city egress study, second-hand figure) | 4 h 20 | 2 h 32 | pass |

![Published studies against this model](figures/validation.png)

Mill Valley is the only study where everyone leaves within minutes of each
other, and it is the only one we should match; the others add hours of
departure behaviour, so this model should come in under them, and it does.
The Mill Valley case was run once while debugging, before its tolerance was
written down; `PLAN.md` says so. The planned Lahaina lane-reversal check (V5)
was not run.

Halving the time step changes clearance by at most 4.5% for towns that take
30 minutes or more. For faster towns it moves by up to 2.5 minutes (15% on a
17-minute town), and the finer step is longer in 17 of 20 towns, so the
shortest times here are slightly understated.

## How it works

1. **Roads.** OpenStreetMap ways are split at shared nodes into a directed
   graph (5.0 million nodes, 6.4 million segments for California). Lanes per
   direction come from `lanes` tags, with one lane per direction where untagged.
   Capacity per lane is set by road class, from 1,900 vehicles per hour on
   freeways to 1,200 on primary roads (the value California evacuation studies
   use) and 600 on residential streets. Driveways, parking aisles and dirt
   tracks are left out.
2. **Homes.** Occupied housing units per 2020 Census block, from the PL 94-171
   file, times 1.5 vehicles. Each block's vehicles are shared among its three
   nearest public-street nodes.
3. **Towns.** 2020 Census places in the top 10% nationally for wildfire risk to
   homes ([Wildfire Risk to Communities](https://wildfirerisk.org), USFS, April
   2026) with 500 to 50,000 people. Avalon, on Catalina Island, is excluded
   because its roads never reach the mainland.
4. **Flow.** A vehicle is safe once it leaves the town plus a 2 km buffer. The
   earliest time T by which 90% (or 100%) of vehicles can be safe comes from a
   max flow on the time-expanded network (one copy of the graph per minute,
   holdover arcs for queues), found by binary search on T. With one sink, one
   flow is optimal at every T at once (Gale 1959), so the 90% and 100% times
   describe the same plan. Push-relabel max flow is from OR-tools.
5. **Bottlenecks.** The minimum cut one step before clearance names the roads
   that set the time. Each is classed as on the town line, inside town or
   downstream.
6. **One exit blocked.** The three largest public exit roads are each blocked
   in turn where they cross the town line, both directions. Homes keep the
   street they joined, so a block that removes their only path counts as cut
   off rather than rerouted.

## Sensitivity

Each scenario reruns all 365 towns. "Spearman with base" compares each
town's 90% time to the base run.

| Scenario | Median 90% time | Towns over 1 h | Spearman with base | Same 30 slowest | Ratio vs flow (H1) |
|---|---|---|---|---|---|
| Base (1.5 vehicles per home) | 23 min | 42 | 1.00 | 30 of 30 | 0.70 |
| 1.0 vehicle per home | 17 min | 13 | 0.99 | 30 | 0.69 |
| 2.0 vehicles per home | 31 min | 73 | 0.99 | 30 | 0.71 |
| Lane capacity x 0.75 | 31 min | 73 | 0.99 | 29 | 0.71 |
| Lane capacity x 1.25 | 20 min | 23 | 0.99 | 30 | 0.70 |
| Buffer 1 km | 22 min | 35 | 0.99 | 28 | 0.71 |
| Buffer 5 km | 27 min | 47 | 0.98 | 27 | 0.70 |
| Every housing unit occupied (peak season) | 27 min | 62 | 0.95 | 23 | 0.66 |
| Departures spread over 60 min | 57 min | 65 | 0.41 | 30 | 0.18 |

The ranking of slow towns barely moves; the absolute hours do, mostly with the
vehicles and capacity assumptions. Spreading departures over an hour makes
every fast town take about an hour, which flattens the bottom of the ranking
(Spearman 0.41) while leaving the slowest 30 unchanged.

## Neighbouring towns together

Every number above solves one town at a time, so neighbours on the same
escape road never compete for it. The regional run (`src/clusters.py`) joins
towns whose regions (town plus 2 km) overlap: 64 clusters holding 261 of the
365 towns, from 24 pairs up to 12 towns around Sonora. Each cluster is one
flow problem: the union of its towns, their summed homes, one safe line
around all of them. Who uses a shared road first is not something the model
decides, so each town gets two times and the cluster one:

- **Goes first:** the town alone on the cluster's roads. It differs from the
  solo time only because the safe line now lies past the neighbours.
- **Gives way:** the neighbours, leaving at the same moment, lose nothing to
  the town, which takes what road is left. This is its worst case.
- **Together:** every town 90% out at once, none favoured.

A town that shares no road has equal first and gives-way times, and a cluster
whose towns share nothing is done when its slowest town is
(`tests/test_cluster.py` checks both on synthetic towns).

**For most clusters shared roads add little.** Together, the median cluster
needs 1 minute more than its slowest town alone, and 40 of 64 are within 2
minutes. Four clusters, 146,000 people, need more than half an hour longer:

| Cluster | Slowest town alone | Together | Added |
|---|---|---|---|
| Lake Arrowhead, Crestline, Running Springs | 86 min | 144 min | +58 min |
| Big Bear City, Big Bear Lake | 61 min | 97 min | +36 min |
| Danville, Moraga, Alamo, Blackhawk and 4 more | 84 min | 119 min | +35 min |
| Kings Beach, Tahoe Vista, Carnelian Bay | 45 min | 79 min | +34 min |

**Who goes first matters more than the total.** Going first moves a town's
time by a median of 1 minute. Giving way adds a median of 8 minutes, more
than half an hour in 40 towns and more than an hour in 8. Cayucos goes from
19 to 62 minutes if Los Osos and Morro Bay go first; Blackhawk from 81 to 119.
Of the 261 towns, 56 need more than an hour when they give way, against 31
alone.

**Paradise and Big Bear.** The overlap rule misses both:
Paradise is not in the at-risk set (risk to homes fell to the 80th percentile
after the Camp Fire), and Big Bear's region stops 10 km short of Running
Springs. Run as named clusters, Paradise with the Magalia group on the Skyway
adds 1 minute to the cluster (93 min, set by Magalia), but Paradise goes from
27 to 48 minutes if its neighbours go first. Joining the Rim of the
World towns and Big Bear as one region (their convex hull) gives 3.4 h
together against 86 min for Crestline alone; even going first, Big Bear City
needs 1.9 h, because its traffic now has to clear the whole ridge.

Solo times in this section are rerun with the current code. `results/towns.csv`
comes from the first statewide run, and the road network has changed slightly
since (the closure and sensitivity runs already use the later version):
rerunning each cluster town alone moves 121 of 261 by -2 to +12 minutes, most
by 1 or 2 (Lake Arrowhead 72 to 84). `results/clusters.csv` keeps both.

## What this is not

- **A lower bound, not a forecast.** Routing is system-optimal, queues are
  unlimited, signals and crashes are absent, and everyone leaves at once.
  Published studies with behaviour models come out longer.
- **Towns one at a time, mostly.** The headline numbers load each town
  alone. The regional run loads overlapping neighbours together, but traffic
  from towns farther away is not added, and traffic past each region's buffer
  is assumed to keep moving.
- **Census residents only.** Visitors and seasonal residents are not counted;
  the peak-season scenario fills every housing unit, which matters for places
  like South Lake Tahoe and Big Bear. Paradise is counted after the 2018 Camp
  Fire (4,764 people).
- **OpenStreetMap as is.** Missing or wrong lane tags, unmapped emergency
  roads and gates change answers town by town. The town atlas shows the
  binding roads so they can be checked.
- **Census place boundaries.** A "town" and its "exits" follow statistical
  boundaries, which can be ragged; public-road exit counts are reported
  alongside counts of every road crossing the line.
- **Not a safety rating.** For any real town, use its evacuation plan and
  local officials' instructions.

## Prior work

- AP (2019), [California towns at risk from fires often have few ways
  out](https://news3lv.com/news/nation-world/how-we-analyzed-californias-wildfire-evacuation-routes):
  people per evacuation route by ZIP code, benchmarked against Paradise.
- StreetLight Data, [limited evacuation routes](https://www.streetlightdata.com/limited-evacuation-routes-map/):
  30,000 US towns under 40,000 people scored by exits and the load on the
  busiest exit; 675 flagged.
- Cova and Church's (1997) critical-cluster model, and UCSB's [Santa Barbara evacuation work](https://wri.ucsb.edu/research/evacuation-impacts-santa-barbara):
  neighbourhoods with high population per exit lane.
- Town studies under California AB 747 and SB 99 (Fehr & Peers, KLD), and
  academic simulations such as [Mill Valley](https://arxiv.org/html/2307.07108)
  and [Lahaina](https://arxiv.org/html/2603.29055v2).

What is new here: open, statewide clearance times from a flow model, the
roads that set them, a single-closure test, and a direct test of the ratio
rankings against flow.

## Reproduce

See `DATA.md` for sources and the full rebuild order. In short:

```bash
python -m venv --system-site-packages .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python src/roads.py california
.venv/Scripts/python src/demand.py ca
.venv/Scripts/python src/run_towns.py base
.venv/Scripts/python src/run_towns.py n1
.venv/Scripts/python src/run_towns.py sensitivity
.venv/Scripts/python src/validate.py cases
.venv/Scripts/python src/geometry.py
.venv/Scripts/python src/analyze.py
.venv/Scripts/python src/figures.py
.venv/Scripts/python src/clusters.py run
.venv/Scripts/python src/clusters.py solo
.venv/Scripts/python src/clusters.py table
.venv/Scripts/python -m pytest tests
```

The statewide base run takes about 16 minutes on 6 cores; sensitivity about
45. Results: `results/towns.csv` (one row per town), `results/summary.json`
(every hypothesis test), `results/validation.csv`, `results/convergence.csv`,
`results/sensitivity_summary.csv`, `results/clusters.csv` (one row per town
in each cluster), and raw per-scenario rows in `results/raw/`.

`PLAN.md` holds the pre-registered hypotheses and the three changes made
after it was written: how homes join the network, the switch to a 90%
headline, and where a blocked exit is blocked. It also records the regional
run, which was added after the statewide results and tests no prediction.

## Layout

```
src/flow.py        time-expanded quickest flow, min cut, static capacity
src/town.py        one town: region, demand, contraction, solve, closures
src/roads.py       OpenStreetMap to road graph
src/demand.py      Census blocks, occupied homes, places with wildfire risk
src/run_towns.py   statewide runs (base, n1, sensitivity), resumable
src/clusters.py    neighbouring towns evacuated together, resumable
src/validate.py    published-study checks and time-step convergence
src/analyze.py     hypothesis tests and tables
src/figures.py     figures and the interactive map
tests/             solver, contraction, end-to-end town and cluster tests
```

Road data © OpenStreetMap contributors (ODbL). Census and USFS data are public
domain.
