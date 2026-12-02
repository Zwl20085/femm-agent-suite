"""Findings of the independent review of the efficiency map (commit 5e18cfe), each reproduced first.
The live counterpart of finding 1 (iron loss on a sector) is in tests/live/test_live_efficiency_map.py."""
import math

import numpy as np
import pytest

from femm_agent import dqmap, experiments_dqmap as ed, performance as pf, preflight
from femm_agent.experiments_core import ExperimentInputError

P, I, V = 4, 20.0, 60.0


def mk(ld, lq, psim, idmin=-I, iqmax=I, n=9):
    ids = np.linspace(idmin, 0, n)
    iqs = np.linspace(-iqmax, iqmax, 2 * n - 1)
    Id, Iq = np.meshgrid(ids, iqs, indexing="ij")
    return pf.FluxMap(ids, iqs, psim + ld * Id, lq * Iq, P)


# ----------------------------------------------------------------------------- 1: sector volumes

def test_1_element_volumes_scale_to_the_full_machine():
    area = np.array([2.0, 3.0])                       # mm^2
    v1 = dqmap.element_volumes(area, depth=50.0, unit_m=1e-3, flux_scale=1)
    v4 = dqmap.element_volumes(area, depth=50.0, unit_m=1e-3, flux_scale=4)
    assert np.allclose(v1, area * 50 * 1e-9) and np.allclose(v4, 4 * v1)


# ----------------------------------------------------------------------------- 2: sector footing

def test_2_dq_and_efficiency_columns_are_full_machine_on_a_sector():
    cols = ["speed_rpm", "torque_Nm", "id_A", "iq_A", "i_A", "v_V", "power_factor", "P_shaft_W", "P_cu_W",
            "P_fe_stator_W", "efficiency", "region"]
    fm = preflight.full_machine("efficiency_map", {"psi_pm_Wb": 0.1, "peak_efficiency": 0.95}, 2, True, cols)
    assert set(fm["columns"]["full_machine"]) >= {"v_V", "P_cu_W", "P_fe_stator_W", "efficiency", "torque_Nm"}
    assert not fm["columns"]["as_drawn"]
    assert fm["summary"]["psi_pm_Wb"] == 0.1                  # not scaled again
    dm = preflight.full_machine("dq_map", {"psi_pm_Wb": 0.1, "Ld_incremental_at_0_H": 1e-3}, 2, True,
                                ["id_A", "iq_A", "psi_d_Wb", "psi_q_Wb", "torque_fem_Nm", "torque_dq_Nm", "kind"])
    assert {"psi_d_Wb", "psi_q_Wb"} <= set(dm["columns"]["full_machine"]) and not dm["columns"]["as_drawn"]
    assert dm["summary"]["Ld_incremental_at_0_H"] == 1e-3


# ----------------------------------------------------------------------------- 3: region labels

def test_3_no_mtpv_where_it_cannot_occur():
    """SPM L = 3 mH, psi_m 0.1 Wb, I_max 20 A: psi_m / L = 33 A > I_max, so MTPV is impossible.
    Before: partial-load voltage-limited rows were labelled MTPV."""
    L = 3e-3
    d = pf.Drive(mk(L, L, 0.1), i_max=I, v_max=V)
    wb, _ = d.base_speed_w()
    rpm = 1.5 * wb / P * 60 / (2 * math.pi)
    rows = pf.performance_map(d, [rpm], [2.0, 5.0, 8.0])
    assert rows and all(r["region"] != "MTPV" for r in rows)
    assert {r["region"] for r in rows} <= {"FW", "MTPA"}
    assert any(r["region"] == "FW" for r in rows)          # voltage-limited partial load is field weakening
    env = pf.envelope(d, [rpm * f for f in (0.5, 1.0, 1.05, 1.1)])
    assert all(e.get("region") != "MTPV" for e in env if e.get("torque"))


def test_3_mtpv_where_it_occurs():
    """Salient, psi_m / Ld = 16.7 A < I_max: at high speed the envelope is MTPV (current below the limit,
    on the max-torque-per-volt curve: torque maximal along the voltage ellipse)."""
    ld, lq, psim = 6e-3, 12e-3, 0.1
    d = pf.Drive(mk(ld, lq, psim), i_max=I, v_max=V)
    wb, _ = d.base_speed_w()
    e = pf.envelope(d, [20 * wb / P * 60 / (2 * math.pi)])[0]
    assert e["region"] == "MTPV" and e["i"] < 0.99 * I
    # max torque per volt: on the ellipse |psi| = V/w (R = 0) the point is the torque maximum over the flux angle
    w = 20 * wb
    x = np.linspace(0, math.pi, 2_000_001)
    pd, pq = (V / w) * np.cos(x), (V / w) * np.sin(x)
    t = 1.5 * P * (pd * (pq / lq) - pq * ((pd - psim) / ld))
    k = int(np.argmax(t))
    assert e["torque"] == pytest.approx(float(t[k]), rel=1e-4)        # fine-mesh resolution ~1e-5
    assert abs(math.atan2(e["psi_q"], e["psi_d"]) - x[k]) < 1e-2
    rows = pf.performance_map(d, [20 * wb / P * 60 / (2 * math.pi)], [0.5 * e["torque"]])
    assert rows[0]["region"] == "FW"                          # partial load at that speed is not MTPV


