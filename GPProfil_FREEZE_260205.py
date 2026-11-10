# ======================================================
# GPProfil.py – FINAL KOMPLETT
# ======================================================

import tkinter as tk
from tkinter import filedialog, ttk, messagebox
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D  # noqa
from PIL import Image, ImageTk

plt.style.use("dark_background")

# ------------------------------------------------------
# Konstanten
# ------------------------------------------------------
BG = "#1e1e1e"
BTN = "#333333"
FG = "white"
OK = "#00ff88"
ERR = "#ff5555"

G_CONST = 9.81
TRAVERSE_OFFSET = 1.25

SYSTEM_OFFSETS = [-4.0, 4.0]
SEIL_ABSTAENDE = [2.7, 6.2, 9.7]

# ------------------------------------------------------
# Globale Daten
# ------------------------------------------------------
df = None
df_seil = None
sections = []
current_mu = 1.0

# ------------------------------------------------------
# Splash Screen
# ------------------------------------------------------
def show_splash(root, duration_ms=4000):
    splash = tk.Toplevel(root)
    splash.overrideredirect(True)
    splash.configure(bg="black")

    img = Image.open("splash.png").resize((600, 350), Image.LANCZOS)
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
def norm(v):
    n = np.linalg.norm(v)
    return v if n == 0 else v / n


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


def traverse_direction(i):
    if i == 0:
        v = df.loc[1, ["X-Koordinate", "Y-Koordinate"]].values - \
            df.loc[0, ["X-Koordinate", "Y-Koordinate"]].values
    elif i == len(df) - 1:
        v = df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values - \
            df.loc[i - 1, ["X-Koordinate", "Y-Koordinate"]].values
    else:
        v1 = df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values - \
             df.loc[i - 1, ["X-Koordinate", "Y-Koordinate"]].values
        v2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate"]].values - \
             df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values
        v = norm(v1) + norm(v2)

    v = norm(np.append(v, 0))
    return norm(np.array([-v[1], v[0], 0]))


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
# CSV laden
# ------------------------------------------------------
def load_trasse():
    global df
    path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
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
    path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
    if not path:
        return
    df_seil = pd.read_csv(path, sep=";", decimal=",", encoding="latin1", header=None)
    combo_seil["values"] = sorted(df_seil.iloc[2:, 0].unique())
    status_seil.config(text="✔", fg=OK)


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
# 2D Plot X-Y
# ------------------------------------------------------
def plot_2d_xy():
    plt.figure(figsize=(9, 6))
    for i, (s, e) in enumerate(sections):
        plt.plot(df.loc[s:e, "X-Koordinate"],
                 df.loc[s:e, "Y-Koordinate"],
                 "-o", label=f"Spannfeld {i+1}")

    for i in range(len(df)):
        if get_mastfunktion(i) in ["Abspannmast", "Endmast"]:
            plt.text(df.loc[i, "X-Koordinate"],
                     df.loc[i, "Y-Koordinate"],
                     str(i + 1),
                     color="cyan", fontsize=9)

    plt.axis("equal")
    plt.legend()
    plt.title("Trasse X–Y")
    plt.show()

