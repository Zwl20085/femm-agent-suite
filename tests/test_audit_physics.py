"""Regression tests of the analytic-layer audit; reference values are derived in the comments."""
import math

import numpy as np
import pytest

from femm_agent import estimate, health, performance, units, winding
from femm_agent.estimate import EstimateInputError
from femm_agent.units import MU0


# ----------------------------------------------------------------------------- estimates

@pytest.mark.parametrize("leakage, kr, ratio", [(1.0, 1.0, 1.0), (1.25, 1.0, 1.0), (1.25, 1.1, 0.8)])
def test_pm_load_line_satisfies_flux_and_ampere(leakage, kr, ratio):
    # Two equations define the operating point, independent of any permeance-coefficient convention:
    #   flux    Bm Am = leakage Bg Ag        Ampere   Hm lm + kr g Bg / mu0 = 0
    br, mur, lm, g = 1.2, 1.05, 3e-3, 1e-3
    r = estimate.pm_load_line(br, mur, lm, g, area_ratio=ratio, leakage=leakage, reluctance_factor=kr)
    assert r["Bm"] == pytest.approx(leakage * r["Bg"] * ratio, rel=1e-12)
    assert r["Hm"] * lm + kr * g * r["Bg"] / MU0 == pytest.approx(0.0, abs=1e-9 * abs(r["Hm"] * lm))
    # eliminating Hm = (Bm - Br)/(mu0 mur): Bg = Br lm / (leakage Ag/Am lm + mur kr g)
    assert r["Bg"] == pytest.approx(br * lm / (leakage * ratio * lm + mur * kr * g), rel=1e-12)
    assert r["Pc"] == pytest.approx(-r["Bm"] / (MU0 * r["Hm"]), rel=1e-12)


def test_leakage_raises_the_magnet_operating_point():
    # a leakage path is a permeance in parallel with the gap: less demagnetising field, higher Bm, lower Bg
    a = estimate.pm_load_line(1.2, 1.05, 3e-3, 1e-3)
    b = estimate.pm_load_line(1.2, 1.05, 3e-3, 1e-3, leakage=1.2)
    assert b["Bm"] > a["Bm"] and b["Bg"] < a["Bg"]
    with pytest.raises(EstimateInputError):
        estimate.pm_load_line(1.2, 1.05, 3e-3, 1e-3, leakage=0.9)      # the inverse convention


def _bessel_ratio(x: complex) -> complex:
    # I0(x)/I1(x) by backward recurrence of the continued fraction I_{n-1}/I_n = 2n/x + I_{n+1}/I_n
    r = 0j
    for n in range(400, 0, -1):
        r = 2 * n / x + (1 / r if r else 0)
    return r


@pytest.mark.parametrize("a_over_delta", [0.5, 5.0, 17.0, 17.6, 17.7, 18.0, 30.0, 100.0])
def test_round_wire_impedance_is_exact_on_both_sides_of_the_series_switch(a_over_delta):
    # Z' = gamma I0(gamma a) / (2 pi a sigma I1(gamma a)), gamma = (1 + j)/delta
    a, sigma = 5e-3, 58e6
    delta = a / a_over_delta
    freq = 1 / (math.pi * MU0 * sigma * delta ** 2)
    x = (1 + 1j) * a_over_delta
    ref = (1 + 1j) / delta * _bessel_ratio(x) / (2 * math.pi * a * sigma)
    z = estimate.round_wire_internal_impedance(a, sigma, freq)
    assert abs(z - ref) / abs(ref) < 1e-5