# ----------------------------------------------------------------------------- 4: MTPA angle bound

def test_4_map_with_iq_range_below_i_max():
    d = pf.Drive(mk(2e-3, 5e-3, 0.1, -20, 16), i_max=I, v_max=V)
    assert d.map_limited
    m = d.mtpa(I)
    assert m["iq"] <= 16 + 1e-9 and m["torque"] > 0
    w, _ = d.base_speed_w()                                   # before: interpolation error
    assert w > 0


def test_4_current_circle_outside_the_map_is_refused():
    d = pf.Drive(mk(2e-3, 5e-3, 0.1, -5, 5), i_max=I, v_max=V)
    with pytest.raises(pf.PerformanceInputError) as e:
        d.mtpa(I)
    assert "does not reach" in str(e.value)


# ----------------------------------------------------------------------------- 5: map reuse

def _map(**over):
    ids = np.linspace(-10, 0, 4)
    iq = np.linspace(-10, 10, 7)
    Id, Iq = np.meshgrid(ids, iq, indexing="ij")
    pd, pq = 0.1 + 2e-3 * Id, 5e-3 * Iq
    m = {"id_A": ids, "iq_A": iq, "psi_d_Wb": pd, "psi_q_Wb": pq, "torque_fem_Nm": pf.dq_torque_grid(pd, pq, ids, iq, 2),
         "torque_dq_Nm": pf.dq_torque_grid(pd, pq, ids, iq, 2), "pole_pairs": 2, "angles_deg": [-10.0, 0.0, 10.0],
         "measured_iq_A": iq[3:]}
    meta = {"theta0_deg": 0.0, "flux_scale_to_full_machine": 1, "i_max_A": 10.0, "circuits": ["A", "B", "C"],
            "model_signature": "abc", "checks": []}
    meta.update(over)
    return m, meta


def test_5_map_meta_travels_inside_the_npz(tmp_path):
    m, meta = _map()
    files = dqmap.save_map(m, tmp_path / "flux_map.npz", meta)
    (tmp_path / "flux_map.json").unlink()                     # the npz alone must carry the identity
    back = dqmap.load_map(files["map_npz"])
    assert back["meta"]["format"] == dqmap.MAP_FORMAT and back["meta"]["model_signature"] == "abc"


def test_5_reuse_is_validated(tmp_path):
    m, meta = _map()
    dqmap.save_map(m, tmp_path / "flux_map.npz", meta)
    back = dqmap.load_map(tmp_path / "flux_map.npz")
    ok = {"pole_pairs": 2, "flux_scale": 1, "circuits": ["A", "B", "C"], "model_signature": "abc"}
    assert dqmap.check_reuse(back, i_max=10.0, **ok) == []
    assert any("i_max" in w for w in dqmap.check_reuse(back, i_max=15.0, **ok))     # warning, not refusal
    for k, v in (("flux_scale", 2), ("circuits", ["U", "V", "W"]), ("model_signature", "zzz"), ("pole_pairs", 3)):
        with pytest.raises(ExperimentInputError):
            dqmap.check_reuse(back, i_max=10.0, **{**ok, k: v})
    old = dict(back, meta={**back["meta"], "format": "femm-agent dq map 1"})
    with pytest.raises(ExperimentInputError):
        dqmap.check_reuse(old, i_max=10.0, **ok)


def test_5_model_signature_ignores_currents_only():
    class M:
        header = {"Depth": 50, "LengthUnits": "millimeters"}

        def __init__(self, amps, mu):
            self._c = [{"CircuitName": "A", "TotalAmps_re": amps, "CircuitType": 1}]
            self._m = [{"BlockName": "Steel", "Mu_x": mu}]

        def materials(self):
            return self._m

        def block_labels(self):
            return [{"x": 1.0, "y": 2.0, "material": "Steel"}]

        def circuits(self):
            return self._c

        def boundaries(self):
            return []

        def points(self):
            return [(0.0, 0.0)]

    assert dqmap.model_signature(M(0, 1000)) == dqmap.model_signature(M(5.0, 1000))
    assert dqmap.model_signature(M(0, 1000)) != dqmap.model_signature(M(0, 2000))


