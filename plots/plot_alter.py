# plots/plot_alter.py

import pandas as pd
import numpy as np
import matplotlib.cm as cm
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

def plot_alter(df_schaden):
    """
    2D-Lageplan der Altersstruktur (X–Y)
    """

    if df_schaden is None:
        raise ValueError("Keine Altersdaten geladen")

    plt.figure(figsize=(9, 6))

    # Klassengrenzen
    sf_values = df_schaden["Alter"].dropna()
    sf_min = sf_values.min()
    sf_max = sf_values.max()
    bins = np.linspace(sf_min, sf_max, 7)

    # Colormap
    cmap = cm.get_cmap("RdYlGn_r", 6)

    for i in range(len(df_schaden)):

        x = df_schaden.loc[i, "X-Koordinate"]
        y = df_schaden.loc[i, "Y-Koordinate"]
        sf = df_schaden.loc[i, "Alter"]

        if pd.isna(sf):
            continue

        class_idx = np.digitize(sf, bins) - 1
        class_idx = min(class_idx, 5)

        color = cmap(class_idx)

        plt.scatter(x, y, color=color)

        legend_patches = []

    for i in range(len(bins) - 1):
        lower = bins[i]
        upper = bins[i + 1]

        label = f"{lower:.1f} – {upper:.1f}"

        color = cmap(i)

        patch = mpatches.Patch(color=color, label=label)
        legend_patches.append(patch)

    plt.axis("equal")
    plt.xlabel("X [m]")
    plt.ylabel("Y [m]")
    plt.title("Altersübersicht (X–Y)")
    plt.legend(handles=legend_patches, title="Alter")
    plt.tight_layout()
    plt.show()