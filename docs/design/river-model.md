# River transport model

Evidence tier: **Modelled**. It serves question 3 in [purpose-and-audiences.md](purpose-and-audiences.md): "Which water body does it reach, and is that a bathing or shellfish water?" Its river-mouth output feeds the [coastal plume model](plume-model.md).

Code: `src/csodata/analytics/river_transport.py` and `river_mouths.py`, with flow data from `fetch_ea_flow_history` in `src/csodata/ingest/environment.py`.

## Method

Each spill that a monitor reports is routed down the OS Open Rivers network from the point where its outfall snaps to a river, link by link, to the river mouth.

**Flow.** Every link gets an ungauged discharge estimate from the length of river upstream of it. EA flow gauges within 600 m of a link midpoint scale those estimates. For each gauge and each hour, the model divides the gauge reading by the estimate for its link and clips the result to 0.2–8. A basin's factor for an hour is the median over its gauges. Links in a basin with no gauge keep the estimate, which is constant.

**Speed.** Speed comes from discharge and the type of water:

| Type of water | Speed (m/s) |
| --- | --- |
| Free-flowing river | 0.35 × Q^0.34, clipped to 0.15–1.6 (Leopold and Maddock) |
| Tidal river | 0.12 × Q^0.25, clipped to 0.08–0.35 (net seaward flushing only) |
| Canal | 0.08 × Q^0.20, clipped to 0.05–0.25 |
| Lake or reservoir | 0.06 × Q^0.20, clipped to 0.04–0.18 |

**Timing.** A spill is split into release parcels of 30 minutes, counted from its start, with a shorter one at the end. An ongoing spill therefore keeps the parcels it had, and past hours do not shift when the next build adds an hour. Each parcel crosses each link in the time that link takes at the flow when the parcel enters it. Water spilled after a river rises therefore reaches the sea sooner than water spilled before the rise. Where every link so far has constant flow, all parcels share one lag and the model uses the exact block pulse instead, which gives the same answer faster.

**Spread, decay and dilution.** Arrivals are spread by a Gaussian whose width grows with the square root of travel time. The E. coli tracer decays with a T90 of 24 h over each parcel's own travel time. Dilution is the ratio of source to downstream discharge, each taken as its median over the statistics window and the 96 h before it.

**Hours.** `run_river_transport` works with three spans:

| Span | Length | Used for |
| --- | --- | --- |
| Timeline (`hours`) | 8 days | Load on each reach, by hour |
| Statistics (`stats_hours`) | Last 72 h of the timeline | Contributors, totals, rankings and peaks |
| Lead (`lead_hours`) | 72 h before the timeline | River-mouth load only, for the coastal model to start from |

Water released more than 96 h before the lead starts is not routed. `timeline_hours` keeps the timeline from starting before the first poll.

**Parallel runs.** Rivers that never meet do not affect each other. Events are grouped by the end of their network and each group is routed in its own process. The result is the same for any number of processes.

## River mouths

The supplied river network draws some rivers on past their mouths. The Exe line ended 2 km seaward of the Exmouth narrows, past outfall SBB00736, so the whole river load was released in open sea. `river_mouths.py` finds a mouth on each branch by walking upstream from the supplied end over the 100 m shoreline mask:

| Rule | Mouth | Mouths |
| --- | --- | --- |
| `entrance` | The narrowest point within 1.2 km of the first narrow water, if the water widens again behind it: the Exmouth narrows, or the entrance to Portsmouth, Langstone or Poole Harbour | 58 |
| `narrows` | The first water that a circle of 1 km radius cannot enter: behind a spit, in a harbour, or between banks | 179 |
| `shoreline` | The point where the line crosses the shore from open water | 186 |
| `official` | The seaward limit of the official transitional water body. Used where a line runs more than 4 km through open water, which means a wide outer estuary | 8 |

A crossing counts only if the river stays landward for 75% of the next kilometre, so a single sandbank cell is not taken for the shore. Moves under 100 m are ignored. Of 431 mouths, 378 are on main stems and 53 are on streams that joined seaward of the main mouth. 76 rivers move by more than 1 km.

