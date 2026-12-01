"""Plunger solenoid from the `solenoid` template: pull force along the stroke, stress tensor vs virtual work.

    python examples/templates/run_solenoid.py

Needs FEMM 5. Output in examples/templates/out/solenoid/.
"""
from pathlib import Path

from femm_agent import diagnostics, experiments, ipc, templates

out = Path(__file__).resolve().parent / "out" / "solenoid"
out.mkdir(parents=True, exist_ok=True)
model = (out / "solenoid.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49770), cwd=str(out))
try:
    meta = templates.build(link, "solenoid", model)        # 2 mm gap, 400 turns, 1 A, 1010 steel, axisymmetric
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model)
    print("health", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    m = meta["motion"]                                     # plunger group, +y closes the gap, 0.2 mm x 9 steps
    r = experiments.force_vs_position(link, m["groups"], dy=m["step"], steps=m["steps"], out_dir=out,
                                      restore_path=model, tolerance=0.05)
    cols = r["columns"]
    for row in r["rows"]:
        gap = meta["gap_mm"] - row[cols.index("position")]
        print(f"  gap {gap:4.1f} mm  F_wst {row[cols.index('F_along_motion_N')]:7.3f} N"
              f"  F_virtual_work {row[cols.index('F_virtual_work_N')]:7.3f} N")
    f0 = r["rows"][0][cols.index("F_along_motion_N")]
    est = meta["estimate"]["force_N"]
    print(f"force at the built gap {f0:.3f} N vs magnetic-circuit estimate {est:.3f} N (ratio {f0 / est:.3f}, "
          f"tolerance {meta['estimate']['tolerance']['force_N']:.0%}); verdict {r['health_summary']['verdict']}")
finally:
    link.close()
