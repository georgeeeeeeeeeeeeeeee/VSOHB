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
    matched = matched.dropna(subset=["_number", "_x", "_y", "_latitude", "_longitude"])

    route_traces = {}
    segment_count = 0
    for _, group in matched.groupby(["Stammleitung", "Trasse", "_strand"], sort=False):
        ordered = group.sort_values(["_number", "Mastnummer"])
        records = ordered.to_dict(orient="records")
        for start, end in zip(records, records[1:]):
            if end["_number"] - start["_number"] != 1:
                continue
            distance = ((end["_x"] - start["_x"]) ** 2 + (end["_y"] - start["_y"]) ** 2) ** 0.5
            if distance > max_segment_length:
                continue

            trasse = str(start["Trasse"]).strip()
            stammleitung = str(start["Stammleitung"]).strip()
            route_name = trasse if trasse else stammleitung
            route_key = route_name if route_name else "Unbenannte Trasse"
            trace = route_traces.setdefault(route_key, {"lat": [], "lon": [], "segments": 0})
            trace["lat"].extend([start["_latitude"], end["_latitude"], None])
            trace["lon"].extend([start["_longitude"], end["_longitude"], None])
            trace["segments"] += 1
            segment_count += 1

    route_options = sorted(route_traces, key=lambda value: value.casefold())
    return route_traces, route_options, labels, segment_count


def _match_systems_to_segments(route_traces, systems, max_distance=30.0, ambiguity_distance=5.0):
    required = {"Kurzname (*)", "Systemlage (*)", "X-Koordinate", "Y-Koordinate"}
    if systems is None or systems.empty or not required.issubset(systems.columns):
        return {}

    segments = []
    for route_name, trace in route_traces.items():
        for index in range(0, len(trace["lat"]), 3):
            latitudes = trace["lat"][index:index + 2]
            longitudes = trace["lon"][index:index + 2]
            if len(latitudes) != 2 or None in latitudes or None in longitudes:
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


