# GeoSN_DGM1_auslesen.py
#
# Liest die bereits heruntergeladenen GeoSN-DGM1-GeoTIFFs lokal aus.
# Für M17-M22 werden automatisch die beiden benötigten 2x2-km-Kacheln
# 33442_5700_2 und 33444_5700_2 gesucht.
#
# Erwarteter Downloadordner:
#   C:\Users\<BENUTZER>\Downloads\DGM1_TIFF_2km
#
# Voraussetzung:
#   pip install rasterio numpy
#
# Ausgabe:
#   Hoehendaten_M17_M22_DGM1.csv       -> exakte Mastfußhöhen
#   Terrain_M17_M22_20m_DGM1.csv       -> 20-m-Terrainraster
#
# Die Höhen sind die GeoSN-DGM1-Werte im DHHN2016.

from pathlib import Path
import csv
import sys

import numpy as np

try:
    import rasterio
except ImportError:
    print("FEHLER: rasterio ist nicht installiert.")
    print()
    print("Installieren mit:")
    print(r".\venv\Scripts\python.exe -m pip install rasterio --proxy http://194.113.77.200:8080")
    sys.exit(1)

# ------------------------------------------------------------
# Einstellungen
# ------------------------------------------------------------

DGM_ROOT = Path.home() / "Downloads" / "DGM1_TIFF_2km"

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
OUTPUT_MAST = OUTPUT_DIR / "Hoehendaten_M17_M22_DGM1.csv"
OUTPUT_TERRAIN = OUTPUT_DIR / "Terrain_M17_M22_20m_DGM1.csv"

MASTS = {
    "M17": (443763.9069681971, 5701556.500292206),
    "M18": (444138.85524428356, 5701582.096482535),
    "M19": (444506.8125974671, 5701607.179654236),
    "M20": (444802.4966081425, 5701435.203450424),
    "M21": (445174.19162131404, 5701291.311436691),
    "M22": (445546.90063395776, 5701147.026385968),
}

# 20-m-Raster für GProfi
GRID_STEP = 20.0

# Bereich etwas über die Masten hinaus
PADDING = 150.0


def find_tile(root: Path, tile: str):
    """Sucht eine DGM1-TIF-Datei rekursiv im Downloadordner."""
    candidates = list(root.rglob(f"dgm1_{tile}_sn.tif"))

    if candidates:
        return candidates[0]

    # Fallback, falls Dateiendung/Benennung leicht abweicht
    candidates = list(root.rglob(f"dgm1_{tile}_sn*"))
    for p in candidates:
        if p.is_file() and p.suffix.lower() in (".tif", ".tiff"):
            return p

    return None


