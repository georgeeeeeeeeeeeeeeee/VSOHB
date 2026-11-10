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


def plot_ebenenmodell_netzparameter(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet,
        df_lastgaenge,
        df_uw_liste,
        parameter="Izul_Last"):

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
    # Gewählten Parameter vorbereiten
    # ---------------------------------------------------------

    if parameter not in df_leitungen_pronet.columns:
        raise ValueError(f"Parameter '{parameter}' nicht vorhanden.")

    df_leitungen_pronet[parameter] = pd.to_numeric(

        df_leitungen_pronet[parameter]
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
    # verfügbare numerische Parameter
    # ---------------------------------------------------------

    parameter_liste = []

    ignore = {
        "LTH_TID",
        "LTG_TID",
        "Leitung",
        "Name"
    }

    for s in pronet.columns:

        if s in ignore:
            continue

        test = pd.to_numeric(
            pronet[s].astype(str).str.replace(",", "."),
            errors="coerce"
        )

        if test.notna().any():
            parameter_liste.append(s)

    # ---------------------------------------------------------
    # Lastgänge vorbereiten
    # ---------------------------------------------------------

    daten = df_lastgaenge.copy()

    neue_spalten = ["Datum"]

    for col in daten.columns[1:]:

        neue_spalten.append(col[1])

    daten.columns = neue_spalten

    daten = daten.loc[:, ~daten.columns.duplicated()]

    daten = daten.iloc[1:].reset_index(drop=True)

    daten["Datum"] = pd.to_datetime(

        daten["Datum"],

        dayfirst=True,

        errors="coerce"

    )

    for col in daten.columns[1:]:

        daten[col] = pd.to_numeric(

            daten[col]

            .astype(str)

            .str.replace(",", "."),

            errors="coerce"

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

    for parameter in parameter_liste:

        werte = []

        pronet[parameter] = pd.to_numeric(

            pronet[parameter]
            .astype(str)
            .str.replace(",", "."),

            errors="coerce"

        )

        for df in (df_verbindungen, df_verbindungen380):

            for _, row in df.iterrows():

                if "TID" in row:

                    tid = row["TID"]

                elif "LTH_TID" in row:

                    tid = row["LTH_TID"]

                else:

                    continue

                try:

                    tid = int(tid)

                except Exception:

                    continue

                if tid not in pronet.index:

                    continue

                wert = pronet.loc[tid, parameter]

                if not pd.isna(wert):

                    werte.append(float(wert))

        if len(werte):

            vmin = min(werte)
            vmax = max(werte)

        else:

            vmin = 0
            vmax = 1

        norm = colors.Normalize(vmin=vmin, vmax=vmax)

        parameter_traces[parameter] = {

            "norm": norm,

            "vmin": vmin,

            "vmax": vmax,

            "traces": []

        }

    # =========================================================
    # 110-kV-Leitungen
    # =========================================================

    fehlende = set()

    # =========================================================
    # Leitungsgeometrie vorbereiten
    # =========================================================

    leitungen110 = []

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

        dx = x2 - x1
        dy = y2 - y1

        laenge = np.hypot(dx, dy)

        if laenge == 0:
            continue

        nx = -dy / laenge
        ny = dx / laenge

        seiltyp = str(
            row["kleinstes Leiterseil"]
        ).strip()

        offset = 0.10 if seiltyp.startswith("2x") else 0.0

        tid = None

        if "TID" in row.index:
            tid = row["TID"]

        elif "LTH_TID" in row.index:
            tid = row["LTH_TID"]

        try:
            tid = int(tid)

        except Exception:
            tid = None

        leitungen110.append({

            "start": start,
            "ziel": ziel,

            "x1": x1,
            "y1": y1,

            "x2": x2,
            "y2": y2,

            "nx": nx,
            "ny": ny,

            "offset": offset,

            "tid": tid

        })

    # =====================================================
    # Leitungsdaten für alle Parameter vorbereiten
    # =====================================================

    N_FARBEN = 16

    parameter_daten = {}

    for parameter in parameter_liste:

        print(f"Berechne Daten für {parameter}")

        pronet[parameter] = pd.to_numeric(
            pronet[parameter]
            .astype(str)
            .str.replace(",", "."),
            errors="coerce"
        )

        werte = pronet[parameter].dropna()

        if len(werte):
            vmin = float(werte.min())
            vmax = float(werte.max())
        else:
            vmin = 0.0
            vmax = 1.0

        linien = []

        for _ in range(N_FARBEN):

            linien.append({
                "x": [],
                "y": [],
                "z": [],
                "hover": [],
                "farbe": pc.sample_colorscale(
                    "Turbo",
                    _/(N_FARBEN-1)
                )[0]
            })

        for l in leitungen110:

            if l["tid"] not in pronet.index:
                continue

            info = pronet.loc[l["tid"]]

            if isinstance(info, pd.DataFrame):
                info = info.iloc[0]

            wert = pd.to_numeric(
                info[parameter],
                errors="coerce"
            )

            if pd.isna(wert):
                continue

            if vmax == vmin:
                klasse = N_FARBEN//2
            else:

                klasse = int(
                    (wert-vmin)/(vmax-vmin)*(N_FARBEN-1)
                )

                klasse = max(
                    0,
                    min(
                        klasse,
                        N_FARBEN-1
                    )
                )

            txt = (
                f"<b>{l['start']} → {l['ziel']}</b><br>"
                f"{parameter}: {wert}"
            )

            if l["offset"] == 0:

                linien[klasse]["x"] += [
                    l["x1"], l["x2"], None
                ]

                linien[klasse]["y"] += [
                    l["y1"], l["y2"], None
                ]

                linien[klasse]["z"] += [
                    Z110, Z110, None
                ]

                linien[klasse]["hover"] += [
                    txt, txt, ""
                ]

            else:

                for s in (-1,1):

                    linien[klasse]["x"] += [
                        l["x1"]+s*l["nx"]*l["offset"],
                        l["x2"]+s*l["nx"]*l["offset"],
                        None
                    ]

                    linien[klasse]["y"] += [
                        l["y1"]+s*l["ny"]*l["offset"],
                        l["y2"]+s*l["ny"]*l["offset"],
                        None
                    ]

                    linien[klasse]["z"] += [
                        Z110, Z110, None
                    ]

                    linien[klasse]["hover"] += [
                        txt, txt, ""
                    ]

        parameter_daten[parameter] = {

            "linien": linien,

            "vmin": vmin,

            "vmax": vmax

        }

    # ------------------------------------------
    # Linien nach Farbklasse sammeln
    # ------------------------------------------

    for parameter in parameter_liste:

        linien = []

        for _ in range(N_FARBEN):

            linien.append(

                dict(

                    x=[],
                    y=[],
                    z=[],
                    hover=[]

                )

            )

        print(f"Erzeuge Trace für {parameter}")

        # ------------------------------------------
        # Parameter numerisch
        # ------------------------------------------

        pronet[parameter] = pd.to_numeric(

            pronet[parameter]
            .astype(str)
            .str.replace(",", "."),

            errors="coerce"

        )

        werte = pronet[parameter].dropna()

        if len(werte):

            vmin = float(werte.min())
            vmax = float(werte.max())

        else:

            vmin = 0.0
            vmax = 1.0

        norm = colors.Normalize(
            vmin=vmin,
            vmax=vmax
        )

        # ------------------------------------------
        # kompletter Linienzug
        # ------------------------------------------

        for l in leitungen110:

            info = None

            wert = np.nan

            if l["tid"] in pronet.index:

                info = pronet.loc[l["tid"]]

                if isinstance(info, pd.DataFrame):

                    info = info.iloc[0]

                wert = pd.to_numeric(

                    info[parameter],

                    errors="coerce"

                )

            # ------------------------------------------
            # Farbklasse bestimmen
            # ------------------------------------------

            if pd.isna(wert):
                continue

            else:

                if vmax == vmin:

                    klasse = N_FARBEN // 2

                else:

                    klasse = int(

                        (wert - vmin)

                        /

                        (vmax - vmin)

                        *

                        (N_FARBEN - 1)

                    )

                    klasse = max(

                        0,

                        min(

                            N_FARBEN - 1,

                            klasse

                        )

                    )

            if l["offset"] == 0:

                linien[klasse]["x"].extend([

                    l["x1"],
                    l["x2"],
                    None

                ])

                linien[klasse]["y"].extend([

                    l["y1"],
                    l["y2"],
                    None

                ])

                linien[klasse]["z"].extend([

                    Z110,
                    Z110,
                    None

                ])

                if info is None:

                    linien[klasse]["hover"].extend([

                        "",
                        "",
                        ""

                    ])

                else:

                    txt = (
                        f"<b>{l['start']} → {l['ziel']}</b><br>"
                        f"{parameter}: {wert}"
                    )

                    linien[klasse]["hover"].extend([

                        txt,
                        txt,
                        ""

                    ])

            else:

                for s in (-1, 1):

                    linien[klasse]["x"].extend([

                        l["x1"] + s*l["nx"]*l["offset"],
                        l["x2"] + s*l["nx"]*l["offset"],
                        None

                    ])

                    linien[klasse]["y"].extend([

                        l["y1"] + s*l["ny"]*l["offset"],
                        l["y2"] + s*l["ny"]*l["offset"],
                        None

                    ])

                    linien[klasse]["z"].extend([

                        Z110,
                        Z110,
                        None

                    ])

                    if info is None:

                        linien[klasse]["hover"].extend([

                            "",
                            "",
                            ""

                        ])

                    else:

                        txt = (
                            f"<b>{l['start']} → {l['ziel']}</b><br>"
                            f"{parameter}: {wert}"
                        )

                        linien[klasse]["hover"].extend([

                            txt,
                            txt,
                            ""

                        ])

        trace_start = len(fig.data)

        print(parameter,
            trace_start,
            len(fig.data))

        for klasse in range(N_FARBEN):

            if len(linien[klasse]["x"]) == 0:
                continue

            farbe = pc.sample_colorscale(
                "Turbo",
                klasse / (N_FARBEN - 1)
            )[0]

            line_width = 3 if parameter == parameter_liste[0] else 0.01

            fig.add_trace(

                go.Scatter3d(

                    x=linien[klasse]["x"],
                    y=linien[klasse]["y"],
                    z=linien[klasse]["z"],

                    mode="lines",

                    line=dict(
                        color=farbe,
                        width=line_width
                    ),

                    hovertext=linien[klasse]["hover"],

                    hoverinfo="text",
    
                    showlegend=False

                )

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

    rand = max(dx, dy) * 0.05

    # =========================================================
    # Dropdown
    # =========================================================

    buttons = []

    for parameter in parameter_liste:

        args = {
            "line.width": []
        }

        for p in parameter_liste:

            breite = 3 if p == parameter else 0

            n = len(parameter_traces[p]["traces"]) - 1

            for _ in range(n):

                args["line.width"].append(breite)

        buttons.append(

            dict(

                label=parameter,

                method="restyle",

                args=[
                    args,
                    sum(
                        (
                            parameter_traces[p]["traces"][:-1]
                            for p in parameter_liste
                        ),
                        []
                    )

                ]

            )

        )

    # =========================================================
    # Layout
    # =========================================================

    fig.update_layout(

        updatemenus=[

            dict(

                type="dropdown",

                direction="down",

                x=0.01,

                y=1.08,

                xanchor="left",

                yanchor="top",

                showactive=True,

                buttons=buttons

            )

        ],

        title=dict(

            text=f"3D-Ebenenmodell Stromnetz – {parameter_liste[0]}",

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

            aspectmode="manual",

            aspectratio=dict(
                x=1,
                y=1,
                z=0.25
            ),

            dragmode="orbit",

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