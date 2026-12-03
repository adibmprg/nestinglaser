"""Uji otomatis SANOF: python -m pytest -q"""
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, box

from sanof import baseline
from sanof.geometry import Part, Sheet, load_parts, normalize
from sanof.mcdm import pareto_front, topsis
from sanof.models import EconomicProfile, MachineProfile, MaterialProfile, evaluate
from sanof.nesting import Nester
from sanof.report import export_cut_svg
from sanof.sequencing import plan_cuts
from sanof.validation import calibrate_time, mape

ROOT = Path(__file__).resolve().parents[1]


def write_svg(path, d, w, h):
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
                    f'viewBox="0 0 {w} {h}"><path d="{d}" fill="none" stroke="red"/></svg>')


def test_svg_square_with_hole(tmp_path):
    f = tmp_path / "kotak.svg"
    write_svg(f, "M 0,0 L 50,0 L 50,40 L 0,40 Z M 10,10 L 20,10 L 20,20 L 10,20 Z", 60, 50)
    (p,) = load_parts(f)
    assert p.area == pytest.approx(50 * 40 - 10 * 10, rel=1e-3)
    assert p.cut_length == pytest.approx(180 + 40, rel=1e-3)
    assert p.n_contours == 2


def test_svg_circle_area(tmp_path):
    f = tmp_path / "bulat.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                 '<circle cx="50" cy="50" r="30" fill="none" stroke="red"/></svg>')
    (p,) = load_parts(f)
    assert p.area == pytest.approx(math.pi * 30 ** 2, rel=5e-3)


def test_nesting_no_overlap_and_inside_sheet():
    parts = [Part("a", normalize(box(0, 0, 40, 30)), 6), Part("b", normalize(Point(0, 0).buffer(12)), 5)]
    sheet = Sheet(297, 210, 5)
    n = Nester(parts, sheet, spacing=2)
    lay = n.place(*n.default_genome())
    assert not lay.unplaced
    polys = [p.polygon for p in lay.placements]
    for i in range(len(polys)):
        b = polys[i].bounds
        assert b[0] >= 5 - 1e-6 and b[1] >= 5 - 1e-6 and b[2] <= 292 + 1e-6 and b[3] <= 205 + 1e-6
        for j in range(i + 1, len(polys)):
            assert polys[i].distance(polys[j]) >= 2 - 0.05
    assert lay.part_area == pytest.approx(6 * 1200 + 5 * math.pi * 144, rel=1e-2)


def test_used_area_and_offcut_rule():
    parts = [Part("a", normalize(box(0, 0, 100, 200)), 1)]
    lay = Nester(parts, Sheet(297, 210, 5, area_metric="lebar_penuh"), 2).place([0], [0])
    assert lay.used_length == pytest.approx(110)
    assert lay.used_area == pytest.approx(110 * 210)
    lay.sheet = Sheet(297, 210, 5, min_offcut=200, area_metric="lebar_penuh")  # sisa 187 mm < 200 mm
    assert lay.used_area == pytest.approx(297 * 210)


def test_bounding_box_area():
    parts = [Part("a", normalize(box(0, 0, 100, 50)), 1)]
    lay = Nester(parts, Sheet(297, 210, 5), 2).place([0], [0])
    assert lay.used_area == pytest.approx(110 * 60)  # kotak pembatas termasuk margin
    assert lay.full_width_area == pytest.approx(110 * 210)


def test_sequence_holes_first_and_lengths():
    poly = box(0, 0, 50, 40).difference(box(10, 10, 20, 20))
    parts = [Part("a", normalize(poly), 2)]
    lay = Nester(parts, Sheet(297, 210, 5), 2).place([0, 1], [0, 0])
    plan = plan_cuts(lay, (0, 0))
    assert plan.n_pierce == 4
    assert plan.cut_length == pytest.approx(2 * 220, rel=1e-6)
    for k in range(0, 4, 2):
        assert plan.steps[k].is_hole and not plan.steps[k + 1].is_hole
        assert plan.steps[k].placement == plan.steps[k + 1].placement


