# Roadmap

## v0.2 Global baseline

- [x] Unified `uv run atlas.py render` entry point; default 195-state registry
- [x] Incremental completion receipts and per-country error reporting
- [x] Persistent editorial directory and migration of legacy cache edits
- [x] Coverage JSON and paginated contact sheets
- [x] Fallback city selection, empty city tables and bounded map aspect ratios
- [ ] Complete a successful all-country render at default resolution
- [ ] Verify geographic framing, antimeridian geometry and insets; address flagged omissions
- [ ] Validate real-world editorial migration across rebuilds and revalidate stale candidate IDs

## Subsequent data and cartography work

- [x] Natural Earth atlas rendering, shaded relief, bathymetry and roads
- [x] HydroSHEDS linework and GHSL city selection
- [x] Separate geographic caches, editorial corrections and placement QA
- [x] Overture water-name enrichment tested on Switzerland and Italy
- [x] Thicker study rivers shared by both sides of a card
- [ ] Normalize conventional city names; validate capital(s) and largest urban centres
- [ ] Improve river matching (aliases, direction, exclusive reach assignment and network continuity)
- [ ] Add global GeoNames geographic-name indexing and peak importance
- [ ] Add global ETOPO terrain and automatic regional resolution switching
- [ ] Acquire and generalize Overture road data
- [ ] Add antimeridian, microstate, disputed-boundary and overseas-territory policies
- [ ] Consolidate review scripts into a general review CLI; track approved editorial data separately from generated caches
- [ ] Improve cache invalidation with source checksums and schema migrations
- [x] Add Anki note/export packaging and source attribution in the card template
- [ ] Verify a full-world package import/reimport and learning-history preservation in Anki Desktop
- [ ] Complete geographical and visual review across the full country set
