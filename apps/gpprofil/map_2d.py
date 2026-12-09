from html import escape
import json
from pathlib import Path
import re
import webbrowser

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from pyproj import Transformer
from scipy.spatial import cKDTree
from apps.gpprofil.source_data import matching_uw_sequence


_COORDINATE_TRANSFORMER = Transformer.from_crs(
    "EPSG:25833",
    "EPSG:4326",
    always_xy=True,
)
_PROJECTED_TRANSFORMER = Transformer.from_crs(
    "EPSG:4326",
    "EPSG:25833",
    always_xy=True,
)
_PHASE_COLORS = {"L1": "#ffff00", "L2": "#007f00", "L3": "#7c00a5"}


def prepare_mast_points(masts: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    frame = masts.copy()
    frame.columns = frame.columns.astype(str).str.strip()

    def numeric_column(name: str) -> pd.Series:
        if name not in frame.columns:
            return pd.Series(float("nan"), index=frame.index)
        return pd.to_numeric(frame[name], errors="coerce")

    latitude = numeric_column("Latitude (geografische Breite)")
    longitude = numeric_column("Longitude (geografische Länge)")
    projected_x = numeric_column("X-Koordinate")
    projected_y = numeric_column("Y-Koordinate")

    missing_geographic = latitude.isna() | longitude.isna()
    projected_valid = projected_x.notna() & projected_y.notna()
    transform_rows = missing_geographic & projected_valid

    if transform_rows.any():
        transformed_longitude, transformed_latitude = _COORDINATE_TRANSFORMER.transform(
            projected_x.loc[transform_rows].to_numpy(),
            projected_y.loc[transform_rows].to_numpy(),
        )
        longitude.loc[transform_rows] = transformed_longitude
        latitude.loc[transform_rows] = transformed_latitude

    valid = (
        latitude.between(-90, 90)
        & longitude.between(-180, 180)
        & latitude.notna()
        & longitude.notna()
    )
    located = frame.loc[valid].copy()
    located["_latitude"] = latitude.loc[valid]
    located["_longitude"] = longitude.loc[valid]
    located["_source_row"] = located.index + 1
    return located.reset_index(drop=True), int((~valid).sum())


def _display_value(value) -> str | None:
    if pd.isna(value):
        return None
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "<na>"}:
        return None
    return escape(text)


def _prepare_route_overlay(
    points: pd.DataFrame,
    maintenance: pd.DataFrame | None,
    max_segment_length: float = 1000.0,
) -> tuple[dict, list[str], list[str], int]:
    labels = [""] * len(points)
    route_traces = {}
    if maintenance is None or maintenance.empty:
        return route_traces, [], labels, 0

    id_column = "Objekt-ID im Quellsystem (EAM)"
    required_columns = {id_column, "Stammleitung", "Trasse", "Mastnummer"}
    if not required_columns.issubset(maintenance.columns):
        return route_traces, [], labels, 0
    if id_column not in points.columns:
        return route_traces, [], labels, 0

    route_records = maintenance[
        [id_column, "Stammleitung", "Trasse", "Mastnummer"]
    ].copy()
    route_records[id_column] = route_records[id_column].astype("string").str.strip()
    route_records["Mastnummer"] = route_records["Mastnummer"].astype("string").str.strip()
    route_records = route_records.dropna(subset=[id_column, "Stammleitung", "Trasse", "Mastnummer"])
    route_records = route_records.drop_duplicates(subset=id_column, keep="first")
    route_records = route_records[
        route_records["Mastnummer"].ne("")
        & route_records["Stammleitung"].astype(str).str.strip().ne("")
        & route_records["Trasse"].astype(str).str.strip().ne("")
    ]

    point_data = points[[id_column, "_latitude", "_longitude"]].copy()
    point_data[id_column] = point_data[id_column].astype("string").str.strip()
    point_data["_x"] = pd.to_numeric(
        points.get("X-Koordinate", pd.Series(float("nan"), index=points.index)),
        errors="coerce",
    ).to_numpy()
    point_data["_y"] = pd.to_numeric(
        points.get("Y-Koordinate", pd.Series(float("nan"), index=points.index)),
        errors="coerce",
    ).to_numpy()
    point_data = point_data.drop_duplicates(subset=id_column, keep="first")

    missing_projected = point_data["_x"].isna() | point_data["_y"].isna()
    if missing_projected.any():
        x_values, y_values = _PROJECTED_TRANSFORMER.transform(
            point_data.loc[missing_projected, "_longitude"].to_numpy(),
            point_data.loc[missing_projected, "_latitude"].to_numpy(),
        )
        point_data.loc[missing_projected, "_x"] = x_values
        point_data.loc[missing_projected, "_y"] = y_values

    number_by_id = route_records.set_index(id_column)["Mastnummer"]
    labels = (
        points[id_column]
        .astype("string")
        .str.strip()
        .map(number_by_id)
        .fillna("")
        .astype(str)
        .tolist()
    )

    matched = route_records.merge(point_data, on=id_column, how="inner")
    matched["_number"] = matched["Mastnummer"].str.extract(r"^\s*(\d+)", expand=False)
    matched["_number"] = pd.to_numeric(matched["_number"], errors="coerce")
    matched["_strand"] = (
        matched["Mastnummer"]
        .str.replace(r"^\s*\d+", "", regex=True)
        .str.strip()
        .str.casefold()
    )
    matched = matched.dropna(subset=["_x", "_y", "_latitude", "_longitude"])

    route_traces = {}
    segment_count = 0
    branch_numbers = {
        key: set(group.loc[group["_strand"].ne(""), "_number"])
        & set(group.loc[group["_strand"].eq(""), "_number"])
        for key, group in matched.groupby(["Stammleitung", "Trasse"], sort=False)
    }
    for _, group in matched.groupby(["Stammleitung", "Trasse", "_strand"], sort=False):
        ordered = group.sort_values(["_number", "Mastnummer"])
        records = ordered.to_dict(orient="records")
        group_trasse = str(records[0]["Trasse"]).strip()
        group_stammleitung = str(records[0]["Stammleitung"]).strip()
        group_route_name = group_trasse if group_trasse else group_stammleitung
        group_route_key = group_route_name if group_route_name else "Unbenannte Trasse"
        group_trace = route_traces.setdefault(
            group_route_key,
            {
                "lat": [],
                "lon": [],
                "mast_numbers": [],
                "mast_points": {},
                "suppressed_edges": [],
                "stammleitung": group_stammleitung,
                "segments": 0,
            },
        )
        group_trace["mast_points"].update({
            str(record["Mastnummer"]).strip().casefold(): (
                record["_latitude"], record["_longitude"]
            )
            for record in records
        })
        records = [record for record in records if pd.notna(record["_number"])]
        path_records = []

        def append_path():
            if len(path_records) < 2:
                return
            trasse = str(path_records[0]["Trasse"]).strip()
            stammleitung = str(path_records[0]["Stammleitung"]).strip()
            route_name = trasse if trasse else stammleitung
            route_key = route_name if route_name else "Unbenannte Trasse"
            trace = route_traces[route_key]
            trace["lat"].extend([record["_latitude"] for record in path_records] + [None])
            trace["lon"].extend([record["_longitude"] for record in path_records] + [None])
            trace["mast_numbers"].extend([record["Mastnummer"] for record in path_records] + [None])
            trace["segments"] += len(path_records) - 1
            path_records.clear()

        for start, end in zip(records, records[1:]):
            distance = ((end["_x"] - start["_x"]) ** 2 + (end["_y"] - start["_y"]) ** 2) ** 0.5
            branches = branch_numbers.get((start["Stammleitung"], start["Trasse"]), set())
            near_branch = any(start["_number"] - 1 <= number <= end["_number"] + 1 for number in branches)
            if end["_number"] - start["_number"] != 1 or distance > max_segment_length or near_branch:
                if near_branch and end["_number"] - start["_number"] == 1 and distance <= max_segment_length:
                    group_trace["suppressed_edges"].append((start["Mastnummer"], end["Mastnummer"]))
                append_path()
                continue
            if path_records and path_records[-1][id_column] == start[id_column]:
                path_records.append(end)
            else:
                append_path()
                path_records.extend([start, end])
            segment_count += 1
        append_path()

    route_options = sorted(route_traces, key=lambda value: value.casefold())
    return route_traces, route_options, labels, segment_count


