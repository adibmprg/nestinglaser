"""Antarmuka grafis SANOF.

    streamlit run app.py
"""
import hashlib
import io
import json
import shutil
import tempfile
import time
import zipfile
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

# Preset kecepatan nesting: (populasi GA, generasi GA, batas waktu detik)
MODE = {
    "Cepat": (8, 5, 45),
    "Standar": (12, 10, 120),
    "Teliti": (20, 30, 600),
}
# Preset sparrow: (jumlah run/alternatif, detik per run)
SPARROW = {"Cepat": (3, 10), "Standar": (4, 30), "Teliti": (6, 90)}
MODE_INFO = {
    "Cepat": "hasil dalam hitungan detik untuk A4; ±1 menit untuk lembar besar",
    "Standar": "keseimbangan waktu dan kualitas (disarankan)",
    "Teliti": "pencarian lebih luas; bisa beberapa menit",
}

st.set_page_config(page_title="SANOF – Nesting Akrilik", page_icon=":material/content_cut:", layout="wide")


def _fmt(v):
    v = float(v)
    return "%.4f" if 0 < abs(v) < 1 else "%.2f"


def profile_editor(label, cls, prefix, prefer=None):
    files = sorted(PROFIL.glob(f"{prefix}*.yaml"))
    idx = next((i for i, p in enumerate(files) if prefer and prefer in p.stem), 0)
    pick = st.selectbox(label, files, index=idx, format_func=lambda p: p.stem.replace("_", " "))
    data = yaml.safe_load(pick.read_text(encoding="utf-8")) or {}
    vals = {}
    with st.expander(f"Ubah nilai {label.lower()}"):
        for k, f in cls.__dataclass_fields__.items():
            v = data.get(k, f.default)
            key = f"{pick.stem}:{k}"
            if isinstance(v, str) or f.type in ("str", str):
                vals[k] = st.text_input(k, str(v), key=key)
            else:
                vals[k] = st.number_input(k, value=float(v), key=key, format=_fmt(v))
    return vals


def signature(*objs):
    return hashlib.sha1(json.dumps(objs, sort_keys=True, default=str).encode()).hexdigest()


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Profil")
    mesin = profile_editor("Mesin", MachineProfile, "mesin_", prefer="epilog")
    material = profile_editor("Material", MaterialProfile, "material_", prefer="a4")
    ekonomi = profile_editor("Ekonomi", EconomicProfile, "ekonomi")

    st.header("Nesting")
    metode = st.selectbox("Metode nesting", ["Sparrow (state of the art)", "BLF + algoritma genetika"],
                          help="Sparrow: Gardeyn, Vanden Berghe & Wauters (2025). BLF + GA: metode dasar SANOF.")
    mode = st.segmented_control("Mode", list(MODE), default="Standar", key="mode") or "Standar"
    st.caption(MODE_INFO[mode])
    pop0, gen0, lim0 = MODE[mode]
    ns = dict(DEFAULT_NESTING)
    ns["metode"] = "sparrow" if metode.startswith("Sparrow") else "blf_ga"
    ns["sparrow_jalan"], ns["sparrow_waktu_s"] = SPARROW[mode]
    ns["spasi_mm"] = st.number_input("Jarak antarkomponen (mm)", 0.0, 20.0, 2.0, 0.5,
                                     help="Masukkan lebar kerf + toleransi.")
    rot = st.selectbox("Rotasi yang diizinkan", ["0/90/180/270", "0/180", "tanpa rotasi"])
    ns["rotasi"] = {"0/90/180/270": [0, 90, 180, 270], "0/180": [0, 180], "tanpa rotasi": [0]}[rot]
    with st.expander("Pengaturan lanjutan"):
        if ns["metode"] == "sparrow":
            ns["sparrow_jalan"] = st.number_input("Jumlah run sparrow (alternatif)", 1, 20, ns["sparrow_jalan"], key=f"spr_{mode}")
            ns["sparrow_waktu_s"] = st.number_input("Detik per run sparrow", 2, 600, ns["sparrow_waktu_s"], key=f"spt_{mode}")
        ns["populasi"] = st.number_input("Populasi GA", 4, 60, pop0, key=f"pop_{mode}")
        ns["generasi"] = st.number_input("Generasi GA", 1, 200, gen0, key=f"gen_{mode}")
        ns["batas_waktu_s"] = st.number_input("Batas waktu nesting (detik)", 10, 7200, lim0, key=f"lim_{mode}")
        ns["jumlah_alternatif"] = st.number_input("Jumlah alternatif tata letak", 3, 30, 10)
        ns["seed"] = st.number_input("Seed acak", 0, 9999, 1)
        ns["inti_prosesor"] = 0 if st.checkbox("Pakai semua inti prosesor", True) else 1

