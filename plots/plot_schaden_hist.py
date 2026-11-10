# plots/plot_alter_hist.py

import matplotlib.pyplot as plt
import pandas as pd
import numpy as np

def plot_schaden_hist(df_schaden):
    """
    Histogramm der Altersverteilung
    """

    if df_schaden is None:
        raise ValueError("Keine Daten geladen")

    # -------------------------
    # Spalte finden (robust)
    # -------------------------
    col_schaden = None
    for col in df_schaden.columns:
        if "schaden" in col.lower():
            col_schaden = col
            break

    if col_schaden is None:
        raise ValueError("Kein Schadensfaktor gefunden")

    # -------------------------
    # Daten vorbereiten
    # -------------------------
    schaden = pd.to_numeric(df_schaden[col_schaden], errors="coerce")
    schaden = schaden.dropna()

    if len(schaden) == 0:
        raise ValueError("Keine gültigen Schaden-Werte")

    # -------------------------
    # Histogramm
    # -------------------------
    plt.figure(figsize=(9, 6))

    bins = np.arange(0, int(schaden.max()) + 1, 1)

    plt.hist(schaden, bins=bins)

    plt.xlabel("Schadensfaktor (Summe aller Schadensklassen)")
    plt.ylabel("Anzahl Masten")
    plt.title("Verteilung Schadensfaktor")

    plt.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.show()
