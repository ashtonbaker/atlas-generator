# Atlas Generator

A programmatic physical atlas for learning countries, cities, rivers and their surrounding geography. Traditional paper-atlas styling: natural terrain colors, shaded relief, muted bathymetry, fine blue coastlines, road hierarchy and selected study rivers. Each country has an unlabeled question plate and a labeled reveal plate sharing the same cartographic base.

**Status:** working research prototype (v11 renderer). Ten countries have been tested; Switzerland and Italy have additional water-name enrichment. The default world corpus can now be exported as an Anki deck; geographical review remains incomplete.

## Global baseline (v0.2 development)

```sh
uv sync --extra acquire
uv run atlas.py setup --download
uv run atlas.py render
```

`render` discovers 193 UN members and two observer states from the installed Natural Earth boundaries and renders a draft question/reveal pair for each. The full scope needs a complete end-to-end validation run; this is not a reviewed atlas. No per-country configuration is needed. Use `--only CHE ITA`, `--workers 2`, `--list`, `--rebuild`, or `--extra TWN KOS`. `--failed` retries incomplete or stale work (the same incremental behavior as normal render). Adaptive terrain is now the default; `--offline` or `--natural-earth-terrain` suppresses terrain downloads. `--width` controls preprocessing raster resolution, not the current 1600-pixel export width.

Completion receipts and cache checksums allow restart after interruption. `reports/coverage.json` is updated after every completed country, with missing city markers, population-source fallback, framing flags, label placement and errors; contact sheets are written after the run. Subset runs write separate `coverage-subset.json`. Source fingerprints use paths, sizes and modification times; output receipts use SHA-256. `--rebuild` forces regeneration. Legacy `pipeline/batch_render.py` remains available for ten-country experiments and demo caches.

Persistent overrides live at `editorial/CHE.json` etc. Existing cache `editorial.json` files are migrated on first global render; if an override cannot be applied after rebuilding, the draft is rendered without it and the error is recorded. Review licenses before committing sourced geometries. Country scope and boundary IDs are not political endorsements. Principal geographic clusters are framed by default, with omitted components and antimeridian crossings flagged; insets, wrap-aware linework and complete territorial coverage remain future work. GHSL counts describe urban centers **within the map frame**; Natural Earth fallbacks have different population definitions. An absent source city produces a map with no city markers, not an invented location.

## Quick start

