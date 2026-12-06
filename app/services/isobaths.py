"""Extraction d'isobathes côté serveur — marching squares vectorisé (numpy).

Portage serveur de l'algorithme du frontend : pour chaque seuil de profondeur,
on extrait les segments de la ligne de niveau sur la grille bathymétrique.
Beaucoup plus rapide que le JS main-thread pour les grandes grilles
(interpolation vectorisée sur les 4 arêtes de chaque cellule).
"""
import numpy as np

# Table des cas marching squares : index 4 bits (tl, tr, br, bl) -> paires d'arêtes.
# Arêtes : 0 = haut, 1 = droite, 2 = bas, 3 = gauche
_CASES: dict[int, list[tuple[int, int]]] = {
    1: [(3, 2)], 2: [(2, 1)], 3: [(3, 1)], 4: [(0, 1)],
    5: [(3, 0), (2, 1)], 6: [(0, 2)], 7: [(3, 0)],
    8: [(3, 0)], 9: [(0, 2)], 10: [(3, 2), (0, 1)],
    11: [(0, 1)], 12: [(3, 1)], 13: [(2, 1)], 14: [(3, 2)],
}


def marching_squares(la: np.ndarray, lo: np.ndarray, grid: np.ndarray,
                     threshold: float) -> list[list[list[float]]]:
    """Retourne une liste de segments [[lat1, lon1], [lat2, lon2]] pour un seuil donné."""
    nr, nc = grid.shape
    if nr < 2 or nc < 2:
        return []

    z = grid
    inside = np.where(np.isnan(z), False, z >= threshold)

    tl = inside[:-1, :-1]
    tr = inside[:-1, 1:]
    br = inside[1:, 1:]
    bl = inside[1:, :-1]

    # Cellules touchant une valeur NaN -> ignorées (terre / trous de données)
    valid = ~(np.isnan(z[:-1, :-1]) | np.isnan(z[:-1, 1:]) |
              np.isnan(z[1:, 1:]) | np.isnan(z[1:, :-1]))

    case = (tl.astype(np.uint8) << 3) | (tr.astype(np.uint8) << 2) \
        | (br.astype(np.uint8) << 1) | bl.astype(np.uint8)
    case = np.where(valid, case, 0)

    rows, cols = np.nonzero((case > 0) & (case < 15))
    if rows.size == 0:
        return []

    ztl = z[rows, cols]
    ztr = z[rows, cols + 1]
    zbr = z[rows + 1, cols + 1]
    zbl = z[rows + 1, cols]

    la_t, la_b = la[rows], la[rows + 1]
    lo_l, lo_r = lo[cols], lo[cols + 1]

    def _interp(v1, v2):
        d = v2 - v1
        t = np.where(np.abs(d) < 1e-12, 0.5, (threshold - v1) / np.where(d == 0, 1, d))
        return np.clip(t, 0.0, 1.0)

    # Points d'intersection sur chaque arête (lat, lon)
    t_top = _interp(ztl, ztr)
    t_right = _interp(ztr, zbr)
    t_bottom = _interp(zbl, zbr)
    t_left = _interp(ztl, zbl)

    edge_pts = {
        0: (la_t, lo_l + t_top * (lo_r - lo_l)),
        1: (la_t + t_right * (la_b - la_t), lo_r),
        2: (la_b, lo_l + t_bottom * (lo_r - lo_l)),
        3: (la_t + t_left * (la_b - la_t), lo_l),
    }

    segments: list[list[list[float]]] = []
    cases_arr = case[rows, cols]
    for c in np.unique(cases_arr):
        pairs = _CASES.get(int(c))
        if not pairs:
            continue
        mask = cases_arr == c
        for e1, e2 in pairs:
            lat1, lon1 = edge_pts[e1][0][mask], edge_pts[e1][1][mask]
            lat2, lon2 = edge_pts[e2][0][mask], edge_pts[e2][1][mask]
            segments.extend(
                [[float(a1), float(o1)], [float(a2), float(o2)]]
                for a1, o1, a2, o2 in zip(lat1, lon1, lat2, lon2, strict=False)
            )
    return segments


def compute_isobaths(la: list[float], lo: list[float], flat: list[float],
                     nr: int, nc: int, thresholds: list[float]) -> dict:
    la_arr = np.asarray(la, dtype=np.float64)
    lo_arr = np.asarray(lo, dtype=np.float64)
    grid = np.asarray(flat, dtype=np.float64).reshape(nr, nc)

    return {
        "isobaths": [
            {"depth": float(th), "segments": marching_squares(la_arr, lo_arr, grid, th)}
            for th in thresholds
        ]
    }
