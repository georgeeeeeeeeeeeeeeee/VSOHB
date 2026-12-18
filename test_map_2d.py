import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from apps.gpprofil.map_launcher import launch_map
from apps.gpprofil.map_runner import run_map
from apps.gpprofil.source_data import load_source_workbook
from apps.gpprofil.map_2d import (
    _COORDINATE_TRANSFORMER,
    _expand_phase_edges_to_map_masts,
    _offset_polyline,
    _phase_edge_paths,
    _phase_assignment_report,
    _phase_offsets_for_trace,
    _add_confirmed_route_edges,
    _add_source_mast_edges,
    _add_plan_route_edges,
    _route_gap_candidates,
    _interpolate_system_matches,
    _model_for_system,
    _common_system_properties,
    _system_consensus,
    _plan_conductor_edges,
    _maplibre_system_layers,
    _match_systems_to_segments,
    _prepare_route_overlay,
    _vertical_link_traces,
    _write_lazy_profiles,
    _maplibre_geojson,
    _maplibre_trace_feature,
    _write_maplibre_preview,
    create_mast_map,
)


class MapTests(unittest.TestCase):
    def test_single_route_plan_range_only_covers_existing_unambiguous_numeric_edges(self):
        routes = {"T": {"mast_numbers": ["109", "110", "111", "112", None, "115", "116"], "inferred_edges": {("111", "112")}}}
        rows = [{"Status": "kandidat_plan_mastbereich_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "110", "Mast_bis": "116", "Leiterseil_Text": "Seil A"}]
        result = _plan_conductor_edges(routes, rows)
        self.assertEqual(set(result), {("T", "110", "111"), ("T", "115", "116")})
        self.assertEqual(result[("T", "110", "111")][0]["status"], "kandidat_plan_mastbereich_ungeprueft")

    def test_plan_conductors_follow_unique_named_portal(self):
        routes = {"T": {"mast_numbers": ["Grs Portal A", "1A", "1B"]}}
        rows = [{"Status": "kandidat_ohne_BL_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "Portal", "Mast_bis": "1B", "Leiterseil_Text": "Seil A"}]
        conflicts = {}
        result = _plan_conductor_edges(routes, rows, conflicts)
        self.assertEqual(set(result), {("T", "1a", "grs portal a"), ("T", "1a", "1b")})
        routes["T"]["mast_numbers"].extend([None, "Grs Portal B", "2"])
        self.assertEqual(_plan_conductor_edges(routes, rows), {})

    def test_map_export_applies_unverified_plan_conductor_without_bl(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100, 400200], [5700000] * 3)
        masts = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b", "c"],
                              "Latitude (geografische Breite)": latitude, "Longitude (geografische Länge)": longitude})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b", "c"], "Stammleitung": ["A - B"] * 3,
                                    "Trasse": ["T"] * 3, "Mastnummer": ["1", "2", "3"]})
        plan = {"source_dwg": "A-B.dwg", "dxf_path": "A-B.dxf", "routes": [{"stammleitung": "A - B", "trasse": "T"}], "texts": [
            {"text": "1 - 3", "point_cad": [-25, 8.25], "handle": "M"},
            {"text": "LS:", "point_cad": [0, 10], "handle": "L"},
            {"text": "2x3x150/25 Al/St", "point_cad": [10, 10], "handle": "S"},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d._load_phase_catalog", return_value={"plans": [plan]}):
                result = create_mast_map(masts, path, maintenance=maintenance, open_browser=False, maplibre_only=True)
            html = result["preview_path"].read_text(encoding="utf-8")
            report = pd.read_csv(result["conductor_assignment_report"], sep=";", encoding="utf-8-sig", dtype=str)
        payload = json.loads(html.split('<script id="map-data" type="application/json">', 1)[1].split('</script>', 1)[0])["data"]
        self.assertEqual(len(report), 2)
        self.assertTrue(report["Status"].str.contains("Systemseite offen").all())
        self.assertTrue(report["Zuordnung"].str.contains("ohne Plan-BL").all())
        self.assertTrue(all(feature["properties"]["plan_conductor"] == "2x3x150/25 Al/St" for feature in payload["routes"]["features"]))
        self.assertTrue(all(not feature["properties"]["model"] for feature in payload["systems"]["features"]))

    def test_plan_conductors_follow_unique_paths_and_reject_conflicts(self):
        routes = {"T": {"mast_numbers": ["1", "2", "3", None, "4", "5"], "ambiguous_mast_numbers": set()}}
        rows = [
            {"Status": "kandidat_ohne_BL_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "1", "Mast_bis": "3", "Leiterseil_Text": "Seil A", "Quelle_DWG": "plan.dwg"},
            {"Status": "kandidat_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "2", "Mast_bis": "3", "Leiterseil_Text": "Seil B"},
            {"Status": "kandidat_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "3", "Mast_bis": "4", "Leiterseil_Text": "Seil C"},
        ]
        conflicts = {}
        result = _plan_conductor_edges(routes, rows, conflicts)
        self.assertEqual(result[("T", "1", "2")][0]["value"], "Seil A")
        self.assertNotIn(("T", "2", "3"), result)
        self.assertEqual({item["value"] for item in conflicts[("T", "2", "3")]}, {"Seil A", "Seil B"})
        self.assertNotIn(("T", "3", "4"), result)
        routes["T"]["inferred_edges"] = {("1", "2")}
        self.assertNotIn(("T", "1", "2"), _plan_conductor_edges(routes, rows))

    def test_plan_conductors_reject_multiple_paths(self):
        routes = {"T": {"mast_numbers": ["1", "2", "3", None, "1", "4", "3"]}}
        rows = [{"Status": "kandidat_ohne_BL_ungeprueft", "Trasse_Kandidat": "T", "Mast_von": "1", "Mast_bis": "3", "Leiterseil_Text": "Seil A"}]
        self.assertEqual(_plan_conductor_edges(routes, rows), {})
        routes["T"]["ambiguous_mast_numbers"] = {"4"}
        self.assertEqual(_plan_conductor_edges(routes, rows), {})

    def test_source_mast_without_object_id_is_matched_by_number_and_coordinates(self):
        key = "Objekt-ID im Quellsystem (EAM)"
        points = pd.DataFrame({key: ["a", None, None], "Nummer (*)": ["87", "87n", "87n"],
                               "X-Koordinate": [400000, 400100, 401000], "Y-Koordinate": [5700000, 5700000, 5700000],
                               "_latitude": [51.0, 51.001, 51.01], "_longitude": [13.0, 13.001, 13.01]})
        maintenance = pd.DataFrame({key: ["a"], "Stammleitung": ["L"], "Trasse": ["T"], "Mastnummer": ["87"]})
        routes = {"T": {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {}, "segments": 0}}
        edges = [{"trasse": "T", "stammleitung": "L", "anchor_id": "a", "source_mast": {"nummer": "87n", "x": 400100, "y": 5700000}}]
        _add_source_mast_edges(routes, points, maintenance, edges)
        self.assertEqual(routes["T"]["mast_numbers"], ["87", "87n", None])
        self.assertEqual(routes["T"]["segments"], 1)
        _add_source_mast_edges(routes, points, maintenance, edges)
        self.assertEqual(routes["T"]["segments"], 1)

        duplicate = points.iloc[[1]].copy()
        points = pd.concat([points, duplicate], ignore_index=True)
        routes["T"] = {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {}, "segments": 0}
        _add_source_mast_edges(routes, points, maintenance, edges)
        self.assertEqual(routes["T"]["segments"], 0)

    def test_source_mast_can_connect_two_routes_without_merging_them(self):
        key = "Objekt-ID im Quellsystem (EAM)"
        points = pd.DataFrame({key: ["a", "b", None], "Nummer (*)": ["87", "88", "87n"],
                               "X-Koordinate": [400000, 400200, 400100], "Y-Koordinate": [5700000, 5700000, 5700000],
                               "_latitude": [51.0, 51.002, 51.001], "_longitude": [13.0, 13.002, 13.001]})
        maintenance = pd.DataFrame({key: ["a", "b"], "Stammleitung": ["L", "L"],
                                    "Trasse": ["T1", "T2"], "Mastnummer": ["87", "88"]})
        routes = {name: {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {}, "segments": 0} for name in ("T1", "T2")}
        source = {"nummer": "87n", "x": 400100, "y": 5700000}
        edges = [{"trasse": "T1", "stammleitung": "L", "anchor_id": "a", "source_mast": source},
                 {"trasse": "T2", "stammleitung": "L", "anchor_id": "b", "source_mast": source}]
        _add_source_mast_edges(routes, points, maintenance, edges)
        self.assertEqual(routes["T1"]["mast_numbers"], ["87", "87n", None])
        self.assertEqual(routes["T2"]["mast_numbers"], ["88", "87n", None])

    def test_missing_route_marker_is_not_a_real_route(self):
        points = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"],
                               "_latitude": [51.0, 51.001], "_longitude": [13.0, 13.001]})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"],
                                    "Stammleitung": ["#NV", "#NV"], "Trasse": ["#NV", "#NV"], "Mastnummer": ["1", "2"]})
        routes, _, _, count = _prepare_route_overlay(points, maintenance)
        self.assertEqual(routes, {})
        self.assertEqual(count, 0)

    def test_gap_report_lists_candidates_without_creating_connections(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100, 400200], [5700000, 5700000, 5700000])
        route = {"lat": [latitude[0], latitude[1], None], "lon": [longitude[0], longitude[1], None],
                 "mast_numbers": ["1", "2", None], "mast_points": {str(index + 1): (latitude[index], longitude[index]) for index in range(3)}}
        report = _route_gap_candidates({"T": route})
        self.assertIn(("2", "3"), list(zip(report["Mast_von"], report["Mast_bis"])))
        self.assertNotIn(("1", "2"), list(zip(report["Mast_von"], report["Mast_bis"])))
        self.assertEqual(route["mast_numbers"], ["1", "2", None])
        self.assertTrue(report["Status"].str.contains("nicht bestätigt").all())

    def test_plan_edges_require_three_phases_unique_masts_and_no_intermediate_mast(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100, 400200], [5700000, 5700000, 5700000])
        route = {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {str(index): (latitude[index], longitude[index]) for index in range(3)},
                 "stammleitung": "A-B", "segments": 0, "ambiguous_mast_numbers": set()}
        routes = {"T": route}
        plan = {"source_dwg": "A-B.dwg", "routes": [{"trasse": "T"}], "phase_edges_by_route": {"T": [
            {"mast_numbers": ["0", "1"], "phases": ["L1", "L2", "L3"]},
            {"mast_numbers": ["0", "2"], "phases": ["L1", "L2", "L3"]},
            {"mast_numbers": ["1", "2"], "phases": ["L1"]},
        ]}}
        self.assertEqual(_add_plan_route_edges(routes, {"plans": [plan]}), 1)
        self.assertEqual(route["mast_numbers"], ["0", "1", None])
        self.assertEqual(route["inferred_edges"], {("0", "1")})
        self.assertEqual(_add_plan_route_edges(routes, {"plans": [plan]}), 0)
        route["ambiguous_mast_numbers"].add("1")
        plan["phase_edges_by_route"]["T"].append({"mast_numbers": ["1", "2"], "phases": ["L1", "L2", "L3"]})
        self.assertEqual(_add_plan_route_edges(routes, {"plans": [plan]}), 0)

    def test_inferred_plan_edge_does_not_create_system_assignment(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        routes = {"T": {"lat": list(latitude), "lon": list(longitude), "mast_numbers": ["1", "2"], "inferred_edges": {("1", "2")}}}
        systems = pd.DataFrame({"Kurzname (*)": ["S1"], "Systemlage (*)": ["System A"],
                                "X-Koordinate": [400050], "Y-Koordinate": [5700005], "Freileitung/Kabel": ["Freileitung"]})
        matches = _match_systems_to_segments(routes, systems)
        self.assertEqual(matches, {})
        combined, layers = _maplibre_system_layers(routes, matches, set(), [])
        self.assertEqual(combined["features"][0]["properties"]["topology"], "Automatisch ergänzt, ungeprüft")
        self.assertTrue(all(not feature["properties"]["model"] for feature in layers["features"]))
        self.assertTrue(all("System offen" in feature["properties"]["status"] for feature in layers["features"]))

    def test_explicit_mast_sequences_are_present_in_topology(self):
        topology_path = Path(__file__).parent / "apps" / "gpprofil" / "input" / "LFPlan_topologie_bestaetigt.json"
        edges = json.loads(topology_path.read_text(encoding="utf-8"))["edges"]
        pairs = {(edge["trasse"], frozenset(edge["object_ids"])) for edge in edges}
        expected = [
            ("Neuendorf - Guben", ["79745518#970964#240#D0_S_HSST", "79745719#880554#240#D0_S_HSST"]),
            ("Neuendorf - Guben", ["79745719#880554#240#D0_S_HSST", "79745826#19454#240#D0_S_HSST"]),
            ("Neuendorf - Guben", ["79745826#19454#240#D0_S_HSST", "79745830#925111#240#D0_S_HSST"]),
            ("Doppelstich Forst", ["76658305#1027565#240#D0_S_HSST", "76658306#947319#240#D0_S_HSST"]),
            ("Guben - Eisenhüttenstadt/Stadt", ["76658468#484919#240#D0_S_HSST", "76658501#263241#240#D0_S_HSST"]),
            ("Graustein - Döbern", ["75568457#192535#240#D0_S_HSPO", "75569204#685593#240#D0_S_HSST"]),
            ("Graustein - Döbern", ["90755009#940941#240#D0_S_HSST", "76657605#976982#240#D0_S_HSST"]),
        ]
        for route, identifiers in expected:
            self.assertIn((route, frozenset(identifiers)), pairs)

    def test_ambiguous_mast_point_does_not_override_same_direct_system(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100, 400200], [5700000] * 3)
        routes = {"T": {"lat": list(latitude), "lon": list(longitude), "mast_numbers": ["1", "2", "3"]}}
        systems = pd.DataFrame({"Kurzname (*)": ["L1", "L1"], "Systemlage (*)": ["System A", "System A"],
                                "X-Koordinate": [400050, 400100], "Y-Koordinate": [5700005, 5700000],
                                "Freileitung/Kabel": ["Freileitung", "Freileitung"]})
        ambiguous = set()
        matches = _match_systems_to_segments(routes, systems, ambiguous_keys=ambiguous)
        self.assertEqual(matches[("T", 0, "A")], "L1")
        self.assertNotIn(("T", 0, "A"), ambiguous)
        self.assertIn(("T", 1, "A"), ambiguous)
        systems.loc[1, "Kurzname (*)"] = "L2"
        ambiguous = set()
        matches = _match_systems_to_segments(routes, systems, ambiguous_keys=ambiguous)
        self.assertNotIn(("T", 0, "A"), matches)
        self.assertIn(("T", 0, "A"), ambiguous)

    def test_system_point_near_mast_is_used_only_when_field_is_unambiguous(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        routes = {"T": {"lat": list(latitude), "lon": list(longitude), "mast_numbers": ["1", "2"]}}
        systems = pd.DataFrame({"Kurzname (*)": ["L1"], "Systemlage (*)": ["System A"],
                                "X-Koordinate": [400002], "Y-Koordinate": [5700001], "Freileitung/Kabel": ["Freileitung"]})
        self.assertEqual(_match_systems_to_segments(routes, systems)[("T", 0, "A")], "L1")
        previous_lon, previous_lat = _COORDINATE_TRANSFORMER.transform([399900, 400000], [5700000, 5700000])
        routes["other"] = {"lat": list(previous_lat), "lon": list(previous_lon), "mast_numbers": ["0", "1"]}
        ambiguous = set()
        matches = _match_systems_to_segments(routes, systems, ambiguous_keys=ambiguous)
        self.assertNotIn(("T", 0, "A"), matches)
        self.assertIn(("T", 0, "A"), ambiguous)

        routes.pop("other")
        systems.loc[0, "X-Koordinate"] = 399998
        ambiguous = set()
        matches = _match_systems_to_segments(routes, systems, ambiguous_keys=ambiguous)
        self.assertNotIn(("T", 0, "A"), matches)
        self.assertIn(("T", 0, "A"), ambiguous)

    def test_map_export_reports_consensus_without_assigning_model(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        masts = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"],
                              "Latitude (geografische Breite)": latitude, "Longitude (geografische Länge)": longitude})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "Stammleitung": ["L", "L"],
                                    "Trasse": ["T", "T"], "Mastnummer": ["9", "10"]})
        lines = [{"name": "L1", "LTG": "S1", "LTH": "M10-M15", "LTH_TID": "101", "properties": {"Trassierung": 80}, "profile": ""},
                 {"name": "L2", "LTG": "S1", "LTH": "M15-M20", "LTH_TID": "202", "properties": {"Trassierung": 80}, "profile": ""}]
        model = {"lines": lines, "times": [], "profiles": {}, "beseilungsLegend": []}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d._match_systems_to_segments", return_value={("T", 0, "A"): "S1"}):
                with patch("apps.gpprofil.map_2d._prepare_model_line_payload", return_value=model):
                    result = create_mast_map(masts, path, maintenance=maintenance, open_browser=False, maplibre_only=True)
            html = result["preview_path"].read_text(encoding="utf-8")
            report = pd.read_csv(result["system_assignment_report"], sep=";", encoding="utf-8-sig", dtype=str)
        payload = json.loads(html.split('<script id="map-data" type="application/json">', 1)[1].split('</script>', 1)[0])["data"]
        self.assertEqual(payload["systems"]["features"][0]["properties"]["model"], "")
        self.assertEqual(payload["consensus"]["S1"]["properties"]["Trassierung"], 80)
        self.assertEqual(report.iloc[0]["Einheitliche_Kennwerte"], "Trassierung")
        self.assertTrue(pd.isna(report.iloc[0]["LTH_TID"]))

    def test_system_consensus_never_invents_a_single_model_assignment(self):
        features = [{"properties": {"system": "S1"}}, {"properties": {"system": "S2"}}]
        lines = [
            {"LTG": "S1", "properties": {"Trassierung": 80, "Izul_Last": 470}},
            {"LTG": "S1", "properties": {"Trassierung": 80, "Izul_Last": 680}},
            {"LTG": "S2", "properties": {"Trassierung": 40}},
        ]
        result = _system_consensus(features, lines)
        self.assertEqual(result, {"S1": {"properties": {"Trassierung": 80}, "candidate_count": 2}})

    def test_common_system_properties_require_all_candidates_to_agree(self):
        candidates = [
            {"properties": {"beseilung": "Al/St", "Trassierung": 80, "Izul_Last": 470}},
            {"properties": {"beseilung": "Al/St", "Trassierung": 80, "Izul_Last": 680}},
        ]
        self.assertEqual(_common_system_properties(candidates), {"beseilung": "Al/St", "Trassierung": 80})
        candidates[1]["properties"]["Trassierung"] = None
        self.assertEqual(_common_system_properties(candidates), {"beseilung": "Al/St"})
        candidates[1]["properties"]["beseilung"] = "nan"
        self.assertEqual(_common_system_properties(candidates), {})
        self.assertEqual(_common_system_properties([]), {})

    def test_map_export_contains_separate_systems_and_report(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        masts = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"],
                              "Latitude (geografische Breite)": latitude, "Longitude (geografische Länge)": longitude})
        maintenance = pd.DataFrame({"Objekt-ID im Quellsystem (EAM)": ["a", "b"], "Stammleitung": ["L", "L"],
                                    "Trasse": ["T", "T"], "Mastnummer": ["9", "10"]})
        lines = [{"name": "L1", "LTG": "S1", "LTH": "M9-M32", "LTH_TID": "101", "properties": {}, "profile": ""},
                 {"name": "L2", "LTG": "S2", "LTH": "M9-M32", "LTH_TID": "202", "properties": {}, "profile": ""}]
        model = {"lines": lines, "times": [], "profiles": {}, "beseilungsLegend": []}
        matches = {("T", 0, "A"): "S1", ("T", 0, "B"): "S2"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d._match_systems_to_segments", return_value=matches):
                with patch("apps.gpprofil.map_2d._prepare_model_line_payload", return_value=model):
                    result = create_mast_map(masts, path, maintenance=maintenance, open_browser=False, maplibre_only=True)
            html = result["preview_path"].read_text(encoding="utf-8")
            report = pd.read_csv(result["system_assignment_report"], sep=";", encoding="utf-8-sig", dtype=str)
        payload = json.loads(html.split('<script id="map-data" type="application/json">', 1)[1].split('</script>', 1)[0])
        self.assertEqual([feature["properties"]["model"] for feature in payload["data"]["systems"]["features"]], ["L1", "L2"])
        self.assertEqual(report["LTH_TID"].tolist(), ["101", "202"])
        self.assertEqual(report["Systemlage"].tolist(), ["A", "B"])

    def test_conflicting_system_points_block_assignment(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        routes = {"T": {"lat": list(latitude), "lon": list(longitude), "mast_numbers": ["1", "2"]}}
        systems = pd.DataFrame({
            "Kurzname (*)": ["L1", "L2"], "Systemlage (*)": ["System A", "System A"],
            "X-Koordinate": [400040, 400060], "Y-Koordinate": [5700005, 5700005],
            "Freileitung/Kabel": ["Freileitung", "Freileitung"],
        })
        ambiguous = set()
        matches = _match_systems_to_segments(routes, systems, ambiguous_keys=ambiguous)
        self.assertNotIn(("T", 0, "A"), matches)
        self.assertIn(("T", 0, "A"), ambiguous)
        _, layers = _maplibre_system_layers(routes, matches, ambiguous, [])
        self.assertEqual(layers["features"][0]["properties"]["status"], "Mehrdeutige Systemlage")

    def test_system_matching_includes_additional_system_sides(self):
        longitude, latitude = _COORDINATE_TRANSFORMER.transform([400000, 400100], [5700000, 5700000])
        routes = {"T": {"lat": list(latitude), "lon": list(longitude), "mast_numbers": ["1", "2"]}}
        systems = pd.DataFrame({"Kurzname (*)": ["L3"], "Systemlage (*)": ["System C"],
                                "X-Koordinate": [400050], "Y-Koordinate": [5700005], "Freileitung/Kabel": ["Freileitung"]})
        matches = _match_systems_to_segments(routes, systems)
        self.assertEqual(matches[("T", 0, "C")], "L3")
        combined, layers = _maplibre_system_layers(routes, matches, set(), [])
        self.assertEqual([feature["properties"]["side"] for feature in layers["features"]], ["A", "B", "C"])
        self.assertEqual([feature["properties"]["offset"] for feature in layers["features"]], [-6, 0, 6])
        self.assertTrue(combined["features"][0]["properties"]["has_extra_systems"])
        self.assertEqual(combined["features"][0]["properties"]["system_C"], "L3")

    def test_maplibre_keeps_two_systems_and_unknown_separate(self):
        routes = {"T": {"lat": [51, 51, 51], "lon": [13, 14, 15], "mast_numbers": ["9", "10", "11"]}}
        lines = [
            {"name": "L1", "LTG": "System 1", "LTH": "M9-M32", "LTH_TID": "123"},
            {"name": "L2", "LTG": "System 2", "LTH": "M9-M32", "LTH_TID": "456"},
        ]
        matches = {("T", 0, "A"): "System 1", ("T", 0, "B"): "System 2"}
        combined, systems = _maplibre_system_layers(routes, matches, set(), lines)
        self.assertEqual(len(combined["features"]), 2)
        self.assertEqual(len(systems["features"]), 4)
        self.assertEqual([feature["properties"]["model"] for feature in systems["features"]], ["L1", "L2", "", ""])
        self.assertEqual([feature["properties"]["offset"] for feature in systems["features"]], [-3, 3, -3, 3])
        self.assertEqual(systems["features"][0]["properties"]["lth_tid"], "123")
        self.assertEqual(combined["features"][0]["properties"]["model_B"], "L2")
        self.assertEqual(combined["features"][1]["properties"]["status_A"], "Keine Systemlage zugeordnet")

    def test_system_model_requires_unique_mast_interval(self):
        lines = [
            {"name": "L1", "LTG": "System 1", "LTH": "M1-M9"},
            {"name": "L2", "LTG": "System 1", "LTH": "M9-M32"},
            {"name": "L3", "LTG": "System 2", "LTH": "M1-M32"},
        ]
        self.assertEqual(_model_for_system("System 1", "9", "10", lines)["name"], "L2")
        self.assertEqual(_model_for_system("System 2", "9", "10", lines)["name"], "L3")
        self.assertIsNone(_model_for_system("System 1", "8", "10", lines))
        self.assertIsNone(_model_for_system("System 1", "9a", "10", lines))
        self.assertIsNone(_model_for_system("unknown", "9", "10", lines))
        self.assertIsNone(_model_for_system("System 2", "40", "41", lines))
        self.assertIsNone(_model_for_system("System 2", "9a", "10", lines))

    def test_system_interpolation_keeps_sides_and_disconnected_paths_separate(self):
        routes = {"T": {"lat": [51, 51, 51, 51, None, 52, 52], "lon": [13, 14, 15, 16, None, 17, 18]}}
        matches = {("T", 0, "A"): "L1", ("T", 2, "A"): "L1", ("T", 0, "B"): "L2", ("T", 5, "B"): "L2"}
        result = _interpolate_system_matches(routes, matches)
        self.assertEqual(result[("T", 1, "A")], "L1")
        self.assertNotIn(("T", 1, "B"), result)
        self.assertNotIn(("T", 3, "B"), result)
        self.assertEqual(result[("T", 5, "B")], "L2")
        self.assertNotIn(("T", 1, "A"), _interpolate_system_matches(routes, matches, {("T", 1, "A")}))

    def test_mast_source_workbook_reads_number_column(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "HS_Mast-HS_Stammdaten.xlsx"
            pd.DataFrame({"Nummer (*)": ["24A"], "X-Koordinate": [400000], "Y-Koordinate": [5700000]}).to_excel(path, index=False, startrow=9)
            source = load_source_workbook(path)
        self.assertEqual(source["data"]["Nummer (*)"].tolist(), ["24A"])

    def test_mast_numbers_fall_back_to_source_without_changing_routes(self):
        points = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["a", "b"],
            "Nummer (*)": ["alt-a", "b-42"],
            "_latitude": [51.0, 51.1], "_longitude": [13.0, 13.1],
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["a"],
            "Stammleitung": ["L"], "Trasse": ["T"], "Mastnummer": ["a-1"],
        })
        routes, _, labels, segment_count = _prepare_route_overlay(points, maintenance)
        self.assertEqual(labels, ["a-1", "b-42"])
        self.assertEqual(segment_count, 0)
        self.assertNotIn("b-42", routes["T"]["mast_points"])
        self.assertEqual(_prepare_route_overlay(points, None)[2], ["alt-a", "b-42"])

    def test_map_runner_uses_manually_selected_input_files(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            mast_path = project / "chosen_masts.xlsx"
            line_path = project / "chosen_lines.csv"
            mast_path.touch()
            line_path.touch()
            frame = pd.DataFrame({"value": [1]})
            with patch("apps.gpprofil.map_runner.load_source_workbook", return_value={"data": frame}) as workbook:
                with patch("apps.gpprofil.map_runner.pd.read_csv", return_value=frame) as read_csv:
                    with patch("apps.gpprofil.map_runner.create_mast_map", return_value={"displayed": 1}) as create:
                        run_map(project, open_browser=False, data_paths={"Masten": str(mast_path), "Leitungen 110": str(line_path)})
            workbook.assert_called_once_with(mast_path)
            read_csv.assert_called_once_with(line_path, sep=";", decimal=",", encoding="latin1")
            self.assertIs(create.call_args.kwargs["model_connections"], frame)
            self.assertTrue(create.call_args.kwargs["maplibre_only"])

    @unittest.skipUnless(os.name == "nt" and Path(os.environ.get("PROGRAMFILES", "C:/Program Files"), "Google/Chrome/Application/chrome.exe").is_file(), "Chrome is not installed")
    def test_maplibre_browser_controls_and_load_profiles(self):
        chrome = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            profile_files = _write_lazy_profiles(path, {"profile": [1.0, 2.0], "profile_b": [3.0, 4.0]})
            data = {
                "masts": {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [13.0, 51.0]}, "properties": {"id": "1", "number": "1", "details": "Mast", "Zustand_Fundament": "sk.0"}}]},
                "routes": {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[13.0, 51.0], [13.001, 51.001]]}, "properties": {"name": "T", "model_A": "L", "model_B": "L2", "system_A": "S1", "system_B": "S2", "system_C": "S3", "extra_sides": "C", "has_extra_systems": True, "mast_start": "1", "mast_end": "2", "plan_conductor": "Seil Plan", "plan_color": "#12ab34", "plan_bls": "", "plan_sources": "plan.dwg"}}]},
                "systems": {"type": "FeatureCollection", "features": [
                    {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[13.0, 51.0], [13.001, 51.001]]}, "properties": {"name": "T", "side": "A", "system": "S1", "model": "L", "offset": -6, "status": "Systempunkt zugeordnet"}},
                    {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[13.0, 51.0], [13.001, 51.001]]}, "properties": {"name": "T", "side": "B", "system": "S2", "model": "L2", "offset": 0, "status": "Systempunkt zugeordnet"}},
                    {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[13.0, 51.0], [13.001, 51.001]]}, "properties": {"name": "T", "side": "C", "system": "S3", "model": "", "offset": 6, "status": "Modellabschnitt nicht eindeutig"}},
                ]},
                "phases": {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": [[[13.0, 51.0], [13.001, 51.001]]]}, "properties": {"route": "T", "side": "A", "phase": "L1"}}]},
                "phaseLinks": {"type": "FeatureCollection", "features": []},
                "consensus": {"S3": {"candidate_count": 2, "properties": {"Trassierung": 40}}},
                "plan_conductors": [{"name": "Seil Plan", "color": "#12ab34"}],
                "model": {"lines": [{"name": "L", "profile": "profile", "properties": {"Izul_Last": 100.0, "Trassierung": 40}}, {"name": "L2", "profile": "profile_b", "properties": {"Izul_Last": 200.0, "Trassierung": 80}}], "times": ["t1", "t2"], "profileFiles": profile_files, "beseilungsLegend": []},
            }
            _write_maplibre_preview(path, data, [13.0, 51.0], 13)
            script_path = Path(directory) / "map_assets" / "mitnetz-maplibre.js"
            script = script_path.read_text(encoding="utf-8")
            style_start = script.index("    style: {")
            style_end = script.index("\n  });", style_start)
            offline_style = '    style: { version: 8, glyphs: "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf", sources: {}, layers: [] }'
            script = (script[:style_start] + offline_style + script[style_end:]).replace('  map.addControl(', '  window.__testMap = map;\n  map.addControl(', 1)
            script_path.write_text(script, encoding="utf-8")
            html = path.read_text(encoding="utf-8")
            probe = '''<script>
            window.addEventListener('error', event => { document.body.dataset.browserResult = 'error:' + event.message; });
            window.mitnetz3d.whenReady().then(async () => {
              const set = (id, value) => { const node = document.getElementById(id); node.value = value; node.dispatchEvent(new Event('change')); };
              set('mast-damage', 'Zustand_Fundament');
              if (document.getElementById('damage-legend').hidden) throw Error('Mastlegende fehlt');
              const map = window.__testMap;
              map.jumpTo({zoom: 8});
              if (map.getLayoutProperty('routes', 'visibility') !== 'visible' || map.getLayoutProperty('system-A', 'visibility') !== 'none') throw Error('Zusammengefasste Ansicht fehlt');
              set('line-color', 'Trassierung');
              const outer = JSON.stringify(map.getPaintProperty('route-system-a', 'line-color'));
              const inner = JSON.stringify(map.getPaintProperty('routes', 'line-color'));
              if (!outer.includes('model_A') || !inner.includes('model_B')) throw Error('Beide Systemfarben fehlen in der Übersicht');
              const systemColor = JSON.stringify(map.getPaintProperty('system-C', 'line-color'));
              if (!systemColor.includes('S3') || !systemColor.includes('#f1d400')) throw Error('Gemeinsamer Kennwert fehlt');
              set('line-color', 'beseilung');
              if (map.getLayoutProperty('route-plan-conductor', 'visibility') !== 'visible') throw Error('LF-Plan-Beseilung fehlt');
              if (!document.getElementById('line-legend').textContent.includes('Systemseite offen')) throw Error('LF-Plan-Herkunft fehlt');
              map.jumpTo({zoom: 12});
              if (map.getLayoutProperty('routes', 'visibility') !== 'none' || map.getLayoutProperty('route-system-a', 'visibility') !== 'none' || map.getLayoutProperty('system-A', 'visibility') !== 'visible' || map.getLayoutProperty('system-B', 'visibility') !== 'visible' || map.getLayoutProperty('system-C', 'visibility') !== 'visible') throw Error('Getrennte Systemansicht fehlt');
              set('route', 'T'); set('line-color', 'phases');
              if (document.getElementById('phase-controls').hidden) throw Error('Phasensteuerung fehlt');
              set('line-color', 'auslastung');
              await new Promise(resolve => setTimeout(resolve, 1000));
              if (document.getElementById('time-controls').hidden || document.getElementById('time-label').textContent !== 't1') throw Error('Lastgang fehlt');
              if (!window.__gpProfileData?.profile || !window.__gpProfileData?.profile_b) throw Error('Lastgänge beider Systeme fehlen');
              const time = document.getElementById('time'); time.value = '1'; time.dispatchEvent(new Event('input'));
              if (document.getElementById('time-label').textContent !== 't2') throw Error('Zeitsteuerung fehlt');
              document.getElementById('show-380').click();
              if (!document.getElementById('status-380').textContent.includes('OpenInfraMap')) throw Error('380-kV-Ebene fehlt');
              document.body.dataset.browserResult = 'ok';
            }).catch(error => { document.body.dataset.browserResult = 'error:' + error.message; });
            </script>'''
            path.write_text(html.replace("</body>", probe + "</body>"), encoding="utf-8")
            result = subprocess.run([
                str(chrome), "--headless=new", "--no-sandbox", "--enable-unsafe-swiftshader",
                "--use-gl=angle", "--use-angle=swiftshader", "--allow-file-access-from-files",
                f"--user-data-dir={Path(directory) / 'chrome'}", "--virtual-time-budget=30000",
                "--dump-dom", path.as_uri(),
            ], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('data-browser-result="ok"', result.stdout, result.stdout[-3000:])

    def test_maplibre_export_keeps_mast_labels_without_connected_segments(self):
        masts = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "Latitude (geografische Breite)": [51.0, 51.05],
            "Longitude (geografische Länge)": [13.0, 13.05],
        })
        maintenance = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["1", "2"],
            "Stammleitung": ["L", "L"], "Trasse": ["T", "T"], "Mastnummer": ["1", "2"],
        })
        with tempfile.TemporaryDirectory() as directory:
            result = create_mast_map(masts, Path(directory) / "map.html", maintenance=maintenance, open_browser=False, maplibre_only=True)
            preview = result["preview_path"].read_text(encoding="utf-8")
        payload = json.loads(preview.split('<script id="map-data" type="application/json">', 1)[1].split('</script>', 1)[0])
        self.assertEqual([feature["properties"]["number"] for feature in payload["data"]["masts"]["features"]], ["1", "2"])

    def test_map_launcher_starts_executable_from_project_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            executable = project / "apps" / "gpprofil" / "MitNetz.exe"
            executable.parent.mkdir(parents=True)
            executable.touch()
            with patch("apps.gpprofil.map_launcher.subprocess.Popen") as start:
                launch_map(project, {"Knoten 110": "andere.csv"})
            self.assertEqual(start.call_args.args, ([str(executable)],))
            self.assertEqual(start.call_args.kwargs["cwd"], str(project))
            self.assertEqual(json.loads(start.call_args.kwargs["env"]["GPPROFIL_DATA_PATHS"]), {"Knoten 110": "andere.csv"})

    def test_maplibre_only_skips_plotly_html_and_opens_maplibre(self):
        masts = pd.DataFrame({
            "Latitude (geografische Breite)": [51.0],
            "Longitude (geografische Länge)": [13.0],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.html"
            with patch("apps.gpprofil.map_2d.pio.to_html", side_effect=AssertionError("Plotly export is unnecessary")):
                with patch("apps.gpprofil.map_2d.webbrowser.open") as browser:
                    result = create_mast_map(masts, path, maplibre_only=True)
            self.assertTrue(result["preview_path"].is_file())
            self.assertFalse(path.exists())
            self.assertTrue(result["phase_assignment_report"].is_file())
            self.assertTrue(result["system_assignment_report"].is_file())
            browser.assert_called_once_with(result["preview_path"].resolve().as_uri())

    def test_maplibre_trace_keeps_model_assignment_and_disconnected_paths(self):
        trace = go.Scattermap(lat=[51.0, 51.1, None, 51.2, 51.3], lon=[13.0, 13.1, None, 13.2, 13.3])
        feature = _maplibre_trace_feature(trace, {"route": "T", "model": "L"})
        self.assertEqual(feature["properties"], {"route": "T", "model": "L"})
        self.assertEqual(feature["geometry"]["coordinates"], [
            [[13.0, 51.0], [13.1, 51.1]],
            [[13.2, 51.2], [13.3, 51.3]],
        ])

    def test_maplibre_preview_embeds_data_without_executing_html(self):
        points = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["mast-1"],
            "_latitude": [51.0],
            "_longitude": [13.0],
        })
        data = _maplibre_geojson(points, {}, ["&lt;/script&gt; detail"])
        data["masts"]["features"][0]["properties"]["id"] = "</script><script>bad()</script>"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preview.html"
            _write_maplibre_preview(path, data, [13.0, 51.0], 9.5)
            html = path.read_text(encoding="utf-8")
            self.assertTrue((Path(directory) / "preview_assets" / "maplibre-gl-5.6.1-LICENSE.txt").is_file())
            script = (Path(directory) / "preview_assets" / "mitnetz-maplibre-features.js").read_text(encoding="utf-8")
            self.assertIn('"text-font": ["Noto Sans Regular"]', script)
        self.assertIn("maplibre-gl", html)
        self.assertIn("\\u003c/script", html)
        self.assertNotIn("</script><script>bad()", html)

    def test_maplibre_geojson_keeps_masts_and_disconnected_route_parts(self):
        points = pd.DataFrame({
            "Objekt-ID im Quellsystem (EAM)": ["mast-1", "mast-2"],
            "_latitude": [51.0, 51.1],
            "_longitude": [13.0, 13.1],
        })
        routes = {"Trasse A": {
            "lat": [51.0, 51.1, None, 51.2, 51.3],
            "lon": [13.0, 13.1, None, 13.2, 13.3],
            "stammleitung": "Leitung A",
        }}

        data = _maplibre_geojson(points, routes, ["Erster Mast", "Zweiter Mast"])

        self.assertEqual(data["masts"]["features"][0]["geometry"]["coordinates"], [13.0, 51.0])
        self.assertEqual(data["masts"]["features"][0]["properties"]["id"], "mast-1")
        self.assertEqual(data["routes"]["features"][0]["geometry"]["type"], "MultiLineString")
        self.assertEqual(data["routes"]["features"][0]["geometry"]["coordinates"], [
            [[13.0, 51.0], [13.1, 51.1]],
            [[13.2, 51.2], [13.3, 51.3]],
        ])

    def test_load_profiles_are_stored_in_individual_sidecars(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "map.html"
            profiles = {"L1": [1.25, None, -2.0], "L2": [4.5]}
            files = _write_lazy_profiles(output_path, profiles)
            self.assertEqual(set(files), {"L1", "L2"})
            self.assertNotEqual(files["L1"], files["L2"])
            self.assertIn('[1.25,null,-2.0]', (Path(directory) / files["L1"]).read_text(encoding="utf-8"))
            self.assertEqual(files, _write_lazy_profiles(output_path, profiles))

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

    def test_confirmed_edge_is_not_duplicated_if_already_in_route(self):
        id_column = "Objekt-ID im Quellsystem (EAM)"
        points = pd.DataFrame({id_column: ["a", "b"], "_latitude": [51.0, 51.1], "_longitude": [14.0, 14.1]})
        maintenance = pd.DataFrame({id_column: ["a", "b"], "Stammleitung": ["L", "L"], "Mastnummer": ["68", "69"]})
        routes = {"T": {"lat": [51.0, 51.1, None], "lon": [14.0, 14.1, None], "mast_numbers": ["68", "69", None], "mast_points": {}, "segments": 1}}
        edges = [{"stammleitung": "L", "trasse": "T", "object_ids": ["a", "b"]}]
        _add_confirmed_route_edges(routes, points, maintenance, edges)
        self.assertEqual(routes["T"]["segments"], 1)
        self.assertEqual(routes["T"]["mast_numbers"], ["68", "69", None])

    def test_unverified_manual_edge_remains_unverified(self):
        id_column = "Objekt-ID im Quellsystem (EAM)"
        points = pd.DataFrame({id_column: ["a", "b"], "_latitude": [51.0, 51.1], "_longitude": [14.0, 14.1]})
        maintenance = pd.DataFrame({id_column: ["a", "b"], "Stammleitung": ["L", "L"], "Mastnummer": ["70B", "70C"]})
        routes = {"T": {"lat": [], "lon": [], "mast_numbers": [], "mast_points": {}, "segments": 0}}
        _add_confirmed_route_edges(routes, points, maintenance, [{"stammleitung": "L", "trasse": "T", "object_ids": ["a", "b"], "source": "Geometrie, ungeprueft"}])
        self.assertIn(("70b", "70c"), routes["T"]["inferred_edges"])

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
                    result = create_mast_map(masts, path, maintenance=maintenance, open_browser=False)
            html = path.read_text(encoding="utf-8")
            preview = result["preview_path"].read_text(encoding="utf-8")
            payload = json.loads(preview.split('<script id="map-data" type="application/json">', 1)[1].split('</script>', 1)[0])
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
        phases = payload["data"]["phases"]["features"]
        phase = next(feature for feature in phases if feature["properties"] == {"route": "T", "side": "A", "phase": "L1"})
        self.assertEqual(phase["geometry"]["coordinates"][0][0], [l1_system_a.lon[0], l1_system_a.lat[0]])
        self.assertEqual(len(payload["data"]["phaseLinks"]["features"]), 1)
        self.assertEqual(payload["data"]["masts"]["features"][0]["properties"]["number"], "1")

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
        lines = pd.DataFrame({"Start": ["Grs"], "Ziel": ["Rag"]})
        with tempfile.TemporaryDirectory() as directory:
            with patch("apps.gpprofil.map_2d.pio.to_html", wraps=pio.to_html) as render:
                create_mast_map(masts, Path(directory) / "map.html", knots380=knots, lines380=lines, open_browser=False)
            figure = render.call_args.args[0]
            traces = [trace for trace in figure.data if "(OSM)" in trace.name]
            self.assertEqual(len(traces), 2)
            self.assertTrue(all(trace.visible is False for trace in traces))
            self.assertTrue(all(len(trace.lat) == 0 and len(trace.lon) == 0 for trace in traces))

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
            self.assertTrue(result["preview_path"].is_file())
            self.assertIn('href="map_MapLibre.html"', html)
        self.assertEqual(result["system_segments"], 2)
        self.assertIn('let showL1 = true;', html)
        self.assertIn('let showL2 = true;', html)
        self.assertIn('let showL3 = true;', html)
        self.assertIn('id="show-l1" type="checkbox" checked', html)
        self.assertIn('id="show-l2" type="checkbox" checked', html)
        self.assertIn('id="show-l3" type="checkbox" checked', html)
        self.assertIn('id="basemap-select"', html)
        self.assertIn('380-kV-Netz (OSM)', html)
        self.assertIn('https://openinframap.org/map/power/{z}/{x}/{y}.pbf', html)
        self.assertIn('bounds: [9.7, 49.9, 15.2, 55.0]', html)
        self.assertIn("'source-layer': 'power_line'", html)
        self.assertNotIn('380-kV-Netz (Lokal geladen)', html)
        self.assertIn('value="imagery"', html)
        self.assertIn("'map.layers': layer ? [layer] : []", html)
        self.assertIn('function fitSelectedRoute(routeName)', html)
        self.assertIn('show110 && phaseMode && phaseActive && zoom >= 13', html)
        self.assertIn('Für diese Trasse sind keine Phasen zugeordnet.', html)
        self.assertIn('Phasen ab Zoomstufe 13 sichtbar.', html)
        self.assertIn('show110 && phaseMode && showPhaseLinks && zoom >= 13', html)
        self.assertIn('<option value="phases">Phasen (LFP)</option>', html)
        self.assertIn("property !== 'route' && property !== 'phases'", html)
        self.assertIn('class="phase-swatch" style="background:#ffff00"', html)
        self.assertIn('class="phase-swatch" style="background:#007f00"', html)
        self.assertIn('class="phase-swatch" style="background:#7c00a5"', html)
        self.assertIn('updateSystems();', html)
        self.assertIn('id="line-legend"', html)
        self.assertIn('function showAnnualProfile', html)
        self.assertIn("graph.on('plotly_click'", html)
        self.assertNotIn("graph.on('plotly_hover'", html)
        self.assertIn('modelLinePayload.profileFiles', html)
        self.assertNotIn('id="model-line-select"', html)
        self.assertIn('id="mast-damage-select"', html)
        self.assertIn("'marker.opacity': 1, 'marker.size': zoom < 9 ? 12 : 9", html)
        self.assertIn("'marker.opacity': 0.95, 'marker.size': 6", html)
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