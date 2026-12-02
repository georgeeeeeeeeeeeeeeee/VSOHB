import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SCRIPT_PATH = Path(__file__).with_name("dwg_model_export.vbs")
CLEANUP_SCRIPT_PATH = Path(__file__).with_name("dwg_model_cleanup.vbs")


def export_model_to_dxf(source: Path, destination: Path, timeout: int = 120) -> str:
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    if source.suffix.lower() != ".dwg" or not source.is_file():
        raise ValueError(f"DWG-Datei nicht gefunden: {source}")
    if destination.suffix.lower() != ".dxf":
        raise ValueError("Die Ausgabedatei muss die Endung .dxf haben.")
    if destination.exists():
        raise FileExistsError(f"Ausgabedatei existiert bereits: {destination}")
    if os.name != "nt":
        raise RuntimeError("Der progeCAD-Konverter benötigt Windows.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gpprofil_dwg_", ignore_cleanup_errors=True) as temporary:
        temporary_dir = Path(temporary)
        dwg_copy = temporary_dir / "source.dwg"
        dxf_export = temporary_dir / "export.dxf"
        shutil.copy2(source, dwg_copy)
        try:
            result = subprocess.run(
                ["cscript.exe", "//nologo", str(SCRIPT_PATH), str(dwg_copy), str(dxf_export)],
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as error:
            try:
                cleanup = subprocess.run(
                    ["cscript.exe", "//nologo", str(CLEANUP_SCRIPT_PATH), str(dwg_copy)],
                    capture_output=True,
                    timeout=15,
                )
            except (OSError, subprocess.TimeoutExpired):
                cleanup = None
            if cleanup is None or cleanup.returncode != 0:
                raise RuntimeError(f"Der CAD-Export hat das Zeitlimit überschritten. Bitte die Testzeichnung {dwg_copy} in progeCAD schließen.") from error
            raise RuntimeError("Der CAD-Export hat das Zeitlimit überschritten; die Testzeichnung wurde geschlossen.") from error

        output = (result.stdout + result.stderr).decode("mbcs", errors="replace").strip()
        if result.returncode != 0:
            raise RuntimeError(output or f"CAD-Export fehlgeschlagen (Code {result.returncode}).")
        if not dxf_export.is_file() or dxf_export.stat().st_size == 0:
            raise RuntimeError("Der CAD-Export hat keine lesbare DXF-Datei erzeugt.")
        with dxf_export.open("rb") as source_file, destination.open("xb") as destination_file:
            shutil.copyfileobj(source_file, destination_file)
        return output


def main() -> int:
    parser = argparse.ArgumentParser(description="DWG-Modellobjekte mit installiertem progeCAD nach DXF exportieren.")
    parser.add_argument("source", type=Path, help="Eine DWG-Datei oder ein Ordner mit DWG-Dateien")
    parser.add_argument("output", type=Path, help="Ausgabeordner für DXF-Dateien")
    args = parser.parse_args()
    sources = sorted(args.source.glob("*.dwg")) if args.source.is_dir() else [args.source]
    if not sources:
        parser.error("Keine DWG-Dateien gefunden.")

    failures = 0
    print("Modell-Export: Papierbereiche, ungenutzte Layer und externe Referenzen können fehlen.")
    for source in sources:
        destination = args.output / (source.stem + ".dxf")
        try:
            print(f"\n{source.name}")
            print(export_model_to_dxf(source, destination))
            print(f"Erzeugt: {destination}")
        except (OSError, ValueError, RuntimeError) as error:
            failures += 1
            print(f"Fehler: {error}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())