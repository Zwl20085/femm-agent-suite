# FEMM Studio internals

For an agent that is about to change `src/femm_agent/studio/`. User-facing description: `docs/studio.md`. The data
formats (bundles, JSON schema, routes) are `docs/dev/studio-protocol.md`; what another solver must implement is
`docs/dev/studio-adding-a-backend.md`. This page describes what the code does.

## Rules

1. **Layering.** `protocol/` imports nothing else from the package and no solver (standard library and numpy only);
   `backends/` import no HTTP code (`server.py`, `app.py`, the package `__init__.py` that is the CLI); only the femm5
   backend and the Studio's FEMM-side pure modules (`offers.py`, `geometry.py`) import the rest of `femm_agent`, except
   `femm_agent.compare` (standard library only), the comparison core `backends/base.py` shares with `reporting`;
   nothing in `studio/` imports `mcp` (`--mcp` imports `femm_agent.server` lazily). `tests/test_studio_layering.py`
   checks all four on the source.
2. **The protocol is an API.** A change to the JSON shapes or the bundle layout bumps `SCHEMA_VERSION`
   (`protocol/schema.py`) and regenerates the goldens deliberately.
3. **Goldens are regenerated, never hand-edited.** `tests/tools/regenerate_goldens.py` writes the golden bundles,
   `expect.json` (their values, for the JS test) and the SHA-256 `manifest.json` in `tests/goldens/`; a mismatch
   fails `tests/test_studio_goldens.py`, and `--check` reports it without writing. A commit that changes a golden
   says so.
4. **A test must be able to fail**: see it red before the fix, or mutation-check it (break the code, watch the test
   fail, restore). Tolerances are never loosened to make a test pass; each has a comment that gives its source.
5. **No HTML strings in the page**: no `innerHTML`, `outerHTML`, `insertAdjacentHTML` or `document.write`; no inline
   style or handler; nothing the CSP refuses (`tests/js/static_rules.test.js`, `tests/test_studio_frontend.py`).
6. **Measured numbers only in docs**, with how they were measured; anything else is marked as an estimate.
7. **The security model below holds for every route**; a new route goes through `Handler._api` and its guard.

## Files

