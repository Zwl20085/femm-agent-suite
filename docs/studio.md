# FEMM Studio

FEMM Studio is an optional local web page for people. Agents keep using the MCP server; the Studio
runs the same Python API (templates, experiments, health check) behind a form, and needs nothing
beyond the package itself: a standard-library HTTP server and static HTML/CSS/JS shipped in the
wheel. The page makes no external requests and sends no telemetry.

## Starting it

```powershell
python -m femm_agent --studio                 # opens the browser
femm-studio --port 8800 --no-browser           # console script, prints the address
python -m femm_agent --studio --work-dir D:\runs\studio --verbose
```

Options: `--port N` (default 8765; the next free port is used if it is taken, `0` = any),
`--no-browser`, `--work-dir DIR` (default `$FEMM_AGENT_WORK/studio`, else
`~/femm-agent-work/studio`), `--verbose` (log every request). The printed address looks like
`http://127.0.0.1:8765/#token=...`: the token is created at each launch and the page needs it for
every API call, so open that exact address (the page keeps the token for the browser tab after
the first load). Ctrl+C stops the server, cancels queued jobs and closes every FEMM engine it
started.

Without FEMM 5 installed the page still loads, the template list and the parameter form work and
validate, and the preview and run areas show the `--doctor` diagnosis with the fix (install FEMM 5
or set `FEMM_DIR`).

## The page

**Layout.** Three panes: parameters, views, run and results. The splitters between them can be
dragged (or focused and moved with the arrow keys, Shift for bigger steps, Home / End for the
limits), Enter or a double-click hides or shows the pane, and the "parameters" / "results" buttons
in the top bar do the same. Widths and hidden panes are remembered per browser (localStorage; the
page works the same without it, at the default widths). Below 900 px wide the panes stack and the
views stay pinned at the top of the screen, so the geometry stays in sight while you edit the
parameters underneath (a focused field never scrolls under it).

**Left: template and parameters.** Templates come from the registry (`templates.list_templates`)
grouped by family; the form is generated from `templates.describe`: one collapsible section per
display group (mesh, domain and solver start collapsed), the unit beside each field, min/max
enforced as you type, a reset button on every changed field, "Reset all to defaults", and the
registry's own validation (`templates.validate`) a moment after each change. Each group header
counts its changed fields and the fields to fix, so a change inside a collapsed group stays visible;
a group with a problem opens by itself. Rows are compact: the parameter key (the same name as in the
Python API) with its description as a tooltip and under the focused field ("descriptions" shows it
under every field). Problems appear under the field with the hint that says what to do; a geometry
problem that involves several parameters is shown under the one you just edited when it names it.
Templates added to the registry appear without any Studio change. Hovering or focusing a group
highlights the regions it shapes, where the preview data can tell: magnets (magnet regions),
winding and excitation (conductors), rotor (the builder's `rotate_groups` or `groups.rotor`),
stator (`groups.stator`, else the steel outside the rotor groups) and domain (the largest air region
and the boundary-condition edges); geometry, materials, mesh and solver touch everything and
highlight nothing. Ctrl+Enter (Cmd+Enter) runs when the Run button would.

**Centre: views.**

* *Geometry*: the model built in FEMM (not solved) and drawn from the saved .fem: regions filled by
  material class (steel, magnet with its magnetisation arrow, copper coloured by circuit with the
  turn direction as dot or cross, air), boundary-condition edges highlighted. Magnets are tinted by
  polarity: the magnetisation direction against the radius from the origin at the block label
  (every template is centred there), outward when cos(angle) > 0.35, inward below -0.35, otherwise
  "other direction" (within about 70 deg of the tangent, or a magnetisation formula other than
  `theta`, `theta + c`, `theta - c`); V magnets are classified by the radial part of their
  magnetisation. Axisymmetric models use +r instead of the radius. A scale bar follows the zoom;
  the cursor position is shown in the corner (x, y and r, theta for planar models; r, z for
  axisymmetric ones, which also get a dashed r = 0 axis with its label). The hover readout names
  the region under the pointer and clears when the pointer leaves it. Wheel or +/- to zoom, drag or
  arrow keys to pan, 0 to fit. Refit rule after an edit of the same template: the view is kept while
  you are zoomed in on a detail (view narrower than 98 % of the previous fit); otherwise it refits
  when the drawing's box changes by more than 25 % (width, height or centre shift relative to the
  old size); it always refits when the new drawing no longer overlaps the view, and on a template
  change. It updates about half a second after a valid change; identical parameter sets come from
  a cache (keyed by a hash of the full parameter set). The preview graph splits a segment or arc at
  any node lying inside it (a T-junction), as FEMM's mesher does. The preview metadata carries the
  pre-solve element estimate (`templates.mesh_check`); above 200k estimated elements a warning
  under the parameter form says so, with the region responsible, before anything runs. It never
  blocks the run.
