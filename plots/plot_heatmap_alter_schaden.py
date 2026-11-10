# plots/plot_heatmap_alter_schaden.py

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def plot_heatmap_alter_schaden(df_schaden):
    """
    Heatmap: Alter vs Schadensfaktor
    """

    if df_schaden is None:
        raise ValueError("Daten nicht geladen")

    # -------------------------
    # Spalten finden
    # -------------------------
    col_alter = None
    for col in df_schaden.columns:
        if "alter" in col.lower():
            col_alter = col
            break

    if col_alter is None:
        raise ValueError("Alter-Spalte nicht gefunden")

    # -------------------------
    # Daten vorbereiten
    # -------------------------
    alter = pd.to_numeric(df_schaden[col_alter], errors="coerce")
    schaden = df_schaden["Schadensfaktor"]

    # gleiche Länge sicherstellen
    n = min(len(alter), len(schaden))
    alter = alter[:n]
    schaden = schaden[:n]

    mask = (~pd.isna(alter)) & (~pd.isna(schaden))
    alter = alter[mask]
    schaden = schaden[mask]

    # -------------------------
    # Binning
    # -------------------------
    x_bins = np.arange(0, int(alter.max()) + 5, 5)   # Alter in 5er Klassen
    y_bins = np.linspace(schaden.min(), schaden.max(), 10)

    H, xedges, yedges = np.histogram2d(alter, schaden, bins=[x_bins, y_bins])

    # -------------------------
    # Plot
    # -------------------------
    plt.figure(figsize=(9, 6))

    plt.imshow(
        H.T,
        origin="lower",
        aspect="auto",
        extent=[xedges[0], xedges[-1], yedges[0], yedges[-1]]
    )

    plt.colorbar(label="Anzahl Masten")

    plt.xlabel("Alter [Jahre]")
    plt.ylabel("Schadensfaktor")
    plt.title("Heatmap: Alter vs. Schaden")

    plt.tight_layout()
    plt.show()