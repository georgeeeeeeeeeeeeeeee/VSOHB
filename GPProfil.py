# ======================================================
# GPProfil.py
# ======================================================

import tkinter as tk
from tkinter import filedialog, ttk, messagebox
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D  # noqa
from PIL import Image, ImageTk
from datetime import datetime
from matplotlib.animation import FuncAnimation

import os
import subprocess
import sys
from pathlib import Path
from config import *
from apps.gpprofil.source_data import load_source_workbook
from apps.gpprofil.map_launcher import launch_map
from apps.gpprofil.dauerstrom_launcher import launch_dauerstrom
from geometry.directions import traverse_direction, norm
from plots.plot_2d_xy import plot_2d_xy
from plots.plot_profile_xz import plot_profile_xz
from plots.plot_3d_section import plot_3d_section
from plots.plot_mast_3d import plot_mast_3d
from plots.plot_schaden import plot_schaden
from plots.plot_alter import plot_alter
from plots.plot_alter_hist import plot_alter_hist
from plots.plot_schaden_hist import plot_schaden_hist
from plots.plot_heatmap_alter_schaden import plot_heatmap_alter_schaden
from plots.plot_leitungssysteme import plot_leitungssysteme
from plots.plot_knoten import plot_knoten
from plots.plot_knoten_ampacity_pronet import plot_knoten_ampacity_pronet
from plots.plot_knoten_ampacity_differenz_pronet import plot_knoten_ampacity_differenz_pronet
from plots.plot_knoten_beseilung import plot_knoten_beseilung
from plots.plot_knoten_auslastung1 import plot_knoten_auslastung1
from plots.plot_knoten_auslastung2 import plot_knoten_auslastung2
from plots.plot_knoten_symbolkarte import plot_knoten_symbolkarte
from plots.plot_ebenenmodell import plot_ebenenmodell
from plots.plot_ebenenmodell_einspeisungen import plot_ebenenmodell_einspeisungen
from plots.plot_ebenenmodell_zeitstrahl import plot_ebenenmodell_zeitstrahl
from plots.plot_ebenenmodell_netzparameter import plot_ebenenmodell_netzparameter
from plots.plot_lastgaenge import plot_lastgaenge
from apps.thermik.Kabelthermik import create_thermische_kabelberechnung
from apps.abspannung.Abspannung import create_abspannung
from apps.gpprofil.kabeldimensionierung import create_kabeldimensionierung_tab

plt.style.use("dark_background")

# ------------------------------------------------------
# Pfade für automatisches Laden
# ------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE_DIR, "apps", "gpprofil")
INPUT_DIR = os.path.join(APP_DIR, "input")

PFAD_KNOTEN110        = os.path.join(INPUT_DIR, "Knotenpunkte110.csv")
PFAD_LEITUNGEN110     = os.path.join(INPUT_DIR, "Leitungen110.csv")
PFAD_KNOTEN380        = os.path.join(INPUT_DIR, "Knotenpunkte380.csv")
PFAD_LEITUNGEN380     = os.path.join(INPUT_DIR, "Leitungen380.csv")
PFAD_LASTGAENGE       = os.path.join(INPUT_DIR, "Lastgaenge2025.csv")
PFAD_LEITUNGEN_PRONET = os.path.join(INPUT_DIR, "LtgDaten_HS-Netz_260720.csv")
PFAD_UWLISTE          = os.path.join(INPUT_DIR, "UWListe.csv")
PFAD_SCHADEN          = os.path.join(INPUT_DIR, "Input Schaden alle.csv")
PFAD_LEITUNGSSYSTEME  = os.path.join(INPUT_DIR, "Input Leitungssysteme.csv")
SOURCE_INPUT_DIR      = Path(BASE_DIR) / "input"


# ------------------------------------------------------
# Globale Daten (Dataframes)
# ------------------------------------------------------
df = None
df_seil = None
df_schaden = None
df_alter = None
df_schadensverteilung = None
df_altersverteilung = None
df_leitungssysteme = None
df_knoten = None
df_knoten380 = None
df_leitungen_pronet = None
df_verbindungen = None
df_verbindungen380 = None
df_lastgaenge = None
df_uw_liste = None
sections = []
current_mu = 1.0
schaden_spalte = None
leitungssysteme_spalte = None
ani = None 
source_workbooks = {}
loaded_file_paths = {}
data_files_tree = None
data_load_status = None
autoload_complete = False
mitnetz_requested = False


