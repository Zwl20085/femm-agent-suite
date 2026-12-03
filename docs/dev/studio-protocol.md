# The FEMM Studio data protocol

Schema version **1.2** (`femm_agent.studio.protocol.SCHEMA_VERSION`), bundle format version **1**
(`femm_agent.studio.protocol.bundle.FORMAT_VERSION`). The protocol is an API (`docs/dev/studio-architecture.md`, Rules): any change to
the JSON shapes or the bundle layout bumps the schema version and regenerates the goldens.

A backend hands the GUI two kinds of data:

- **JSON** for everything small and structured: the ModelView of a previewed model, progress events,
  the job result, Output Data. Defined in `src/femm_agent/studio/protocol/schema.py` as frozen dataclasses
  with `to_dict` / `from_dict` / `validate`.
- **Bundles** (`.hpb`) for bulk arrays: the solved field on its mesh and every calculation table. Defined
  in `src/femm_agent/studio/protocol/bundle.py` (Python) and `src/femm_agent/studio/static/js/bundle.js` (browser).
  The browser makes typed-array views straight on the fetched `ArrayBuffer`: no copy, no per-value parse.

## 1. Bundle layout (byte-exact)

All integers little-endian.

| Offset | Size | Content |
|---|---|---|
| 0 | 6 | magic `48 50 42 4E 44 4C` (`HPBNDL`) |
| 6 | 2 | format version, uint16 (= 1) |
| 8 | 4 | header length `H`, uint32, at most 1 MiB (1 048 576) |
| 12 | `H` | header: UTF-8 JSON object |
| 12 + `H` | 0..7 | zero bytes up to the next multiple of 8: `data_start` |
| `data_start` | `D` | the arrays, in header order |

The file is exactly `data_start + D` bytes, `D` being the header's `data_bytes`.

**Header** keys, exactly these (no others):

| Key | Type | Meaning |
|---|---|---|
| `schema_version` | string `"MAJOR.MINOR"` | a reader accepts its own major version |
| `kind` | string `[a-z][a-z0-9_]{0,31}` | `field` or `table` (section 2) |
| `meta` | object | kind-specific metadata (JSON, finite numbers only) |
| `arrays` | list (at most 256) | one entry per array, in data order |
| `data_bytes` | int | `D` |

**Array entry** keys, exactly these:

| Key | Type | Meaning |
|---|---|---|
| `name` | string `[A-Za-z_][A-Za-z0-9_.]{0,63}`, unique | |
| `dtype` | one of `float32 float64 int8 uint8 int16 uint16 int32 uint32` | little-endian; exactly the JS typed-array types |
| `shape` | list of 1 to 4 non-negative ints | C order |
| `offset` | int | from `data_start` |
| `nbytes` | int | `prod(shape) * itemsize` |
| `unit` | string | e.g. `T`, `Wb/m`, empty if none |
| `quantity` | string | e.g. `magnetic flux density` |

**Canonical layout.** The first array is at offset 0; each next array starts at the first multiple of 8
at or after the end of the previous one; `data_bytes` is the end of the last array rounded up to 8.
Every padding byte (after the header and after each array) is zero. So every array starts on an 8-byte
boundary of the file (any typed-array view is aligned), arrays cannot overlap, there is no hidden
data, and two writers produce the same bytes for the same content (the goldens rely on that).

**What a reader refuses** (both readers, `tests/test_studio_bundle.py` and `tests/js/bundle.test.js`): a short
file, a wrong magic or version, a header longer than 1 MiB or running past the file, a header that is
not UTF-8 or not JSON, `NaN`/`Infinity` or a repeated key in the header, missing or extra keys, an
incompatible schema major version, a bad kind, a non-object `meta`, non-zero padding, a file size that
does not match `data_start + data_bytes`, an unknown or big-endian dtype, a bad shape, an `nbytes` that
does not match the shape, any offset other than the canonical one, an array running past `data_bytes`.
Nothing is unpickled or evaluated. The writer refuses big-endian and other dtypes (int64, float16, bool,
complex, object) rather than converting them silently.

