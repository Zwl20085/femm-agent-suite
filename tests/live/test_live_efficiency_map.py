"""Live acceptance of the dq map and the efficiency map (FEMM 5 build 06Oct2026).

pytest -m live tests/live/test_live_efficiency_map.py -s     (prints the measured table; ~12 min)

On ipm (V layout, defaults) and spm (rotor_method='age'), default 7 x 7 grid, 3 rotor positions over
60 deg elec, Studio default drive limits (offers.pm_drive_defaults), iron loss with the FEMM 5 example
coefficients on a 3 x 3 loss grid:

(a) dq-formula torque vs FEM gap torque over the grid: RMS within 2 % (check torque_dq_vs_fem);
(b) 5 OFF-grid operating points: interpolated psi_d, psi_q (relative to |psi|) and torque vs a direct
    solve averaged over the same rotor positions, each within 2 %;
(c) integrability d psi_d/d iq = d psi_q/d id: check dq_map_integrability, tolerance 5 % of the self
    incremental inductance, fixed in dqmap.INTEGRABILITY_TOL before the first run;
(d) symmetry in iq verified by solving 2 points at -iq (check dq_symmetry_in_iq, 2 %);
(e) iron loss of the stator at the loss point (id = 0, iq = i_max) at the base-speed frequency vs a hand
    estimate (kh f + ke f^2) (B1_tooth^2 V_teeth + B1_yoke^2 V_yoke) / fill with the same coefficients,
    B1 = fundamental amplitude at the mid-tooth and mid-yoke element: ratio within a factor of 2, stated
    before the run (the hand estimate leaves out harmonics, tooth tips and the non-uniform B, all of
    which raise the FEM-based value, so the expected ratio is above 1);
(f) total run time, grid, solves.
spm_outer runs end to end without FAIL and gets (e) too; (b) is repeated under saturation on the ipm with the
map extended to 2.5 x i_max (SAT_TOL, fixed before the run); the MCP tool runs a small map.
"""
import math
import time

import numpy as np
import pytest

from femm_agent import estimate, experiments as ex, experiments_dqmap as ed, ipc, performance as pf, templates
from femm_agent.experiments_core import Ops, as_float
from femm_agent.studio import offers

pytestmark = pytest.mark.live

RESULTS: dict = {}
OFF_GRID = ((-0.25, 0.45), (-0.6, 0.75), (-0.9, 0.3), (-0.1, 0.9), (-0.75, 0.55))   # x i_max, not on the 1/6 grid
HAND_FACTOR = 2.0


@pytest.fixture(scope="module", autouse=True)
def table():
    yield
    if RESULTS:
        print("\n\nmeasured (tests/live/test_live_efficiency_map.py)")
        for k, v in RESULTS.items():
            print(f"| {k} | {v:.6g} |" if isinstance(v, float) else f"| {k} | {v} |")


def _run(femm_install, tmp_path_factory, name, port, **build):
    out = tmp_path_factory.mktemp(f"eff_{name}")
    link = ipc.launch(femm_install, port=ipc.pick_free_port(port))
    model = (out / f"{name}.fem").as_posix()
    meta = templates.build(link, name, model, **build)
    d = offers.pm_drive_defaults(meta)
    side = meta.get("air_gap_rotor_side") or "inner"
    t0 = time.time()
    res = ed.efficiency_map(link, i_max=d["i_max"], v_dc=d["v_dc"], winding=ed.winding_from_template(meta),
                            iron_loss="m19_femm_example", poles=meta["poles"], slots=meta["slots"], method="age",
                            gap_boundary="AGE", gap_side=side, rotate_groups=meta["rotate_groups"], out_dir=out,
                            restore_path=model)
    wall = time.time() - t0
    RESULTS[f"{name}: grid / positions / solves / total s"] = (
        f"{res['parameters']['n_id']}x{res['parameters']['n_iq']} / {res['parameters']['positions']} / "
        f"{res['timing']['solves']} / {wall:.1f}")
    return {"link": link, "meta": meta, "res": res, "model": model, "drive": d, "side": side}