def register_loaded_file(name, path, records, details=""):
    loaded_file_paths[name] = str(path)
    if data_files_tree is None or not data_files_tree.winfo_exists():
        return

    values = (
        f"{records:,}".replace(",", "."),
        details,
    )
    if data_files_tree.exists(name):
        data_files_tree.item(name, text=Path(path).name, values=values)
    else:
        data_files_tree.insert(
            "",
            "end",
            iid=name,
            text=Path(path).name,
            values=values,
        )
    data_load_status.config(
        text=f"{len(data_files_tree.get_children())} Dateien erfolgreich geladen"
    )


def load_source_file(name, path):
    source = load_source_workbook(Path(path))
    source_workbooks[name] = source["data"]
    register_loaded_file(
        name,
        path,
        source["rows"],
        f"{source['located_rows']:,}".replace(",", ".") + " mit Koordinaten",
    )
    return source["data"]

# ------------------------------------------------------
# CSVs laden
# ------------------------------------------------------
def load_knoten(path=None):
    global df_knoten

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_knoten = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("Knoten 110 geladen:", path)
    print(df_knoten.columns)

    register_loaded_file("Knoten 110", path, len(df_knoten))

def load_knoten380(path=None):
    global df_knoten380

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_knoten380 = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("Knoten 380 geladen:", path)
    print(df_knoten380.columns)

    register_loaded_file("Knoten 380", path, len(df_knoten380))

def load_verbindungen(path=None):
    global df_verbindungen

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_verbindungen = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("DEBUG load_verbindungen:", df_verbindungen.columns.tolist())

    print("Leitungen 110 geladen:", path)
    print("Spalten Leitungen 110:")
    print(df_verbindungen.columns.tolist())

    register_loaded_file("Leitungen 110", path, len(df_verbindungen))

def load_verbindungen380(path=None):
    global df_verbindungen380

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_verbindungen380 = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("Leitungen 380 geladen:", path)
    print(df_verbindungen380.columns.tolist())

    register_loaded_file("Leitungen 380", path, len(df_verbindungen380))

def load_lastgaenge(path=None):
    global df_lastgaenge

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_lastgaenge = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1",
        header=[0, 1],
        low_memory=False
    )

    print("Lastgänge geladen:", path)
    print(df_lastgaenge.columns)

    register_loaded_file("Lastgänge", path, len(df_lastgaenge))

def load_leitungen_pronet(path=None):
    global df_leitungen_pronet

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_leitungen_pronet = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("ProNet geladen:", path)
    print(df_leitungen_pronet.columns.tolist())

    register_loaded_file("ProNet-Leitungsdaten", path, len(df_leitungen_pronet))

def load_uw_liste(path=None):
    global df_uw_liste

    if path is None:
        path = filedialog.askopenfilename(
            initialdir=INPUT_DIR,
            filetypes=[("CSV", "*.csv")]
        )

        if not path:
            return

    df_uw_liste = pd.read_csv(
        path,
        sep=";",
        decimal=",",
        encoding="latin1"
    )

    print("UW-Liste geladen:", path)
    print(df_uw_liste.columns.tolist())

    register_loaded_file("UW-Liste", path, len(df_uw_liste))

def load_schaden(path=None):
    global df_schaden
    if path is None:
        path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
        if not path:
            return
    df_schaden = pd.read_csv(path, sep=";", decimal=",", encoding="latin1")
    # ---------------------------------
    # (Daten bereinigen) #NV aus excel
    # ---------------------------------
    df_schaden["Schadensfaktor"] = (
        df_schaden["Schadensfaktor"]
        .astype(str)
        .str.replace(",", ".")
        .replace("#NV", np.nan)
    )

    df_schaden["Schadensfaktor"] = pd.to_numeric(
        df_schaden["Schadensfaktor"],
        errors="coerce"
    )
    # ---------------------------------

    register_loaded_file("Instandhaltung", path, len(df_schaden))

def load_leitungssysteme(path=None):
    global df_leitungssysteme
    if path is None:
        path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
        if not path:
            return
    df_leitungssysteme = pd.read_csv(path, sep=";", decimal=",", encoding="latin1")
    register_loaded_file("Leitungssysteme (Altbestand)", path, len(df_leitungssysteme))

