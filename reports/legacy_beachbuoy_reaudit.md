# Forensic Re-Audit of `csodata/tools` (Beachbuoy 2020–2023 Archive)

Generated automatically by `csodata reaudit-legacy` from the normalized `csodata` v2 lakehouse.

## 1. Key Discrepancies Uncovered

- **Deduplicated physical spill events:** `21,022` (from `21,025` raw rows; `3` pagination-drift duplicate `eventId`s removed).
- **Receptor-impact normalization (`historicSpillsList`):** `32,680` bathing-water receptor rows separated into `event_receptors`.
- **Original `CSO-all-meta.json` `minutesSum`:** `7,870,427` min (summed `historicSpillsList` durations, inflating Genuine outfall minutes by **+46.84%** over the true `5,352,712` Genuine outfall minutes while dropping `5,689` `Not Genuine` & non-impacting events).
- **True deduplicated outfall minutes:** `6,340,027` total (`5,352,712` Genuine, `980,991` Not Genuine, `6,324` Under Review).
- **Outfalls with 100% `Not Genuine` alarms (0 Genuine):** `13` outfalls.
- **Corrected UK local clock (`Europe/London`) Genuine `<24h` peak:** Onset peak at **0900** (`1,020` starts), active-minutes peak at **1000** (`145,633` min).

## 2. Status Breakdown (Deduplicated Outfall Level)

| Status | Events | Total Minutes | Mean (min) | Max (min) | Ongoing Truncated | Year-End Clipped | <=0 min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Genuine | 18,710 | 5,352,712 | 286.1 | 63,536 | 1 | 38 | 0 |
| Not Genuine | 1,750 | 980,991 | 560.6 | 62,037 | 11 | 0 | 23 |
| Under Review | 562 | 6,324 | 11.2 | 2,383 | 0 | 0 | 0 |

## 3. Outfalls with 100% False Alarms (`Not Genuine` only)

| Outfall | Not Genuine Events | Not Genuine Minutes |
| --- | ---: | ---: |
| ALBION GROYNE BRIGHTON | 13 | 1,163 |
| FOADS HILL CLIFFS END | 9 | 696 |
| SHOREHAM NO2 | 2 | 332 |
| BLACK ROCK MARINE DRIVE BRIGHTON | 4 | 190 |
| CINQUE PORTS WAY HASTINGS NO1 | 1 | 185 |
| VILLAGE ROAD ALVERSTOKE | 1 | 161 |
| EASTBOURNE NO.3 | 1 | 126 |
| FRIARS WALK BARTON ON SEA | 1 | 106 |
| HURST POINT VIEW TOTLAND | 1 | 67 |
| MARINE TERRACE MARGATE | 1 | 47 |
| ST MILDREDS BAY | 1 | 15 |
| SUNNYFIELD ROAD BARTON ON SEA | 1 | 14 |
| ROEDEAN CLOSE BEXHILL | 1 | 0 |
