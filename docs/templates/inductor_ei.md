# Gapped EI-core inductor (planar)

Template `inductor_ei` · family Inductors · units: millimeters · [all templates](README.md)

Planar EI-core inductor: E-core with legs up, I-bar on top, a coil around the centre leg filling both windows, an air gap in the centre leg only or in all three legs, closed by an mi_makeABC open boundary. Inductance from flux linkage against a 2D reluctance estimate with Roters fringing and window leakage; L(I) with a library steel shows saturation.

<img src="../images/gallery/inductor_ei_geometry.png" width="49%" alt="inductor_ei: geometry with the main parameters"> <img src="../images/gallery/inductor_ei_field.png" width="49%" alt="inductor_ei: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/inductor_ei_L_of_I.png" width="560" alt="Secant inductance vs current (M-19 core)">

<sub>Secant inductance vs current (M-19 core).</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `gap` | mm | 1 | > 0 | air gap length (centre leg, or each leg with gap_location='all') |
| `gap_location` | - | `center` | `center` / `all` | 'center' (centre leg shortened, outer legs touch the I-bar) or 'all' (I-bar lifted by gap over all three legs) |
| `center_w` | mm | 20 | > 0 | centre leg width |
| `outer_w` | mm | 10 | > 0 | outer leg width |
| `window_w` | mm | 10 | > 0 | width of each winding window |
| `window_h` | mm | 30 | > 0 | height of the winding windows (E-core leg length above the back) |
| `yoke` | mm | 10 | > 0 | thickness of the E-core back |
| `i_h` | mm | 10 | > 0 | thickness of the I-bar |
| `depth` | mm | 20 | > 0 | stack depth (out of plane) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `coil_clearance` | mm | 1 | > 0 | clearance between the coil and the core on every side |
| `turns` | 1 | 100 | >= 1, <= 1000000 | coil turns (circuit 'coil': +turns in the left window, -turns in the right) |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `current` | A | 1 | any | DC current of circuit 'coil' |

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
| `mesh_gap` | mm | 0.25 | > 0 | maximum element size in along the gap faces (segment size) (mm, FEMM block mesh size) |
| `mesh_core` | mm | 2 | > 0 | maximum element size in the core (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 1.5 | > 0 | maximum element size in the coil (mm, FEMM block mesh size) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

## What the build returns

metadata: groups {i_bar 1, core 2, coil 3}, circuits ['coil'], probe_gap_point, J_A_per_mm2, estimate {inductance_H (gap with fringing + window leakage), inductance_no_fringing_H, flux_linkage_Wb, tolerance, notes}.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_inductance` | `experiments.inductance` | L(I) with `currents=[...]` (secant and incremental), or the matrix at one current |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| W / (1/2 L I^2) - 1 and W' / W - 1, linear:2000 core, 1 A | 5e-14 / 6e-14 and 0 | 0.1 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| L / estimate, gap 'center' / 'all' (linear core) | 5.788 / 5.975 mH = 0.969; 3.361 / 3.351 mH = 1.003 | 15 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| L without fringing / L | 0.815 / 0.724 | fringing matters | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| L secant at 1 / 5 / 10 / 15 / 20 / 30 A, M-19 | 5.955 / 6.035 / 5.595 / 4.254 / 3.404 / 2.463 mH | falls with I | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-01; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 18130 |
| \|B\| max in the model | 1.109 T |
| femm_health_check | CHECK: 5 rules pass, 0 fail; energy_equals_coenergy informational, energy_vs_flux_linkage not applicable |
| currents | 0.675, 3.37, 6.75, 10.1, 13.5, 20.2 A |
| L secant | 5.918, 6.031, 6.011, 5.568, 4.609, 3.378 mH; verdict CHECK |
| reluctance estimate (ideal iron) | 6.397 mH |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("inductor_ei-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "inductor_ei.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "inductor_ei", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    it = meta["inductance_test"]
    r = experiments.inductance(link, it["circuits"], currents=it["currents"], out_dir=out, restore_path=model)
    print(r["summary"]["L_secant_H"], r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="inductor_ei", params={...})`, then the experiments above. FEMM Studio: pick *Gapped EI-core inductor (planar)* in the template list.

Ask an agent:

> *Build a gapped EI inductor with a 0.5 mm gap in all three legs and 60 turns, plot L(I) up to saturation and compare the small-current inductance with the reluctance estimate.*
