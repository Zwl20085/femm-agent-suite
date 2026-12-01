"""Templates added after 0.3.0 phase 1 (induction, inductor_ei, transformer, solenoid) and the induction
experiment torque_vs_slip: registry, parameter validation, builders through a recording link, pure
helpers, the experiment against an analytic fake engine and the MCP tool through the registry."""
import cmath
import json
import math
import shutil
from pathlib import Path

import pytest

import test_server_tools as fake_srv
from femm_agent import experiments_induction as ei
from femm_agent import templates, templates_devices as td, templates_induction as ti
from femm_agent.server import build_server
from test_experiments import FIX
from test_templates import Rec, _labels

NEW = ("induction", "inductor_ei", "transformer", "solenoid")


def test_new_templates_are_registered_with_their_families():
    fams = {t["name"]: t["family"] for t in templates.list_templates()}
    assert fams["induction"] == "induction-machine" and fams["inductor_ei"] == "inductor"
    assert fams["transformer"] == "transformer" and fams["solenoid"] == "actuator"
    for name in NEW:
        assert templates.describe(name)["returns"]


@pytest.mark.parametrize("name,params,fragment,hint_fragment", [
    ("induction", {"rotor_bars": 36}, "rotor locks", "different from the slot count"),
    ("induction", {"bar_open": 4.0}, "narrower than the bar", "bar_open < bar_w"),
    ("induction", {"bar_depth": 43.5},"reach the rotor centre", "Reduce bar_depth"),
    ("induction", {"bar_w": 9}, "rotor teeth vanish", "Reduce bar_w"),
    ("induction", {"bar_type": "open"}, "not one of", "'closed', 'semi-closed'"),
    ("induction", {"slip": -0.1}, "out of range", "slip"),
    ("induction", {"frequency": 0}, "out of range", "supply frequency"),
    ("induction", {"slots": 35}, "no balanced 3-phase winding", "multiple of 3 t"),
    ("induction", {"turns_per_slot": 31}, "must be even", "even turns_per_slot"),
    ("induction", {"steel": "linear:x"}, "positive number", "linear:2000"),
    ("induction", {"pole_pairs": 2, "poles": 4}, "exactly one", "poles"),
    ("inductor_ei", {"gap_location": "outer"}, "not one of", "'center', 'all'"),
    ("inductor_ei", {"window_w": 2}, "no room for the coil across", "window_w"),
    ("inductor_ei", {"gap": 29.5}, "reaches the coil", "Reduce gap"),
    ("inductor_ei", {"core": "linear:-5"}, "positive number", "linear:2000"),
    ("transformer", {"window_w": 10}, "do not fit across the window", "window_w"),
    ("transformer", {"winding_h": 40}, "does not fit in window_h", "winding_h < window_h"),
    ("transformer", {"core_type": "toroid"}, "not one of", "'shell', 'core'"),
    ("transformer", {"turns_secondary": 0}, "out of range", "secondary turns"),
    ("solenoid", {"hole_r": 6.0}, "does not fit through", "hole_r > plunger_r"),
    ("solenoid", {"plunger_len": 20}, "reach below the bottom plate", "plunger_len"),
    ("solenoid", {"coil_ri": 6.2}, "coil_ri", "Increase coil_ri"),
    ("solenoid", {"stop_len": 30}, "below the top of the bottom plate", "stop_len"),
])
def test_new_templates_refuse_bad_params_with_a_hint(name, params, fragment, hint_fragment):
    with pytest.raises(templates.TemplateInputError) as e:
        templates.validate(name, params)
    assert fragment in str(e.value), str(e.value)
    assert e.value.hint and hint_fragment in e.value.hint, e.value.hint


# ----------------------------------------------------------------------------- builders (recording link)

