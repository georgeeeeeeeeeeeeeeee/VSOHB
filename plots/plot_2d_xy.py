# plots/plot_2d_xy.py

import matplotlib.pyplot as plt
from config import *

def plot_2d_xy(df, sections, get_mastfunktion):
    """
    2D-Plot der Trasse in der X–Y-Ebene.
    Zeigt Spannfelder, Abspann- und Endmasten mit Nummern.
    """
    plt.figure(figsize=(9, 6))

    for i, (s, e) in enumerate(sections):
        plt.plot(
            df.loc[s:e, "X-Koordinate"],
            df.loc[s:e, "Y-Koordinate"],
            "-o",
            label=f"Spannfeld {i+1}"
        )

    for i in range(len(df)):
        if get_mastfunktion(i) in ["Abspannmast", "Endmast"]:
            plt.text(
                df.loc[i, "X-Koordinate"],
                df.loc[i, "Y-Koordinate"],
                str(i + 1),
                color="cyan",
                fontsize=9,
                ha="center",
                va="bottom"
            )

    plt.axis("equal")
    plt.xlabel("X [m]")
    plt.ylabel("Y [m]")
    plt.title("Trasse X–Y")
    plt.legend()
    plt.tight_layout()
    plt.show()
