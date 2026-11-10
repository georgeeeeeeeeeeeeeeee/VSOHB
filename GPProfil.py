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
from config import *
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
from apps.thermik.Kabelthermik import create_thermische_kabelberechnung
from apps.abspannung.Abspannung import create_abspannung
from apps.simulation.Simulation import create_simulation

#from plots.plot_lastgaenge import plot_lastgaenge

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
combo_schaden = None 
combo_leitungssysteme = None
schaden_spalte = None
leitungssysteme_spalte = None
ani = None 

# ------------------------------------------------------
# Splash Screen
# ------------------------------------------------------
def show_splash(root, duration_ms=1000):
    splash = tk.Toplevel(root)
    splash.overrideredirect(True)
    splash.configure(bg="black")

    img = Image.open(os.path.join(APP_DIR, "assets", "splash_winter.png")).resize((600, 350), Image.LANCZOS)
    photo = ImageTk.PhotoImage(img)

    lbl = tk.Label(splash, image=photo, bg="black")
    lbl.image = photo
    lbl.pack()

    splash.update_idletasks()
    w, h = splash.winfo_width(), splash.winfo_height()
    x = (splash.winfo_screenwidth() - w) // 2
    y = (splash.winfo_screenheight() - h) // 2
    splash.geometry(f"{w}x{h}+{x}+{y}")

    splash.update()
    root.after(duration_ms, splash.destroy)

# ------------------------------------------------------
# Hilfsfunktionen
# ------------------------------------------------------

def get_mastfunktion(i):
    for col in df.columns:
        if "funktion" in col.lower():
            t = str(df.loc[i, col]).lower()
            if "abspann" in t:
                return "Abspannmast"
            if "end" in t:
                return "Endmast"
            if "trag" in t:
                return "Tragmast"
    return "Tragmast"

def set_axes_equal_3d(ax):
    limits = np.array([ax.get_xlim3d(), ax.get_ylim3d(), ax.get_zlim3d()])
    spans = limits[:, 1] - limits[:, 0]
    centers = limits.mean(axis=1)
    r = max(spans) / 2
    ax.set_xlim(centers[0] - r, centers[0] + r)
    ax.set_ylim(centers[1] - r, centers[1] + r)
    ax.set_zlim(centers[2] - r, centers[2] + r)

# ------------------------------------------------------
# Kettenlinie
# ------------------------------------------------------
def catenary_xz(p1, p2, a, n=80):
    dx = np.linalg.norm(p2[:2] - p1[:2])
    x0 = dx / 2
    z1, z2 = p1[2], p2[2]

    for _ in range(15):
        f = a * (np.cosh((dx - x0) / a) - np.cosh(x0 / a)) - (z2 - z1)
        df = -np.sinh((dx - x0) / a) + np.sinh(x0 / a)
        if abs(df) < 1e-10:
            break
        x0 -= f / df

    y0 = z1 - a * np.cosh(x0 / a)
    xs = np.linspace(0, dx, n)
    zs = a * np.cosh((xs - x0) / a) + y0
    return xs, zs

# ------------------------------------------------------
# CSVs laden
# ------------------------------------------------------
def load_trasse():
    global df
    path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
    if not path:
        return
    df = pd.read_csv(path, sep=";", decimal=",", encoding="latin1")
    compute_sections()
    section_combo["values"] = [
        f"Spannfeld {i+1}: Mast {s+1}-{e+1}"
        for i, (s, e) in enumerate(sections)
    ]
    mast_combo["values"] = [f"Mast {i+1}" for i in range(len(df))]
    status_trasse.config(text="✔", fg=OK)

def load_seile():
    global df_seil
    path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
    if not path:
        return
    df_seil = pd.read_csv(path, sep=";", decimal=",", encoding="latin1", header=None)
    combo_seil["values"] = sorted(df_seil.iloc[2:, 0].unique())
    status_seil.config(text="✔", fg=OK)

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

    status_knoten.config(text="✔", fg=OK)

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

    status_knoten380.config(text="✔", fg=OK)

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

    status_verbindungen.config(text="✔", fg=OK)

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

    status_verbindungen380.config(text="✔", fg=OK)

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

    status_lastgaenge.config(text="✔", fg=OK)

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

    status_leitungen_pronet.config(text="✔", fg=OK)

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

    status_uw_liste.config(text="✔", fg=OK)

