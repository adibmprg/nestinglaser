"""Mesin nesting SANOF (Lapisan 1: Bangkitkan).

Pendekatan:
1. *Bottom-left fill* dengan gravitasi ke kiri: setiap komponen ditempatkan
   pada posisi paling kiri (lalu paling bawah) yang tidak bertabrakan, kemudian
   digeser (kompaksi) ke kiri dan ke bawah sampai menempel.
2. *Algoritma genetika* mencari urutan penempatan dan rotasi komponen.
   Setiap individu yang dievaluasi disimpan, sehingga di akhir tersedia banyak
   alternatif tata letak untuk dievaluasi SANOF.

Arah panjang lembar adalah sumbu x. Komponen dipadatkan ke kiri sehingga sisa
lembar berada di kanan dan masih dapat dipakai untuk pekerjaan berikutnya.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import affinity, prepared
from shapely.geometry import Polygon

from .geometry import Part, Sheet, merged_outline, normalize

EPS = 0.01  # mm, toleransi agar kontur yang tepat bersentuhan tidak dianggap tabrakan


@dataclass
class Placement:
    part: int  # indeks Part
    instance: int  # nomor salinan ke-
    rotation: float
    sheet: int
    x: float
    y: float
    polygon: Polygon  # geometri potong pada koordinat lembar


@dataclass
class Layout:
    placements: list[Placement]
    n_sheets: int
    sheet: Sheet
    unplaced: list[tuple[int, int]] = field(default_factory=list)
    label: str = ""
    genome: tuple | None = None

    # ---- besaran material (Pers. 2.1–2.2) ----
    @property
    def used_length(self) -> float:
        """L_used: posisi x terjauh komponen pada lembar terakhir (mm)."""
        last = [p for p in self.placements if p.sheet == self.n_sheets - 1]
        if not last:
            return 0.0
        return max(p.polygon.bounds[2] for p in last) + self.sheet.margin

    @property
    def used_height(self) -> float:
        """H_used: posisi y terjauh komponen pada lembar terakhir (mm)."""
        last = [p for p in self.placements if p.sheet == self.n_sheets - 1]
        if not last:
            return 0.0
        return max(p.polygon.bounds[3] for p in last) + self.sheet.margin

    @property
    def used_area(self) -> float:
        """Luas terpakai (Pers. 2.1). Metrik "kotak": persegi panjang L_used x H_used
        dari sudut lembar; sisa di ujung dan di samping dianggap dapat disimpan.
        Metrik "lebar_penuh": L_used x lebar lembar (sisa samping dianggap limbah)."""
        s = self.sheet
        lu = min(self.used_length, s.width)
        if s.width - lu < s.min_offcut:  # sisa terlalu kecil untuk dipakai lagi
            lu = s.width
        hu = s.height
        if getattr(s, "area_metric", "kotak") == "kotak":
            hu = min(self.used_height, s.height)
            if s.height - hu < s.min_offcut:
                hu = s.height
        return (self.n_sheets - 1) * s.area + hu * lu

    @property
    def full_width_area(self) -> float:
        s = self.sheet
        lu = min(self.used_length, s.width)
        if s.width - lu < s.min_offcut:
            lu = s.width
        return (self.n_sheets - 1) * s.area + s.height * lu

    @property
    def part_area(self) -> float:
        return sum(p.polygon.area for p in self.placements)

    @property
    def utilization(self) -> float:
        ua = self.used_area
        return self.part_area / ua if ua > 0 else 0.0

    def fingerprint(self) -> str:
        key = ";".join(f"{p.part},{p.sheet},{p.rotation:.0f},{p.x:.1f},{p.y:.1f}"
                       for p in sorted(self.placements, key=lambda q: (q.sheet, q.x, q.y)))
        return hashlib.md5(key.encode()).hexdigest()[:10]


class _Shape:
    """Geometri satu komponen pada satu rotasi, sudah dinormalisasi."""

    def __init__(self, poly: Polygon, spacing: float):
        self.poly = poly
        self.outline = merged_outline(poly, max(spacing - 2 * EPS, 0))
        self.w = poly.bounds[2]
        self.h = poly.bounds[3]
        self.ob = np.array(self.outline.bounds)
        self.oc = np.asarray(self.outline.exterior.coords)


class Nester:
    def __init__(self, parts: list[Part], sheet: Sheet, spacing: float = 2.0,
                 rotations: list[float] | None = None, max_sheets: int = 50):
        self.parts = parts
        self.sheet = sheet
        self.spacing = spacing
        self.rotations = rotations or [0, 90, 180, 270]
        self.max_sheets = max_sheets
        self.shapes: list[list[_Shape]] = []
        self.rot_list: list[list[float]] = []
        for p in parts:
            rots = p.allowed_rotations or self.rotations
            self.rot_list.append(list(rots))
            self.shapes.append([_Shape(normalize(affinity.rotate(p.polygon, r, origin=(0, 0))), spacing)
                                for r in rots])
        self.instances = [(i, k) for i, p in enumerate(parts) for k in range(p.quantity)]

    # ------------------------------------------------------------------
    # Penempatan satu urutan (decoder)
    # ------------------------------------------------------------------
    def place(self, order: list[int], rot_idx: list[int]) -> Layout:
        s = self.sheet
        sheets: list[dict] = []
        placements: list[Placement] = []
        unplaced = []
        for gi in order:
            pi, inst = self.instances[gi]
            shp = self.shapes[pi][rot_idx[gi] % len(self.shapes[pi])]
            done = False
            for si, st in enumerate(sheets):
                pos = self._find_position(st, shp)
                if pos is not None:
                    self._commit(st, shp, pos)
                    placements.append(self._mk(pi, inst, rot_idx[gi], si, shp, pos))
                    done = True
                    break
            if not done:
                if len(sheets) >= self.max_sheets:
                    unplaced.append((pi, inst))
                    continue
                st = {"bounds": np.empty((0, 4)), "geoms": []}
                pos = self._find_position(st, shp)
                if pos is None:  # komponen lebih besar dari lembar
                    unplaced.append((pi, inst))
                    continue
                sheets.append(st)
                self._commit(st, shp, pos)
                placements.append(self._mk(pi, inst, rot_idx[gi], len(sheets) - 1, shp, pos))
        return Layout(placements, max(len(sheets), 1), s, unplaced,
                      genome=(tuple(order), tuple(rot_idx)))

    def _mk(self, pi, inst, ri, si, shp, pos):
        rot = self.rot_list[pi][ri % len(self.rot_list[pi])]
        return Placement(pi, inst, rot, si, pos[0], pos[1],
                         affinity.translate(shp.poly, pos[0], pos[1]))

    def _commit(self, st, shp, pos):
        g = affinity.translate(shp.outline, pos[0], pos[1])
        st["geoms"].append(prepared.prep(g))
        st["bounds"] = np.vstack([st["bounds"], g.bounds])

    def _feasible(self, st, shp: _Shape, x: float, y: float) -> bool:
        s = self.sheet
        if x < s.margin - 1e-9 or y < s.margin - 1e-9:
            return False
        if x + shp.w > s.width - s.margin + 1e-9 or y + shp.h > s.height - s.margin + 1e-9:
            return False
        b = st["bounds"]
        if len(b) == 0:
            return True
        cb = shp.ob + np.array([x, y, x, y])
        hit = np.nonzero((b[:, 0] < cb[2]) & (b[:, 2] > cb[0]) & (b[:, 1] < cb[3]) & (b[:, 3] > cb[1]))[0]
        if len(hit) == 0:
            return True
        cand = shapely.polygons(shp.oc + (x, y))
        return not any(st["geoms"][i].intersects(cand) for i in hit)

    def _find_position(self, st, shp: _Shape):
        s = self.sheet
        half = self.spacing / 2.0
        b = st["bounds"]
        xs = np.unique(np.concatenate([[s.margin], b[:, 2] + half - shp.ob[0] - half if len(b) else []]))
        ys = np.unique(np.concatenate([[s.margin], b[:, 3] + half - shp.ob[1] - half if len(b) else []]))
        xs = xs[(xs >= s.margin - 1e-9) & (xs + shp.w <= s.width - s.margin + 1e-9)]
        ys = ys[(ys >= s.margin - 1e-9) & (ys + shp.h <= s.height - s.margin + 1e-9)]
        if len(ys) == 0:
            return None
        geoms = st["geoms"]
        for x in xs:
            if len(b) == 0:
                return self._compact(st, shp, x, ys[0])
            col = np.nonzero((b[:, 0] < x + shp.ob[2]) & (b[:, 2] > x + shp.ob[0]))[0]
            if len(col) == 0:
                return self._compact(st, shp, x, ys[0])
            bc = b[col]
            ov = (bc[None, :, 1] < (ys + shp.ob[3])[:, None]) & (bc[None, :, 3] > (ys + shp.ob[1])[:, None])
            for i, y in enumerate(ys):
                hit = col[ov[i]]
                if len(hit) == 0:
                    return self._compact(st, shp, x, y)
                cand = shapely.polygons(shp.oc + (x, y))
                if not any(geoms[j].intersects(cand) for j in hit):
                    return self._compact(st, shp, x, y)
        return None

    def _compact(self, st, shp, x, y):
        """Menggeser komponen ke bawah lalu ke kiri sampai menempel."""
        m = self.sheet.margin
        for _ in range(3):
            y2 = self._slide(st, shp, x, y, axis=1, limit=m)
            x2 = self._slide(st, shp, x, y2, axis=0, limit=m)
            if abs(x2 - x) < 0.05 and abs(y2 - y) < 0.05:
                x, y = x2, y2
                break
            x, y = x2, y2
        return x, y

    def _slide(self, st, shp, x, y, axis, limit):
        cur = y if axis == 1 else x
        lo, hi = limit, cur  # cari posisi minimum yang masih layak di [lo, cur]
        test = (lambda v: self._feasible(st, shp, x, v)) if axis == 1 else (lambda v: self._feasible(st, shp, v, y))
        if test(lo):
            return lo
        for _ in range(14):
            mid = (lo + hi) / 2
            if hi - lo < 0.05:
                break
            if test(mid):
                hi = mid
            else:
                lo = mid
        return hi

    # ------------------------------------------------------------------
    # Algoritma genetika
    # ------------------------------------------------------------------
    def default_genome(self):
        n = len(self.instances)
        order = sorted(range(n), key=lambda g: -self.parts[self.instances[g][0]].area)
        return order, [0] * n

    def evolve(self, population: int = 12, generations: int = 10, mutation: float = 0.15,
               seed: int = 1, progress=None, workers: int = 1,
               time_limit: float | None = None) -> list[Layout]:
        """Menjalankan GA dan mengembalikan semua tata letak unik yang dievaluasi.

        workers > 1 menjalankan evaluasi populasi secara paralel di beberapa
        inti prosesor (pada Windows, panggil dari dalam blok
        ``if __name__ == "__main__":``). time_limit (detik) menghentikan GA
        lebih awal setelah generasi yang sedang berjalan selesai.
        """
        import time

        t_start = time.perf_counter()
        rng = random.Random(seed)
        n = len(self.instances)
        archive: dict[str, Layout] = {}
        cache: dict[tuple, float] = {}
        pool = None
        if workers and workers > 1:
            from concurrent.futures import ProcessPoolExecutor
            pool = ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(self,))

        def fitness(lay: Layout) -> float:
            return lay.utilization - 10.0 * len(lay.unplaced)

        def evaluate_all(genomes):
            keys = [(tuple(g[0]), tuple(g[1])) for g in genomes]
            todo = [k for k in dict.fromkeys(keys) if k not in cache]
            if pool is not None:
                layouts = list(pool.map(_worker_place, todo))
            else:
                layouts = [self.place(list(k[0]), list(k[1])) for k in todo]
            for k, lay in zip(todo, layouts):
                cache[k] = fitness(lay)
                archive.setdefault(lay.fingerprint(), lay)
            return [(cache[k], g) for k, g in zip(keys, genomes)]

        try:
            base = self.default_genome()
            pop = [base]
            while len(pop) < population:
                order = list(base[0])
                # variasi awal: tukar beberapa posisi di sekitar urutan luas menurun
                for _ in range(max(1, n // 4)):
                    a, b = rng.randrange(n), rng.randrange(n)
                    order[a], order[b] = order[b], order[a]
                rots = [rng.randrange(len(self.rot_list[self.instances[g][0]])) for g in range(n)]
                pop.append((order, rots))
            scored = evaluate_all(pop)
            for gen in range(generations):
                if time_limit and time.perf_counter() - t_start > time_limit:
                    break
                if progress:
                    progress(gen + 1, generations)
                scored.sort(key=lambda t: -t[0])
                elite = scored[: max(2, population // 4)]
                children = [e[1] for e in elite]
                while len(children) < population:
                    pa = self._tournament(scored, rng)
                    pb = self._tournament(scored, rng)
                    children.append(self._mutate(self._crossover(pa, pb, rng), mutation, rng))
                scored = evaluate_all(children)
        finally:
            if pool is not None:
                pool.shutdown()
        return list(archive.values())

    def _tournament(self, scored, rng, k=3):
        cand = rng.sample(scored, min(k, len(scored)))
        return max(cand, key=lambda t: t[0])[1]

    def _crossover(self, a, b, rng):
        """Order crossover (OX) untuk urutan; rotasi diwarisi per komponen."""
        n = len(a[0])
        if n < 2:
            return (list(a[0]), list(a[1]))
        i, j = sorted(rng.sample(range(n), 2))
        mid = a[0][i:j]
        rest = [g for g in b[0] if g not in set(mid)]
        order = rest[:i] + list(mid) + rest[i:]
        rots = [a[1][g] if rng.random() < 0.5 else b[1][g] for g in range(n)]
        return (order, rots)

    def _mutate(self, g, rate, rng):
        order, rots = list(g[0]), list(g[1])
        n = len(order)
        for k in range(n):
            if rng.random() < rate and n > 1:
                j = rng.randrange(n)
                order[k], order[j] = order[j], order[k]
            if rng.random() < rate:
                gi = order[k]
                rots[gi] = rng.randrange(len(self.rot_list[self.instances[gi][0]]))
        return (order, rots)


_WORKER_NESTER = None


def _init_worker(nester):
    global _WORKER_NESTER
    _WORKER_NESTER = nester


def _worker_place(key):
    return _WORKER_NESTER.place(list(key[0]), list(key[1]))


def select_alternatives(layouts: list[Layout], n: int = 10) -> list[Layout]:
    """Memilih N alternatif: separuh terbaik dari sisi utilisasi, separuh
    tersebar merata di sisa arsip agar variasi trade-off terlihat."""
    ok = [l for l in layouts if not l.unplaced] or layouts
    ok.sort(key=lambda l: -l.utilization)
    if len(ok) <= n:
        chosen = ok
    else:
        top = ok[: (n + 1) // 2]
        rest = ok[len(top):]
        k = n - len(top)
        idx = np.linspace(0, len(rest) - 1, k).round().astype(int)
        chosen = top + [rest[i] for i in sorted(set(idx))]
    for i, l in enumerate(chosen, 1):
        l.label = f"L{i:02d}"
    return chosen