Install [uv](https://docs.astral.sh/uv/). On macOS: `brew install uv`.

```sh
uv sync --extra acquire
uv run python -m unittest discover -s tests -v
```

The repository does not contain the multi-gigabyte GIS data. For a quick smoke test with the separate local demo-assets archive, unzip it in the repository root; it creates `cache/CHE/` and `cache/ITA/`. No raw GIS sources are required to render those cached plates:

```sh
uv run python pipeline/batch_render.py --stage render \
  --only CHE ITA --cache-dir cache --out maps --style config/style.json
```

Open `maps/ITA/ITA_dense_front.png` and `maps/ITA/ITA_dense_back.png`. `placement.json` records what the label placer actually included, missed and emphasized. `--only CHE ITA` can be replaced with other country codes when their caches are available.

## Rebuild from original data

Place your downloaded archives or extracted geodatabases in `data/`. Prepare and validate them (no network access unless requested):

```sh
uv sync --extra acquire
uv run python scripts/prepare_data.py
```

For a fresh setup, opt into downloading missing core resources with `uv run python scripts/prepare_data.py --download`. The render command acquires scale-appropriate elevation tiles as needed, using global ESA land cover. This can require several GB of disk space and network traffic. Read [data sources and licenses](docs/SOURCES.md) first. Water-name extracts and other regional gazetteers remain separate optional acquisition steps. See [data/README.md](data/README.md) for details.

Then:

```sh
uv run python pipeline/batch_render.py --input-root data \
  --cache-dir cache --out maps --only ITA --stage preprocess
```

Preprocessing performs spatial queries, projection, scale-aware simplification, terrain generation, ranking and candidate selection. It writes a checksummed cache and review JSON files. Review before rendering. To build all configured test countries, remove `--only ITA`; use `--workers 2` for parallel jobs. `--rebuild` explicitly regenerates caches; preserve and revalidate editorial files if the source geometry or IDs change.

## Editorial workflow

1. Preprocess: inspect `cache/ITA/feature_candidates.json`, `selection.json` and `placement.json`.
2. Optional enrichment: fetch named water and match it to cached HydroSHEDS features.
3. Review: verify geography, write `editorial.json` with provenance and reasons. Existing selection can be amended, and missing sourced geometries added. See [review protocol](docs/REVIEW_PROTOCOL.md) and [schema](config/editorial_schema.json).
4. Render and inspect the resulting map and placement report. Zero placement failures do not establish geographical completeness.

Example water enrichment (the existing Italian demo cache already contains the reviewed names):

```sh
uv run python scripts/download_atlas_overture.py \
  --bbox 6 35 19 48 --out data/italy-water.geojson.gz
uv run python pipeline/enrich_names.py --cache cache/ITA \
  --countries data/ne_data/ne_10m_admin_0_countries.shp \
  --water data/italy-water.geojson.gz --out review/ITA
```

`review_italy_names.py` and `review_swiss_names.py` are **country-specific** examples that apply reviewed candidates to an existing editorial cache in a separate output directory; they are not an automatic worldwide reviewer. `build_review_examples.py` recreates the earlier ten-country editorial examples from original data and caches. Check `--help` for the required inputs.

To render a single edited cache:

```sh
uv run python pipeline/render_country_from_cache.py \
  --cache cache/ITA --out maps/ITA --style config/style.json
```

Use `study_river_width` to tune the learning river stroke. Default 1.15 pt in the existing blue. The renderer automatically emphasizes successfully placed river labels on both sides of the card; name matches may represent only a partial river course.

## Layout

```
pipeline/      preprocessing, cached rendering, terrain, name matching, review
scripts/       source-data acquisition and extraction utilities
config/        ten-country sample configuration, style and review schema
docs/          workflow, provenance, limitations and roadmap
tests/         offline synthetic tests
.github/       CI workflow
data/          local inputs (ignored)
cache/         generated geographic assets (ignored)
maps/          rendered cards (ignored)
```

## Development and limitations

The existing renderer is intentionally preserved rather than rewritten. The package is currently a script-based uv project, not a published Python library. Use `uv run` for all commands. Dependency constraints are declared; run `uv lock` and commit `uv.lock` after resolving dependencies on an internet-connected machine if no lockfile is present. A fresh dependency installation and GitHub Actions execution have not been verified in the original sandbox.

Population means GHSL contiguous urban centres, not municipality or metropolitan area; supplemental GeoNames figures may differ. River conflation is provisional; some source names and geometry need editorial correction. High-resolution terrain is currently demonstrated only in Switzerland. Global framing and disputed borders require additional work. See [roadmap](docs/ROADMAP.md) and [data sources](docs/SOURCES.md). Do not publish derived caches or cards without verifying applicable source licenses and attribution.

## Adaptive terrain (global default)

`uv run atlas.py render --workers 4` calculates ground metres per output pixel from each projected frame, chooses the coarsest elevation grid satisfying the 2.5× target (ETOPO 15 arcsec, Copernicus GLO-90, or GLO-30), and downloads required tiles on demand into `data/dem/`. Existing Swiss COP90 ZIP tiles are reused. No separate country setting is required. First-run downloads can be several GB or more. `--offline` never downloads; `--natural-earth-terrain` explicitly uses the coarse baseline. `--terrain-oversampling 2` overrides the configured factor.

Shading is calculated on a bounded oversampled grid and averaged to the final map resolution; the global ESA land-cover raster supplies colors. Public GLO-30 gaps can use GLO-90, and missing land coverage can use ETOPO. If acquisition or coverage fails, the existing Natural Earth raster is used and the manifest/coverage report records the fallback, including whether an online rerun should retry. The working grid is capped at approximately 10 million cells per worker (never below output size); use fewer workers on memory-limited machines. Source spacing is nominal, not effective terrain accuracy, and the finest available data can miss the target for microstates.

DEM tiles are acquired lazily with a shared persistent cache rather than a separate world-wide predownload. The old Swiss flag is accepted for compatibility but no longer needed. Source URLs and licensing: [NOAA ETOPO](https://www.ncei.noaa.gov/products/etopo-global-relief-model) and [Copernicus DEM](https://registry.opendata.aws/copernicus-dem/).

## Export an Anki deck

After a successful full render, run from the repository root:

```sh
uv run atlas.py export
```

The output is `exports/world-atlas.apkg`. The exporter reads `reports/registry.json` and the completed front/reveal PNG pairs in `maps/`. It checks map hashes against their completion receipts and aborts if a requested pair is missing or damaged, leaving any previous deck intact. No GIS data or render step is required. The default registry covers 195 states; configured extras are included if present in the full registry. For a subset:

```sh
uv run atlas.py export --only CHE ITA --output exports/test.apkg
# If you have only rendered a subset, add --registry reports/registry-subset.json.
# For a smaller deck, convert media to high-quality JPEG (original maps untouched).
uv run atlas.py export --jpeg-quality 94
```

One note and one country-identification card per country. The question shows only the unlabeled plate; the answer shows the labeled plate and the country name. Map credits are available on the back. Original PNG media are embedded at full resolution by default, which can produce a large package. Use `--allow-partial` only if you deliberately want to omit invalid/missing pairs. The exporter does not change your maps.

Import the .apkg via Anki Desktop's File > Import. Future exports use a fixed deck ID, note type ID and ISO-based GUID, plus content-addressed image names. Keep the note type and its fields unchanged; when reimporting, select update existing notes and do not import learning progress. Anki's import settings and local modifications affect whether notes are updated. Old unreferenced images may remain in the media collection. See [Anki's packaged deck import documentation](https://docs.ankiweb.net/importing/packaged-decks.html). The export uses genanki; the first `uv run` after upgrading resolves that dependency and updates `uv.lock`. Do not commit generated deck packages or redistribute maps before reviewing all applicable data terms.
