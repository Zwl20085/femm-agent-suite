# Adding a solver backend

What another finite-element solver has to implement so that the whole page (setup tabs, dock, Field, Output Data,
Graphs, Report) works with it. The formats are `docs/dev/studio-protocol.md`; this file is the checklist. The reference
implementation is the mock, `src/femm_agent/studio/backends/mock.py` with `mock_model.py` (model, mesh, analytic field)
and `mock_output.py` (its Output Data rules): small, no solver, and every protocol feature in it (field bundle with
A, text columns, air gap, progress values with units, a requested failure). `backends/femm5/` is the real one.

## 1. Register it

```python
from femm_agent.studio.backends import register
register("mysolver", lambda: MyBackend())          # or an entry in backends.REGISTRY
```

`femm-studio --backend mysolver` then serves it (the `--backend` choices are the registry's names). A backend imports
`protocol` (and numpy), never the HTTP code (`server`, `app`, the package `__init__` that is the CLI);
`tests/test_studio_layering.py` checks that. Import the solver's own library lazily, inside the methods, so the
package imports without it and the mock runs anywhere (`tests/test_studio_no_femm.py` runs the Studio with `mcp`
blocked and no FEMM 5 found).

## 2. `Backend` (one per app)

| Method | Returns | Notes |
|---|---|---|
| `name`, `label`, `synthetic` | class attributes | `synthetic = True` makes the page label every number SYNTHETIC |
| `available()` | bool | False: the page shows `doctor()` and still validates parameters |
| `doctor()` | `{"checks": [{name, status, detail, fix}], ...}` | what is missing and how to fix it |
| `unavailable_hint()` | str | the next action, shown with HTTP 503 |
| `capabilities()` | dict | start from `super().capabilities()` |
| `catalogue()` | `{"families": [{"family", "templates": [{name, title, summary}]}]}` | |
| `describe(template)` | parameter schema `{name, title, units, groups, parameters: [{name, type, unit, default, min, max, choices, group, description}]}` | `BackendInputError(status=404)` for an unknown template. Every `group` must map to a setup tab (`static/js/groups.js` `GROUP_TAB`; `tests/test_studio_frontend.py` lists the groups of each backend) |
| `validate(template, params)` | the full parameter dict | `BackendInputError(message, hint, field=...)` names the bad parameter; the page marks that field |
| `preview(template, params, work_dir)` | `{family, geometry, meta, offers, model_view}` | `model_view` is a validated `ModelView` dict (below); the app caches previews by a hash of the parameters |
| `clean_options(offer, options)` | the cleaned options | `base.check_options` does types, ranges and choices |
| `open_job(job_dir, template, params, meta)` | a `JobSession` | one per job |
| `compare_outputs(a, b, rtol)` | dict | job vs job; `base.compare_outputs` is a generic one (the numeric core of `reporting.compare_results`) |
| `shutdown()` | | release anything kept between previews |

### The ModelView (`protocol/schema.py`)

What the setup tabs and the viewport draw before any solve: `geometry` (faces as closed polygons with their
class, material, circuit and polarity; block labels; boundaries; `units`; `problem_type`; `bbox`), `materials`
with their properties (`Quantity`: key, label, value, unit), `excitations` (circuits with current, phase, turns,
labels; the winding facts), `operating_point`, `calculations` (each with its `CalcOption`s and a live-chart spec
`{x, y, xlabel, ylabel}`), `meta`, `notes`. Since 1.2 `air_gap` `{unit, inner, outer, probe, source}` when the
model has an air gap about the origin (the Field tab's arc probe starts there; `backends/air_gap.py` derives it
from `radii_mm`); leave it out otherwise. Build it from the dataclasses and call `.validate()`.

## 3. `JobSession` (one per job)

The app calls, in this order, inside `session.context()`:

| Call | Does | Returns |
|---|---|---|
| `start()` | start the solver (may block) | |
| `build()` | build the model | public metadata (no file paths) |
| `solve()` | mesh and solve | `{"solve_s", "probe"}` (+ `facts` for Output Data) |
| `health()` | physics checks of the solution | `{"checks": [... with "verdict"], "summary": {"verdict"}, "facts"}` |
| `field()` | write `field.hpb` with `protocol.fields.write_field` | `{"bundle", "png", "B_max_T", "B_p99_T", "elements", "nodes", "absent"}` |
| `run_calculation(calc_id, options, progress)` | one calculation | `{"columns", "rows", "summary", "health_summary": {"verdict"}, ...}` |
| `close()` | always, also after an error | |
| `finalize(res, raw_results, chosen, state)` | after close | `{"estimates", "doubts", "snippet", "verdicts"}` |
| `output_data(job_id, res)` | the sheet | an `OutputData` |

and, for the tables and the page: `headline(calc_id, raw)` (the key numbers with unit, verdict and source),
`table_columns(calc_id, columns)` (unit and quantity of each column), `table_rows(calc_id, columns, rows)` (the
rows in the units `table_columns` states; default as they are), `hint_for(error)` (a next-action hint for an
error that has none), `kill()` (from another thread, at any time: a blocked call must fail promptly; Cancel uses
it) and the `connected` property (False once the solver is gone: the app stops).

A failure in `start`, `build`, `solve` or `health` fails the job: raise an exception with a `hint` attribute (the
next action; the dock, Messages and Report show it). A failure in `field` or in one calculation is recorded in
`errors` and the job goes on. The mock's `fail_at` parameter raises at each stage on request; `tests/
test_studio_http_mock.py::test_the_mock_fails_on_request` shows what each one does.

## 4. The field bundle

`protocol.fields.write_field(path, field_arrays(nodes, triangles, B, block, A), FieldSetMeta(...))`: nodes float32
[n, 2] in the model length unit, triangles uint32 [m, 3], element B float32 [m, 2] in T, block int32 [m] into
`meta.blocks`, nodal A float32 [n] in Wb/m (optional). The writer checks shapes, dtypes, index ranges and
finiteness. **Absent means absent**: an array you cannot compute is left out with its reason in `meta.absent`
(the femm5 axisymmetric field has no A), never zero-filled. When the block table is the geometry's label list
(same length, same material and class per index), the viewport maps elements to regions exactly; otherwise by
centroid. `source` and `synthetic` say where the numbers come from.

## 5. Tables, progress, Output Data

- **Tables**: return every row; the app writes `tables/<calc>.hpb` (float64, NaN where a cell held no number;
  text cells into `meta.text_columns`) and a 400-row copy into the result. State units in `table_columns`;
  a column whose unit is unknown has `""`, which the page shows as no unit rather than a guess.
- **Progress**: call `progress({"step", "total", "values": {column: value}, ...})` once per step. The app adds
  `units` from `table_columns`, so the dock shows each value with its unit. A stage without steps sends nothing;
  the dock then shimmers.
- **Output Data**: rows only for numbers the backend produced, each with a unit from
  `backends.output_rules.UNITS`, a `source` (`solve`, `calculation:<id>`, `estimate`, `model`, `mesh`, or `derived`
  with its `formula`) and a verdict where one exists. `base.build_output_data` builds and validates it; map each
  calculation summary through an explicit rule list (`output_rules.Row` / `Skip`), like `mock_output.py` and
  `backends/femm5/calc_map.py`; a key without a rule lands in `other` with no unit. List the groups a calculation would
  fill so an empty group can say which calculation to run.

## 6. Tests to add

- An offline HTTP test like `tests/test_studio_http_mock.py` (a whole job, bundles checked against an independent
  computation, Output Data validated, cancel, a failure).
- Golden-free contract checks come for free: every bundle you write goes through the same readers as the goldens.
- Live tests under `tests/live/`, marked `live`, for the real solver.
- `tests/test_studio_frontend.py` must know your parameter groups.
