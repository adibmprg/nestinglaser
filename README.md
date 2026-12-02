# SANOF

**Sustainable Acrylic Nesting Optimization Framework**: program nesting akrilik untuk laser cutting yang sekaligus menghitung energi, biaya, dan emisi setiap tata letak, lalu memilih tata letak terbaik dengan TOPSIS.

| Lapisan | Isi | Modul |
|---|---|---|
| 1. Bangkitkan | Membaca desain SVG/DXF, nesting *bottom-left fill* + algoritma genetika, menyimpan banyak alternatif tata letak | `geometry.py`, `nesting.py` |
| 2. Hitung | Urutan potong (lubang dulu, *nearest neighbour* + 2-opt), panjang potong L_c, perpindahan L_t, pierce, waktu, energi, biaya, emisi (Pers. 2.1–2.8) | `sequencing.py`, `models.py` |
| 3. Putuskan | TOPSIS tiga skenario bobot, sensitivitas bobot, front Pareto utilisasi–energi, perbandingan dengan baseline | `mcdm.py`, `pipeline.py` |
| Pendukung | Impor tata letak operator/DeepNest, kalibrasi waktu mesin, validasi MAPE, laporan Excel, gambar, berkas potong SVG/DXF | `baseline.py`, `validation.py`, `report.py` |

## Versi web (Streamlit Community Cloud)

Repository ini bisa dijalankan langsung sebagai website:

1. Masuk ke https://share.streamlit.io dengan akun GitHub, klik **Create app**.
2. Pilih repository `nestinglaser`, branch `main`, main file `app.py`.
3. Di **Advanced settings** pilih Python **3.12**, lalu **Deploy**.

Catatan: server gratis memiliki CPU kecil. Untuk lembar besar (2 x 1 m) kurangi *Generasi GA* atau *Batas waktu nesting*. Hasil tidak disimpan di server; unduh ZIP hasil setelah selesai.

## 1. Instalasi

### macOS

1. Pasang **Python 3.12** dari https://www.python.org/downloads/macos/ (pilih *macOS 64-bit universal2 installer*). Setelah selesai, klik dua kali *Install Certificates.command* di folder Applications › Python 3.12.
2. Ekstrak `SANOF_v0.1.zip`, misalnya ke folder Documents.
3. Klik dua kali **`pasang_mac.command`** (cukup sekali). Bila macOS menolak membukanya ("unidentified developer"), klik kanan berkas › **Open** › **Open**. Pemasangan selesai bila muncul `10 passed` dan `SANOF siap`.
4. Untuk memakai SANOF, klik dua kali **`buka_sanof_mac.command`**. Browser akan terbuka. Tutup jendela Terminal untuk menghentikan program.

Untuk baris perintah, buka Terminal di folder SANOF lalu aktifkan dulu: `source .venv/bin/activate`. Di Mac, perintahnya memakai garis miring biasa, misalnya `python -m sanof jalankan proyek/uji_a4_lab_mis.yaml`.

### Windows

1. Pasang **Python 3.11 atau 3.12** dari python.org. Saat instalasi centang *Add Python to PATH*.
2. Ekstrak folder `sanof` ini, misalnya ke `D:\sanof`.
3. Buka *Command Prompt* di folder tersebut lalu jalankan:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

4. Uji instalasi: `python -m pytest -q` (harus muncul `10 passed`).

Setiap kali membuka Command Prompt baru, aktifkan lagi dengan `.venv\Scripts\activate`.

## 2. Cara pakai

### a. Antarmuka grafis (disarankan)

```
streamlit run app.py
```

Browser akan terbuka. Pilih profil mesin, material, dan ekonomi di panel kiri, unggah desain SVG/DXF, isi jumlah tiap komponen, lalu klik **Jalankan SANOF**. Hasil bisa diunduh sebagai ZIP. Tab *Kalibrasi dan validasi* dipakai setelah pengambilan data.

### b. Baris perintah

