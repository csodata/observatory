export interface GlossaryEntry {
  title: string;
  summary: string;
  formula: string;
  caveat?: string;
  methodAnchor?: string;
}

export const GLOSSARY = {
  data_freshness: {
    title: "How fresh the data is",
    summary:
      "The site is rebuilt after the 15-minute polls of the water company feeds, so each page shows the latest poll in its build.",
    formula:
      "Latest poll = observed_at_utc. Build time = generated_at_utc. Select the observed time in the header to see the latest poll of each company.",
    caveat:
      "A build takes time and can cover several polls, so a company feed may have changed since.",
    methodAnchor: "method-bitemporal",
  },
  status_discharging: {
    title: "Discharging",
    summary: "The monitor reported a storm overflow discharge at the latest poll.",
    formula:
      "status_code = 1 at the latest poll. Discharging monitors are never grouped on the map.",
    caveat:
      "The discharge may have stopped since the poll. The monitor does not record how much came out.",
    methodAnchor: "method-bitemporal",
  },
  status_recent_48h: {
    title: "Recent discharge (≤48 h)",
    summary:
      "The monitor is not discharging, but a discharge ended in the 48 hours before the latest poll.",
    formula: "status_code = 0 AND latest_event_end_utc ≥ (observed_at_utc − 48 hours).",
    caveat:
      "Effects on the water can last longer than 48 hours. A discharge that the feed did not report is not counted.",
    methodAnchor: "method-bitemporal",
  },
  status_not_discharging: {
    title: "Not discharging",
    summary:
      "The monitor was working at the latest poll and had reported no discharge in the 48 hours before it.",
    formula:
      "status_code = 0 AND (no latest_event_end_utc, or one more than 48 hours before observed_at_utc).",
    caveat:
      "This does not mean the water is safe. It covers this monitor only, not discharges upstream or pollution from other sources.",
    methodAnchor: "method-bitemporal",
  },
  status_offline: {
    title: "Offline / no data",
    summary:
      "The feed gives no usable status for this monitor, or left it out of the latest poll, so whether it is discharging is unknown.",
    formula:
      "status_code = -1 in the latest poll, or the monitor is not in the latest poll of its company. In that case lo gives the time it was last listed, and los its status then.",
    caveat:
      "An offline monitor can miss a discharge, which matters most when it goes offline in rain.",
    methodAnchor: "method-bitemporal",
  },
  monitor_status: {
    title: "Monitor status",
    summary:
      "What each storm overflow monitor last reported to its water company. Select a status to show only those monitors, then select others to add them.",
    formula:
      "Discharging: status_code = 1. Recent ≤48 h: status_code = 0 and latest_event_end_utc within 48 hours of observed_at_utc. Not discharging: status_code = 0 with no such event. Offline: status_code = -1, or not in the latest poll. Each count applies every filter except status.",
    caveat:
      "Not discharging does not mean the water is safe. Monitors record storm overflow discharges only, and an offline monitor may miss one.",
    methodAnchor: "method-bitemporal",
  },
  map_clusters: {
    title: "Grouped monitors",
    summary:
      "Monitors that sit close together on screen are drawn as one circle with a count, to keep busy areas readable.",
    formula:
      "Two or more monitors within 42 screen pixels join one circle, up to zoom 9 (Supercluster). Zoom in, or untick the row, to see them one by one.",
    caveat: "Monitors that are discharging are never grouped, so a circle's count leaves them out.",
  },
  flag_dry_day: {
    title: "Dry-day discharge",
    summary:
      "A discharge that began after dry weather. The map filter shows monitors whose latest discharge did. This describes the weather, not the cause.",
    formula:
      "rain_24h < 0.25 mm AND rain_48h < 0.5 mm AND API-5 < 10 mm. API-5 adds up five days of rain, each day back weighted by 0.85.",
    caveat:
      "Uses modelled rain, which can be for a point up to about 65 km away, so a local shower can be missed. Hours with no rainfall figure count as dry. Both make dry days look more common. Discharges with no rainfall figures at all are left out.",
    methodAnchor: "method-dry-day",
  },
  flag_coastal: {
    title: "Bathing or shellfish link",
    summary:
      "Links a monitor to a designated bathing or shellfish water. The map filter can also add monitors upstream, within a range you choose.",
    formula:
      "Direct: the monitor's annual return or company feed names the water (bw or sf). If neither names a designated bathing water, a coastal, estuary or Welsh Water monitor is linked to the nearest one on the Environment Agency or Natural Resources Wales list within 2 km, in a straight line (Derived). Upstream: dmk within the chosen mouth distance, and travel time or river distance to the sea within the chosen range.",
    caveat:
      "A monitor linked by distance may not discharge to that water. Welsh Water's own links are by distance too. No link shows that a discharge reaches the water.",
    methodAnchor: "method-transport",
  },
  coastal_upstream_range: {
    title: "River linkage",
    summary:
      "How far up the rivers that lead to a bathing or shellfish water to include overflows: direct links only, by travel time to the sea, by river distance to the sea, or the whole river.",
    formula:
      "Travel time = Σ (reach length / v), where v = clip(0.35 · Q^0.34, 0.15, 1.60) m/s (Leopold and Maddock). E. coli T90 = 24 h, so about 10% is left after 24 h.",
    caveat: "Travel time is a model estimate. The range also limits which rivers the map draws.",
    methodAnchor: "method-transport",
  },
  upstream_overflows: {
    title: "Upstream overflows",
    summary:
      "Other monitored overflows whose water flows past this point on its way down the river, with the latest status of each.",
    formula:
      "Monitor page: overflows whose path down the river network passes this one. River page: overflows on rivers that flow into it. Bathing or shellfish water page: overflows upstream of one linked to the water, and all those on rivers that reach the sea within 5 km of one, in a straight line. Distance is measured along the river. Links from river_paths.json (Derived); status from the latest poll (Observed).",
    caveat:
      "Counts only overflows that can be placed on the river network, so the true number can be higher. A discharge upstream may not have reached this point, and this does not show what state the water is in.",
    methodAnchor: "method-transport",
  },
  river_hours: {
    title: "Time and distance down a river",
    summary:
      "Shows when overflows on this river were discharging, and how the model moves that load down it over 72 hours.",
    formula:
      "Bars: events reconstructed from company feeds, at each monitor's distance from the sea along the river (Derived). Shading: the highest persistent load, with no decay, on each stretch in each hour, in the same steps as the live map (Modelled). Overflows on rivers that join this one are not drawn. Their load appears where they join.",
    caveat:
      "Monitors record when an overflow runs and not how much flows, so load is a relative index, not mg/L. Discharges from before the window are not counted. In tidal water the model only moves load towards the sea, so it is weak there. Unshaded water is not clean water.",
    methodAnchor: "method-transport",
  },
  day_strip: {
    title: "Discharges by day and time of day",
    summary:
      "Shows when this monitor was discharging, one row for each day, so a repeated time of day or a discharge that runs for days stands out.",
    formula:
      "Each reconstructed event is drawn from its start to its stop in UK time and cut at midnight. Up to the latest 60 days with a record. A day counts if any part of a discharge falls in it. Shown once discharges fall on 5 or more days.",
    caveat:
      "Most companies publish only the latest discharge, so their record starts when polling began on 19 December 2026, and a discharge that starts and stops between two polls can be missed. Thames Water publishes past events, but not past offline time, so a blank before that date means only that no discharge was reported.",
    methodAnchor: "method-bitemporal",
  },
  leads_to_water: {
    title: "Bathing or shellfish water reached",
    summary:
      "The designated bathing or shellfish water that this river leads to first.",
    formula:
      "1. The water named in the annual return or company feed of the first overflow downstream that has one. Bathing waters on neither official list are left out. 2. Otherwise the water nearest to the river mouth within 10 km: a straight line from the mouth to the nearest overflow recorded against it. 3. Otherwise nothing is shown. Fields dbw and dmk, where dmk = 0 means rule 1 (Derived).",
    caveat:
      "A bathing water is missed when no overflow on that stretch is recorded against it. This shows where the river leads. It does not show that a discharge arrives there, or in what state.",
    methodAnchor: "method-transport",
  },
  coastal_mouth_range: {
    title: "River mouth distance",
    summary:
      "Controls which rivers count as leading to a designated bathing or shellfish water. At 0 km, only rivers that pass an overflow recorded against one. At 0.5 to 10 km, also rivers whose mouth is that close to one.",
    formula:
      "dmk = 0: the river passes an overflow recorded against a designated water. dmk > 0: straight-line km from the river mouth to the nearest overflow recorded against one.",
    caveat:
      "The distance is a straight line, so it ignores headlands and currents. A designated water with no overflow recorded against it is missed.",
    methodAnchor: "method-transport",
  },
  flag_high_spiller: {
    title: "40 or more spills a year",
    summary:
      "Monitors in England and Wales with 40 or more counted spills in the latest annual return (EA or NRW).",
    formula: "es ≥ 40, where es is the 12/24 h count (ea_latest_spills).",
    caveat:
      "Scottish monitors are never flagged, because Scottish Water reports events and not 12/24 h counts. That does not mean they spill less.",
    methodAnchor: "method-12-24h",
  },
  weather_attribution: {
    title: "Weather class",
    summary: "Sorts each discharge by how much rain fell in the days before it began.",
    formula:
      "Storm: rain_24h ≥ 2.0 mm. Dry day: rain_24h < 0.25 mm, rain_48h < 0.5 mm and API-5 < 10 mm. Infiltration tail: as dry day, but API-5 ≥ 10 mm. Low rain: anything else. API-5 adds up five days of rain, each day back weighted by 0.85.",
    caveat:
      "Live discharges use modelled rain (Open-Meteo) at the nearest whole-degree point, up to about 65 km away, so a local shower can be missed. Hours with no rainfall figure count as dry. Both make dry days look more common.",
    methodAnchor: "method-dry-day",
  },
  weather_unknown: {
    title: "Unmatched share",
    summary:
      "Discharges that began when no rainfall figures were held, so they have no weather class.",
    formula: "Events with weather_class = 'unknown' / all reconstructed events.",
    caveat: "Read dry-day and storm counts as shares of the matched events, not of all events.",
    methodAnchor: "method-dry-day",
  },
  ea_crosswalk: {
    title: "Match to annual returns",
    summary:
      "Links each live monitor to its record in the official annual returns from EA (England), NRW (Wales) and SEPA (Scotland).",
    formula:
      "First by the same unique ID (England and Scotland), then by the same permit number (mostly Wales), if no year lists that permit on more than one record.",
    caveat:
      "A monitor whose ID or permit differs between the feed and the return stays unmatched, so its page shows no annual figures.",
    methodAnchor: "method-coverage",
  },
  m2_tidal_cycle: {
    title: "Tidal cycles",
    summary:
      "How many full tidal cycles a coastal discharge lasted. One cycle, from high water to high water, is about 12.42 hours.",
    formula:
      "duration_hours / 12.42 (the M2 lunar tide). A value of 1 or more covers both the ebb and the flood.",
    caveat:
      "A discharge of one cycle or more cannot have run only on an outgoing tide. This does not show where the water went.",
    methodAnchor: "method-tidal",
  },
  storm_blackout: {
    title: "Offline readings in rain",
    summary:
      "Monitor readings that were offline in an hour with at least 2 mm of rain, when a discharge is more likely.",
    formula:
      "status_code = -1 AND rain in the same clock hour ≥ 2.0 mm, at the nearest whole-degree model point (Open-Meteo).",
    caveat:
      "Counts readings and not monitors, so one monitor can count many times. The rain can be for a point up to about 65 km away. A reading here does not show that a discharge was missed.",
    methodAnchor: "method-bitemporal",
  },
  ml_roc_auc: {
    title: "Held-out ROC-AUC",
    summary:
      "How well the model tells hours with a discharge from hours without one, on later days it was not trained on.",
    formula: "Area under the ROC curve on the held-out days (0.50 = random, 1.00 = perfect).",
    caveat:
      "The model is a pilot on one company. The score measures ranking, and does not say how often a flagged hour is a real fault.",
    methodAnchor: "method-ml",
  },
  ml_brier: {
    title: "Brier score",
    summary: "How close the predicted chance of a discharge is to what happened. Lower is better.",
    formula:
      "Mean squared difference between P(spill) and whether the hour had a discharge (0.00 = perfect).",
    caveat:
      "Few hours have a discharge, so a model that always predicts a low chance can also score well.",
    methodAnchor: "method-ml",
  },
  ml_false_positive: {
    title: "Suspected false-positive hours",
    summary:
      "Hours where a sensor reported discharging in dry weather despite very low model spill probability.",
    formula: "Reported status = 1 AND rain_24h < 0.25 mm AND model P(spill) < 0.15.",
    caveat:
      "Can indicate a stuck sensor or an unpermitted dry-weather discharge; requires field inspection.",
    methodAnchor: "method-ml",
  },
  ml_false_negative: {
    title: "Suspected false-negative hours",
    summary:
      "Hours when a monitor reported no discharge while neighbouring sites were discharging, or was offline after heavy rain.",
    formula:
      "(Not reported as discharging AND P(spill) > 0.80 AND ≥ 50% of neighbours discharging) OR (offline AND rain_24h ≥ 5.0 mm).",
    caveat:
      "A model screen and not a finding. The rain is modelled and can be for a point some way off.",
    methodAnchor: "method-ml",
  },
  spills_12_24h: {
    title: "Counted spills (12/24 h method)",
    summary:
      "The rule the Environment Agency and NRW use to turn discharge times into a number of spills.",
    formula:
      "First block covers up to 12 hours from onset (= 1 spill); each subsequent 24-hour block with discharge adds +1 spill.",
    caveat:
      "A year has 365 or 366 days, so the method cannot give much more than that. Scottish Water does not use it. Its event counts are shown apart, marked as events.",
    methodAnchor: "method-12-24h",
  },
  scottish_events: {
    title: "Events reported by Scottish Water",
    summary:
      "Scottish Water reports how many events each monitor recorded, not spills counted with the 12/24 h method. It also reports days with data, not the share of the year a monitor worked.",
    formula:
      "overflow_events = Overflow_Events_<year> and data_days = Data_Days_<year> in Scottish Water's returns, or countedSpills<year> and noOfDaysData<year> in The Rivers Trust's copy. Shown as published (Reported).",
    caveat:
      "Do not compare either figure with England or Wales. Several short events in one day count once under the 12/24 h method, so event counts can be much higher: 40 monitors had more than 366 events in 2025.",
    methodAnchor: "method-coverage",
  },
  edm_uptime: {
    title: "Time monitors were working",
    summary:
      "The average share of the year that monitors in England and Wales were working.",
    formula: "Mean of edm_operation_pct across the monitors in scope that reported it.",
    caveat:
      "An average can hide single monitors that worked for little of the year. Monitors with no figure are left out, as are all of Scottish Water's, which report days with data instead.",
    methodAnchor: "method-coverage",
  },
  coverage_shift_2023: {
    title: "Why totals jump in 2023 and 2025",
    summary:
      "Multi-year UK totals reflect both the weather and more monitors being reported, above all in Wales in 2023 and Scotland in 2025.",
    formula:
      "Dŵr Cymru Welsh Water grew from 126 to 2,258 records in 2023. Scottish Water grew from 273 to 1,287 in 2025.",
    caveat: "Use the per-monitor view to compare years.",
    methodAnchor: "method-coverage",
  },
  cso_meta_inflation: {
    title: "Repeated minutes in historicSpillsList",
    summary:
      "Southern Water's archived Beachbuoy summary list repeats a discharge for each water it could affect, so its total minutes are too high.",
    formula:
      "(minutes in the list − genuine minutes after de-duplication) / genuine minutes after de-duplication × 100.",
    caveat: "Applies to the archived 2020 to 2023 record, not to today's feed.",
    methodAnchor: "method-bitemporal",
  },
  false_alarm_outfalls: {
    title: "Outfalls where every event was a telemetry artefact",
    summary:
      "Outfalls in the 2020 to 2023 Beachbuoy archive where every reported event is marked 'Not Genuine'.",
    formula: "genuine_events = 0 AND not_genuine_events > 0.",
    caveat: "Relies on the company's own status for each event, which this audit did not test.",
    methodAnchor: "method-bitemporal",
  },
  ongoing_truncated: {
    title: "Ongoing when archived",
    summary:
      "Events still marked as ongoing when the archive was captured, so their times were cut short.",
    formula: "Count of events flagged ongoing_truncated in the deduplicated archive.",
    caveat: "Their true length is unknown, so their durations are minimums.",
    methodAnchor: "method-bitemporal",
  },
  year_end_clipped: {
    title: "Cut at the year end",
    summary:
      "Events split or cut where one reporting year ends and the next begins (31 December and 1 January).",
    formula: "Count of events flagged year_end_truncated in the deduplicated archive.",
    caveat: "One long discharge can appear as two, which raises counts and shortens durations.",
    methodAnchor: "method-bitemporal",
  },
  non_impacting_claim: {
    title: "Classed as non-impacting",
    summary:
      "Southern Water classed 3,933 genuine coastal events as not affecting designated bathing or shellfish waters. Of these, 121 lasted at least one full tidal cycle.",
    formula:
      "company_claimed_impacting = false AND duration ≥ 12.42 h (one M2 cycle) or ≥ 24.84 h (two cycles).",
    caveat:
      "Duration alone does not show that a discharge reached a designated water, or that the class was wrong.",
    methodAnchor: "method-tidal",
  },
  solent_bwq: {
    title: "Solent bathing water samples",
    summary:
      "Compares bacteria in Environment Agency samples taken during or soon after a recorded discharge with samples taken at other times.",
    formula:
      "Median E. coli and intestinal enterococci, cfu/100 ml, at 14 bathing waters, 2021–2023. After a discharge = a discharge that Southern Water classed as genuine at the same bathing water started before the sample and ended no more than 48 h before it. Each sample counts once, using its latest record. “<10” means the laboratory reported fewer than 10.",
    caveat:
      "The waters are pooled. Some have no sample after a discharge, and most have fewer than 10. Samples are one moment each, about 10 to 20 a year per water. Rain, rivers and other sources also raise counts, and only discharges in the Southern Water record are known. The source does not state the time zone of its samples, so they are read as UK time.",
    methodAnchor: "method-tidal",
  },
  morning_peak: {
    title: "Morning peak in discharge starts",
    summary:
      "As a share of each day's total, both dry-day and storm discharges most often start at about 09:00 UK time.",
    formula: "Hourly onset_count / total onsets × 100, in Europe/London time.",
    caveat:
      "Shares are used because there are far fewer dry-day discharges (379) than storm ones. This shows when discharges start, not why.",
    methodAnchor: "method-dry-day",
  },
  hydro_receptors: {
    title: "Water type",
    summary:
      "The kind of water each overflow discharges to. Most go to rivers, streams or drainage channels. Others go to the ground, canals, lakes, estuaries or straight to the sea.",
    formula:
      "Classified from WFD Waterbody IDs (GB1=River, GB2=Drain, GB3=Lake, GB4=Groundwater, GB5=Estuary, GB6=Coastal, GB7=Canal) + receiving-water rules.",
    caveat: "Overflows to the ground, canals and lakes are left out of the river model.",
    methodAnchor: "method-transport",
  },
  river_mouth: {
    title: "Path to the sea and river mouth",
    summary:
      "The route a discharge is estimated to take from a monitor or river reach to the sea. The line is dashed below the tidal limit, where the tide carries water both up and down the river.",
    formula:
      "Tidal limit = where the reach type changes from inlandRiver to tidalRiver (OS Open Rivers, normal tidal limit). River mouth = the first point on the way upstream from the end of the supplied river line that is behind a spit, between banks or in a harbour, meaning that a circle of 1 km radius does not fit in the water there. If the water widens again behind it, the mouth is the narrowest point of that entrance, and the plume starts just outside. Lines that run more than 4 km through open water end at the official estuary boundary instead (WFD transitional water body).",
    caveat:
      "The mouth is found from a 100 m shoreline map, so it can be a few hundred metres out. The model still moves water one way through tidal reaches, so it gets water to the sea too soon in long estuaries.",
    methodAnchor: "method-transport",
  },
  river_transport_model: {
    title: "River load and routing",
    summary:
      "Estimates how discharges travel down the river network and adds together those that overlap. Water moves faster when gauges show a river is high.",
    formula:
      "C(r,t) = Σ s_i · min(1, Q_src/Q_r) · exp(−k·T) · P(t − T − lag, σ_t), with v = clip(0.35·Q^0.34, 0.15, 1.60) m/s. Q_r(t) = Q_est,r × the basin median of hourly gauge ÷ estimate ratios, clipped to 0.2–8. Each part of a spill is timed through each reach using the flow when it enters that reach.",
    caveat:
      "Monitors record when an overflow runs and not how much flows, so results are a relative CSO-hour index, not mg/L or cfu/100 ml. Basins with no EA flow gauge use a constant flow estimated from upstream river length.",
    methodAnchor: "method-transport",
  },
  tracer_modes: {
    title: "What the estimate shows",
    summary:
      "Chooses what the model follows: substances that last (persistent), E. coli as it dies off, the number of discharges passing at once, or total hours for 2025.",
    formula:
      "Persistent: no decay, dilution only. E. coli: 90% die-off (T90) in 24 h in rivers; at sea, 8 h by day and 30 h by night. Spill count: overlapping discharges with P ≥ 0.05. 2025 annual: upstream hours from the annual returns.",
    caveat:
      "E. coli dies off faster than many viruses, so a low E. coli estimate does not mean a low risk from viruses.",
    methodAnchor: "method-transport",
  },
  coastal_plume_model: {
    title: "Coastal plume model",
    summary:
      "Estimates where discharges from coastal outfalls and river mouths spread at sea, hour by hour, over the hours on the timeline. The shaded field is drawn only on water cells of a 100 m shoreline mask, so it cannot cover land.",
    formula:
      "Particles (8 per source-hour, mass = hourly CSO-hour load / 8) move with surface currents (tier `forcing_tier`: Met Office AMM15 1.5 km when available, else Open-Meteo point currents, else a synthetic M2 + S2 tide used only for hours with no current) plus wind drift (1.5% on AMM15, 3% otherwise), and a random walk with K_h = 12 m²/s. Within 500 m of land the cross-shore K_h ramps down to 10% with the Visser (1997) drift correction. A step that would cross land is reflected about the shore normal, or held. Mass is deposited on water cells of a 100 m OSGB mask from OpenStreetMap land polygons and smoothed by no-flux diffusion (about 200 m for particles under 6 h old, 600 m after). Value = relative CSO-hour index per 100 m cell. E. coli tracer decays with T90 = 8 h by day, 30 h by night.",
    caveat:
      "Screening estimate, not yet checked against bathing-water samples. The colour scale runs up to the highest value on the timeline, so it can change with the hours shown. Coarse forcing tiers miss harbour and channel circulation, and the upper tidal reaches of some estuaries (for example the Thames above Southend) sit outside the coastal mask and are covered by the river model instead.",
    methodAnchor: "method-transport",
  },
  map_mode: {
    title: "Monitors or spread estimate",
    summary:
      "The map shows one kind of evidence at a time. Monitors (observed) shows what each storm overflow monitor last reported. Spread estimate (model) adds the river and coastal model, with a timeline of up to 8 days, or the last 72 hours.",
    formula:
      "Observed: latest company feed status per monitor. Model: river load and coastal plume field from the transport model, driven by reported discharge durations (Model estimate).",
    caveat:
      "The spread estimate is a screening model built from discharge durations, not water samples. It does not show where water is safe or unsafe.",
    methodAnchor: "method-transport",
  },
  puff_contours: {
    title: "Model particles",
    summary:
      "Shows a sample of the individual particles behind the coastal plume field, coloured by origin, so you can see how the model moves them. Particles never sit on land.",
    formula:
      "Up to 1,500 particles per hour, sampled at random (`plume_particles.bin`, loaded when the layer is switched on). Sky blue = from an inland river mouth; indigo = from a direct coastal or estuarine outfall.",
    caveat: "A sample, not every particle; dot density is not concentration.",
    methodAnchor: "method-transport",
  },
  cumulative_dose: {
    title: "Cumulative over the window",
    summary:
      "Adds up the estimated load, hour by hour, to the time on the timeline instead of showing that hour alone.",
    formula:
      "Cumulative(r, t) = Σ_{τ=0..t} C(r, τ) Δτ (unit-hours of CSO load), where 0 is the first hour on the timeline. The river colour scale grows with the length of the timeline.",
    caveat:
      "Totals start from the first hour shown, so they change when you change the hours on the timeline. A relative index with no physical unit. One short, strong pulse and a long, weak one can give the same total.",
    methodAnchor: "method-transport",
  },
  top_basins: {
    title: "River basins",
    summary:
      "River basins ranked by the estimated load from the last 72 hours, with upstream hours from the 2025 annual returns. Select a row to see its river mouth.",
    formula:
      "Max CSOs = peak concurrent overlapping upstream CSOs · 72h Dose = integrated persistent load · 2025 Hrs = sum of upstream annual hours.",
    caveat: "Loads are totals, so basins with more monitors tend to rank higher.",
    methodAnchor: "method-transport",
  },
  map_dock_controls: {
    title: "Key and layers",
    summary:
      "Shows what each colour and shape on the map means. Use the same rows to change what colour shows and to turn layers on or off.",
    formula:
      "Monitors use the latest poll, at the time shown in the header. Spread estimate layers and rain use the hour on the timeline (`transport_timeline.json`, `rain_radar.bin`, and their `earlier` files for hours before the last 72), which is rounded to the hour and can trail the latest poll.",
    caveat:
      "Each layer has its own data time. Spread estimate layers appear only when the map shows the spread estimate.",
  },
  timestamp_revisions: {
    title: "Revised times",
    summary:
      "The company feed reported a start or stop time for a discharge, then changed it or stopped reporting that discharge. The feed shows that a time changed, not why.",
    formula:
      "Consecutive polls of one monitor compared on latest_event_start_utc and latest_event_end_utc, tolerance 60 s. Changed: same start with a different end, same end with a different start, an earlier start that overlaps, or two finished versions that overlap. Withdrawn: the feed goes back to an older discharge. Not counted: a first value, a blanked value, or a later start (the next discharge). Rate = revised discharges / discharges that began in the same polls × 1,000.",
    caveat:
      "Late telemetry and routine checking can both change a time. Undercounts changes made and undone between polls, and changes to a discharge after a newer one replaced it in the feed. Companies publish times at different stages of checking, so rates are not a measure of conduct.",
    methodAnchor: "method-bitemporal",
  },
  map_color_mode: {
    title: "What colour shows",
    summary:
      "Colours the monitors by live status, by discharge times the feed later revised, by the reason a monitor worked under 90% of the year, by monitor age, or by sensor type.",
    formula:
      "Live status = polled status_code · Fault reasons = EA/NRW primary reason for operation below 90% · Monitor age = data_start_calendar_year / initial_edm_commission_date · Sensor type = EIR CSV import · Revised times = effect of the latest change in timestamp_revisions.json.",
    caveat:
      "Sensor hardware types (ultrasonic, radar, float/ballcock, optical) are not published in open UK feeds and remain 'Undisclosed' until WaSC EIR responses are imported.",
    methodAnchor: "method-sensors",
  },
  edm_fault_reason: {
    title: "Reason a monitor worked under 90%",
    summary:
      "When an Event Duration Monitor operates for <90% of the reporting year, EA (England) and NRW (Wales) require the water company to select a primary reason (e.g. Sensor failure, Comms failure, or Non-telemetry local data logger).",
    formula:
      "ea_latest_edm_reason from latest annual return; ea_fault_years = distinct years with hardware/sensor/comms/telemetry/power/install/non-telemetry faults.",
    caveat: "Scottish Water / SEPA returns do not include the EA/NRW <90% fault-reason taxonomy.",
    methodAnchor: "method-sensors",
  },
  edm_vintage: {
    title: "Monitor age",
    summary:
      "Groups monitors by when EDM data reporting began (pre-2016 early legacy, 2016–2019 AMP6, 2020–2021 & 2022–2023 AMP7 rollouts, 2024+).",
    formula:
      "Derived from EA data_start_calendar_year / initial_edm_commission_date and Wales edmCommissionYear.",
    caveat:
      "Range labels like 'Pre-2010' and 'Pre-2016' are preserved as cohorts without fabricating an exact year.",
    methodAnchor: "method-sensors",
  },
  sensor_hardware_eir: {
    title: "Sensor hardware",
    summary:
      "Physical sensing mechanism (ultrasonic, radar, mechanical float/ballcock, tilt switch, optical probe, pressure transducer, pump-run) is not included in open UK water-company feeds or EA returns.",
    formula:
      "Populated via `uv run csodata import-sensors <csv>` from Environmental Information Regulations (EIR 2004) disclosures keyed by unique_id or permit_ref.",
    caveat: "Shows 'Undisclosed (EIR required)' until a WaSC hardware inventory CSV is imported.",
    methodAnchor: "method-sensors",
  },
  uk_annual_rainfall: {
    title: "UK annual rainfall",
    summary:
      "How wet each year was across the whole UK, compared with the average for 1991 to 2020. Storm overflows respond to rain, so read any change in discharge hours beside it.",
    formula:
      "pct_of_lta_1991_2020 = (rainfall_mm / lta_mm) * 100, where lta_mm is the mean annual UK rainfall for 1991 to 2020. \"9% below average\" means 91% of it. Source: Met Office HadUK-Grid UK.txt (Reported, OGL v3.0), published here as uk_rainfall_by_year in ea_trends.json.",
    caveat:
      "One figure for the whole UK. Rain at a particular place can differ a lot from it, and it does not show how heavy individual storms were.",
    methodAnchor: "method-rainfall-context",
  },
  protected_waters_layer: {
    title: "Designated bathing & shellfish waters",
    summary:
      "Bathing waters on the official lists for England and Wales, with their annual classification, and shellfish waters named in annual returns. Each shows its linked monitors and their 2025 totals.",
    formula:
      "Lists: Environment Agency (England) and Natural Resources Wales, as last fetched, or a copy from 23 Dec 2026 if the source refuses the site's build. Each grade shows its year. Joined names in records are separated, and older names updated, to match the lists. A monitor whose records name no listed bathing water is linked to the nearest within 2.0 km, if it is coastal, estuarine or Welsh Water's. A bathing water on neither list is marked \"not designated\". Shellfish waters are grouped by name.",
    caveat:
      "Annual bathing water classifications (Excellent, Good, Sufficient, Poor) are multi-year regulatory grades and never indicate current bacterial levels or whether water is safe to enter. For 15 Welsh waters the 2026 grade leaves out samples from 2024, and Natural Resources Wales says that some of these grades are less certain. Scottish bathing waters are not included.",
    methodAnchor: "method-protected-waters",
  },
  place_search_radius: {
    title: "Monitors within 3 km",
    summary:
      "Straight-line count of storm overflow monitors within 3.0 km of the searched postcode, place, or device location, broken down by current observed status.",
    formula:
      "Haversine distance <= 3.0 km from search coordinates to outfall coordinates in uk_outfalls.geojson (Observed).",
    caveat:
      "Straight-line radius does not follow river catchments or coastal currents; use the river-linkage and plume layers to inspect downstream connectivity.",
    methodAnchor: "method-transport",
  },
  potential_pollution_hours: {
    title: "Potential pollution hours (offline while discharging)",
    summary:
      "Offline monitor hours that began immediately after an active discharge observation without an intervening stop signal, indicating a spill that may have continued unobserved.",
    formula:
      "Sum of capped intervals (<= 24 h per poll gap) in status_code = -1 following status_code = 1 with no intervening status_code = 0 (Derived).",
    caveat:
      "Measures unobserved duration after an active discharge rather than confirmed discharge; a monitor may have stopped before going offline.",
    methodAnchor: "method-potential-pollution",
  },
  outfall_history_ledger: {
    title: "Outfall spill & offline history",
    summary:
      "Per-monitor historical annual returns (Reported) combined with reconstructed live/backfilled spill events, offline intervals, and daily rainfall pairings (Derived).",
    formula:
      "Annual returns from ea_annual_returns (2021–2025); recent events from spill_events, where a Thames Water discharge with the same start_utc in the polls and in the company's own history is one event, with the company's stop time where it gives one, and where monitors share a permit that history is placed by exact start_utc and end_utc matches with the polls, then by the location name in the company's status feed; daily rainfall from Open-Meteo model output at the nearest whole-degree point, or an EA gauge where one is loaded.",
    caveat:
      "Outside Thames Water, most companies do not publish live historical APIs, so reconstructed live history covers only the period observed by this ledger.",
    methodAnchor: "method-bitemporal",
  },
  timeline_rainfall: {
    title: "Rain on the timeline",
    summary:
      "How much rain fell in the hour ending at the timeline time, from Met Office weather radar. Compare it with the monitors discharging in that hour.",
    formula:
      "Mean rain rate of the four radar scans in the hour (at least three), averaged from 1 km pixels to a grid of about 5 km. Rain of 0.1 mm or less is not drawn. The picture is smoothed between cells and fades between hours; the values in `rain_radar.bin` are neither smoothed nor faded.",
    caveat:
      "Radar estimates rain from echoes and can differ from a gauge on the ground. Scans are 15 minutes apart, so a short shower can be missed, and a 5 km average hides local peaks. Areas beyond radar cover, including part of Shetland, are blank, which does not mean dry. Weather classes for each discharge use a different, coarser rainfall source.",
    methodAnchor: "method-rainfall-context",
  },
  notable_forensic_events: {
    title: "Notable recent events",
    summary:
      "Deterministic shortlist of top dry-day spills, offline-while-discharging interrupts, multi-tidal coastal discharges, and the peak 72-hour river-load window.",
    formula:
      "Selected from spill_events (weather_class = 'dry_day', tidal_cycles_spanned >= 2), audit offline interrupts, and peak reach_frames count (Derived).",
    caveat:
      "Highlights extreme recorded cases for verification rather than a statistically representative sample.",
    methodAnchor: "method-dry-day",
  },
  duration_ecdf: {
    title: "Spill duration by monitor (ECDF)",
    summary:
      "Shows the percentage of a company's monitors at or below a given annual spill duration, revealing how heavily total hours are concentrated in the top 10% of outfalls.",
    formula:
      "22-point empirical cumulative distribution over ea_annual_returns.total_duration_hrs for each company's latest available annual return year (Reported).",
    caveat:
      "Companies with different reporting years or incomplete monitor coverage (e.g. Scottish Water) are labelled with their exact return year and asset count.",
    methodAnchor: "method-coverage",
  },
  daily_monitor_activity: {
    title: "Daily active & offline monitors",
    summary:
      "Daily distinct count of monitors observed discharging versus offline across the UK polling ledger.",
    formula:
      "COUNT(DISTINCT asset_uid) per UTC day where status_code = 1 (discharging) or status_code = -1 (offline) from monitor_observations (Observed).",
    caveat:
      "Requires at least 2 days of polling snapshots in the local DuckDB ledger to plot a multi-day trend.",
    methodAnchor: "method-bitemporal",
  },
  consent_coord_discrepancy: {
    title: "Permit register coordinate difference",
    summary:
      "Great-circle distance between the coordinates reported in a water company's live feed and the outlet grid reference in the EA/NRW Consented Discharges public register.",
    formula:
      "Haversine distance in metres between assets.(lat, lon) and consented_discharges.(lat, lon) matched on normalized permit_ref (Derived).",
    caveat:
      "Differences over 500 m may reflect a treatment-works centroid vs outfall pipe location, or an erroneous coordinate in either register.",
    methodAnchor: "method-consents",
  },
  aonb_protected_landscape: {
    title: "AONB / National Landscape proximity",
    summary:
      "Indicates storm overflows located inside a designated Area of Outstanding Natural Beauty (National Landscape) or within 200 m of its boundary.",
    formula:
      "Point-in-polygon or boundary segment distance <= 200 m against Natural England / NRW OGL v3 AONB polygons (Derived).",
    caveat:
      "An outfall within 200 m of two adjacent AONBs is counted in both; upstream discharges outside the 200 m buffer that flow into a landscape are not included in this count.",
    methodAnchor: "method-boundaries",
  },
  entity_reporting_gaps: {
    title: "Low & zero reporting monitors",
    summary:
      "Count of monitors in an area whose latest annual return reported <50% EDM operational uptime or 0% uptime, indicating under-monitored discharge time.",
    formula:
      "COUNT(*) where ea_latest_edm_pct = 0 (zero reporting) or 0 < ea_latest_edm_pct < 50 (low reporting) from ea_annual_returns (Reported).",
    caveat:
      "Total spill hours for areas with low-reporting monitors represent a lower bound on actual discharges. Scottish monitors are not counted, because Scottish Water reports days with data instead.",
    methodAnchor: "method-coverage",
  },
  dwf_consent: {
    title: "Dry weather flow (DWF) permit",
    summary:
      "The baseline daily treated effluent volume specified in a wastewater treatment works environmental permit.",
    formula:
      "Matched from the Environment Agency Consented Discharges with Conditions register (Effluents.DWF m3/d) by normalized permit reference (Reported).",
    caveat:
      "Compliance is assessed by EA via Q90 (10th percentile daily flow); total discharge volume can include imported tanker waste.",
    methodAnchor: "method-wwtw-forensics",
  },
  fft_early_spill: {
    title: "Early spill below FFT (PFR)",
    summary:
      "Active storm overflow discharge recorded while Flow Forward to Treatment (FFT) is below the permitted Pass-Forward Flow rate.",
    formula:
      "15-min MCERTS FFT < fft_consent_ls * (1 - 0.08) during an active spill event, excluding 30 min start/end tank-drawdown lags (Derived).",
    caveat:
      "Requires 15-minute MCERTS FFT telemetry (typically obtained via EIR); accounts for the statutory +/-8% MCERTS flow uncertainty.",
    methodAnchor: "method-wwtw-forensics",
  },
  emma_wastewater_fraction: {
    title: "Wastewater fraction & EMMA spill volume",
    summary:
      "Estimated share of untreated wastewater in a storm spill and implied total spill volume using two-component End-Member Mixing Analysis.",
    formula:
      "f_ww = (C_m - C_r) / (C_d - C_r); Q_T = Q_d * (C_d - C_r) / (C_m - C_r); Q_spill = Q_T - Q_FE with 3,000-draw Monte Carlo uncertainty (Model estimate).",
    caveat:
      "Total Nitrogen is non-conservative (first-flush scour) and grab samples carry +/-25% diurnal uncertainty; conservative tracers (chloride, conductivity) are required for valid volume recovery.",
    methodAnchor: "method-wwtw-forensics",
  },
  wwtw_treatment_efficacy: {
    title: "Wet-weather treatment efficacy",
    summary:
      "Percentage reduction in pollutant concentration from crude influent to final treated effluent, which can degrade under high hydraulic loads.",
    formula:
      "eta = (1 - C_final / C_crude) * 100% from paired Operator Self-Monitoring (OSM) samples (Derived).",
    caveat:
      "Budds Farm WwTW has no UV disinfection, so biological nitrogen removal drop during storms is paired with incomplete bacterial reduction.",
    methodAnchor: "method-wwtw-forensics",
  },
  unionized_ammonia_eqs: {
    title: "Un-ionized ammonia vs marine EQS",
    summary:
      "Toxic un-ionized ammonia (NH3-N) fraction computed from total ammonia nitrogen using estuarine pH, temperature, and salinity.",
    formula:
      "Emerson et al. (1975) pKa0 = 0.09018 + 2729.92 / T_K + 0.1552 * I(S); compared against the UK WFD marine EQS of 0.021 mg/L NH3-N (Derived).",
    caveat:
      "Applies before near-field marine dilution; stations lacking continuous pH or temperature use Solent reference conditions (pH 8.1, 10 degC, 33 PSU).",
    methodAnchor: "method-wwtw-forensics",
  },
  national_ammonium_sondes: {
    title: "National EA ammonium sondes",
    summary:
      "Peak ammonium readings from continuous Environment Agency Hydrology API sondes across England, screened against a reference un-ionized ammonia threshold.",
    formula:
      "Observed peak ammonium (mg/L) from the latest 50 readings per station, converted via Emerson et al. (1975) at freshwater reference conditions (10 °C, pH 7.8, 0 PSU) and divided by the 0.021 mg/L NH3-N reference threshold (Derived).",
    caveat:
      "Reference pH and temperature are applied uniformly because co-located continuous pH/temperature measures are not fetched in the national sample; actual un-ionized NH3-N varies with local conditions and probe calibration. Not a water-safety assessment.",
    methodAnchor: "method-wwtw-forensics",
  },
  ro_concentrate_factor: {
    title: "Reverse osmosis concentrate factor",
    summary:
      "Projected enrichment of rejected salts, nitrogen, and persistent chemicals in the brine stream returned to sea from effluent water recycling.",
    formula:
      "C_ROC / C_FE = (1 - (1 - r_rej) * R) / (1 - R), where R = 0.75 permeate recovery and r_rej = 0.95-1.00 rejection (Model estimate).",
    caveat:
      "Screening mass-balance factor before marine outfall mixing-zone dispersion.",
    methodAnchor: "method-wwtw-forensics",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;
