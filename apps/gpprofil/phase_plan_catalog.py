"""Build a reusable LF-plan catalog; run with `python -m apps.gpprofil.phase_plan_catalog`."""

import argparse
import csv
from datetime import datetime
import itertools
import json
import math
from pathlib import Path
import re

from apps.gpprofil.dwg_convert import export_model_to_dxf
from apps.gpprofil.dxf_phase_plan import read_phase_plan
from apps.gpprofil.source_data import matching_uw_sequence


PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DWG_DIR = PROJECT_DIR / "input" / "LFPlan"
DEFAULT_DXF_DIR = Path(__file__).parent / "output" / "LFPlan_DXF"
DEFAULT_MAINTENANCE_CSV = Path(__file__).parent / "input" / "Input Schaden alle.csv"
DEFAULT_CATALOG = Path(__file__).parent / "output" / "LFPlan_Katalog.json"
DEFAULT_MAST_CSV = Path(__file__).parent / "output" / "LFPlan_Mastfolge.csv"
DEFAULT_CHANGE_CSV = Path(__file__).parent / "output" / "LFPlan_Phasewechsel_Kandidaten.csv"
_PHASE_ORDER = re.compile(r"\b(L[123])\s+(L[123])\s+(L[123])\b", re.IGNORECASE)
_MAST_NUMBER_PATTERN = r"(?:\d+[A-Z]*|[A-Z]+\d+[A-Z]*|[A-Z]+\s+[IVX]+)"
_MAST_LABEL = re.compile(rf"^M\s*\.\s*Nr\s*\.\s*({_MAST_NUMBER_PATTERN})$", re.IGNORECASE)
_MAST_ONLY = re.compile(r"^M\s*\.\s*Nr\s*\.?$", re.IGNORECASE)
_MAST_NUMBER = re.compile(rf"^{_MAST_NUMBER_PATTERN}$", re.IGNORECASE)
_PHASE_NOTE_MAX_DISTANCE_CAD = 15.0
_DATE_PATTERNS = (
    (re.compile(r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})(?!\d)"), "%Y-%m-%d"),
    (re.compile(r"(?<!\d)(\d{2})[._-](\d{2})[._-](\d{4})(?!\d)"), "%d.%m.%Y"),
)
_SWITCH_DISTANCE_CAD = 15.0


