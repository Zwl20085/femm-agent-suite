"""Outer-rotor surface-PM motor from the `spm_outer` template: build, solve, health check, back-EMF and cogging.

    python examples/templates/run_spm_outer.py

Needs FEMM 5 (found automatically, or set FEMM_DIR). Output in examples/templates/out/spm_outer/.
"""
from pathlib import Path

from femm_agent import diagnostics, experiments, ipc, templates

out = Path(__file__).resolve().parent / "out" / "spm_outer"
out.mkdir(parents=True, exist_ok=True)
model = (out / "spm_outer.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49730), cwd=str(out))
try:
    meta = templates.build(link, "spm_outer", model)          # 12 slots / 10 poles, tooth coils, rotor outside
    print("winding factor kw1", round(meta["winding"]["kw1"], 4), "q =", meta["winding"]["q_fraction"])
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model)
    print("health", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    # the rotor is on the OUTER side of the air-gap element: gap_side="outer" (template key air_gap_rotor_side)
    age = {"method": "age", "gap_boundary": meta["air_gap_boundary"], "gap_side": meta["air_gap_rotor_side"]}
    emf = experiments.back_emf(link, meta["rotate_groups"], poles=meta["poles"], rpm=1000, steps=36,
                               psi_estimate=meta["estimate"]["psi_pm_peak_Wb"], out_dir=out, restore_path=model, **age)
    s = emf["summary"]
    print(f"back-EMF at 1000 rpm: {s['emf_fundamental_peak_V']['A']:.3f} V peak (phase A), "
          f"psi_pm {s['psi_fundamental_Wb']['A']:.5f} Wb vs estimate {meta['estimate']['psi_pm_peak_Wb']:.5f} Wb, "
          f"verdict {emf['health_summary']['verdict']}")
    cg = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,
                             out_dir=out, restore_path=model, **age)
    print(f"cogging peak to peak {cg['summary']['peak_to_peak_Nm']:.4f} N m, period {cg['summary']['period_deg']:g} deg,"
          f" verdict {cg['health_summary']['verdict']}")
finally:
    link.close()
