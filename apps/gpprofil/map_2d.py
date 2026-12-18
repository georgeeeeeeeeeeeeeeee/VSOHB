from html import escape
from collections import deque
import hashlib
import json
from pathlib import Path
import re
import shutil
import warnings
import webbrowser
from urllib.parse import quote

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from pyproj import Transformer
from scipy.spatial import cKDTree
from apps.gpprofil.phase_plan_catalog import _conductor_review_rows, _read_missing_conductor_texts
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
    if "Nummer (*)" in points.columns:
        source_numbers = points["Nummer (*)"].astype("string").str.strip()
        source_numbers = source_numbers.mask(source_numbers.str.casefold().isin({"", "nan", "none", "<na>"})).fillna("")
        labels = source_numbers.tolist()
    else:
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
        & ~route_records["Stammleitung"].astype(str).str.strip().str.casefold().isin({"", "#nv", "nan", "none"})
        & ~route_records["Trasse"].astype(str).str.strip().str.casefold().isin({"", "#nv", "nan", "none"})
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
        .fillna(pd.Series(labels, index=points.index))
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
                "ambiguous_mast_numbers": set(),
                "inferred_edges": set(),
                "suppressed_edges": [],
                "stammleitung": group_stammleitung,
                "segments": 0,
            },
        )
        for record in records:
            name = str(record["Mastnummer"]).strip().casefold()
            point = (record["_latitude"], record["_longitude"])
            if name in group_trace["mast_points"] and group_trace["mast_points"][name] != point:
                group_trace["ambiguous_mast_numbers"].add(name)
            else:
                group_trace["mast_points"][name] = point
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
        existing = {
            frozenset(((float(lat_a), float(lon_a)), (float(lat_b), float(lon_b))))
            for lat_a, lon_a, lat_b, lon_b in zip(route["lat"], route["lon"], route["lat"][1:], route["lon"][1:])
            if all(value is not None for value in (lat_a, lon_a, lat_b, lon_b))
        }
        if frozenset(coordinates) in existing:
            continue
        route["lat"].extend([coordinates[0][0], coordinates[1][0], None])
        route["lon"].extend([coordinates[0][1], coordinates[1][1], None])
        route["mast_numbers"].extend(names + [None])
        route["mast_points"].update({name.casefold(): point for name, point in zip(names, coordinates)})
        route["segments"] += 1
        if "ungeprueft" in str(edge.get("source", "")).casefold().replace("ü", "ue"):
            key = tuple(sorted(name.casefold() for name in names))
            route.setdefault("inferred_edges", set()).add(key)
            route.setdefault("edge_sources", {})[key] = str(edge.get("source", ""))


def _add_source_mast_edges(route_traces: dict, points: pd.DataFrame, maintenance: pd.DataFrame, edges: list[dict]) -> None:
    id_column = "Objekt-ID im Quellsystem (EAM)"
    if maintenance is None or any(column not in points for column in (id_column, "Nummer (*)", "X-Koordinate", "Y-Koordinate")):
        return
    if any(column not in maintenance for column in (id_column, "Stammleitung", "Trasse", "Mastnummer")):
        return
    anchors = points.drop_duplicates(id_column).set_index(id_column)
    records = maintenance.drop_duplicates(id_column).set_index(id_column)
    numbers = points["Nummer (*)"].astype("string").str.strip().str.casefold()
    x_values = pd.to_numeric(points["X-Koordinate"], errors="coerce")
    y_values = pd.to_numeric(points["Y-Koordinate"], errors="coerce")
    for edge in edges:
        route = route_traces.get(edge.get("trasse"))
        anchor_id = edge.get("anchor_id")
        source = edge.get("source_mast", {})
        if route is None or anchor_id not in anchors.index or anchor_id not in records.index:
            continue
        record = records.loc[anchor_id]
        if str(record["Stammleitung"]).strip() != edge.get("stammleitung") or str(record["Trasse"]).strip() != edge.get("trasse"):
            continue
        try:
            source_x, source_y = float(source["x"]), float(source["y"])
            number = str(source["nummer"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        candidates = points.loc[numbers.eq(number.casefold()) & (x_values - source_x).abs().le(1.0) & (y_values - source_y).abs().le(1.0)]
        if len(candidates) != 1:
            continue
        mast = candidates.iloc[0]
        anchor = anchors.loc[anchor_id]
        coordinates = [(float(anchor["_latitude"]), float(anchor["_longitude"])), (float(mast["_latitude"]), float(mast["_longitude"]))]
        existing = {
            frozenset(((float(lat_a), float(lon_a)), (float(lat_b), float(lon_b))))
            for lat_a, lon_a, lat_b, lon_b in zip(route["lat"], route["lon"], route["lat"][1:], route["lon"][1:])
            if all(value is not None for value in (lat_a, lon_a, lat_b, lon_b))
        }
        if frozenset(coordinates) in existing:
            continue
        names = [str(record["Mastnummer"]).strip(), number]
        route["lat"].extend([coordinates[0][0], coordinates[1][0], None])
        route["lon"].extend([coordinates[0][1], coordinates[1][1], None])
        route["mast_numbers"].extend(names + [None])
        route["mast_points"].update({name.casefold(): point for name, point in zip(names, coordinates)})
        route["segments"] += 1


def _match_systems_to_segments(route_traces, systems, max_distance=30.0, ambiguity_distance=5.0, ambiguous_keys=None):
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
            names = trace.get("mast_numbers", [])[index:index + 2]
            if len(names) == 2 and all(name is not None for name in names):
                edge_key = tuple(sorted(str(name).strip().casefold() for name in names))
                if edge_key in trace.get("inferred_edges", set()):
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
    uncertain = {}
    for _, row in systems.iterrows():
        name = row.get("Kurzname (*)")
        side = str(row.get("Systemlage (*)", "")).strip().casefold()
        side_match = re.fullmatch(r"system\s+([a-z])", side)
        if pd.isna(name) or not str(name).strip() or side_match is None:
            continue
        side_name = side_match.group(1).upper()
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
            distance = np.linalg.norm(position - (start + np.clip(fraction, 0.0, 1.0) * direction))
            if distance <= max_distance:
                nearby.append((distance, route_name, index, fraction))
        nearby.sort()
        if not nearby:
            continue
        if len(nearby) > 1 and nearby[1][0] - nearby[0][0] < ambiguity_distance:
            for distance, route_name, index, fraction in nearby:
                if distance - nearby[0][0] < ambiguity_distance:
                    uncertain.setdefault((route_name, index, side_name), set()).add(str(name).strip())
            continue
        _, route_name, index, fraction = nearby[0]
        if not 0.0 <= fraction <= 1.0:
            uncertain.setdefault((route_name, index, side_name), set()).add(str(name).strip())
            continue
        key = (route_name, index, side_name)
        candidates.setdefault(key, set()).add(str(name).strip())

    resolved = {}
    for key in candidates.keys() | uncertain.keys():
        names = candidates.get(key, set())
        weak_names = uncertain.get(key, set())
        if len(names) == 1 and all(name.casefold() == next(iter(names)).casefold() for name in weak_names):
            resolved[key] = next(iter(names))
        elif ambiguous_keys is not None:
            ambiguous_keys.add(key)
    return resolved


def _interpolate_system_matches(route_traces: dict, matches: dict, ambiguous_keys=None) -> dict:
    resolved = dict(matches)
    ambiguous_keys = ambiguous_keys or set()
    for route_name, trace in route_traces.items():
        latitudes = trace["lat"]
        longitudes = trace["lon"]
        sides = {"A", "B"} | {key[2] for key in matches if key[0] == route_name} | {key[2] for key in ambiguous_keys if key[0] == route_name}
        for side in sorted(sides):
            previous_index = None
            previous_name = None
            for index in range(len(latitudes) - 1):
                if (route_name, index, side) in ambiguous_keys or any(value is None for value in (
                    latitudes[index], latitudes[index + 1], longitudes[index], longitudes[index + 1]
                )):
                    previous_index = None
                    previous_name = None
                    continue
                name = matches.get((route_name, index, side))
                if name is None:
                    continue
                if previous_index is not None and name.strip().casefold() == previous_name.strip().casefold():
                    for missing_index in range(previous_index + 1, index):
                        resolved[(route_name, missing_index, side)] = previous_name
                previous_index = index
                previous_name = name
    return resolved


def _system_name_key(value) -> str:
    text = str(value or "").casefold()
    return re.sub(r"[^a-z0-9]+", "", text.replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "s"))


def _model_for_system(system_name: str, mast_start, mast_end, model_lines: list[dict]) -> dict | None:
    key = _system_name_key(system_name)
    candidates = [line for line in model_lines if key and _system_name_key(line.get("LTG", "")) == key]
    first = re.fullmatch(r"\d+", str(mast_start or "").strip())
    second = re.fullmatch(r"\d+", str(mast_end or "").strip())
    if not first or not second:
        return None
    mast_low, mast_high = sorted((int(first.group()), int(second.group())))
    bounded = []
    for line in candidates:
        limits = re.fullmatch(r"\s*M\s*(\d+)\s*-\s*M\s*(\d+)\s*", line.get("LTH", ""), re.IGNORECASE)
        if limits:
            low, high = sorted((int(limits.group(1)), int(limits.group(2))))
            if low <= mast_low and mast_high <= high:
                bounded.append(line)
    return bounded[0] if len(bounded) == 1 else None


def _common_system_properties(model_lines: list[dict]) -> dict:
    if not model_lines:
        return {}
    properties = [line.get("properties", {}) for line in model_lines]
    common = {}
    for key in set.intersection(*(set(values) for values in properties)):
        values = [item[key] for item in properties]
        if any(value is None or pd.isna(value) or (isinstance(value, str) and value.strip().casefold() in {"", "nan", "none", "<na>"}) for value in values):
            continue
        if all(value == values[0] for value in values[1:]):
            common[key] = values[0]
    return common


def _system_consensus(system_features: list[dict], model_lines: list[dict]) -> dict:
    model_lookup = {}
    for line in model_lines:
        model_lookup.setdefault(_system_name_key(line.get("LTG", "")), []).append(line)
    result = {}
    for feature in system_features:
        name = feature["properties"].get("system", "")
        if not name or name in result:
            continue
        candidates = model_lookup.get(_system_name_key(name), [])
        if len(candidates) > 1:
            common = _common_system_properties(candidates)
            if common:
                result[name] = {"properties": common, "candidate_count": len(candidates)}
    return result


def _plan_conductor_edges(route_traces: dict, rows: list[dict], conflicts: dict | None = None) -> dict:
    graphs = {}
    for route_name, trace in route_traces.items():
        graph = {}
        for first, second in zip(trace.get("mast_numbers", []), trace.get("mast_numbers", [])[1:]):
            if first is None or second is None:
                continue
            first, second = str(first).strip().casefold(), str(second).strip().casefold()
            if first == second:
                continue
            graph.setdefault(first, set()).add(second)
            graph.setdefault(second, set()).add(first)
        graphs[route_name] = graph

    evidence = {}
    for row in rows:
        if row.get("Status") not in {"kandidat_ungeprueft", "kandidat_ohne_BL_ungeprueft", "kandidat_plan_mastbereich_ungeprueft"}:
            continue
        route = row.get("Trasse_Kandidat", "")
        graph = graphs.get(route, {})
        start, end = str(row.get("Mast_von", "")).strip().casefold(), str(row.get("Mast_bis", "")).strip().casefold()
        if row.get("Status") == "kandidat_plan_mastbereich_ungeprueft":
            if not start.isdecimal() or not end.isdecimal() or route not in route_traces:
                continue
            low, high = sorted((int(start), int(end)))
            ambiguous = route_traces[route].get("ambiguous_mast_numbers", set())
            inferred = route_traces[route].get("inferred_edges", set())
            value = row.get("Leiterseil_Text", "").strip()
            if not value:
                continue
            for first, neighbors in graph.items():
                for second in neighbors:
                    edge = tuple(sorted((first, second)))
                    if first >= second or first in ambiguous or second in ambiguous or edge in inferred:
                        continue
                    if first.isdecimal() and second.isdecimal() and low <= int(first) <= high and low <= int(second) <= high:
                        key = (route, *edge)
                        evidence.setdefault(key, []).append({"value": value, "source": row.get("Quelle_DWG", ""),
                                                            "bl": "", "status": row["Status"]})
            continue
        if start == "portal" and start not in graph:
            portals = [name for name in graph if re.search(r"\bportal\b", name)]
            start = portals[0] if len(portals) == 1 else start
        if end == "portal" and end not in graph:
            portals = [name for name in graph if re.search(r"\bportal\b", name)]
            end = portals[0] if len(portals) == 1 else end
        if start not in graph or end not in graph or start == end:
            continue
        ambiguous = route_traces[route].get("ambiguous_mast_numbers", set())
        if start in ambiguous or end in ambiguous:
            continue
        def find_path(blocked=None):
            previous = {start: None}
            queue = deque([start])
            while queue and end not in previous:
                node = queue.popleft()
                for neighbor in graph.get(node, set()):
                    edge = tuple(sorted((node, neighbor)))
                    if neighbor not in previous and edge != blocked:
                        previous[neighbor] = node
                        queue.append(neighbor)
            if end not in previous:
                return []
            path = []
            node = end
            while node is not None:
                path.append(node)
                node = previous[node]
            return list(reversed(path))
        path = find_path()
        if not path or any(node in ambiguous for node in path):
            continue
        path_edges = [tuple(sorted((first, second))) for first, second in zip(path, path[1:])]
        if any(find_path(edge) for edge in path_edges):
            continue
        if any(edge in route_traces[route].get("inferred_edges", set()) for edge in path_edges):
            continue
        value = row.get("Leiterseil_Text", "").strip()
        if not value:
            continue
        for first, second in path_edges:
            key = (route, first, second)
            evidence.setdefault(key, []).append({"value": value, "source": row.get("Quelle_DWG", ""),
                                                "bl": row.get("BL_Kandidat", ""), "status": row["Status"]})
    resolved = {}
    for key, items in evidence.items():
        if len({item["value"].strip().casefold() for item in items}) == 1:
            resolved[key] = items
        elif conflicts is not None:
            conflicts[key] = items
    return resolved


def _maplibre_system_layers(route_traces: dict, matches: dict, ambiguous_keys: set, model_lines: list[dict]) -> tuple[dict, dict]:
    resolved = _interpolate_system_matches(route_traces, matches, ambiguous_keys)
    model_lookup = {}
    for line in model_lines:
        model_lookup.setdefault(_system_name_key(line.get("LTG", "")), []).append(line)
    extra_sides = {}
    for route_name, index, side in set(resolved) | ambiguous_keys:
        if side not in {"A", "B"}:
            extra_sides.setdefault((route_name, index), set()).add(side)
    routes = []
    systems = []
    for route_name, trace in route_traces.items():
        latitudes, longitudes = trace["lat"], trace["lon"]
        mast_numbers = trace.get("mast_numbers", [])
        for index in range(len(latitudes) - 1):
            if any(value is None for value in (latitudes[index], latitudes[index + 1], longitudes[index], longitudes[index + 1])):
                continue
            start = str(mast_numbers[index] or "") if index < len(mast_numbers) else ""
            end = str(mast_numbers[index + 1] or "") if index + 1 < len(mast_numbers) else ""
            edge_key = tuple(sorted((start.strip().casefold(), end.strip().casefold())))
            inferred = edge_key in trace.get("inferred_edges", set())
            coordinates = [[float(longitudes[index]), float(latitudes[index])], [float(longitudes[index + 1]), float(latitudes[index + 1])]]
            additional = sorted(extra_sides.get((route_name, index), set()))
            topology = trace.get("edge_sources", {}).get(edge_key, "Automatisch ergänzt, ungeprüft") if inferred else "Bestand oder bestätigt"
            properties = {"name": route_name, "mast_start": start, "mast_end": end,
                          "extra_sides": ",".join(additional), "has_extra_systems": bool(additional),
                          "topology": topology}
            sides = ["A", "B", *additional]
            for side_index, side in enumerate(sides):
                key = (route_name, index, side)
                system_name = "" if inferred else resolved.get(key, "")
                candidates = model_lookup.get(_system_name_key(system_name), [])
                line = _model_for_system(system_name, start, end, candidates) if system_name else None
                model_name = line["name"] if line else ""
                status = (
                    "Verlauf ungeprüft; System offen" if inferred else
                    "Mehrdeutige Systemlage" if key in ambiguous_keys else
                    "Keine Systemlage zugeordnet" if not system_name else
                    "Modellabschnitt nicht eindeutig" if line is None else
                    "Automatisch zwischen Systempunkten, ungeprüft" if key not in matches else
                    "Automatisch über Systempunkt, ungeprüft"
                )
                properties[f"system_{side}"] = system_name
                properties[f"model_{side}"] = model_name
                properties[f"status_{side}"] = status
                properties[f"lth_tid_{side}"] = line.get("LTH_TID", "") if line else ""
                systems.append({
                    "type": "Feature", "geometry": {"type": "LineString", "coordinates": coordinates},
                    "properties": {"name": route_name, "mast_start": start, "mast_end": end, "side": side,
                                   "system": system_name, "model": model_name, "status": status,
                                   "topology": properties["topology"],
                                   "lth_tid": line.get("LTH_TID", "") if line else "",
                                   "offset": (side_index - (len(sides) - 1) / 2) * 6},
                })
            routes.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coordinates}, "properties": properties})
    return {"type": "FeatureCollection", "features": routes}, {"type": "FeatureCollection", "features": systems}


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


