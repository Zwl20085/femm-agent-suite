"""Live acceptance of the machine templates (ipm flat / v, spm_outer) with default parameters.

pytest -m live tests/live/test_live_templates.py [-s prints the measured table]

Per model: (a) meshes, solves, health check without FAIL; (b) mean torque over a full period of the
operating point = 3/2 p (psi_d i_q - psi_q i_d) from the FEM flux linkages within 3 %; (c) balanced
open-circuit flux linkage, non-zero back-EMF fundamental with the electrical period 360/p; (d) cogging
period 360/lcm(Q, 2p); (e) ipm Lq > Ld, spm_outer Ld ~ Lq within 10 %; (f) the metadata estimate within
its stated tolerance.
"""
import math

import numpy as np
import pytest

from femm_agent import diagnostics, experiments as ex, ipc, templates

pytestmark = pytest.mark.live

MODELS = {"ipm_v": ("ipm", {}), "ipm_flat": ("ipm", {"layout": "flat"}), "spm_outer": ("spm_outer", {})}
RESULTS: dict = {}


@pytest.fixture(scope="module")
def link(femm_install):
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49870))
    yield lk
    lk.close()


@pytest.fixture(scope="module", autouse=True)
def table():
    yield
    if RESULTS:
        keys = sorted({k for v in RESULTS.values() for k in v})
        print("\n\nmeasured (tests/live/test_live_templates.py)")
        print("| quantity | " + " | ".join(RESULTS) + " |")
        print("|---|" + "---|" * len(RESULTS))
        for k in keys:
            cells = []
            for m in RESULTS:
                v = RESULTS[m].get(k)
                cells.append("" if v is None else (f"{v:.6g}" if isinstance(v, float) else str(v)))
            print(f"| {k} | " + " | ".join(cells) + " |")


@pytest.fixture(scope="module", params=list(MODELS))
def model(request, link, tmp_path_factory):
    tag = request.param
    name, params = MODELS[tag]
    d = tmp_path_factory.mktemp(tag)
    path = (d / f"{tag}.fem").as_posix()
    meta = templates.build(link, name, path, **params)
    age = meta["rotor_method"] == "age"
    rot = {"method": "age", "gap_boundary": "AGE", "gap_side": meta["air_gap_rotor_side"]} if age else {"method": "rotate"}
    RESULTS.setdefault(tag, {})
    return {"tag": tag, "meta": meta, "path": path, "age": age, "rot": rot, "dir": d, "cache": {},
            "common": {"out_dir": d / "exp", "restore_path": path}, "res": RESULTS[tag]}


def _drive(meta, i_d, i_q):
    return dict(meta["drive"], id=i_d, iq=i_q)


def _back_emf(link, m):
    if "emf" not in m["cache"]:
        meta = m["meta"]
        m["cache"]["emf"] = ex.back_emf(link, meta["rotate_groups"], poles=meta["poles"], steps=36, rpm=1000,
                                        **m["rot"], **m["common"])
    return m["cache"]["emf"]


def test_a_meshes_solves_and_health_check_has_no_fail(link, model):
    meta, path = model["meta"], model["path"]
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    groups = {} if model["age"] else {"rotor_groups": meta["torque_groups"], "stator_groups": [2, 3]}
    hc = diagnostics.run(link, path, **groups)
    link.call("mo_close")
    model["res"].update({"a_elements": hc["facts"]["elements"], "a_verdict": hc["summary"]["verdict"]})
    assert hc["facts"]["elements"] > 5000
    assert hc["summary"]["verdict"] != "FAIL", hc["summary"]["failing"]


@pytest.mark.parametrize("i_d,i_q", [(0.0, 10.0), (-10.0, 10.0)])
def test_b_mean_torque_matches_dq_flux_linkage(link, model, i_d, i_q):
    meta = model["meta"]
    if meta["kind"] == "spm_outer" and i_d:
        pytest.skip("the brief asks for the mixed operating point on the ipm only")
    p = meta["pole_pairs"]
    if meta["kind"] == "ipm":
        # integral-slot (q = 2) winding: rotor + currents repeat every 60 deg elec (measured equal to the
        # full electrical period within 0.01 % on ipm_v), 13 points, 5 deg elec apart
        stop, steps = 360.0 / (6 * p), 13
    else:
        stop, steps = 360.0 / p, 73                  # full electrical period, 5 deg elec apart
    r = ex.torque_vs_angle(link, meta["rotate_groups"], start=0.0, stop=stop, steps=steps,
                           drive=_drive(meta, i_d, i_q), torque_groups=meta["torque_groups"], **model["rot"],
                           **model["common"])
    cols = r["columns"]
    rows = r["rows"][:-1]                            # end point = start point of the next period
    t_fem = sum(x[cols.index("torque_Nm")] for x in rows) / len(rows)
    t_dq = sum(x[cols.index("torque_dq_Nm")] for x in rows) / len(rows)
    err = t_fem / t_dq - 1
    key = f"b_id{i_d:+g}_iq{i_q:+g}"
    model["res"].update({f"{key}_T_fem_Nm": t_fem, f"{key}_T_dq_Nm": t_dq, f"{key}_rel_diff": err})
    assert t_dq > 0.1
    assert abs(err) < 0.03, (t_fem, t_dq)


