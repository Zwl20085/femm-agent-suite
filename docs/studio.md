# FEMM Studio

FEMM Studio is an optional local web GUI for people. Agents keep using the MCP server; the Studio runs the same
Python API (templates, experiments, health check) behind a workflow of tabs, and needs nothing beyond the package
itself: a standard-library HTTP server and static HTML/CSS/JS shipped in the wheel. The page makes no external
requests and sends no telemetry. Internals: `docs/dev/studio-architecture.md`.

## Starting it

```powershell
python -m femm_agent --studio                 # opens the browser
femm-studio --port 8800 --no-browser           # console script, prints the address
femm-studio --backend mock                     # synthetic backend: no solver, made-up numbers (a demo)
python -m femm_agent --studio --work-dir D:\runs\studio --verbose
```

Options: `--port N` (default 8765; the next free port up to 8784 is used if it is taken, then any free one; `0` =
any), `--no-browser`, `--backend femm5|mock` (default `femm5`, FEMM 5 through this package; `mock` is a synthetic
solver for demos and tests, and the page labels every number from it SYNTHETIC), `--work-dir DIR` (default
`$FEMM_AGENT_WORK/studio`, else `~/femm-agent-work/studio`), `--verbose` (log every request). `femm-studio --mcp`
runs the MCP server instead (the same as `femm-mcp`, with its `--profile full|compact`).