def _add_confirmed_route_edges(route_traces: dict, points: pd.DataFrame, maintenance: pd.DataFrame, edges: list[dict]) -> None:
    id_column = "Objekt-ID im Quellsystem (EAM)"
    if maintenance is None or id_column not in maintenance or id_column not in points:
        return
    located = points.drop_duplicates(id_column).set_index(id_column)
    records = maintenance.drop_duplicates(id_column).set_index(id_column)
    for edge in edges:
        route = route_traces.get(edge.get("trasse"))
        identifiers = edge.get("object_ids", [])
        if route is None or len(identifiers) != 2 or any(identifier not in located.index or identifier not in records.index for identifier in identifiers):
            continue
        if any(str(records.loc[identifier, "Stammleitung"]).strip() != edge.get("stammleitung") for identifier in identifiers):
            continue
        names = [str(records.loc[identifier, "Mastnummer"]).strip() for identifier in identifiers]
        coordinates = [(float(located.loc[identifier, "_latitude"]), float(located.loc[identifier, "_longitude"])) for identifier in identifiers]
        route["lat"].extend([coordinates[0][0], coordinates[1][0], None])
        route["lon"].extend([coordinates[0][1], coordinates[1][1], None])
        route["mast_numbers"].extend(names + [None])
        route["mast_points"].update({name.casefold(): point for name, point in zip(names, coordinates)})
        route["segments"] += 1


def _match_systems_to_segments(route_traces, systems, max_distance=30.0, ambiguity_distance=5.0):
    required = {"Kurzname (*)", "Systemlage (*)", "X-Koordinate", "Y-Koordinate"}
    if systems is None or systems.empty or not required.issubset(systems.columns):
        return {}

    segments = []
    for route_name, trace in route_traces.items():
        for index in range(len(trace["lat"]) - 1):
            latitudes = trace["lat"][index:index + 2]
            longitudes = trace["lon"][index:index + 2]
            if len(latitudes) != 2 or any(value is None for value in latitudes + longitudes):
                continue
            east, north = _PROJECTED_TRANSFORMER.transform(longitudes, latitudes)
            start = np.array([east[0], north[0]])
            end = np.array([east[1], north[1]])
            length = np.linalg.norm(end - start)
            if length:
                segments.append((route_name, index, start, end, length))
    if not segments:
        return {}

    midpoints = np.array([(segment[2] + segment[3]) / 2 for segment in segments])
    tree = cKDTree(midpoints)
    search_radius = max(segment[4] for segment in segments) / 2 + max_distance
    candidates = {}
    for _, row in systems.iterrows():
        name = row.get("Kurzname (*)")
        side = str(row.get("Systemlage (*)", "")).strip().casefold()
        if pd.isna(name) or not str(name).strip() or side not in {"system a", "system b"}:
            continue
        if "Freileitung/Kabel" in systems.columns and str(row["Freileitung/Kabel"]).strip().casefold() != "freileitung":
            continue
        x = pd.to_numeric(row.get("X-Koordinate"), errors="coerce")
        y = pd.to_numeric(row.get("Y-Koordinate"), errors="coerce")
        if pd.isna(x) or pd.isna(y):
            continue
        position = np.array([float(x), float(y)])
        nearby = []
        for segment_index in tree.query_ball_point(position, search_radius):
            route_name, index, start, end, length = segments[segment_index]
            direction = end - start
            fraction = np.dot(position - start, direction) / (length * length)
            if not 0.05 <= fraction <= 0.95:
                continue
            distance = np.linalg.norm(position - (start + fraction * direction))
            if distance <= max_distance:
                nearby.append((distance, route_name, index))
        nearby.sort()
        if not nearby or (len(nearby) > 1 and nearby[1][0] - nearby[0][0] < ambiguity_distance):
            continue
        _, route_name, index = nearby[0]
        key = (route_name, index, side[-1].upper())
        candidates.setdefault(key, set()).add(str(name).strip())

    return {key: next(iter(names)) for key, names in candidates.items() if len(names) == 1}


def _offset_polyline(
    latitudes: list[float],
    longitudes: list[float],
    offset_m: float | list[float],
) -> tuple[list[float], list[float]]:
    if len(latitudes) < 2:
        return list(latitudes), list(longitudes)
    offsets = [float(offset_m)] * len(latitudes) if isinstance(offset_m, (int, float)) else offset_m
    if len(offsets) != len(latitudes):
        raise ValueError("Phasenoffset muss je Mastpunkt einen Abstand enthalten.")

    offset_latitudes = []
    offset_longitudes = []
    for index, (latitude, longitude) in enumerate(zip(latitudes, longitudes)):
        cos_latitude = np.cos(np.radians(latitude))
        normals = []
        for start_index, end_index in ((index - 1, index), (index, index + 1)):
            if start_index < 0 or end_index >= len(latitudes):
                continue
            delta_x = (longitudes[end_index] - longitudes[start_index]) * cos_latitude * 111320
            delta_y = (latitudes[end_index] - latitudes[start_index]) * 111320
            length = np.hypot(delta_x, delta_y)
            if length:
                normals.append(np.array([-delta_y / length, delta_x / length]))

        if not normals:
            offset_latitudes.append(latitude)
            offset_longitudes.append(longitude)
            continue
        if len(normals) == 1:
            bisector = normals[0]
            miter_scale = 1.0
        else:
            bisector = normals[0] + normals[1]
            bisector_length = np.linalg.norm(bisector)
            if bisector_length < 1e-9:
                bisector = normals[0]
                miter_scale = 1.0
            else:
                bisector /= bisector_length
                projection = float(np.dot(bisector, normals[0]))
                miter_scale = 1.0 / projection if projection > 1e-9 else 1.0

        east_offset = bisector[0] * offsets[index] * miter_scale
        north_offset = bisector[1] * offsets[index] * miter_scale
        offset_latitudes.append(latitude + north_offset / 111320)
        offset_longitudes.append(longitude + east_offset / (111320 * cos_latitude))
    return offset_latitudes, offset_longitudes


def _offset_route_trace(
    trace: dict,
    offset_m: float | list[float | None],
) -> tuple[list[float | None], list[float | None]]:
    output_latitudes = []
    output_longitudes = []
    path_latitudes = []
    path_longitudes = []
    path_offsets = []

    def append_path():
        if path_latitudes:
            offsets = path_offsets if isinstance(offset_m, list) else offset_m
            offset_latitudes, offset_longitudes = _offset_polyline(path_latitudes, path_longitudes, offsets)
            output_latitudes.extend(offset_latitudes)
            output_longitudes.extend(offset_longitudes)
            path_latitudes.clear()
            path_longitudes.clear()
            path_offsets.clear()

    for index, (latitude, longitude) in enumerate(zip(trace["lat"], trace["lon"])):
        offset = offset_m[index] if isinstance(offset_m, list) else offset_m
        if latitude is None or longitude is None or offset is None:
            append_path()
            output_latitudes.append(None)
            output_longitudes.append(None)
        else:
            path_latitudes.append(latitude)
            path_longitudes.append(longitude)
            if isinstance(offset_m, list):
                path_offsets.append(offset)
    append_path()
    return output_latitudes, output_longitudes


def _normalized_plan_key(value: str) -> str:
    normalized = "".join(character for character in value.casefold() if character.isalnum())
    return re.sub(r"stand\d{8}$", "", normalized)


def _load_phase_catalog(catalog_path: Path) -> dict:
    if not catalog_path.is_file():
        return {"plans": []}
    try:
        return json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"plans": []}


