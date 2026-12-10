"""Write the pipeline's GeoParquet outputs to a GeoPackage that ArcGIS Pro opens directly.

Points and lines go in separate layers because Pro cannot draw a mixed-geometry layer.
    python flood/arcgis/to_gpkg.py data/out hampden_flood_screening.gpkg
"""
import sys
from pathlib import Path

import geopandas as gpd

src, out = Path(sys.argv[1]), sys.argv[2]
zones = gpd.read_parquet(src / "flood_zones.parquet")
assets = gpd.read_parquet(src / "assets_screened.parquet")
zones["floodplain_1pct"] = zones["FLD_ZONE"].astype(str).str.strip().isin(["A", "AE"])
keep = [c for c in ("FLD_ZONE", "ZONE_SUBTY", "STATIC_BFE", "SFHA_TF", "floodplain_1pct", "geometry") if c in zones]
zones[keep].to_file(out, layer="nfhl_flood_zones", driver="GPKG")
assets[assets.geom_type == "Point"].to_file(out, layer="synthetic_hydrants_valves", driver="GPKG")
assets[assets.geom_type == "LineString"].to_file(out, layer="synthetic_water_mains", driver="GPKG")
print("wrote", out)
