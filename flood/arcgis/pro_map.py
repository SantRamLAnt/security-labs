# ArcGIS Pro: map the Hampden County flood screening (FEMA NFHL zones + synthetic assets).
# Run in Pro's Python window:  exec(open(r"C:\Users\lasrs\Downloads\flood-outputs\pro_map.py").read())
import os
import arcpy

GPKG = r"C:\Users\lasrs\Downloads\flood-outputs\hampden_flood_screening.gpkg"
aprx = arcpy.mp.ArcGISProject("CURRENT")
m = aprx.activeMap or aprx.listMaps()[0]
m.spatialReference = arcpy.SpatialReference(26986)  # NAD83 / Massachusetts Mainland
try:
    m.addBasemap("Light Gray Canvas")
except Exception as e:
    print("basemap unchanged:", e)


def add(name):
    return m.addDataFromPath(os.path.join(GPKG, "main." + name))


zones = add("nfhl_flood_zones")
mains = add("synthetic_water_mains")
pts = add("synthetic_hydrants_valves")
zones.name = "FEMA NFHL flood zones (Hampden County)"
mains.name = "Synthetic water mains"
pts.name = "Synthetic hydrants and valves"


def unique(lyr, field, styles, size=None, width=None):
    sym = lyr.symbology
    sym.updateRenderer("UniqueValueRenderer")
    sym.renderer.fields = [field]
    for grp in sym.renderer.groups:
        for it in grp.items:
            key = str(it.values[0][0]).strip().lower()
            key = {"true": "1", "false": "0"}.get(key, key)
            if key not in styles:
                continue
            rgb, label = styles[key]
            it.symbol.color = {"RGB": rgb}
            if lyr is zones:
                it.symbol.outlineColor = {"RGB": [0, 0, 0, 0]}
            if size:
                it.symbol.size = size
            if width:
                it.symbol.width = width
            it.label = label
    lyr.symbology = sym


unique(zones, "floodplain_1pct", {
    "1": ([40, 110, 190, 65], "Zones A and AE: 1% annual chance floodplain"),
    "0": ([180, 180, 180, 20], "Other mapped zones (X and similar)")})
unique(mains, "in_floodplain", {
    "1": ([200, 30, 30, 100], "Main crossing the floodplain"),
    "0": ([70, 70, 70, 100], "Main outside")}, width=1.5)
unique(pts, "in_floodplain", {
    "1": ([200, 30, 30, 100], "Hydrant or valve in the floodplain"),
    "0": ([70, 70, 70, 100], "Hydrant or valve outside")}, size=4)

view = aprx.activeView
if view is not None:
    view.camera.setExtent(view.getLayerExtent(zones, False, True))

counts = {}
for lyr in (mains, pts):
    with arcpy.da.SearchCursor(lyr, ["in_floodplain"]) as cur:
        vals = [r[0] for r in cur]
    counts[lyr.name] = f"{sum(1 for v in vals if v in (1, True))} of {len(vals)} in floodplain"
print("layers:", [l.name for l in m.listLayers()])
print("counts:", counts)
