# Axisymmetric coil and iron slug (coilgun)

Template `coilgun` · family Actuators · units: inches · [all templates](README.md)

Axisymmetric coil with a spherical iron slug on the axis, in inches, like FEMM's coilgun.fem but with a circuit (flux linkage available) and an mi_makeABC open boundary. Slug = group 1, moved along z (dy) for force vs position; the defaults give 10 A/mm^2 in the coil.

<img src="../images/gallery/coilgun_geometry.png" width="49%" alt="coilgun: geometry with the main parameters"> <img src="../images/gallery/coilgun_field.png" width="49%" alt="coilgun: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slug_radius` | in | 0.15625 | > 0 | radius of the spherical slug |
| `slug_z` | in | 0 | any | axial position of the slug centre (coil centre at z = 0) |
| `coil_ri` | in | 0.25 | > 0 | coil inner radius |
| `coil_ro` | in | 1.25 | > 0 | coil outer radius |
| `coil_len` | in | 1.5 | > 0 | coil length (axial) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `turns` | 1 | 1000 | >= 1, <= 1000000 | coil turns (circuit 'coil') |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current` | A | 9.677 | any | DC current of circuit 'coil' (current per turn) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slug_material` | - | `linear:2500` | material name | slug material: a FEMM 5 library name or 'linear:<mu_r>' |

**Domain**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `domain_radius` | in | 4 | > 0 | radius of the mi_makeABC open boundary |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: groups {slug 1, coil 3}, circuits ['coil'], J_A_per_mm2, estimate {B_center_no_slug_T}.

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
| thick-solenoid centre field (no slug) | 0.2305 T | closed form 0.2289 T (+0.7 %) | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| WST force vs virtual work along z | 5 % RMS |  | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 9855 |
| \|B\| max in the model | 0.6861 T |
| femm_health_check | PASS: 7 rules pass, 0 fail |
| inductance | 15.82 mH |
| coil current density | 10 A/mm^2 |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("coilgun-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "coilgun.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "coilgun", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.force_vs_position(link, [1], dy=0.1, steps=21, out_dir=out, restore_path=model)
    print(r["summary"], r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="coilgun", params={...})`, then the experiments above. FEMM Studio: pick *Axisymmetric coil and iron slug (coilgun)* in the template list.

Ask an agent:

> *Build the coilgun template, move the slug from z = -1 in to +1 in in 0.1 in steps and plot the axial force.*
