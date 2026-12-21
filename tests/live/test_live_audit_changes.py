"""Live checks of behaviour changed or doubted in the 2026-12 audit: ac_sweep at 0 Hz, templates whose slot / bar
corners come close to the gap, a coilgun slug that covers the default air label, mirroring everything selected."""
import pytest

pytestmark = pytest.mark.live


def test_ac_sweep_at_zero_hz_balances_dc_power(tools):
    ok = tools.ok
    meta = ok("femm_build_benchmark", kind="round_wire")
    r = ok("femm_experiment_ac_sweep", frequencies=[0, 50])
    checks = {c["name"]: c for c in r["health"]}
    assert checks["ac_power_balance[0 Hz]"]["ok"] is True, checks
    assert checks["ac_power_balance[50 Hz]"]["ok"] is True, checks
    row = dict(zip(r["columns"], r["rows"][0]))
    current = 1.0                                               # the benchmark's default, a DC value at 0 Hz
    # mesh polygon against circle: the wire area is about 0.1 % small
    assert row["P_in_W"] == pytest.approx(current ** 2 * meta["estimate"]["R_dc_ohm"], rel=0.01)


@pytest.mark.parametrize("name, params", [
    ("induction", {"rotor_bars": 10, "bar_w": 14, "bridge": 1.2}),
    ("spm_outer", {"slots": 6, "poles": 4, "slot_w": 14, "slot_depth": 7, "tip_h": 1.5}),
])
def test_wide_slots_and_bars_the_validator_accepts_do_mesh(tools, name, params):
    tools.ok("femm_template_build", name=name, params=params, path=f"corner_{name}.fem")
    assert tools.ok("femm_solve")["elements"] > 1000


def test_coilgun_slug_over_the_default_air_label(tools):
    tools.ok("femm_build_benchmark", kind="coilgun", path="coilgun_big.fem",
             params={"slug_radius": 1.35, "slug_z": 2.2, "coil_ro": 0.6, "domain_radius": 6})
    assert tools.ok("femm_solve")["elements"] > 1000


def test_mirror_all_copies_every_selected_kind(tools):
    ok = tools.ok
    ok("femm_new_document", physics="magnetics")
    ok("femm_problem_define", units="mm", depth=10)
    ok("femm_draw_rectangle", x1=10, y1=0, x2=20, y2=10)
    ok("femm_add_arcs", arcs=[[20, 0, 20, 10, 90, 5]])
    ok("femm_material_load", names=["Air"])
    ok("femm_add_block_label", x=15, y=5, material="Air")
    before = ok("femm_geometry_summary")
    ok("femm_select", kind="rectangle", rectangle=[5, -5, 30, 15], entities="all")
    ok("femm_mirror_selected", x1=0, y1=-1, x2=0, y2=1, entities="all")
    after = ok("femm_geometry_summary")
    for kind in ("nodes", "segments", "arcs", "block_labels"):
        assert after[kind] == 2 * before[kind], (kind, before, after)
