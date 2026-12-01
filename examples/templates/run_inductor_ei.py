"""Gapped EI-core inductor from the `inductor_ei` template: L against the reluctance estimate, then L(I).

    python examples/templates/run_inductor_ei.py [--gap 0.5]

Needs FEMM 5. Output in examples/templates/out/inductor_ei/.
"""
import argparse
from pathlib import Path

from femm_agent import diagnostics, experiments, ipc, templates
from femm_agent.experiments_core import Ops

ap = argparse.ArgumentParser()
ap.add_argument("--gap", type=float, default=1.0, help="centre-leg gap in mm")
args = ap.parse_args()
out = Path(__file__).resolve().parent / "out" / "inductor_ei"
out.mkdir(parents=True, exist_ok=True)
model = (out / "inductor_ei.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49750), cwd=str(out))
try:
    meta = templates.build(link, "inductor_ei", model, gap=args.gap)     # 100 turns, 1 A, M-19 14 mil
    ops = Ops(link)
    ops.solve()
    c = ops.circuit("coil")
    L = c["flux"].real / c["current"].real
    est = meta["estimate"]["inductance_H"]
    print(f"L at {c['current'].real:g} A: {L * 1e3:.3f} mH, estimate {est * 1e3:.3f} mH "
          f"(ratio {L / est:.3f}, tolerance {meta['estimate']['tolerance']['inductance_H']:.0%})")
    hc = diagnostics.run(link, model)
    print("health", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    it = meta["inductance_test"]                         # currents up to 1.5 x the 2 T centre-leg current
    r = experiments.inductance(link, it["circuits"], currents=it["currents"], out_dir=out, restore_path=model)
    cols = r["columns"]
    for row in r["rows"]:
        print(f"  I = {row[cols.index('current_A')]:<6g} A  L_secant = {row[cols.index('L_secant_H')] * 1e3:.3f} mH")
    print("L(I) verdict", r["health_summary"]["verdict"])
finally:
    link.close()