* *Run*: progress of the job (stages build, solve, health, field, then each experiment), and one
  live chart per experiment, fed point by point over Server-Sent Events from the experiments'
  progress hook (`experiments_core.progress`). With several experiments a switcher above the chart
  keeps every one (done, running or failed); it follows the running experiment until you pick one.
  The flux-linkage map and the torque-speed / efficiency map show the (i_d, i_q) grid filling in,
  each point coloured by the mean torque over the rotor positions solved so far (the iron-loss
  sweeps are not drawn). A job started with Run that has no sweep switches to the field map when it
  finishes, unless you changed tab meanwhile.
* *Field map*: |B| per element after the solve.
* *Animation*: the rotor-rotation GIF when "Rotation animation" was run (a sequence of
  magnetostatic solves, not a transient simulation).
* *Plots*: the experiment PNGs.

Click a field map, animation or plot to open it larger (fit, 100 %, 200 %; Esc closes). In the dark
theme the page shows dark versions of the field map, the plots and the animation: every job PNG is
also drawn with `plotting.py`'s dark palette (same data, limits and levels; written as
`name.dark.png`), and the rotation animation is rendered a second time from the same frames with the
same palette, |B| scale and flux-line levels (`animation.dark.gif`; about 3 s for 24 frames, no extra
solve). Downloads, the file list and reports stay light. An image without a dark version (a job run
with dark images off) is shown on a light frame.

**Right: run and results.** The experiments offered depend on the keys of the metadata the
template's builder returns, never on its name (`studio/offers.py`):

| Metadata key(s) | Offered (pre-selected in bold) | Templates today |
|---|---|---|
| `rotate_groups` + `poles` | **cogging** (needs `slots`), back-EMF (circuits), torque vs angle under a dq drive and Ld/Lq (three circuits), flux-linkage map and torque-speed / efficiency map (three circuits and a `magnet`; iron loss offered only with an air-gap element), rotation animation | spm, ipm, spm_outer |
| `air_gap_boundary` + `air_gap_rotor_side = 'outer'` | the rotating experiments run with `gap_side='outer'` (outer angle stepped, torque sign flipped) | spm_outer |
| `slip_test` (+ `rotor_angles_one_pitch`) | **torque vs slip** with a live torque-slip curve; options: largest slip, number of slips (0 plus log-spaced up to it), averaging over the rotor positions of one bar pitch | induction |
| `motion` = {groups, direction, step?, steps?} | **force vs position** (group, step x / y and steps from the key) | solenoid, ccore, coilgun |
| `inductance_test` with `currents` | **inductance vs current L(I)** (largest current, number of currents) | inductor_ei |
| `circuits` + (`motion` or `inductance_test`) | inductance matrix (pre-selected when nothing moves; test current from `inductance_test.current`) | inductor_ei, transformer, solenoid, ccore, coilgun |

