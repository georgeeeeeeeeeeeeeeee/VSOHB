# ============================================================
# plot_ebenenmodell.py
# Plotly-Version
# ============================================================

import re
import numpy as np
import pandas as pd
import base64
import gzip

import sys
print("Python:", sys.executable)
print("Version:", sys.version)

import plotly.graph_objects as go


def plot_ebenenmodell_zeitstrahl(
        df_knoten,
        df_verbindungen,
        df_knoten380,
        df_verbindungen380,
        df_leitungen_pronet,
        df_lastgaenge,
        df_uw_liste):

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

    from plotly.subplots import make_subplots

    fig = make_subplots(
        rows=1,
        cols=2,
        specs=[
            [{"type": "scene"},
            {"type": "xy"}]
        ],
        column_widths=[0.70, 0.30],
        horizontal_spacing=0.02
    )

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

    # ProNet-Informationen je Leitungszug für die Weitergabe auf
    # zusammenhängende Leitungsteile.
    pronet_ltg = df_leitungen_pronet.drop_duplicates(subset="LTG_TID").set_index("LTG_TID") if "LTG_TID" in df_leitungen_pronet.columns else pd.DataFrame()

    # Eine ProNet-Information wird auf alle Teilsegmente derselben
    # Leitung weitergegeben, wenn ein Teilsegment eindeutig zugeordnet ist.
    leitungs_info_map = {}
    if "Leitung" in df_verbindungen.columns and "LTH_TID" in df_verbindungen.columns:
        for _, _r in df_verbindungen.iterrows():
            _name = str(_r["Leitung"]).strip()
            try:
                _lth = int(_r["LTH_TID"])
            except Exception:
                continue
            if _lth in pronet.index and _name not in leitungs_info_map:
                _info = pronet.loc[_lth]
                if isinstance(_info, pd.DataFrame):
                    _info = _info.iloc[0]
                leitungs_info_map[_name] = _info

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

    # Ungültige Datumszeilen entfernen
    daten = daten.loc[
        daten["Datum"].notna()
    ].reset_index(drop=True)

    for col in daten.columns[1:]:

        daten[col] = pd.to_numeric(

            daten[col]

            .astype(str)

            .str.replace(",", "."),

            errors="coerce"

        )
    
    # =========================================================
    # Auslastung vorbereiten
    # =========================================================

    # Spannung der Netze
    U110 = 110e3
    U380 = 380e3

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

    # Mittlere Jahresleistung je Lastgang-Spalte. Die Zuordnung zu einzelnen
    # Karten-Segmenten erfolgt später auch über die ProNet-Namen LTG/LTH.
    mittlere_auslastung = {}
    for _leitung in daten.columns[1:]:
        _werte = pd.to_numeric(daten[_leitung], errors="coerce").dropna().abs()
        mittlere_auslastung[str(_leitung).strip().casefold()] = float(_werte.mean()) if not _werte.empty else np.nan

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

    # Anschlüsse erzeugen
    anschluesse = []

    for _, row in df_verbindungen.iterrows():

        leitung = str(row["Leitung"]).strip()

        if leitung not in jahreswerte:
            continue

        for knotenname in [row["Start"], row["Ziel"]]:

            name = str(knotenname).strip()

            if re.fullmatch(r"K\d+(?:\.\d+)*", name):
                continue

            if name not in knoten110.index:
                continue

            p = knoten110.loc[name]

            if isinstance(p, pd.DataFrame):
                p = p.iloc[0]

            anzeigename = re.sub(r"\s+\d+$", "", name)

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

    # =========================================================
    # Farbe nach Auslastung
    # =========================================================

    fehlende = set()

    # =========================================================
    # Beseilungsfarben – exakt wie im separaten Beseilungs-Plot
    # =========================================================

    typen_beseilung = (
        df_verbindungen[
            [
                "kleinstes Leiterseil",
                "Tragfaehigkeit MW",
                "Tragfaehigkeit A"
            ]
        ]
        .drop_duplicates()
        .sort_values("Tragfaehigkeit MW")
        .reset_index(drop=True)
    )

    from matplotlib import pyplot as plt
    from matplotlib.colors import to_hex

    anzahl_beseilungsfarben = len(typen_beseilung)
    # EXAKT dieselbe Beseilungs-Farbzuordnung wie in der Knotenkarte:
    # nach Tragfähigkeit MW aufsteigend sortieren und Turbo rückwärts
    # zuordnen: kleine Tragfähigkeit = rot, große = blau/violett.
    cmap_beseilung = plt.get_cmap("turbo", anzahl_beseilungsfarben)
    beseilungsfarben = {}

    for i, (_, r) in enumerate(typen_beseilung.iterrows()):
        seil = str(r["kleinstes Leiterseil"]).strip()

        if seil.lower().startswith("unter"):
            farbe = "white"
        else:
            farbe = to_hex(
                cmap_beseilung(anzahl_beseilungsfarben - 1 - i)
            )

        beseilungsfarben[seil] = farbe

    auslastungsfarben = [
        "#006400",   # 0 %
        "#008000",   # 10 %
        "#32CD32",   # 20 %
        "#9ACD32",   # 30 %
        "#FFFF00",   # 40 %
        "#FFD700",   # 50 %
        "#FFA500",   # 60 %
        "#FF8C00",   # 70 %
        "#FF4500",   # 80 %
        "#FF2400",   # 90 %
        "#FF0000"    # 100 %
    ]

    def auslastung_farbe(prozent):

        if pd.isna(prozent):
            return "gray"

        # Alles über 100 % wird bei 100 % abgeschnitten
        p = max(0.0, min(100.0, float(prozent)))

        index = int(p / 10)

        if index >= len(auslastungsfarben):
            index = len(auslastungsfarben) - 1

        return auslastungsfarben[index]
    
    # Lastgang-Spalte für ein Leitungssegment finden. Erst den exakten
    # Namen verwenden, dann LTG/LTH-Namen aus ProNet. Ein Segment ohne eigenen
    # Lastgang darf so den bekannten Strom des zugehörigen Leitungszuges nutzen.
    daten_spalten_norm = {str(c).strip().casefold(): c for c in daten.columns[1:]}

    def lastgang_spalte_fuer_leitung(leitung):
        for kandidat in (leitung.get("leitung", ""), leitung.get("LTG", ""), leitung.get("LTH", "")):
            kandidat = str(kandidat or "").strip()
            if kandidat and kandidat.casefold() in daten_spalten_norm:
                return daten_spalten_norm[kandidat.casefold()]
        # Fallback nur auf identische LTG/LTH-Bezeichnung innerhalb der
        # bereits zugeordneten Leitungseigenschaften, nicht auf Nachbarleitungen.
        for kandidat in (leitung.get("LTG", ""), leitung.get("LTH", "")):
            kandidat = str(kandidat or "").strip().casefold()
            if kandidat:
                for spalte_norm, spalte in daten_spalten_norm.items():
                    if spalte_norm == kandidat:
                        return spalte
        return None


    # =========================================================
    # Leitungen für Animation speichern
    # =========================================================

    animations_leitungen = []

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

        # Falls für diesen Leitungsteil keine ProNet-Information vorliegt,
        # die Information eines anderen Teilsegments derselben Leitung
        # bis zum nächsten Knoten übernehmen.
        if info is None:
            _leitungsname = str(row["Leitung"]).strip()
            if _leitungsname in leitungs_info_map:
                info = leitungs_info_map[_leitungsname]

        # Zusätzlicher Fallback über den ProNet-Leitungsnamen.
        if info is None and "Leitung" in row.index:
            _leitungsname = str(row["Leitung"]).strip().lower()
            kandidaten = df_leitungen_pronet[
                df_leitungen_pronet["LTH_Name"].astype(str).str.strip().str.lower().eq(_leitungsname)
                | df_leitungen_pronet["LTG_Name"].astype(str).str.strip().str.lower().eq(_leitungsname)
            ]
            if not kandidaten.empty:
                info = kandidaten.iloc[0]

        if info is not None:
            amp = pd.to_numeric(info["Izul_Last"], errors="coerce")

        seilwert = row.get("kleinstes Leiterseil", "")
        seiltyp = "" if pd.isna(seilwert) else str(seilwert).strip()

        # --------------------------------------
        # Beseilung
        # --------------------------------------
        # Exakt wie in plot_knoten_beseilung: Jeder Datensatz
        # verwendet direkt sein eigenes "kleinstes Leiterseil".
        # Kein Fallback auf andere Teilsegmente.
        if not seiltyp or seiltyp.lower() == "nan":
            seiltyp = ""

        dx = x2 - x1
        dy = y2 - y1

        laenge = np.hypot(dx, dy)

        if laenge == 0:
            continue

        nx = -dy / laenge
        ny = dx / laenge

        offset = 0.10 if seiltyp.startswith("2x") else 0.0

        # --------------------------------------
        # Hover
        # --------------------------------------

        leitung_name = str(row["Leitung"]).strip()

        if info is None:

            hover = f"{start} → {ziel}"

        else:

            zulaessiger_strom = pd.to_numeric(info['Izul_Last'], errors='coerce')
            if pd.isna(zulaessiger_strom) or zulaessiger_strom <= 0:
                zulaessiger_strom = np.nan

            hover = (
                f"<b>Leitung: {leitung_name}</b><br>"
                f"<b>{start} → {ziel}</b><br>"
                f"TID: {info.name}<br>"
                f"LTG: {info['LTG_Name']}<br>"
                f"LTH: {info['LTH_Name']}<br>"
                f"Izul_Last: {info['Izul_Last']} A<br>"
                f"Izul_Wind: {info['Izul_Wind']} A<br>"
                f"Mittlere Auslastung 2025: {(
                    mittlere_auslastung.get(
                        str(lastgang_spalte_fuer_leitung({
                            "leitung": leitung_name,
                            "LTG": str(info['LTG_Name']).strip() if 'LTG_Name' in info.index and pd.notna(info['LTG_Name']) else "",
                            "LTH": str(info['LTH_Name']).strip() if 'LTH_Name' in info.index and pd.notna(info['LTH_Name']) else ""
                        })).strip().casefold(), np.nan
                    ) * 1e6 / (np.sqrt(3) * U110)
                ):,.0f} A<br>"
                f"Relative mittlere Auslastung: {(
                    mittlere_auslastung.get(
                        str(lastgang_spalte_fuer_leitung({
                            "leitung": leitung_name,
                            "LTG": str(info['LTG_Name']).strip() if 'LTG_Name' in info.index and pd.notna(info['LTG_Name']) else "",
                            "LTH": str(info['LTH_Name']).strip() if 'LTH_Name' in info.index and pd.notna(info['LTH_Name']) else ""
                        })).strip().casefold(), np.nan
                    ) * 1e6 / (np.sqrt(3) * U110) / zulaessiger_strom * 100
                ):,.1f} %<br>"
                f"Ice: {info['Ice']}<br>"
                f"R1: {info['R1']}<br>"
                f"X1: {info['X1']}<br>"
                f"R0: {info['R0']}<br>"
                f"X0: {info['X0']}"
            )

        # --------------------------------------
        # Startfarbe
        # --------------------------------------

        farbe = auslastung_farbe(0)

        # --------------------------------------
        # Traces dieser Leitung
        # --------------------------------------

        trace_indices = []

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

                    hovertemplate=(
                        hover +
                        "<extra></extra>"
                    ),

                    showlegend=False

                ),

                row=1,
                col=1

            )

            trace_indices.append(
                len(fig.data) - 1
            )

        # --------------------------------------
        # Leitung für Animation speichern
        # --------------------------------------

        leitung_name = str(row["Leitung"]).strip()

        def eigenschaft_wert(name):
            if info is None or name not in info.index:
                return np.nan

            return pd.to_numeric(
                str(info[name]).replace(",", "."),
                errors="coerce"
            )

        animations_leitungen.append({

            "leitung": leitung_name,

            "LTG": (
                str(info["LTG_Name"]).strip()
                if info is not None and "LTG_Name" in info.index and pd.notna(info["LTG_Name"])
                else ""
            ),
            "LTH": (
                str(info["LTH_Name"]).strip()
                if info is not None and "LTH_Name" in info.index and pd.notna(info["LTH_Name"])
                else ""
            ),

            "start": start,
            "ziel": ziel,

            "x1": x1,
            "y1": y1,

            "x2": x2,
            "y2": y2,

            "izul": (
                float(amp)
                if not pd.isna(amp)
                else np.nan
            ),

            "beseilung": seiltyp,
            "beseilung_farbe":
                beseilungsfarben.get(seiltyp, "white") if seiltyp else "white",

            "Ice": eigenschaft_wert("Ice"),
            "R1": eigenschaft_wert("R1"),
            "X1": eigenschaft_wert("X1"),
            "R0": eigenschaft_wert("R0"),
            "X0": eigenschaft_wert("X0"),
            "Izul_Last": eigenschaft_wert("Izul_Last"),
            "Izul_Wind": eigenschaft_wert("Izul_Wind"),
            "Trassierung": eigenschaft_wert("Trassierung"),
            "Auslastung Mittel 2025": (
                (mittlere_auslastung.get(str(lastgang_spalte_fuer_leitung({"leitung": leitung_name,
                    "LTG": str(info["LTG_Name"]).strip() if info is not None and "LTG_Name" in info.index and pd.notna(info["LTG_Name"]) else "",
                    "LTH": str(info["LTH_Name"]).strip() if info is not None and "LTH_Name" in info.index and pd.notna(info["LTH_Name"]) else ""})).strip().casefold(), np.nan) * 1e6 /
                 (np.sqrt(3) * U110)) if lastgang_spalte_fuer_leitung({"leitung": leitung_name,
                    "LTG": str(info["LTG_Name"]).strip() if info is not None and "LTG_Name" in info.index and pd.notna(info["LTG_Name"]) else "",
                    "LTH": str(info["LTH_Name"]).strip() if info is not None and "LTH_Name" in info.index and pd.notna(info["LTH_Name"]) else ""}) is not None else np.nan
            ),
            "Relative Auslastung Mittel": (
                (mittlere_auslastung.get(str(lastgang_spalte_fuer_leitung({"leitung": leitung_name,
                    "LTG": str(info["LTG_Name"]).strip() if info is not None and "LTG_Name" in info.index and pd.notna(info["LTG_Name"]) else "",
                    "LTH": str(info["LTH_Name"]).strip() if info is not None and "LTH_Name" in info.index and pd.notna(info["LTH_Name"]) else ""})).strip().casefold(), np.nan) * 1e6 /
                 (np.sqrt(3) * U110) / eigenschaft_wert("Izul_Last") * 100)
                if (lastgang_spalte_fuer_leitung({"leitung": leitung_name,
                    "LTG": str(info["LTG_Name"]).strip() if info is not None and "LTG_Name" in info.index and pd.notna(info["LTG_Name"]) else "",
                    "LTH": str(info["LTH_Name"]).strip() if info is not None and "LTH_Name" in info.index and pd.notna(info["LTH_Name"]) else ""}) is not None and
                    pd.notna(eigenschaft_wert("Izul_Last")) and eigenschaft_wert("Izul_Last") > 0)
                else np.nan
            ),
            "Länge (km)": eigenschaft_wert("Länge (km)"),
            "CB": eigenschaft_wert("CB"),
            "CE": eigenschaft_wert("CE"),

            "spannung": U110,

            "doppelsystem":
                seiltyp.startswith("2x"),

            "trace_indices":
                trace_indices

        })


    # =========================================================
    # Auslastungen für alle Zeitpunkte vorab berechnen
    # =========================================================

    # Alle 110-kV-Leitungen bleiben in animations_leitungen enthalten.
    # Das ist wichtig: Auch Leitungen ohne Lastgang müssen bei Beseilung,
    # Ice, R, X, Izul usw. eingefärbt werden können.
    auslastungsmatrix = np.full(
        (len(daten), len(animations_leitungen)),
        255,
        dtype=np.uint8
    )

    for j, leitung in enumerate(animations_leitungen):

        spalte = lastgang_spalte_fuer_leitung(leitung)
        if spalte is None:
            continue

        mw_werte = pd.to_numeric(
            daten[spalte],
            errors="coerce"
        ).to_numpy()

        izul = leitung["izul"]

        if pd.isna(izul) or izul <= 0:
            continue

        gueltig = ~np.isnan(mw_werte)

        auslastung = np.zeros(
            len(mw_werte),
            dtype=np.float32
        )

        auslastung[gueltig] = (
            np.abs(mw_werte[gueltig]) * 1e6
            / (
                np.sqrt(3)
                * leitung["spannung"]
                * izul
            )
        ) * 100.0

        auslastung = np.clip(
            auslastung,
            0,
            100
        )

        auslastungsmatrix[
            gueltig,
            j
        ] = (
            auslastung[gueltig] / 10
        ).astype(np.uint8)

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

            ),
            row=1,
            col=1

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
                    width=5,
                    dash="dash"
                ),

                hoverinfo="skip",

                showlegend=False

            ),
            row=1,
            col=1

        )

    # =========================================================
    # 110-kV-Knoten mit Einspeisungen / Bezügen
    # =========================================================

    bereits = set()
    kreis_trace_indices = []
    ring_trace_indices = []
    text_trace_indices = []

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

        if len(uw_anschluesse) == 0:

            print("\nSuche:", repr(anzeigename))

            for a in anschluesse:

                if anzeigename.lower() in a["UW"].lower():
                    print("   Anschluss:", repr(a["UW"]))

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

        # Hovertext direkt neu erzeugen
        hover = (
            f"<b>{anzeigename}</b><br>"
            f"Einspeisung: {ein_sum:,.1f} MWh<br>"
            f"Bezug: {bez_sum:,.1f} MWh<br>"
            f"Anschlüsse: {len(uw_anschluesse)}"
        )

        fig.add_trace(

            go.Scatter3d(

                name=f"{anzeigename} {ein_sum:.0f}/{bez_sum:.0f}",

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

                hovertemplate=(
                    f"<b>{anzeigename}</b><br>"
                    f"Einspeisung: {ein_sum:.1f} MWh<br>"
                    f"Bezug: {bez_sum:.1f} MWh"
                    "<extra></extra>"
                ),

                showlegend=False

            ),
            row=1,
            col=1

        )

        kreis_trace_indices.append(len(fig.data) - 1)

        # -----------------------------------
        # Bezugsring
        # -----------------------------------

        if bez_sum > 0:

            ringgroesse = max(
                4,
                4 + 12*np.sqrt(bez_sum/max_bez)
            )

            fig.add_trace(

                go.Scatter3d(

                    x=[x],
                    y=[y],
                    z=[Z110],

                    mode="markers",

                    marker=dict(

                        size=kugel + ringgroesse,

                        color="rgba(0,0,0,0)",

                        line=dict(
                            color="royalblue",
                            width=4
                        )

                    ),

                    hoverinfo="skip",

                    showlegend=False

                ),

                row=1,
                col=1

            )

            ring_trace_indices.append(len(fig.data) - 1)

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
                        color="#f0f0f0"
                    ),

                    hoverinfo="skip",

                    showlegend=False

                ),
                row=1,
                col=1

            )

            text_trace_indices.append(len(fig.data) - 1)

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
                textfont=dict(size=8, color="#f0f0f0"),

                hovertemplate=
                    f"<b>{anzeigename}</b>"
                    "<br>380-kV-Knoten"
                    "<extra></extra>",

                showlegend=False

            ),
            row=1,
            col=1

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

    # =====================================================
    # Beispiel-Jahreslastgang rechts
    # =====================================================

    erste_leitung = None

    for c in daten.columns[1:]:

        erste_leitung = c
        break

    if erste_leitung is not None:

        fig.add_trace(

            go.Scatter(

                x=daten["Datum"],

                y=daten[erste_leitung],

                mode="lines",

                line=dict(width=1, color="#d0d0d0"),

                name=erste_leitung,

                hovertemplate=
                    "%{x}<br>" +
                    "%{y:.1f} MW" +
                    "<extra></extra>"

            ),

            row=1,
            col=2

        )

    # =========================================================
    # Dropdown-Liste UWs
    # =========================================================

    uw_namen = []

    for c in daten.columns[1:]:

        if str(c).strip():

            uw_namen.append(str(c))

    uw_namen = sorted(
        list(set(uw_namen)),
        key=lambda x: int(re.search(r"\d+", x).group())
        if re.search(r"\d+", x)
        else float("inf")
    )

    # =========================================================
    # ersten UW-Lastgang anzeigen
    # =========================================================

    if uw_namen:

        start_uw = uw_namen[0]

        fig.data[-1].x = daten["Datum"]
        fig.data[-1].y = daten[start_uw]
        fig.data[-1].name = start_uw

    # =========================================================
    # Layout
    # =========================================================

    fig.update_layout(

        title=dict(
            text="3D-Ebenenmodell Stromnetz mit Einspeisung und Bezug",
            x=0.5,
            font=dict(size=24)
        ),

        margin=dict(
            l=0,
            r=0,
            t=50,
            b=0
        ),

        paper_bgcolor="#171717",
        plot_bgcolor="#171717",

        showlegend=False,

        scene=dict(

            bgcolor="#171717",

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

        ),
        xaxis=dict(
            title="Zeit",
            color="#d0d0d0",
            gridcolor="#444444",
            zerolinecolor="#555555"
        ),

        yaxis=dict(
            title="MW",
            color="#d0d0d0",
            gridcolor="#444444",
            zerolinecolor="#555555"
        ),
        
    )

    # =========================================================
    # HTML speichern
    # =========================================================

    import os
    import json
    import plotly.io as pio
    from config import GPROFIL_ASSETS_DIR, GPROFIL_OUTPUT_DIR

    # Unterordner HTML erzeugen
    html_output_dir = GPROFIL_OUTPUT_DIR / "HTML"
    html_output_dir.mkdir(parents=True, exist_ok=True)

    html_datei = str(html_output_dir / "Ebenenmodell_Zeitstrahl.html")

    # ---------------------------------------------------------
    # Logo als Base64 in HTML einbetten
    # ---------------------------------------------------------

    logo_datei = GPROFIL_ASSETS_DIR / "icons" / "mitnetzlogo.png"

    with open(logo_datei, "rb") as f:
        logo_base64 = base64.b64encode(f.read()).decode("utf-8")
    
    # =========================================================
    # Animationsdaten für JavaScript vorbereiten
    # =========================================================

    zeitpunkte_json = json.dumps(
        [
            d.strftime("%d.%m.%Y %H:%M")
            for d in daten["Datum"]
        ],
        separators=(",", ":")
    )

    auslastung_base64 = base64.b64encode(
        auslastungsmatrix.tobytes()
    ).decode("ascii")

    animation_trace_groups_json = json.dumps(
        [
            l["trace_indices"]
            for l in animations_leitungen
        ],
        separators=(",", ":")
    )

    kreis_trace_indices_json = json.dumps(kreis_trace_indices, separators=(",", ":"))
    ring_trace_indices_json = json.dumps(ring_trace_indices, separators=(",", ":"))
    text_trace_indices_json = json.dumps(text_trace_indices, separators=(",", ":"))

    # Leitungsdaten für die interaktive Auswahl
    leitung_eigenschaften = []

    for l in animations_leitungen:
        leitung_eigenschaften.append({
            "leitung": l["leitung"],
            "LTG": l.get("LTG", ""),
            "LTH": l.get("LTH", ""),
            "beseilung": l["beseilung"],
            "beseilung_farbe": l["beseilung_farbe"],
            "Ice": None if pd.isna(l["Ice"]) else float(l["Ice"]),
            "R1": None if pd.isna(l["R1"]) else float(l["R1"]),
            "X1": None if pd.isna(l["X1"]) else float(l["X1"]),
            "R0": None if pd.isna(l["R0"]) else float(l["R0"]),
            "X0": None if pd.isna(l["X0"]) else float(l["X0"]),
            "Izul_Last": None if pd.isna(l["Izul_Last"]) else float(l["Izul_Last"]),
            "Izul_Wind": None if pd.isna(l["Izul_Wind"]) else float(l["Izul_Wind"]),
            "Auslastung Mittel 2025": None if pd.isna(l["Auslastung Mittel 2025"]) else float(l["Auslastung Mittel 2025"]),
            "Relative Auslastung Mittel": None if pd.isna(l["Relative Auslastung Mittel"]) else float(l["Relative Auslastung Mittel"]),
            "Trassierung": None if pd.isna(l["Trassierung"]) else float(l["Trassierung"]),
            "Länge (km)": None if pd.isna(l["Länge (km)"]) else float(l["Länge (km)"]),
            "CB": None if pd.isna(l["CB"]) else float(l["CB"]),
            "CE": None if pd.isna(l["CE"]) else float(l["CE"])
        })

    leitung_eigenschaften_json = json.dumps(
        leitung_eigenschaften,
        ensure_ascii=False,
        separators=(",", ":")
    )

    # Beseilungs-Legende mit exakt derselben Reihenfolge/Farbzuordnung
    beseilungs_legend = []
    for _, r in typen_beseilung.iterrows():
        seil = str(r["kleinstes Leiterseil"]).strip()
        beseilungs_legend.append({
            "name": seil,
            "farbe": beseilungsfarben.get(seil, "white"),
            "mw": None if pd.isna(r["Tragfaehigkeit MW"]) else float(r["Tragfaehigkeit MW"]),
            "amp": None if pd.isna(r["Tragfaehigkeit A"]) else float(r["Tragfaehigkeit A"])
        })

    beseilungs_legend_json = json.dumps(
        beseilungs_legend,
        ensure_ascii=False,
        separators=(",", ":")
    )

    pio.write_html(
        fig,
        file=html_datei,
        include_plotlyjs=True,
        full_html=True,
        auto_open=False
    )

    # Jahresbilanz aus den tatsächlich vorliegenden Lastgangspalten.
    # Positiv = Einspeisung, negativ = Bezug gemäß Vorzeichen der Quelldaten.
    bilanz_rows = []
    for _col in daten.columns[1:]:
        _s = pd.to_numeric(daten[_col], errors="coerce")
        _valid = _s.dropna()
        if _valid.empty:
            continue
        _ein_mwh = float(_valid.clip(lower=0).sum() * 0.25)
        _bez_mwh = float((-_valid.clip(upper=0)).sum() * 0.25)
        bilanz_rows.append({
            "Name": str(_col), "Einspeisung MWh": _ein_mwh,
            "Bezug MWh": _bez_mwh, "Saldo MWh": _ein_mwh - _bez_mwh,
            "Messwerte": int(_valid.size), "Fehlwerte": int(_s.isna().sum())
        })

    if bilanz_rows:
        _bdf = pd.DataFrame(bilanz_rows).sort_values("Name")
        _fig_bilanz = make_subplots(
            rows=2, cols=1, shared_xaxes=False, vertical_spacing=0.16,
            subplot_titles=("Jahresenergie je Lastgang (MWh)", "Datenabdeckung je Lastgang")
        )
        _fig_bilanz.add_trace(go.Bar(
            x=_bdf["Name"], y=_bdf["Einspeisung MWh"], name="Einspeisung", marker_color="#008000"
        ), row=1, col=1)
        _fig_bilanz.add_trace(go.Bar(
            x=_bdf["Name"], y=-_bdf["Bezug MWh"], name="Bezug (negativ)", marker_color="#ff4500"
        ), row=1, col=1)
        _fig_bilanz.add_trace(go.Scatter(
            x=_bdf["Name"], y=_bdf["Saldo MWh"], name="Saldo", mode="lines+markers", marker_color="#f0c419"
        ), row=1, col=1)
        _fig_bilanz.add_trace(go.Bar(
            x=_bdf["Name"], y=_bdf["Messwerte"], name="Gültige Viertelstunden", marker_color="#4575b4"
        ), row=2, col=1)
        _fig_bilanz.add_trace(go.Bar(
            x=_bdf["Name"], y=_bdf["Fehlwerte"], name="Fehlende Viertelstunden", marker_color="#999999"
        ), row=2, col=1)
        _fig_bilanz.update_layout(
            title="Energie-Bilanz und Datenqualität – vorhandene Lastgänge",
            barmode="relative", template="plotly_dark", height=1000,
            xaxis_tickangle=-60, xaxis2_tickangle=-60,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0)
        )
        _fig_bilanz.update_yaxes(title_text="MWh", row=1, col=1)
        _fig_bilanz.update_yaxes(title_text="Viertelstunden", row=2, col=1)
        pio.write_html(
            _fig_bilanz, file=str(html_output_dir / "Energie_Bilanzen.html"),
            include_plotlyjs=True, full_html=True, auto_open=False
        )

    # Jahresverläufe für die interaktive Leitungsauswahl im rechten Diagramm.
    jahresverlaeufe_json = json.dumps({
        str(c): [None if pd.isna(v) else float(v) for v in pd.to_numeric(daten[c], errors="coerce")]
        for c in daten.columns[1:]
    }, ensure_ascii=False, separators=(",", ":"))

    # =========================================================
    # Verschiebbarer Trenner zwischen 3D-Karte und Lastgang
    # =========================================================

    with open(html_datei, "r", encoding="utf-8") as f:
        html = f.read()

    html = html.replace(
        "</body>",
        f"""
        <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">

        <style>

        /* -----------------------------------------------------
           Ansichtsumschaltung Desktop / Handy
           ----------------------------------------------------- */

        #ansicht_toggle {{
            position: fixed;
            top: 10px;
            right: 15px;
            z-index: 1000001;
            background: #303030;
            color: #f0f0f0;
            border: 1px solid #707070;
            border-radius: 5px;
            padding: 7px 12px;
            font-size: 12px;
            cursor: pointer;
            box-shadow: 0 2px 6px rgba(0,0,0,0.25);
        }}

        #ansicht_toggle:hover {{
            background: #414141;
        }}

        #ansicht_toggle:active {{
            background: #505050;
        }}

        #zeitsteuerung {{
            position: fixed;
            left: 20px;
            bottom: 20px;
            z-index: 1000000;

            background: #242424;
            color: #e0e0e0;
            padding: 8px 12px;

            border: 1px solid #666;
            border-radius: 5px;

            box-shadow: 0 2px 6px rgba(0,0,0,0.20);

            display: flex;
            align-items: center;
            gap: 8px;
        }}

        #zeit_slider {{
            width: 500px;
        }}

        #zeit_text {{
            min-width: 130px;
            font-family: monospace;
            color: #f2f2f2 !important;
            text-shadow: 0 1px 2px rgba(0,0,0,0.8);
        }}

        #zeitsteuerung button, #zeitsteuerung select {{
            background: #303030;
            color: #f0f0f0;
            border: 1px solid #666;
        }}

        #zeitsteuerung input[type="range"] {{
            accent-color: #bdbdbd;
        }}

        #seitenpanel {{
            position: fixed;
            left: 15px;
            top: 55px;
            z-index: 1000000;
            background: rgba(20,25,30,0.97);
            color: #e0e0e0;
            padding: 10px 12px;
            border: 1px solid #666;
            border-radius: 5px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.20);
            max-height: 72vh;
            overflow-y: auto;
            min-width: 285px;
            font-family: Arial, sans-serif;
            font-size: 12px;
        }}

        .panel-label {{
            font-weight: bold;
            display: block;
            margin: 5px 0 3px 0;
        }}

        .panel-select {{
            width: 100%;
            box-sizing: border-box;
            margin-bottom: 8px;
            background: #303030;
            color: #f0f0f0;
            border: 1px solid #666;
        }}

        .panel-select option {{
            background: #303030;
            color: #f0f0f0;
        }}

        .leitung-info {{
            margin: -3px 0 9px 0;
            padding: 5px 7px;
            border-left: 2px solid #65717d;
            color: #f0f3f6;
            font-size: 11px;
            line-height: 1.45;
            background: rgba(35,40,46,0.75);
        }}

        #legende {{
            margin-top: 8px;
        }}

        #legende_titel {{
            font-weight: bold;
            margin-bottom: 6px;
        }}

        .legend-table {{
            width: 275px;
            max-width: 275px;
            border-collapse: collapse;
            font-size: 11px;
            table-layout: fixed;
            color: #f0f3f6;
        }}

        .legend-table th {{
            text-align: left;
            color: #e8edf2;
            font-weight: bold;
            padding: 2px 5px 5px 0;
            border-bottom: 1px solid #42515f;
        }}

        .legend-table td {{
            padding: 3px 5px 3px 0;
            white-space: nowrap;
            color: #f0f3f6;
        }}

        .legend-table th:nth-child(1), .legend-table td:nth-child(1) {{ width: 34px; }}
        .legend-table th:nth-child(2), .legend-table td:nth-child(2) {{ width: 86px; }}
        .legend-table th:nth-child(3), .legend-table td:nth-child(3) {{ width: 58px; }}
        .legend-table th:nth-child(4), .legend-table td:nth-child(4) {{ width: 47px; }}

        .legend-table .legend-swatch {{
            width: 34px;
            padding-right: 7px;
        }}

        .legend-color {{
            width: 30px;
            height: 7px;
            display: inline-block;
            border: 1px solid #7f8a94;
            vertical-align: middle;
        }}

        .legend-row {{
            display: flex;
            align-items: center;
            margin: 3px 0;
            gap: 6px;
        }}

        .legend-color {{
            width: 28px;
            height: 10px;
            display: inline-block;
            border: 1px solid #888;
            flex-shrink: 0;
        }}

        .legend-gradient {{
            height: 12px;
            width: 240px;
            border: 1px solid #888;
            background: linear-gradient(to right, #1e9cff, #20d98a, #f3e51d, #ff8c00, #ff2020);
        }}

        .legend-scale {{
            display: flex;
            justify-content: space-between;
            width: 240px;
            font-size: 11px;
        }}

        #hinweis {{
            margin-top: 12px;
            padding: 9px 10px;
            border: 1px solid #2d5875;
            border-radius: 5px;
            background: rgba(18, 35, 50, 0.95);
            color: #dcecff;
            line-height: 1.45;
        }}

        .hinweis-titel {{
            font-weight: bold;
            color: #8dccff;
            margin-bottom: 4px;
        }}

        #splitter {{
            position: fixed;
            top: 50px;
            bottom: 0;
            left: 70%;
            width: 14px;
            margin-left: -7px;

            background: #38414a;
            cursor: col-resize;
            border-left: 1px solid #65717d;
            border-right: 1px solid #65717d;

            z-index: 999999;
            user-select: none;
        }}

        #splitter:hover {{
            background: #888;
        }}

        #splitter.dragging {{
            background: #aaa;
        }}

        /* -----------------------------------------------------
           Handy-Ansicht
           ----------------------------------------------------- */

        body.mobile-view #splitter {{
            display: none;
        }}

        body.mobile-view #seitenpanel {{
            left: 10px;
            right: 10px;
            top: 55px;
            min-width: 0;
            width: auto;
            max-height: 42vh;
            box-sizing: border-box;
            font-size: 13px;
        }}

        body.mobile-view .panel-select {{
            height: 38px;
            font-size: 14px;
        }}

        body.mobile-view .legend-table {{
            width: 100%;
            max-width: 100%;
            font-size: 12px;
        }}

        body.mobile-view #zeitsteuerung {{
            left: 8px;
            right: 8px;
            bottom: 8px;
            box-sizing: border-box;
            width: auto;
            padding: 8px 9px;
            flex-wrap: wrap;
            justify-content: center;
        }}

        body.mobile-view #zeit_slider {{
            width: min(72vw, 420px);
            min-width: 150px;
            height: 32px;
        }}

        body.mobile-view #zeitsteuerung button,
        body.mobile-view #zeitsteuerung select {{
            min-height: 36px;
            font-size: 14px;
        }}

        body.mobile-view #zeit_text {{
            min-width: 115px;
            font-size: 12px;
        }}

        body.mobile-view #ansicht_toggle {{
            top: 9px;
            right: 10px;
            min-height: 38px;
            padding: 7px 12px;
            font-size: 13px;
        }}

        html, body {{
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden;
            background: #101419 !important;
        }}

        .plotly-graph-div {{
            border: none !important;
            outline: none !important;
        }}

        #mnlogo {{
            position: fixed;
            top: 8px;
            left: 15px;

            width: 135px;
            height: auto;

            z-index: 1000000;
            pointer-events: none;
        }}

        </style>

        <button id="ansicht_toggle" type="button" title="Zur Handy-Ansicht wechseln">Handy-Ansicht</button>

        <img id="mnlogo"
            src="data:image/png;base64,{logo_base64}">

        <div id="splitter"></div>

        <div id="seitenpanel">

            <label class="panel-label">Leitung einfärben nach:</label>
            <select id="leitungsfarbe" class="panel-select">
                <option value="auslastung">Auslastung / Zeit</option>
                <option value="beseilung">Beseilung</option>
                <option value="Ice">Ice</option>
                <option value="R1">R1</option>
                <option value="X1">X1</option>
                <option value="R0">R0</option>
                <option value="X0">X0</option>
                <option value="Izul_Last">Izul Last</option>
                <option value="Izul_Wind">Izul Wind</option>
                <option value="Auslastung Mittel 2025">Auslastung Mittel 2025</option>
                <option value="Relative Auslastung Mittel">Relative Auslastung Mittel</option>
                <option value="Trassierung">Trassierung [°C]</option>
                <option value="Länge (km)">Länge</option>
                <option value="CB">CB</option>
                <option value="CE">CE</option>
            </select>

            <label class="panel-label">Kreise / Ringe:</label>
            <select id="knotenanzeige" class="panel-select">
                <option value="beides">Kreise + Ringe</option>
                <option value="kreise">Nur Kreise</option>
                <option value="ringe">Nur Ringe</option>
                <option value="keine">Keine</option>
            </select>

            <div id="legende">
                <div id="legende_titel"></div>
                <div id="legende_inhalt"></div>
            </div>

            <label class="panel-label leitung-label">Leitung:</label>
            <select id="leitung_auswahl" class="panel-select">
                <option value="">Keine Leitung ausgewählt</option>
            </select>
            <div id="leitung_info" class="leitung-info">
                <div>LTG: –</div>
                <div>LTH: –</div>
            </div>

            <div id="hinweis">
                <div class="hinweis-titel">ⓘ Hinweis:</div>
                <div>UW-Namen werden immer angezeigt.</div>
                <div>Kreise und Ringe können unabhängig</div>
                <div>ein-/ausgeblendet werden.</div>
            </div>
        </div>

        <div id="zeitsteuerung">
            <button id="play" title="Animation starten">▶</button>
            <label>Geschwindigkeit:</label>
            <select id="geschwindigkeit">
                <option value="1000">0,1 ×</option>
                <option value="500">0,2 ×</option>
                <option value="250">0,5 ×</option>
                <option value="100" selected>1 ×</option>
                <option value="50">2 ×</option>
                <option value="25">4 ×</option>
                <option value="10">10 ×</option>
            </select>
            <input id="zeit_slider" type="range" min="0" max="{len(daten)-1}" value="0">
            <span id="zeit_text"></span>
        </div>

        <script>

        (function () {{

            const graph =
                document.querySelector(
                    ".plotly-graph-div"
                );

            const ansichtsToggle =
                document.getElementById("ansicht_toggle");

            let mobileAnsicht = false;

            // Dunkles, kontrastreiches Grundlayout ohne weißen Plot-Rand.
            if (graph) {{
                Plotly.relayout(graph, {{
                    "paper_bgcolor": "#101419",
                    "plot_bgcolor": "#101419",
                    "font.color": "#e8edf2",
                    "title.font.color": "#e8edf2",
                    "title.font.size": 28
                }});
            }}

            const animationTraceGroups =
                {animation_trace_groups_json};

            const kreisTraceIndices = {kreis_trace_indices_json};
            const ringTraceIndices = {ring_trace_indices_json};
            const textTraceIndices = {text_trace_indices_json};

            const animationBase64 =
                "{auslastung_base64}";

            const animationTimes =
                {zeitpunkte_json};
            const jahresverlaeufe = {jahresverlaeufe_json};
            const jahresZeitpunkte = {json.dumps([d.strftime("%Y-%m-%dT%H:%M:%S") for d in daten["Datum"]], separators=(",", ":"))};
            const jahresTraceIndex = graph.data.length - 1;

            const animationRows =
                {len(daten)};

            const animationCols =
                {len(animations_leitungen)};


            const slider =
                document.getElementById(
                    "zeit_slider"
                );

            const playButton =
                document.getElementById(
                    "play"
                );

            const zeitText =
                document.getElementById(
                    "zeit_text"
                );

            const geschwindigkeit =
                document.getElementById(
                    "geschwindigkeit"
                );

            const leitungsfarbe =
                document.getElementById(
                    "leitungsfarbe"
                );

            const knotenanzeige =
                document.getElementById("knotenanzeige");

            const leitungAuswahl =
                document.getElementById("leitung_auswahl");

            const leitungInfo =
                document.getElementById("leitung_info");

            const leitungsEigenschaften =
                {leitung_eigenschaften_json};

            const beseilungsLegend =
                {beseilungs_legend_json};

            const eigenschaftNamen = {{
                "auslastung": "Auslastung / Zeit",
                "beseilung": "Beseilung / Tragfähigkeit",
                "Ice": "Ice",
                "R1": "R1",
                "X1": "X1",
                "R0": "R0",
                "X0": "X0",
                "Izul_Last": "Izul Last",
                "Izul_Wind": "Izul Wind",
                "Auslastung Mittel 2025": "Mittlere Auslastung [A]",
                "Relative Auslastung Mittel": "Relative Auslastung Mittel [%]",
                "Trassierung": "Trassierungstemperatur [°C]",
                "Länge (km)": "Länge [km]",
                "CB": "CB",
                "CE": "CE"
            }};

            let farbmodus = "auslastung";

            let animationMatrix = null;

            let aktuellerZeitpunkt = 0;

            let animationTimer = null;

            let animationLaeuft = false;


            const auslastungsfarben = [
                "#006400", "#008000", "#32CD32", "#9ACD32", "#FFFF00",
                "#FFD700", "#FFA500", "#FF8C00", "#FF4500", "#FF2400", "#FF0000"
            ];


            function auslastungFarbe(stufe) {{

                if (stufe === 255) {{
                    return "#808890";
                }}

                if (
                    stufe < 0 ||
                    stufe >= auslastungsfarben.length
                ) {{
                    return "#808890";
                }}

                return auslastungsfarben[stufe];

            }}


            function numerischeFarbe(wert, min, max) {{

                if (
                    wert === null ||
                    wert === undefined ||
                    Number.isNaN(wert)
                ) {{
                    return "#808890";
                }}

                if (max <= min) {{
                    return "#808890";
                }}

                let t = (wert - min) / (max - min);
                t = Math.max(0, Math.min(1, t));

                // Dunkles Lila vermeiden: nur der helle Bereich der
                // Turbo-Skala wird verwendet.
                t = 0.18 + t * 0.80;

                const turbo = [
                    [48,18,59], [68,1,84], [87,0,106], [102,0,128],
                    [118,0,141], [132,1,150], [144,3,157], [156,6,163],
                    [166,11,166], [176,18,164], [185,25,161], [193,33,156],
                    [201,42,150], [208,51,143], [214,60,136], [220,70,127],
                    [225,80,119], [230,91,110], [234,102,101], [238,113,91],
                    [241,124,81], [244,135,70], [247,146,60], [249,158,49],
                    [251,169,38], [252,181,29], [253,192,22], [253,203,17],
                    [252,214,16], [250,225,17], [248,235,20], [245,245,23]
                ];

                const p = t * (turbo.length - 1);
                const i = Math.floor(p);
                const f = p - i;

                const a = turbo[Math.min(i, turbo.length - 1)];
                const b = turbo[Math.min(i + 1, turbo.length - 1)];

                const r = Math.round(a[0] + (b[0] - a[0]) * f);
                const g = Math.round(a[1] + (b[1] - a[1]) * f);
                const bcol = Math.round(a[2] + (b[2] - a[2]) * f);

                return `rgb(${{r}},${{g}},${{bcol}})`;
            }}

            const eigenschaftMinMax = {{}};

            [
                "Ice", "R1", "X1", "R0", "X0",
                "Izul_Last", "Izul_Wind",
                "Auslastung Mittel 2025", "Relative Auslastung Mittel", "Trassierung",
                "Länge (km)", "CB", "CE"
            ].forEach(function (key) {{

                const werte = leitungsEigenschaften
                    .map(function (l) {{ return l[key]; }})
                    .filter(function (v) {{
                        return v !== null &&
                               v !== undefined &&
                               !Number.isNaN(v);
                    }});

                if (!werte.length) {{
                    eigenschaftMinMax[key] = {{ min: 0, max: 1, rawMax: 1, clipped: false }};
                    return;
                }}

                werte.sort(function(a, b) {{ return a - b; }});

                // Robuste Skala: einzelne Ausreißer sollen nicht die
                // komplette Karte verfärben. Ice wird stärker gekappt,
                // R/X und Izul etwas weniger stark.
                let q = 0.98;
                if (key === "R1" || key === "X1" || key === "R0" || key === "X0") q = 0.99;
                if (key === "Izul_Last" || key === "Izul_Wind") q = 0.98;
                if (key === "Ice") q = 0.95;

                const qi = Math.min(werte.length - 1, Math.max(0, Math.floor((werte.length - 1) * q)));
                const minVal = werte[0];
                const maxVal = werte[qi];
                const rawMax = werte[werte.length - 1];

                eigenschaftMinMax[key] = {{
                    min: minVal,
                    max: maxVal > minVal ? maxVal : rawMax,
                    rawMax: rawMax,
                    clipped: rawMax > maxVal * 1.05
                }};
            }});

            // Izul-Werte in diskrete Stufen aufteilen, damit die Karte
            // trotz großer Wertebereiche klar unterscheidbare Farben zeigt.
            const izulStufen = {{}};
            ["Izul_Last", "Izul_Wind"].forEach(function(key) {{
                const werte = leitungsEigenschaften.map(l => l[key])
                    .filter(v => v !== null && v !== undefined && Number.isFinite(v))
                    .sort((a, b) => a - b);
                izulStufen[key] = [];
                for (let i = 1; i < 10; i++) {{
                    if (werte.length) izulStufen[key].push(werte[Math.min(werte.length - 1, Math.floor(i * (werte.length - 1) / 10))]);
                }}
            }});
            // Einheitliche, vertraute Auslastungsskala: grün -> gelb -> rot.
            const stufenFarben = auslastungsfarben.slice(0, 10);
            // Quantil-Stufen sorgen dafür, dass auch bei stark gebündelten
            // Werten mehrere Farben sichtbar werden. Die Legende zeigt dieselben Grenzen.
            const auslastungStufen = {{}};
            ["Auslastung Mittel 2025", "Relative Auslastung Mittel"].forEach(function(key) {{
                const werte = leitungsEigenschaften.map(l => l[key])
                    .filter(v => v !== null && v !== undefined && Number.isFinite(v) && v >= 0)
                    .sort((a, b) => a - b);
                const grenzen = [];
                for (let i = 1; i < 10; i++) {{
                    if (werte.length) grenzen.push(werte[Math.min(werte.length - 1, Math.floor(i * (werte.length - 1) / 10))]);
                }}
                auslastungStufen[key] = Array.from(new Set(grenzen));
            }});
            const trassierungWerte = Array.from(new Set(leitungsEigenschaften
                .map(l => l.Trassierung).filter(v => v !== null && v !== undefined && Number.isFinite(v))))
                .sort((a, b) => a - b);
            const trassierungFarben = ["#4575b4", "#fdae61", "#d73027", "#7b3294", "#008837"];

            function eigenschaftFarbe(j, key) {{

                const l = leitungsEigenschaften[j];

                if (!l) {{
                    return "#808890";
                }}

                if (key === "beseilung") {{
                    return l.beseilung ? (l.beseilung_farbe || "#d8dde3") : "#8a949e";
                }}

                if (key === "Trassierung") {{
                    const v = l.Trassierung;
                    if (v === null || v === undefined || !Number.isFinite(v)) return "#808890";
                    const idx = trassierungWerte.findIndex(x => x === v);
                    return trassierungFarben[Math.max(0, idx) % trassierungFarben.length];
                }}

                if (key === "Auslastung Mittel 2025" || key === "Relative Auslastung Mittel") {{
                    const v = l[key];
                    if (v === null || v === undefined || !Number.isFinite(v)) return "#808890";
                    const grenzen = auslastungStufen[key] || [];
                    let stufe = 0;
                    grenzen.forEach(grenze => {{ if (v > grenze) stufe++; }});
                    return auslastungsfarben[Math.min(stufe, auslastungsfarben.length - 1)];
                }}

                if (key === "Izul_Last" || key === "Izul_Wind") {{
                    const v = l[key];
                    if (v === null || v === undefined || !Number.isFinite(v)) return "#808890";
                    let stufe = 0;
                    (izulStufen[key] || []).forEach(grenze => {{ if (v > grenze) stufe++; }});
                    return stufenFarben[Math.min(stufe, stufenFarben.length - 1)];
                }}

                const mm = eigenschaftMinMax[key];

                return numerischeFarbe(
                    l[key],
                    mm.min,
                    mm.max
                );
            }}

            function aktualisiereLeitungsfarben(index) {{
                const farben = [];
                const traceIndices = [];
                for (let j = 0; j < animationCols; j++) {{
                    let farbe;
                    if (farbmodus === "auslastung") {{
                        const matrixIndex = index * animationCols + j;
                        const matrixWert = animationMatrix ? animationMatrix[matrixIndex] : 255;
                        if (matrixWert === 255) {{
                            const l = leitungsEigenschaften[j];
                            const mittel = l ? l["Relative Auslastung Mittel"] : null;
                            if (mittel !== null && mittel !== undefined && Number.isFinite(mittel)) {{
                                farbe = auslastungFarbe(Math.max(0, Math.min(100, mittel)) / 10);
                            }} else {{
                                farbe = "#808890";
                            }}
                        }} else {{
                            farbe = auslastungFarbe(matrixWert);
                        }}
                    }} else {{
                        farbe = eigenschaftFarbe(j, farbmodus);
                    }}
                    const traces = animationTraceGroups[j] || [];
                    for (let k = 0; k < traces.length; k++) {{
                        traceIndices.push(traces[k]);
                        farben.push(farbe);
                    }}
                }}
                if (traceIndices.length) Plotly.restyle(graph, {{"line.color": farben}}, traceIndices);
            }}

            function aktualisiereLegende() {{

                const titel = document.getElementById("legende_titel");
                const inhalt = document.getElementById("legende_inhalt");

                titel.textContent = eigenschaftNamen[farbmodus] || farbmodus;
                inhalt.innerHTML = "";

                if (farbmodus === "beseilung") {{
                    const table = document.createElement("table");
                    table.className = "legend-table";
                    table.innerHTML =
                        '<thead><tr>' +
                        '<th></th><th>Beseilung</th><th>Tragfähigkeit</th><th>Izul</th>' +
                        '</tr></thead>';

                    const tbody = document.createElement("tbody");

                    beseilungsLegend.forEach(function (l) {{
                        const row = document.createElement("tr");
                        const mw = l.mw !== null ? l.mw.toFixed(0) + " MW" : "–";
                        const amp = l.amp !== null ? l.amp.toFixed(0) + " A" : "–";
                        row.innerHTML =
                            '<td class="legend-swatch"><span class="legend-color" style="background:' + l.farbe + '"></span></td>' +
                            '<td>' + l.name + '</td>' +
                            '<td>' + mw + '</td>' +
                            '<td>' + amp + '</td>';
                        tbody.appendChild(row);
                    }});

                    // Unterspannung bleibt weiß; wirklich fehlende Beseilung/Zuordnung wird grau.
                    const leer = document.createElement("tr");
                    leer.innerHTML =
                        '<td class="legend-swatch"><span class="legend-color" style="background:#8a949e"></span></td>' +
                        '<td colspan="3">Keine Beseilung / keine Zuordnung</td>';
                    tbody.appendChild(leer);

                    const unter = document.createElement("tr");
                    unter.innerHTML =
                        '<td class="legend-swatch"><span class="legend-color" style="background:white"></span></td>' +
                        '<td colspan="3">Unterspannung</td>';
                    tbody.appendChild(unter);

                    table.appendChild(tbody);
                    inhalt.appendChild(table);
                    return;
                }}

                if (farbmodus === "auslastung") {{
                    const labels = ["0 %", "10 %", "20 %", "30 %", "40 %", "50 %", "60 %", "70 %", "80 %", "90 %", "100 %"];
                    labels.forEach(function (label, i) {{
                        const row = document.createElement("div");
                        row.className = "legend-row";
                        row.innerHTML = '<span class="legend-color" style="background:' + auslastungsfarben[i] + '"></span><span>' + label + '</span>';
                        inhalt.appendChild(row);
                    }});
                    return;
                }}

                if (farbmodus === "Trassierung") {{
                    trassierungWerte.forEach(function (v, i) {{
                        const row = document.createElement("div");
                        row.className = "legend-row";
                        row.innerHTML = '<span class="legend-color" style="background:' +
                            trassierungFarben[i % trassierungFarben.length] +
                            '"></span><span>' + formatLegendenwert(v) + ' °C</span>';
                        inhalt.appendChild(row);
                    }});
                    if (!trassierungWerte.length) {{
                        inhalt.textContent = "Keine Trassierungswerte vorhanden";
                    }}
                    return;
                }}

                if (farbmodus === "Izul_Last" || farbmodus === "Izul_Wind") {{
                    const werte = leitungsEigenschaften.map(l => l[farbmodus])
                        .filter(v => v !== null && v !== undefined && Number.isFinite(v));
                    const grenzen = izulStufen[farbmodus] || [];
                    for (let i = 0; i < stufenFarben.length; i++) {{
                        const row = document.createElement("div");
                        row.className = "legend-row";
                        let label;
                        if (!werte.length) label = "Keine Daten";
                        else if (i === 0) label = "≤ " + formatLegendenwert(grenzen[0] ?? Math.min(...werte)) + " A";
                        else if (i === stufenFarben.length - 1) label = "> " + formatLegendenwert(grenzen[grenzen.length - 1] ?? Math.max(...werte)) + " A";
                        else label = "(" + formatLegendenwert(grenzen[i-1]) + "; " + formatLegendenwert(grenzen[i] ?? grenzen[grenzen.length - 1]) + "] A";
                        row.innerHTML = '<span class="legend-color" style="background:' + stufenFarben[i] + '"></span><span>' + label + '</span>';
                        inhalt.appendChild(row);
                    }}
                    return;
                }}

                if (farbmodus === "Auslastung Mittel 2025" || farbmodus === "Relative Auslastung Mittel") {{
                    const werte = leitungsEigenschaften.map(l => l[farbmodus])
                        .filter(v => v !== null && v !== undefined && Number.isFinite(v) && v >= 0)
                        .sort((a, b) => a - b);
                    const grenzen = auslastungStufen[farbmodus] || [];
                    const einheit = farbmodus === "Auslastung Mittel 2025" ? " A" : " %";
                    const stellen = farbmodus === "Auslastung Mittel 2025" ? 0 : 1;
                    for (let i = 0; i < auslastungsfarben.length; i++) {{
                        let label;
                        if (!werte.length) label = "Keine Daten";
                        else if (i === 0) label = "≤ " + formatLegendenwert(grenzen[0] ?? werte[0], stellen) + einheit;
                        else if (i === auslastungsfarben.length - 1) label = "> " + formatLegendenwert(grenzen[grenzen.length - 1] ?? werte[werte.length - 1], stellen) + einheit;
                        else label = "(" + formatLegendenwert(grenzen[i - 1], stellen) + "; " + formatLegendenwert(grenzen[i] ?? grenzen[grenzen.length - 1], stellen) + "]" + einheit;
                        const row = document.createElement("div");
                        row.className = "legend-row";
                        row.innerHTML = '<span class="legend-color" style="background:' + auslastungsfarben[i] + '"></span><span>' + label + '</span>';
                        inhalt.appendChild(row);
                    }}
                    return;
                }}

                const mm = eigenschaftMinMax[farbmodus];
                const gradient = document.createElement("div");
                gradient.className = "legend-gradient";
                inhalt.appendChild(gradient);

                const scale = document.createElement("div");
                scale.className = "legend-scale";
                const maxLabel = mm.clipped
                    ? "≤ " + formatLegendenwert(mm.max)
                    : formatLegendenwert(mm.max);
                scale.innerHTML =
                    '<span>' + formatLegendenwert(mm.min) + '</span>' +
                    '<span>' + maxLabel + '</span>';
                inhalt.appendChild(scale);
            }}

            function formatLegendenwert(v) {{
                if (!Number.isFinite(v)) return "–";
                return Number(v).toLocaleString("de-DE", {{ maximumFractionDigits: 3 }});
            }}

            function setzeZeitsteuerungAktiv(aktiv) {{
                [slider, playButton, geschwindigkeit].forEach(function (element) {{
                    element.disabled = !aktiv;
                }});
                zeitText.style.color = aktiv ? "black" : "#999";
                slider.style.opacity = aktiv ? "1" : "0.45";
                playButton.style.opacity = aktiv ? "1" : "0.45";
                geschwindigkeit.style.opacity = aktiv ? "1" : "0.45";
            }}


            function setzeKnotenanzeige(modus) {{
                const visible = [];
                const indices = [];

                kreisTraceIndices.forEach(i => {{
                    indices.push(i);
                    visible.push(modus === "beides" || modus === "kreise");
                }});

                ringTraceIndices.forEach(i => {{
                    indices.push(i);
                    visible.push(modus === "beides" || modus === "ringe");
                }});

                textTraceIndices.forEach(i => {{
                    indices.push(i);
                    visible.push(true);
                }});

                if (indices.length) Plotly.restyle(graph, {{visible: visible}}, indices);
            }}


            // -------------------------------------------------
            // Leitungsauswahl + Blinkmarkierung
            // -------------------------------------------------

            let ausgewaehlteLeitung = "";
            let blinkTimer = null;
            let blinkAn = true;

            const leitungsAuswahlMap = {{}};

            leitungsEigenschaften.forEach(function(l) {{
                if (!l.leitung) return;
                if (!leitungsAuswahlMap[l.leitung]) {{
                    leitungsAuswahlMap[l.leitung] = l;
                }} else {{
                    // Falls das erste Segment keine LTG/LTH-Bezeichnung hat,
                    // eine spätere vollständige Zuordnung übernehmen.
                    const alt = leitungsAuswahlMap[l.leitung];
                    if (!alt.LTG && l.LTG) alt.LTG = l.LTG;
                    if (!alt.LTH && l.LTH) alt.LTH = l.LTH;
                }}
            }});

            Object.keys(leitungsAuswahlMap)
                .sort(function(a, b) {{ return a.localeCompare(b, "de", {{numeric:true}}); }})
                .forEach(function(name) {{
                    const option = document.createElement("option");
                    option.value = name;
                    option.textContent = name;
                    leitungAuswahl.appendChild(option);
                }});

            function setzeLeitungsBlinken(an) {{
                const indices = [];
                const opacities = [];
                const widths = [];

                for (let j = 0; j < leitungsEigenschaften.length; j++) {{
                    const l = leitungsEigenschaften[j];
                    if (l.leitung !== ausgewaehlteLeitung) continue;

                    const traces = animationTraceGroups[j] || [];
                    for (let k = 0; k < traces.length; k++) {{
                        indices.push(traces[k]);
                        opacities.push(an ? 1 : 0.18);
                        widths.push(an ? 6 : 3);
                    }}
                }}

                if (indices.length) {{
                    Plotly.restyle(graph, {{
                        "line.opacity": opacities,
                        "line.width": widths
                    }}, indices);
                }}
            }}

            function stoppeLeitungsBlinken() {{
                if (blinkTimer !== null) {{
                    clearInterval(blinkTimer);
                    blinkTimer = null;
                }}
                blinkAn = true;
            }}

            function starteLeitungsBlinken() {{
                stoppeLeitungsBlinken();

                // Alle Leitungen zuerst auf Normalzustand zurücksetzen.
                const allIndices = [];
                const allWidths = [];
                const allOpacities = [];
                for (let j = 0; j < animationTraceGroups.length; j++) {{
                    const traces = animationTraceGroups[j] || [];
                    for (let k = 0; k < traces.length; k++) {{
                        allIndices.push(traces[k]);
                        allWidths.push(3);
                        allOpacities.push(1);
                    }}
                }}
                if (allIndices.length) {{
                    Plotly.restyle(graph, {{
                        "line.width": allWidths,
                        "line.opacity": allOpacities
                    }}, allIndices);
                }}

                if (!ausgewaehlteLeitung) return;

                setzeLeitungsBlinken(true);
                blinkTimer = setInterval(function() {{
                    blinkAn = !blinkAn;
                    setzeLeitungsBlinken(blinkAn);
                }}, 450);
            }}

            function aktualisiereLeitungsAuswahlInfo() {{
                const l = leitungsAuswahlMap[ausgewaehlteLeitung];
                if (!l) {{
                    leitungInfo.innerHTML = "<div>LTG: –</div><div>LTH: –</div>";
                    return;
                }}
                leitungInfo.innerHTML =
                    "<div>LTG: " + (l.LTG || "–") + "</div>" +
                    "<div>LTH: " + (l.LTH || "–") + "</div>";
            }}

            leitungAuswahl.addEventListener("change", function() {{
                ausgewaehlteLeitung = this.value;
                aktualisiereLeitungsAuswahlInfo();
                aktualisiereLeitungsfarben(aktuellerZeitpunkt);
                starteLeitungsBlinken();
                const l = leitungsAuswahlMap[ausgewaehlteLeitung];
                let serieName = ausgewaehlteLeitung;
                if (!Object.prototype.hasOwnProperty.call(jahresverlaeufe, serieName) && l) {{
                    serieName = [l.LTH, l.LTG].find(n => n && Object.prototype.hasOwnProperty.call(jahresverlaeufe, n)) || "";
                }}
                if (serieName && Object.prototype.hasOwnProperty.call(jahresverlaeufe, serieName)) {{
                    Plotly.restyle(graph, {{x: [jahresZeitpunkte], y: [jahresverlaeufe[serieName]], name: [serieName]}}, [jahresTraceIndex]);
                }} else if (!ausgewaehlteLeitung) {{
                    const erster = Object.keys(jahresverlaeufe)[0];
                    if (erster) Plotly.restyle(graph, {{x: [jahresZeitpunkte], y: [jahresverlaeufe[erster]], name: [erster]}}, [jahresTraceIndex]);
                }}
            }});

            function base64ToUint8Array(base64) {{

                const binary =
                    atob(base64);

                const bytes =
                    new Uint8Array(
                        binary.length
                    );

                for (
                    let i = 0;
                    i < binary.length;
                    i++
                ) {{

                    bytes[i] =
                        binary.charCodeAt(i);

                }}

                return bytes;

            }}


            function ladeAnimationsdaten() {{

                try {{

                    animationMatrix =
                        base64ToUint8Array(
                            animationBase64
                        );

                    console.log(
                        "Animationsdaten geladen:",
                        animationMatrix.length,
                        "Bytes"
                    );

                    console.log(
                        "Erwartet:",
                        animationRows *
                        animationCols,
                        "Werte"
                    );

                    if (
                        animationMatrix.length !==
                        animationRows * animationCols
                    ) {{

                        console.error(
                            "Falsche Matrixgröße!"
                        );

                        zeitText.textContent =
                            "Fehler: Matrixgröße";

                        return;

                    }}

                    zeigeZeitpunkt(0);

                    console.log(
                        "Zeitsteuerung bereit."
                    );

                }}
                catch (error) {{

                    console.error(
                        "Fehler beim Laden:",
                        error
                    );

                    zeitText.textContent =
                        "Fehler beim Laden";

                }}

            }}


            function zeigeZeitpunkt(index) {{

                if (!animationMatrix) {{

                    console.error(
                        "Keine Animationsdaten"
                    );

                    return;

                }}

                if (
                    index < 0
                ) {{
                    index = 0;
                }}

                if (
                    index >= animationRows
                ) {{
                    index =
                        animationRows - 1;
                }}


                aktuellerZeitpunkt =
                    index;

                slider.value =
                    index;

                zeitText.textContent =
                    animationTimes[index];


                aktualisiereLeitungsfarben(index);

            }}


            slider.addEventListener(
                "input",
                function () {{

                    zeigeZeitpunkt(
                        parseInt(
                            this.value,
                            10
                        )
                    );

                }}
            );


            function starteAnimation() {{

                console.log(
                    "PLAY gedrückt"
                );

                if (!animationMatrix) {{

                    console.error(
                        "Keine Animationsdaten!"
                    );

                    zeitText.textContent =
                        "Keine Animationsdaten";

                    return;

                }}

                if (animationLaeuft) {{
                    return;
                }}

                animationLaeuft = true;
                playButton.textContent = "❚❚";
                playButton.title = "Animation pausieren";

                starteTimer();

            }}

            function starteTimer() {{

                if (animationTimer !== null) {{

                    clearInterval(
                        animationTimer
                    );

                }}

                const intervall =
                    parseInt(
                        geschwindigkeit.value,
                        10
                    );

                animationTimer =
                    setInterval(
                        function () {{

                            let naechster =
                                aktuellerZeitpunkt + 1;

                            if (
                                naechster >=
                                animationRows
                            ) {{

                                naechster = 0;

                            }}

                            zeigeZeitpunkt(
                                naechster
                            );

                        }},
                        intervall
                    );

            }}

            function stoppeAnimation() {{

                animationLaeuft = false;
                playButton.textContent = "▶";
                playButton.title = "Animation starten";

                if (
                    animationTimer !== null
                ) {{

                    clearInterval(
                        animationTimer
                    );

                    animationTimer = null;

                }}

            }}


            leitungsfarbe.addEventListener(
                "change",
                function () {{
                    farbmodus = this.value;

                    if (farbmodus === "auslastung") {{
                        setzeZeitsteuerungAktiv(true);
                        aktualisiereLeitungsfarben(aktuellerZeitpunkt);
                    }} else {{
                        stoppeAnimation();
                        setzeZeitsteuerungAktiv(false);
                        aktualisiereLeitungsfarben(aktuellerZeitpunkt);
                    }}

                    aktualisiereLegende();
                }}
            );

            // -------------------------------------------------
            // Desktop / Handy umschalten
            // -------------------------------------------------

            function setzeAnsicht(mobile) {{

                mobileAnsicht = mobile;

                if (mobileAnsicht) {{
                    document.body.classList.add("mobile-view");
                    ansichtsToggle.textContent = "Desktop-Ansicht";
                    ansichtsToggle.title = "Zur Desktop-Ansicht wechseln";

                    Plotly.relayout(graph, {{
                        "scene.domain.x": [0, 1],
                        "xaxis.domain": [0, 0],
                        "margin.l": 0,
                        "margin.r": 0
                    }});

                }} else {{
                    document.body.classList.remove("mobile-view");
                    ansichtsToggle.textContent = "Handy-Ansicht";
                    ansichtsToggle.title = "Zur Handy-Ansicht wechseln";

                    const splitterPos =
                        parseFloat(splitter.style.left || "70%");
                    const pos = splitterPos / 100;
                    const gap = 0.012;

                    Plotly.relayout(graph, {{
                        "scene.domain.x": [0, Math.max(0.05, pos - gap)],
                        "xaxis.domain": [Math.min(0.95, pos + gap), 1],
                        "margin.l": 0,
                        "margin.r": 0
                    }});
                }}
            }}

            ansichtsToggle.addEventListener("click", function () {{
                setzeAnsicht(!mobileAnsicht);
            }});

            // -------------------------------------------------
            // Verschiebbarer Trenner zwischen 3D-Karte und Diagramm
            // -------------------------------------------------

            const splitter = document.getElementById("splitter");
            let splitterDragging = false;

            splitter.addEventListener("mousedown", function (event) {{
                splitterDragging = true;
                splitter.classList.add("dragging");
                document.body.style.cursor = "col-resize";
                event.preventDefault();
            }});

            document.addEventListener("mousemove", function (event) {{
                if (!splitterDragging) return;

                const minLeft = 0.45;
                const maxLeft = 0.88;
                let pos = event.clientX / window.innerWidth;
                pos = Math.max(minLeft, Math.min(maxLeft, pos));

                splitter.style.left = (pos * 100) + "%";

                const gap = 0.012;
                const leftEnd = Math.max(0.05, pos - gap);
                const rightStart = Math.min(0.95, pos + gap);

                Plotly.relayout(graph, {{
                    "scene.domain.x": [0, leftEnd],
                    "xaxis.domain": [rightStart, 1]
                }});
            }});

            document.addEventListener("mouseup", function () {{
                if (!splitterDragging) return;
                splitterDragging = false;
                splitter.classList.remove("dragging");
                document.body.style.cursor = "";
            }});

            playButton.addEventListener(
                "click",
                function () {{
                    if (animationLaeuft) {{
                        stoppeAnimation();
                    }} else {{
                        starteAnimation();
                    }}
                }}
            );

            geschwindigkeit.addEventListener(
                "change",
                function () {{
                    if (animationLaeuft) starteTimer();
                }}
            );

            knotenanzeige.addEventListener("change", function () {{
                setzeKnotenanzeige(this.value);
            }});

            setzeKnotenanzeige("beides");
            setzeZeitsteuerungAktiv(true);
            aktualisiereLegende();
            setzeAnsicht(false);

            ladeAnimationsdaten();


        }})();

        </script>

        </body>
        """,
        1
    )

    with open(html_datei, "w", encoding="utf-8") as f:
        f.write(html)
    
    import webbrowser

    webbrowser.open(
        os.path.abspath(html_datei)
    )

    print(f"HTML gespeichert: {html_datei}")

   