# ------------------------------------------------------
# GUI
# ------------------------------------------------------
root = tk.Tk()
root.title("GPProfil | MitNetz")
root.geometry("1180x760")
root.minsize(1000, 680)
root.configure(bg=BG)
root.option_add("*Button.relief", "flat")
root.option_add("*Button.borderWidth", 0)
root.option_add("*Button.padX", 12)
root.option_add("*Button.padY", 7)
root.option_add("*Button.font", ("Segoe UI", 10))
root.option_add("*Button.activeBackground", "#3b5b54")
root.option_add("*Button.activeForeground", "white")

style = ttk.Style(root)
if "clam" in style.theme_names():
    style.theme_use("clam")
style.configure("TNotebook", background=BG, borderwidth=0)
style.configure("TNotebook.Tab", padding=(16, 10), font=("Segoe UI", 10))
style.configure(
    "TCombobox",
    fieldbackground="#252b30",
    background="#303a40",
    foreground=FG,
    arrowcolor=FG,
    padding=6,
)
style.configure(
    "Treeview",
    background="#252b30",
    fieldbackground="#252b30",
    foreground=FG,
    rowheight=30,
    borderwidth=0,
    font=("Segoe UI", 9),
)
style.configure(
    "Treeview.Heading",
    background="#303a40",
    foreground=FG,
    font=("Segoe UI", 9, "bold"),
    relief="flat",
)
style.map("Treeview", background=[("selected", "#236f63")])

header = tk.Frame(root, bg="#141a1e", height=68)
header.pack(fill="x")
header.pack_propagate(False)
tk.Label(
    header,
    text="GPProfil",
    bg="#141a1e",
    fg="#eef4f3",
    font=("Segoe UI", 18, "bold"),
).pack(side="left", padx=(28, 12))
tk.Label(
    header,
    text="NETZ- UND ENERGIESYSTEME",
    bg="#141a1e",
    fg="#8ea29f",
    font=("Segoe UI", 9, "bold"),
).pack(side="left", pady=(6, 0))

home_view = tk.Frame(root, bg=BG)
home_view.pack(fill="both", expand=True, padx=30, pady=26)
home_view.grid_columnconfigure(0, weight=3, uniform="home")
home_view.grid_columnconfigure(1, weight=2, uniform="home")
home_view.grid_rowconfigure(1, weight=1)

tk.Label(
    home_view,
    text="Arbeitsbereich auswählen",
    bg=BG,
    fg=FG,
    font=("Segoe UI", 22, "bold"),
).grid(row=0, column=0, sticky="w", pady=(0, 22))
program_grid = tk.Frame(home_view, bg=BG)
program_grid.grid(row=1, column=0, sticky="nsew", padx=(0, 26))
program_grid.grid_columnconfigure((0, 1), weight=1, uniform="program")
program_grid.grid_rowconfigure((0, 1, 2), weight=1, uniform="program")

files_panel = tk.Frame(home_view, bg="#20272c", padx=18, pady=16)
files_panel.grid(row=0, column=1, rowspan=2, sticky="nsew")
files_panel.grid_rowconfigure(1, weight=1)
files_panel.grid_columnconfigure(0, weight=1)
tk.Label(
    files_panel,
    text="Eingelesene Dateien",
    bg="#20272c",
    fg=FG,
    font=("Segoe UI", 13, "bold"),
).grid(row=0, column=0, sticky="w", pady=(0, 12))
data_files_tree = ttk.Treeview(
    files_panel,
    columns=("records", "details"),
    show="tree headings",
    selectmode="browse",
)
data_files_tree.heading("#0", text="Datei")
data_files_tree.heading("records", text="Zeilen")
data_files_tree.heading("details", text="Lage")
data_files_tree.column("#0", width=210, anchor="w")
data_files_tree.column("records", width=72, anchor="e")
data_files_tree.column("details", width=150, anchor="w")
data_files_tree.grid(row=1, column=0, sticky="nsew")
data_load_status = tk.Label(
    files_panel,
    text="Daten werden automatisch eingelesen",
    bg="#20272c",
    fg="#9eaeab",
    anchor="w",
    font=("Segoe UI", 9),
)
data_load_status.grid(row=2, column=0, sticky="ew", pady=(12, 0))

notebook = ttk.Notebook(root)
app_pages = []
program_pages = {}


def show_home():
    global mitnetz_requested
    mitnetz_requested = False
    notebook.pack_forget()
    home_view.pack(fill="both", expand=True, padx=30, pady=26)
    program_nav.pack_forget()


