from pathlib import Path
import sys

try:
    import rasterio
    from rasterio.merge import merge
except ImportError:
    print("rasterio fehlt.")
    print("Installieren mit:")
    print("python -m pip install rasterio")
    sys.exit(1)

BASE = Path(__file__).resolve().parent
DOP_DIR = BASE / "input" / "DOP_M17_M22"
OUT = BASE / "output" / "DOP_M17_M22.tif"

# Exakter Bereich des vorhandenen DGM
BBOX = (443600, 5700980, 445700, 5701760)  # xmin,ymin,xmax,ymax

tifs = sorted(DOP_DIR.rglob("*.tif"))
if not tifs:
    print("Keine DOP-GeoTIFFs gefunden.")
    print("Zuerst GeoSN_DOP_holen.py ausführen.")
    sys.exit(1)

print("Gefundene DOP-Kacheln:")
for p in tifs:
    print(" ", p)

srcs = [rasterio.open(p) for p in tifs]

try:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    xmin,ymin,xmax,ymax = BBOX

    mosaic, transform = merge(
        srcs,
        bounds=BBOX,
        crop=True
    )

    profile = srcs[0].profile.copy()
    profile.update(
        driver="GTiff",
        height=mosaic.shape[1],
        width=mosaic.shape[2],
        transform=transform,
        compress="deflate",
        tiled=True,
        BIGTIFF="IF_SAFER"
    )

    with rasterio.open(OUT, "w", **profile) as dst:
        dst.write(mosaic)

finally:
    for s in srcs:
        s.close()

print()
print("Fertig:")
print(OUT)
print("Größe:", OUT.stat().st_size / 1024 / 1024, "MB")
