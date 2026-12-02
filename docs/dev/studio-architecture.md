# FEMM Studio internals

For an agent that is about to change `src/femm_agent/studio/`. User-facing description: `docs/studio.md`. This page describes what the code does.

## Files

| File | Role |
|---|---|
| `__init__.py` | CLI (`femm-studio`, `python -m femm_agent --studio`), port selection, `Launcher`, `open_browser`. `--mcp` runs the MCP server only and accepts no other option. |
| `server.py` | `StudioHTTPServer` and `Handler`: security checks, routing, static files, job files, SSE. |
| `app.py` | `Studio`: `validate`, cached `preview`, job queue, the job pipeline `_run`, `public_meta`, `_jsonable`. |
| `offers.py` | Pure. Which experiments a model gets, option checks, `call_spec`, snippet, headline numbers, estimate rows. |
| `geometry.py` | Pure (`femfile` + numpy). `.fem` to faces, labels and boundary polylines. |
| `static/` | `index.html`, `studio.js`, `studio.css`, `favicon.svg`. Plain JS, no build step. |

No file in `studio/` imports `mcp`; `--mcp` imports `femm_agent.server` lazily.

## Process and threads

- One process. `ThreadingHTTPServer` with `daemon_threads = True` gives one thread per connection. `serve_forever` runs on the main thread.
- `Studio.__init__` starts one daemon worker thread, `femm-studio-jobs`. It takes jobs from `Studio.queue` under `qcond`. One job runs at a time. An exception in `_run` marks the job `failed`; the worker survives.
- Preview engine: one FEMM engine in `preview_link`, started on the first uncached preview, reused, replaced when it is not `connected`, closed and dropped when a build raises (one retry). `preview_lock` allows one preview build at a time. The build runs in the HTTP thread.
- Job engine: `_run` calls `engine_factory(job.dir)`, so every job gets a fresh engine, closed in `finally`. `default_engine_factory` picks a free port from `49200 + random(0..700)` and calls `ipc.launch`.
- A preview and a job can run at the same time: they use different engines.
- `submit` calls `preview` first. An uncached parameter set is built on the preview engine, in the HTTP thread, before the job is queued. The offers a job may choose from are the ones in that preview.
- Job states: `queued`, `running`, `done`, `failed`, `cancelled`. Cancel of a queued job removes it. Cancel of a running job sets `cancel_requested` and calls `kill_link` (`link.kill()` if the link has it, else it kills the process and shuts the socket); `_run` checks the flag at each stage and in each progress event.
- Events: `Job.events` list (at most `MAX_EVENTS` = 20000; later events, including `done`, are dropped), guarded by `Job.cond`. `emit` adds `seq` and `t`.
- Memory: `MAX_FINISHED_JOBS` = 20 finished jobs stay in `Studio.jobs`; older ones give 404 but keep their folders. `GET /api/jobs` returns every unfinished job and the 10 newest finished ones.
- `Studio.shutdown` cancels queued jobs, kills the running job's engine and drops the preview engine.

## Job pipeline (`Studio._run`)

Stages, in order: `build`, `solve`, `health`, `field`, then one stage per chosen experiment.
1. `templates.build` on the job engine; `public_meta` strips `path`.
2. `mi_analyze` (timeout `SOLVE_TIMEOUT` = 600 s) and `mi_loadsolution`. If the metadata has `probe_gap_point`, |B| is read there.
3. `diagnostics.run(..., not_applicable=meta.get("health_not_applicable"))`.
4. `experiments.field_snapshot` writes `field_B.png`.
5. Each experiment runs through `offers.run_offer` inside `experiments_core.progress`, which emits `progress` events. An experiment error is stored in `errors` and the job goes on, unless the engine is gone.
6. After the engine closes: `offers.estimate_rows`, `reporting.doubts`, headline numbers, verdicts, `reproduce.py` (from `offers.snippet`), the file listing and `studio_result.json`.

## Preview cache

- Key: first 16 hex characters of SHA-256 over `[template, full params]` (sorted keys). `validate` always runs before the lookup.
- Value: the whole preview reply (`geometry`, `meta`, `offers`, `params`, `hash`). LRU, `PREVIEW_CACHE` = 64 entries, in memory only, guarded by `cache_lock`.
- A cache hit is served without FEMM, even when FEMM is missing. A miss without FEMM gives 503 with the `doctor` report.
- The preview `.fem` and its solution file are deleted after parsing.