# ------------------------------------------------------------------ main
st.title("SANOF")
st.caption("Sustainable Acrylic Nesting Optimization Framework: nesting, urutan potong, "
           "energi, biaya, emisi, dan pemilihan tata letak dengan TOPSIS")

tab_run, tab_val, tab_help = st.tabs(["Jalankan optimasi", "Kalibrasi dan validasi", "Panduan"])

with tab_run:
    st.subheader("1. Komponen")
    up = st.file_uploader("Unggah desain (SVG atau DXF, satuan mm)", type=["svg", "dxf"],
                          accept_multiple_files=True,
                          help="Teks harus sudah dikonversi menjadi kurva. Kontur di dalam kontur lain dibaca sebagai lubang.")
    use_demo = st.checkbox("Pakai contoh desain", value=not up)
    demo_set = st.radio("Set contoh", ["Produk umum (gantungan kunci, medali, papan nomor, plakat)",
                                       "Ganci Aiya: pesanan UMKM 200 buah"],
                        horizontal=True, label_visibility="collapsed") if use_demo else ""
    aiya = demo_set.startswith("Ganci")
    work = Path(st.session_state.setdefault("work", tempfile.mkdtemp(prefix="sanof_")))
    files = []
    if up:
        (work / "unggah").mkdir(exist_ok=True)
        for f in up:
            p = work / "unggah" / f.name
            p.write_bytes(f.getbuffer())
            files.append(p)
    big = material["panjang_lembar_mm"] >= 1000
    if use_demo:
        sub = "ganci_aiya" if aiya else ("ukuran_asli" if big else "ukuran_a4")
        files += sorted((CONTOH / sub).glob("*.svg"))
        if aiya and material["panjang_lembar_mm"] < 2000:
            st.info("Pesanan ini dipotong pada lembar 1220 × 2440 mm. Pilih material **akrilik 2mm 1220x2440**, "
                    "mesin **co2 umkm ganci**, ekonomi **ekonomi umkm**, dan mode **Cepat** di panel kiri.")

    tab = pd.DataFrame({"berkas": [], "jumlah": []})
    if files:
        default_q = {"gantungan_kunci": 60, "medali": 30, "papan_nomor_rumah": 10, "plakat": 4} if big \
            else {"gantungan_kunci": 6, "medali": 4, "papan_nomor_rumah": 1, "plakat": 0}
        if aiya:
            default_q = {"kanguru": 80, "komodo": 80, "koala": 20, "kanguru_komodo": 20}
        tab = pd.DataFrame({"berkas": [p.name for p in files],
                            "jumlah": [default_q.get(p.stem, 1) for p in files]})
        tab = st.data_editor(tab, disabled=["berkas"], hide_index=True, width="stretch",
                             column_config={"jumlah": st.column_config.NumberColumn(min_value=0, step=1)},
                             key=f"qty_{big}_{aiya}_{len(files)}")
    else:
        st.info("Unggah desain atau centang contoh produk untuk mulai.")

    with st.expander("2. Pembanding (opsional): tata letak operator atau DeepNest"):
        base = st.file_uploader("SVG/DXF, satu berkas per lembar", type=["svg", "dxf"],
                                accept_multiple_files=True, key="base")
        base_name = st.text_input("Nama pembanding", "Operator")

    qty = [int(q) if pd.notna(q) else 0 for q in tab["jumlah"]]
    n_parts = sum(qty)
    if ns["metode"] == "sparrow" and n_parts <= 30:
        ns["sparrow_waktu_s"] = min(ns["sparrow_waktu_s"], 5)  # pesanan kecil cepat konvergen
    if files:
        if ns["metode"] == "sparrow":
            est = f"±{ns['sparrow_jalan'] * ns['sparrow_waktu_s'] + 0.3 * n_parts:.0f} detik"
        else:
            est = "beberapa detik" if n_parts <= 30 else f"hingga ±{ns['batas_waktu_s'] + 0.4 * n_parts:.0f} detik"
        st.caption(f"{n_parts} komponen pada lembar {material['panjang_lembar_mm']:.0f} × "
                   f"{material['lebar_lembar_mm']:.0f} mm · mode {mode} · perkiraan waktu {est}")
        if n_parts > 60 and mode != "Cepat":
            st.warning("Jumlah komponen banyak. Untuk percobaan, pilih mode **Cepat** di panel kiri.")

    sig = signature(mesin, material, ekonomi, ns, [p.name for p in files], qty,
                    [f.name for f in base or []], base_name)
    run_clicked = st.button("Jalankan SANOF", type="primary", disabled=not files or n_parts == 0,
                            icon=":material/play_arrow:")

    if run_clicked:
        old = st.session_state.get("res")
        if old and old["sig"] == sig:
            st.toast("Hasil untuk pengaturan ini sudah ada di bawah.")
        else:
            st.session_state.pop("res", None)
            out = work / "hasil"
            shutil.rmtree(out, ignore_errors=True)
            prof = work / "profil"
            prof.mkdir(exist_ok=True)
            for nm, d in (("mesin", mesin), ("material", material), ("ekonomi", ekonomi)):
                (prof / f"{nm}.yaml").write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
            cfg = {"nama": "SANOF web", "keluaran": str(out), "nesting": ns,
                   "profil": {k: str(prof / f"{k}.yaml") for k in ("mesin", "material", "ekonomi")},
                   "komponen": [{"berkas": str(p), "jumlah": q} for p, q in zip(files, qty) if q > 0]}
            if base:
                (work / "baseline").mkdir(exist_ok=True)
                bfiles = []
                for f in base:
                    p = work / "baseline" / f.name
                    p.write_bytes(f.getbuffer())
                    bfiles.append(str(p))
                cfg["baseline"] = [{"nama": base_name, "berkas": bfiles}]

            t0 = time.perf_counter()
            with st.status("Menjalankan SANOF…", expanded=True) as status:
                bar = st.progress(0.0, "Membaca desain…")
                logbox = st.empty()
                lines = []

                def log(m):
                    if " Hasil di " in m:
                        m = m.split(" Hasil di ")[0]
                    lines.append(m)
                    logbox.code("\n".join(lines), language=None)

                def prog(g, n):
                    unit = "run" if ns["metode"] == "sparrow" else "generasi"
                    bar.progress(min(g / n, 1.0), f"Nesting: {unit} {g}/{n} · {time.perf_counter() - t0:.0f} detik")

                try:
                    res = run(cfg, log=log, progress=prog)
                    bar.progress(1.0, "Menyiapkan unduhan…")
                    out = res["out"]
                    zbuf = io.BytesIO()
                    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
                        for p in out.rglob("*"):
                            if p.is_file():
                                z.write(p, p.relative_to(out))
                    res["zip"] = zbuf.getvalue()
                    res["xlsx"] = (out / "hasil_sanof.xlsx").read_bytes()
                    res["sig"] = sig
                    st.session_state["res"] = res
                    status.update(label=f"Selesai dalam {time.perf_counter() - t0:.1f} detik",
                                  state="complete", expanded=False)
                except Exception as e:  # tampilkan pesan yang bisa dipahami pengguna
                    status.update(label="Gagal", state="error", expanded=True)
                    st.error(f"Gagal: {e}")

    res = st.session_state.get("res")
    if res:
        out = res["out"]
        ind = res["indicators"]
        s = res["summary"]
        best = next(iter(s["terpilih"].values()))
        r = ind[ind["label"] == best].iloc[0]
        st.subheader("3. Hasil")
        if res["sig"] != sig:
            st.info("Pengaturan sudah berubah sejak hasil ini dibuat. Klik **Jalankan SANOF** untuk memperbarui.")
        c = st.columns(5)
        c[0].metric("Layout terpilih (S1)", best)
        c[1].metric("Utilisasi", f"{r['utilisasi_pct']:.1f} %",
                    help=f"Kotak pembatas. Lebar penuh: {r.get('utilisasi_lebar_penuh_pct', float('nan')):.1f} %")
        c[2].metric("Energi", f"{r['energi_kwh'] * 1000:.1f} Wh")
        c[3].metric("Biaya", f"Rp {r['biaya_total_rp']:,.0f}".replace(",", "."))
        c[4].metric("Emisi (kg CO₂e)", f"{r['emisi_total_kgco2e']:.3f}")
        st.write("Terpilih per skenario: " + "; ".join(f"**{k}**: {v}" for k, v in s["terpilih"].items()))
        d1, d2, _ = st.columns([2, 2, 3])
        d1.download_button("Unduh semua hasil (ZIP)", res["zip"], "hasil_sanof.zip", "application/zip",
                           icon=":material/download:", width="stretch",
                           help="Excel, gambar tata letak, dan berkas potong SVG/DXF")
        d2.download_button("Unduh Excel", res["xlsx"], "hasil_sanof.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           icon=":material/table:", width="stretch")
        a, b = st.columns([3, 2])
        a.image(str(out / "tata_letak" / f"{best}.png"), caption=f"Tata letak terpilih {best} dan urutan potong")
        b.image(str(out / "pareto_utilisasi_energi.png"), caption="Front Pareto utilisasi–energi")
        t1, t2, t3, t4, t5 = st.tabs(["Perbandingan", "Indikator", "TOPSIS", "Sensitivitas", "Semua tata letak"])
        t1.dataframe(res["comparison"], width="stretch")
        t2.dataframe(ind, width="stretch", hide_index=True)
        for name, df in res["scenarios"].items():
            t3.markdown(f"**{name}**")
            t3.dataframe(df, width="stretch")
        t4.dataframe(res["sensitivity"], width="stretch")
        labs = list(ind["label"]) + [p.stem for p in sorted((out / "tata_letak").glob("baseline_*.png"))]
        lab = t5.selectbox("Tata letak", labs)
        t5.image(str(out / "tata_letak" / f"{lab}.png"))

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
    st.markdown("Isi `templat_pengukuran.csv` dari ZIP hasil (kolom `label, waktu_ukur_s, energi_ukur_wh`).")
    fi = st.file_uploader("indikator.csv", type="csv", key="ind")
    fm = st.file_uploader("pengukuran.csv", type="csv", key="ukur")
    if fi and fm:
        try:
            tab_v, mp = validate(pd.read_csv(fi), pd.read_csv(fm).dropna(how="all", subset=None))
            for k, v in mp.items():
                st.metric(k.replace("_", " "), f"{v:.2f} %")
            st.dataframe(tab_v, width="stretch")
        except Exception as e:
            st.error(str(e))

with tab_help:
    st.markdown("""
**Alur singkat**

1. Pilih profil **mesin**, **material**, dan **ekonomi** di panel kiri. Angka bisa diubah lewat *Ubah nilai …*.
2. Unggah desain SVG/DXF (satuan mm, teks sudah menjadi kurva) atau pakai contoh produk, lalu isi jumlah tiap komponen.
3. Pilih mode nesting (**Cepat**, **Standar**, **Teliti**) lalu klik **Jalankan SANOF**.
4. Baca hasil: layout terpilih TOPSIS, front Pareto, dan tabel indikator. Unduh ZIP untuk Excel dan berkas potong SVG/DXF.

**Arti skenario bobot (utilisasi, energi, biaya, emisi)**

* S1 Seimbang 0,25 / 0,25 / 0,25 / 0,25
* S2 Prioritas material 0,40 / 0,20 / 0,20 / 0,20
* S3 Prioritas lingkungan 0,20 / 0,30 / 0,20 / 0,30

**Catatan**: parameter mesin dan ekonomi bawaan masih nilai sementara sampai karakterisasi selesai.
Berkas yang diunggah hanya dipakai selama sesi dan tidak disimpan.
""")
