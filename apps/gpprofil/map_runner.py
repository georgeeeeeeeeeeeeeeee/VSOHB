import argparse
import json
import os
from pathlib import Path
import sys

import pandas as pd

from apps.gpprofil.map_2d import create_mast_map
from apps.gpprofil.source_data import load_source_workbook


def run_map(project_dir: Path, output_path: Path | None = None, open_browser: bool = True, data_paths: dict | None = None) -> dict:
    project_dir = Path(project_dir).resolve()
    input_dir = project_dir / "apps" / "gpprofil" / "input"
    source_dir = project_dir / "input"
    output_dir = project_dir / "apps" / "gpprofil" / "output"
    data_paths = data_paths or {}

    def csv(name: str, key: str, **kwargs):
        path = Path(data_paths[key]) if key in data_paths else input_dir / name
        if not path.is_file():
            print(f"Optionale Datendatei fehlt: {path}", file=sys.stderr)
            return None
        return pd.read_csv(path, sep=";", decimal=",", encoding="latin1", **kwargs)

    def workbook(name: str, key: str, required: bool = False):
        path = Path(data_paths[key]) if key in data_paths else source_dir / name
        if not path.is_file():
            if required:
                raise FileNotFoundError(f"Maststammdaten nicht gefunden: {path}")
            print(f"Optionale Datendatei fehlt: {path}", file=sys.stderr)
            return None
        return load_source_workbook(path)["data"]

    return create_mast_map(
        workbook("HS_Mast-HS_Stammdaten.xlsx", "Masten", required=True),
        output_path or output_dir / "HTML" / "MitNetz_Mastkarte.html",
        maintenance=csv("Input Schaden alle.csv", "Instandhaltung"),
        knots380=csv("Knotenpunkte380.csv", "Knoten 380"),
        lines380=csv("Leitungen380.csv", "Leitungen 380"),
        systems=workbook("HS_Leitungssystem-HS_Stammdaten.xlsx", "Leitungssysteme"),
        phase_catalog_path=output_dir / "LFPlan_Katalog_20261209.json",
        model_connections=csv("Leitungen110.csv", "Leitungen 110"),
        model_knots=csv("Knotenpunkte110.csv", "Knoten 110"),
        model_load_profiles=csv("Lastgaenge2025.csv", "Lastgänge", header=[0, 1], low_memory=False),
        pronet_lines=csv("LtgDaten_HS-Netz_260720.csv", "ProNet-Leitungsdaten"),
        open_browser=open_browser,
        maplibre_only=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="MitNetz-Karte im separaten Prozess starten")
    parser.add_argument("--project-dir", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    data_paths = json.loads(os.environ.get("GPPROFIL_DATA_PATHS", "{}"))
    result = run_map(args.project_dir, args.output, not args.no_browser, data_paths)
    print(f"MitNetz: {result['displayed']} Masten, {result['line_segments']} Leitungsabschnitte")
    print(result["output_path"])


if __name__ == "__main__":
    main()