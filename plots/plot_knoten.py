import re
import pandas as pd
import matplotlib.pyplot as plt


def plot_knoten(df_knoten, df_verbindungen):

    if df_knoten is None:
        raise ValueError("Keine Knotendaten geladen.")

    if df_verbindungen is None:
        raise ValueError("Keine Verbindungsdaten geladen.")

    fig, ax = plt.subplots(figsize=(12, 9))
    fig.patch.set_facecolor("black")
    ax.set_facecolor("black")

    # ------------------------------------------------------
    # Spalten bereinigen
    # ------------------------------------------------------
    df_knoten.columns = df_knoten.columns.str.strip()
    df_verbindungen.columns = df_verbindungen.columns.str.strip()

    knoten = df_knoten.set_index("UW / Knoten")

    fehlende = set()

    # ------------------------------------------------------
    # Leitungen
    # ------------------------------------------------------
    for _, row in df_verbindungen.iterrows():

        start = str(row["Start"]).strip()
        ziel = str(row["Ziel"]).strip()

        if start not in knoten.index:
            fehlende.add(start)
            continue

        if ziel not in knoten.index:
            fehlende.add(ziel)
            continue

        try:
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

        except Exception:
            print(f"Koordinatenfehler: {start} -> {ziel}")
            continue

        # Leitung mit Pfeil Start -> Ziel
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(
                arrowstyle="-|>",
                color="white",
                lw=1,
                mutation_scale=8,
                shrinkA=2,
                shrinkB=2
            ),
            zorder=1
        )

        # Leitungsnummer
        if "Leitung" in row.index:

            ax.text(
                (x1 + x2) / 2,
                (y1 + y2) / 2,
                str(row["Leitung"]),
                fontsize=6,
                color="cyan",
                ha="center",
                va="center",
                bbox=dict(
                    facecolor="black",
                    edgecolor="none",
                    alpha=0.7,
                    pad=1
                ),
                zorder=3
            )

    ax.relim()
    ax.autoscale_view()

    # ------------------------------------------------------
    # Knoten
    # ------------------------------------------------------
    bereits_gezeichnet = set()

    for _, row in df_knoten.iterrows():

        try:
            x = float(row["X"])
            y = float(row["Y"])
        except Exception:
            continue

        full = str(row["UW / Knoten"]).strip()

        # --------------------------------------------------
        # Hilfsknoten K1, K2, ...
        # --------------------------------------------------
        if re.fullmatch(r"K\d+", full):

            ax.annotate(
                full,
                (x, y),
                xytext=(8, 0),
                textcoords="offset points",
                fontsize=4,
                color="white",
                va="center",
                zorder=6
            )

            continue

        # --------------------------------------------------
        # UW nur einmal darstellen
        # (z.B. "Ndf 1", "Ndf 2" -> "Ndf")
        # --------------------------------------------------
        anzeigename = re.sub(r"\s+\d+$", "", full)

        if anzeigename in bereits_gezeichnet:
            continue

        bereits_gezeichnet.add(anzeigename)

        ax.text(
            x,
            y,
            anzeigename,
            fontsize=10,
            fontweight="bold",
            color="white",
            ha="center",
            va="center",
            zorder=6
        )

    # ------------------------------------------------------
    # Fehlende Knoten
    # ------------------------------------------------------
    if fehlende:
        print("\nNicht gefundene Knoten:")
        for k in sorted(fehlende):
            print(" -", k)

    ax.set_aspect("equal")
    ax.set_xlabel("X", color="white")
    ax.set_ylabel("Y", color="white")
    ax.set_title("Knotenkarte", color="white")

    ax.tick_params(colors="white")

    for spine in ax.spines.values():
        spine.set_color("white")

    ax.grid(color="gray", alpha=0.25, linestyle="--")

    xmin = df_knoten["X"].astype(float).min()
    xmax = df_knoten["X"].astype(float).max()
    ymin = df_knoten["Y"].astype(float).min()
    ymax = df_knoten["Y"].astype(float).max()

    dx = xmax - xmin
    dy = ymax - ymin

    ax.set_xlim(xmin - 0.05 * dx, xmax + 0.05 * dx)
    ax.set_ylim(ymin - 0.05 * dy, ymax + 0.05 * dy)

    plt.tight_layout()
    plt.show()