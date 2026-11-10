# plots/plot_alter_hist.py

import matplotlib.pyplot as plt
import pandas as pd
import numpy as np

def plot_alter_hist(df_schaden):
    """
    Histogramm der Altersverteilung
    """

    if df_schaden is None:
        raise ValueError("Keine Daten geladen")

    # -------------------------
    # Spalte finden (robust)
    # -------------------------
    col_alter = None
    for col in df_schaden.columns:
        if "alter" in col.lower():
            col_alter = col
            break

    if col_alter is None:
        raise ValueError("Keine Alter-Spalte gefunden")

    # -------------------------
    # Daten vorbereiten
    # -------------------------
    alter = pd.to_numeric(df_schaden[col_alter], errors="coerce")
    alter = alter.dropna()

    if len(alter) == 0:
        raise ValueError("Keine gültigen Alterswerte")

    # -------------------------
    # Histogramm
    # -------------------------
    plt.figure(figsize=(9, 6))

    bins = np.arange(0, int(alter.max()) + 5, 5)

    plt.hist(alter, bins=bins)

    plt.xlabel("Alter [Jahre]")
    plt.ylabel("Anzahl Masten")
    plt.title("Altersverteilung")

    plt.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.show()
