"""Alur kerja lengkap SANOF: Bangkitkan → Hitung → Putuskan → Laporan.

Satu proyek didefinisikan oleh berkas YAML (lihat proyek/*.yaml). Fungsi
``run`` juga dipakai oleh antarmuka grafis (app.py).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import yaml

from . import baseline as bl
from .geometry import Sheet, load_parts
from .mcdm import SCENARIOS, pareto_front, run_scenarios, sensitivity
from .models import evaluate, load_economic, load_machine, load_material
from .nesting import Nester, select_alternatives
from .report import export_cut_dxf, export_cut_svg, plot_layout, plot_pareto, write_excel
from .sequencing import plan_cuts

DEFAULT_NESTING = {
    "spasi_mm": 2.0,
    "rotasi": [0, 90, 180, 270],
    "populasi": 12,
    "generasi": 10,
    "mutasi": 0.15,
    "seed": 1,
    "batas_waktu_s": 600,
    "inti_prosesor": 0,  # 0 = semua inti
    "jumlah_alternatif": 10,
    "lembar_maks": 50,
    "metode": "sparrow",  # "sparrow" (state of the art, Gardeyn et al. 2025) atau "blf_ga"
    "sparrow_jalan": 6,  # jumlah run sparrow (seed berbeda) = jumlah alternatif
    "sparrow_waktu_s": 60,  # waktu per run sparrow
}


def load_project(path) -> dict:
    path = Path(path).resolve()
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    base = path.parent

    def rel(p):
        q = Path(p)
        return str(q if q.is_absolute() else (base / q).resolve())

    for k in ("mesin", "material", "ekonomi"):
        cfg["profil"][k] = rel(cfg["profil"][k])
    for c in cfg["komponen"]:
        c["berkas"] = rel(c["berkas"])
    for b in cfg.get("baseline") or []:
        b["berkas"] = [rel(x) for x in (b["berkas"] if isinstance(b["berkas"], list) else [b["berkas"]])]
    cfg["keluaran"] = rel(cfg.get("keluaran", f"hasil_{path.stem}"))
    cfg.setdefault("nama", path.stem)
    return cfg


def _log(msg, cb):
    if cb:
        cb(msg)
    else:
        print(msg, flush=True)


def run(cfg: dict, log=None, progress=None) -> dict:
    t0 = time.perf_counter()
    out = Path(cfg["keluaran"])
    (out / "tata_letak").mkdir(parents=True, exist_ok=True)
    (out / "berkas_potong").mkdir(exist_ok=True)
    ns = {**DEFAULT_NESTING, **(cfg.get("nesting") or {})}

    mat = load_material(cfg["profil"]["material"])
    mch = load_machine(cfg["profil"]["mesin"])
    eco = load_economic(cfg["profil"]["ekonomi"])
    sheet = Sheet(mat.panjang_lembar_mm, mat.lebar_lembar_mm, mat.margin_tepi_mm, mat.sisa_minimum_terpakai_mm,
                  getattr(mat, "metrik_area", "kotak"))

    # ---------------- Lapisan 1: Bangkitkan ----------------
    parts = []
    for c in cfg["komponen"]:
        ps = load_parts(c["berkas"], int(c.get("jumlah", 1)), c.get("nama"), float(c.get("skala", 1.0)))
        for p in ps:
            if c.get("rotasi") is not None:
                p.allowed_rotations = list(c["rotasi"])
        parts.extend(ps)
    n_inst = sum(p.quantity for p in parts)
    _log(f"Komponen: {len(parts)} jenis, {n_inst} buah; lembar {sheet.width:.0f} × {sheet.height:.0f} mm", log)

    archive = []
    if ns.get("metode", "sparrow") == "sparrow":
        from . import sparrow_gen
        if sparrow_gen.available():
            _log(f"Lapisan 1: sparrow, {ns['sparrow_jalan']} run x {ns['sparrow_waktu_s']} s", log)
            archive = sparrow_gen.generate(parts, sheet, ns["spasi_mm"], ns["rotasi"], int(ns["sparrow_jalan"]),
                                           int(ns["sparrow_waktu_s"]), int(ns["seed"]), progress=progress, log=log)
        else:
            _log("Paket spyrrow tidak tersedia; memakai BLF + algoritma genetika.", log)
    if not archive:
        nester = Nester(parts, sheet, ns["spasi_mm"], ns["rotasi"], ns["lembar_maks"])
        workers = int(ns["inti_prosesor"]) or (os.cpu_count() or 1)
        archive = nester.evolve(ns["populasi"], ns["generasi"], ns["mutasi"], ns["seed"],
                                progress=progress, workers=workers if n_inst >= 20 else 1,
                                time_limit=ns["batas_waktu_s"])
    alts = select_alternatives(archive, int(ns["jumlah_alternatif"]))
    _log(f"Nesting: {len(archive)} tata letak unik dievaluasi, {len(alts)} alternatif dipilih", log)
    if any(a.unplaced for a in alts):
        _log("PERINGATAN: ada komponen yang tidak muat pada lembar (cek ukuran/lembar_maks).", log)

    # ---------------- Lapisan 2: Hitung ----------------
    origin = (mch.titik_asal_x_mm, mch.titik_asal_y_mm)
    plans = {a.label: plan_cuts(a, origin) for a in alts}
    ind = pd.DataFrame([evaluate(a, plans[a.label], mat, mch, eco).as_dict() for a in alts])

    # ---------------- Lapisan 3: Putuskan ----------------
    ind["pareto"] = pareto_front(ind).values
    scen = run_scenarios(ind, cfg.get("skenario") or SCENARIOS)
    sens = sensitivity(ind)
    chosen = {name: res.iloc[0]["label"] for name, res in scen.items()}
    main_scn = next(iter(scen))
    best = chosen[main_scn]
    by_label = {a.label: a for a in alts}
    _log("Terpilih: " + "; ".join(f"{k} → {v}" for k, v in chosen.items()), log)

    # ---------------- Pembanding ----------------
    util_best = ind.sort_values("utilisasi_pct", ascending=False).iloc[0]["label"]
    rows = [{"Pendekatan": "Utilisasi maksimum (pendekatan konvensional)", **_pick(ind, util_best)}]
    for name, lab in chosen.items():
        rows.append({"Pendekatan": f"SANOF {name}", **_pick(ind, lab)})
    base_layouts = {}
    for b in cfg.get("baseline") or []:
        lay = bl.load_layout(b["berkas"], sheet, parts, label=b.get("nama", "Baseline"))
        pl = plan_cuts(lay, origin)
        base_layouts[lay.label] = (lay, pl)
        rows.append({"Pendekatan": f"Baseline: {lay.label}", **evaluate(lay, pl, mat, mch, eco).as_dict()})
        cnt = bl.count_by_part(lay, parts)
        _log(f"Baseline {lay.label}: {sum(cnt.values())} komponen terbaca {cnt}", log)
    comp = pd.DataFrame(rows)
    ref = comp.iloc[0]
    for c, nm in (("utilisasi_pct", "Δ utilisasi (poin %)"),):
        comp[nm] = comp[c] - ref[c]
    for c, nm in (("energi_kwh", "Δ energi (%)"), ("biaya_total_rp", "Δ biaya (%)"),
                  ("emisi_total_kgco2e", "Δ emisi (%)")):
        comp[nm] = 100 * (comp[c] - ref[c]) / ref[c] if ref[c] else 0.0
    comp_cols = ["Pendekatan", "label", "n_lembar", "utilisasi_pct", "energi_kwh", "biaya_total_rp",
                 "emisi_total_kgco2e", "t_total_s", "l_travel_mm", "Δ utilisasi (poin %)",
                 "Δ energi (%)", "Δ biaya (%)", "Δ emisi (%)"]
    comp = comp[comp_cols].round(4)

    # ---------------- Keluaran ----------------
    names = [p.name for p in parts]
    for a in alts:
        tag = " (terpilih)" if a.label == best else ""
        plot_layout(a, plans[a.label], out / "tata_letak" / f"{a.label}.png", names,
                    f"{a.label}{tag}  MU {100 * a.utilization:.1f}%")
    for lab, (lay, pl) in base_layouts.items():
        plot_layout(lay, pl, out / "tata_letak" / f"baseline_{_safe(lab)}.png", names, f"Baseline {lab}")
    plot_pareto(ind, out / "pareto_utilisasi_energi.png", best)
    for lab in dict.fromkeys(chosen.values()):
        export_cut_svg(by_label[lab], plans[lab], str(out / "berkas_potong" / f"{lab}_lembar{{sheet}}.svg"))
        export_cut_dxf(by_label[lab], plans[lab], str(out / "berkas_potong" / f"{lab}_lembar{{sheet}}.dxf"))

    params = {"Proyek": cfg["nama"], **{f"Material: {k}": v for k, v in asdict(mat).items()},
              **{f"Mesin: {k}": v for k, v in asdict(mch).items()},
              **{f"Ekonomi: {k}": v for k, v in asdict(eco).items()},
              **{f"Nesting: {k}": str(v) for k, v in ns.items()},
              "Komponen": "; ".join(f"{p.name} × {p.quantity}" for p in parts),
              "Tata letak dievaluasi GA": len(archive)}
    write_excel(out / "hasil_sanof.xlsx", ind, scen, sens, params, comp)
    ind.to_csv(out / "indikator.csv", index=False)
    pd.DataFrame([{"label": a.label} for a in alts]).assign(waktu_ukur_s="", energi_ukur_wh="").to_csv(
        out / "templat_pengukuran.csv", index=False)
    summary = {"proyek": cfg["nama"], "terpilih": chosen, "utilisasi_maks": util_best,
               "durasi_s": round(time.perf_counter() - t0, 1), "keluaran": str(out)}
    (out / "ringkasan.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    _log(f"Selesai dalam {summary['durasi_s']} s. Hasil di {out}", log)
    return {"summary": summary, "indicators": ind, "scenarios": scen, "sensitivity": sens,
            "comparison": comp, "alternatives": alts, "plans": plans, "parts": parts, "out": out}


def _pick(ind, label):
    return ind[ind["label"] == label].iloc[0].to_dict()


def _safe(s):
    return "".join(ch if ch.isalnum() else "_" for ch in s)
