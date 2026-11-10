import pandas as pd
import numpy as np
import matplotlib.cm as cm
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches


def plot_leitungssysteme(df_leitungssysteme, leitungssysteme_spalte):

    if df_leitungssysteme is None:
        raise ValueError("Keine Leitungssysteme geladen")

    fig, ax = plt.subplots(figsize=(9, 6))

    # ---------------------------------
    # Daten bereinigen
    # ---------------------------------
    werte = (
        df_leitungssysteme[leitungssysteme_spalte]
        .astype(str)
        .str.replace("Sk.", "", regex=False)
        .str.replace(",", ".", regex=False)
        .replace("#NV", np.nan)
    )

    werte = pd.to_numeric(werte, errors="coerce")

    # ---------------------------------
    # Klasseneinteilung
    # ---------------------------------
    if leitungssysteme_spalte == "Auslegungstemperatur":
        bins = np.linspace(0, 120, 7)
    else:
        bins = np.arange(0, 1500, 11)

    n_classes = len(bins) - 1
    cmap = cm.get_cmap("RdYlGn_r", n_classes)

    # ---------------------------------
    # Punkte plotten
    # ---------------------------------
    for i in range(len(df_leitungssysteme)):

        x = df_leitungssysteme.loc[i, "X-Koordinate"]
        y = df_leitungssysteme.loc[i, "Y-Koordinate"]
        sf = werte.iloc[i]

        if pd.isna(sf):
            continue

        class_idx = np.digitize(sf, bins) - 1
        class_idx = max(0, min(class_idx, n_classes - 1))

        # höchste Klasse hervorheben
        if class_idx == n_classes - 1:
            ax.scatter(
                x, y,
                color="red",
                s=80,
                edgecolors="white",
                linewidths=1.0,
                zorder=3
            )

            # optional: Nummer anzeigen
            # ax.text(
            #     x, y,
            #     str(i + 1),
            #     color="white",
            #     fontsize=8,
            #     ha="center",
            #     va="bottom"
            # )

        else:
            ax.scatter(
                x, y,
                color=cmap(class_idx),
                s=30,
                zorder=1
            )

    # ---------------------------------
    # Legende
    # ---------------------------------
    legend_patches = []

    for i in range(n_classes):
        lower = bins[i]
        upper = bins[i + 1]

        label = f"{lower:.1f} – {upper:.1f}"
        color = cmap(i)

        patch = mpatches.Patch(color=color, label=label)
        legend_patches.append(patch)

    # ---------------------------------
    ax.axis("equal")
    ax.set_xlabel("X [m]")
    ax.set_ylabel("Y [m]")
    ax.set_title(f"Seil: {leitungssysteme_spalte}")
    ax.legend(handles=legend_patches, title="Klassen")

    plt.tight_layout()
    plt.show()