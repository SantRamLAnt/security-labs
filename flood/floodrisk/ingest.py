"""Pull FEMA National Flood Hazard Layer polygons for Hampden County, Massachusetts.

Source: the NFHL as republished by MassGIS (layer 0, flood hazard areas), an ArcGIS
REST MapServer. Object IDs are listed first and then fetched in fixed-size chunks, so
the pull is complete whether or not the server supports result paging.

Public federal data. Nothing here comes from an employer system.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

SERVICE = ("https://arcgisserver.digital.mass.gov/arcgisserver/rest/services/"
           "FEMA/FEMA_National_Flood_Hazard_Layer/MapServer/0")
# Hampden County, MA (FIPS 25013). FEMA's countywide DFIRM ID is the FIPS code plus "C".
DFIRM_ID = "25013C"
# Envelope around Hampden County in WGS 84, used only when the layer has no DFIRM_ID field.
HAMPDEN_BBOX = (-73.07, 41.99, -72.10, 42.31)
CHUNK = 200


def _get(url: str, params: dict, tries: int = 4) -> dict:
    for attempt in range(tries):
        r = requests.post(url, data=params, timeout=120)
        if r.ok:
            body = r.json()
            if "error" not in body:
                return body
            msg = body["error"]
        else:
            msg = f"HTTP {r.status_code}"
        time.sleep(2 ** attempt)
    raise RuntimeError(f"{url} failed after {tries} tries: {msg}")


def field_names(meta: dict) -> dict[str, str]:
    """Map upper-case field name to the name the server actually uses."""
    return {f["name"].upper(): f["name"] for f in meta.get("fields", [])}


def build_where(fields: dict[str, str]) -> tuple[str, dict]:
    if "DFIRM_ID" in fields:
        return f"{fields['DFIRM_ID']} = '{DFIRM_ID}'", {}
    x0, y0, x1, y1 = HAMPDEN_BBOX
    return "1=1", {"geometry": f"{x0},{y0},{x1},{y1}", "geometryType": "esriGeometryEnvelope",
                   "inSR": "4326", "spatialRel": "esriSpatialRelIntersects"}


def pull(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = _get(SERVICE, {"f": "json"})
    fields = field_names(meta)
    print(f"layer: {meta.get('name')!r}, {len(fields)} fields, maxRecordCount={meta.get('maxRecordCount')}")
    for needed in ("FLD_ZONE", "ZONE_SUBTY", "STATIC_BFE"):
        print(f"  {needed}: {'present as ' + fields[needed] if needed in fields else 'MISSING'}")
    if "FLD_ZONE" not in fields:
        raise SystemExit("layer has no FLD_ZONE field; refusing to guess which field holds the zone")

    where, spatial = build_where(fields)
    ids = _get(SERVICE + "/query", {"where": where, "returnIdsOnly": "true", "f": "json", **spatial})
    oids = sorted(ids.get("objectIds") or [])
    print(f"filter: {where} {spatial or ''} -> {len(oids)} features")
    if not oids:
        raise SystemExit("query returned no features")

    features = []
    for i in range(0, len(oids), CHUNK):
        part = _get(SERVICE + "/query", {
            "objectIds": ",".join(map(str, oids[i:i + CHUNK])), "outFields": "*",
            "returnGeometry": "true", "outSR": "4269", "f": "geojson"})
        features.extend(part.get("features", []))
    if len(features) != len(oids):
        raise SystemExit(f"asked for {len(oids)} features, received {len(features)}")

    raw = out_dir / "nfhl_hampden.geojson"
    raw.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    prov = {"source": SERVICE, "where": where, "spatial_filter": spatial or None,
            "out_sr": "EPSG:4269", "feature_count": len(features),
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "publisher": "FEMA National Flood Hazard Layer, as served by MassGIS"}
    (out_dir / "provenance.json").write_text(json.dumps(prov, indent=2))
    print(json.dumps(prov, indent=2))
    return raw


if __name__ == "__main__":
    pull(Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw"))