def test_c_back_emf_balanced_with_the_electrical_period(link, model):
    meta = model["meta"]
    r = _back_emf(link, model)
    s = r["summary"]
    bal = next(c for c in r["health"] if c["name"] == "three_phase_balance")
    psi_a = np.array([row[2] for row in r["rows"]])           # one electrical period, 36 samples
    spec = np.abs(np.fft.rfft(psi_a))
    model["res"].update({"c_balance": bal["value"], "c_emf1_A_V_at_1000rpm": s["emf_fundamental_peak_V"]["A"],
                         "c_psi1_A_Wb": s["psi_fundamental_Wb"]["A"], "c_psi_dominant_order": int(np.argmax(spec[1:]) + 1)})
    assert bal["ok"] and bal["value"] < 0.03
    assert all(v > 1.0 for v in s["emf_fundamental_peak_V"].values())
    assert int(np.argmax(spec[1:])) + 1 == 1                   # fundamental period = the swept 360/p mech
    assert s["electrical_frequency_Hz"] == pytest.approx(meta["pole_pairs"] * 1000 / 60)
    anti = next(c for c in r["health"] if c["name"] == "half_wave_antisymmetry")
    assert anti["ok"], anti


def test_d_cogging_period(link, model):
    meta = model["meta"]
    Q, P = meta["slots"], meta["poles"]
    r = ex.cogging(link, meta["rotate_groups"], slots=Q, poles=P, steps=41, periods=2,
                   torque_groups=meta["torque_groups"], **model["rot"], **model["common"])
    period = 360.0 / math.lcm(Q, P)
    tq = np.array([row[1] for row in r["rows"]])
    one, two = tq[:20], tq[20:40]
    rep = float(np.max(np.abs(one - two)) / np.ptp(tq))
    amp = np.abs(np.fft.rfft(one))
    model["res"].update({"d_period_deg": r["summary"]["period_deg"], "d_peak_to_peak_Nm": float(np.ptp(tq)),
                         "d_repeat_mismatch": rep, "d_dominant_order_per_period": int(np.argmax(amp[1:]) + 1)})
    assert r["summary"]["period_deg"] == pytest.approx(period) == pytest.approx(meta["estimate"]["cogging_period_deg"])
    assert rep < 0.1                                           # T(theta + period) = T(theta)
    assert int(np.argmax(amp[1:])) + 1 == 1                    # and not a shorter period


@pytest.mark.parametrize("i_d", [5.0, -5.0])
def test_e_dq_inductances(link, model, i_d):
    meta = model["meta"]
    kw = ({"gap_boundary": "AGE", "gap_side": meta["air_gap_rotor_side"]} if model["age"]
          else {"torque_groups": meta["torque_groups"]})
    r = ex.inductance(link, dq=dict(meta["drive"], id=i_d, iq=5.0), **kw, **model["common"])
    ld, lq = r["summary"]["Ld_H"], r["summary"]["Lq_H"]
    model["res"].update({f"e_Ld_H_id{i_d:+g}": ld, f"e_Lq_H_id{i_d:+g}": lq, f"e_Lq_over_Ld_id{i_d:+g}": lq / ld})
    assert ld > 0 and lq > 0
    if meta["kind"] == "ipm":
        assert lq > ld
    else:
        assert abs(lq / ld - 1) < 0.10


def test_f_estimate_within_stated_tolerance(link, model):
    meta = model["meta"]
    est = meta["estimate"]
    tol = est["tolerance"]
    psi = _back_emf(link, model)["summary"]["psi_fundamental_Wb"]["A"]
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    r, p, n = meta["probe_gap_radius_mm"], meta["pole_pairs"], 360
    br = []
    for k in range(n):
        th = 2 * math.pi * k / n
        v = link.call("mo_getpointvalues", r * math.cos(th), r * math.sin(th))
        br.append(v[1] * math.cos(th) + v[2] * math.sin(th))
    link.call("mo_close")
    b1 = float(np.abs(np.fft.rfft(br))[p] * 2 / n)
    model["res"].update({"f_psi_fem_Wb": psi, "f_psi_est_Wb": est["psi_pm_peak_Wb"],
                         "f_psi_ratio": psi / est["psi_pm_peak_Wb"], "f_B1_fem_T": b1,
                         "f_B1_est_T": est["gap_B1_peak_T"], "f_B1_ratio": b1 / est["gap_B1_peak_T"]})
    assert abs(psi / est["psi_pm_peak_Wb"] - 1) <= tol["psi_pm_peak_Wb"]
    assert abs(b1 / est["gap_B1_peak_T"] - 1) <= tol["gap_B1_peak_T"]


def test_template_build_tool_live(tools):
    r = tools.ok("femm_template_build", name="ipm", params={"layout": "flat"}, session="tpl")
    assert r["template"] == "ipm" and r["air_gap_boundary"] == "AGE"
    s = tools.ok("femm_solve", session="tpl")
    assert s["checked"] is False and s["elements"] > 5000
    h = tools.ok("femm_health_check", session="tpl")
    assert h["summary"]["verdict"] != "FAIL"
