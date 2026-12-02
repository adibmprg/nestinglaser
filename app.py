"""Antarmuka grafis SANOF.

    streamlit run app.py
"""
import io
import shutil
import tempfile
import zipfile
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from sanof.models import EconomicProfile, MachineProfile, MaterialProfile
from sanof.pipeline import DEFAULT_NESTING, run
from sanof.validation import calibrate_time, validate

ROOT = Path(__file__).resolve().parent
PROFIL = ROOT / "profil"
CONTOH = ROOT / "contoh"

st.set_page_config(page_title="SANOF", layout="wide")
st.title("SANOF")
st.caption("Sustainable Acrylic Nesting Optimization Framework: nesting, urutan potong, "
           "energi, biaya, emisi, dan pemilihan tata letak dengan TOPSIS")


def profile_editor(label, cls, prefix, prefer=None):
    files = sorted(PROFIL.glob(f"{prefix}*.yaml"))
    idx = next((i for i, p in enumerate(files) if prefer and prefer in p.stem), 0)
    pick = st.selectbox(label, files, index=idx, format_func=lambda p: p.stem)
    data = yaml.safe_load(pick.read_text(encoding="utf-8")) or {}
    vals = {}
    with st.expander(f"Ubah nilai {label.lower()}"):
        for k, f in cls.__dataclass_fields__.items():
            v = data.get(k, f.default)
            if isinstance(v, str) or f.type in ("str", str):
                vals[k] = st.text_input(k, str(v), key=f"{prefix}{k}")
            else:
                vals[k] = st.number_input(k, value=float(v), key=f"{prefix}{k}", format="%.4f")
    return vals


with st.sidebar:
    st.header("Profil")
    mesin = profile_editor("Mesin", MachineProfile, "mesin_", prefer="epilog")
    material = profile_editor("Material", MaterialProfile, "material_", prefer="a4")
    ekonomi = profile_editor("Ekonomi", EconomicProfile, "ekonomi")
    st.header("Nesting")
    ns = dict(DEFAULT_NESTING)
    ns["spasi_mm"] = st.number_input("Jarak antarkomponen (mm)", 0.0, 20.0, 2.0, 0.5)
    rot = st.selectbox("Rotasi yang diizinkan", ["0/90/180/270", "0/180", "tanpa rotasi"])
    ns["rotasi"] = {"0/90/180/270": [0, 90, 180, 270], "0/180": [0, 180], "tanpa rotasi": [0]}[rot]
    ns["populasi"] = st.number_input("Populasi GA", 4, 60, 12)
    ns["generasi"] = st.number_input("Generasi GA", 1, 200, 10)
    ns["batas_waktu_s"] = st.number_input("Batas waktu nesting (detik)", 10, 7200, 120)
    ns["jumlah_alternatif"] = st.number_input("Jumlah alternatif tata letak", 3, 30, 10)
    ns["seed"] = st.number_input("Seed acak", 0, 9999, 1)
    ns["inti_prosesor"] = 0 if st.checkbox("Pakai semua inti prosesor", True) else 1

tab_run, tab_val = st.tabs(["Jalankan optimasi", "Kalibrasi dan validasi"])

