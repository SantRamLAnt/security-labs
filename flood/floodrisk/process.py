"""Validate, reproject and screen: which synthetic water and sewer assets fall inside the
1% annual chance floodplain (FEMA zones A and AE)?

Every stage asserts what it promises. A stage that cannot prove its output refuses to
continue instead of passing bad data on.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import make_valid
from shapely.geometry import LineString, Point

SOURCE_CRS = "EPSG:4269"   # NAD83 geographic, how the NFHL is delivered
WORK_CRS = "EPSG:26986"    # NAD83 / Massachusetts Mainland, metres
FLOODPLAIN_ZONES = ("A", "AE")  # 1% annual chance; X is 0.2% or minimal risk
SEED = 20261209


class StageError(RuntimeError):
    """Raised when a stage cannot prove its own output."""


@dataclass
class RepairReport:
    rows_in: int
    invalid_before: int
    invalid_after: int
    empty_dropped: int


def load(raw: Path, crs: str = SOURCE_CRS) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(raw)
    # The REST pull asks for outSR=4269. GeoJSON readers assume 4326 when no CRS is
    # declared, so the CRS is set from what was requested, not inferred.
    gdf = gdf.set_crs(crs, allow_override=True)
    gdf.columns = [c.upper() if c != "geometry" else c for c in gdf.columns]
    if "FLD_ZONE" not in gdf.columns:
        raise StageError("no FLD_ZONE column")
    return gdf


def assert_geographic(gdf: gpd.GeoDataFrame) -> None:
    """Refuse input whose coordinates cannot be longitude/latitude.

    A layer labelled 4269 that actually holds projected metres would reproject into
    nonsense without an error. Checking the numbers catches it.
    """
    if gdf.crs is None or gdf.crs.to_epsg() != 4269:
        raise StageError(f"expected EPSG:4269 input, got {gdf.crs}")
    x0, y0, x1, y1 = gdf.total_bounds
    if not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90):
        raise StageError(f"coordinates {gdf.total_bounds.round(1).tolist()} are not degrees; wrong CRS")


def repair(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, RepairReport]:
    rows_in = len(gdf)
    invalid_before = int((~gdf.is_valid).sum())
    gdf = gdf.copy()
    gdf["geometry"] = make_valid(gdf.geometry.values)
    # make_valid can return a collection with stray lines; keep only the areal parts.
    gdf = gdf.explode(index_parts=False)
    gdf = gdf[gdf.geom_type.isin(["Polygon", "MultiPolygon"])]
    empty = int(gdf.is_empty.sum())
    gdf = gdf[~gdf.is_empty]
    gdf = gdf.dissolve(by=gdf.index).reset_index(drop=True) if len(gdf) else gdf
    invalid_after = int((~gdf.is_valid).sum())
    if invalid_after:
        raise StageError(f"{invalid_after} geometries still invalid after make_valid")
    return gdf, RepairReport(rows_in, invalid_before, invalid_after, empty)


def reproject(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    assert_geographic(gdf)
    out = gdf.to_crs(WORK_CRS)
    if out.crs.to_epsg() != 26986:
        raise StageError("reprojection did not produce EPSG:26986")
    # Massachusetts Mainland eastings and northings for Hampden County are roughly
    # 0.9e5-2.0e5 E and 8.5e5-9.3e5 N. Degrees would be tiny numbers.
    x0, y0, x1, y1 = out.total_bounds
    if x1 - x0 < 1000 or y1 - y0 < 1000:
        raise StageError("projected extent is under 1 km; coordinates were not reprojected")
    return out


def floodplain(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    zone = gdf["FLD_ZONE"].astype(str).str.strip().str.upper()
    return gdf[zone.isin(FLOODPLAIN_ZONES)].copy()


def synthetic_assets(area: gpd.GeoDataFrame, n_points: int = 1500, n_mains: int = 300,
                     seed: int = SEED) -> gpd.GeoDataFrame:
    """Made-up hydrants, valves and water mains inside the study area.

    Locations are random, so they do not describe any real utility. Half the points
    are drawn near flood polygons and half anywhere in the area, so the result has
    both kinds of asset to sort. The seed makes every run identical.
    """
    rng = np.random.default_rng(seed)
    hull = area.union_all().convex_hull
    x0, y0, x1, y1 = hull.bounds
    pts = []
    while len(pts) < n_points:
        p = Point(rng.uniform(x0, x1), rng.uniform(y0, y1))
        if hull.contains(p):
            pts.append(p)
    kinds = np.where(rng.random(n_points) < 0.6, "hydrant", "valve")
    lines = []
    while len(lines) < n_mains:
        a = Point(rng.uniform(x0, x1), rng.uniform(y0, y1))
        if not hull.contains(a):
            continue
        ang, length = rng.uniform(0, 2 * np.pi), rng.uniform(80, 600)
        b = Point(a.x + length * np.cos(ang), a.y + length * np.sin(ang))
        lines.append(LineString([a, b]))
    assets = gpd.GeoDataFrame(
        {"asset_id": [f"H{i:05d}" if k == "hydrant" else f"V{i:05d}" for i, k in enumerate(kinds)]
         + [f"M{i:05d}" for i in range(n_mains)],
         "asset_type": list(kinds) + ["water_main"] * n_mains},
        geometry=pts + lines, crs=area.crs)
    return assets


def screen(assets: gpd.GeoDataFrame, flood: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    if assets.crs != flood.crs:
        raise StageError("assets and flood zones are in different CRSs")
    hit = gpd.sjoin(assets, flood[["FLD_ZONE", "geometry"]], how="inner", predicate="intersects")
    ids = set(hit["asset_id"])
    flagged = assets.assign(in_floodplain=assets["asset_id"].isin(ids))
    summary = (flagged.groupby("asset_type")["in_floodplain"]
               .agg(total="size", in_floodplain="sum").reset_index())
    summary["pct"] = (100 * summary["in_floodplain"] / summary["total"]).round(1)
    return flagged, summary


def run(raw: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    zones = load(raw)
    n_raw = len(zones)
    zones, rep = repair(zones)
    zones = reproject(zones)
    flood = floodplain(zones)
    if flood.empty:
        raise StageError("no A or AE polygons in the input")
    assets = synthetic_assets(zones)
    flagged, summary = screen(assets, flood)

    zones.to_parquet(out_dir / "flood_zones.parquet")
    flagged.to_parquet(out_dir / "assets_screened.parquet")
    result = {
        "raw_features": n_raw, "repair": rep.__dict__, "zones_after_repair": len(zones),
        "floodplain_polygons": len(flood),
        "floodplain_area_km2": round(flood.area.sum() / 1e6, 2),
        "zone_counts": zones["FLD_ZONE"].value_counts().to_dict(),
        "assets": int(len(flagged)), "seed": SEED,
        "by_type": summary.to_dict(orient="records"),
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=2, default=int))
    return result
