"""Live acceptance of the induction, inductor_ei, transformer and solenoid templates and of
experiments_induction.torque_vs_slip.

pytest -m live tests/live/test_live_templates2.py [-s prints the measured table]

induction (defaults: 36 slots / 28 semi-closed bars, 4 poles, 4 A, 50 Hz):
  (a) per slip T omega_sync s = bar loss within 5 % (WST torque vs block-integral losses);
  (b) |T(0)| < 1 % of the peak, T > 0 on 0 < s <= 1, one maximum;
  (c) three-phase flux-linkage balance within 3 % (one rotor position up to s = 0.1; averaged over one
      bar pitch at s = 0.2 / 0.5 / 1, where a frozen rotor position unbalances the slot leakage); the
      default one-position sweep reports the larger spreads as informational, no FAIL;
  (d) femm_health_check (diagnostics) not FAIL; the bar currents add to zero.
inductor_ei: W = W' = 1/2 L I^2 (linear) within 0.1 %; L vs the estimate within its tolerance; L(I)
  falls with current for M-19.
inductor_ei and solenoid defaults: femm_health_check not FAIL (W' < W in low-field steel is informational).
transformer (shell and core): open-circuit psi2/psi1 = N2/N1 within 1 %; M12 = M21 within 0.5 %
  (linear core); short-circuit leakage vs the window formula within its tolerance; health not FAIL.
solenoid: WST force vs virtual work within 5 % RMS over the stroke; force rises as the gap closes;
  the estimate within its tolerance at the built gap.
"""
import math

import pytest

from femm_agent import diagnostics, experiments as ex, experiments_induction as ei, ipc, templates
from femm_agent.experiments_core import Ops, as_complex, as_float

pytestmark = pytest.mark.live

RESULTS: dict = {}


@pytest.fixture(scope="module")
def link(femm_install):
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49890))
    yield lk
    lk.close()


@pytest.fixture(scope="module", autouse=True)
def table():
    yield
    if RESULTS:
        print("\n\nmeasured (tests/live/test_live_templates2.py)")
        for model, vals in RESULTS.items():
            for k, v in vals.items():
                print(f"| {model} | {k} | {v:.6g} |" if isinstance(v, float) else f"| {model} | {k} | {v} |")


def _res(model):
    return RESULTS.setdefault(model, {})


def _build(link, tmp_path_factory, name, tag, **params):
    d = tmp_path_factory.mktemp(tag)
    path = (d / f"{tag}.fem").as_posix()
    return templates.build(link, name, path, **params), path, d


def _health(link, path, **kw):
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, path, **kw)
    link.call("mo_close")
    return hc


# ============================================================================= induction

@pytest.fixture(scope="module")
def im(link, tmp_path_factory):
    meta, path, d = _build(link, tmp_path_factory, "induction", "induction")
    sweep = ei.torque_vs_slip(link, None, **meta["slip_test"], out_dir=d / "exp", restore_path=path)
    return {"meta": meta, "path": path, "dir": d, "sweep": sweep}


def _rows(r):
    return [dict(zip(r["columns"], row)) for row in r["rows"]]


def test_induction_a_airgap_power_balance(im):
    res = _res("induction")
    worst = 0.0
    w_sync = 2 * math.pi * 50 / 2
    for row in _rows(im["sweep"]):
        s = row["slip"]
        if s == 0:
            continue
        err = row["torque_Nm"] * w_sync * s / row["bar_loss_W"] - 1
        res[f"a_T*w*s/P_bar-1 @s={s:g}"] = err
        res[f"a_T_flux/T_loss-1 @s={s:g}"] = row["torque_from_flux_linkage_Nm"] / row["torque_from_bar_loss_Nm"] - 1
        worst = max(worst, abs(err))
    res["a_worst"] = worst
    assert worst <= 0.05


def test_induction_b_torque_slip_shape(im):
    rows = sorted(_rows(im["sweep"]), key=lambda r: r["slip"])
    t = [r["torque_Nm"] for r in rows]
    peak = max(t)
    k = t.index(peak)
    res = _res("induction")
    res.update({"b_T0_over_peak": abs(t[0]) / peak, "b_peak_Nm": peak, "b_slip_at_peak": rows[k]["slip"],
                "b_T_at_s1_Nm": t[-1]})
    assert rows[0]["slip"] == 0 and abs(t[0]) < 0.01 * peak
    assert all(x > 0 for x in t[1:])
    assert 0 < k < len(t) - 1
    assert all(t[i + 1] >= t[i] for i in range(k)) and all(t[i + 1] <= t[i] for i in range(k, len(t) - 1))
    chk = {c["name"]: c for c in im["sweep"]["health"]}
    assert chk["torque_slip_single_maximum"]["ok"] and chk["torque_zero_at_synchronous"]["ok"]


