"""Membaca tata letak yang sudah jadi (buatan operator atau keluaran DeepNest)
sebagai pembanding (baseline).

Berkas SVG/DXF berisi satu lembar dengan komponen pada posisi aslinya. Bila
berkas memuat persegi panjang seukuran lembar (DeepNest selalu menyertakannya),
persegi tersebut dipakai sebagai acuan titik (0, 0) lembar dan tidak dihitung
sebagai komponen. Untuk tata letak beberapa lembar, berikan satu berkas per
lembar.

Urutan potong baseline disusun dengan aturan SANOF yang sama, sehingga
perbedaan hasil murni berasal dari tata letak.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from shapely.geometry import Polygon

from .geometry import Part, Sheet, _dxf_rings, _svg_rings, rings_to_polygons
from .nesting import Layout, Placement


def _sheet_frame(rings, sheet: Sheet):
    """Mencari kontur persegi panjang seukuran lembar (toleransi 3 %)."""
    for k, r in enumerate(rings):
        minx, miny = r.min(axis=0)
        maxx, maxy = r.max(axis=0)
        w, h = maxx - minx, maxy - miny
        rect_like = Polygon(r).area >= 0.97 * w * h
        for sw, sh in ((sheet.width, sheet.height), (sheet.height, sheet.width)):
            if rect_like and abs(w - sw) <= 0.03 * sw and abs(h - sh) <= 0.03 * sh:
                return k, (minx, miny), (w, h)
    return None, None, None


def load_layout(paths, sheet: Sheet, parts: list[Part], label: str = "Baseline") -> Layout:
    if isinstance(paths, (str, Path)):
        paths = [paths]
    placements = []
    for si, path in enumerate(paths):
        path = Path(path)
        rings = _svg_rings(path) if path.suffix.lower() == ".svg" else _dxf_rings(path)
        k, origin, size = _sheet_frame(rings, sheet)
        if k is not None:
            rings = [r for i, r in enumerate(rings) if i != k]
            rings = [r - np.asarray(origin) for r in rings]
            if size[0] < size[1] and sheet.width > sheet.height:  # lembar digambar tegak
                rings = [np.c_[r[:, 1], size[0] - r[:, 0]] for r in rings]
        elif path.suffix.lower() == ".svg":
            # tanpa bingkai: anggap halaman SVG = lembar, titik asal di kiri atas
            rings = [r + np.array([0.0, sheet.height]) for r in rings]
        polys = rings_to_polygons(rings)
        if not polys:
            raise ValueError(f"Tidak ada komponen pada {path.name}")
        for poly in polys:
            pi = _match_part(poly, parts)
            minx, miny, _, _ = poly.bounds
            placements.append(Placement(pi, 0, 0.0, si, minx, miny, poly))
    return Layout(placements, len(paths), sheet, label=label)


def _match_part(poly: Polygon, parts: list[Part]) -> int:
    """Mencocokkan komponen dengan daftar Part berdasarkan luas (±2 %)."""
    best, err = -1, 0.02
    for i, p in enumerate(parts):
        e = abs(poly.area - p.area) / max(p.area, 1e-9)
        if e < err:
            best, err = i, e
    return best


def count_by_part(layout: Layout, parts: list[Part]) -> dict[str, int]:
    out: dict[str, int] = {}
    for p in layout.placements:
        nm = parts[p.part].name if 0 <= p.part < len(parts) else "tidak dikenali"
        out[nm] = out.get(nm, 0) + 1
    return out