The printed address looks like `http://127.0.0.1:8765/#token=...`: the token is created at each launch and the page
needs it for every API call, so open that exact address (the page keeps the token for the browser tab after the first
load; opening a new launch's address in the same tab reloads the page). Ctrl+C stops the server, cancels queued jobs and closes every FEMM engine it started.

Without FEMM 5 installed the page still loads, the template list and the parameter form work and validate, and the
preview and run areas show the `--doctor` diagnosis with the fix (install FEMM 5 or set `FEMM_DIR`).

## The page

The ribbon under the top bar has the setup tabs on the left (Geometry, Materials, Winding, Operation, Calculation)
and the result tabs on the right (Field, Output Data, Graphs, Animation, Report); the arrow keys move along it and
Enter opens a tab. The left pane holds the active tab's inputs (on a result tab: the job history and the "Compare
with" picker), the right pane (inspector) what is selected and the model check, the dock at the bottom the running
job. The splitters between the panes can be dragged (or focused and moved with the arrow keys), and the pane buttons
in the top bar hide or show them; widths are remembered per browser. Below 900 px wide the panes stack with the
ribbon and the view pinned on top. The theme button cycles system / light / dark, remembered per browser and applied
before the first paint.

The top bar names the backend: FEMM 5, or a dashed SYNTHETIC pill for the mock.

## 1. Set up the model

| Tab | What to do |
|---|---|
| Geometry | Pick a template (IPM, SPM, induction, inductor, transformer, solenoid, ...). Change any dimension: the value is checked as you type (a red field says why and what range is allowed) and the cross-section redraws about half a second later. A changed value is marked with `*` and can be reset; the badge on the tab counts the changes. Hovering a parameter group highlights the regions it shapes |
| Materials | The regions coloured by material. Hover a region for its material; click it for the material's properties in the inspector |
| Winding | The regions coloured by phase, with the winding symbols. Click a slot for its circuit, turns and drive current |
| Operation | The operating point the model is built for (phase currents, stack length, and the template's excitation parameters, if it has any). Sweep settings (speed, current, steps) belong to each calculation |
| Calculation | Tick the calculations to run and set their options (steps, speed, currents, map grid). An option out of range says so before you run. Mesh and solver parameters are here too. **Run** (or Ctrl+Enter) queues the job |

The form is generated from the template registry (`templates.describe`): the unit beside each field, min / max
enforced as you type, the registry's own validation (`templates.validate`) a moment after each change, a reset button
on every changed field. Templates added to the registry appear without any Studio change. The preview is the model
built in FEMM (not solved) and drawn from the saved `.fem`: regions filled by material class (steel, magnet with its
magnetisation arrow and polarity tint, copper coloured by circuit with the turn direction, air), boundary-condition
edges highlighted. Identical parameter sets come from a cache. The preview metadata carries the pre-solve element
estimate (`templates.mesh_check`); above 200k estimated elements a warning says so, with the region responsible,
before anything runs. It never blocks the run.

In the model view: right click a region for Properties, select all regions of a material or a circuit, zoom to it,
isolate or hide it.

### Which calculations are offered

The calculations offered depend on the keys of the metadata the template's builder returns, never on its name
(`studio/offers.py`; the table is in `docs/dev/adding-a-template.md`):

| Metadata key(s) | Offered (pre-selected in bold) | Templates today |
|---|---|---|
| `rotate_groups` + `poles` | **cogging** (needs `slots`), back-EMF (circuits), torque vs angle under a dq drive and Ld/Lq (three circuits), flux-linkage map and torque-speed / efficiency map (three circuits and a `magnet`; iron loss offered only with an air-gap element), rotation animation | spm, ipm, spm_outer |
| `air_gap_boundary` + `air_gap_rotor_side = 'outer'` | the rotating experiments run with `gap_side='outer'` (outer angle stepped, torque sign flipped) | spm_outer |
| `slip_test` (+ `rotor_angles_one_pitch`) | **torque vs slip**; options: largest slip, number of slips (0 plus log-spaced up to it), averaging over the rotor positions of one bar pitch | induction |
| `motion` = {groups, direction, step?, steps?} | **force vs position** (group, step x / y and steps from the key) | solenoid, ccore, coilgun |
| `inductance_test` with `currents` | **inductance vs current L(I)** (largest current, number of currents) | inductor_ei |
| `circuits` + (`motion` or `inductance_test`) | inductance matrix (pre-selected when nothing moves; test current from `inductance_test.current`) | inductor_ei, transformer, solenoid, ccore, coilgun |

Every run also builds, solves, runs the health check and writes the field. Option limits carry their reason. Cogging
needs at least 13 samples per cogging period, i.e. steps >= 12 x periods + 1 (13 for one period, 25 for two, 49 for
four): with fewer the check of the torque against virtual work (dW'/dtheta from coenergy differences) is too coarse
and fails (measured on the SPM benchmark by rotate-and-remesh: 9 steps 32.7 % RMS, FAIL; 13 steps 10.1 %; 31 steps
3.7 %, tolerance 15 %). 13 is a floor, not always enough: by the air-gap element the same SPM gives 19.1 % (FAIL) at
13 steps and 6.5 % at 31. The rotation animation takes at most 72 frames: each frame is one solve, and every frame's
mesh arrays and image stay in memory until the GIF is written (about 0.8 MB per frame for a 20 000-element mesh).

The transformer's inductance matrix with a library steel reports `mutual_reciprocity` as informational (CHECK), not
FAIL: one test current in either winding is not the same ampere-turns, and the secant mutuals of a nonlinear core
then differ (M12 / M21 = 1.28 at 0.2 A, default shell core; reciprocal at equal ampere-turns). With a linear core
(`core = "linear:2000"`) they agree to 1e-13 and the check is a hard one.

## 2. Run

The dock follows the job: a segmented track (build, solve, health check, field, one segment per calculation), the
stage and step n / N, solves so far, elapsed time, an ETA for the running calculation (after three measured steps),
the latest values with their units, the queue, **Cancel** and **Messages**. Pip the mascot says what it is doing. A
failed stage turns red, a cancelled one amber; the Messages log lists each error with the next thing to try. When the
job ends the dock shows its state and, if the health check ran, the model health verdict. The Field tab opens as soon
as the field stage is done, while the calculations still run; Graphs shows the running calculation's curve live.
Jobs run one at a time; a running job's engine is stopped at once on Cancel.

Finished jobs: the 20 most recent stay in memory (results, event history; `/api/jobs` lists the last 10); older ones
are dropped from the history and their output folders stay on disk.

## 3. Read the field (Field tab)

| Input | Action |
|---|---|
| wheel | zoom about the cursor |
| drag | pan; Shift+drag: box zoom; two fingers: pinch zoom and pan |
| click | the tool: Select (a region; Ctrl+click adds or removes), Probe (pin a probe), Measure and Line (two clicks), Arc (radius from the click) |
| double click | zoom to the region under the cursor |
| right click, context-menu key, Shift+F10 | Properties, select a material / circuit, zoom, isolate, hide, show all, pin a probe, measure, copy coordinates, copy value |
| `+` `-`, arrows, `F` or `0` | zoom, pan, fit |
| `S` `P` `M` `L` `A` | tools: select, probe, measure, line probe, arc probe |
| Escape | cancel a two-click tool, then clear the measurement and probe charts, then the selection |

Hover shows the point's coordinates, region, \|B\|, its components and A. The field bar picks the quantity (\|B\|, Bx,
By, Br and Bθ about the origin; an axisymmetric model offers \|B\|, Br, Bz), the colour range (auto = 99th percentile,
max, manual), a "\|B\| above" hatch for saturation, smoothing (display only) and, with a compare job on the identical
mesh, the difference. **Layers** switches field shading, flux lines (and their count), mesh, outlines, tint, labels,
magnetisation arrows, winding symbols and boundaries. The **Arc** tool starts on the air-gap radius the backend
states (shown next to the radius box) and plots Br and Bθ around the circle; type another radius or click a point.
Line and arc probes have Copy CSV. Selecting regions with a field shown gives their area-weighted mean and maximum
\|B\| in the inspector. The field is drawn with WebGL2 from the job's field bundle (the solved mesh and its element
B and nodal A); without WebGL2 the view says so and the geometry views still work.

## 4. Output Data

The selected job's numbers as a performance sheet, grouped the way a designer reads them (operating point, torque,
flux linkage and voltages, inductances, losses and efficiency, flux densities, winding, materials, mesh and solver),
each row with its unit, its source (solve, a calculation, an estimate, the model, derived with its formula) and its
check (PASS / CHECK / FAIL where one exists). Analytic estimates from the builder are set beside the FEM value, graded
by `estimate_meta.verdict` only when the template states a tolerance for that estimate. An empty group names the
calculation that would fill it (a link selects it on the Calculation tab).