@pytest.fixture(scope="module")
def ipm(femm_install, tmp_path_factory):
    r = _run(femm_install, tmp_path_factory, "ipm", 49820)
    yield r
    r["link"].close()


@pytest.fixture(scope="module")
def spm(femm_install, tmp_path_factory):
    r = _run(femm_install, tmp_path_factory, "spm", 49840, rotor_method="age")
    yield r
    r["link"].close()


@pytest.fixture(scope="module")
def spm_outer(femm_install, tmp_path_factory):
    r = _run(femm_install, tmp_path_factory, "spm_outer", 49860)
    yield r
    r["link"].close()


def _check(res, name):
    return next(c for c in res["health"] if c["name"] == name)


@pytest.mark.parametrize("which", ["ipm", "spm"])
def test_map_checks_a_c_d(which, request):
    r = request.getfixturevalue(which)
    res = r["res"]
    for name in ("torque_dq_vs_fem", "dq_map_integrability", "dq_symmetry_in_iq", "dq_map_vs_period_mean"):
        c = _check(res, name)
        RESULTS[f"{which}: {name}"] = c["value"]
        assert c["ok"] is True, c
    assert res["health_summary"]["verdict"] == "CHECK"            # never PASS: the loss model is an estimate
    assert _check(res, "efficiency_is_an_estimate")["ok"] is None
    assert res["doubts"] and res["summary"]["estimate"] is True
    s = res["summary"]
    for k in ("base_speed_rpm", "max_speed_rpm", "peak_torque_Nm", "max_power_W", "peak_efficiency", "r_phase_ohm",
              "psi_pm_Wb"):
        RESULTS[f"{which}: {k}"] = s[k] if s[k] is not None else "unbounded"
    RESULTS[f"{which}: i_max A / v_dc V"] = f"{r['drive']['i_max']} / {r['drive']['v_dc']}"
    RESULTS[f"{which}: iron loss at base speed, I_max MTPA (stator, rotor) W"] = (
        f"{s['iron_loss_at_base_speed_i_max_W']['stator']:.4g}, {s['iron_loss_at_base_speed_i_max_W']['rotor']:.4g}")


@pytest.mark.parametrize("which", ["ipm", "spm"])
def test_off_grid_points_b(which, request):
    r = request.getfixturevalue(which)
    res, link, meta = r["res"], r["link"], r["meta"]
    m = ed.dqmap.load_map(res["files"]["map_npz"])
    fm = pf.FluxMap.from_dict(m, "fem")
    p = meta["pole_pairs"]
    angles = [float(a) for a in m["angles_deg"]]       # numpy scalars would reach FEMM as np.float64(...)
    i_max = r["drive"]["i_max"]
    ops = Ops(link)
    prop = 11 if r["side"] == "outer" else 10
    worst = 0.0
    try:
        for fd, fq in OFF_GRID:
            i_d, i_q = fd * i_max, fq * i_max
            acc = []
            for a in angles:
                link.call("mi_modifyboundprop", "AGE", prop, a)
                for c, v in ex.dq_currents({"poles": 2 * p, "id": i_d, "iq": i_q}, a).items():
                    ops.set_current(c, v)
                ops.solve()
                t = ops.rotor_gap_torque("AGE", r["side"])
                fl = [as_float(ops.circuit(c)["flux"]) for c in "ABC"]
                pd, pq = estimate.park(*fl, math.radians(p * a))
                acc.append((pd, pq, t))
                ops.close_post()
            pd, pq, t = np.mean(acc, axis=0)
            ipd, ipq = (float(x) for x in fm.psi(i_d, i_q))
            it = float(fm.torque(i_d, i_q))
            mag = math.hypot(pd, pq)
            e_psi = max(abs(ipd - pd), abs(ipq - pq)) / mag
            e_t = abs(it - t) / abs(t)
            RESULTS[f"{which}: off-grid ({i_d:.3g}, {i_q:.3g}) A err psi / T"] = f"{e_psi:.3%} / {e_t:.3%}"
            worst = max(worst, e_psi, e_t)
    finally:
        link.call("mi_modifyboundprop", "AGE", prop, 0)
        for c in "ABC":
            ops.set_current(c, 0)
    RESULTS[f"{which}: off-grid worst"] = worst
    assert worst <= 0.02


