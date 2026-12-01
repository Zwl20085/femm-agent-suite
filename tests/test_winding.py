"""Star-of-slots winding designer (femm_agent.winding) against textbook winding factors."""
import math

import pytest

from femm_agent import benchmarks, winding


@pytest.mark.parametrize("slots,poles,layers,kw1,q", [
    (12, 4, 1, 1.0, 1.0),          # q = 1, full pitch
    (12, 4, 2, 1.0, 1.0),
    (12, 8, 2, 0.8660, 0.5),       # tooth coils, q = 1/2
    (9, 6, 2, 0.8660, 0.5),
    (12, 10, 2, 0.9330, 0.4),      # 0.966 x 0.966
    (12, 14, 2, 0.9330, 2 / 7),
    (36, 4, 1, 0.9598, 3.0),       # q = 3 distribution factor sin(30)/(3 sin(10))
    (36, 4, 2, 0.9598, 3.0),       # full pitch double layer: the same
    (24, 4, 1, 0.9659, 2.0),
    (9, 8, 2, 0.9452, 0.375),
    (12, 10, 1, 0.9659, 0.4),      # single-layer tooth coils on every other tooth
    (12, 8, 1, 0.8660, 0.5),
])
def test_fundamental_winding_factor(slots, poles, layers, kw1, q):
    d = winding.design(slots, poles=poles, layers=layers)
    assert d["feasible"], d["reason"]
    assert d["kw1"] == pytest.approx(kw1, abs=1e-4)
    assert d["q"] == pytest.approx(q)
    assert d["t"] == math.gcd(slots, poles // 2)
    assert d["phase_axis_deg"] == pytest.approx({"A": 0.0, "B": 120.0, "C": -120.0}, abs=1e-6)
    assert len(d["layout"]) == slots and all(len(sl) == layers for sl in d["layout"])
    res = winding.analyse(d["layout"], d["slot_angles_deg"], poles // 2)
    assert res["balanced"] and res["kw"]["1"] == pytest.approx(d["kw1"])
    assert d["cogging_period_deg"] == pytest.approx(360 / math.lcm(slots, poles))


def test_distribution_factor_harmonics_36s_4p():
    d = winding.design(36, poles=4, layers=1, harmonics=[5, 7])
    for n in (5, 7):   # kd_n = sin(n q a / 2) / (q sin(n a / 2)), q = 3, a = 20 deg elec
        kd = abs(math.sin(math.radians(n * 30)) / (3 * math.sin(math.radians(n * 10))))
        assert d["kw"][str(n)] == pytest.approx(kd, abs=1e-9)


def test_short_pitch_factor():
    d = winding.design(36, poles=4, layers=2, coil_span=7)       # 7/9 pitch
    kp = math.sin(math.radians(7 / 9 * 90))
    kd = math.sin(math.radians(30)) / (3 * math.sin(math.radians(10)))
    assert d["coil_span"] == 7 and d["kw1"] == pytest.approx(kp * kd, abs=1e-9)


def test_subharmonic_of_fractional_slot_winding():
    d = winding.design(12, poles=10, layers=2, harmonics=[0.2, 1, 7])      # 0.2 x p = 1 pole pair
    assert set(d["kw"]) == {"0.2", "1", "7"} and d["kw"]["0.2"] < 0.1
    with pytest.raises(winding.WindingInputError):
        winding.design(12, poles=10, harmonics=[0.3])                   # 1.5 pole pairs


def test_agrees_with_spm_benchmark_12s_4p():
    d = winding.design(12, poles=4, layers=1)
    assert d["slot_offset_deg"] == pytest.approx(15.0)
    assert winding.slot_phases(d) == benchmarks.spm_slot_phases(12, 2, 15.0)


def test_double_layer_returns_follow_the_coil_span():
    d = winding.design(12, poles=10, layers=2)
    Q, y = 12, d["coil_span"]
    for k in range(Q):
        ph, s = d["layout"][k][0]
        assert d["layout"][(k + y) % Q][1] == [ph, -s]


@pytest.mark.parametrize("slots,poles,layers,why", [
    (12, 12, 2, "Q / (3 t)"),
    (10, 4, 2, "not a multiple of 3"),
    (9, 6, 1, "even number of slots"),
    (6, 6, 2, "Q / (3 t)"),        # t = 3, Q / 3t = 2/3
])
def test_infeasible_combinations(slots, poles, layers, why):
    d = winding.design(slots, poles=poles, layers=layers)
    assert d["feasible"] is False and why in d["reason"] and d["layout"] is None


@pytest.mark.parametrize("kw", [
    {"slots": 12, "poles": 4, "layers": 3},
    {"slots": 12, "poles": 4, "layers": 1, "coil_span": 3},
    {"slots": 12, "poles": 5},
    {"slots": 12, "poles": 4, "pole_pairs": 2},
    {"slots": 2.5, "poles": 4},
    {"slots": 12, "poles": 4, "coil_span": 12},
])
def test_bad_input_raises_with_hint(kw):
    with pytest.raises(winding.WindingInputError) as e:
        winding.design(**kw)
    assert e.value.tool_input is True and isinstance(e.value, ValueError)


def test_pole_pairs_alias():
    assert winding.design(12, pole_pairs=5)["layout"] == winding.design(12, poles=10)["layout"]


def test_analyse_flags_unbalanced_layout():
    sides = [[s] for s in benchmarks.spm_slot_phases(12, 4, 15.0)]          # 12 slots / 8 poles: not balanced
    res = winding.analyse(sides, [15.0 + 30 * k for k in range(12)], 4)
    assert res["balanced"] is False and res["reason"]
