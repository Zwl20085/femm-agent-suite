"""dq map / efficiency map: the pure parts (rotor positions, checks, file format, resistance from
template metadata, Studio offers, input refusal before any FEMM call). FEMM runs are in
tests/live/test_live_efficiency_map.py."""
import math

import numpy as np
import pytest

from femm_agent import dqmap, experiments_dqmap as ed, performance as pf, reporting
from femm_agent.experiments_core import ExperimentInputError
from femm_agent.studio import offers

IPM_META = {"kind": "ipm", "template": "ipm", "slots": 24, "pole_pairs": 2, "poles": 4, "turns_per_slot": 20,
            "coil_span": None, "circuits": ["A", "B", "C"], "rotate_groups": [1], "torque_groups": [1],
            "air_gap_boundary": "AGE", "air_gap_rotor_side": "inner", "rotor_method": "age", "magnet": "N42",
            "steel": "M-19 14 mil", "theta0_deg": 0.0, "center": [0.0, 0.0], "depth_mm": 50.0,
            "radii_mm": {"bore": 36.0}, "estimate": {"psi_pm_peak_Wb": 0.12},
            "parameters": {"slot_w": 4.5, "slot_depth": 14.0, "tip_h": 1.0, "depth": 50.0}}


def linear_map_dict(ld=2e-3, lq=5e-3, psi_m=0.1, p=2, n=5, i_max=10.0, torque_err=0.0):
    ids = np.linspace(-i_max, 0, n)
    iq = np.linspace(-i_max, i_max, 2 * n - 1)
    Id, Iq = np.meshgrid(ids, iq, indexing="ij")
    pd, pq = psi_m + ld * Id, lq * Iq
    tdq = pf.dq_torque_grid(pd, pq, ids, iq, p)
    return {"id_A": ids, "iq_A": iq, "psi_d_Wb": pd, "psi_q_Wb": pq, "torque_dq_Nm": tdq,
            "torque_fem_Nm": tdq * (1 + torque_err), "pole_pairs": p, "angles_deg": [-10.0, 0.0, 10.0],
            "mirrored": True, "measured_iq_A": iq[n - 1:], "symmetry": []}


def test_positions_are_symmetric_and_span_60_elec():
    a = dqmap.positions_deg(2, 3, 60.0)
    assert a == pytest.approx([-10.0, 0.0, 10.0])
    assert dqmap.positions_deg(5, 2) == pytest.approx([-3.0, 3.0])
    assert dqmap.positions_deg(2, 1) == [0.0]
    with pytest.raises(ExperimentInputError):
        dqmap.positions_deg(2, 0)


def test_loss_steps_cover_slot_harmonics():
    assert dqmap.loss_steps_default(24, 2) == 36          # Q/p = 12: harmonics 11, 13 below Nyquist 18
    assert dqmap.loss_steps_default(12, 2) == 24
    assert dqmap.loss_steps_default(12, 5) == 24
    assert dqmap.loss_steps_default(None, 2) == 24


def test_checks_on_synthetic_maps():
    good = linear_map_dict()
    fm = pf.FluxMap.from_dict(good)
    assert dqmap.check_torque(good)["ok"] is True
    assert dqmap.check_integrability(fm)["ok"] is True
    bad = linear_map_dict(torque_err=0.05)
    c = dqmap.check_torque(bad)
    assert c["ok"] is False and c["value"] == pytest.approx(0.05 / 1.05, rel=1e-6)
    assert dqmap.check_symmetry(good)["ok"] is None                 # nothing solved at -iq
    sym = dict(good, symmetry=[{"id_A": -5.0, "iq_A": -10.0, "psi_d_Wb": 0.09, "psi_q_Wb": -0.05,
                                "torque_fem_Nm": -3.0, "mirror_psi_d_Wb": 0.0905, "mirror_psi_q_Wb": -0.05,
                                "mirror_torque_Nm": -3.03}])
    c = dqmap.check_symmetry(sym)
    assert c["ok"] is True and c["value"] == pytest.approx(0.03 / 3.03, rel=1e-6)   # torque error dominates
    # a d/q mix-up (psi_d depending on iq without the matching psi_q(id)) fails integrability
    swapped = dict(good, psi_d_Wb=good["psi_d_Wb"] + 3e-3 * np.meshgrid(good["id_A"], good["iq_A"], indexing="ij")[1])
    assert dqmap.check_integrability(pf.FluxMap.from_dict(swapped))["ok"] is False


def test_map_file_roundtrip(tmp_path):
    m = linear_map_dict()
    files = dqmap.save_map(m, tmp_path / "flux_map.npz", {"pole_pairs": 2, "theta0_deg": 0.0, "checks": []})
    back = dqmap.load_map(files["map_json"])
    assert back["pole_pairs"] == 2 and np.allclose(back["psi_q_Wb"], m["psi_q_Wb"])
    assert back["meta"]["format"] == dqmap.MAP_FORMAT and "amplitude-invariant" in back["meta"]["conventions"]["dq"]
    with pytest.raises(ExperimentInputError):
        dqmap.load_map(tmp_path / "nope.npz")


