import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import config
from plots.plot_ebenenmodell_einspeisungen import plot_ebenenmodell_einspeisungen
from plots.plot_ebenenmodell_zeitstrahl import plot_ebenenmodell_zeitstrahl


class HtmlExportTests(unittest.TestCase):
    def input_data(self):
        input_dir = Path(__file__).parent / "apps" / "gpprofil" / "input"

        def read_csv(name, **kwargs):
            return pd.read_csv(input_dir / name, sep=";", decimal=",", encoding="latin1", **kwargs)

        return [
            read_csv("Knotenpunkte110.csv"),
            read_csv("Leitungen110.csv"),
            read_csv("Knotenpunkte380.csv"),
            read_csv("Leitungen380.csv"),
            read_csv("LtgDaten_HS-Netz_260720.csv"),
            read_csv("Lastgaenge2025.csv", header=[0, 1], nrows=20),
            read_csv("UWListe.csv"),
        ]

    def test_einspeisungen_opens_finished_html_once(self):
        args = self.input_data()
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            opened = []

            def open_browser(url):
                html_path = output_dir / "HTML" / "Ebenenmodell.html"
                self.assertEqual(url, html_path.resolve().as_uri())
                self.assertIn('id="splitter"', html_path.read_text(encoding="utf-8"))
                opened.append(url)
                return True

            with patch.object(config, "GPROFIL_OUTPUT_DIR", output_dir), patch("webbrowser.open", side_effect=open_browser), patch("plotly.basedatatypes.BaseFigure.show", side_effect=AssertionError("Unexpected Plotly display")):
                plot_ebenenmodell_einspeisungen(*args)

            self.assertEqual(len(opened), 1)

    def test_zeitstrahl_and_energy_balance_are_created(self):
        args = self.input_data()
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            with patch.object(config, "GPROFIL_OUTPUT_DIR", output_dir), patch("webbrowser.open") as browser:
                plot_ebenenmodell_zeitstrahl(*args)
            html_path = output_dir / "HTML" / "Ebenenmodell_Zeitstrahl.html"
            self.assertTrue(html_path.is_file())
            html = html_path.read_text(encoding="utf-8")
            self.assertIn("ladeAnimationsdaten", html)
            self.assertNotIn("inf %", html)
            self.assertTrue((output_dir / "HTML" / "Energie_Bilanzen.html").is_file())
            browser.assert_called_once_with(str(html_path.resolve()))


if __name__ == "__main__":
    unittest.main()