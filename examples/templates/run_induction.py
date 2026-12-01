"""Squirrel-cage induction motor from the `induction` template: torque vs slip at constant current.

    python examples/templates/run_induction.py [--quick]

Frozen-rotor time-harmonic model at the slip frequency (one solve per slip, about 13 s each with the
default 0.15 mm gap mesh; --quick uses 4 slips). Needs FEMM 5. Output in examples/templates/out/induction/.
"""
import argparse
from pathlib import Path

from femm_agent import diagnostics, experiments_induction, ipc, templates

ap = argparse.ArgumentParser()
ap.add_argument("--quick", action="store_true", help="4 slips instead of the default 10")
args = ap.parse_args()
out = Path(__file__).resolve().parent / "out" / "induction"
out.mkdir(parents=True, exist_ok=True)
model = (out / "induction.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49740), cwd=str(out))
try:
    meta = templates.build(link, "induction", model)     # 36 slots / 28 bars / 4 poles, 4 A peak, 50 Hz, s = 0.05
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model)
    print("health at s = 0.05:", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    slips = [0.0, 0.01, 0.03, 0.1] if args.quick else None             # None = the experiment's default sweep
    r = experiments_induction.torque_vs_slip(link, slips, **meta["slip_test"], out_dir=out, restore_path=model)
    cols = r["columns"]
    for row in r["rows"]:
        print(f"  s = {row[cols.index('slip')]:<6g} T = {row[cols.index('torque_Nm')]:.4f} N m")
    s = r["summary"]
    print(f"peak torque {s['peak_torque_Nm']:.4f} N m at s = {s['slip_at_peak']:g}, "
          f"synchronous speed {s['synchronous_speed_rpm']:g} rpm, verdict {r['health_summary']['verdict']}")
finally:
    link.close()
