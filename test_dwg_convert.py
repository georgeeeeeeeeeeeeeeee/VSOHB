import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.gpprofil.dwg_convert import export_model_to_dxf


@unittest.skipUnless(os.name == "nt", "progeCAD export requires Windows")
class DwgConvertTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.source = self.folder / "input.dwg"
        self.source.write_bytes(b"original drawing")
        self.destination = self.folder / "output.dxf"

    def test_existing_destination_is_not_overwritten(self):
        self.destination.write_bytes(b"existing data")
        with patch("apps.gpprofil.dwg_convert.subprocess.run") as run:
            with self.assertRaises(FileExistsError):
                export_model_to_dxf(self.source, self.destination)
        run.assert_not_called()
        self.assertEqual(self.destination.read_bytes(), b"existing data")

    def test_exports_from_a_temporary_copy(self):
        def fake_export(arguments, **kwargs):
            self.assertNotEqual(Path(arguments[-2]), self.source)
            self.assertEqual(Path(arguments[-2]).read_bytes(), self.source.read_bytes())
            Path(arguments[-1]).write_bytes(b"exported drawing")
            return subprocess.CompletedProcess(arguments, 0, stdout=b"Export OK", stderr=b"")

        with patch("apps.gpprofil.dwg_convert.subprocess.run", side_effect=fake_export):
            self.assertEqual(export_model_to_dxf(self.source, self.destination), "Export OK")
        self.assertEqual(self.source.read_bytes(), b"original drawing")
        self.assertEqual(self.destination.read_bytes(), b"exported drawing")

    def test_timeout_triggers_targeted_cleanup(self):
        def fake_run(arguments, **kwargs):
            if arguments[2].endswith("dwg_model_export.vbs"):
                raise subprocess.TimeoutExpired(arguments, 1)
            return subprocess.CompletedProcess(arguments, 0, stdout=b"", stderr=b"")

        with patch("apps.gpprofil.dwg_convert.subprocess.run", side_effect=fake_run) as run:
            with self.assertRaisesRegex(RuntimeError, "Testzeichnung wurde geschlossen"):
                export_model_to_dxf(self.source, self.destination, timeout=1)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(run.call_args.args[0][2].endswith("dwg_model_cleanup.vbs"))
        self.assertFalse(self.destination.exists())


if __name__ == "__main__":
    unittest.main()