def _add_plan_route_edges(route_traces: dict, catalog: dict, max_segment_length: float = 1000.0) -> int:
    added = 0
    for route_name, trace in route_traces.items():
        plan = _phase_plan_for_route(trace, route_name, catalog)
        if plan is None:
            continue
        route_key = _normalized_plan_key(route_name)
        route_edges = [edges for name, edges in plan.get("phase_edges_by_route", {}).items()
                       if _normalized_plan_key(name) == route_key]
        if len(route_edges) != 1:
            continue
        points = trace.get("mast_points", {})
        if not points:
            continue
        point_names = list(points)
        point_indices = {name: index for index, name in enumerate(point_names)}
        east, north = _PROJECTED_TRANSFORMER.transform(
            [points[name][1] for name in point_names], [points[name][0] for name in point_names]
        )
        positions = np.column_stack((east, north))
        ambiguous = trace.get("ambiguous_mast_numbers", set())
        existing = {
            tuple(sorted((str(first).strip().casefold(), str(second).strip().casefold())))
            for first, second in zip(trace.get("mast_numbers", []), trace.get("mast_numbers", [])[1:])
            if first is not None and second is not None
        }
        for edge in route_edges[0]:
            names = [str(value).strip().casefold() for value in edge.get("mast_numbers", [])]
            if len(names) != 2 or names[0] == names[1] or not {"L1", "L2", "L3"}.issubset(edge.get("phases", [])):
                continue
            key = tuple(sorted(names))
            if key in existing or any(name not in points or name in ambiguous for name in names):
                continue
            longitude = [points[name][1] for name in names]
            latitude = [points[name][0] for name in names]
            start = positions[point_indices[names[0]]]
            end = positions[point_indices[names[1]]]
            direction = end - start
            length = float(np.linalg.norm(direction))
            if length <= 0 or length > max_segment_length:
                continue
            fractions = (positions - start) @ direction / (length * length)
            distances = np.linalg.norm(positions - (start + fractions[:, None] * direction), axis=1)
            if np.any((fractions > 0.05) & (fractions < 0.95) & (distances < 30)):
                continue
            trace["lat"].extend(latitude + [None])
            trace["lon"].extend(longitude + [None])
            trace["mast_numbers"].extend(names + [None])
            trace["segments"] += 1
            trace.setdefault("inferred_edges", set()).add(key)
            trace.setdefault("edge_sources", {})[key] = "LFPlan automatisch, ungeprüft"
            existing.add(key)
            added += 1
    return added


def _route_gap_candidates(route_traces: dict, max_distance: float = 1000.0, max_neighbors: int | None = None) -> pd.DataFrame:
    rows = []
    for route_name, trace in route_traces.items():
        points = trace.get("mast_points", {})
        ambiguous = trace.get("ambiguous_mast_numbers", set())
        edges = {
            tuple(sorted((str(first).strip().casefold(), str(second).strip().casefold())))
            for first, second in zip(trace.get("mast_numbers", []), trace.get("mast_numbers", [])[1:])
            if first is not None and second is not None
        }
        degree = {name: 0 for name in points}
        for first, second in edges:
            if first in degree:
                degree[first] += 1
            if second in degree:
                degree[second] += 1
        names = [name for name in points if degree[name] <= 1 and name not in ambiguous]
        if len(names) < 2:
            continue
        east, north = _PROJECTED_TRANSFORMER.transform(
            [points[name][1] for name in names], [points[name][0] for name in names]
        )
        positions = np.column_stack((east, north))
        tree = cKDTree(positions)
        seen = set()
        for index, name in enumerate(names):
            nearby = []
            for neighbor in tree.query_ball_point(positions[index], max_distance):
                if neighbor == index:
                    continue
                key = tuple(sorted((name, names[neighbor])))
                if key in edges:
                    continue
                distance = float(np.linalg.norm(positions[index] - positions[neighbor]))
                if distance > 0:
                    nearby.append((distance, key))
            candidates = sorted(nearby)
            if max_neighbors is not None:
                candidates = candidates[:max_neighbors]
            for distance, key in candidates:
                if key in seen:
                    continue
                seen.add(key)
                rows.append({"Trasse": route_name, "Mast_von": key[0], "Mast_bis": key[1],
                             "Abstand_m": round(distance, 1), "Status": "Geografischer Kandidat; nicht bestätigt"})
    return pd.DataFrame(rows, columns=["Trasse", "Mast_von", "Mast_bis", "Abstand_m", "Status"])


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


