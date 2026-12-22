"""Regression tests (experiments): cogging spectrum over several / fractional periods, DC input power, drive
defaults, inconclusive inputs, magnet operating points. Fake engine from test_experiments (no FEMM)."""
import math
from pathlib import Path

import numpy as np
import pytest

from femm_agent import experiments as ex, experiments_induction as ind, femfile, health
from test_experiments import FIX, FakeFemm


def _cog(tmp_path, **kw):
    # the fake engine's cogging torque is 0.01 sin(12 theta): lcm(12, 4) = 12 -> period 30 deg, only order 1
    # per period = 12 per revolution, amplitude 0.01 N m
    return ex.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, out_dir=tmp_path, **kw)


@pytest.mark.parametrize("periods, steps", [(1, 31), (2, 61), (3, 91), (2, 32), (1.5, 31)])
def test_cogging_harmonic_orders_do_not_depend_on_the_swept_periods(tmp_path, periods, steps):
    top = _cog(tmp_path, periods=periods, steps=steps)["summary"]["harmonics"][0]
    assert top["order_per_period"] == 1 and top["order_per_rev"] == 12
    assert top["amplitude_Nm"] == pytest.approx(0.01, rel=1e-6)


def test_cogging_over_a_fraction_of_a_period_gives_no_spectrum_and_no_false_fail(tmp_path):
    # half a period of an odd-symmetric torque has mean 2/pi of the peak: not a zero-mean violation
    r = _cog(tmp_path, periods=0.5, steps=16)
    assert r["summary"]["harmonics"] == []
    by = {c["name"]: c["ok"] for c in r["health"]}
    assert by["cogging_zero_mean"] is None and by["cogging_periodic"] is None
    assert any("whole cogging period" in w for w in r["warnings"])


def test_cogging_periods_not_dividing_the_samples_are_resampled(tmp_path):
    # 30 intervals over 1.3 periods = 23.08 per period: interpolated onto one period, fundamental kept within 2 %
    r = _cog(tmp_path, periods=1.3, steps=31)
    assert r["summary"]["harmonics"][0]["amplitude_Nm"] == pytest.approx(0.01, rel=0.02)
    assert {c["name"]: c["ok"] for c in r["health"]}["cogging_periodic"] is True
    assert any("interpolated" in w for w in r["warnings"])


def test_cogging_refuses_non_positive_periods(tmp_path):
    with pytest.raises(ex.ExperimentInputError):
        _cog(tmp_path, periods=0)


def test_drive_without_circuits_uses_the_default_phases(tmp_path):
    # psi_d = 0.05, i_q = 10, p = 2: T = 3/2 p psi_d i_q = 1.5 N m from the dq formula at every angle
    f = FakeFemm("spm_age.fem", L=0.0)
    r = ex.torque_vs_angle(f, [1], start=0, stop=30, steps=5, drive={"poles": 4, "id": 0, "iq": 10}, out_dir=tmp_path)
    k = r["columns"].index("torque_dq_Nm")
    assert [row[k] for row in r["rows"]] == pytest.approx([1.5] * 5)
    assert "mean_torque_vs_dq" in {c["name"] for c in r["health"]}


def test_drive_currents_are_restored_when_a_solve_fails(tmp_path):
    class Dies(FakeFemm):
        n = 0

        def call(self, name, *a, **k):
            if name == "mi_analyze":
                self.n += 1
                if self.n == 3:
                    raise RuntimeError("solver died")
            return super().call(name, *a, **k)

    f = Dies("spm_age.fem")
    with pytest.raises(RuntimeError):
        ex.torque_vs_angle(f, [1], steps=5, drive={"poles": 4, "id": 0, "iq": 10}, out_dir=tmp_path)
    assert all(v == 0 for v in f.currents.values())          # the fixture's currents are 0 A


class _Resistor(FakeFemm):
    """A 2 ohm conductor: DC loss I^2 R, AC (peak phasor) loss I^2 R / 2."""

    def call(self, name, *a, **k):
        i = self.currents.get("coil", 1.0)
        if name == "mo_getcircuitproperties":
            return [i, 2.0 * i, 1e-3 * i]
        if name == "mo_blockintegral" and a[0] in (4, 6):
            return 2.0 * i * i * (0.5 if self.freq > 0 else 1.0)
        return super().call(name, *a, **k)


def test_ac_sweep_dc_point_input_power_is_v_times_i(tmp_path):
    # 3 A in 2 ohm: 18 W at DC (V I, no factor 1/2), 9 W time average at 50 Hz with 3 A peak
    r = ex.ac_sweep(_Resistor("ccore.fem"), [0, 50], current=3.0, out_dir=tmp_path)
    c = r["columns"]
    assert [row[c.index("P_in_W")] for row in r["rows"]] == pytest.approx([18.0, 9.0])
    assert [row[c.index("P_loss_total_W")] for row in r["rows"]] == pytest.approx([18.0, 9.0])
    assert {x["name"]: x["ok"] for x in r["health"]}["ac_power_balance[0 Hz]"] is True


