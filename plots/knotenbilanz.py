import os
import pandas as pd
import numpy as np


def berechne_knotenlasten(
        df_verbindungen,
        df_lastgaenge,
        ausgabeordner):

    """
    Erzeugt

    Knoten_Vorzeichenmatrix.csv
    Knoten_Lastgaenge.csv
    Knoten_Statistik.csv
    """
def zeige_knotenbilanz(
        knotenname,
        zeitindex,
        df_matrix,
        daten):

    """
    Zeigt alle Beiträge eines Knotens zu einem Zeitpunkt.
    """

    print()
    print("=" * 60)
    print(f"Knoten: {knotenname}")
    print(f"Zeit:   {daten.loc[zeitindex,'Datum']}")
    print("=" * 60)

    gesamt = 0.0

    matrix = df_matrix[
        df_matrix["Knoten"] == knotenname
    ]

    for _, row in matrix.iterrows():

        leitung = row["Leitung"]
        faktor  = row["Faktor"]

        if leitung not in daten.columns:
            continue

        wert = daten.loc[zeitindex, leitung]

        beitrag = faktor * wert

        gesamt += beitrag

        print(
            f"{leitung:20s}"
            f"{wert:10.2f}"
            f"{faktor:4d}"
            f"{beitrag:12.2f}"
        )

    print("-" * 60)
    print(f"Bilanz: {gesamt:10.2f} MW")
    print("=" * 60)


    # ---------------------------------------------------------
    # Lastgänge vorbereiten
    # ---------------------------------------------------------

    daten = df_lastgaenge.copy()

    neue_spalten = ["Datum"]

    for col in daten.columns[1:]:

        # zweite Ebene des MultiIndex enthält den Leitungsnamen
        neue_spalten.append(col[1])

    daten.columns = neue_spalten

    # doppelte Leitungsnamen entfernen
    daten = daten.loc[:, ~daten.columns.duplicated()]

    # erste Zeile entfernen (wie im Plot)
    daten = daten.iloc[1:].reset_index(drop=True)

    # Datum konvertieren
    daten["Datum"] = pd.to_datetime(
        daten["Datum"],
        dayfirst=True,
        errors="coerce"
    )

    # alle Lastgänge numerisch
    for col in daten.columns[1:]:

        daten[col] = pd.to_numeric(
            daten[col]
            .astype(str)
            .str.replace(",", "."),
            errors="coerce"
        )

    print(f"{len(daten)} Zeitschritte eingelesen.")
    print(f"{len(daten.columns)-1} Leitungen gefunden.")

    # ---------------------------------------------------------
    # Vorzeichenmatrix erzeugen
    # ---------------------------------------------------------

    matrix = []

    for _, row in df_verbindungen.iterrows():

        leitung = str(row["Leitung"]).strip()
        start = str(row["Start"]).strip()
        ziel  = str(row["Ziel"]).strip()

        # Startknoten
        matrix.append({
            "Leitung": leitung,
            "Knoten": start,
            "Faktor": -1
        })

        # Zielknoten
        matrix.append({
            "Leitung": leitung,
            "Knoten": ziel,
            "Faktor": +1
        })

    df_matrix = pd.DataFrame(matrix)

    print(f"{len(df_matrix)} Einträge in der Vorzeichenmatrix.")

    # ---------------------------------------------------------
    # Vorzeichenmatrix speichern
    # ---------------------------------------------------------

    datei = os.path.join(
        ausgabeordner,
        "Knoten_Vorzeichenmatrix.csv"
    )

    df_matrix.to_csv(
        datei,
        sep=";",
        decimal=",",
        index=False,
        encoding="utf-8-sig"
    )

    print("Vorzeichenmatrix gespeichert:")
    print(datei)

    import re

    # ---------------------------------------------------------
    # Hilfsknoten entfernen
    # ---------------------------------------------------------

    df_matrix = df_matrix[
        ~df_matrix["Knoten"].str.match(
            r"^K\d+(\.\d+)*$",
            na=False
        )
    ].reset_index(drop=True)

    print(
        f"{len(df_matrix)} Einträge nach Entfernen der Hilfsknoten."
    )

    # ---------------------------------------------------------
    # Prüfen, ob alle Leitungen vorhanden sind
    # ---------------------------------------------------------

    fehlende = sorted(
        set(df_matrix["Leitung"]) - set(daten.columns)
    )

    if fehlende:

        print("\nFolgende Leitungen fehlen im Lastgang:")

        for l in fehlende:
            print("   ", l)

    else:

        print("Alle Leitungen gefunden.")

    # ---------------------------------------------------------
    # Knotenlastgänge berechnen
    # ---------------------------------------------------------

    # Alle Knoten bestimmen
    knoten = sorted(df_matrix["Knoten"].unique())

    # Ergebnis-DataFrame
    df_knotenlast = pd.DataFrame()

    df_knotenlast["Datum"] = daten["Datum"]

    # Alle Knoten zunächst mit 0 initialisieren
    for k in knoten:
        df_knotenlast[k] = 0.0

    print(f"{len(knoten)} Knoten gefunden.")

    # ---------------------------------------------------------
    # Beiträge jeder Leitung aufaddieren
    # ---------------------------------------------------------

    for _, eintrag in df_matrix.iterrows():

        leitung = eintrag["Leitung"]
        knoten  = eintrag["Knoten"]
        faktor  = eintrag["Faktor"]

        # Leitung existiert nicht im Lastgang
        if leitung not in daten.columns:
            continue

        df_knotenlast[knoten] += faktor * daten[leitung].fillna(0)

    # ---------------------------------------------------------
    # Knotenlastgänge speichern
    # ---------------------------------------------------------

    datei = os.path.join(
        ausgabeordner,
        "Knoten_Lastgaenge.csv"
    )

    df_knotenlast.to_csv(
        datei,
        sep=";",
        decimal=",",
        index=False,
        encoding="utf-8-sig"
    )

    print("Knotenlastgänge gespeichert:")
    print(datei)

    # ---------------------------------------------------------
    # Statistik berechnen
    # ---------------------------------------------------------

    statistik = []

    for knoten in df_knotenlast.columns[1:]:

        serie = df_knotenlast[knoten].fillna(0)

        statistik.append({

            "Knoten": knoten,

            "Minimum [MW]": serie.min(),

            "Maximum [MW]": serie.max(),

            "Mittelwert [MW]": serie.mean(),

            "Median [MW]": serie.median(),

            "Standardabweichung [MW]": serie.std(),

            "RMS [MW]": np.sqrt(np.mean(serie**2)),

            "Summe positiv [MWh]":
                serie[serie > 0].sum() * 0.25,

            "Summe negativ [MWh]":
                -serie[serie < 0].sum() * 0.25,

            "Anzahl positiv":
                (serie > 0).sum(),

            "Anzahl negativ":
                (serie < 0).sum()

        })

    df_statistik = pd.DataFrame(statistik)

    # ---------------------------------------------------------
    # Statistik speichern
    # ---------------------------------------------------------

    datei = os.path.join(
        ausgabeordner,
        "Knoten_Statistik.csv"
    )

    df_statistik.to_csv(
        datei,
        sep=";",
        decimal=",",
        index=False,
        encoding="utf-8-sig"
    )

    print("Statistik gespeichert:")
    print(datei)