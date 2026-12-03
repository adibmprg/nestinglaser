"""Keluaran SANOF: gambar tata letak, grafik Pareto, berkas potong, dan Excel."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Polygon as MplPolygon  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from .mcdm import CRITERIA_LABEL  # noqa: E402
from .nesting import Layout  # noqa: E402
from .sequencing import CutPlan  # noqa: E402

PART_COLORS = ["#cfe0f5", "#f8dcc0", "#d5ecd4", "#eadcf3", "#f6d6dc", "#e3e3e3", "#fbf0bf", "#cdeeea"]


def plot_layout(layout: Layout, plan: CutPlan | None, path: Path, parts_names: list[str],
                title: str = "", show_sequence: bool = True):
    s = layout.sheet
    n = layout.n_sheets
    fig, axes = plt.subplots(n, 1, figsize=(10, max(3.2, 10 * s.height / s.width) * n + 0.6), squeeze=False)
    for si in range(n):
        ax = axes[si, 0]
        ax.add_patch(Rectangle((0, 0), s.width, s.height, fc="#fafafa", ec="#333", lw=1))
        if si == n - 1:
            lu = layout.used_length
            if getattr(s, "area_metric", "kotak") == "kotak":
                hu = min(layout.used_height, s.height)
                ax.add_patch(Rectangle((0, 0), lu, hu, fc="none", ec="#c0392b", ls="--", lw=1))
                ax.text(lu, hu, f" {lu:.0f} x {hu:.0f} mm", color="#c0392b", fontsize=8, va="bottom")
            else:
                ax.axvline(lu, color="#c0392b", ls="--", lw=1)
                ax.text(lu, s.height * 1.01, f" L_used = {lu:.0f} mm", color="#c0392b", fontsize=8, va="bottom")
        for p in layout.placements:
            if p.sheet != si:
                continue
            col = PART_COLORS[p.part % len(PART_COLORS)]
            ax.add_patch(MplPolygon(np.asarray(p.polygon.exterior.coords), fc=col, ec="#1f3b63", lw=0.7))
            for r in p.polygon.interiors:
                ax.add_patch(MplPolygon(np.asarray(r.coords), fc="#fafafa", ec="#1f3b63", lw=0.6))
        if plan is not None and show_sequence:
            steps = [st for st in plan.steps if st.sheet == si]
            k = 0
            for st in steps:
                a, b = st.travel_from, st.ring[0]
                ax.plot([a[0], b[0]], [a[1], b[1]], color="#e67e22", lw=0.6, ls=":")
                if not st.is_hole:
                    k += 1
                    c = layout.placements[st.placement].polygon.representative_point()
                    ax.text(c.x, c.y, str(k), fontsize=6, ha="center", va="center", color="#1f3b63")
        ax.set_xlim(-s.width * 0.01, s.width * 1.01)
        ax.set_ylim(-s.height * 0.03, s.height * 1.08)
        ax.set_aspect("equal")
        ax.set_xlabel("mm")
        ax.set_title(f"{title}  lembar {si + 1}/{n}" if title else f"Lembar {si + 1}/{n}", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_pareto(df: pd.DataFrame, path: Path, best_label: str | None = None):
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    front = df[df["pareto"]].sort_values("utilisasi_pct")
    ax.scatter(df["utilisasi_pct"], df["energi_kwh"] * 1000, color="#9aa7b8", label="Alternatif", zorder=2)
    ax.plot(front["utilisasi_pct"], front["energi_kwh"] * 1000, "o-", color="#1f6fb2", label="Front Pareto", zorder=3)
    for _, r in df.iterrows():
        ax.annotate(r["label"], (r["utilisasi_pct"], r["energi_kwh"] * 1000), fontsize=7,
                    xytext=(3, 3), textcoords="offset points")
    if best_label is not None:
        b = df[df["label"] == best_label].iloc[0]
        ax.scatter([b["utilisasi_pct"]], [b["energi_kwh"] * 1000], s=160, facecolors="none",
                   edgecolors="#c0392b", lw=1.6, label=f"Terpilih TOPSIS ({best_label})", zorder=4)
    ax.set_xlabel("Utilisasi material (%)")
    ax.set_ylabel("Konsumsi energi (Wh)")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def export_cut_svg(layout: Layout, plan: CutPlan, path_pattern: str):
    """Mengekspor berkas potong per lembar dalam mm, urutan path = urutan potong.

    Garis merah hairline (0,025 mm) agar dikenali sebagai vektor potong oleh
    driver laser (misalnya Epilog). Sumbu y dibalik ke koordinat SVG.
    """
    s = layout.sheet
    files = []
    for si in range(layout.n_sheets):
        steps = [st for st in plan.steps if st.sheet == si]
        paths = []
        for k, st in enumerate(steps, 1):
            pts = " L ".join(f"{x:.3f},{s.height - y:.3f}" for x, y in st.ring)
            jenis = "lubang" if st.is_hole else "luar"
            paths.append(f'  <path id="potong_{k:04d}_{jenis}" d="M {pts} Z" fill="none" '
                         f'stroke="#ff0000" stroke-width="0.025"/>')
        svg = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
               f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.width}mm" height="{s.height}mm" '
               f'viewBox="0 0 {s.width} {s.height}">\n' + "\n".join(paths) + "\n</svg>\n")
        p = Path(str(path_pattern).format(sheet=si + 1))
        p.write_text(svg, encoding="utf-8")
        files.append(p)
    return files


def export_cut_dxf(layout: Layout, plan: CutPlan, path_pattern: str):
    import ezdxf

    files = []
    for si in range(layout.n_sheets):
        doc = ezdxf.new(units=4)  # 4 = mm
        msp = doc.modelspace()
        for st in plan.steps:
            if st.sheet == si:
                msp.add_lwpolyline([tuple(p) for p in st.ring[:-1]], close=True,
                                   dxfattribs={"layer": "LUBANG" if st.is_hole else "LUAR"})
        p = Path(str(path_pattern).format(sheet=si + 1))
        doc.saveas(p)
        files.append(p)
    return files


INDICATOR_COLUMNS = {
    "label": "Alternatif",
    "n_lembar": "Jumlah lembar",
    "utilisasi_pct": "Utilisasi (%)",
    "a_part_mm2": "Luas komponen (mm²)",
    "a_used_mm2": "Luas terpakai (mm²)",
    "limbah_mm2": "Limbah (mm²)",
    "massa_limbah_kg": "Massa limbah (kg)",
    "l_cut_mm": "Panjang potong Lc (mm)",
    "l_travel_mm": "Panjang perpindahan Lt (mm)",
    "n_pierce": "Jumlah pierce",
    "t_total_s": "Waktu total (s)",
    "energi_kwh": "Energi (kWh)",
    "biaya_total_rp": "Biaya total (Rp)",
    "biaya_material_rp": "Biaya material (Rp)",
    "biaya_energi_rp": "Biaya energi (Rp)",
    "biaya_waktu_rp": "Biaya mesin+operator (Rp)",
    "emisi_total_kgco2e": "Emisi total (kg CO2e)",
    "emisi_listrik_kg": "Emisi listrik (kg CO2)",
    "emisi_material_kg": "Emisi material (kg CO2e)",
    "pareto": "Front Pareto",
}


def write_excel(path: Path, indicators: pd.DataFrame, scenarios: dict, sens: pd.DataFrame,
                params: dict, comparison: pd.DataFrame | None = None):
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        summary_rows = []
        for name, res in scenarios.items():
            best = res.iloc[0]["label"]
            row = indicators[indicators["label"] == best].iloc[0]
            summary_rows.append({"Skenario bobot": name, "Layout terpilih": best,
                                 "CC": round(res.iloc[0]["CC"], 4),
                                 "Utilisasi (%)": round(row["utilisasi_pct"], 2),
                                 "Energi (Wh)": round(row["energi_kwh"] * 1000, 2),
                                 "Biaya (Rp)": round(row["biaya_total_rp"]),
                                 "Emisi (kg CO2e)": round(row["emisi_total_kgco2e"], 4)})
        pd.DataFrame(summary_rows).to_excel(xw, sheet_name="Ringkasan", index=False)
        if comparison is not None:
            comparison.to_excel(xw, sheet_name="Perbandingan baseline", index=False)
        cols = [c for c in INDICATOR_COLUMNS if c in indicators.columns]
        indicators[cols].rename(columns=INDICATOR_COLUMNS).to_excel(xw, sheet_name="Indikator", index=False)
        for name, res in scenarios.items():
            res.rename(columns={"label": "Alternatif"}).to_excel(xw, sheet_name=f"TOPSIS {name[:2]}", index=False)
        sens.to_excel(xw, sheet_name="Sensitivitas bobot", index=False)
        pd.DataFrame([{"Parameter": k, "Nilai": v} for k, v in params.items()]).to_excel(
            xw, sheet_name="Parameter", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 45)


__all__ = ["plot_layout", "plot_pareto", "export_cut_svg", "export_cut_dxf", "write_excel", "CRITERIA_LABEL"]