@pytest.mark.parametrize("bad", [[], [-50.0], [float("nan")]])
def test_ac_sweep_refuses_bad_frequencies(tmp_path, bad):
    with pytest.raises(ex.ExperimentInputError):
        ex.ac_sweep(_Resistor("ccore.fem"), bad, out_dir=tmp_path)


def test_inductance_refuses_zero_test_current_before_solving(tmp_path):
    f = FakeFemm("spm_age.fem")
    with pytest.raises(ex.ExperimentInputError):
        ex.inductance(f, current=0.0, out_dir=tmp_path)
    assert not any(c[0] == "mi_analyze" for c in f.calls)


def test_inductance_dq_without_iq_does_not_grade_cogging_against_zero(tmp_path):
    # i_q = 0: the dq torque is 0 while the FEM torque is the cogging torque at that position
    f = FakeFemm("spm_age.fem")
    f.angle = 7.5                                     # cogging 0.01 sin(90 deg) = 0.01 N m
    r = ex.inductance(f, dq={"poles": 4, "id": 5, "iq": 0}, torque_groups=[1], out_dir=tmp_path)
    assert {c["name"]: c["ok"] for c in r["health"]}["torque_fem_vs_dq"] is None


def test_back_emf_refuses_too_few_samples(tmp_path):
    with pytest.raises(ex.ExperimentInputError):
        ex.back_emf(FakeFemm("spm_age.fem"), [1], poles=4, steps=2, out_dir=tmp_path)


def _with_frequency(src: Path, dst: Path, hz: float) -> Path:
    import re
    txt = src.read_text(encoding="utf-8")
    dst.write_text(re.sub(r"(\[Frequency\]\s*=\s*)\S+", rf"\g<1>{hz:g}", txt), encoding="utf-8")
    return dst


def test_magnetostatic_experiment_on_a_time_harmonic_model_is_never_pass(tmp_path):
    f = FakeFemm("spm_age.fem")
    f.fixture = _with_frequency(f.fixture, tmp_path / "spm50.fem", 50)
    r = ex.cogging(f, [1], slots=12, poles=4, steps=31, out_dir=tmp_path)
    assert r["health_summary"]["verdict"] != "PASS" and any("50 Hz" in w for w in r["warnings"])


def test_failed_save_of_the_restored_model_is_reported(tmp_path):
    class NoSave(FakeFemm):
        def call(self, name, *a, **k):
            if name == "mi_saveas" and a[0].endswith("locked.fem"):
                raise RuntimeError("permission denied")
            return super().call(name, *a, **k)

    r = ex.cogging(NoSave("spm_age.fem"), [1], slots=12, poles=4, steps=31, out_dir=tmp_path,
                   restore_path=str(tmp_path / "locked.fem"))
    assert any("permission denied" in w for w in r["warnings"])


def test_parametric_plots_the_series_when_one_case_fails(tmp_path):
    pytest.importorskip("matplotlib")

    class Flaky(FakeFemm):
        def call(self, name, *a, **k):
            if name == "mi_modifycircprop" and a[2] == 2.0:
                raise RuntimeError("no")
            return super().call(name, *a, **k)

    cases = [{"params": {"I": i}, "commands": [{"command": "mi_modifycircprop", "args": ["coil", 1, i]}]}
             for i in (1.0, 2.0, 3.0)]
    r = ex.parametric(Flaky("ccore.fem"), cases, [{"name": "psi", "kind": "circuit", "circuit": "coil"}],
                      out_dir=tmp_path)
    assert [row[-1] is None for row in r["rows"]] == [False, True, False]
    assert "png_psi" in r["files"] and r["health_summary"]["verdict"] == "FAIL"


class _Ans:
    def block_labels(self):
        return [{"material": "M", "x": 1.0, "y": 0.0, "magdir": 0.0},
                {"material": "M", "x": 2.0, "y": 0.0, "magdir": 0.0, "magdir_formula": "theta"},
                {"material": "M", "x": 3.0, "y": 0.0, "magdir": 0.0}]

    def materials(self):
        return [{"BlockName": "M", "H_c": 1e6, "Mu_x": 1.0}]

    def element_labels(self):
        return np.array([0, 1, 2])


def test_skipped_magnet_is_inconclusive_not_silently_passed():
    rows, checks = ex.magnet_operating_points(_Ans(), [[0.8, 0], [0.8, 0], [0.9, 0]], [1, 1, 1])
    assert len(rows) == 3 and len(checks) == 3
    assert health.summarize(checks)["verdict"] == "CHECK"


def test_torque_vs_slip_refuses_rotor_positions_on_a_sector(tmp_path):
    from femm_agent import preflight

    f = FakeFemm("spm_age.fem")
    old = preflight.sector_extent_deg
    try:
        preflight.sector_extent_deg = lambda *a, **k: 90.0
        with pytest.raises(preflight.PreflightError):
            ind.torque_vs_slip(f, [0.1], current=1.0, poles=4, rotor_groups=[1], bar_groups=[1], rotor_angles=[0, 3],
                               out_dir=tmp_path)
    finally:
        preflight.sector_extent_deg = old
    assert f.angle == 0
