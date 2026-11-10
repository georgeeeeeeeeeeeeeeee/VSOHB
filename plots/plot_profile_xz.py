# plots/plot_profile_xz.py

import matplotlib.pyplot as plt
import numpy as np
from config import *
from geometry.catenary import catenary_xz

def plot_profile_xz(df, sections, section_index):
    """
    2D-Profil X–Z eines ausgewählten Spannfeldes.
    Zeigt Gelände, Masten und eine repräsentative Seilkurve.
    """

    if section_index < 0 or section_index >= len(sections):
        raise ValueError("Ungültiger Spannfeldindex")

    s, e = sections[section_index]

    x_acc = 0.0
    xs_all, zs_all = [], []
    x_gok, z_gok = [], []

    for i in range(s, e):
        # Gelände
        p1 = df.loc[i, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()
        p2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate", "GOK"]].values.copy()

        dx = np.linalg.norm(p2[:2] - p1[:2])

        x_gok.extend([x_acc, x_acc + dx])
        z_gok.extend([p1[2], p2[2]])

        # Seilanschlusspunkte (Traverse)
        p1[2] += df.loc[i, "gemessene Höhe [m]"] - TRAVERSE_OFFSET
        p2[2] += df.loc[i + 1, "gemessene Höhe [m]"] - TRAVERSE_OFFSET

        xs, zs = catenary_xz(p1, p2, a=None) if False else (None, None)

        xs, zs = catenary_xz(p1, p2, a=800.0)

        xs_all.extend(xs + x_acc)
        zs_all.extend(zs)

        x_acc += dx

    plt.figure(figsize=(11, 5))
    plt.plot(xs_all, zs_all, color="yellow", label="Seil")
    plt.plot(x_gok, z_gok, color="white", label="Gelände")
    plt.scatter(x_gok[::2], z_gok[::2], color="cyan", label="Masten")

    plt.xlabel("Spannfeldlänge [m]")
    plt.ylabel("Höhe [m]")
    plt.title(f"Profil X–Z – Spannfeld {section_index + 1}")
    plt.legend()
    plt.tight_layout()
    plt.show()