def _phase_plan_for_route(trace: dict, route_name: str, catalog: dict) -> dict | None:
    line_key = _normalized_plan_key(str(trace.get("stammleitung", "")))
    route_key = _normalized_plan_key(route_name)
    matches = []
    for plan in catalog.get("plans", []):
        if not matching_uw_sequence(Path(plan.get("source_dwg", "")).stem, str(trace.get("stammleitung", ""))):
            continue
        matching_routes = [
            route for route in plan.get("routes", [])
            if _normalized_plan_key(route.get("trasse", "")) == route_key
        ]
        if matching_routes:
            matches.append(plan)
    exact_matches = [
        plan for plan in matches
        if _normalized_plan_key(Path(plan.get("source_dwg", "")).stem) == line_key
    ]
    if exact_matches:
        matches = exact_matches
    if len(matches) != 1:
        return None
    return matches[0]


def _phase_layouts_for_route(trace: dict, route_name: str, catalog: dict) -> dict:
    plan = _phase_plan_for_route(trace, route_name, catalog)
    if plan is None:
        return {}
    layouts = plan.get("phase_layouts", [])
    if not layouts:
        return {}
    mast_numbers = {str(value).strip().casefold() for value in trace.get("mast_numbers", []) if value}
    mapped = {
        str(layout["mast_number"]).strip().casefold(): layout["system_groups"]
        for layout in layouts
        if str(layout.get("mast_number", "")).strip().casefold() in mast_numbers
        and layout.get("system_groups")
    }
    anchors = []
    for mast_number, groups in mapped.items():
        match = re.match(r"\s*(\d+)(.*)", mast_number)
        if match:
            anchors.append((int(match.group(1)), match.group(2), mast_number, groups))
    anchors.sort(key=lambda item: (item[1], item[0], item[2]))
    trace_masts = trace.get("mast_numbers", [])
    for first, second in zip(anchors, anchors[1:]):
        first_number, first_strand, first_name, first_groups = first
        second_number, second_strand, second_name, second_groups = second
        gap = second_number - first_number
        if first_strand != second_strand or not 1 < gap <= 5 or len(first_groups) != len(second_groups):
            continue
        same_orders = all(
            first_group.get("phase_order") == second_group.get("phase_order")
            for first_group, second_group in zip(first_groups, second_groups)
        )
        if not same_orders:
            continue
        for mast_number in trace_masts:
            if mast_number is None:
                continue
            normalized = str(mast_number).strip().casefold()
            if normalized in mapped:
                continue
            match = re.match(r"\s*(\d+)(.*)", normalized)
            if not match or match.group(2) != first_strand:
                continue
            number = int(match.group(1))
            if not first_number < number < second_number:
                continue
            fraction = (number - first_number) / gap
            interpolated = []
            for first_group, second_group in zip(first_groups, second_groups):
                interpolated.append({
                    "phase_order": first_group["phase_order"],
                    "center_lateral_cad": (
                        first_group["center_lateral_cad"]
                        + fraction * (second_group["center_lateral_cad"] - first_group["center_lateral_cad"])
                    ),
                })
            mapped[normalized] = interpolated
    return mapped


def _phase_edges_for_route(trace: dict, route_name: str, catalog: dict) -> dict[str, set[tuple[str, str]]]:
    plan = _phase_plan_for_route(trace, route_name, catalog)
    if plan is None:
        return {}
    normalized_route = _normalized_plan_key(route_name)
    route_matches = [
        edges for route, edges in plan.get("phase_edges_by_route", {}).items()
        if _normalized_plan_key(route) == normalized_route
    ]
    if len(route_matches) != 1:
        return {}
    edges_by_phase = {phase: set() for phase in ("L1", "L2", "L3")}
    point_names = set(trace.get("mast_points", {}))
    branch_numbers = {
        int(match.group(1))
        for name in point_names
        if (match := re.fullmatch(r"(\d+)([a-z]+)", name))
        and match.group(1) in point_names
    }
    for edge in route_matches[0]:
        mast_numbers = edge.get("mast_numbers", [])
        if not edge.get("phases") or len(mast_numbers) != 2:
            continue
        edge_key = tuple(sorted(str(value).strip().casefold() for value in mast_numbers))
        numbers = [re.match(r"\d+", value) for value in edge_key]
        if any(match and any(abs(int(match.group()) - branch) <= 2 for branch in branch_numbers) for match in numbers):
            continue
        for phase in edge["phases"]:
            if phase in edges_by_phase:
                edges_by_phase[phase].add(edge_key)
    return edges_by_phase


def _expand_phase_edges_to_map_masts(
    trace: dict,
    edges_by_phase: dict[str, set[tuple[str, str]]],
) -> dict[str, set[tuple[str, str]]]:
    mast_numbers = trace.get("mast_numbers", [])
    expanded = {phase: set() for phase in ("L1", "L2", "L3")}
    for phase, edges in edges_by_phase.items():
        for endpoint_a, endpoint_b in edges:
            edge_indices = [
                (index_a, index_b)
                for index_a, value_a in enumerate(mast_numbers)
                if value_a is not None and str(value_a).strip().casefold() == endpoint_a
                for index_b, value_b in enumerate(mast_numbers)
                if value_b is not None and str(value_b).strip().casefold() == endpoint_b
            ]
            edge_indices = [(a, b) for a, b in edge_indices if a != b]
            if not edge_indices:
                expanded[phase].add((endpoint_a, endpoint_b))
                continue
            first_index, last_index = min(edge_indices, key=lambda pair: abs(pair[1] - pair[0]))
            if first_index > last_index:
                first_index, last_index = last_index, first_index
            if any(value is None for value in mast_numbers[first_index:last_index + 1]):
                continue
            segment = [str(value).strip().casefold() for value in mast_numbers[first_index:last_index + 1] if value is not None]
            first_match = re.match(r"\s*(\d+)(.*)", segment[0]) if segment else None
            last_match = re.match(r"\s*(\d+)(.*)", segment[-1]) if segment else None
            if not first_match or not last_match or first_match.group(2) != last_match.group(2):
                expanded[phase].add((endpoint_a, endpoint_b))
                continue
            parsed = [re.match(r"\s*(\d+)(.*)", mast) for mast in segment]
            if any(match is None or match.group(2) != first_match.group(2) for match in parsed):
                expanded[phase].add((endpoint_a, endpoint_b))
                continue
            sequence = [int(match.group(1)) for match in parsed]
            step = 1 if sequence[-1] > sequence[0] else -1
            if sequence != list(range(sequence[0], sequence[-1] + step, step)):
                expanded[phase].add((endpoint_a, endpoint_b))
                continue
            expanded[phase].update(
                tuple(sorted((left, right)))
                for left, right in zip(segment, segment[1:])
            )
    return expanded


def _phase_edge_paths(edges: set[tuple[str, str]]) -> list[list[str]]:
    adjacency = {}
    for first, second in edges:
        adjacency.setdefault(first, set()).add(second)
        adjacency.setdefault(second, set()).add(first)
    used = set()

    def walk(start: str, following: str) -> list[str]:
        path = [start]
        previous = start
        current = following
        while True:
            path.append(current)
            used.add(tuple(sorted((previous, current))))
            if len(adjacency[current]) != 2:
                break
            continuations = [
                node for node in adjacency[current]
                if node != previous and tuple(sorted((current, node))) not in used
            ]
            if not continuations:
                break
            previous, current = current, continuations[0]
        return path

    paths = []
    for node in sorted(adjacency):
        if len(adjacency[node]) == 2:
            continue
        for neighbor in sorted(adjacency[node]):
            if tuple(sorted((node, neighbor))) not in used:
                paths.append(walk(node, neighbor))
    for first, second in sorted(edges):
        if tuple(sorted((first, second))) not in used:
            paths.append(walk(first, second))
    def mast_key(value):
        match = re.fullmatch(r"(\d+)(.*)", value)
        return (int(match.group(1)), match.group(2)) if match else (10**9, value)

    return [list(reversed(path)) if mast_key(path[0]) > mast_key(path[-1]) else path for path in paths]