def load_schaden():
    global df_schaden
    path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
    if not path:
        return
    df_schaden = pd.read_csv(path, sep=";", decimal=",", encoding="latin1")
    combo_schaden["values"] = []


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

    status_schaden.config(text="✔", fg=OK)

    # ---------------------------------
    # Dropdown Schadensarten füllen
    # ---------------------------------
    schaden_spalten = [
    col for col in [
        "Fundament",
        "Konstruktion unten",
        "Isolation",
        "Konstruktion oben",
        "Schadensfaktor"
    ]
    if col in df_schaden.columns
]

    combo_schaden["values"] = schaden_spalten

    if schaden_spalten:
        combo_schaden.current(0)
    # ---------------------------------

def load_leitungssysteme():
    global df_leitungssysteme
    path = filedialog.askopenfilename(initialdir=INPUT_DIR, filetypes=[("CSV", "*.csv")])
    if not path:
        return
    df_leitungssysteme = pd.read_csv(path, sep=";", decimal=",", encoding="latin1")
    status_leitungssysteme.config(text="✔", fg=OK)

    # ---------------------------------
    # Dropdown Leitungsdaten füllen
    # ---------------------------------
    leitungssysteme_spalten = [
    col for col in [
        "Material",
        "Zulässige Leitertemperatur",
        "Nennstrom [A]",
        "Querschnitt [mm]",
        "Betriebsspannung [kV]"
    ]
    if col in df_leitungssysteme.columns
]

    combo_leitungssysteme["values"] = leitungssysteme_spalten

    if leitungssysteme_spalten:
        combo_leitungssysteme.current(0)
    # ---------------------------------


def on_seiltyp_select(_=None):
    combo_nq["values"] = sorted(
        df_seil[df_seil.iloc[:, 0] == combo_seil.get()].iloc[:, 1].unique()
    )


def on_nq_select(_=None):
    global current_mu
    row = df_seil[
        (df_seil.iloc[:, 0] == combo_seil.get()) &
        (df_seil.iloc[:, 1] == combo_nq.get())
    ]
    if not row.empty:
        current_mu = float(row.iloc[0, 2])
        label_mu.config(text=f"G = {current_mu:.3f} kg/m")

# ------------------------------------------------------
# Abschnitte
# ------------------------------------------------------
def compute_sections():
    global sections
    sections = []
    idx = [i for i in range(len(df))
           if get_mastfunktion(i) in ["Abspannmast", "Endmast"]]
    for i in range(len(idx) - 1):
        sections.append((idx[i], idx[i + 1]))

# ------------------------------------------------------
# Trassenstatistik
# ------------------------------------------------------
def show_trassenstatistik():
    length = 0
    for i in range(len(df) - 1):
        p1 = df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values
        p2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate"]].values
        length += np.linalg.norm(p2 - p1)

    total_weight = length * current_mu

    txt = (
        f"Trassenlänge: {length:.1f} m\n"
        f"Anzahl Masten: {len(df)}\n"
        f"Spannfelder: {len(sections)}\n\n"
        f"Seillänge (≈): {length:.1f} m\n"
        f"Seilgewicht: {total_weight:.1f} kg\n"
        f"Gewichtskraft: {total_weight * G_CONST:.1f} N"
    )

    win = tk.Toplevel(root)
    win.title("Trassenstatistik")
    win.configure(bg=BG)
    tk.Label(win, text=txt, fg=FG, bg=BG,
             font=("Segoe UI", 11), justify="left").pack(padx=20, pady=20)


# ------------------------------------------------------
# GUI
# ------------------------------------------------------
root = tk.Tk()
root.withdraw()
show_splash(root, 500)

# Hauptfenster nach dem Splash anzeigen.
# Das automatische Laden darf NICHT direkt danach synchron laufen,
# weil sonst der Tkinter-Eventloop blockiert und der Splash hängt.
root.after(500, root.deiconify)

root.title("GPProfil")
root.geometry("900x720")
root.configure(bg=BG)

notebook = ttk.Notebook(root)
notebook.pack(fill="both", expand=True)

