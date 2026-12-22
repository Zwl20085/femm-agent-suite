"""The app without HTTP: catalogue, validation, cached previews, the job queue and the job pipeline,
for any :class:`~femm_agent.studio.backends.base.Backend`.

Jobs run one at a time in a worker thread; every job writes into its own folder
``<work_dir>/jobs/<id>/`` and the HTTP layer serves files from that folder only. Nothing here imports a
solver: everything solver-specific is behind the backend (``backends/``).
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from .jsonutil import jsonable as _jsonable
from .jsonutil import public_meta
from .backends.base import (Backend, BackendFailure, BackendInputError, BackendUnavailable, JobSession,
                            verdict_of_check)
from .protocol import schema
from .protocol.fields import write_table

MAX_EVENTS = 20000             # progress and log events beyond it are dropped; stage, result and done events never
_DROPPABLE = ("progress", "log")
# finished jobs kept in memory (result and event history); older ones are dropped from the queue view,
# their output folders stay on disk. /api/jobs lists the 10 most recent finished jobs.
MAX_FINISHED_JOBS = 20
MAX_STR_PARAM = 200
PREVIEW_CACHE = 64
SOLVE_TIMEOUT = 600.0
JSON_TABLE_ROWS = 400          # rows of a calculation table kept in the JSON result; the bundle has all
FIELD_BUNDLE = "field.hpb"
OUTPUT_DATA = "output_data.json"
LISTED = (".csv", ".json", ".png", ".gif", ".fem", ".py", ".hpb")


class StudioError(Exception):
    """An error the page shows: message, next-action hint, optional form field and HTTP status."""

    def __init__(self, message: str, hint: str | None = None, field: str | None = None, status: int = 400,
                 extra: dict | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.field = field
        self.status = status
        self.extra = extra or {}

    def payload(self) -> dict:
        err = {"message": self.message, "hint": self.hint}
        if self.field:
            err["field"] = self.field
        return {"ok": False, "error": err, **self.extra}


class Cancelled(Exception):
    pass


def _input_error(e: BackendInputError) -> StudioError:
    return StudioError(e.message, e.hint, field=e.field, status=e.status)


def param_hash(backend: str, template: str, full: dict) -> str:
    return hashlib.sha256(json.dumps([backend, template, full], sort_keys=True, default=str).encode()).hexdigest()[:16]


def _same(a: Any, b: Any) -> bool:
    from .backends.base import same_value

    return same_value(a, b)


# ============================================================================= jobs

class Job:
    def __init__(self, studio: "Studio", template: str, params: dict, chosen: list[tuple[str, dict]], meta_hint: dict,
                 charts: dict[str, dict] | None = None):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.template = template
        self.params = params
        self.chosen = chosen
        self.meta_hint = meta_hint
        # each chosen calculation's chart spec, so the page draws a job's curve from the job itself
        self.charts = charts or {}
        self.air_gap: dict | None = None        # the ModelView's air gap of this job's model (schema 1.2), if known
        self.state = "queued"
        self.created = time.time()
        self.started: float | None = None
        self.finished: float | None = None
        self.dir = studio.jobs_dir / self.id
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.result: dict | None = None
        self.error: dict | None = None
        self.cancel_requested = False
        self.session: JobSession | None = None
        self.stage = None

    def emit(self, ev: dict) -> None:
        with self.cond:
            # seq and t are the app's: a backend's event cannot override them
            ev = {**_jsonable(ev), "seq": len(self.events), "t": round(time.time() - self.created, 3)}
            if len(self.events) < MAX_EVENTS or ev.get("type") not in _DROPPABLE:
                self.events.append(ev)
            self.cond.notify_all()

    def finish(self, state: str, error: dict | None = None, **ev: Any) -> None:
        """Make the job terminal and add its ``done`` event in one step: a stream that sees the terminal state
        always finds the event too (it ends as soon as the job is terminal and every event is sent)."""
        with self.cond:
            self.error = error
            self.stage = None
            self.finished = time.time()
            self.state = state
            self.emit({"type": "done", "state": state, "error": error, **ev})

    @property
    def terminal(self) -> bool:
        return self.state in ("done", "failed", "cancelled")

    def info(self) -> dict:
        return {"id": self.id, "template": self.template, "state": self.state, "stage": self.stage,
                "experiments": [o for o, _ in self.chosen], "created": self.created, "started": self.started,
                "finished": self.finished, "error": self.error, "charts": self.charts,
                "elapsed_s": round((self.finished or time.time()) - (self.started or self.created), 2)}


def kill_session(session: JobSession | None) -> None:
    if session is None:
        return
    try:
        session.kill()
    except Exception:
        pass


class Studio:
    """Everything the HTTP layer calls. ``backend`` is any Backend; without one the FEMM 5 backend is
    made from ``engine_factory`` / ``femm_available`` (both injectable for tests)."""

    def __init__(self, work_dir: str | Path, backend: Backend | None = None,
                 engine_factory: Callable[[str], Any] | None = None, femm_available: Callable[[], bool] | None = None,
                 solve_timeout: float = SOLVE_TIMEOUT, dark_images: bool = True):
        if backend is None:
            from .backends.femm5 import Femm5Backend

            backend = Femm5Backend(engine_factory=engine_factory, femm_available=femm_available,
                                   solve_timeout=solve_timeout, dark_images=dark_images)
        self.backend = backend
        self.work_dir = Path(work_dir).resolve()
        self.jobs_dir = self.work_dir / "jobs"
        self.preview_dir = self.work_dir / "preview"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, Job] = collections.OrderedDict()
        self.queue: collections.deque[Job] = collections.deque()
        self.qcond = threading.Condition()
        self.preview_lock = threading.Lock()          # one preview build at a time
        self.cache_lock = threading.Lock()            # every read and write of preview_cache
        self.preview_cache: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.current: Job | None = None
        self._stop = False
        self.worker = threading.Thread(target=self._work, name="femm-studio-jobs", daemon=True)
        self.worker.start()

    # dark image twins are a backend option (FEMM plots); kept here so a test or caller can switch them
    @property
    def dark_images(self) -> bool:
        return bool(getattr(self.backend, "dark_images", False))

    @dark_images.setter
    def dark_images(self, value: bool) -> None:
        if hasattr(self.backend, "dark_images"):
            self.backend.dark_images = bool(value)

    # ------------------------------------------------------------------ status
    def backend_available(self) -> bool:
        try:
            return bool(self.backend.available())
        except Exception:
            return False

    def doctor(self) -> dict:
        return self.backend.doctor()

    def capabilities(self) -> dict:
        return {**self.backend.capabilities(), "available": self.backend_available()}

    def status(self) -> dict:
        ok = self.backend_available()
        out = {"version": __version__, "schema_version": schema.SCHEMA_VERSION, "available": ok,
               "backend": {"name": self.backend.name, "label": self.backend.label, "synthetic": self.backend.synthetic},
               "work_dir": str(self.work_dir), "queue": self.queue_info()}
        if not ok:
            out["doctor"] = self.doctor()
        return out

    def _need_backend(self) -> None:
        if not self.backend_available():
            raise StudioError(f"{self.backend.label} is not available",
                              self.backend.unavailable_hint(), status=503,
                              extra={"doctor": self.doctor()})

    # ------------------------------------------------------------------ templates
    def catalogue(self) -> dict:
        return self.backend.catalogue()

    def describe(self, name: str) -> dict:
        try:
            return self.backend.describe(name)
        except BackendInputError as e:
            raise _input_error(e) from None

    def validate(self, template: Any, params: Any) -> dict:
        if not isinstance(template, str):
            raise StudioError("template must be a name", "Pick a template from the list.")
        if params is not None and not isinstance(params, dict):
            raise StudioError("params must be an object", "Send {name: value}.")
        for k, v in (params or {}).items():
            if isinstance(v, str) and len(v) > MAX_STR_PARAM:
                raise StudioError(f"{k} is longer than {MAX_STR_PARAM} characters", "Use a library name.", field=k)
        try:
            return self.backend.validate(template, params or {})
        except BackendInputError as e:
            raise StudioError(e.message, e.hint, field=e.field) from None
        except BackendUnavailable as e:
            raise StudioError(e.message, e.hint, status=503, extra={"doctor": e.doctor}) from None

    # ------------------------------------------------------------------ preview
    def _cache_get(self, key: str) -> dict | None:
        """Cached preview or None; the LRU order is updated under the cache lock (a hit can no longer
        be evicted between the lookup and move_to_end by a preview finishing in another thread)."""
        with self.cache_lock:
            hit = self.preview_cache.get(key)
            if hit is not None:
                self.preview_cache.move_to_end(key)
            return hit

    def _cache_put(self, key: str, value: dict) -> None:
        with self.cache_lock:
            self.preview_cache[key] = value
            self.preview_cache.move_to_end(key)
            while len(self.preview_cache) > PREVIEW_CACHE:
                self.preview_cache.popitem(last=False)

    def preview(self, template: Any, params: Any) -> dict:
        full = self.validate(template, params)
        key = param_hash(self.backend.name, template, full)
        hit = self._cache_get(key)
        if hit is not None:
            return {**hit, "cached": True}
        self._need_backend()
        with self.preview_lock:
            hit = self._cache_get(key)
            if hit is not None:
                return {**hit, "cached": True}
            t0 = time.time()
            try:
                pv = self.backend.preview(template, full, self.preview_dir)
            except BackendInputError as e:
                raise _input_error(e) from None
            except BackendUnavailable as e:
                raise StudioError(e.message, e.hint, status=503, extra={"doctor": e.doctor}) from None
            except BackendFailure as e:
                raise StudioError(e.message, e.hint, status=500) from None
            out = {"template": template, "family": pv.get("family"), "params": full, "hash": key,
                   "backend": self.backend.name, "synthetic": self.backend.synthetic,
                   "geometry": pv["geometry"], "meta": public_meta(pv["meta"]), "offers": pv["offers"],
                   "model_view": pv["model_view"], "build_s": round(time.time() - t0, 3)}
            self._cache_put(key, out)
            return {**out, "cached": False}

    # ------------------------------------------------------------------ jobs
    def submit(self, template: Any, params: Any, experiments: Any) -> dict:
        full = self.validate(template, params)
        self._need_backend()
        if experiments is None:
            experiments = []
        if not isinstance(experiments, list):
            raise StudioError("experiments must be a list of {id, options}", "Select experiments in the run panel.")
        pv = self.preview(template, full)          # cached: gives the metadata the offers come from
        avail = {o["id"]: o for o in pv["offers"]}
        chosen: list[tuple[str, dict]] = []
        for item in experiments:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise StudioError("each experiment is {id, options}", "Select experiments in the run panel.")
            oid = item["id"]
            if oid not in avail:
                raise StudioError(f"experiment {oid!r} is not offered for this model",
                                  f"Offered: {sorted(avail)}.", field=oid)
            if any(oid == c for c, _ in chosen):
                raise StudioError(f"experiment {oid!r} selected twice", "Select each experiment once.", field=oid)
            try:
                chosen.append((oid, self.backend.clean_options(avail[oid], item.get("options"))))
            except BackendInputError as e:
                raise StudioError(e.message, e.hint, field=f"{oid}.{e.field}" if e.field else oid) from None
        charts = {oid: {**(avail[oid].get("chart") or {}), "title": avail[oid]["title"]} for oid, _ in chosen}
        job = Job(self, template, full, chosen, pv["meta"], charts)
        job.air_gap = (pv.get("model_view") or {}).get("air_gap")
        job.dir.mkdir(parents=True, exist_ok=True)
        with self.qcond:
            # before the worker can take the job, so "queued" is always its first event
            job.emit({"type": "queued", "position": len(self.queue) + 1})
            self.jobs[job.id] = job
            self.queue.append(job)
            self.qcond.notify_all()
        return {"job": job.info(), "queue": self.queue_info()}

    def _position(self, job: Job) -> int:
        with self.qcond:
            return list(self.queue).index(job) + 1 if job in self.queue else 0

    def queue_info(self) -> list[dict]:
        with self.qcond:
            items = [j for j in self.jobs.values() if not j.terminal]
            items += [j for j in list(self.jobs.values())[::-1] if j.terminal][:10]
            return [j.info() for j in items]

    def get(self, job_id: str) -> Job:
        with self.qcond:
            job = self.jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            raise StudioError(f"no job {job_id!r}", f"Start a run first; job ids are listed by /api/jobs. Only the "
                              f"{MAX_FINISHED_JOBS} most recent finished jobs are kept in memory; older results are "
                              f"in their folders under {self.jobs_dir}.", status=404)
        return job

    def _evict_finished(self) -> None:
        """Drop the oldest finished jobs beyond MAX_FINISHED_JOBS from memory (files stay on disk)."""
        with self.qcond:
            done = [jid for jid, j in self.jobs.items() if j.terminal]
            for jid in done[:max(0, len(done) - MAX_FINISHED_JOBS)]:
                del self.jobs[jid]

    def job_view(self, job_id: str) -> dict:
        job = self.get(job_id)
        return {"job": job.info(), "result": job.result, "position": self._position(job)}

    def finished(self, job_id: str) -> Job:
        """A finished job with a result (409 while it runs)."""
        job = self.get(job_id)
        if job.result is None or not job.terminal:
            raise StudioError(f"job {job.id} has no result yet ({job.state})", "Wait for the run to end.", status=409)
        return job

    def output_data(self, job_id: str) -> dict:
        job = self.finished(job_id)
        rel = job.result.get("output_data")
        if not rel:
            raise StudioError("this job has no Output Data", "The run ended before any output was produced.",
                              status=404)
        return json.loads((job.dir / rel).read_text(encoding="utf-8"))

    def compare(self, job_a: str, job_b: str) -> dict:
        """Job B against job A (both finished, still in memory): see ``compare_jobs``."""
        if job_a == job_b:
            raise StudioError("a job compared with itself", "Pick a different finished job to compare with.")
        a, b = self.get(job_a), self.get(job_b)
        for j in (a, b):
            if j.result is None or not j.terminal:
                raise StudioError(f"job {j.id} has no result yet ({j.state})",
                                  "Compare finished jobs: wait for the run to end.", status=409)
        return compare_jobs(a, b, self.backend)

    def cancel(self, job_id: str) -> dict:
        job = self.get(job_id)
        with self.qcond:
            if job.state == "queued":
                try:
                    self.queue.remove(job)
                except ValueError:
                    pass
                job.finish("cancelled")
                info = job.info()
            else:
                info = None
        if info is not None:
            self._evict_finished()
            return info
        with job.cond:                              # not after "done": the job may be finishing right now
            running = job.state == "running"
            if running:
                job.cancel_requested = True
                job.emit({"type": "log", "message": "cancel requested: stopping the solver"})
        if running:
            kill_session(job.session)
        return job.info()

    def shutdown(self) -> None:
        self._stop = True
        with self.qcond:
            for j in list(self.queue):
                j.finish("cancelled")
            self.queue.clear()
            self.qcond.notify_all()
        if self.current is not None:
            self.current.cancel_requested = True
            kill_session(self.current.session)
        with self.preview_lock:
            try:
                self.backend.shutdown()
            except Exception:
                pass

    def _work(self) -> None:
        while not self._stop:
            with self.qcond:
                while not self.queue and not self._stop:
                    self.qcond.wait(0.5)
                if self._stop:
                    return
                job = self.queue.popleft()
                self.current = job
                job.state = "running"
                job.started = time.time()
            for j in list(self.queue):
                j.emit({"type": "queued", "position": self._position(j)})
            try:
                self._run(job)
            except Exception:                       # never let the worker die
                err = {"message": "internal error", "hint": traceback.format_exc(limit=4)}
                job.finish("failed", err)
            finally:
                self.current = None
                self._evict_finished()

    # ------------------------------------------------------------------ the pipeline
    def _run(self, job: Job) -> None:
        stages = ["build", "solve", "health", "field"] + [o for o, _ in job.chosen]
        res: dict[str, Any] = {"template": job.template, "params": job.params, "output_dir": str(job.dir),
                               "experiments": {}, "errors": {}, "tables": {},
                               "params_used": self.backend.params_used(job.template, job.params)}
        raw_results: dict[str, dict] = {}
        unit_cache: dict[tuple[str, str], str] = {}
        state = "done"
        session = self.backend.open_job(job.dir, job.template, job.params, job.meta_hint)

        def stage(name: str, label: str) -> None:
            if job.cancel_requested:
                raise Cancelled()
            job.stage = name
            job.emit({"type": "stage", "stage": name, "label": label, "index": stages.index(name), "count": len(stages),
                      "stages": stages, "chart": job.charts.get(name)})

        with session.context():
            try:
                stage("build", f"building {job.template}")
                job.session = session
                session.start()
                if job.cancel_requested:            # cancelled while the solver was starting
                    raise Cancelled()
                meta = session.build()
                res["meta"] = public_meta(meta)
                res["model"] = meta.get("model_file")
                stage("solve", "meshing and solving")
                sv = session.solve()
                res["solve_s"] = sv.get("solve_s")
                res["probe"] = sv.get("probe")
                if sv.get("probe_error"):
                    res["errors"]["probe"] = sv["probe_error"]
                if sv.get("facts") is not None:
                    res["solve_facts"] = sv["facts"]
                    for k, msg in (sv["facts"].get("errors") or {}).items():
                        res["errors"][f"solve_facts {k}"] = msg
                if sv.get("facts_error"):
                    res["errors"]["solve_facts"] = sv["facts_error"]
                stage("health", "health check")
                hc = session.health()
                res["health"] = {"checks": [{**c, "verdict": c.get("verdict") or verdict_of_check(c)} for c in hc["checks"]],
                                 "summary": hc["summary"], "facts": hc.get("facts", {})}
                job.emit({"type": "health", "verdict": hc["summary"]["verdict"], "summary": hc["summary"]})
                stage("field", "field")
                try:
                    f = session.field()
                    res["field"] = f
                    res["field_bundle"] = f.get("bundle")
                    for k in ("bundle_error", "png_error"):
                        if f.get(k):
                            res["errors"]["field_" + k[:-len("_error")]] = f[k]
                except Exception as e:
                    if job.cancel_requested:
                        raise Cancelled() from None
                    res["errors"]["field"] = f"{type(e).__name__}: {e}"
                for oid, opts in job.chosen:
                    stage(oid, oid.replace("_", " "))

                    def forward(ev: dict, oid: str = oid) -> None:
                        vals = ev.get("values")
                        if isinstance(vals, dict) and vals and "units" not in ev:
                            ev = {**ev, "units": _value_units(session, oid, vals, unit_cache)}
                        job.emit({"type": "progress", "offer": oid, **ev})
                        if job.cancel_requested:
                            kill_session(session)
                    try:
                        r = raw = session.run_calculation(oid, opts, forward)
                        if r.get("columns") and r.get("rows"):   # the rows in the units table_columns states
                            r = {**r, "rows": session.table_rows(oid, list(r["columns"]), list(r["rows"]))}
                        compact = self._compact(job, session, oid, opts, r)
                        tab = self._table(job, session, oid, r)
                    except Exception as e:
                        if job.cancel_requested:
                            raise Cancelled() from None
                        msg = {"message": f"{type(e).__name__}: {e}", "hint": getattr(e, "hint", None)}
                        res["errors"][oid] = msg
                        job.emit({"type": "experiment_error", "offer": oid, **msg})
                        if not session.connected:
                            raise
                        continue
                    raw_results[oid] = raw
                    res["experiments"][oid] = compact
                    if tab:
                        res["tables"][oid] = tab
                    job.emit({"type": "experiment_done", "offer": oid,
                              "verdict": (r.get("health_summary") or {}).get("verdict"),
                              "headline": res["experiments"][oid]["headline"]})
            except Cancelled:
                state = "cancelled"
            except Exception as e:
                if job.cancel_requested:
                    state = "cancelled"
                else:
                    state = "failed"
                    job.error = {"message": f"{type(e).__name__}: {e}", "hint": getattr(e, "hint", None)
                                 or session.hint_for(e) or "See the message; the backend's diagnosis is at /api/doctor."}
            finally:
                job.session = None
                try:
                    session.close()
                except Exception:
                    pass
        if state == "failed" and job.error:          # the job's own error with its hint, for the Report and the result
            res["errors"]["job"] = job.error
        try:
            fin = session.finalize(res, raw_results, job.chosen, state)
        except Exception as e:                       # the solved numbers are kept, marked as not fully evaluated
            res["errors"]["finalize"] = f"{type(e).__name__}: {e}"
            fin = {"doubts": ["the closing evaluation (estimates, doubts, script) failed: see the errors"]}
        res["estimates"] = fin.get("estimates") or []
        res["doubts"] = list(fin.get("doubts") or [])
        if not res.get("health"):
            res["doubts"].insert(0, "no health check: the numbers below are unchecked")
        exps = res["experiments"]
        res["headline"] = [h for v in exps.values() for h in v["headline"]]
        res["verdict"] = (res.get("health") or {}).get("summary", {}).get("verdict", "CHECK")
        res["verdicts"] = {"model": res["verdict"], **{k: v["verdict"] for k, v in exps.items()},
                           **(fin.get("verdicts") or {})}
        res["snippet"] = fin.get("snippet")
        if res["snippet"]:
            (job.dir / "reproduce.py").write_text(res["snippet"], encoding="utf-8")
        res.update({"job": job.id, "backend": self.backend.name, "synthetic": self.backend.synthetic, "state": state,
                    "schema_version": schema.SCHEMA_VERSION})
        res.setdefault("field_bundle", None)
        if job.air_gap:
            res["air_gap"] = job.air_gap
        try:
            od = session.output_data(job.id, res)
            (job.dir / OUTPUT_DATA).write_text(json.dumps(od.to_dict(), indent=1, allow_nan=False), encoding="utf-8")
            res["output_data"] = OUTPUT_DATA
        except Exception as e:
            res["errors"]["output_data"] = f"{type(e).__name__}: {e}"
            res["output_data"] = None
        res["files"] = _listing(job)
        res["dark"] = _dark_twins(job, res["files"])
        res["timing"] = {"total_s": round(time.time() - (job.started or job.created), 3), "solve_s": res.get("solve_s")}
        job.result = _jsonable(res)
        (job.dir / "studio_result.json").write_text(json.dumps(job.result, indent=1), encoding="utf-8")
        # the event's verdict is the model health check's, so it is absent when that check never ran (a job that
        # failed before it); the result keeps CHECK with the "no health check" doubt
        job.finish(state, job.error, verdict=res["verdict"] if res.get("health") else None)

    def _compact(self, job: Job, session: JobSession, oid: str, opts: dict, r: dict) -> dict:
        files = {k: _rel(job, v) for k, v in (r.get("files") or {}).items() if isinstance(v, str)}
        files = {k: v for k, v in files.items() if v}
        rows = r.get("rows") or []
        if len(rows) > JSON_TABLE_ROWS:
            step = -(-len(rows) // JSON_TABLE_ROWS)
            rows = rows[::step]
        return {"experiment": r.get("experiment"), "options": opts, "summary": r.get("summary"),
                "health": [{**c, "verdict": verdict_of_check(c)} for c in r.get("health") or []],
                "health_summary": r.get("health_summary"),
                "verdict": (r.get("health_summary") or {}).get("verdict", "CHECK"),
                "warnings": r.get("warnings"), "columns": r.get("columns"), "rows": rows,
                "rows_total": len(r.get("rows") or []), "files": files,
                "timing": r.get("timing"), "full_machine": r.get("full_machine"), "animation": r.get("animation"),
                "headline": session.headline(oid, r)}

    def _table(self, job: Job, session: JobSession, oid: str, r: dict) -> dict | None:
        cols = r.get("columns") or []
        if not cols:
            return None
        (job.dir / "tables").mkdir(exist_ok=True)
        rel = f"tables/{oid}.hpb"
        columns = session.table_columns(oid, list(cols))
        title = (job.charts.get(oid) or {}).get("title") or oid
        n, rows, ncols = write_table(job.dir / rel, oid, title, columns, r.get("rows") or [],
                                     source=f"{self.backend.name}:{oid}", synthetic=self.backend.synthetic)
        return {"path": rel, "rows": rows, "cols": ncols, "bytes": n, "title": title,
                "columns": [c.to_dict() for c in columns]}


# ============================================================================= job vs job

COMPARE_MAX_SUMMARY = 200


def combined_verdict(*verdicts: Any) -> str:
    """Verdict of a number derived from several checked numbers (a difference): FAIL if any is FAIL,
    PASS only if all are PASS, otherwise CHECK (a delta between unchecked numbers is unchecked)."""
    vs = [v if v in ("PASS", "CHECK", "FAIL") else "CHECK" for v in verdicts]
    if "FAIL" in vs:
        return "FAIL"
    return "PASS" if vs and all(v == "PASS" for v in vs) else "CHECK"


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _experiment_output(job: Job, x: dict) -> dict:
    """An experiment's full output from the JSON file it wrote in the job folder (the path comes from the
    job's own result, never from the request), else the compact copy kept with the result."""
    rel = (x.get("files") or {}).get("json")
    if isinstance(rel, str) and rel:
        root = job.dir.resolve()
        try:
            p = (root / rel).resolve(strict=True)
            if root in p.parents and p.is_file():
                return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, RuntimeError, ValueError):
            pass
    return {k: x.get(k) for k in ("experiment", "summary", "columns", "rows", "health", "health_summary", "timing")}


