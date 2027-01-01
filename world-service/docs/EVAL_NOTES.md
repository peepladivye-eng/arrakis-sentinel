# Evaluation notes - world service

What was changed from PLAN.md and why, the targets we missed, and what the numbers do and do not support.
The numbers themselves are in `docs/EVAL.md` (generated). Nothing here overrides it.

## Targets missed (reported, never edited)

| Target | Actual | Ceiling | Why the gap remains |
|---|---|---|---|
| Hotspot recall (top 5% cells) >= 0.50 | 0.388 | 0.435 | Even an oracle that knows today's TRUE event probability only reaches 0.435 (`scripts/oracle_ceiling.py`, test seeds 71-80). Worm events are Bernoulli draws on a fairly flat high-risk area, so 0.50 is above what this world allows. We did not reshape the world to hit the target. |

ROC-AUC (0.868, ceiling 0.889), PR-AUC (12.3x base), calibration (0.118), Brier (below climatology), water MAE and
CQR coverage, and the storm nowcast (better than persistence at every horizon) all meet their targets.

## Claims the numbers do NOT support (keep them off the slides)

- **"The plan stays safe when predictions are off."** With the true worm rate at 1.5x the model's, blending the
  90% upper bound (rho 0.5) did not reduce losses (+0.30, interval includes zero) and cost 24 t of spice
  (test seeds 71-80). On validation seeds at the calibrated rate, rho 0.5 does lower losses (1.9 -> 1.0 per week)
  versus rho 0, so it stays the default, but the robustness claim is dropped.
- **"The trust layer reduces losses."** Sentinel full vs Sentinel without trust on the world KPIs: -0.25 losses,
  +20k solari, neither interval excludes zero (seeds 71-90). At 0.5x worm rate, no-trust even lost fewer.
  The world-side value of trust shows in the scripted demo (a spoof hiding a surge) and in spoof catches
  (2.2 of 3 per week, caught at onset); its measured value is mainly on the integrity side (fraud loss).
- **"Harvesters saved = 11 per week."** That KPI counts completed airlifts, not harvesters that would otherwise
  have died. The causal effect of rescue is the paired difference: -0.50 losses per week [-1.00, -0.05].

## Supported claims (quote these, with "in simulation")

- Sentinel full vs reactive baseline, 20 test seeds: +117 t spice [+89, +143], -2.45 harvesters lost [-3.00, -1.95],
  -1.1 shortage outpost-hours [-1.8, -0.5], +290k solari net profit [+225k, +353k]. All significant.
- At 2x worm rate the gap widens: 6.3 -> 2.4 losses, 481 -> 679 t, net 90k -> 572k.
- Thumpers: -1.0 losses per week [-1.4, -0.6], +73k solari. Rescue: -0.5 losses per week [-1.0, -0.05].
- Risk model ROC-AUC 0.868 vs 0.793 for a seismic-threshold heuristic and 0.889 for a perfect-knowledge oracle.

## Method changes from PLAN.md (each found by measuring, on training or validation seeds only)

World and data
1. **Latent clipping.** Each standardised latent in the hidden worm process is clipped to +-2 (seismic to 4). Without
   it the exp() made events so concentrated around harvesters that only ~4 events per week occurred at the calibrated
   loss level: too few to learn from. With clipping there are ~35 events per week at the same 3-5 losses.
2. **Training worlds run 2 sim weeks** (1344 ticks) and the collection policy respawns lost harvesters, so traffic
   patterns keep varying. Sensor spoofs are removed from training schedules (labels describe honest telemetry).
3. **One harvester per field** (a bug fix for every policy): fields targeted by a crawler en route now count as taken.
   Before, four crawlers could stack on one field, push the seismic signal outside the training range and inflate losses.
4. **Running out of fuel strands a harvester** until a fuel run arrives (600 solari). Before, a crawler at 0 fuel kept
   driving for free, which flattered the baseline's "refuel below 25%" rule.

