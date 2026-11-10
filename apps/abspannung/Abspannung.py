# Abspannung.py
# GProfi-Integration: separater 3D-VTK-Viewer + separater 2D-Lageplan

from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import ttk, messagebox

_VIEWER_PROCESS = None
_PLAN_PROCESS = None


def _start_process(filename, title):
    global _VIEWER_PROCESS, _PLAN_PROCESS

    script = Path(__file__).with_name(filename)

    if not script.exists():
        messagebox.showerror(
            title,
            f"Datei nicht gefunden:\n\n{script}"
        )
        return

    process_var = "_VIEWER_PROCESS" if "VTK" in filename else "_PLAN_PROCESS"

    if process_var == "_VIEWER_PROCESS":
        process = _VIEWER_PROCESS
    else:
        process = _PLAN_PROCESS

    # Bereits geöffnetes Fenster nicht nochmals starten
    if process is not None and process.poll() is None:
        return

    process = subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(script.parent),
    )

    if process_var == "_VIEWER_PROCESS":
        _VIEWER_PROCESS = process
    else:
        _PLAN_PROCESS = process


def _start_3d():
    _start_process(
        "Abspannung_VTK_viewer.py",
        "3D-Abspannung"
    )


def _start_2d():
    _start_process(
        "Abspannung_Plan_EPSG25833.py",
        "2D-Lageplan"
    )


def create_abspannung(parent):
    """Erzeugt den Abspannung-Tab mit 3D- und 2D-Buttons."""

    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)

    header = ttk.Frame(frame)
    header.pack(fill="x", padx=12, pady=10)

    ttk.Label(
        header,
        text="Abspannung – M17 bis M22",
        font=("Segoe UI", 12, "bold"),
    ).pack(side="left")

    buttons = ttk.Frame(header)
    buttons.pack(side="right")

    ttk.Button(
        buttons,
        text="3D-Abspannung öffnen",
        command=_start_3d,
    ).pack(side="left", padx=(0, 6))

    ttk.Button(
        buttons,
        text="2D-Lageplan öffnen",
        command=_start_2d,
    ).pack(side="left")

    ttk.Label(
        frame,
        text=(
            "3D: DOP + DGM1 + Masten + Leiterseile + M19-Bodenabspannung    "
            "|    2D: EPSG:25833 + Mastkoordinaten + Leitungswinkel"
        ),
    ).pack(anchor="w", padx=12, pady=(0, 10))

    return frame