Contoh di bawah memakai garis miring terbalik (Windows); di Mac ganti `\` dengan `/`.

```
python -m sanof jalankan proyek\uji_a4_lab_mis.yaml     # validasi awal di Lab MIS (A4)
python -m sanof jalankan proyek\angsana_2x1m.yaml       # pesanan Angsana Akrilik (2 x 1 m)
python -m sanof info contoh\ukuran_asli\medali.svg     # ukuran, luas, panjang potong, jumlah kontur
python -m sanof kalibrasi data_uji_waktu.csv           # menaksir v_cut, v_travel, t_pierce, t_overhead
python -m sanof validasi hasil\uji_a4_lab_mis\indikator.csv pengukuran.csv   # MAPE waktu dan energi
```

## 3. Berkas masukan

**Desain komponen (SVG atau DXF, satuan mm).** Satu berkas boleh berisi satu atau beberapa komponen. Kontur di dalam kontur lain dibaca sebagai lubang (dipotong lebih dulu). Ekspor dari CorelDRAW/Illustrator/Inkscape dalam satuan mm; teks harus sudah dikonversi menjadi kurva. Garis gravir (*engrave*) sebaiknya dihapus dari berkas nesting karena SANOF hanya menghitung kontur potong.

**Profil (`profil/*.yaml`).** Semua angka yang ditandai SEMENTARA harus diganti dengan data lapangan:

| Berkas | Isi yang harus diganti |
|---|---|
| `mesin_epilog_lab_mis.yaml` | daya tiap mode dari wattmeter Tacklife; v_cut, v_travel, t_pierce, t_overhead dari `sanof kalibrasi` |
| `mesin_angsana.yaml` | merek/tipe/daya tabung/ukuran bed, lalu karakterisasi yang sama |
| `material_*.yaml` | harga beli per lembar, cast/extruded (faktor emisi 4,77 atau 4,38), panjang sisa minimum yang masih disimpan UMKM |
| `ekonomi.yaml` | golongan tarif PLN, upah operator + penyusutan mesin per jam, faktor emisi listrik resmi terbaru |

**Proyek (`proyek/*.yaml`).** Daftar berkas desain beserta jumlahnya, profil yang dipakai, pengaturan nesting, dan pembanding opsional:

```yaml
baseline:
  - nama: Operator
    berkas: ../baseline/operator_lembar1.svg   # tata letak buatan operator atau hasil DeepNest
```

Tata letak pembanding dibaca apa adanya (posisi komponen tidak diubah). Bila berkasnya memuat persegi panjang seukuran lembar, persegi itu dipakai sebagai acuan. Komponen dikenali dari luasnya (toleransi 2 %). Urutan potongnya disusun dengan aturan SANOF yang sama agar perbandingan adil.

## 4. Keluaran (folder `hasil/<proyek>/`)

| Berkas | Isi |
|---|---|
| `hasil_sanof.xlsx` | Ringkasan, Perbandingan baseline, Indikator semua alternatif, TOPSIS S1–S3, Sensitivitas bobot, Parameter |
| `tata_letak/Lxx.png` | gambar tiap alternatif dengan urutan potong dan jalur perpindahan |
| `pareto_utilisasi_energi.png` | front Pareto dan alternatif terpilih |
| `berkas_potong/*.svg`, `*.dxf` | berkas siap potong untuk layout terpilih tiap skenario (garis merah hairline, urutan path = urutan potong) |
| `indikator.csv` | indikator per alternatif (dipakai untuk validasi) |
| `templat_pengukuran.csv` | templat isian waktu dan energi hasil ukur |

## 5. Alur penelitian dengan SANOF

1. **Karakterisasi Epilog (Lab MIS).** Potong 8–10 pola uji A4 dengan variasi L_c, L_t, dan jumlah pierce. Catat waktu (stopwatch/video) dan daya tiap mode. Jalankan `sanof info`/`sanof jalankan` untuk mendapatkan L_c, L_t, n_p tiap pola, lalu `sanof kalibrasi`. Masukkan hasilnya ke profil mesin.
2. **Validasi A4.** Jalankan `proyek/uji_a4_lab_mis.yaml`, potong beberapa layout (misalnya terpilih, utilisasi maksimum, dan satu dari ujung Pareto), ukur waktu dan energi, isi `templat_pengukuran.csv`, lalu `sanof validasi`. Target MAPE mengikuti proposal.
3. **Angsana Akrilik.** Ulangi karakterisasi untuk mesin UMKM, ganti contoh dengan desain asli, jalankan pesanan nyata, dan bandingkan dengan tata letak operator (masukkan sebagai `baseline`).

## 6. Catatan teknis

* Arah panjang lembar = sumbu x. Komponen dipadatkan ke kiri sehingga sisa lembar ada di kanan. Luas terpakai = (n_lembar − 1)·A_lembar + lebar·L_used (Pers. 2.1); bila sisa lebih pendek dari `sisa_minimum_terpakai_mm`, seluruh lembar dihitung terpakai.
* Jarak antarkomponen (`spasi_mm`) diterapkan sebagai offset ½ spasi pada kontur luar. Masukkan lebar kerf ke dalam spasi.
* Nesting memakai semua inti prosesor bila jumlah komponen ≥ 20. Pada lembar 2 x 1 m dengan ±100 komponen, satu kali jalan (12 × 10 GA) butuh sekitar 2 menit pada laptop 4 inti. Kurangi `generasi` atau isi `batas_waktu_s` bila terlalu lama.
* Bentuk di folder `contoh/` hanyalah pendekatan untuk menguji program, bukan desain asli UMKM.
* Uji otomatis ada di `tests/` (`python -m pytest -q`): luas dan panjang potong dari SVG, tidak ada komponen bertumpuk, aturan sisa lembar, urutan lubang sebelum kontur luar, persamaan model, TOPSIS, Pareto, impor baseline bolak-balik, dan kalibrasi.
