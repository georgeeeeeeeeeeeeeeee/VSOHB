import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.gpprofil.dxf_phase_plan import read_phase_plan
from apps.gpprofil.phase_plan_catalog import (
    _drawing_date,
    _extract_mast_labels,
    _extract_conductor_rows,
    _extract_text_records,
    _conductor_review_rows,
    _read_missing_conductor_texts,
    _maintenance_routes,
    _phase_change_candidates,
    _phase_layouts_at_masts,
    _plan_name_key,
    _vertical_link_candidates,
    _vertical_link_rows,
    main,
)


class PhasePlanCatalogTests(unittest.TestCase):
    def test_single_route_numeric_plan_range_can_be_used_without_boundary_masts(self):
        plan = {"routes": [{"stammleitung": "L", "trasse": "T"}], "texts": [
            {"text": "100 - 120", "point_cad": [-25, 8.25]}, {"text": "LS:", "point_cad": [0, 10]},
            {"text": "2x3x150/25 Al/St", "point_cad": [10, 10]},
        ]}
        maintenance = [{"Stammleitung": "L", "Trasse": "T", "Mastnummer": "110"}]
        row = _conductor_review_rows({"plans": [plan]}, maintenance)[0]
        self.assertEqual(row["Status"], "kandidat_plan_mastbereich_ungeprueft")
        self.assertEqual(row["Trasse_Kandidat"], "T")
        plan["routes"].append({"stammleitung": "L", "trasse": "U"})
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "BL_und_trasse_nicht_eindeutig")

    def test_conductor_text_repairs_utf8_mojibake_but_keeps_raw_text(self):
        texts = [{"text": "LS:", "point_cad": [0, 0]},
                 {"text": "NA2YHCaY 3x1x300 mm\u00c2\u00b2 RM/25", "point_cad": [10, 0]}]
        candidate = _extract_conductor_rows(texts)[0]["candidates"][0]
        self.assertEqual(candidate["text"], "NA2YHCaY 3x1x300 mm\u00b2 RM/25")
        self.assertEqual(candidate["raw_text"], texts[1]["text"])

    def test_conductor_rows_deduplicate_only_identical_colocated_texts(self):
        texts = [{"text": "LS:", "point_cad": [0, 10], "handle": "L"},
                 {"text": "1 - 3", "point_cad": [-25, 8.25], "handle": "M1"},
                 {"text": "1 - 3", "point_cad": [-25, 8.25], "handle": "M2"},
                 {"text": "2x3x150/25 Al/St", "point_cad": [10, 10], "handle": "S1"},
                 {"text": "2x3x150/25 Al/St", "point_cad": [10, 10], "handle": "S2"}]
        row = _extract_conductor_rows(texts)[0]
        self.assertEqual(row["status"], "eindeutige_zeile_ungeprueft")
        self.assertEqual(row["candidates"][0]["handles"], ["S1", "S2"])
        self.assertEqual(row["mast_ranges"][0]["handles"], ["M1", "M2"])
        texts.append({"text": "2x3x240/40 Al/St", "point_cad": [10, 10], "handle": "S3"})
        self.assertEqual(_extract_conductor_rows(texts)[0]["status"], "mehrdeutig")

    def test_conductor_rows_include_additional_wire_and_cable_notations(self):
        texts = [
            {"text": "LS:", "point_cad": [0, 0]}, {"text": "2x3x265/35 TAL Stalum", "point_cad": [10, 0]},
            {"text": "LS:", "point_cad": [0, 10]}, {"text": "2x2x3x265/35 AlSt", "point_cad": [10, 10]},
            {"text": "LS:", "point_cad": [0, 20]}, {"text": "NA2YHCaY 3x1x300 mm² RM/25", "point_cad": [10, 20]},
            {"text": "LS:", "point_cad": [0, 30]}, {"text": "2x3x265/35 AL", "point_cad": [10, 30]},
            {"text": "LS:", "point_cad": [0, 40]}, {"text": "2x3x143/39 HACIN14SA", "point_cad": [10, 40]},
            {"text": "LS:", "point_cad": [0, 50]}, {"text": "2x3x2x264-AL1/34-ST1A", "point_cad": [10, 50]},
        ]
        rows = _extract_conductor_rows(texts)
        self.assertEqual([row["status"] for row in rows], ["eindeutige_zeile_ungeprueft"] * 6)
        self.assertEqual(rows[1]["candidates"][0]["text"], "2x2x3x265/35 AlSt")

    def test_conductor_review_matches_only_a_unique_named_portal(self):
        plan = {"routes": [{"stammleitung": "L", "trasse": "T"}], "texts": [
            {"text": "Portal - 1B", "point_cad": [-25, 8.25]},
            {"text": "LS:", "point_cad": [0, 10]},
            {"text": "2x3x150/25 Al/St", "point_cad": [10, 10]},
        ]}
        maintenance = [{"Stammleitung": "L", "Trasse": "T", "Mastnummer": "Grs Portal A"},
                       {"Stammleitung": "L", "Trasse": "T", "Mastnummer": "1B"}]
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "kandidat_ohne_BL_ungeprueft")
        maintenance.append({"Stammleitung": "L", "Trasse": "T", "Mastnummer": "Grs Portal B"})
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "BL_und_trasse_nicht_eindeutig")

    def test_conductor_review_can_match_unique_route_without_bl(self):
        plan = {"source_dwg": "A-B.dwg", "routes": [{"stammleitung": "A - B", "trasse": "T"}], "texts": [
            {"text": "111 - 114", "point_cad": [-25, 8.25]},
            {"text": "LS:", "point_cad": [0, 10]},
            {"text": "2x3x150/25 Al/St", "point_cad": [10, 10]},
        ]}
        maintenance = [{"Stammleitung": "A - B", "Trasse": "T", "Mastnummer": number} for number in ("111", "114")]
        row = _conductor_review_rows({"plans": [plan]}, maintenance)[0]
        self.assertEqual(row["Status"], "kandidat_ohne_BL_ungeprueft")
        self.assertEqual(row["Trasse_Kandidat"], "T")
        self.assertEqual(row["BL_Kandidat"], "")
        maintenance[0]["Bauleitnummer (**)"] = "1111"
        maintenance[1]["Bauleitnummer (**)"] = "2222"
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "kandidat_ohne_BL_ungeprueft")
        plan["routes"].append({"stammleitung": "A - B", "trasse": "U"})
        maintenance.extend({"Stammleitung": "A - B", "Trasse": "U", "Mastnummer": number} for number in ("111", "114"))
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "BL_und_trasse_nicht_eindeutig")

    @unittest.skipUnless(os.name == "nt" and (Path(__file__).parent / "apps/gpprofil/output/LFPlan_DXF/Grs-Kah-Rog-RogN-RogM-Gsd-Fo-Kat-Ndf_Stand 2026-07-22.dxf").is_file(), "Lokaler DXF-Testplan nicht verfügbar")
    def test_existing_plan_reads_two_distinct_conductor_ranges(self):
        path = Path(__file__).parent / "apps/gpprofil/output/LFPlan_DXF/Grs-Kah-Rog-RogN-RogM-Gsd-Fo-Kat-Ndf_Stand 2026-07-22.dxf"
        rows = _extract_conductor_rows(_extract_text_records(read_phase_plan(path)))
        values = {row["mast_ranges"][0]["text"]: row["candidates"][0]["text"] for row in rows
                  if len(row["mast_ranges"]) == 1 and len(row["candidates"]) == 1}
        self.assertEqual(values["111 - 114"], "2x3xACCC 154/28 (Helsinki)")
        self.assertEqual(values["114 - 116"], "2x3x240/40 Al/St")

    def test_missing_catalog_texts_are_read_from_existing_dxf(self):
        with tempfile.TemporaryDirectory() as directory:
            dxf = Path(directory) / "A-B.dxf"
            dxf.touch()
            catalog = {"plans": [{"source_dwg": "input/A-B.dwg", "texts": [], "dxf_path": ""}]}
            parsed = {"texts": [{"text": "LS:", "handle": "L", "geometry": {"type": "Point", "coordinates": [1, 2]}}]}
            with patch("apps.gpprofil.phase_plan_catalog.read_phase_plan", return_value=parsed) as read:
                self.assertEqual(_read_missing_conductor_texts(catalog, Path(directory)), [])
            read.assert_called_once_with(dxf)
            self.assertEqual(catalog["plans"][0]["texts"][0]["text"], "LS:")
            self.assertTrue(catalog["plans"][0]["dxf_path"].endswith("A-B.dxf"))

    def test_conductor_review_csv_uses_semicolons_and_is_not_overwritten(self):
        plan = {"plans": [{"source_dwg": "A-B.dwg", "dxf_path": "A-B.dxf", "routes": [{"stammleitung": "A - B", "trasse": "T"}], "texts": [
            {"text": "BL. 6960", "point_cad": [100, 100]}, {"text": "111 - 114", "point_cad": [-25, 8.25]},
            {"text": "LS:", "point_cad": [0, 10]}, {"text": "2x3x150/25 Al/St", "point_cad": [10, 10]},
        ]}]}
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            catalog, maintenance, output = directory / "catalog.json", directory / "maintenance.csv", directory / "review.csv"
            catalog.write_text(json.dumps(plan), encoding="utf-8")
            maintenance.write_text("Stammleitung;Trasse;Mastnummer;Bauleitnummer (**)\nA - B;T;111;6960\nA - B;T;114;6960\n", encoding="latin1")
            args = ["phase_plan_catalog", "--beseilung-katalog", str(catalog), "--beseilung-ausgabe", str(output), "--instandhaltung", str(maintenance)]
            with patch("sys.argv", args), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(), 0)
                with self.assertRaises(FileExistsError):
                    main()
            with output.open(encoding="utf-8-sig", newline="") as source:
                rows = list(csv.DictReader(source, delimiter=";"))
            self.assertEqual(rows[0]["BL_Kandidat"], "6960")
            self.assertEqual(rows[0]["Status"], "kandidat_ungeprueft")

    def test_conductor_review_requires_matching_bl_and_unique_route(self):
        plan = {"source_dwg": "A-B.dwg", "dxf_path": "A-B.dxf", "routes": [{"stammleitung": "A - B", "trasse": "T"}], "texts": [
            {"text": "BL. 6960", "point_cad": [100, 100], "handle": "B"},
            {"text": "111 - 114", "point_cad": [-25, 8.25], "handle": "M"},
            {"text": "LS:", "point_cad": [0, 10], "handle": "L"},
            {"text": "2x3xACCC 154/28 (Helsinki)", "point_cad": [10, 10], "handle": "S"},
        ]}
        maintenance = [{"Stammleitung": "A - B", "Trasse": "T", "Mastnummer": number, "Bauleitnummer (**)": "6960"} for number in ("111", "114")]
        rows = _conductor_review_rows({"plans": [plan]}, maintenance)
        self.assertEqual(rows[0]["Status"], "kandidat_ungeprueft")
        self.assertEqual((rows[0]["BL_Kandidat"], rows[0]["Trasse_Kandidat"]), ("6960", "T"))
        self.assertEqual(rows[0]["Leiterseil_Text"], "2x3xACCC 154/28 (Helsinki)")
        maintenance[1]["Bauleitnummer (**)"] = "6961"
        self.assertEqual(_conductor_review_rows({"plans": [plan]}, maintenance)[0]["Status"], "BL_und_trasse_nicht_eindeutig")
        maintenance[0]["Bauleitnummer (**)"] = "7000"
        maintenance[1]["Bauleitnummer (**)"] = "7000"
        row = _conductor_review_rows({"plans": [plan]}, maintenance)[0]
        self.assertEqual(row["Status"], "kandidat_ohne_BL_ungeprueft")
        self.assertEqual(row["BL_Kandidat"], "")
        maintenance[0]["Bauleitnummer (**)"] = "6960"
        maintenance[1]["Bauleitnummer (**)"] = "6960"
        plan["routes"].append({"stammleitung": "A - B", "trasse": "U"})
        maintenance.extend({"Stammleitung": "A - B", "Trasse": "U", "Mastnummer": number, "Bauleitnummer (**)": "6960"} for number in ("111", "114"))
        ambiguous = _conductor_review_rows({"plans": [plan]}, maintenance)[0]
        self.assertEqual(ambiguous["Status"], "BL_und_trasse_nicht_eindeutig")
        self.assertEqual(ambiguous["Trasse_Kandidat"], "")

    def test_conductor_review_extracts_bl_numbers_from_supported_notations(self):
        plan = {"texts": [{"text": "BL6990"}, {"text": "BL. 6960"}, {"text": "Mast 1 (BL-Nr. 7010, 7020)"},
                          {"text": "LS:", "point_cad": [0, 0]}, {"text": "2x3x150/25 Al/St", "point_cad": [10, 0]}]}
        row = _conductor_review_rows({"plans": [plan]}, [])[0]
        self.assertEqual(row["BL_im_Plan"], "6960, 6990, 7010, 7020")

    def test_conductor_rows_do_not_mix_earth_wire_or_ambiguous_values(self):
        texts = [
            {"text": "LS:", "point_cad": [0, 10], "handle": "L"},
            {"text": "2x3x150/25 Al/St", "point_cad": [10, 10], "handle": "S"},
            {"text": "111 - 114", "point_cad": [-25, 8.25], "handle": "M"},
            {"text": "6926 / JB", "point_cad": [-25, 4.75], "handle": "T"},
            {"text": "ES:", "point_cad": [0, 6.5], "handle": "E"},
            {"text": "1x50/30 Al/St", "point_cad": [10, 6.5], "handle": "W"},
            {"text": "LS:", "point_cad": [0, 20], "handle": "L2"},
            {"text": "3x240/40 Al/St", "point_cad": [10, 20], "handle": "S2"},
            {"text": "3x265/35 Al/St", "point_cad": [30, 20], "handle": "S3"},
        ]
        rows = _extract_conductor_rows(texts)
        self.assertEqual(rows[0]["status"], "eindeutige_zeile_ungeprueft")
        self.assertEqual([item["text"] for item in rows[0]["candidates"]], ["2x3x150/25 Al/St"])
        self.assertEqual([(item["start"], item["end"]) for item in rows[0]["mast_ranges"]], [("111", "114")])
        self.assertEqual(rows[1]["status"], "mehrdeutig")
        self.assertEqual(len(rows[1]["candidates"]), 2)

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