## Security model (as implemented)

- Bind: `127.0.0.1` only. Default port 8765; `main` tries ports 8765..8784, then any free port (port 0). `allow_reuse_address = False`; where `socket.SO_EXCLUSIVEADDRUSE` exists (Windows) it is set before bind.
- Timeout: `Handler.timeout` = 30 s per connection. The SSE stream sends a keep-alive comment every 9 s of silence.
- Token: `secrets.token_urlsafe(24)` per launch. Every `/api/` request needs it in `X-Studio-Token` (constant-time compare). `GET` and `HEAD` may use `?token=` instead; other methods may not. The page and static files need no token.
- Host: `Host` must be `127.0.0.1:<port>` or `localhost:<port>` (lower-cased), for every request.
- Origin: if an `Origin` header is present it must be `http://127.0.0.1:<port>` or `http://localhost:<port>`, for every request.
- Fetch metadata: a method other than `GET` / `HEAD` with `Sec-Fetch-Site` of `cross-site` or `same-site` is refused (403).
- Body: POST bodies must have `Content-Type: application/json` (415) and a `Content-Length` up to `MAX_BODY` = 256 KiB (413).
- Response headers on every reply: `Content-Security-Policy` (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-store`.
- Launcher: the browser is pointed at a temporary HTML file (`tempfile.mkstemp`) that redirects to `http://127.0.0.1:<port>/#token=...`. It is removed after 60 s or at shutdown. `studio.js` reads the token from the fragment, keeps it in `sessionStorage` and removes the fragment with `history.replaceState`.
- What the API can do: list and describe templates, validate, preview, submit a job (`template`, `params`, `experiments` as `{id, options}`), cancel, stream events, read job files. Parameters go through `templates.validate`; strings are capped at `MAX_STR_PARAM` = 200 here and `MAX_NAME_LEN` = 100 there. Experiment ids must be in the preview's offers; options go through `offers.clean_options`.
- What it cannot do: no endpoint takes code or a FEMM command; `/api/eval`, `/api/call`, `/api/run`, `/api/script`, `/api/exec` answer 404 (`tests/test_studio.py`).
- Job files (`Handler._file`): job id must match `^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$`; path parts may not be empty, `.`, `..`, or contain `\`, `:` or NUL; the resolved path must be a regular file below the job folder; the suffix must be in `FILE_TYPES` (`.png .gif .csv .json .fem .py`). `Content-Disposition: attachment` is added for `.csv .fem .py .json` when `download` occurs anywhere in the request path or query.
- Static files: only `/`, `/index.html` and `/static/<name>` where `<name>` is a file directly in `static/`. Sub-folders are not served.
- `studio.js` contains no `innerHTML`, `outerHTML`, `insertAdjacentHTML` or `document.write`; its `el()` helper sets text with `textContent`.

## API and events

| Method and path | Handler | Notes |
|---|---|---|
| `GET /api/status` | `Studio.status` | version, `femm`, `work_dir`, queue; `doctor` when FEMM is missing |
| `GET /api/doctor` | `Studio.doctor` | |
| `GET /api/templates` | `template_catalogue` | grouped by family |
| `GET /api/templates/<name>` | `templates.describe` | unknown name: 404 |
| `POST /api/validate` | `app.validate` | validation errors come back as HTTP 200 with `ok: false`, `error.field` |
| `POST /api/preview` | `Studio.preview` | 503 without FEMM and no cache hit |
| `GET /api/jobs` | `Studio.queue_info` | |
| `POST /api/jobs` | `Studio.submit` | `{template, params, experiments}` |
| `GET /api/jobs/<id>` | `Studio.job_view` | `job`, `result`, `position` |
| `POST /api/jobs/<id>/cancel` | `Studio.cancel` | |
| `GET /api/jobs/<id>/events` | `Handler._events` | SSE; `GET` only |
| `GET /api/jobs/<id>/files/<path>` | `Handler._file` | `HEAD` also allowed |

`HEAD` is accepted for the `GET` routes above except `events`. Unknown API paths: 404 for `GET` / `HEAD` / `POST`, 405 for other methods. Non-API paths accept `GET` / `HEAD` only. Replies are `{"ok": true, "result": ...}` or `{"ok": false, "error": {"message", "hint"[, "field"]}}`; `StudioError` carries the status.

SSE: `Content-Type: text/event-stream`, `Connection: close`, first line `retry: 2000`. Each event is `id: <seq>` and `data: <json>`. `Last-Event-ID` resumes after that id. After the job is terminal and all events are sent, the server writes `event: end`. Event `type` values: `queued` (`position`), `stage` (`stage`, `label`, `index`, `count`, `stages`, `chart`), `progress` (`offer` plus the experiment's fields such as `step`, `total`, `solves`, `elapsed_s`, `values`), `health` (`verdict`, `summary`), `experiment_done` (`offer`, `verdict`, `headline`), `experiment_error` (`offer`, `message`, `hint`), `log` (`message`), `done` (`state`, `error`, `verdict`).

## How experiments are offered (`offers.py`)

- `offers(meta, group_bbox)` reads builder metadata keys only. The key-to-offer table is in `docs/dev/adding-a-template.md`.
- `call_spec(offer_id, opts, meta)` returns `(function name, args, kwargs)`. `run_offer` and `call_line` / `snippet` both use it, so the run and the reproduction script cannot differ. `resolve` maps `experiments`, `animation`, `experiments_dqmap`, `experiments_induction` to modules.
- Every experiment function is called with `out_dir=` and `restore_path=` keywords.
- Limits live here: `STEP_LIMIT` 361, `ANIMATION_FRAME_LIMIT` 72, `COGGING_MIN_STEPS` 13, `DQ_SOLVE_LIMIT` 1000, `clean_options` for cross-option checks.
- `_HEADLINES` lists which summary keys become headline numbers per offer. `ESTIMATE_LINKS` and `estimate_rows` compare template estimates with FEM values; only keys with `meta.estimate.tolerance[key]` are graded.
- To add an experiment id: add its offer in `offers()`, a branch in `call_spec`, a `_HEADLINES` entry, and tests.

## What a change requires

| Change in | Run (offline) | Also |
|---|---|---|
| `offers.py` | `tests/test_studio.py`, `tests/test_dqmap.py`, `tests/test_gap_side.py`, `tests/test_grading_and_na.py`, `tests/test_review_findings.py`, `tests/test_packaging.py` | `tests/live/test_live_studio.py`, `tests/live/test_live_efficiency_map.py` (`-m live`) |
| `server.py`, `app.py` | `tests/test_studio.py`, `tests/test_security.py`, `tests/test_review_findings.py` (f9, f10), `tests/test_packaging.py` | `tests/live/test_live_studio.py`, `tests/live/test_live_security.py`; update `docs/studio.md` |
| `geometry.py` | `tests/test_studio.py` (`test_geometry_faces_of_fixture`) | live preview of every template; `scripts/make_gallery.py` imports `studio.geometry` and `studio.offers` |
| `static/` | `tests/test_studio.py` (`test_page_and_static_files`, `test_cli_entry_points`) | open the page by hand: no offline test runs `studio.js` |
| `__init__.py` | `tests/test_studio.py`, `tests/test_review_findings.py` (f10a), `tests/test_packaging.py` | |

`test_f10b_port_cannot_be_hijacked_on_windows` skips on other platforms.

## Pitfalls

- A new route must go through `_api`. Any non-`GET` / `HEAD` method gets the Sec-Fetch and header-token rules without extra code. Read bodies with `_body()`.
- `_json` uses `allow_nan=False`. `public_meta` and the job result pass through `_jsonable` (NaN becomes `null`). The preview's `geometry` and `offers` do not.
- The CSP has no `'unsafe-inline'` and no external origin. Keep scripts in `studio.js` and styles in `studio.css`; `tests/test_studio.py` fails on an `http://` URL (except the SVG namespace) in the page or the static files, and on `https://` in the static files.
- A `Host` without the port, a proxy or another name is refused with 403.
- `submit` blocks the HTTP thread while an uncached preview builds.
- A new estimate key is shown only after an `ESTIMATE_LINKS` entry, and graded only with a template tolerance.
- Files in a job folder with other suffixes are never served or listed.
