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


def plot_lastgaenge(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet,
        df_lastgaenge,
        df_uw_liste):

    Z110 = 0.0
    Z380 = 15.0

def vorbereiten_lastgaenge(df_lastgaenge):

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
            daten[col].astype(str).str.replace(",", "."),
            errors="coerce"
        )

    return daten

def speichere_csv(df, dateiname, ausgabeordner):

    datei = os.path.join(
        ausgabeordner,
        dateiname
    )

    df.to_csv(
        datei,
        sep=";",
        decimal=",",
        index=False,
        encoding="utf-8-sig"
    )

    print(datei)

def berechne_knotenlasten(
        df_verbindungen,
        df_lastgaenge,
        ausgabeordner):

    daten = vorbereiten_lastgaenge(df_lastgaenge)

    df_matrix = erstelle_vorzeichenmatrix(df_verbindungen)

    df_knotenlast = berechne_knotenlastgaenge(
        daten,
        df_matrix
    )

    df_stat = berechne_statistik(df_knotenlast)

    speichere_csv(
        df_matrix,
        "Knoten_Vorzeichenmatrix.csv",
        ausgabeordner
    )

    speichere_csv(
        df_knotenlast,
        "Knoten_Lastgaenge.csv",
        ausgabeordner
    )

    speichere_csv(
        df_stat,
        "Knoten_Statistik.csv",
        ausgabeordner
    )

    return df_matrix, df_knotenlast, df_stat

def speichere_knotendetails(
        knotenname,
        zeitindex,
        df_matrix,
        daten,
        ausgabeordner):

    df, bilanz = knoten_details(
        knotenname,
        zeitindex,
        df_matrix,
        daten
    )

    datei = os.path.join(

        ausgabeordner,

        f"{knotenname}_Details.csv"

    )

    df.to_csv(

        datei,

        sep=";",

        decimal=",",

        encoding="utf-8-sig",

        index=False

    )

    print(datei)

    print()

    print(f"Bilanz = {bilanz:.3f} MW")

    return df

def knoten_details(
        knotenname,
        zeitindex,
        df_matrix,
        daten):
    """
    Liefert alle Leitungsbeiträge eines Knotens
    zu einem Zeitpunkt.
    """

    matrix = df_matrix[
        df_matrix["Knoten"] == knotenname
    ]

    zeilen = []

    bilanz = 0.0

    for _, row in matrix.iterrows():

        leitung = row["Leitung"]
        faktor  = row["Faktor"]

        if leitung not in daten.columns:
            continue

        leistung = daten.at[zeitindex, leitung]

        if pd.isna(leistung):
            leistung = 0.0

        beitrag = faktor * leistung

        bilanz += beitrag

        richtung = (
            "Start"
            if faktor == -1
            else "Ziel"
        )

        zeilen.append({

            "Leitung": leitung,

            "Richtung": richtung,

            "Faktor": faktor,

            "Leistung [MW]": leistung,

            "Beitrag [MW]": beitrag

        })

    df = pd.DataFrame(zeilen)

def speichere_knotendetails(
        knotenname,
        zeitindex,
        df_matrix,
        daten,
        ausgabeordner):

    df, bilanz = knoten_details(
        knotenname,
        zeitindex,
        df_matrix,
        daten
    )

    datei = os.path.join(

        ausgabeordner,

        f"{knotenname}_Details.csv"

    )

    df.to_csv(

        datei,

        sep=";",

        decimal=",",

        encoding="utf-8-sig",

        index=False

    )

    print(datei)

    print()

    print(f"Bilanz = {bilanz:.3f} MW")

    return df, bilanz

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
            text="3D-Ebenenmodell Stromnetz mit Einspung und Bezug",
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

    fig.show()