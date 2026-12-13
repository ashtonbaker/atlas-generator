# Sources and provenance

The repository contains code and configuration, not redistributed source datasets. Keep acquisition dates, release IDs, archive checksums and license notes alongside your local data. Cache manifests identify source paths and hash the generated assets, but do not yet hash all original inputs.

| Layer | Source / version used in prototypes | Link |
|---|---|---|
| Basemap and boundaries | Natural Earth 1:10m vectors, Natural Earth I shaded relief | https://www.naturalearthdata.com/ |
| Water geometry | HydroLAKES v1.0; HydroRIVERS v1.0 | https://www.hydrosheds.org/ |
| Urban populations | GHS-WUP-MTUC R2025A v1.1, reference year 2025 | https://human-settlement.emergency.copernicus.eu/GHSWUPDownload.php |
| Supplemental geography | GeoNames country gazetteers and cities500 | https://download.geonames.org/export/dump/ |
| DEM | Copernicus GLO-90 via OpenTopography mirror | https://registry.opendata.aws/copernicus-dem/ |
| Land cover | ESA CCI 2022, 300m, v2.1.1 | https://data.naturalcapitalalliance.stanford.edu/ |
| Water names | Overture base/water, downloader default 2026-11-18.0 | https://docs.overturemaps.org/ |

Natural Earth is public domain. Overture water features derived from OpenStreetMap require appropriate attribution and compliance with applicable ODbL terms; see https://www.openstreetmap.org/copyright and https://docs.overturemaps.org/attribution/. GeoNames requires attribution. Consult the respective source terms for HydroSHEDS, GHSL and the terrain rasters before publishing derived databases or maps. The optional local demo caches include derived source geometry and are deliberately not part of Git. No software license has been selected; a public code license should be an explicit project-owner decision.
