"""Pembangkit tata letak berbasis sparrow (Lapisan 1, metode lanjutan).

sparrow (Gardeyn, Vanden Berghe & Wauters, 2025) adalah algoritma strip packing
untuk bentuk tidak beraturan yang memegang hasil terbaik pada benchmark ESICUP.
SANOF memanggilnya melalui paket Python ``spyrrow``. Setiap seed menghasilkan satu
tata letak; beberapa seed memberi beberapa alternatif untuk dievaluasi SANOF.

Lebar strip = lebar lembar dikurangi dua kali margin. Komponen dipadatkan ke
ujung kiri lembar sehingga sisa lembar berada di kanan (dan di atas). Lubang
komponen tidak dipakai untuk menampung komponen lain.
"""
from __future__ import annotations

import time

from shapely import affinity
from shapely.geometry import Polygon

from .geometry import Part, Sheet
from .nesting import Layout, Placement


def available() -> bool:
    try:
        import spyrrow  # noqa: F401
        return True
    except Exception:
        return False


def _outer(poly: Polygon) -> list[tuple[float, float]]:
    pts = list(poly.exterior.coords)[:-1]
    if not Polygon(pts).exterior.is_ccw:
        pts = pts[::-1]
    return pts


def generate(parts: list[Part], sheet: Sheet, spacing: float, rotations, n_runs: int = 4,
             time_per_run: int = 30, seed: int = 1, progress=None, log=None) -> list[Layout]:
    import spyrrow

    items = []
    for i, p in enumerate(parts):
        rot = p.allowed_rotations if p.allowed_rotations is not None else rotations
        items.append(spyrrow.Item(str(i), _outer(p.polygon), demand=int(p.quantity),
                                  allowed_orientations=[float(r) for r in rot]))
    strip_h = sheet.height - 2 * sheet.margin
    inst = spyrrow.StripPackingInstance("sanof", strip_height=float(strip_h), items=items)
    layouts = []
    t0 = time.perf_counter()
    for k in range(n_runs):
        cfg = spyrrow.StripPackingConfig(min_items_separation=float(spacing) if spacing > 0 else None,
                                         total_computation_time=int(max(time_per_run, 2)), seed=int(seed + k))
        sol = inst.solve(cfg)
        if sol.width > sheet.width - 2 * sheet.margin + 1e-6:
            if log:
                log(f"Sparrow seed {seed + k}: panjang {sol.width:.0f} mm melebihi lembar, dilewati")
            continue
        placements, count = [], {}
        for pi in sol.placed_items:
            j = int(pi.id)
            g = affinity.rotate(parts[j].polygon, pi.rotation, origin=(0, 0))
            g = affinity.translate(g, pi.translation[0] + sheet.margin, pi.translation[1] + sheet.margin)
            inst_no = count.get(j, 0)
            count[j] = inst_no + 1
            b = g.bounds
            placements.append(Placement(j, inst_no, float(pi.rotation), 0, b[0], b[1], g))
        lay = Layout(placements, 1, sheet, genome=("sparrow", seed + k))
        layouts.append(lay)
        if log:
            log(f"Sparrow seed {seed + k}: panjang {sol.width + 2 * sheet.margin:.0f} mm, "
                f"utilisasi {100 * lay.utilization:.1f} % ({time.perf_counter() - t0:.0f} s)")
        if progress:
            progress(k + 1, n_runs)
    return layouts
