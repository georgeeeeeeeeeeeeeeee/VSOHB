from pathlib import Path
import re

import pandas as pd


def matching_uw_sequence(plan_name: str, line_name: str) -> bool:
    plan_name = re.sub(r"[ _-]*stand[ _.-]*\d{4}[-_.]\d{2}[-_.]\d{2}$", "", Path(plan_name).stem, flags=re.IGNORECASE)

    def parts(value):
        return ["".join(character for character in part.casefold() if character.isalnum())
                for part in re.split(r"[-–—]", value) if part.strip()]

    plan_parts = parts(plan_name)
    line_parts = parts(line_name)
    if plan_parts and plan_parts == line_parts:
        return True
    if len(plan_parts) < 2 or len(line_parts) < 2:
        return False
    if plan_parts[0] != line_parts[0] or plan_parts[-1] != line_parts[-1]:
        return False
    shorter, longer = sorted((plan_parts, line_parts), key=len)
    remaining = iter(longer)
    return all(any(part == candidate for candidate in remaining) for part in shorter)


SOURCE_FILES = {
    "Leitungssysteme": "HS_Leitungssystem-HS_Stammdaten.xlsx",
    "Masten": "HS_Mast-HS_Stammdaten.xlsx",
    "Umspannwerke": "HS_Umspannwerk_Stammdaten.xlsx",
}

SOURCE_COLUMNS = {
    "Leitungssysteme": {
        "UW-Bezeichnung",
        "Langname (*)",
        "Kurzname (*)",
        "Schlüsselwert (**) Material",
        "Schlüsselwert (**) Querschnitt [mm]",
        "Schlüsselwert (**) Nennstrom [A]",
        "Schlüsselwert (**) Nennspannung [kV]",
        "Schlüsselwert (**) Thermischer Dauerstrom [A]",
        "Betriebsspannung [kV]",
        "Zulässige Leitertemperatur [°C] (*)",
        "Systemlage (*)",
        "Leitungsabschnittsnummer (*)",
        "Freileitung/Kabel",
        "X-Koordinate",
        "Y-Koordinate",
        "Latitude (geografische Breite)",
        "Longitude (geografische Länge)",
        "Objektbezeichnung",
    },
    "Masten": {
        "Bezeichnung (EAM)",
        "Objekt-ID im Quellsystem (EAM)",
        "Objekt-ID im Quellsystem Fortführung (EAM)",
        "Nummer (*)",
        "Schlüsselwert (**) Mastart",
        "Schlüsselwert (**) Masttyp",
        "gemessene Höhe [m]",
        "X-Koordinate",
        "Y-Koordinate",
        "Latitude (geografische Breite)",
        "Longitude (geografische Länge)",
        "Objektbezeichnung",
    },
    "Umspannwerke": {
        "UW-Bezeichnung",
        "Bezeichnung (**)",
        "Kurzbezeichnung (**)",
        "Objekt-ID im Quellsystem (EAM)",
        "X-Koordinate",
        "Y-Koordinate",
        "Latitude (geografische Breite)",
        "Longitude (geografische Länge)",
        "Objektbezeichnung",
    },
}


def load_source_workbook(path: Path) -> dict:
    source_name = next(
        (name for name, filename in SOURCE_FILES.items() if filename == path.name),
        None,
    )
    selected_columns = SOURCE_COLUMNS.get(source_name)
    frame = pd.read_excel(
        path,
        header=9,
        usecols=(
            lambda column: str(column).strip() in selected_columns
        ) if selected_columns else None,
    )
    frame.columns = frame.columns.astype(str).str.strip()
    frame = frame.dropna(how="all").reset_index(drop=True)

    coordinate_columns = ["X-Koordinate", "Y-Koordinate"]
    missing_columns = [
        column for column in coordinate_columns
        if column not in frame.columns
    ]
    if missing_columns:
        raise ValueError(
            f"{path.name}: fehlende Koordinatenspalten: "
            f"{', '.join(missing_columns)}"
        )

    coordinates = frame[coordinate_columns].apply(
        pd.to_numeric,
        errors="coerce",
    )

    return {
        "path": path,
        "data": frame,
        "rows": len(frame),
        "located_rows": int(coordinates.notna().all(axis=1).sum()),
    }


def load_source_workbooks(input_dir: Path) -> dict:
    sources = {}

    for name, filename in SOURCE_FILES.items():
        path = input_dir / filename
        if path.is_file():
            sources[name] = load_source_workbook(path)

    return sources