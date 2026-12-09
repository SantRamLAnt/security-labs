"""Tests run offline on a small made-up flood layer, so CI proves the logic before it
touches FEMA's service."""
import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Polygon, box

from floodrisk import outputs, process
from floodrisk.process import StageError

# Massachusetts Mainland metres, roughly Springfield.
X, Y = 107_000, 873_000


def fixture_layer(tmp_path: Path) -> Path:
    bowtie = Polygon([(X, Y), (X + 2000, Y + 2000), (X + 2000, Y), (X, Y + 2000), (X, Y)])
    zones = gpd.GeoDataFrame(
        {"FLD_ZONE": ["AE", "A", "X", "AE"], "ZONE_SUBTY": [None, None, "AREA OF MINIMAL FLOOD HAZARD", None]},
        geometry=[box(X, Y, X + 3000, Y + 800), bowtie, box(X - 4000, Y - 4000, X + 6000, Y + 6000),
                  box(X + 4000, Y + 3000, X + 5000, Y + 5000)],
        crs=process.WORK_CRS).to_crs(process.SOURCE_CRS)
    raw = tmp_path / "nfhl.geojson"
    zones.to_file(raw, driver="GeoJSON")
    return raw


def test_invalid_geometry_is_repaired_and_rows_kept(tmp_path):
    zones = process.load(fixture_layer(tmp_path))
    assert (~zones.is_valid).sum() == 1          # the bowtie
    fixed, rep = process.repair(zones)
    assert rep.invalid_before == 1 and rep.invalid_after == 0
    assert fixed.is_valid.all()
    assert len(fixed) == len(zones)              # repair must not lose or split rows


def test_reprojection_is_asserted(tmp_path):
    zones = process.repair(process.load(fixture_layer(tmp_path)))[0]
    out = process.reproject(zones)
    assert out.crs.to_epsg() == 26986
    x0, y0, _, _ = out.total_bounds
    assert 90_000 < x0 < 200_000 and 850_000 < y0 < 950_000


def test_wrong_crs_is_refused(tmp_path):
    """Projected metres labelled as NAD83 degrees must stop the pipeline."""
    zones = process.repair(process.load(fixture_layer(tmp_path)))[0]
    mislabelled = zones.to_crs(process.WORK_CRS).set_crs(process.SOURCE_CRS, allow_override=True)
    with pytest.raises(StageError, match="not degrees"):
        process.reproject(mislabelled)


def test_floodplain_keeps_only_a_and_ae(tmp_path):
    zones = process.reproject(process.repair(process.load(fixture_layer(tmp_path)))[0])
    assert sorted(process.floodplain(zones)["FLD_ZONE"].unique()) == ["A", "AE"]


def test_screening_is_deterministic(tmp_path):
    zones = process.reproject(process.repair(process.load(fixture_layer(tmp_path)))[0])
    flood = process.floodplain(zones)
    a = process.screen(process.synthetic_assets(zones, 400, 80), flood)[1]
    b = process.screen(process.synthetic_assets(zones, 400, 80), flood)[1]
    assert a.equals(b)
    assert (a["in_floodplain"] > 0).all() and (a["in_floodplain"] < a["total"]).all()


def test_mismatched_crs_join_is_refused(tmp_path):
    zones = process.reproject(process.repair(process.load(fixture_layer(tmp_path)))[0])
    assets = process.synthetic_assets(zones, 50, 10).to_crs(process.SOURCE_CRS)
    with pytest.raises(StageError, match="different CRSs"):
        process.screen(assets, process.floodplain(zones))


def test_cog_is_a_real_cog(tmp_path):
    zones = process.reproject(process.repair(process.load(fixture_layer(tmp_path)))[0])
    info = outputs.write_cog(zones, tmp_path / "f.tif", cell=5)
    assert info["cog_valid"] and info["overviews"]
    assert info["block"] == [512, 512]


def test_renamed_tiff_is_not_a_cog(tmp_path):
    """The check that guards the COG must reject a plain striped GeoTIFF."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rio_cogeo.cogeo import cog_validate
    p = tmp_path / "plain.tif"
    with rasterio.open(p, "w", driver="GTiff", width=2048, height=2048, count=1, dtype="uint8",
                       crs="EPSG:26986", transform=from_origin(X, Y, 1, 1)) as d:
        d.write(np.zeros((2048, 2048), "uint8"), 1)
    assert cog_validate(p, quiet=True)[0] is False


def test_full_run_writes_geoparquet_and_stac(tmp_path):
    raw = fixture_layer(tmp_path)
    out = tmp_path / "out"
    result = process.run(raw, out)
    assert result["floodplain_polygons"] == 3
    z = gpd.read_parquet(out / "flood_zones.parquet")
    assert z.crs.to_epsg() == 26986
    files = [out / "flood_zones.parquet", out / "result.json"]
    cat = outputs.write_stac(out, z, {"retrieved_at": "2026-12-09T00:00:00+00:00"}, files)
    item = json.loads(next((out / "stac").rglob("hampden-nfhl-screening.json")).read_text())
    for asset in item["assets"].values():
        assert (cat.parent / "hampden-nfhl-screening" / asset["href"]).resolve().exists()
