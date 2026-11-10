import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.cm as cm
import matplotlib.colors as colors
import re
from matplotlib.lines import Line2D
from mpl_toolkits.axes_grid1 import make_axes_locatable


def plot_knoten_auslastung2(
        df_knoten,
        df_verbindungen,
        df_lastgaenge,
        df_leitungen_pronet,
        start=None,
        ende=None,
        statistik="mittel"):

    if df_knoten is None:
        raise ValueError("Keine Knotendaten geladen.")

    if df_verbindungen is None:
        raise ValueError("Keine Verbindungsdaten geladen.")

    if df_lastgaenge is None:
        raise ValueError("Keine Lastgänge geladen.")

    fig, ax = plt.subplots(figsize=(16,10))

    # --------------------------------------------------
    # Spalten bereinigen
    # --------------------------------------------------

    df_knoten.columns = df_knoten.columns.str.strip()
    df_verbindungen.columns = df_verbindungen.columns.str.strip()

    # --------------------------------------------------
    # Lastgänge lokal aufbereiten
    # --------------------------------------------------

    daten = df_lastgaenge.copy()

    # MultiIndex -> Leitung Nr verwenden
    neue_spalten = ["Datum"]

    for col in daten.columns[1:]:
        neue_spalten.append(col[1])      # L1, L2, L3 ...

    daten.columns = neue_spalten

    # Doppelte Leitungsnamen entfernen (erste Spalte behalten)
    daten = daten.loc[:, ~daten.columns.duplicated()]

    # Erste Zeile (MW) entfernen
    daten = daten.iloc[1:].reset_index(drop=True)

    # Datum
    daten["Datum"] = pd.to_datetime(
        daten["Datum"],
        dayfirst=True,
        errors="coerce"
    )

    # Alle Lastgänge numerisch
    for col in daten.columns[1:]:

        daten[col] = pd.to_numeric(
            daten[col].astype(str).str.replace(",", ".", regex=False),
            errors="coerce"
        )

    # --------------------------------------------------
    # Knotenindex
    # --------------------------------------------------

    knoten = df_knoten.set_index("UW / Knoten")

    # --------------------------------------------------
    # Statistik jeder Leitung berechnen
    # --------------------------------------------------

    # Zuordnung Leitung -> TID
    leitung2tid = (
        df_verbindungen
        .set_index("Leitung")["TID"]
        if "TID" in df_verbindungen.columns
        else
        df_verbindungen.set_index("Leitung")["LTH_TID"]
    )

    pronet = (
        df_leitungen_pronet
        .drop_duplicates(subset="LTH_TID")
        .set_index("LTH_TID")
    )

    leitung2izul = pronet["Izul_Last"].to_dict()

    werte = {}

    for _, row in df_verbindungen.iterrows():

        leitung = str(row["Leitung"]).strip()

        if leitung not in daten.columns:
            continue

        tid = int(leitung2tid[leitung])

        serie = pd.to_numeric(
            daten[leitung],
            errors="coerce"
        ).abs()

        if tid not in werte:
            werte[tid] = []

        werte[tid].append(serie)

    werte_tid = {}

    for tid, serien in werte.items():

        serie = pd.concat(serien, axis=1).max(axis=1)

        if statistik.lower() == "max":
            wert = serie.max()

        elif statistik.lower() == "min":
            wert = serie.min()

        else:
            wert = serie.mean()

        izul = leitung2izul.get(tid, np.nan)

        if pd.isna(izul) or izul <= 0:
            continue

        werte_tid[tid] = float(wert / izul)

    werte = werte_tid

    # --------------------------------------------------
    # Farbskala
    # --------------------------------------------------

    minimum = min(werte.values())
    maximum = max(werte.values())

    norm = colors.Normalize(
        vmin=minimum,
        vmax=maximum
    )

    cmap = cm.get_cmap("turbo")

    fehlende = set()

    # --------------------------------------------------
    # Leitungen zeichnen
    # --------------------------------------------------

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

            print(f"Koordinatenfehler {start} -> {ziel}")
            continue

        tid = int(row["TID"] if "TID" in row else row["LTH_TID"])

        if tid not in werte:
            farbe = "lightgray"
            mw = np.nan
        else:
            mw = werte[tid]
            farbe = cmap(norm(mw))

        # Leitung
        ax.plot(
            [x1, x2],
            [y1, y2],
            color=farbe,
            linewidth=3,
            solid_capstyle="round",
            zorder=1
        )

        # Leitungsnummer
        mx = (x1 + x2) / 2
        my = (y1 + y2) / 2

        leitung = str(row["Leitung"]).strip()

        ax.text(
            mx,
            my,
            leitung,
            fontsize=6,
            color="white",
            ha="center",
            va="center",
            bbox=dict(
                facecolor="black",
                alpha=0.7,
                edgecolor="none",
                pad=1
            ),
            zorder=5
        )

        # MW-Wert leicht versetzt darunter
        if not np.isnan(mw):

            ax.text(
                mx,
                my - 120,
                f"{mw*100:.0f} %",
                fontsize=7,
                color=farbe,
                ha="center",
                va="center",
                fontweight="bold",
                bbox=dict(
                    facecolor="black",
                    alpha=0.5,
                    edgecolor="none",
                    pad=0.8
                ),
                zorder=5
            )
    # --------------------------------------------------
    # Knoten zeichnen
    # --------------------------------------------------

    bereits_gezeichnet = set()

    for _, row in df_knoten.iterrows():

        try:
            x = float(row["X"])
            y = float(row["Y"])
        except Exception:
            continue

        full = str(row["UW / Knoten"]).strip()

        # Hilfsknoten K1, K2, ... überhaupt nicht beschriften
        if re.fullmatch(r"K\d+", full):
            continue

        # Nummer am Ende entfernen
        anzeigename = re.sub(r"\s+\d+$", "", full)

        # UW nur einmal beschriften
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
            zorder=11
        )

    # --------------------------------------------------
    # Colorbar
    # --------------------------------------------------

    divider = make_axes_locatable(ax)

    cax = divider.append_axes(
        "right",
        size="3%",
        pad=0.20
    )

    sm = cm.ScalarMappable(
        cmap=cmap,
        norm=norm
    )

    sm.set_array([])

    cb = plt.colorbar(
        sm,
        cax=cax
    )

    cb.set_label(
        "Relative Leitungsauslastung [%]",
        fontsize=11
    )

    # --------------------------------------------------
    # Fehlende Knoten
    # --------------------------------------------------

    if fehlende:

        print("\nNicht gefundene Knoten:")

        for k in sorted(fehlende):
            print(" -", k)

    # --------------------------------------------------
    # Statistik
    # --------------------------------------------------

    statistik_text = (
        f"Leitungen: {len(werte)}\n"
        f"Mittel: {100*np.mean(list(werte.values())):.1f} %\n"
        f"Maximum: {100*np.max(list(werte.values())):.1f} %\n"
        f"Minimum: {100*np.min(list(werte.values())):.1f} %"
    )

    ax.text(
        0.01,
        0.99,
        statistik_text,
        transform=ax.transAxes,
        ha="left",
        va="top",
        fontsize=10,
        color="white",
        bbox=dict(
            facecolor="black",
            alpha=0.75,
            edgecolor="gray"
        )
    )

    # --------------------------------------------------
    # Zeitraum
    # --------------------------------------------------

    if start is not None and ende is not None:

        titel = (
            f"Knotenkarte - {statistik.capitalize()} Leitungslast\n"
            f"{start.strftime('%d.%m.%Y')} bis {ende.strftime('%d.%m.%Y')}"
        )

    else:

        titel = (
            f"Knotenkarte - {statistik.capitalize()} Leitungslast [%]\n"
            "Gesamter Lastgang 2025"
        )

    ax.set_title(
        titel,
        fontsize=18,
        fontweight="bold"
    )

    # --------------------------------------------------
    # Achsen
    # --------------------------------------------------

    ax.set_aspect("equal")

    ax.set_xlabel("X [m]")
    ax.set_ylabel("Y [m]")

    ax.grid(
        color="gray",
        linestyle="--",
        alpha=0.3
    )

    fig.subplots_adjust(
        left=0.05,
        right=0.92,
        bottom=0.06,
        top=0.93
    )
    plt.show()