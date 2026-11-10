import math
from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt

# ============================================================
# M19 – 2D-Abspannplan nach der vorgegebenen Vorlage
#
# Koordinatensystem:
#   Ursprung  = Mittelpunkt M19
#   Y-Achse   = M19-Traverse
#   X-Achse   = Winkelhalbierende / senkrecht zur Traverse
#
# WICHTIG:
# Die Abspannseile laufen NICHT parallel zur X-Achse.
# Sie behalten ihre reale Richtung M19 -> M20.
# Dadurch entstehen die schrägen Seile wie in der Vorlage.
# ============================================================

MAST = np.array([
    [443763.907, 5701556.500],  # M17
    [444138.855, 5701582.096],  # M18
    [444506.813, 5701607.180],  # M19
    [444802.497, 5701435.203],  # M20
    [445174.192, 5701291.311],  # M21
    [445546.901, 5701147.026],  # M22
], dtype=float)

M19 = MAST[2]
M19_GROUND_Z = 112.92201232910156
M19_HEIGHT = 26.0

# Untere Traverse
LOWER_TRAVERSE_Z = 21.50
TRAVERSE_DISTANCE = 2.74
UPPER_TRAVERSE_Z = LOWER_TRAVERSE_Z + TRAVERSE_DISTANCE

# Aufhängepunkte:
# 4.8 / 7.8 / 4.8 / 7.8 / 4.8 m
GAPS = np.array([4.8, 7.8, 4.8, 7.8, 4.8])
OFFSETS = np.r_[0.0, np.cumsum(GAPS)]
OFFSETS -= OFFSETS.mean()

# M20: andere Abstände der Seilaufnahmen:
# 4.55 / 4.45 / 8.10 / 4.45 / 4.55 m
M20_GAPS = np.array([4.55, 4.45, 8.10, 4.45, 4.55])
M20_OFFSETS = np.r_[0.0, np.cumsum(M20_GAPS)]
M20_OFFSETS -= M20_OFFSETS.mean()

# Vorgegebene Bodenlinie aus deiner Zeichnung
GROUND_P1 = np.array([444441.900, 5701661.852])
GROUND_P2 = np.array([444443.141, 5701625.238])

LABELS = ["a", "b", "c", "d", "e", "f"]
ANGLE_LABELS = ["α", "β", "γ", "δ", "ε", "ζ"]


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def geometry():
    # Ankommende und abgehende Leitungsrichtungen
    incoming = unit(M19 - MAST[1])
    outgoing = unit(MAST[3] - M19)

    # Winkelhalbierende = X-Achse des 2D-Plans
    x_axis = unit(incoming + outgoing)

    # Traverse = Y-Achse
    y_axis = np.array([-x_axis[1], x_axis[0]])

    if y_axis[1] < 0:
        y_axis = -y_axis

    # --------------------------------------------------------
    # M19-Aufhängepunkte
    # --------------------------------------------------------
    attachments = []

    for offset in OFFSETS:
        attachments.append(M19 + offset * y_axis)

    attachments = np.array(attachments)

    # --------------------------------------------------------
    # Abspannrichtungen exakt wie im funktionierenden 3D-Viewer
    # --------------------------------------------------------
    # Im 3D-Modell verlaufen alle sechs Abspannseile parallel
    # zur M19-M20-Richtung. Die Bodenpunkte werden durch
    # Schnitt dieser Seilrichtung mit der vorgegebenen
    # Boden-Referenzlinie bestimmt.
    route_abs = unit(M19 - MAST[3])

    # --------------------------------------------------------
    # Bodenlinie
    # --------------------------------------------------------
    ground_dir = unit(GROUND_P2 - GROUND_P1)

    anchors = []
    cable_dirs = []

    for i in range(6):
        attach = attachments[i]
        cable_dir = route_abs.copy()
        cable_dirs.append(cable_dir)

        # Exakt dieselbe Geradenschnittberechnung wie im 3D-Viewer.
        # attach + s*cable_dir = GROUND_P1 + t*ground_dir
        A = np.column_stack((cable_dir, -ground_dir))

        if abs(np.linalg.det(A)) < 1e-10:
            raise RuntimeError(
                f"Seil {LABELS[i]} und Bodenlinie sind parallel."
            )

        s, _ = np.linalg.solve(
            A,
            GROUND_P1 - attach
        )

        anchors.append(attach + s * cable_dir)

    anchors = np.array(anchors)
    cable_dirs = np.array(cable_dirs)

    # Für die Tabellen-/Prüfausgabe wird keine M20-Geometrie
    # mehr separat berechnet. Damit sind 2D und 3D identisch.
    m20_attachments = np.empty((0, 2))

    return (
        np.array(attachments),
        np.array(anchors),
        x_axis,
        y_axis,
        np.array(cable_dirs),
        np.array(m20_attachments),
    )


