"""Antarmuka baris perintah SANOF.

    python -m sanof jalankan proyek/uji_a4.yaml
    python -m sanof info contoh/ukuran_a4/medali.svg
    python -m sanof kalibrasi data_uji_waktu.csv
    python -m sanof validasi hasil_uji_a4/indikator.csv pengukuran.csv
"""
import argparse
import sys

import pandas as pd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sanof", description="SANOF: nesting akrilik berkelanjutan")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("jalankan", help="menjalankan satu proyek (YAML)")
    a.add_argument("proyek")
    a = sub.add_parser("info", help="luas, panjang potong, dan jumlah kontur sebuah berkas")
    a.add_argument("berkas", nargs="+")
    a = sub.add_parser("kalibrasi", help="menaksir v_cut, v_travel, t_pierce, t_overhead dari job uji")
    a.add_argument("csv")
    a = sub.add_parser("validasi", help="MAPE prediksi waktu dan energi terhadap hasil ukur")
    a.add_argument("indikator_csv")
    a.add_argument("pengukuran_csv")
    args = ap.parse_args(argv)

    if args.cmd == "jalankan":
        from .pipeline import load_project, run
        run(load_project(args.proyek))
    elif args.cmd == "info":
        from .geometry import load_parts
        for f in args.berkas:
            for p in load_parts(f):
                b = p.polygon.bounds
                print(f"{p.name}: {b[2]:.1f} × {b[3]:.1f} mm, luas {p.area:.0f} mm², "
                      f"panjang potong {p.cut_length:.0f} mm, kontur/pierce {p.n_contours}")
    elif args.cmd == "kalibrasi":
        from .validation import calibrate_time
        res = calibrate_time(pd.read_csv(args.csv))
        for k, v in res.items():
            print(f"{k:16s} {v:.4f}")
        print("\nSalin v_cut_mm_s, v_travel_mm_s, t_pierce_s, t_overhead_s ke profil mesin.")
    elif args.cmd == "validasi":
        from .validation import validate
        tab, mapes = validate(pd.read_csv(args.indikator_csv), pd.read_csv(args.pengukuran_csv))
        print(tab.to_string(index=False))
        for k, v in mapes.items():
            print(f"{k}: {v:.2f} %")
    return 0


if __name__ == "__main__":
    sys.exit(main())
