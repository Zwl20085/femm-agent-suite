# Round copper wire in an A = 0 circle

Template `round_wire` · family Conductors · units: millimeters · [all templates](README.md)

Planar round copper wire inside an A = 0 circle (the return path), 1 m deep by default. Validation model for DC and AC resistance and inductance against the exact Bessel internal impedance (estimate.round_wire_internal_impedance).

<img src="../images/gallery/round_wire_geometry.png" width="49%" alt="round_wire: geometry with the main parameters"> <img src="../images/gallery/round_wire_field.png" width="49%" alt="round_wire: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `radius` | mm | 5 | > 0 | wire radius |
| `depth` | mm | 1000 | > 0 | wire length (out of plane) |

**Domain**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `boundary_radius` | mm | 50 | > 0 | radius of the A = 0 circle (return path) |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current` | A | 1 | any | current of circuit 'wire'; with frequency > 0 the peak amplitude of the phasor |
| `frequency` | Hz | 50 | >= 0 | frequency of the time-harmonic solve (0 = magnetostatic) |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_wire` | mm | 0.25 | > 0 | maximum element size in the wire (resolve the skin depth at the highest frequency) (mm, FEMM block mesh size) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: circuits ['wire'], sigma_S_per_m, estimate {R_dc_ohm, L_dc_H, L_external_H}.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_ac_sweep` | `experiments_sweeps.ac_sweep` | R(f) and L(f) against the exact Bessel internal impedance; power balance |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| R(f) vs exact Bessel internal impedance | 0.0 % at 1-100 Hz, 0.1 % at 1 kHz, 0.4 % at 3 kHz, 1.3 % at 10 kHz | 0.25 mm mesh, skin depth 0.66 mm at 10 kHz | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| L_dc | 0.509 uH | 0.5105 uH | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| 1/2 Re(V conj I) vs block-integral total losses | 0.00 % | identity | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-01; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 10750 |
| \|B\| max in the model | 3.97e-05 T |
| femm_health_check | CHECK: 4 rules pass, 0 fail; outer_boundary_far_enough not applicable |
| AC resistance at 50 Hz / Bessel | 0.0002199 / 0.0002199 ohm (+0.02 %) |

**Limits of this model.** The A = 0 circle at 10 x the wire radius is the return conductor by design, not a truncated open boundary, so `outer_boundary_far_enough` does not describe this model. The template says so in its metadata (`health_not_applicable`); the health check, the Studio and the gallery pass it on, and the rule is listed as not applicable with that reason (10.4 % of max B at the boundary, a FAIL without it).

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("round_wire-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "round_wire.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "round_wire", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    from femm_agent.experiments_core import Ops
    c = Ops(link).circuit("wire")
    print("R at 50 Hz", (c["voltage"] / c["current"]).real, "ohm")
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="round_wire", params={...})`, then the experiments above. FEMM Studio: pick *Round copper wire in an A = 0 circle* in the template list.

Ask an agent:

> *Sweep the round_wire template from 1 Hz to 10 kHz and compare R(f) with the Bessel solution; does the input power match the losses?*
