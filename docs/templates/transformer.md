# Single-phase two-winding transformer (planar, shell or core type)

Template `transformer` · family Transformers · units: millimeters · [all templates](README.md)

Planar single-phase transformer with concentric primary (inner) and secondary windings: shell type (windings on the centre leg, two windows) or core type (windings on one leg, one side in the window and one outside), closed by an mi_makeABC open boundary. Open-circuit turns ratio, mutual inductances and the leakage inductance against the classical window formula.

<img src="../images/gallery/transformer_geometry.png" width="49%" alt="transformer: geometry with the main parameters"> <img src="../images/gallery/transformer_field.png" width="49%" alt="transformer: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/transformer_field_short_circuit.png" width="420" alt="Short circuit: the leakage field between the windings">

<sub>Short circuit: the leakage field between the windings.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `core_type` | - | `shell` | `shell` / `core` | 'shell' (centre-leg windings, two windows) or 'core' (windings on the left leg, one window) |
| `leg_w` | mm | 20 | > 0 | width of the wound leg (shell: centre leg; core: both legs) |
| `outer_w` | mm | 10 | > 0 | outer leg width (shell type only) |
| `window_w` | mm | 15 | > 0 | window width |
| `window_h` | mm | 40 | > 0 | window height |
| `yoke` | mm | 10 | > 0 | yoke thickness (top and bottom) |
| `depth` | mm | 40 | > 0 | stack depth (out of plane) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `leg_clearance` | mm | 1 | > 0 | clearance between the wound leg and the primary |
| `primary_build` | mm | 4 | > 0 | radial build (width) of the primary winding |
| `duct` | mm | 2 | > 0 | duct between primary and secondary |
| `secondary_build` | mm | 4 | > 0 | radial build (width) of the secondary winding |
| `winding_h` | mm | 36 | > 0 | height of both windings (centred in the window) |
| `turns_primary` | 1 | 100 | >= 1, <= 1000000 | primary turns N1 (circuit 'primary') |
| `turns_secondary` | 1 | 50 | >= 1, <= 1000000 | secondary turns N2 (circuit 'secondary') |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current_primary` | A | 0.2 | any | DC current of circuit 'primary' (0.2 A: about 1 T in the wound leg of the default M-19 core, open circuit) |
| `current_secondary` | A | 0 | any | DC current of circuit 'secondary' (0 = open circuit; -(N1/N2) I1 = ampere-turn balance) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `core` | - | `M-19 14 mil` | material name | core material: a FEMM 5 library name or 'linear:<mu_r>' |

**Domain**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `abc_radius` | mm | null | > 0, or null | radius of the mi_makeABC open boundary; null = 3 x the larger core dimension |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_core` | mm | 2 | > 0 | maximum element size in the core (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 1 | > 0 | maximum element size in the windings (mm, FEMM block mesh size) |
| `mesh_window` | mm | 1 | > 0 | maximum element size in the window air (mm, FEMM block mesh size) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: groups {core 2, primary 3, secondary 4}, circuits ['primary', 'secondary'], short_circuit_secondary_current, estimate {turns_ratio, leakage_inductance_H, rogowski_factor, magnetising_inductance_H (linear core), tolerance, notes}.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_inductance` | `experiments.inductance` | self and mutual inductances (use a linear core for reciprocal mutuals) |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| open circuit psi2 / psi1 / (N2 / N1) - 1, shell / core type | -0.016 % / -0.031 % | 1 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| leakage 2W / I1^2 vs window formula, shell / core type | 0.12021 / 0.11729 mH = 1.025; 0.11605 / 0.11804 mH = 0.983 | 10 % / 15 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| M12 / M21 - 1 and coupling k, linear:2000 core (shell; core) | 7e-14, 0.9996; -3e-13, 0.9994 | 0.5 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-01; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 19226 |
| \|B\| max in the model | 1.612 T |
| femm_health_check | CHECK: 6 rules pass, 0 fail; energy_vs_flux_linkage not applicable |
| open-circuit psi2 / psi1 / (N2 / N1) - 1 | -0.0156 % |
| leakage inductance 2W / I1^2 / window formula | 0.1202 / 0.1173 mH = 1.025 |

**Limits of this model.** With a library steel the secant mutual inductances are not reciprocal at equal test current (M12 / M21 = 0.69 at 0.1 A on the M-19 shell core): one current in either winding is not the same ampere-turns (M12(0.1 A) = M21(0.05 A): reciprocal at equal ampere-turns). The inductance experiment therefore reports `mutual_reciprocity` as informational for a nonlinear core, a hard check only for a linear one. Use `core='linear:2000'` for a reciprocal matrix.

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates
from femm_agent.experiments_core import Ops

out = Path("transformer-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "transformer.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "transformer", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    ops = Ops(link)
    ops.set_current("secondary", meta["short_circuit_secondary_current"])   # ampere-turn balance
    ops.solve()
    w = float(ops.block_integral(2))                                       # magnetic energy (J)
    print("leakage", 2 * w / meta["current_primary"] ** 2, "H vs", meta["estimate"]["leakage_inductance_H"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="transformer", params={...})`, then the experiments above. FEMM Studio: pick *Single-phase two-winding transformer (planar, shell or core type)* in the template list.

Ask an agent:

> *Build a core-type transformer with 200 / 20 turns, check the open-circuit turns ratio, then short the secondary and give me the leakage inductance against the window formula.*