def _hand_geometry(meta):
    """Teeth (bore to slot bottom, minus slots and openings) and yoke volumes (m^3) and a mid-tooth and a
    mid-yoke point (r, deg). Inner stator of spm_outer: slots cut inwards from the bore, yoke down to
    stator_ir."""
    par = meta["parameters"]
    rad = meta["radii_mm"]
    q = meta["slots"]
    bore = rad["bore"]
    off = 180.0 / q if meta.get("kind") == "spm" else meta["winding"]["slot_offset_deg"]
    inward = meta.get("kind") == "spm_outer"
    d = -1.0 if inward else 1.0
    r_bot = bore + d * (par["tip_h"] + par["slot_depth"])
    r_yoke_end = par["stator_ir"] if inward else rad["outer"]
    a_teeth = abs(math.pi * (r_bot ** 2 - bore ** 2)) - q * (par["slot_w"] * par["slot_depth"]
                                                              + par["slot_open"] * par["tip_h"])
    a_yoke = abs(math.pi * (r_yoke_end ** 2 - r_bot ** 2))
    depth = par["depth"]
    tooth_pt = (bore + d * (par["tip_h"] + par["slot_depth"] / 2), off + 180.0 / q)
    yoke_pt = ((r_bot + r_yoke_end) / 2, off + 180.0 / q)
    return a_teeth * depth * 1e-9, a_yoke * depth * 1e-9, tooth_pt, yoke_pt


@pytest.mark.parametrize("which", ["ipm", "spm", "spm_outer"])
def test_iron_loss_vs_hand_estimate_e(which, request):
    r = request.getfixturevalue(which)
    res, meta = r["res"], r["meta"]
    z = np.load(res["files"]["iron_loss_npz"])
    id_l, iq_l = z["loss_id_A"], z["loss_iq_A"]
    k = (len(id_l) - 1) * len(iq_l) + (len(iq_l) - 1)          # point (id = 0, iq = iq_max), id-major order
    v_t, v_y, (rt, at), (ry, ay) = _hand_geometry(meta)
    cen = z["centroid"]

    def b1_at(rr, deg):
        x, y = rr * math.cos(math.radians(deg)), rr * math.sin(math.radians(deg))
        j = int(np.argmin(np.hypot(cen[:, 0] - x, cen[:, 1] - y)))
        assert z["iron"][j]
        return float(z["B1"][k, j])

    bt, by = b1_at(rt, at), b1_at(ry, ay)
    c = pf.iron_loss_coefficients("m19_femm_example")
    fill = float(np.median(z["fill"][z["iron"]]))
    f = meta["pole_pairs"] * res["summary"]["base_speed_rpm"] / 60
    hand = (c["kh"] * f + c["ke"] * f * f) * (bt ** 2 * v_t + by ** 2 * v_y) / fill
    sums = {"H": float(z["H_stator"][k]), "E": float(z["E_stator"][k]), "X": 0.0}
    model = float(pf.iron_loss_W(sums, f, c))
    ratio = model / hand
    RESULTS[f"{which}: iron (e) B1 tooth / yoke T"] = f"{bt:.3f} / {by:.3f}"
    RESULTS[f"{which}: iron (e) at {f:.4g} Hz model / hand W"] = f"{model:.4g} / {hand:.4g}"
    RESULTS[f"{which}: iron (e) ratio"] = ratio
    assert 1 / HAND_FACTOR <= ratio <= HAND_FACTOR


def test_spm_outer_end_to_end(spm_outer):
    res = spm_outer["res"]
    RESULTS["spm_outer: verdict / failing"] = f"{res['health_summary']['verdict']} / {res['health_summary']['failing']}"
    RESULTS["spm_outer: i_max A / v_dc V"] = f"{spm_outer['drive']['i_max']} / {spm_outer['drive']['v_dc']}"
    for c in res["health"]:
        RESULTS[f"spm_outer: {c['name']}"] = c["value"] if isinstance(c["value"], float) else str(c["ok"])
    for k in ("base_speed_rpm", "max_speed_rpm", "peak_torque_Nm", "max_power_W", "peak_efficiency", "r_phase_ohm"):
        RESULTS[f"spm_outer: {k}"] = res["summary"][k] if res["summary"][k] is not None else "unbounded"
    assert res["health_summary"]["failed"] == 0, res["health_summary"]
    assert res["summary"]["neglected_losses"] and res["doubts"]
    assert all(Path_exists(v) for kk, v in res["files"].items() if kk.startswith("png_"))


