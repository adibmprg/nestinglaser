"""Membaca geometri komponen dari SVG/DXF menjadi poligon (satuan mm).

Setiap komponen (Part) terdiri atas satu kontur luar dan nol atau lebih kontur
dalam (lubang). Kontur-kontur ini juga yang nantinya dipotong laser, sehingga
jumlah kontur = jumlah pierce.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from shapely import affinity
from shapely.geometry import LinearRing, Polygon
from shapely.ops import unary_union

# Toleransi pendekatan kurva (mm). Busur dan kurva Bezier dipecah menjadi
# segmen lurus dengan simpangan maksimum sebesar nilai ini.
CURVE_TOL = 0.05


@dataclass
class Part:
    """Satu jenis komponen beserta jumlah yang harus dipotong."""

    name: str
    polygon: Polygon  # kontur luar + lubang, sudah dinormalisasi ke titik (0, 0)
    quantity: int = 1
    allowed_rotations: list[float] | None = None  # None = ikut pengaturan global

    @property
    def area(self) -> float:
        return self.polygon.area

    @property
    def cut_length(self) -> float:
        """Panjang potong satu komponen = keliling semua kontur (mm)."""
        p = self.polygon
        return p.exterior.length + sum(r.length for r in p.interiors)

    @property
    def n_contours(self) -> int:
        return 1 + len(self.polygon.interiors)


@dataclass
class Sheet:
    """Lembar material (persegi panjang). Arah panjang = sumbu x."""

    width: float  # panjang lembar pada sumbu x (mm)
    height: float  # lebar lembar pada sumbu y (mm)
    margin: float = 5.0  # jarak bebas dari tepi lembar (mm)
    min_offcut: float = 0.0  # sisa lembar lebih pendek dari ini dianggap limbah (mm)
    area_metric: str = "kotak"  # "kotak" = kotak pembatas (sisa ujung + sisa samping disimpan); "lebar_penuh" = L x lebar lembar

    @property
    def area(self) -> float:
        return self.width * self.height


@dataclass
class PartSet:
    parts: list[Part] = field(default_factory=list)

    def total_area(self) -> float:
        return sum(p.area * p.quantity for p in self.parts)

    def total_count(self) -> int:
        return sum(p.quantity for p in self.parts)


# ---------------------------------------------------------------------------
# Penyusunan poligon dari kumpulan kontur tertutup
# ---------------------------------------------------------------------------

def rings_to_polygons(rings: list[np.ndarray], min_area: float = 1.0) -> list[Polygon]:
    """Mengelompokkan kontur tertutup menjadi poligon luar + lubang.

    Kontur yang berada di dalam kontur lain dengan kedalaman ganjil dianggap
    lubang; kedalaman genap dianggap komponen baru (misalnya komponen di dalam
    lubang komponen lain).
    """
    polys = []
    for r in rings:
        if len(r) < 3:
            continue
        p = Polygon(r)
        if not p.is_valid:
            p = p.buffer(0)
        if p.geom_type == "MultiPolygon":
            p = max(p.geoms, key=lambda g: g.area)
        if p.area >= min_area:
            polys.append(Polygon(p.exterior.coords))
    polys.sort(key=lambda p: p.area, reverse=True)

    depth = []
    for i, p in enumerate(polys):
        d = 0
        for j in range(i):
            if polys[j].contains(p.representative_point()) and polys[j].area > p.area:
                d += 1
        depth.append(d)

    result = []
    for i, p in enumerate(polys):
        if depth[i] % 2 == 1:
            continue
        holes = []
        for j in range(i + 1, len(polys)):
            if depth[j] == depth[i] + 1 and p.contains(polys[j].representative_point()):
                holes.append(polys[j].exterior.coords)
        result.append(Polygon(p.exterior.coords, holes))
    return result


def normalize(poly: Polygon) -> Polygon:
    """Menggeser poligon agar sudut kiri-bawah bounding box berada di (0, 0)."""
    minx, miny, _, _ = poly.bounds
    return affinity.translate(poly, -minx, -miny)


# ---------------------------------------------------------------------------
# SVG
# ---------------------------------------------------------------------------

def _svg_rings(path: Path) -> list[np.ndarray]:
    import svgelements as se

    # ppi=25.4 membuat 1 unit pengguna SVG tanpa satuan = 1 mm bila dokumen
    # tidak mendefinisikan satuan; dokumen dengan width/height dalam mm atau
    # viewBox akan dikonversi otomatis oleh svgelements ke piksel 96 dpi,
    # sehingga hasilnya kita konversi kembali ke mm.
    svg = se.SVG.parse(str(path), reify=True, ppi=se.DEFAULT_PPI)
    px_to_mm = 25.4 / se.DEFAULT_PPI
    rings = []
    for el in svg.elements():
        if not isinstance(el, se.Shape) or isinstance(el, se.Group):
            continue
        try:
            p = se.Path(el)
        except Exception:
            continue
        if len(p) == 0:
            continue
        for sub in p.as_subpaths():
            sub = se.Path(sub)
            pts = []
            for seg in sub:
                if isinstance(seg, se.Move):
                    pts.append(seg.end)
                elif isinstance(seg, (se.Line, se.Close)):
                    if seg.start is not None:
                        pts.append(seg.start)
                    pts.append(seg.end)
                else:  # busur / Bezier: dipecah tiap ~0,5 mm
                    ln = seg.length(error=1e-3) * px_to_mm
                    n = max(4, int(ln / 0.5))
                    pts.extend(seg.point(t) for t in np.linspace(0, 1, n + 1))
            arr = np.array([[q.x, q.y] for q in pts if q is not None]) * px_to_mm
            if len(arr) < 3:
                continue
            closed = np.linalg.norm(arr[0] - arr[-1]) < 0.2
            if not closed:
                continue
            arr[:, 1] *= -1  # sumbu y SVG mengarah ke bawah
            rings.append(_simplify(arr))
    return rings


def _simplify(arr: np.ndarray) -> np.ndarray:
    ring = LinearRing(arr)
    s = ring.simplify(CURVE_TOL)
    return np.asarray(s.coords)


# ---------------------------------------------------------------------------
# DXF
# ---------------------------------------------------------------------------

def _dxf_rings(path: Path) -> list[np.ndarray]:
    import ezdxf
    from ezdxf import path as ezpath

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    rings = []
    loose = []
    for e in msp:
        try:
            p = ezpath.make_path(e)
        except (TypeError, ValueError):
            continue
        pts = np.array([[v.x, v.y] for v in p.flattening(CURVE_TOL)])
        if len(pts) < 2:
            continue
        if np.linalg.norm(pts[0] - pts[-1]) < 0.05 and len(pts) >= 3:
            rings.append(_simplify(pts))
        else:
            loose.append(pts)
    rings.extend(_join_segments(loose))
    return rings


def _join_segments(segs: list[np.ndarray], tol: float = 0.05) -> list[np.ndarray]:
    """Menyambung garis/busur terpisah (umum pada DXF) menjadi kontur tertutup."""
    segs = [s for s in segs if len(s) >= 2]
    rings = []
    while segs:
        chain = segs.pop(0)
        changed = True
        while changed:
            changed = False
            for i, s in enumerate(segs):
                if np.linalg.norm(chain[-1] - s[0]) < tol:
                    chain = np.vstack([chain, s[1:]])
                elif np.linalg.norm(chain[-1] - s[-1]) < tol:
                    chain = np.vstack([chain, s[::-1][1:]])
                else:
                    continue
                segs.pop(i)
                changed = True
                break
        if len(chain) >= 4 and np.linalg.norm(chain[0] - chain[-1]) < tol:
            rings.append(_simplify(chain))
    return rings


# ---------------------------------------------------------------------------
# API publik
# ---------------------------------------------------------------------------

def load_parts(path: str | Path, quantity: int = 1, name: str | None = None,
               scale: float = 1.0) -> list[Part]:
    """Membaca semua komponen dari satu berkas SVG atau DXF.

    Setiap kontur luar beserta lubangnya menjadi satu Part. Bila satu berkas
    berisi beberapa komponen, nama diberi akhiran _1, _2, dst.
    """
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".svg":
        rings = _svg_rings(path)
    elif ext == ".dxf":
        rings = _dxf_rings(path)
    else:
        raise ValueError(f"Format tidak didukung: {ext} (gunakan .svg atau .dxf)")
    if scale != 1.0:
        rings = [r * scale for r in rings]
    polys = rings_to_polygons(rings)
    if not polys:
        raise ValueError(f"Tidak ditemukan kontur tertutup pada {path.name}")
    base = name or path.stem
    parts = []
    for i, p in enumerate(polys):
        nm = base if len(polys) == 1 else f"{base}_{i + 1}"
        parts.append(Part(nm, normalize(p), quantity))
    return parts


def merged_outline(poly: Polygon, spacing: float) -> Polygon:
    """Poligon untuk deteksi tabrakan: kontur luar tanpa lubang, diperbesar
    setengah spacing (sehingga jarak antar-komponen = spacing)."""
    outer = Polygon(poly.exterior.coords)
    if spacing > 0:
        outer = outer.buffer(spacing / 2.0, join_style="mitre", mitre_limit=2.0)
    return outer


def union_area(polys: list[Polygon]) -> float:
    return unary_union(polys).area if polys else 0.0
