# River transport model

Evidence tier: **Modelled**. It serves question 3 in [purpose-and-audiences.md](purpose-and-audiences.md): "Which water body does it reach, and is that a bathing or shellfish water?" Its river-mouth output feeds the [coastal plume model](plume-model.md).

Code: `src/csodata/analytics/river_transport.py`, with flow data from `fetch_ea_flow_history` in `src/csodata/ingest/environment.py`.

## Method

Each spill that a monitor reports is routed down the OS Open Rivers network from the point where its outfall snaps to a river, link by link, to the sea outlet.

**Flow.** Every link gets an ungauged discharge estimate from the length of river upstream of it. EA flow gauges within 600 m of a link midpoint scale those estimates. For each gauge and each hour, the model divides the gauge reading by the estimate for its link and clips the result to 0.2–8. A basin's factor for an hour is the median over its gauges. Links in a basin with no gauge keep the estimate, which is constant.

**Speed.** Speed comes from discharge and the type of water:

| Type of water | Speed (m/s) |
| --- | --- |
| Free-flowing river | 0.35 × Q^0.34, clipped to 0.15–1.6 (Leopold and Maddock) |
| Tidal river | 0.12 × Q^0.25, clipped to 0.08–0.35 (net seaward flushing only) |
| Canal | 0.08 × Q^0.20, clipped to 0.05–0.25 |
| Lake or reservoir | 0.06 × Q^0.20, clipped to 0.04–0.18 |

**Timing.** A spill is split into release parcels of at most 30 minutes, and at most 320 of them. Each parcel crosses each link in the time that link takes at the flow when the parcel enters it. Water spilled after a river rises therefore reaches the sea sooner than water spilled before the rise. Where every link so far has constant flow, all parcels share one lag and the model uses the exact block pulse instead, which gives the same answer faster.

**Spread, decay and dilution.** Arrivals are spread by a Gaussian whose width grows with the square root of travel time. The E. coli tracer decays with a T90 of 24 h over each parcel's own travel time. Dilution is the ratio of source to downstream discharge, each taken as its median over the run.

Water released more than 96 h before the window start is not routed.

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

## Known limits

- **Tidal reaches** drift seaward only. A real estuary carries water in and out on each tide.
- **Ungauged basins** use a constant flow estimated from upstream river length, with no rainfall, slope or soil.
- **One factor per basin.** A gauge on a tributary can pull the main river's flow the wrong way, and the other way round.
- **Flow before the history** is held at the first reading, and flow after the last reading is held at that reading.
- Spill volume is unknown. Event Duration Monitoring records only whether an overflow is spilling, so outputs are relative indices.
