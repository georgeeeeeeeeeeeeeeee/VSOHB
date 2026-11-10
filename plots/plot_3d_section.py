# plots/plot_3d_section.py

import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d import Axes3D  # noqa

from config import *
from geometry.directions import traverse_direction
from geometry.catenary import catenary_xz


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


def plot_3d_section(df, sections, section_index, a):
    """
    3D-Plot eines ausgewählten Spannfeldes:
    Gelände, Masten, Traversen und Seile
    """

    if section_index < 0 or section_index >= len(sections):
        raise ValueError("Ungültiger Spannfeldindex")

    s, e = sections[section_index]

    fig = plt.figure(figsize=(11, 8))
    ax = fig.add_subplot(111, projection="3d")

    # -------------------------
    # Gelände
    # -------------------------
    ax.plot(
        df.loc[s:e, "X-Koordinate"],
        df.loc[s:e, "Y-Koordinate"],
        df.loc[s:e, "GOK"],
        color="white",
        label="Gelände"
    )

    # -------------------------
    # Masten, Traversen, Seile
    # -------------------------
    for i in range(s, e):
        t1 = traverse_direction(df, i)
        t2 = traverse_direction(df, i + 1)

        # Masten & Traversen
        for j in [i, i + 1]:
            x, y = df.loc[j, ["X-Koordinate", "Y-Koordinate"]]
            z0 = df.loc[j, "GOK"]
            zt = z0 + df.loc[j, "gemessene Höhe [m]"]
            ztr = zt - TRAVERSE_OFFSET

            # Mast
            ax.plot([x, x], [y, y], [z0, zt],
                    color="cyan", linewidth=2)

            # Traverse
            t = traverse_direction(df, j)
            for sys in SYSTEM_OFFSETS:
                ax.plot(
                    [x + sys * t[0], x - sys * t[0]],
                    [y + sys * t[1], y - sys * t[1]],
                    [ztr, ztr],
                    color="orange",
                    linewidth=2
                )

        # Seile
        for sys in SYSTEM_OFFSETS:
            for d in SEIL_ABSTAENDE:
                p1 = df.loc[i, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()
                p2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()

                p1[2] += df.loc[i, "gemessene Höhe [m]"] - TRAVERSE_OFFSET
                p2[2] += df.loc[i + 1, "gemessene Höhe [m]"] - TRAVERSE_OFFSET

                p1 += (sys + d) * t1
                p2 += (sys + d) * t2

                xs, zs = catenary_xz(p1, p2, a)

                ax.plot(
                    p1[0] + xs * (p2[0] - p1[0]) / xs[-1],
                    p1[1] + xs * (p2[1] - p1[1]) / xs[-1],
                    zs,
                    color="yellow"
                )

    set_axes_equal_3d(ax)
    ax.view_init(20, 45)
    ax.set_title(f"3D-Abschnitt – Spannfeld {section_index + 1}")
    ax.legend()
    plt.tight_layout()
    plt.show()
