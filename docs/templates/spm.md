# Inner-rotor surface-PM machine (validated benchmark)

Template `spm` · family PM machines · units: millimeters · [all templates](README.md)

Planar inner-rotor surface-PM machine with a single-layer distributed winding, the validated SPM benchmark (default 12 slots / 4 poles, N42, M-19 14 mil, about 10k elements). Rotor by rotate-and-remesh or a periodic air-gap element; sector=N draws 1/N of it.

<img src="../images/gallery/spm_geometry.png" width="49%" alt="spm: geometry with the main parameters"> <img src="../images/gallery/spm_field.png" width="49%" alt="spm: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/spm_rotation.gif" width="420" alt="spm: rotor turning through one electrical period, |B| and flux lines">

<sub>One electrical period at open circuit: each frame is a separate magnetostatic solve at that rotor angle (not a transient simulation), on a fixed colour scale.</sub>

<img src="../images/gallery/spm_cogging.png" width="560" alt="Cogging torque over one period (31 steps)">

<sub>Cogging torque over one period (31 steps).</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Stator**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slots` | 1 | 12 | >= 3, <= 1000 | number of stator slots Q |
| `stator_or` | mm | 50 | > 0 | stator outer radius |
| `slot_open` | mm | 2 | > 0 | slot opening width at the bore |
| `tip_h` | mm | 1 | > 0 | radial height of the tooth tips (slot opening depth) |
| `slot_w` | mm | 5 | > 0 | slot width (parallel-sided slots) |
| `slot_depth` | mm | 12 | > 0 | radial depth of the slot below the tooth tips |

**Rotor**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `poles` | 1 | 4 | >= 2, <= 1000 | number of magnet poles 2p (even); pole_pairs = p is accepted instead |
| `rotor_r` | mm | 20 | > 0 | rotor iron radius (under the magnets) |
| `gap` | mm | 1.5 | > 0 | mechanical air gap (magnet surface to bore) |
| `rotor_method` | - | null | `rotate` / `age`, or null | rotor motion: 'rotate' (rotate groups [1, 10] and re-mesh) or 'age' (periodic air-gap element 'AGE'); null = 'rotate' for the full machine, 'age' for a sector |

**Magnets**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `magnet_t` | mm | 3 | > 0 | radial magnet thickness |

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `depth` | mm | 50 | > 0 | stack length (out of plane) |
| `sector` | 1 | null | >= 1, <= 1000, or null | draw 1/N of the machine with (anti)periodic cut lines (null or 1 = full machine; N must divide slots, poles and the winding) |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `turns_per_slot` | 1 | 20 | >= 1, <= 1000000 | turns of the coil side in each slot (series circuits A, B, C) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `steel` | - | `M-19 14 mil` | material name | FEMM 5 library name of the lamination steel |
| `magnet` | - | `N42` | material name | FEMM 5 library name of the magnet grade |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_gap` | mm | 0.5 | > 0 | maximum element size in the air gap (mm, FEMM block mesh size) |
| `mesh_magnet` | mm | 1.5 | > 0 | maximum element size in the magnets (mm, FEMM block mesh size) |
| `mesh_iron` | mm | 2.5 | > 0 | maximum element size in rotor and stator iron (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 2.5 | > 0 | maximum element size in the coils (mm, FEMM block mesh size) |
| `smartmesh` | - | false | true / false | FEMM smart mesh (finer automatic mesh, about 3x the elements) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

Aliases: `pole_pairs` for `poles`.

## What the build returns

metadata: groups (rotor 1, rotor-side air 10 with rotate, stator 2, coils 3), circuits A/B/C, rotate_groups, torque_groups, air_gap_boundary, slot_phases, radii_mm, estimate {gap_B_T, psi_pm_peak_Wb, cogging_period_deg, emf_peak_V_at_1000rpm}; sector keys with sector=N.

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
| cogging peak to peak, rotate-and-remesh vs air-gap element | 0.3824 vs 0.3835 N m | two routes agree, 0.3 % | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| mean torque at i_q = 10 A, 0-30 deg | 1.425 N m | 3/2 p psi_d i_q from the FEM flux linkages = 1.428 N m (0.2 %) | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| back-EMF fundamental at 1000 rpm, rotate vs air-gap element | 9.973 vs 9.977 V | 0.04 % | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| PM flux linkage fundamental | 47.6 mWb | flat-gap estimate 51.0 mWb | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| Ld / Lq | 0.427 / 0.421 mH | SPM: Ld close to Lq; mutuals reciprocal to 0.4 % | docs/femm5-facts.md, "Verified by the engineering build", accuracy against analytic references |
| 1/2 and 1/4 sectors vs full machine (flux linkage, EMF, torque) | within 0.05 % (inductance 0.12 %) | scale rule x N / x 1 | docs/femm5-facts.md, "Sector models" |
| dq map (rotor_method age, 7 x 7): dq vs FEM torque; symmetry; integrability | 0.43 %; 0.051 %; 0.015 % | 2 %; 2 %; 5 % of L | docs/femm5-facts.md, "dq maps, torque-speed envelope and efficiency estimate" (tests/live/test_live_efficiency_map.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 9676 |
| \|B\| max in the model | 1.866 T |
| femm_health_check | CHECK: 9 rules pass, 0 fail; energy_equals_coenergy not applicable, energy_vs_flux_linkage not applicable |
| cogging peak to peak (31 steps, rotate and re-mesh) | 0.3824 N m, period 30 deg, verdict PASS |
| rotation animation | 24 static solves over 180 deg (one electrical period), open circuit, rotate and re-mesh |

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("spm-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "spm.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "spm", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,
                           torque_groups=meta["torque_groups"], out_dir=out, restore_path=model)
    print("cogging p-p", r["summary"]["peak_to_peak_Nm"], "N m", r["health_summary"]["verdict"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="spm", params={...})`, then the experiments above. FEMM Studio: pick *Inner-rotor surface-PM machine (validated benchmark)* in the template list.

Ask an agent:

> *Build the spm template with 36 slots and 6 poles, run cogging with the air-gap element and back-EMF at 3000 rpm, and tell me whether the numbers pass the health checks.*
