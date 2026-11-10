# ============================================================
# Kabelthermik.py
# Stationaere und zeitabhaengige thermische Kabelberechnung
# Entwicklungsstand: universelle Materialeingaben und lokale FEM-Detailansicht
#
# Wichtige Solverstruktur:
# - stationaere Waermeleitung wird als lineares 2D-System geloest
# - temperaturabhaengige Verluste werden AUSSERHALB dieses
#   linearen Loesers je Kabel aktualisiert
# - Referenzverluste bleiben unveraendert
# - keine kumulative Multiplikation der Waermequelle
# - Temperaturkopplung: Kabeltemperatur -> Verlust -> neues
#   Waermefeld -> neue Kabeltemperatur
# ============================================================

import math
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import numpy as np
import matplotlib
matplotlib.use("TkAgg" if __import__("os").name == "nt" else "Agg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable


BG = "#151515"
BG2 = "#202020"
FG = "#eeeeee"
GRID = "#333333"
BTN = "#dddddd"


# ------------------------------------------------------------
# Eingaben
# ------------------------------------------------------------
DEFAULTS = {
    "d_leiter": 48.5,
    "d_unter": 90.5,
    "d_ueber": 94.5,
    "d_mantel": 106.9,
    "A_leiter": 1600.0,
    "A_schirm": 95.0,
    "strom": 680.0,
    "I_schirm": 0.0,
    "I_arm": 0.0,
    "A_arm": 0.0,
    # Aus dem bisherigen Referenzwert 70 W/m³ für die Isolierung umgerechnet:
    # 70 * pi/4 * (0.0905² - 0.0485²) = ca. 0.321 W/m je Kabel.
    "P_iso": 0.321,
    "leiter_material": "Kupfer",
    "schirm_material": "Kupfer",
    "schirm_erdung": "Beidseitig geerdet",
    "armierung_typ": "Keine",
    "armierung_material": "Stahl",
    "T_ref": 20.0,
    "rho_el_custom": 1.724e-8,  # Ohm m bei T_ref
    "alpha_el_custom": 0.00393,  # 1/K
    "lambda_leiter": 400.0,  # W/(m K), thermische Leitfähigkeit Kupfer
    "lambda_schirm": 400.0,
    "abstand": 200.0,
    "tiefe": 1200.0,
    "anzahl_buendel": 8,
    "kabel_pro_buendel": 3,
    "dreieck_spitze": "Unten",  # Unten = zwei Leiter oben; Oben = ein Leiter oben
    "buendel_pitch": 3.0,  # Standardabstand, wenn keine Einzelabstände eingetragen sind
    "buendel_abstaende": "",
    "lambda_rohr": 0.286,
    "d_rohr": 200.0,
    "wand_rohr": 14.0,
    "lambda_iso": 0.286,
    "lambda_mantel": 0.286,
    "lambda_luft": 0.208,
    "lambda_boden_feucht": 1.0,
    "lambda_boden_trocken": 0.4,
    "T_boden": 20.0,
    "T_ober": 20.0,
    "T_umgebung": 20.0,
    # ANSYS-aehnliche Referenz-Randbedingungen
    "h_ober": 10.0,
    "strahlung_aktiv": "Nein",
    "epsilon_ober": 0.90,
    "T_strahlung": 20.0,
    "bc_ober": "Konvektion",
    "bc_seite": "Temperatur fest",
    "bc_unten": "Temperatur fest",
    "grenze_feucht": 1500.0,
    "tol": 0.05,
    "max_iter": 300,
    "dauer_h": 24.0,
    "dt_s": 300.0,
    "temp_genauigkeit": 1.0,
    "rho_leiter": 8900.0,
    "cp_leiter": 385.0,
    "rho_iso": 920.0,
    "cp_iso": 1900.0,
    "rho_schirm": 8900.0,
    "cp_schirm": 385.0,
    "rho_mantel": 950.0,
    "cp_mantel": 1900.0,
    "rho_rohr": 2400.0,
    "cp_rohr": 900.0,
    "rho_boden": 1800.0,
    "cp_boden": 1000.0,
    "rho_luft": 1.2,
    "cp_luft": 1005.0,
}


# ------------------------------------------------------------
# Geometrie
# ------------------------------------------------------------
def make_geometry(p):
    """Erzeugt die Kabelpositionen aus den sichtbaren Geometrieparametern."""
    s = float(p["abstand"]) / 1000.0
    n_bundle = max(1, int(round(p.get("anzahl_buendel", 8))))
    cables_per_bundle = max(1, int(round(p.get("kabel_pro_buendel", 3))))
    pitch = float(p.get("buendel_pitch", 3.0))
    cy = -float(p["tiefe"]) / 1000.0

    # Individuelle Mitte-Mitte-Abstände zwischen benachbarten Bündeln.
    # Eingabe als kommaseparierte Liste in m, z. B. "2.5, 3.0, 4.2" für 4 Bündel.
    raw_gaps = p.get("buendel_abstaende", "")
    if isinstance(raw_gaps, str) and raw_gaps.strip():
        try:
            gaps = [float(v.strip().replace(",", ".")) for v in raw_gaps.split(";")]
        except ValueError as exc:
            raise ValueError("Einzelabstände bitte mit Semikolon trennen, z. B. 2,5; 3,0; 4,2 m.") from exc
        if len(gaps) != n_bundle - 1:
            raise ValueError(f"Für {n_bundle} Bündel werden genau {n_bundle-1} Abstände benötigt (B1–B2, B2–B3, ...).")
        if any(g <= 0 for g in gaps):
            raise ValueError("Alle Bündelabstände müssen größer als 0 m sein.")
    else:
        gaps = [pitch] * max(0, n_bundle - 1)

    # Positionen kumulativ aus den jeweiligen Abständen bilden und anschließend
    # zentrieren, damit die Gesamtanordnung um x=0 liegt.
    x_centers = [0.0]
    for gap in gaps:
        x_centers.append(x_centers[-1] + gap)
    x_mid = 0.5 * (x_centers[0] + x_centers[-1]) if x_centers else 0.0
    bundle_centers = [(x - x_mid, cy) for x in x_centers]

    # Für 3 Kabel: gleichseitiges Dreieck. Bei anderen Kabelzahlen
    # werden die Kabel gleichmäßig auf einem Kreis verteilt.

    positions = []
    if cables_per_bundle == 3:
        r = s / math.sqrt(3.0)
        # Orientierung des Dreierbündels: "Unten" = Dreieckspitze unten
        # (zwei Leiter oben); "Oben" = Dreieckspitze oben (ein Leiter oben).
        tip_up = str(p.get("dreieck_spitze", "Unten")).strip().lower() in (
            "oben", "spitze oben", "1 leiter oben", "ein leiter oben"
        )
        for cx, cy0 in bundle_centers:
            if tip_up:
                positions.extend([
                    (cx - s / 2.0, cy0 - r / 2.0),
                    (cx + s / 2.0, cy0 - r / 2.0),
                    (cx, cy0 + r),
                ])
            else:
                positions.extend([
                    (cx - s / 2.0, cy0 + r / 2.0),
                    (cx + s / 2.0, cy0 + r / 2.0),
                    (cx, cy0 - r),
                ])
    else:
        r = s / (2.0 * math.sin(math.pi / max(cables_per_bundle, 2)))
        for cx, cy0 in bundle_centers:
            for j in range(cables_per_bundle):
                a = 2.0 * math.pi * j / cables_per_bundle
                positions.append((cx + r * math.cos(a), cy0 + r * math.sin(a)))

    bundles = [list(range(i * cables_per_bundle, (i + 1) * cables_per_bundle))
               for i in range(n_bundle)]
    return positions, bundles, bundle_centers


# ------------------------------------------------------------
# Hilfsfunktionen
# ------------------------------------------------------------
def num(entry, default=0.0):
    try:
        s = entry.get().strip().replace(",", ".")
        return float(s) if s else float(default)
    except Exception:
        return float(default)


def set_entry(entry, value):
    entry.delete(0, tk.END)
    entry.insert(0, str(value))


def safe_mean(a, mask, fallback):
    vals = a[mask]
    if vals.size == 0:
        return fallback
    return float(np.mean(vals))


# ------------------------------------------------------------
# Stationaerer Solver
# ------------------------------------------------------------
def _build_triangular_mesh(p, progress_cb=None):
    """Erzeugt ein geometriekonformes Dreiecksnetz mit Materialgrenzen."""
    try:
        from meshpy import triangle as meshpy_triangle
    except Exception as exc:
        raise RuntimeError(
            "Für das geometrieangepasste Dreiecksnetz wird das Paket 'meshpy' benötigt.\n"
            "Installation in der verwendeten Python-Umgebung: python -m pip install meshpy"
        ) from exc

    positions, bundles, bundle_centers = make_geometry(p)
    d = float(p["d_leiter"]) / 1000.0
    d_under = float(p["d_unter"]) / 1000.0
    d_over = float(p["d_ueber"]) / 1000.0
    d_mantel = float(p["d_mantel"]) / 1000.0
    d_rohr = float(p["d_rohr"]) / 1000.0
    wall = float(p["wand_rohr"]) / 1000.0
    r_pipe_i = max(d_rohr / 2.0 - wall, 0.0)
    r_pipe_o = d_rohr / 2.0
    radii = [d/2.0, d_under/2.0, d_over/2.0, d_mantel/2.0, r_pipe_i, r_pipe_o]
    if not all(radii[i] < radii[i+1] for i in range(len(radii)-1)):
        raise ValueError("Kabelschichten müssen von innen nach außen streng aufsteigende Radien haben.")

    # Domain wie im bisherigen Modell: große Erdreichumgebung, Oberfläche y=0.
    dx_hint = float(p.get("mesh_h_soil", 0.18))
    margin_x = float(p.get("mesh_margin_x", 5.0))
    margin_down = float(p.get("mesh_margin_down", 5.0))
    xs = np.array([q[0] for q in positions], dtype=float)
    ys = np.array([q[1] for q in positions], dtype=float)
    x_left = math.floor((xs.min() - margin_x) / 0.1) * 0.1
    x_right = math.ceil((xs.max() + margin_x) / 0.1) * 0.1
    y_bottom = math.floor((ys.min() - margin_down) / 0.1) * 0.1
    y_surface = 0.0
    y_dry = -float(p["grenze_feucht"]) / 1000.0
    if not y_bottom < y_dry < y_surface:
        y_dry = (y_bottom + y_surface) * 0.5

    points = []
    segments = []
    point_map = {}
    def add_point(x, y):
        key = (round(float(x), 10), round(float(y), 10))
        if key not in point_map:
            point_map[key] = len(points)
            points.append([float(x), float(y)])
        return point_map[key]
    def add_segment(a, b):
        if a != b:
            segments.append([int(a), int(b)])

    # Äußerer Rand mit Knoten an der horizontalen Feucht-/Trockengrenze.
    boundary = [
        add_point(x_left, y_bottom), add_point(x_right, y_bottom),
        add_point(x_right, y_dry), add_point(x_right, y_surface),
        add_point(x_left, y_surface), add_point(x_left, y_dry),
    ]
    for i in range(len(boundary)):
        add_segment(boundary[i], boundary[(i+1) % len(boundary)])
    add_segment(boundary[2], boundary[5])

    # Winkelsatz enthält die Richtungen zu Nachbarkabeln, damit tangierende
    # Rohre möglichst gemeinsame Knoten statt nahezu überlappender Segmente haben.
    base_angles = list(np.linspace(0.0, 2.0*math.pi, 49)[:-1])
    angle_sets = []
    for i, (cx, cy) in enumerate(positions):
        ang = list(base_angles)
        for j, (ox, oy) in enumerate(positions):
            if i == j:
                continue
            if math.hypot(ox-cx, oy-cy) <= 2.0*r_pipe_o + 1e-7:
                a = math.atan2(oy-cy, ox-cx) % (2.0*math.pi)
                ang.extend([a, (a+math.pi) % (2.0*math.pi)])
        angle_sets.append(sorted(set(round(a, 10) for a in ang)))

    # Kreise als PSLG-Segmente: Triangle darf die Materialgrenzen nicht schneiden.
    ring_point_ids = []
    for ci, ((cx, cy), angles) in enumerate(zip(positions, angle_sets)):
        ids_for_cable = []
        for radius in radii:
            ids = [add_point(cx + radius*math.cos(a), cy + radius*math.sin(a)) for a in angles]
            for j in range(len(ids)):
                add_segment(ids[j], ids[(j+1) % len(ids)])
            ids_for_cable.append(ids)
        ring_point_ids.append(ids_for_cable)

    # Region seeds: jede Schicht erhält eine eigene maximale Elementfläche.
    # Bereiche nahe der Wärmequellen werden gezielt feiner, das Erdreich gröber.
    regions = []
    attr = 1
    area_by_attr = {}
    area_values = {
        "conductor": 1.2e-5, "insulation": 2.0e-5, "shield": 1.2e-5,
        "mantle": 5.0e-5, "air": 1.0e-4, "pipe": 1.0e-4,
    }
    for cx, cy in positions:
        # Leiterinneres
        regions.append([cx, cy, attr, area_by_attr.setdefault(attr, area_values["conductor"])])
        attr += 1
        for j, name in enumerate(["insulation", "shield", "mantle", "air", "pipe"]):
            rmid = 0.5*(radii[j] + radii[j+1])
            regions.append([cx + rmid, cy, attr, area_by_attr.setdefault(attr, area_values[name])])
            attr += 1
    # Zwei Erdreich-Regionen; die Regionseeds liegen außerhalb aller Rohre.
    y_seed_top = 0.5 * y_dry
    y_seed_bottom = 0.5 * (y_bottom + y_dry)
    regions.append([x_left + 0.7, y_seed_top, attr, dx_hint*dx_hint*0.5]); attr += 1
    regions.append([x_left + 0.7, y_seed_bottom, attr, dx_hint*dx_hint*0.5]); attr += 1

    # MeshPy erwartet die PSLG-Geometrie über MeshInfo. Die vierte Spalte
    # jedes Regionseintrags gibt die maximale Dreiecksfläche dieser Region an.
    info = meshpy_triangle.MeshInfo()
    info.set_points(np.asarray(points, dtype=float).tolist())
    info.set_facets(np.asarray(segments, dtype=np.int32).tolist())
    info.regions.resize(len(regions))
    for i, region in enumerate(regions):
        info.regions[i] = [float(v) for v in region]

    if progress_cb is not None:
        progress_cb(0, 1, float(p["T_boden"]), float("inf"))

    try:
        generated = meshpy_triangle.build(
            info,
            attributes=True,
            volume_constraints=True,
            quality_meshing=True,
            min_angle=28.0,
        )
    except Exception as exc:
        raise RuntimeError(
            "MeshPy konnte kein gültiges Dreiecksnetz erzeugen. "
            "Bitte Kabelabstände, Rohrdurchmesser und Netzgrößen prüfen."
        ) from exc

    vertices = np.asarray(generated.points, dtype=float)
    triangles = np.asarray(generated.elements, dtype=np.int32)
    if triangles.size == 0:
        raise RuntimeError("MeshPy hat kein Dreiecksnetz erzeugt. Geometrie/Abstände prüfen.")

    # Die Ausgabe enthält auch verfeinerte Randsegmente; sie werden für die
    # Integration der Konvektions-Randbedingung an der Erdoberfläche benötigt.
    facets = getattr(generated, "facets", None)
    if facets is None or len(facets) == 0:
        facets = segments
    mesh = {
        "vertices": vertices,
        "triangles": triangles,
        "segments": np.asarray(facets, dtype=np.int32),
    }
    return mesh, positions, bundles, bundle_centers, (x_left, x_right, y_bottom, y_surface, y_dry), radii


def _assemble_fem(p, transient=False, dt=1.0):
    """Assemblierung der 2D-FEM-Matrizen auf linearen Dreieckselementen."""
    from scipy.sparse import coo_matrix, csr_matrix
    mesh, positions, bundles, bundle_centers, bounds, radii = _build_triangular_mesh(p)
    pts = np.asarray(mesh["vertices"], dtype=float)
    tri = np.asarray(mesh["triangles"], dtype=np.int32)
    x_left, x_right, y_bottom, y_surface, y_dry = bounds
    xy = pts[tri]
    x1, y1 = xy[:, 0, 0], xy[:, 0, 1]
    x2, y2 = xy[:, 1, 0], xy[:, 1, 1]
    x3, y3 = xy[:, 2, 0], xy[:, 2, 1]
    twice_area = (x2-x1)*(y3-y1) - (x3-x1)*(y2-y1)
    areas = np.abs(twice_area)*0.5
    if np.any(areas <= 1e-16):
        raise RuntimeError("Netz enthält degenerierte Dreieckselemente.")
    # Gradienten der linearen Ansatzfunktionen je Dreieck.
    bcoef = np.column_stack((y2-y3, y3-y1, y1-y2)) / twice_area[:, None]
    ccoef = np.column_stack((x3-x2, x1-x3, x2-x1)) / twice_area[:, None]
    cent = xy.mean(axis=1)
    ntri, nn = len(tri), len(pts)

    d, d_under, d_over, d_mantel = radii[:4]
    d_rohr_i, d_rohr_o = radii[4:]
    # radii bereits Radien.
    k = np.full(ntri, float(p["lambda_boden_feucht"]), dtype=float)
    k[cent[:, 1] < y_dry] = float(p["lambda_boden_trocken"])
    rho = np.full(ntri, float(p.get("rho_boden", 1800.0)), dtype=float)
    cp = np.full(ntri, float(p.get("cp_boden", 1000.0)), dtype=float)

    # Pro Element wird der nächste Kabelmittelpunkt gesucht. Da alle
    # Materialkreise als Zwangssegmente im Netz liegen, überbrückt kein Element
    # eine dieser kreisförmigen Materialgrenzen.
    centers = np.asarray(positions, dtype=float)
    dist_all = np.sqrt((cent[:, None, 0]-centers[None, :, 0])**2 + (cent[:, None, 1]-centers[None, :, 1])**2)
    nearest = np.argmin(dist_all, axis=1)
    rr = dist_all[np.arange(ntri), nearest]
    masks = {
        "conductor": rr < radii[0] + 1e-9,
        "insulation": (rr >= radii[0]-1e-9) & (rr < radii[1]+1e-9),
        "shield": (rr >= radii[1]-1e-9) & (rr < radii[2]+1e-9),
        "mantle": (rr >= radii[2]-1e-9) & (rr < radii[3]+1e-9),
        "air": (rr >= radii[3]-1e-9) & (rr < radii[4]+1e-9),
        "pipe": (rr >= radii[4]-1e-9) & (rr <= radii[5]+1e-9),
    }
    # Masken je Kabel und Schicht, nötig für individuelle temperaturabhängige Quellen.
    per_cable = {name: [] for name in masks}
    for ci, (cx, cy) in enumerate(positions):
        rc = np.sqrt((cent[:, 0]-cx)**2 + (cent[:, 1]-cy)**2)
        per_cable["conductor"].append(rc < radii[0] + 1e-9)
        per_cable["insulation"].append((rc >= radii[0]-1e-9) & (rc < radii[1]+1e-9))
        per_cable["shield"].append((rc >= radii[1]-1e-9) & (rc < radii[2]+1e-9))
        per_cable["mantle"].append((rc >= radii[2]-1e-9) & (rc < radii[3]+1e-9))
        per_cable["air"].append((rc >= radii[3]-1e-9) & (rc < radii[4]+1e-9))
        per_cable["pipe"].append((rc >= radii[4]-1e-9) & (rc <= radii[5]+1e-9))

    # Leitfähigkeiten / thermische Speicherwerte aus dem Materialmodell.
    k[masks["conductor"]] = float(p.get("lambda_leiter", 400.0))
    rho[masks["conductor"]] = float(p.get("rho_leiter", 8900.0)); cp[masks["conductor"]] = float(p.get("cp_leiter", 385.0))
    k[masks["insulation"]] = float(p["lambda_iso"])
    rho[masks["insulation"]] = float(p.get("rho_iso", 920.0)); cp[masks["insulation"]] = float(p.get("cp_iso", 1900.0))
    k[masks["shield"]] = float(p.get("lambda_schirm", 400.0))
    rho[masks["shield"]] = float(p.get("rho_schirm", 8900.0)); cp[masks["shield"]] = float(p.get("cp_schirm", 385.0))
    k[masks["mantle"]] = float(p["lambda_mantel"])
    rho[masks["mantle"]] = float(p.get("rho_mantel", 950.0)); cp[masks["mantle"]] = float(p.get("cp_mantel", 1900.0))
    k[masks["air"]] = float(p["lambda_luft"])
    rho[masks["air"]] = float(p.get("rho_luft", 1.2)); cp[masks["air"]] = float(p.get("cp_luft", 1005.0))
    k[masks["pipe"]] = float(p["lambda_rohr"])
    rho[masks["pipe"]] = float(p.get("rho_rohr", 2400.0)); cp[masks["pipe"]] = float(p.get("cp_rohr", 900.0))

    # Assemble conductivity matrix K.
    ii = np.repeat(tri, 3, axis=1).reshape(-1)
    jj = np.tile(tri, (1, 3)).reshape(-1)
    ke = k[:, None, None] * areas[:, None, None] * (
        bcoef[:, :, None]*bcoef[:, None, :] + ccoef[:, :, None]*ccoef[:, None, :]
    )
    K = coo_matrix((ke.reshape(-1), (ii, jj)), shape=(nn, nn)).tocsr()

    # Consistent FEM mass matrix (für transient); bei stationär bleibt sie null.
    cap = rho*cp
    me = cap[:, None, None] * areas[:, None, None] / 12.0 * (
        np.ones((ntri, 3, 3)) + np.eye(3)[None, :, :]
    )
    M = coo_matrix((me.reshape(-1), (ii, jj)), shape=(nn, nn)).tocsr() if transient else None

    # Robin-Randbedingung an der Erdoberfläche, integriert über echte Kanten.
    Tb = float(p["T_boden"]); Ts = float(p["T_ober"]); Tamb = float(p["T_umgebung"])
    h = max(float(p.get("h_ober", 10.0)), 0.0)
    bc_top = str(p.get("bc_ober", "Konvektion"))
    radiation_on = str(p.get("strahlung_aktiv", "Nein")) == "Ja"
    epsilon = min(max(float(p.get("epsilon_ober", 0.90)), 0.0), 1.0)
    T_rad_C = float(p.get("T_strahlung", Tamb)); T_rad_K = T_rad_C + 273.15
    sigma = 5.670374419e-8
    hrad = 4.0*epsilon*sigma*max(T_rad_K, 1.0)**3 if radiation_on and epsilon > 0 else 0.0
    htotal = (h + hrad) if bc_top == "Konvektion" else 0.0
    Tenv = (h*Tamb + hrad*T_rad_C)/htotal if htotal > 0 else Tamb
    b_bc = np.zeros(nn, dtype=float)
    if htotal > 0:
        boundary_segments = np.asarray(mesh.get("segments", []), dtype=int)
        edge_rows, edge_cols, edge_vals = [], [], []
        for a, b in boundary_segments:
            pa, pb = pts[a], pts[b]
            if abs(pa[1]-y_surface) < 1e-8 and abs(pb[1]-y_surface) < 1e-8:
                length = float(np.linalg.norm(pb-pa))
                ids = [int(a), int(b)]
                local = htotal*length/6.0*np.array([[2.0, 1.0], [1.0, 2.0]])
                for u in range(2):
                    for v in range(2):
                        edge_rows.append(ids[u]); edge_cols.append(ids[v]); edge_vals.append(local[u, v])
                b_bc[a] += htotal*Tenv*length/2.0
                b_bc[b] += htotal*Tenv*length/2.0
        if edge_vals:
            K = K + coo_matrix((edge_vals, (edge_rows, edge_cols)), shape=(nn, nn)).tocsr()

    # Dirichlet-Knoten: seitlich/unten feste Temperatur; oben je nach Einstellung.
    bc_side = str(p.get("bc_seite", "Temperatur fest"))
    bc_bottom = str(p.get("bc_unten", "Temperatur fest"))
    fixed = {}
    if bc_side == "Temperatur fest":
        for node in np.flatnonzero((np.abs(pts[:, 0]-x_left)<1e-8) | (np.abs(pts[:, 0]-x_right)<1e-8)):
            fixed[int(node)] = Tb
    if bc_bottom == "Temperatur fest":
        for node in np.flatnonzero(np.abs(pts[:, 1]-y_bottom)<1e-8):
            fixed[int(node)] = Tb
    if bc_top == "Temperatur fest":
        for node in np.flatnonzero(np.abs(pts[:, 1]-y_surface)<1e-8):
            fixed[int(node)] = Ts
    fixed_nodes = np.array(sorted(fixed), dtype=int)
    fixed_values = np.array([fixed[i] for i in fixed_nodes], dtype=float)
    free_nodes = np.setdiff1d(np.arange(nn), fixed_nodes, assume_unique=True)

    # Factorisierte freie Matrix; für transient M/dt + K.
    if transient:
        A = (K + M*(1.0/max(dt, 1e-12))).tocsr()
    else:
        A = K.tocsr()
    Aff = A[free_nodes][:, free_nodes].tocsc()
    from scipy.sparse.linalg import factorized
    solve_free = factorized(Aff)
    Afd = A[free_nodes][:, fixed_nodes].tocsr() if len(fixed_nodes) else None

    return {
        "mesh": mesh, "points": pts, "triangles": tri, "areas": areas, "centroids": cent,
        "positions": positions, "bundles": bundles, "bundle_centers": bundle_centers,
        "bounds": bounds, "radii": radii, "k": k, "rho": rho, "cp": cp,
        "per_cable": per_cable, "K": K, "M": M, "b_bc": b_bc,
        "free_nodes": free_nodes, "fixed_nodes": fixed_nodes, "fixed_values": fixed_values,
        "Afd": Afd, "solve_free": solve_free, "dt": dt, "transient": transient,
        "Tb": Tb, "Ts": Ts, "Tamb": Tamb, "h": h, "hrad": hrad, "Tenv": Tenv,
        "bc_top": bc_top, "bc_side": bc_side, "bc_bottom": bc_bottom,
    }


def _fem_solve_linear(model, rhs, old_T=None):
    free = model["free_nodes"]
    fixed = model["fixed_nodes"]
    vals = model["fixed_values"]
    Afd = model["Afd"]
    rhs = np.asarray(rhs, dtype=float).copy()
    if model["transient"] and old_T is not None:
        rhs += (model["M"] @ old_T) / model["dt"]
    if len(fixed):
        rhs[free] -= Afd @ vals
    T = np.empty(len(model["points"]), dtype=float)
    T[fixed] = vals
    T[free] = model["solve_free"](rhs[free])
    if not np.all(np.isfinite(T)):
        raise RuntimeError("FEM-Lösung enthält ungültige Temperaturwerte.")
    return T


# Elektrische Materialdaten bei 20 °C: spezifischer Widerstand [ohm·m], alpha [1/K].
# Werte sind typische Näherungen; bei konkreten Kabeldaten bitte Herstellerwerte einsetzen.
ELECTRICAL_MATERIALS = {
    "Kupfer": (1.724e-8, 0.00393),
    "Aluminium": (2.826e-8, 0.00403),
    "Blei": (2.20e-7, 0.0040),
    "Stahl": (1.50e-7, 0.0045),
    "Edelstahl": (7.20e-7, 0.00094),
    "Benutzerdefiniert": (1.724e-8, 0.00393),
}


def _ohmic_loss_per_m(current_a, area_mm2, material, temperature_c, tref_c=20.0, rho_custom=None, alpha_custom=None):
    """Ohmsche Verlustleistung pro Meter I²R' [W/m]."""
    I = max(0.0, float(current_a))
    A = float(area_mm2) * 1e-6
    if I == 0.0 or A <= 0.0:
        return 0.0
    rho20, alpha = ELECTRICAL_MATERIALS.get(str(material), ELECTRICAL_MATERIALS["Kupfer"])
    if str(material) == "Benutzerdefiniert":
        rho20 = float(rho_custom if rho_custom is not None else rho20)
        alpha = float(alpha_custom if alpha_custom is not None else alpha)
    rho_t = rho20 * max(0.05, 1.0 + alpha * (float(temperature_c) - float(tref_c)))
    return I * I * rho_t / A


def _reference_total_power(p, n_cables):
    """Referenz-Wärmeleistung aller Kabel [W/m je Meter Kabeltrasse]."""
    I = float(p.get("strom", 0.0)); Acond = float(p.get("A_leiter", 0.0))
    Pcond = _ohmic_loss_per_m(I, Acond, p.get("leiter_material", "Kupfer"), float(p.get("T_ref", 20.0)), float(p.get("T_ref", 20.0)), p.get("rho_el_custom"), p.get("alpha_el_custom"))
    Pshield = _ohmic_loss_per_m(float(p.get("I_schirm", 0.0)), float(p.get("A_schirm", 0.0)), p.get("schirm_material", "Kupfer"), float(p.get("T_ref", 20.0)), float(p.get("T_ref", 20.0)), p.get("rho_el_custom"), p.get("alpha_el_custom"))
    Parm = 0.0
    if str(p.get("armierung_typ", "Keine")) != "Keine":
        Parm = _ohmic_loss_per_m(float(p.get("I_arm", 0.0)), float(p.get("A_arm", 0.0)), p.get("armierung_material", "Stahl"), float(p.get("T_ref", 20.0)), float(p.get("T_ref", 20.0)), p.get("rho_el_custom"), p.get("alpha_el_custom"))
    Piso = max(0.0, float(p.get("P_iso", 0.0)))
    return max(1, int(n_cables)) * (Pcond + Pshield + Parm + Piso)


def _fem_source_and_temps(p, model, T):
    tri = model["triangles"]; areas = model["areas"]; per = model["per_cable"]
    nt = len(tri); n_cable = len(model["positions"])
    elem_T = T[tri].mean(axis=1)
    Tref = float(p["T_ref"])
    Piso = max(0.0, float(p.get("P_iso", 0.0)))  # vorgegebene dielektrische Verluste je Kabel [W/m]
    source_elem = np.zeros(nt, dtype=float)
    tcond, tshield, tmantle = [], [], []
    total_power = 0.0
    for i in range(n_cable):
        mc = per["conductor"][i]; mi = per["insulation"][i]; ms = per["shield"][i]; mm = per["mantle"][i]
        def area_mean(mask):
            a = areas[mask]
            return float(np.average(elem_T[mask], weights=a)) if len(a) and a.sum()>0 else float(model["Tb"])
        tc, ts, tm = area_mean(mc), area_mean(ms), area_mean(mm)
        tcond.append(tc); tshield.append(ts); tmantle.append(tm)
        Pcond = _ohmic_loss_per_m(float(p.get("strom", 0.0)), float(p.get("A_leiter", 0.0)), p.get("leiter_material", "Kupfer"), tc, Tref, p.get("rho_el_custom"), p.get("alpha_el_custom"))
        Pshield = _ohmic_loss_per_m(float(p.get("I_schirm", 0.0)), float(p.get("A_schirm", 0.0)), p.get("schirm_material", "Kupfer"), ts, Tref, p.get("rho_el_custom"), p.get("alpha_el_custom"))
        Parm = 0.0
        if str(p.get("armierung_typ", "Keine")) != "Keine":
            Parm = _ohmic_loss_per_m(float(p.get("I_arm", 0.0)), float(p.get("A_arm", 0.0)), p.get("armierung_material", "Stahl"), tm, Tref, p.get("rho_el_custom"), p.get("alpha_el_custom"))
        for mask, power in [(mc, Pcond), (mi, Piso), (ms, Pshield)]:
            a_sum = float(areas[mask].sum())
            if a_sum > 0:
                source_elem[mask] += power/a_sum
                total_power += power
        if abs(Parm) > 0:
            a_sum = float(areas[mm].sum())
            if a_sum > 0:
                source_elem[mm] += Parm/a_sum
                total_power += Parm
    # Consistent nodal load vector for piecewise constant volumetric source.
    rhs = np.zeros(len(model["points"]), dtype=float)
    loads = source_elem*areas/3.0
    np.add.at(rhs, model["triangles"].ravel(), np.repeat(loads, 3))
    return rhs, np.asarray(tcond), np.asarray(tshield), np.asarray(tmantle), total_power


def _fem_display_grid(model, T, spacing=0.04):
    from scipy.interpolate import LinearNDInterpolator
    x0, x1, y0, y1, _ = model["bounds"]
    x = np.arange(x0+spacing/2, x1, spacing)
    y = np.arange(y0+spacing/2, y1, spacing)
    X, Y = np.meshgrid(x, y)
    interp = LinearNDInterpolator(model["points"], T, fill_value=np.nan)
    grid = interp(X, Y)
    # Fill any tiny boundary gaps for plotting only; solver values remain nodal FEM results.
    if np.isnan(grid).any():
        from scipy.interpolate import NearestNDInterpolator
        near = NearestNDInterpolator(model["points"], T)
        grid = np.where(np.isfinite(grid), grid, near(X, Y))
    return x, y, np.asarray(grid, dtype=float)


def solve_stationary(p, progress_cb=None, live_cb=None, cancel_event=None):
    """Stationäre 2D-Wärmeleitung mit geometriekonformem Dreiecks-FEM-Netz."""
    model = _assemble_fem(p, transient=False)
    if live_cb is not None:
        live_cb(None, None, f"Dreiecksnetz: {len(model['points']):,} Knoten / {len(model['triangles']):,} Elemente")
    T = np.full(len(model["points"]), model["Tb"], dtype=float)
    if len(model["fixed_nodes"]): T[model["fixed_nodes"]] = model["fixed_values"]
    max_iter = int(p["max_iter"]); tol = min(float(p["tol"]), max(float(p.get("temp_genauigkeit", p["tol"])), 1e-9)); relax = 0.65
    converged = False; last_delta = float("inf"); history=[]
    for iteration in range(1, max_iter+1):
        if cancel_event is not None and cancel_event.is_set(): raise RuntimeError("Berechnung abgebrochen")
        rhs_src, tcond, tshield, tmantle, total_power = _fem_source_and_temps(p, model, T)
        T_lin = _fem_solve_linear(model, rhs_src + model["b_bc"])
        T_new = (1.0-relax)*T + relax*T_lin
        if len(model["fixed_nodes"]): T_new[model["fixed_nodes"]] = model["fixed_values"]
        last_delta = float(np.max(np.abs(T_new-T))); T = T_new
        _, tcond, tshield, tmantle, total_power = _fem_source_and_temps(p, model, T)
        Tmax = float(np.max(tcond)); history.append(Tmax)
        if progress_cb is not None: progress_cb(iteration, max_iter, Tmax, last_delta)
        if iteration == 1 or iteration % 10 == 0 or last_delta <= tol:
            if live_cb is not None: live_cb(None, tcond.copy(), f"FEM-Dreiecksnetz | Iteration {iteration}/{max_iter} | Tmax {Tmax:.2f} °C | ΔT {last_delta:.4f} K")
        if last_delta <= tol:
            converged = True; break
    x, y, Tgrid = _fem_display_grid(model, T)
    # Energiebilanz: Oberflächenkonvektion direkt integrieren; die Reaktion
    # an festgehaltenen Temperaturknoten liefert den übrigen Wärmeabfluss.
    rhs_src, tcond, tshield, tmantle, total_power = _fem_source_and_temps(p, model, T)
    pts = model["points"]
    q_top = 0.0
    for a, b in np.asarray(model["mesh"].get("segments", []), dtype=int):
        pa, pb = pts[a], pts[b]
        if abs(pa[1]) < 1e-8 and abs(pb[1]) < 1e-8 and model["bc_top"] == "Konvektion":
            length = float(np.linalg.norm(pb-pa)); tm = 0.5*(T[a]+T[b])
            q_top += model["h"]*(tm-model["Tamb"])*length
            if model["hrad"] > 0:
                q_top += model["hrad"]*(tm-float(p.get("T_strahlung", model["Tamb"]))) * length
    reaction = model["K"] @ T - rhs_src - model["b_bc"]
    q_fixed = float(-np.sum(reaction[model["fixed_nodes"]])) if len(model["fixed_nodes"]) else 0.0
    q_out = q_top + q_fixed
    total_power_ref = _reference_total_power(p, len(model["positions"]))
    balance_error = total_power - q_out
    balance_pct = 100.0 * balance_error / max(abs(total_power), 1e-12)
    if converged and abs(balance_pct) > 1.0:
        converged = False
    return {
        "T": Tgrid, "x": x, "y": y, "positions": model["positions"], "bundles": model["bundles"],
        "bundle_centers": model["bundle_centers"], "Tcond": tcond, "Tshield": tshield, "Tmantle": tmantle,
        "history": history, "iterations": iteration, "converged": converged, "last_delta": last_delta,
        "Tmax": float(np.max(tcond)), "Tmean": float(np.mean(tcond)), "Tmin": float(np.min(tcond)),
        "T_surface_max": float(np.max(Tgrid[-1,:])), "T_surface_mean": float(np.mean(Tgrid[-1,:])), "T_surface_min": float(np.min(Tgrid[-1,:])),
        "P_ref": total_power_ref, "P_total": total_power, "q_top": q_top, "q_bottom": 0.0, "q_left": 0.0, "q_right": 0.0,
        "q_out": q_out, "q_conv_surface": q_top, "q_rad_surface": 0.0, "storage_power": 0.0,
        "balance_error": balance_error, "balance_pct": balance_pct, "dx": 0.04, "dy": 0.04,
        "bundle_Tmax": [float(np.max(tcond[idxs])) for idxs in model["bundles"]],
        "bc_ober": model["bc_top"], "bc_seite": model["bc_side"], "bc_unten": model["bc_bottom"],
        "h_ober": model["h"], "T_umgebung": model["Tamb"], "strahlung_aktiv": str(p.get("strahlung_aktiv","Nein")),
        "epsilon_ober": float(p.get("epsilon_ober",0.9)), "T_strahlung": float(p.get("T_strahlung",model["Tamb"])),
        "mesh_points": model["points"], "mesh_triangles": model["triangles"], "T_nodes": T,
        "mesh_node_count": len(model["points"]), "mesh_element_count": len(model["triangles"]), "mesh_type": "Dreiecks-FEM",
    }


def solve_transient(p, progress_cb=None, live_cb=None, cancel_event=None):
    """Zeitabhängige 2D-Wärmeleitung auf demselben geometriekonformen FEM-Netz."""
    duration_s = max(float(p.get("dauer_h",24.0))*3600.0, 1e-9)
    dt_req = max(float(p.get("dt_s",300.0)), 1e-6)
    n_steps = max(1, int(math.ceil(duration_s/dt_req))); dt=duration_s/n_steps
    model = _assemble_fem(p, transient=True, dt=dt)
    if live_cb is not None: live_cb(None, None, f"Dreiecksnetz: {len(model['points']):,} Knoten / {len(model['triangles']):,} Elemente")
    T = np.full(len(model["points"]), model["Tb"], dtype=float)
    if len(model["fixed_nodes"]): T[model["fixed_nodes"]] = model["fixed_values"]
    time_hist=[]; Tmax_hist=[]; Tmean_hist=[]; Tcond_hist=[]; last_delta=float('inf'); total_power=0.0
    live_every=max(1, min(20, n_steps//120 if n_steps>120 else 1))
    for step in range(1,n_steps+1):
        if cancel_event is not None and cancel_event.is_set(): raise RuntimeError("Berechnung abgebrochen")
        rhs_src, _, _, _, total_power = _fem_source_and_temps(p, model, T)
        Tnew = _fem_solve_linear(model, rhs_src+model["b_bc"], old_T=T)
        last_delta=float(np.max(np.abs(Tnew-T))); T=Tnew
        _, tcond, tshield, tmantle, total_power = _fem_source_and_temps(p, model, T)
        Tmax=float(np.max(tcond)); Tmean=float(np.mean(tcond))
        time_hist.append(step*dt); Tmax_hist.append(Tmax); Tmean_hist.append(Tmean); Tcond_hist.append(tcond.copy())
        if progress_cb is not None: progress_cb(step,n_steps,Tmax,last_delta)
        if live_cb is not None and (step==1 or step%live_every==0 or step==n_steps):
            live_cb(None,tcond.copy(),f"FEM transient | t={step*dt/3600:.2f} h / {duration_s/3600:.2f} h | Tmax {Tmax:.2f} °C")
    x,y,Tgrid=_fem_display_grid(model,T)
    # Momentane Energiebilanz am Ende: Quellen, Oberflächenabfuhr, feste Randreaktion und Speicherleistung.
    rhs_src, tcond, tshield, tmantle, total_power = _fem_source_and_temps(p, model, T)
    pts = model["points"]
    q_top = 0.0; q_conv = 0.0; q_rad = 0.0
    for a, b in np.asarray(model["mesh"].get("segments", []), dtype=int):
        pa, pb = pts[a], pts[b]
        if abs(pa[1]) < 1e-8 and abs(pb[1]) < 1e-8 and model["bc_top"] == "Konvektion":
            length = float(np.linalg.norm(pb-pa)); tm = 0.5*(T[a]+T[b])
            qc = model["h"]*(tm-model["Tamb"])*length; q_conv += qc
            qr = model["hrad"]*(tm-float(p.get("T_strahlung", model["Tamb"])))*length if model["hrad"] > 0 else 0.0
            q_rad += qr; q_top += qc+qr
    reaction = model["K"] @ T + (model["M"] @ ((T - np.full_like(T, model["Tb"])) / dt) if model.get("M") is not None else 0.0) - rhs_src - model["b_bc"]
    q_fixed = float(-np.sum(reaction[model["fixed_nodes"]])) if len(model["fixed_nodes"]) else 0.0
    storage_power = float(np.sum(model["M"] @ ((T - np.full_like(T, model["Tb"])) / dt))) if model.get("M") is not None else 0.0
    q_out = q_top + q_fixed
    balance_error = total_power - q_out - storage_power
    balance_pct = 100.0 * balance_error / max(abs(total_power), 1e-12)
    total_power_ref=_reference_total_power(p, len(model["positions"]))
    return {
        "mode":"Zeitabhängig", "T":Tgrid, "x":x, "y":y, "positions":model["positions"], "bundles":model["bundles"], "bundle_centers":model["bundle_centers"],
        "Tcond":tcond,"Tshield":tshield,"Tmantle":tmantle,"history":Tmax_hist,"time_history":np.asarray(time_hist),
        "Tmean_history":np.asarray(Tmean_hist),"Tcond_history":np.asarray(Tcond_hist),"iterations":n_steps,"converged":bool(last_delta <= min(float(p["tol"]), max(float(p.get("temp_genauigkeit", p["tol"])), 1e-9))),
        "steady_reached":last_delta<=min(float(p["tol"]), max(float(p.get("temp_genauigkeit", p["tol"])), 1e-9)),"last_delta":last_delta,"Tmax":float(np.max(tcond)),"Tmean":float(np.mean(tcond)),"Tmin":float(np.min(tcond)),
        "T_surface_max":float(np.max(Tgrid[-1,:])),"T_surface_mean":float(np.mean(Tgrid[-1,:])),"T_surface_min":float(np.min(Tgrid[-1,:])),
        "P_ref":total_power_ref,"P_total":total_power,"q_top":q_top,"q_bottom":0.0,"q_left":0.0,"q_right":0.0,"q_out":q_out,
        "q_conv_surface":q_conv,"q_rad_surface":q_rad,"storage_power":storage_power,"balance_error":balance_error,"balance_pct":balance_pct,"dx":0.04,"dy":0.04,
        "bundle_Tmax":[float(np.max(tcond[idxs])) for idxs in model["bundles"]],"bc_ober":model["bc_top"],"bc_seite":model["bc_side"],"bc_unten":model["bc_bottom"],
        "h_ober":model["h"],"T_umgebung":model["Tamb"],"strahlung_aktiv":str(p.get("strahlung_aktiv","Nein")),"epsilon_ober":float(p.get("epsilon_ober",0.9)),
        "T_strahlung":float(p.get("T_strahlung",model["Tamb"])),"duration_s":duration_s,"mesh_points":model["points"],"mesh_triangles":model["triangles"],"T_nodes":T,
        "mesh_node_count":len(model["points"]),"mesh_element_count":len(model["triangles"]),"mesh_type":"Dreiecks-FEM",
    }
class ThermikTab:
    def __init__(self, parent):
        self.parent = parent
        self.entries = {}
        self.select_vars = {}
        self.running = False
        self.cancel_event = threading.Event()
        self.result = None
        self.live_im = None
        self.live_colorbar = None
        self.result_colorbar = None
        self.live_x = None
        self.live_y = None
        self._last_live_draw = 0.0
        self.result_window = None

        self.outer = tk.Frame(parent, bg=BG)
        self.outer.pack(fill="both", expand=True)

        self.left = tk.Frame(self.outer, bg=BG, width=430)
        self.left.pack(side="left", fill="y")
        self.left.pack_propagate(False)

        self.right = tk.Frame(self.outer, bg="#111111")
        self.right.pack(side="left", fill="both", expand=True)

        self._build_inputs()
        self._build_results()

    def _label_entry(self, frame, row, key, label, unit, value, width=10):
        tk.Label(frame, text=label, bg=BG, fg=FG, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(10, 5), pady=3
        )
        e = tk.Entry(frame, width=width, bg="#202020", fg=FG,
                     insertbackground=FG, relief="solid", borderwidth=1)
        e.grid(row=row, column=1, sticky="w", pady=3)
        e.insert(0, str(value))
        self.entries[key] = e
        tk.Label(frame, text=unit, bg=BG, fg=FG, anchor="w").grid(
            row=row, column=2, sticky="w", padx=4
        )

    def _apply_conductor_profile(self, _event=None):
        """Übernimmt ein Leiterprofil als editierbare Startwerte."""
        profile_cb = self.select_vars.get("leiter_profil")
        if profile_cb is None:
            return
        profile = profile_cb.get()
        # Die bisherige Vorauswahl wird nicht verändert, wenn das Fenster startet.
        profiles = {
            "Aluminium – Standard": {
                "leiter_material": "Aluminium",
                "A_leiter": 1600.0,
                "d_leiter": 48.5,
                "rho_el_custom": 2.826e-8,
                "alpha_el_custom": 0.00403,
                "lambda_leiter": 205.0,
                "rho_leiter": 2700.0,
                "cp_leiter": 900.0,
            },
            "Kupfer – Standard": {
                "leiter_material": "Kupfer",
                "A_leiter": 1600.0,
                "d_leiter": 48.5,
                "rho_el_custom": 1.724e-8,
                "alpha_el_custom": 0.00393,
                "lambda_leiter": 400.0,
                "rho_leiter": 8900.0,
                "cp_leiter": 385.0,
            },
        }
        values = profiles.get(profile)
        if values is None:
            # Aktuelle Werte unverändert lassen; bei benutzerdefiniertem Profil
            # lediglich den elektrischen Materialmodus passend umschalten.
            if profile == "Benutzerdefiniert":
                widget = self.select_vars.get("leiter_material")
                if widget is not None:
                    widget.set("Benutzerdefiniert")
            return
        for key, value in values.items():
            if key == "leiter_material":
                widget = self.select_vars.get(key)
                if widget is not None:
                    widget.set(value)
            elif key in self.entries:
                widget = self.entries[key]
                widget.delete(0, tk.END)
                widget.insert(0, str(value))

    def _section(self, text):
        # Alle Eingabebereiche muessen innerhalb des Scroll-Frames liegen.
        # Zuvor wurden die Sections direkt in self.left angelegt; dadurch
        # lag nur der eigentliche Canvas-Bereich im Scrollcontainer und die
        # Eingabemaske war praktisch nicht sichtbar.
        parent = getattr(self, "form", self.left)
        f = tk.Frame(parent, bg="#222222")
        f.pack(fill="x", pady=(8, 0))
        tk.Label(f, text=text, bg="#222222", fg=FG,
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(
                     fill="x", padx=8, pady=5
                 )
        return f

    def _build_inputs(self):
        canvas = tk.Canvas(self.left, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(self.left, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        self._input_window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(self._input_window, width=e.width))
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.form = inner
        def _wheel(event):
            canvas.yview_scroll(int(-event.delta / 120), "units")
        canvas.bind_all("<MouseWheel>", _wheel)

        tk.Label(inner, text="Thermische Kabelberechnung", bg=BG, fg=FG,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=10, pady=8)

        s = self._section("Geometrie")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")
        fields = [
            ("d_leiter", "Leiterdurchmesser", "mm"),
            ("A_leiter", "elektrischer Leiterquerschnitt", "mm²"),
            ("d_unter", "Durchmesser unter Schirm", "mm"),
            ("A_schirm", "Schirmquerschnitt", "mm²"),
            ("d_ueber", "Durchmesser über Schirm", "mm"),
            ("d_mantel", "Manteldurchmesser", "mm"),
            ("abstand", "Leiterabstand im Bündel", "mm"),
            ("tiefe", "Verlegungstiefe", "mm"),
            ("anzahl_buendel", "Anzahl 3er-Bündel", "-"),
            ("kabel_pro_buendel", "Kabel je Bündel", "-"),
            ("buendel_pitch", "Bündelabstand Mitte-Mitte", "m"),
        ]
        for r, (k, l, u) in enumerate(fields):
            self._label_entry(grid, r, k, l, u, DEFAULTS[k])

        orient_row = len(fields)
        tk.Label(grid, text="Dreierbündel: Leiter oben", bg=BG, fg=FG,
                 anchor="w", wraplength=190, justify="left").grid(
            row=orient_row, column=0, sticky="w", padx=(10, 5), pady=3
        )
        orient_cb = ttk.Combobox(grid, values=["1 Leiter oben (Spitze oben)", "2 Leiter oben (Spitze unten)"],
                                 state="readonly", width=22)
        orient_cb.grid(row=orient_row, column=1, sticky="w", pady=3)
        orient_cb.set("2 Leiter oben (Spitze unten)" if DEFAULTS["dreieck_spitze"] == "Unten" else "1 Leiter oben (Spitze oben)")
        self.select_vars["dreieck_spitze"] = orient_cb
        tk.Label(grid, text="für alle 3er-Bündel", bg=BG, fg=FG, anchor="w").grid(
            row=orient_row, column=2, sticky="w", padx=4
        )

        gap_row = orient_row + 1
        tk.Label(grid, text="Einzelabstände Bündel (B1–B2; B2–B3; …)", bg=BG, fg=FG,
                 anchor="w", wraplength=190, justify="left").grid(
            row=gap_row, column=0, sticky="w", padx=(10, 5), pady=3
        )
        self.gap_entry = tk.Entry(grid, width=18, bg="#202020", fg=FG,
                                  insertbackground=FG, relief="solid", borderwidth=1)
        self.gap_entry.grid(row=gap_row, column=1, sticky="w", pady=3)
        self.gap_entry.insert(0, "")
        tk.Label(grid, text="m; leer = Standardabstand", bg=BG, fg=FG, anchor="w").grid(
            row=gap_row, column=2, sticky="w", padx=4
        )
        tk.Label(s, text="Beispiel für 4 Bündel: 2,5; 3,0; 4,2  → Abstände B1–B2, B2–B3, B3–B4.\n"
                    "Die Gesamtanordnung wird automatisch um x = 0 zentriert.",
                 bg="#222222", fg="#bbbbbb", justify="left", anchor="w", wraplength=390).pack(
            fill="x", padx=8, pady=(2, 6)
        )

        s = self._section("Schutzrohr – je Kabel ein eigenes Rohr")
        tk.Label(s, text=("Das Modell legt um jedes Kabel ein eigenes kreisförmiges Schutzrohr. "
                          "Bei den Standardwerten: Außendurchmesser 200 mm, Wandstärke 14 mm, "
                          "Innendurchmesser 172 mm. Der Luftspalt zwischen Kabelmantel und Rohr "
                          "wird als eigene thermische Zone modelliert."),
                 bg="#222222", fg="#bbbbbb", justify="left", anchor="w", wraplength=390).pack(
            fill="x", padx=8, pady=(2, 6)
        )
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")
        fields = [
            ("lambda_rohr", "spez. Wärmeleitwert Rohr", "W/(K·m)"),
            ("d_rohr", "Durchmesser Rohr", "mm"),
            ("wand_rohr", "Wandstärke Rohr", "mm"),
        ]
        for r, (k, l, u) in enumerate(fields):
            self._label_entry(grid, r, k, l, u, DEFAULTS[k])

        s = self._section("Randbedingungen / Wärmeübergaben")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")

        def combo(row, key, label, values, width=17):
            tk.Label(grid, text=label, bg=BG, fg=FG, anchor="w").grid(
                row=row, column=0, sticky="w", padx=(10, 5), pady=3
            )
            cb = ttk.Combobox(grid, values=values, state="readonly", width=width)
            cb.grid(row=row, column=1, sticky="w", pady=3)
            cb.set(DEFAULTS[key])
            self.bc_vars[key] = cb

        self.bc_vars = {}
        combo(0, "bc_ober", "Erdoberfläche", ["Konvektion", "Temperatur fest", "Adiabatisch"])
        self._label_entry(grid, 1, "h_ober", "Konvektiver Wärmeübergang h", "W/(m²·K)", DEFAULTS["h_ober"])
        self._label_entry(grid, 2, "T_umgebung", "Luft-/Umgebungstemperatur T∞", "°C", DEFAULTS["T_umgebung"])
        self._label_entry(grid, 3, "T_ober", "Oberflächentemperatur bei Dirichlet", "°C", DEFAULTS["T_ober"])

        combo(4, "strahlung_aktiv", "Wärmestrahlung Oberfläche", ["Nein", "Ja"])
        self._label_entry(grid, 5, "epsilon_ober", "Emissionsgrad Oberfläche ε", "-", DEFAULTS["epsilon_ober"])
        self._label_entry(grid, 6, "T_strahlung", "Umgebungstemperatur Strahlung", "°C", DEFAULTS["T_strahlung"])

        tk.Label(grid, text="Fernränder Boden", bg="#222222", fg="#bbbbbb",
                 font=("Segoe UI", 9, "bold")).grid(row=7, column=0, columnspan=3, sticky="w", padx=10, pady=(8, 2))
        self._label_entry(grid, 8, "T_boden", "Temperatur Boden/Fernrand", "°C", DEFAULTS["T_boden"])
        combo(9, "bc_seite", "Seitenrand", ["Temperatur fest", "Adiabatisch"])
        combo(10, "bc_unten", "Unterer Rand", ["Temperatur fest", "Adiabatisch"])
        self._label_entry(grid, 11, "grenze_feucht", "Tiefe Grenze feucht/trocken", "mm unter Gelände", DEFAULTS["grenze_feucht"])

        tk.Label(
            s,
            text="Bodenmodell (vereinfachte Stufenschichtung): λ_feucht gilt von Geländeoberfläche bis zur eingestellten Grenztiefe; darunter gilt λ_trocken.\n"
                 "Die Wärmeleitfähigkeiten sind vorgegebene Werte, keine berechnete Bodenfeuchte. Für reale Standorte Bodenmesswerte/Laborwerte verwenden.\n"
                 "ANSYS-Referenz: Oberfläche über h·(T−T∞), optional zusätzlich Strahlung; Seiten und Unterseite als Fernrandbedingungen.",
            bg="#222222", fg="#bbbbbb", justify="left", anchor="w"
        ).pack(fill="x", padx=8, pady=(2, 6))

        s = self._section("Elektrische Werte / Verlustleistungen")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")

        def electrical_combo(row, key, label, values, default, width=20):
            tk.Label(grid, text=label, bg=BG, fg=FG, anchor="w").grid(
                row=row, column=0, sticky="w", padx=(10, 5), pady=3
            )
            cb = ttk.Combobox(grid, values=values, state="readonly", width=width)
            cb.grid(row=row, column=1, sticky="w", pady=3)
            cb.set(default)
            self.select_vars[key] = cb

        # Leiterprofile sind nur Vorauswahlen: sämtliche Werte bleiben danach editierbar.
        tk.Label(grid, text="Leiterprofil / Vorauswahl", bg=BG, fg=FG, anchor="w").grid(
            row=0, column=0, sticky="w", padx=(10, 5), pady=3
        )
        profile_cb = ttk.Combobox(
            grid,
            values=[
                "Aktuelle Werte (Vorauswahl)",
                "Aluminium – Standard",
                "Kupfer – Standard",
                "Benutzerdefiniert",
            ],
            state="readonly",
            width=25,
        )
        profile_cb.grid(row=0, column=1, sticky="w", pady=3)
        profile_cb.set("Aktuelle Werte (Vorauswahl)")
        self.select_vars["leiter_profil"] = profile_cb
        profile_cb.bind("<<ComboboxSelected>>", self._apply_conductor_profile)

        electrical_combo(1, "leiter_material", "Leitermaterial", ["Kupfer", "Aluminium", "Benutzerdefiniert"], DEFAULTS["leiter_material"])
        self._label_entry(grid, 2, "strom", "Leiterstrom je Leiter", "A", DEFAULTS["strom"])
        electrical_combo(3, "schirm_material", "Schirmmaterial", ["Kupfer", "Aluminium", "Blei", "Stahl", "Edelstahl", "Benutzerdefiniert"], DEFAULTS["schirm_material"])
        electrical_combo(4, "schirm_erdung", "Schirmverschaltung", ["Beidseitig geerdet", "Einseitig geerdet", "Cross-Bonding", "Unbekannt"], DEFAULTS["schirm_erdung"])
        self._label_entry(grid, 5, "I_schirm", "Schirmstrom je Schirm", "A", DEFAULTS["I_schirm"])
        self._label_entry(grid, 6, "A_schirm", "Elektrischer Schirmquerschnitt", "mm²", DEFAULTS["A_schirm"])
        electrical_combo(7, "armierung_typ", "Armierung (thermisch vereinfacht)", ["Keine", "Stahldrähte", "Stahlband", "Aluminiumdrähte", "Sonstige"], DEFAULTS["armierung_typ"])
        electrical_combo(8, "armierung_material", "Armierungsmaterial", ["Stahl", "Aluminium", "Kupfer", "Edelstahl", "Benutzerdefiniert"], DEFAULTS["armierung_material"])
        self._label_entry(grid, 9, "I_arm", "Armierungsstrom", "A", DEFAULTS["I_arm"])
        self._label_entry(grid, 10, "A_arm", "Elektrisch wirksamer Armierungsquerschnitt", "mm²", DEFAULTS["A_arm"])
        self._label_entry(grid, 11, "P_iso", "Dielektrische Verluste je Kabel", "W/m", DEFAULTS["P_iso"])
        self._label_entry(grid, 12, "T_ref", "Referenztemperatur Widerstand", "°C", DEFAULTS["T_ref"])
        self._label_entry(grid, 13, "rho_el_custom", "ρ elektrisch benutzerdefiniert", "Ω·m", DEFAULTS["rho_el_custom"])
        self._label_entry(grid, 14, "alpha_el_custom", "α elektrisch benutzerdefiniert", "1/K", DEFAULTS["alpha_el_custom"])
        self._label_entry(grid, 15, "lambda_leiter", "λ Leiter thermisch", "W/(m·K)", DEFAULTS["lambda_leiter"])
        self._label_entry(grid, 16, "lambda_schirm", "λ Schirm thermisch", "W/(m·K)", DEFAULTS["lambda_schirm"])
        tk.Label(s, text=("Ohmsche Verluste: P' = I²·ρ(T)/A. Schirmstrom muss abhängig von Erdung/\n"
                          "Cross-Bonding und Netzgeometrie vorgegeben werden; die Auswahl allein bestimmt ihn nicht.\n"
                          "Dielektrische Verluste werden als W/m je Kabel eingegeben (Referenzwert 70 W/m³ entspricht hier ca. 0,321 W/m). Schirmverluste aus I²R; bei I_schirm = 0 entstehen keine Schirmverluste. Herstellerdaten bevorzugen."),
                 bg="#222222", fg="#bbbbbb", justify="left", anchor="w", wraplength=390).pack(fill="x", padx=8, pady=(2, 6))

        s = self._section("Thermische Materialparameter")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")
        fields = [
            ("lambda_iso", "λ Isolierung", "W/(m·K)"),
            ("lambda_mantel", "λ Mantel", "W/(m·K)"),
            ("lambda_luft", "λ Luftspalt", "W/(m·K)"),
            ("lambda_boden_feucht", "λ Boden feucht", "W/(m·K)"),
            ("lambda_boden_trocken", "λ Boden trocken", "W/(m·K)"),
        ]
        for r, (k, l, u) in enumerate(fields):
            self._label_entry(grid, r, k, l, u, DEFAULTS[k])

        s = self._section("Berechnungsart / Zeitbereich")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")
        self.mode = ttk.Combobox(grid, values=["Thermisch stabil", "Zeitabhängig"], state="readonly", width=15)
        self.mode.grid(row=0, column=1, sticky="w", pady=4)
        self.mode.current(0)
        tk.Label(grid, text="Berechnungsart", bg=BG, fg=FG).grid(row=0, column=0, sticky="w", padx=(10,5))
        self._label_entry(grid, 1, "dauer_h", "Berechnungsdauer", "h", DEFAULTS["dauer_h"])
        self._label_entry(grid, 2, "dt_s", "Zeitschritt", "s", DEFAULTS["dt_s"])
        self._label_entry(grid, 3, "temp_genauigkeit", "gewünschte Temperaturgenauigkeit", "K", DEFAULTS["temp_genauigkeit"])
        self._label_entry(grid, 4, "tol", "Konvergenzkriterium", "K", DEFAULTS["tol"])
        self._label_entry(grid, 5, "max_iter", "Max. Iterationen", "-", DEFAULTS["max_iter"])

        s = self._section("Thermische Speicherwerte (ρ / cp)")
        grid = tk.Frame(s, bg=BG); grid.pack(fill="x")
        fields = [
            ("rho_leiter", "Dichte Leiter", "kg/m³"),
            ("cp_leiter", "Wärmekapazität Leiter", "J/(kg·K)"),
            ("rho_iso", "Dichte Isolierung", "kg/m³"),
            ("cp_iso", "Wärmekapazität Isolierung", "J/(kg·K)"),
            ("rho_schirm", "Dichte Schirm", "kg/m³"),
            ("cp_schirm", "Wärmekapazität Schirm", "J/(kg·K)"),
            ("rho_mantel", "Dichte Mantel", "kg/m³"),
            ("cp_mantel", "Wärmekapazität Mantel", "J/(kg·K)"),
            ("rho_rohr", "Dichte Rohr", "kg/m³"),
            ("cp_rohr", "Wärmekapazität Rohr", "J/(kg·K)"),
            ("rho_boden", "Dichte Boden", "kg/m³"),
            ("cp_boden", "Wärmekapazität Boden", "J/(kg·K)"),
            ("rho_luft", "Dichte Luftspalt", "kg/m³"),
            ("cp_luft", "Wärmekapazität Luftspalt", "J/(kg·K)"),
        ]
        for r, (k, l, u) in enumerate(fields):
            self._label_entry(grid, r, k, l, u, DEFAULTS[k])

        self.status = tk.Label(inner, text="Berechnung bereit", bg=BG, fg=FG, anchor="w")
        self.status.pack(fill="x", padx=10, pady=4)
        self.progress = ttk.Progressbar(inner, mode="determinate")
        self.progress.pack(fill="x", padx=10, pady=4)

        bf = tk.Frame(inner, bg=BG)
        bf.pack(fill="x", padx=10, pady=8)
        self.run_btn = tk.Button(bf, text="Berechnung", command=self.start, bg=BTN, fg="black")
        self.run_btn.pack(fill="x", pady=2)
        self.cancel_btn = tk.Button(bf, text="Abbrechen", command=self.cancel, state="disabled", bg=BTN, fg="black")
        self.cancel_btn.pack(fill="x", pady=2)

    def _build_results(self):
        self.fig = Figure(figsize=(13, 8), dpi=100, facecolor="#111111")
        gs = self.fig.add_gridspec(2, 2, height_ratios=[1.35, 1.0], hspace=0.34, wspace=0.24)
        self.ax_map = self.fig.add_subplot(gs[0, :])
        self.ax_bar = self.fig.add_subplot(gs[1, 0])
        self.ax_zoom = self.fig.add_subplot(gs[1, 1])
        self._style_axes()
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.right)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        self.info = tk.Text(self.right, height=14, bg="#111111", fg=FG,
                            insertbackground=FG, relief="flat", font=("Consolas", 9))
        self.info.pack(fill="x", padx=10, pady=(0, 8))

    def _style_axes(self):
        for ax in (self.ax_map, self.ax_bar, self.ax_zoom):
            ax.set_facecolor("#111111")
            ax.tick_params(colors=FG)
            for sp in ax.spines.values():
                sp.set_color("#444444")

    def _snapshot(self):
        # Immer vollständigen Parametersatz erzeugen. Dadurch können
        # auch ältere/angepasste Eingabemasken keinen KeyError erzeugen.
        p = dict(DEFAULTS)
        for k, e in self.entries.items():
            p[k] = num(e, DEFAULTS.get(k, 0.0))
        p["buendel_abstaende"] = self.gap_entry.get().strip() if hasattr(self, "gap_entry") else ""

        # Pflichtparameter immer aus DEFAULTS uebernehmen, falls eine
        # Eingabemaske aus einer aelteren Version einzelne Felder nicht hat.
        for k, v in DEFAULTS.items():
            if k not in p:
                p[k] = v
        for k, cb in getattr(self, "bc_vars", {}).items():
            p[k] = cb.get() or DEFAULTS[k]
        for k, cb in getattr(self, "select_vars", {}).items():
            if k == "leiter_profil":
                p[k] = cb.get() or "Aktuelle Werte (Vorauswahl)"
                continue
            value = cb.get() or DEFAULTS[k]
            if k == "dreieck_spitze":
                p[k] = "Oben" if value.startswith("1 Leiter oben") else "Unten"
            else:
                p[k] = value
        p["max_iter"] = max(1, int(round(p.get("max_iter", DEFAULTS["max_iter"]))))
        p["tol"] = max(float(p.get("tol", DEFAULTS["tol"])), 1e-9)
        return p

    def start(self):
        if self.running:
            return
        try:
            p = self._snapshot()
            if p["tol"] <= 0:
                raise ValueError("Konvergenzkriterium muss > 0 sein.")
            if p["max_iter"] <= 0:
                raise ValueError("Max. Iterationen muss > 0 sein.")
        except Exception as exc:
            messagebox.showerror("Eingabe", str(exc))
            return

        selected_mode = self.mode.get()
        if selected_mode not in ("Thermisch stabil", "Zeitabhängig"):
            messagebox.showerror("Berechnungsart", "Bitte eine gültige Berechnungsart auswählen.")
            return

        p["_mode"] = selected_mode
        self.running = True
        self.cancel_event.clear()
        self.run_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        if selected_mode == "Zeitabhängig":
            n_steps = max(1, int(math.ceil(float(p["dauer_h"]) * 3600.0 / max(float(p["dt_s"]), 1e-6))))
            self.progress["maximum"] = n_steps
        else:
            self.progress["maximum"] = p["max_iter"]
        self.progress["value"] = 0
        self.status.config(text=f"{selected_mode}: Berechnung läuft ...")

        th = threading.Thread(target=self._worker, args=(p,), daemon=True)
        th.start()

    def cancel(self):
        if self.running:
            self.cancel_event.set()
            self.status.config(text="Abbruch wird ausgeführt ...")

    def _worker(self, p):
        t0 = time.perf_counter()
        try:
            solver = solve_transient if p.get("_mode") == "Zeitabhängig" else solve_stationary
            result = solver(
                p,
                progress_cb=lambda i, m, t, d: self.parent.after(
                    0, self._progress, i, m, t, d
                ),
                live_cb=lambda img, tc, msg: self.parent.after(
                    0, self._live_update, img, tc, msg
                ),
                cancel_event=self.cancel_event,
            )
            result["runtime"] = time.perf_counter() - t0
            self.parent.after(0, self._finished, result)
        except Exception as exc:
            self.parent.after(0, self._error, str(exc))

    def _progress(self, i, m, t, d):
        if not self.running:
            return
        self.progress["value"] = i
        self.status.config(text=f"Iteration {i}/{m} | Tmax = {t:.2f} °C | ΔT = {d:.5f} K")

    def _live_update(self, img, tcond, msg):
        """Laufende Darstellung während des Solvers."""
        if not self.running:
            return
        if img is None:
            self.status.config(text=msg)
            return
        try:
            self.ax_map.clear()
            self.ax_bar.clear()
            self._style_axes()
            # Der Solver liefert das tatsächlich verwendete Live-Raster mit.
            if isinstance(img, tuple):
                self.live_x, self.live_y, img = img
            XX, YY = np.meshgrid(self.live_x, self.live_y)
            im = self.ax_map.pcolormesh(XX, YY, img, shading="auto", cmap="turbo")
            self.ax_map.axhline(0, color="black", linewidth=1.2)
            self.ax_map.set_title("Live-Berechnung – " + msg, color=FG)
            self.ax_map.set_xlabel("x [m]", color=FG)
            self.ax_map.set_ylabel("Tiefe [m]", color=FG)
            if tcond is not None:
                self.ax_bar.bar(np.arange(len(tcond)), tcond)
                self.ax_bar.set_xticks(np.arange(len(tcond)))
                self.ax_bar.set_xticklabels([f"L{i+1}" for i in range(len(tcond))], fontsize=7)
                self.ax_bar.set_ylabel("Leitertemperatur [°C]")
                self.ax_bar.set_title("Live: Leitertemperaturen", color=FG)
                self.ax_bar.grid(axis="y", alpha=0.2)
            self.canvas.draw_idle()
            self.status.config(text=msg)
        except Exception:
            pass

    def _error(self, msg):
        self.running = False
        self.run_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.status.config(text="Fehler")
        messagebox.showerror("Thermische Berechnung", msg)

    def _finished(self, r):
        self.running = False
        self.result = r
        self.run_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.progress["value"] = r["iterations"]

        state = "KONVERGIERT" if r["converged"] else "MAX. ITERATIONEN"
        mesh_info = f" | {r.get('mesh_node_count', 0):,} Knoten / {r.get('mesh_element_count', 0):,} Dreiecke" if r.get("mesh_type") else ""
        self.status.config(text=f"Berechnung abgeschlossen – {state}{mesh_info}")

        # Vorherige Colorbar-Achse entfernen, sonst entsteht bei jeder
        # Berechnung eine zusätzliche Temperaturfarbskala rechts.
        if self.result_colorbar is not None:
            try:
                self.result_colorbar.remove()
            except Exception:
                pass
            self.result_colorbar = None
        self.ax_map.clear()
        self.ax_bar.clear()
        self.ax_zoom.clear()
        self._style_axes()
        self.live_x = None
        self.live_y = None

        if r.get("mesh_points") is not None and r.get("mesh_triangles") is not None:
            mp = r["mesh_points"]
            mt = r["mesh_triangles"]
            im = self.ax_map.tripcolor(mp[:, 0], mp[:, 1], mt, r["T_nodes"], shading="gouraud", cmap="turbo")
            # Elementkanten dezent sichtbar machen, damit die lokale Netzfeinheit prüfbar bleibt.
            self.ax_map.triplot(mp[:, 0], mp[:, 1], mt, color="black", linewidth=0.12, alpha=0.22)
            try:
                self.ax_map.tricontour(mp[:, 0], mp[:, 1], mt, r["T_nodes"], levels=15, colors="white", linewidths=0.25, alpha=0.35)
            except Exception:
                pass
        else:
            X, Y = np.meshgrid(r["x"], r["y"])
            im = self.ax_map.pcolormesh(X, Y, r["T"], shading="auto", cmap="turbo")
            self.ax_map.contour(X, Y, r["T"], levels=15, colors="white", linewidths=0.25, alpha=0.35)
        for px, py in r["positions"]:
            self.ax_map.plot(px, py, "o", ms=5, mec="black", mfc="red")
        self.ax_map.axhline(0, color="black", linewidth=1.5)
        self.ax_map.text(r["x"][0] + 0.2, -0.15, "Erdoberfläche", color="white", fontweight="bold")
        if r.get("mode") == "Zeitabhängig":
            self.ax_map.set_title(f"Zeitabhängiger Zustand – t = {r['duration_s']/3600.0:.2f} h – Tmax = {r['Tmax']:.2f} °C", color=FG)
        else:
            self.ax_map.set_title(f"Thermisch stabiler Zustand – Tmax = {r['Tmax']:.2f} °C", color=FG)
        self.ax_map.set_xlabel("x [m]", color=FG)
        self.ax_map.set_ylabel("Tiefe [m]", color=FG)
        self.result_colorbar = self.fig.colorbar(im, ax=self.ax_map, fraction=0.02, pad=0.01, label="Temperatur [°C]")

        if r.get("mode") == "Zeitabhängig":
            th = r["time_history"] / 3600.0
            self.ax_bar.plot(th, r["Tmean_history"], linewidth=2.0, label="Mittelwert Leiter")
            self.ax_bar.plot(th, r["history"], linewidth=2.0, label="Tmax Leiter")
            self.ax_bar.set_xlabel("Zeit [h]")
            self.ax_bar.set_ylabel("Temperatur [°C]")
            self.ax_bar.set_title("Temperaturverlauf während der Simulation", color=FG)
            self.ax_bar.legend()
            self.ax_bar.grid(True, alpha=0.2)
        else:
            self.ax_bar.bar(np.arange(len(r["bundle_Tmax"])), r["bundle_Tmax"])
            self.ax_bar.set_xticks(np.arange(len(r["bundle_Tmax"])), [f"B{i+1}" for i in range(len(r["bundle_Tmax"]))])
            self.ax_bar.set_ylabel("Tmax [°C]")
            self.ax_bar.set_title("Maximale Leitertemperatur je 3er-Bündel", color=FG)
            self.ax_bar.grid(axis="y", alpha=0.2)

        # Zoom auf das heißeste Bündel: gleiche Turbo-Farbskala wie die Gesamtansicht,
        # aber lokal auf die Umgebung des Bündels begrenzt.
        try:
            bundle_tmax = np.asarray(r.get("bundle_Tmax", []), dtype=float)
            hottest = int(np.argmax(bundle_tmax)) if len(bundle_tmax) else 0
            bundle_ids = r.get("bundles", [])
            cable_positions = np.asarray(r.get("positions", []), dtype=float)
            hottest_ids = np.asarray(bundle_ids[hottest], dtype=int) if len(bundle_ids) > hottest else np.arange(len(cable_positions))
            local_xy = cable_positions[hottest_ids]
            if len(local_xy):
                cx = float(np.mean(local_xy[:, 0])); cy = float(np.mean(local_xy[:, 1]))
                rad = max(float(pval) for pval in [0.35, 1.8*float(np.max(np.linalg.norm(local_xy-[cx,cy], axis=1))) + 0.22])
                if r.get("mesh_points") is not None and r.get("mesh_triangles") is not None:
                    mp = r["mesh_points"]; mt = r["mesh_triangles"]
                    # Nur Dreiecke, deren Mittelpunkt im lokalen Zoomfenster liegt.
                    tri_cent = mp[mt].mean(axis=1)
                    keep = (np.abs(tri_cent[:,0]-cx) <= rad) & (np.abs(tri_cent[:,1]-cy) <= rad)
                    if np.any(keep):
                        used = np.unique(mt[keep]); remap = np.full(len(mp), -1, dtype=int); remap[used] = np.arange(len(used))
                        zoom_tri = remap[mt[keep]]
                        zim = self.ax_zoom.tripcolor(mp[used,0], mp[used,1], zoom_tri, r["T_nodes"][used], shading="gouraud", cmap="turbo", vmin=float(np.nanmin(r["T_nodes"])), vmax=float(np.nanmax(r["T_nodes"])))
                        self.ax_zoom.triplot(mp[used,0], mp[used,1], zoom_tri, color="black", linewidth=0.25, alpha=0.3)
                        try:
                            self.ax_zoom.tricontour(mp[used,0], mp[used,1], zoom_tri, r["T_nodes"][used], levels=12, colors="white", linewidths=0.35, alpha=0.5)
                        except Exception: pass
                    else:
                        self.ax_zoom.text(0.5,0.5,"Kein lokales Netz verfügbar",transform=self.ax_zoom.transAxes,ha="center",color=FG)
                for px, py in local_xy:
                    self.ax_zoom.plot(px, py, "o", ms=5, mec="black", mfc="red")
                self.ax_zoom.set_xlim(cx-rad,cx+rad); self.ax_zoom.set_ylim(cy-rad,cy+rad); self.ax_zoom.set_aspect("equal", adjustable="box")
                self.ax_zoom.set_title(f"Detailansicht heißestes Bündel B{hottest+1}", color=FG)
                self.ax_zoom.set_xlabel("x [m]"); self.ax_zoom.set_ylabel("Tiefe [m]")
            else:
                self.ax_zoom.text(0.5,0.5,"Keine Bündelpositionen",transform=self.ax_zoom.transAxes,ha="center",color=FG)
        except Exception as exc:
            self.ax_zoom.text(0.5,0.5,f"Zoom nicht verfügbar: {exc}",transform=self.ax_zoom.transAxes,ha="center",color=FG,wrap=True)

        self.canvas.draw_idle()

        balance_pct = 100.0 * r["balance_error"] / max(abs(r["P_total"]), 1e-12)
        heading = "ZEITABHÄNGIGE SIMULATION" if r.get("mode") == "Zeitabhängig" else "THERMISCH STABILER ZUSTAND"
        lines = [
            heading,
            "=============================================",
            f"Status                 : {state}",
            f"Iterationen            : {r['iterations']}",
            f"Letzte Änderung       : {r['last_delta']:.5f} K",
            f"Rechenzeit             : {r['runtime']:.2f} s",
        ]
        if r.get("mode") == "Zeitabhängig":
            lines += [
                f"Simulationszeit        : {r.get('duration_s', 0.0)/3600.0:.2f} h",
                f"Zeitschritt             : {r.get('dt', 0.0):.2f} s",
                f"stationär angenähert    : {'Ja' if r.get('steady_reached') else 'Nein'}",
            ]
        lines += [
            "",
            f"Randbedingung Oberfläche: {r.get('bc_ober', 'Konvektion')}",
            f"h Oberfläche            : {r.get('h_ober', 0.0):.2f} W/(m²·K)",
            f"T Umgebung             : {r.get('T_umgebung', 0.0):.2f} °C",
            f"Strahlung               : {r.get('strahlung_aktiv', 'Nein')}",
            f"Emissionsgrad ε         : {r.get('epsilon_ober', 0.0):.3f}",
            f"T Strahlung             : {r.get('T_strahlung', 0.0):.2f} °C",
            f"Seitenrand              : {r.get('bc_seite', 'Temperatur fest')}",
            f"Unterer Rand            : {r.get('bc_unten', 'Temperatur fest')}",
            "",
            f"Max. Leitertemperatur : {r['Tmax']:.2f} °C",
            f"Mittlere Leitertemp.  : {r['Tmean']:.2f} °C",
            f"Min. Leitertemperatur : {r['Tmin']:.2f} °C",
            f"Max. Oberflächentemp.  : {r.get('T_surface_max', 0.0):.2f} °C",
            f"Mittel Oberflächentemp.: {r.get('T_surface_mean', 0.0):.2f} °C",
            f"Min. Oberflächentemp.  : {r.get('T_surface_min', 0.0):.2f} °C",
            "",
            "WÄRMELEISTUNG PRO METER",
            "---------------------------------------------",
            f"Referenz 20 °C        : {r['P_ref']:.1f} W/m",
            f"temperaturgekoppelt   : {r['P_total']:.1f} W/m",
            "",
            "WÄRMEBILANZ",
            "---------------------------------------------",
            f"nach oben Oberfläche  : {r['q_top']:.1f} W/m",
            f"nach unten            : {r['q_bottom']:.1f} W/m",
            f"nach links            : {r['q_left']:.1f} W/m",
            f"nach rechts           : {r['q_right']:.1f} W/m",
            f"Oberfläche Konvektion : {r.get('q_conv_surface', 0.0):.1f} W/m",
            f"Oberfläche Strahlung   : {r.get('q_rad_surface', 0.0):.1f} W/m",
            f"Summe Abfuhr          : {r['q_out']:.1f} W/m",
            f"Wärmespeicherung dU/dt: {r.get('storage_power', 0.0):.1f} W/m",
            f"Bilanzfehler          : {r['balance_error']:.1f} W/m ({balance_pct:.2f} %)",
            "",
            "LEITERTEMPERATUREN",
            "---------------------------------------------",
        ]
        txt = "\n".join(lines) + "\n"
        for i, temp in enumerate(r["Tcond"], 1):
            txt += f"Leiter {i:02d}              : {temp:.2f} °C\n"
        self.info.delete("1.0", tk.END)
        self.info.insert("1.0", txt)
        self._open_result_window(r, txt)


    def _open_result_window(self, r, info_text):
        """Öffnet die fertige Darstellung in einem eigenen speicherbaren Fenster."""
        try:
            if self.result_window is not None and self.result_window.winfo_exists():
                self.result_window.destroy()
        except Exception:
            pass

        win = tk.Toplevel(self.parent)
        self.result_window = win
        win.title("Thermische Kabelberechnung – Ergebnis / Speichern")
        win.geometry("1500x950")
        win.configure(bg="#111111")

        fig = Figure(figsize=(15, 9), dpi=100, facecolor="#111111")
        gs = fig.add_gridspec(2, 2, height_ratios=[1.35, 1.0], hspace=0.34, wspace=0.24)
        ax_map = fig.add_subplot(gs[0, :])
        ax_bottom = fig.add_subplot(gs[1, 0])
        ax_zoom = fig.add_subplot(gs[1, 1])
        for ax in (ax_map, ax_bottom, ax_zoom):
            ax.set_facecolor("#111111")
            ax.tick_params(colors=FG)
            for sp in ax.spines.values():
                sp.set_color("#444444")

        if r.get("mesh_points") is not None and r.get("mesh_triangles") is not None:
            mp = r["mesh_points"]
            mt = r["mesh_triangles"]
            im = ax_map.tripcolor(mp[:, 0], mp[:, 1], mt, r["T_nodes"], shading="gouraud", cmap="turbo")
            ax_map.triplot(mp[:, 0], mp[:, 1], mt, color="black", linewidth=0.12, alpha=0.22)
            try:
                ax_map.tricontour(mp[:, 0], mp[:, 1], mt, r["T_nodes"], levels=15, colors="white", linewidths=0.25, alpha=0.35)
            except Exception:
                pass
        else:
            X, Y = np.meshgrid(r["x"], r["y"])
            im = ax_map.pcolormesh(X, Y, r["T"], shading="auto", cmap="turbo")
            ax_map.contour(X, Y, r["T"], levels=15, colors="white", linewidths=0.25, alpha=0.35)
        for px, py in r["positions"]:
            ax_map.plot(px, py, "o", ms=5, mec="black", mfc="red")
        ax_map.axhline(0, color="black", linewidth=1.5)
        ax_map.text(r["x"][0] + 0.2, -0.15, "Erdoberfläche", color="white", fontweight="bold")
        if r.get("mode") == "Zeitabhängig":
            ax_map.set_title(f"Zeitabhängiger Zustand – t = {r['duration_s']/3600.0:.2f} h – Tmax = {r['Tmax']:.2f} °C", color=FG)
        else:
            ax_map.set_title(f"Thermisch stabiler Zustand – Tmax = {r['Tmax']:.2f} °C", color=FG)
        ax_map.set_xlabel("x [m]", color=FG)
        ax_map.set_ylabel("Tiefe [m]", color=FG)
        cb = fig.colorbar(im, ax=ax_map, fraction=0.02, pad=0.01)
        cb.set_label("Temperatur [°C]")

        if r.get("mode") == "Zeitabhängig":
            th = r["time_history"] / 3600.0
            ax_bottom.plot(th, r["Tmean_history"], linewidth=2.0, label="Mittelwert Leiter")
            ax_bottom.plot(th, r["history"], linewidth=2.0, label="Tmax Leiter")
            ax_bottom.set_xlabel("Zeit [h]")
            ax_bottom.set_ylabel("Temperatur [°C]")
            ax_bottom.set_title("Temperaturverlauf", color=FG)
            ax_bottom.legend()
            ax_bottom.grid(True, alpha=0.2)
        else:
            ax_bottom.bar(np.arange(len(r["bundle_Tmax"])), r["bundle_Tmax"])
            ax_bottom.set_xticks(np.arange(len(r["bundle_Tmax"])), [f"B{i+1}" for i in range(len(r["bundle_Tmax"]))])
            ax_bottom.set_ylabel("Tmax [°C]")
            ax_bottom.set_title("Maximale Leitertemperatur je Bündel", color=FG)
            ax_bottom.grid(axis="y", alpha=0.2)

        # Gleiche lokale FEM-Detailansicht im separaten Ergebnisfenster.
        try:
            btemps = np.asarray(r.get("bundle_Tmax", []), dtype=float)
            hi = int(np.argmax(btemps)) if len(btemps) else 0
            bnds = r.get("bundles", [])
            pos = np.asarray(r.get("positions", []), dtype=float)
            ids = np.asarray(bnds[hi], dtype=int) if len(bnds) > hi else np.arange(len(pos))
            loc = pos[ids]
            if len(loc) and r.get("mesh_points") is not None:
                cx, cy = np.mean(loc, axis=0)
                rad = max(0.35, 1.8*float(np.max(np.linalg.norm(loc-[cx,cy], axis=1)))+0.22)
                mp = r["mesh_points"]; mt = r["mesh_triangles"]; tc = mp[mt].mean(axis=1)
                keep = (np.abs(tc[:,0]-cx)<=rad)&(np.abs(tc[:,1]-cy)<=rad)
                if np.any(keep):
                    used=np.unique(mt[keep]); remap=np.full(len(mp),-1,dtype=int); remap[used]=np.arange(len(used)); ztri=remap[mt[keep]]
                    ax_zoom.tripcolor(mp[used,0],mp[used,1],ztri,r["T_nodes"][used],shading="gouraud",cmap="turbo",vmin=float(np.nanmin(r["T_nodes"])),vmax=float(np.nanmax(r["T_nodes"])))
                    ax_zoom.triplot(mp[used,0],mp[used,1],ztri,color="black",linewidth=0.25,alpha=0.3)
                for px,py in loc: ax_zoom.plot(px,py,"o",ms=5,mec="black",mfc="red")
                ax_zoom.set_xlim(cx-rad,cx+rad); ax_zoom.set_ylim(cy-rad,cy+rad); ax_zoom.set_aspect("equal",adjustable="box")
                ax_zoom.set_title(f"Detailansicht heißestes Bündel B{hi+1}",color=FG)
                ax_zoom.set_xlabel("x [m]"); ax_zoom.set_ylabel("Tiefe [m]")
            else: ax_zoom.text(0.5,0.5,"Keine Detailansicht verfügbar",transform=ax_zoom.transAxes,ha="center",color=FG)
        except Exception as exc:
            ax_zoom.text(0.5,0.5,f"Zoom nicht verfügbar: {exc}",transform=ax_zoom.transAxes,ha="center",color=FG,wrap=True)

        canvas = FigureCanvasTkAgg(fig, master=win)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
        toolbar = NavigationToolbar2Tk(canvas, win, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side="bottom", fill="x")

        info = tk.Text(win, height=13, bg="#111111", fg=FG, insertbackground=FG, relief="flat", font=("Consolas", 9))
        info.pack(side="bottom", fill="x", padx=10, pady=5)
        info.insert("1.0", info_text)
        info.config(state="disabled")
        win.update_idletasks()
        win.lift()


# ------------------------------------------------------------
# Integrationsfunktion fuer GPProfil.py
# ------------------------------------------------------------
def create_thermische_kabelberechnung(tab_thermik):
    """Kompatibilitaet mit GPProfil.py."""
    return create_thermik_tab(tab_thermik)


def create_thermik_tab(tab_thermik):
    """Erzeugt die Thermik-Oberflaeche im bereits vorhandenen Tab."""
    return ThermikTab(tab_thermik)


# Alternative Namen fuer bestehende Integrationen.
def create_tab(tab_thermik):
    return create_thermik_tab(tab_thermik)


def build_thermik_tab(tab_thermik):
    return create_thermik_tab(tab_thermik)


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Thermische Kabelberechnung")
    root.geometry("1600x950")
    root.configure(bg=BG)
    create_thermik_tab(root)
    root.mainloop()