def _phase_assignment_report(route_traces: dict, catalog: dict) -> pd.DataFrame:
    rows = []
    for route_name, trace in route_traces.items():
        plan = _phase_plan_for_route(trace, route_name, catalog)
        edges = _expand_phase_edges_to_map_masts(trace, _phase_edges_for_route(trace, route_name, catalog))
        layouts = _phase_layouts_for_route(trace, route_name, catalog)
        displayed = {
            tuple(sorted((str(first).strip().casefold(), str(second).strip().casefold())))
            for first, second in zip(trace.get("mast_numbers", []), trace.get("mast_numbers", [])[1:])
            if first is not None and second is not None
        }
        for first, second in trace.get("suppressed_edges", []):
            if tuple(sorted((str(first).strip().casefold(), str(second).strip().casefold()))) in displayed:
                continue
            rows.append({
                "Stammleitung": trace.get("stammleitung", ""), "Trasse": route_name,
                "Mast_von": first, "Mast_bis": second,
                "Status": "Trassenverbindung am Abzweig ungeklaert",
                "Fehlende_Phase": "L1, L2, L3", "Fehlende_Mastlage": "",
                "LFPlan": plan.get("source_dwg", "") if plan else "",
            })
        for first, second in zip(trace.get("mast_numbers", []), trace.get("mast_numbers", [])[1:]):
            if first is None or second is None:
                continue
            names = [str(value).strip().casefold() for value in (first, second)]
            edge = tuple(sorted(names))
            missing_phases = [phase for phase in _PHASE_COLORS if edge not in edges[phase]]
            missing_layouts = [name for name in names if len(layouts.get(name, [])) != 2 or any(
                sorted(group.get("phase_order", [])) != ["L1", "L2", "L3"]
                for group in layouts.get(name, [])[:2]
            )]
            if plan is None:
                status = "kein eindeutig zugeordneter LFPlan"
            elif not plan.get("dxf_path") and not plan.get("phase_lines"):
                status = "LFPlan nicht exportiert"
            elif missing_phases:
                status = "Phasenkante fehlt"
            elif missing_layouts:
                status = "Phasenlage unvollstaendig"
            else:
                status = "automatisch zugeordnet, ungeprueft"
            rows.append({
                "Stammleitung": trace.get("stammleitung", ""),
                "Trasse": route_name,
                "Mast_von": first,
                "Mast_bis": second,
                "Status": status,
                "Fehlende_Phase": ", ".join(missing_phases),
                "Fehlende_Mastlage": ", ".join(missing_layouts),
                "LFPlan": plan.get("source_dwg", "") if plan else "",
            })
    return pd.DataFrame(rows, columns=["Stammleitung", "Trasse", "Mast_von", "Mast_bis", "Status", "Fehlende_Phase", "Fehlende_Mastlage", "LFPlan"])


def _trace_from_phase_edges(trace: dict, edges: set[tuple[str, str]]) -> dict:
    latitudes = []
    longitudes = []
    mast_numbers = []
    segment_count = 0
    mast_points = trace.get("mast_points", {})
    for path in _phase_edge_paths(edges):
        path_lat = []
        path_lon = []
        path_masts = []

        def append_path():
            nonlocal segment_count
            if len(path_lat) < 2:
                path_lat.clear()
                path_lon.clear()
                path_masts.clear()
                return
            latitudes.extend(path_lat + [None])
            longitudes.extend(path_lon + [None])
            mast_numbers.extend(path_masts + [None])
            segment_count += len(path_lat) - 1
            path_lat.clear()
            path_lon.clear()
            path_masts.clear()

        for mast_number in path:
            point = mast_points.get(mast_number)
            if point is None:
                append_path()
                continue
            path_lat.append(point[0])
            path_lon.append(point[1])
            path_masts.append(mast_number)
        append_path()
    return {
        "lat": latitudes,
        "lon": longitudes,
        "mast_numbers": mast_numbers,
        "mast_points": mast_points,
        "stammleitung": trace.get("stammleitung", ""),
        "segments": segment_count,
    }


def _vertical_link_traces(
    trace: dict,
    plan: dict | None,
) -> tuple[list[float | None], list[float | None], list[str | None]]:
    if plan is None:
        return [], [], []
    latitudes = []
    longitudes = []
    hover = []
    mast_numbers = trace.get("mast_numbers", [])
    for link in plan.get("vertical_link_candidates", []):
        mast_number = str(link.get("mast_number_candidate", "")).strip().casefold()
        if not mast_number or link.get("status") != "vertical_link_candidate":
            continue
        phases = [item.get("phase") for item in link.get("nearby_phases", []) if item.get("phase") in {"L1", "L2", "L3"}]
        if not phases:
            continue
        for index, value in enumerate(mast_numbers):
            if value is None or str(value).strip().casefold() != mast_number:
                continue
            label = f"Steilverbindung {', '.join(phases)} · Mast {value} (LFP-Kandidat)"
            latitudes.append(trace["lat"][index])
            longitudes.append(trace["lon"][index])
            hover.append(label)
    return latitudes, longitudes, hover


def _phase_offsets_for_trace(
    trace: dict,
    layouts: dict,
    phase: str,
    side: str,
    allowed_edges: set[tuple[str, str]] | dict[str, set[tuple[str, str]]] | None = None,
    base_offset_m: float = 6.0,
    phase_spacing_m: float = 3.0,
) -> list[float | None]:
    offsets = []
    group_index = 1 if side == "A" else 0
    side_sign = 1.0 if side == "A" else -1.0
    for mast_number in trace.get("mast_numbers", []):
        if mast_number is None:
            offsets.append(None)
            continue
        groups = layouts.get(str(mast_number).strip().casefold(), [])
        if len(groups) != 2:
            offsets.append(None)
            continue
        group = groups[group_index]
        order = group.get("phase_order", [])
        if phase not in order or len(order) != 3:
            offsets.append(None)
            continue
        phase_rank = order.index(phase) - 1
        offsets.append(side_sign * base_offset_m + phase_rank * phase_spacing_m)
    if allowed_edges is not None:
        supported_indices = set()
        phase_edges = allowed_edges.get(phase, set()) if isinstance(allowed_edges, dict) else allowed_edges
        mast_numbers = trace.get("mast_numbers", [])
        for index, (first, second) in enumerate(zip(mast_numbers, mast_numbers[1:])):
            if first is None or second is None:
                continue
            edge = tuple(sorted((str(first).strip().casefold(), str(second).strip().casefold())))
            if edge in phase_edges:
                supported_indices.update((index, index + 1))
        for index, mast_number in enumerate(mast_numbers):
            if mast_number is None or index not in supported_indices:
                offsets[index] = None
    return offsets