def _spread(row):
    m = [row["psi_A_Wb"], row["psi_B_Wb"], row["psi_C_Wb"]]
    return (max(m) - min(m)) / (sum(m) / 3)


def test_induction_c_three_phase_flux_balance(link, im):
    res = _res("induction")
    chk = {c["name"]: c for c in im["sweep"]["health"]}
    for row in _rows(im["sweep"]):
        res[f"c_spread_one_position @s={row['slip']:g}"] = _spread(row)
        if row["slip"] <= 0.1:
            assert _spread(row) <= 0.03
        c = chk[f"three_phase_flux_balance[s={row['slip']:g}]"]
        assert c["ok"] is (True if _spread(row) <= 0.03 else None)     # one position: informational, never FAIL
    # the default sweep (one rotor position) shows no FAIL
    res["c_default_sweep_verdict"] = im["sweep"]["health_summary"]["verdict"]
    assert im["sweep"]["health_summary"]["failed"] == 0, im["sweep"]["health_summary"]["failing"]
    meta = im["meta"]
    avg = ei.torque_vs_slip(link, [0.2, 0.5, 1.0], **meta["slip_test"], rotor_angles=meta["rotor_angles_one_pitch"],
                            out_dir=im["dir"] / "exp", restore_path=im["path"])
    for row in _rows(avg):
        res[f"c_spread_4_positions @s={row['slip']:g}"] = _spread(row)
        assert _spread(row) <= 0.03
    achk = {c["name"]: c for c in avg["health"]}
    assert all(achk[f"three_phase_flux_balance[s={s:g}]"]["ok"] is True for s in (0.2, 0.5, 1.0))   # hard check


def test_induction_d_health_and_bar_currents(link, im):
    meta = im["meta"]
    link.call("opendocument", im["path"])
    hc = _health(link, im["path"], rotor_groups=meta["rotor_groups"], stator_groups=meta["stator_groups"])
    ops = Ops(link)
    ops.solve()
    total = as_complex(ops.block_integral(7, meta["bar_groups"]))
    x = (meta["radii_mm"]["bar_top"] + meta["radii_mm"]["bar_bottom"]) / 2
    link.call("mo_clearblock")
    link.call("mo_selectblock", x, 0.0)
    one = as_complex(link.call("mo_blockintegral", 7))
    link.call("mo_clearblock")
    psi = abs(ops.circuit("A")["flux"])
    ops.close_post()
    est = meta["estimate"]
    psi0 = next(r for r in _rows(im["sweep"]) if r["slip"] == 0)["psi_A_Wb"]
    res = _res("induction")
    res.update({"d_elements": hc["facts"]["elements"], "d_verdict": hc["summary"]["verdict"],
                "d_failing": ",".join(hc["summary"]["failing"]), "d_bar0_current_A": abs(one),
                "d_sum_bar_currents_A": abs(total), "d_psi_A_at_s0.05_Wb": psi,
                "e_psi_s0_fem_over_est": psi0 / est["psi_phase_peak_Wb_at_s0"]})
    assert hc["summary"]["verdict"] != "FAIL", hc["summary"]["failing"]
    assert abs(total) < 1e-3 * abs(one)
    assert abs(psi0 / est["psi_phase_peak_Wb_at_s0"] - 1) <= est["tolerance"]["psi_phase_peak_Wb_at_s0"]


# ============================================================================= inductor

