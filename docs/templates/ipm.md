# Inner-rotor interior-PM machine (flat or V magnets)

Template `ipm` · family PM machines · units: millimeters · [all templates](README.md)

Planar inner-rotor interior-PM machine with one magnet bar per pole (layout 'flat') or two magnets in a V (layout 'v'), air pockets from the magnet ends to bridges under the rotor surface, and the SPM benchmark's parallel-slot stator with a star-of-slots winding. The rotor moves through a periodic air-gap element 'AGE'; full machine only (no sector).

<img src="../images/gallery/ipm_v_geometry.png" width="49%" alt="ipm (layout 'v' (default)): geometry with the main parameters"> <img src="../images/gallery/ipm_v_field.png" width="49%" alt="ipm (layout 'v' (default)): |B| and flux lines">

<img src="../images/gallery/ipm_flat_geometry.png" width="49%" alt="ipm (layout 'flat'): geometry with the main parameters"> <img src="../images/gallery/ipm_flat_field.png" width="49%" alt="ipm (layout 'flat'): |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/ipm_v_rotation.gif" width="420" alt="ipm: rotor turning through one electrical period, |B| and flux lines">

<sub>One electrical period at open circuit: each frame is a separate magnetostatic solve at that rotor angle (not a transient simulation), on a fixed colour scale.</sub>

<img src="../images/gallery/ipm_v_cogging.png" width="560" alt="Cogging torque, V magnets">

<sub>Cogging torque, V magnets.</sub>

<img src="../images/gallery/ipm_v_efficiency_map.png" width="420" alt="Efficiency estimate over speed and torque (copper + iron loss, FEMM 5 example coefficients; magnet eddy, PWM, AC copper, stray and mechanical loss neglected; see the result's doubts) and the MTPA / field-weakening trajectory, V magnets, 12 A peak, 170 V dc">