def create_mast_map(
    masts: pd.DataFrame,
    output_path: Path,
    maintenance: pd.DataFrame | None = None,
    knots380: pd.DataFrame | None = None,
    lines380: pd.DataFrame | None = None,
    open_browser: bool = True,
    systems: pd.DataFrame | None = None,
    phase_catalog_path: Path | None = None,
) -> dict:
    points, skipped = prepare_mast_points(masts)
    if points.empty:
        raise ValueError("In den Maststammdaten wurden keine gültigen Koordinaten gefunden.")

    name_column = next(
        (
            column for column in (
                "Bezeichnung (EAM)",
                "Objektbezeichnung",
                "Objekt-ID im Quellsystem (EAM)",
            )
            if column in points.columns
        ),
        None,
    )
    id_column = "Objekt-ID im Quellsystem (EAM)"
    detail_columns = (
        ("Schlüsselwert (**) Mastart", "Mastart"),
        ("Schlüsselwert (**) Masttyp", "Masttyp"),
        ("gemessene Höhe [m]", "Höhe [m]"),
    )

    maintenance_by_id = {}
    if maintenance is not None and not maintenance.empty:
        maintenance_columns = [
            column for column in (
                id_column,
                "Stammleitung",
                "Trasse",
                "Mastnummer",
                "Jahrgang",
                "letzte_Befundung_unten",
                "Zustand_Fundament",
                "Zustand_Konstruktion_unten",
                "letzte_Befundung_oben",
                "Zustand_Isolation",
                "Zustand_Konstruktion_oben",
            )
            if column in maintenance.columns
        ]
        if id_column in maintenance_columns:
            maintenance_by_id = (
                maintenance[maintenance_columns]
                .drop_duplicates(subset=id_column)
                .set_index(id_column)
                .to_dict(orient="index")
            )

    hover_text = []
    for _, row in points.iterrows():
        mast_name = _display_value(row.get(name_column)) if name_column else None
        mast_id = _display_value(row.get(id_column))
        title = mast_name or mast_id or f"Mast Datensatz {row['_source_row']}"
        lines = [f"<b>{title}</b>"]
        if mast_id and mast_id != title:
            lines.append(f"Anlagen-ID: {mast_id}")
        for column, label in detail_columns:
            if column in points.columns:
                value = _display_value(row.get(column))
                if value:
                    lines.append(f"{label}: {value}")

        maintenance_row = maintenance_by_id.get(str(row.get(id_column)).strip()) if mast_id else None
        if maintenance_row:
            for column, label in (
                ("Stammleitung", "Stammleitung"),
                ("Trasse", "Trasse"),
                ("Mastnummer", "Mastnummer"),
                ("Jahrgang", "Baujahr"),
                ("Zustand_Fundament", "Fundament"),
                ("Zustand_Konstruktion_unten", "Konstruktion unten"),
                ("Zustand_Isolation", "Isolation"),
                ("Zustand_Konstruktion_oben", "Konstruktion oben"),
            ):
                value = _display_value(maintenance_row.get(column))
                if value:
                    lines.append(f"{label}: {value}")
        hover_text.append("<br>".join(lines))

    route_traces, route_options, mast_numbers, line_count = _prepare_route_overlay(
        points,
        maintenance,
    )
    topology_path = Path(__file__).parent / "input" / "LFPlan_topologie_bestaetigt.json"
    if topology_path.is_file():
        topology = json.loads(topology_path.read_text(encoding="utf-8"))
        _add_confirmed_route_edges(route_traces, points, maintenance, topology.get("edges", []))
    geographic_route_traces = route_traces
    phase_catalog_path = phase_catalog_path or Path(__file__).parent / "output" / "LFPlan_Katalog.json"
    phase_catalog = _load_phase_catalog(phase_catalog_path)
    phase_route_traces = {}
    phase_edges_by_route = {}
    for route_name, trace_data in geographic_route_traces.items():
        phase_edges = _phase_edges_for_route(trace_data, route_name, phase_catalog)
        if not any(phase_edges.values()):
            continue
        phase_edges = _expand_phase_edges_to_map_masts(trace_data, phase_edges)
        combined_edges = set().union(*phase_edges.values())
        phase_trace = _trace_from_phase_edges(trace_data, combined_edges)
        if phase_trace["segments"]:
            phase_route_traces[route_name] = phase_trace
            phase_edges_by_route[route_name] = phase_edges
    display_route_traces = geographic_route_traces
    line_count = sum(trace["segments"] for trace in display_route_traces.values())
    system_matches = _match_systems_to_segments(display_route_traces, systems)
    assignment_report = _phase_assignment_report(geographic_route_traces, phase_catalog)
    assignment_counts = assignment_report["Status"].value_counts().to_dict()
    center_lat = float(points["_latitude"].median())
    center_lon = float(points["_longitude"].median())
    lat_span = float(points["_latitude"].max() - points["_latitude"].min())
    lon_span = float(points["_longitude"].max() - points["_longitude"].min())
    span = max(lat_span, lon_span * 0.65)
    zoom = 5.5 if span > 5 else 6.5 if span > 2 else 8 if span > 0.8 else 9.5
    title = f"MitNetz · {len(points):,} Masten".replace(",", ".")
    basemap_layer = {
        "below": "traces",
        "sourcetype": "raster",
        "sourceattribution": "© GeoBasis-DE / BKG · CC BY 4.0",
        "source": [
            "https://sgx.geodatenzentrum.de/wms_basemapde?"
            "SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&"
            "LAYERS=de_basemapde_web_raster_farbe&STYLES=default&"
            "CRS=EPSG:3857&BBOX={bbox-epsg-3857}&"
            "WIDTH=512&HEIGHT=512&FORMAT=image/png"
        ],
    }

    figure = go.Figure()
    map_status = []
    if line_count:
        map_status.append(f"{line_count:,} Linienabschnitte".replace(",", "."))
    if system_matches:
        map_status.append(f"{len(system_matches):,} Systemlagen geschätzt".replace(",", "."))
    if display_route_traces:
        assigned = assignment_counts.get("automatisch zugeordnet, ungeprueft", 0)
        map_status.append(f"LFP ungeprüft: {assigned}/{len(assignment_report)} Mastfelder; Details in Zuordnungs-CSV")
    if skipped:
        map_status.append(f"{skipped} Mastdatensatz ohne Koordinaten")
    map_annotations = []
    if map_status:
        map_annotations.append({
            "text": " · ".join(map_status),
            "xref": "paper",
            "yref": "paper",
            "x": 0.99,
            "y": 0.01,
            "xanchor": "right",
            "yanchor": "bottom",
            "showarrow": False,
            "font": {"size": 10, "color": "#283238"},
            "bgcolor": "rgba(255,255,255,0.82)",
        })

    route_trace_indices = {}
    route_palette = ["#202428"]
    for route_index, route_name in enumerate(sorted(display_route_traces, key=lambda value: value.casefold())):
        trace_data = display_route_traces[route_name]
        route_trace_indices[route_name] = len(figure.data)
        figure.add_trace(
            go.Scattermap(
                lat=trace_data["lat"],
                lon=trace_data["lon"],
                mode="lines",
                line={"width": 2.0, "color": route_palette[route_index % len(route_palette)]},
                hovertext=[route_name] * len(trace_data["lat"]),
                hovertemplate="<b>%{hovertext}</b><extra></extra>",
                name=route_name,
                showlegend=False,
            )
        )
    system_trace_indices = []
    vertical_link_trace_indices = []
    for route_name, trace_data in sorted(phase_route_traces.items(), key=lambda item: item[0].casefold()):
        route_layouts = _phase_layouts_for_route(geographic_route_traces[route_name], route_name, phase_catalog)
        for phase, color in _PHASE_COLORS.items():
            phase_trace = _trace_from_phase_edges(trace_data, phase_edges_by_route[route_name][phase])
            for side in ["A", "B"]:
                offsets = _phase_offsets_for_trace(
                    phase_trace,
                    route_layouts,
                    phase,
                    side,
                )
                phase_lat, phase_lon = _offset_route_trace(phase_trace, offsets)
                if not any(first is not None and second is not None for first, second in zip(phase_lat, phase_lat[1:])):
                    continue
                system_trace_indices.append({
                    "index": len(figure.data),
                    "route": route_name,
                    "side": side,
                    "phase": phase,
                })
                hover = f"<b>{escape(route_name)}</b><br>System {side} — Phase {phase} (LFP-Modell)"
                figure.add_trace(go.Scattermap(
                    lat=phase_lat,
                    lon=phase_lon,
                    mode="lines",
                    line={"width": 2.0, "color": color},
                    hovertext=[hover] * len(phase_trace["lat"]),
                    hovertemplate="%{hovertext}<extra></extra>",
                    name=f"{route_name} - Sys {side} - {phase}",
                    visible=False,
                    showlegend=False,
                ))
        plan = _phase_plan_for_route(trace_data, route_name, phase_catalog)
        link_lat, link_lon, link_hover = _vertical_link_traces(trace_data, plan)
        if link_lat:
            vertical_link_trace_indices.append({"index": len(figure.data), "route": route_name})
            figure.add_trace(go.Scattermap(
                lat=link_lat,
                lon=link_lon,
                mode="markers",
                marker={"size": 7, "color": "#f3d45c", "opacity": 1.0},
                hovertext=link_hover,
                hovertemplate="%{hovertext}<extra></extra>",
                name=f"{route_name} - Steilverbindung (LFP-Kandidat)",
                visible=False,
                showlegend=False,
            ))
    lat380, lon380 = [], []
    substation_coords_380 = {
        "Prl": (51.4884, 13.7765),
        "Grs": (51.6067, 14.0243),
        "JeN": (51.8389, 14.4522),
        "Rag": (51.8746, 13.9040),
        "Adb": (51.5200, 13.8000),
        "Bär": (51.3960, 14.5745),
        "Eh":  (51.4595, 13.5412),
        "Thy": (51.1000, 12.5000),
        "Str": (51.3000, 13.2300),
    }
    if lines380 is not None and not lines380.empty:
        try:
            for _, row in lines380.iterrows():
                start = str(row.get("Start", "")).strip()
                ziel = str(row.get("Ziel", "")).strip()
                if start in substation_coords_380 and ziel in substation_coords_380:
                    s_lat, s_lon = substation_coords_380[start]
                    e_lat, e_lon = substation_coords_380[ziel]
                    lat380.extend([s_lat, e_lat, None])
                    lon380.extend([s_lon, e_lon, None])
        except Exception:
            pass

    open380_trace_indices = [len(figure.data)]
    figure.add_trace(go.Scattermap(
        lat=lat380, lon=lon380, mode="lines",
        line={"width": 2.4, "color": "#6F42C1"},
        hoverinfo="skip", name="380-kV-Netz (Lokal)",
        visible=False, showlegend=False,
    ))

    figure.add_trace(
        go.Scattermap(
            lat=points["_latitude"],
            lon=points["_longitude"],
            hovertext=hover_text,
            hovertemplate="%{hovertext}<extra></extra>",
            mode="markers+text",
            textposition="top right",
            textfont={"size": 8, "color": "#182b30"},
            text=[""] * len(points),
            marker={
                "size": 6,
                "color": "#183d49",
                "opacity": 0.95,
            },
            name="Masten",
        )
    )
    figure.update_layout(
        title={
            "text": title,
            "x": 0.02,
            "xanchor": "left",
        },
        map={
            "style": "white-bg",
            "layers": [basemap_layer],
            "center": {"lat": center_lat, "lon": center_lon},
            "zoom": zoom,
        },
        margin={"l": 0, "r": 0, "t": 52, "b": 0},
        paper_bgcolor="#11191d",
        font={"family": "Segoe UI, sans-serif", "color": "#edf4f2"},
        hoverlabel={"bgcolor": "#17252a", "font": {"color": "#edf4f2"}},
        annotations=map_annotations,
        showlegend=False,
        clickmode="event+select",
    )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mast_trace_index = len(figure.data) - 1
    label_script = f"""
    const graph = document.getElementById('{{plot_id}}');
    const mastNumbers = {json.dumps(mast_numbers, ensure_ascii=True)};
    const routeNames = {json.dumps(route_options, ensure_ascii=True)};
    const routeTraceIndices = {json.dumps(route_trace_indices, ensure_ascii=True)};
    const systemTraces = {json.dumps(system_trace_indices, ensure_ascii=True)};
    const verticalLinkTraces = {json.dumps(vertical_link_trace_indices, ensure_ascii=True)};
    const mastTraceIndex = {mast_trace_index};
    const open380TraceIndices = {json.dumps(open380_trace_indices)};
    const routeStylePalette = {json.dumps(route_palette, ensure_ascii=True)};
    const basemapLayer = {json.dumps(basemap_layer, ensure_ascii=True)};

    const panelStyle = document.createElement('style');
    panelStyle.textContent = `
      #mitnetz-controls {{ position:absolute; z-index:20; top:64px; right:18px; width:248px;
        background:rgba(16,20,25,.96); color:#edf4f2; border:1px solid #2d3a40;
        border-radius:6px; box-shadow:0 10px 28px rgba(0,0,0,.24); font-family:'Segoe UI',sans-serif;
        padding:14px 14px 12px; }}
      #mitnetz-controls h3 {{ margin:0 0 10px; font-size:13px; letter-spacing:.02em; color:#bfcac7; }}
      #mitnetz-controls .control-row {{ display:flex; align-items:center; gap:9px; margin:8px 0; font-size:12px; }}
      #mitnetz-controls input[type=checkbox] {{ width:15px; height:15px; accent-color:#4c9e8d; }}
      #mitnetz-controls label {{ cursor:pointer; }}
    #mitnetz-controls .phase-swatch {{ width:14px; height:3px; flex:none; }}
      #mitnetz-controls select {{ width:100%; height:34px; box-sizing:border-box; background:#20272c; color:#edf4f2;
        border:1px solid #3b494f; border-radius:4px; padding:0 8px; outline:none; margin-top:4px; }}
      #mitnetz-controls .control-group {{ border-top:1px solid #303a40; margin-top:11px; padding-top:9px; }}
            #basemap-status {{ font-size:11px; line-height:1.4; color:#bfcac7; }}
            #basemap-retry {{ margin-top:7px; padding:5px 8px; color:#edf4f2; background:#304740;
                border:0; border-radius:4px; cursor:pointer; font:inherit; font-size:11px; }}
    `;
    document.head.appendChild(panelStyle);

    const panel = document.createElement('aside');
    panel.id = 'mitnetz-controls';
    panel.innerHTML = `
      <h3>Ebenen</h3>
      <div class="control-row"><input id="show-masts" type="checkbox" checked><label for="show-masts">Masten</label></div>
      <div class="control-row"><input id="show-110" type="checkbox" checked><label for="show-110">110-kV-Trassen</label></div>
    <div class="control-row"><input id="show-basemap" type="checkbox" checked><label for="show-basemap">Hintergrundkarte</label></div>
    <div class="control-row"><input id="show-l1" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L1']}"></span><label for="show-l1">Phasen L1 (LFP)</label></div>
    <div class="control-row"><input id="show-l2" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L2']}"></span><label for="show-l2">Phasen L2 (LFP)</label></div>
    <div class="control-row"><input id="show-l3" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L3']}"></span><label for="show-l3">Phasen L3 (LFP)</label></div>
    <div id="phase-status" role="status" style="font-size:11px;color:#bfcac7"></div>
    <div class="control-row"><input id="show-phase-links" type="checkbox" checked><label for="show-phase-links">Steilverbindungen (LFP-Kandidaten)</label></div>
      <div class="control-row"><input id="show-380" type="checkbox"><label for="show-380">380-kV-Netz (Lokal)</label></div>
    <div id="status-380" role="status" style="font-size:11px;color:#bfcac7"></div>
    <div style="font-size:10px;color:#bfcac7">380 kV: © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener" style="color:#bfcac7">OpenStreetMap-Mitwirkende</a></div>
      <div class="control-group">
        <label for="route-select">Trasse auswählen</label>
        <select id="route-select"><option value="">Alle Trassen</option></select>
        <label for="line-color-select" style="display:block;margin-top:10px">Linienfarbe</label>
        <select id="line-color-select"><option value="route">Nach Trasse</option><option value="uniform">Einheitlich</option></select>
            </div>
            <div class="control-group">
                <div id="basemap-status" role="status">Hintergrundkarte wird geprüft …</div>
                <button id="basemap-retry" type="button" hidden>Erneut laden</button>
      </div>`;
    graph.parentElement.appendChild(panel);

        const basemapStatus = panel.querySelector('#basemap-status');
        const basemapRetry = panel.querySelector('#basemap-retry');
        function checkBasemap() {{
            basemapStatus.textContent = 'Hintergrundkarte wird geprüft …';
            basemapRetry.hidden = true;
            const image = new Image();
            image.onload = () => {{ basemapStatus.textContent = 'Hintergrundkarte: basemap.de'; }};
            image.onerror = () => {{
                basemapStatus.textContent = 'Hintergrundkarte nicht erreichbar. Internet- oder Proxyverbindung prüfen.';
                basemapRetry.hidden = false;
            }};
            image.src = 'https://sgx.geodatenzentrum.de/wms_basemapde?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=de_basemapde_web_raster_farbe&STYLES=default&CRS=EPSG:3857&BBOX=1252344,6574807,1408887,6731350&WIDTH=256&HEIGHT=256&FORMAT=image/png';
        }}
        basemapRetry.addEventListener('click', () => location.reload());
        checkBasemap();

    const routeSelect = panel.querySelector('#route-select');
    routeNames.forEach(name => {{
      const option = document.createElement('option');
      option.value = name; option.textContent = name; routeSelect.appendChild(option);
    }});

    const routeIndices = Object.values(routeTraceIndices);
    let show110 = true;
    let showL1 = true;
    let showL2 = true;
    let showL3 = true;
    let showPhaseLinks = true;
    let show380 = false;
    let request380 = null;
    let cached380 = null;

    panel.querySelector('#show-basemap').addEventListener('change', event => {{
        Plotly.relayout(graph, {{'map.layers': event.target.checked ? [basemapLayer] : []}});
    }});

    function applyRouteSelection() {{
      const selected = routeSelect.value;
            const visibility = Object.keys(routeTraceIndices).map(routeName =>
                show110 && (!selected || selected === routeName));
            if (routeIndices.length) Plotly.restyle(graph, {{visible: visibility}}, routeIndices);
            if (selected) fitSelectedRoute(selected);
            updateSystems();
    }}

    function fitSelectedRoute(routeName) {{
        const trace = graph.data[routeTraceIndices[routeName]];
        if (!trace) return;
        const coordinates = trace.lat.map((latitude, index) => [latitude, trace.lon[index]])
            .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1]));
        if (!coordinates.length) return;
        const latitudes = coordinates.map(point => point[0]);
        const longitudes = coordinates.map(point => point[1]);
        const centerLat = (Math.min(...latitudes) + Math.max(...latitudes)) / 2;
        const centerLon = (Math.min(...longitudes) + Math.max(...longitudes)) / 2;
        const span = Math.max(
            Math.max(...latitudes) - Math.min(...latitudes),
            (Math.max(...longitudes) - Math.min(...longitudes)) * Math.cos(centerLat * Math.PI / 180),
            0.001
        );
        const zoom = Math.min(13, Math.max(8, Math.log2(180 / span) - 1));
        Plotly.relayout(graph, {{'map.center': {{lat: centerLat, lon: centerLon}}, 'map.zoom': zoom}});
    }}

    panel.querySelector('#show-110').addEventListener('change', event => {{
      show110 = event.target.checked; applyRouteSelection();
    }});
    routeSelect.addEventListener('change', applyRouteSelection);
        panel.querySelector('#show-l1').addEventListener('change', event => {{
            showL1 = event.target.checked;
            updateSystems();
        }});
        panel.querySelector('#show-l2').addEventListener('change', event => {{
            showL2 = event.target.checked;
            updateSystems();
        }});
        panel.querySelector('#show-l3').addEventListener('change', event => {{
            showL3 = event.target.checked;
            updateSystems();
        }});
        panel.querySelector('#show-phase-links').addEventListener('change', event => {{
            showPhaseLinks = event.target.checked;
            updateSystems();
        }});

        function updateSystems() {{
            const zoom = Number(graph._fullLayout?.map?.zoom ?? 0);
            const selected = routeSelect.value;
            const available = systemTraces.some(trace => !selected || selected === trace.route);
            panel.querySelector('#phase-status').textContent = !available
                ? (selected ? 'Für diese Trasse sind keine Phasen zugeordnet.' : 'Keine Phasen zugeordnet.')
                : zoom < 13 ? 'Phasen ab Zoomstufe 13 sichtbar.' : '';
            const indices = [], visibility = [];
            systemTraces.forEach(trace => {{
                const phaseActive = (trace.phase === 'L1' && showL1) || (trace.phase === 'L2' && showL2) || (trace.phase === 'L3' && showL3);
                const visible = show110 && phaseActive && zoom >= 13 && (!selected || selected === trace.route);
                indices.push(trace.index);
                visibility.push(visible);
            }});
            if (indices.length) {{
                Plotly.restyle(graph, {{visible: visibility}}, indices);
            }}
            const verticalLinkIndices = verticalLinkTraces.map(trace => trace.index);
            const verticalLinkVisibility = verticalLinkTraces.map(trace =>
                show110 && showPhaseLinks && zoom >= 13 && (!selected || selected === trace.route));
            if (verticalLinkIndices.length) {{
                Plotly.restyle(graph, {{visible: verticalLinkVisibility}}, verticalLinkIndices);
            }}
        }}

        function appendOffsetPolyline(lats, lons, sign, offsetMeters, outLat, outLon) {{
            const n = lats.length;
            if (n === 0) return;
            if (n === 1) {{
                outLat.push(lats[0]); outLon.push(lons[0]);
                return;
            }}
            const pts = [];
            for (let i = 0; i < n; i++) {{
                pts.push({{lat: lats[i], lon: lons[i]}});
            }}
            const offsetPts = [];
            for (let i = 0; i < n; i++) {{
                const p = pts[i];
                const cosLat = Math.cos(p.lat * Math.PI / 180);
                let nx = 0, ny = 0, miterFactor = 1.0;
                if (i === 0) {{
                    const next = pts[1];
                    const dx = (next.lon - p.lon) * cosLat * 111320;
                    const dy = (next.lat - p.lat) * 111320;
                    const len = Math.hypot(dx, dy);
                    nx = len ? -dy / len : 0;
                    ny = len ? dx / len : 0;
                }} else if (i === n - 1) {{
                    const prev = pts[n - 2];
                    const dx = (p.lon - prev.lon) * cosLat * 111320;
                    const dy = (p.lat - prev.lat) * 111320;
                    const len = Math.hypot(dx, dy);
                    nx = len ? -dy / len : 0;
                    ny = len ? dx / len : 0;
                }} else {{
                    const prev = pts[i - 1];
                    const next = pts[i + 1];
                    const dx1 = (p.lon - prev.lon) * cosLat * 111320;
                    const dy1 = (p.lat - prev.lat) * 111320;
                    const len1 = Math.hypot(dx1, dy1);
                    const nx1 = len1 ? -dy1 / len1 : 0;
                    const ny1 = len1 ? dx1 / len1 : 0;
                    const dx2 = (next.lon - p.lon) * cosLat * 111320;
                    const dy2 = (next.lat - p.lat) * 111320;
                    const len2 = Math.hypot(dx2, dy2);
                    const nx2 = len2 ? -dy2 / len2 : 0;
                    const ny2 = len2 ? dx2 / len2 : 0;
                    nx = (nx1 + nx2) / 2;
                    ny = (ny1 + ny2) / 2;
                    const nlen = Math.hypot(nx, ny);
                    if (nlen > 0.001) {{ nx /= nlen; ny /= nlen; }}
                    const dot = nx * nx1 + ny * ny1;
                    miterFactor = dot > 0.2 ? Math.min(2.5, 1 / dot) : 1.0;
                }}
                const totalOffset = sign * offsetMeters * miterFactor;
                const offLat = ny * totalOffset / 111320;
                const offLon = nx * totalOffset / (111320 * cosLat);
                offsetPts.push({{lat: p.lat + offLat, lon: p.lon + offLon}});
            }}
            offsetPts.forEach(p => {{
                outLat.push(p.lat);
                outLon.push(p.lon);
            }});
        }}
        let previousSystemZoom = null;
        let systemZoomTimer = null;
        graph.on('plotly_relayout', eventData => {{
            const zoom = Number(eventData['map.zoom'] ?? graph._fullLayout?.map?.zoom ?? 0);
            if (zoom !== previousSystemZoom) {{
                previousSystemZoom = zoom;
                clearTimeout(systemZoomTimer);
                systemZoomTimer = setTimeout(updateSystems, 150);
            }}
        }});

    panel.querySelector('#line-color-select').addEventListener('change', event => {{
      const uniform = event.target.value === 'uniform';
            const colors = routeIndices.map((_, position) =>
                uniform ? '#202428' : routeStylePalette[position % routeStylePalette.length]);
            if (routeIndices.length) Plotly.restyle(graph, {{'line.color': colors}}, routeIndices);
    }});

    panel.querySelector('#show-masts').addEventListener('change', event => {{
      Plotly.restyle(graph, {{visible: event.target.checked}}, [mastTraceIndex]);
    }});

    function is380Feature(feature) {{
      const tags = feature.tags || {{}};
      const raw = String(tags.voltage || '').replace(/,/g,' ').replace(/;/g,' ').trim();
      return raw.split(/\\s+/).some(value => {{
        const number = Number(String(value).replace(/[^0-9.]/g,''));
        return number === 380000 || number === 380;
      }});
    }}

    async function load380Layer() {{
      if (!show380) return;
            const status = panel.querySelector('#status-380');
            const mapObject = graph._fullLayout.map;
            const bounds = mapObject && mapObject._subplot && mapObject._subplot.map
                ? mapObject._subplot.map.getBounds()
                : null;
            if (!bounds) {{
                status.textContent = '380-kV-Daten: Kartenausschnitt nicht verfügbar';
                return;
            }}
            const view = {{south:bounds.getSouth(), west:bounds.getWest(), north:bounds.getNorth(), east:bounds.getEast()}};
            if (cached380 && Date.now() - cached380.loadedAt < 300000 &&
                    view.south >= cached380.view.south && view.west >= cached380.view.west &&
                    view.north <= cached380.view.north && view.east <= cached380.view.east) {{
                if (request380) request380.abort();
                request380 = null;
                await Plotly.restyle(graph, {{visible:true}}, open380TraceIndices);
                status.textContent = cached380.status;
                return;
            }}
            if (request380) request380.abort();
            const request = new AbortController();
            request380 = request;
            status.textContent = '380-kV-Daten werden geladen …';
            const timeout = setTimeout(() => request.abort(), 25000);
      try {{
                const bbox = `${{view.south}},${{view.west}},${{view.north}},${{view.east}}`;
                const query = `[out:json][timeout:10];(way[\"power\"=\"line\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}});node[\"power\"=\"substation\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}});way[\"power\"=\"substation\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}}););out geom;`;
        const endpoints = [
            'http://194.113.77.200:8080/api/interpreter',
            'https://overpass-api.de/api/interpreter',
            'https://overpass.kumi.systems/api/interpreter',
            'https://maps.mail.ru/osm/tools/overpass/api/interpreter'
        ];
        let data = null;
        let lastError = null;
        for (const ep of endpoints) {{
            try {{
                const response = await fetch(ep, {{method:'POST',body:'data=' + encodeURIComponent(query),headers:{{'Content-Type':'application/x-www-form-urlencoded'}},signal:request.signal}});
                if (!response.ok) throw new Error('HTTP ' + response.status);
                if (!(response.headers.get('content-type') || '').toLowerCase().includes('json')) {{
                    throw new Error('Nicht-JSON');
                }}
                data = await response.json();
                break;
            }} catch (err) {{
                lastError = err;
            }}
        }}
        if (!data) throw (lastError || new Error('Alle Overpass-Endpunkte fehlgeschlagen'));
        if (request !== request380 || !show380) return;
        const lineLat = [], lineLon = [], subLat = [], subLon = [], subText = [];
        (data.elements || []).forEach(element => {{
          if (!is380Feature(element)) return;
          if (element.type === 'node' && element.tags && element.tags.power === 'substation') {{
            subLat.push(element.lat); subLon.push(element.lon);
            subText.push(element.tags.name || '380-kV-Umspannwerk');
          }}
          if (element.type === 'way' && element.tags && element.tags.power === 'line' && element.geometry) {{
            element.geometry.forEach(point => {{lineLat.push(point.lat); lineLon.push(point.lon);}});
            lineLat.push(null); lineLon.push(null);
          }}
          if (element.type === 'way' && element.tags && element.tags.power === 'substation' && element.geometry && element.geometry.length) {{
            const lat = element.geometry.reduce((sum,p)=>sum+p.lat,0) / element.geometry.length;
            const lon = element.geometry.reduce((sum,p)=>sum+p.lon,0) / element.geometry.length;
            subLat.push(lat); subLon.push(lon); subText.push(element.tags.name || '380-kV-Umspannwerk');
          }}
        }});
                await Plotly.restyle(graph, {{lat:[lineLat,subLat], lon:[lineLon,subLon], text:[[],subText], visible:[true,true]}}, open380TraceIndices);
                status.textContent = `${{lineLat.filter(value => value === null).length}} Leitungen, ${{subLat.length}} Umspannwerke (OSM)`;
                cached380 = {{view:view, loadedAt:Date.now(), status:status.textContent}};
            }} catch (error) {{
                if (request === request380 && show380) {{
                    status.textContent = '380-kV-Daten nicht erreichbar: ' + (error.name === 'AbortError' ? 'Zeitüberschreitung' : error.message);
                    await Plotly.restyle(graph, {{visible:false}}, open380TraceIndices);
                }}
            }} finally {{ clearTimeout(timeout); }}
    }}

    panel.querySelector('#show-380').addEventListener('change', event => {{
        show380 = event.target.checked;
        Plotly.restyle(graph, {{visible: show380}}, open380TraceIndices);
        panel.querySelector('#status-380').textContent = show380 ? '380-kV-Netz (Lokal geladen)' : '';
    }});
    const hiddenLabels = mastNumbers.map(() => '');
    let labelsShown = null;
    function updateMastLabels(eventData = {{}}) {{
        const zoomFromEvent = eventData['map.zoom'];
        const zoom = Number(zoomFromEvent ?? (graph._fullLayout.map && graph._fullLayout.map.zoom) ?? 0);
        const showLabels = zoom >= 10;
        if (showLabels === labelsShown) return;
        labelsShown = showLabels;
        Plotly.restyle(graph, {{text: [showLabels ? mastNumbers : hiddenLabels]}}, [mastTraceIndex]);
    }}
    graph.on('plotly_afterplot', () => updateMastLabels());
    graph.on('plotly_relayout', eventData => updateMastLabels(eventData));
    """
    html = pio.to_html(
        figure,
        include_plotlyjs=True,
        full_html=True,
        config={
            "displaylogo": False,
            "scrollZoom": True,
            "responsive": True,
        },
    )
    graph_id = re.search(r'<div id="([^"]+)" class="plotly-graph-div"', html)
    if graph_id is None:
        raise ValueError("Die Karte konnte nicht initialisiert werden.")
    label_script = label_script.replace("{plot_id}", graph_id.group(1))
    initializer = f"""
    <script>
    (function initializeControls() {{
        const plot = document.getElementById({json.dumps(graph_id.group(1))});
        if (!plot || !plot.data || typeof plot.on !== 'function') {{
            setTimeout(initializeControls, 100);
            return;
        }}
        {label_script}
        updateSystems();
        updateMastLabels();
    }})();
    </script>
    """
    output_path.write_text(html.replace("</body>", initializer + "</body>"), encoding="utf-8")
    report_path = output_path.with_name(output_path.stem + "_LFPlan_Zuordnung.csv")
    assignment_report.to_csv(report_path, sep=";", index=False, encoding="utf-8-sig")
    if open_browser:
        webbrowser.open(output_path.resolve().as_uri())

    return {
        "displayed": len(points),
        "skipped_without_coordinates": skipped,
        "line_segments": line_count,
        "system_segments": len(system_matches),
        "output_path": output_path,
        "phase_assignment_report": report_path,
        "phase_assignment_counts": assignment_counts,
    }