def show_program(program_key):
    global mitnetz_requested

    if program_key == "MitNetz":
        mitnetz_requested = True
        home_view.pack_forget()
        notebook.pack_forget()
        program_nav.pack(side="right", padx=24)
        root.after(0, open_mitnetz_map)
        return

    if program_key == "Dauerstrombelastbarkeit":
        launch_dauerstrom()
        data_load_status.config(text="Dauerstrombelastbarkeit wurde im Browser geöffnet")
        return

    if program_key == "Wärmesimulation":
        splash = tk.Toplevel(root)
        splash.title("COPernikus 8760")
        splash.overrideredirect(True)
        splash.configure(bg="#fffaf0")
        splash.update_idletasks()
        splash_width, splash_height = 1000, 620
        screen_width = splash.winfo_screenwidth()
        screen_height = splash.winfo_screenheight()
        splash.geometry(f"{splash_width}x{splash_height}+{(screen_width-splash_width)//2}+{(screen_height-splash_height)//2}")
        splash_image_path = Path(BASE_DIR) / "apps" / "gpprofil" / "assets" / "copernikus_8760.png"
        if splash_image_path.is_file():
            with Image.open(splash_image_path) as splash_image:
                splash_photo = ImageTk.PhotoImage(splash_image.convert("RGBA"))
            tk.Label(splash, image=splash_photo, borderwidth=0).pack(fill="both", expand=True)
            splash.image = splash_photo
        else:
            tk.Label(splash, text="COPernikus 8760\nIn medio vero omnium residet Sol", font=("Segoe UI", 24, "bold"), bg="#050a16", fg="#eff7f8", pady=150).pack(fill="both", expand=True)
        splash.grab_set()

    standalone_apps = {
        "Kabelthermik": ("dist/Kabelthermik.exe", "apps/thermik/Kabelthermik.py"),
        "Wärmesimulation": ("..\\Warmesimulation\\dist\\Warmesimulation.exe", "..\\Warmesimulation\\apps\\simulation\\Simulation.py"),
        "Abspannung": ("apps/abspannung/Abspannung.exe", "apps/abspannung/Abspannung.py"),
    }
    if program_key in standalone_apps:
        executable_path, script_path = (
            Path(BASE_DIR) / relative_path
            for relative_path in standalone_apps[program_key]
        )
        if executable_path.is_file():
            launch_target = lambda: subprocess.Popen([str(executable_path)], cwd=str(executable_path.parent))
        elif script_path.is_file():
            launch_target = lambda: subprocess.Popen([sys.executable, str(script_path)], cwd=str(script_path.parent))
        else:
            messagebox.showerror(
                program_key,
                f"Kein eigenständiger Startpunkt gefunden:\n{executable_path}\n{script_path}",
            )
            return
        if program_key == "Wärmesimulation":
            splash.after(2200, lambda: (launch_target(), splash.destroy()))
        else:
            launch_target()
        data_load_status.config(text="COPernikus 8760 wurde separat gestartet")
        return

    if program_key == "Kabeldimensionierung":
        exe_candidates = [
            Path(BASE_DIR) / "apps" / "gpprofil" / "output" / "Kabeldimensionierung.exe",
            Path(r"C:\Users\H109236\OneDrive - E.ON\VS-O-H-B - General\Alle\Püschel\05_Tools\Kabeldimensionierung\Kabeldimensionierung.exe"),
        ]
        executable = next((path for path in exe_candidates if path.exists()), None)
        if executable:
            subprocess.Popen([str(executable)], cwd=str(executable.parent))
            data_load_status.config(text="Kabeldimensionierung wurde als separate Anwendung geöffnet")
        else:
            launcher = Path(BASE_DIR) / "apps" / "gpprofil" / "standalone" / "kabeldimensionierung_app.py"
            subprocess.Popen([sys.executable, str(launcher)], cwd=str(launcher.parent))
            data_load_status.config(text="Kabeldimensionierung wird als separater Prozess gestartet")
        return

    program = program_pages[program_key]
    for page in app_pages:
        notebook.tab(page, state="hidden")
    for page in program["pages"]:
        notebook.tab(page, state="normal")
    home_view.pack_forget()
    notebook.pack(fill="both", expand=True, padx=18, pady=(8, 18))
    program_nav.pack(side="right", padx=24)
    notebook.select(program["selected"])