# Dateneingabe
tab1 = tk.Frame(notebook, bg=BG)
notebook.add(tab1, text="Dateneingabe")
f = tk.Frame(tab1, bg=BG)
f.pack(expand=True)

tk.Button(f, text="Trassen-CSV laden", command=load_trasse,
          bg=BTN, fg=FG, width=28).grid(row=0, column=0, pady=6)
status_trasse = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_trasse.grid(row=0, column=1)

tk.Button(f, text="Seile-CSV laden", command=load_seile,
          bg=BTN, fg=FG, width=28).grid(row=1, column=0, pady=6)
status_seil = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_seil.grid(row=1, column=1)

tk.Button(f, text="Schadensklassen laden", command=load_schaden,
          bg=BTN, fg=FG, width=28).grid(row=2, column=0, pady=6)
status_schaden = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_schaden.grid(row=2, column=1)

tk.Button(f, text="Leitungssysteme laden", command=load_leitungssysteme,
          bg=BTN, fg=FG, width=28).grid(row=3, column=0, pady=6)
status_leitungssysteme = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_leitungssysteme.grid(row=3, column=1)

tk.Button(f, text="Knotenpunkte 110 laden", command=load_knoten,
          bg=BTN, fg=FG, width=28).grid(row=4, column=0, pady=6)
status_knoten = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_knoten.grid(row=4, column=1)

tk.Button(f, text="Leitungen 110 zu Knoten laden", command=load_verbindungen,
          bg=BTN, fg=FG, width=28).grid(row=5, column=0, pady=6)
status_verbindungen = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_verbindungen.grid(row=5, column=1)

tk.Button(f, text="Lastgänge laden", command=load_lastgaenge,
          bg=BTN, fg=FG, width=28).grid(row=6, column=0, pady=6)
status_lastgaenge = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_lastgaenge.grid(row=6, column=1)

tk.Button(f, text="ProNet Leitungsdaten laden", command=load_leitungen_pronet,
          bg=BTN, fg=FG, width=28).grid(row=7, column=0, pady=6)
status_leitungen_pronet = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_leitungen_pronet.grid(row=7, column=1)

tk.Button(f, text="UW Liste laden", command=load_uw_liste,
          bg=BTN, fg=FG, width=28).grid(row=8, column=0, pady=6)
status_uw_liste = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_uw_liste.grid(row=8, column=1)

tk.Button(f, text="Knotenpunkte 380 laden", command=load_knoten380,
          bg=BTN, fg=FG, width=28).grid(row=9, column=0, pady=6)
status_knoten380 = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_knoten380.grid(row=9, column=1)

tk.Button(f, text="Leitungen 380 zu Knoten laden", command=load_verbindungen380,
          bg=BTN, fg=FG, width=28).grid(row=10, column=0, pady=6)
status_verbindungen380 = tk.Label(f, text="✖", fg=ERR, bg=BG)
status_verbindungen380.grid(row=10, column=1)

tk.Label(f, text="Krümmung a₁", bg=BG, fg=FG).grid(row=11, column=0)
entry_a = tk.Entry(f)
entry_a.insert(0, "800")
entry_a.grid(row=11, column=1)

tk.Label(f, text="Seiltyp", bg=BG, fg=FG).grid(row=12, column=0)
combo_seil = ttk.Combobox(f, state="readonly")
combo_seil.grid(row=12, column=1)
combo_seil.bind("<<ComboboxSelected>>", on_seiltyp_select)

tk.Label(f, text="Nennquerschnitt", bg=BG, fg=FG).grid(row=13, column=0)
combo_nq = ttk.Combobox(f, state="readonly")
combo_nq.grid(row=13, column=1)
combo_nq.bind("<<ComboboxSelected>>", on_nq_select)

label_mu = tk.Label(f, text="G = – kg/m", bg=BG, fg=FG)
label_mu.grid(row=14, column=0, columnspan=2)

# Trasse
tab2 = tk.Frame(notebook, bg=BG)
notebook.add(tab2, text="Trasse")
tk.Button(tab2, text="Trassenstatistik anzeigen",
          command=show_trassenstatistik,
          bg=BTN, fg=FG, width=32).pack(pady=10)

# Spannfeld
tab3 = tk.Frame(notebook, bg=BG)
notebook.add(tab3, text="Spannfeld")
tk.Button(tab3, text="2D Plot X–Y",
          command=lambda: plot_2d_xy(df, sections, get_mastfunktion),
          bg=BTN, fg=FG, width=32).pack(pady=6)