Threat Oracle
5. **seis_mean3 uses simple kriging** of each sensor's natural component (reading minus the vibration predicted from
   known harvester positions) plus that predicted vibration. Plain IDW of 24 sensors missed the crawlers' own vibration
   and had 32% higher field error. Still 14 features.
6. **Calibration:** isotonic regression, capped at the pooled rate of the top validation block holding >= 100 events
   (the raw isotonic tail jumped to p = 1.0 on a handful of samples and made Brier worse than climatology).
7. **Upper bound:** bin-based Clopper-Pearson as planned, widened by a world-level predictive term (bootstrap over
   validation worlds and a t-based prediction interval for one new world). Sampling noise alone gave a bound that
   test worlds exceeded in 5 of 10 bins; now 1 of 10.
8. **gamma is fitted** (loss probability per risk-tick of exposure, on validation worlds: 0.0061) instead of assumed.

Planner
9. **Risk counted once.** The draft discounted Q_f by (1 - mean risk), priced the beta * R term of the path cost as
   fuel, and charged the expected loss: about 2.5x the same risk. Now Q_f = spice density, fuel is priced on the
   physical route, and risk enters once as p_loss (losing the machine and its cargo).
10. **Opportunity cost of time** (c_time = 120 solari per harvester-tick) ranks fields; it does not idle a crawler
    whose sortie pays for itself. Without it the planner sent crawlers 30-40 km across the map.
11. **Fuel feasibility:** sorties the tank cannot cover are ruled out; a crawler with no feasible sortie refuels.
12. **Sticky sorties:** only idle crawlers are reassigned; a crawler en route is first rerouted to the same field and
    released only if its route or field is now above the risk threshold (reassignment churn halved extraction time).
13. **Early exit and adaptive dwell by expected value** (optimising policies only): a crawler leaves a field when one
    more tick's expected loss (M gamma R) exceeds its yield, and keeps extracting past W while the opposite holds and
    the hold is not full. Route replans still use the plan's 0.45 threshold.
14. **Rescue:** the plan's alert (2-hour probability >= 0.30) is unreachable here (calibrated probabilities peak near
    0.03-0.12), so alerts use the risk index (>= 0.8). A carryall is sent only to a moving crawler that cannot leave the
    zone before the deadline on its own and whose avoided exposure is worth more than the flight (800 solari); it drops
    the crawler past the zone on its own route. The first versions (airlift every alert to a refinery) cost spice and
    did not reduce losses.
15. **Pareto sweep every 24 ticks** (25 solves in < 300 ms), keeping the engine above 40 ticks/s.

Sensors and trust
16. **Consistency check:** sigma per sensor includes the neighbour-interpolation error (estimated before the run), not
    only sensor noise; readings above expectation count half (a false alarm is cheaper than a hidden worm); a spoof flag
    latches while the sensor keeps reading > 1 sigma below expectation. Under the full policy a flagged sensor is excluded
    at once, and an excluded or buried sensor is replaced by its last trusted reading, fading to the neighbours' estimate
    (24-tick time constant). Without that, quarantining the one pylon next to a surge left the risk map calm.
17. **Counterparty trust** (refineries, depots, vendors) belongs to the integrity service. The world service keeps it
    at T0 unless `POST /api/trust/counterparty` is fed; the evaluation runs without that feed.

Water
18. The forecast target is the **natural trajectory** (windtrap supply minus demand and evaporation, no new shipments);
    water already in transit is added deterministically. That is exactly what the allocation LP needs.

## Demo scenario
Found by `scripts/tune_demo.py` (surge amplitude and placement only). On seed 2027: baseline loses two crawlers near
the surge (its black box shows risk crossed 0.45 six hours earlier, route unchanged); no-trust loses one after the
spoof; full catches the spoof at tick 200 and loses none. One scripted seed is an illustration; the 20-seed ablation
is the evidence.

## Not done here
- NASA POWER climate file: the build machine had no access. Run `make fetch-power` once and commit the CSV.
- Language console, kriging scouts, what-if forks, pricing and insurance (Could items, not in the world service scope).
