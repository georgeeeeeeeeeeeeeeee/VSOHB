# config.py
# Zentrale Konstanten & Styling
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
GPROFIL_ASSETS_DIR = PROJECT_DIR / "apps" / "gpprofil" / "assets"
GPROFIL_OUTPUT_DIR = PROJECT_DIR / "apps" / "gpprofil" / "output"

BG = "#1e1e1e"
BTN = "#333333"
FG = "white"
OK = "#00ff88"
ERR = "#ff5555"

G_CONST = 9.81
TRAVERSE_OFFSET = 1.25

SYSTEM_OFFSETS = [-4.0, 4.0]
SEIL_ABSTAENDE = [2.7, 6.2, 9.7]