section_combo = ttk.Combobox(tab3, state="readonly", width=40)
section_combo.pack(pady=10)

tk.Button(tab3, text="3D Plot Abschnitt",
          command=lambda: plot_3d_section(
            df,
            sections,
            section_combo.current(),
            float(entry_a.get())
        ),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab3, text="2D Profil X–Z",
          command=lambda: plot_profile_xz(
            df,
            sections,
            section_combo.current()
        ),
          bg=BTN, fg=FG, width=32).pack(pady=6)

# Mast
tab4 = tk.Frame(notebook, bg=BG)
notebook.add(tab4, text="Mast")
mast_combo = ttk.Combobox(tab4, state="readonly", width=40)
mast_combo.pack(pady=10)

tk.Button(tab4, text="3D Mast mit Kräften",
          command=lambda: plot_mast_3d(
            df,
            mast_combo.current(),
            float(entry_a.get()),
            current_mu
        ),
          bg=BTN, fg=FG, width=32).pack(pady=10)


# Instandhaltung

tab5 = tk.Frame(notebook, bg=BG)
notebook.add(tab5, text="Instandhaltung")

combo_schaden = ttk.Combobox(tab5, state="readonly", width=40)
combo_schaden.pack(pady=10)

tk.Button(tab5, text="Schadensklassen plot",
          command=lambda: plot_schaden(df_schaden, combo_schaden.get())
           if df_schaden is not None and combo_schaden.get() != ""
            else messagebox.showwarning("Fehler", "Bitte Schadensdaten laden und Auswahl treffen"),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab5, text="Alterssklassen plot",
          command=lambda: plot_alter(df_schaden),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab5, text="Altersverteilung plot",
          command=lambda: plot_alter_hist(df_schaden),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab5, text="Schadensverteilung plot",    
          command=lambda: plot_schaden_hist(df_schaden),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab5, text="Heatmap Alter vs Schaden",
          command=lambda: plot_heatmap_alter_schaden(df_schaden),
          bg=BTN, fg=FG, width=32).pack(pady=6)


# Leitungssysteme

tab6 = tk.Frame(notebook, bg=BG)
notebook.add(tab6, text="Leitungssysteme")

combo_leitungssysteme = ttk.Combobox(tab6, state="readonly", width=40)
combo_leitungssysteme.pack(pady=10)

tk.Button(tab6, text="Leitungssysteme plot",
          command=lambda: plot_leitungssysteme(df_leitungssysteme, combo_leitungssysteme.get()),
          bg=BTN, fg=FG, width=32).pack(pady=6)

# Knotenkarte

tab7 = tk.Frame(notebook, bg=BG)
notebook.add(tab7, text="Knotenkarte")

