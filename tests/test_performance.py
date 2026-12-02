"""performance.py against closed forms for a linear PM machine (psi_d = psi_m + Ld id, psi_q = Lq iq)
and the spline against a smooth saturating map. Tolerance 0.5 % everywhere (the acceptance level);
the measured errors are far below it (spline exact for linear maps, fine-mesh error ~1e-5)."""
import math

import numpy as np
import pytest

from femm_agent import performance as pf

P = 4                 # pole pairs
PSI_M = 0.1           # Wb
I_MAX = 20.0          # A peak
V_MAX = 60.0          # V peak phase
TOL = 0.005


def linear_map(ld, lq, psi_m=PSI_M, n=9, i_max=I_MAX):
    ids = np.linspace(-i_max, 0.0, n)
    iqs = np.linspace(0.0, i_max, n)
    Id, Iq = np.meshgrid(ids, iqs, indexing="ij")
    return pf.FluxMap(ids, iqs, psi_m + ld * Id, lq * Iq, P)


def close(a, b, tol=TOL):
    return abs(a - b) <= tol * max(abs(b), 1e-12)


# ----------------------------------------------------------------------------- spline

def test_spline_exact_for_cubic_and_linear():
    x = np.linspace(-2, 1, 7)
    y = np.linspace(0, 3, 5)
    X, Y = np.meshgrid(x, y, indexing="ij")
    f = lambda a, b: 0.3 * a ** 3 - a * b + 2 * b ** 2 - 0.1 * b ** 3 + 1   # cubic per axis
    s = pf.Spline2D(x, y, f(X, Y))
    xq, yq = np.array([-1.77, 0.31, 0.99]), np.array([2.9, 0.05, 1.234])
    assert np.allclose(s(xq, yq), f(xq, yq), rtol=1e-12, atol=1e-12)
    # derivatives
    assert np.allclose(s(xq, yq, dx=True), 0.9 * xq ** 2 - yq, atol=1e-10)
    assert np.allclose(s(xq, yq, dy=True), -xq + 4 * yq - 0.3 * yq ** 2, atol=1e-10)


@pytest.mark.parametrize("knee, bound", [(0.075, 0.005), (0.25, 0.025)])
def test_spline_error_on_a_saturating_map_is_stated(knee, bound):
    """Saturating psi_q = 0.12 tanh(knee iq / (1 + 0.02 |id|)) on the default 7 x 7 grid (id -20..0,
    iq 0..20), max off-grid error / 0.12: knee 0.075 (psi at the grid end 60 % of the linear
    extrapolation, a typical IPM q axis) 0.035 % -> bound 0.5 %; knee 0.25 (hard saturation inside
    the first grid cell, 20 % of linear) 2.0 % -> bound 2.5 %: refine the grid for such maps."""
    ids = np.linspace(-20, 0, 7)
    iqs = np.linspace(0, 20, 7)
    Id, Iq = np.meshgrid(ids, iqs, indexing="ij")

    def psi_q(a, b):
        return 0.12 * np.tanh(knee * b / (1 + 0.02 * np.abs(a)))

    s = pf.Spline2D(ids, iqs, psi_q(Id, Iq))
    rng = np.random.default_rng(1)
    qa, qb = rng.uniform(-20, 0, 400), rng.uniform(0, 20, 400)
    err = np.max(np.abs(s(qa, qb) - psi_q(qa, qb))) / 0.12
    assert err < bound, err


def test_spline_refuses_extrapolation():
    s = pf.Spline2D([0, 1, 2], [0, 1], np.zeros((3, 2)))
    with pytest.raises(pf.PerformanceInputError):
        s(2.5, 0.5)


# ----------------------------------------------------------------------------- MTPA, base speed, torque at I_max

@pytest.mark.parametrize("r", [0.0, 0.2])
def test_ipm_mtpa_base_speed_and_torque(r):
    ld, lq = 2e-3, 5e-3
    d = pf.Drive(linear_map(ld, lq), i_max=I_MAX, v_max=V_MAX, r_phase=r)
    m = d.mtpa(I_MAX)
    dl = ld - lq
    id_cf = (-PSI_M + math.sqrt(PSI_M ** 2 + 8 * dl ** 2 * I_MAX ** 2)) / (4 * dl)
    iq_cf = math.sqrt(I_MAX ** 2 - id_cf ** 2)
    gamma_cf = math.degrees(math.atan2(iq_cf, id_cf))
    assert close(m["gamma_deg"], gamma_cf), (m["gamma_deg"], gamma_cf)
    t_cf = 1.5 * P * (PSI_M * iq_cf + dl * id_cf * iq_cf)
    assert close(m["torque"], t_cf), (m["torque"], t_cf)
    # base speed: |R i + j w psi| = V at the MTPA point (closed-form quadratic in w)
    pd, pq = PSI_M + ld * id_cf, lq * iq_cf
    a = pd * pd + pq * pq
    b = 2 * r * (iq_cf * pd - id_cf * pq)
    c = r * r * I_MAX ** 2 - V_MAX ** 2
    w_cf = (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a)
    w, _ = d.base_speed_w()
    assert close(w, w_cf), (w, w_cf)
    # below base speed the envelope torque is the MTPA torque at I_max
    env = pf.envelope(d, [0.5 * w_cf / P * 60 / (2 * math.pi)])
    assert close(env[0]["torque"], t_cf)
    assert env[0]["region"] == "MTPA"


