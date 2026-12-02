import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import plotly.io as pio

from apps.gpprofil.map_2d import _COORDINATE_TRANSFORMER, create_mast_map


class MapTests(unittest.TestCase):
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

    def test_unverified_systems_are_off_by_default(self):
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
            result = create_mast_map(masts, path, maintenance=maintenance, systems=systems, open_browser=False)
            html = path.read_text(encoding="utf-8")
        self.assertEqual(result["system_segments"], 2)
        self.assertIn('let showL1 = false;', html)
        self.assertIn('let showL2 = false;', html)
        self.assertIn('let showL3 = false;', html)
        self.assertIn('Plotly.restyle(graph, {visible: visibility, lat: latitudes, lon: longitudes}, indices)', html)


if __name__ == "__main__":
    unittest.main()