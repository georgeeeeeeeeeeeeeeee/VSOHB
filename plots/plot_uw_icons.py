import os
import re
import pandas as pd
import numpy as np

import matplotlib.pyplot as plt
from matplotlib.offsetbox import OffsetImage, AnnotationBbox
from config import GPROFIL_ASSETS_DIR


# ---------------------------------------------------------
# Zuordnung UW-Art -> Icon-Datei
# ---------------------------------------------------------

ICONS = {
    "PVA": "pva.png",
    "Wind": "wind.png",
    "Ort": "ort.png",
    "BioKW": "biokw.png",
    "Batterie": "batterie.png",
    "PtH": "pth.png"
}


# ---------------------------------------------------------
# Icons zeichnen
# ---------------------------------------------------------

def plot_uw_icons(
        ax,
        df_knoten,
        df_verbindungen,
        df_uw_liste,
        icon_zoom=0.05,
        offset_x=0,
        offset_y=0,
        spacing=0.5):

    if df_knoten is None:
        return

    if df_uw_liste is None:
        return

    # -----------------------------------------------------

    df_knoten = df_knoten.copy()
    df_uw_liste = df_uw_liste.copy()

    df_knoten.columns = df_knoten.columns.str.strip()
    df_uw_liste.columns = df_uw_liste.columns.str.strip()

    # -----------------------------------------------------
    # Pfad zum Icon-Verzeichnis
    # -----------------------------------------------------

    icon_dir = str(GPROFIL_ASSETS_DIR / "icons")

    # -----------------------------------------------------
    # Knotenindex
    # -----------------------------------------------------

    knoten = df_knoten.set_index("UW / Knoten")

    for name in knoten.index:
        print(repr(name))

    # -----------------------------------------------------
    # Alle UWs
    # -----------------------------------------------------

    for _, uw in df_uw_liste.iterrows():

        if pd.isna(uw["UW"]):
            continue

        uw_name = str(uw["UW"]).strip()

        art = str(uw["Art"]).strip()

        if art == "":
            continue

        # -------------------------------------------------
        # Passenden Knoten suchen
        # -------------------------------------------------

        gefunden = None

        for name in knoten.index:

            anzeigename = re.sub(r"\s+\d+$", "", str(name)).strip()
            uw_name = str(uw["UW"]).strip()

            if anzeigename.upper() == uw_name.upper():
                gefunden = name
                break

        if gefunden is None:
            continue

        punkt = knoten.loc[gefunden]

        # Nur wenn mehrere Datensätze gefunden wurden
        if isinstance(punkt, pd.DataFrame):
            punkt = punkt.iloc[0]

        x = float(punkt["X"])
        y = float(punkt["Y"])

        dx_sum = 0.0
        anzahl = 0
        dy_sum = 0.0

        for _, l in df_verbindungen.iterrows():

            start = str(l["Start"]).strip()
            ziel  = str(l["Ziel"]).strip()

            start_cmp = re.sub(r"\s+\d+$", "", start).strip().upper()
            ziel_cmp  = re.sub(r"\s+\d+$", "", ziel).strip().upper()
            uw_cmp    = re.sub(r"\s+\d+$", "", gefunden).strip().upper()

            if start_cmp != uw_cmp and ziel_cmp != uw_cmp:
                continue

            anderer = ziel if start_cmp == uw_cmp else start

            if anderer not in knoten.index:
                continue

            p = knoten.loc[anderer]

            if isinstance(p, pd.DataFrame):
                p = p.iloc[0]

            dx = float(p["X"]) - x
            dy = float(p["Y"]) - y

            länge = np.hypot(dx, dy)

            if länge == 0:
                continue

            dx_sum += dx / länge
            dy_sum += dy / länge
            anzahl += 1

            print(gefunden, "Leitungen:", anzahl)

        länge = np.hypot(dx_sum, dy_sum)

        if länge > 0:
            dx_sum /= länge
            dy_sum /= länge

        abstand = 1.5

        offset_x = -dx_sum * abstand
        offset_y = -dy_sum * abstand 

        # -------------------------------------------------
        # Mehrere Arten zerlegen
        # -------------------------------------------------

        arten = [
            a.strip()
            for a in art.split("+")
        ]

        # -------------------------------------------------
        # Icons zeichnen
        # -------------------------------------------------

        for i, a in enumerate(arten):

            if a not in ICONS:
                continue

            datei = os.path.join(
                icon_dir,
                ICONS[a]
            )

            if not os.path.exists(datei):
                print(f"Icon fehlt: {datei}")
                continue

            bild = plt.imread(datei)

            imagebox = OffsetImage(
                bild,
                zoom=icon_zoom
            )

            print(f"UW={gefunden}, x={x:.1f}, y={y:.1f}, offset=({offset_x:.1f},{offset_y:.1f}), Arten={arten}")

            ab = AnnotationBbox(
                imagebox,
                (
                    x + offset_x + i * spacing,
                    y + offset_y
                ),
                frameon=False,
                box_alignment=(0.5, 0.5),
                zorder=100
            )

            print(icon_dir)
            print(os.listdir(icon_dir))

            ax.add_artist(ab)
