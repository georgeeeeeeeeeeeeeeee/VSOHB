import re
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.colors import LinearSegmentedColormap


def plot_knoten_beseilung(df_knoten, df_verbindungen):

    if df_knoten is None:
        raise ValueError("Keine Knotendaten geladen.")

    if df_verbindungen is None:
        raise ValueError("Keine Verbindungsdaten geladen.")

    fig, ax = plt.subplots(figsize=(16,10))

    df_knoten = df_knoten.copy()
    df_verbindungen = df_verbindungen.copy()

    df_knoten.columns = df_knoten.columns.str.strip()
    df_verbindungen.columns = df_verbindungen.columns.str.strip()

    knoten = df_knoten.set_index("UW / Knoten")

    fehlende = set()

    # ----------------------------------------------------
    # Tragfähigkeiten numerisch
    # ----------------------------------------------------

    df_verbindungen["Tragfaehigkeit MW"] = pd.to_numeric(
        df_verbindungen["Tragfaehigkeit MW"].astype(str).str.replace(",", "."),
        errors="coerce"
    )

    df_verbindungen["Tragfaehigkeit A"] = pd.to_numeric(
        df_verbindungen["Tragfaehigkeit A"].astype(str).str.replace(",", "."),
        errors="coerce"
    )

    # ----------------------------------------------------
    # eindeutige Beseilungen
    # ----------------------------------------------------

    typen = (
        df_verbindungen[
            [
                "kleinstes Leiterseil",
                "Tragfaehigkeit MW",
                "Tragfaehigkeit A"
            ]
        ]
        .drop_duplicates()
        .sort_values("Tragfaehigkeit MW")
        .reset_index(drop=True)
    )

    import matplotlib.cm as cm

    # ----------------------------------------------------
    # Farben nach Tragfähigkeit (Turbo invertiert)
    # klein = rot
    # groß = blau
    # ----------------------------------------------------

    typen = (
        df_verbindungen[
            [
                "kleinstes Leiterseil",
                "Tragfaehigkeit MW",
                "Tragfaehigkeit A"
            ]
        ]
        .drop_duplicates()
        .sort_values("Tragfaehigkeit MW")
        .reset_index(drop=True)
    )

    ANZAHL_FARBEN = len(typen)

    cmap = cm.get_cmap("turbo", ANZAHL_FARBEN)

    farben = {}
    legende = []

    for i, (_, r) in enumerate(typen.iterrows()):

        seil = str(r["kleinstes Leiterseil"]).strip()

        if seil.lower().startswith("unter"):
            farbe = "white"
        else:
            # Turbo liefert:
            # klein -> violett/blau
            # groß -> rot
            # daher invertieren
            farbe = cmap(ANZAHL_FARBEN - 1 - i)

        farben[seil] = farbe

        mw = r["Tragfaehigkeit MW"]
        amp = r["Tragfaehigkeit A"]

        legende.append(
            Line2D(
                [0], [0],
                color=farbe,
                lw=4,
                label=f"{seil:<22} {mw:.0f} MW   {amp:.0f} A"
            )
        )

    # ----------------------------------------------------
    # Leitungen zeichnen
    # ----------------------------------------------------

    for _, row in df_verbindungen.iterrows():

        start = str(row["Start"]).strip()
        ziel = str(row["Ziel"]).strip()

        if start not in knoten.index:
            fehlende.add(start)
            continue

        if ziel not in knoten.index:
            fehlende.add(ziel)
            continue

        p1 = knoten.loc[start]
        p2 = knoten.loc[ziel]

        if isinstance(p1, pd.DataFrame):
            p1 = p1.iloc[0]

        if isinstance(p2, pd.DataFrame):
            p2 = p2.iloc[0]

        x1 = float(p1["X"])
        y1 = float(p1["Y"])

        x2 = float(p2["X"])
        y2 = float(p2["Y"])

        seiltyp = str(row["kleinstes Leiterseil"]).strip()

        # ----------------------------------------
        # Unterspannung immer weiß
        # ----------------------------------------

        if seiltyp.lower().startswith("unter"):
            farbe = "white"
        else:
            farbe = farben.get(seiltyp, "white")

        dx = x2 - x1
        dy = y2 - y1

        laenge = np.hypot(dx, dy)

        if laenge == 0:
            continue

        nx = -dy / laenge
        ny = dx / laenge

        # ----------------------------------------
        # Doppelstrich nur bei 2x...
        # ----------------------------------------

        if seiltyp.startswith("2x"):

            abstand = 0.1

            ax.plot(
                [x1 + nx * abstand, x2 + nx * abstand],
                [y1 + ny * abstand, y2 + ny * abstand],
                color=farbe,
                linewidth=0.4,
                solid_capstyle="round",
                zorder=1
            )

            ax.plot(
                [x1 - nx * abstand, x2 - nx * abstand],
                [y1 - ny * abstand, y2 - ny * abstand],
                color=farbe,
                linewidth=0.4,
                solid_capstyle="round",
                zorder=1
            )

        else:

            ax.plot(
                [x1, x2],
                [y1, y2],
                color=farbe,
                linewidth=0.4,
                solid_capstyle="round",
                zorder=1
            )

    # ----------------------------------------------------
    # Knoten beschriften
    # ----------------------------------------------------

    bereits_gezeichnet = set()
    idx = 0

    for _, row in df_knoten.iterrows():

        full = str(row["UW / Knoten"]).strip()

        # Nur Hilfsknoten K1, K2, K3 ...
        if re.fullmatch(r"K\d+", full):
            continue

        # Nummern entfernen (z.B. "Ndf 1" -> "Ndf")
        anzeigename = re.sub(r"\s+\d+$", "", full)

        # jeden UW-Namen nur einmal zeichnen
        if anzeigename in bereits_gezeichnet:
            continue

        bereits_gezeichnet.add(anzeigename)

        x = float(row["X"])
        y = float(row["Y"])

        ax.text(
            x,
            y,
            anzeigename,
            fontsize=11,
            fontweight="bold",
            color="white",
            ha="center",
            va="center",
            bbox=dict(
                facecolor="black",
                edgecolor="none",
                alpha=0.65,
                pad=1.2
            ),
            zorder=20
        )

    # ----------------------------------------------------
    # Fehlende Knoten ausgeben
    # ----------------------------------------------------

    if fehlende:
        print("\nNicht gefundene Knoten:")
        for k in sorted(fehlende):
            print("  -", k)

    # ----------------------------------------------------
    # Legende
    # ----------------------------------------------------

    ax.legend(
        handles=legende,
        title="Beseilung / Tragfähigkeit",
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        fontsize=8,
        title_fontsize=10
    )

    # ----------------------------------------------------
    # Achsen
    # ----------------------------------------------------

    ax.set_aspect("equal")

    ax.set_xlabel("X-Koordinate [m]")
    ax.set_ylabel("Y-Koordinate [m]")

    ax.set_title(
        "Knotenkarte mit Beseilung (theoretische Tragfähigkeiten)",
        fontsize=18,
        fontweight="bold"
    )

    ax.grid(
        color="gray",
        linestyle="--",
        alpha=0.25
    )

    plt.tight_layout()
    plt.show()