### Worked example: `tests/goldens/table_small.hpb` (608 bytes)

```
00000000  48 50 42 4e 44 4c 01 00 ef 01 00 00              HPBNDL, version 1, H = 0x1ef = 495
0000000c  {"arrays":[{"dtype":"float64","name":"data","nbytes":96,"offset":0,"quantity":"table",
          "shape":[4,3],"unit":""}],"data_bytes":96,"kind":"table","meta":{"columns":[{"name":
          "angle_deg","quantity":"rotor angle","unit":"deg"},{"name":"torque_Nm","quantity":"torque",
          "unit":"N*m"},{"name":"flag","quantity":"","unit":""}],"name":"cogging","source":"golden",
          "synthetic":true,"text_columns":{"flag":{"categories":["text"],"codes":[-1,-1,0,-1]}},
          "title":"Cogging torque (golden)"},"schema_version":"1.2"}
000001fb  00 00 00 00 00                                   padding: 12 + 495 = 507 -> 512
00000200  00 00 00 00 00 00 00 00  00 00 00 00 00 00 e0 3f  data[0,0] = 0.0, data[0,1] = 0.5
00000210  00 00 00 00 00 00 f0 3f  ...                      data[0,2] = 1.0, then rows 1..3
00000260                                                   end: 512 + 96 = 608
```

(The header JSON is one line in the file, keys sorted, no spaces; it is wrapped here.) Decoded: `data` =
`[[0, 0.5, 1], [7.5, -0.25, NaN], [15, 0.125, NaN], [22.5, 1/1024, 2]]`; row 1's `flag` held nothing, row 2's
held the text `"text"`, which `meta.text_columns` keeps (section 2). In the browser:

```js
import { decodeBundle, tableText } from "/static/js/bundle.js";
const buf = await (await fetch(`/api/jobs/${id}/tables/cogging`, { headers: { "X-Studio-Token": token } })).arrayBuffer();
const t = decodeBundle(buf);           // validates, then views on buf
const data = t.arrays.data.data;       // Float64Array of 12, row-major [4, 3]
const cols = t.meta.columns;           // [{name, unit, quantity}, ...]
const text = tableText(t);             // {2: [null, null, "text", null]}: text cells by column index (1.2)
```

## 2. Bundle kinds

### `field`: one solved field on a triangle mesh (`protocol/fields.py`)

| Array | dtype | shape | unit | |
|---|---|---|---|---|
| `nodes` | float32 | [n, 2] | model length unit (`meta.length_unit`) | x, y |
| `triangles` | uint32 | [m, 3] | | 0-based node indices, counter-clockwise (mock; FEMM as written) |
| `A` | float32 | [n] | Wb/m | nodal vector potential, for flux lines; **optional** |
| `B` | float32 | [m, 2] | T | element-constant flux density Bx, By |
| `block` | int32 | [m] | | index into `meta.blocks`, -1 for none |

`meta` is a `FieldSetMeta`: `length_unit`, `problem_type` (`planar` / `axisymmetric`), `n_nodes`,
`n_elements`, `blocks` (`[{index, material, class, circuit, group, turns}]`, `class` one of `steel magnet
copper air nomesh unassigned`), `B_max_T`, `B_p99_T` (of |B| over elements), `source` (where the numbers
come from), `synthetic`, `depth` + `depth_unit` (planar), `frequency_Hz`, `field_part` (`real` for
time-harmonic solutions), `absent` (`{array: reason}` for every optional array left out) and `notes`.
**Absent means absent**: an array that was not computed is left out with its reason, never zero-filled.

Written once per job into the job folder as `field.hpb`.

### `table`: one calculation table

