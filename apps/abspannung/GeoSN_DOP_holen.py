from pathlib import Path
import urllib.request
import zipfile
import shutil
import sys

BASE = Path(__file__).resolve().parent
DOP_DIR = BASE / "input" / "DOP_M17_M22"
DOP_DIR.mkdir(parents=True, exist_ok=True)

CLOUD_ID = "QQFLq6nkoSnqB5g"
BASE_URL = f"https://geocloud.landesvermessung.sachsen.de/public.php/dav/files/{CLOUD_ID}/"

TILES = [
    "dop20rgb_33442_5700_2_sn_tiff.zip",
    "dop20rgb_33444_5700_2_sn_tiff.zip",
]

def download(url, target):
    print("Lade:", target.name)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(target, "wb") as f:
        shutil.copyfileobj(r, f)
    print("  Größe:", target.stat().st_size / 1024 / 1024, "MB")

def main():
    for name in TILES:
        zip_path = DOP_DIR / name
        if not zip_path.exists():
            url = BASE_URL + "?accept=zip&files=" + name
            try:
                download(url, zip_path)
            except Exception as e:
                print("FEHLER beim Download:", e)
                print("URL:", url)
                sys.exit(1)

        extract = DOP_DIR / name[:-4]
        if not extract.exists():
            print("Entpacke:", name)
            extract.mkdir()
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(extract)

    print()
    print("Fertig.")
    print("DOP-Dateien liegen unter:")
    print(DOP_DIR)
    print()
    print("Nächster Schritt: DOP_M17_M22.tif erzeugen.")

if __name__ == "__main__":
    main()