def Path_exists(p):
    from pathlib import Path

    return Path(p).is_file()


SAT_FACTOR = 2.5
SAT_TOL = 0.02
"""Off-grid check under saturation, fixed before the first run: the map grid extended to 2.5 x the Studio
default i_max on the ipm, the same 5 off-grid fractions and the same 2 % level as acceptance (b). Reason for
keeping 2 %: it is the acceptance level of the map; the spline's truncation error on a hard knee inside one
grid cell is 2 % on a 7-point axis (tests/test_performance.py), so a realistic saturating map should pass and a
map whose curvature the grid does not resolve should fail and be flagged, not tolerated."""


def test_off_grid_under_saturation_b2(femm_install, tmp_path_factory):
    out = tmp_path_factory.mktemp("sat_ipm")
    link = ipc.launch(femm_install, port=ipc.pick_free_port(49880))
    try:
        model = (out / "ipm.fem").as_posix()
        meta = templates.build(link, "ipm", model)
        i_max = SAT_FACTOR * offers.pm_drive_defaults(meta)["i_max"]
        t0 = time.time()
        res = ed.dq_map(link, i_max=i_max, poles=meta["poles"], slots=meta["slots"], gap_boundary="AGE",
                        rotate_groups=meta["rotate_groups"], out_dir=out, restore_path=model)
        RESULTS["sat ipm: i_max / solves / s"] = f"{i_max:g} / {res['timing']['solves']} / {time.time() - t0:.1f}"
        m = ed.dqmap.load_map(res["files"]["map_npz"])
        fm = pf.FluxMap.from_dict(m, "fem")
        # nonlinearity: incremental inductances at the origin vs the far corner of the map
        ldq = {k: float(f(*pt, **d)) for k, f, pt, d in (
            ("Ld(0,0)", fm.sd, (0.0, 0.0), {"dx": True}), ("Ld(-imax,imax)", fm.sd, (-i_max, i_max), {"dx": True}),
            ("Lq(0,0)", fm.sq, (0.0, 0.0), {"dy": True}), ("Lq(0,imax)", fm.sq, (0.0, i_max), {"dy": True}),
            ("Lq(-imax,imax)", fm.sq, (-i_max, i_max), {"dy": True}))}
        for k, v in ldq.items():
            RESULTS[f"sat ipm: {k} mH"] = v * 1e3
        RESULTS["sat ipm: Lq(0,imax) / Lq(0,0)"] = ldq["Lq(0,imax)"] / ldq["Lq(0,0)"]
        for c in res["health"]:
            RESULTS[f"sat ipm: {c['name']}"] = c["value"]
        p = meta["pole_pairs"]
        angles = [float(a) for a in m["angles_deg"]]
        ops = Ops(link)
        worst = 0.0
        try:
            for fd, fq in OFF_GRID:
                i_d, i_q = fd * i_max, fq * i_max
                acc = []
                for a in angles:
                    link.call("mi_modifyboundprop", "AGE", 10, a)
                    for c, v in ex.dq_currents({"poles": 2 * p, "id": i_d, "iq": i_q}, a).items():
                        ops.set_current(c, v)
                    ops.solve()
                    t = ops.rotor_gap_torque("AGE", "inner")
                    fl = [as_float(ops.circuit(c)["flux"]) for c in "ABC"]
                    acc.append((*estimate.park(*fl, math.radians(p * a)), t))
                    ops.close_post()
                pd, pq, t = np.mean(acc, axis=0)
                ipd, ipq = (float(x) for x in fm.psi(i_d, i_q))
                it = float(fm.torque(i_d, i_q))
                e_psi = max(abs(ipd - pd), abs(ipq - pq)) / math.hypot(pd, pq)
                e_t = abs(it - t) / abs(t)
                RESULTS[f"sat ipm: off-grid ({i_d:.3g}, {i_q:.3g}) A err psi / T"] = f"{e_psi:.3%} / {e_t:.3%}"
                worst = max(worst, e_psi, e_t)
        finally:
            link.call("mi_modifyboundprop", "AGE", 10, 0)
            for c in "ABC":
                ops.set_current(c, 0)
        RESULTS["sat ipm: off-grid worst"] = worst
        assert worst <= SAT_TOL
    finally:
        link.close()


