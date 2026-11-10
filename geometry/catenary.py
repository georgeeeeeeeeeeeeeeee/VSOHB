# geometry/catenary.py
import numpy as np

def catenary_xz(p1, p2, a, n=80):
    """
    Berechnet eine Kettenlinie zwischen zwei Punkten p1, p2
    im X-Z-Schnitt (lokales Koordinatensystem).
    """

    dx = np.linalg.norm(p2[:2] - p1[:2])
    x0 = dx / 2
    z1, z2 = p1[2], p2[2]

    for _ in range(15):
        f = a * (np.cosh((dx - x0) / a) - np.cosh(x0 / a)) - (z2 - z1)
        df = -np.sinh((dx - x0) / a) + np.sinh(x0 / a)
        if abs(df) < 1e-10:
            break
        x0 -= f / df

    y0 = z1 - a * np.cosh(x0 / a)
    xs = np.linspace(0, dx, n)
    zs = a * np.cosh((xs - x0) / a) + y0

    return xs, zs