def test_induction_build_through_a_recorder():
    rec = Rec()
    meta = templates.build(rec, "induction", "m/im.fem")
    json.dumps(meta)
    assert meta["poles"] == 4 and meta["slots"] == 36 and meta["layers"] == 2
    assert meta["winding"]["kw1"] == pytest.approx(0.9598, abs=1e-4)
    assert meta["slip_frequency_Hz"] == pytest.approx(2.5) and meta["torque_groups"] == [1, 4]
    assert meta["slip_test"] == {"frequency": 50.0, "poles": 4, "current": 4.0, "circuits": ["A", "B", "C"],
                                 "rotor_groups": [1, 4], "bar_groups": [4]}
    assert meta["rotor_angles_one_pitch"] == pytest.approx([0, 360 / 28 / 4, 360 / 28 / 2, 3 * 360 / 28 / 4])
    assert rec.calls[1] == ("mi_probdef", (2.5, "millimeters", "planar", 1e-8, 80.0, 30))
    # bar material: non-magnetic, 34.45 MS/m, no circuit; 28 bar labels in group 4 with no circuit and 0 turns
    assert ("mi_addmaterial", (ti.BAR_MATERIAL, 1, 1, 0, 0, 34.45, 0, 0, 1, 0, 0, 0, 0, 0)) in rec.calls
    labs = _labels(rec)
    bars = [a for _, _, a in labs if a[0] == ti.BAR_MATERIAL]
    assert len(bars) == 28 and all(a[3] == "" and a[5] == 4 and a[6] == 0 for a in bars)
    coils = [a for _, _, a in labs if a[0] == "Copper"]
    assert len(coils) == 72 and all(abs(a[6]) == 15 for a in coils)        # double layer: 30 turns / slot
    circ = {args[0]: args[1] for name, args in rec.calls if name == "mi_addcircprop"}
    assert circ["A"] == 4 and circ["B"] == pytest.approx(cmath.rect(4, -2 * math.pi / 3))
    assert circ["C"] == pytest.approx(cmath.rect(4, 2 * math.pi / 3))
    est = meta["estimate"]
    assert set(est["tolerance"]) <= set(est) and est["psi_phase_peak_Wb_at_s0"] == pytest.approx(
        est["magnetising_inductance_H"] * 4.0)
    assert rec.calls[-1] == ("mi_saveas", ("m/im.fem",))


def test_induction_end_rings_and_slip_zero():
    rec = Rec()
    meta = templates.build(rec, "induction", "m/im.fem", end_ring_factor=0.5, slip=0.0, bar_type="closed")
    assert meta["bar_conductivity_effective_MS_per_m"] == pytest.approx(34.45 / 1.5)
    assert rec.calls[1][1][0] == 0.0                                        # slip 0: magnetostatic
    circ = {args[0]: args[1] for name, args in rec.calls if name == "mi_addcircprop"}
    assert circ["B"] == pytest.approx(-2.0) and isinstance(circ["B"], float)  # real parts only at 0 Hz
    assert meta["estimate"]["carter_rotor"] == 1.0                          # closed slots: no rotor opening


def test_induction_estimates_match_hand_values():
    lm = ti.magnetising_inductance(radius_m=0.04475, length_m=0.08, gap_eff_m=1.16e-3 * 0.5, pole_pairs=2,
                                   turns_per_phase=180, kw1=0.96)
    hand = 1.5 * 4 * 4e-7 * math.pi * 0.04475 * 0.08 * (0.96 * 180) ** 2 / (math.pi * 0.58e-3 * 4)
    assert lm == pytest.approx(hand)
    r_bar, r_r = ti.rotor_referred_resistance(bars=28, turns_per_phase=180, kw1=0.96, bar_length_m=0.08,
                                              bar_area_m2=31.5e-6, sigma_S_per_m=34.45e6)
    assert r_bar == pytest.approx(0.08 / (34.45e6 * 31.5e-6))
    assert r_r == pytest.approx(12 * (0.96 * 180) ** 2 / 28 * r_bar)
    cur = ti.phase_currents(2.0)
    assert sum(cur.values()) == pytest.approx(0, abs=1e-12) and abs(cur["B"]) == pytest.approx(2.0)


