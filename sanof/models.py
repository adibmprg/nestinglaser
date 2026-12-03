"""Model perhitungan SANOF (Pers. 2.1–2.8 pada proposal).

Semua parameter dibaca dari berkas profil YAML sehingga mesin, material, dan
data ekonomi dapat diganti tanpa mengubah kode.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import yaml

from .nesting import Layout
from .sequencing import CutPlan


@dataclass
class MaterialProfile:
    nama: str
    panjang_lembar_mm: float  # sumbu x
    lebar_lembar_mm: float  # sumbu y
    tebal_mm: float
    massa_jenis_g_cm3: float = 1.19
    harga_per_lembar_rp: float = 0.0
    faktor_emisi_kgco2e_per_kg: float = 4.77
    margin_tepi_mm: float = 5.0
    sisa_minimum_terpakai_mm: float = 0.0  # panjang sisa minimum yang masih disimpan UMKM
    metrik_area: str = "kotak"  # kotak pembatas (sisa ujung dan samping disimpan) atau lebar_penuh


@dataclass
class MachineProfile:
    nama: str
    p_idle_w: float  # P_idle: siaga (mesin menyala, tidak bergerak, tanpa laser)
    p_cut_w: float  # P_cut: saat memotong (total mesin, bukan daya optik)
    p_travel_w: float  # P_trav: saat berpindah tanpa laser
    p_aux_w: float  # P_aux: exhaust, kompresor, chiller (menyala sepanjang job)
    v_cut_mm_s: float  # kecepatan potong efektif hasil kalibrasi
    v_travel_mm_s: float  # kecepatan perpindahan efektif hasil kalibrasi
    t_pierce_s: float  # waktu per pierce
    t_overhead_s: float  # waktu tetap per job (homing, mulai, selesai)
    titik_asal_x_mm: float = 0.0
    titik_asal_y_mm: float = 0.0


@dataclass
class EconomicProfile:
    tarif_listrik_rp_per_kwh: float
    biaya_mesin_operator_rp_per_jam: float
    faktor_emisi_listrik_kgco2_per_kwh: float = 0.87


def _load(cls, path):
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    fields = cls.__dataclass_fields__.keys()
    return cls(**{k: v for k, v in data.items() if k in fields})


def load_material(path) -> MaterialProfile:
    return _load(MaterialProfile, path)


def load_machine(path) -> MachineProfile:
    return _load(MachineProfile, path)


def load_economic(path) -> EconomicProfile:
    return _load(EconomicProfile, path)


@dataclass
class Indicators:
    label: str
    n_lembar: int
    a_part_mm2: float
    a_used_mm2: float
    utilisasi_pct: float  # C1 (maks)
    utilisasi_lebar_penuh_pct: float
    limbah_mm2: float
    massa_limbah_kg: float
    l_cut_mm: float
    l_travel_mm: float
    n_pierce: int
    t_cut_s: float
    t_travel_s: float
    t_pierce_s: float
    t_total_s: float
    energi_kwh: float  # C2 (min)
    biaya_material_rp: float
    biaya_energi_rp: float
    biaya_waktu_rp: float
    biaya_total_rp: float  # C3 (min)
    emisi_listrik_kg: float
    emisi_material_kg: float
    emisi_total_kgco2e: float  # C4 (min)

    def as_dict(self):
        return asdict(self)


def evaluate(layout: Layout, plan: CutPlan, mat: MaterialProfile,
             mch: MachineProfile, eco: EconomicProfile) -> Indicators:
    s = layout.sheet
    a_sheet = s.area
    a_used = layout.used_area  # Pers. 2.1
    a_part = layout.part_area
    mu = a_part / a_used if a_used > 0 else 0.0  # Pers. 2.2
    waste = max(a_used - a_part, 0.0)
    m_w = waste * mat.tebal_mm * mat.massa_jenis_g_cm3 * 1e-6  # Pers. 2.3 (kg)

    t_cut = plan.cut_length / mch.v_cut_mm_s  # Pers. 2.4
    t_trav = plan.travel_length / mch.v_travel_mm_s
    t_pierce = plan.n_pierce * mch.t_pierce_s
    t0 = mch.t_overhead_s * layout.n_sheets
    t_total = t_cut + t_trav + t_pierce + t0  # Pers. 2.5

    e = (mch.p_cut_w * (t_cut + t_pierce) + mch.p_travel_w * t_trav
         + mch.p_idle_w * t0 + mch.p_aux_w * t_total) / 3.6e6  # Pers. 2.6

    c_mat = mat.harga_per_lembar_rp * a_used / a_sheet  # Pers. 2.7
    c_e = eco.tarif_listrik_rp_per_kwh * e
    c_t = eco.biaya_mesin_operator_rp_per_jam * t_total / 3600
    em_el = e * eco.faktor_emisi_listrik_kgco2_per_kwh  # Pers. 2.8
    em_mat = m_w * mat.faktor_emisi_kgco2e_per_kg

    return Indicators(
        label=layout.label, n_lembar=layout.n_sheets, a_part_mm2=a_part, a_used_mm2=a_used,
        utilisasi_pct=100 * mu, utilisasi_lebar_penuh_pct=100 * a_part / layout.full_width_area if layout.full_width_area else 0.0,
        limbah_mm2=waste, massa_limbah_kg=m_w,
        l_cut_mm=plan.cut_length, l_travel_mm=plan.travel_length, n_pierce=plan.n_pierce,
        t_cut_s=t_cut, t_travel_s=t_trav, t_pierce_s=t_pierce, t_total_s=t_total,
        energi_kwh=e, biaya_material_rp=c_mat, biaya_energi_rp=c_e, biaya_waktu_rp=c_t,
        biaya_total_rp=c_mat + c_e + c_t, emisi_listrik_kg=em_el, emisi_material_kg=em_mat,
        emisi_total_kgco2e=em_el + em_mat,
    )