def to_local(points, x_axis, y_axis):
    d = np.asarray(points) - M19
    return np.column_stack([
        d @ x_axis,
        d @ y_axis,
    ])


def read_dgm1(points):
    try:
        import rasterio
    except Exception:
        return np.full(len(points), np.nan)

    roots = [
        Path(r"C:/Users/H109236/Downloads/DGM1_TIFF_2km"),
        Path.home() / "Downloads" / "DGM1_TIFF_2km",
    ]

    files = []
    for root in roots:
        if root.exists():
            files += list(root.rglob("*.tif"))
            files += list(root.rglob("*.tiff"))

    result = np.full(len(points), np.nan)

    for fn in files:
        try:
            with rasterio.open(fn) as ds:
                if ds.crs and ds.crs.to_epsg() != 25833:
                    continue

                inside = (
                    (points[:, 0] >= ds.bounds.left) &
                    (points[:, 0] <= ds.bounds.right) &
                    (points[:, 1] >= ds.bounds.bottom) &
                    (points[:, 1] <= ds.bounds.top)
                )

                ids = np.where(inside & np.isnan(result))[0]

                if len(ids) == 0:
                    continue

                vals = ds.sample([
                    (float(points[i, 0]), float(points[i, 1]))
                    for i in ids
                ])

                for i, val in zip(ids, vals):
                    z = float(val[0])
                    if np.isfinite(z):
                        result[i] = z
        except Exception:
            continue

    return result


