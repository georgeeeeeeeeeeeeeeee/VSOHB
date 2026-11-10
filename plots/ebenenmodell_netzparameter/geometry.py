import pandas as pd
import numpy as np

def prepare_geometry(
    df_knoten,
    df_verbindungen,
    df_knoten380,
    df_verbindungen380,
    df_leitungen_pronet,
    parameter,
):
    """
    Bereitet sämtliche Geometriedaten für das Ebenenmodell vor.
    """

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
    # Parameter vorbereiten
    # ---------------------------------------------------------

    if parameter not in df_leitungen_pronet.columns:
        raise ValueError(
            f"Parameter '{parameter}' nicht vorhanden."
        )

    df_leitungen_pronet[parameter] = pd.to_numeric(
        df_leitungen_pronet[parameter]
        .astype(str)
        .str.replace(",", "."),
        errors="coerce"
    )

    # ---------------------------------------------------------
    # ProNet
    # ---------------------------------------------------------

    pronet = (
        df_leitungen_pronet
        .drop_duplicates(subset="LTH_TID")
        .set_index("LTH_TID")
    )

    return (
        knoten110,
        knoten380,
        pronet,
        df_verbindungen,
        df_verbindungen380,
    )

def create_leitungen110(df_verbindungen, knoten110):
    """
    Erzeugt die komplette Leitungsgeometrie
    für das 110-kV-Netz.
    """

    fehlende = set()

    leitungen110 = []

    for _, row in df_verbindungen.iterrows():

        start = str(row["Start"]).strip()
        ziel = str(row["Ziel"]).strip()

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

            "dx": dx,
            "dy": dy,

            "laenge": laenge,

            "nx": nx,
            "ny": ny,

            "offset": offset,

            "tid": tid

        })

    if fehlende:

        print(
            f"{len(fehlende)} fehlende Knoten:"
        )

        for k in sorted(fehlende):
            print("   ", k)

    return leitungen110