# ------------------------------------------------------
# 2D Profil X-Z (nur ausgewähltes Spannfeld)
# ------------------------------------------------------
def plot_profile_xz():
    idx = section_combo.current()
    if idx < 0:
        messagebox.showinfo("Hinweis", "Bitte Spannfeld auswählen.")
        return

    s, e = sections[idx]
    a = float(entry_a.get())

    x_acc = 0
    xs_all, zs_all = [], []
    x_gok, z_gok = [], []

    for i in range(s, e):
        p1 = df.loc[i, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()
        p2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()

        dx = np.linalg.norm(p2[:2] - p1[:2])

        x_gok += [x_acc, x_acc + dx]
        z_gok += [p1[2], p2[2]]

        p1[2] += df.loc[i, "gemessene Höhe [m]"] - TRAVERSE_OFFSET
        p2[2] += df.loc[i + 1, "gemessene Höhe [m]"] - TRAVERSE_OFFSET

        xs, zs = catenary_xz(p1, p2, a)
        xs_all += list(xs + x_acc)
        zs_all += list(zs)

        x_acc += dx

    plt.figure(figsize=(11, 5))
    plt.plot(xs_all, zs_all, color="yellow", label="Seil")
    plt.plot(x_gok, z_gok, color="white", label="Gelände")
    plt.scatter(x_gok[::2], z_gok[::2], color="cyan", label="Masten")
    plt.legend()
    plt.xlabel("Spannfeldlänge [m]")
    plt.ylabel("Höhe [m]")
    plt.title(f"Profil X–Z – Spannfeld {idx + 1}")
    plt.show()

# ------------------------------------------------------
# 3D Plot Abschnitt
# ------------------------------------------------------
def plot_3d_section():
    idx = section_combo.current()
    if idx < 0:
        messagebox.showinfo("Hinweis", "Bitte Spannfeld auswählen.")
        return

    s, e = sections[idx]
    a = float(entry_a.get())

    fig = plt.figure(figsize=(11, 8))
    ax = fig.add_subplot(111, projection="3d")

    # Gelände
    ax.plot(df.loc[s:e, "X-Koordinate"],
            df.loc[s:e, "Y-Koordinate"],
            df.loc[s:e, "GOK"],
            color="white", label="Gelände")

    for i in range(s, e):
        t1 = traverse_direction(i)
        t2 = traverse_direction(i + 1)

        for j in [i, i + 1]:
            x, y = df.loc[j, ["X-Koordinate", "Y-Koordinate"]]
            z0 = df.loc[j, "GOK"]
            zt = z0 + df.loc[j, "gemessene Höhe [m]"]
            ztr = zt - TRAVERSE_OFFSET

            ax.plot([x, x], [y, y], [z0, zt], color="cyan", linewidth=2)

            t = traverse_direction(j)
            for sys in SYSTEM_OFFSETS:
                ax.plot([x + sys*t[0], x - sys*t[0]],
                        [y + sys*t[1], y - sys*t[1]],
                        [ztr, ztr], color="orange", linewidth=2)

        for sys in SYSTEM_OFFSETS:
            for d in SEIL_ABSTAENDE:
                p1 = df.loc[i, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()
                p2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()

                p1[2] += df.loc[i, "gemessene Höhe [m]"] - TRAVERSE_OFFSET
                p2[2] += df.loc[i + 1, "gemessene Höhe [m]"] - TRAVERSE_OFFSET

                p1 += (sys + d) * t1
                p2 += (sys + d) * t2

                xs, zs = catenary_xz(p1, p2, a)
                ax.plot(
                    p1[0] + xs*(p2[0]-p1[0])/xs[-1],
                    p1[1] + xs*(p2[1]-p1[1])/xs[-1],
                    zs, color="yellow")

    set_axes_equal_3d(ax)
    ax.view_init(20, 45)
    plt.title(f"3D Abschnitt – Spannfeld {idx + 1}")
    plt.show()

# ------------------------------------------------------
# 3D Mast mit Kräften
# ------------------------------------------------------
def plot_mast_3d():
    idx = mast_combo.current()
    if idx < 0:
        messagebox.showinfo("Hinweis", "Bitte Mast auswählen.")
        return

    a = float(entry_a.get())
    H = a * current_mu * G_CONST

    x, y = df.loc[idx, ["X-Koordinate", "Y-Koordinate"]]
    z0 = df.loc[idx, "GOK"]
    zt = z0 + df.loc[idx, "gemessene Höhe [m]"]
    ztr = zt - TRAVERSE_OFFSET
    t = traverse_direction(idx)

    fig = plt.figure(figsize=(7, 8))
    ax = fig.add_subplot(111, projection="3d")

    # Gelände
    ax.plot([x - 15, x + 15], [y, y], [z0, z0],
            color="saddlebrown", linewidth=3)

    # Mast
    ax.plot([x, x], [y, y], [z0, zt], color="cyan", linewidth=4)

    # Traverse
    for sys in SYSTEM_OFFSETS:
        ax.plot([x + sys*t[0], x - sys*t[0]],
                [y + sys*t[1], y - sys*t[1]],
                [ztr, ztr], color="orange", linewidth=4)

    # Kräfte
    F_ref = 10000.0
    L_ref = 5.0

    for sys in SYSTEM_OFFSETS:
        for d in SEIL_ABSTAENDE:
            for side in [-1, 1]:
                Fx = side * H * t[0]
                Fy = side * H * t[1]
                Fz = -current_mu * G_CONST * 10

                F_plot = np.array([Fx, Fy, Fz]) / F_ref * L_ref

                ax.quiver(
                    x + (sys + d) * t[0],
                    y + (sys + d) * t[1],
                    ztr,
                    F_plot[0], F_plot[1], F_plot[2],
                    color="red",
                    linewidth=2,
                    arrow_length_ratio=0.25
                )

    set_axes_equal_3d(ax)
    ax.view_init(20, 45)
    plt.title(f"Mast {idx + 1} – Seilkräfte")
    plt.show()

# ------------------------------------------------------
# GUI
# ------------------------------------------------------
root = tk.Tk()
root.withdraw()
show_splash(root, 4000)
root.after(4000, root.deiconify)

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

tk.Label(f, text="Krümmung a₁", bg=BG, fg=FG).grid(row=2, column=0)
entry_a = tk.Entry(f)
entry_a.insert(0, "800")
entry_a.grid(row=2, column=1)

tk.Label(f, text="Seiltyp", bg=BG, fg=FG).grid(row=3, column=0)
combo_seil = ttk.Combobox(f, state="readonly")
combo_seil.grid(row=3, column=1)
combo_seil.bind("<<ComboboxSelected>>", on_seiltyp_select)

tk.Label(f, text="Nennquerschnitt", bg=BG, fg=FG).grid(row=4, column=0)
combo_nq = ttk.Combobox(f, state="readonly")
combo_nq.grid(row=4, column=1)
combo_nq.bind("<<ComboboxSelected>>", on_nq_select)

label_mu = tk.Label(f, text="G = – kg/m", bg=BG, fg=FG)
label_mu.grid(row=5, column=0, columnspan=2)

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
          command=plot_2d_xy,
          bg=BTN, fg=FG, width=32).pack(pady=6)

section_combo = ttk.Combobox(tab3, state="readonly", width=40)
section_combo.pack(pady=10)

tk.Button(tab3, text="3D Plot Abschnitt",
          command=plot_3d_section,
          bg=BTN, fg=FG, width=32).pack(pady=6)

tk.Button(tab3, text="2D Profil X–Z",
          command=plot_profile_xz,
          bg=BTN, fg=FG, width=32).pack(pady=6)

# Mast
tab4 = tk.Frame(notebook, bg=BG)
notebook.add(tab4, text="Mast")
mast_combo = ttk.Combobox(tab4, state="readonly", width=40)
mast_combo.pack(pady=10)

tk.Button(tab4, text="3D Mast mit Kräften",
          command=plot_mast_3d,
          bg=BTN, fg=FG, width=32).pack(pady=10)

root.mainloop()















