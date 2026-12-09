import argparse
from collections import Counter
import ctypes
import json
import math
import os
from pathlib import Path
import re

import rasterio
from rasterio.env import Env


_FUNCTIONS = {
    "GDALOpenEx": ([ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p),
    "GDALDatasetGetLayer": ([ctypes.c_void_p, ctypes.c_int], ctypes.c_void_p),
    "OGR_L_GetNextFeature": ([ctypes.c_void_p], ctypes.c_void_p),
    "OGR_F_GetFieldIndex": ([ctypes.c_void_p, ctypes.c_char_p], ctypes.c_int),
    "OGR_F_GetFieldAsString": ([ctypes.c_void_p, ctypes.c_int], ctypes.c_char_p),
    "OGR_F_GetStyleString": ([ctypes.c_void_p], ctypes.c_char_p),
    "OGR_F_GetGeometryRef": ([ctypes.c_void_p], ctypes.c_void_p),
    "OGR_G_ExportToJson": ([ctypes.c_void_p], ctypes.c_void_p),
    "VSIFree": ([ctypes.c_void_p], None),
    "OGR_F_Destroy": ([ctypes.c_void_p], None),
    "GDALClose": ([ctypes.c_void_p], None),
}
_PHASE_LAYER = re.compile(r"^PHASE[-_ ]?L([123])$", re.IGNORECASE)


def _gdal_library_path() -> Path:
    if os.name != "nt":
        raise RuntimeError("Der DXF-Import benötigt derzeit die Windows-Rasterio-Installation.")
    library_directory = Path(rasterio.__file__).resolve().parent.parent / "rasterio.libs"
    candidates = sorted(library_directory.glob("gdal-*.dll"))
    if len(candidates) != 1:
        raise RuntimeError("Die zu Rasterio gehörige GDAL-Bibliothek wurde nicht eindeutig gefunden.")
    return candidates[0]


def _configure_library(library):
    for name, (argument_types, result_type) in _FUNCTIONS.items():
        function = getattr(library, name)
        function.argtypes = argument_types
        function.restype = result_type


def _field(library, feature, name: str) -> str:
    index = library.OGR_F_GetFieldIndex(feature, name.encode("ascii"))
    if index < 0:
        return ""
    return (library.OGR_F_GetFieldAsString(feature, index) or b"").decode("utf-8", errors="replace")


def _geometry(library, feature):
    geometry = library.OGR_F_GetGeometryRef(feature)
    if not geometry:
        return None
    result = library.OGR_G_ExportToJson(geometry)
    if not result:
        return None
    try:
        return json.loads(ctypes.string_at(result))
    finally:
        library.VSIFree(result)


def _connection_marker(geometry: dict | None) -> dict | None:
    if not geometry:
        return None
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    if geometry_type == "Point" and len(coordinates) >= 2:
        return {"kind": "point", "center": [float(coordinates[0]), float(coordinates[1])], "radius": 0.0}
    if geometry_type == "MultiPoint":
        points = [point[:2] for point in coordinates if len(point) >= 2]
        if len(points) == 1:
            return {"kind": "point", "center": [float(value) for value in points[0]], "radius": 0.0}
        return None

    if geometry_type == "Polygon" and coordinates:
        coordinates = coordinates[0]
    if geometry_type not in {"LineString", "Polygon"} or len(coordinates) < 9:
        return None
    if math.dist(coordinates[0][:2], coordinates[-1][:2]) > 1e-6:
        return None

    ring = coordinates[:-1]
    center_x = sum(point[0] for point in ring) / len(ring)
    center_y = sum(point[1] for point in ring) / len(ring)
    radii = [math.hypot(point[0] - center_x, point[1] - center_y) for point in ring]
    mean_radius = sum(radii) / len(radii)
    if mean_radius <= 1e-6 or (max(radii) - min(radii)) / mean_radius > 0.12:
        return None
    return {
        "kind": "circle",
        "center": [center_x, center_y],
        "radius": mean_radius,
    }


def read_phase_plan(path: Path) -> dict:
    path = Path(path).resolve()
    if path.suffix.casefold() != ".dxf" or not path.is_file():
        raise ValueError(f"DXF-Datei nicht gefunden: {path}")

    library_path = _gdal_library_path()
    result = {
        "source": str(path),
        "coordinate_system": "dxf_native_unverified",
        "phase_lines": [],
        "connection_markers": [],
        "texts": [],
    }
    with os.add_dll_directory(str(library_path.parent)):
        library = ctypes.CDLL(str(library_path))
        _configure_library(library)
        with Env():
            dataset = library.GDALOpenEx(str(path).encode("utf-8"), 4, None, None, None)
            if not dataset:
                raise ValueError(f"DXF konnte nicht mit GDAL geöffnet werden: {path}")
            try:
                layer = library.GDALDatasetGetLayer(dataset, 0)
                if not layer:
                    raise ValueError(f"Die DXF enthält keine lesbare Objektebene: {path}")
                while True:
                    feature = library.OGR_L_GetNextFeature(layer)
                    if not feature:
                        break
                    try:
                        layer_name = _field(library, feature, "Layer")
                        text = _field(library, feature, "Text")
                        phase = _PHASE_LAYER.fullmatch(layer_name.strip())
                        geometry = _geometry(library, feature)
                        marker = _connection_marker(geometry)
                        if not phase and not text.strip() and marker is None:
                            continue
                        item = {
                            "layer": layer_name,
                            "handle": _field(library, feature, "EntityHandle"),
                            "geometry": geometry,
                        }
                        if phase:
                            item["phase"] = f"L{phase.group(1)}"
                            item["style"] = (library.OGR_F_GetStyleString(feature) or b"").decode("utf-8", errors="replace")
                            result["phase_lines"].append(item)
                        if text.strip():
                            result["texts"].append({**item, "text": text})
                        if marker is not None:
                            result["connection_markers"].append({**item, **marker, **({"phase": f"L{phase.group(1)}"} if phase else {})})
                    finally:
                        library.OGR_F_Destroy(feature)
            finally:
                library.GDALClose(dataset)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Phasenlayer und Beschriftungen eines schematischen DXF-Plans auslesen.")
    parser.add_argument("source", type=Path, help="DXF-Datei")
    parser.add_argument("--json", type=Path, help="Optionale JSON-Ausgabedatei; vorhandene Dateien werden nicht überschrieben")
    args = parser.parse_args()
    plan = read_phase_plan(args.source)
    if args.json is not None:
        with args.json.open("x", encoding="utf-8") as output:
            json.dump(plan, output, ensure_ascii=False, indent=2)
            output.write("\n")
        print("JSON:", args.json)
    counts = Counter(item["phase"] for item in plan["phase_lines"])
    print("Quelle:", plan["source"])
    print("Phasenobjekte:", ", ".join(f"{phase}: {counts[phase]}" for phase in sorted(counts)))
    print("Beschriftungen:", len(plan["texts"]))
    for item in plan["texts"]:
        if re.search(r"\bL[123]\s+L[123]\s+L[123]\b", item["text"], re.IGNORECASE):
            print("Leiterfolge:", item["text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())