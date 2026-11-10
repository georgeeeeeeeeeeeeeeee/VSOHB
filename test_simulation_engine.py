"""Kleine Regressionstests für den Python-Simulationskern.
Ausführen im Projektordner: python -m unittest test_simulation_engine.py
"""
import unittest
import numpy as np
import pandas as pd
from apps.simulation.Simulation import Component, Connection, SimulationEngine

class SimulationEngineTests(unittest.TestCase):
    def make_engine(self, n=24):
        e = SimulationEngine()
        e.inputs = pd.DataFrame({
            'Stunde': np.arange(1, n + 1),
            'Bedarf': np.full(n, 100.0),
            'T_aussen': np.full(n, 5.0),
            'Solarstrahlung': np.zeros(n),
            'T_Quelle_Geothermie': np.full(n, 10.0),
            'T_Ziel_Netz': np.full(n, 55.0),
            'T_Rueck_Netz': np.full(n, 35.0),
        })
        e.components = [
            Component('Quelle_Luft', 'Quelle', True, 1, p_max_out=1000, m_dot_nom=20, t_max_out=10),
            Component('WP1', 'WP', True, 1, p_max_out=1000, m_dot_nom=20, t_max_out=60),
            Component('Verbraucher', 'Verbraucher', True, 1, p_max_out=1000, m_dot_nom=20, t_max_out=60),
        ]
        e.connections = [
            Connection('V1', 'Quelle_Luft', 'VL', 'WP1', 'SRC_VL'),
            Connection('V2', 'WP1', 'SNK_VL', 'Verbraucher', 'VL'),
        ]
        return e

    def test_heat_pump_supplies_demand(self):
        e = self.make_engine()
        r = e.run()
        self.assertEqual(len(r), 24)
        self.assertTrue((r['WP_P [kW]'] > 0).all())
        self.assertTrue((r['Bedarf_offen [kW]'] < 1e-6).all())
        self.assertTrue((r['WP_Strom [kW]'] > 0).all())
        self.assertTrue((r['COP [-]'] > 1).all())

    def test_electrical_and_heat_balance(self):
        e = self.make_engine(1)
        r = e.run().iloc[0]
        self.assertAlmostEqual(r['WP_P [kW]'], r['WP_Strom [kW]'] * r['COP [-]'], places=5)
        self.assertAlmostEqual(r['Bedarf_gedeckt [kW]'] + r['Bedarf_offen [kW]'], r['Bedarf_original'], places=5)

    def test_no_excel_workbook_needed(self):
        e = self.make_engine(2)
        e.run()
        self.assertFalse(e.results.empty)
        self.assertIn('WP_P [kW]', e.results.columns)
        self.assertFalse(e.port_results.empty)

if __name__ == '__main__':
    unittest.main(verbosity=2)
