# Literature review and improvement plan, 22 December 2026

Question: what does related research say we should change to improve the quality, reliability and public communication of the observatory's data?

Status: proposal. Nothing here is built. Task IDs refer to [personas-and-tasks.md](personas-and-tasks.md).

## How this was done

Searches ran on OpenAlex, Europe PMC, Crossref and the web, alongside a read of the methods page, glossary, model notes, bibliography and analysis code. Local measurements come from `data/csodata.duckdb` and `web/public/data/`, last polled on 19 December 2026. The live site holds newer data, so rerun them before quoting a figure.

This is a scoping review, not a systematic one. Several searches were cut short by rate limits. The reading depth for each source is in the [sources table](#sources).

## Findings in our own data and rules

These come first because they affect published labels.

| # | Finding | Evidence |
| --- | --- | --- |
| F1 | Missing rainfall counts as zero rain | `compute_rain_attribution` in `dry_day.py` reads absent hours as 0.0. Rainfall starts on 7 December, and 26 of the 81 events labelled dry-day began that day, so their 24-hour window is incomplete. |
| F2 | Our dry-day rule differs from the Environment Agency's | The EA uses no rainfall above 0.25 mm on that day and the preceding 24 hours. We use a rolling window up to the start of the spill, plus 48-hour and 5-day limits. On the same rainfall, reading the EA rule as two calendar days, 12 of our 81 dry-day events meet it, 43 do not and 26 cannot be tested. Seven events we class otherwise do meet it. |
| F3 | Rainfall is too coarse for a 0.25 mm test | Each monitor uses the nearest whole-degree grid point: a median of 36 km away, 65 km at most. A nearest gauge is stored for 15,998 of 19,030 assets, but classification does not use it. The EA uses local gauges and radar. |
| F4 | 69% of events have no weather class | 15,109 of 22,024. Rainfall is loaded for 7 to 19 December only, while events go back to 2020. |
| F5 | The storm blackout rule does not match its description | The glossary says at least 5 mm in 24 hours. The pipeline tests at least 2 mm in a single hour. With no local rainfall it falls back to the first series available, which can be from another part of the country. |
| F6 | The 12/24 spill count resets too early | EA guidance ends a count after a 24-hour block with no discharge. Ours resets after any 24-hour gap. This changes 27 of 15,780 monitors and lowers the total from 20,336 to 20,311. |
| F7 | The national ammonia screen uses a mismatched standard | It divides peak readings from inland sondes by 0.021 mg/L, which our own glossary calls the marine standard. The 2015 Directions list 21 µg/l in a table of long-term means and 95th percentiles. The PDF extraction lost the columns, so confirm which one applies. |
| F8 | The sensor model claims more than it shows | It covers the 40 Thames Water monitors with the most events. "Neighbours" are the other 39, whatever their distance. Flag counts include the period it was trained on. Offline hours are entered as not spilling, so its offline rule never fires. The Brier score (0.07) has no baseline beside it. |
| F9 | The high-spiller flag uses 40 a year | The 2025 assessment framework triggers an investigation above 10 a year with three or more years of data, above 20 with two and above 30 with one. In the 2025 returns, 3,890 of 17,695 records reach 40 and 9,392 exceed 10. |
| F10 | The bathing-water comparison is empty | `solent_bwq_linkage` holds 0 samples. The site has no measured water quality to set against spills or the plume model. **Fixed 23 December 2026 for the Solent, 2021 to 2023:** 740 samples at 14 waters, kept in the package. The plume model still has none. |
| F11 | Some method text is wrong or doubtful | The freshness entry says 6-hourly builds, but builds follow each 15-minute poll. The dry-day rule cites Hammond et al. (2021), whose abstract describes machine learning on treatment-works flow patterns, not a rainfall index. |
| F12 | The animated rain layer is coarse and overlaps itself | It draws 70 one-degree rectangles, roughly 110 km by 70 km. Ten are extra company-centre points, and each overlaps a grid cell. About 10 rectangles switch on or off at every hourly step. |
| F13 | Our data licence labels disagree | `CITATION.cff` says MIT for the code, and `archive.py` copies that onto the monthly data release. The data package written by `fair.py` says Open Government Licence v3.0. Neither mentions the OpenStreetMap shoreline, which is under ODbL. |

## What the literature adds

**Monitor accuracy.** No peer-reviewed national study of the accuracy of England's event duration monitors turned up. Hofer et al. (2018) checked one overflow structure against a flow sensor: all 20 events were detected, with start and end times within about 2 minutes. That shows good accuracy is achievable, not that the national fleet achieves it. The gap is a research opportunity for this project.

**Recovery time.** Lloyd et al. (2026) found bacteria in a Sydney estuary took 3 to 125 hours to return to health-relevant thresholds, depending on site and starting level. Our 48-hour "recent" window is a display choice. It must never read as an all-clear.

**Bacteria are not the whole hazard.** Boehm et al. (2019) report average virus decay rates of 0.07 to 0.9 per day in surface water. That is roughly 3 to 33 days for a 90% reduction. Our *E. coli* tracer assumes 8 to 30 hours. Perkins et al. (2016) found bacterial survival varies with source, water type and suspended sediment, so one fixed rate is hard to defend.

**A single sample is a noisy yardstick.** Wyer et al. (2018) sampled one UK beach every half hour for 60 days. Concentrations varied more than tenfold within an average day. Plume validation has to allow for that noise.

**Models miss pollution more often than they raise false alarms.** Vidal et al. (2024) reviewed beach forecasting models and found specificity much higher than sensitivity throughout. Overall accuracy hides this, so we should publish the miss rate.

**Overflows are one source among several.** Werner and Badrinath (2026) found diffuse sources dominated faecal pollution at rural swimming sites. Treated effluent also contributed. No recent spill therefore says little about water quality.

**Say how uncertain a number is.** Van der Bles et al. (2020) found only a small loss of trust when uncertainty was shown, mostly when it was put in words. Kerr et al. (2023) found numeric ranges did not harm trust in the source, while vague statements that uncertainty exists could. Our caveats are mostly words.

**Test maps on people.** Broad et al. (2007) showed that the public misread the hurricane forecast cone despite careful design, and recommended formal testing first. Our plume layer carries a similar risk.

**People overlook swallowing water.** Desta et al. (2026) found parents often did not recognise ingestion as a risk and wanted timely, accessible notices. In a Thames swim outbreak, Hall et al. (2017) linked swallowing water to illness.

**Most use is on phones.** SewageMap reports over 300,000 visitors in 12 months, about 80% on mobile or tablet (Lipp and Dawe, 2026).

## Plan

### Phase 1: correct the rules

Serves T2.3, T3.4, T4.1. Do this before promoting any dry-day figure.

1. Require complete rainfall hours. Return "not enough rainfall data" when any are missing (F1).
2. Publish two separate fields: `dry_day_ea`, following the EA wording, and `dry_antecedent`, our stricter research class. Lead with the EA one. Record how we read "preceding 24 hours" (F2).
3. Make the blackout code and glossary agree, and remove the fallback to unrelated rainfall (F5).
4. Correct the 12/24 reset, with worked examples as tests (F6).
5. Remove the ratio to the marine standard from inland ammonia sondes. Show the measured ammonium (F7).
6. Replace the 40-a-year flag with the framework triggers for England, using multi-year averages. Keep 40 as a labelled filter if it is still useful. Do not apply the triggers to Scotland or Wales (F9).
7. Correct the freshness text, and check the Hammond citation against the full paper (F11).
8. Give every file a stated licence (F13), as set out below. Commit and merge the archive fix before the first monthly archive runs on 2 January 2027.

#### Licence for each file

Checked 22 December 2026. Results and open questions are in [data-licences.md](../data-licences.md). The project owner agreed to CC BY-SA 4.0 for data, so rainfall and radar labels can sit in the main files.

| Files | Licence |
| --- | --- |
| Code | MIT |
| Data files, including rain and plume files | CC BY-SA 4.0, with source credits |
| Shoreline mask | ODbL |
| River network | Undecided: its publisher names two licences |

- **Done:** the archive and data package use the data licence, and the Zenodo deposit is held until the sources are confirmed.
- **Still to do:** settle the unresolved sources, starting with Welsh Water. Add credits and the licence to the data dictionary, downloads list and site footer. Add a `LICENSE` file for the code. Take the results to the university library.

Done when: each rule has one definition shared by code, glossary and methods; tests cover missing hours and block boundaries; the corrections log gives before and after counts; and every published file has one stated licence that agrees everywhere it appears.

### Phase 2: better rainfall evidence

Serves T2.3, T4.2.

1. **Use Met Office 1 km radar as the main source** (F3), cross-checked against the nearest working EA gauge. Store distance and completeness per event. Fall back to the 2 km forecast model where radar is missing, and label which source was used.
2. Backfill rainfall for the dates of existing events (F4). The open radar archive holds two years, so older events need another source or stay "not enough rainfall data".
3. Grade each dry-day label by completeness and by agreement between radar and gauge.
4. Replace the rain rectangles on the map, as set out below (F12). **Built 22 December 2026** as `csodata sync-radar` and `rain_radar.bin`: 619 KB for 73 hours on a 5 km grid.

#### Rainfall sources checked

| Source | Detail | Coverage | Licence | Use |
| --- | --- | --- | --- | --- |
| [Met Office radar on AWS](https://github.com/awslabs/open-data-registry/blob/main/datasets/met-office-uk-radar-observations.yaml) | 1 km rain rate. Files seen were 15 minutes apart, though the record says every 5 | UK, two-year rolling archive, within about 20 minutes | CC BY-SA 4.0 | Main source |
| EA rain gauges | Measured at a point | 1,042 with coordinates. Median 4.7 km from an England monitor, 90% within 8.7 km | OGL, to confirm | Cross-check |
| [Met Office 2 km model via Open-Meteo](https://open-meteo.com/en/docs/ukmo-api) | Hourly model output, not measured | UK and Ireland | CC BY-SA 4.0 | Fallback |
| Current whole-degree points | Hourly model output | 70 points | In use | Retire |

A small test compared the 2 km model at 60 random monitors with the same model at the whole-degree points we use now, over 73 hours. They disagreed on wet or dry in 14% of hours. The median difference in the 72-hour total was 4 mm, against a median total of 16 mm. This shows the cost of distance only, from one wet spell. It does not test accuracy.

#### Data budget

Sizes below are estimates for 73 hours, scaled from that sample at about 17 bytes per cell compressed. Radar is patchier than model output, so expect it to compress less well. For scale, the live map's transport timeline is 3.7 MB compressed and the current rain file is 6 KB.

| File | Cells | Compressed | Decision |
| --- | --- | --- | --- |
| Rain at each monitor, 1 km | 12,007 cells contain all 18,664 monitors | about 0.2 MB | Build, split by company and loaded on demand |
| Smooth map layer, 5 km | about 34,000 | about 0.6 MB | Build, loaded only when rain is switched on |
| Smooth map layer, 2 km | about 210,000 | about 3.5 MB | Too large for the gain |

- **Limit:** 1 MB compressed for the map layer and 50 KB for one monitor page. Check both in the build.
- **Build cost:** radar files are 0.6 to 0.9 MB each. A 15-minute build needs one new file. A cold start for 72 hours needs 288 files, about 200 MB, so cache extracted values, not radar files.
- **History:** hourly values for the monitor cells come to about 25 MB a year compressed. Keep them in the data store and out of the web bundle.
- **Backfill:** a day of radar is about 70 MB. Run the backfill once, away from the scheduled build, for only the days events need.

#### Drawing rain without the jarring

1. **Quick fix now:** remove the ten overlapping rectangles and cross-fade between hours. This softens the switching but leaves the blocks.
2. **Proper fix:** draw the 5 km grid as a smoothed image, so that rain has soft edges, and cross-fade between hours.
3. Fade the picture only. The time label and any readout keep the true hourly value and never show an in-between figure as data.
4. When someone has asked their device for reduced motion, change frames without the fade.
5. Keep dry areas transparent and the rain colours separate from status colours. State the grid size in the map key.

**Licensing, decided 22 December 2026.** All project data moves to CC BY-SA 4.0, the licence of the Met Office radar and 2 km model. Rain no longer needs separate files for licensing reasons, though the map layer stays separate to keep page loads small. Credit the Met Office wherever rain or a label worked out from it appears. See [data-licences.md](../data-licences.md).

Done when: the share of unmatched events is published by company, every dry-day label shows its rainfall source and quality, no rain rectangles remain, and both size limits pass.

### Phase 3: public communication

Serves T1.1, T1.2, T3.1, T3.4. Items 1 to 3, and the evidence review in item 5, can run alongside Phase 1.

1. Put a short "What this can't tell you" block on place and monitor pages: no volume, no water sample, other pollution sources, and time since a spill is not an all-clear.
2. Next to "last stopped", explain that recovery varies widely by site, citing the 3 to 125 hour range as one Sydney estuary and not a local forecast.
3. Link to official bathing-water and health advice, and mention swallowing water and children.
4. Replace verbal caveats with numbers where we have them: monitors reporting, hours offline, share of events matched to rainfall.
5. Build a survival explainer: "How long can germs from sewage last in water?" (serves T1.2, T4.1).
   - **Evidence first.** Review published decay rates for *E. coli*, enterococci, gut viruses, *Cryptosporidium* and *Giardia*, in fresh and salt water. Record temperature, sunlight and whether the method measures infectious organisms. Leave out any organism without a good source.
   - **Chart.** Time from 0 to 14 days along the bottom, with one shaded range per organism for the share that could remain. It must make sense without interaction.
   - **Slider.** Moving it updates one sentence, for example "After 48 hours, between 17% and 87% of these viruses could remain". That example uses the average virus rates in Boehm et al. (2019), 0.07 to 0.9 per day, and counts die-off only. It must work by keyboard and touch.
   - **Wording.** Never "dead by", "gone", "clear" or "safe", and no green or ticks. State that dilution, tides, new spills and other sources also matter. Tag it "Model estimate", with sources and a glossary entry.
   - **Placement.** In Evidence, linked from "last stopped". Do not preset it to the hours since a local spill, because that would read as a personal all-clear.
6. Test the place page, the plume layer, the survival explainer and the "not discharging" label with 8 to 10 people from P1 and P3, on phones. Ask what they think the map says and what they would do. Set pass criteria beforehand. If people read the plume as measured sewage, or its edge as a safe boundary, redesign it.

Done when: in testing, nobody takes "not discharging", an unshaded area or a low point on the survival chart to mean safe.

### Phase 3b: show what surrounds each overflow

Serves T1.3, T2.1, T2.3, T4.5. Needs the rainfall from Phase 2. The rest can start earlier.

**Principle: connect by water first, then by distance.** The current nearby search counts monitors within 3 km in a straight line. That can include an overflow in another valley and miss one 10 km upstream on the same river.

**What to join.** We already hold most of this, but on separate screens.

| Question | Data | Link | Tier |
| --- | --- | --- | --- |
| Was it raining here? | Radar cell and nearest gauge | Location | Observed |
| How high was the river? | EA flow gauge | Same river, up or downstream | Observed |
| What else spills into this water? | Other monitors | Upstream on the river network | Observed status, derived link |
| Where does it go next? | River, estuary, bathing and shellfish waters | Downstream, with distance and travel time | Derived distance, modelled time |
| What was the tide doing? | Tide gauge | Nearest suitable gauge, coastal only | Observed |
| Has the water been tested? | EA samples, once Phase 4 loads them | Sampling point on the same water | Observed |

**How to show it.**

1. **One shared timeline** on monitor and place pages, covering 72 hours. Stack rainfall, spill periods, river flow and tide on the same time axis, each with its own scale. Place pages give each upstream monitor its own row. Offline periods are hatched, never blank.
2. **A "Water path" list** beside it, in order: upstream overflows, this overflow, the river, the next protected water. Each step shows distance and current status, and opens its own page.
3. **On the map,** selecting an overflow highlights its connected river and sites and fades the rest. Label anything that is only close by as "nearby, not connected".
4. **On a phone,** show one plain sentence first, then the timeline, then the path. For example: "3 of 7 monitored overflows upstream are discharging. 12 mm of rain fell here in the last 24 hours."

**Rules.**

- Rain, a spill and high flow at the same time do not prove cause. Say "at the same time as", not "because of".
- Show the distance to every gauge. If there is no suitable one, say so.
- Build one small link file per company that stores IDs and distances. Fetch readings only for the page being viewed. Limit: 100 KB compressed per page, including its rainfall.

**Build order.** Prototype on three places before going national: one river, one estuary and one beach with several overflows. Include them in the Phase 3 phone testing.

Done when: from a monitor page, a visitor can see on one screen whether it rained, what is discharging upstream and which protected water comes next, each with its evidence tier.

### Phase 4: validate the models

Serves T4.4. Extends phase 2 of [plume-model.md](plume-model.md).

1. Ingest EA bathing-water samples (F10).
2. Score the plume model against simple baselines on held-out seasons. Report sensitivity and miss rate first, and allow for within-day variation.
3. Run decay as a range and publish the spread. Use actual daylight: the coastal model assumes 07:00 to 18:59 UTC all year, which overstates winter die-off.
4. Rename the *E. coli* tracer so it cannot be read as "germs", and say that viruses can last far longer.
5. Rebuild the sensor model with distance-based neighbours, real offline states, held-out flags and a baseline. Until then, label it experimental (F8).

Done when: the model page states its measured skill, or states that it did not beat a simple baseline.

### Phase 5: original contributions

Serves T3.2, T4.2 and S1.

1. **Publication delay.** Since 1 January 2025, companies wholly or mainly in England must publish the start of a discharge within an hour, and its end within an hour. Our 15-minute polling can estimate the delay for each company. Report it as a range because polling limits the precision, and take advice before calling anything a breach.
2. **Monitor reliability.** Combine offline periods, revised timestamps and disagreement with annual returns into a published method for the accuracy gap above.

## What not to do

- Add a red, amber and green swim rating. We hold no samples that could support it.
- Give a personal illness probability.
- Publish national spill volumes or pollutant loads from duration alone. Read Giakoumis and Voulvoulis (2026) in full before reconsidering.

## Sources

| Source | Read | Used for |
| --- | --- | --- |
| [EA, What are dry day spills?](https://environmentagency.blog.gov.uk/2024/08/28/what-are-dry-day-spills) | Page | F2, F3 |
| [EA, permits for storm overflows](https://www.gov.uk/government/publications/water-companies-environmental-permits-for-storm-overflows-and-emergency-overflows/water-companies-environmental-permits-for-storm-overflows-and-emergency-overflows) (2018) | Counting section | F6 |
| [Storm overflow assessment framework 2025](https://www.gov.uk/government/publications/storm-overflow-assessment-framework-2025/storm-overflow-assessment-framework-2025) | Trigger table | F9 |
| [WFD Standards and Classification Directions 2015](https://www.legislation.gov.uk/uksi/2015/1623/pdfs/uksiod_20151623_en_auto.pdf) | Table text, columns lost | F7 |
| [Water Industry Act 1991, s.141DA](https://www.legislation.gov.uk/ukpga/1991/56/section/141DA) | Section | Phase 5 |
| [Boehm et al. 2019](https://doi.org/10.1016/j.watres.2019.114898), *Water Research* | Abstract | Virus decay |
| [Broad et al. 2007](https://doi.org/10.1175/bams-88-5-651), *BAMS* | Abstract | Map testing |
| [Desta et al. 2026](https://doi.org/10.1186/s12889-026-28290-4), *BMC Public Health* | Abstract | Risk perception |
| [Giakoumis and Voulvoulis 2026](https://doi.org/10.1039/d5ew00860c), *ES: WRT* | Abstract | Loads |
| [Hall et al. 2017](https://doi.org/10.1017/s0950268816003393), *Epidemiology and Infection* | Abstract | Ingestion |
| [Hammond et al. 2021](https://doi.org/10.1038/s41545-021-00108-3), *npj Clean Water* | Abstract | F11 |
| [Hofer et al. 2018](https://doi.org/10.1007/s10661-018-6589-3), *Env. Monitoring and Assessment* | Abstract | Monitor accuracy |
| [Kerr et al. 2023](https://doi.org/10.1098/rsos.230604), *Royal Society Open Science* | Abstract | Numeric uncertainty |
| [Lipp and Dawe 2026](https://meetingorganizer.copernicus.org/EGU26/EGU26-7995.html), EGU26-7995 | Conference abstract | Mobile use |
| [Lloyd et al. 2026](https://doi.org/10.1016/j.watres.2026.125686), *Water Research* | Abstract | Recovery time |
| [Perkins et al. 2016](https://doi.org/10.1016/j.scitotenv.2016.03.076), *STOTEN* | Abstract | Bacterial decay |
| [van der Bles et al. 2020](https://doi.org/10.1073/pnas.1913678117), *PNAS* | Abstract | Trust |
| [Vidal et al. 2024](https://doi.org/10.1016/j.scitotenv.2024.176233), *STOTEN* | Abstract | Model scoring |
| [Werner and Badrinath 2026](https://doi.org/10.1016/j.envpol.2026.128691), *Environmental Pollution* | Abstract | Other sources |
| [Wyer et al. 2018](https://doi.org/10.1016/j.wroa.2018.10.003), *Water Research X* | Abstract and passages | Sampling noise |

Not read in full: Ford et al. (2025). The publisher blocked access, so its communication recommendations still need checking against Phase 3. No study was found of how UK swimmers interpret overflow maps.