# ----------------------------------------------------------------------------- 6: loss steps

def test_6_iron_loss_without_slots_or_steps_is_refused():
    with pytest.raises(ExperimentInputError) as e:
        ed.efficiency_map(None, poles=4, i_max=10, v_dc=100, r_phase=0.1, iron_loss="m19_femm_example",
                          gap_boundary="AGE")
    assert "slots" in str(e.value) and "loss_steps" in e.value.hint


def test_6_resolved_orders_are_stated():
    txt = dqmap.resolved_orders(24, slots=24, pole_pairs=2)
    assert "11" in txt and "13" in txt and "NOT" in txt             # 24 steps: up to order 11, 13 aliases
    assert "NOT" not in dqmap.resolved_orders(36, slots=24, pole_pairs=2)


# ----------------------------------------------------------------------------- 7: solve budget

def test_7_solve_budget_is_checked_before_femm():
    assert dqmap.planned_solves(7, 7, 3, mirror=True) == 7 * 7 * 3 + 6
    with pytest.raises(ExperimentInputError) as e:
        ed.dq_map(None, i_max=10, poles=4, n_id=50, n_iq=50, positions=100, gap_boundary="AGE")
    assert "solves" in str(e.value) and "max_solves" in e.value.hint
    with pytest.raises(ExperimentInputError):
        ed.efficiency_map(None, poles=4, i_max=10, v_dc=100, r_phase=0.1, n_id=25, n_iq=25, positions=4,
                          gap_boundary="AGE")


# ----------------------------------------------------------------------------- 8: resistance with parallel paths

def test_8_series_turns_per_path_and_parallel_paths():
    kw = dict(turns_per_phase=80, slot_area_mm2=63, conductors_per_slot=20, stack_mm=50, end_length_mm=30,
              fill_factor=0.45)
    r1 = pf.phase_resistance(**kw)["R_ohm"]
    r2 = pf.phase_resistance(**kw, parallel_paths=2)["R_ohm"]
    # two paths of 80 series turns each, same conductor: half the resistance of one path
    assert r2 == pytest.approx(r1 / 2, rel=1e-12)


# ----------------------------------------------------------------------------- 9: doubts

def test_9_doubts_name_temperature_min_current_and_quadrant():
    d = ed.efficiency_doubts(coeffs=None, r_info={"source": "estimated", "temperature_c": 20.0, "assumptions": "x",
                                                  "note": "y"}, mech=False, slots=24, p=2, steps=36, loss_grid=3,
                             voltage_limit="V_dc / sqrt(3)", map_limited=False, failed=False)
    text = " ".join(d)
    assert "20 C" in text and "1.3" in text
    assert "minimum current" in text and "motoring" in text


# ----------------------------------------------------------------------------- 10: independent references

def exact_r0(ld, lq, psim, w, n=400_001):
    """R = 0 envelope by parametrising the current circle and the voltage ellipse (reviewer's reference)."""
    g = np.linspace(math.pi / 2, math.pi, n)
    idd, iqq = I * np.cos(g), I * np.sin(g)
    v = w * np.hypot(psim + ld * idd, lq * iqq)
    best = np.where(v <= V, 1.5 * P * (psim * iqq + (ld - lq) * idd * iqq), -np.inf).max()
    a = np.linspace(0, math.pi, n)
    pd, pq = V / w * np.cos(a), V / w * np.sin(a)
    idd, iqq = (pd - psim) / ld, pq / lq
    t2 = np.where(np.hypot(idd, iqq) <= I, 1.5 * P * (pd * iqq - pq * idd), -np.inf).max()
    return max(best, t2)


@pytest.mark.parametrize("ld, lq, psim", [(2e-3, 5e-3, 0.1), (6e-3, 12e-3, 0.1), (8e-3, 8e-3, 0.1)])
def test_10_envelope_against_circle_and_ellipse_parametrisation(ld, lq, psim):
    d = pf.Drive(mk(ld, lq, psim), i_max=I, v_max=V)
    wb, _ = d.base_speed_w()
    wm = d.max_speed_w()
    for f in (1.2, 1.6, 2.0, 4.0, 20.0):
        w = f * wb
        if wm and w >= 0.999 * wm:
            continue
        te = exact_r0(ld, lq, psim, w)
        assert d.max_torque_point(w)["torque"] == pytest.approx(te, rel=5e-3), f