@pytest.mark.parametrize("name, args", [
    ("carter_coefficient", {"slot_pitch": 0.01, "slot_opening": 0.012, "gap": 1e-3}),      # opening > pitch
    ("carter_coefficient", {"slot_pitch": 0.01, "slot_opening": 0.002, "gap": 0.0}),
    ("spm_gap_b", {"br": 1.2, "mu_r": 1.05, "magnet_thickness": 3e-3, "gap": -1e-3}),
    ("spm_flux_linkage_fundamental", {"bg": 0.8, "radius": 0.02, "stack_length": 0.05, "pole_pairs": 2,
                                      "turns_per_phase": 100, "magnet_arc_fraction": 150.0}),   # degrees
    ("ccore_gap_b", {"turns": 100, "current": 1, "gap": 0.0}),
    ("wire_inductance_per_length", {"radius": 0.01, "return_radius": 0.005}),              # radii swapped
    ("coax_capacitance_per_length", {"inner_radius": 0.01, "outer_radius": 0.005}),
    ("thick_solenoid_b_center", {"current_density": 1e6, "r_inner": 0.02, "r_outer": 0.01, "length": 0.1}),
    ("skin_depth", {"freq": 0.0, "sigma": 58e6}),
    ("reluctance", {"length": 0.1, "area": float("nan")}),
    ("cogging_period_deg", {"slots": 9.5, "poles": 8}),
])
def test_impossible_inputs_are_input_errors(name, args):
    with pytest.raises(EstimateInputError) as e:
        estimate.ESTIMATES[name](**args)
    assert e.value.hint


# ----------------------------------------------------------------------------- health rules

NAN = float("nan")


@pytest.mark.parametrize("chk", [
    lambda: health.saturation([1.0, NAN], [1.0, 1.0]),
    lambda: health.saturation(np.array([1.0, NAN]), np.array([1.0, 1.0])),
    lambda: health.linear_material_overflux([1.0, NAN]),
    lambda: health.mesh_quality([40.0, NAN]),
    lambda: health.energy_coenergy_linear(1.0, NAN, linear=False),
    lambda: health.curve_consistency([0.0, NAN], [0.0, 0.0], "a", "b"),
    lambda: health.zero_mean([0.0, NAN]),
    lambda: health.torque_ripple([1.0, NAN]),
    lambda: health.periodicity([1.0, NAN, 1.0], 2),
])
def test_nan_never_passes_a_rule(chk):
    assert chk()["ok"] is False


def test_rules_without_enough_data_are_not_a_pass():
    assert health.periodicity([1.0, 5.0], 10)["ok"] is None                    # 2 samples of a 10-sample period
    assert health.skin_depth_resolution(1e-3, 0.0)["ok"] is None               # no element size
    assert health.saturation([1.0], [1.0, 1.0])["ok"] is None                  # an element without |B|
    assert health.energy_consistency(0.5, [1.0], [1.0, 1.0])["ok"] is None     # a circuit without psi
    assert health.energy_coenergy_linear(0.0, 0.0, linear=False)["ok"] is None


def test_energy_rule_accepts_a_correct_model_at_milliampere():
    # L = 1 uH, I = 1 mA: psi = 1 nWb, W = 1/2 L I^2 = 0.5 pJ, a correct model below the 1 pJ floor
    r = health.energy_consistency(5e-13, [1e-9], [1e-3])
    assert r["ok"] is True, r
    assert health.energy_consistency(0.0, [0.0], [1e-3])["ok"] is False        # no coil labels: still caught
    assert health.energy_consistency(0.0, [0.0], [2.0])["ok"] is False


# ----------------------------------------------------------------------------- winding, map, units

def test_coil_span_given_as_a_whole_float():
    # q = 3 with y = 7 of 9: kw1 = kd kp = (1/2)/(3 sin 10 deg) sin(70 deg) = 0.9019
    d = winding.design(36, 4, coil_span=7.0)
    assert d["coil_span"] == 7 and d["kw1"] == pytest.approx(0.5 / (3 * math.sin(math.radians(10))) * math.sin(math.radians(70)))


def test_nan_in_a_flux_map_is_refused():
    ids, iqs = [-10.0, 0.0], [0.0, 10.0]
    psi_d = [[0.04, 0.04], [0.05, NAN]]
    with pytest.raises(performance.PerformanceInputError, match="non-finite"):
        performance.FluxMap(ids, iqs, psi_d, [[0.0, 0.02], [0.0, 0.02]], 2)


@pytest.mark.parametrize("bad", ["fill_factor", "slot_area_mm2", "end_length_mm"])
def test_phase_resistance_refuses_nan(bad):
    kw = dict(turns_per_phase=100, slot_area_mm2=100.0, conductors_per_slot=50, stack_mm=50.0, end_length_mm=30.0)
    with pytest.raises(performance.PerformanceInputError):
        performance.phase_resistance(**{**kw, bad: NAN})


def test_both_unicode_micro_signs():
    assert units.to_meters(1.0, "\u00b5m") == units.to_meters(1.0, "\u03bcm") == 1e-6
