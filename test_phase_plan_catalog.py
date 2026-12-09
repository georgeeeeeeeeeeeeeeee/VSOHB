import tempfile
import unittest
from pathlib import Path

from apps.gpprofil.phase_plan_catalog import (
    _drawing_date,
    _extract_mast_labels,
    _maintenance_routes,
    _phase_change_candidates,
    _phase_layouts_at_masts,
    _plan_name_key,
    _vertical_link_candidates,
    _vertical_link_rows,
)


class PhasePlanCatalogTests(unittest.TestCase):
    def test_vertical_link_report_retains_unassigned_phase_marker(self):
        rows = _vertical_link_rows({"plans": [{"source_dwg": "L.dwg", "vertical_link_candidates": [{"phase": "L2", "handle": "C", "point_cad": [1, 2], "status": "unassigned_marker"}]}]})
        self.assertEqual(rows[0]["phase"], "L2")
        self.assertEqual(rows[0]["source_handle"], "C")
        self.assertEqual(rows[0]["status"], "unassigned_marker")

    def test_plan_date_and_stem_are_parsed(self):
        filename = "Ndf-CotH-CotO_Stand 2025-02-10.dwg"

        self.assertEqual(_drawing_date(filename), "2025-02-10")
        self.assertEqual(_plan_name_key(filename), "ndfcothcoto")

    def test_split_mast_label_joins_nearby_number_text(self):
        labels = _extract_mast_labels([
            {"text": "M.Nr.", "point_cad": [10.0, 0.0], "handle": "A"},
            {"text": "15b", "point_cad": [11.0, 1.0], "handle": "B"},
        ])

        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0]["mast_number"], "15b")
        self.assertEqual(labels[0]["method"], "nearby_number_text")

    def test_mast_labels_accept_named_and_prefixed_numbers(self):
        labels = _extract_mast_labels([
            {"text": "M.Nr.", "point_cad": [10.0, 0.0], "handle": "A"},
            {"text": "CotHa I", "point_cad": [11.0, 1.0], "handle": "B"},
            {"text": "M.Nr. P15", "point_cad": [50.0, 0.0], "handle": "C"},
            {"text": "M.Nr. 16L", "point_cad": [100.0, 0.0], "handle": "D"},
        ])
        self.assertEqual([label["mast_number"] for label in labels], ["CotHa I", "P15", "16L"])

    def test_maintenance_route_is_matched_and_masts_are_ordered(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "maintenance.csv"
            source.write_text(
                "Stammleitung;Trasse;Mastnummer\n"
                "Ndf - CotH - CotO;Neuendorf - Cottbus/Ost;10\n"
                "Ndf - CotH - CotO;Neuendorf - Cottbus/Ost;2\n"
                "Ndf - CotH - CotO;Neuendorf - Cottbus/Ost;15a\n"
                "Anderer Zug;Andere Trasse;1\n",
                encoding="latin1",
            )

            routes = _maintenance_routes(source, "Ndf-CotH-CotO_Stand 2025-02-10.dwg")

        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["mast_numbers"], ["2", "10", "15a"])

    def test_intermediate_uws_may_be_missing_but_ambiguous_routes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "maintenance.csv"
            source.write_text("Stammleitung;Trasse;Mastnummer\nA - C - D;T;1\n", encoding="latin1")
            self.assertEqual(_maintenance_routes(source, "A-B-C-D_Stand 2025-02-10.dwg")[0]["trasse"], "T")
            source.write_text("Stammleitung;Trasse;Mastnummer\nA - C - D;T;1\nA - B - D;U;2\n", encoding="latin1")
            self.assertEqual(_maintenance_routes(source, "A-B-C-D_Stand 2025-02-10.dwg"), [])

    def test_phase_intersections_are_stored_as_candidates_near_mast(self):
        phase_lines = [
            {
                "phase": "L1",
                "handle": "A",
                "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
            },
            {
                "phase": "L2",
                "handle": "B",
                "geometry": {"type": "LineString", "coordinates": [[5, -5], [5, 5]]},
            },
            {
                "phase": "L3",
                "handle": "C",
                "geometry": {"type": "LineString", "coordinates": [[0, 1], [10, 1]]},
            },
        ]
        mast_labels = [{"mast_number": "15", "point_cad": [5, 0]}]

        candidates = _phase_change_candidates(phase_lines, mast_labels)

        self.assertEqual(len(candidates), 2)
        self.assertTrue(all(item["mast_number_candidate"] == "15" for item in candidates))
        self.assertTrue(all(item["status"] == "candidate_near_mast" for item in candidates))

    def test_phase_layout_is_read_from_mast_cross_section(self):
        phase_lines = [
            {"phase": "L1", "geometry": {"type": "LineString", "coordinates": [[10, -5], [20, -5]]}},
            {"phase": "L2", "geometry": {"type": "LineString", "coordinates": [[10, 0], [20, 0]]}},
            {"phase": "L3", "geometry": {"type": "LineString", "coordinates": [[10, 5], [20, 5]]}},
        ]
        mast_labels = [
            {"mast_number": "9", "point_cad": [-10, 0]},
            {"mast_number": "10", "point_cad": [0, 0]},
            {"mast_number": "11", "point_cad": [10, 0]},
        ]

        layouts = _phase_layouts_at_masts(phase_lines, mast_labels)

        mast_layout = next(item for item in layouts if item["mast_number"] == "10")
        self.assertEqual(mast_layout["system_groups"][0]["phase_order"], ["L1", "L2", "L3"])
        self.assertEqual(mast_layout["system_groups"][0]["station_shift_cad"], 10)

    def test_six_parallel_conductors_are_not_reused_in_multiple_systems(self):
        phases = ["L1", "L2", "L3", "L1", "L2", "L3"]
        phase_lines = [
            {"phase": phase, "geometry": {"type": "LineString", "coordinates": [[0, position], [20, position]]}}
            for phase, position in zip(phases, [-15, -10, -5, 0, 5, 10])
        ]
        labels = [{"mast_number": "1", "point_cad": [0, 0]}, {"mast_number": "2", "point_cad": [20, 0]}]
        layout = _phase_layouts_at_masts(phase_lines, labels)[0]
        self.assertEqual(len(layout["system_groups"]), 2)
        self.assertEqual([group["phase_order"] for group in layout["system_groups"]], [["L1", "L2", "L3"], ["L1", "L2", "L3"]])
        self.assertEqual([group["station_shift_cad"] for group in layout["system_groups"]], [0, 0])

    def test_single_branch_mast_does_not_infer_direction_from_line_drawing_order(self):
        phase_lines = [
            {"phase": "L1", "geometry": {"type": "LineString", "coordinates": [[30, -5], [60, -5]]}},
            {"phase": "L2", "geometry": {"type": "LineString", "coordinates": [[30, 0], [60, 0]]}},
            {"phase": "L3", "geometry": {"type": "LineString", "coordinates": [[30, 5], [60, 5]]}},
        ]

        labels = [{"mast_number": "15b", "point_cad": [0, 0]}]
        self.assertEqual(_phase_layouts_at_masts(phase_lines, labels), [])
        for line in phase_lines:
            line["geometry"]["coordinates"].reverse()
        self.assertEqual(_phase_layouts_at_masts(phase_lines, labels), [])

    def test_point_near_two_phases_is_vertical_link_candidate(self):
        phase_lines = [
            {"phase": "L1", "handle": "A", "geometry": {"type": "LineString", "coordinates": [[-5, 0], [5, 0]]}},
            {"phase": "L2", "handle": "B", "geometry": {"type": "LineString", "coordinates": [[0, -5], [0, 5]]}},
        ]
        marker = {"kind": "point", "layer": "VOLLINIE", "handle": "C", "center": [0, 0]}
        mast_labels = [{"mast_number": "10", "point_cad": [0, 0]}]

        links = _vertical_link_candidates([marker], phase_lines, mast_labels)

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["mast_number_candidate"], "10")
        self.assertEqual(links[0]["status"], "vertical_link_candidate")

    def test_marker_connecting_two_lines_of_same_phase_is_a_candidate(self):
        phase_lines = [
            {"phase": "L1", "handle": "A", "geometry": {"type": "LineString", "coordinates": [[-5, 0], [5, 0]]}},
            {"phase": "L1", "handle": "B", "geometry": {"type": "LineString", "coordinates": [[0, -5], [0, 5]]}},
            {"phase": "L3", "handle": "D", "geometry": {"type": "LineString", "coordinates": [[-5, 1], [5, 1]]}},
        ]
        marker = {"kind": "circle", "layer": "PHASE-L1", "handle": "C", "center": [0, 0], "phase": "L1"}
        links = _vertical_link_candidates([marker], phase_lines, [{"mast_number": "10", "point_cad": [0, 0]}])
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["nearby_phases"], [{"phase": "L1", "source_handles": ["A", "B"]}])
        self.assertEqual(links[0]["status"], "unassigned_marker")

    def test_phase_marker_is_retained_without_nearby_lines_or_mast(self):
        marker = {"kind": "point", "layer": "PHASE-L2", "handle": "C", "center": [0, 0], "phase": "L2"}
        links = _vertical_link_candidates([marker], [], [])
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["phase"], "L2")
        self.assertEqual(links[0]["status"], "unassigned_marker")


if __name__ == "__main__":
    unittest.main()