def _prepare_model_line_payload(
    model_connections: pd.DataFrame | None,
    model_load_profiles: pd.DataFrame | None,
    pronet_lines: pd.DataFrame | None,
) -> dict:
    lines = []
    if model_connections is None or model_connections.empty:
        return {"lines": lines, "times": [], "profiles": {}}

    connections = model_connections.copy()
    connections.columns = connections.columns.str.strip()
    if "Leitung" not in connections.columns:
        return {"lines": lines, "times": [], "profiles": {}}

    pronet = pronet_lines.copy() if pronet_lines is not None else pd.DataFrame()
    if not pronet.empty:
        pronet.columns = pronet.columns.str.strip()

    type_rows = (
        connections[["kleinstes Leiterseil", "Tragfaehigkeit MW", "Tragfaehigkeit A"]]
        .drop_duplicates()
            .sort_values(["Tragfaehigkeit MW", "Tragfaehigkeit A", "kleinstes Leiterseil"], kind="stable", na_position="last")
        .reset_index(drop=True)
        if {"kleinstes Leiterseil", "Tragfaehigkeit MW", "Tragfaehigkeit A"}.issubset(connections.columns)
        else pd.DataFrame()
    )
    beseilungsfarben = {}
    beseilungs_legende = []
    if not type_rows.empty:
        from matplotlib import pyplot as plt
        from matplotlib.colors import to_hex
        cmap = plt.get_cmap("turbo", len(type_rows))
        for index, (_, row) in enumerate(type_rows.iterrows()):
            seil = str(row["kleinstes Leiterseil"]).strip()
            if seil.lower().startswith("unter"):
                beseilungsfarben[seil] = "white"
            else:
                beseilungsfarben[seil] = to_hex(cmap(len(type_rows) - 1 - index))
            beseilungs_legende.append({
                "name": seil,
                "farbe": beseilungsfarben[seil],
                "mw": None if pd.isna(row["Tragfaehigkeit MW"]) else float(row["Tragfaehigkeit MW"]),
                "amp": None if pd.isna(row["Tragfaehigkeit A"]) else float(row["Tragfaehigkeit A"]),
            })

    profile_values = {}
    profile_times = []
    if model_load_profiles is not None and not model_load_profiles.empty:
        profiles = model_load_profiles.copy()
        columns = ["Datum"]
        for column in profiles.columns[1:]:
            if isinstance(column, tuple):
                columns.append(str(column[1]).strip())
            else:
                columns.append(str(column).strip())
        profiles.columns = columns
        profiles = profiles.loc[:, ~profiles.columns.duplicated()].iloc[1:].reset_index(drop=True)
        profiles["Datum"] = pd.to_datetime(profiles["Datum"], dayfirst=True, errors="coerce")
        profiles = profiles.loc[profiles["Datum"].notna()].reset_index(drop=True)
        profile_times = [value.strftime("%d.%m.%Y %H:%M") for value in profiles["Datum"]]
        for column in profiles.columns[1:]:
            series = pd.to_numeric(profiles[column].astype(str).str.replace(",", ".", regex=False), errors="coerce")
            profile_values[str(column).strip()] = [None if pd.isna(value) or not np.isfinite(value) else float(value) for value in series]

    for line_name in connections["Leitung"].dropna().astype(str).str.strip():
        line_name = line_name.strip()
        if not line_name:
            continue
        matching = connections.loc[connections["Leitung"].astype(str).str.strip() == line_name]
        row = matching.iloc[0]
        info = None
        tid = row.get("LTH_TID", row.get("TID")) if hasattr(row, "get") else None
        if not pronet.empty:
            try:
                tid_number = int(tid)
                if "LTH_TID" in pronet.columns:
                    candidates = pronet.loc[pd.to_numeric(pronet["LTH_TID"], errors="coerce") == tid_number]
                    if not candidates.empty:
                        info = candidates.iloc[0]
            except (TypeError, ValueError):
                pass
            if info is None:
                name_columns = [column for column in ("LTG_Name", "LTH_Name") if column in pronet.columns]
                candidates = pronet.loc[pronet[name_columns].astype(str).apply(
                    lambda values: any(str(value).strip().casefold() == line_name.casefold() for value in values),
                    axis=1,
                )] if name_columns else pd.DataFrame()
                if not candidates.empty:
                    info = candidates.iloc[0]

        ltg = ""
        lth = ""
        properties = {}
        if info is not None:
            ltg = str(info.get("LTG_Name", "")).strip()
            lth = str(info.get("LTH_Name", "")).strip()
            for column in ("Ice", "R1", "X1", "R0", "X0", "Izul_Last", "Izul_Wind", "Trassierung", "CB", "CE"):
                value = pd.to_numeric(pd.Series([info.get(column, np.nan)]), errors="coerce").iloc[0]
                properties[column] = None if pd.isna(value) else float(value)
        profile_name = next((name for name in (lth, ltg, line_name) if name and name in profile_values), "")
        seiltyp = str(row.get("kleinstes Leiterseil", "")).strip()
        tragfähigkeit_a = pd.to_numeric(pd.Series([row.get("Tragfaehigkeit A", np.nan)]), errors="coerce").iloc[0]
        properties["beseilung"] = seiltyp or ""
        properties["beseilung_farbe"] = beseilungsfarben.get(seiltyp, "white" if seiltyp.lower().startswith("unter") else "#8a949e")
        tragfähigkeit_mw = pd.to_numeric(pd.Series([row.get("Tragfaehigkeit MW", np.nan)]), errors="coerce").iloc[0]
        properties["Tragfaehigkeit A"] = None if pd.isna(tragfähigkeit_a) else float(tragfähigkeit_a)
        properties["Tragfaehigkeit MW"] = None if pd.isna(tragfähigkeit_mw) else float(tragfähigkeit_mw)
        values = profile_values.get(profile_name, [])
        numeric_values = [abs(float(value)) for value in values if value is not None and np.isfinite(value)]
        mean_amps = float(np.mean(numeric_values) * 1e6 / (np.sqrt(3) * 110000)) if numeric_values else None
        izul = properties.get("Izul_Last")
        properties["Auslastung Mittel 2025"] = mean_amps
        properties["Relative Auslastung Mittel"] = (
            mean_amps / izul * 100 if mean_amps is not None and izul not in (None, 0) else None
        )
        lines.append({
            "name": line_name,
            "LTG": ltg,
            "LTH": lth,
            "LTH_TID": "" if pd.isna(tid) else str(tid),
            "properties": properties,
            "profile": profile_name,
        })

    return {
        "lines": lines,
        "times": profile_times,
        "profiles": profile_values,
        "beseilungsLegend": beseilungs_legende,
    }


def _write_lazy_profiles(output_path: Path, profiles: dict) -> dict:
    if not profiles:
        return {}
    profile_dir = output_path.parent / (output_path.stem + "_Lastgaenge")
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_files = {}
    for name, values in profiles.items():
        script = (
            "window.__gpProfileData = window.__gpProfileData || {};\n"
            f"window.__gpProfileData[{json.dumps(name, ensure_ascii=True)}] = "
            f"{json.dumps(values, ensure_ascii=True, separators=(',', ':'), allow_nan=False)};\n"
        )
        filename = hashlib.sha256(script.encode("utf-8")).hexdigest() + ".js"
        try:
            with (profile_dir / filename).open("x", encoding="utf-8") as profile_file:
                profile_file.write(script)
        except FileExistsError:
            pass
        profile_files[name] = quote(profile_dir.name, safe="") + "/" + filename
    return profile_files


def _maplibre_geojson(points: pd.DataFrame, route_traces: dict, hover_text: list[str]) -> dict:
    id_column = "Objekt-ID im Quellsystem (EAM)"
    mast_features = []
    for (_, point), details in zip(points.iterrows(), hover_text, strict=True):
        identifier = point.get(id_column)
        mast_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [float(point["_longitude"]), float(point["_latitude"])],
            },
            "properties": {
                "id": "" if pd.isna(identifier) else str(identifier),
                "details": details,
            },
        })

    route_features = []
    for name, trace in route_traces.items():
        paths = []
        current_path = []
        for latitude, longitude in zip(trace["lat"], trace["lon"], strict=True):
            if latitude is None or longitude is None:
                if len(current_path) >= 2:
                    paths.append(current_path)
                current_path = []
            else:
                current_path.append([float(longitude), float(latitude)])
        if len(current_path) >= 2:
            paths.append(current_path)
        if paths:
            route_features.append({
                "type": "Feature",
                "geometry": {"type": "MultiLineString", "coordinates": paths},
                "properties": {"name": str(name), "stammleitung": str(trace.get("stammleitung", ""))},
            })

    return {
        "masts": {"type": "FeatureCollection", "features": mast_features},
        "routes": {"type": "FeatureCollection", "features": route_features},
    }


def _maplibre_trace_feature(trace, properties: dict) -> dict | None:
    paths = []
    path = []
    for latitude, longitude in zip(trace.lat, trace.lon, strict=True):
        if latitude is None or longitude is None:
            if len(path) >= 2:
                paths.append(path)
            path = []
        else:
            path.append([float(longitude), float(latitude)])
    if len(path) >= 2:
        paths.append(path)
    if not paths:
        return None
    return {
        "type": "Feature",
        "geometry": {"type": "MultiLineString", "coordinates": paths},
        "properties": properties,
    }