def _normalise_name(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def _plan_name_key(filename: str) -> str:
    normalized = _normalise_name(Path(filename).stem)
    return re.sub(r"stand\d{8}$", "", normalized)


def _drawing_date(filename: str) -> str:
    for pattern, date_format in _DATE_PATTERNS:
        match = pattern.search(filename)
        if match:
            date_text = "-".join(match.groups()) if date_format == "%Y-%m-%d" else ".".join(match.groups())
            try:
                return datetime.strptime(date_text, date_format).date().isoformat()
            except ValueError:
                return ""
    return ""


def _point(geometry: dict | None) -> list[float] | None:
    if not geometry:
        return None
    coordinates = geometry.get("coordinates")
    while coordinates and isinstance(coordinates[0], list):
        coordinates = coordinates[0]
    if len(coordinates or []) >= 2 and isinstance(coordinates[0], (int, float)):
        return [float(coordinates[0]), float(coordinates[1])]
    return None


def _line_parts(geometry: dict | None) -> list[list[list[float]]]:
    if not geometry:
        return []
    if geometry.get("type") == "LineString":
        return [geometry.get("coordinates", [])]
    if geometry.get("type") == "MultiLineString":
        return geometry.get("coordinates", [])
    return []


def _extract_text_records(plan: dict) -> list[dict]:
    records = []
    for item in plan.get("texts", []):
        text = " ".join(str(item.get("text", "")).split())
        if not text:
            continue
        records.append({
            "text": text,
            "point_cad": _point(item.get("geometry")),
            "handle": item.get("handle", ""),
        })
    return records


def _repair_conductor_encoding(text: str) -> str:
    if not any(marker in text for marker in ("\u00c2", "\u00c3")):
        return text
    try:
        return text.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _extract_conductor_rows(text_records: list[dict], max_horizontal_gap: float = 60.0, row_tolerance: float = 0.75) -> list[dict]:
    unique = {}
    for item in text_records:
        point = item.get("point_cad")
        key = (item["text"], tuple(point[:2]) if point else None)
        if key not in unique:
            unique[key] = {**item, "handles": []}
        handle = item.get("handle", "")
        if handle and handle not in unique[key]["handles"]:
            unique[key]["handles"].append(handle)
    text_records = list(unique.values())
    rows = []
    for label in text_records:
        if not re.fullmatch(r"LS\s*:?", label["text"].strip(), re.IGNORECASE) or not label.get("point_cad"):
            continue
        label_x, label_y = label["point_cad"][:2]
        candidates = [
            item for item in text_records
            if item.get("point_cad") and item is not label
            and 0 < item["point_cad"][0] - label_x <= max_horizontal_gap
            and abs(item["point_cad"][1] - label_y) <= row_tolerance
            and re.search(r"\d", item["text"])
            and re.search(r"(?:al\s*/?\s*st|accc|almelec|acsr|\btal\b|\bstalum\b|\bna2yhca?y\b|\bal(?:\d+[a-z]?)?\b|\bhacin\d+[a-z]*\b)", item["text"], re.IGNORECASE)
        ]
        mast_ranges = []
        for item in text_records:
            if not item.get("point_cad") or not 0 < label_x - item["point_cad"][0] <= max_horizontal_gap:
                continue
            if abs(item["point_cad"][1] - label_y) > 2.5:
                continue
            match = re.fullmatch(r"\s*(\d+[a-z]*|portal(?:\s+[a-z]+)?)\s*[-–]\s*(\d+[a-z]*|portal(?:\s+[a-z]+)?)\s*", item["text"], re.IGNORECASE)
            if match:
                mast_ranges.append({"start": match.group(1), "end": match.group(2), "text": item["text"],
                                    "handle": item.get("handle", ""), "handles": item["handles"], "point_cad": item["point_cad"]})
        rows.append({
            "label_handle": label.get("handle", ""),
            "label_handles": label["handles"],
            "label_point_cad": label["point_cad"],
            "candidates": [{"text": _repair_conductor_encoding(item["text"]), "raw_text": item["text"], "handle": item.get("handle", ""), "handles": item["handles"], "point_cad": item["point_cad"]} for item in candidates],
            "mast_ranges": mast_ranges,
            "status": "eindeutige_zeile_ungeprueft" if len(candidates) == 1 else "mehrdeutig" if candidates else "kein_seiltext",
        })
    return rows


def _conductor_review_rows(catalog: dict, maintenance_records: list[dict]) -> list[dict]:
    rows = []
    mast_lookup = {}
    for record in maintenance_records:
        key = ((record.get("Stammleitung") or "").strip(), (record.get("Trasse") or "").strip(),
               (record.get("Mastnummer") or "").strip().casefold())
        mast_lookup.setdefault(key, []).append(record)
    def endpoint_records(route_key, number):
        direct = mast_lookup.get((*route_key, number), [])
        if direct or number != "portal":
            return direct
        return [record for (line, route, mast), records in mast_lookup.items()
                if (line, route) == route_key and re.search(r"\bportal\b", mast)
                for record in records]
    for plan in catalog.get("plans", []):
        plan_bls = sorted({
            number
            for item in plan.get("texts", [])
            for match in re.finditer(r"\bBL\s*(?:(?:-\s*)?Nr\.?\s*|[.:\-]\s*)?(\d{3,5}(?:\s*[,/;]\s*\d{3,5})*)\b", item.get("text", ""), re.IGNORECASE)
            for number in re.findall(r"\d{3,5}", match.group(1))
        })
        for item in _extract_conductor_rows(plan.get("texts", [])):
            candidates = item["candidates"]
            ranges = item["mast_ranges"]
            matched_routes = []
            partial_route = None
            if len(ranges) == 1:
                start = ranges[0]["start"].strip().casefold()
                end = ranges[0]["end"].strip().casefold()
                for route in plan.get("routes", []):
                    route_key = (route.get("stammleitung", ""), route.get("trasse", ""))
                    first, last = endpoint_records(route_key, start), endpoint_records(route_key, end)
                    if len(first) != 1 or len(last) != 1:
                        if len(plan.get("routes", [])) == 1 and len(first) <= 1 and len(last) <= 1 and start.isdecimal() and end.isdecimal():
                            partial_route = {"trasse": route["trasse"], "stammleitung": route["stammleitung"], "bl": ""}
                        continue
                    first_bl = (first[0].get("Bauleitnummer (**)") or "").strip()
                    last_bl = (last[0].get("Bauleitnummer (**)") or "").strip()
                    if plan_bls and first_bl and last_bl and first_bl != last_bl:
                        continue
                    verified_bl = first_bl if first_bl and first_bl == last_bl and first_bl in plan_bls else ""
                    matched_routes.append({"trasse": route["trasse"], "stammleitung": route["stammleitung"], "bl": verified_bl})
            partial = not matched_routes and partial_route is not None
            if partial:
                matched_routes = [partial_route]
            status = "mehrdeutiger_seiltext" if len(candidates) > 1 else "kein_seiltext" if not candidates else "mastbereich_nicht_eindeutig" if len(ranges) != 1 else "BL_und_trasse_nicht_eindeutig" if len(matched_routes) != 1 else "kandidat_plan_mastbereich_ungeprueft" if partial else "kandidat_ungeprueft" if matched_routes[0]["bl"] else "kandidat_ohne_BL_ungeprueft"
            rows.append({
                "Quelle_DWG": plan.get("source_dwg", ""),
                "Quelle_DXF": plan.get("dxf_path", ""),
                "BL_im_Plan": ", ".join(plan_bls),
                "BL_Kandidat": matched_routes[0]["bl"] if len(matched_routes) == 1 else "",
                "Trasse_Kandidat": matched_routes[0]["trasse"] if len(matched_routes) == 1 else "",
                "Stammleitung_Kandidat": matched_routes[0]["stammleitung"] if len(matched_routes) == 1 else "",
                "Mast_von": ranges[0]["start"] if len(ranges) == 1 else "",
                "Mast_bis": ranges[0]["end"] if len(ranges) == 1 else "",
                "Mastbereich_Text": ranges[0]["text"] if len(ranges) == 1 else "; ".join(value["text"] for value in ranges),
                "Leiterseil_Text": candidates[0]["text"] if len(candidates) == 1 else "; ".join(value["text"] for value in candidates),
                "Leiterseil_Rohtext": candidates[0]["raw_text"] if len(candidates) == 1 else "; ".join(value["raw_text"] for value in candidates),
                "LS_Handle": ", ".join(item["label_handles"]),
                "Seil_Handle": ", ".join(candidates[0]["handles"]) if len(candidates) == 1 else "",
                "Mastbereich_Handle": ", ".join(ranges[0]["handles"]) if len(ranges) == 1 else "",
                "LS_Koordinate_CAD": json.dumps(item["label_point_cad"]),
                "Status": status,
            })
    return rows


def _read_missing_conductor_texts(catalog: dict, dxf_dir: Path) -> list[str]:
    errors = []
    for plan in catalog.get("plans", []):
        if plan.get("texts") or not plan.get("source_dwg"):
            continue
        path = Path(dxf_dir) / (Path(plan["source_dwg"]).stem + ".dxf")
        if not path.is_file():
            continue
        try:
            plan["texts"] = _extract_text_records(read_phase_plan(path))
            try:
                plan["dxf_path"] = str(path.resolve().relative_to(PROJECT_DIR)).replace("\\", "/")
            except ValueError:
                plan["dxf_path"] = str(path.resolve())
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            errors.append(f"{path.name}: {error}")
    return errors


def _extract_mast_labels(text_records: list[dict]) -> list[dict]:
    labels = []
    for record in text_records:
        text = record["text"]
        point = record["point_cad"]
        match = _MAST_LABEL.fullmatch(text)
        if match and point:
            labels.append({
                "mast_number": match.group(1),
                "text": text,
                "point_cad": point,
                "handle": record["handle"],
                "method": "combined_text",
            })
            continue
        if not _MAST_ONLY.fullmatch(text) or not point:
            continue
        nearby = []
        for candidate in text_records:
            number = candidate["text"]
            candidate_point = candidate["point_cad"]
            if not candidate_point or not _MAST_NUMBER.fullmatch(number):
                continue
            distance = math.dist(point, candidate_point)
            if distance <= 12.0:
                nearby.append((distance, number, candidate))
        nearby.sort(key=lambda item: (item[0], item[1]))
        if nearby and (len(nearby) == 1 or nearby[1][0] - nearby[0][0] >= 1.0):
            distance, number, candidate = nearby[0]
            labels.append({
                "mast_number": number,
                "text": f"{text} {number}",
                "point_cad": point,
                "handle": record["handle"],
                "number_handle": candidate["handle"],
                "number_text_distance_cad": round(distance, 3),
                "method": "nearby_number_text",
            })
    return labels


def _mast_sort_key(value: str) -> tuple[int, str]:
    match = re.match(r"\s*(\d+)(.*)", value)
    return (int(match.group(1)), match.group(2).casefold()) if match else (10**9, value.casefold())


def _maintenance_routes(path: Path, plan_stem: str) -> list[dict]:
    if not path.is_file():
        return []
    groups = {}
    candidates = {}
    with path.open("r", encoding="latin1", newline="") as source:
        reader = csv.DictReader(source, delimiter=";")
        for row in reader:
            line = (row.get("Stammleitung") or "").strip()
            route = (row.get("Trasse") or "").strip()
            mast_number = (row.get("Mastnummer") or "").strip()
            if not line or not route or not mast_number or line == "#NV" or route == "#NV":
                continue
            if not matching_uw_sequence(plan_stem, line):
                continue
            key = (line, route)
            candidates.setdefault(key, set()).add(mast_number)
    exact_lines = {line for line, _ in candidates if _normalise_name(line) == _plan_name_key(plan_stem)}
    candidate_lines = exact_lines or {line for line, _ in candidates}
    if len({_normalise_name(line) for line in candidate_lines}) == 1:
        groups = {key: numbers for key, numbers in candidates.items() if key[0] in candidate_lines}
    return [
        {"stammleitung": line, "trasse": route, "mast_numbers": sorted(numbers, key=_mast_sort_key)}
        for (line, route), numbers in sorted(groups.items())
    ]


def _phase_order_notes(text_records: list[dict], mast_labels: list[dict]) -> list[dict]:
    notes = []
    for record in text_records:
        match = _PHASE_ORDER.search(record["text"])
        if not match:
            continue
        point = record["point_cad"]
        nearest = min(
            ((math.dist(point, mast["point_cad"]), mast) for mast in mast_labels),
            default=(None, None),
            key=lambda item: item[0] if item[0] is not None else math.inf,
        ) if point else (None, None)
        notes.append({
            "sequence": [phase.upper() for phase in match.groups()],
            "text": record["text"],
            "point_cad": point,
            "nearest_mast": nearest[1]["mast_number"] if nearest[1] else "",
            "distance_to_nearest_mast_cad": round(nearest[0], 3) if nearest[0] is not None else None,
            "handle": record["handle"],
        })
    return notes


def _segment_intersections(first: list[list[float]], second: list[list[float]]) -> list[list[float]]:
    intersections = []
    for start_a, end_a in zip(first, first[1:]):
        direction_a = (end_a[0] - start_a[0], end_a[1] - start_a[1])
        for start_b, end_b in zip(second, second[1:]):
            direction_b = (end_b[0] - start_b[0], end_b[1] - start_b[1])
            determinant = direction_a[0] * direction_b[1] - direction_a[1] * direction_b[0]
            if abs(determinant) < 1e-9:
                continue
            delta = (start_b[0] - start_a[0], start_b[1] - start_a[1])
            along_a = (delta[0] * direction_b[1] - delta[1] * direction_b[0]) / determinant
            along_b = (delta[0] * direction_a[1] - delta[1] * direction_a[0]) / determinant
            if -1e-9 <= along_a <= 1 + 1e-9 and -1e-9 <= along_b <= 1 + 1e-9:
                intersections.append([
                    start_a[0] + along_a * direction_a[0],
                    start_a[1] + along_a * direction_a[1],
                ])
    return intersections


def _phase_change_candidates(phase_lines: list[dict], mast_labels: list[dict]) -> list[dict]:
    line_parts = []
    for item in phase_lines:
        for part in _line_parts(item.get("geometry")):
            if len(part) >= 2:
                line_parts.append((item.get("phase", ""), item.get("handle", ""), part))
    candidates = []
    seen = set()
    for index, (phase_a, handle_a, line_a) in enumerate(line_parts):
        for phase_b, handle_b, line_b in line_parts[index + 1:]:
            if phase_a == phase_b:
                continue
            for point in _segment_intersections(line_a, line_b):
                nearest = min(
                    ((math.dist(point, mast["point_cad"]), mast) for mast in mast_labels),
                    default=(None, None),
                    key=lambda item: item[0] if item[0] is not None else math.inf,
                )
                distance, mast = nearest
                key = (tuple(round(value, 3) for value in point), *sorted((phase_a, phase_b)))
                if key in seen:
                    continue
                seen.add(key)
                candidates.append({
                    "phase_pair": sorted((phase_a, phase_b)),
                    "point_cad": [round(value, 3) for value in point],
                    "mast_number_candidate": mast["mast_number"] if mast and distance <= _SWITCH_DISTANCE_CAD else "",
                    "distance_to_mast_cad": round(distance, 3) if distance is not None else None,
                    "status": "candidate_near_mast" if mast and distance <= _SWITCH_DISTANCE_CAD else "unassigned",
                    "handles": [handle_a, handle_b],
                })
    return sorted(candidates, key=lambda item: (
        item["mast_number_candidate"], item["distance_to_mast_cad"] or math.inf, item["phase_pair"]
    ))


def _distance_to_line(point: list[float], line: list[list[float]]) -> float:
    best = math.inf
    for start, end in zip(line, line[1:]):
        delta_x = end[0] - start[0]
        delta_y = end[1] - start[1]
        length_squared = delta_x * delta_x + delta_y * delta_y
        fraction = (
            ((point[0] - start[0]) * delta_x + (point[1] - start[1]) * delta_y) / length_squared
            if length_squared
            else 0.0
        )
        fraction = max(0.0, min(1.0, fraction))
        projection = [start[0] + fraction * delta_x, start[1] + fraction * delta_y]
        best = min(best, math.dist(point, projection))
    return best


def _phase_layouts_at_masts(phase_lines: list[dict], mast_labels: list[dict]) -> list[dict]:
    lines = [
        (item.get("phase", ""), part)
        for item in phase_lines
        for part in _line_parts(item.get("geometry"))
        if len(part) >= 2
    ]
    labels_by_strand = {}
    for label in mast_labels:
        match = re.match(r"\s*(\d+)(.*)", label["mast_number"])
        if not match:
            continue
        number = int(match.group(1))
        strand = match.group(2).casefold()
        labels_by_strand.setdefault(strand, []).append((number, label["mast_number"], label["point_cad"]))

    layouts = []
    for strand, anchors in labels_by_strand.items():
        anchors.sort(key=lambda item: (item[0], item[1].casefold()))
        for index, (number, mast_number, point) in enumerate(anchors):
            previous = anchors[max(index - 1, 0)][2]
            following = anchors[min(index + 1, len(anchors) - 1)][2]
            direction_x = following[0] - previous[0]
            direction_y = following[1] - previous[1]
            direction_length = math.hypot(direction_x, direction_y)
            if direction_length <= 1e-9:
                continue
            tangent = (direction_x / direction_length, direction_y / direction_length)
            normal = (-tangent[1], tangent[0])
            candidates = []
            for station_shift in range(-40, 41, 5):
                origin = [
                    point[0] + station_shift * tangent[0],
                    point[1] + station_shift * tangent[1],
                ]
                lateral_by_phase = {phase: set() for phase in ("L1", "L2", "L3")}
                for phase, line in lines:
                    if phase not in lateral_by_phase:
                        continue
                    for start, end in zip(line, line[1:]):
                        start_station = (start[0] - origin[0]) * tangent[0] + (start[1] - origin[1]) * tangent[1]
                        end_station = (end[0] - origin[0]) * tangent[0] + (end[1] - origin[1]) * tangent[1]
                        if start_station == end_station or not min(start_station, end_station) <= 0 <= max(start_station, end_station):
                            continue
                        fraction = -start_station / (end_station - start_station)
                        crossing = [
                            start[0] + fraction * (end[0] - start[0]),
                            start[1] + fraction * (end[1] - start[1]),
                        ]
                        lateral = (crossing[0] - origin[0]) * normal[0] + (crossing[1] - origin[1]) * normal[1]
                        if abs(lateral) <= 100:
                            lateral_by_phase[phase].add(round(lateral, 1))

                if any(not lateral_by_phase[phase] for phase in ("L1", "L2", "L3")):
                    continue
                for positions in itertools.product(*(sorted(lateral_by_phase[phase]) for phase in ("L1", "L2", "L3"))):
                    ordered = sorted(zip(positions, ("L1", "L2", "L3")))
                    gaps = [ordered[1][0] - ordered[0][0], ordered[2][0] - ordered[1][0]]
                    if not all(2.5 <= gap <= 8.0 for gap in gaps):
                        continue
                    center = sum(position for position, _ in ordered) / 3
                    score = abs(gaps[0] - 5.0) + abs(gaps[1] - 5.0) + abs(station_shift) * 0.05
                    candidates.append((center, score, ordered, station_shift))

            groups = []
            if candidates:
                station = min((item[3] for item in candidates), key=lambda shift: (abs(shift), shift))
                used_positions = set()
                for center, score, ordered, station_shift in sorted(candidates, key=lambda item: item[1]):
                    if station_shift != station or any((phase, position) in used_positions for position, phase in ordered):
                        continue
                    used_positions.update((phase, position) for position, phase in ordered)
                    groups.append({
                        "center_lateral_cad": round(center, 2),
                        "station_shift_cad": station_shift,
                        "phase_order": [phase for _, phase in ordered],
                        "phase_positions_cad": {phase: round(position, 2) for position, phase in ordered},
                        "spacing_score": round(score, 2),
                    })
            groups.sort(key=lambda group: group["center_lateral_cad"])
            if groups:
                layouts.append({
                    "mast_number": mast_number,
                    "mast_number_base": number,
                    "strand": strand,
                    "point_cad": point,
                    "system_groups": groups[:4],
                    "status": "derived_from_phase_line_cross_sections",
                })
    return layouts


def _phase_edges_by_route(
    phase_lines: list[dict],
    mast_labels: list[dict],
    routes: list[dict],
    max_mast_distance_cad: float = 25.0,
    max_span_length_cad: float = 180.0,
) -> dict[str, list[dict]]:
    lines = []
    for item in phase_lines:
        for part in _line_parts(item.get("geometry")):
            length = sum(math.dist(start[:2], end[:2]) for start, end in zip(part, part[1:]))
            if length >= 30.0:
                lines.append((item.get("phase", ""), part))

    edges_by_route = {}
    for route in routes:
        route_key = route["trasse"]
        route_masts = {number.casefold() for number in route["mast_numbers"]}
        anchors = [label for label in mast_labels if label["mast_number"].casefold() in route_masts]
        phases_by_edge = {}
        for phase, line in lines:
            hits = []
            cumulative = 0.0
            for start, end in zip(line, line[1:]):
                delta_x = end[0] - start[0]
                delta_y = end[1] - start[1]
                segment_length = math.hypot(delta_x, delta_y)
                for anchor in anchors:
                    distance, fraction = _project_to_segment(anchor["point_cad"], start, end)
                    if distance <= max_mast_distance_cad:
                        hits.append((cumulative + fraction * segment_length, anchor["mast_number"]))
                cumulative += segment_length
            hits.sort(key=lambda hit: (hit[0], hit[1].casefold()))
            ordered_hits = []
            for station, mast_number in hits:
                if ordered_hits and ordered_hits[-1][1].casefold() == mast_number.casefold():
                    continue
                if ordered_hits and abs(ordered_hits[-1][0] - station) < 5.0:
                    continue
                ordered_hits.append((station, mast_number))
            for first, second in zip(ordered_hits, ordered_hits[1:]):
                span = second[0] - first[0]
                if span < 5.0 or span > max_span_length_cad:
                    continue
                edge_key = tuple(sorted((first[1].casefold(), second[1].casefold())))
                phases_by_edge.setdefault(edge_key, {"mast_numbers": sorted((first[1], second[1]), key=_mast_sort_key), "phases": set()})["phases"].add(phase)
        edges_by_route[route_key] = [
            {"mast_numbers": edge["mast_numbers"], "phases": sorted(edge["phases"])}
            for edge in phases_by_edge.values()
            if edge["phases"]
        ]
    return edges_by_route


def _phase_edges_for_route(phase_edges_by_route: dict, route_name: str) -> list[dict]:
    normalized_route = _normalise_name(route_name)
    matches = [
        edges for route, edges in phase_edges_by_route.items()
        if _normalise_name(route) == normalized_route
    ]
    return matches[0] if len(matches) == 1 else []


def _project_to_segment(point: list[float], start: list[float], end: list[float]) -> tuple[float, float]:
    delta_x = end[0] - start[0]
    delta_y = end[1] - start[1]
    length_squared = delta_x * delta_x + delta_y * delta_y
    fraction = (
        ((point[0] - start[0]) * delta_x + (point[1] - start[1]) * delta_y) / length_squared
        if length_squared
        else 0.0
    )
    fraction = max(0.0, min(1.0, fraction))
    projection = [start[0] + fraction * delta_x, start[1] + fraction * delta_y]
    return math.dist(point, projection), fraction


def _vertical_link_candidates(
    connection_markers: list[dict],
    phase_lines: list[dict],
    mast_labels: list[dict],
    phase_distance_cad: float = 3.0,
    mast_distance_cad: float = 25.0,
) -> list[dict]:
    line_parts = [
        (item.get("phase", ""), item.get("handle", ""), part)
        for item in phase_lines
        for part in _line_parts(item.get("geometry"))
        if len(part) >= 2
    ]
    result = []
    for marker in connection_markers:
        point = marker.get("center")
        if not point:
            continue
        phase_hits = []
        for phase in ("L1", "L2", "L3"):
            if marker.get("phase") and marker["phase"] != phase:
                continue
            nearby_handles = sorted({
                handle for line_phase, handle, part in line_parts
                if line_phase == phase and handle != marker.get("handle")
                and _distance_to_line(point, part) <= phase_distance_cad
            })
            if nearby_handles:
                phase_hits.append({"phase": phase, "source_handles": nearby_handles})
        if not marker.get("phase") and sum(len(hit["source_handles"]) for hit in phase_hits) < 2:
            continue
        mast_distance, mast = min(
            ((math.dist(point, label["point_cad"]), label) for label in mast_labels),
            default=(None, None),
            key=lambda item: item[0] if item[0] is not None else math.inf,
        )
        result.append({
            "mast_number_candidate": mast["mast_number"] if mast and mast_distance <= mast_distance_cad else "",
            "distance_to_mast_cad": round(mast_distance, 3) if mast_distance is not None else None,
            "point_cad": point,
            "kind": marker.get("kind", "point"),
            "layer": marker.get("layer", ""),
            "handle": marker.get("handle", ""),
            "phase": marker.get("phase", ""),
            "nearby_phases": phase_hits,
            "status": (
                "vertical_link_candidate"
                if mast and mast_distance <= mast_distance_cad and not marker.get("phase")
                else "unassigned_marker"
            ),
        })
    return result


def _line_labels(text_records: list[dict]) -> tuple[list[str], list[str]]:
    substations = sorted({
        record["text"] for record in text_records
        if re.search(r"\b(?:UW|SW)\b|(?:Umbindung|Anschluss)\s+UW", record["text"], re.IGNORECASE)
    })
    routes = sorted({
        record["text"] for record in text_records
        if len(re.findall(r"\s[-–]\s", record["text"])) >= 2
        and len(record["text"]) < 120
    })
    return routes, substations


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _vertical_link_rows(catalog: dict) -> list[dict]:
    rows = []
    for plan in catalog.get("plans", []):
        for link in plan.get("vertical_link_candidates", []):
            rows.append({
                "source_dwg": plan.get("source_dwg", ""),
                "point_cad": json.dumps(link.get("point_cad")),
                "phase": link.get("phase", ""),
                "source_handle": link.get("handle", ""),
                "mast_number_candidate": link.get("mast_number_candidate", ""),
                "distance_to_mast_cad": link.get("distance_to_mast_cad"),
                "nearby_phase_lines": json.dumps(link.get("nearby_phases", []), ensure_ascii=False),
                "status": link.get("status", ""),
            })
    return rows


def build_catalog(
    dwg_dir: Path = DEFAULT_DWG_DIR,
    dxf_dir: Path = DEFAULT_DXF_DIR,
    maintenance_csv: Path = DEFAULT_MAINTENANCE_CSV,
    catalog_path: Path = DEFAULT_CATALOG,
    mast_csv: Path = DEFAULT_MAST_CSV,
    change_csv: Path = DEFAULT_CHANGE_CSV,
    export_missing: bool = True,
) -> dict:
    dwg_dir = Path(dwg_dir)
    dxf_dir = Path(dxf_dir)
    catalog_path = Path(catalog_path)
    previous_plans = {}
    if catalog_path.is_file():
        try:
            previous_catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            previous_plans = {
                plan.get("source_dwg", ""): plan
                for plan in previous_catalog.get("plans", [])
            }
        except (OSError, json.JSONDecodeError):
            previous_plans = {}
    plans = []
    mast_rows = []
    change_rows = []
    cad_session_blocked = False
    for source in sorted(dwg_dir.glob("*.dwg"), key=lambda path: path.name.casefold()):
        dxf_path = dxf_dir / f"{source.stem}.dxf"
        export_status = "already_present" if dxf_path.is_file() else "missing"
        export_error = ""
        if not dxf_path.is_file() and export_missing and not cad_session_blocked:
            try:
                export_model_to_dxf(source, dxf_path)
                export_status = "exported"
            except (OSError, RuntimeError, ValueError) as error:
                export_error = str(error)
                if "CAD-Sitzung ist bereits aktiv" in export_error:
                    cad_session_blocked = True
                    export_status = "blocked_active_cad_session"
                else:
                    export_status = "export_failed"
        elif not dxf_path.is_file() and cad_session_blocked:
            export_status = "skipped_active_cad_session"
        elif not dxf_path.is_file() and not export_missing:
            source_key = str(source.relative_to(PROJECT_DIR)).replace("\\", "/")
            export_status = previous_plans.get(source_key, {}).get("export_status", "missing")

        plan_record = {
            "source_dwg": str(source.relative_to(PROJECT_DIR)).replace("\\", "/"),
            "drawing_date": _drawing_date(source.name),
            "source_modified": datetime.fromtimestamp(source.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            "dxf_path": str(dxf_path.relative_to(PROJECT_DIR)).replace("\\", "/") if dxf_path.is_file() else "",
            "export_status": export_status,
            "export_error": export_error,
            "plan_key": source.stem,
            "routes": _maintenance_routes(maintenance_csv, source.stem),
            "route_labels": [],
            "substation_labels": [],
            "mast_labels": [],
            "phase_layouts": [],
            "phase_order_notes": [],
            "phase_change_candidates": [],
            "vertical_link_candidates": [],
            "connection_markers": [],
            "phase_lines": [],
            "texts": [],
        }
        if dxf_path.is_file():
            try:
                parsed = read_phase_plan(dxf_path)
                text_records = _extract_text_records(parsed)
                mast_labels = _extract_mast_labels(text_records)
                phase_layouts = _phase_layouts_at_masts(parsed["phase_lines"], mast_labels)
                phase_order_notes = _phase_order_notes(text_records, mast_labels)
                phase_changes = _phase_change_candidates(parsed["phase_lines"], mast_labels)
                phase_edges_by_route = _phase_edges_by_route(
                    parsed["phase_lines"],
                    mast_labels,
                    plan_record["routes"],
                )
                vertical_links = _vertical_link_candidates(
                    parsed.get("connection_markers", []),
                    parsed["phase_lines"],
                    mast_labels,
                )
                route_labels, substation_labels = _line_labels(text_records)
                plan_record.update({
                    "coordinate_system": parsed.get("coordinate_system", "dxf_native_unverified"),
                    "phase_counts": {
                        phase: sum(item.get("phase") == phase for item in parsed["phase_lines"])
                        for phase in ("L1", "L2", "L3")
                    },
                    "route_labels": route_labels,
                    "substation_labels": substation_labels,
                    "mast_labels": mast_labels,
                    "phase_layouts": phase_layouts,
                    "phase_order_notes": phase_order_notes,
                    "phase_change_candidates": phase_changes,
                    "phase_edges_by_route": phase_edges_by_route,
                    "vertical_link_candidates": vertical_links,
                    "connection_markers": parsed.get("connection_markers", []),
                    "phase_lines": parsed["phase_lines"],
                    "texts": text_records,
                })
                plan_record["export_status"] = export_status
                route_names = plan_record["routes"] or [{"stammleitung": "", "trasse": "", "mast_numbers": []}]
                for route in route_names:
                    ordered_masts = route["mast_numbers"] or [item["mast_number"] for item in mast_labels]
                    for sequence_index, mast_number in enumerate(ordered_masts, start=1):
                        phase_layout = next(
                            (
                                item for item in phase_layouts
                                if item["mast_number"].casefold() == mast_number.casefold()
                            ),
                            None,
                        )
                        nearest_note = min(
                            (
                                (math.dist(note["point_cad"], mast["point_cad"]), note)
                                for note in phase_order_notes
                                for mast in mast_labels
                                if mast["mast_number"].casefold() == mast_number.casefold()
                                and note["point_cad"] is not None
                            ),
                            default=(None, None),
                            key=lambda item: item[0] if item[0] is not None else math.inf,
                        )
                        if nearest_note[0] is not None and nearest_note[0] > _PHASE_NOTE_MAX_DISTANCE_CAD:
                            nearest_note = (None, None)
                        changes = [
                            item for item in phase_changes
                            if item["mast_number_candidate"].casefold() == mast_number.casefold()
                        ]
                        mast_rows.append({
                            "source_dwg": source.name,
                            "drawing_date": plan_record["drawing_date"],
                            "stammleitung": route["stammleitung"],
                            "trasse": route["trasse"],
                            "sequence_index": sequence_index,
                            "mast_number": mast_number,
                            "phase_layouts": json.dumps(phase_layout["system_groups"], ensure_ascii=False) if phase_layout else "",
                            "phase_order_note": " ".join(nearest_note[1]["sequence"]) if nearest_note[1] else "",
                            "phase_order_note_distance_cad": round(nearest_note[0], 3) if nearest_note[0] is not None else "",
                            "phase_order_note_status": "near_mast" if nearest_note[1] else "not_assigned",
                            "phase_change_candidate": bool(changes),
                            "vertical_link_candidate": any(
                                link["status"] == "vertical_link_candidate"
                                and link["mast_number_candidate"].casefold() == mast_number.casefold()
                                for link in vertical_links
                            ),
                            "phase_change_pairs": ";".join("-".join(item["phase_pair"]) for item in changes),
                            "phase_change_status": "candidate_near_mast" if changes else "not_detected",
                        })
                for item in phase_changes:
                    change_rows.append({
                        "source_dwg": source.name,
                        "drawing_date": plan_record["drawing_date"],
                        "stammleitung": ";".join(route["stammleitung"] for route in plan_record["routes"]),
                        "trasse": ";".join(route["trasse"] for route in plan_record["routes"]),
                        "mast_number_candidate": item["mast_number_candidate"],
                        "phase_pair": "-".join(item["phase_pair"]),
                        "distance_to_mast_cad": item["distance_to_mast_cad"],
                        "status": item["status"],
                        "point_cad": json.dumps(item["point_cad"]),
                        "source_handles": ";".join(item["handles"]),
                    })
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                plan_record["parse_error"] = str(error)
        plans.append(plan_record)

    catalog = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "coordinate_note": "DXF-Koordinaten sind lokale CAD-Koordinaten, keine Georeferenz.",
        "phase_change_note": "Schnittpunkte nahe Mastlabels sind Kandidaten und fachlich zu bestaetigen.",
        "plans": plans,
    }
    catalog_path = Path(catalog_path)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_csv(
        mast_csv,
        mast_rows,
        [
            "source_dwg", "drawing_date", "stammleitung", "trasse", "sequence_index", "mast_number",
            "phase_layouts", "phase_order_note", "phase_order_note_distance_cad", "phase_change_candidate",
            "vertical_link_candidate", "phase_order_note_status", "phase_change_pairs", "phase_change_status",
        ],
    )
    _write_csv(
        change_csv,
        change_rows,
        [
            "source_dwg", "drawing_date", "stammleitung", "trasse", "mast_number_candidate",
            "phase_pair", "distance_to_mast_cad", "status", "point_cad", "source_handles",
        ],
    )
    _write_csv(
        catalog_path.with_name(catalog_path.stem + "_Steilverbindungen.csv"),
        _vertical_link_rows(catalog),
        ["source_dwg", "point_cad", "phase", "source_handle", "mast_number_candidate", "distance_to_mast_cad", "nearby_phase_lines", "status"],
    )
    return catalog


def main() -> int:
    parser = argparse.ArgumentParser(description="LF-Plan-Katalog oder Beseilungs-Prüfbericht erstellen")
    parser.add_argument("--beseilung-katalog", type=Path, help="Vorhandenen LF-Plan-Katalog für Beseilungsprüfung verwenden")
    parser.add_argument("--beseilung-ausgabe", type=Path, help="Neue CSV-Datei für ungeprüfte Beseilungskandidaten")
    parser.add_argument("--instandhaltung", type=Path, default=DEFAULT_MAINTENANCE_CSV, help="CSV mit Mast- und Bauleitnummern")
    args = parser.parse_args()
    if bool(args.beseilung_katalog) != bool(args.beseilung_ausgabe):
        parser.error("--beseilung-katalog und --beseilung-ausgabe müssen gemeinsam angegeben werden.")
    if args.beseilung_katalog:
        catalog = json.loads(args.beseilung_katalog.read_text(encoding="utf-8"))
        errors = _read_missing_conductor_texts(catalog, DEFAULT_DXF_DIR)
        with args.instandhaltung.open(encoding="latin1", newline="") as source:
            rows = _conductor_review_rows(catalog, list(csv.DictReader(source, delimiter=";")))
        fields = ["Quelle_DWG", "Quelle_DXF", "BL_im_Plan", "BL_Kandidat", "Trasse_Kandidat", "Stammleitung_Kandidat",
                  "Mast_von", "Mast_bis", "Mastbereich_Text", "Leiterseil_Text", "Leiterseil_Rohtext", "LS_Handle", "Seil_Handle",
                  "Mastbereich_Handle", "LS_Koordinate_CAD", "Status"]
        args.beseilung_ausgabe.parent.mkdir(parents=True, exist_ok=True)
        with args.beseilung_ausgabe.open("x", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        counts = {}
        for row in rows:
            counts[row["Status"]] = counts.get(row["Status"], 0) + 1
        print(f"Beseilungszeilen: {len(rows)}")
        print("Status:", ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))
        print("Pläne ohne DXF:", sum(not plan.get("dxf_path") for plan in catalog.get("plans", [])))
        for error in errors:
            print("DXF-Lesefehler:", error)
        print("Prüfbericht:", args.beseilung_ausgabe)
        return 0
    catalog = build_catalog()
    status_counts = {}
    for plan in catalog["plans"]:
        status_counts[plan["export_status"]] = status_counts.get(plan["export_status"], 0) + 1
    print(f"Plaene: {len(catalog['plans'])}")
    print("Exportstatus:", ", ".join(f"{key}={value}" for key, value in sorted(status_counts.items())))
    print("Katalog:", DEFAULT_CATALOG)
    print("Mastfolge:", DEFAULT_MAST_CSV)
    print("Phasenwechsel-Kandidaten:", DEFAULT_CHANGE_CSV)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())