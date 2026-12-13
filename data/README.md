# Local source data (not committed)

Keep the original archives outside Git. Drop the original downloads here and run from the repository root:

```sh
uv sync --extra acquire
uv run python scripts/prepare_data.py --swiss-terrain
```

The command extracts missing Natural Earth layers, discovers or extracts HydroSHEDS FileGDBs, builds the GHSL CSV and validates inputs. It skips existing prepared files and preserves raw archives. It accepts nested `.gdb` wrappers; the renderer uses Pyogrio/OpenFileGDB and verifies the required attributes. If a geodatabase is incomplete or there are multiple candidate databases, the script reports the error rather than overwriting them.

For new installations, `--download` fetches missing core inputs from the publishers. Use `--swiss-terrain` for the optional Swiss DEM and global ESA raster. Downloads stream into `.partial` files and are renamed when complete; interrupted downloads restart rather than resume. Download endpoints and source licensing terms are documented in the script and `docs/SOURCES.md`; no remote downloads are required for an existing complete dataset. Regional Overture and GeoNames extracts remain optional separate downloads.

Expected layout: Extract the Natural Earth 1:10m vector layers and the relief-only `NE1_HR_LC_SR.tif` into `data/ne_data/` (flat directory, shapefile sidecars together). The batch driver expects:

```
data/
  ne_data/ne_10m_admin_0_countries.shp
  ne_data/NE1_HR_LC_SR.tif
  ne_data/... other shapefiles and sidecars ...
  ghsl_urban_centres_2025.csv
  hydro_data/hydrolakes/HydroLAKES_polys_v10.gdb/
  hydro_data/hydrorivers/HydroRIVERS_v10.gdb/
  COP90_50tiles.zip
  ESA-CCI-LULC-300m-P1Y-2022-v2.1.1.tif
```

The Swiss tile ZIP is optional; the ESA land-cover TIFF is used by adaptive terrain for all countries. Other country-specific paths can be supplied to the single-country CLI. The renderer expects a ZIP containing original COP90 tile TIFFs named `Copernicus_DSM_30_N..._DEM.tif`, not a merged mosaic. `scripts/download_swiss_terrain.py` writes `cop90_tiles.zip` plus a cropped ESA TIFF; the supplied bounding box must cover the actual preprocessing extent (the original Swiss 50-tile extract covers it). Keep the original global ESA TIFF if available. A regional crop has not been end-to-end tested.

Additional optional inputs: GeoNames `cities500.zip`, `countryInfo.txt`, country gazetteers (`CH.zip`, `IT.zip`), filtered Overture water extracts, and the original GHSL statistics archive. Use `uv run python scripts/extract_ghsl_2025.py INPUT.zip data/ghsl_urban_centres_2025.csv` for the supplied R2025A v1.1 workbook layout. See `docs/SOURCES.md` for provenance and license considerations.

Adaptive terrain uses the global ESA raster and downloads elevation tiles into `data/dem/etopo15/`, `data/dem/glo90/`, or `data/dem/glo30/` on demand. `COP90_50tiles.zip` is optional and reused where its tiles overlap a frame. The tile cache should remain untracked. `atlas.py render --offline` does not download any terrain.