def tile_for_xy(x, y):
    e = (int(x) // 2000) * 2000
    n = (int(y) // 2000) * 2000
    return f"33{e // 1000:03d}_{n // 1000}_2"


def read_height(ds, x, y):
    """Liest den DGM-Wert am nächstgelegenen Rasterpixel."""
    row, col = ds.index(x, y)
    value = ds.read(1)[row, col]

    nodata = ds.nodata

    if nodata is not None and np.isclose(value, nodata):
        return None

    if not np.isfinite(value):
        return None

    return float(value)


def main():
    print()
    print("GeoSN DGM1 – lokale Auswertung")
    print("=" * 42)
    print("DGM-Ordner:", DGM_ROOT)
    print()

    if not DGM_ROOT.exists():
        print("FEHLER: Downloadordner nicht gefunden:")
        print(DGM_ROOT)
        print()
        print("Bitte die sechs DGM1-Kachelordner dort ablegen.")
        return

    # Benötigte Kacheln bestimmen
    required_tiles = sorted({
        tile_for_xy(x, y)
        for x, y in MASTS.values()
    })

    print("Benötigte Kacheln:")
    for t in required_tiles:
        print(" ", t)

    print()

    datasets = {}

    for tile in required_tiles:
        path = find_tile(DGM_ROOT, tile)

        if path is None:
            print(f"FEHLER: Kachel {tile} nicht gefunden.")
            print("Gesucht wurde z.B.:")
            print(f"  dgm1_{tile}_sn.tif")
            return

        print(f"Lade: {path}")

        try:
            ds = rasterio.open(path)
        except Exception as e:
            print("FEHLER beim Öffnen:")
            print(e)
            return

        print(f"  CRS:    {ds.crs}")
        print(f"  Größe:  {ds.width} x {ds.height}")
        print(f"  Pixel:  {ds.res}")
        print(f"  Nodata: {ds.nodata}")

        if ds.crs is None or ds.crs.to_epsg() != 25833:
            print("WARNUNG: CRS ist nicht EPSG:25833.")

        datasets[tile] = ds

    print()
    print("Mastfußhöhen")
    print("-" * 42)

    mast_rows = []

    for name, (x, y) in MASTS.items():
        tile = tile_for_xy(x, y)
        ds = datasets[tile]

        try:
            height = read_height(ds, x, y)
        except Exception as e:
            print(f"{name}: FEHLER {e}")
            height = None

        print(
            f"{name}: "
            f"E={x:.3f}  N={y:.3f}  "
            f"H={height if height is not None else 'N/A'} m"
        )

        mast_rows.append({
            "mast": name,
            "easting_25833": f"{x:.3f}",
            "northing_25833": f"{y:.3f}",
            "hoehe_m": "" if height is None else f"{height:.3f}",
            "hoehenbezug": "DHHN2016",
            "quelle": f"GeoSN DGM1 / {tile}",
        })

    with OUTPUT_MAST.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "mast",
                "easting_25833",
                "northing_25833",
                "hoehe_m",
                "hoehenbezug",
                "quelle",
            ],
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(mast_rows)

    print()
    print("Gespeichert:")
    print(OUTPUT_MAST)

    # --------------------------------------------------------
    # 20-m-Terrainraster
    # --------------------------------------------------------

    xs = [x for x, y in MASTS.values()]
    ys = [y for x, y in MASTS.values()]

    xmin = np.floor((min(xs) - PADDING) / GRID_STEP) * GRID_STEP
    xmax = np.ceil((max(xs) + PADDING) / GRID_STEP) * GRID_STEP
    ymin = np.floor((min(ys) - PADDING) / GRID_STEP) * GRID_STEP
    ymax = np.ceil((max(ys) + PADDING) / GRID_STEP) * GRID_STEP

    x_values = np.arange(xmin, xmax + 0.1, GRID_STEP)
    y_values = np.arange(ymin, ymax + 0.1, GRID_STEP)

    print()
    print("Erzeuge 20-m-Terrainraster:")
    print(
        f"X: {xmin:.0f} bis {xmax:.0f} "
        f"({len(x_values)} Punkte)"
    )
    print(
        f"Y: {ymin:.0f} bis {ymax:.0f} "
        f"({len(y_values)} Punkte)"
    )
    print(f"Gesamt: {len(x_values) * len(y_values)} Punkte")
    print()

    terrain_rows = []
    point_id = 1

    # Rasterdaten nur einmal je Kachel in den Speicher lesen.
    arrays = {}
    transforms = {}

    for tile, ds in datasets.items():
        arrays[tile] = ds.read(1)
        transforms[tile] = ds.transform

    for y in y_values:
        for x in x_values:
            tile = tile_for_xy(x, y)

            if tile not in datasets:
                continue

            ds = datasets[tile]

            try:
                row, col = ds.index(float(x), float(y))

                if (
                    row < 0 or row >= ds.height or
                    col < 0 or col >= ds.width
                ):
                    continue

                value = arrays[tile][row, col]
                nodata = ds.nodata

                if nodata is not None and np.isclose(value, nodata):
                    continue

                if not np.isfinite(value):
                    continue

                terrain_rows.append({
                    "id": point_id,
                    "easting_25833": f"{x:.3f}",
                    "northing_25833": f"{y:.3f}",
                    "hoehe_m": f"{float(value):.3f}",
                    "hoehenbezug": "DHHN2016",
                    "quelle": f"GeoSN DGM1 / {tile}",
                })

                point_id += 1

            except Exception:
                pass

    with OUTPUT_TERRAIN.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id",
                "easting_25833",
                "northing_25833",
                "hoehe_m",
                "hoehenbezug",
                "quelle",
            ],
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(terrain_rows)

    print("Terrain gespeichert:")
    print(OUTPUT_TERRAIN)
    print(f"Anzahl Höhenpunkte: {len(terrain_rows)}")
    print()
    print("FERTIG.")
    print()
    print("Die beiden CSV-Dateien können jetzt von GProfi")
    print("lokal ohne LGB-API verwendet werden.")

    for ds in datasets.values():
        ds.close()


if __name__ == "__main__":
    main()
