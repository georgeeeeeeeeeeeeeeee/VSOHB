import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import plotly.io as pio

from apps.gpprofil.map_2d import (
    _COORDINATE_TRANSFORMER,
    _expand_phase_edges_to_map_masts,
    _offset_polyline,
    _phase_edge_paths,
    _phase_assignment_report,
    _phase_offsets_for_trace,
    _add_confirmed_route_edges,
    _prepare_route_overlay,
    _vertical_link_traces,
    create_mast_map,
)


class MapTests(unittest.TestCase):
    def test_mapped_vertical_link_can_have_one_phase(self):
        trace = {"mast_numbers": ["1"], "lat": [51.0], "lon": [14.0]}
        plan = {"vertical_link_candidates": [{"mast_number_candidate": "1", "status": "vertical_link_candidate", "nearby_phases": [{"phase": "L1"}]}]}
        latitudes, longitudes, hover = _vertical_link_traces(trace, plan)
        self.assertEqual((latitudes, longitudes), ([51.0], [14.0]))
        self.assertIn("Steilverbindung L1", hover[0])

    def test_named_masts_remain_available_without_inventing_an_order(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        points = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "_latitude": latitude, "_longitude": longitude})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "Stammleitung": ["L"] * 2, "Trasse": ["T"] * 2, "Mastnummer": ["CotHa I", "CotHa II"]})
        routes, _, _, count = _prepare_route_overlay(points, maintenance)
        self.assertEqual(set(routes["T"]["mast_points"]), {"cotha i", "cotha ii"})
        self.assertEqual(count, 0)

    def test_confirmed_edges_use_object_ids_across_routes(self):
        id_column = "Objekt-ID im Quellsystem (EAM)"
        points = pd.DataFrame({id_column: ["a", "b"], "_latitude": [51.0, 51.1], "_longitude": [14.0, 14.1]})
        maintenance = pd.DataFrame({id_column: ["a", "b"], "Stammleitung": ["L", "L"], "Mastnummer": ["15b", "CotHa I"]})
        routes = {"T": {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {}, "segments": 0}}
        _add_confirmed_route_edges(routes, points, maintenance, [{"stammleitung": "L", "trasse": "T", "object_ids": ["a", "b"]}])
        self.assertEqual(routes["T"]["mast_numbers"], ["15b", "CotHa I", None])
        self.assertEqual(routes["T"]["segments"], 1)

    def test_suffixed_strand_without_same_number_branch_is_preserved(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        points = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "_latitude": latitude, "_longitude": longitude})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "Stammleitung": ["L"] * 2, "Trasse": ["T"] * 2, "Mastnummer": ["1R", "2R"]})
        routes, _, _, count = _prepare_route_overlay(points, maintenance)
        self.assertEqual(count, 1)
        self.assertEqual(routes["T"]["mast_numbers"], ["1R", "2R", None])

    def test_numeric_neighbors_are_not_connected_near_branch_masts(self):
        x_values = [400000, 400100, 400120, 400200, 400300, 400400, 400500]
        y_values = [5700000, 5700000, 5700020, 5700000, 5700000, 5700000, 5700000]
        longitude, latitude = _COORDINATE_TRANSFORMER.transform(x_values, y_values)
        masts = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": list("abcdefg"),
            "X-Koordinate": x_values, "Y-Koordinate": y_values,
            "_latitude": latitude, "_longitude": longitude,
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": list("abcdefg"),
            "Stammleitung": ["L"] * 7, "Trasse": ["T"] * 7,
            "Mastnummer": ["14", "15", "15c", "16", "17", "18", "19"],
        })
        routes, _, _, _ = _prepare_route_overlay(masts, maintenance)
        self.assertEqual(routes["T"]["mast_numbers"], ["17", "18", "19", None])
        self.assertIn("15c", routes["T"]["mast_points"])
        report = _phase_assignment_report(routes, {"plans": []})
        suppressed = report[report["Status"] == "Trassenverbindung am Abzweig ungeklaert"]
        self.assertIn(("15", "16"), list(zip(suppressed["Mast_von"], suppressed["Mast_bis"])))

    def test_phase_paths_follow_numeric_mast_order(self):
        self.assertEqual(_phase_edge_paths({("10", "9"), ("10", "11")}), [["9", "10", "11"]])

    def test_assignment_report_distinguishes_missing_plan(self):
        routes = {"T": {"stammleitung": "L", "mast_numbers": ["1", "2", None]}}
        report = _phase_assignment_report(routes, {"plans": []})
        self.assertEqual(report.iloc[0]["Status"], "kein eindeutig zugeordneter LFPlan")
        self.assertEqual(report.iloc[0]["Fehlende_Phase"], "L1, L2, L3")

    def test_lfp_edge_graph_preserves_branch_and_omits_unsupported_neighbor(self):
        edges = {
            ("14", "15"),
            ("15", "15b"),
            ("15b", "16"),
            ("15b", "17"),
        }

        paths = {tuple(path) for path in _phase_edge_paths(edges)}

        self.assertEqual(paths, {
            ("14", "15", "15b"),
            ("15b", "16"),
            ("15b", "17"),
        })

    def test_lfp_edge_expansion_keeps_skipped_geo_masts_only_on_supported_span(self):
        trace = {"mast_numbers": ["9", "10", "11", "12", "16", "17"]}
        edges = {"L1": {("12", "9")}}

        expanded = _expand_phase_edges_to_map_masts(trace, edges)

        self.assertEqual(expanded["L1"], {("10", "9"), ("10", "11"), ("11", "12")})
        self.assertNotIn(("16", "17"), expanded["L1"])

    def test_lfp_edge_expansion_never_crosses_disconnected_geographic_paths(self):
        trace = {"mast_numbers": ["9", "10", None, "11", "12"]}
        self.assertEqual(_expand_phase_edges_to_map_masts(trace, {"L1": {("12", "9")}})["L1"], set())

    def test_phase_offsets_follow_per_mast_lfp_order(self):
        trace = {"mast_numbers": ["10", "11", None]}
        layouts = {
            "10": [
                {"phase_order": ["L3", "L1", "L2"]},
                {"phase_order": ["L2", "L3", "L1"]},
            ],
            "11": [
                {"phase_order": ["L3", "L2", "L1"]},
                {"phase_order": ["L1", "L2", "L3"]},
            ],
        }

        offsets = _phase_offsets_for_trace(trace, layouts, "L1", "A")

        self.assertEqual(offsets, [9.0, 3.0, None])

    def test_phase_offsets_do_not_select_two_out_of_three_systems(self):
        trace = {"mast_numbers": ["10"]}
        groups = [{"phase_order": ["L1", "L2", "L3"]}] * 3
        self.assertEqual(_phase_offsets_for_trace(trace, {"10": groups}, "L1", "A"), [None])

    def test_phase_offsets_only_follow_edges_present_in_lfp(self):
        trace = {"mast_numbers": ["16", "18", None, "17", "18"]}
        layouts = {
            mast: [{"phase_order": ["L1", "L2", "L3"]}, {"phase_order": ["L3", "L2", "L1"]}]
            for mast in trace["mast_numbers"]
        }
        edges = {
            "L1": {("16", "18")},
            "L2": {("16", "18"), ("17", "18")},
            "L3": {("17", "18")},
        }

        l1_offsets = _phase_offsets_for_trace(trace, layouts, "L1", "A", allowed_edges=edges)
        l3_offsets = _phase_offsets_for_trace(trace, layouts, "L3", "A", allowed_edges=edges)

        self.assertEqual(l1_offsets, [9.0, 9.0, None, None, None])
        self.assertEqual(l3_offsets, [None, None, None, 3.0, 3.0])

    def test_map_uses_lfp_phase_exchange_and_vertical_link_candidates(self):
        x_values = [400000, 400100]
        y_values = [5700000, 5700000]
        longitude, latitude = _COORDINATE_TRANSFORMER.transform(x_values, y_values)
        masts = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "X-Koordinate": x_values,
            "Y-Koordinate": y_values,
            "Latitude (geografische Breite)": latitude,
            "Longitude (geografische Länge)": longitude,
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "Stammleitung": ["L"] * 2,
            "Trasse": ["T"] * 2,
            "Mastnummer": ["1", "2"],
        })
        system_groups = {
            "1": [
                {"phase_order": ["L3", "L2", "L1"]},
                {"phase_order": ["L1", "L2", "L3"]},
            ],
            "2": [
                {"phase_order": ["L1", "L2", "L3"]},
                {"phase_order": ["L3", "L2", "L1"]},
            ],
        }
        catalog = {"plans": [{
            "source_dwg": "input/LFPlan/L_Stand 2026-01-01.dwg",
            "routes": [{"trasse": "T"}],
            "phase_edges_by_route": {"T": [{"mast_numbers": ["1", "2"], "phases": ["L1", "L2", "L3"]}]},
            "phase_layouts": [
                {"mast_number": mast_number, "system_groups": groups}
                for mast_number, groups in system_groups.items()
            ],
            "vertical_link_candidates": [{
                "mast_number_candidate": "1",
                "status": "vertical_link_candidate",
                "nearby_phases": [{"phase": "L1"}, {"phase": "L2"}],
            }],
        }]}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d._load_phase_catalog", return_value=catalog):
                with patch("apps.gpprofil.map_2d.pio.to_html", wraps=pio.to_html) as render:
                    create_mast_map(masts, path, maintenance=maintenance, open_browser=False)
            html = path.read_text(encoding="utf-8")
            figure = render.call_args.args[0]

        l1_system_a = next(trace for trace in figure.data if trace.name == "T - Sys A - L1")
        route_trace = next(trace for trace in figure.data if trace.name == "T")
        lateral_offsets = [
            (phase_lat - route_lat) * 111320
            for phase_lat, route_lat in zip(l1_system_a.lat[:2], route_trace.lat[:2])
        ]
        self.assertEqual([round(offset) for offset in lateral_offsets], [3, 9])
        link_trace = next(trace for trace in figure.data if "Steilverbindung" in trace.name)
        self.assertEqual(link_trace.visible, False)
        self.assertEqual(link_trace.mode, "markers")
        self.assertAlmostEqual(link_trace.lat[0], latitude[0])
        self.assertAlmostEqual(link_trace.lon[0], longitude[0])
        self.assertIn("show-phase-links", html)
        self.assertIn("verticalLinkTraces", html)

    def test_route_overlay_keeps_consecutive_masts_in_one_polyline(self):
        x_values = [400000, 400100, 400100]
        y_values = [5700000, 5700000, 5700100]
        longitude, latitude = _COORDINATE_TRANSFORMER.transform(x_values, y_values)
        masts = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2", "3"],
            "X-Koordinate": x_values,
            "Y-Koordinate": y_values,
            "_latitude": latitude,
            "_longitude": longitude,
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2", "3"],
            "Stammleitung": ["L"] * 3,
            "Trasse": ["T"] * 3,
            "Mastnummer": ["1", "2", "3"],
        })

        routes, _, _, segment_count = _prepare_route_overlay(masts, maintenance)

        self.assertEqual(segment_count, 2)
        self.assertEqual(routes["T"]["segments"], 2)
        self.assertEqual(routes["T"]["mast_numbers"], ["1", "2", "3", None])
        self.assertEqual(routes["T"]["lat"][-1], None)
        self.assertEqual(len([value for value in routes["T"]["lat"] if value is not None]), 3)

    def test_phase_offset_uses_exact_angle_bisector(self):
        latitudes, longitudes = _offset_polyline(
            [0.0, 0.0, 100 / 111320],
            [0.0, 100 / 111320, 100 / 111320],
            3.0,
        )
        corner_east = longitudes[1] * 111320
        corner_north = latitudes[1] * 111320

        self.assertAlmostEqual(corner_north, 3.0, places=6)
        self.assertAlmostEqual(100 - corner_east, 3.0, places=6)

    def test_schematic_380_is_not_shown_as_geographic_data(self):
        masts = pd.DataFrame({
            "Latitude (geografische Breite)": [51.5],
            "Longitude (geografische Länge)": [13.4],
        })
        knots = pd.DataFrame({"UW / Knoten": ["A", "B"], "X": [65, 50], "Y": [46, 28]})
        lines = pd.DataFrame({"Start": ["A"], "Ziel": ["B"]})
        with tempfile.TemporaryDirectory() as directory:
            with patch("apps.gpprofil.map_2d.pio.to_html", wraps=pio.to_html) as render:
                create_mast_map(masts, Path(directory) / "map.html", knots380=knots, lines380=lines, open_browser=False)
            figure = render.call_args.args[0]
            traces = [trace for trace in figure.data if "(Lokal)" in trace.name]
            self.assertEqual(len(traces), 1)
            self.assertTrue(all(trace.visible is False for trace in traces))

    def test_lfp_phases_are_visible_by_default_and_route_selection_zooms(self):
        x_values = [400000, 400200]
        y_values = [5700000, 5700000]
        longitude, latitude = _COORDINATE_TRANSFORMER.transform(x_values, y_values)
        masts = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "X-Koordinate": x_values,
            "Y-Koordinate": y_values,
            "Latitude (geografische Breite)": latitude,
            "Longitude (geografische Länge)": longitude,
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "Stammleitung": ["L", "L"],
            "Trasse": ["T", "T"],
            "Mastnummer": ["1", "2"],
        })
        systems = pd.DataFrame({
            "Kurzname (*)": ["S1", "S2"],
            "Systemlage (*)": ["System A", "System B"],
            "X-Koordinate": [400080, 400120],
            "Y-Koordinate": [5700005, 5699995],
            "Freileitung/Kabel": ["Freileitung", "Freileitung"],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d.pio.to_html", wraps=pio.to_html) as render:
                result = create_mast_map(masts, path, maintenance=maintenance, systems=systems, open_browser=False)
                figure = render.call_args.args[0]
            html = path.read_text(encoding="utf-8")
        self.assertEqual(result["system_segments"], 2)
        self.assertIn('let showL1 = true;', html)
        self.assertIn('let showL2 = true;', html)
        self.assertIn('let showL3 = true;', html)
        self.assertIn('id="show-l1" type="checkbox" checked', html)
        self.assertIn('id="show-l2" type="checkbox" checked', html)
        self.assertIn('id="show-l3" type="checkbox" checked', html)
        self.assertIn('id="show-basemap" type="checkbox" checked', html)
        self.assertIn("'map.layers': event.target.checked ? [basemapLayer] : []", html)
        self.assertIn('function fitSelectedRoute(routeName)', html)
        self.assertIn('show110 && phaseActive && zoom >= 13', html)
        self.assertIn('Für diese Trasse sind keine Phasen zugeordnet.', html)
        self.assertIn('Phasen ab Zoomstufe 13 sichtbar.', html)
        self.assertIn('show110 && showPhaseLinks && zoom >= 13', html)
        self.assertIn('class="phase-swatch" style="background:#ffff00"', html)
        self.assertIn('class="phase-swatch" style="background:#007f00"', html)
        self.assertIn('class="phase-swatch" style="background:#7c00a5"', html)
        self.assertIn('updateSystems();', html)
        self.assertIn('id="line-legend"', html)
        self.assertIn('function showAnnualProfile', html)
        self.assertNotIn('id="model-line-select"', html)
        self.assertIn('id="mast-damage-select"', html)
        self.assertIn('Zustand_Konstruktion_oben', html)
        self.assertIn('background:#2ca25f"></span>Sk.0', html)
        self.assertIn('background:#f1d400"></span>Sk.1', html)
        self.assertIn('background:#ff8c00"></span>Sk.2', html)
        self.assertIn('background:#d7191c"></span>Sk.3', html)
        self.assertIn('>MW</th>', html)
        self.assertIn('>A</th>', html)
        self.assertIn('color:#fff', html)
        self.assertIn("['40 °C','#f1d400']", html)
        self.assertIn("['60 °C','#ff8c00']", html)
        self.assertIn("['80 °C','#d7191c']", html)
        self.assertNotIn('<option value="Länge (km)">', html)
        self.assertIn("sort((a, b) =>", html)
        route_trace = next(trace for trace in figure.data if trace.name == "T")
        self.assertEqual(route_trace.line.color, "#202428")
        self.assertEqual(route_trace.line.width, 3.5)
        self.assertEqual(next(trace for trace in figure.data if trace.name == "Masten").marker.size, 6)
        self.assertIn('Plotly.restyle(graph, {visible: visibility}, indices)', html)


if __name__ == "__main__":
    unittest.main()