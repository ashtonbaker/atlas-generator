# Working on Atlas Generator

- Use `uv run` and the project dependency declarations; do not use pip or introduce another environment manager. Run `uv run python -m unittest discover -s tests -v` before committing.
- Preserve the paper-atlas aesthetic, natural land-cover hues, subtle bathymetry, blue coastlines, muted neighboring territory, and fine road hierarchy.
- Front/reveal must have identical extent, city symbols and base linework. The reveal adds labels and currently reveal-only peak symbols. Successfully labeled study rivers receive the default 1.15 pt stroke on both sides. Do not label the front with geographic names.
- Keep geographic preprocessing, editorial review and rendering independent. Never invent missing geography or silently equate GHSL urban-centre populations with municipal or metro populations. Track uncertainty in candidate and placement records; include source and rationale for each editorial correction.
- Preserve cache schema compatibility or deliberately version it. Hash and validate caches, use atomic output writes, and invalidate shared base-map images when geometry or relevant style changes.
- Large input data, downloaded caches, rendered maps and derived third-party geometry remain local, not in Git. See `docs/SOURCES.md` before redistribution. No software license has been chosen.
- Read `docs/REVIEW_PROTOCOL.md` and `docs/ROADMAP.md` before changing feature selection or adding new datasets. Switzerland and Italy are the current enriched demo countries; the ten-country batch is a test set, not an exhaustive factual audit.