@pytest.mark.parametrize("loc,turns_rows", [("center", 2), ("all", 2)])
def test_inductor_ei_build_through_a_recorder(loc, turns_rows):
    rec = Rec()
    meta = templates.build(rec, "inductor_ei", "m/l.fem", gap_location=loc, core="linear:2000")
    json.dumps(meta)
    labs = _labels(rec)
    coil = [a for _, _, a in labs if a[0] == "Copper"]
    assert sorted(a[6] for a in coil) == [-100, 100] and all(a[3] == "coil" for a in coil)
    air = [(x, y) for x, y, a in labs if a[0] == "Air"]
    assert len(air) == (2 if loc == "center" else 1)                       # closed windows need their own label
    segs = [args for name, args in rec.calls if name == "mi_addsegment"]
    keys = [tuple(sorted((tuple(round(v, 9) for v in s[:2]), tuple(round(v, 9) for v in s[2:])))) for s in segs]
    assert len(keys) == len(set(keys))                                      # no duplicate segments
    e = meta["estimate"]
    assert e["inductance_H"] == pytest.approx(e["inductance_gap_H"] + e["inductance_window_H"])
    assert e["inductance_no_fringing_H"] < e["inductance_gap_H"]


def test_roters_and_rogowski():
    assert td.roters_fringe(1.0, 10.0) == pytest.approx(2 / math.pi * math.log(1 + 5 * math.pi))
    assert td.roters_fringe(1.0, 10.0, aligned=True) == pytest.approx(math.log(1 + 10 * math.pi) / math.pi)
    assert td.roters_fringe(0.0, 1.0) == 0.0
    assert td.rogowski_factor(36, 10) == pytest.approx(1 - (1 - math.exp(-math.pi * 3.6)) / (math.pi * 3.6))
    assert 0 < td.rogowski_factor(5, 10) < td.rogowski_factor(50, 10) < 1


@pytest.mark.parametrize("core_type", ["shell", "core"])
def test_transformer_build_through_a_recorder(core_type):
    rec = Rec()
    meta = templates.build(rec, "transformer", "m/t.fem", core_type=core_type)
    json.dumps(meta)
    labs = _labels(rec)
    pri = sorted(a[6] for _, _, a in labs if a[3] == "primary")
    sec = sorted(a[6] for _, _, a in labs if a[3] == "secondary")
    assert pri == [-100, 100] and sec == [-50, 50]
    # +turns of both windings on the same side of the leg (open circuit psi2/psi1 = +N2/N1)
    side = {a[3]: x for x, _, a in labs if a[3] and a[6] > 0}
    leg = 0.0 if core_type == "shell" else 10.0
    assert (side["primary"] - leg) * (side["secondary"] - leg) > 0
    assert meta["short_circuit_secondary_current"] == pytest.approx(-0.4)
    est = meta["estimate"]
    assert est["turns_ratio"] == 0.5 and est["tolerance"]["turns_ratio"] == 0.01
    dist = (4 / 3 + 2 + 4 / 3) * 1e-3
    one_side = 4e-7 * math.pi * 1e4 * 0.04 * dist / 0.040
    if core_type == "shell":
        assert est["leakage_inductance_H"] == pytest.approx(2 * one_side)
    else:
        outside = 4e-7 * math.pi * 1e4 * 0.04 * dist / (0.036 / td.rogowski_factor(36, 10))
        assert est["leakage_inductance_H"] == pytest.approx(one_side + outside)


def test_solenoid_build_through_a_recorder():
    rec = Rec()
    meta = templates.build(rec, "solenoid", "m/s.fem")
    json.dumps(meta)
    assert rec.calls[1] == ("mi_probdef", (0, "millimeters", "axi", 1e-8, 0, 30))
    z = meta["z_mm"]
    assert z["stop_face"] - z["plunger_top"] == pytest.approx(2.0) and z["plunger_bottom"] <= -2.0
    labs = _labels(rec)
    assert [a[5] for _, _, a in labs if a[0] == "1010 Steel (hot rolled)"] == [1, 2]
    est = meta["estimate"]
    mu0 = 4e-7 * math.pi
    a = math.pi * 0.006 ** 2
    phi = 400 / (0.002 / (mu0 * a) + math.log(6.3 / 6.0) / (2 * math.pi * mu0 * 0.004))
    assert est["force_N"] == pytest.approx(phi * phi / (2 * mu0 * a))
    rect = (-1e-3, z["plunger_bottom"] - 1e-3, 6.0 + 1e-3, z["plunger_top"] + 1e-3, 4)
    assert ("mi_selectrectangle", rect) in rec.calls                       # the plunger becomes group 1


