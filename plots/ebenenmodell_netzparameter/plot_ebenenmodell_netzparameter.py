# ============================================================
# plot_ebenenmodell_netzparameter.py
# ============================================================

import re
import numpy as np
import pandas as pd

import plotly.graph_objects as go

from .geometry import (
    prepare_geometry,
    prepare_lastgaenge,
    create_leitungen110,
)

from .parameters import (
    get_parameter_list,
    create_parameter_data,
)

from .traces import (
    create_parameter_traces,
)

from .dropdown import (
    create_dropdown,
)


def plot_ebenenmodell_netzparameter(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet,
        df_lastgaenge,
        df_uw_liste,
        parameter="Izul_Last",
):

    Z110 = 0.0
    Z380 = 15.0

    N_FARBEN = 16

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

    fig = go.Figure()

    (
        knoten110,
        knoten380,
        pronet,
        df_verbindungen,
        df_verbindungen380,
    ) = prepare_geometry(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet,
        parameter,
    )

    parameter_liste = get_parameter_list(pronet)

    daten = prepare_lastgaenge(df_lastgaenge)

    leitungen110 = create_leitungen110(
        df_verbindungen,
        knoten110,
    )

    parameter_daten = create_parameter_data(
        leitungen110,
        pronet,
        parameter_liste,
        Z110,
        N_FARBEN,
    )

    trace_index = create_parameter_traces(
        fig,
        parameter_daten,
        parameter_liste,
        N_FARBEN,
    )

    create_dropdown(
        fig,
        parameter_liste,
        trace_index,
        N_FARBEN,
    )

    # ---------------------------------------------------------
    # Jahreswerte jeder Leitung
    # ---------------------------------------------------------

    jahreswerte = {}

    for leitung in daten.columns[1:]:

        serie = daten[leitung].fillna(0)

        ein = serie[serie > 0].sum() * 0.25

        bez = -serie[serie < 0].sum() * 0.25

        jahreswerte[leitung] = {

            "Ein": float(ein),

            "Bez": float(bez)

        }

    # ---------------------------------------------------------
    # Eigenschaften der Umspannwerke
    # ---------------------------------------------------------

    uw_info = {}

    if df_uw_liste is not None:

        df = df_uw_liste.copy()

        df.columns = df.columns.str.strip()

        name_spalte = df.columns[0]

        for _, row in df.iterrows():

            name = str(row[name_spalte]).strip()

            uw_info[name] = {

                "PV": False,

                "Wind": False,

                "Ort": False

            }

            for s in df.columns:

                text = str(row[s]).lower()

                if "pv" in s.lower():

                    uw_info[name]["PV"] = (

                        text not in ("", "nan", "0", "false")

                    )

                elif "wind" in s.lower():

                    uw_info[name]["Wind"] = (

                        text not in ("", "nan", "0", "false")

                    )

                elif "ort" in s.lower():

                    uw_info[name]["Ort"] = (

                        text not in ("", "nan", "0", "false")

                    )

    # ---------------------------------------------------------
    # Anschlüsse erzeugen
    # ---------------------------------------------------------

    anschluesse = []

    for _, row in df_verbindungen.iterrows():

        leitung = str(row["Leitung"]).strip()

        if leitung not in jahreswerte:

            continue

        start = str(row["Start"]).strip()

        if re.fullmatch(r"K\d+(?:\.\d+)*", start):

            continue

        if start not in knoten110.index:

            continue

        p = knoten110.loc[start]

        if isinstance(p, pd.DataFrame):

            p = p.iloc[0]

        anzeigename = re.sub(r"\s+\d+$", "", start)

        info = uw_info.get(

            anzeigename,

            {

                "PV": False,

                "Wind": False,

                "Ort": False

            }

        )

        anschluesse.append({

            "UW": anzeigename,

            "Leitung": leitung,

            "X": float(p["X"]),

            "Y": float(p["Y"]),

            "Ein": jahreswerte[leitung]["Ein"],

            "Bez": jahreswerte[leitung]["Bez"],

            "PV": info["PV"],

            "Wind": info["Wind"],

            "Ort": info["Ort"]

        })

    max_ein = max(
        [a["Ein"] for a in anschluesse] + [1]
    )

    max_bez = max(
        [a["Bez"] for a in anschluesse] + [1]
    )

    # ---------------------------------------------------------
    # Traces je Parameter vorbereiten
    # ---------------------------------------------------------

    parameter_traces = {}

    trace_index = create_parameter_traces(

        fig,

        parameter_daten,

        parameter_liste,

        N_FARBEN

    )

    create_dropdown(

        fig,

        parameter_liste,

        trace_index,

        N_FARBEN

    )

        fig.add_trace(

            go.Scatter3d(

                x=[None],

                y=[None],

                z=[None],
               
                mode="markers",

                marker=dict(

                    size=0,

                    color=[vmin, vmax],

                    colorscale="Turbo",

                    cmin=vmin,

                    cmax=vmax,

                    showscale=True,

                    colorbar=dict(

                        title=parameter,

                        len=0.6,

                        thickness=18

                    )

                ),

                hoverinfo="skip",
                
                showlegend=False

            )

        )
        
        parameter_traces[parameter]["traces"] = list(
            range(
                trace_start,
                len(fig.data)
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

                showlegend=False,
                visible=True,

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
                visible=True,
                showlegend=False

            )

        )

    # =========================================================
    # 110-kV-Knoten mit Einspeisungen / Bezügen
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

        # -------------------------------------------------------
        # Alle Punkte dieses Umspannwerks sammeln
        # -------------------------------------------------------

        uw_punkte = []
        uw_anschluesse = []

        for a in anschluesse:

            if re.sub(r"\s+\d+$", "", a["UW"]) == anzeigename:
                uw_anschluesse.append(a)

        for _, r in df_knoten.iterrows():

            n = str(r["UW / Knoten"]).strip()

            if re.sub(r"\s+\d+$", "", n) == anzeigename:

                uw_punkte.append((
                    float(r["X"]),
                    float(r["Y"])
                ))

        if not uw_punkte:
            continue

        # Mittelpunkt

        x = np.mean([p[0] for p in uw_punkte])
        y = np.mean([p[1] for p in uw_punkte])

        # Summen

        ein_sum = sum(a["Ein"] for a in uw_anschluesse)
        bez_sum = sum(a["Bez"] for a in uw_anschluesse)

        # -----------------------------------
        # grüne Kugel
        # -----------------------------------

        kugel = max(
                    5,
                    6 + 14*np.sqrt(ein_sum/max_ein)
                )

        hover = (
            f"<b>{anzeigename}</b><br>"
            f"Einspeisung: {ein_sum:,.0f} MWh<br>"
            f"Bezug: {bez_sum:,.0f} MWh"
        )

        fig.add_trace(

            go.Scatter3d(

                x=[x],
                y=[y],
                z=[Z110],

                mode="markers",

                marker=dict(

                    size=kugel,

                    color="forestgreen",

                    opacity=0.70,

                    line=dict(

                        color="darkgreen",

                        width=1

                    )

                ),

                hovertemplate=hover+"<extra></extra>",
                visible=True,
                showlegend=False

            )

        )

        # -----------------------------------
        # Bezugsring
        # -----------------------------------

        if bez_sum > 0:

            ringradius = 0.08 + 0.20*np.sqrt(bez_sum/max_bez)

            t = np.linspace(0,2*np.pi,80)

            fig.add_trace(

                go.Scatter3d(

                    x=x + ringradius*np.cos(t),

                    y=y + ringradius*np.sin(t),

                    z=np.full_like(t,Z110),

                    mode="lines",

                    line=dict(

                        color="royalblue",

                        width=3

                    ),

                    hoverinfo="skip",
                    visible=True,
                    showlegend=False

                )

            )

            # -----------------------------------
            # Leitungsname am Anschluss
            # -----------------------------------

            fig.add_trace(

                go.Scatter3d(

                    x=[x],
                    y=[y],
                    z=[Z110 + 0.35],

                    mode="text",
                    text=[anzeigename],

                    textfont=dict(
                        size=8,
                        color="darkgreen"
                    ),

                    hoverinfo="skip",
                    visible=True,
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
                visible=True,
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

    print("--------------------------------")
    print("Anzahl Scatter3d:", len(fig.data))

    for i, t in enumerate(fig.data):

        print(
            i,
            t.type,
            t.visible,
            len(t.x) if hasattr(t, "x") else "-"
        )

    print("--------------------------------")

    fig.show()