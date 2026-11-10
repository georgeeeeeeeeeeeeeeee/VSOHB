# ============================================================
# plot_ebenenmodell.py
# Plotly-Version
# ============================================================

import re
import numpy as np
import pandas as pd

import sys
print("Python:", sys.executable)
print("Version:", sys.version)

import plotly.graph_objects as go
import plotly.colors as pc
import matplotlib.colors as colors


def plot_ebenenmodell(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet):

    Z110 = 0.0
    Z380 = 15.0

    # ---------------------------------------------------------
    # Prüfungen
    # ---------------------------------------------------------

    if df_knoten is None:
        raise ValueError("Keine 110-kV-Knoten geladen.")

    if df_verbindungen is None:
        raise ValueError("Keine 110-kV-Verbindungen geladen.")

    if df_knoten380 is None:
        raise ValueError("Keine 380-kV-Knoten geladen.")

    if df_verbindungen380 is None:
        raise ValueError("Keine 380-kV-Verbindungen geladen.")

    if df_leitungen_pronet is None:
        raise ValueError("Keine ProNet-Daten geladen.")

    # ---------------------------------------------------------
    # Plotly Figure
    # ---------------------------------------------------------

    fig = go.Figure()

    # ---------------------------------------------------------
    # Kopien
    # ---------------------------------------------------------

    df_knoten = df_knoten.copy()
    df_verbindungen = df_verbindungen.copy()

    df_knoten380 = df_knoten380.copy()
    df_verbindungen380 = df_verbindungen380.copy()

    df_leitungen_pronet = df_leitungen_pronet.copy()

    # ---------------------------------------------------------
    # Spalten bereinigen
    # ---------------------------------------------------------

    df_knoten.columns = df_knoten.columns.str.strip()
    df_verbindungen.columns = df_verbindungen.columns.str.strip()

    df_knoten380.columns = df_knoten380.columns.str.strip()
    df_verbindungen380.columns = df_verbindungen380.columns.str.strip()

    df_leitungen_pronet.columns = (
        df_leitungen_pronet.columns.str.strip()
    )

    # ---------------------------------------------------------
    # Knoten
    # ---------------------------------------------------------

    knoten110 = (
        df_knoten
        .set_index("UW / Knoten")
    )

    knoten380 = (
        df_knoten380
        .set_index("UW / Knoten")
    )

    # ---------------------------------------------------------
    # ProNet
    # ---------------------------------------------------------

    df_leitungen_pronet["Izul_Last"] = pd.to_numeric(
        df_leitungen_pronet["Izul_Last"]
        .astype(str)
        .str.replace(",", "."),
        errors="coerce"
    )

    pronet = (
        df_leitungen_pronet
        .drop_duplicates(subset="LTH_TID")
        .set_index("LTH_TID")
    )

    # ---------------------------------------------------------
    # Farbskala bestimmen
    # ---------------------------------------------------------

    ampacity = []

    for df in (df_verbindungen, df_verbindungen380):

        for _, row in df.iterrows():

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

            amp = pd.to_numeric(
                info["Izul_Last"],
                errors="coerce"
            )

            if not pd.isna(amp):
                ampacity.append(float(amp))

    if ampacity:

        vmin = min(ampacity)
        vmax = max(ampacity)

    else:

        vmin = 0
        vmax = 1

    norm = colors.Normalize(
        vmin=vmin,
        vmax=vmax
    )

    fehlende = set()

    # ---------------------------------------------------------
    # Hilfsfunktion Farbe
    # ---------------------------------------------------------

    def ampacity_color(amp):

        if pd.isna(amp):
            return "gray"

        return pc.sample_colorscale(
            "Turbo",
            norm(float(amp))
        )[0]

    # =========================================================
    # 110-kV-Leitungen
    # =========================================================

    for _, row in df_verbindungen.iterrows():

        start = str(row["Start"]).strip()
        ziel  = str(row["Ziel"]).strip()

        if start not in knoten110.index:
            fehlende.add(start)
            continue

        if ziel not in knoten110.index:
            fehlende.add(ziel)
            continue

        p1 = knoten110.loc[start]
        p2 = knoten110.loc[ziel]

        if isinstance(p1, pd.DataFrame):
            p1 = p1.iloc[0]

        if isinstance(p2, pd.DataFrame):
            p2 = p2.iloc[0]

        x1 = float(p1["X"])
        y1 = float(p1["Y"])

        x2 = float(p2["X"])
        y2 = float(p2["Y"])

        # --------------------------------------
        # ProNet
        # --------------------------------------

        info = None
        amp = np.nan

        if "TID" in row.index:
            tid = row["TID"]

        elif "LTH_TID" in row.index:
            tid = row["LTH_TID"]

        else:
            tid = None

        if tid is not None:

            try:
                tid = int(tid)

                if tid in pronet.index:

                    info = pronet.loc[tid]

                    if isinstance(info, pd.DataFrame):
                        info = info.iloc[0]

                    amp = pd.to_numeric(
                        info["Izul_Last"],
                        errors="coerce"
                    )

            except Exception:
                pass

        farbe = ampacity_color(amp)

        # --------------------------------------
        # Hover
        # --------------------------------------

        if info is None:

            hover = f"{start} → {ziel}"

        else:

            hover = (
                f"<b>{start} → {ziel}</b><br>"
                f"TID: {info.name}<br>"
                f"LTG: {info['LTG_Name']}<br>"
                f"LTH: {info['LTH_Name']}<br>"
                f"Izul_Last: {info['Izul_Last']} A<br>"
                f"Izul_Wind: {info['Izul_Wind']} A<br>"
                f"Ice: {info['Ice']}<br>"
                f"R1: {info['R1']}<br>"
                f"X1: {info['X1']}<br>"
                f"R0: {info['R0']}<br>"
                f"X0: {info['X0']}"
            )

        # --------------------------------------
        # Doppelsystem?
        # --------------------------------------

        seiltyp = str(
            row["kleinstes Leiterseil"]
        ).strip()

        dx = x2 - x1
        dy = y2 - y1

        laenge = np.hypot(dx, dy)

        if laenge == 0:
            continue

        nx = -dy / laenge
        ny = dx / laenge

        offset = 0.10 if seiltyp.startswith("2x") else 0.0

        for s in (-1, 1) if offset else (0,):

            fig.add_trace(

                go.Scatter3d(

                    x=[
                        x1 + s * nx * offset,
                        x2 + s * nx * offset
                    ],

                    y=[
                        y1 + s * ny * offset,
                        y2 + s * ny * offset
                    ],

                    z=[
                        Z110,
                        Z110
                    ],

                    mode="lines",

                    line=dict(
                        color=farbe,
                        width=3
                    ),

                    hovertemplate=hover +
                    "<extra></extra>",

                    showlegend=False

                )

            )

    # =========================================================
    # 380-kV-Leitungen
    # =========================================================

    for _, row in df_verbindungen380.iterrows():

        start = str(row["Start"]).strip()
        ziel  = str(row["Ziel"]).strip()

        if start not in knoten380.index:
            continue

        if ziel not in knoten380.index:
            continue

        p1 = knoten380.loc[start]
        p2 = knoten380.loc[ziel]

        if isinstance(p1, pd.DataFrame):
            p1 = p1.iloc[0]

        if isinstance(p2, pd.DataFrame):
            p2 = p2.iloc[0]

        x1 = float(p1["X"])
        y1 = float(p1["Y"])

        x2 = float(p2["X"])
        y2 = float(p2["Y"])

        hover = (
            f"<b>380-kV-Leitung</b><br>"
            f"{start} → {ziel}"
        )

        fig.add_trace(

            go.Scatter3d(

                x=[x1, x2],
                y=[y1, y2],
                z=[Z380, Z380],

                mode="lines",

                line=dict(
                    color="red",
                    width=5
                ),

                hovertemplate=hover +
                "<extra></extra>",

                showlegend=False

            )

        )

    # =========================================================
    # Senkrechte Verbindungen
    # =========================================================

    for _, row in df_knoten380.iterrows():

        name = str(row["UW / Knoten"]).strip()

        # Hilfsknoten überspringen
        if re.fullmatch(r"K\d+(?:\.\d+)*", name):
            continue

        x = float(row["X"])
        y = float(row["Y"])

        fig.add_trace(

            go.Scatter3d(

                x=[x, x],
                y=[y, y],
                z=[Z110, Z380],

                mode="lines",

                line=dict(
                    color="lightsalmon",
                    width=2,
                    dash="dash"
                ),

                hoverinfo="skip",

                showlegend=False

            )

        )

    # =========================================================
    # 110-kV-Knoten
    # =========================================================

    bereits = set()

    for _, row in df_knoten.iterrows():

        name = str(row["UW / Knoten"]).strip()

        if re.fullmatch(r"K\d+(?:\.\d+)*", name):
            continue

        anzeigename = re.sub(r"\s+\d+$", "", name)

        if anzeigename in bereits:
            continue

        bereits.add(anzeigename)

        x = float(row["X"])
        y = float(row["Y"])

        fig.add_trace(

            go.Scatter3d(

                x=[x],
                y=[y],
                z=[Z110],

                mode="markers+text",

                marker=dict(
                    size=5,
                    color="black"
                ),

                text=[anzeigename],
                textposition="top center",

                hovertemplate=
                    f"<b>{anzeigename}</b>"
                    "<br>110-kV-Knoten"
                    "<extra></extra>",

                showlegend=False

            )

        )

    # =========================================================
    # 380-kV-Knoten
    # =========================================================

    bereits = set()

    for _, row in df_knoten380.iterrows():

        name = str(row["UW / Knoten"]).strip()

        if re.fullmatch(r"K\d+(?:\.\d+)*", name):
            continue

        anzeigename = re.sub(r"\s+\d+$", "", name)

        if anzeigename in bereits:
            continue

        bereits.add(anzeigename)

        x = float(row["X"])
        y = float(row["Y"])

        fig.add_trace(

            go.Scatter3d(

                x=[x],
                y=[y],
                z=[Z380],

                mode="markers+text",

                marker=dict(
                    size=7,
                    color="darkred"
                ),

                text=[anzeigename],
                textposition="top center",

                hovertemplate=
                    f"<b>{anzeigename}</b>"
                    "<br>380-kV-Knoten"
                    "<extra></extra>",

                showlegend=False

            )

        )

    # =========================================================
    # Fehlende Knoten
    # =========================================================

    if fehlende:

        print("\nNicht gefundene Knoten:")

        for k in sorted(fehlende):
            print("   -", k)

    # =========================================================
    # Achsenbereich bestimmen
    # =========================================================

    xmin = min(
        df_knoten["X"].min(),
        df_knoten380["X"].min()
    )

    xmax = max(
        df_knoten["X"].max(),
        df_knoten380["X"].max()
    )

    ymin = min(
        df_knoten["Y"].min(),
        df_knoten380["Y"].min()
    )

    ymax = max(
        df_knoten["Y"].max(),
        df_knoten380["Y"].max()
    )

    dx = xmax - xmin
    dy = ymax - ymin

    rand = max(dx, dy) * 0.05

    # =========================================================
    # Layout
    # =========================================================

    fig.update_layout(

        title=dict(
            text="3D-Ebenenmodell Stromnetz",
            x=0.5,
            font=dict(size=24)
        ),

        margin=dict(
            l=0,
            r=0,
            t=50,
            b=0
        ),

        paper_bgcolor="white",
        plot_bgcolor="white",

        showlegend=False,

        scene=dict(

            aspectmode="data",

            xaxis=dict(

                title="",

                visible=False,

                range=[
                    xmin-rand,
                    xmax+rand
                ]

            ),

            yaxis=dict(

                title="",

                visible=False,

                range=[
                    ymin-rand,
                    ymax+rand
                ]

            ),

            zaxis=dict(

                title="",

                visible=False,

                range=[
                    -2,
                    Z380+5
                ]

            ),

            camera=dict(

                eye=dict(

                    x=1.6,
                    y=-1.6,
                    z=0.9

                )

            )

        )

    )

    fig.show()