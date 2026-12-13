# Atlas Generator

A programmatic physical atlas for learning countries, cities, rivers and their surrounding geography. Traditional paper-atlas styling: natural terrain colors, shaded relief, muted bathymetry, fine blue coastlines, road hierarchy and selected study rivers. Each country has an unlabeled question plate and a labeled reveal plate sharing the same cartographic base.

**Status:** working research prototype (v11 renderer). Ten countries have been tested; Switzerland and Italy have additional water-name enrichment. This is not yet a complete global atlas or an importable Anki deck.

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

Place downloaded archives or extracted geodatabases in `data/`. Prepare and validate them (no network access unless requested):

```sh
uv sync --extra acquire
uv run python scripts/prepare_data.py --swiss-terrain
```

For a fresh setup, opt into downloading missing core resources with `uv run python scripts/prepare_data.py --download`. Add `--swiss-terrain` to also acquire the Swiss high-resolution inputs. This can require several GB of disk space and network traffic. Read [data sources and licenses](docs/SOURCES.md) first. Water-name extracts and regional gazetteers remain separate optional steps. See [data/README.md](data/README.md) for details.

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