- **Filter** narrows the rows; **Copy sheet** and **Export CSV** take the rows shown, full precision.
- **Compare**: pick another finished job under "Compare with" in the left pane; A is the selected job, B the compare job, in the sheet and in the details: the sheet adds B, B − A and %
  columns and highlights the rows that differ, and the comparison details list the parameters that differ, the
  headline numbers with B − A and the weaker verdict of the two (FAIL if either is FAIL, PASS only if both are
  PASS), each common experiment through `reporting.compare_results` (2 % tolerance) and both jobs' doubts.
- **Tables**: every row of a calculation's table (not the 400-row copy), sortable by any column, with min / max /
  mean / rms / p-p, Download CSV and Copy CSV. Text columns (the dq map's kind, the efficiency map's region) show
  their text.
- **Load CSV** reads a CSV from disk (measurements, another tool's export) in the browser only; it is labelled
  EXTERNAL everywhere and never enters a verdict.

## 5. Graphs

Default charts for each calculation of the selected job (cogging, back-EMF and its spectrum, torque vs angle, dq and
efficiency maps); **New chart from** any table or loaded CSV, 1 / 2 / 3 per row. In a chart: hover for a readout of
every series, drag a box to zoom, double-click to reset, click a legend entry to hide a series, tick mean / p-p / rms.
A spectrum states its window and convention and the backend's THD next to its own. A map shows each cell's value on
hover and labelled contours; the efficiency map draws its envelope and each cell's operating region. With a compare
job its curves are overlaid dashed; loaded CSV dotted. The backend's own PNG plots are kept under "Backend plot
images".

## 6. Animation and Report

**Animation** shows the rotor-rotation GIF when "Rotation animation" was run (a sequence of magnetostatic solves, not
a transient simulation). **Report** lists the parameters the job ran with (changed ones highlighted, and whether the
form still matches), "Load these parameters into the form", its calculations and options, errors with hints, the
health rules with their messages, the doubts (why a number should not be taken at face value yet), the downloads
(bundles, CSV, JSON, images, the `.fem`) and the reproduction script (`reproduce.py` in the job folder: code that
reproduces the run with the package API).

In the dark theme the page shows dark versions of the field map PNG, the plots and the animation: every job PNG is
also drawn with `plotting.py`'s dark palette (same data, limits and levels; written as `name.dark.png`), and the
rotation animation is rendered a second time from the same frames (`animation.dark.gif`, no extra solve). Downloads
and the file list stay light.

## API (JSON over HTTP on 127.0.0.1)

| Method and path | Purpose |
|---|---|
| `GET /api/status` | version, `schema_version`, `available` (the backend found its solver), backend name and label, queue; the doctor report when unavailable |
| `GET /api/doctor` | the backend's diagnosis (FEMM 5: the `--doctor` report) |
| `GET /api/backend`, `GET /api/backends` | the backend's capabilities; the active and registered backends |
| `GET /api/templates` | registry grouped by family |
| `GET /api/templates/<name>` | `templates.describe(name)` |
| `POST /api/validate` `{template, params}` | full parameter set, or `{ok: false, error: {message, hint, field}}` |
| `POST /api/preview` `{template, params}` | geometry JSON, builder metadata, offered calculations, the model view (cached) |
| `GET /api/jobs`, `POST /api/jobs` `{template, params, experiments: [{id, options}]}` | queue; submit a job |
| `GET /api/jobs/<id>` | state and result (`params_used`: name, value, default, unit, changed) |
| `POST /api/jobs/<id>/cancel` | cancel a queued or running job |
| `GET /api/jobs/<id>/events` | Server-Sent Events (`Last-Event-ID` resumes) |
| `GET /api/jobs/<id>/field` | the field bundle (binary, `docs/dev/studio-protocol.md`) |
| `GET /api/jobs/<id>/tables`, `GET /api/jobs/<id>/tables/<calc>` | the calculation tables; one table bundle |
| `GET /api/jobs/<id>/output` | the Output Data sheet (JSON) |
| `GET /api/jobs/<id>/files/<path>` | a file from that job's folder (`?download=1` as attachment) |
| `GET /api/jobs/<b>/compare/<a>` | job b against job a (both finished and in memory) |

Replies use the tool envelope shape: `{"ok": true, "result": ...}` or `{"ok": false, "error": {"message", "hint"}}`.

## Known limits

- An unexpected server error (HTTP 500) says "see the console", but no traceback is printed there; `--verbose`
  only logs the request line. The error type and message are in the reply itself.
- The page was last checked in a real browser on the mock backend only, not on FEMM 5.
- "Compare with" pairs no rows of the efficiency maps of two different machines: the torque grid is a fraction of
  each machine's own peak torque. The comparison says so and is never "the same". When only some rows pair, no doubt
  is raised; `rows_compared` in the comparison reply is the only sign.

## Changes from the earlier page (0.3.0)

The single-page form with three panes (parameters, views, run and results) is replaced by the tab workflow above.
Where things went: the template and parameters are on Geometry (and the other setup tabs, by parameter group); the
experiments and Run are on Calculation; the live progress and charts are in the dock and on Graphs; the field map is
the interactive Field tab (the PNG is still written and downloadable from Report); the plots are on Graphs (as
interactive charts, the PNGs under "Backend plot images"); headline numbers, verdicts, estimates and doubts are on
Output Data and Report; "Parameters used" and "Load these parameters into the form" are on Report; "Compare with" is
in the left pane of the result tabs. The API keeps its routes and the `X-Studio-Token` header; `GET /api/status`
reports `available` (with the backend) instead of `femm`. Job folders gain `field.hpb`, `tables/*.hpb` and
`output_data.json`; `studio_result.json`, `reproduce.py`, the CSV, JSON and PNG files stay.

## Security

The server can start FEMM and write files, so it is local only and refuses requests a web page from elsewhere could
make:

* it binds 127.0.0.1 and has no remote mode; on Windows with `SO_EXCLUSIVEADDRUSE`, so no other process can bind the
  same address and port (measured on Windows 11, with and without the option: a same-address bind is refused; a
  wildcard `0.0.0.0` bind of the port succeeds but receives none of the Studio's connections);
* each connection has a 30 s socket timeout, so idle or trickling connections cannot hold server threads (the event
  stream sends a keep-alive every 9 s);
* the browser is opened through a private launcher file (created user-only by `tempfile.mkstemp`, removed after 60 s
  or at exit) that redirects to the tokenised address, so the token is never on a command line other local users can
  read (`webbrowser.open` runs `xdg-open` / `open` with the URL); the printed address still carries it, for you to
  copy;
* the `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (DNS rebinding);
* a request with a foreign `Origin`, and a state-changing request marked `Sec-Fetch-Site: cross-site` or
  `same-site`, is refused (CSRF); POST bodies must be `application/json` and at most 256 KiB;
* every `/api/` call needs the per-launch token (`X-Studio-Token`; GET may use `?token=` for EventSource, images and
  downloads); responses carry a strict Content-Security-Policy without `'unsafe-inline'` and `Referrer-Policy:
  no-referrer`;
* there is no endpoint that runs caller-supplied code or FEMM commands: only registered templates with validated
  parameters (numbers range-checked, name parameters such as materials allow-listed: printable characters, no quotes
  or backslashes, at most 100 characters) and the offered calculations with range-checked options; every string the
  Studio sends to FEMM goes through `ipc.encode_str`, which refuses (never escapes) anything that could end its
  string literal (see `docs/femm5-facts.md`, "Request line escaping"). The MCP tools whose purpose is to run code
  (`femm_eval`, `femm_run_script`, `femm_run_lua`, `femm_call`) are not reachable from the Studio;
* files are served only from the job's own folder (resolved path inside it, regular files of the listed types), the
  bundles only through the paths the job's own result lists, and the packaged static files only from a fixed list of
  folders;
* the comparison endpoint is read-only (GET), takes two job ids that must match the job-id pattern and name jobs of
  this Studio, and no path.
* A CSV loaded on Output Data never leaves the browser; cells are shown as text, and an exported text cell that a
  spreadsheet would read as a formula gets a leading `'`.