def open_mitnetz_map():
    global mitnetz_requested
    if not mitnetz_requested:
        return

    try:
        launch_map(Path(BASE_DIR), loaded_file_paths)
        mitnetz_requested = False
        data_load_status.config(text="MitNetz-Karte wird im separaten Prozess geöffnet")
    except Exception as error:
        mitnetz_requested = False
        messagebox.showerror("MitNetz", f"Die Karte konnte nicht geöffnet werden:\n{error}")
        show_home()


program_nav = tk.Button(
    header,
    text="Programmauswahl",
    command=show_home,
    bg="#26363a",
    fg="#dce8e5",
    activebackground="#34544f",
    activeforeground="white",
    relief="flat",
    padx=16,
    pady=8,
    font=("Segoe UI", 9, "bold"),
    cursor="hand2",
)

tab_thermik = ttk.Frame(notebook)
notebook.add(tab_thermik, text="Kabelthermik")

create_thermische_kabelberechnung(tab_thermik)

tab_abspannung = ttk.Frame(notebook)
notebook.add(tab_abspannung, text="Abspannung")

create_abspannung(tab_abspannung)

tab_kabeldimensionierung = ttk.Frame(notebook)
notebook.add(tab_kabeldimensionierung, text="Kabeldimensionierung")

create_kabeldimensionierung_tab(tab_kabeldimensionierung)

app_pages = [tab_thermik, tab_abspannung, tab_kabeldimensionierung]
program_pages = {
    "Kabelthermik": {"pages": [tab_thermik], "selected": tab_thermik},
    "Abspannung": {"pages": [tab_abspannung], "selected": tab_abspannung},
    "Kabeldimensionierung": {"pages": [tab_kabeldimensionierung], "selected": tab_kabeldimensionierung},
}
for page in app_pages:
    notebook.tab(page, state="hidden")

program_cards = [
    ("MitNetz", "Netzkarte öffnen\nZeitstrahl und Lastgänge", "#1c554d"),
    ("Dauerstrombelastbarkeit", "Thermische Bemessung\nFreileitungsseile", "#6d5a2f"),
    ("Kabelthermik", "Kabelberechnung\nFEM-Simulation", "#254d67"),
    ("COPernikus 8760", "In medio vero omnium residet Sol", "#665132"),
    ("Abspannung", "Mast- und Seilberechnung\nmechanische Auslegung", "#4b435f"),
    ("Kabeldimensionierung", "IEC 60287\nDauerstrom und Minderungsfaktoren", "#2f6861"),
]
program_images = {}
program_image_paths = {
    "MitNetz": Path(BASE_DIR) / "apps" / "gpprofil" / "assets" / "Pasted Image",
    "COPernikus 8760": Path(BASE_DIR) / "apps" / "gpprofil" / "assets" / "copernikus_8760.png",
    "Kabelthermik": Path(BASE_DIR) / "apps" / "gpprofil" / "assets" / "Pasted Image 2",
    "Dauerstrombelastbarkeit": Path(BASE_DIR) / "apps" / "gpprofil" / "assets" / "Pasted Image 3",
}
for program_name, image_path in program_image_paths.items():
    if image_path.is_file():
        with Image.open(image_path) as image:
            thumbnail = image.convert("RGB")
            thumbnail.thumbnail((200, 78), Image.Resampling.LANCZOS)
            program_images[program_name] = ImageTk.PhotoImage(thumbnail)

for index, (name, description, color) in enumerate(program_cards):
    row, column = divmod(index, 2)
    card_color = "#454b4e" if name == "COPernikus 8760" else color
    tk.Button(
        program_grid,
        text=f"{name}\n{description}",
        command=lambda program=("Wärmesimulation" if name == "COPernikus 8760" else name): show_program(program),
        image=program_images.get(name),
        compound="top",
        bg=card_color,
        fg="#f3f7f6",
        activebackground="#535a5d" if name == "COPernikus 8760" else "#367c70",
        activeforeground="white",
        relief="flat",
        anchor="center",
        justify="center",
        padx=12,
        pady=8,
        font=("Segoe UI", 12, "bold"),
        cursor="hand2",
    ).grid(row=row, column=column, sticky="nsew", padx=7, pady=7)

# ------------------------------------------------------
# Automatisches Laden der Standarddateien
# ------------------------------------------------------

