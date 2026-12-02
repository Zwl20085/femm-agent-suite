# C-core actuator (U-core + armature)

Template `ccore` · family Actuators · units: millimeters · [all templates](README.md)

Planar U-core with legs up, an I-armature above it across two equal air gaps and a coil around the base, closed by an mi_makeABC open boundary. Validation model for gap flux density, inductance and force against the magnetic-circuit formulas (the formulas ignore fringing).

<img src="../images/gallery/ccore_geometry.png" width="49%" alt="ccore: geometry with the main parameters"> <img src="../images/gallery/ccore_field.png" width="49%" alt="ccore: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `gap` | mm | 1 | > 0 | air gap between each leg and the armature (each of the two gaps) |
| `core_width` | mm | 10 | > 0 | width of the legs and of the base |
| `outer_w` | mm | 60 | > 0 | outer width of the U-core |
| `outer_h` | mm | 40 | > 0 | outer height of the U-core (bottom of the base to the pole faces) |
| `armature_h` | mm | 10 | > 0 | thickness of the armature bar |
| `depth` | mm | 20 | > 0 | stack depth (out of plane) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `turns` | 1 | 200 | >= 1, <= 1000000 | turns of each coil side (circuit 'coil', +turns above and -turns below the base, in series) |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current` | A | 2 | any | DC current of circuit 'coil' (current per turn) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `iron` | - | `linear:2000` | material name | core and armature material: a FEMM 5 library name or 'linear:<mu_r>' |

**Domain**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `abc_radius` | mm | null | > 0, or null | radius of the mi_makeABC open boundary; null = 3 x the larger model dimension |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: groups {armature 1, core 2, coil 3}, circuits ['coil'], probe_gap_point, estimate {gap_B_T, inductance_H, force_N, notes}.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_force_vs_position` | `experiments.force_vs_position` | force on the moving part per step, checked against virtual work dW'/dx |
| `femm_experiment_inductance` | `experiments.inductance` | self inductance from flux linkage |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| gap flux density | 0.238 T | mu0 N I / (2g + l_fe/mu_r) = 0.2405 T (fringing) | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| energy = coenergy = 1/2 L I^2 (linear) | 0.0149452 J | identity, 0.00 % | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| force at 1 mm; WST vs virtual work over 1-3 mm | -9.74 N; 1.6 % RMS | 2 B^2 A / 2 mu0 = -9.21 N | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| inductance | 7.47 mH | 4.81 mH without fringing and leakage (a reference, not a target) | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 15074 |
| \|B\| max in the model | 1.483 T |
| femm_health_check | PASS: 7 rules pass, 0 fail |
| gap \|B\| at the probe / estimate | 0.238 / 0.2405 T |
| inductance / no-fringing formula | 7.473 / 4.81 mH |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("ccore-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "ccore.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "ccore", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.force_vs_position(link, [1], dy=0.25, steps=9, out_dir=out, restore_path=model)
    print(r["summary"], r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="ccore", params={...})`, then the experiments above. FEMM Studio: pick *C-core actuator (U-core + armature)* in the template list.

Ask an agent:

> *Build a C-core actuator with a 1.5 mm gap and 300 turns at 1 A, sweep the force from 1.5 to 3.5 mm and compare it with the magnetic-circuit formula.*
