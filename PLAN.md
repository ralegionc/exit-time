# Exit Time: plan and pre-registered tests

Written 2026-10-15, before the statewide run and before every validation case
except Mill Valley (see V1).

## Question

How long would it take to drive everyone out of each wildfire-exposed
California town, given the real road network? And do the people-per-exit
ratios used in public rankings (AP 2019, by ZIP code; StreetLight Data, 30,000
US towns) rank towns the way a flow model does?

## Model

Quickest flow over time on the OpenStreetMap road graph (Ford and Fulkerson
time-expanded max flow, binary search on the horizon). Demand is occupied homes
in 2020 Census blocks times vehicles per household. A vehicle is safe once it
leaves the town polygon plus a 2 km buffer. Everyone leaves at once in the base
case, so the number is the road network's own limit: a lower bound on real
clearance time for that demand. Lane capacities by road class are in
`src/town.py`.

Towns: 2020 Census places in California with Wildfire Risk to Communities
(USFS, April 2026) risk to homes at or above the 90th national percentile and
500 to 50,000 residents (366 places).

## Known-answer checks

Solver (in `tests/`): closed-form single-road and bottleneck cases; exact match
to Ford-Fulkerson temporally repeated flows on random graphs; capacity
monotonicity; graph contraction leaves the answer unchanged.

Published studies. Most consultant studies add a departure curve (people take
time to leave), so a full match is not expected. The checks:

- **V1 Mill Valley west of US-101** (SUMO microsimulation, arXiv 2307.07108,
  17,058 vehicles at 1.5 per household, all leaving within minutes of each
  other). Their 90% times: 3.7 h without traffic signals, 4.8 h with them.
  Pass if our 90% time is within 30% of 3.7 h. *Disclosure: this case was run
  once (result 4.0 h) while debugging, before this tolerance was written.*
- **V2 Portola Valley** (Fehr & Peers 2022, about 2 vehicles per household,
  all routes open): 90% in 1 h 15 to 1 h 30, 100% in 3 h to 3 h 15.
- **V3 Waikoloa Village, Hawaii** (KLD 2026): last vehicle at 4 h 35 with
  Waikoloa Road and the Hulu Street emergency route.
- **V4 Laguna Beach** (city egress study, 4 h 20 average, second-hand figure).

Pass for V2 to V4: our everyone-at-once clearance with matched demand is not
longer than the published time (the lower-bound property), and not less than a
fifth of it (not absurdly optimistic). If our number exceeds a published one,
our lane capacities are too low for that town and we say so.

- **V5 Lahaina mechanism** (arXiv 2603.29055): with traffic forced north on
  Honoapiilani Highway, a third outbound lane helps and a fourth does not.
  Pass if reversing one lane cuts clearance by at least 10% and a second
  reversed lane adds less than a third of that gain.

Discretisation: halving the time step changes clearance by less than 5% on a
sample of 20 towns.

## Hypotheses

**H1 (ratios mislead).** People per exit lane, counted at the town line, is a
poor proxy for flow clearance time. Prediction: Spearman rho below 0.8 across
the 366 towns, and fewer than 60% of the 30 slowest towns by flow are among the
30 worst by ratio. Falsified if rho is at least 0.8 and the overlap is at least
60%.

**H2 (bottlenecks are not where ratios look).** In most towns the binding roads
are inside the town or downstream, not the exit roads a ratio counts.
Prediction: in more than half of towns, under half of the bottleneck capacity
sits on roads that cross the town line. Falsified otherwise.

**H3 (single points of failure).** Closing the worst one of a town's three
largest exit roads raises clearance by more than 50% in at least a quarter of
towns, and exit-road counts do not identify them: among towns with three or
more exit roads, at least 10% still see a 50% rise or strand residents.

**Descriptive.** How many at-risk towns need more than 2 h and more than 4 h
with all roads open, and with the worst single closure. How many have homes
with no second way out (stranded by one closure), the SB 99 criterion.

## Sensitivity

Vehicles per household 1.0 and 2.0; lane capacity times 0.75 and 1.25; buffer
1 km and 5 km; every housing unit occupied (peak season); departures spread
over 60 minutes. Rankings, not absolute hours, are the main result; we report
how stable the top 30 is across these.

## Changes after this plan was written

1. **Demand loading (before any statewide result was read).** The first town
   atlas showed Poway's 2.3 h clearance set by a 92 m customer-only driveway
   that had been handed a whole 620-home Census block. Homes now join public
   streets only (no service lanes or tracks) and each block's vehicles are
   shared among its nearest three street nodes. All validation cases and the
   statewide run were redone after this change; the earlier runs are kept in
   `results/raw/base_v1_pointload.jsonl` (partial) and
   `results/raw/base_buggy_closures.jsonl` (closures never applied, see
   DATA.md).
2. **Headline metric.** Time to clear 100% is set by the single worst-served
   block (Poway: one 589-home block on one residential street), so it is
   sensitive to how the Census draws blocks. Time to clear 90%, the figure
   evacuation time estimates usually lead with, is reported as the headline,
   and every hypothesis is tested on both. H1 to H3 above are unchanged.
3. **Where a closed exit is closed (after seeing first H3 numbers).** The
   first statewide closure run shut each exit road along its whole OSM way,
   so homes fronting that road anywhere in town counted as cut off (70% of
   towns showed some). That answers a different question from "this exit is
   blocked". Closures now block the road only where it crosses the town line,
   in both directions. This change was made after reading the whole-way H3
   numbers, which are kept in `results/raw/base.jsonl` (scenarios `close1` to
   `close3`) and reported alongside.
4. **Regional run (added after the statewide results, not pre-registered).**
   Towns were solved one at a time, so neighbours on the same escape road
   never competed for it. `src/clusters.py` groups towns whose regions (town
   plus 2 km) overlap and solves each group as one problem: the union of its
   towns as the polygon, their summed demand, and the solo runs' 1-minute
   step. Two groups the overlap rule misses were named before any cluster
   result was read: Paradise (outside the at-risk set) with the Magalia group
   on the Skyway, and the Rim of the World towns with Big Bear, joined across
   the 10 km gap by their convex hull. No prediction was written for this run;
   its numbers are descriptive and leave H1 to H3 as tested.