| File | Role |
|---|---|
| `__init__.py` | CLI (`femm-studio`, `python -m femm_agent --studio`): `--port`, `--no-browser`, `--backend femm5\|mock`, `--work-dir`, `--verbose`; port selection, `Launcher`, `open_browser`. `--mcp` runs the MCP server only; it takes the `femm-mcp` options (`--profile full` or `--profile compact`) and refuses the Studio ones. |
| `server.py` | `StudioHTTPServer` and `Handler`: security checks, routing, static files (with `STATIC_SUBDIRS`), job files, bundle streaming with `ETag`, SSE. |
| `app.py` | `Studio`: catalogue, `validate`, cached `preview`, job queue, the job pipeline `_run` for any backend, table bundles, the Output Data file, `compare` / `compare_jobs` (job vs job), `_dark_twins`, `_listing`. |
| `jsonutil.py` | Pure. `jsonable` (NaN / inf to `null`, numpy through `tolist`), `public_meta` (builder metadata without paths). |
| `protocol/` | Pure. `schema.py` (`SCHEMA_VERSION`, `ModelView`, `FieldSetMeta`, `Table`, `OutputData`, `ProgressEvent`, `JobResult`), `bundle.py` (the `.hpb` codec), `fields.py` (field and table bundle kinds). |
| `backends/__init__.py` | Registry: `REGISTRY` (`femm5`, `mock`), `make_backend(name)`, `register(name, factory)`. Imports no solver code. |
| `backends/base.py` | `Backend`, `JobSession`, `BackendInputError` / `BackendUnavailable` / `BackendFailure`, `check_options`, `compare_outputs`, `build_output_data`. |
| `backends/femm5/` | The FEMM 5 adapter over `femm_agent`, imported lazily in each method: `backend.py` (`Femm5Backend`, `Femm5Session`), `field.py` (`.ans` to field bundle), `output.py` + `calc_map.py` (Output Data rules per calculation), `solve_facts.py` (circuit and block facts of the base solve). |
| `backends/mock.py`, `mock_model.py`, `mock_output.py` | The synthetic backend: a real triangle mesh with an analytic field, made-up machine constants, labelled SYNTHETIC everywhere; `fail_at` raises at a chosen stage. For offline tests and demos. |
| `backends/output_rules.py`, `region_stats.py`, `air_gap.py`, `png.py` | Summary key to Output Data row rules and the unit whitelist; per-region \|B\| from a field bundle; the ModelView air gap from `radii_mm`; a stdlib PNG writer (the mock's images). |
| `offers.py` | Pure (FEMM side). Which experiments a model gets, option checks, `call_spec`, `run_offer`, snippet, headline numbers, estimate rows. Also imported by `scripts/make_gallery.py`. |
| `geometry.py` | Pure (FEMM side, `femfile` + numpy). `.fem` to faces, labels and boundary polylines (`preview_geometry`, `planar_graph`). Also imported by `mesh_estimate.py` and `scripts/make_gallery.py`. |
| `static/` | `index.html`, `theme.js` (loaded synchronously in `<head>`), one CSS file per area, ES modules in `js/` and its sub-folders, `favicon.svg`. Plain JS, no build step, no npm packages. |

## Process and threads

- One process. `ThreadingHTTPServer` with `daemon_threads = True` gives one thread per connection. `serve_forever` runs
  on the main thread.
- `Studio.__init__` starts one daemon worker thread, `femm-studio-jobs`. It takes jobs from `Studio.queue` under
  `qcond`. One job runs at a time. An exception in `_run` marks the job `failed`; the worker survives.
- Preview (femm5): one FEMM engine in `Femm5Backend.preview_link`, started on the first uncached preview, reused,
  replaced when it is not `connected`, closed and dropped when a build raises anything but an input error (one
  retry). An exception with `tool_input = True` (`TemplateInputError`, a builder's `GeometryError`, `SectorError`) is
  a 400 with its message and hint and keeps the engine; anything else after the retry is a 500 "preview build
  failed". `preview_lock` allows one preview build at a time. The build runs in the HTTP thread. The preview `.fem`
  and its solution file are deleted after parsing.
- Job engine (femm5): `Femm5Session.start` calls `engine_factory(job_dir)`, so every job gets a fresh engine, closed
  in `close()`. `default_engine_factory` calls `ipc.launch(port=0)`: the OS picks the port, and the launch retries
  once on a fresh port if another process takes it during start-up. Engines started by `launch()` die with the
  Studio process (Windows job object, atexit elsewhere). A preview and a job can run at the same time: they use
  different engines.
- `submit` calls `preview` first. An uncached parameter set is built on the preview engine, in the HTTP thread,
  before the job is queued. The offers a job may choose from are the ones in that preview.
- Job states: `queued`, `running`, `done`, `failed`, `cancelled`. Cancel of a queued job removes it. Cancel of a
  running job sets `cancel_requested` and calls the session's `kill()` (femm5: `link.kill()` if the link has it, else
  it kills the process and shuts the socket); `_run` checks the flag at each stage and in each progress event.
- Events: `Job.events` list, guarded by `Job.cond`. Beyond `MAX_EVENTS` = 20000 only `progress` and `log` events are
  dropped (`_DROPPABLE`); stage, result and `done` events never are. `emit` sets `seq` and `t` (an event cannot
  override them). `queued` is always the first event: `submit` emits it before the worker can see the job.
  `Job.finish` makes the job terminal and adds `done` in one step under the lock, so a stream that sees the terminal
  state also finds the event.
- Memory: `MAX_FINISHED_JOBS` = 20 finished jobs stay in `Studio.jobs`; older ones give 404 but keep their folders.
  `GET /api/jobs` returns every unfinished job and the 10 newest finished ones.
- `Studio.shutdown` cancels queued jobs, kills the running job's session and calls the backend's `shutdown` (femm5:
  drops the preview engine).

## Job pipeline (`Studio._run`)

Stages, in order: `build`, `solve`, `health`, `field`, then one stage per chosen calculation. Each stage is a
`JobSession` call made inside `session.context()` (femm5: `plotting.dark_companions(dark_images)`, so every PNG a
`plotting` function writes also gets a `name.dark.png` twin and `animation.animate_rotation` writes
`animation.dark.gif` from the same frames).

1. `start()` (femm5: launch the engine), `build()` (femm5: `templates.build`); `public_meta` strips `path`.
2. `solve()` (femm5: `mi_analyze` with timeout `SOLVE_TIMEOUT` = 600 s, `mi_loadsolution`; if the metadata has
   `probe_gap_point`, \|B\| is read there; `solve_facts.collect` reads circuit and block facts for Output Data).
3. `health()` (femm5: `diagnostics.run(..., not_applicable=meta.get("health_not_applicable"))`).
4. `field()` (femm5: `experiments.field_snapshot` writes `field_B.png`; `field.build_field_bundle` writes `field.hpb`
   from the `.ans`). A field failure is stored in `errors` and the job goes on. The field bundle is served while the
   calculations still run.
5. Each calculation through `run_calculation(calc_id, options, progress)` (femm5: `offers.run_offer` inside
   `experiments_core.progress`, which emits `progress` events, and `experiments_core.final_solve(False)`: health and
   field ran before the calculations and the engine is closed after the last one, so no experiment re-solves the
   restored model at its end). Progress values get `units` from `table_columns`. The rows go through `table_rows`
   (femm5: efficiency as a fraction becomes `%`), every row is written to `tables/<calc>.hpb` and a copy of at most
   `JSON_TABLE_ROWS` = 400 rows stays in the result. A calculation error is stored in `errors` with its hint and the
   job goes on, unless the session is no longer `connected`. An error while its rows are converted or its table bundle
   is written counts as that calculation's error: it is then in `errors` only, not half in `experiments`.
6. After `close()`: `finalize` (femm5: `offers.estimate_rows`, `reporting.doubts`, `offers.snippet`; when it raises,
   the solved results are kept with `errors.finalize` and a doubt), headline
   numbers, verdicts (`res["verdict"]` is the model health verdict, CHECK with the doubt "no health check" when it did
   not run), `reproduce.py`, `output_data.json` through `session.output_data`, the file listing (`_listing`: dark
   twins left out, downloads stay light), `result.dark` = {light path: dark twin path}, and `studio_result.json`. The
   `done` event carries the model health `verdict` only when the health check ran (`null` for a job that failed
   before it), so the dock never shows a health verdict that was not computed.

## Preview cache

- Key: first 16 hex characters of SHA-256 over `[backend, template, full params]` (sorted keys). `validate` always
  runs before the lookup.
- Value: the whole preview reply (`geometry`, `meta`, `offers`, `model_view`, `params`, `hash`). LRU,
  `PREVIEW_CACHE` = 64 entries, in memory only, guarded by `cache_lock`.
- A cache hit is served without the solver, even when FEMM is missing. A miss without the backend gives 503 with
  the backend's `doctor` report.

## Security model (as implemented)

- Bind: `127.0.0.1` only. Default port 8765; `main` tries ports 8765..8784, then any free port (port 0).
  `allow_reuse_address = False`; where `socket.SO_EXCLUSIVEADDRUSE` exists (Windows) it is set before bind.
- Timeout: `Handler.timeout` = `CONNECTION_TIMEOUT_S` = 30 s per connection. The SSE stream sends a keep-alive
  comment every 9 s of silence.
- Token: `secrets.token_urlsafe(24)` per launch. Every `/api/` request needs it in `X-Studio-Token` (constant-time
  compare). `GET` and `HEAD` may use `?token=` instead; other methods may not. The page and static files need no
  token.
- Host: `Host` must be `127.0.0.1:<port>` or `localhost:<port>` (lower-cased), for every request.
- Origin: if an `Origin` header is present it must be `http://127.0.0.1:<port>` or `http://localhost:<port>`, for
  every request.
- Fetch metadata: a method other than `GET` / `HEAD` with `Sec-Fetch-Site` of `cross-site` or `same-site` is refused
  (403).
- Body: POST bodies must have `Content-Type: application/json` (415) and a `Content-Length` up to `MAX_BODY` = 256 KiB
  (413). An unread body up to 4 x `MAX_BODY` is drained before a refusal, so the client sees it. A body must be a
  JSON object (or empty); an array, a bare value, a number beyond the float range or too deep nesting is a 400.
- Response headers on every reply: `Content-Security-Policy` (`default-src 'none'; script-src 'self'; style-src
  'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none';
  frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options:
  DENY`, `Cross-Origin-Resource-Policy: same-origin`, and `Cache-Control: no-store` except a finished job's bundles
  (`private, no-cache` with an `ETag`).
- Launcher: the browser is pointed at a temporary HTML file (`tempfile.mkstemp`) that redirects to
  `http://127.0.0.1:<port>/#token=...`. It is removed after 60 s or at shutdown. `js/main.js` reads the token from
  the fragment, keeps it in `sessionStorage` (`femmStudioToken`) and removes it from the address. Opening an address
  with another token in a tab that already shows the page only changes the fragment: `api.watchHash` reloads then.
- What the API can do: list and describe templates, validate, preview, submit a job (`template`, `params`,
  `experiments` as `{id, options}`), cancel, stream events, read job files and bundles, compare two jobs. Parameters
  go through the backend's validation (femm5: `templates.validate`); strings are capped at `MAX_STR_PARAM` = 200 here
  and `MAX_NAME_LEN` = 100 there. Experiment ids must be in the preview's offers; options go through the backend's
  `clean_options` (femm5: `offers.clean_options`).
- What it cannot do: no endpoint takes code or a solver command; `/api/eval`, `/api/call`, `/api/run`, `/api/script`,
  `/api/exec` answer 404 (`tests/test_studio.py`). Every string the femm5 backend sends to FEMM goes through
  `ipc.encode_str`.
- Job files (`Handler._file`): job id must match `^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$`; path parts may not be empty, `.`,
  `..`, or contain `\`, `:` or NUL; the resolved path must be a regular file below the job folder; the suffix must be
  in `FILE_TYPES` (`.png .gif .csv .json .fem .py .hpb`). `Content-Disposition: attachment` is added for
  `.csv .fem .py .json .hpb` when `download` occurs anywhere in the request path or query.
- Bundles (`Handler._bundle`): the field bundle and table bundles are found through the job's own result (never a
  path from the request); a table id must match `^[A-Za-z0-9_]{1,64}$` and be in the result.
- Static files: only `/`, `/index.html` and `/static/<name>` where `<name>` is a file with a served suffix
  (`.html .js .css .svg`) directly in `static/` or in one of the fixed `STATIC_SUBDIRS` (`js`, `js/shell`,
  `js/panels`, `js/views`, `js/viewport`, `js/output`, `js/graphs`). Any other folder is not served.

## API and events

| Method and path | Handler | Notes |
|---|---|---|
| `GET /api/status` | `Studio.status` | version, `schema_version`, `available`, `backend` {name, label, synthetic}, `work_dir`, queue; `doctor` when the backend is unavailable |
| `GET /api/doctor` | `Studio.doctor` | the backend's diagnosis (femm5: `femm_agent.doctor`) |
| `GET /api/backend` | `Studio.capabilities` | name, label, synthetic, schema and bundle versions, physics, `available` |
| `GET /api/backends` | | `{active, registered}` |
| `GET /api/templates` | `Studio.catalogue` | grouped by family |
| `GET /api/templates/<name>` | `Studio.describe` | unknown name: 404 |
| `POST /api/validate` | `Studio.validate` | validation errors come back as HTTP 200 with `ok: false`, `error.field`; 503 when the backend is unavailable |
| `POST /api/preview` | `Studio.preview` | 503 without the backend and no cache hit |
| `GET /api/jobs` | `Studio.queue_info` | |
| `POST /api/jobs` | `Studio.submit` | `{template, params, experiments}` |
| `GET /api/jobs/<id>` | `Studio.job_view` | `job`, `result`, `position` |
| `POST /api/jobs/<id>/cancel` | `Studio.cancel` | |
| `GET /api/jobs/<id>/events` | `Handler._events` | SSE; `GET` only |
| `GET /api/jobs/<id>/field` | `Handler._bundle` | field bundle; 409 before the field stage |
| `GET /api/jobs/<id>/tables` | | `{calc: {path, rows, cols, bytes, title, columns}}`; 409 while running |
| `GET /api/jobs/<id>/tables/<calc>` | `Handler._bundle` | table bundle |
| `GET /api/jobs/<id>/output` | `Studio.output_data` | OutputData; 409 while running |
| `GET /api/jobs/<b>/compare/<a>` | `Studio.compare` -> `compare_jobs` | job B against job A (the page asks with A = the selected job, B = the compare job, the letters of the Output Data sheet), both finished and still in memory; read-only, both ids must match the job-id pattern (404), no path from the request; same job: 400; unfinished: 409 |
| `GET /api/jobs/<id>/files/<path>` | `Handler._file` | `HEAD` also allowed |

`HEAD` is accepted for the `GET` routes above except `events`. Unknown API paths: 404 for `GET` / `HEAD` / `POST`, 405
for other methods. Non-API paths accept `GET` / `HEAD` only. Replies are `{"ok": true, "result": ...}` or
`{"ok": false, "error": {"message", "hint"[, "field"]}}`; `StudioError` carries the status. Byte layouts and reply
shapes are in `docs/dev/studio-protocol.md`.

SSE: `Content-Type: text/event-stream`, `Connection: close`, first line `retry: 2000`. Each event is `id: <seq>` and
`data: <json>`. `Last-Event-ID` resumes after that id. After the job is terminal and all events are sent, the server
writes `event: end`. Event `type` values: `queued` (`position`), `stage` (`stage`, `label`, `index`, `count`,
`stages`, `chart`), `progress` (`offer` plus the calculation's fields such as `step`, `total`, `solves`, `elapsed_s`,
`values`, `units`), `health` (`verdict`, `summary`), `experiment_done` (`offer`, `verdict`, `headline`),
`experiment_error` (`offer`, `message`, `hint`), `log` (`message`), `done` (`state`, `error`: always
present, `null` when there is none, `verdict`: `null` when no health check ran, absent for a job cancelled in the
queue or an internal error).

## Job comparison (`compare_jobs`)

Pure apart from reading each experiment's own JSON file, found through the path stored in that job's result (never
from the request) and confined to the job folder; otherwise the compact copy kept with the result. Returns the
parameters that differ (`only` marks a parameter one job lacks), headline numbers matched by (source, label, unit)
with B - A, the relative difference and `combined_verdict` of the two numbers' verdicts (FAIL if either is FAIL, PASS
only if both are PASS, else CHECK; a number in one job only gets no verdict), every common experiment through the
backend's `compare_outputs` (femm5: `reporting.compare_results`; others: `base.compare_outputs`; both on `femm_agent.compare.compare_tables`; summary capped at `COMPARE_MAX_SUMMARY` = 200 rows)
with both curves of its live chart (line charts only), the experiments only one job ran, and both jobs' doubts (plus one
per experiment whose rows could not be paired, `not_compared`), with
a first doubt when the two model verdicts are not both PASS. The Output Data sheet compares on the page from the two
jobs' OutputData.

## How experiments are offered (`offers.py`)

- `offers(meta, group_bbox)` reads builder metadata keys only. The key-to-offer table is in
  `docs/dev/adding-a-template.md`.
- `call_spec(offer_id, opts, meta)` returns `(function name, args, kwargs)`. `run_offer` and `call_line` / `snippet`
  both use it, so the run and the reproduction script cannot differ. `resolve` maps `experiments`, `animation`,
  `experiments_dqmap`, `experiments_induction` to modules.
- Every experiment function is called with `out_dir=` and `restore_path=` keywords.
- Limits live here: `STEP_LIMIT` 361, `ANIMATION_FRAME_LIMIT` 72, `COGGING_MIN_STEPS` 13, `DQ_SOLVE_LIMIT` 1000,
  `clean_options` for cross-option checks. `cogging_min_steps` is sent to the page as data (`min_rule`) and
  `static/js/offers.js` `dynMin` applies the same rule (`tests/test_studio.py` runs both).
- `_HEADLINES` lists which summary keys become headline numbers per offer. `ESTIMATE_LINKS` and `estimate_rows`
  compare template estimates with FEM values; only keys with `meta.estimate.tolerance[key]` are graded.
- To add an experiment id: add its offer in `offers()`, a branch in `call_spec`, a `_HEADLINES` entry, its Output Data
  rules in `backends/femm5/calc_map.py`, its units in `backends/femm5/backend.py` if the column suffix does not say
  them, and tests (`tests/test_studio_output_map.py` fails on a summary key without a rule).

## The page (`static/`)

Vanilla ES modules, no build step, no npm packages, no external URL. The page talks to the API above only.

```
top bar     product, version, model (template title), backend pill (label from /api/backend; a synthetic
            backend shows a dashed pill with a SYNTHETIC tag), pane toggles, theme
ribbon      Setup: Geometry · Materials · Winding · Operation · Calculation | Results: Field · Output Data ·
            Graphs · Animation · Report
left pane   the active tab's inputs (setup tabs) or the job history + compare picker (result tabs)
centre      setup tabs and Field: ONE persistent viewport, the tab only sets its colour mode;
            Output Data, Graphs, Animation, Report: their own views
right pane  inspector: Selection card, Model check card (Model summary before any job is selected)
dock        segmented progress track with Pip the mascot, stage / step n/N, solves, elapsed, ETA, latest
            values, queue, Cancel, Messages toggle; the Messages drawer opens upward from it
```

Below 900 px wide the panes stack: ribbon and viewport stay pinned on top, the dock is fixed at the bottom.

### Module map (`static/js/`)

Pure modules (no DOM at import or call time; tested by `node --test tests/js/*.test.js`):

| Module | What |
|---|---|
| `store.js` | `createStore(initial)`: one frozen state object, `get()`, `set(patch)`, `subscribe(keys, fn)`; `INITIAL` lists every key; `withKey` |
| `tabs.js` | the ten ribbon tabs (`TABS`: id, title, group, centre view, colour mode), `resultAvailability(result, live)` (dimmed reason / badge per result tab), `setupCounts`, `nextTabIndex` (keyboard) |
| `groups.js` | parameter -> setup tab: `GROUP_TAB` (the one mapping table), `UNIT_TAB`, `tabOfParam`, `paramsByTab`, `unmappedGroups` |
| `params.js` | parse a typed parameter, `changedParams`, where a server error belongs (`errorField`), `staleParams` |
| `offers.js` | calculation options: `optValue`, `dynMin` (the server's `min_rule`), `hintText`, `checkNumber`, `selectedExperiments` |
| `live.js` | `newLive`, `reduceLive(live, event, nowMs)`: a job's live record from its events; `addPoint`, `solvesSoFar`, `valueLabel` |
| `progress.js` | dock maths: `stagePlan` (expected shares), `trackState` (segments, mascot position), `etaSeconds`, `elapsedNow` |
| `messages.js` | Messages log reducer: `messageFromEvent`, `messagesFromResult`, `addMessages`, `filterMessages`, `unreadCount`, `markSeen`; an error has the id `err:<calculation or job>` whether it came as an event or with the result, so it is listed once |
| `mascot-state.js` | `nextMascot(prev, job, now)`: pose + status line (a done job with a failed calculation says so); `statusLine` |
| `format.js` | `fmt`, `count`, `duration`, `valueUnit`, `niceTicks`, ... |
| `bundle.js` | the bundle decoder (`decodeBundle`, `tableText`), the browser side of `protocol/bundle.py` |
| `viewport/transform.js` | the one view `{cx, cy, k}`: fit, zoom about a point, pan, box zoom, SVG viewBox and the WebGL matrix from the same view; where the hover tooltip goes (`tipPlace`) |
| `viewport/colormap.js` | OKLab maths, the sequential and diverging maps, LUT bytes, quantities (per planar / axisymmetric model), colour ranges (auto p99 / max / manual), legend ticks, quantile |
| `viewport/meshindex.js` | grid index of the triangle mesh, point location, barycentric weights, interpolation |
| `viewport/fieldmath.js` | quantities at a point, colour statistics, the hover probe, line and arc sampling, flux-line levels, nodal B, mesh identity, CSV, air-gap radius |
| `viewport/regions.js` | point in polygon, the face on top, element -> region map, region areas and \|B\| statistics, faces of a material / circuit |
| `viewport/selection.js` | selection and visibility reducer, context-menu items with reasons, menu keyboard walk, measurement, probe numbering, the `selection` store value |
| `viewport/view.js`, `viewport/pick.js` | SVG path data, unit names, the coordinate readout; which regions a parameter group shapes |
| `output/csv.js`, `output/numfmt.js`, `output/sheet.js`, `output/stats.js` | CSV parse / write, engineering numbers, filter and comparison maths, column statistics, sort order, virtual range |
| `graphs/fft.js`, `graphs/axis.js`, `graphs/heat.js`, `graphs/defaults.js`, `graphs/palette.js` | spectrum, ticks / scales / zoom state, map grid / contours / envelope / ramp, default charts and periods per calculation, series styles |

Controllers (write the store, draw nothing): `form.js` (template, values, validate + preview, 450 ms debounce, load a
job's parameters back), `jobs.js` (run, follow event streams, select, queue polling, result, Output Data, compare,
cancel, restore on load). `api.js` holds the token and every call (`api`, `openEvents`, `fileUrl`, `fetchBundle`,
`parseHash`). `dom.js` builds nodes (`el`, `sv`, `fill`, `badge`, `numbersTable`, ...). `images.js` themes job images
(dark twins from `result.dark`). `chart.js` draws the small SVG line and grid charts.

DOM modules: `main.js` (boot), `shell/` (`topbar`, `ribbon`, `panes`, `dock`, `drawer`, `mascot`), `panels/` (`index`
picks the left panel; `setup` frame, `params` rows, `model` Geometry / Materials / Winding / Operation, `calculation`,
`history`, `inspector`), `views/` (`report`, `animation`, `lightbox`), `viewport/` (`index`, `draw`, `gl`, `controls`,
`input`, `menu`, `marks`, `probechart`, `tools`, `fieldctl`, `fieldload`, `fieldview`), `output/` (`index`,
`sheet-view`, `table-grid`, `tables-view`, `import`, `tabledata`, `compare`) and `graphs/` (`index`, `card`,
`linechart`, `spectrum-view`, `heatmap-view`).

The server serves `static/` and exactly the folders in `server.STATIC_SUBDIRS`. A new folder must be added there;
`tests/test_studio_frontend.py` fails when a module imports a file the server would not serve.

### Store contract

Every key with its meaning is in `store.js` `INITIAL`. State is replaced, never mutated: `store.set({key: newValue})`,
with `withKey` for one entry of a map.

| Key | Owner | Meaning |
|---|---|---|
| `preview` | form.js | `POST /api/preview` result: `geometry` (page geometry), `meta`, `offers`, `model_view` |
| `template`, `schema`, `values`, `errors` | form.js | the form |
| `selectedId`, `result`, `output` | jobs.js | the job on the result tabs, its result, its Output Data |
| `live` | jobs.js | `{jobId: live record}` (live.js): stages, `calc` {id, step, total, samples, values}, `charts` |
| `followId` | jobs.js | the job the dock shows live (else the dock shows the selected job) |
| `activeTab`, `colourMode` | ribbon | tab id; viewport mode `class` / `material` / `winding` / `field` |
| `selection` | viewport | what is selected: `{kind: "face", index, faces, count, material, class, circuit, turns, group, area, areaAll, polarity, label, units, drive, text, stats}` |
| `probe` | viewport | the point under the pointer: `{x, y, units, text, face, B, A}` |
| `probes` | viewport (the inspector removes) | pinned probes `[{id, x, y, units, job, inMesh, B, Bx, By, Br, Bt, A, material}]` |
| `external` | output/import.js | CSV files loaded from disk `[{id, name, file, size, parsed}]`, shown on Output Data and Graphs |
| `highlight` | panels | a parameter group whose regions the viewport highlights |
| `compareId`, `compare` | jobs.js | the comparison shown on Output Data |
| `messages`, `msgFilter`, `drawerOpen` | jobs.js, drawer | `{byJob: {id: [entry]}, seen: {id: n}}` |
| `theme`, `now`, `mascot` | topbar, dock | resolved theme; dock clock (ms); mascot state |

### Mount contract

```js
// viewport/index.js
export function mount(root, ctx) -> { setMode(mode), setJob(result), destroy() }
// output/index.js, graphs/index.js, views/report.js, views/animation.js
export function mount(root, ctx) -> { setJob(result), destroy() }
```

- `root` is an empty element the module fills; `main.js` mounts each once and hides it on a tab change.
- `ctx = { store, form, jobs, openLightbox }`; `setJob(result)` gets the selected job's result (null while it runs or
  before any job).
- The viewport reads `preview`, `previewState`, `previewError`, `highlight`, `theme`, `selectedId`, `live`,
  `compareId`, `result`, `probes` and writes only `selection`, `probe` and `probes`. The field mode draws the field
  bundle (`api.fetchBundle(jobId, "field")`); the backend's PNG is a download on the Report tab. The Field tab opens
  when the job has a field bundle, or while it runs once its field stage is done (`tabs.resultAvailability`).
- A view keeps its own CSS file (`viewport.css`, `output.css`, `graphs.css`) and does not edit the shell's.

### CSS files and tokens

`base.css` (tokens, elements, buttons, badges, tables), `shell.css` (top bar, ribbon, panes, inspector, dock, drawer,
narrow layout), `mascot.css`, `panels.css`, `viewport.css`, `output.css`, `graphs.css`, `views.css` (report,
animation, lightbox). A class an area stylesheet styles on its own (`.x`, not `.area .x`) belongs to that area: no
other area stylesheet may style it (`tests/test_studio_frontend.py`, `test_no_css_class_is_styled_by_two_areas`).
Light tokens on `:root`, dark on `:root[data-theme="dark"]` (`theme.js` sets it before the first paint);
`plotting.PALETTES` follows `--chart-line`, `--ph-0` and `--panel` (`tests/test_plotting.py`).

| Tokens | Use |
|---|---|
| `--bg --panel --panel-2 --ink --ink-2 --ink-3 --rule --rule-2` | surfaces, text, lines |
| `--accent --accent-ink --accent-soft --focus` | selection, links, focus ring |
| `--pass(-bg) --check(-bg) --fail(-bg) --na(-bg)` | verdicts |
| `--m-steel --m-magnet --m-magnet-out --m-magnet-in --m-air --m-nomesh --m-copper --m-muted` | region classes |
| `--ph-0 .. --ph-4`, `--mat-0 .. --mat-7` | phases (winding mode), materials by ModelView index (material mode) |
| `--face-line --bdry --arrow`, `--chart-line --chart-line-2 --chart-grid`, `--mono --sans --shadow` | geometry lines, charts, fonts |

### Storage

`localStorage` (per browser, survives restarts): `femmStudioTheme` (light / dark / system), `femmStudioPanes` (left /
right pane widths and hidden flags; widths are shrunk to keep the centre at least 360 px), `femmStudioDescs`
(parameter descriptions shown), `femmStudioViewport` (viewport options). `sessionStorage` (this tab):
`femmStudioToken`, `femmStudioTemplate`, `femmStudioTab`. Every access is wrapped in try/catch (`dom.lstore` /
`dom.sstore`), so blocked storage falls back to defaults. The theme and panes keys keep the format of the earlier
page, so a browser's saved choice carries over.

### Address fragment

`#token=<token>&tab=<tab id>&messages=open`: the launch token (moved to sessionStorage and removed from the address),
the ribbon tab to open, the Messages drawer open. It only pre-selects UI state (`api.parseHash` accepts a known tab id
and the literal `open`, nothing else). The page also restores the last template and tab for the browser session, and
on load watches a running job or shows the most recent finished one.

### Parameters per tab

`groups.js` `GROUP_TAB`: `geometry stator rotor magnets domain` -> Geometry, `materials` -> Materials, `winding` ->
Winding, `excitation` -> Operation, `mesh solver` -> Calculation; a parameter in `Hz` or `rpm` goes to Operation
whatever its group. Any other group shows on Geometry under "(unsorted group)", and `tests/test_studio_frontend.py`
fails until the table names it (the test lists the groups of the mock and of every FEMM 5 template).

### Dock numbers

- Segment widths are expected shares: build 1, solve 2, health 0.5, field 1, each calculation
  `clamp(0.25 x steps, 3, 40)` (8 until its step count is known). They are a layout, not a measurement.
- The active calculation fills by `step / total` from its progress events; a stage without steps shows a shimmer and
  Pip stands at its start. A calculation that failed or was cancelled fills to the step it reached (red, or amber
  when cancelled).
- ETA: `(total - step) x seconds per step`, the rate taken over the last 12 measured steps of the running
  calculation; "–" until 3 steps have been measured and for stages without steps.
- Values: the latest `values` of the running calculation, each with the unit of the event's `units` map; a value
  without a stated unit shows none (`live.valueLabel`).

### Viewport

Layers, bottom to top, all placed by one view `{cx, cy, k}` (`transform.js`) inside one animation frame:

| Layer | Module | What |
|---|---|---|
| `canvas.vp-gl` | `gl.js` | WebGL2, field mode only. The bundle's typed arrays go to the GPU as data textures; one `drawArrays` of 3 m vertices reads its triangle with `texelFetch`. Colour through a LUT texture (flat element B, or nodal-averaged B when "smooth"); flux lines are contours of the interpolated nodal A in the fragment shader; mesh edges from barycentric coordinates; region tint, hidden / selected / dimmed regions and the threshold hatch from a per-region texture. The centre is subtracted in two float32 parts so deep zoom keeps its precision |
| `svg.geo` | `draw.js` | the page geometry: regions filled by class / material / winding, outlines over the field; boundaries, magnetisation arrows, winding symbols and labels |
| `svg.vp-marks` | `marks.js` | pinned probes, measurement, line and arc probes, the box-zoom rectangle |
| `div.vp-hit` | `input.js` | takes the input; tooltip, context menu (`menu.js`) and the probe chart (`probechart.js`) sit above it |

Controllers: `fieldctl.js` (which field is shown, the compare job's for the difference, element -> region map,
scales, notes), `fieldload.js` (fetch, decode, checks, index), `fieldview.js` (theme colours, draw parameters,
tooltip and legend text), `tools.js` (clicks, hover, keys, context-menu actions), `controls.js` (toolbar, field bar,
layers, colour legend). When the bundle's block table is the geometry's label list (the FEMM 5 backend), element ->
block -> label -> face is exact; otherwise each element goes to the face under its centroid. No A in the bundle
(FEMM 5 axisymmetric): flux lines are off with the bundle's reason. The default arc radius is the backend's
`air_gap.probe`; the page never reads builder metadata keys for it. The difference mode needs the identical mesh
(`fieldmath.sameMesh`). Without WebGL2 the field view says so and the class, material and winding views work.

### Output Data and Graphs

Output Data (`output/`): the selected job as a performance sheet (`sheet-view.js`: section index, one collapsible
section per group, columns Variable / Value / Unit / Source / Check, plus B / B − A / % with a compare job), Tables
(`table-grid.js`: every row of a table bundle in a virtualised grid, sortable, column statistics, CSV), Load CSV
(`import.js`, browser only, labelled EXTERNAL, never in a verdict). CSV rules (`output/csv.js`): delimiter detected
among `, ; TAB |`, RFC 4180 quoting, units from `name [unit]` or `name (unit)`, strict numbers only, 8 MB / 200 000
rows / 256 columns at most; on export a text cell starting with `= + - @ TAB CR` gets a leading `'`.

Graphs (`graphs/`): a chart workspace from the full table bundles: default charts per calculation, "New chart from"
any table or loaded CSV, line charts with hover readout, box zoom and legend toggles, spectra (`fft.js`: direct DFT of
uniform samples covering a whole number of periods; non-uniform sampling is refused; single-sided peak amplitudes,
Nyquist bin halved; THD next to the backend's), and maps (`heatmap-view.js`: dq and efficiency maps with contours and
the envelope). Series differ by colour and dash, so no two differ by colour alone.

## What a change requires

| Change in | Run (offline) | Also |
|---|---|---|
| `offers.py` | `tests/test_studio.py`, `tests/test_studio_output_map.py`, `tests/test_dqmap.py`, `tests/test_gap_side.py`, `tests/test_grading_and_na.py`, `tests/test_review_findings.py`, `tests/test_packaging.py` | `tests/live/test_live_studio.py`, `tests/live/test_live_efficiency_map.py`, `tests/live/test_live_studio_output.py` (`-m live`) |
| `server.py`, `app.py` | `tests/test_studio.py`, `tests/test_studio_http_mock.py`, `tests/test_security.py`, `tests/test_review_findings.py` (f9, f10), `tests/test_studio_no_femm.py`, `tests/test_packaging.py` | `tests/live/test_live_studio.py`, `tests/live/test_live_security.py`; update `docs/studio.md` and this page |
| `protocol/` | `tests/test_studio_bundle.py`, `tests/test_studio_schema.py`, `tests/test_studio_schema_12.py`, `tests/test_studio_goldens.py`, `tests/js/bundle.test.js` | `tests/tools/regenerate_goldens.py --check`; a format change bumps `SCHEMA_VERSION` and updates `docs/dev/studio-protocol.md` |
| `backends/femm5/` | `tests/test_studio.py`, `tests/test_studio_femm5_field.py`, `tests/test_studio_output_map.py`, `tests/test_studio_layering.py` | `tests/live/test_live_studio_femm5.py`, `tests/live/test_live_studio_output.py`, `tests/live/test_live_studio_schema12.py`; `tests/tools/record_femm5_summaries.py` re-records `tests/fixtures/femm5_calc_summaries.json` on a real FEMM |
| `backends/mock*.py` | `tests/test_studio_mock_backend.py`, `tests/test_studio_http_mock.py`, `tests/test_studio_no_femm.py`, `tests/test_studio_goldens.py` | |
| `geometry.py` | `tests/test_studio.py` (`test_geometry_faces_of_fixture`), `tests/test_geometry_scaling.py`, `tests/test_mesh_estimate.py` | live preview of every template; `scripts/make_gallery.py` imports `studio.geometry` and `studio.offers` |
| `static/` | `node --test tests/js/*.test.js` (also run by `tests/test_studio_js.py`), `tests/test_studio_frontend.py`, `tests/test_studio.py` (`test_page_and_static_files`, `test_cli_entry_points`, `test_page_offer_minimum_follows_periods`) | open the page by hand, light and dark, on the mock and on FEMM 5 |
| `__init__.py` | `tests/test_studio.py`, `tests/test_review_findings.py` (f10a), `tests/test_packaging.py` | `docs/studio.md` (options) |

`test_f10b_port_cannot_be_hijacked_on_windows` skips on other platforms; `tests/test_studio_js.py` and
`test_page_offer_minimum_follows_periods` skip without node. `tests/test_studio_timing.py` is marked `timing`
(`-m timing -s`) and prints the transport numbers quoted in `docs/dev/studio-protocol.md`.

## Pitfalls

- A new route must go through `_api`. Any non-`GET` / `HEAD` method gets the Sec-Fetch and header-token rules without
  extra code. Read bodies with `_body()`.
- `_json` uses `allow_nan=False`. `public_meta` and the job result pass through `jsonable` (NaN becomes `null`).
- The CSP has no `'unsafe-inline'` and no external origin; `tests/test_studio.py` fails on an `http://` URL (except
  the SVG namespace) in the page or the static files, and on `https://` in the static files.
- A new static sub-folder must be listed in `STATIC_SUBDIRS`, and it ships in the wheel and the sdist because the
  whole `src/femm_agent` tree does (`tests/test_packaging.py`).
- A `Host` without the port, a proxy or another name is refused with 403.
- `submit` blocks the HTTP thread while an uncached preview builds.
- A new estimate key is shown only after an `ESTIMATE_LINKS` entry, and graded only with a template tolerance.
- Files in a job folder with other suffixes are never served or listed.