# ----------------------------------------------------------------------------- torque_vs_slip (pure parts)

def test_single_maximum_and_flux_balance_rules():
    ok = ei.single_maximum([0, 0.01, 0.03, 0.1, 1], [0, 1.0, 2.0, 1.0, 0.2])
    assert ok["ok"] is True and ok["value"] == 0.03 and "inside" in ok["message"]
    two = ei.single_maximum([0.01, 0.02, 0.03, 0.04], [1.0, 0.5, 0.9, 0.2])
    assert two["ok"] is False and "more than one maximum" in two["message"]
    neg = ei.single_maximum([0.01, 0.02, 0.5], [1.0, 0.5, -0.1])
    assert neg["ok"] is False and "not positive" in neg["message"]
    assert ei.single_maximum([0.01, 2.0], [1, 2])["ok"] is None
    assert ei.flux_balance([1, cmath.rect(1.01, 2), cmath.rect(0.99, 4)])["ok"] is True
    bad = ei.flux_balance([1, 1, 0.9])
    assert bad["ok"] is False and "rotor_angles" in bad["message"]
    # one frozen rotor position: informational, with the measured spread and the rotor_angles hint
    one = ei.flux_balance([1, 1, 0.9], averaged=False)
    assert one["ok"] is None and one["value"] == pytest.approx(0.1 / (2.9 / 3))
    assert "rotor_angles_one_pitch" in one["message"] and "rotor_angles" in one["detail"]["hint"]
    assert ei.flux_balance([1, 1, 0.99], averaged=False)["ok"] is True


@pytest.mark.parametrize("slips,fragment", [([], "empty"), ([0.1, -0.1], ">= 0"), ([0.1, 0.1], "distinct"),
                                            (["a"], "numbers")])
def test_torque_vs_slip_refuses_bad_slips(slips, fragment):
    with pytest.raises(ei.ExperimentInputError, match=fragment):
        ei._check_slips(slips)
    with pytest.raises(ei.ExperimentInputError, match="distinct"):
        ei._check_angles([0, 0])


class FakeInduction:
    """Analytic stand-in for a cage machine at 50 Hz, p = 2: current-fed torque
    T = 2 Tm (s/sm) / (1 + (s/sm)^2), bar loss = T w_sync s exactly, flux linkage L I / (1 + j s/sm);
    the slip comes from the problem frequency. ``pos_ripple`` adds a rotor-position term to psi_A."""

    def __init__(self, fixture="spm_age.fem", tm=2.5, sm=0.03, L=0.1, pos_ripple=0.0):
        self.fixture = FIX / fixture
        self.tm, self.sm, self.L, self.pos_ripple = tm, sm, L, pos_ripple
        self.freq = 0.0
        self.angle = 0.0
        self.currents = {}
        self.calls = []
        self.connected = True

    def close(self):
        self.connected = False

    def _s(self):
        return self.freq / 50.0

    def _t(self):
        x = self._s() / self.sm
        return 2 * self.tm * x / (1 + x * x)

    def call(self, name, *args, timeout=None):
        self.calls.append((name, args))
        if name == "mi_saveas":
            Path(args[0]).parent.mkdir(parents=True, exist_ok=True)
            if Path(args[0]).resolve() != self.fixture.resolve():
                shutil.copyfile(self.fixture, args[0])
            return None
        if name == "mi_probdef":
            self.freq = args[0]
        elif name == "mi_modifycircprop":
            self.currents[args[0]] = complex(args[2])
        elif name == "mi_moverotate":
            self.angle += args[2]
        elif name == "mo_blockintegral":
            w_sync = 2 * math.pi * 50 / 2
            loss = self._t() * w_sync * self._s()
            return {22: self._t(), 4: loss, 6: loss}.get(args[0], 0.0)
        elif name == "mo_getcircuitproperties":
            i = self.currents.get(args[0], 0j)
            psi = self.L * i / (1 + 1j * self._s() / self.sm)
            if args[0] == "A":
                psi *= 1 + self.pos_ripple * math.cos(math.radians(28 * self.angle))
            return [i, 0.2 * i + 1j * 2 * math.pi * self.freq * psi, psi]
        return None