def _curve(x: dict, chart: dict | None) -> list[list[float]] | None:
    """[[x, y], ...] of a line chart from the compact rows (None for grid charts or missing columns)."""
    if not chart or chart.get("kind", "line") != "line":
        return None
    cols = x.get("columns") or []
    if chart.get("x") not in cols or chart.get("y") not in cols:
        return None
    ix, iy = cols.index(chart["x"]), cols.index(chart["y"])
    pts = []
    for r in x.get("rows") or []:
        if max(ix, iy) < len(r):
            px, py = _num(r[ix]), _num(r[iy])
            if px is not None and py is not None:
                pts.append([px, py])
    return pts


def compare_jobs(a: Job, b: Job, backend: Backend) -> dict:
    """Job B against job A: changed parameters, headline numbers matched by quantity with B - A and the
    verdict of the difference (``combined_verdict`` of both numbers' verdicts), every common experiment
    through the backend's ``compare_outputs`` with both curves of its live chart, and both jobs' doubts.
    Pure apart from reading the experiments' own JSON files in the two job folders."""
    ra, rb = a.result or {}, b.result or {}
    pa = {p["name"]: p for p in ra.get("params_used") or []}
    pb = {p["name"]: p for p in rb.get("params_used") or []}
    params = []
    for name in list(pa) + [n for n in pb if n not in pa]:
        va, vb = pa.get(name, {}).get("value"), pb.get(name, {}).get("value")
        if name not in pa or name not in pb or not _same(va, vb):
            params.append({"name": name, "a": va, "b": vb, "unit": (pa.get(name) or pb.get(name) or {}).get("unit", ""),
                           "only": "a" if name not in pb else ("b" if name not in pa else None)})

    def key(h: dict) -> tuple:
        return (h.get("source"), h.get("label"), h.get("unit"))

    ha = {key(h): h for h in ra.get("headline") or []}
    hb = {key(h): h for h in rb.get("headline") or []}
    for res, hs in ((ra, ha), (rb, hb)):
        f = res.get("field") or {}
        if _num(f.get("B_max_T")) is not None:
            hs[("field map", "|B| max (element)", "T")] = {"label": "|B| max (element)", "value": f["B_max_T"], "unit": "T",
                                                          "verdict": res.get("verdict"), "source": "field map"}
    headline = []
    for k in list(ha) + [k for k in hb if k not in ha]:
        x, y = ha.get(k), hb.get(k)
        va, vb = _num((x or {}).get("value")), _num((y or {}).get("value"))
        row = {"label": (x or y)["label"], "source": (x or y).get("source"), "unit": (x or y).get("unit"),
               "a": va, "b": vb, "verdict_a": (x or {}).get("verdict"), "verdict_b": (y or {}).get("verdict"),
               "diff": None, "rel_pct": None}
        if va is not None and vb is not None:
            row["diff"] = vb - va
            row["rel_pct"] = (vb - va) / abs(va) * 100.0 if va else None
            row["verdict"] = combined_verdict(row["verdict_a"], row["verdict_b"])
        else:
            row["verdict"] = None                 # only in one job: no difference to grade
        headline.append(row)

    exa, exb = ra.get("experiments") or {}, rb.get("experiments") or {}
    experiments = []
    for oid in [o for o in exa if o in exb]:
        xa, xb = exa[oid], exb[oid]
        chart = a.charts.get(oid) or b.charts.get(oid)
        cmp = backend.compare_outputs(_experiment_output(a, xa), _experiment_output(b, xb))
        summary = cmp["summary"]
        experiments.append({
            "id": oid, "title": (chart or {}).get("title") or oid,
            "verdict_a": xa.get("verdict"), "verdict_b": xb.get("verdict"),
            "verdict": combined_verdict(xa.get("verdict"), xb.get("verdict")),
            "options_a": xa.get("options"), "options_b": xb.get("options"),
            "summary": summary[:COMPARE_MAX_SUMMARY], "summary_truncated": len(summary) > COMPARE_MAX_SUMMARY,
            "columns": cmp["columns"], "n_differences": cmp["n_differences"], "same_within_rtol": cmp["same_within_rtol"],
            "rtol": cmp["rtol"], "not_compared": cmp.get("not_compared"),
            "curve": None if _curve(xa, chart) is None else {
                "x": chart["x"], "y": chart["y"], "xlabel": chart.get("xlabel"), "ylabel": chart.get("ylabel"),
                "a": _curve(xa, chart), "b": _curve(xb, chart) or []},
        })
    doubts = [f"A ({a.id}): {d}" for d in ra.get("doubts") or []] + [f"B ({b.id}): {d}" for d in rb.get("doubts") or []]
    doubts += [f"{x['title']}: {x['not_compared']}" for x in experiments if x["not_compared"]]
    verdict = combined_verdict(ra.get("verdict"), rb.get("verdict"))
    if verdict != "PASS":
        doubts.insert(0, f"the model health of the two jobs is {ra.get('verdict')} / {rb.get('verdict')}, so the "
                         f"comparison as a whole is {verdict}; each difference carries the weaker verdict of the checks "
                         "behind its two numbers")
    return _jsonable({
        "a": {"id": a.id, "template": a.template, "verdict": ra.get("verdict"), "experiments": list(exa)},
        "b": {"id": b.id, "template": b.template, "verdict": rb.get("verdict"), "experiments": list(exb)},
        "same_template": a.template == b.template, "verdict": verdict, "params": params, "headline": headline,
        "experiments": experiments, "only_a": [o for o in exa if o not in exb], "only_b": [o for o in exb if o not in exa],
        "doubts": doubts})


