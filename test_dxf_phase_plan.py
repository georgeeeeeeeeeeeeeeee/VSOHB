from collections import Counter
import contextlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.gpprofil.dxf_phase_plan import _connection_marker, main, read_phase_plan


SAMPLE = Path(__file__).parent / "apps" / "gpprofil" / "output" / "LFPlan_DXF" / "JeN-ElsN-Els-Je_Stand 2024-10-24.dxf"
BRANCH_SAMPLE = Path(__file__).parent / "apps" / "gpprofil" / "output" / "LFPlan_DXF" / "Ndf-CotH-CotO_Stand 2025-02-10.dxf"


class DxfPhasePlanTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and BRANCH_SAMPLE.is_file(), "Lokaler DXF-Testplan nicht verfügbar")
    def test_reads_branch_markers_on_phase_layers(self):
        plan = read_phase_plan(BRANCH_SAMPLE)
        markers = {item["handle"]: item for item in plan["connection_markers"]}
        for handle in ("3F4", "3F5", "3F6", "402", "403", "404"):
            self.assertEqual(markers[handle]["kind"], "circle")
            self.assertIn(markers[handle]["phase"], {"L1", "L2", "L3"})

    def test_connection_marker_recognizes_points_and_closed_circles(self):
        point = _connection_marker({"type": "Point", "coordinates": [4.0, 7.0, 0.0]})
        circle_coordinates = [
            [10 + 2 * math.cos(index * math.tau / 16),
             20 + 2 * math.sin(index * math.tau / 16)]
            for index in range(17)
        ]
        circle = _connection_marker({"type": "LineString", "coordinates": circle_coordinates})

        self.assertEqual(point, {"kind": "point", "center": [4.0, 7.0], "radius": 0.0})
        self.assertIsNotNone(circle)
        self.assertEqual(circle["kind"], "circle")
        self.assertAlmostEqual(circle["radius"], 2.0, places=6)

    def test_missing_dxf_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "DXF-Datei nicht gefunden"):
            read_phase_plan(Path("nicht_vorhanden.dxf"))

    @unittest.skipUnless(os.name == "nt" and SAMPLE.is_file(), "Lokaler DXF-Testplan nicht verfügbar")
    def test_existing_plan_preserves_phase_layers_and_text(self):
        plan = read_phase_plan(SAMPLE)
        counts = Counter(item["phase"] for item in plan["phase_lines"])
        self.assertEqual(counts, {"L1": 16, "L2": 16, "L3": 16})
        self.assertTrue(all(item["geometry"] and item["style"] for item in plan["phase_lines"]))
        texts = [item["text"] for item in plan["texts"]]
        self.assertTrue(any("L1 L2 L3" in text for text in texts))
        self.assertTrue(any("L3 L2 L1" in text for text in texts))

    @unittest.skipUnless(os.name == "nt" and SAMPLE.is_file(), "Lokaler DXF-Testplan nicht verfügbar")
    def test_json_export_marks_coordinates_unverified_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "plan.json"
            with patch("sys.argv", ["dxf_phase_plan", str(SAMPLE), "--json", str(target)]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(), 0)
                    with self.assertRaises(FileExistsError):
                        main()
            plan = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(plan["coordinate_system"], "dxf_native_unverified")
            self.assertEqual(len(plan["phase_lines"]), 48)


if __name__ == "__main__":
    unittest.main()