def _write_maplibre_preview(output_path: Path, data: dict, center: list[float], zoom: float) -> None:
    assets = Path(__file__).parent / "assets"
    asset_dir = output_path.parent / (output_path.stem + "_assets")
    asset_dir.mkdir(parents=True, exist_ok=True)
    for name in ("maplibre-gl-5.6.1.js", "maplibre-gl-5.6.1.css", "maplibre-gl-5.6.1-LICENSE.txt", "mitnetz-maplibre.js", "mitnetz-maplibre-features.js", "mitnetz-maplibre.css"):
        shutil.copyfile(assets / name, asset_dir / name)
    asset_url = quote(asset_dir.name, safe="")
    payload = json.dumps({"data": data, "center": center, "zoom": zoom}, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    html = f'''<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>MitNetz | Netzkarte</title>
<link rel="stylesheet" href="{asset_url}/maplibre-gl-5.6.1.css">
<link rel="stylesheet" href="{asset_url}/mitnetz-maplibre.css"></head>
<body><main id="map" aria-label="MitNetz Karte"></main>
<aside class="controls"><h1>MitNetz <span>Netzkarte</span></h1>
<label for="basemap">Hintergrundkarte</label><select id="basemap"><option value="geobasis">Geobasis</option><option value="imagery">Luftbild</option><option value="none">Keine</option></select>
<p id="basemap-status" role="status"></p><button id="basemap-retry" type="button" hidden>Erneut laden</button>
<label class="check"><input type="checkbox" id="show-masts" checked> Masten</label>
<label for="mast-damage">Masten einfärben nach</label><select id="mast-damage"><option value="">Keine Mastzustandsfarbe</option><option value="Zustand_Fundament">Fundament</option><option value="Zustand_Konstruktion_unten">Konstruktion unten</option><option value="Zustand_Isolation">Isolation</option><option value="Zustand_Konstruktion_oben">Konstruktion oben</option></select>
<div id="damage-legend" class="legend" hidden></div>
<label class="check"><input type="checkbox" id="show-routes" checked> Trassen</label>
<p id="system-status">Systemzuordnung automatisch, ungeprüft. A/B-Seitenlage schematisch.</p>
<label for="route">Trasse</label><select id="route"><option value="">Alle Trassen</option></select>
<label for="line-color">Leitung einfärben nach</label><select id="line-color"><option value="route">Nach Trasse</option><option value="phases">Phasen (LFP)</option><option value="auslastung">Auslastung / Zeit</option><option value="beseilung">Beseilung</option><option value="Ice">Ice</option><option value="R1">R1</option><option value="X1">X1</option><option value="R0">R0</option><option value="X0">X0</option><option value="Izul_Last">Izul Last</option><option value="Izul_Wind">Izul Wind</option><option value="Auslastung Mittel 2025">Auslastung Mittel 2025</option><option value="Relative Auslastung Mittel">Relative Auslastung Mittel</option><option value="Trassierung">Trassierung [°C]</option><option value="CB">CB</option><option value="CE">CE</option></select>
<div id="phase-controls" hidden><label class="check"><input type="checkbox" id="show-L1" checked> L1</label><label class="check"><input type="checkbox" id="show-L2" checked> L2</label><label class="check"><input type="checkbox" id="show-L3" checked> L3</label><label class="check"><input type="checkbox" id="show-links" checked> Steilverbindungen (LFP-Kandidaten)</label><p id="phase-status" role="status"></p></div>
<div id="line-legend" class="legend" hidden></div><div id="time-controls" hidden><div class="time-row"><button id="play" type="button" title="Wiedergabe starten" aria-label="Wiedergabe starten">▶</button><input id="time" type="range" min="0" max="0" value="0"></div><div id="time-label"></div></div>
<label class="check"><input type="checkbox" id="show-380"> 380-kV-Netz (OSM)</label><p id="status-380" role="status"></p>
<p id="status" role="status"></p></aside>
<script id="map-data" type="application/json">{payload}</script>
<script src="{asset_url}/maplibre-gl-5.6.1.js"></script>
<script src="{asset_url}/mitnetz-maplibre-features.js"></script>
<script src="{asset_url}/mitnetz-maplibre.js"></script></body></html>'''
    output_path.write_text(html, encoding="utf-8")


def create_mast_map(
    masts: pd.DataFrame,
    output_path: Path,
    maintenance: pd.DataFrame | None = None,
    knots380: pd.DataFrame | None = None,
    lines380: pd.DataFrame | None = None,
    open_browser: bool = True,
    systems: pd.DataFrame | None = None,
    phase_catalog_path: Path | None = None,
    model_connections: pd.DataFrame | None = None,
    model_knots: pd.DataFrame | None = None,
    model_load_profiles: pd.DataFrame | None = None,
    pronet_lines: pd.DataFrame | None = None,
    maplibre_only: bool = False,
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
        _add_source_mast_edges(route_traces, points, maintenance, topology.get("source_mast_edges", []))
    geographic_route_traces = route_traces
    phase_catalog_path = phase_catalog_path or Path(__file__).parent / "output" / "LFPlan_Katalog.json"
    phase_catalog = _load_phase_catalog(phase_catalog_path)
    maintenance_columns = ["Stammleitung", "Trasse", "Mastnummer", "Bauleitnummer (**)"]
    maintenance_records = (maintenance.reindex(columns=maintenance_columns).fillna("").astype(str).to_dict(orient="records")
                           if maintenance is not None else [])
    maintenance_routes = {(record["Stammleitung"].strip(), record["Trasse"].strip()) for record in maintenance_records}
    conductor_catalog = {"plans": [dict(plan) for plan in phase_catalog.get("plans", [])
                                   if any((route.get("stammleitung", ""), route.get("trasse", "")) in maintenance_routes
                                          for route in plan.get("routes", []))]}
    conductor_errors = _read_missing_conductor_texts(conductor_catalog, Path(__file__).parent / "output" / "LFPlan_DXF")
    for error in conductor_errors:
        warnings.warn(f"Beseilung aus LFPlan nicht gelesen: {error}", stacklevel=2)
    conductor_rows = _conductor_review_rows(conductor_catalog, maintenance_records)
    _add_plan_route_edges(geographic_route_traces, phase_catalog)
    plan_conductor_conflicts = {}
    plan_conductor_edges = _plan_conductor_edges(geographic_route_traces, conductor_rows, plan_conductor_conflicts)
    gap_report = _route_gap_candidates(geographic_route_traces)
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
    ambiguous_systems = set()
    system_matches = _match_systems_to_segments(display_route_traces, systems, ambiguous_keys=ambiguous_systems)
    model_payload = _prepare_model_line_payload(model_connections, model_load_profiles, pronet_lines)

    def _model_name_key(value: object) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())

    route_model_map = {}
    model_segments = []
    if model_connections is not None and model_knots is not None:
        model_connections.columns = model_connections.columns.str.strip()
        model_knots = model_knots.copy()
        model_knots.columns = model_knots.columns.str.strip()
        if {"UW / Knoten", "X", "Y"}.issubset(model_knots.columns):
            knot_xy = model_knots.set_index("UW / Knoten")[["X", "Y"]].apply(pd.to_numeric, errors="coerce")
            for _, connection in model_connections.iterrows():
                line_name = str(connection.get("Leitung", "")).strip()
                start = str(connection.get("Start", "")).strip()
                end = str(connection.get("Ziel", "")).strip()
                if not line_name or start not in knot_xy.index or end not in knot_xy.index:
                    continue
                start_xy = knot_xy.loc[start]
                end_xy = knot_xy.loc[end]
                if start_xy.isna().any() or end_xy.isna().any():
                    continue
                model_segments.append((line_name, np.array([float(start_xy["X"]), float(start_xy["Y"])]), np.array([float(end_xy["X"]), float(end_xy["Y"])])))

    def _point_segment_distance(point: np.ndarray, start: np.ndarray, end: np.ndarray) -> float:
        segment = end - start
        length_sq = float(np.dot(segment, segment))
        if length_sq == 0:
            return float(np.linalg.norm(point - start))
        fraction = float(np.dot(point - start, segment) / length_sq)
        fraction = max(0.0, min(1.0, fraction))
        return float(np.linalg.norm(point - (start + fraction * segment)))

    for route_name, trace_data in display_route_traces.items():
        route_hints = [route_name, trace_data.get("stammleitung", "")]
        route_hints = [_model_name_key(value) for value in route_hints if value]
        for model_line in model_payload["lines"]:
            line_hints = [
                model_line["name"],
                model_line["LTG"],
                model_line["LTH"],
            ]
            line_hints = [_model_name_key(value) for value in line_hints if value]
            if set(route_hints) & set(line_hints):
                route_model_map[route_name] = model_line["name"]
                break
        if route_name in route_model_map:
            continue

        route_distances = []
        latitudes = trace_data["lat"]
        longitudes = trace_data["lon"]
        for index in range(len(latitudes) - 1):
            lat_a, lat_b = latitudes[index], latitudes[index + 1]
            lon_a, lon_b = longitudes[index], longitudes[index + 1]
            if any(value is None for value in (lat_a, lat_b, lon_a, lon_b)):
                continue
            east, north = _PROJECTED_TRANSFORMER.transform([lon_a, lon_b], [lat_a, lat_b])
            route_midpoint = np.array([(east[0] + east[1]) / 2, (north[0] + north[1]) / 2])
            for line_name, start_xy, end_xy in model_segments:
                distance = _point_segment_distance(route_midpoint, start_xy, end_xy)
                route_distances.append((distance, line_name))
        if route_distances:
            distance, line_name = min(route_distances, key=lambda item: item[0])
            if distance <= 5000.0:
                route_model_map[route_name] = line_name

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
    route_segment_model_map = {}
    route_palette = ["#202428"]

    def _ascii_name(value: object) -> str:
        text = str(value or "").casefold()
        return re.sub(r"[^a-z0-9]+", "", text.replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "s"))

    def _lines_from_system_name(system_name: str) -> list[dict]:
        key = _ascii_name(system_name)
        if not key:
            return []
        candidates = []
        for model_line in model_payload["lines"]:
            ltg_key = _ascii_name(model_line.get("LTG", ""))
            if ltg_key and key == ltg_key:
                candidates.append(model_line)
        return candidates

    def _line_for_route_segment(route_name: str, segment_index: int) -> dict | None:
        system_names = {
            system_matches.get((route_name, segment_index, side))
            for side in ("A", "B")
            if (route_name, segment_index, side) in system_matches
        }
        system_names.discard(None)

        if not system_names:
            nearby_systems = []
            for (matched_route, matched_index, side), system_name in system_matches.items():
                if matched_route == route_name:
                    nearby_systems.append((abs(matched_index - segment_index), system_name))
            nearby_systems.sort(key=lambda item: item[0])
            if nearby_systems:
                nearest_distance = nearby_systems[0][0]
                system_names = {
                    system_name
                    for distance, system_name in nearby_systems
                    if distance == nearest_distance
                }
        lines = []
        for system_name in system_names:
            lines.extend(_lines_from_system_name(str(system_name)))
        unique = {line["name"]: line for line in lines}
        if len(unique) == 1:
            return next(iter(unique.values()))
        if not unique:
            return None

        trace = display_route_traces.get(route_name, {})
        mast_numbers = trace.get("mast_numbers", [])
        endpoint_keys = set()
        for index in (segment_index, segment_index + 1):
            if index < len(mast_numbers):
                mast_key = re.sub(r"[^0-9]", "", str(mast_numbers[index] or ""))
                if mast_key:
                    endpoint_keys.add(mast_key)
        ltg_names = {_ascii_name(line.get("LTG", "")) for line in unique.values()}
        if len(ltg_names) == 1:
            return sorted(unique.values(), key=lambda line: line["name"])[0]

        disambiguated = []
        for line in unique.values():
            lth = str(line.get("LTH", ""))
            if any(re.search(rf"(?:^|[^0-9])M?{re.escape(mast_key)}(?:[^0-9]|$)", lth) for mast_key in endpoint_keys):
                disambiguated.append(line)
        unique_disambiguated = {line["name"]: line for line in disambiguated}
        if len(unique_disambiguated) == 1:
            return next(iter(unique_disambiguated.values()))
        return None

    for route_index, route_name in enumerate(sorted(display_route_traces, key=lambda value: value.casefold())):
        trace_data = display_route_traces[route_name]
        latitudes = trace_data.get("lat", [])
        longitudes = trace_data.get("lon", [])
        segment_groups = []

        group = None
        for segment_index, (lat_a, lat_b) in enumerate(zip(latitudes, latitudes[1:])):
            lon_a = longitudes[segment_index] if segment_index < len(longitudes) else None
            lon_b = longitudes[segment_index + 1] if segment_index + 1 < len(longitudes) else None
            if lat_a is None or lat_b is None or lon_a is None or lon_b is None:
                if group:
                    segment_groups.append(group)
                    group = None
                continue

            mapped_model = _line_for_route_segment(route_name, segment_index)
            mapped_model_name = mapped_model["name"] if mapped_model else ""
            if group and group["model"] == mapped_model_name:
                group["lat"].append(lat_b)
                group["lon"].append(lon_b)
            else:
                if group:
                    segment_groups.append(group)
                hover_parts = [f"<b>{escape(route_name)}</b>"]
                if mapped_model:
                    hover_parts.append(f"Modellleitung: {escape(mapped_model_name)}")
                    if mapped_model.get("LTG"):
                        hover_parts.append(f"LTG: {escape(mapped_model['LTG'])}")
                    if mapped_model.get("LTH"):
                        hover_parts.append(f"LTH: {escape(mapped_model['LTH'])}")
                else:
                    hover_parts.append("Keine eindeutige Modellzuordnung")
                group = {
                    "model": mapped_model_name,
                    "lat": [lat_a, lat_b],
                    "lon": [lon_a, lon_b],
                    "hover": "<br>".join(hover_parts),
                }
        if group:
            segment_groups.append(group)

        route_trace_indices[route_name] = []
        for segment_group in segment_groups:
            trace_index = len(figure.data)
            route_trace_indices[route_name].append(trace_index)
            route_segment_model_map[trace_index] = segment_group["model"]
            if segment_group["model"]:
                route_model_map[route_name] = segment_group["model"]
            figure.add_trace(
                go.Scattermap(
                    lat=segment_group["lat"],
                    lon=segment_group["lon"],
                    mode="lines",
                    line={"width": 3.5, "color": route_palette[route_index % len(route_palette)]},
                    hovertext=[segment_group["hover"]] * len(segment_group["lat"]),
                    hovertemplate="%{hovertext}<extra></extra>",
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
    open380_trace_indices = [len(figure.data)]
    figure.add_trace(go.Scattermap(
        lat=[], lon=[], mode="lines",
        line={"width": 2.4, "color": "#6F42C1"},
        hoverinfo="skip", name="380-kV-Leitungen (OSM)",
        visible=False, showlegend=False,
    ))
    open380_trace_indices.append(len(figure.data))
    figure.add_trace(go.Scattermap(
        lat=[], lon=[], mode="markers", text=[],
        marker={"size": 7, "color": "#6F42C1", "opacity": 1},
        hovertemplate="%{text}<extra></extra>", name="380-kV-Umspannwerke (OSM)",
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
    conductor_report_path = output_path.with_name(output_path.stem + "_LFPlan_Beseilung.csv")
    conductor_methods = {"kandidat_ungeprueft": "Mastgrenzen und BL", "kandidat_ohne_BL_ungeprueft": "Mastgrenzen ohne Plan-BL",
                         "kandidat_plan_mastbereich_ungeprueft": "Plan-Mastbereich; Grenzmasten fehlen"}
    conductor_report_rows = [
        {"Trasse": route, "Mast_von": first, "Mast_bis": second, "Leiterseil": items[0]["value"],
         "LFPlan": "; ".join(sorted({item["source"] for item in items if item["source"]})),
         "BL": ", ".join(sorted({item["bl"] for item in items if item["bl"]})),
         "Zuordnung": "; ".join(sorted({conductor_methods.get(item["status"], item["status"]) for item in items})),
         "Status": "Automatisch aus LFPlan; Systemseite offen; ungeprüft"}
        for (route, first, second), items in plan_conductor_edges.items()
    ]
    conductor_report_rows.extend(
        {"Trasse": route, "Mast_von": first, "Mast_bis": second,
         "Leiterseil": " | ".join(sorted({item["value"] for item in items})),
         "LFPlan": "; ".join(sorted({item["source"] for item in items if item["source"]})),
         "BL": ", ".join(sorted({item["bl"] for item in items if item["bl"]})),
         "Zuordnung": "; ".join(sorted({conductor_methods.get(item["status"], item["status"]) for item in items})),
         "Status": "Widersprüchliche LFPlan-Beseilung; keine Zuordnung"}
        for (route, first, second), items in plan_conductor_conflicts.items()
    )
    conductor_report = pd.DataFrame(conductor_report_rows, columns=["Trasse", "Mast_von", "Mast_bis", "Leiterseil", "LFPlan", "BL", "Zuordnung", "Status"])
    conductor_report.to_csv(conductor_report_path, sep=";", index=False, encoding="utf-8-sig")
    gap_report_path = output_path.with_name(output_path.stem + "_Verlauf_Pruefung.csv")
    gap_report.to_csv(gap_report_path, sep=";", index=False, encoding="utf-8-sig")
    preview_path = output_path.with_name(output_path.stem + "_MapLibre.html")
    preview_link = ""
    model_payload["profileFiles"] = _write_lazy_profiles(output_path, model_payload.pop("profiles"))
    mast_trace_index = len(figure.data) - 1

    mast_damage_arrays = {}
    for column in (
        "Zustand_Fundament",
        "Zustand_Konstruktion_unten",
        "Zustand_Isolation",
        "Zustand_Konstruktion_oben",
    ):
        mast_damage_arrays[column] = []
        for _, point_row in points.iterrows():
            mast_id = str(point_row.get(id_column, "")).strip()
            maintenance_row = maintenance_by_id.get(mast_id, {})
            value = maintenance_row.get(column) if maintenance_row else None
            mast_damage_arrays[column].append("" if value is None or pd.isna(value) else str(value).strip())
    try:
        map_data = _maplibre_geojson(points, geographic_route_traces, hover_text)
        map_data["routes"], map_data["systems"] = _maplibre_system_layers(
            geographic_route_traces, system_matches, ambiguous_systems, model_payload["lines"]
        )
        conductor_types = sorted({items[0]["value"] for items in plan_conductor_edges.values()}, key=str.casefold)
        conductor_colors = {}
        if conductor_types:
            from matplotlib import pyplot as plt
            from matplotlib.colors import to_hex
            cmap = plt.get_cmap("turbo", len(conductor_types))
            existing_colors = {item["name"].casefold(): item["farbe"] for item in model_payload.get("beseilungsLegend", [])}
            conductor_colors = {value: existing_colors.get(value.casefold(), to_hex(cmap(index)))
                                for index, value in enumerate(conductor_types)}
        for feature in map_data["routes"]["features"]:
            properties = feature["properties"]
            edge_key = (properties["name"], *sorted((properties["mast_start"].strip().casefold(), properties["mast_end"].strip().casefold())))
            evidence = plan_conductor_edges.get(edge_key, [])
            if evidence:
                properties["plan_conductor"] = evidence[0]["value"]
                properties["plan_color"] = conductor_colors[evidence[0]["value"]]
                properties["plan_sources"] = "; ".join(sorted({item["source"] for item in evidence if item["source"]}))
                properties["plan_bls"] = ", ".join(sorted({item["bl"] for item in evidence if item["bl"]}))
                properties["plan_status"] = ", ".join(sorted({item["status"] for item in evidence}))
        map_data["plan_conductors"] = [{"name": value, "color": conductor_colors[value]} for value in conductor_types]
        map_data["consensus"] = _system_consensus(map_data["systems"]["features"], model_payload["lines"])
        for feature in map_data["systems"]["features"]:
            properties = feature["properties"]
            common = map_data["consensus"].get(properties["system"], {}).get("properties", {}) if not properties["model"] else {}
            properties["gemeinsame_werte"] = ", ".join(sorted(common))
        system_report_path = output_path.with_name(output_path.stem + "_Systemzuordnung.csv")
        system_report = pd.DataFrame([feature["properties"] for feature in map_data["systems"]["features"]],
                                     columns=["name", "mast_start", "mast_end", "side", "system", "model", "lth_tid", "status", "topology", "gemeinsame_werte"])
        system_report.rename(columns={"name": "Trasse", "mast_start": "Mast_von", "mast_end": "Mast_bis",
                                      "side": "Systemlage", "system": "Systemname", "model": "Modellleitung",
                                      "lth_tid": "LTH_TID", "status": "Status", "topology": "Verlauf_Herkunft", "gemeinsame_werte": "Einheitliche_Kennwerte"}).to_csv(
                                          system_report_path, sep=";", index=False, encoding="utf-8-sig")
        map_data["phases"] = {"type": "FeatureCollection", "features": [
            feature
            for item in system_trace_indices
            if (feature := _maplibre_trace_feature(figure.data[item["index"]], {
                "route": item["route"], "side": item["side"], "phase": item["phase"],
            })) is not None
        ]}
        map_data["phaseLinks"] = {"type": "FeatureCollection", "features": [
            {
                "type": "Feature", "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
                "properties": {"route": item["route"], "details": text},
            }
            for item in vertical_link_trace_indices
            for lat, lon, text in zip(
                figure.data[item["index"]].lat,
                figure.data[item["index"]].lon,
                figure.data[item["index"]].hovertext,
                strict=True,
            )
        ]}
        for index, feature in enumerate(map_data["masts"]["features"]):
            feature["properties"]["number"] = mast_numbers[index]
            for column, values in mast_damage_arrays.items():
                feature["properties"][column] = values[index].strip().lower().replace(" ", "")
        map_data["model"] = model_payload
        _write_maplibre_preview(preview_path, map_data, [center_lon, center_lat], zoom)
        preview_link = f'<div class="control-group"><a href="{escape(quote(preview_path.name), quote=True)}" target="_blank" rel="noopener" style="color:#a6e2d1">MapLibre-Vorschau öffnen</a></div>'
    except (OSError, ValueError) as error:
        warnings.warn(f"MapLibre-Vorschau konnte nicht erzeugt werden: {error}", stacklevel=2)
        preview_path = None
    if maplibre_only:
        if preview_path is None:
            raise RuntimeError("Die MapLibre-Karte konnte nicht erzeugt werden.")
        report_path = output_path.with_name(output_path.stem + "_LFPlan_Zuordnung.csv")
        assignment_report.to_csv(report_path, sep=";", index=False, encoding="utf-8-sig")
        if open_browser:
            webbrowser.open(preview_path.resolve().as_uri())
        return {
            "displayed": len(points),
            "skipped_without_coordinates": skipped,
            "line_segments": line_count,
            "system_segments": len(system_matches),
            "output_path": preview_path,
            "preview_path": preview_path,
            "phase_assignment_report": report_path,
            "system_assignment_report": system_report_path,
            "conductor_assignment_report": conductor_report_path,
            "route_gap_report": gap_report_path,
            "phase_assignment_counts": assignment_counts,
            "mapped_route_traces": sum(1 for value in route_segment_model_map.values() if value),
            "unmapped_route_traces": sum(1 for value in route_segment_model_map.values() if not value),
        }
    label_script = f"""
    const graph = document.getElementById('{{plot_id}}');
    const mastNumbers = {json.dumps(mast_numbers, ensure_ascii=True)};
    const routeNames = {json.dumps(route_options, ensure_ascii=True)};
    const routeTraceIndices = {json.dumps(route_trace_indices, ensure_ascii=True)};
    const routeSegmentModelMap = {json.dumps(route_segment_model_map, ensure_ascii=True)};
    const systemTraces = {json.dumps(system_trace_indices, ensure_ascii=True)};
    const verticalLinkTraces = {json.dumps(vertical_link_trace_indices, ensure_ascii=True)};
    const mastTraceIndex = {mast_trace_index};
    const mastDamageArrays = {json.dumps(mast_damage_arrays, ensure_ascii=True)};
    const open380TraceIndices = {json.dumps(open380_trace_indices)};
    const routeStylePalette = {json.dumps(route_palette, ensure_ascii=True)};
    const basemapLayer = {json.dumps(basemap_layer, ensure_ascii=True)};
    const imageryLayer = {{
        below: 'traces', sourcetype: 'raster',
        sourceattribution: 'Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community',
        source: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}']
    }};
    const modelLinePayload = {json.dumps(model_payload, ensure_ascii=True)};
    const routeModelMap = {json.dumps(route_model_map, ensure_ascii=True)};

    const panelStyle = document.createElement('style');
    panelStyle.textContent = `
      #mitnetz-controls {{ position:absolute; z-index:20; top:64px; right:18px; width:248px;
                max-height:calc(100vh - 84px); overflow-y:auto; box-sizing:border-box;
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
      #model-load-hover {{ position:absolute; z-index:30; display:none; width:280px; height:170px;
        background:rgba(16,20,25,.98); color:#edf4f2; border:1px solid #3b494f; border-radius:6px;
                box-shadow:0 10px 28px rgba(0,0,0,.32); padding:10px; box-sizing:border-box; }}
            #model-load-close {{ float:right; color:#edf4f2; background:transparent; border:0; cursor:pointer; font-size:18px; }}
      #model-load-hover svg {{ width:260px; height:120px; display:block; }}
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
                {preview_link}
        <div class="control-group">
    <label for="basemap-select">Hintergrundkarte</label>
    <select id="basemap-select"><option value="geobasis">Geobasis</option><option value="imagery">Luftbild / Orthofoto</option><option value="none">Keine</option></select>
        <div id="basemap-status" role="status"></div>
        <button id="basemap-retry" type="button" hidden>Erneut laden</button>
        </div>
        <div class="control-group">
                <div class="control-row"><input id="show-masts" type="checkbox" checked><label for="show-masts">Masten</label></div>
        <label for="mast-damage-select" style="display:block;margin-top:10px">Masten einfärben nach</label>
        <select id="mast-damage-select">
          <option value="">Keine Mastzustandsfarbe</option>
          <option value="Zustand_Fundament">Fundament</option>
          <option value="Zustand_Konstruktion_unten">Konstruktion unten</option>
          <option value="Zustand_Isolation">Isolation</option>
          <option value="Zustand_Konstruktion_oben">Konstruktion oben</option>
        </select>
                <div id="mast-damage-legend" style="display:none;margin-top:6px;font-size:11px;color:#fff">
                    <div style="display:flex;align-items:center;gap:7px;margin:3px 0"><span style="width:22px;height:4px;background:#2ca25f"></span>Sk.0</div>
                    <div style="display:flex;align-items:center;gap:7px;margin:3px 0"><span style="width:22px;height:4px;background:#f1d400"></span>Sk.1</div>
                    <div style="display:flex;align-items:center;gap:7px;margin:3px 0"><span style="width:22px;height:4px;background:#ff8c00"></span>Sk.2</div>
                    <div style="display:flex;align-items:center;gap:7px;margin:3px 0"><span style="width:22px;height:4px;background:#d7191c"></span>Sk.3</div>
        </div>
        </div>
        <div class="control-group">
                <div class="control-row"><input id="show-110" type="checkbox" checked><label for="show-110">Trasse</label></div>
                <label for="route-select">Trasse auswählen</label>
                <select id="route-select"><option value="">Alle Trassen</option></select>
        <label for="line-color-select" style="display:block;margin-top:10px">Leitung einfärben nach</label>
        <select id="line-color-select">
          <option value="route">Nach Trasse</option>
                    <option value="phases">Phasen (LFP)</option>
          <option value="auslastung">Auslastung / Zeit</option>
          <option value="beseilung">Beseilung</option>
          <option value="Ice">Ice</option>
          <option value="R1">R1</option>
          <option value="X1">X1</option>
          <option value="R0">R0</option>
          <option value="X0">X0</option>
          <option value="Izul_Last">Izul Last</option>
          <option value="Izul_Wind">Izul Wind</option>
          <option value="Auslastung Mittel 2025">Auslastung Mittel 2025</option>
          <option value="Relative Auslastung Mittel">Relative Auslastung Mittel</option>
          <option value="Trassierung">Trassierung [°C]</option>
          <option value="CB">CB</option>
          <option value="CE">CE</option>
        </select>
                <div id="phase-controls" style="display:none">
                    <div class="control-row"><input id="show-l1" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L1']}"></span><label for="show-l1">Phasen L1 (LFP)</label></div>
                    <div class="control-row"><input id="show-l2" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L2']}"></span><label for="show-l2">Phasen L2 (LFP)</label></div>
                    <div class="control-row"><input id="show-l3" type="checkbox" checked><span class="phase-swatch" style="background:{_PHASE_COLORS['L3']}"></span><label for="show-l3">Phasen L3 (LFP)</label></div>
                    <div id="phase-status" role="status" style="font-size:11px;color:#bfcac7"></div>
                    <div class="control-row"><input id="show-phase-links" type="checkbox" checked><label for="show-phase-links">Steilverbindungen (LFP-Kandidaten)</label></div>
                </div>
                <div id="line-legend" style="margin-top:10px;display:none">
                    <div id="line-legend-title" style="font-size:11px;color:#bfcac7;margin-bottom:5px"></div>
                    <div id="line-legend-items"></div>
                </div>
                <div id="model-time-controls" style="display:none">
                <div style="display:flex;align-items:center;gap:7px;margin-top:8px">
          <button id="model-play" type="button" style="width:34px;height:30px">▶</button>
          <input id="model-time" type="range" min="0" max="0" value="0" style="flex:1">
        </div>
        <div id="model-time-label" style="font-size:11px;color:#bfcac7;margin-top:5px"></div>
        </div>
        <div class="control-row"><input id="show-380" type="checkbox"><label for="show-380">380-kV-Netz (OSM)</label></div>
        <div id="status-380" role="status" style="font-size:11px;color:#bfcac7"></div>
        <div style="font-size:10px;color:#bfcac7">380 kV: © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener" style="color:#bfcac7">OpenStreetMap-Mitwirkende</a></div>
      </div>`;
    graph.parentElement.appendChild(panel);

    const loadHover = document.createElement('div');
    loadHover.id = 'model-load-hover';
    document.body.appendChild(loadHover);
    const profileCache = new Map();
    const profileRequests = new Map();
    let profileSelection = 0;
    function loadProfile(name) {{
        if (profileCache.has(name)) return Promise.resolve(profileCache.get(name));
        if (profileRequests.has(name)) return profileRequests.get(name);
        const path = modelLinePayload.profileFiles?.[name];
        if (!path) return Promise.reject(new Error('Kein Lastgang vorhanden'));
        const request = new Promise((resolve, reject) => {{
            const script = document.createElement('script');
            script.src = path;
            script.onload = () => {{
                const values = window.__gpProfileData?.[name];
                script.remove();
                if (!Array.isArray(values)) {{ reject(new Error('Lastgang ungültig')); return; }}
                profileCache.set(name, values);
                delete window.__gpProfileData[name];
                resolve(values);
            }};
            script.onerror = () => {{ script.remove(); reject(new Error('Lastgangdatei nicht erreichbar')); }};
            document.head.appendChild(script);
        }});
        profileRequests.set(name, request);
        request.finally(() => profileRequests.delete(name)).catch(() => {{}});
        return request;
    }}
        const basemapStatus = panel.querySelector('#basemap-status');
        const basemapRetry = panel.querySelector('#basemap-retry');
        function checkBasemap() {{
            basemapStatus.textContent = 'Hintergrundkarte wird geprüft …';
            basemapRetry.hidden = true;
            const image = new Image();
            const selection = panel.querySelector('#basemap-select').value;
            if (selection === 'none') {{ basemapStatus.textContent = ''; return; }}
            image.onload = () => {{ basemapStatus.textContent = selection === 'imagery' ? 'Hintergrundkarte: Esri World Imagery' : 'Hintergrundkarte: basemap.de'; }};
            image.onerror = () => {{
                basemapStatus.textContent = 'Hintergrundkarte nicht erreichbar. Internet- oder Proxyverbindung prüfen.';
                basemapRetry.hidden = false;
            }};
            image.src = selection === 'imagery'
                ? 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/7/42/68'
                : 'https://sgx.geodatenzentrum.de/wms_basemapde?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=de_basemapde_web_raster_farbe&STYLES=default&CRS=EPSG:3857&BBOX=1252344,6574807,1408887,6731350&WIDTH=256&HEIGHT=256&FORMAT=image/png';
        }}
        basemapRetry.addEventListener('click', () => location.reload());
        checkBasemap();

    const routeSelect = panel.querySelector('#route-select');
    routeNames.forEach(name => {{
      const option = document.createElement('option');
      option.value = name; option.textContent = name; routeSelect.appendChild(option);
    }});

    const modelTime = panel.querySelector('#model-time');
    const modelTimeLabel = panel.querySelector('#model-time-label');
    const modelPlay = panel.querySelector('#model-play');
    modelTime.max = Math.max(0, modelLinePayload.times.length - 1);
    if (modelLinePayload.times.length) modelTimeLabel.textContent = modelLinePayload.times[0];
    let modelPlayTimer = null;

    const routeIndices = Object.values(routeTraceIndices).flat();
    let show110 = true;
    let showL1 = true;
    let showL2 = true;
    let showL3 = true;
    let showPhaseLinks = true;
    let show380 = false;
    let request380 = null;
    let cached380 = null;

    panel.querySelector('#basemap-select').addEventListener('change', event => {{
        const layer = event.target.value === 'geobasis' ? basemapLayer : event.target.value === 'imagery' ? imageryLayer : null;
        Plotly.relayout(graph, {{'map.layers': layer ? [layer] : []}});
        checkBasemap();
    }});

    function applyRouteSelection() {{
      const selected = routeSelect.value;
      const zoom = Number(graph._fullLayout?.map?.zoom ?? 0);
            const phaseMode = panel.querySelector('#line-color-select').value === 'phases';
      const visibility = routeIndices.map(index => {{
        const routeName = Object.keys(routeTraceIndices).find(name => routeTraceIndices[name].includes(index));
                return show110 && (!phaseMode || zoom < 13) && (!selected || selected === routeName);
      }});
      if (routeIndices.length) Plotly.restyle(graph, {{visible: visibility}}, routeIndices);
      if (selected) fitSelectedRoute(selected);
      updateSystems();
    }}

    function fitSelectedRoute(routeName) {{
        const traceIndices = routeTraceIndices[routeName] || [];
        const trace = traceIndices.length ? graph.data[traceIndices[0]] : null;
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
            show110 = event.target.checked;
            applyModelLineStyling(Number(modelTime.value));
            applyRouteSelection();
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
            const phaseMode = panel.querySelector('#line-color-select').value === 'phases';
            panel.querySelector('#phase-controls').style.display = show110 && phaseMode ? 'block' : 'none';
            const modelMatchesRoute = () => true;
            const routeVisibility = routeIndices.map(index => {{
                const routeName = Object.keys(routeTraceIndices).find(name => routeTraceIndices[name].includes(index));
                return show110 && (!phaseMode || zoom < 13)
                    && (!selected || selected === routeName);
            }});
            if (routeIndices.length) Plotly.restyle(graph, {{visible: routeVisibility}}, routeIndices);
            const available = systemTraces.some(trace =>
                (!selected || selected === trace.route) && modelMatchesRoute(trace.route));
            panel.querySelector('#phase-status').textContent = !available
                ? (selected ? 'Für diese Trasse sind keine Phasen zugeordnet.' : 'Keine Phasen zugeordnet.')
                : zoom < 13 ? 'Phasen ab Zoomstufe 13 sichtbar.' : '';
            const indices = [], visibility = [];
            systemTraces.forEach(trace => {{
                const phaseActive = (trace.phase === 'L1' && showL1) || (trace.phase === 'L2' && showL2) || (trace.phase === 'L3' && showL3);
                const visible = show110 && phaseMode && phaseActive && zoom >= 13
                    && (!selected || selected === trace.route)
                    && modelMatchesRoute(trace.route);
                indices.push(trace.index);
                visibility.push(visible);
            }});
            if (indices.length) {{
                Plotly.restyle(graph, {{visible: visibility}}, indices);
            }}
            const verticalLinkIndices = verticalLinkTraces.map(trace => trace.index);
            const verticalLinkVisibility = verticalLinkTraces.map(trace =>
                show110 && phaseMode && showPhaseLinks && zoom >= 13
                && (!selected || selected === trace.route)
                && modelMatchesRoute(trace.route));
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

    const auslastungsfarben = [
      '#006400','#008000','#32CD32','#9ACD32','#FFFF00',
      '#FFD700','#FFA500','#FF8C00','#FF4500','#FF2400','#FF0000'
    ];

    function auslastungFarbe(prozent) {{
      if (prozent === null || prozent === undefined || !Number.isFinite(Number(prozent))) return '#808890';
      const p = Math.max(0, Math.min(100, Number(prozent)));
      return auslastungsfarben[Math.min(auslastungsfarben.length - 1, Math.floor(p / 10))];
    }}

    function quantileSteps(property) {{
      const values = modelLinePayload.lines
        .map(line => line.properties?.[property])
        .filter(value => value !== null && value !== undefined && Number.isFinite(Number(value)))
        .map(Number)
        .sort((a,b) => a-b);
      const steps = [];
      for (let i=1;i<10;i++) steps.push(values[Math.min(values.length-1, Math.floor(i*(values.length-1)/10))]);
      return steps;
    }}

    function propertyColor(value, property) {{
            if (value === null || value === undefined || !Number.isFinite(Number(value))) return '#808890';
      if (property === 'auslastung') return auslastungFarbe(Number(value));
      if (property === 'beseilung') return '#808890';
            if (property === 'Trassierung') {{
                const temperature = Number(value);
                if (temperature <= 40) return '#f1d400';
                if (temperature <= 60) return '#ff8c00';
                return '#d7191c';
            }}
      if (property === 'Auslastung Mittel 2025' || property === 'Relative Auslastung Mittel') {{
        let step = 0;
        (quantileSteps(property)).forEach(boundary => {{ if (Number(value) > boundary) step++; }});
        return auslastungsfarben[Math.min(auslastungsfarben.length-1, step)];
      }}
      const steps = quantileSteps(property);
      let step = 0;
      steps.forEach(boundary => {{ if (Number(value) > boundary) step++; }});
      const stufen = ['#4575b4','#74add1','#abd9e9','#e0f3f8','#ffffbf','#fee090','#fdae61','#f46d43','#d73027','#7b3294'];
      return stufen[Math.min(stufen.length-1, step)];
    }}

    function applyModelLineStyling(timeIndex) {{
      const property = panel.querySelector('#line-color-select').value;
            panel.querySelector('#model-time-controls').style.display = show110 && property === 'auslastung' ? 'block' : 'none';
      const colors = routeIndices.map(index => {{
        const modelName = routeSegmentModelMap[index] || '';
        const line = modelLinePayload.lines.find(item => item.name === modelName);
        if (property === 'route' || property === 'phases') return '#202428';
        if (!line) return '#808890';
        if (property === 'beseilung') {{
          if (!line.properties?.beseilung) return '#8a949e';
          return line.properties.beseilung_farbe || '#8a949e';
        }}
        if (property === 'auslastung') {{
          if (!line.profile) return '#808080';
          const current = profileCache.get(line.profile)?.[timeIndex];
          const izul = line.properties?.Izul_Last;
          if (current === null || current === undefined || !izul) return '#808080';
          const amps = Math.abs(Number(current)) * 1e6 / (Math.sqrt(3) * 110000);
          return propertyColor(amps / izul * 100, 'auslastung');
        }}
        return propertyColor(line.properties?.[property], property);
      }});
      if (routeIndices.length) Plotly.restyle(graph, {{'line.color': colors, 'line.width': 3.5}}, routeIndices);
      updateLegend(property, timeIndex);
    }}

    function updateLegend(property, timeIndex) {{
      const legend = panel.querySelector('#line-legend');
      const title = panel.querySelector('#line-legend-title');
      const items = panel.querySelector('#line-legend-items');
    legend.style.display = show110 && property !== 'route' && property !== 'phases' ? 'block' : 'none';
    if (legend.style.display === 'none') return;
      const propertyNames = {{
        'auslastung': 'Auslastung / Zeit', 'beseilung': 'Beseilung / Tragfähigkeit',
        'Ice': 'Ice', 'R1': 'R1', 'X1': 'X1', 'R0': 'R0', 'X0': 'X0',
        'Izul_Last': 'Izul Last', 'Izul_Wind': 'Izul Wind',
        'Auslastung Mittel 2025': 'Mittlere Auslastung',
        'Relative Auslastung Mittel': 'Relative mittlere Auslastung',
        'Trassierung': 'Trassierungstemperatur', 'CB': 'CB', 'CE': 'CE'
      }};
      title.textContent = propertyNames[property] || property;
      items.innerHTML = '';
      let entries = [];
      if (property === 'auslastung') entries = auslastungsfarben.map((color, index) => [`${{index * 10}} %`, color]);
            else if (property === 'beseilung') {{
        const table = document.createElement('table');
                table.style.cssText = 'width:100%;border-collapse:collapse;font-size:11px;color:#fff';
                table.innerHTML = '<thead><tr style="color:#fff"><th></th><th style="text-align:left;color:#fff">Beseilung</th><th style="text-align:right;color:#fff">MW</th><th style="text-align:right;color:#fff">A</th></tr></thead>';
        const tbody = document.createElement('tbody');
                const types = (modelLinePayload.beseilungsLegend || []).slice().sort((a, b) =>
                    (a.mw ?? Number.POSITIVE_INFINITY) - (b.mw ?? Number.POSITIVE_INFINITY)
                    || (a.amp ?? Number.POSITIVE_INFINITY) - (b.amp ?? Number.POSITIVE_INFINITY)
                    || a.name.localeCompare(b.name));
                types.forEach(item => {{
          const row = document.createElement('tr');
                    row.style.color = '#fff';
                    const swatchCell = document.createElement('td');
                    swatchCell.style.width = '24px';
                    const swatch = document.createElement('span');
                    swatch.style.cssText = `display:inline-block;width:20px;height:4px;background:${{item.farbe}}`;
                    swatchCell.appendChild(swatch);
                    const nameCell = document.createElement('td');
                    nameCell.style.color = '#fff';
                    nameCell.textContent = item.name || '–';
                    const mwCell = document.createElement('td');
                    mwCell.style.cssText = 'text-align:right;color:#fff';
                    mwCell.textContent = item.mw !== null && item.mw !== undefined ? Number(item.mw).toFixed(0) : '–';
                    const ampCell = document.createElement('td');
                    ampCell.style.cssText = 'text-align:right;color:#fff';
                    ampCell.textContent = item.amp !== null && item.amp !== undefined ? Number(item.amp).toFixed(0) : '–';
                    row.append(swatchCell, nameCell, mwCell, ampCell);
          tbody.appendChild(row);
        }});
        table.appendChild(tbody);
        items.appendChild(table);
        return;
      }}
      else if (property === 'route') entries = [['Trasse','#202428']];
            else if (property === 'Trassierung') entries = [
                ['40 °C','#f1d400'],['60 °C','#ff8c00'],['80 °C','#d7191c']
            ];
      else entries = quantileSteps(property).map((boundary, index) => [`Stufe ${{index + 1}}: ${{boundary}}`, propertyColor(boundary, property)]);
      entries.forEach(([label, color]) => {{
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;gap:7px;font-size:11px;color:#dce5e2;margin:3px 0';
        const swatch = document.createElement('span');
        swatch.style.cssText = `width:22px;height:4px;background:${{color}};display:inline-block`;
        row.appendChild(swatch); row.appendChild(document.createTextNode(label)); items.appendChild(row);
      }});
    }}

    panel.querySelector('#line-color-select').addEventListener('change', () => {{
      applyModelLineStyling(Number(modelTime.value));
      applyRouteSelection();
            if (panel.querySelector('#line-color-select').value === 'auslastung') {{
                const names = new Set(routeIndices.map(index => {{
                    const name = routeSegmentModelMap[index];
                    return modelLinePayload.lines.find(line => line.name === name)?.profile;
                }}).filter(Boolean));
                modelTimeLabel.textContent = 'Lastgänge werden geladen …';
                Promise.allSettled(Array.from(names, loadProfile)).then(results => {{
                    if (panel.querySelector('#line-color-select').value !== 'auslastung') return;
                    applyModelLineStyling(Number(modelTime.value));
                    modelTimeLabel.textContent = results.some(result => result.status === 'rejected')
                        ? 'Einige Lastgänge konnten nicht geladen werden.'
                        : modelLinePayload.times[Number(modelTime.value)] || '';
                }});
            }}
    }});

    modelTime.addEventListener('input', () => {{
      const index = Number(modelTime.value);
      modelTimeLabel.textContent = modelLinePayload.times[index] || '';
      applyModelLineStyling(index);
    }});

        async function showAnnualProfile(routeName, traceIndex, mouseEvent) {{
            const selection = ++profileSelection;
      const modelName = routeSegmentModelMap[traceIndex] || '';
      const line = modelLinePayload.lines.find(item => item.name === modelName);
            const event = mouseEvent?.event || mouseEvent;
            const x = event?.clientX ?? 100;
            const y = event?.clientY ?? 100;
            loadHover.style.left = `${{Math.max(0, Math.min(window.innerWidth - 280, x + 12))}}px`;
            loadHover.style.top = `${{Math.max(0, Math.min(window.innerHeight - 170, y + 12))}}px`;
            loadHover.style.display = 'block';
            loadHover.replaceChildren();
            const close = document.createElement('button');
            close.id = 'model-load-close';
            close.type = 'button';
            close.textContent = '×';
            close.setAttribute('aria-label', 'Lastgang schließen');
            close.addEventListener('click', () => {{ profileSelection++; loadHover.style.display = 'none'; }});
            const content = document.createElement('div');
            content.textContent = line?.profile ? 'Lastgang wird geladen …' : 'Kein Lastgang zugeordnet.';
            loadHover.append(close, content);
            if (!line || !line.profile) return;
            let values;
            try {{ values = await loadProfile(line.profile); }}
            catch (error) {{ if (selection === profileSelection) content.textContent = error.message; return; }}
            if (selection !== profileSelection) return;
      const samples = values.filter(value => value !== null && value !== undefined && Number.isFinite(Number(value))).map(value => Number(value));
            if (!samples.length) {{ content.textContent = 'Keine Lastgangwerte vorhanden.'; return; }}
      const width = 260, height = 120, left = 12, top = 20;
      const min = Math.min(...samples), max = Math.max(...samples);
      const span = max - min || 1;
      const step = samples.length > 1 ? (width - left * 2) / (samples.length - 1) : 0;
      const subsample = samples.length > 160 ? Math.ceil(samples.length / 160) : 1;
      const points = samples.filter((_, index) => index % subsample === 0).map((value, index, array) => {{
        const x = left + index * ((width - left * 2) / Math.max(1, array.length - 1));
        const y = top + (max - value) / span * (height - top - 8);
        return `${{x.toFixed(1)}},${{y.toFixed(1)}}`;
      }}).join(' ');
            const title = document.createElement('div');
            title.style.cssText = 'font-size:12px;font-weight:600;margin-bottom:4px';
            title.textContent = line.name + ' · Jahreslastgang';
            const summary = document.createElement('div');
            summary.style.cssText = 'font-size:10px;color:#bfcac7';
            summary.textContent = line.profile + ' · Min ' + min.toFixed(1) + ' MW · Max ' + max.toFixed(1) + ' MW';
            const chart = document.createElement('div');
            chart.innerHTML = `<svg viewBox="0 0 ${{width}} ${{height}}"><polyline points="${{points}}" fill="none" stroke="#5fd0b3" stroke-width="2"/><line x1="${{left}}" y1="${{height-8}}" x2="${{width-left}}" y2="${{height-8}}" stroke="#4a5960"/></svg>`;
            content.replaceChildren(title, summary, chart);
    }}

    graph.on('plotly_click', eventData => {{
      const point = eventData.points?.[0];
      if (!point) return;
      const routeName = Object.keys(routeTraceIndices).find(name => routeTraceIndices[name].includes(point.curveNumber));
      if (routeName) showAnnualProfile(routeName, point.curveNumber, eventData);
    }});

    modelPlay.addEventListener('click', () => {{
      if (modelPlayTimer) {{
        clearInterval(modelPlayTimer); modelPlayTimer = null; modelPlay.textContent = '▶'; return;
      }}
      modelPlay.textContent = 'Ⅱ';
      modelPlayTimer = setInterval(() => {{
        if (modelTime.max <= 0) return;
        modelTime.value = String((Number(modelTime.value) + 1) % (Number(modelTime.max) + 1));
        modelTime.dispatchEvent(new Event('input'));
      }}, 250);
    }});

    applyModelLineStyling(Number(modelTime.value));
    applyRouteSelection();

    const mastDamageSelect = panel.querySelector('#mast-damage-select');
    const mastDamageLegend = panel.querySelector('#mast-damage-legend');

    function damageColor(value) {{
      const text = String(value || '').trim().toLowerCase().replaceAll(' ', '');
      if (text === 'sk.0' || text === '0') return '#2ca25f';
            if (text === 'sk.1' || text === '1') return '#f1d400';
            if (text === 'sk.2' || text === '2') return '#ff8c00';
      if (text === 'sk.3' || text === '3') return '#d7191c';
      return '#808890';
    }}

    mastDamageSelect.addEventListener('change', event => {{
      const column = event.target.value;
    mastDamageLegend.style.display = column && panel.querySelector('#show-masts').checked ? 'block' : 'none';
      if (!column) {{
                Plotly.restyle(graph, {{'marker.color': [['#183d49']], 'marker.opacity': 0.95, 'marker.size': 6}}, [mastTraceIndex]);
        return;
      }}
      const colors = (mastDamageArrays[column] || []).map(damageColor);
    const zoom = Number(graph._fullLayout.map?.zoom ?? 0);
    Plotly.restyle(graph, {{'marker.color': [colors], 'marker.opacity': 1, 'marker.size': zoom < 9 ? 12 : 9}}, [mastTraceIndex]);
    }});

    panel.querySelector('#show-masts').addEventListener('change', event => {{
      Plotly.restyle(graph, {{visible: event.target.checked}}, [mastTraceIndex]);
            mastDamageLegend.style.display = event.target.checked && mastDamageSelect.value ? 'block' : 'none';
    }});

    const powerSourceId = 'mitnetz-osm-380';
    const powerLineId = 'mitnetz-osm-380-lines';
    const powerSubstationId = 'mitnetz-osm-380-substations';
    const powerVoltageFilter = ['any', ...['voltage', 'voltage_2', 'voltage_3', 'voltage_4']
        .map(field => ['==', ['get', field], 380])];

    function update380VectorLayer() {{
        const status = panel.querySelector('#status-380');
        const map = graph._fullLayout.map?._subplot?.map;
        if (!map) {{ status.textContent = show380 ? 'Karte nicht verfügbar' : ''; return; }}
        if (!show380) {{
            if (map.getLayer(powerLineId)) map.setLayoutProperty(powerLineId, 'visibility', 'none');
            if (map.getLayer(powerSubstationId)) map.setLayoutProperty(powerSubstationId, 'visibility', 'none');
            status.textContent = '';
            return;
        }}
        if (!map.getSource(powerSourceId) && !map.isStyleLoaded()) {{
            map.once('idle', update380VectorLayer);
            return;
        }}
        if (!map.getSource(powerSourceId)) {{
            status.textContent = '380-kV-Daten werden geladen …';
            map.addSource(powerSourceId, {{
                type: 'vector',
                tiles: ['https://openinframap.org/map/power/{{z}}/{{x}}/{{y}}.pbf'],
                maxzoom: 17,
                bounds: [9.7, 49.9, 15.2, 55.0],
                attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a> · <a href="https://openinframap.org/copyright">OpenInfraMap</a>'
            }});
        }}
        if (!map.getLayer(powerLineId)) {{
            map.addLayer({{
                id: powerLineId, type: 'line', source: powerSourceId, 'source-layer': 'power_line',
                filter: ['all', powerVoltageFilter, ['!=', ['get', 'disused'], true],
                    ['!=', ['get', 'construction'], true], ['!=', ['get', 'line'], 'busbar'],
                    ['!=', ['get', 'line'], 'bay']],
                paint: {{'line-color': '#6F42C1', 'line-width': 3, 'line-opacity': 1}},
                layout: {{'line-join': 'round', 'line-cap': 'round'}}
            }});
        }}
        if (!map.getLayer(powerSubstationId)) {{
            map.addLayer({{
                id: powerSubstationId, type: 'circle', source: powerSourceId,
                'source-layer': 'power_substation_point', filter: powerVoltageFilter,
                paint: {{'circle-radius': 4, 'circle-color': '#6F42C1', 'circle-stroke-color': '#fff', 'circle-stroke-width': 1}}
            }});
        }}
        const visibility = show380 ? 'visible' : 'none';
        map.setLayoutProperty(powerLineId, 'visibility', visibility);
        map.setLayoutProperty(powerSubstationId, 'visibility', visibility);
        status.textContent = show380 ? '380 kV: OpenInfraMap / OpenStreetMap' : '';
    }}
    const powerMap = graph._fullLayout.map?._subplot?.map;
    if (powerMap) {{
        powerMap.on('style.load', update380VectorLayer);
        powerMap.on('error', event => {{
            if (show380 && event.sourceId === powerSourceId) {{
                panel.querySelector('#status-380').textContent = '380-kV-Kacheln nicht erreichbar';
            }}
        }});
    }}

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
            const view = {{
                south: Math.max(49.9, bounds.getSouth()), west: Math.max(9.7, bounds.getWest()),
                north: Math.min(55.0, bounds.getNorth()), east: Math.min(15.2, bounds.getEast())
            }};
            if (view.south >= view.north || view.west >= view.east) {{
                if (request380) request380.abort();
                request380 = null;
                await Plotly.restyle(graph, {{visible:false}}, open380TraceIndices);
                status.textContent = 'Außerhalb des Abfragegebiets Ostdeutschland';
                return;
            }}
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
            const timeout = setTimeout(() => request.abort(), 60000);
      try {{
                const bbox = `${{view.south}},${{view.west}},${{view.north}},${{view.east}}`;
                const query = `[out:json][timeout:45];(way[\"power\"=\"line\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}});node[\"power\"=\"substation\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}});way[\"power\"=\"substation\"][\"voltage\"~\"380000|380 kV|380kV\"](${{bbox}}););out geom;`;
        const endpoints = [
            'https://overpass-api.de/api/interpreter',
            'https://overpass.kumi.systems/api/interpreter'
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
                status.textContent = `${{lineLat.filter(value => value === null).length}} Leitungen, ${{subLat.length}} Umspannwerke (OSM, Ostdeutschland)`;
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
        update380VectorLayer();
    }});
    const hiddenLabels = mastNumbers.map(() => '');
    let labelsShown = null;
    function updateMastLabels(eventData = {{}}) {{
        const zoomFromEvent = eventData['map.zoom'];
        const zoom = Number(zoomFromEvent ?? (graph._fullLayout.map && graph._fullLayout.map.zoom) ?? 0);
        const desiredSize = mastDamageSelect.value ? (zoom < 9 ? 12 : 9) : 6;
        if (graph.data[mastTraceIndex].marker.size !== desiredSize) {{
            Plotly.restyle(graph, {{'marker.size': desiredSize}}, [mastTraceIndex]);
        }}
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
        "preview_path": preview_path,
        "phase_assignment_report": report_path,
        "system_assignment_report": system_report_path if preview_path else None,
        "conductor_assignment_report": conductor_report_path,
        "route_gap_report": gap_report_path,
        "phase_assignment_counts": assignment_counts,
        "mapped_route_traces": sum(1 for value in route_segment_model_map.values() if value),
        "unmapped_route_traces": sum(1 for value in route_segment_model_map.values() if not value),
    }
