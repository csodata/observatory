# Coastal plume model (v2)

Evidence tier: **Modelled**. It serves question 3 in [purpose-and-audiences.md](purpose-and-audiences.md): "Which water body does it reach, and is that a bathing or shellfish water?"

Code: `src/csodata/analytics/coastal_plume.py`, `water_mask.py`, `marine_forcing.py`. Front end: `web/src/plumeField.ts`, `web/src/map.ts`.

## Why v2

Plumes in v1 drew over land for three reasons:

1. Each puff was drawn as a blurred circle of radius σ around a water centre. σ reaches about 2.5 km by 72 h, and merged puffs carried a σ as large as the merge bin (up to 12 km). Any puff within σ of the shore painted land.
2. Cumulative mode averaged puff positions in the browser, with no land check, so a centroid on a curved shore fell inland.
3. The shoreline was a generalised 1,316-vertex outline rasterised at 1 km. It classed Hayling Island as sea and Langstone Harbour and Southampton Water as land.

## Method

**Shoreline.** OpenStreetMap land polygons (osmdata.openstreetmap.de, ODbL) rasterised onto a 100 m OSGB36 grid. This matches the Carto basemap, which is drawn from the same data. Build it once:

```bash
uv run csodata build-water-mask /path/to/land-polygons-split-4326/land_polygons.shp
```

The mask ships in the package as `src/csodata/export/assets/gb_land_100m.npz` (about 0.7 MB, ODbL), so scheduled builds need no download. To refresh it from a newer OSM extract, run the command with `--package` and commit the file. A local rebuild in `data/cache/water_mask/` takes precedence over the packaged copy. Only if both are missing does the model fall back to the 1 km generalised coastline, and the export then reports `mask_source: generalised_coastline_1km`. A test fails if the packaged mask is missing.