One array `data`, float64 [rows, cols], every row (the JSON job result keeps a copy decimated to at most
400 rows; the bundle is not capped). A cell that held no finite number is NaN. `meta` = `{name, title,
columns: [{name, unit, quantity}], source, synthetic}`, plus since 1.2 the text cells. Written as
`tables/<calculation>.hpb`. The values of a column are in the `unit` its column entry states: a backend that
states another unit than its solver returns converts the rows (`JobSession.table_rows`); femm5 states the
efficiency map's `efficiency` in `%` with `quantity` `efficiency` (femm_agent returns a fraction), in the bundle,
the job result's rows and the progress values alike.

**Text cells** (schema 1.2, `protocol/fields.py` `text_columns`). Some tables have text columns: the dq map's
`kind` (`grid`, `symmetry check`), the efficiency map's `region` (`MTPA`, `FW`, `MTPV`), the mock torque sweep's
`region`. Their cells stay NaN in `data`, and `meta.text_columns` keeps them, one entry per column with at least
one text cell:

```
"text_columns": {"<column name>": {"categories": ["<text>", ...], "codes": [<int per row>]}}
```

- `categories`: the distinct texts of that column in order of first appearance, JSON strings, no repeats (the
  writer keeps texts of at most 200 characters).
- `codes`: exactly one integer per row of `data`: the index of the row's text in `categories`, or `-1` when the
  cell holds no text (a number, which is then in `data`, or nothing).
- A row with a code `>= 0` has NaN in `data` in that column: a cell holds a text or a number, never both.
- The name is one of `meta.columns`; an entry has exactly the keys `categories` and `codes`.
- When the text cells would take more than 512 KiB of JSON (half the header cap) or one text is longer than 200
  characters, `text_columns` is left out and `meta.text_columns_absent` says why (absent means absent).

Both readers check all of this (`fields.check_text_columns` in `read_table`, `bundle.tableText` in the browser;
`tests/test_studio_schema_12.py`, `tests/js/bundle.test.js`). Codes and categories, not a list of texts per row: a map
of a few hundred rows with two or three distinct texts costs 2 or 3 bytes per row (`0,` or `-1,`) instead of 7 to 17. The page draws a
dq map from its `kind = grid` rows only and names the rows it left out; it shows an efficiency-map cell's
`region` on hover; Tables and the CSV export show the texts.

## 3. JSON objects (`protocol/schema.py`)

