"""Kalibrasi parameter mesin dan validasi model (Tahap validasi di Lab MIS dan
di Angsana Akrilik).

Kalibrasi waktu
    Dari beberapa job uji dengan L_c, L_t, n_p yang diketahui (dihitung SANOF)
    dan waktu terukur (stopwatch/rekaman video), parameter Pers. 2.4–2.5
    ditaksir dengan kuadrat terkecil:
        t = L_c·(1/v_c) + L_t·(1/v_t) + n_p·τ_p + t_0
Validasi
    Membandingkan prediksi waktu dan energi dengan hasil ukur, lalu menghitung
    MAPE = 100/n · Σ |ukur − prediksi| / ukur.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def calibrate_time(df: pd.DataFrame) -> dict:
    """df berkolom: l_cut_mm, l_travel_mm, n_pierce, waktu_ukur_s
    (opsional n_lembar; t_0 dikalikan jumlah lembar)."""
    need = ["l_cut_mm", "l_travel_mm", "n_pierce", "waktu_ukur_s"]
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise ValueError(f"Kolom belum ada: {', '.join(miss)}")
    if len(df) < 4:
        raise ValueError("Minimal 4 job uji (disarankan ≥ 8 dengan variasi L_c, L_t, n_p).")
    nl = df["n_lembar"].to_numpy(float) if "n_lembar" in df.columns else np.ones(len(df))
    a = np.c_[df["l_cut_mm"], df["l_travel_mm"], df["n_pierce"], nl].astype(float)
    t = df["waktu_ukur_s"].to_numpy(float)
    coef, *_ = np.linalg.lstsq(a, t, rcond=None)
    pred = a @ coef
    ss_res = float(np.sum((t - pred) ** 2))
    ss_tot = float(np.sum((t - t.mean()) ** 2)) or 1.0
    res = {
        "v_cut_mm_s": 1 / coef[0] if coef[0] > 0 else float("nan"),
        "v_travel_mm_s": 1 / coef[1] if coef[1] > 0 else float("nan"),
        "t_pierce_s": float(coef[2]),
        "t_overhead_s": float(coef[3]),
        "R2": 1 - ss_res / ss_tot,
        "MAPE_waktu_pct": mape(t, pred),
    }
    return res


def mape(actual, pred) -> float:
    a = np.asarray(actual, float)
    p = np.asarray(pred, float)
    ok = a != 0
    return float(100 * np.mean(np.abs(a[ok] - p[ok]) / np.abs(a[ok])))


def validate(pred: pd.DataFrame, measured: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """pred: indikator SANOF (kolom label, t_total_s, energi_kwh).
    measured: kolom label + waktu_ukur_s dan/atau energi_ukur_wh."""
    m = measured.merge(pred[["label", "t_total_s", "energi_kwh"]], on="label", how="left")
    if m["t_total_s"].isna().any():
        hilang = ", ".join(m.loc[m["t_total_s"].isna(), "label"].astype(str))
        raise ValueError(f"Label tidak ditemukan pada hasil SANOF: {hilang}")
    out = {}
    if "waktu_ukur_s" in m.columns:
        m["galat_waktu_pct"] = 100 * (m["t_total_s"] - m["waktu_ukur_s"]) / m["waktu_ukur_s"]
        out["MAPE_waktu_pct"] = mape(m["waktu_ukur_s"], m["t_total_s"])
    if "energi_ukur_wh" in m.columns:
        m["energi_prediksi_wh"] = m["energi_kwh"] * 1000
        m["galat_energi_pct"] = 100 * (m["energi_prediksi_wh"] - m["energi_ukur_wh"]) / m["energi_ukur_wh"]
        out["MAPE_energi_pct"] = mape(m["energi_ukur_wh"], m["energi_prediksi_wh"])
    return m, out
