import re
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.colors as colors


def plot_knoten_ampacity_differenz_pronet(
        df_knoten,
        df_verbindungen,
        df_leitungen_pronet):

    if df_knoten is None:
        raise ValueError("Keine Knotendaten geladen.")

    if df_verbindungen is None:
        raise ValueError("Keine Verbindungsdaten geladen.")

    if df_leitungen_pronet is None:
        raise ValueError("Keine ProNet-Daten geladen.")

    fig, ax = plt.subplots(figsize=(16, 10))
    plt.subplots_adjust(right=0.78)

    df_knoten = df_knoten.copy()
    df_verbindungen = df_verbindungen.copy()
    df_leitungen_pronet = df_leitungen_pronet.copy()

    df_knoten.columns = df_knoten.columns.str.strip()
    df_verbindungen.columns = df_verbindungen.columns.str.strip()
    df_leitungen_pronet.columns = df_leitungen_pronet.columns.str.strip()

    knoten = df_knoten.set_index("UW / Knoten")

    df_leitungen_pronet["Izul_Last"] = pd.to_numeric(
        df_leitungen_pronet["Izul_Last"]
        .astype(str)
        .str.replace(",", "."),
        errors="coerce"
    )

    df_verbindungen["Tragfaehigkeit A"] = pd.to_numeric(
        df_verbindungen["Tragfaehigkeit A"]
        .astype(str)
        .str.replace(",", "."),
        errors="coerce"
    )

    pronet = (
        df_leitungen_pronet
        .drop_duplicates(subset="LTH_TID")
        .set_index("LTH_TID")
    )

    # ----------------------------------------------------
    # Farbskala nur aus den tatsächlich geplotteten Leitungen
    # ----------------------------------------------------

    geplottete_ampacity = []

    for _, row in df_verbindungen.iterrows():

        if "TID" in row.index:
            tid = row["TID"]
        elif "LTH_TID" in row.index:
            tid = row["LTH_TID"]
        else:
            continue

        try:
            tid = int(tid)
        except Exception:
            continue

        if tid not in pronet.index:
            continue

        info = pronet.loc[tid]

        if isinstance(info, pd.DataFrame):
            info = info.iloc[0]

        amp_pronet = pd.to_numeric(info["Izul_Last"], errors="coerce")
        amp_bestand = pd.to_numeric(row["Tragfaehigkeit A"], errors="coerce")

        # Nur gültige Differenzen für die Farbskala sammeln
        if (not pd.isna(amp_pronet) and
            not pd.isna(amp_bestand) and
            amp_pronet != 0 and
            amp_bestand != 0):

            diff = amp_pronet - amp_bestand
            geplottete_ampacity.append(diff)

    if len(geplottete_ampacity) == 0:
        vmin = 0
        vmax = 1
    else:
        vmin = min(geplottete_ampacity)
        vmax = max(geplottete_ampacity)

    norm = colors.Normalize(vmin=vmin, vmax=vmax)
    cmap = plt.get_cmap("turbo_r")

    fehlende = set()

    klickdaten = []

    # ----------------------------------------------------
    # Leitungen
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

        if "TID" in row.index:
            tid = row["TID"]
        elif "LTH_TID" in row.index:
            tid = row["LTH_TID"]
        else:
            continue

        try:
            tid = int(tid)
        except Exception:
            continue

        if tid not in pronet.index:
            farbe = "gray"
            info = None

        else:

            info = pronet.loc[tid]

            if isinstance(info, pd.DataFrame):
                info = info.iloc[0]

            amp_pronet = pd.to_numeric(info["Izul_Last"], errors="coerce")
            amp_bestand = pd.to_numeric(row["Tragfaehigkeit A"], errors="coerce")

            if (pd.isna(amp_pronet) or
                pd.isna(amp_bestand) or
                amp_pronet == 0 or
                amp_bestand == 0):

                farbe = "gray"

            else:
                diff = amp_pronet - amp_bestand
                farbe = cmap(norm(diff))
                
        seiltyp = str(row["kleinstes Leiterseil"]).strip()

        dx = x2 - x1
        dy = y2 - y1

        laenge = np.hypot(dx, dy)

        if laenge == 0:
            continue

        nx = -dy / laenge
        ny = dx / laenge

        if seiltyp.startswith("2x"):

            abstand = 0.10

            l1, = ax.plot(
                [x1 + nx * abstand, x2 + nx * abstand],
                [y1 + ny * abstand, y2 + ny * abstand],
                color=farbe,
                linewidth=0.5,
                picker=5
            )

            l2, = ax.plot(
                [x1 - nx * abstand, x2 - nx * abstand],
                [y1 - ny * abstand, y2 - ny * abstand],
                color=farbe,
                linewidth=0.5,
                picker=5
            )

            klickdaten.append((l1, info, amp_bestand, amp_pronet))
            klickdaten.append((l2, info, amp_bestand, amp_pronet))

        else:

            l, = ax.plot(
                [x1, x2],
                [y1, y2],
                color=farbe,
                linewidth=0.5,
                picker=5
            )

            klickdaten.append((l, info, amp_bestand, amp_pronet))

    # ----------------------------------------------------
    # Knoten beschriften
    # ----------------------------------------------------

    bereits_gezeichnet = set()

    for _, row in df_knoten.iterrows():

        full = str(row["UW / Knoten"]).strip()

        # Hilfsknoten: K1, K71, K71.1, K71.15, ...
        if re.fullmatch(r"K\d+(?:\.\d+)*", full):
            continue

        anzeigename = re.sub(r"\s+\d+$", "", full)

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
    # Colorbar
    # ----------------------------------------------------

    sm = plt.cm.ScalarMappable(
        cmap=cmap,
        norm=norm
    )

    sm.set_array([])

    cbar = plt.colorbar(
        sm,
        ax=ax,
        pad=0.02
    )

    cbar.set_label(
        "Izul_Last ProNet − Tragfähigkeit Bestand [A]",
        fontsize=11
    )

    # ----------------------------------------------------
    # Klick auf Leitung
    # ----------------------------------------------------

    info_text = fig.text(
        0.82,      # x (rechts neben der Grafik)
        0.95,      # y
        "",
        va="top",
        ha="left",
        fontsize=10,
        color="white",
        family="Consolas",
        bbox=dict(
            facecolor="black",
            edgecolor="white",
            alpha=0.9,
            boxstyle="round"
        )
    )

    def on_pick(event):

        artist = event.artist

        for obj, info, amp_bestand, amp_pronet in klickdaten:

            if obj != artist:
                continue

            info_text.set_text(
                f"TID       : {info.name}\n"
                f"LTG_Name  : {info['LTG_Name']}\n"
                f"LTH_Name  : {info['LTH_Name']}\n"
                f"Tragf. Bestand : {amp_bestand:.0f} A\n"
                f"Izul_Last      : {amp_pronet:.0f} A\n"
                f"Differenz      : {amp_pronet-amp_bestand:+.0f} A\n"
                f"Izul_Wind : {info['Izul_Wind']:.0f} A\n"
                f"Ice       : {info['Ice']}\n"
                f"R1        : {info['R1']}\n"
                f"X1        : {info['X1']}\n"
                f"R0        : {info['R0']}\n"
                f"X0        : {info['X0']}"
            )

            fig.canvas.draw_idle()
            return

    fig.canvas.mpl_connect(
        "pick_event",
        on_pick
    )

    # ----------------------------------------------------
    # Fehlende Knoten ausgeben
    # ----------------------------------------------------

    if fehlende:

        print("\nNicht gefundene Knoten:")

        for k in sorted(fehlende):
            print("   -", k)

    # ----------------------------------------------------
    # Achsen
    # ----------------------------------------------------

    ax.set_aspect("equal")

    ax.set_xlabel(
        "X-Koordinate [m]"
    )

    ax.set_ylabel(
        "Y-Koordinate [m]"
    )

    ax.set_title(
        "Knotenkarte Differenz Betriebsmittel Bestand - Izul_Last (ProNet)",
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