def create_mast_map(
    masts: pd.DataFrame,
    output_path: Path,
    maintenance: pd.DataFrame | None = None,
    knots380: pd.DataFrame | None = None,
    lines380: pd.DataFrame | None = None,
    open_browser: bool = True,
    systems: pd.DataFrame | None = None,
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
    system_matches = _match_systems_to_segments(route_traces, systems)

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
    route_palette = ["#C66A43", "#7A5EA8", "#4E7E9C", "#9A7837", "#5D8A62", "#A05F78"]
    for route_index, route_name in enumerate(sorted(route_traces, key=lambda value: value.casefold())):
        trace_data = route_traces[route_name]
        route_trace_indices[route_name] = len(figure.data)
        figure.add_trace(
            go.Scattermap(
                lat=trace_data["lat"],
                lon=trace_data["lon"],
                mode="lines",
                line={"width": 1.25, "color": route_palette[route_index % len(route_palette)]},
                hovertext=[route_name] * len(trace_data["lat"]),
                hovertemplate="<b>%{hovertext}</b><extra></extra>",
                name=route_name,
                showlegend=False,
            )
        )
    system_trace_indices = []
    for route_name, trace_data in sorted(route_traces.items(), key=lambda item: item[0].casefold()):
        for phase, offset_m, color in [("L1", 3.0, "#e5c158"), ("L2", 6.0, "#4caf50"), ("L3", 9.0, "#8a5cf5")]:
            for side in ["A", "B"]:
                system_trace_indices.append({
                    "index": len(figure.data),
                    "route": route_name,
                    "side": side,
                    "phase": phase,
                    "offset": offset_m,
                    "lat": trace_data["lat"],
                    "lon": trace_data["lon"],
                })
                hover = f"<b>{escape(route_name)}</b><br>System {side} — Phase {phase} ({offset_m}m ab Mastmitte)"
                figure.add_trace(go.Scattermap(
                    lat=trace_data["lat"],
                    lon=trace_data["lon"],
                    mode="lines",
                    line={"width": 2.0, "color": color},
                    hovertext=[hover] * len(trace_data["lat"]),
                    hovertemplate="%{hovertext}<extra></extra>",
                    name=f"{route_name} - Sys {side} - {phase}",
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
                "size": 4,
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
    mast_trace_index = len(route_trace_indices) + len(system_trace_indices) + len(open380_trace_indices)
    label_script = f"""
    const graph = document.getElementById('{{plot_id}}');
    const mastNumbers = {json.dumps(mast_numbers, ensure_ascii=True)};
    const routeNames = {json.dumps(route_options, ensure_ascii=True)};
    const routeTraceIndices = {json.dumps(route_trace_indices, ensure_ascii=True)};
    const systemTraces = {json.dumps(system_trace_indices, ensure_ascii=True)};
    const mastTraceIndex = {mast_trace_index};
    const open380TraceIndices = {json.dumps(open380_trace_indices)};
    const routeStylePalette = {json.dumps(route_palette, ensure_ascii=True)};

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
      <div class="control-row"><input id="show-l1" type="checkbox"><label for="show-l1">Phasen L1 (3m)</label></div>
      <div class="control-row"><input id="show-l2" type="checkbox"><label for="show-l2">Phasen L2 (6m)</label></div>
      <div class="control-row"><input id="show-l3" type="checkbox"><label for="show-l3">Phasen L3 (9m)</label></div>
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
    let showL1 = false;
    let showL2 = false;
    let showL3 = false;
    let show380 = false;
    let request380 = null;
    let cached380 = null;

    function applyRouteSelection() {{
      const selected = routeSelect.value;
            const visibility = Object.keys(routeTraceIndices).map(routeName =>
                show110 && (!selected || selected === routeName));
            if (routeIndices.length) Plotly.restyle(graph, {{visible: visibility}}, routeIndices);
            updateSystems();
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

        function updateSystems() {{
            const zoom = Number(graph._fullLayout?.map?.zoom ?? 0);
            const selected = routeSelect.value;
            const indices = [], visibility = [], latitudes = [], longitudes = [];
            systemTraces.forEach(trace => {{
                const phaseActive = (trace.phase === 'L1' && showL1) || (trace.phase === 'L2' && showL2) || (trace.phase === 'L3' && showL3);
                const visible = show110 && phaseActive && zoom >= 13 && (!selected || selected === trace.route);
                const outLat = [], outLon = [];
                const rawLat = trace.lat, rawLon = trace.lon;
                let subLat = [], subLon = [];
                for (let i = 0; i < rawLat.length; i++) {{
                    if (rawLat[i] === null || rawLon[i] === null) {{
                        if (subLat.length > 0) {{
                            appendOffsetPolyline(subLat, subLon, trace.side === 'A' ? 1 : -1, trace.offset, outLat, outLon);
                            subLat = []; subLon = [];
                        }}
                        outLat.push(null); outLon.push(null);
                    }} else {{
                        subLat.push(rawLat[i]);
                        subLon.push(rawLon[i]);
                    }}
                }}
                if (subLat.length > 0) {{
                    appendOffsetPolyline(subLat, subLon, trace.side === 'A' ? 1 : -1, trace.offset, outLat, outLon);
                }}
                indices.push(trace.index);
                visibility.push(visible);
                latitudes.push(visible ? outLat : trace.lat);
                longitudes.push(visible ? outLon : trace.lon);
            }});
            if (indices.length) {{
                Plotly.restyle(graph, {{visible: visibility, lat: latitudes, lon: longitudes}}, indices);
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
                uniform ? '#E29A68' : routeStylePalette[position % routeStylePalette.length]);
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
        updateMastLabels();
    }})();
    </script>
    """
    output_path.write_text(html.replace("</body>", initializer + "</body>"), encoding="utf-8")
    if open_browser:
        webbrowser.open(output_path.resolve().as_uri())

    return {
        "displayed": len(points),
        "skipped_without_coordinates": skipped,
        "line_segments": line_count,
        "system_segments": len(system_matches),
        "output_path": output_path,
    }