with tab_run:
    st.subheader("1. Komponen")
    up = st.file_uploader("Unggah desain (SVG atau DXF, satuan mm)", type=["svg", "dxf"], accept_multiple_files=True)
    use_demo = st.checkbox("Pakai contoh 4 produk Angsana", value=not up)
    work = Path(st.session_state.setdefault("work", tempfile.mkdtemp(prefix="sanof_")))
    files = []
    if up:
        (work / "unggah").mkdir(exist_ok=True)
        for f in up:
            p = work / "unggah" / f.name
            p.write_bytes(f.getbuffer())
            files.append(p)
    if use_demo:
        big = material["panjang_lembar_mm"] >= 1000
        files += sorted((CONTOH / ("ukuran_asli" if big else "ukuran_a4")).glob("*.svg"))
    if files:
        default_q = {"gantungan_kunci": 60, "medali": 30, "papan_nomor_rumah": 10, "plakat": 4} \
            if material["panjang_lembar_mm"] >= 1000 else {"gantungan_kunci": 6, "medali": 4, "papan_nomor_rumah": 1, "plakat": 0}
        tab = pd.DataFrame({"berkas": [p.name for p in files],
                            "jumlah": [default_q.get(p.stem, 1) for p in files]})
        tab = st.data_editor(tab, disabled=["berkas"], hide_index=True, width="stretch")
    st.subheader("2. Pembanding (opsional)")
    base = st.file_uploader("Tata letak operator atau hasil DeepNest (SVG/DXF, satu berkas per lembar)",
                            type=["svg", "dxf"], accept_multiple_files=True, key="base")
    base_name = st.text_input("Nama pembanding", "Operator")

    if st.button("Jalankan SANOF", type="primary", disabled=not files):
        out = work / "hasil"
        shutil.rmtree(out, ignore_errors=True)
        prof = work / "profil"
        prof.mkdir(exist_ok=True)
        for nm, d in (("mesin", mesin), ("material", material), ("ekonomi", ekonomi)):
            (prof / f"{nm}.yaml").write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        cfg = {"nama": "GUI", "keluaran": str(out), "nesting": ns,
               "profil": {k: str(prof / f"{k}.yaml") for k in ("mesin", "material", "ekonomi")},
               "komponen": [{"berkas": str(p), "jumlah": int(q)} for p, q in zip(files, tab["jumlah"]) if int(q) > 0]}
        if base:
            (work / "baseline").mkdir(exist_ok=True)
            bfiles = []
            for f in base:
                p = work / "baseline" / f.name
                p.write_bytes(f.getbuffer())
                bfiles.append(str(p))
            cfg["baseline"] = [{"nama": base_name, "berkas": bfiles}]
        bar = st.progress(0.0, "Nesting...")
        logbox = st.empty()
        lines = []

        def log(m):
            lines.append(m)
            logbox.code("\n".join(lines))

        try:
            st.session_state["res"] = run(cfg, log=log,
                                          progress=lambda g, n: bar.progress(g / n, f"Generasi GA {g}/{n}"))
            bar.progress(1.0, "Selesai")
        except Exception as e:  # tampilkan pesan yang bisa dipahami pengguna
            st.error(f"Gagal: {e}")

    res = st.session_state.get("res")
    if res:
        out = res["out"]
        ind = res["indicators"]
        s = res["summary"]
        best = next(iter(s["terpilih"].values()))
        r = ind[ind["label"] == best].iloc[0]
        st.subheader("3. Hasil")
        c = st.columns(5)
        c[0].metric("Layout terpilih (S1)", best)
        c[1].metric("Utilisasi", f"{r['utilisasi_pct']:.1f} %")
        c[2].metric("Energi", f"{r['energi_kwh'] * 1000:.1f} Wh")
        c[3].metric("Biaya", f"Rp {r['biaya_total_rp']:,.0f}".replace(",", "."))
        c[4].metric("Emisi", f"{r['emisi_total_kgco2e']:.3f} kg CO2e")
        st.write("Terpilih per skenario: " + "; ".join(f"**{k}**: {v}" for k, v in s["terpilih"].items()))
        a, b = st.columns([3, 2])
        a.image(str(out / "tata_letak" / f"{best}.png"))
        b.image(str(out / "pareto_utilisasi_energi.png"))
        t1, t2, t3, t4, t5 = st.tabs(["Perbandingan", "Indikator", "TOPSIS", "Sensitivitas", "Semua tata letak"])
        t1.dataframe(res["comparison"], width="stretch")
        t2.dataframe(ind, width="stretch")
        for name, df in res["scenarios"].items():
            t3.markdown(f"**{name}**")
            t3.dataframe(df, width="stretch")
        t4.dataframe(res["sensitivity"], width="stretch")
        lab = t5.selectbox("Tata letak", list(ind["label"]) + [p.stem for p in (out / "tata_letak").glob("baseline_*.png")])
        t5.image(str(out / "tata_letak" / f"{lab}.png"))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in out.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(out))
        st.download_button("Unduh semua hasil (ZIP: Excel, gambar, berkas potong SVG/DXF)", buf.getvalue(),
                           "hasil_sanof.zip", "application/zip")

with tab_val:
    st.subheader("Kalibrasi waktu mesin")
    st.markdown("CSV berkolom `l_cut_mm, l_travel_mm, n_pierce, waktu_ukur_s` (opsional `n_lembar`), "
                "satu baris per job uji. Nilai L dan n diambil dari kolom yang sama di `indikator.csv`.")
    f = st.file_uploader("CSV job uji", type="csv", key="kal")
    if f:
        try:
            r = calibrate_time(pd.read_csv(f))
            st.table(pd.DataFrame([r]).T.rename(columns={0: "nilai"}))
            st.info("Salin v_cut_mm_s, v_travel_mm_s, t_pierce_s, t_overhead_s ke profil mesin.")
        except Exception as e:
            st.error(str(e))
    st.subheader("Validasi prediksi")
    st.markdown("Isi `templat_pengukuran.csv` dari folder hasil (kolom `label, waktu_ukur_s, energi_ukur_wh`).")
    fi = st.file_uploader("indikator.csv", type="csv", key="ind")
    fm = st.file_uploader("pengukuran.csv", type="csv", key="ukur")
    if fi and fm:
        try:
            tab, mp = validate(pd.read_csv(fi), pd.read_csv(fm).dropna(how="all", subset=None))
            for k, v in mp.items():
                st.metric(k.replace("_", " "), f"{v:.2f} %")
            st.dataframe(tab, width="stretch")
        except Exception as e:
            st.error(str(e))