**Line and release point.** The river line ends at the entrance, so it is never drawn past a harbour mouth. Narrow water starts up to about 1 km further out, and the coastal model still releases the load there, on the seaward side. Releasing it in the entrance itself could place it inside the harbour.

Official boundaries alone would not have fixed the Exe. Its water body includes the approach channel and reaches to 0.2 km from the supplied end.

Every move over 300 m on a river with at least 40 km of channel upstream was checked by eye on 22 Dec 2026 (83 rivers). Two keep their supplied ends through `MOUTH_OVERRIDES`: Chichester Channel, which already ended at the harbour entrance, and the Clyde, which has no narrows to choose. All 58 entrances were checked by eye the same day.

`sync-rivers` trims the network to the mouths before outfalls are snapped, so routing, distances, the map path and the basin markers all agree. The mouths ship in `src/csodata/export/assets/river_mouths_gb.json`. Rebuild them after a new river network or shoreline mask, with the official polygons saved as WGS84 GeoJSON:

```bash
uv run csodata build-river-mouths --official ea_transitional.geojson --official nrw_transitional.geojson
uv run csodata sync-rivers
```

Sources for the polygons: Environment Agency "WFD Transitional and Coastal Water Bodies Cycle 3" and Natural Resources Wales "WFD Transitional Waterbodies Cycle 3", both OGL v3.0. There is no equivalent for Scotland yet, so long lines there keep their supplied ends.

## Flow data

`model-transport` fetches the EA Flood Monitoring readings for every flow measure, one UTC day at a time in pages of 10,000 rows, and averages them to an hourly mean per station, stamped at the middle of the hour. A station with several flow measures keeps the one with the most hours. Each day is cached as `data/cache/ea_flow/flow_hourly_YYYY-MM-DD.json.gz`:

- A day fetched at least 6 h after it ended is final and is never fetched again.
- A more recent day is fetched again once its cache is an hour old.
- A day that fails to download falls back to its previous cache, or to no history.

The readings API sometimes returns a page a few rows short of the limit in the middle of a day, so only an empty page ends the paging.

The scheduled build restores and saves this folder with the Actions cache, keyed by UTC hour, in the same way as the AMM15 currents. With `--offline-env` the model uses no gauges and every flow is the constant estimate.

`gauges_matched` in `transport_timeline.json` counts gauge stations snapped to a link. `gauges_with_history` counts those whose readings span at least 6 h of the run, so their flow varies hour by hour.

## Measured

On the 21 Dec 2026 lakehouse (4,809 spill events, run ending 19 Dec 2026 13:00 GMT):

- A cold fetch of 8 days of history took 21 s and wrote about 240 KB. An earlier attempt, while the API was slow, took 208 s. A fully cached fetch took 0.13 s.
- 234 gauges were matched, all with hourly history. Over the 7 days, the median gauge's highest hourly flow was 3.4 times its lowest.
- `run_river_transport` took 8.3 s, against 3.9 s with one reading per gauge.
- Compared with one reading per gauge, the median lag to the river mouth stayed at 11.1 h, and 90% of lags moved by between −5% and +9%. Speed scales with about the cube root of discharge, and the basin median smooths single gauges, so a threefold change in flow moves a lag by about a third.

On 23 Dec 2026, with 11 days of routing for a 192 h timeline on a lakehouse of the size the live build has (19,337 events, 20,401 reaches), the run took 12.8 s on four cores. The earlier code took 22.3 s for 72 h (17,849 events).

Parcels now start with the spill. On one river system in twenty (1,489 reaches), both versions were compared with a run of 3-minute parcels and bins. The largest error on a reach, as a share of its peak, was 3.4% at the median reach against 6.3% before, and 23% against 27% at the 90th percentile. The 15-minute arrival bins cause most of what is left. Total load at the mouths did not change.

## Known limits