def test_torque_vs_slip_offline(tmp_path):
    fake = FakeInduction()
    r = ei.torque_vs_slip(fake, [0, 0.01, 0.03, 0.1, 1.0], frequency=50, current=4.0, poles=4, rotor_groups=[1],
                          bar_groups=[1], out_dir=tmp_path)
    json.dumps(r)
    cols = r["columns"]
    rows = {row[0]: dict(zip(cols, row)) for row in r["rows"]}
    assert rows[0]["slip_frequency_Hz"] == pytest.approx(ei.SLIP_ZERO * 50)
    assert rows[0.03]["torque_Nm"] == pytest.approx(2.5) and rows[0.03]["torque_from_bar_loss_Nm"] == pytest.approx(2.5)
    assert rows[0.1]["R_phase_ohm"] == pytest.approx(0.2)
    assert rows[0.1]["psi_per_A_H"] == pytest.approx(0.1 / abs(1 + 1j * 0.1 / 0.03))
    chk = {c["name"]: c for c in r["health"]}
    assert chk["torque_slip_single_maximum"]["ok"] is True and chk["torque_zero_at_synchronous"]["ok"] is True
    assert all(chk[f"airgap_power_balance[s={s:g}]"]["ok"] for s in (0.01, 0.03, 0.1, 1.0))
    assert "airgap_power_balance[s=0]" not in chk
    assert r["summary"]["slip_at_peak"] == 0.03 and r["timing"]["solves"] == 6        # 5 slips + final re-solve
    assert fake.freq == 0.0 and fake.currents["A"] == 0                                # frequency and currents restored
    set_b = [c for n, c in fake.calls if n == "mi_modifycircprop"][1]
    assert set_b[0] == "B" and set_b[2] == pytest.approx(cmath.rect(4, -2 * math.pi / 3))


def test_torque_vs_slip_averages_rotor_positions(tmp_path):
    single = ei.torque_vs_slip(FakeInduction(pos_ripple=0.1), [0.5], frequency=50, current=4.0, poles=4,
                               rotor_groups=[1], bar_groups=[1], out_dir=tmp_path)
    fake = FakeInduction(pos_ripple=0.1)
    pitch = 360 / 28
    avg = ei.torque_vs_slip(fake, [0.5], frequency=50, current=4.0, poles=4, rotor_groups=[1], bar_groups=[1],
                            rotor_angles=[0, pitch / 4, pitch / 2, 3 * pitch / 4], out_dir=tmp_path)
    name = "three_phase_flux_balance[s=0.5]"
    one = {c["name"]: c for c in single["health"]}[name]
    assert one["ok"] is None and one["value"] > 0.03                                # 10 % ripple at angle 0: informational
    assert single["health_summary"]["failed"] == 0 and "rotor_angles" in one["detail"]["hint"]
    assert {c["name"]: c for c in avg["health"]}[name]["ok"] is True                 # averages out over one pitch
    assert fake.angle == pytest.approx(0) and avg["summary"]["rotor_angles_deg"][1] == pytest.approx(pitch / 4)
    assert avg["timing"]["solves"] == 5
    # averaging that does not average (two positions one bar pitch apart) is a hard check and fails
    same = ei.torque_vs_slip(FakeInduction(pos_ripple=0.1), [0.5], frequency=50, current=4.0, poles=4,
                             rotor_groups=[1], bar_groups=[1], rotor_angles=[0, pitch], out_dir=tmp_path)
    assert {c["name"]: c for c in same["health"]}[name]["ok"] is False


