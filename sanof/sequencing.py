"""Urutan potong dan lintasan perpindahan kepala laser (Lapisan 2).

Aturan:
* Kontur dalam (lubang) dipotong sebelum kontur luar komponen yang sama, agar
  komponen tidak bergeser sebelum lubangnya selesai.
* Urutan antarkomponen: nearest neighbour dari titik asal mesin, diperbaiki
  dengan 2-opt.
* Titik masuk setiap kontur adalah verteks yang paling dekat dengan posisi
  kepala laser saat itu; karena kontur tertutup, titik keluar = titik masuk.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .nesting import Layout


@dataclass
class CutStep:
    sheet: int
    placement: int  # indeks pada layout.placements
    is_hole: bool
    ring: np.ndarray  # koordinat kontur, dimulai dari titik masuk
    travel_from: np.ndarray  # posisi kepala sebelum kontur ini


@dataclass
class CutPlan:
    steps: list[CutStep]
    cut_length: float  # L_c (mm)
    travel_length: float  # L_t (mm)
    n_pierce: int

    def per_sheet(self):
        out = {}
        for st in self.steps:
            out.setdefault(st.sheet, []).append(st)
        return out


def _rings_of(poly):
    holes = [np.asarray(r.coords)[:-1] for r in poly.interiors]
    outer = np.asarray(poly.exterior.coords)[:-1]
    return holes, outer


def _rotate_to_nearest(ring: np.ndarray, pos: np.ndarray) -> np.ndarray:
    k = int(np.argmin(np.sum((ring - pos) ** 2, axis=1)))
    r = np.vstack([ring[k:], ring[:k]])
    return np.vstack([r, r[:1]])  # tutup kembali ke titik masuk


def _ring_len(r: np.ndarray) -> float:
    return float(np.sum(np.linalg.norm(np.diff(r, axis=0), axis=1)))


def _order_parts(centers: np.ndarray, origin: np.ndarray) -> list[int]:
    n = len(centers)
    if n == 0:
        return []
    left = set(range(n))
    pos = origin
    order = []
    while left:
        j = min(left, key=lambda i: float(np.sum((centers[i] - pos) ** 2)))
        order.append(j)
        left.remove(j)
        pos = centers[j]
    return _two_opt(order, centers, origin)


def _two_opt(order, pts, origin, max_iter=50):
    if len(order) < 4:
        return order
    def d(a, b):
        return float(np.hypot(*(a - b)))

    best = list(order)
    improved, it = True, 0
    while improved and it < max_iter:
        improved = False
        it += 1
        for i in range(0, len(best) - 1):
            for j in range(i + 1, len(best)):
                a = origin if i == 0 else pts[best[i - 1]]
                b, c = pts[best[i]], pts[best[j]]
                e = pts[best[j + 1]] if j + 1 < len(best) else None
                old = d(a, b) + (d(c, e) if e is not None else 0)
                new = d(a, c) + (d(b, e) if e is not None else 0)
                if new + 1e-6 < old:
                    best[i:j + 1] = best[i:j + 1][::-1]
                    improved = True
    return best


def plan_cuts(layout: Layout, origin=(0.0, 0.0), return_home: bool = True) -> CutPlan:
    """Menyusun urutan potong per lembar dan menghitung L_c, L_t, n_pierce."""
    origin = np.asarray(origin, float)
    steps: list[CutStep] = []
    lc = lt = 0.0
    npierce = 0
    for si in range(layout.n_sheets):
        idx = [k for k, p in enumerate(layout.placements) if p.sheet == si]
        centers = np.array([np.asarray(layout.placements[k].polygon.centroid.coords[0]) for k in idx]) \
            if idx else np.empty((0, 2))
        order = _order_parts(centers, origin)
        pos = origin.copy()
        for o in order:
            k = idx[o]
            holes, outer = _rings_of(layout.placements[k].polygon)
            # lubang: urutkan nearest neighbour di dalam komponen
            hole_left = list(range(len(holes)))
            seq = []
            p = pos
            while hole_left:
                j = min(hole_left, key=lambda h: float(np.min(np.sum((holes[h] - p) ** 2, axis=1))))
                hole_left.remove(j)
                r = _rotate_to_nearest(holes[j], p)
                seq.append((True, r))
                p = r[0]
            seq.append((False, _rotate_to_nearest(outer, p)))
            for is_hole, r in seq:
                lt += float(np.hypot(*(r[0] - pos)))
                steps.append(CutStep(si, k, is_hole, r, pos.copy()))
                lc += _ring_len(r)
                npierce += 1
                pos = r[0]
        if return_home and order:
            lt += float(np.hypot(*(pos - origin)))
    return CutPlan(steps, lc, lt, npierce)