- **Tidal reaches** drift seaward only. A real estuary carries water in and out on each tide. The prototype below suggests this sends far too much E. coli to the sea from long estuaries.
- **Mouths inside enclosed water.** Rivers whose supplied line stops short of the sea, such as the Tay, still end there.
- **Ungauged basins** use a constant flow estimated from upstream river length, with no rainfall, slope or soil.
- **One factor per basin.** A gauge on a tributary can pull the main river's flow the wrong way, and the other way round.
- **Flow before the history** is held at the first reading, and flow after the last reading is held at that reading.
- Spill volume is unknown. Event Duration Monitoring records only whether an overflow is spilling, so outputs are relative indices.

## Estuary step (prototype, not in use)

`src/csodata/analytics/estuary_box.py` moves load through a chain of 1 km segments from the tidal limit to the mouth. The water level follows the tide, load leaves only on the ebb, and part of it returns on the next flood. Low, central and high settings span the two poorly known properties: depth at low water, and the fraction that returns.

The test is residence time: the days for a tracer that fills the estuary to fall to 37%. The published figures for the Exe and Dart are read from figure 3.11 of the Environment Agency's INVEST report.

| Estuary | Published (days) | Low | Central | High | Verdict |
| --- | --- | --- | --- | --- | --- |
| Exe | 0.8 to 2.9 | 0.3 to 1.3 | 0.4 to 2.4 | 1.8 to 5.6 | Central is close, and river flow matters little, as published |
| Dart | 1.3 to 3.4 | 0.3 to 1.2 | 0.3 to 2.3 | 1.3 to 5.2 | Central is too fast |
| Conwy | Several at low flow, under 1 at high flow | 0.3 to 0.6 | 0.3 to 1.3 | 1.1 to 3.6 | No single setting fits both |
| Southampton Water | Several weeks | 0.3 to 1.3 | 0.7 to 2.6 | 2.7 to 6.4 | Fails. It is dredged and deep |

Values under about 0.5 days are limited by averaging over a 12.4 h tide. Load balances to rounding error.

Share of E. coli entering the Exe at its tidal limit that reaches the sea (T90 24 h, first-order):

| River flow (m³/s) | In use now | Low | Central | High |
| --- | --- | --- | --- | --- |
| 8.5 (median) | 13% | 2.5% | 0.3% | 0% |
| 54 (95th percentile) | 28% | 8.4% | 1.5% | 0.1% |
| 150 | 31% | 18% | 4.5% | 0.4% |

**Decision, 22 Dec 2026: do not use it nationally.** The set tests were the Exe, Conwy and Southampton Water, and only the Exe passed. The settings also disagree by a factor of 20 or more in the result that matters. All three put less E. coli in the sea from the Exe than the model in use, so that direction is likely to be right, but the size is not known. The missing input is the depth of each estuary. With surveyed depths, only the return fraction would be left to fit.

## References

- Robins, P. E., Farkas, K., Cooper, D., Malham, S. K., and Jones, D. L. (2019). Viral dispersal in the coastal zone: a method to quantify water quality risk. *Environment International* 126, 430-442. Methods and most results read. They route river load to the tidal limit, then use a tidal model to the coast. Virus leaves only on the ebb and some returns on the flood.
- Environment Agency (2026). INVEST: Investigating the vulnerability of estuaries to climate change. SC230019/R1. Relevant sections read. All rights reserved, so its tables are not packaged here.
- Matte, P., Wilkin, J., and Staneva, J. (2025). The representation of rivers in operational ocean forecasting systems: a review. *State of the Planet* 5-opsr, 19. Read in part.
- Sun, Q., Whitney, M. M., Bryan, F. O., and Tseng, Y. (2017). A box model for representing estuarine physical processes in Earth system models. *Ocean Modelling* 112. Abstract only.
- Sheldon, J. E., and Alber, M. (2006). The calculation of estuarine turnover times using freshwater fraction and tidal prism models: a critical evaluation. *Estuaries and Coasts* 29, 133-146. Abstract only.