| Object | Where it appears | Key fields |
|---|---|---|
| `ModelView` | `POST /api/preview` -> `result.model_view` | `backend`, `synthetic`, `template`, `params`, `geometry` (`faces` [{pts, class, label, area, material, circuit, polarity}] largest first, `labels` [{index, x, y, material, class, group, circuit, turns, direction, polarity}], `boundaries` [{pts, boundary}], `units`, `problem_type`, `bbox`), `materials` [{name, class, properties [Quantity]}], `excitations` {`circuits` [{name, kind, current_A, phase, turns, labels}], `phases`, `winding` [Quantity]}, `operating_point` [Quantity], `calculations` [{id, title, description, default, options [CalcOption], chart}], `meta`, `notes`, `schema_version`; since 1.2 `air_gap` (AirGap) when the backend knows it |
| `AirGap` | ModelView, JobResult (1.2) | `unit` (the geometry's `units` string, e.g. `millimeters`), `inner` < `outer` (the radii about the origin that bound the gap), `probe` (inside the gap: the radius a gap probe defaults to), `source` (where the backend took them from); the key is left out when unknown, never `null` |
| `Quantity` | inside ModelView | `key`, `label`, `value` (number, text, bool), `unit` |
| `CalcOption` | inside a calculation | `name`, `label`, `type` (`int float bool choice`), `default`, `unit`, `min`, `max`, `choices`, `hint`, plus backend extras kept as is (e.g. `min_rule`) |
| `ProgressEvent` | SSE `data:` lines | `type` (`queued stage progress health experiment_done experiment_error log done`), `seq`, `t`, then per type: `stage label index count`, `offer step total`, `message`, `state` (+ event-specific extras such as `values`); since 1.1 a progress event with `values` carries `units` {value key: unit} (the unit of the same column in the table bundle, `""` when the backend states none) |
| `JobResult` | `GET /api/jobs/<id>` -> `result` | `job`, `backend`, `synthetic`, `template`, `state`, `verdict` (`PASS CHECK FAIL INFO`), `headline` [{label, value, unit, verdict, source}], `files` [{path, bytes, kind}] (relative, inside the job folder), `errors` (`{key: message or {message, hint}}`: a calculation id, `field`, ...; a failed job's own error under `job`), `field_bundle`, `tables` {calc: {path, rows, cols, bytes, title, columns}}, `output_data`, `schema_version`, since 1.2 `air_gap` (of the job's own model); page detail (experiments, health, estimates, doubts, ...) alongside |
| `OutputData` | `GET /api/jobs/<id>/output` | `job`, `backend`, `synthetic`, `groups` [{id, title, rows [{key, label, value, unit, source, verdict, note, formula}]}], `empty_groups` [{id, title, calculations [{id, title}]}] |

**Output Data** groups, in this order, only those with rows: `operating_point` (Operating point /
drive), `torque`, `flux_voltage` (Flux linkage and voltages), `inductance`, `losses` (Losses and
efficiency), `flux_density`, `winding`, `materials`, `mesh_solver` (Mesh and solver), `other`. A row
holds a value the backend produced; a value that was not computed is not sent (the schema refuses
`null`).

Schema 1.2 (compatible: a 1.2 reader reads 1.0 and 1.1 documents, a 1.1 reader ignores the new keys): the table
bundle's `meta.text_columns` / `text_columns_absent` (section 2), `ModelView.air_gap` and `JobResult.air_gap`
(`AirGap` above). Both backends take the gap from the builder's `radii_mm` (`backends/air_gap.py`): rotor inside,
from the largest drawn radius below `bore` to `bore`; rotor outside (`air_gap_rotor_side` `outer`), from `bore`
to the smallest drawn radius above it; the air-gap element and sliding radii lie inside the gap and do not bound
it; `probe` is the builder's `probe_gap_radius_mm`, else the middle. A model without `radii_mm` (C-core,
inductor, transformer, solenoid) gets none. The viewport's arc probe defaults to `air_gap.probe`.

Schema 1.1 (compatible: a 1.1 reader reads 1.0 documents, a 1.0 reader ignores the new keys):

