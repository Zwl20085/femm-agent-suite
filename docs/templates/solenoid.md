# Axisymmetric plunger solenoid with steel frame and stop

Template `solenoid` · family Actuators · units: millimeters · [all templates](README.md)

Axisymmetric plunger solenoid: steel frame (shell, bottom plate with a hole, top plate with a stop), coil, and a plunger through the bottom plate whose top is `gap` below the stop. Plunger = group 1, moved along +y to close the gap (femm_experiment_force_vs_position); pull force against the magnetic-circuit estimate.

<img src="../images/gallery/solenoid_geometry.png" width="49%" alt="solenoid: geometry with the main parameters"> <img src="../images/gallery/solenoid_field.png" width="49%" alt="solenoid: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/solenoid_force_stroke.png" width="560" alt="Pull force vs gap: stress tensor and virtual work">

<sub>Pull force vs gap: stress tensor and virtual work.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `gap` | mm | 2 | > 0 | working (stroke) gap between the plunger top and the stop face |
| `plunger_r` | mm | 6 | > 0 | plunger and stop radius |
| `plunger_len` | mm | 40 | > 0 | plunger length |
| `hole_r` | mm | 6.3 | > 0 | radius of the hole in the bottom plate (radial sleeve gap = hole_r - plunger_r) |
| `stop_len` | mm | 8 | > 0 | length of the stop below the top plate |
| `frame_or` | mm | 20 | > 0 | frame outer radius |
| `frame_h` | mm | 40 | > 0 | frame height (bottom of the bottom plate to top of the top plate) |
| `shell_t` | mm | 2.5 | > 0 | thickness of the cylindrical shell |
| `plate_t` | mm | 4 | > 0 | thickness of the top and bottom plates |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `coil_ri` | mm | 7.5 | > 0 | coil inner radius |
| `coil_clearance` | mm | 0.5 | > 0 | clearance between the coil and the shell / plates |
| `turns` | 1 | 400 | >= 1, <= 1000000 | coil turns (circuit 'coil') |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current` | A | 1 | any | DC current of circuit 'coil' |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `steel` | - | `1010 Steel (hot rolled)` | material name | frame, stop and plunger material: a FEMM 5 library name or 'linear:<mu_r>' |

**Domain**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `abc_radius` | mm | null | > 0, or null | radius of the mi_makeABC open boundary; null = 3 x the model size |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_gap` | mm | 0.2 | > 0 | maximum element size in along the plunger, stop and hole faces (segment size) (mm, FEMM block mesh size) |
| `mesh_iron` | mm | 1.5 | > 0 | maximum element size in frame and plunger (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 1.5 | > 0 | maximum element size in the coil (mm, FEMM block mesh size) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: groups {plunger 1, frame 2, coil 3}, circuits ['coil'], motion (groups [1], +y closes the gap), z_mm (plunger, stop), probe_gap_point, J_A_per_mm2, estimate {gap_B_T, flux_Wb, force_N, tolerance, notes}.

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
| WST force at the 2 mm gap / magnetic-circuit estimate | 2.4610 / 2.3079 N = 1.066 | 25 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| WST vs virtual work over 2.0 -> 0.4 mm, 0.2 mm steps | 3.64 % RMS of the peak (28.99 N) | 5 % RMS | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| force along the stroke | 2.46, 2.92, 3.50, 4.34, 5.55, 7.40, 10.48, 16.31, 28.99 N | rising | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-01; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 15792 |
| \|B\| max in the model | 1.249 T |
| femm_health_check | CHECK: 5 rules pass, 0 fail; energy_equals_coenergy informational, energy_vs_flux_linkage not applicable |
| gap | 2, 1.8, 1.6, 1.4, 1.2, 1, 0.8, 0.6, 0.4 mm |
| force, stress tensor | 2.461, 2.915, 3.504, 4.342, 5.552, 7.403, 10.48, 16.31, 28.99 N |
| force, virtual work | 2.491, 2.926, 3.544, 4.435, 5.675, 7.564, 10.89, 17.41, 26.06 N |
| force at the built gap / estimate | 2.461 / 2.308 N = 1.066; verdict PASS |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("solenoid-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "solenoid.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "solenoid", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.force_vs_position(link, meta["motion"]["groups"], dy=0.2, steps=9,
                                     out_dir=out, restore_path=model)
    print("force at start", r["summary"]["force_at_start_N"], "N", r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="solenoid", params={...})`, then the experiments above. FEMM Studio: pick *Axisymmetric plunger solenoid with steel frame and stop* in the template list.

Ask an agent:

> *Build the solenoid template with 600 turns at 0.5 A and a 3 mm stroke, plot the force-stroke curve and tell me where the steel starts to saturate.*
