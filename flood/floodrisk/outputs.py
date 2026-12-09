"""Cloud-native outputs: a Cloud Optimized GeoTIFF, GeoParquet, a STAC catalog, and the
same screening done in PostGIS so the result does not depend on Python alone."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pystac
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rio_cogeo.cogeo import cog_translate, cog_validate
from rio_cogeo.profiles import cog_profiles

from .process import FLOODPLAIN_ZONES, StageError

CELL = 10.0  # metres


def write_cog(zones: gpd.GeoDataFrame, out: Path, cell: float = CELL) -> dict:
    """Burn the floodplain (1) and the rest of the mapped area (0) to a grid, then
    rewrite it as a tiled COG with internal overviews and check it with rio-cogeo."""
    x0, y0, x1, y1 = zones.total_bounds
    width, height = int(np.ceil((x1 - x0) / cell)), int(np.ceil((y1 - y0) / cell))
    transform = from_origin(x0, y1, cell, cell)
    zone = zones["FLD_ZONE"].astype(str).str.strip().str.upper()
    shapes = [(g, 1 if z in FLOODPLAIN_ZONES else 0) for g, z in zip(zones.geometry, zone)]
    grid = rasterize(shapes, out_shape=(height, width), transform=transform, fill=255, dtype="uint8")

    tmp = out.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", driver="GTiff", width=width, height=height, count=1,
                       dtype="uint8", crs=zones.crs, transform=transform, nodata=255) as dst:
        dst.write(grid, 1)
        dst.update_tags(1, VALUES="1=1% annual chance floodplain (A, AE); 0=other mapped zone; 255=not mapped")
    cog_translate(tmp, out, cog_profiles.get("deflate"), overview_resampling="nearest", quiet=True)
    tmp.unlink()

    valid, errors, warnings = cog_validate(out)
    if not valid:
        raise StageError(f"rio-cogeo says {out.name} is not a valid COG: {errors}")
    with rasterio.open(out) as src:
        info = {"width": src.width, "height": src.height, "cell_m": cell,
                "block": list(src.block_shapes[0]), "overviews": src.overviews(1),
                "crs": src.crs.to_string(), "cog_valid": valid, "cog_warnings": warnings,
                "floodplain_cells": int((grid == 1).sum())}
    return info


def to_postgis_and_join(zones: gpd.GeoDataFrame, assets: gpd.GeoDataFrame, url: str) -> dict:
    """Load both layers, index them, and repeat the screening in SQL."""
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    with eng.begin() as con:
        con.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    zones[["FLD_ZONE", "geometry"]].rename(columns={"FLD_ZONE": "fld_zone"}).to_postgis(
        "flood_zones", eng, if_exists="replace")
    assets[["asset_id", "asset_type", "geometry"]].to_postgis("assets", eng, if_exists="replace")
    with eng.begin() as con:
        con.execute(text("CREATE INDEX IF NOT EXISTS flood_zones_gix ON flood_zones USING GIST (geometry)"))
        con.execute(text("CREATE INDEX IF NOT EXISTS assets_gix ON assets USING GIST (geometry)"))
        con.execute(text("ANALYZE flood_zones; ANALYZE assets"))
        # The query is a fixed literal; nothing from outside the program reaches it.
        rows = [dict(r._mapping) for r in con.execute(text("""
            SELECT a.asset_type, count(*) AS total,
                   count(*) FILTER (WHERE EXISTS (
                       SELECT 1 FROM flood_zones z
                       WHERE z.fld_zone IN ('A', 'AE') AND ST_Intersects(a.geometry, z.geometry))) AS in_floodplain
            FROM assets a GROUP BY a.asset_type ORDER BY a.asset_type"""))]
        srid = con.execute(text("SELECT Find_SRID('public', 'flood_zones', 'geometry')")).scalar()
        # Same query under EXPLAIN, to show the planner uses the GiST index.
        plan = "\n".join(r[0] for r in con.execute(text("""
            EXPLAIN SELECT a.asset_type, count(*) FILTER (WHERE EXISTS (
                SELECT 1 FROM flood_zones z
                WHERE z.fld_zone IN ('A', 'AE') AND ST_Intersects(a.geometry, z.geometry)))
            FROM assets a GROUP BY a.asset_type""")))
    return {"by_type": rows, "srid": srid, "uses_gist_index": "gix" in plan, "plan": plan}


def write_stac(out_dir: Path, zones: gpd.GeoDataFrame, provenance: dict, files: list[Path]) -> Path:
    bbox = [round(v, 5) for v in zones.to_crs("EPSG:4326").total_bounds.tolist()]
    geom = {"type": "Polygon", "coordinates": [[[bbox[0], bbox[1]], [bbox[2], bbox[1]],
                                                [bbox[2], bbox[3]], [bbox[0], bbox[3]], [bbox[0], bbox[1]]]]}
    when = datetime.fromisoformat(provenance["retrieved_at"]) if "retrieved_at" in provenance \
        else datetime.now(timezone.utc)
    cat = pystac.Catalog(id="hampden-floodplain-screening",
                         description="Synthetic water assets screened against FEMA NFHL zones A/AE, Hampden County, MA")
    item = pystac.Item(id="hampden-nfhl-screening", geometry=geom, bbox=bbox, datetime=when,
                       properties={"proj:code": "EPSG:26986", "source": provenance.get("source"),
                                   "note": "Asset locations are synthetic. Screening check, not a hydraulic model."})
    media = {".tif": pystac.MediaType.COG, ".parquet": "application/vnd.apache.parquet",
             ".json": pystac.MediaType.JSON}
    for f in files:
        item.add_asset(f.stem, pystac.Asset(href=f"../../{f.name}", media_type=media.get(f.suffix), roles=["data"]))
    cat.add_item(item)
    cat.normalize_hrefs(str(out_dir / "stac"))
    cat.save(catalog_type=pystac.CatalogType.SELF_CONTAINED)
    return out_dir / "stac" / "catalog.json"