- `source` is one of `solve` (read from the solved model: circuit properties, block integrals, field
  statistics, health facts), `calculation:<id>` (a calculation's summary or an option of the run),
  `estimate` (an analytic estimate), `model` (template or model metadata), `mesh`, or `derived` (computed
  from other rows; then `formula` is required and states it, e.g. `R = V / I (magnetostatic solve, I != 0)`).
  `OutputRow.from_dict` enforces both for documents that declare 1.1 or later.
- `note` (optional) says how a value was obtained or what it assumes (the engine call, a display factor
  such as `summary value Ld_H x 1000`, "active length only").
- `unit` is one of `backends.output_rules.UNITS` (`"" % A A/mm^2 V V/(rad/s) Wb H mH ohm W kW J N*m N T Hz
  rpm deg s mm mm^2 in m`); `build_output_data` refuses any other. `""` is dimensionless or text.
- `empty_groups` lists every group without rows in this job (except `other`) with the offered calculations,
  not run in this job, whose rules would fill it (empty list: none would), so the page can say "run
  Back-EMF to get this" instead of showing a blank.

How the backends fill it (`backends/output_rules.py`): a calculation summary is flattened to leaves (`a.b`,
`a[0]`, `a[0].order`) and each leaf goes through an explicit rule list per calculation
(`backends/femm5/calc_map.py`, `backends/mock_output.py`): a `Row` (group, label, unit, display factor,
note) or a `Skip` with its reason (a local file path, a value used in a sibling row's label). A leaf
without a rule lands in `other` with its raw key as label and **no unit** (not guessed from the key).
`tests/test_studio_output_map.py` maps the summaries a real FEMM 5 job returned for every calculation of every
femm_agent template (`tests/fixtures/femm5_calc_summaries.json`, recorded with
`tests/tools/record_femm5_summaries.py`) and fails when a key is dropped or lands in `other` unlisted.

## 4. HTTP routes

All `/api/` routes go through the same guard (127.0.0.1, `Host`, `Origin`, `Sec-Fetch-Site`,
token in `X-Studio-Token`, `GET` may use `?token=`). JSON replies are `{"ok": true, "result": ...}` or
`{"ok": false, "error": {"message", "hint"[, "field"]}}` with `Cache-Control: no-store`.

| Method and path | Reply |
|---|---|
| `GET /api/status` | version, `schema_version`, `available`, `backend` {name, label, synthetic}, work dir, queue; `doctor` when unavailable |
| `GET /api/doctor` | the backend's diagnosis |
| `GET /api/backend` | capabilities: name, label, synthetic, schema / bundle versions, physics, field arrays, output groups, `available` |
| `GET /api/backends` | `{active, registered}` |
| `GET /api/templates`, `GET /api/templates/<name>` | catalogue; parameter schema (404 for an unknown name) |
| `POST /api/validate` | `{params}` or a field error (HTTP 200; 503 if the backend is unavailable) |
| `POST /api/preview` | geometry, meta, offers, **`model_view`**, hash, cached |
| `GET /api/jobs`, `POST /api/jobs` | queue; submit `{template, params, experiments: [{id, options}]}` |
| `GET /api/jobs/<id>` | `{job, result, position}` |
| `POST /api/jobs/<id>/cancel` | |
| `GET /api/jobs/<id>/events` | SSE |
| `GET /api/jobs/<id>/field` | **field bundle**, `application/octet-stream` (409 before the field stage) |
| `GET /api/jobs/<id>/tables` | `{calc: {path, rows, cols, bytes, title, columns}}` (409 while running) |
| `GET /api/jobs/<id>/tables/<calc>` | **table bundle** (`<calc>` matches `[A-Za-z0-9_]{1,64}` and must be in the job's result) |
| `GET /api/jobs/<id>/output` | **OutputData** (409 while running) |
| `GET /api/jobs/<b>/compare/<a>` | job B against job A |
| `GET /api/jobs/<id>/files/<path>` | a job file (`.png .gif .csv .json .fem .py .hpb`) |

Bundles are streamed from disk in 1 MiB writes with `Content-Length`. A finished job's bundles never
change: they carry a strong `ETag` and `Cache-Control: private, no-cache`, and `If-None-Match` with that
tag answers `304` without a body. While the job runs the field bundle is served with `no-store` and no
ETag. `HEAD` works on every `GET` route but `events`.

**Compression: none.** Measured below: on loopback the raw bundle arrives faster than a gzip'd one
plus its decompression, even when the gzip is made once ahead of time.

## 5. Measured transport numbers

`.venv\Scripts\python -m pytest -m timing -s tests/test_studio_timing.py`, run on 2026-12-02 on the
development machine (Windows 11 Pro 26200, Python 3.14.3, numpy 2.5.5, Node 18.19.0), medians of 7 runs
(3 for JSON), mock field of 101 376 elements / 51 216 nodes:

| What | Bundle | JSON of the same arrays |
|---|---|---|
| bytes | 3 051 768 | 9 507 857 |
| encode (Python) | 3.2 ms | 256 ms |
| decode, Python (header checks + zero-copy views) | 0.13 ms (0.42 ms with the field checks of `read_field`) | 197 ms (`json.loads`) |
| decode, JS in node (`decodeBundle`) | 0.17 ms | 97 ms (`JSON.parse`) |
| server time to last byte, loopback, `GET /api/jobs/<id>/field` | 6.7 ms | |

gzip (Python `gzip`, the same bundle): level 1 = 1 979 777 bytes, compress 21 ms, loopback TTLB 4.7 ms +
gunzip 7.4 ms = 12.1 ms; level 6 = 1 334 399 bytes, compress 48 ms, TTLB 3.6 ms + gunzip 7.0 ms =
10.6 ms; both slower than 6.7 ms raw, before counting the compression itself.

FEMM 5 `.ans` -> bundle (`backends/femm5/field.py`): 0.64 s for 101 376 elements (0.60 s parsing the
5.4 MB `.ans` with `femm_agent.femfile`, 4 ms writing the bundle), measured on a solution file written
in the `.ans` layout from the mock mesh (FEMM 5 was not installed on the machine, so this is the parse
and write cost of the adapter, not a FEMM-written file).

## 6. Writing a backend

The checklist, with what each page feature needs from a backend, is `docs/dev/studio-adding-a-backend.md`; the
interface itself:

A backend is a subclass of `femm_agent.studio.backends.base.Backend` registered by name
(`femm_agent.studio.backends.register("mysolver", factory)`, or an entry in `REGISTRY`); `femm-studio --backend
mysolver` then uses it. It must not import HTTP code (`server`, `app`, the package `__init__` that is the CLI); it may import `protocol`.

```python
class Backend(abc.ABC):
    name: str; label: str; synthetic: bool
    def available(self) -> bool
    def doctor(self) -> dict                                   # {"checks": [{name, status, detail, fix}], ...}
    def unavailable_hint(self) -> str
    def capabilities(self) -> dict
    def catalogue(self) -> dict                                # {"families": [{"family", "templates": [...]}]}
    def describe(self, template: str) -> dict                  # parameter schema; BackendInputError(status=404)
    def validate(self, template, params) -> dict               # full params; BackendInputError(field=...)
    def params_used(self, template: str, params: dict) -> list[dict]
    def preview(self, template: str, params: dict, work_dir: Path) -> dict
        # {"family", "geometry" (page geometry), "meta", "offers" (calculation dicts), "model_view" (ModelView dict)}
    def clean_options(self, offer: dict, options) -> dict      # base.check_options does the generic part
    def open_job(self, job_dir: Path, template: str, params: dict, meta: dict) -> JobSession
    def compare_outputs(self, a: dict, b: dict, rtol: float = 0.02) -> dict
    def shutdown(self) -> None

class JobSession(abc.ABC):
    job_dir: Path
    connected: bool                                            # property
    def context(self)                                          # context manager around the job (default none)
    def start(self) -> None                                    # start the solver (may block)
    def build(self) -> dict                                    # public model metadata
    def solve(self) -> dict                                    # {"solve_s", "probe"[, "facts"]} (facts -> result.solve_facts)
    def health(self) -> dict                                   # {"checks" (with verdict), "summary" {verdict}, "facts"}
    def field(self) -> dict                                    # writes field.hpb; {"bundle", "png", "B_max_T", "B_p99_T", "elements", "nodes", "absent"[, "regions"]}
    def run_calculation(self, calc_id, options, progress) -> dict   # {"columns", "rows", "summary", "health_summary", ...}
    def headline(self, calc_id, raw) -> list[dict]
    def table_columns(self, calc_id, columns) -> list[Column]
    def table_rows(self, calc_id, columns, rows) -> list[list]  # rows in the units table_columns states (default: as is)
    def finalize(self, res, raw_results, chosen, state) -> dict      # {"estimates", "doubts", "snippet", "verdicts"}
    def output_data(self, job_id, res) -> OutputData
    def hint_for(self, error) -> str | None
    def close(self) -> None
    def kill(self) -> None                                     # from any thread; a blocked call must fail promptly
```

Errors: `BackendInputError` (bad input, 400 or 404, with `hint` and `field`), `BackendUnavailable` (503
with a doctor report), `BackendFailure` (500). The app calls a session in this order: `start`, `build`,
`solve`, `health`, `field`, `run_calculation` per chosen calculation (calling `progress` once per step
with at least `step` and `total`), `close` (always), then `finalize` and `output_data`. Write the field
with `protocol.fields.write_field` (it validates shapes, dtypes, index ranges and the `absent` rule);
the app writes the table bundles from `run_calculation`'s `columns` / `rows` and `table_columns`.

The two backends in this repository are the worked examples: `backends/mock.py` with `backends/mock_model.py`
(no solver, everything synthetic) and `backends/femm5/` (FEMM 5 through femm_agent, imported lazily).

### What the FEMM 5 adapter can and cannot put in the field bundle

From `femm_agent.femfile` (`docs/femm5-facts.md`, "Solution files"):

- planar magnetics: nodes, triangles, block-label index per element, nodal A (real part for
  time-harmonic), and B as the curl of that A, which the facts record as matching `mo_getallb` to print
  precision; all from the `.ans`;
- axisymmetric magnetics: B from the live engine's `mo_getallb` (element order = `.ans` order, per the
  facts); **A is left out** (`absent`), because what FEMM 5 writes for A in an axisymmetric `.ans` (A or
  r A) has not been measured;
- electrostatics, heat flow, current flow: no field bundle (refused with a message).
- The air-gap element band is not part of FEMM's element table, so it is empty in the bundle.

### FEMM facts this adapter relies on

What the Output Data of a FEMM 5 job reads after the base solve (`backends/femm5/solve_facts.py`) and what
it derives. Facts from `docs/femm5-facts.md` (FEMM 5.0 build 06Oct2026) are marked
**[facts]**; facts observed here are marked **[observed]** with how.

- `mo_getcircuitproperties(name)` returns current, voltage drop and flux linkage; the flux linkage includes
  turns and depth **[facts]**; time-harmonic values are peak phasors **[facts]** (the sheet then shows
  magnitudes, labelled "peak phasor amplitude", and derives no resistance or copper loss).
- On a magnetostatic solve V / I is the circuit's DC resistance and block integral 4 over all blocks equals
  the sum of I^2 R over the circuits **[facts]** (sector table: 0.0229885 ohm, 3.44828 W). **[observed]**
  2026-12-02, build 06Oct2026, `tests/live/test_live_studio_output.py::test_ccore_resistance_and_copper_loss`:
  ccore at 2 A, R = 0.0957854 ohm, sum I^2 R = 0.3831417624521073 W, block integral 4 =
  0.38314176245210685 W. Rows: `derived.circuit.<c>.R_dc` (formula `R = V / I`), `derived.circuit.<c>.P_cu`,
  `derived.P_cu_total`, `solve.resistive_loss_W`. A circuit with I = 0 gets no resistance row. These are
  the 2D conductors (active length only): no end turns.
- Rotor torque at the built position: `mo_gapintegral(<air-gap element>, 0)` (torque on the element's inner
  side, minus it for a rotor outside) on models with an air-gap element, else the weighted stress tensor
  (block integral 22) on the torque / rotor groups **[facts]**. **[observed]** 2026-12-02, same test file:
  equal to all 9 printed digits to the first (angle 0, zero current) row of the cogging table (spm, rotate
  route: -0.00505762117 N*m; ipm, air-gap element: -0.000253372107 N*m).
- Flux linkage cross-check **[observed]** (same date and file): the sheet's `mo_getcircuitproperties` flux
  linkage against `L sum N_l / S_l int A dS` over the coil blocks of the field bundle agrees to 3.1e-9 of
  the largest |psi| (spm, ipm).
- Stored energy and coenergy are block integrals 2 and 17 over all blocks **[facts]** (read by the health
  check, magnetostatic only). On a model with an air-gap element the band is not meshed; whether its energy
  is included has not been measured, so the rows say "all blocks".
- |B| per region class: computed in numpy from the field bundle (`backends/region_stats.py`): peak, 99th
  percentile and area-weighted mean over the elements of the stator steel, rotor steel (blocks in the
  rotating groups), magnets and coil copper; stator teeth and yoke are one block in these templates and are
  not separated. **[observed]** the bundle |B| max against `mo_getallb`: relative difference 2.2e-9 (spm),
  1.7e-8 (ipm).
- Not read (no recorded or observed fact): iron loss at the base solve, slot fill of the templates (the
  efficiency map's fill factor is an option, shown as such), stator tooth vs yoke flux density.