# ----------------------------------------------------------------------------- field weakening, Ld = Lq (closed form)

def fw_torque_spm(L, w, psi_m=PSI_M):
    """R = 0, Ld = Lq = L: on the current circle id = ((V/w)^2 - psi_m^2 - L^2 I^2) / (2 psi_m L);
    MTPV (if the characteristic current psi_m/L < I_max) caps it at 3/2 p psi_m V / (w L)."""
    id_ = ((V_MAX / w) ** 2 - psi_m ** 2 - L * L * I_MAX ** 2) / (2 * psi_m * L)
    if id_ >= 0:
        return 1.5 * P * psi_m * I_MAX
    t_circle = 1.5 * P * psi_m * math.sqrt(I_MAX ** 2 - id_ ** 2) if abs(id_) <= I_MAX else None
    t_mtpv = None
    if psi_m / L < I_MAX:
        iq_v = V_MAX / (w * L)
        if (psi_m / L) ** 2 + iq_v ** 2 <= I_MAX ** 2:
            t_mtpv = 1.5 * P * psi_m * iq_v
    if t_mtpv is not None:
        return t_mtpv
    return t_circle


def test_fw_envelope_infinite_speed_case():
    """psi_m < L I_max (characteristic current inside the limit): torque at every speed, MTPV at high speed."""
    L = 8e-3          # psi_m / L = 12.5 A < 20 A
    d = pf.Drive(linear_map(L, L), i_max=I_MAX, v_max=V_MAX)
    assert d.max_speed_w() is None
    wb, _ = d.base_speed_w()
    assert close(wb, V_MAX / math.hypot(PSI_M, L * I_MAX))
    regions = set()
    for factor in (1.3, 2.0, 4.0, 10.0, 40.0):
        w = factor * wb
        pt = d.max_torque_point(w)
        assert pt is not None
        assert close(pt["torque"], fw_torque_spm(L, w)), (factor, pt["torque"], fw_torque_spm(L, w))
        regions.add(pf.region_of(pt, I_MAX, V_MAX, envelope=True))
    assert {"FW", "MTPV"} <= regions


def test_fw_envelope_finite_max_speed():
    """psi_m > L I_max: w_max = V / (psi_m - L I_max) (R = 0)."""
    L = 3e-3          # L I_max = 0.06 < psi_m
    d = pf.Drive(linear_map(L, L), i_max=I_MAX, v_max=V_MAX)
    w_max = V_MAX / (PSI_M - L * I_MAX)
    assert close(d.max_speed_w(), w_max)
    wb, _ = d.base_speed_w()
    for factor in (1.2, 1.6, 2.0):
        w = factor * wb
        assert w < w_max
        pt = d.max_torque_point(w)
        assert close(pt["torque"], fw_torque_spm(L, w)), (factor, pt["torque"], fw_torque_spm(L, w))
        assert pf.region_of(pt, I_MAX, V_MAX, envelope=True) == "FW"
    assert d.max_torque_point(1.01 * w_max) is None


def test_fw_with_resistance_against_brute_force():
    """R > 0, salient: the envelope point at the current limit equals an independent solve of
    |v(gamma)| = V on the current circle with the analytic flux linkages."""
    ld, lq, r = 2e-3, 5e-3, 0.3
    d = pf.Drive(linear_map(ld, lq), i_max=I_MAX, v_max=V_MAX, r_phase=r)
    wb, mt = d.base_speed_w()
    w = 1.5 * wb

    def vmag(g):
        i_d, i_q = I_MAX * math.cos(g), I_MAX * math.sin(g)
        return math.hypot(r * i_d - w * lq * i_q, r * i_q + w * (PSI_M + ld * i_d))

    lo, hi = math.radians(mt["gamma_deg"]), math.pi   # |v| falls as gamma grows past MTPA
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if vmag(mid) > V_MAX else (lo, mid)
    g = 0.5 * (lo + hi)
    i_d, i_q = I_MAX * math.cos(g), I_MAX * math.sin(g)
    t_ref = 1.5 * P * (PSI_M * i_q + (ld - lq) * i_d * i_q)
    pt = d.max_torque_point(w)
    assert close(pt["torque"], t_ref), (pt["torque"], t_ref)
    assert close(pt["id"], i_d)