def test_torque_vs_slip_reports_progress(tmp_path):
    from femm_agent import experiments_core

    events = []
    pitch = 360 / 28
    with experiments_core.progress(events.append):
        r = ei.torque_vs_slip(FakeInduction(), [0, 0.03, 1.0], frequency=50, current=4.0, poles=4, rotor_groups=[1],
                              bar_groups=[1], rotor_angles=[0, pitch / 2], out_dir=tmp_path)
    for e in events:
        json.dumps(e, allow_nan=False)
    steps = [e for e in events if not e.get("done")]
    assert [e["step"] for e in steps] == list(range(1, 7)) and all(e["total"] == 6 for e in steps)
    assert events[-1] == {"experiment": "torque_vs_slip", "done": True}
    v = steps[1]["values"]                                   # s = 0.03 at the first rotor position
    assert v["slip"] == 0.03 and v["rotor_angle_deg"] == 0 and v["torque_Nm"] == pytest.approx(2.5)
    assert {"slip_frequency_Hz", "bar_loss_W", "rotor_loss_W", "torque_from_bar_loss_Nm", "psi_A_Wb"} <= set(v)
    assert steps[0]["values"]["torque_from_bar_loss_Nm"] is None       # slip 0
    assert steps[3]["values"]["rotor_angle_deg"] == pytest.approx(pitch / 2)
    assert not any("progress" in w for w in r["warnings"])


def test_torque_vs_slip_needs_a_current_and_three_circuits(tmp_path):
    with pytest.raises(ei.ExperimentInputError, match="must be > 0 A"):
        ei.torque_vs_slip(FakeInduction(), [0.1], poles=4, rotor_groups=[1], bar_groups=[1], out_dir=tmp_path)
    with pytest.raises(ei.ExperimentInputError, match="three stator phases"):
        ei.torque_vs_slip(FakeInduction(), [0.1], poles=4, circuits=["A", "B"], out_dir=tmp_path)
    with pytest.raises(ei.ExperimentInputError, match="exactly one"):
        ei.torque_vs_slip(FakeInduction(), [0.1], poles=4, pole_pairs=2, out_dir=tmp_path)


# ----------------------------------------------------------------------------- MCP tool (fake engine)

@pytest.fixture()
def tools(tmp_path):
    eng = fake_srv.FakeEngine()
    _mcp, ctx = build_server(fake_srv.FakeSessions(eng, tmp_path))
    yield ctx
    ctx.sessions.close_all()


def test_torque_vs_slip_tool(tools, tmp_path):
    ctx = tools
    assert "femm_experiment_torque_vs_slip" in ctx.extras["groups"]["experiments"]
    fn = ctx.extras["tools"]["femm_experiment_torque_vs_slip"]
    r = fn(session="im")                                      # no document open yet
    assert not r["ok"] and "femm_" in r["error"]["hint"]
    s = ctx.sessions.open("im")
    doc = tmp_path / "im.fem"
    shutil.copyfile(FIX / "spm_age.fem", doc)
    s.link = FakeInduction()
    s.physics, s.document, s.solved, s.checked = "magnetics", doc.as_posix(), True, True
    r = fn(slips=[0.01, 0.03, 0.1], poles=4, current=4.0, rotor_groups=[1], bar_groups=[1], session="im")
    json.dumps(r)
    assert r["ok"], r.get("error")
    res = r["result"]
    assert res["experiment"] == "torque_vs_slip" and res["summary"]["slip_at_peak"] == 0.03
    assert s.solved is True and s.checked is False
    bad = fn(slips=[-1], poles=4, current=4.0, rotor_groups=[1], bar_groups=[1], session="im")
    assert not bad["ok"] and ">= 0" in bad["error"]["message"] and "generating" in bad["error"]["hint"]
    assert "trace" not in bad["error"]                         # an input error, reported without a traceback
