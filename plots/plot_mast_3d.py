# plots/plot_mast_3d.py

import numpy as np
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D  # noqa

from config import *
from geometry.directions import traverse_direction


def set_axes_equal_3d(ax):
    limits = np.array([
        ax.get_xlim3d(),
        ax.get_ylim3d(),
        ax.get_zlim3d()
    ])
    spans = limits[:, 1] - limits[:, 0]
    centers = limits.mean(axis=1)
    r = max(spans) / 2
    ax.set_xlim(centers[0] - r, centers[0] + r)
    ax.set_ylim(centers[1] - r, centers[1] + r)
    ax.set_zlim(centers[2] - r, centers[2] + r)


def plot_mast_3d(df, mast_index, a, mu):
    """
    3D-Darstellung eines einzelnen Mastes mit:
    - Gelände
    - Mast
    - Traverse
    - 12 Seilkräften als Vektoren
    """

    if mast_index < 0 or mast_index >= len(df):
        raise ValueError("Ungültiger Mastindex")

    # -------------------------
    # Grunddaten
    # -------------------------
    H = a * mu * G_CONST  # horizontale Seilkraft

    x, y = df.loc[mast_index, ["X-Koordinate", "Y-Koordinate"]]
    z0 = df.loc[mast_index, "GOK"]
    zt = z0 + df.loc[mast_index, "gemessene Höhe [m]"]
    ztr = zt - TRAVERSE_OFFSET

    t = traverse_direction(df, mast_index)

    # -------------------------
    # Plot Setup
    # -------------------------
    fig = plt.figure(figsize=(7, 8))
    ax = fig.add_subplot(111, projection="3d")

    # -------------------------
    # Gelände (lokal)
    # -------------------------
    r = 15.0
    ax.plot(
        [x - r, x + r],
        [y, y],
        [z0, z0],
        color="saddlebrown",
        linewidth=3,
        label="Gelände"
    )

    # -------------------------
    # Mast
    # -------------------------
    ax.plot(
        [x, x], [y, y], [z0, zt],
        color="cyan",
        linewidth=4,
        label="Mast"
    )

    # -------------------------
    # Traverse
    # -------------------------
    for sys in SYSTEM_OFFSETS:
        ax.plot(
            [x + sys * t[0], x - sys * t[0]],
            [y + sys * t[1], y - sys * t[1]],
            [ztr, ztr],
            color="orange",
            linewidth=4,
            label="Traverse" if sys == SYSTEM_OFFSETS[0] else ""
        )

    # -------------------------
    # Kräfte (skaliert)
    # -------------------------
    F_ref = 10000.0  # N
    L_ref = 5.0      # m

    for sys in SYSTEM_OFFSETS:
        for d in SEIL_ABSTAENDE:
            for side in [-1, 1]:
                Fx = side * H * t[0]
                Fy = side * H * t[1]
                Fz = -mu * G_CONST * 10.0

                F_plot = np.array([Fx, Fy, Fz]) / F_ref * L_ref

                ax.quiver(
                    x + (sys + d) * t[0],
                    y + (sys + d) * t[1],
                    ztr,
                    F_plot[0],
                    F_plot[1],
                    F_plot[2],
                    color="red",
                    linewidth=2,
                    arrow_length_ratio=0.25
                )

    # -------------------------
    # Darstellung
    # -------------------------
    ax.set_title(f"Mast {mast_index + 1} – Seilkräfte")
    ax.set_xlabel("X [m]")
    ax.set_ylabel("Y [m]")
    ax.set_zlabel("Z [m]")

    set_axes_equal_3d(ax)
    ax.view_init(elev=20, azim=45)
    ax.legend()
    plt.tight_layout()
    plt.show()