<sub>Efficiency estimate over speed and torque (copper + iron loss, FEMM 5 example coefficients; magnet eddy, PWM, AC copper, stray and mechanical loss neglected; see the result's doubts) and the MTPA / field-weakening trajectory, V magnets, 12 A peak, 170 V dc.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Stator**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slots` | 1 | 24 | >= 3, <= 1000 | number of stator slots Q |
| `stator_or` | mm | 65 | > 0 | stator outer radius |
| `slot_open` | mm | 2 | > 0 | slot opening width at the bore |
| `tip_h` | mm | 1 | > 0 | radial height of the tooth tips (slot opening depth) |
| `slot_w` | mm | 4.5 | > 0 | slot width (parallel-sided slots) |
| `slot_depth` | mm | 14 | > 0 | radial depth of the slot below the tooth tips |

**Rotor**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `poles` | 1 | 4 | >= 2, <= 1000 | number of magnet poles 2p (even); pole_pairs = p is accepted instead |
| `rotor_or` | mm | 35 | > 0 | rotor outer radius |
| `gap` | mm | 1 | > 0 | mechanical air gap |
| `rib` | mm | 1.5 | > 0 | width of the centre rib between the two magnets of a V pole (layout 'v' only) |
| `bridge` | mm | 1 | > 0 | bridge thickness between the air pockets and the rotor surface |
| `pocket_len` | mm | 2 | > 0 | length of the air pocket beyond the pole-side corner of each magnet end, along the magnet up to the bridge |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `layers` | 1 | 1 | >= 1, <= 2 | winding layers: 1 (single) or 2 (double, coil sides side by side) |
| `coil_span` | 1 | null | >= 1, <= 1000, or null | coil span in slot pitches (double layer only); null = floor(Q / 2p), at least 1 |
| `turns_per_slot` | 1 | 20 | >= 1, <= 1000000 | turns per slot (all coil sides; a double layer gets half per layer) |

**Magnets**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `layout` | - | `v` | `flat` / `v` | magnet arrangement per pole: 'flat' (one bar) or 'v' (two magnets) |
| `magnet_w` | mm | 18 | > 0 | magnet width (flat: the bar; v: each of the two magnets) |
| `magnet_t` | mm | 3.5 | > 0 | magnet thickness (along the magnetisation) |
| `v_angle` | deg | 120 | >= 40, <= 170 | included angle between the two magnets of a V pole, opening towards the air gap (layout 'v' only) |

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
| `mesh_gap` | mm | 0.35 | > 0 | maximum element size in the air-gap layers (mm, FEMM block mesh size) |
| `mesh_magnet` | mm | 1 | > 0 | maximum element size in magnets and air pockets (mm, FEMM block mesh size) |
| `mesh_iron` | mm | 2.5 | > 0 | maximum element size in rotor and stator iron (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 2 | > 0 | maximum element size in the coils (mm, FEMM block mesh size) |
| `smartmesh` | - | false | true / false | FEMM smart mesh (finer automatic mesh, about 3x the elements) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

Aliases: `pole_pairs` for `poles`.

## What the build returns

metadata: groups (rotor 1, stator iron 2, coils 3), circuits A/B/C, rotate_groups, torque_groups, air_gap_boundary, air_gap_rotor_side (the experiments' gap_side), rotor_method, slot_phases (per slot, per layer [phase, sign]), winding (q, t, kw1, kw), radii_mm, d_axis_angle_deg and theta0_deg (0: d-axis on phase A at rotor angle 0), drive (template for experiments' drive/dq dicts), estimate {gap_B_T, gap_B1_peak_T, psi_pm_peak_Wb, cogging_period_deg, tolerance, notes}; layout, pole_geometry.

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
| mean torque, i_d 0 / i_q 10 A: FEM vs dq formula (V) | 3.53545 / 3.53508 N m | +0.011 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| mean torque, i_d 0 / i_q 10 A: FEM vs dq formula (flat) | 2.20646 / 2.20639 N m | +0.003 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| mean torque, i_d -10 / i_q 10 A (V; flat) | 4.44736 / 4.44734 N m; 2.97903 / 2.97924 N m | +0.0004 %; -0.007 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| open-circuit psi fundamental, phase A (V; flat) | 0.117369 Wb; 0.0704972 Wb | phase balance 0.02 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| Ld / Lq at i_d = +5, i_q = 5 A (V; flat) | 2.131 / 5.352 mH; 2.654 / 5.392 mH | saliency Lq/Ld 2.51; 2.03 | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| cogging period, peak to peak (V; flat) | 15 deg, 0.695 N m; 15 deg, 0.266 N m |  | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| psi_pm FEM / estimate (V; flat) | 0.951; 0.979 | tolerance 25 % | docs/femm5-facts.md, "Machine templates" (tests/live/test_live_templates.py) |
| dq map (V, 7 x 7): dq vs FEM torque; symmetry; integrability | 0.081 %; 0.19 %; 0.0074 % | 2 %; 2 %; 5 % of L | docs/femm5-facts.md, "dq maps, torque-speed envelope and efficiency estimate" (tests/live/test_live_efficiency_map.py) |
| efficiency map (V, 12 A, 170 V dc): base / max speed, peak torque, peak efficiency (ESTIMATE: copper + iron; magnet eddy, PWM, AC copper, stray and mechanical loss neglected) | 3566 / 5152 rpm, 4.434 N m, 96.3 % (estimate) | iron-loss estimate 1.26 x a tooth-and-yoke hand estimate (factor 2) | docs/femm5-facts.md, "dq maps, torque-speed envelope and efficiency estimate" (tests/live/test_live_efficiency_map.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

*layout 'v' (default)*

| Quantity | Value |
|---|---|
| mesh elements | 22418 |
| \|B\| max in the model | 2.549 T |
| femm_health_check | CHECK: 13 rules pass, 0 fail; energy_equals_coenergy not applicable, energy_vs_flux_linkage not applicable |
| cogging peak to peak (31 steps, air-gap element) | 0.7029 N m, period 15 deg, verdict PASS |
| rotation animation | 24 static solves over 180 deg (one electrical period), open circuit, air-gap element |

*layout 'flat'*

| Quantity | Value |
|---|---|
| mesh elements | 21616 |
| \|B\| max in the model | 2.228 T |
| femm_health_check | CHECK: 9 rules pass, 0 fail; energy_equals_coenergy not applicable, energy_vs_flux_linkage not applicable |
| cogging peak to peak (31 steps, air-gap element) | 0.2653 N m, period 15 deg, verdict PASS |
| rotation animation | 24 static solves over 180 deg (one electrical period), open circuit, air-gap element |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("ipm-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "ipm.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "ipm", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.torque_vs_angle(link, meta["rotate_groups"], start=0, stop=30, steps=13,
                                   drive={**meta["drive"], "id": 0.0, "iq": 10.0}, method="age",
                                   gap_boundary=meta["air_gap_boundary"], out_dir=out, restore_path=model)
    c = next(c for c in r["health"] if c["name"] == "mean_torque_vs_dq")   # one period vs the dq formula
    print(c["message"], r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="ipm", params={...})`, then the experiments above. FEMM Studio: pick *Inner-rotor interior-PM machine (flat or V magnets)* in the template list.

Ask an agent:

> *Build an interior-PM motor with V magnets (ipm template, v_angle 110 deg), compute Ld and Lq at id = -5 A, iq = 5 A and the torque-angle curve at 10 A, and check the torque against the dq formula.*