def test_model_equations():
    parts = [Part("a", normalize(box(0, 0, 100, 200)), 1)]
    lay = Nester(parts, Sheet(297, 210, 5), 2).place([0], [0])
    plan = plan_cuts(lay, (0, 0), return_home=False)
    mat = MaterialProfile("m", 297, 210, 2, 1.19, 15000, 4.77, 5)
    mch = MachineProfile("x", p_idle_w=100, p_cut_w=400, p_travel_w=200, p_aux_w=50,
                         v_cut_mm_s=20, v_travel_mm_s=200, t_pierce_s=0.5, t_overhead_s=10)
    eco = EconomicProfile(1500, 36000, 0.87)
    r = evaluate(lay, plan, mat, mch, eco)
    a_used = 110 * 210
    assert r.utilisasi_pct == pytest.approx(100 * 20000 / a_used)
    assert r.massa_limbah_kg == pytest.approx((a_used - 20000) * 2 * 1.19e-6)
    t_cut, t_tr = 600 / 20, plan.travel_length / 200
    t = t_cut + t_tr + 0.5 + 10
    assert r.t_total_s == pytest.approx(t)
    e = (400 * (t_cut + 0.5) + 200 * t_tr + 100 * 10 + 50 * t) / 3.6e6
    assert r.energi_kwh == pytest.approx(e)
    assert r.biaya_total_rp == pytest.approx(15000 * a_used / (297 * 210) + 1500 * e + 36000 * t / 3600)
    assert r.emisi_total_kgco2e == pytest.approx(0.87 * e + 4.77 * r.massa_limbah_kg)


def test_topsis_known_ranking():
    df = pd.DataFrame({"label": ["A", "B", "C"], "utilisasi_pct": [80, 70, 60],
                       "energi_kwh": [1.0, 1.0, 1.0], "biaya_total_rp": [100, 120, 140],
                       "emisi_total_kgco2e": [1.0, 1.2, 1.4]})
    res = topsis(df, [0.25] * 4)
    assert list(res["label"]) == ["A", "B", "C"]
    assert res.iloc[0]["CC"] == pytest.approx(1.0)
    assert res.iloc[-1]["CC"] == pytest.approx(0.0)


def test_pareto():
    df = pd.DataFrame({"utilisasi_pct": [70, 60, 65, 50], "energi_kwh": [2.0, 1.0, 2.5, 1.5]})
    assert list(pareto_front(df)) == [True, True, False, False]


def test_baseline_roundtrip(tmp_path):
    parts = load_parts(ROOT / "contoh/ukuran_a4/medali.svg", 3) + load_parts(ROOT / "contoh/ukuran_a4/gantungan_kunci.svg", 2)
    sheet = Sheet(297, 210, 5)
    n = Nester(parts, sheet, 2)
    lay = n.place(*n.default_genome())
    plan = plan_cuts(lay)
    (f,) = export_cut_svg(lay, plan, str(tmp_path / "l{sheet}.svg"))
    back = baseline.load_layout(f, sheet, parts)
    assert len(back.placements) == 5
    assert baseline.count_by_part(back, parts) == {"medali": 3, "gantungan_kunci": 2}
    assert back.utilization == pytest.approx(lay.utilization, rel=1e-2)


def test_calibration_recovers_parameters():
    rng = np.random.default_rng(0)
    lc, lt, npi = rng.uniform(300, 3000, 10), rng.uniform(100, 1500, 10), rng.integers(2, 40, 10)
    t = lc / 18 + lt / 250 + npi * 0.4 + 12
    res = calibrate_time(pd.DataFrame({"l_cut_mm": lc, "l_travel_mm": lt, "n_pierce": npi, "waktu_ukur_s": t}))
    assert res["v_cut_mm_s"] == pytest.approx(18, rel=1e-6)
    assert res["v_travel_mm_s"] == pytest.approx(250, rel=1e-6)
    assert res["t_pierce_s"] == pytest.approx(0.4, rel=1e-6)
    assert res["t_overhead_s"] == pytest.approx(12, rel=1e-6)
    assert mape([100, 200], [110, 180]) == pytest.approx(10)


def test_sparrow_generator_small():
    from sanof import sparrow_gen
    if not sparrow_gen.available():
        pytest.skip("spyrrow tidak terpasang")
    parts = [Part("a", normalize(box(0, 0, 40, 20)), 6)]
    lays = sparrow_gen.generate(parts, Sheet(297, 210, 5), 2.0, [0, 90], n_runs=1, time_per_run=2)
    assert lays and len(lays[0].placements) == 6
    polys = [p.polygon for p in lays[0].placements]
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            assert polys[i].distance(polys[j]) >= 2 - 0.05
