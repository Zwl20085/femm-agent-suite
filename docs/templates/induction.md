# Three-phase squirrel-cage induction motor (inner rotor)

Template `induction` · family Induction machines · units: millimeters · [all templates](README.md)

Planar three-phase squirrel-cage induction motor: the PM templates' parallel-slot stator with a star-of-slots winding, a cage rotor of closed or semi-closed bars. Time-harmonic at the slip frequency with the rotor at standstill (rotor frame); each bar is a solid conductor in no circuit, i.e. shorted by ideal end rings (end_ring_factor lumps an end-ring resistance into the bars), skew and end leakage neglected. Current-fed: balanced peak phasors in circuits A, B, C. femm_experiment_torque_vs_slip sweeps the slip.

<img src="../images/gallery/induction_geometry.png" width="49%" alt="induction: geometry with the main parameters"> <img src="../images/gallery/induction_field.png" width="49%" alt="induction: |B| and flux lines">

<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the main parameters. Right: |B| and flux lines of the solved model.</sub>

<img src="../images/gallery/induction_torque_slip.png" width="560" alt="Torque vs slip at constant current">

<sub>Torque vs slip at constant current.</sub>

## Parameters

Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. `templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.

**Stator**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `slots` | 1 | 36 | >= 3, <= 1000 | number of stator slots Q |
| `stator_or` | mm | 75 | > 0 | stator outer radius |
| `slot_open` | mm | 2 | > 0 | slot opening width at the bore |
| `tip_h` | mm | 1 | > 0 | radial height of the tooth tips (slot opening depth) |
| `slot_w` | mm | 4 | > 0 | slot width (parallel-sided slots) |
| `slot_depth` | mm | 14 | > 0 | radial depth of the slot below the tooth tips |

**Rotor**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `poles` | 1 | 4 | >= 2, <= 1000 | number of magnet poles 2p (even); pole_pairs = p is accepted instead |
| `rotor_bars` | 1 | 28 | >= 4, <= 1000 | number of rotor bars (must differ from slots) |
| `bar_type` | - | `semi-closed` | `closed` / `semi-closed` | rotor slots: 'closed' (an iron bridge of thickness `bridge` over each bar) or 'semi-closed' (an air opening of width `bar_open` through it) |
| `rotor_or` | mm | 44.5 | > 0 | rotor outer radius |
| `gap` | mm | 0.5 | > 0 | mechanical air gap |
| `bar_w` | mm | 3.5 | > 0 | rotor bar width (parallel-sided bars) |
| `bar_depth` | mm | 9 | > 0 | radial depth of a rotor bar |
| `bridge` | mm | 0.5 | > 0 | iron bridge (closed) or opening depth (semi-closed) between bar top and rotor surface |
| `bar_open` | mm | 1 | > 0 | width of the bar opening at the rotor surface (semi-closed only) |
| `end_ring_factor` | 1 | 0 | >= 0 | referred end-ring resistance / bar resistance, lumped into the bars as conductivity / (1 + factor); 0 = ideal end rings |

**Winding**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `layers` | 1 | 2 | >= 1, <= 2 | winding layers: 1 (single) or 2 (double, coil sides side by side) |
| `coil_span` | 1 | null | >= 1, <= 1000, or null | coil span in slot pitches (double layer only); null = floor(Q / 2p), at least 1 |
| `turns_per_slot` | 1 | 30 | >= 1, <= 1000000 | turns per slot (all coil sides; a double layer gets half per layer) |

**Geometry**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `depth` | mm | 80 | > 0 | stack length (out of plane) |

**Materials**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `bar_conductivity` | MS/m | 34.45 | > 0 | bar conductivity (34.45 = FEMM's 'Aluminum, 1100'; copper 58) |
| `steel` | - | `M-19 14 mil` | material name | stator and rotor steel: a FEMM 5 library name or 'linear:<mu_r>' |

**Excitation**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `frequency` | Hz | 50 | > 0 | supply frequency |
| `slip` | 1 | 0.05 | >= 0 | slip s; the model is solved at the slip frequency s x frequency (0 builds a magnetostatic problem) |
| `current` | A | 4 | >= 0 | peak phase current (balanced phasors I, I/-120, I/+120 in A, B, C) |

**Mesh**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `mesh_gap` | mm | 0.15 | > 0 | maximum element size in the air gap and the slot openings (mm, FEMM block mesh size) |
| `mesh_bar` | mm | 1 | > 0 | maximum element size in the rotor bars (mm, FEMM block mesh size) |
| `mesh_iron` | mm | 2.5 | > 0 | maximum element size in rotor and stator iron (mm, FEMM block mesh size) |
| `mesh_coil` | mm | 2 | > 0 | maximum element size in the stator coils (mm, FEMM block mesh size) |
| `smartmesh` | - | false | true / false | FEMM smart mesh (finer automatic mesh, about 3x the elements) |

**Solver**

| Parameter | Unit | Default | Range | Description |
|---|---|---|---|---|
| `precision` | 1 | 1e-08 | > 0, <= 0.001 | solver precision (relative residual, mi_probdef) |

Aliases: `pole_pairs` for `poles`.

## What the build returns

metadata: groups {rotor 1, stator 2, coils 3, bars 4}, circuits A/B/C, rotor_groups / torque_groups [1, 4], bar_groups [4], slot_phases, winding (q, kw1), slip, slip_frequency_Hz, phase_currents_A, slip_test (arguments for femm_experiment_torque_vs_slip), bar_pitch_deg, rotor_angles_one_pitch (rotor_angles for position averaging), modelling (what is neglected), estimate {magnetising_inductance_H, psi_phase_peak_Wb_at_s0, gap_B1_peak_T_at_s0, rotor_resistance_referred_ohm, slip_at_max_torque_current_fed, torque_max_current_fed_upper_Nm, tolerance, notes}.

## Experiments that apply

| MCP tool | Python | What you get |
|---|---|---|
| `femm_experiment_torque_vs_slip` | `experiments_induction.torque_vs_slip` | torque, bar loss, flux linkage and power factor per slip; air-gap power balance checked |

Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).

## Validation

Measured on FEMM 5 with the suite; the source of each line is given.

| Quantity | Measured | Reference or criterion | Source |
|---|---|---|---|
| T w_sync s / bar loss - 1, s = 0.005 ... 1 | +3.13 % ... -4.38 % | 5 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| torque from flux linkages / from bar loss - 1 | 0.005 % (s <= 0.1) to 0.05 % (s = 1) | route agreement | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| peak torque, slip at peak; T(s = 0) / peak | 2.4803 N m at s = 0.03; 0.35 % | < 1 %, one maximum | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| bar currents: one bar; sum over 28 bars (s = 0.05) | 124.07 A; 0.010 A | sum ~0 | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| psi_A at s -> 0, FEM / L_m I | 0.971 | 15 % | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |
| phase flux spread at s = 1: one rotor position; 4 positions averaged | 18.5 %; 0.71 % | 3 % (averaged) | docs/femm5-facts.md, "Induction, inductor, transformer and solenoid templates" (tests/live/test_live_templates2.py) |

Gallery run at the defaults (`scripts/make_gallery.py`, suite 0.3.0, FEMM headless engine v5.0 06Oct2026, 2026-12-02; numbers in [`headlines.json`](../images/gallery/headlines.json)):

| Quantity | Value |
|---|---|
| mesh elements | 59799 |
| \|B\| max in the model | 2.366 T |
| femm_health_check | PASS: 6 rules pass, 0 fail |
| peak torque, slip at peak | 2.388 N m at s = 0.03646 |
| slips solved | 0, 0.005, 0.009696, 0.0188, 0.03646, 0.07071, 0.1371, 0.2659, 0.5157, 1; verdict CHECK |

**Limits of this model.** Model assumptions (from the template description): time-harmonic at the slip frequency with the rotor at standstill (rotor frame), current-fed, bars shorted by ideal end rings (`end_ring_factor` lumps an end-ring resistance into the bars), skew and end leakage neglected. Every stator space harmonic sees the fundamental's slip in this frozen-rotor model; the air-gap power balance drifts to -4.4 % at s = 1 (cause not isolated, see the facts file).

## Use it

Python (needs FEMM 5 installed):

```python
from pathlib import Path

from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates

out = Path("induction-run").resolve()
out.mkdir(exist_ok=True)
model = (out / "induction.fem").as_posix()
link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine
try:
    meta = templates.build(link, "induction", model)     # defaults; pass name=value to change any parameter
    link.call("mi_analyze", 1)
    link.call("mi_loadsolution")
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    print("health", hc["summary"]["verdict"])
    r = experiments_induction.torque_vs_slip(link, None, **meta["slip_test"], out_dir=out, restore_path=model)
    print("peak torque", r["summary"]["peak_torque_Nm"], "N m at s =", r["summary"]["slip_at_peak"])
finally:
    link.close()                                       # the engine exits with it
```

MCP: `femm_template_build(name="induction", params={...})`, then the experiments above. FEMM Studio: pick *Three-phase squirrel-cage induction motor (inner rotor)* in the template list.

Ask an agent:

> *Build the induction template with copper bars (58 MS/m), sweep torque vs slip from 0 to 1 at 6 A, average over rotor positions above s = 0.2 and give me the breakdown torque and slip.*
