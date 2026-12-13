# Country editorial review protocol

Review **before** generating production cards. This is a human/model editorial checkpoint, not an automatic claim of geographical completeness.

## Inputs
- `feature_candidates.json`: all candidates surviving geographic filters, with source rankings, city populations, coordinates and IDs.
- `selection.json`: default proposed selection. Do not mutate it during review.
- `placement.json`: actual placement from the preflight. Check map preview as well.
- Country sources: GHSL for standardized urban-centre estimates; GeoNames for additional settlement locations; Natural Earth for boundaries and named geography; HydroSHEDS for water geometry and importance. Consult independent geographic sources for missing or disputed facts.

## Review checklist
1. Political geography: verify capital(s), largest city under the **declared** population methodology, land neighbors, visible maritime neighbors, disputed boundaries and territory framing. Distinguish missing geometry from a label collision.
2. Cities: retain capitals and the largest GHSL urban centre; check geographic coverage, regional capitals, ports, historical significance and unusual GHSL cluster names. Avoid treating a suburb or cluster label as the conventional name of a larger city unless a source establishes that relationship. Prefer recognizable, concise English or local conventional names. Do not equate urban-centre and municipal populations.
3. Physical geography: identify defining rivers, lakes, mountain ranges, islands, deserts, straits and peaks. Prioritize connections to cities and other features, not raw size alone. Check whether absent candidates actually exist in the unfiltered named source layers.
4. Human geography: look for disconnected cities, transport corridors, excessively dense roads, and underrepresented regions. Record needed new data rather than inventing geometry.
5. Cartography: inspect the actual reveal map. Check for overlaps, ambiguous leader lines, clipped labels and excessive density. Preserve identical city symbols and base layers on both sides.
6. Provenance: each edit must include reason and source; supplemental geometries must be actual source geometries in WGS84 (GeoJSON longitude, latitude). Use a stable ID for a supplemental city. Never invent a river course. A station-matched local river reach is not a verified full named river. If geometry cannot be resolved, report it under `unresolved`.

## Machine-readable output
Create `editorial.json` in the country cache, conforming to `editorial_schema.json`. For changes to existing candidates, reference exact IDs from the preflight. `select: false` removes a selected candidate; `select: true` explicitly requests placement. A `name` changes only the displayed label. The base selection remains available for comparison. Supplemental physical geometry may be a point, polygon or (for rivers) LineString; `draw_line` explicitly adds a source line to both base sides. Supplemental settlements use their source population definition, which must be recorded. Existing capital and largest-city markers are protected; their correction is a separate verified data task. The renderer rejects missing IDs and invalid/out-of-frame additions.

## Review completion
Re-render, inspect output and read `placement.json`: `unplaced_requested`, `unplaced_neighbors`, `city_collisions` and `omitted_candidates`. A zero count means layout checks passed, not that geographic facts were independently audited. If anything remains unresolved, record the issue, evidence needed and priority. Do not certify production readiness until political, population, geometry and visual review are complete.