def autoload():

    print()
    print("=" * 60)
    print("GPProfil - automatisches Laden")
    print("=" * 60)

    dateien = [
        ("Leitungssysteme", SOURCE_INPUT_DIR / "HS_Leitungssystem-HS_Stammdaten.xlsx", lambda path: load_source_file("Leitungssysteme", path)),
        ("Masten", SOURCE_INPUT_DIR / "HS_Mast-HS_Stammdaten.xlsx", lambda path: load_source_file("Masten", path)),
        ("Umspannwerke", SOURCE_INPUT_DIR / "HS_Umspannwerk_Stammdaten.xlsx", lambda path: load_source_file("Umspannwerke", path)),
        ("Knoten 110", PFAD_KNOTEN110, load_knoten),
        ("Leitungen 110", PFAD_LEITUNGEN110, load_verbindungen),
        ("Knoten 380", PFAD_KNOTEN380, load_knoten380),
        ("Leitungen 380", PFAD_LEITUNGEN380, load_verbindungen380),
        ("Lastgänge", PFAD_LASTGAENGE, load_lastgaenge),
        ("ProNet", PFAD_LEITUNGEN_PRONET, load_leitungen_pronet),
        ("UW-Liste", PFAD_UWLISTE, load_uw_liste),
        ("Instandhaltung", PFAD_SCHADEN, load_schaden),
        ("Leitungssysteme (Altbestand)", PFAD_LEITUNGSSYSTEME, load_leitungssysteme),
    ]

    for name, path, funktion in dateien:

        print()
        print(name + ":")

        if name == "UW-Liste":
            print(">>> UW-LISTE WIRD JETZT GESTARTET")

        if not os.path.isfile(path):

            print("  FEHLT:", path)
            continue

        try:

            funktion(path)

            print("  FUNKTION BEENDET:", name)
            print("  OK")    

        except Exception as e:

            print("  FEHLER:", e)


    print()
    print("=" * 60)
    print("Automatisches Laden beendet")
    print("=" * 60)
    print()


# Automatisches Laden nach dem Start des Tkinter-Eventloops.
# Die Dateien werden einzeln mit kurzen Eventloop-Pausen geladen,
# damit das GUI während des Startvorgangs bedienbar bleibt.
def autoload_async(index=0):
    global autoload_complete

    dateien = [
        ("Instandhaltung", PFAD_SCHADEN, load_schaden),
        ("Leitungssysteme", SOURCE_INPUT_DIR / "HS_Leitungssystem-HS_Stammdaten.xlsx", lambda path: load_source_file("Leitungssysteme", path)),
        ("Masten", SOURCE_INPUT_DIR / "HS_Mast-HS_Stammdaten.xlsx", lambda path: load_source_file("Masten", path)),
        ("Umspannwerke", SOURCE_INPUT_DIR / "HS_Umspannwerk_Stammdaten.xlsx", lambda path: load_source_file("Umspannwerke", path)),
        ("Knoten 110", PFAD_KNOTEN110, load_knoten),
        ("Leitungen 110", PFAD_LEITUNGEN110, load_verbindungen),
        ("Knoten 380", PFAD_KNOTEN380, load_knoten380),
        ("Leitungen 380", PFAD_LEITUNGEN380, load_verbindungen380),
        ("Lastgänge", PFAD_LASTGAENGE, load_lastgaenge),
        ("ProNet", PFAD_LEITUNGEN_PRONET, load_leitungen_pronet),
        ("UW-Liste", PFAD_UWLISTE, load_uw_liste),
    ]

    if index >= len(dateien):
        autoload_complete = True
        if not data_files_tree.get_children():
            data_load_status.config(text="Keine Eingabedateien eingelesen")
        print()
        print("=" * 60)
        print("Automatisches Laden beendet")
        print("=" * 60)
        print()
        if mitnetz_requested:
            root.after(100, open_mitnetz_map)
        return

    name, path, funktion = dateien[index]

    print()
    print(name + ":")

    if name == "UW-Liste":
        print(">>> UW-LISTE WIRD JETZT GESTARTET")

    if not os.path.isfile(path):
        print("  FEHLT:", path)
    else:
        try:
            funktion(path)
            print("  FUNKTION BEENDET:", name)
            print("  OK")
            if name in ("Masten", "Knoten 380", "Leitungen 380") and mitnetz_requested:
                root.after(0, open_mitnetz_map)
        except Exception as e:
            print("  FEHLER:", e)
            data_load_status.config(text=f"Fehler beim Einlesen: {name}")

    # Erst nach Rückgabe an den Tkinter-Eventloop weitermachen.
    root.after(50, lambda: autoload_async(index + 1))


root.after(300, autoload_async)

root.mainloop()

