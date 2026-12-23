# Data licences

Checked 22 December 2026. This records what each source says. It is not legal advice.

## Decision

- **Data:** CC BY-SA 4.0 for the project's own data work, with exceptions below. The project owner agreed to this on 22 December 2026.
- **Code:** stays MIT. Creative Commons recommends against using its licences for software.
- **Source data keeps its own terms.** Our licence covers what we add. It cannot grant rights that a source has not given us.

## Unresolved

| Source | Problem | Affects | What settles it |
| --- | --- | --- | --- |
| Welsh Water live feed (`Spill_Prod`) | No licence on the feed. The company's website notice bars republishing website content without written permission. It does not say whether the feed is covered. | 2,360 of 18,664 monitors | Written permission from Welsh Water |
| Open Rivers Network | Its page names two licences: Open Government Licence v3.0 beside the publisher, and ODbL in the page footer | `river_network_impacted.geojson`, `river_paths.json`, `river_hours.json`, and river links in other files | An answer from GeoData, University of Southampton, or a rebuild with `sync-rivers --source os` |
| EA Consented Discharges | The dataset's own licence was not readable. The site footer gives OGL v3.0 "except where otherwise stated". | Permit fields | Read the licence on the dataset page |
| Beachbuoy record, 2020 to 2023 | Collected from a Southern Water service before its current CC BY 4.0 feed. No licence found for that period. | `legacy_reaudit.json`, `coastal_study.json` | Ask Southern Water |
| `uk_coastline.geojson` | The repository does not record where it came from | Overview and share images | Identify it, or replace it with an OS or ONS outline |
| Budds Farm report PDF | A third party's report, committed in `docs/papers/` | Public repository | Permission from SOSCA, or replace it with a link |

**Welsh Water, decided 22 December 2026:** the project owner chose to keep its data on the live site and in the poll snapshots while permission is requested. Revisit this when Welsh Water replies.

## Confirmed

| Source | Licence | Credit or condition |
| --- | --- | --- |
| Anglian, Northumbrian, Severn Trent, South West, Southern, United Utilities, Wessex, Yorkshire feeds | CC BY 4.0 | Name each company |
| Thames Water API | Its own terms: share and adapt with credit | Credit, link the terms, state changes |
| Scottish Water API | "Open license for reuse", not named | Cite Scottish Water as the source |
| EA annual returns, all years | OGL v3.0 | EA and OS copyright lines |
| Annual returns via The Rivers Trust, 2023 to 2025 | OGL | Produced by The Rivers Trust, © Environment Agency, Dŵr Cymru Welsh Water, Hafren Dyfrdwy |
| Scottish annual returns | OGL | Scottish Water, SEPA, NRS, OS |
| EA flood monitoring, hydrology and bathing water | OGL v3.0 | Credit the Environment Agency |
| NRW bathing water classifications | OGL v3.0 | "Contains Natural Resources Wales information © Natural Resources Wales and Database Right. All rights Reserved." |
| NRW consented discharges | OGL | Contains Natural Resources Wales information |
| Natural England landscape boundaries | OGL v3.0 | Natural England and OS copyright lines |
| ONS boundaries and lookups | OGL v3.0 | ONS and OS copyright lines |
| Open-Meteo | CC BY 4.0. The free service is for non-commercial use | Link to Open-Meteo beside the data |
| Met Office radar, and the 2 km model | CC BY-SA 4.0 | Credit the Met Office, share alike |
| Met Office HadUK-Grid, UK rainfall by year | OGL v3.0 | Credit the Met Office |
| Copernicus Marine | Its own licence: adapt and distribute for any purpose | "Generated using E.U. Copernicus Marine Service Information", with the DOI |
| OpenStreetMap shoreline | ODbL | © OpenStreetMap contributors |
| CARTO basemap | Display only. Do not store or republish tiles | Credit OpenStreetMap and CARTO, always visible |

The HadUK-Grid row was checked on 23 December 2026. The [CEDA catalogue](https://catalogue.ceda.ac.uk/uuid/4dc8450d889a491ebb20e724debe2dfb) gives OGL v3.0 for the data, and the [Met Office legal page](https://www.metoffice.gov.uk/about-us/legal) gives it for material on its website. The scheduled build fetches the figures about once a day. Six yearly figures are kept in `uk_annual_rainfall.json` for builds that have no fetched copy.

The NRW bathing water row was checked on 23 December 2026. NRW's [metadata record](https://metadata.naturalresources.wales/geonetwork/srv/api/records/NRW_DS116227) puts the data under the Open Government Licence, gives the credit line and names the [service](https://environment.data.gov.uk/wales/bathing-waters/profiles/) that the build reads. The service's own footer gives OGL v3.0 "except where otherwise stated". Its 114 names and 2026 grades are the same as in the [Welsh Government's list](https://www.gov.wales/2026-bathing-water-classifications-html). The build does not use the DataMapWales copy, which on that day still had the 2025 grades.

The Environment Agency's [bathing water page](https://environment.data.gov.uk/bwq/) gives OGL v3.0, checked on 23 December 2026. 740 of its samples are kept in `solent_bwq_samples_2021_2023.json`, with the licence and credit inside the file.

Both lists of bathing waters, with their 2026 grades, are kept in `bathing_waters_england.json` and `bathing_waters_wales.json` for builds that hold no newer copy. On 19 and 23 December 2026 the sources answered the hosted build with HTTP 429. The licence and credit are inside each file. Run `uv run csodata package-bathing-waters` to renew them when a new year's grades are out.

Hourly Open-Meteo rainfall for six points on the south coast, December 2020 to December 2023, is kept in `sector_rain_2020_2023.json.gz` under CC BY 4.0. The credit, a link and a note of the changes are inside the file.

OS Open Rivers is recorded in the code as OGL v3.0. Its own licence statement was not readable during this check.

## Can these be combined under CC BY-SA 4.0?

- **CC BY 4.0 sources:** yes, with credit.
- **OGL sources:** yes. The licence says it is compatible with CC BY 4.0.
- **Met Office radar:** yes. This also removes the question about labels such as `dry_day_ea`, which can sit in the main data files.
- **ODbL sources:** no. ODbL is not on the Creative Commons list of compatible licences, so keep ODbL databases separate.

**Shoreline mask** (`gb_land_100m.npz`): a database made from OpenStreetMap, so ODbL.

**River mouths** (`river_mouths_gb.json`): positions worked out from the shoreline mask, the Open Rivers Network and official estuary boundaries, so ODbL as well. The boundaries are OGL v3.0, from the Environment Agency and Natural Resources Wales. The open question about the Open Rivers Network licence applies to this file too.

**Plume files:** our reading is that these are a "Produced Work" under ODbL. They hold model results, not shoreline data for reuse. They can then carry CC BY-SA 4.0 with a notice that they contain OpenStreetMap information. The mask must stay available under ODbL, which it is in this repository.

## Archive

`archive.py` labels the dataset CC BY-SA 4.0 and puts a licence note in the zip. The project owner decided on 22 December 2026 that no archive is published until the licences are settled. The workflow does nothing, on GitHub or Zenodo, until the repository variable `DATA_LICENCES_CONFIRMED` is `true`. The workflow was also disabled on GitHub that day, so it must be enabled again too. Set it only when the unresolved table is clear, or when the affected files are left out.