@pytest.mark.parametrize("loc", ["center", "all"])
def test_inductor_energy_identity_and_estimate(link, tmp_path_factory, loc):
    meta, path, _ = _build(link, tmp_path_factory, "inductor_ei", f"ind_{loc}", gap_location=loc, core="linear:2000")
    ops = Ops(link)
    ops.solve()
    w = as_float(ops.block_integral(2))
    wc = as_float(ops.block_integral(17))
    cp = ops.circuit("coil")
    ops.close_post()
    i, psi = cp["current"].real, cp["flux"].real
    L = psi / i
    est = meta["estimate"]
    res = _res(f"inductor_{loc}")
    res.update({"W_J": w, "Wco_J": wc, "half_L_I2_J": 0.5 * L * i * i, "W/(LI^2/2)-1": w / (0.5 * L * i * i) - 1,
                "Wco/W-1": wc / w - 1, "L_H": L, "L_est_H": est["inductance_H"], "L/L_est": L / est["inductance_H"],
                "L_no_fringing/L": est["inductance_no_fringing_H"] / L})
    assert abs(w / (0.5 * L * i * i) - 1) < 1e-3 and abs(wc / w - 1) < 1e-3
    assert abs(L / est["inductance_H"] - 1) <= est["tolerance"]["inductance_H"]


def test_inductor_l_of_i_saturates(link, tmp_path_factory):
    meta, path, d = _build(link, tmp_path_factory, "inductor_ei", "ind_m19")
    r = ex.inductance(link, ["coil"], currents=[1, 5, 10, 15, 20, 30], out_dir=d / "exp", restore_path=path)
    ls = {row[1]: row[3] for row in r["rows"]}
    res = _res("inductor_center_M-19")
    res.update({f"L_secant_H @{k:g}A": v for k, v in ls.items()})
    assert ls[30] < 0.6 * ls[1]
    cur = sorted(ls)
    assert all(ls[b] <= ls[a] * 1.001 for a, b in zip(cur[1:], cur[2:]))   # non-increasing from 5 A on


# ============================================================================= transformer

@pytest.mark.parametrize("core_type", ["shell", "core"])
def test_transformer(link, tmp_path_factory, core_type):
    res = _res(f"transformer_{core_type}")
    meta, path, d = _build(link, tmp_path_factory, "transformer", f"tr_{core_type}", core_type=core_type)
    n1, n2, i1 = meta["turns_primary"], meta["turns_secondary"], meta["current_primary"]
    ops = Ops(link)
    ops.solve()
    p1, p2 = ops.circuit("primary")["flux"].real, ops.circuit("secondary")["flux"].real
    ops.close_post()
    ratio = (p2 / p1) / (n2 / n1) - 1
    hc = _health(link, path)
    ops.set_current("secondary", meta["short_circuit_secondary_current"])
    ops.solve()
    w = as_float(ops.block_integral(2))
    q1, q2 = ops.circuit("primary")["flux"].real, ops.circuit("secondary")["flux"].real
    ops.close_post()
    ops.set_current("secondary", 0.0)
    ls_w, ls_psi = 2 * w / i1 ** 2, (q1 - n1 / n2 * q2) / i1
    est = meta["estimate"]
    res.update({"OC psi2/psi1 / (N2/N1) - 1": ratio, "health_verdict": hc["summary"]["verdict"],
                "L_leak_energy_H": ls_w, "L_leak_flux_H": ls_psi, "L_leak_est_H": est["leakage_inductance_H"],
                "L_leak/est": ls_w / est["leakage_inductance_H"],
                "tolerance": est["tolerance"]["leakage_inductance_H"]})
    assert abs(ratio) <= est["tolerance"]["turns_ratio"]
    assert hc["summary"]["verdict"] != "FAIL", hc["summary"]["failing"]
    assert ls_psi == pytest.approx(ls_w, rel=1e-3)
    assert abs(ls_w / est["leakage_inductance_H"] - 1) <= est["tolerance"]["leakage_inductance_H"]
    # reciprocity: linear core, inductance matrix by flux-linkage differences
    meta, path, d = _build(link, tmp_path_factory, "transformer", f"trlin_{core_type}", core_type=core_type,
                           core="linear:2000")
    r = ex.inductance(link, ["primary", "secondary"], current=0.1, out_dir=d / "exp", restore_path=path)
    m = r["summary"]["L_matrix_H"]
    res.update({"linear L11_H": m[0][0], "linear L22_H": m[1][1], "linear M12/M21-1": m[0][1] / m[1][0] - 1,
                "linear k": m[0][1] / math.sqrt(m[0][0] * m[1][1])})
    assert abs(m[0][1] / m[1][0] - 1) <= 0.005


# ============================================================================= solenoid