Every run also builds, solves, runs the health check and draws the field map. Jobs run one at a
time; the queue shows them, each can be cancelled (a running job's engine is stopped at once).

Option limits carry their reason. Cogging needs at least 13 samples per cogging period, i.e.
steps >= 12 x periods + 1 (13 for one period, 25 for two, 49 for four): with fewer the check of the
torque against virtual work (dW'/dtheta from coenergy differences) is too coarse and fails (measured
on the SPM benchmark by rotate-and-remesh: 9 steps 32.7 % RMS, FAIL; 13 steps 10.1 %; 31 steps
3.7 %, tolerance 15 %); the field hint says so, and `experiments.cogging` adds a warning (not an
error) below 13 samples per period when called directly. 13 is a floor, not always enough: by the
air-gap element the same SPM gives 19.1 % (FAIL) at 13 steps and 6.5 % at 31. The rotation
animation takes at most 72 frames: each frame is one solve, and every frame's mesh arrays and image
stay in memory until the GIF is written (about 0.8 MB per frame for a 20 000-element mesh).

Finished jobs: the 20 most recent stay in memory (results, event history; `/api/jobs` lists the
last 10); older ones are dropped from the queue view and their output folders stay on disk.

The transformer's inductance matrix with a library steel reports `mutual_reciprocity` as
informational (CHECK), not FAIL: one test current in either winding is not the same ampere-turns,
and the secant mutuals of a nonlinear core then differ (M12 / M21 = 1.28 at 0.2 A, default shell
core; reciprocal at equal ampere-turns). With a linear core (`core = "linear:2000"`) they agree to
1e-13 and the check is a hard one.

A job reopened from the queue draws its live curve from the chart spec stored with the job (stage
events and `GET /api/jobs/<id>` carry `chart` / `charts`), whatever template is in the form.

**Parameters used.** Above the headline numbers, "Parameters used" lists every parameter the job
ran with in schema order, highlights the ones changed from the template default (with the default
beside them), lists each experiment's options, and opens by itself when something was changed.
"Load these parameters into the form" switches to the job's template if needed, fills the form
with the job's values, selects the job's experiments with their options and rebuilds the preview,
so a result can be repeated or varied from where it was.

Results put the health verdict next to every number: each headline number carries the PASS /
CHECK / FAIL of the checks behind it (the experiment's own rules; the model's health check for
the field values), the model's health rules are listed with their messages, analytic estimates
from the builder are set beside the FEM value (graded PASS / CHECK / FAIL by `estimate_meta.verdict`
only when the template states a tolerance for that estimate in `meta.estimate.tolerance`; without one
the row is INFO, showing FEM, estimate and their ratio, never graded), and the doubts list says why a number
should not be taken at face value yet. Downloads cover every CSV, JSON, PNG, GIF and .fem of the
job; "Copy Python snippet" gives code that reproduces the run with the package API (also saved as
`reproduce.py` in the job folder), and the output folder path is shown.

When the form no longer matches the parameters (or template) of the job on display, a notice above
the numbers names the fields that differ.

**Compare with a previous job.** Below the headline numbers, "Compare with" lists the other finished
jobs in the queue. The comparison (job on display = B, the chosen one = A) lists the parameters that
differ, every headline number of A and B with B - A and the relative change, each common
experiment's summary values and curve columns through `reporting.compare_results` (2 % tolerance)
with both curves overlaid (A solid, B dashed), and both jobs' doubts. Verdicts stay next to every
number: a difference carries the weaker verdict of the checks behind its two numbers (FAIL if
either is FAIL, PASS only if both are PASS, otherwise CHECK: a delta between unchecked numbers is
unchecked), and the comparison as a whole carries the weaker model health of the two jobs.

Light and dark themes follow the system; the theme button in the top bar pins one (light, dark,
system), remembered per browser. The theme is set before the page is first drawn (`theme.js`), so
it never flashes the other one. The plot palette (`plotting.PALETTES`) uses the page's tokens:
the chart blue first, the flux / copper orange second, the same surfaces.

## API (JSON over HTTP on 127.0.0.1)

| Method and path | Purpose |
|---|---|
| `GET /api/status` | version, FEMM found, queue; the doctor report when FEMM is missing |
| `GET /api/doctor` | the `--doctor` report |
| `GET /api/templates` | registry grouped by family |
| `GET /api/templates/<name>` | `templates.describe(name)` |
| `POST /api/validate` `{template, params}` | full parameter set, or `{ok: false, error: {message, hint, field}}` |
| `POST /api/preview` `{template, params}` | geometry JSON, builder metadata, offered experiments (cached) |
| `GET /api/jobs`, `POST /api/jobs` `{template, params, experiments: [{id, options}]}` | queue; submit a job |
| `GET /api/jobs/<id>` | state and result (`params_used`: name, value, default, unit, changed) |
| `POST /api/jobs/<id>/cancel` | cancel a queued or running job |
| `GET /api/jobs/<id>/events` | Server-Sent Events (`Last-Event-ID` resumes) |
| `GET /api/jobs/<id>/files/<path>` | a file from that job's folder (`?download=1` as attachment) |
| `GET /api/jobs/<b>/compare/<a>` | job b against job a (both finished and in memory): parameters that differ, headline deltas with verdicts, `compare_results` per common experiment with both curves, doubts |

Replies use the tool envelope shape: `{"ok": true, "result": ...}` or `{"ok": false, "error":
{"message", "hint"}}`.

## Security

The server can start FEMM and write files, so it is local only and refuses requests a web page
from elsewhere could make:

* it binds 127.0.0.1 and has no remote mode; on Windows with `SO_EXCLUSIVEADDRUSE`, so no other
  process can bind the same address and port (measured on Windows 11, with and without the option:
  a same-address bind is refused; a wildcard `0.0.0.0` bind of the port succeeds but receives none
  of the Studio's connections);
* each connection has a 30 s socket timeout, so idle or trickling connections cannot hold server
  threads (the event stream sends a keep-alive every 9 s);
* the browser is opened through a private launcher file (created user-only by `tempfile.mkstemp`,
  removed after 60 s or at exit) that redirects to the tokenised address, so the token is never on
  a command line other local users can read (`webbrowser.open` runs `xdg-open` / `open` with the
  URL); the printed address still carries it, for you to copy;
* the `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (DNS rebinding);
* a request with a foreign `Origin`, and a state-changing request marked `Sec-Fetch-Site:
  cross-site` or `same-site`, is refused (CSRF); POST bodies must be `application/json`;
* every `/api/` call needs the per-launch token (`X-Studio-Token`; GET may use `?token=` for
  EventSource, images and downloads); responses carry a strict Content-Security-Policy and
  `Referrer-Policy: no-referrer`;
* there is no endpoint that runs caller-supplied code or FEMM commands: only registered templates with
  validated parameters (numbers range-checked, name parameters such as materials allow-listed:
  printable characters, no quotes or backslashes, at most 100 characters) and the offered
  experiments with range-checked options; every string the Studio sends to FEMM goes
  through `ipc.encode_str`, which refuses (never escapes) anything that could end its string literal
  (see `docs/femm5-facts.md`, "Request line escaping"). The MCP tools whose purpose is to run code
  (`femm_eval`, `femm_run_script`, `femm_run_lua`, `femm_call`) are not reachable from the Studio;
* files are served only from the job's own folder (resolved path inside it, regular files of the
  listed types) and from the packaged static files;
* the comparison endpoint is read-only (GET), takes two job ids that must match the job-id pattern
  and name jobs of this Studio, and no path: the experiment files it reads are the ones each job's
  own result lists, resolved inside that job's folder.