def _value_units(session: JobSession, oid: str, values: dict, cache: dict[tuple[str, str], str]) -> dict[str, str]:
    """{value key: unit} of a progress event's values, from the backend's table column units (the same
    units the table bundle carries); "" where the backend states none (the page then shows no unit)."""
    missing = [k for k in values if (oid, str(k)) not in cache]
    if missing:
        try:
            cols = session.table_columns(oid, [str(k) for k in missing])
            for k, c in zip(missing, cols):
                cache[(oid, str(k))] = c.unit or ""
        except Exception:                                 # noqa: BLE001 - no unit rather than a guess
            for k in missing:
                cache[(oid, str(k))] = ""
    return {str(k): cache[(oid, str(k))] for k in values}


def _rel(job: Job, path: Any) -> str | None:
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(job.dir.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def dark_path(p: Path) -> Path:
    """``x.png`` -> ``x.dark.png``: the dark-theme twin of an image."""
    return p.with_name(f"{p.stem}.dark{p.suffix}")


def _is_dark_twin(p: Path) -> bool:
    return p.name.lower().endswith((".dark.png", ".dark.gif"))


def _dark_twins(job: Job, files: list[dict]) -> dict[str, str]:
    """{light image: its dark twin} for the listed PNGs and GIFs that have one (the page swaps them in
    its dark theme)."""
    out = {}
    for f in files:
        if f["kind"] in ("png", "gif"):
            twin = dark_path(job.dir / f["path"])
            if twin.is_file():
                out[f["path"]] = twin.relative_to(job.dir).as_posix()
    return out


def _listing(job: Job) -> list[dict]:
    """Downloadable files of the job (dark twins of PNGs and the GIF are left out: downloads stay light)."""
    out = []
    for p in sorted(job.dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in LISTED and not _is_dark_twin(p):
            rel = p.relative_to(job.dir).as_posix()
            out.append({"path": rel, "bytes": p.stat().st_size, "kind": p.suffix.lower().lstrip(".")})
    return out


def cleanup_preview_dir(d: Path) -> None:
    shutil.rmtree(d, ignore_errors=True)