def test_solenoid_force_stroke(link, tmp_path_factory):
    meta, path, d = _build(link, tmp_path_factory, "solenoid", "solenoid")
    r = ex.force_vs_position(link, meta["motion"]["groups"], dy=0.2, steps=9, out_dir=d / "exp", restore_path=path,
                             tolerance=0.05)
    cols = r["columns"]
    f = [row[cols.index("F_along_motion_N")] for row in r["rows"]]
    vw = [row[cols.index("F_virtual_work_N")] for row in r["rows"]]
    peak = max(max(map(abs, f)), max(map(abs, vw)))
    rms = math.sqrt(sum((a - b) ** 2 for a, b in zip(f, vw)) / len(f)) / peak
    est = meta["estimate"]
    res = _res("solenoid")
    res.update({"F_wst_at_gap2_N": f[0], "F_est_N": est["force_N"], "F/F_est": f[0] / est["force_N"],
                "RMS(WST-VW)/peak": rms, "F_wst_at_gap0.4_N": f[-1], "F_vw_at_gap0.4_N": vw[-1]})
    for k, (a, b) in enumerate(zip(f, vw)):
        res[f"gap {meta['gap_mm'] - 0.2 * k:.1f} mm: WST / VW (N)"] = f"{a:.4f} / {b:.4f}"
    assert rms <= 0.05
    assert all(b > a > 0 for a, b in zip(f, f[1:]))
    assert abs(f[0] / est["force_N"] - 1) <= est["tolerance"]["force_N"]


@pytest.mark.parametrize("name", ["inductor_ei", "solenoid"])
def test_default_build_health_not_fail(link, tmp_path_factory, name):
    """The default inductor_ei and solenoid work their M-19 / 1010 steel below the maximum-permeability
    point (W' < W): energy_equals_coenergy must be informational, never a FAIL."""
    meta, path, _ = _build(link, tmp_path_factory, name, f"hc_{name}")
    hc = _health(link, path)
    e = next(c for c in hc["checks"] if c["name"] == "energy_equals_coenergy")
    w, wc = hc["facts"]["energy_J"], hc["facts"]["coenergy_J"]
    res = _res(f"{name}_default_health")
    res.update({"verdict": hc["summary"]["verdict"], "failing": ",".join(hc["summary"]["failing"]),
                "W_J": w, "Wco_J": wc, "Wco/W": wc / w, "energy_rule_ok": str(e["ok"])})
    assert hc["summary"]["verdict"] != "FAIL", hc["summary"]["failing"]
    assert e["ok"] is not False
    if wc < 0.999 * w:
        assert e["ok"] is None and "initial-permeability" in e["message"]


def test_round_wire_default_health_not_fail(link, tmp_path_factory):
    """The round wire's A = 0 circle is its return conductor: without the template's
    health_not_applicable the boundary rule FAILs, with it the rule is listed as not applicable."""
    meta, path, _ = _build(link, tmp_path_factory, "round_wire", "round_wire")
    bare = _health(link, path)
    na = _health(link, path, not_applicable=meta["health_not_applicable"])
    b0 = next(c for c in bare["checks"] if c["name"] == "outer_boundary_far_enough")
    b1 = next(c for c in na["checks"] if c["name"] == "outer_boundary_far_enough")
    _res("round_wire").update({"bare_verdict": bare["summary"]["verdict"], "bare_boundary_ok": str(b0["ok"]),
                               "boundary_value": b0["value"], "verdict": na["summary"]["verdict"]})
    assert b1["ok"] is None and "return conductor" in b1["message"] and b1["value"] == pytest.approx(b0["value"])
    assert na["summary"]["verdict"] != "FAIL", na["summary"]["failing"]


def test_template_build_and_torque_vs_slip_tools_live(tools):
    r = tools.ok("femm_template_build", name="induction", params={"mesh_gap": 0.25}, session="im")
    assert r["template"] == "induction" and r["slip_test"]["poles"] == 4
    s = tools.ok("femm_experiment_torque_vs_slip", slips=[0.02, 0.05], **r["slip_test"], session="im")
    assert s["left_solved"] is True and len(s["rows"]) == 2
    assert s["health_summary"]["failed"] == 0, s["health_summary"]
    for name in ("inductor_ei", "transformer", "solenoid"):
        tools.ok("femm_template_build", name=name, session=name)
        assert tools.ok("femm_solve", session=name)["elements"] > 1000
