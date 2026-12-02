# Outer-rotor surface-PM machine

Template `spm_outer` · family PM machines · units: millimeters · [all templates](README.md)

Planar outer-rotor surface-PM machine: slotted stator inside with a star-of-slots winding (default 12 slots / 10 poles, double-layer tooth coils), magnets on the inner surface of the rotor back-iron outside. The rotor moves through a periodic air-gap element 'AGE' whose OUTER side is the rotor (experiments: gap_side='outer'), or by rotate-and-remesh (groups 1 and 10) with rotor_method='rotate'; full machine only (no sector).

<img src="../images/gallery/spm_outer_geometry.png" width="49%" alt="spm_outer: geometry with the main parameters"> <img src="../images/gallery/spm_outer_field.png" width="49%" alt="spm_outer: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/spm_outer_rotation.gif" width="420" alt="spm_outer: rotor turning through one electrical period, |B| and flux lines">

<sub>One electrical period at open circuit: each frame is a separate magnetostatic solve at that rotor angle (not a transient simulation), on a fixed colour scale.</sub>

<img src="../images/gallery/spm_outer_cogging.png" width="560" alt="Cogging torque over one period">

<sub>Cogging torque over one period.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Stator**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slots` | 1 | 12 | >= 3, <= 1000 | number of stator slots Q |
| `stator_ir` | mm | 15 | >= 0 | stator yoke inner radius (air hub inside; 0 = solid) |
| `stator_or` | mm | 40 | > 0 | stator outer radius (the bore, at the air gap) |
| `slot_open` | mm | 2 | > 0 | slot opening width at the bore |
| `tip_h` | mm | 1.5 | > 0 | radial height of the tooth tips (slot opening depth) |
| `slot_w` | mm | 4.5 | > 0 | slot width (parallel-sided slots) |
| `slot_depth` | mm | 7 | > 0 | radial depth of the slot below the tooth tips |

**Rotor**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `poles` | 1 | 10 | >= 2, <= 1000 | number of magnet poles 2p (even); pole_pairs = p is accepted instead |
| `gap` | mm | 1 | > 0 | mechanical air gap (stator to magnet surface) |
| `rotor_or` | mm | 52 | > 0 | rotor outer radius (A = 0 on this surface) |
| `rotor_method` | - | `age` | `age` / `rotate` | rotor motion: 'age' (periodic air-gap element 'AGE', rotor on its outer side, mesh unchanged between steps) or 'rotate' (rotate groups [1, 10] and re-mesh) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `layers` | 1 | 2 | >= 1, <= 2 | winding layers: 1 (single) or 2 (double, coil sides side by side) |
| `coil_span` | 1 | null | >= 1, <= 1000, or null | coil span in slot pitches (double layer only); null = floor(Q / 2p), at least 1 |
| `turns_per_slot` | 1 | 40 | >= 1, <= 1000000 | turns per slot (all coil sides; a double layer gets half per layer) |

**Magnets**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `magnet_t` | mm | 3 | > 0 | radial magnet thickness |
| `magnet_arc` | 1 | 0.9 | > 0, <= 1 | magnet arc as a fraction of the pole pitch (1 = magnets touch) |

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `depth` | mm | 50 | > 0 | stack length (out of plane) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `steel` | - | `M-19 14 mil` | material name | FEMM 5 library name of the lamination steel |
| `magnet` | - | `N42` | material name | FEMM 5 library name of the magnet grade |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_gap` | mm | 0.35 | > 0 | maximum element size in the air gap (mm, FEMM block mesh size) |
| `mesh_magnet` | mm | 1 | > 0 | maximum element size in the magnets (mm, FEMM block mesh size) |
| `mesh_iron` | mm | 2.5 | > 0 | maximum element size in rotor and stator iron (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 2 | > 0 | maximum element size in the coils (mm, FEMM block mesh size) |
| `smartmesh` | - | false | true / false | FEMM smart mesh (finer automatic mesh, about 3x the elements) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

Aliases: `pole_pairs` for `poles`.

## What the build returns

metadata: groups (rotor 1, stator iron 2, coils 3), circuits A/B/C, rotate_groups, torque_groups, air_gap_boundary, air_gap_rotor_side (the experiments' gap_side), rotor_method, slot_phases (per slot, per layer [phase, sign]), winding (q, t, kw1, kw), radii_mm, d_axis_angle_deg and theta0_deg (0: d-axis on phase A at rotor angle 0), drive (template for experiments' drive/dq dicts), estimate {gap_B_T, gap_B1_peak_T, psi_pm_peak_Wb, cogging_period_deg, tolerance, notes}; magnet_arc.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_cogging` | `experiments.cogging` | zero-current torque over one cogging period, harmonics |
| `femm_experiment_back_emf` | `experiments.back_emf` | open-circuit flux linkage, EMF and THD per phase |
| `femm_experiment_torque_vs_angle` | `experiments.torque_vs_angle` | torque under a dq drive, checked against 3/2 p (psi_d i_q - psi_q i_d) |
| `femm_experiment_inductance` | `experiments.inductance` | psi_pm, Ld, Lq from d- and q-axis currents |
| `femm_experiment_dq_map` | `experiments_dqmap.dq_map` | psi_d, psi_q and torque over an id-iq grid, position-averaged, with integrability and symmetry checks |
| `femm_experiment_efficiency_map` | `experiments_dqmap.efficiency_map` | torque-speed envelope (MTPA, field weakening, MTPV) and an efficiency estimate with its doubts |
| `femm_animate_rotation` | `animation.animate_rotation` | |B| and flux lines over a rotor sweep as a GIF |
| `femm_experiment_bh_check` | `experiments.bh_check` | magnet operating points (demagnetisation margin) |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| mean torque at i_d 0 / i_q 10 A, air-gap element vs dq formula | 5.32365 vs 5.32360 N m | +0.001 % | docs/femm5-facts.md, "Air-gap element with the rotor outside" (tests/live/test_live_spm_outer_age.py) |
| cogging peak to peak, air-gap element, gap mesh 0.35 / 0.2 / 0.1 mm | 0.5543 / 0.5376 / 0.5234 N m | converges from above; torque vs virtual work 4.0-4.3 % RMS | docs/femm5-facts.md, "Air-gap element with the rotor outside" (tests/live/test_live_spm_outer_age.py) |
| open-circuit psi fundamental, phase A | 0.0710927 Wb | phase balance 0.01 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| psi_pm FEM / estimate; gap B1 FEM / estimate | 0.969; 0.978 | tolerance 20 %; 15 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| dq map (7 x 7, gap_side outer): dq vs FEM torque; symmetry; integrability | 0.24 %; 0.34 %; 0.0084 % | 2 %; 2 %; 5 % of L | docs/femm5-facts.md, "dq maps, torque-speed envelope and efficiency estimate" (tests/live/test_live_efficiency_map.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 23740 |
| \|B\| max in the model | 1.946 T |
| femm_health_check | CHECK: 15 rules pass, 0 fail; energy_equals_coenergy not applicable, energy_vs_flux_linkage not applicable |
| cogging peak to peak (31 steps, air-gap element) | 0.5543 N m, period 6 deg, verdict PASS |
| rotation animation | 24 static solves over 72 deg (one electrical period), open circuit, air-gap element |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("spm_outer-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "spm_outer.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "spm_outer", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,
                           method="age", gap_boundary=meta["air_gap_boundary"], gap_side="outer",
                           out_dir=out, restore_path=model)
    print("cogging p-p", r["summary"]["peak_to_peak_Nm"], "N m", r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="spm_outer", params={...})`, then the experiments above. FEMM Studio: pick *Outer-rotor surface-PM machine* in the template list.

Ask an agent:

> *Build the outer-rotor spm_outer template with 18 slots and 16 poles, run back-EMF at 500 rpm and cogging, and report the winding factor and the health verdict.*