Known limit: OSM draws the coastline across some estuary mouths and maps the upper tidal reaches as river water. The Thames above about Southend, for example, counts as land in the mask. There the [river transport model](river-model.md) carries the load to its mouth, and the coastal model takes over from there. River mouths are corrected against this mask (see [River mouths](river-model.md#river-mouths)).

**Missing islands.** The extract leaves out an island whose coastline is broken on the day it is made. Anglesey is absent from the 16 Dec 2026 extract, so until 22 Dec 2026 the model treated it as sea and could draw plumes over it. The live OSM coastline of Anglesey closes, and was last edited on 19 Dec 2026, so a break that has since been repaired is the likely cause. The packaged mask now takes Anglesey from a separate Overpass query for `natural=coastline`, added with `--islands`. This changed no cell outside Anglesey. `build-water-mask` now writes nothing if any of 24 checkpoints (`LAND_CHECKPOINTS`) falls in water, and a test holds the packaged mask to the same list.

```bash
uv run csodata build-water-mask land_polygons.shp --islands anglesey_coastline.json --package
```

**Forcing.** Tiers, best first, reported as `forcing_tier`:

| Tier | Source | Notes |
| --- | --- | --- |
| `amm15` | Met Office AMM15 via Copernicus Marine, dataset `cmems_mod_nws_phy-cur_anfc_1.5km-2D_PT1H-i` | 1.5 km, hourly, tides included. Archive from 4 Aug 2024. Needs a free Copernicus Marine account (`copernicusmarine login`, or the `COPERNICUSMARINE_SERVICE_USERNAME`/`_PASSWORD` variables) and `uv sync --extra marine`. Wind drift 1.5%. Cached per hour in `data/cache/amm15/` (int16 mm/s, 1.5 km OSGB grid, kept within 40 km of land); only hours not cached are downloaded, and an hour from the last two days is refetched once when its copy is a day old, so the analysis replaces the forecast. |
| `open_meteo` | Open-Meteo marine point currents on 0.25° cells | Coarse. Wind drift 3%. The synthetic tide is used only for hours with no current, so tides are no longer counted twice. |
| `synthetic` | M2 + S2 alongshore tide | Used offline or when no current data exists. |

**Transport.** Particles, 8 per source-hour, move in 15-minute substeps (RK2 advection) with a random walk of K_h = 12 m²/s. Within 500 m of land the cross-shore diffusivity ramps down to 10% at the waterline. Surf-zone alongshore exchange far exceeds cross-shore exchange (Grant et al. 2005). The Visser (1997) drift term stops particles piling up where diffusivity is low. A step that would cross land is reflected about the shore normal; if the reflection is blocked too, the particle stays put. This is standard practice in Lagrangian codes such as PyLag. Mass is conserved, and contacts are counted as `shoreline_contacts`.

**Field.** Particle mass is deposited on water cells and smoothed by no-flux diffusion: about 200 m for particles under 6 h old (100 m grid), about 600 m after (200 m grid). Flux only moves between adjacent water cells, so mass cannot cross a spit or peninsula. This is a barrier-aware density estimate in the sense of in-water path distance (Stachelek and Madden 2015), not a Euclidean kernel. Bathing and shellfish water exposure is read from the nearest water cell within 1 km.

**Export.** Three deflate-compressed files on a WGS84 grid (0.0015° × 0.0009°, about 100 m):

| File | Contents | Loaded |
| --- | --- | --- |
| `plume_field.bin` | JSON header, run-length cell indices per hour and window, persistent tracer | With the live map |
| `plume_field_bact.bin` | E. coli tracer for the same cells | When "E. coli (24 h)" is chosen |
| `plume_particles.bin` | Sampled particles per hour | When "Model particles" is switched on |

Values are 63 log-spaced levels over 2.5 decades (about 10% steps), stored as differences from the neighbouring cell because that compresses far better. The always-loaded timeline JSON keeps only the last hour's particles, for the hero image. A pixel is drawn only if its centre and all four corners fall in water cells that no shoreline passes through, so a drawn pixel never covers land. The cost is a gap of up to about 100 m between the plume and the shore, visible from about zoom 13. `land_cells_nonzero` must be 0. The browser sums hours for cumulative mode, and every addend is already masked. Values more than 2.5 decades below the run maximum are not exported. That matches the colour range, but cumulative mode slightly under-reads faint, persistent tails.

Measured on the 21 Dec 2026 lakehouse (704 sources, 73 hourly frames, Open-Meteo tier): `model-transport` took 179 s in total, `plume_field.bin` is 7.0 MB, and decoding it in the browser takes about 0.2 s. Rendering is limited to windows in view that have values, so a timeline step takes about 50 ms.

## Effect of the corrected river mouths

Run on the 21 Dec 2026 lakehouse for the 72 h to 19 Dec 2026, 13:00 GMT (AMM15 currents, `land_cells_nonzero` 0), twice before and twice after the correction with different random seeds. Values are the 72 h exposure index at the water's nearest cell.

| Water | Before | After |
| --- | --- | --- |
| Formby | 0.24, 0.20 | 3.63, 3.43 |
| Blackpool (four beaches) | 0.46, 0.48 | 2.05, 1.99 |
| Spittal | 0.27, 0.31 | 2.05, 1.96 |
| Southampton Water and central Solent | 1.34, 1.50 | 4.67, 4.11 |
| Sandy Bay, Exmouth | 2.06, 2.41 | 1.26, 1.36 |
| Exmouth | 0.59, 0.61 | 0.62, 0.68 |

Of 183 waters listed in all four runs, 16 changed by more than 25% beyond both seeds. Exmouth did not. Its index point lies inside the estuary beside two overflows that dominate it, so the river's share only rose from 0% to 7%. A separate test with a steady release and no wind gave a much larger rise off Exmouth beach itself.

## Scheduled builds

The 15-minute rebuild (`.github/workflows/pages.yml`, chained after `poll.yml`) needs nothing outside git for the plume model:

- **Shoreline:** the packaged mask in `src/csodata/export/assets/`. The OSM shapefile is only needed to refresh it.
- **Currents:** with the repository secrets `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`, the build uses AMM15. It restores `data/cache/amm15` from the Actions cache, downloads only hours it lacks, and saves at most one cache entry per UTC hour. Without the secrets it falls back to Open-Meteo, and the map and glossary name the tier.
- **Failures:** if `model-transport` fails, the run shows a warning annotation and the site deploys without updated transport layers. The front end hides plume layers when the files are missing.

## Open questions

- The constant K_h = 12 m²/s is kept from v1. A scale-dependent law (Okubo 1971 diffusion diagrams) would spread young plumes less and old ones more. Check the published fit coefficients against the paper before adopting it.
- The 10% cross-shore factor and 500 m nearshore width are screening choices. Phase 2 should calibrate them.

## Phase 2: validation against EA bathing-water samples

This is a separate piece of work. It replaces "not yet checked against samples" with measured skill.

1. **Ingest samples.** Read the endpoint docs at https://environment.data.gov.uk/bwq/ and confirm field names, censored values ("<10") and abnormal-situation flags against one real response. Add `fetch_ea_bwq_samples` next to `fetch_ea_bathing_waters`. Store results as `EnvMeasurement` rows (`provider="ea_bwq"`, `station_id=eubwid`, parameters `e_coli_cfu_100ml` and `intestinal_enterococci_cfu_100ml`), with the censor flag and abnormal flag in `meta_json`. Add `csodata ingest-bwq-samples --years`, idempotent, with `--offline`.
2. **Hindcast.** Add `csodata plume-hindcast --start --end`. It writes hourly exposure at bathing-water points only, into `plume_hindcast` with `model_version` = git SHA + parameter hash. Limit each company to dates with timed event data. AMM15 covers seasons from 2025.
3. **Pair.** For each sample at t, take exposure at t, the max over t−24 h..t and the mean over t−48 h..t. Add 24/48 h rainfall and tide state as covariates. Score abnormal-situation samples separately.
4. **Pre-register metrics** in `docs/design/plume-validation.md` before scoring: Spearman ρ (censoring handled by rank or Tobit), ROC AUC, hit rate, false-alarm rate and Brier for single-sample exceedance. Take thresholds from the Bathing Water Regulations 2013 and cite the clause. Baselines: rainfall-only logistic; "any CSO within 5 km discharging in the last 24 h"; the v1 model. Calibrate on one season and score on another, and also leave one region out.
5. **Report and gate.** Export `plume_validation.json` and add a methods section. The layer keeps the "screening estimate" caveat unless v2 beats both simple baselines on held-out data. List sites with high samples but no modelled exposure as known failure modes, naming unmodelled sources.
6. **Tests.** Censored-value parsing, idempotent re-ingest, window pairing, and metric functions on synthetic data.

## References

- Grant, S. B., et al. (2005). Surf zone entrainment, along-shore transport, and human health implications of pollution from tidal outlets. *JGR Oceans*.
- Visser, A. W. (1997). Using random walk models to simulate the vertical distribution of particles in a turbulent water column. *Marine Ecology Progress Series* 158, 275–281.
- Okubo, A. (1971). Oceanic diffusion diagrams. *Deep-Sea Research* 18, 789–802.
- Stachelek, J., and Madden, C. J. (2015). Application of inverse path distance weighting for high-density spatial mapping of coastal water quality patterns. *IJGIS*.
- Onink, V., et al. (2021). Global simulations of marine plastic transport show plastic trapping in coastal zones. *Environmental Research Letters* 16, 064053.
- PyLag documentation, "Beaching" cookbook (restore or reflect at land boundaries).
- Copernicus Marine product NWSHELF_ANALYSISFORECAST_PHY_004_013, DOI 10.48670/moi-00054.
