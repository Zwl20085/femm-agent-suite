"""Single-phase transformer from the `transformer` template: open-circuit turns ratio and leakage inductance.

    python examples/templates/run_transformer.py [--core-type core]

Needs FEMM 5. Output in examples/templates/out/transformer/.
"""
import argparse
from pathlib import Path

from femm_agent import diagnostics, ipc, templates
from femm_agent.experiments_core import Ops, as_float

ap = argparse.ArgumentParser()
ap.add_argument("--core-type", choices=["shell", "core"], default="shell")
args = ap.parse_args()
out = Path(__file__).resolve().parent / "out" / "transformer"
out.mkdir(parents=True, exist_ok=True)
model = (out / f"transformer_{args.core_type}.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port(49760), cwd=str(out))
try:
    meta = templates.build(link, "transformer", model, core_type=args.core_type)   # 100 / 50 turns, 0.2 A, M-19
    n1, n2, i1 = meta["turns_primary"], meta["turns_secondary"], meta["current_primary"]
    est = meta["estimate"]
    ops = Ops(link)
    ops.solve()                                            # open circuit: secondary at 0 A
    p1, p2 = ops.circuit("primary")["flux"].real, ops.circuit("secondary")["flux"].real
    print(f"open circuit: psi2/psi1 = {p2 / p1:.5f}, N2/N1 = {n2 / n1:g} (error {((p2 / p1) / (n2 / n1) - 1):+.3%})")
    hc = diagnostics.run(link, model)
    print("health (open circuit)", hc["summary"]["verdict"], "elements", hc["facts"]["elements"])
    ops.close_post()
    ops.set_current("secondary", meta["short_circuit_secondary_current"])        # ampere-turn balance
    ops.solve()
    w = as_float(ops.block_integral(2))
    ls = 2 * w / i1 ** 2
    print(f"short circuit: leakage inductance 2W/I1^2 = {ls * 1e3:.5f} mH, window formula "
          f"{est['leakage_inductance_H'] * 1e3:.5f} mH (ratio {ls / est['leakage_inductance_H']:.3f}, "
          f"tolerance {est['tolerance']['leakage_inductance_H']:.0%})")
    ops.close_post()
    ops.set_current("secondary", 0.0)
    link.call("mi_saveas", model)
finally:
    link.close()
