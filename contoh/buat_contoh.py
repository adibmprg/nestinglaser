"""Membuat berkas SVG contoh untuk empat produk utama Angsana Akrilik.

Bentuknya hanya pendekatan untuk uji program. Untuk penelitian, ganti dengan
berkas desain asli dari UMKM.

    python contoh/buat_contoh.py
"""
from pathlib import Path

import numpy as np
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

OUT = Path(__file__).parent


def rounded_rect(w, h, r):
    return box(r, r, w - r, h - r).buffer(r, quad_segs=8)


def heart(size):
    t = np.linspace(0, 2 * np.pi, 120)
    x = 16 * np.sin(t) ** 3
    y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
    p = Polygon(np.c_[x, y])
    minx, miny, maxx, maxy = p.bounds
    return affinity.scale(p, size / (maxx - minx), size / (maxx - minx), origin=(0, 0))


def star(r_out, r_in, n=5):
    a = np.linspace(0, 2 * np.pi, 2 * n, endpoint=False) + np.pi / 2
    r = np.where(np.arange(2 * n) % 2 == 0, r_out, r_in)
    return Polygon(np.c_[r * np.cos(a), r * np.sin(a)])


def to_svg(polys, path, label):
    allp = unary_union(polys)
    minx, miny, maxx, maxy = allp.bounds
    w, h = maxx - minx + 2, maxy - miny + 2

    def ring_d(r):
        pts = [(x - minx + 1, maxy - y + 1) for x, y in r.coords]
        return "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in pts) + " Z"

    d = []
    for p in polys:
        d.append(ring_d(p.exterior))
        d += [ring_d(i) for i in p.interiors]
    body = "\n".join(f'  <path d="{x}" fill="none" stroke="#ff0000" stroke-width="0.1"/>' for x in d)
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<!-- {label} -->\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
        f'viewBox="0 0 {w:.3f} {h:.3f}">\n{body}\n</svg>\n', encoding="utf-8")


def products(scale=1.0):
    s = scale
    papan = rounded_rect(200 * s, 80 * s, 10 * s)
    papan = papan.difference(Point(15 * s, 40 * s).buffer(2.5 * s)).difference(Point(185 * s, 40 * s).buffer(2.5 * s))

    gk = heart(45 * s)
    k = 45 * s / 32  # skala parametrik jantung; lekuk atas berada di (0, 5k)
    gk = gk.difference(Point(0, 5 * k - 5 * s).buffer(2 * s))

    tab = affinity.translate(rounded_rect(14 * s, 14 * s, 4 * s), -7 * s, 24 * s)
    medali = unary_union([Point(0, 0).buffer(30 * s, quad_segs=24), tab])
    medali = medali.difference(Point(0, 32 * s).buffer(2.5 * s))

    w, h = 150 * s, 200 * s
    top = Point(w / 2, h - 40 * s).buffer(w / 2, quad_segs=24)
    plakat = unary_union([box(0, 0, w, h - 40 * s), top.intersection(box(0, h - 40 * s, w, h + 40 * s))])
    for i in range(3):
        slot = affinity.translate(rounded_rect(90 * s, 8 * s, 3 * s), 30 * s, (40 + i * 22) * s)
        plakat = plakat.difference(slot)
    plakat = plakat.difference(affinity.translate(star(18 * s, 8 * s), w / 2, h - 45 * s))
    return {"papan_nomor_rumah": papan, "gantungan_kunci": gk, "medali": medali, "plakat": plakat}


if __name__ == "__main__":
    for folder, scale in (("ukuran_asli", 1.0), ("ukuran_a4", 0.5)):
        d = OUT / folder
        d.mkdir(exist_ok=True)
        for name, poly in products(scale).items():
            to_svg([poly], d / f"{name}.svg", f"{name} (skala {scale})")
    print("Berkas contoh dibuat di", OUT)
