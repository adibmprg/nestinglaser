"""Lapisan 3: Putuskan — TOPSIS, skenario bobot, sensitivitas, dan front Pareto."""
from __future__ import annotations

import numpy as np
import pandas as pd

# Kriteria SANOF: (kolom indikator, arah)
CRITERIA = [
    ("utilisasi_pct", "benefit"),
    ("energi_kwh", "cost"),
    ("biaya_total_rp", "cost"),
    ("emisi_total_kgco2e", "cost"),
]
CRITERIA_LABEL = {
    "utilisasi_pct": "Utilisasi",
    "energi_kwh": "Energi",
    "biaya_total_rp": "Biaya",
    "emisi_total_kgco2e": "Emisi",
}

SCENARIOS = {
    "S1 Seimbang": [0.25, 0.25, 0.25, 0.25],
    "S2 Prioritas material": [0.40, 0.20, 0.20, 0.20],
    "S3 Prioritas lingkungan": [0.20, 0.30, 0.20, 0.30],
}


def topsis(df: pd.DataFrame, weights, criteria=CRITERIA) -> pd.DataFrame:
    """TOPSIS (Hwang & Yoon, 1981), Pers. 2.9–2.13."""
    cols = [c for c, _ in criteria]
    w = np.asarray(weights, float)
    w = w / w.sum()
    x = df[cols].to_numpy(float)
    norm = np.sqrt((x ** 2).sum(axis=0))
    norm[norm == 0] = 1.0
    r = x / norm
    v = r * w
    benefit = np.array([d == "benefit" for _, d in criteria])
    a_pos = np.where(benefit, v.max(axis=0), v.min(axis=0))
    a_neg = np.where(benefit, v.min(axis=0), v.max(axis=0))
    d_pos = np.sqrt(((v - a_pos) ** 2).sum(axis=1))
    d_neg = np.sqrt(((v - a_neg) ** 2).sum(axis=1))
    denom = d_pos + d_neg
    cc = np.divide(d_neg, denom, out=np.full_like(d_neg, 0.5), where=denom > 0)
    out = pd.DataFrame({"label": df["label"].values, "D_plus": d_pos, "D_minus": d_neg, "CC": cc})
    out["peringkat"] = out["CC"].rank(ascending=False, method="min").astype(int)
    return out.sort_values("peringkat").reset_index(drop=True)


def run_scenarios(df: pd.DataFrame, scenarios=SCENARIOS) -> dict[str, pd.DataFrame]:
    return {name: topsis(df, w) for name, w in scenarios.items()}


def sensitivity(df: pd.DataFrame, base=(0.25, 0.25, 0.25, 0.25), steps=11) -> pd.DataFrame:
    """Mengubah bobot satu kriteria dari 0 sampai 1 (sisanya dibagi proporsional)
    dan mencatat alternatif peringkat pertama."""
    rows = []
    base = np.asarray(base, float)
    for j, (c, _) in enumerate(CRITERIA):
        for wj in np.linspace(0, 1, steps):
            others = np.delete(base, j)
            others = others / others.sum() * (1 - wj) if others.sum() > 0 else others
            w = np.insert(others, j, wj)
            res = topsis(df, w)
            rows.append({"kriteria": CRITERIA_LABEL[c], "bobot": round(wj, 2),
                         "terbaik": res.iloc[0]["label"], "CC_terbaik": res.iloc[0]["CC"]})
    return pd.DataFrame(rows)


def pareto_front(df: pd.DataFrame, x="utilisasi_pct", y="energi_kwh") -> pd.Series:
    """True untuk alternatif yang tidak didominasi (utilisasi maks, energi min)."""
    xs = df[x].to_numpy()
    ys = df[y].to_numpy()
    nd = []
    for i in range(len(df)):
        dominated = np.any((xs >= xs[i]) & (ys <= ys[i]) & ((xs > xs[i]) | (ys < ys[i])))
        nd.append(not dominated)
    return pd.Series(nd, index=df.index)
