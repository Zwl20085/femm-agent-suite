<!-- mcp-name: io.github.Zwl20085/femm-agent-suite -->
<div align="center">

<img src="docs/images/hero.svg" width="100%" alt="FEMM Agent Suite: parametric FEMM 5 models, physics checks and an MCP server for finite element magnetics">

# FEMM Agent Suite

**Parametric FEMM 5 models of motors, inductors, transformers and actuators that you build in one
call, from Python, from a local web page or by asking an AI agent, with a physics check next to
every number.**

[![tests](https://github.com/Zwl20085/femm-agent-suite/actions/workflows/tests.yml/badge.svg)](https://github.com/Zwl20085/femm-agent-suite/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/femm-studio?label=PyPI%20femm-studio)](https://pypi.org/project/femm-studio/)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![FEMM](https://img.shields.io/badge/FEMM-5.0-0b6e99)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-555)
![Tools](https://img.shields.io/badge/MCP%20tools-98-6f42c1)
![Skills](https://img.shields.io/badge/Claude%20skills-11-ff7b00)
![License](https://img.shields.io/badge/license-MIT-green)

</div>

---

**Contents:** [Quick start](#quick-start) · [Three ways to use it](#three-ways-to-use-it) · [Gallery](#gallery-what-it-can-model) ·
[How it talks to FEMM](#how-it-talks-to-femm) · [Can I trust the numbers?](#can-i-trust-the-numbers) ·
[Limits](#limits) · [Install](#install) · [Tool groups](#tool-groups) · [Skills](#skills) ·
[Video tour](#video-tour) · [FEMM 5 facts](#femm-5-facts-you-will-hit) · [Development](#development) ·
[Licence](#licence) · [Acknowledgement](#acknowledgement)

[FEMM 5](https://www.femm.info) (femm-qt, by David Meeker) is the free 2D finite element program for
magnetics, electrostatics, heat flow and current flow. This suite drives it for you: ten parametric
templates (surface-PM, interior-PM and outer-rotor PM motors, a cage induction motor, an EI
inductor, a transformer, a solenoid, a C-core, a coilgun and a round conductor), standard
experiments (cogging, back-EMF, torque vs angle, Ld/Lq, torque vs slip, L(I), force vs stroke, AC
sweeps), and health rules plus 26 closed-form estimates that say whether a result is physically
sane. Everything you build is an ordinary `.fem` file you can open in FEMM.

## Quick start

With [FEMM 5.0](https://www.femm.info/doku/doku.php?id=download5) installed and Python 3.10 or newer:

```bash
pip install femm-studio
python -m femm_agent --doctor    # finds FEMM 5 and says what is missing
femm-studio                      # local web page: pick a template, then Run (or python -m femm_agent --studio)
```

The page opens at http://127.0.0.1:8765 (the printed address carries a per-launch token). For an agent,
register the MCP server with `claude mcp add femm -- femm-mcp`, restart Claude Code and ask *run the FEMM
self-test*. To look at the page without FEMM: `femm-studio --backend mock` (synthetic numbers).
Virtual environments, `uvx`, Claude Desktop and other clients: [Install](#install).

## Three ways to use it

**1. FEMM Studio, a local web GUI.** A workflow ribbon takes a model from setup to results:
Geometry, Materials, Winding, Operation and Calculation tabs to pick a template, edit its parameters
(checked as you type, the cross-section redrawn) and choose the experiments; a status dock with live
progress, ETA and a message log while the job runs; an interactive Field tab (WebGL field on the solved
mesh, hover probe, line and arc probes, flux lines, region statistics); an Output Data sheet with a
unit, a source and a PASS / CHECK / FAIL check on every number, full tables and CSV export; a chart
workspace (curves, spectra, dq and efficiency maps); and a Report with the parameters used, health
rules, doubts and a Python snippet (`reproduce.py`) that reruns the job with the package API. Compare
any two runs side by side; light or dark theme. Nothing leaves your machine: the server listens on
127.0.0.1 with a per-launch token. `femm-studio --backend mock` runs it without FEMM on a synthetic
model. Details: [`docs/studio.md`](docs/studio.md).

<div align="center">
<img src="docs/images/studio_field.png" width="800" alt="FEMM Studio on the Field tab: the solved |B| of the interior-PM template with flux lines, a pinned probe, the model check with health rules and analytic estimates, and the status dock of the finished job">
<br><sub>FEMM Studio after a FEMM 5 job on the IPM template (cogging + back-EMF, 67 solves, 70 s), headless Edge
1440 x 900, light theme: the Field tab with a pinned probe, the inspector's model check and the dock.</sub>
</div>

**2. Python.** The same templates and experiments as a library.

```python
from femm_agent import experiments, ipc, templates
link = ipc.launch(port=ipc.pick_free_port())                  # headless FEMM 5 engine
meta = templates.build(link, "solenoid", "solenoid.fem", gap=2.0, turns=400)
r = experiments.force_vs_position(link, [1], dy=0.2, steps=9, restore_path="solenoid.fem")
print(r["summary"], r["health_summary"]["verdict"]); link.close()
```

Full scripts: [`examples/`](examples/README.md) (one per template family) and a page per template in
[`docs/templates/`](docs/templates/README.md) with a runnable snippet.

**3. Ask an agent.** An [MCP](https://modelcontextprotocol.io) server (98 tools) and eleven Claude
skills let Claude Code, or any MCP client, build, solve, sweep and verify models.

```powershell
pip install femm-studio
claude mcp add femm -- femm-mcp      # MCP server "femm" for Claude Code (any MCP client: see Install)
```

The skills ship in the package and any client reads them with `femm_guide`; to install them as Claude
Code skills use the plugin or the clone installer ([Install](#install)).
The server also offers the skills, `docs/femm5-facts.md` and the template schemas as MCP resources
(`femm://skills`, `femm://facts/index`, `femm://templates`, ...) and three prompts (build and verify
a device, audit a `.fem` / `.ans` file, port a FEMM 4.2 script). For clients where the full tool
list is too heavy, `femm-mcp --profile compact` registers 54 core tools and reaches every other FEMM
command through `femm_call`; the default profile has all 98.

> *Build the ipm template with V magnets, compute Ld and Lq at id = -5 A, iq = 5 A, run the
> torque-angle curve at 10 A and check the mean torque against the dq formula.*

> *Here is my FEMM 4.2 Lua script with "M-19 Steel" and "NdFeB 32 MGOe". Run it on FEMM 5, port it to
> Python and tell me which materials changed.*

Every tool answers `{"ok", "result" | "error": {"message", "hint"}, "session", "seconds"}`, and an
error's hint names the next action. Clients without skills call `femm_guide`; `femm_doctor` (or
`python -m femm_agent --doctor`) diagnoses the install.

## Gallery: what it can model

All images below were produced by [`scripts/make_gallery.py`](scripts/make_gallery.py) from live
FEMM 5 solves of each template at its default parameters; the numbers it measured are in
[`headlines.json`](docs/images/gallery/headlines.json). The rotation animations are sequences of
magnetostatic solves, one per rotor angle, not transient simulations. Every parameter, its unit,
default and range is listed on the template's page.

### PM machines

<table>
<tr>
<td width="33%"><img src="docs/images/gallery/spm_rotation.gif" alt="Surface-PM motor: open-circuit field over one electrical period"></td>
<td width="33%"><img src="docs/images/gallery/ipm_v_rotation.gif" alt="Interior-PM motor with V magnets: open-circuit field over one electrical period"></td>
<td width="33%"><img src="docs/images/gallery/spm_outer_rotation.gif" alt="Outer-rotor surface-PM motor: open-circuit field over one electrical period"></td>
</tr>
<tr valign="top">
<td><b><a href="docs/templates/spm.md">spm</a></b>: inner-rotor surface PM, 12 slots / 4 poles.<br>
<code>slots</code>, <code>poles</code>, <code>rotor_r</code>, <code>magnet_t</code>, <code>gap</code>, <code>sector</code> (1/N model).<br>
Cogging 0.3824 N m (rotate and re-mesh) vs 0.3835 N m (air-gap element); mean torque at iq = 10 A within 0.2 % of the dq formula.</td>
<td><b><a href="docs/templates/ipm.md">ipm</a></b>: interior PM, flat or V magnets, 24 slots / 4 poles.<br>
<code>layout</code>, <code>v_angle</code>, <code>magnet_w</code>, <code>magnet_t</code>, <code>bridge</code>, <code>rib</code>.<br>
Mean torque at id = 0, iq = 10 A: 3.53545 N m vs 3.53508 N m from 3/2 p (psi_d iq - psi_q id), +0.011 %; Lq/Ld 2.51.</td>
<td><b><a href="docs/templates/spm_outer.md">spm_outer</a></b>: outer-rotor surface PM, 12 slots / 10 poles, tooth coils.<br>
<code>stator_or</code>, <code>rotor_or</code>, <code>magnet_t</code>, <code>magnet_arc</code>, <code>layers</code>.<br>
Mean torque 5.32365 N m vs 5.32360 N m from the dq formula (+0.001 %), air-gap element with the rotor outside.</td>
</tr>
</table>

### Induction machine, inductor, transformer

<table>
<tr>
<td width="33%"><img src="docs/images/gallery/induction_torque_slip.png" alt="Induction motor torque vs slip"></td>
<td width="33%"><img src="docs/images/gallery/inductor_ei_L_of_I.png" alt="EI inductor secant inductance vs current"></td>
<td width="33%"><img src="docs/images/gallery/transformer_field_short_circuit.png" alt="Transformer leakage field at short circuit"></td>
</tr>
<tr valign="top">
<td><b><a href="docs/templates/induction.md">induction</a></b>: 3-phase squirrel cage, 36 slots / 28 bars / 4 poles, frozen rotor at slip frequency.<br>
<code>rotor_bars</code>, <code>bar_type</code>, <code>bar_w</code>, <code>bar_conductivity</code>, <code>slip</code>, <code>current</code>.<br>
Torque x w_sync x s matches the bar loss within 5 % from s = 0.005 to 1; torque from flux linkages vs bar loss 0.005-0.05 %.</td>
<td><b><a href="docs/templates/inductor_ei.md">inductor_ei</a></b>: gapped EI core, gap in the centre leg or all legs.<br>
<code>gap</code>, <code>gap_location</code>, <code>center_w</code>, <code>window_w</code>, <code>turns</code>, <code>core</code>.<br>
L vs the reluctance estimate with fringing: 0.969 (centre gap), 1.003 (all legs); L(I) falls from 6.0 to 3.4 mH as M-19 saturates.</td>
<td><b><a href="docs/templates/transformer.md">transformer</a></b>: single phase, shell or core type, concentric windings.<br>
<code>core_type</code>, <code>window_w</code>, <code>window_h</code>, <code>primary_build</code>, <code>duct</code>, turns.<br>
Open-circuit turns ratio within 0.016 % (shell); leakage inductance 1.025 x the window formula (core type 0.983).</td>
</tr>
</table>

### Actuators and conductors

<table>
<tr>
<td width="25%"><img src="docs/images/gallery/solenoid_force_stroke.png" alt="Solenoid pull force vs gap"></td>
<td width="25%"><img src="docs/images/gallery/ccore_field.png" alt="C-core actuator field"></td>
<td width="25%"><img src="docs/images/gallery/coilgun_field.png" alt="Coilgun field, axisymmetric"></td>
<td width="25%"><img src="docs/images/gallery/round_wire_field.png" alt="Round wire field at 50 Hz"></td>
</tr>
<tr valign="top">
<td><b><a href="docs/templates/solenoid.md">solenoid</a></b>: axisymmetric plunger with frame and stop.<br><code>gap</code>, <code>plunger_r</code>, <code>turns</code>, <code>current</code>.<br>
Stress tensor vs virtual work 3.64 % RMS over 2.0-0.4 mm; force 1.066 x the magnetic-circuit estimate.</td>
<td><b><a href="docs/templates/ccore.md">ccore</a></b>: U-core and armature.<br><code>gap</code>, <code>core_width</code>, <code>turns</code>, <code>iron</code>.<br>
Gap B 0.238 T vs 0.2405 T; force by two methods within 1.6 % RMS over 1-3 mm.</td>
<td><b><a href="docs/templates/coilgun.md">coilgun</a></b>: axisymmetric coil and iron slug.<br><code>coil_ri</code>, <code>coil_len</code>, <code>slug_z</code>.<br>
Coil alone: centre field 0.2305 T vs 0.2289 T from the thick-solenoid formula (+0.7 %).</td>
<td><b><a href="docs/templates/round_wire.md">round_wire</a></b>: copper wire, AC.<br><code>radius</code>, <code>frequency</code>.<br>
R(f) vs the exact Bessel solution: 0.0 % to 100 Hz, 0.1 % at 1 kHz, 1.3 % at 10 kHz.</td>
</tr>
</table>

Annotated geometry of every template (main dimensions as labels) is on its page; the index is
[`docs/templates/`](docs/templates/README.md). The validation numbers above come from
[`docs/femm5-facts.md`](docs/femm5-facts.md) and the live tests named there.

### Torque-speed and efficiency map

<img src="docs/images/gallery/ipm_v_efficiency_map.png" alt="Interior-PM motor: efficiency estimate over speed and torque, and the MTPA / field-weakening trajectory in the id-iq plane">

FEMM has no transient solver, so the map is built from static solves: a flux-linkage map
psi_d(id, iq), psi_q(id, iq) (7 x 7 grid, each point averaged over 3 rotor positions), then for every
speed and torque the smallest current inside the current limit and the voltage limit V_dc / sqrt(3)
(MTPA, field weakening and MTPV follow from that one rule). The map is checked (dq torque vs FEM torque,
symmetry, integrability, all within 0.5 % on the PM templates); the losses are an **estimate**: copper
from an estimated DC resistance with assumed end turns, iron from element flux-density waveforms with
the loss coefficients of the core-loss example that ships with FEMM 5. Magnet eddy, PWM and stray
losses are neglected and listed in the result's `doubts`; its verdict is never PASS.
`femm_experiment_efficiency_map`, `experiments_dqmap.efficiency_map`, or the Studio
(*Torque-speed and efficiency map*); example: [`examples/templates/run_efficiency_map.py`](examples/templates/run_efficiency_map.py).

## How it talks to FEMM

```
MCP client / FEMM Studio / your Python
   |
   v
femm_agent  -- templates (parameter schema, validate, build), experiments, health rules, estimates
   |-- sessions.py      named FEMM engines: port, pid, physics, open document, solved flag, work dir
   |     `-- ipc.py     FemmLink: TCP 127.0.0.1, one MicroPython line per request, reply parsing,
   |                    timeouts, journal of every line sent (no pyFEMM import needed)
   |-- server.py        MCP server: 12 tool groups, 98 tools, envelope {ok, result | error{message, hint}};
   |                    skills, facts and template schemas as resources; 3 prompts; compact profile
   |-- studio/          local web GUI (127.0.0.1 only, per-launch token): jobs, live progress, field viewer,
   |                    Output Data, charts; solver backends (FEMM 5, synthetic mock), .hpb data bundles
   |-- catalog.py       data/commands.json: 677 commands, arguments, returns, code tables
   |-- materials.py     data/materials/*.json + the installed .dat libraries, 4.2 rename map
   |-- experiments*.py  force-position, torque-angle, cogging, back-EMF, inductance / L(I), AC sweep,
   |                    torque-slip, parametric; animation.py: rotor sweeps as GIFs
   |-- health.py        pure physics invariants (unit tested)    diagnostics.py  live health check
   `-- estimate.py      26 closed-form references (+ estimate_meta.py: unit, assumptions, tolerance, verdict)
                         |
                         v  TCP, one engine per session
              femm_headless(w) --port N   or   femm_gui --port N
              (FEMM 5: MicroPython engine, mesher, fkn / belasolv / hsolv / csolv solvers)
```

The suite starts a headless FEMM 5 engine per session on a free port (about 0.5 s) and sends one
line of MicroPython per request, such as `mi_moverotate(0.0,0.0,7.5,4)` or `mo_blockintegral(22)`;
FEMM answers with the values or with an explicit error, which becomes a hint. A template builder
draws the model with these commands and saves a normal `.fem`. An experiment is a loop of edits and
solves: move or rotate a group (or step the air-gap element angle), solve, read the result, and put
the model back as it was. Bulk results (whole-mesh nodes, elements, B) go to `.npz` / `.csv` files
and are summarised, so they never flood an agent's context. Every line sent is journalled and can
be exported as a standalone pyFEMM script (`femm_export_pyfemm_script`).

<div align="center">
<img src="docs/images/gallery/how_it_works.gif" width="800" alt="Left: the commands sent to FEMM for each rotor step; right: the solved field of the 12-slot surface-PM motor at that angle">
<br><sub>The SPM benchmark turned in 7.5 deg steps. Left: the lines the suite sent to FEMM for that frame
(from the session journal); right: the field it read back. Each frame is a separate magnetostatic
solution, not a transient simulation.</sub>
</div>

## Can I trust the numbers?

A FEM number is not a result until something independent agrees with it. The suite makes that
visible instead of leaving it to the reader:

- **Health rules.** `femm_health_check` (`diagnostics.run`) checks the mesh, solver precision,
  energy and coenergy identities, saturation, the distance to the outer boundary, action and
  reaction of forces and torques, AC power balance, flux conservation and magnet operating points.
  Each rule is PASS, FAIL or inconclusive (not applicable, or informational) with a message.
- **One verdict.** The rules roll up into PASS (at least one rule passed, none failed, none
  inconclusive), CHECK (none failed but something was inconclusive or nothing applied) or FAIL.
  Experiments add their own checks: torque against virtual work dW'/dtheta, mean torque against
  3/2 p (psi_d iq - psi_q id), force by stress tensor against virtual work, three-phase balance.
- **Unchecked stays visible.** A solve returns `checked: false` and the exact `femm_health_check(...)`
  call to make next; `femm_report` and `femm_compare_results` list their `doubts`; FEMM Studio puts the
  verdict badge beside every headline number.
- **Estimates with tolerances.** 26 closed-form references (`femm_estimate`, each with its unit,
  assumptions and the error to expect from the idealisation) and an estimate in every template's
  metadata. `femm_estimate(..., fem_value=)` grades a FEM number PASS / CHECK / FAIL against it. A
  formula is a reference, not a target: the C-core inductance is 7.47 mH against 4.81 mH from the
  no-fringing formula, and the skills teach the agent to explain the gap, not to tune it away.

Measured with the suite on FEMM 5 (Windows, headless) by `examples/` and `tests/live/`; details and
build numbers in [`docs/femm5-facts.md`](docs/femm5-facts.md):

| Case | FEMM 5 via the suite | Reference | Agreement |
|---|---|---|---|
| Thick solenoid centre field (self-test, axisymmetric, 500 turns, 1 A) | `femm_selftest` | B0 = mu0 J l ln[(b + sqrt(b^2 + l^2)) / (a + sqrt(a^2 + l^2))] | 0.695 % |
| C-core gap flux density | 0.238 T | mu0 N I / (2g + l_fe/mu_r) = 0.2405 T | 1 % (fringing) |
| C-core energy | W = W' = 1/2 L I^2 = 0.0149452 J | identity for a linear model | 0.00 % |
| C-core force at 1 mm | -9.74 N; WST vs virtual work 1.6 % RMS over 1-3 mm | 2 B^2 A / 2 mu0 = -9.21 N | 6 % (fringing, leakage) |
| SPM cogging, peak to peak | 0.3824 N·m (rotate + re-mesh) | 0.3835 N·m (air-gap element) | 0.3 % |
| SPM mean torque, iq = 10 A, 0-30 deg | 1.425 N·m | 3/2 p psi_d iq from FEM flux linkage = 1.428 N·m | 0.2 % |
| SPM back-EMF fundamental, 1000 rpm | 9.973 V (rotate) | 9.977 V (air-gap element) | 0.04 % |
| SPM 1/2 and 1/4 sectors | flux linkage, EMF, torque | full machine | within 0.05 % (inductance 0.12 %) |
| IPM (V) mean torque, id = 0, iq = 10 A | 3.53545 N·m | dq formula 3.53508 N·m | +0.011 % |
| Outer-rotor SPM mean torque, iq = 10 A | 5.32365 N·m (air-gap element) | dq formula 5.32360 N·m | +0.001 % |
| Induction motor, s = 0.005 ... 1 | T w_sync s | rotor bar loss | +3.13 % ... -4.38 % (tolerance 5 %) |
| EI inductor, linear core | L 5.788 mH (centre gap) / 3.361 mH (all legs) | reluctance estimate with fringing | 0.969 / 1.003 |
| Transformer, shell / core type | leakage 0.12021 / 0.11605 mH | window formula 0.11729 / 0.11804 mH | 1.025 / 0.983 |
| Solenoid, 2.0 -> 0.4 mm stroke | stress-tensor force | virtual work | 3.64 % RMS of the peak |
| Round copper wire R(f), r = 5 mm | 1 Hz - 10 kHz sweep | exact Bessel internal impedance | 0.0 % to 100 Hz, 0.1 % at 1 kHz, 1.3 % at 10 kHz |
| AC power balance | 1/2 Re(V conj I) | block-integral total losses | 0.00 % |
| Parallel-plate capacitor, heat-flow slab, current-flow strip | charge and energy, heat flux, current density | eps A / d, k dT / L, sigma V / L | within 1 % |

## Limits

- **2D only**: planar or axisymmetric cross-sections. End turns, end rings, skew and 3D fringing are
  not modelled.
- **Magnetics is magnetostatic or time-harmonic.** FEMM 5 has no transient solver with motion:
  rotor sweeps and force-stroke curves are sequences of static solves, and there is no circuit
  coupling beyond FEMM's own circuits (series or parallel, current-driven).
- **Templates, experiments and `femm_health_check` cover magnetics only.** Electrostatics, heat flow and
  current flow are driven through the document, geometry, property, solve and post-processing tools, and
  checked with `femm_check_rule` and `femm_estimate`. They have been exercised in steady state only:
  `femm_problem_define` passes FEMM's transient heat inputs (`prev_solution`, `time_step`) through, but
  those were not exercised live.
- **Templates are full-machine models**, except `spm`, which can draw a 1/N sector with
  (anti)periodic boundaries. `ipm`, `spm_outer` and `induction` always draw the whole machine.
- **The induction model** is frozen-rotor and time-harmonic at the slip frequency: current-fed,
  bars shorted by ideal end rings (an end-ring resistance can be lumped in), skew and end leakage
  neglected, every stator space harmonic sees the fundamental's slip. At high slip a single rotor
  position unbalances the phases; average over a bar pitch for those slips.
- **Library steels are nonlinear.** Below about 1 T M-19 and 1010 steel have W' < W; the health check
  reports that as informational (CHECK), not as a failure. Secant mutual inductances of a nonlinear
  core are not reciprocal at one test current per winding (the reciprocity check is then
  informational); use a linear core for inductance matrices.
- **Large meshes are slow, not refused.** A 0.02 mm air gap, a small mesh size or hundreds of
  poles are valid parameters but can mean hundreds of thousands of elements (measured: 148k on the
  SPM with a 0.02 mm gap, 835k on the outer-rotor SPM with 1000 poles; the IPM with a 0.02 mm gap
  did not finish one solve in 15 minutes). Every template build estimates the element count first
  and warns above 200k (`mesh_estimate` in the metadata, under the form in the Studio); the
  estimate is within a factor 1.85 of FEMM's count on the measured cases.
- A health rule can be inapplicable by design: `round_wire`'s A = 0 circle is the return conductor,
  not a truncated open boundary, so the template declares `outer_boundary_far_enough` not
  applicable (`health_not_applicable`) and the health check lists it with that reason instead of a
  FAIL (`femm_health_check(not_applicable={rule: reason})` does the same for your own models, and
  `femm_report` reuses it).
- **Some experiment verdicts check less than they seem to.** `force_vs_position` is not covered by the
  check that the model is magnetostatic, so it can PASS on a model with a non-zero frequency: set
  frequency 0 first. The torque ripple check is informational and never fails on the size of the ripple,
  so a torque sweep where no other check ran (for example a driven sweep whose `circuits` leaves out a
  driven phase) can PASS on it alone: read `health`, not only the verdict.
- **Efficiency maps of two different machines pair no rows** in `femm_compare_results` and in the Studio's
  "Compare with": the torque grid is a fraction of each machine's own peak torque. The result then
  carries `not_compared` and is never "the same". When only some rows pair there is no doubt;
  `rows_compared` of each column is the only sign.
- **An unnamed model is saved as `model.fem`** (`.fee`, `.feh`, `.fec`) in the session's work folder, so a
  second unnamed model replaces the first (reported as `overwrote_existing`). Pass a `path`.
- **The default coil span is floor(Q / 2p)**, which gives a lower winding factor than the nearest whole
  span when the fraction of Q / 2p is above 0.5 (27 slots, 10 poles, double layer: kw1 0.877 at span 2,
  0.941 at span 3). Pass `coil_span`.

## Install

**Requirements:** [FEMM 5.0](https://www.femm.info/doku/doku.php?id=download5) (build 06Oct2026 or
newer), Python 3.10 or newer; for agents, Claude Code or any MCP client. FEMM itself is not bundled.

**From PyPI** (the distribution is `femm-studio`; you import `femm_agent`):

```bash
pip install femm-studio                  # or "femm-studio[plots]" for matplotlib plots
femm-studio                              # FEMM Studio, the local web page
claude mcp add femm -- femm-mcp          # register the MCP server "femm" with Claude Code (= femm-studio --mcp)
claude mcp add femm -e FEMM_DIR=/path/to/femm-qt/bin -- femm-mcp   # FEMM not in a default location
```

If you installed into a virtual environment, give `claude mcp add` the full path of its `femm-mcp`
(`.venv\Scripts\femm-mcp.exe`, `.venv/bin/femm-mcp`). With [uv](https://docs.astral.sh/uv/guides/tools/)
nothing needs installing first: `uvx femm-studio` runs FEMM Studio, and
`claude mcp add femm -- uvx femm-studio --mcp` registers the server (`femm-studio --mcp` runs the same
MCP stdio server as `femm-mcp`; `uvx --from femm-studio femm-mcp` works too).

**From a clone** (development, or the 11 skills installed into `~/.claude/skills`):

```powershell
git clone https://github.com/Zwl20085/femm-agent-suite
cd femm-agent-suite
.\scripts\install.ps1                       # venv + editable package, MCP server "femm", the 11 skills
.\scripts\install.ps1 -FemmDir "D:\femm-qt\bin"   # if FEMM is not in a default location
```

```bash
git clone https://github.com/Zwl20085/femm-agent-suite
cd femm-agent-suite
./scripts/install.sh                        # macOS / Linux: same steps
FEMM_DIR=~/.local/opt/femm-qt/bin ./scripts/install.sh
```

The package installs two console scripts: `femm-mcp` (the MCP server) and `femm-studio` (the web
page). Restart Claude Code and ask: *run the FEMM self-test*. It solves an axisymmetric thick
solenoid and compares the centre field with the closed form (0.7 % on build 06Oct2026), and checks
materials, units, bulk getters and circuits.

**Claude Desktop**: open Settings > Developer > Edit Config (`claude_desktop_config.json`, in
`%APPDATA%\Claude\` on Windows, `~/Library/Application Support/Claude/` on macOS), add the server and
restart the app:

```json
{"mcpServers": {"femm": {"command": "uvx", "args": ["femm-studio", "--mcp"]}}}
```

Without uv, set `"command"` to the full path of `femm-mcp` (written with `\\` or `/` on Windows) and drop
`"args"`. This registers the tools only; the model can read the skills with `femm_guide`. The plot and
animation tools need matplotlib (`femm-studio[plots]`; with uvx:
`"args": ["--from", "femm-studio[plots]", "femm-mcp"]`).

<details>
<summary>As a Claude Code plugin, manual setup, other MCP clients, environment variables</summary>

**Plugin** (the plugin starts the server with [uv](https://docs.astral.sh/uv/)):

```
/plugin marketplace add Zwl20085/femm-agent-suite
/plugin install femm@femm-agent-suite
```

**Manual registration** with any Python 3.10+ that has the package installed
(`pip install femm-studio`, or `pip install -e .` in a clone):

```bash
claude mcp add femm -- <python> -m femm_agent
claude mcp add femm -e FEMM_DIR=/path/to/femm-qt/bin -- <python> -m femm_agent
```

Copy `.claude/skills/*` to `~/.claude/skills/` to install the skills by hand.

**Other MCP clients** (stdio):

```json
{"mcpServers": {"femm": {"command": "<python>", "args": ["-m", "femm_agent"],
                         "env": {"FEMM_DIR": "C:/femm-qt/bin"}}}}
```

The console script `femm-mcp` is the same server.

| Variable | Meaning | Default |
|---|---|---|
| `FEMM_DIR` | FEMM 5 bin folder (holding `femm_headless`) | auto: `C:\femm-qt\bin`, `/Applications/femm_gui.app/Contents/MacOS`, `~/.local/opt/femm-qt/bin`, `/opt/femm-qt/bin`, or `femm_headless` on PATH |
| `FEMM_AGENT_WORK` | root of the per-session work dirs (models, arrays, plots, reports) | `~/femm-agent-work` |
| `FEMM_AGENT_SESSION_WAIT` | seconds a tool call waits for a busy session before answering "busy" | 5 |
| `FEMM_AGENT_HOME` | per-user state folder (the star answer) | `%LOCALAPPDATA%\femm-agent-suite`, `~/Library/Application Support/femm-agent-suite`, `~/.local/state/femm-agent-suite` |

If FEMM was installed from inside a sandboxed app, `FEMM_DIR` can name a path that exists only inside that
app's storage, and from a normal shell FEMM looks missing. Point `FEMM_DIR` at the real folder, or
reinstall FEMM from a normal shell.

With an older mcp: mcp 1.21.0 and earlier do not import with the newest pydantic (an upstream
incompatibility). Upgrade mcp, or pin `pydantic==2.12.5`.

</details>

## Tool groups

98 tools in 12 groups. One line per tool: [`.claude/skills/femm/references/tool-map.md`](.claude/skills/femm/references/tool-map.md).

| Group | Tools | Headline tools |
|---|---:|---|
| session | 7 | `femm_status`, `femm_doctor`, `femm_session_open`, `femm_selftest` |
| document | 7 | `femm_new_document`, `femm_open`, `femm_save`, `femm_problem_define` |
| geometry | 18 | `femm_draw_polygon`, `femm_add_arcs`, `femm_select`, `femm_copy_selected`, `femm_import_dxf`, `femm_geometry_summary` |
| properties | 10 | `femm_add_block_label`, `femm_add_boundary`, `femm_add_circuit`, `femm_add_conductor` |
| materials | 6 | `femm_material_search`, `femm_material_load`, `femm_material_add`, `femm_material_add_bh` |
| mesh and solve | 4 | `femm_solve`, `femm_create_mesh`, `femm_smartmesh` |
| post-processing | 10 | `femm_point_values`, `femm_block_integral`, `femm_circuit_results`, `femm_field_stats`, `femm_gap_results`, `femm_make_plot` |
| scripting | 6 | `femm_call`, `femm_eval`, `femm_run_script`, `femm_run_lua`, `femm_export_pyfemm_script` |
| docs | 6 | `femm_guide`, `femm_api_search`, `femm_api_get`, `femm_manual_section`, `femm_facts` |
| experiments | 15 | `femm_template_build`, `femm_experiment_cogging`, `femm_experiment_torque_vs_angle`, `femm_experiment_back_emf`, `femm_experiment_inductance`, `femm_experiment_torque_vs_slip`, `femm_experiment_efficiency_map`, `femm_experiment_ac_sweep` |
| health | 3 | `femm_estimate`, `femm_check_rule`, `femm_units_convert` |
| report | 6 | `femm_health_check`, `femm_report`, `femm_compare_results`, `femm_plot_field`, `femm_animate_rotation`, `femm_file_summary` |

Anything without a curated tool is one `femm_call` away; the call is checked against the
677-command catalog first.

## Skills

Eleven skills in [`.claude/skills/`](.claude/skills/). The router `femm` is the entry point and
states the safety rules; each specialised skill has `references/` for depth.

| Skill | Use it for |
|---|---|
| `femm` | Start here: which skill next, safety rules, tool map, FEMM 5 vs 4.2, self-check tasks |
| `femm-magnetics` | The core loop for magnetostatic and AC problems: boundaries, the air-gap element recipe, circuits, the feedback ladder |
| `femm-electrostatics-thermal-currentflow` | The other three physics: probdef, conductors, boundary types, point-value layouts, integral codes |
| `femm-geometry` | Drawing, selection by coordinates, groups, copy/rotate for slots and poles, DXF, symmetry, meshing failures |
| `femm-materials` | Library search, the FEMM 4.2 rename map, B-H curves, magnets, laminations, MS/m vs S/m |
| `femm-experiments` | Force vs position, torque vs angle, cogging by two routes, back-EMF, Ld/Lq, AC sweep, torque vs slip, parametric, magnet operating point |
| `femm-health-check` | Every health rule, its tolerance, the 26 estimates, how to report PASS / FAIL / CHECK |
| `femm-postprocess` | Point values, block and line integral codes, bulk arrays, field statistics, plots, reports, comparisons |
| `femm-scripting` | `femm_call`, MicroPython scripts, batch runs, Lua 4, exporting pyFEMM scripts, migration from 4.2 |
| `femm-machine-design` | Slot/pole choice, winding factor, magnet load line, Carter, dq torque, and the parametric templates |
| `femm-troubleshooting` | Every error hint, engine and port problems, GUI vs headless, results that look wrong |

## Video tour

A 109-second narrated introduction to the suite: the problem, the architecture, an agent building and
proving a 12-slot / 4-pole motor, the validation table, the skills and the install.

<div align="center">
<a href="docs/video/femm-agent-suite-intro.mp4"><img src="docs/video/teaser.gif" width="800" alt="Ten-second teaser: the agent's tool log filling in while FEMM 5 solves the SPM motor"></a>
<br><sub><a href="docs/video/femm-agent-suite-intro.mp4">Watch the full video (MP4, 1080p, 9.9 MB)</a>. Sources and re-render notes in <a href="video/README.md">video/</a>.</sub>
</div>

The video was recorded for an earlier version, before FEMM Studio and `pip install femm-studio`.
Numbers that differ now: the tool count, 88 (now 98), and the SPM mean torque at iq = 10 A, 1.415 N m, 0.9 %
from the dq formula (now 1.425 N m, 0.2 %, after the sweep mean stopped counting the end point
twice); its build label is written "06oct2026" (FEMM 5 build 06Oct2026).

## FEMM 5 facts you will hit

- **Material names changed.** `M-19 Steel` is `M-19 14 mil`, `Pure Iron` is `ARMCO Pure Iron`,
  `1010 Steel` is `1010 Steel (hot rolled)`, and `NdFeB 32 MGOe` has no entry (nearest `N33`).
  `femm_material_search` maps the old names.
- **Commands exist only with a document.** `mi_*` appears after `newdocument(0)`, `mo_*` only after
  a solution is loaded, and `mi_analyze` refuses an unsaved model.
- **One line per request**, one client per engine, and the engine exits when its client disconnects.
- **No screenshots headless.** The suite renders field maps from the bulk mesh arrays instead.
- **The air-gap element needs a `<No Mesh>` annulus**, and its torque comes from `mo_gapintegral`
  (the stress-tensor block integral reads about zero across it).
- **Units.** Magnetic current density is in MA/m^2, magnetic conductivity in MS/m, current-flow
  conductivity in S/m.

All verified behaviour, with the build it was measured on, is in
[`docs/femm5-facts.md`](docs/femm5-facts.md) and served to an agent by `femm_facts`.

## Development

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest            # offline suite: a fake engine, no FEMM needed (runs in CI)
.venv\Scripts\python -m pytest -m live    # live tests against a local FEMM 5
.venv\Scripts\python -m femm_agent        # run the MCP server on stdio
.venv\Scripts\python scripts\make_gallery.py        # rebuild docs/images/gallery (needs FEMM 5)
.venv\Scripts\python scripts\gen_template_docs.py   # rebuild docs/templates from the registry
.venv\Scripts\python scripts\sync_agent_docs.py     # regenerate the generated tables in the skills
```

`tests/test_tool_names.py` fails if this README or any skill names a `femm_*` tool that is not
registered; `tests/test_template_docs.py` fails if a template page no longer matches the registry,
a link or image is broken, or the gallery exceeds its size budget. Repository layout:

| Path | What |
|---|---|
| `src/femm_agent/` | server, IPC, sessions, tool groups, templates, Studio, engineering layer |
| `data/` | `commands.json` (677 commands), `commands_summary.md`, parsed material libraries |
| `docs/` | `femm5-facts.md` (verified FEMM 5 behaviour), `studio.md`, `templates/`, `images/gallery/`, `dev/` (contributor playbooks), `releasing.md` |
| `.claude/skills/` | the eleven skills |
| `examples/` | end-to-end C-core and SPM scripts, one script per new template |
| `scripts/` | installers, gallery and template-page generators |
| `tests/` | offline tests; `tests/live/` needs FEMM 5 |

Contributions: see [`CONTRIBUTING.md`](CONTRIBUTING.md). Coding agents (and people) changing the code
start with [`AGENTS.md`](AGENTS.md): the module map, the invariants every tool keeps, and which
playbook in [`docs/dev/`](docs/dev/) to read before touching a template, a tool, the Studio, the docs
or a release. Only document behaviour observed on a real FEMM 5, and mark the rest unverified.

## Support the project

On first use on a machine, `femm_status` / `femm_selftest` ask the agent to offer you a GitHub star
for this repository. It is opt-in and asked once: the agent stars it (via `gh`, else it opens the
page in your browser) only if you say yes. Answering no silences it for good; the answer is kept in
`state.json` under `FEMM_AGENT_HOME` (default `%LOCALAPPDATA%\femm-agent-suite` on Windows,
`~/Library/Application Support/femm-agent-suite` on macOS, `~/.local/state/femm-agent-suite` on Linux).

## Licence

The suite is MIT licensed ([`LICENSE`](LICENSE)). FEMM 5 itself is not part of this repository and
is not redistributed: the femm-qt application, engine, mesher, bindings and material libraries are
MIT, and the finite element solvers (`fkn`, `belasolv`, `hsolv`, `csolv`) are GPLv3 or later. The
suite talks to FEMM over its TCP interface and does not link the solvers. The JSON summaries in
`data/` are generated from the installed FEMM 5 libraries and keep their MIT licence. The gallery
images are generated by this repository's scripts.

## Acknowledgement

FEMM is the work of **David Meeker**. Thank you for decades of a free, rigorous 2D field solver, and
for FEMM 5's open scripting interface that made this project possible. Get FEMM 5 from
[femm.info](https://www.femm.info): [download page](https://www.femm.info/doku/doku.php?id=download5).
This project is independent and not affiliated with or endorsed by the FEMM author.