SECTOR_IRON_TOL = 0.03
"""Iron-loss sums of a 1/N sector (element volumes x N) vs the full machine, fixed before the run: flux
linkage of sector and full machine agree within 0.05 % (facts, "Sector models"), but the loss sums integrate
B^2 element by element over two different meshes, which carries more mesh noise; 3 % is the level at which a
missing or doubled factor N (50 % / 100 %) is unmistakable and mesh noise is not."""


def test_iron_loss_on_sectors_is_full_machine(femm_install, tmp_path_factory):
    """Review finding 1: the waveform sums used drawn-element volumes (a sector gave 1/N of the full iron loss)."""
    sums = {}
    for n in (None, 2, 4):
        out = tmp_path_factory.mktemp(f"sector{n or 1}")
        link = ipc.launch(femm_install, port=ipc.pick_free_port(49900))
        try:
            model = (out / "spm.fem").as_posix()
            params = {"rotor_method": "age"} if n is None else {"sector": n}
            meta = templates.build(link, "spm", model, **params)
            res = ed.efficiency_map(link, i_max=11.0, v_dc=72.0, r_phase=0.13, iron_loss="m19_femm_example",
                                    loss_grid=2, n_id=3, n_iq=3, n_speeds=5, n_torques=4, poles=meta["poles"],
                                    slots=meta["slots"], gap_boundary="AGE", rotate_groups=meta["rotate_groups"],
                                    out_dir=out, restore_path=model)
            z = np.load(res["files"]["iron_loss_npz"])
            sums[n or 1] = {k: np.asarray(z[k], float) for k in ("H_stator", "E_stator", "H_rotor", "E_rotor")}
            sums[n or 1]["psi_pm"] = res["summary"]["psi_pm_Wb"]
            if n:
                fm = res.get("full_machine") or {}
                assert not (fm.get("columns") or {}).get("as_drawn"), fm       # finding 2: nothing labelled as drawn
        finally:
            link.close()
    full = sums[1]
    for n in (2, 4):
        s = sums[n]
        for part in ("stator", "rotor"):
            for k in ("H", "E"):
                ref = full[f"{k}_stator"]                  # rotor sums are small: judge them against the stator's
                err = float(np.max(np.abs(s[f"{k}_{part}"] - full[f"{k}_{part}"]) / ref))
                RESULTS[f"sector {n}: {k}_{part} vs full, max diff / stator sum"] = err
                assert err <= SECTOR_IRON_TOL, (n, part, k, err)
        RESULTS[f"sector {n}: psi_pm vs full"] = s["psi_pm"] / full["psi_pm"] - 1


def test_mcp_tools_small_map(tools):
    tools.ok("femm_template_build", name="spm", params={"rotor_method": "age"})
    r = tools.ok("femm_experiment_dq_map", i_max=10.0, poles=4, n_id=4, n_iq=4, gap_boundary="AGE", slots=12)
    assert r["health_summary"]["failed"] == 0 and r["files"]["map_npz"]
    e = tools.ok("femm_experiment_efficiency_map", i_max=10.0, v_dc=60.0, poles=4, r_phase=0.13,
                 map_path=r["files"]["map_npz"], n_speeds=9, n_torques=6)
    assert e["summary"]["loss_model"].startswith("copper loss only") and e["doubts"]
    assert e["health_summary"]["verdict"] == "CHECK"
    RESULTS["tool: dq_map 4x4 solves / efficiency_map from map_path solves"] = (
        f"{r['timing']['solves']} / {e['timing']['solves']}")