def main():
    attachments, anchors, x_axis, y_axis, cable_dirs, m20_attachments = geometry()

    attach_local = to_local(attachments, x_axis, y_axis)
    anchor_local = to_local(anchors, x_axis, y_axis)

    # DGM-Höhen der Bodenpunkte
    ground_z = read_dgm1(anchors)
    ground_z[~np.isfinite(ground_z)] = M19_GROUND_Z

    attach_z = M19_GROUND_Z + LOWER_TRAVERSE_Z

    # Echte 3D-Seillängen
    dx = attachments[:, 0] - anchors[:, 0]
    dy = attachments[:, 1] - anchors[:, 1]
    dz = attach_z - ground_z

    length_3d = np.sqrt(dx**2 + dy**2 + dz**2)

    # Winkel jedes einzelnen Seils im dargestellten
    # Koordinatensystem. 0° = +X, 90° = +Y.
    cable_angles = []

    for d in cable_dirs:
        dx_local = float(np.dot(d, x_axis))
        dy_local = float(np.dot(d, y_axis))

        cable_angles.append(
            math.degrees(math.atan2(dy_local, dx_local)) % 360.0
        )

    # Bodenlinie in lokales System
    ground_local = to_local(
        np.array([GROUND_P1, GROUND_P2]),
        x_axis,
        y_axis
    )

    # --------------------------------------------------------
    # FIGURE
    # --------------------------------------------------------
    fig = plt.figure(figsize=(16, 9), facecolor="white")

    ax = fig.add_axes([0.055, 0.10, 0.58, 0.81])

    # --------------------------------------------------------
    # 6 Abspannseile – vollständig ANKER -> TRAVERSE
    # --------------------------------------------------------
    for i in range(6):
        ax.plot(
            [anchor_local[i, 0], attach_local[i, 0]],
            [anchor_local[i, 1], attach_local[i, 1]],
            linewidth=1.6,
            color="black",
            solid_capstyle="round",
        )

        # Winkelbeschriftung
        t = 0.50
        px = anchor_local[i, 0] * (1-t) + attach_local[i, 0] * t
        py = anchor_local[i, 1] * (1-t) + attach_local[i, 1] * t

        ax.text(
            px,
            py,
            f"{ANGLE_LABELS[i]} = {cable_angles[i]:.2f}°",
            fontsize=8.2,
            ha="center",
            va="center",
            bbox=dict(
                boxstyle="round,pad=0.16",
                facecolor="white",
                edgecolor="black",
                linewidth=0.6,
                alpha=0.9,
            ),
        )

    # Bodenlinie
    ax.plot(
        ground_local[:, 0],
        ground_local[:, 1],
        linestyle="--",
        linewidth=1.3,
        color="magenta",
    )

    # --------------------------------------------------------
    # Bodenpunkte a-f
    # --------------------------------------------------------
    for i, p in enumerate(anchor_local):
        ax.plot(
            p[0],
            p[1],
            marker="o",
            markersize=6,
            color="black",
        )

        ax.text(
            p[0] - 2.2,
            p[1],
            LABELS[i],
            fontsize=11,
            fontweight="bold",
            ha="right",
            va="center",
        )

    # --------------------------------------------------------
    # M19-Traverse
    #
    # Die Traverse liegt exakt auf der Y-Achse.
    # Die beiden seitlichen schwarzen Mastlinien werden
    # im technischen Abspannplan bewusst nicht dargestellt.
    # --------------------------------------------------------
    ax.plot(
        [0, 0],
        [-20, 20],
        linewidth=3.0,
        color="black",
    )

    # Seilaufhängepunkte an der Traverse
    for p in attach_local:
        ax.plot(
            p[0],
            p[1],
            marker="o",
            markersize=4,
            color="black",
        )

    # Mastmittelpunkt
    ax.plot(
        0,
        0,
        marker="x",
        markersize=11,
        markeredgewidth=2.0,
        color="red",
    )

    # --------------------------------------------------------
    # Achsen
    # --------------------------------------------------------
    xmin = min(anchor_local[:,0].min(), ground_local[:,0].min()) - 12
    xmax = 15
    ymin = min(anchor_local[:,1].min(), ground_local[:,1].min(), -22) - 3
    ymax = max(anchor_local[:,1].max(), ground_local[:,1].max(), 22) + 3

    ax.axhline(0, linewidth=1.0, color="black")
    ax.axvline(0, linewidth=1.0, color="black")

    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)

    # GEOMETRISCHES 1:1-Verhältnis:
    # 1 m in X = 1 m in Y auf dem Bildschirm.
    # Keine Streckung oder Stauchung der Abspannseile.
    ax.set_aspect(1.0, adjustable="box")

    ax.grid(
        True,
        linestyle="--",
        linewidth=0.6,
        alpha=0.5,
    )

    ax.set_xlabel(
        "X = Winkelhalbierende M19 [m]"
    )
    ax.set_ylabel(
        "Y = Traverse [m]"
    )

    ax.set_title(
        "M19 - Abspannplan",
        fontsize=14,
        fontweight="bold",
    )

    # --------------------------------------------------------
    # Tabelle 1
    # --------------------------------------------------------
    tab1 = fig.add_axes([0.675, 0.53, 0.305, 0.34])
    tab1.axis("off")

    rows1 = []

    for i in range(6):
        rows1.append([
            LABELS[i],
            f"{anchor_local[i,0]:.3f}",
            f"{anchor_local[i,1]:.3f}",
            f"{ground_z[i]:.3f}",
            f"{cable_angles[i]:.2f}°",
            f"{length_3d[i]:.2f}",
        ])

    table1 = tab1.table(
        cellText=rows1,
        colLabels=[
            "Anker",
            "X [m]",
            "Y [m]",
            "Gelände Z [m]",
            "Winkel",
            "Seil L3D [m]",
        ],
        cellLoc="center",
        colLoc="center",
        bbox=[0, 0, 1, 0.86],
    )
    table1.auto_set_font_size(False)
    table1.set_fontsize(8.0)

    fig.text(
        0.675,
        0.895,
        "Tab. 1: Abspannpunkte / 3D-Seillängen",
        fontsize=11.5,
        fontweight="bold",
    )

    # --------------------------------------------------------
    # Tabelle 2 – echte EPSG-Koordinaten
    # --------------------------------------------------------
    tab2 = fig.add_axes([0.675, 0.20, 0.305, 0.25])
    tab2.axis("off")

    rows2 = []

    for i in range(6):
        rows2.append([
            LABELS[i],
            f"{OFFSETS[i]:+.2f}",
            f"{attach_z:.3f}",
            f"{anchors[i,0]:.3f}",
            f"{anchors[i,1]:.3f}",
        ])

    table2 = tab2.table(
        cellText=rows2,
        colLabels=[
            "Seil",
            "Traverse Y [m]",
            "Aufhängehöhe [m]",
            "E [m]",
            "N [m]",
        ],
        cellLoc="center",
        colLoc="center",
        bbox=[0, 0, 1, 0.86],
    )
    table2.auto_set_font_size(False)
    table2.set_fontsize(8.0)

    fig.text(
        0.675,
        0.465,
        "Tab. 2: Traverse / EPSG:25833",
        fontsize=11.5,
        fontweight="bold",
    )

    fig.text(
        0.675,
        0.105,
        "M19-Mittelpunkt = (0 / 0).\n"
        "Y-Achse = Mast-Traverse.\n"
        "X-Achse = Winkelhalbierende des Mastes.\n"
        "Jedes Seil folgt der zugehörigen Aufnahme M19 → M20.\n"
        "L3D = √(ΔE² + ΔN² + ΔZ²).",
        fontsize=8.7,
        va="top",
    )

    fig.savefig(
        Path(__file__).resolve().parent / "output" / "Abspannung_Plan_M19_EPSG25833.png",
        dpi=180,
        bbox_inches="tight",
    )

    # ========================================================
    # ========================================================
    # FIGURE 2 – X-Z-SEITENANSICHT
    #
    # Blickrichtung entlang der Y-Achse.
    # Damit wird exakt die X-Z-Ebene des Lageplans betrachtet.
    # X = Winkelhalbierende / Abspannrichtung in der Draufsicht
    # Z = Höhe
    #
    # Der Ablaufwinkel wird ausschließlich aus der Projektion
    # des Seils auf die X-Z-Ebene bestimmt.
    # ========================================================
    x_attach = attach_local[:, 0]
    x_anchor = anchor_local[:, 0]

    dz_xz = attach_z - ground_z
    dx_xz = x_attach - x_anchor
    horizontal_xz = np.abs(dx_xz)

    xz_angles = np.degrees(
        np.arctan2(dz_xz, horizontal_xz)
    )

    fig2 = plt.figure(figsize=(14, 8), facecolor="white")
    ax2 = fig2.add_axes([0.075, 0.13, 0.69, 0.76])

    from matplotlib.patches import Arc

    for i in range(6):
        # Seil in der X-Z-Ebene
        ax2.plot(
            [x_anchor[i], x_attach[i]],
            [ground_z[i], attach_z],
            linewidth=2.0,
            color="black",
            solid_capstyle="round",
        )

        ax2.plot(x_anchor[i], ground_z[i], marker="o", markersize=5, color="black")
        ax2.plot(x_attach[i], attach_z, marker="o", markersize=4, color="black")

        # Horizontale Referenz und Winkelbogen am Bodenpunkt
        arc_r = 5.0
        ax2.plot(
            [x_anchor[i], x_anchor[i] + arc_r],
            [ground_z[i], ground_z[i]],
            color="gray",
            linewidth=0.8,
        )

        theta = float(xz_angles[i])
        ax2.add_patch(Arc(
            (x_anchor[i], ground_z[i]),
            2 * arc_r,
            2 * arc_r,
            angle=0,
            theta1=0,
            theta2=theta,
            linewidth=1.0,
            color="black",
        ))

        label_r = arc_r * 1.18
        label_angle = math.radians(theta * 0.55)
        lx = x_anchor[i] + label_r * math.cos(label_angle)
        lz = ground_z[i] + label_r * math.sin(label_angle)

        ax2.text(
            lx, lz,
            f"{ANGLE_LABELS[i]} = {xz_angles[i]:.2f}°",
            fontsize=9.0,
            ha="center",
            va="center",
            bbox=dict(
                boxstyle="round,pad=0.16",
                facecolor="white",
                edgecolor="black",
                linewidth=0.6,
                alpha=0.92,
            ),
        )

    # M19-Aufhängehöhe als Bezugslinie
    ax2.axhline(attach_z, linestyle="--", linewidth=0.9, color="gray")

    ax2.text(
        0.0, attach_z + 0.8,
        f"M19 Aufhängehöhe = {attach_z:.3f} m",
        fontsize=10,
        ha="center",
        va="bottom",
        fontweight="bold",
    )

    # Geometrisch 1:1: 1 m X = 1 m Z
    ax2.set_aspect(1.0, adjustable="box")

    x_all = np.r_[x_anchor, x_attach]
    z_all = np.r_[ground_z, attach_z]
    x_margin = 12.0
    z_margin = max(3.0, (z_all.max() - z_all.min()) * 0.12)

    ax2.set_xlim(x_all.min() - x_margin, x_all.max() + x_margin)
    ax2.set_ylim(z_all.min() - z_margin, z_all.max() + z_margin)
    ax2.grid(True, linestyle="--", linewidth=0.6, alpha=0.5)

    ax2.set_xlabel("X = Winkelhalbierende M19 [m]")
    ax2.set_ylabel("Höhe Z [m]")
    ax2.set_title(
        "M19 - Abspannseile X-Z-Seitenansicht / Ablaufwinkel",
        fontsize=14,
        fontweight="bold",
    )

    # Tabelle ausschließlich mit den gesuchten Ablaufwinkeln
    tab3 = fig2.add_axes([0.795, 0.25, 0.17, 0.50])
    tab3.axis("off")

    rows3 = [[ANGLE_LABELS[i], f"{xz_angles[i]:.2f}°"] for i in range(6)]

    table3 = tab3.table(
        cellText=rows3,
        colLabels=["Seil", "Winkel zur\nHorizontalen"],
        cellLoc="center",
        colLoc="center",
        bbox=[0, 0, 1, 1],
    )
    table3.auto_set_font_size(False)
    table3.set_fontsize(9.0)

    fig2.text(
        0.795, 0.79,
        "Ablaufwinkel X-Z",
        fontsize=11.5,
        fontweight="bold",
    )

    fig2.text(
        0.795, 0.16,
        "Blickrichtung: entlang Y\n"
        "Ebene: X-Z\n"
        "Winkel = arctan(ΔZ / |ΔX|)\n"
        "1 m X = 1 m Z",
        fontsize=8.7,
        va="top",
    )

    fig2.savefig(
        Path(__file__).resolve().parent / "output" / "Abspannung_M19_XZ_Seitenansicht.png",
        dpi=180,
        bbox_inches="tight",
    )

    # Beide Fenster erzeugen, bevor der Event-Loop blockiert.
    plt.show(block=False)
    plt.figure(fig2.number)
    plt.show(block=False)
    plt.pause(0.2)
    plt.show()


if __name__ == "__main__":
    main()
