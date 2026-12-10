# Flood-risk screening: water assets in the 1% annual chance floodplain

**Question.** Which water and sewer assets in Hampden County, Massachusetts fall inside
FEMA's 1% annual chance floodplain?

Hampden County is where Springfield is. I spent four years at the Springfield Water and
Sewer Commission, two of them inspecting installations in the field. This project asks
the first question a resilience study of a water system would ask, using public federal
flood data and an open-source geospatial stack.

**Data.**
- **Flood zones:** FEMA National Flood Hazard Layer (NFHL), flood hazard areas
  (`S_FLD_HAZ_AR`: `FLD_ZONE`, `ZONE_SUBTY`, `STATIC_BFE`), as served by MassGIS.
  This is public federal data. The pipeline pulls it on every CI run and records the
  source URL, the query and the retrieval time in `provenance.json`.
- **Assets:** the water and sewer assets are **synthetic**. Hydrants, valves and water
  mains are generated at random inside the study area from a fixed seed (20261209), so
  every run reproduces. No real utility data is used anywhere.

## Pipeline

| Stage | Tool | What it proves |
|---|---|---|
| Ingest | REST query, object IDs fetched in chunks | Every listed feature arrives, or the run stops |
| Validate and repair | GeoPandas, Shapely `make_valid` | Invalid geometries in, zero out, no rows lost |
| Reproject | EPSG:4269 to EPSG:26986 (NAD83 / Massachusetts Mainland, metres) | Input is checked to really be degrees before reprojecting; output CRS is asserted |
| Screen | `geopandas.sjoin` against zones A and AE | Count and percentage of each asset type in the floodplain |
| Repeat in SQL | PostGIS, GiST indexes, `ST_Intersects` | The database gets the same counts as GeoPandas, or the run fails |
| Rasterize | Rasterio, 10 m grid | Cloud Optimized GeoTIFF, 512 × 512 tiles, internal overviews, `rio-cogeo` validation |
| Vector output | GeoParquet | Flood zones and screened assets, CRS preserved |
| Catalog | PySTAC | A STAC catalog describing the outputs, validated against the STAC schemas in CI |
| Store | Azure Blob Storage, Terraform in `infra/flood-storage/` | Private container, no account keys, reads by short-lived user delegation SAS |

## Running it

```bash
docker build -t floodrisk flood/
docker run --rm --entrypoint python floodrisk -m pytest -q tests     # offline tests
docker run --rm -v "$PWD/flood/data:/app/data" floodrisk --pull     # needs network
```

`--postgis postgresql+psycopg2://...` adds the SQL repeat of the join.

CI (`.github/workflows/flood.yml`) builds the image, runs the tests in it, runs the
pipeline in it against FEMA's live service with PostGIS as a service container,
validates the STAC catalog and uploads the outputs.

## Tests

- Geometry validity before and after repair, with row counts preserved
- CRS asserted after reprojection
- **A deliberate break:** projected metres labelled as NAD83 degrees are refused
- Assets and zones in different CRSs are refused at the join
- The screening result is identical for a fixed seed
- The COG passes `rio-cogeo validate`, and a plain striped GeoTIFF fails it
- A full run writes GeoParquet and a STAC catalog whose links resolve

## Same gates as everything else

The five required security gates on this repository scan this project too. Gate 2
runs Checkov and my own OPA policies on the Terraform, Gate 3 runs Semgrep on the
Python, and Gate 4 runs Trivy on the pinned dependencies.

## Limitations

- FEMA flood zones are regulatory boundaries, not a hydraulic model. Being inside zone
  A or AE means an asset sits in the mapped 1% annual chance floodplain. It says nothing
  about depth, velocity or the asset's own elevation.
- The asset locations are synthetic, so the counts describe this method, not any real
  water system.
- The study area is the extent of the county's NFHL features, not a surveyed county
  boundary.
- This is a screening check, the step before an engineering study.

## AI assistance

Built with an AI coding assistant, like everything else on this site.
