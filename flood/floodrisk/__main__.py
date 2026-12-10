"""Run the whole pipeline: python -m floodrisk [--pull] [--postgis URL]"""
import argparse
import json
import os
from pathlib import Path

import geopandas as gpd

from . import ingest, outputs, process


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pull", action="store_true", help="download NFHL first (needs network)")
    ap.add_argument("--raw", default="data/raw/nfhl_hampden.geojson")
    ap.add_argument("--out", default="data/out")
    ap.add_argument("--postgis", default=os.environ.get("POSTGIS_URL"))
    a = ap.parse_args()
    raw, out = Path(a.raw), Path(a.out)
    if a.pull:
        raw = ingest.pull(raw.parent)

    result = process.run(raw, out)
    zones = gpd.read_parquet(out / "flood_zones.parquet")
    assets = gpd.read_parquet(out / "assets_screened.parquet")
    result["cog"] = outputs.write_cog(zones, out / "floodplain_10m_cog.tif")

    if a.postgis:
        pg = outputs.to_postgis_and_join(zones, assets, a.postgis)
        py = {r["asset_type"]: int(r["in_floodplain"]) for r in result["by_type"]}
        sq = {r["asset_type"]: int(r["in_floodplain"]) for r in pg["by_type"]}
        if py != sq:
            raise process.StageError(f"PostGIS and GeoPandas disagree: {sq} vs {py}")
        result["postgis"] = {"by_type": pg["by_type"], "srid": pg["srid"],
                             "uses_gist_index": pg["uses_gist_index"], "matches_geopandas": True}

    prov_path = raw.parent / "provenance.json"
    prov = json.loads(prov_path.read_text()) if prov_path.exists() else {}
    result["provenance"] = prov
    (out / "result.json").write_text(json.dumps(result, indent=2, default=int))
    files = [out / "floodplain_10m_cog.tif", out / "flood_zones.parquet",
             out / "assets_screened.parquet", out / "result.json"]
    result["stac"] = str(outputs.write_stac(out, zones, prov, files))
    print(json.dumps({k: v for k, v in result.items() if k != "provenance"}, indent=2, default=int))


if __name__ == "__main__":
    main()
