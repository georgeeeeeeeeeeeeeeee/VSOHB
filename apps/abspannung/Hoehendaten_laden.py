# -*- coding: utf-8 -*-
"""
Einmaliger Download der Geländehöhen für GProfi.

Danach kann GProfi vollständig OFFLINE mit den CSV-Dateien arbeiten.

Voraussetzung:
    pip install requests pyproj

Firmenproxy:
    http://194.113.77.200:8080

Die LGB Elevation API liefert numerische Höhen.
Die API erwartet bei den räumlichen Endpunkten EPSG:25833.
"""

import csv
import json
import time
from pathlib import Path

import requests

BASE = "https://isk.geobasis-bb.de/elevation"
PROXY = "http://194.113.77.200:8080"
TIMEOUT = 30

HERE = Path(__file__).resolve().parent
INPUT_DIR = HERE / "input"
MAST_FILE = INPUT_DIR / "Hoehendaten_M17_M22.csv"
GRID_FILE = INPUT_DIR / "Terrain_M17_M22_20m.csv"

session = requests.Session()
session.headers.update({"User-Agent": "GProfi-Hoehendaten/1.0"})
session.proxies.update({"http": PROXY, "https": PROXY})

def elevation_latlon(lat, lon):
    """
    LGB GET /latlon/point.
    Die API-Dokumentation nennt diesen Endpunkt explizit als
    Höhenabfrage in WGS84-Lat/Lon.
    """
    url = BASE + "/latlon/point"

    # Aktuelle API-Dokumentationen verwenden eine Lat/Lon-Punktabfrage.
    attempts = [
        {"lat": lat, "lon": lon},
        {"latitude": lat, "longitude": lon},
    ]

    last = None
    for params in attempts:
        try:
            r = session.get(url, params=params, timeout=TIMEOUT)
            if r.ok:
                return parse_height(r.text, r.headers.get("content-type",""))
            last = f"HTTP {r.status_code}: {r.text[:500]}"
        except Exception as exc:
            last = str(exc)

    raise RuntimeError(f"LGB Elevation API: {last}")

def parse_height(text, content_type):
    """
    Akzeptiert die üblichen Antwortformen der API:
    Zahl, JSON-Zahl, {'z': ...}, {'height': ...}, {'elevation': ...}
    oder verschachtelte Punktantworten.
    """
    t = text.strip()

    try:
        obj = json.loads(t)
    except Exception:
        try:
            return float(t.replace(",", "."))
        except Exception:
            raise RuntimeError("Unbekanntes Antwortformat: " + t[:500])

    def find_number(o):
        if isinstance(o, (int,float)) and not isinstance(o,bool):
            return float(o)
        if isinstance(o, dict):
            for key in ("z","height","elevation","hoehe","value"):
                if key in o:
                    try:
                        return float(o[key])
                    except Exception:
                        pass
            for v in o.values():
                try:
                    return find_number(v)
                except Exception:
                    pass
        if isinstance(o, list):
            for v in o:
                try:
                    return find_number(v)
                except Exception:
                    pass
        raise ValueError

    try:
        return find_number(obj)
    except ValueError:
        raise RuntimeError("Keine Höhenzahl in API-Antwort: " + t[:500])

def fill_file(path):
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))

    total = len(rows)
    print(f"\n{path.name}: {total} Punkte")

    for n, row in enumerate(rows, 1):
        if row.get("hoehe_m","").strip():
            continue

        lat = float(row["lat_wgs84"])
        lon = float(row["lon_wgs84"])

        try:
            z = elevation_latlon(lat, lon)
            row["hoehe_m"] = f"{z:.3f}"
            print(f"{n:5d}/{total}: {lat:.7f}, {lon:.7f} -> {z:.3f} m")
        except Exception as exc:
            print(f"{n:5d}/{total}: FEHLER {exc}")
            row["hoehe_m"] = ""
        time.sleep(0.05)

    fields = list(rows[0].keys())
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)

if __name__ == "__main__":
    print("==============================================")
    print(" GProfi – lokale Höhendaten")
    print("==============================================")
    print("Die Daten werden einmalig von der LGB geladen.")
    print("Danach bleiben die CSV-Dateien lokal verfügbar.\n")

    fill_file(MAST_FILE)
    fill_file(GRID_FILE)

    print("\nFertig.")
    print("Dateien:")
    print(" ", MAST_FILE)
    print(" ", GRID_FILE)
    input("\nENTER zum Beenden ...")