tk.Button(tab7, text="Knotenkarte nackig",
          command=lambda: plot_knoten(df_knoten, df_verbindungen),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte Beseilung",
          command=lambda: plot_knoten_beseilung(df_knoten, df_verbindungen),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte Ampacity ProNet",
          command=lambda: plot_knoten_ampacity_pronet(df_knoten, df_verbindungen, df_leitungen_pronet),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte Ampacity Differenz ProNet",
          command=lambda: plot_knoten_ampacity_differenz_pronet(df_knoten, df_verbindungen, df_leitungen_pronet),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte Auslastung Mittelwert MW",
          command=lambda: plot_knoten_auslastung1(df_knoten, df_verbindungen, df_lastgaenge),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte Auslastung Mittelwert %",
          command=lambda: plot_knoten_auslastung2(df_knoten, df_verbindungen, df_lastgaenge, df_leitungen_pronet),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Knotenkarte mit Symbolen",
          command=lambda: plot_knoten_symbolkarte(df_knoten, df_verbindungen, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Ebenenmodell",
          command=lambda: plot_ebenenmodell(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Ebenenmodell mit Einspeisung",
          command=lambda: plot_ebenenmodell_einspeisungen(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Ebenenmodell mit Zeitstrahl",
          command=lambda: plot_ebenenmodell_zeitstrahl(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Ebenenmodell mit Netzparametern (begrenzt lauffähig)",
          command=lambda: plot_ebenenmodell_netzparameter(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Lastgaenge",
          command=lambda: plot_lastgaenge(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab7, text="Bilanzen",
          command=lambda: plot_bilanzen(df_knoten, df_verbindungen, df_knoten380, df_verbindungen380,df_leitungen_pronet, df_lastgaenge, df_uw_liste),
          bg=BTN, fg=FG, width=32).pack(pady=6)

tab_thermik = ttk.Frame(notebook)
notebook.add(tab_thermik, text="Thermik")

create_thermische_kabelberechnung(tab_thermik)

tab_abspannung = ttk.Frame(notebook)
notebook.add(tab_abspannung, text="Abspannung")

create_abspannung(tab_abspannung)

tab_simulation = ttk.Frame(notebook)
notebook.add(tab_simulation, text="simulation")

create_simulation(tab_simulation)

tab10 = tk.Frame(notebook, bg=BG)
notebook.add(tab10, text="To Do")

text = tk.Text(
    tab10,
    bg=BG,
    fg=FG,
    insertbackground=FG,      # Cursorfarbe
    selectbackground="#404040",
    relief="flat",
    borderwidth=0,
    font=("Segoe UI", 10),
    wrap="word"
)

text.pack(fill="both", expand=True)

text.insert("1.0", """
GPProfil

To Do
----------
• Bilanzen für Knoten aufstellen
• Erzeuger (Einspeisung) / Verbraucher (Verbrauch) / Durchleiter (Umgesetzte Energie)        
• Bilanz für ganzes Netz aufstellen (Checksumme mit Sammelschienen und gesamte Summe)
• fehlende LXX in original Datei ablegen
• evtl. Pfeile für Lastflüsse und Werte somit als Betrag darstellen (beachte original Pfeile)           
• 3D-Karte mit Einspeisung / Ausspeisung in z-Achse (sinnvoll Einspeisungen lieber horizontal ?)
• Ebenenmodell
    • Absprung in andere Systeme
    • Leitungen aufsteigend sortieren
    • Layer (mittl. Belastung / Ice / Beseilung / Izul_Last) 
• wie wird Auslastung definiert ? (Stunde / Tag / Woche / Monat / Jahr)
    • Index bilden ? genügen Mittelwerte ?
            
----------

Version 0.1
© Georg Püschel
""")

# optional: schreibgeschützt
text.config(state="disabled")


# ------------------------------------------------------
# Automatisches Laden der Standarddateien
# ------------------------------------------------------

def autoload():

    print()
    print("=" * 60)
    print("GPProfil - automatisches Laden")
    print("=" * 60)

    dateien = [
        ("Knoten 110", PFAD_KNOTEN110, load_knoten),
        ("Leitungen 110", PFAD_LEITUNGEN110, load_verbindungen),
        ("Knoten 380", PFAD_KNOTEN380, load_knoten380),
        ("Leitungen 380", PFAD_LEITUNGEN380, load_verbindungen380),
        ("Lastgänge", PFAD_LASTGAENGE, load_lastgaenge),
        ("ProNet", PFAD_LEITUNGEN_PRONET, load_leitungen_pronet),
        ("UW-Liste", PFAD_UWLISTE, load_uw_liste),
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
    dateien = [
        ("Knoten 110", PFAD_KNOTEN110, load_knoten),
        ("Leitungen 110", PFAD_LEITUNGEN110, load_verbindungen),
        ("Knoten 380", PFAD_KNOTEN380, load_knoten380),
        ("Leitungen 380", PFAD_LEITUNGEN380, load_verbindungen380),
        ("Lastgänge", PFAD_LASTGAENGE, load_lastgaenge),
        ("ProNet", PFAD_LEITUNGEN_PRONET, load_leitungen_pronet),
        ("UW-Liste", PFAD_UWLISTE, load_uw_liste),
    ]

    if index >= len(dateien):
        print()
        print("=" * 60)
        print("Automatisches Laden beendet")
        print("=" * 60)
        print()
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
        except Exception as e:
            print("  FEHLER:", e)

    # Erst nach Rückgabe an den Tkinter-Eventloop weitermachen.
    root.after(50, lambda: autoload_async(index + 1))


root.after(600, autoload_async)

root.mainloop()

