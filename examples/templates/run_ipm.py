"""Interior-PM motor from the `ipm` template: build, solve, health check, cogging and the dq torque.

    python examples/templates/run_ipm.py [--layout flat]

Needs FEMM 5 (found automatically, or set FEMM_DIR). Output in examples/templates/out/ipm/.
"""
import argparse
from pathlib import Path

from femm_agent import diagnostics, experiments, ipc, templates

ap = argparse.ArgumentParser()
ap.add_argument("--layout", choices=["v", "flat"], default="v")
args = ap.parse_args()
out = Path(__file__).resolve().parent / "out" / "ipm"
out.mkdir(parents=True, exist_ok=True)
model = (out / f"ipm_{args.layout}.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49720), cwd=str(out))
try:
    meta = templates.build(link, "ipm", model, layout=args.layout)       # 24 slots / 4 poles, N42, M-19 14 mil
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model)               # no rotor groups: the air-gap element encloses the rotor
    print("health", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    age = {"method": "age", "gap_boundary": meta["air_gap_boundary"]}
    cg = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,
                             out_dir=out, restore_path=model, **age)
    print(f"cogging peak to peak {cg['summary']['peak_to_peak_Nm']:.4f} N m, period {cg['summary']['period_deg']:g} deg,"
          f" verdict {cg['health_summary']['verdict']}")
    # 0-30 deg mech = 60 deg elec, the torque ripple period of this 3-phase machine
    tq = experiments.torque_vs_angle(link, meta["rotate_groups"], start=0, stop=30, steps=13,
                                     drive={**meta["drive"], "id": 0.0, "iq": 10.0}, out_dir=out,
                                     restore_path=model, **age)
    # the check averages one period (end point excluded); summary.mean_torque_Nm averages all 13 rows
    c = next(c for c in tq["health"] if c["name"] == "mean_torque_vs_dq")
    print(f"torque at iq = 10 A, {c['name']} {'PASS' if c['ok'] else c['ok']}: {c['message']}; "
          f"verdict {tq['health_summary']['verdict']}")
finally:
    link.close()
