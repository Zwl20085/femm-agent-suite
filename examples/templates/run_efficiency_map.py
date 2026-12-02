"""Torque-speed envelope and efficiency estimate of the `ipm` template (V magnets, 24 slots, 4 poles).

    python examples/templates/run_efficiency_map.py [--quick] [--no-iron]

A flux-linkage map psi_d(id, iq), psi_q(id, iq) from magnetostatic solves (7 x 7 grid, each point the
mean of 3 rotor positions over 60 deg elec, about 150 solves), then MTPA / field weakening / MTPV and
losses: copper from an estimated DC resistance (semicircular end turns assumed), iron loss from the
FEMM 5 core-loss example's M-19 coefficients (3 x 3 operating points, each swept over one electrical
period, about 320 solves). About 6 min on a desktop; --quick uses a 5 x 5 map and a 2 x 2 loss grid.
The result is an ESTIMATE: its health verdict is never PASS and `doubts` lists what is neglected.
Needs FEMM 5. Output in examples/templates/out/efficiency_map/.
"""
import argparse
from pathlib import Path

from femm_agent import experiments_dqmap, ipc, templates
from femm_agent.studio.offers import pm_drive_defaults

ap = argparse.ArgumentParser()
ap.add_argument("--quick", action="store_true", help="5 x 5 map, 2 x 2 iron-loss grid")
ap.add_argument("--no-iron", action="store_true", help="copper-loss-only map")
args = ap.parse_args()
out = Path(__file__).resolve().parent / "out" / "efficiency_map"
out.mkdir(parents=True, exist_ok=True)
model = (out / "ipm.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49780), cwd=str(out))
try:
    meta = templates.build(link, "ipm", model)
    lim = pm_drive_defaults(meta)            # i_max from 6 A/mm^2 RMS in the slot copper, v_dc for ~3000 rpm base
    n = 5 if args.quick else 7
    r = experiments_dqmap.efficiency_map(
        link, i_max=lim["i_max"], v_dc=lim["v_dc"], winding=experiments_dqmap.winding_from_template(meta),
        iron_loss=None if args.no_iron else "m19_femm_example", loss_grid=2 if args.quick else 3,
        poles=meta["poles"], slots=meta["slots"], method="age", gap_boundary=meta["air_gap_boundary"],
        gap_side=meta["air_gap_rotor_side"], rotate_groups=meta["rotate_groups"], n_id=n, n_iq=n,
        out_dir=out, restore_path=model)
    s = r["summary"]
    print(f"i_max {s['i_max_A']:g} A peak, v_dc {s['v_dc_V']:g} V, R {s['r_phase_ohm']:.4g} ohm ({s['r_phase_source']})")
    top = "unbounded" if s["max_speed_rpm"] is None else f"{s['max_speed_rpm']:.0f} rpm"
    print(f"base speed {s['base_speed_rpm']:.0f} rpm, max speed {top}, "
          f"peak torque {s['peak_torque_Nm']:.3f} N m, max power {s['max_power_W']:.0f} W")
    print(f"peak efficiency (ESTIMATE) {100 * s['peak_efficiency']:.1f} % at {s['peak_efficiency_at']} "
          f"({s['loss_model']}; neglected: {', '.join(s['neglected_losses'])})")
    for c in r["health"]:
        print(f"  {c['name']:<28} {str(c['ok']):<5} {c['message'][:110]}")
    print("verdict", r["health_summary"]["verdict"], "| timing", r["timing"])
    print("doubts:")
    for d in r["doubts"]:
        print("  -", d)
    print("plots:", {k: v for k, v in r["files"].items() if k.startswith("png_")})
finally:
    link.close()