def test_winding_from_template_hand_numbers():
    w = ed.winding_from_template(IPM_META)
    # 20 turns/slot x 24 slots / 6 = 80 turns per phase; slot 4.5 x 14 = 63 mm^2; span Q/2p = 6 slots
    r_mid = 36.0 + 1.0 + 7.0
    pitch = 6 * 2 * math.pi * r_mid / 24
    assert w["turns_per_phase"] == 80 and w["slot_area_mm2"] == 63.0
    assert w["end_length_mm"] == pytest.approx(math.pi / 2 * pitch)
    r = pf.phase_resistance(**{k: v for k, v in w.items() if k != "note"})
    assert 0.2 < r["R_ohm"] < 0.5          # 0.31 ohm: end turns dominate a 50 mm stack
    outer = dict(IPM_META, kind="spm_outer", template="spm_outer", coil_span=1, slots=12, pole_pairs=5,
                 radii_mm={"bore": 40.0}, parameters={"slot_w": 4.5, "slot_depth": 7.0, "tip_h": 1.5, "depth": 50.0})
    wo = ed.winding_from_template(outer)
    assert wo["end_length_mm"] == pytest.approx(math.pi / 2 * 2 * math.pi * (40.0 - 1.5 - 3.5) / 12)


def test_efficiency_map_refuses_bad_input_before_femm():
    for kw, part in (({"i_max": 10}, "voltage limit"), ({"i_max": 10, "v_dc": 100}, "phase resistance"),
                     ({"i_max": 10, "v_dc": 100, "v_max": 50, "r_phase": 0.1}, "not both"),
                     ({"i_max": 10, "v_dc": 100, "r_phase": 0.1, "iron_loss": "guess"}, "preset"),
                     ({"i_max": 10, "v_dc": 100, "r_phase": 0.1, "iron_loss": "m19_femm_example", "method": "rotate"},
                      "method='age'")):
        with pytest.raises(ValueError) as e:
            ed.efficiency_map(None, poles=4, **kw)        # link None: any FEMM call would raise AttributeError
        assert part in str(e.value) and getattr(e.value, "tool_input", False)


def test_studio_offers_and_snippet_for_a_pm_machine():
    av = {o["id"]: o for o in offers.offers(IPM_META)}
    assert "dq_map" in av and "efficiency_map" in av
    d = offers.pm_drive_defaults(IPM_META)
    assert d["i_max"] == pytest.approx(float(f"{math.sqrt(2) * 6 * 0.45 * 63 / 20:.2g}"))
    assert d["iron_loss"] == "m19_femm_example"
    opts = offers.clean_options(av["efficiency_map"], {})
    name, args, kw = offers.call_spec("efficiency_map", opts, IPM_META)
    assert name == "experiments_dqmap.efficiency_map" and kw["gap_boundary"] == "AGE" and kw["slots"] == 24
    assert kw["iron_loss"] == "m19_femm_example" and kw["winding"]["turns_per_phase"] == 80
    assert kw["speed_max_rpm"] is None
    none = offers.call_spec("efficiency_map", {**opts, "iron_loss": "none"}, IPM_META)[2]
    assert none["iron_loss"] is None
    rot = dict(IPM_META, rotor_method="rotate", air_gap_boundary=None)
    eff = {o["id"]: o for o in offers.offers(rot)}["efficiency_map"]
    assert [o for o in eff["options"] if o["name"] == "iron_loss"][0]["choices"] == ["none"]
    src = offers.snippet("ipm", {"slots": 24}, [("efficiency_map", opts), ("dq_map", offers.clean_options(
        av["dq_map"], {}))], IPM_META, "0.3.0", "job")
    compile(src, "reproduce.py", "exec")
    assert "experiments_dqmap.efficiency_map(link" in src
    assert offers.resolve("experiments_dqmap.dq_map") is ed.dq_map


def test_studio_solve_limit_is_a_cross_option_check():
    eff = {o["id"]: o for o in offers.offers(IPM_META)}["efficiency_map"]
    assert eff["iron_solves"] == 9 * 36
    assert offers.dq_map_solves(7, eff["iron_solves"]) == 478              # the measured ipm default
    with pytest.raises(offers.OptionError) as e:
        offers.clean_options(eff, {"grid": 15})                             # 682 + 324 > 1000
    assert e.value.field == "grid" and "iron" in str(e.value)
    assert offers.clean_options(eff, {"grid": 15, "iron_loss": "none"})["grid"] == 15


def test_reporting_carries_experiment_doubts():
    d = reporting.doubts(experiments=[{"experiment": "efficiency_map", "health": [], "health_summary": {},
                                       "doubts": ["iron loss NOT included"]}], health_run=None)
    assert "efficiency_map: iron loss NOT included" in d