def test_min_current_point_is_mtpa_below_base_speed_and_power_balances():
    ld, lq, r = 2e-3, 5e-3, 0.25
    d = pf.Drive(linear_map(ld, lq), i_max=I_MAX, v_max=V_MAX, r_phase=r)
    m = d.mtpa(10.0)
    pt = d.min_current_point(m["torque"], 10.0)
    assert close(pt["i"], 10.0, 1e-3)
    # input power 3/2 (vd id + vq iq) = T w_m + copper loss for the dq torque
    w = 300.0
    pt = d.min_current_point(5.0, w)
    p_in = 1.5 * (pt["vd"] * pt["id"] + pt["vq"] * pt["iq"])
    p_out = pt["torque"] * w / P + 1.5 * r * pt["i"] ** 2
    assert abs(p_in - p_out) < 1e-3 * p_out


def test_performance_map_efficiency_and_losses():
    ld, lq, r = 2e-3, 5e-3, 0.25
    d = pf.Drive(linear_map(ld, lq), i_max=I_MAX, v_max=V_MAX, r_phase=r)
    rows = pf.performance_map(d, [1000.0], [5.0], mech_const_W=1.0)
    (row,) = rows
    wm = 1000 * 2 * math.pi / 60
    assert close(row["P_cu_W"], 1.5 * r * row["i"] ** 2)
    assert close(row["efficiency"], (5.0 * wm - 1.0) / (5.0 * wm + row["P_cu_W"]))


# ----------------------------------------------------------------------------- losses and helpers

def test_harmonic_sums_and_iron_loss_of_a_pure_sinusoid():
    n = 24
    th = np.arange(n) * 2 * np.pi / n
    bx = np.vstack([1.5 * np.cos(th), 0.2 * np.cos(3 * th)])
    by = np.zeros_like(bx)
    vol = np.array([1e-4, 2e-4])
    s = pf.harmonic_sums(bx, by, vol, 0.95)
    H = (1e-4 * 1.5 ** 2 * 1 + 2e-4 * 0.2 ** 2 * 3) / 0.95
    E = (1e-4 * 1.5 ** 2 * 1 + 2e-4 * 0.2 ** 2 * 9) / 0.95
    assert math.isclose(s["H"], H, rel_tol=1e-9) and math.isclose(s["E"], E, rel_tol=1e-9)
    c = pf.iron_loss_coefficients("m19_femm_example")
    p = pf.iron_loss_W(s, 50.0, c)
    assert math.isclose(p, 143 * 50 * H + 0.53 * 2500 * E, rel_tol=1e-12)
    assert "mySPMLossScriptAGB" in c["source"]


def test_iron_loss_coefficient_validation():
    assert pf.iron_loss_coefficients(None) is None
    with pytest.raises(pf.PerformanceInputError):
        pf.iron_loss_coefficients("M-19 guess")
    with pytest.raises(pf.PerformanceInputError):
        pf.iron_loss_coefficients({"kh": -1})
    c = pf.iron_loss_coefficients({"kh": 100, "ke": 0.5})
    assert c["kex"] == 0 and "no source" in c["source"]


def test_phase_resistance_hand_numbers():
    # 80 turns, 63 mm^2 slot, 20 conductors, fill 0.45 -> a = 1.4175 mm^2; turn 2 (50 + 30) mm = 160 mm
    r = pf.phase_resistance(turns_per_phase=80, slot_area_mm2=63, conductors_per_slot=20, stack_mm=50,
                            end_length_mm=30, fill_factor=0.45)
    assert math.isclose(r["R_ohm"], 1.7241e-8 * 80 * 0.16 / 1.4175e-6, rel_tol=1e-9)
    assert math.isclose(pf.end_turn_length(20.0), 10 * math.pi)
    assert math.isclose(pf.v_max_from_dc(300), 300 / math.sqrt(3))


def test_integrability_of_a_conservative_map():
    """psi from a coenergy W'(id, iq) is integrable; adding a non-reciprocal term is caught."""
    ids = np.linspace(-20, 0, 7)
    iqs = np.linspace(0, 20, 7)
    Id, Iq = np.meshgrid(ids, iqs, indexing="ij")
    # W' = 3/2 (psi_m id + Ld id^2/2 + Lq iq^2/2 + k id iq^2) -> psi = 2/3 grad W'
    k = -2e-5
    pd = PSI_M + 2e-3 * Id + k * Iq ** 2
    pq = 5e-3 * Iq + 2 * k * Id * Iq
    good = pf.integrability(pf.FluxMap(ids, iqs, pd, pq, P))
    assert good["ratio"] < 1e-9
    bad = pf.integrability(pf.FluxMap(ids, iqs, pd + 1e-3 * Iq, pq, P))
    assert bad["ratio"] > 0.1
