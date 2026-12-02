"""Studio back end without HTTP: template catalogue, validation, cached previews and the job queue.

One FEMM engine for previews (kept between previews, restarted if it died) and one fresh engine per
job, closed when the job ends. Jobs run one at a time in a worker thread; every job writes into its
own folder ``<work_dir>/jobs/<id>/`` and the HTTP layer serves files from that folder only.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import re
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable

from .. import __version__, femfile, templates
from . import geometry, offers

MAX_EVENTS = 20000
# finished jobs kept in memory (result and event history); older ones are dropped from the queue view,
# their output folders stay on disk. /api/jobs lists the 10 most recent finished jobs.
MAX_FINISHED_JOBS = 20
MAX_STR_PARAM = 200
PREVIEW_CACHE = 64
SOLVE_TIMEOUT = 600.0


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


def _jsonable(x: Any) -> Any:
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, complex):
        return {"re": x.real, "im": x.imag}
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    if hasattr(x, "tolist"):
        return _jsonable(x.tolist())
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def default_engine_factory(cwd: str):
    """Launch a headless FEMM 5 on a port the OS picks (retried once if another process takes it)."""
    from .. import ipc

    return ipc.launch(port=0, cwd=cwd)


def femm_installed() -> bool:
    from .. import config

    try:
        return config.find_femm() is not None
    except Exception:
        return False


def kill_link(link) -> None:
    """Stop an engine from another thread: the blocked call in the worker then fails at once."""
    if link is None:
        return
    if hasattr(link, "kill"):
        try:
            link.kill()
        except Exception:
            pass
        return
    proc = getattr(link, "proc", None)
    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass
    sock = getattr(link, "sock", None)
    if sock is not None:
        try:
            import socket

            sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass


# ============================================================================= templates

def template_catalogue() -> dict[str, Any]:
    """Templates grouped by family, in registry order."""
    fams: dict[str, list] = collections.OrderedDict()
    for t in templates.list_templates():
        fams.setdefault(t["family"], []).append(t)
    return {"families": [{"family": f, "templates": ts} for f, ts in fams.items()]}


def _field_of(message: str, names: list[str]) -> str | None:
    for n in sorted(names, key=len, reverse=True):
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", message):
            return n
    return None


def validate(template: Any, params: Any) -> dict[str, Any]:
    """templates.validate with the problem mapped to a form field when the message names one."""
    if not isinstance(template, str):
        raise StudioError("template must be a name", "Pick a template from the list.")
    if params is not None and not isinstance(params, dict):
        raise StudioError("params must be an object", "Send {name: value}.")
    for k, v in (params or {}).items():
        if isinstance(v, str) and len(v) > MAX_STR_PARAM:
            raise StudioError(f"{k} is longer than {MAX_STR_PARAM} characters", "Use a library name.", field=k)
    try:
        return templates.validate(template, params or {})
    except templates.TemplateInputError as e:
        names = []
        try:
            names = [q["name"] for q in templates.describe(template)["parameters"]]
        except templates.TemplateInputError:
            pass
        raise StudioError(str(e), e.hint, field=_field_of(str(e).split(":", 1)[-1] if "template '" in str(e)
                                                          else str(e), names)) from None


def param_hash(template: str, full: dict) -> str:
    return hashlib.sha256(json.dumps([template, full], sort_keys=True, default=str).encode()).hexdigest()[:16]


def group_extents(model: femfile.FemmFile) -> dict[int, float]:
    """Smaller side of each group's bounding box (nodes of the group), problem units."""
    box: dict[int, list[float]] = {}
    for r in model.geometry.get("NumPoints", []):
        if len(r) > 3:
            g = int(r[3])
            x, y = float(r[0]), float(r[1])
            b = box.setdefault(g, [x, x, y, y])
            b[0], b[1], b[2], b[3] = min(b[0], x), max(b[1], x), min(b[2], y), max(b[3], y)
    return {g: min(b[1] - b[0], b[3] - b[2]) or max(b[1] - b[0], b[3] - b[2]) for g, b in box.items()}


def params_used(template: str, params: dict) -> list[dict[str, Any]]:
    """The parameters a job ran with, in schema order: name, value, default, unit, group and whether
    the value differs from the template default (the page highlights those and can load them back)."""
    try:
        spec = templates.describe(template)["parameters"]
    except templates.TemplateInputError:
        return [{"name": k, "value": v, "default": None, "unit": "", "group": "", "changed": True}
                for k, v in params.items()]
    out = []
    for q in spec:
        v = params.get(q["name"], q.get("default"))
        out.append({"name": q["name"], "value": v, "default": q.get("default"), "unit": q.get("unit", ""),
                    "group": q.get("group", ""), "changed": not _same(v, q.get("default"))})
    return out


def _same(a: Any, b: Any) -> bool:
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return float(a) == float(b)
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def public_meta(meta: dict) -> dict:
    """Builder metadata safe to send to the page (no file paths)."""
    return _jsonable({k: v for k, v in meta.items() if k not in ("path",)})


# ============================================================================= jobs

class Job:
    def __init__(self, studio: "Studio", template: str, params: dict, chosen: list[tuple[str, dict]], meta_hint: dict,
                 charts: dict[str, dict] | None = None):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.template = template
        self.params = params
        self.chosen = chosen
        self.meta_hint = meta_hint
        # each chosen experiment's chart spec (x / y columns, labels, title), so the page draws a job's curve
        # from the job itself, whatever template is in the form when the job is (re)opened
        self.charts = charts or {}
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
        self.link = None
        self.stage = None

    def emit(self, ev: dict) -> None:
        with self.cond:
            ev = {"seq": len(self.events), "t": round(time.time() - self.created, 3), **_jsonable(ev)}
            if len(self.events) < MAX_EVENTS:
                self.events.append(ev)
            self.cond.notify_all()

    @property
    def terminal(self) -> bool:
        return self.state in ("done", "failed", "cancelled")

    def info(self) -> dict:
        return {"id": self.id, "template": self.template, "state": self.state, "stage": self.stage,
                "experiments": [o for o, _ in self.chosen], "created": self.created, "started": self.started,
                "finished": self.finished, "error": self.error, "charts": self.charts,
                "elapsed_s": round((self.finished or time.time()) - (self.started or self.created), 2)}


class Studio:
    """Everything the HTTP layer calls. ``engine_factory(cwd)`` returns a FemmLink-like object;
    ``femm_available()`` says whether FEMM 5 is installed (both injectable for tests)."""

    def __init__(self, work_dir: str | Path, engine_factory: Callable[[str], Any] | None = None,
                 femm_available: Callable[[], bool] | None = None, solve_timeout: float = SOLVE_TIMEOUT):
        self.work_dir = Path(work_dir).resolve()
        self.jobs_dir = self.work_dir / "jobs"
        self.preview_dir = self.work_dir / "preview"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        self.engine_factory = engine_factory or default_engine_factory
        self._femm_available = femm_available or femm_installed
        self.solve_timeout = solve_timeout
        self.jobs: dict[str, Job] = collections.OrderedDict()
        self.queue: collections.deque[Job] = collections.deque()
        self.qcond = threading.Condition()
        self.preview_lock = threading.Lock()          # one preview build at a time (one preview engine)
        self.cache_lock = threading.Lock()            # every read and write of preview_cache
        self.preview_link = None
        self.preview_cache: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.current: Job | None = None
        self._stop = False
        self.worker = threading.Thread(target=self._work, name="femm-studio-jobs", daemon=True)
        self.worker.start()

    # ------------------------------------------------------------------ status
    def femm_available(self) -> bool:
        return bool(self._femm_available())

    def doctor(self) -> dict:
        from .. import doctor

        return doctor.report(doctor.run_checks())

    def status(self) -> dict:
        ok = self.femm_available()
        out = {"version": __version__, "femm": ok, "work_dir": str(self.work_dir), "queue": self.queue_info()}
        if not ok:
            out["doctor"] = self.doctor()
        return out

    def _need_femm(self) -> None:
        if not self.femm_available():
            raise StudioError("FEMM 5 is not installed or not found",
                              "Install FEMM 5 (https://www.femm.info) or set FEMM_DIR to its bin folder, then reload "
                              "this page. The diagnosis below lists what was tried.", status=503,
                              extra={"doctor": self.doctor()})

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
        full = validate(template, params)
        key = param_hash(template, full)
        hit = self._cache_get(key)
        if hit is not None:
            return {**hit, "cached": True}
        self._need_femm()
        with self.preview_lock:
            hit = self._cache_get(key)
            if hit is not None:
                return {**hit, "cached": True}
            t0 = time.time()
            path = self.preview_dir / f"{template}-{key}.fem"
            meta = model = None
            for attempt in (0, 1):
                try:
                    if self.preview_link is None or not getattr(self.preview_link, "connected", True):
                        self.preview_link = self.engine_factory(str(self.preview_dir))
                    meta = templates.build(self.preview_link, template, path.as_posix(), **full)
                    model = femfile.parse_file(path)
                    break
                except templates.TemplateInputError as e:
                    raise StudioError(str(e), e.hint) from None
                except Exception as e:
                    self._drop_preview_link()
                    if attempt:
                        raise StudioError(f"preview build failed: {type(e).__name__}: {e}",
                                          getattr(e, "hint", None) or "Check the parameters; if FEMM keeps failing "
                                          "run python -m femm_agent --doctor.", status=500) from None
            for p in (path, femfile.solution_path(path)):
                try:
                    p.unlink()
                except OSError:
                    pass
            fam = templates.TEMPLATES[template].family
            out = {"template": template, "family": fam, "params": full, "hash": key,
                   "geometry": geometry.preview_geometry(model), "meta": public_meta(meta),
                   "offers": offers.offers(meta, group_extents(model)), "build_s": round(time.time() - t0, 3)}
            self._cache_put(key, out)
            return {**out, "cached": False}

    def _drop_preview_link(self) -> None:
        lk, self.preview_link = self.preview_link, None
        if lk is not None:
            try:
                lk.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ jobs
    def submit(self, template: Any, params: Any, experiments: Any) -> dict:
        full = validate(template, params)
        self._need_femm()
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
                chosen.append((oid, offers.clean_options(avail[oid], item.get("options"))))
            except offers.OptionError as e:
                raise StudioError(str(e), e.hint, field=f"{oid}.{e.field}" if e.field else oid) from None
        charts = {oid: {**avail[oid]["chart"], "title": avail[oid]["title"]} for oid, _ in chosen}
        job = Job(self, template, full, chosen, pv["meta"], charts)
        job.dir.mkdir(parents=True, exist_ok=True)
        with self.qcond:
            self.jobs[job.id] = job
            self.queue.append(job)
            self.qcond.notify_all()
        job.emit({"type": "queued", "position": self._position(job)})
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

    def cancel(self, job_id: str) -> dict:
        job = self.get(job_id)
        with self.qcond:
            if job.state == "queued":
                try:
                    self.queue.remove(job)
                except ValueError:
                    pass
                job.state = "cancelled"
                job.finished = time.time()
                job.emit({"type": "done", "state": "cancelled"})
                info = job.info()
            else:
                info = None
        if info is not None:
            self._evict_finished()
            return info
        if job.state == "running":
            job.cancel_requested = True
            job.emit({"type": "log", "message": "cancel requested: stopping the engine"})
            kill_link(job.link)
        return job.info()

    def shutdown(self) -> None:
        self._stop = True
        with self.qcond:
            for j in list(self.queue):
                j.state = "cancelled"
                j.emit({"type": "done", "state": "cancelled"})
            self.queue.clear()
            self.qcond.notify_all()
        if self.current is not None:
            self.current.cancel_requested = True
            kill_link(self.current.link)
        with self.preview_lock:
            self._drop_preview_link()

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
                job.state = "failed"
                job.error = {"message": "internal error", "hint": traceback.format_exc(limit=4)}
                job.emit({"type": "done", "state": "failed", "error": job.error})
            finally:
                self.current = None
                self._evict_finished()

    # ------------------------------------------------------------------ the pipeline
    def _run(self, job: Job) -> None:
        from .. import diagnostics, experiments, experiments_core, health, reporting

        stages = ["build", "solve", "health", "field"] + [o for o, _ in job.chosen]
        model = (job.dir / f"{job.template}.fem").as_posix()
        res: dict[str, Any] = {"template": job.template, "params": job.params, "output_dir": str(job.dir),
                               "model": f"{job.template}.fem", "experiments": {}, "errors": {},
                               "params_used": params_used(job.template, job.params)}
        state = "done"

        def stage(name: str, label: str) -> None:
            if job.cancel_requested:
                raise Cancelled()
            job.stage = name
            job.emit({"type": "stage", "stage": name, "label": label, "index": stages.index(name), "count": len(stages),
                      "stages": stages, "chart": job.charts.get(name)})

        try:
            stage("build", f"building {job.template}")
            job.link = self.engine_factory(str(job.dir))
            if job.cancel_requested:            # cancelled while the engine was starting (nothing to kill then)
                raise Cancelled()
            meta = templates.build(job.link, job.template, model, **job.params)
            res["meta"] = public_meta(meta)
            stage("solve", "meshing and solving")
            t0 = time.time()
            job.link.call("mi_analyze", 1, timeout=self.solve_timeout)
            job.link.call("mi_loadsolution")
            res["solve_s"] = round(time.time() - t0, 3)
            probe = None
            pt = meta.get("probe_gap_point")
            if isinstance(pt, (list, tuple)) and len(pt) == 2:
                try:
                    pv = experiments.Ops(job.link).point(float(pt[0]), float(pt[1]))
                    probe = {"point": list(pt), "B_T": math.hypot(experiments.as_float(pv["B1"]),
                                                                  experiments.as_float(pv["B2"]))}
                except Exception as e:
                    res["errors"]["probe"] = f"{type(e).__name__}: {e}"
            res["probe"] = probe
            stage("health", "health check")
            hc = diagnostics.run(job.link, model, not_applicable=meta.get("health_not_applicable"))
            res["health"] = {"checks": [{**c, "verdict": _rule_verdict(c)} for c in hc["checks"]],
                             "summary": hc["summary"], "facts": hc["facts"]}
            job.emit({"type": "health", "verdict": hc["summary"]["verdict"], "summary": hc["summary"]})
            stage("field", "|B| field map")
            try:
                snap = experiments.field_snapshot(job.link, job.dir / "field_B.png")
                res["field"] = {"png": _rel(job, snap.get("png")), "B_max_T": snap.get("B_max_T"),
                                "B_p99_T": snap.get("B_p99_T"), "elements": snap.get("elements"),
                                "nodes": snap.get("nodes")}
            except Exception as e:
                res["errors"]["field"] = f"{type(e).__name__}: {e}"
            for oid, opts in job.chosen:
                stage(oid, oid.replace("_", " "))

                def forward(ev: dict, oid: str = oid) -> None:
                    job.emit({"type": "progress", "offer": oid, **ev})
                    if job.cancel_requested:
                        kill_link(job.link)
                try:
                    # the job engine is closed after the last experiment and health / field ran before
                    # them, so no experiment needs the closing re-solve of the restored model
                    with experiments_core.progress(forward), experiments_core.final_solve(False):
                        r = offers.run_offer(job.link, oid, opts, meta, job.dir, model)
                except Exception as e:
                    if job.cancel_requested:
                        raise Cancelled() from None
                    msg = {"message": f"{type(e).__name__}: {e}", "hint": getattr(e, "hint", None)}
                    res["errors"][oid] = msg
                    job.emit({"type": "experiment_error", "offer": oid, **msg})
                    if not getattr(job.link, "connected", True):
                        raise
                    continue
                res["experiments"][oid] = _compact(job, oid, opts, r, meta)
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
                job.error = {"message": f"{type(e).__name__}: {e}",
                             "hint": getattr(e, "hint", None) or _hint_for(e)}
        finally:
            lk, job.link = job.link, None
            if lk is not None:
                try:
                    lk.close()
                except Exception:
                    pass
        exps = {k: v for k, v in res["experiments"].items()}
        full_results = {k: v["raw"] for k, v in exps.items()}
        res["estimates"] = offers.estimate_rows(res.get("meta") or job.meta_hint, full_results,
                                                dict(job.chosen), res.get("probe"))
        checks = (res.get("health") or {}).get("checks") or []
        res["doubts"] = reporting.doubts(experiments=list(full_results.values()), checks=checks,
                                         health_run=bool(res.get("health")) if state == "done" else False,
                                         estimates=[{"name": e["key"], **e} for e in res["estimates"]])
        if not res.get("health"):
            res["doubts"].insert(0, "no health check: the numbers below are unchecked")
        for k in exps:
            exps[k].pop("raw", None)
        res["headline"] = [h for v in exps.values() for h in v["headline"]]
        res["verdict"] = (res.get("health") or {}).get("summary", {}).get("verdict", "CHECK")
        res["verdicts"] = {"model": res["verdict"], **{k: v["verdict"] for k, v in exps.items()},
                           **({"estimates": health.verdict([{"ok": e["verdict"] == "PASS" or
                                                             (None if e["verdict"] in ("CHECK", "INFO") else False)}
                                                            for e in res["estimates"]])} if res["estimates"] else {})}
        res["snippet"] = offers.snippet(job.template, job.params, job.chosen, res.get("meta") or job.meta_hint,
                                        __version__, job.id)
        (job.dir / "reproduce.py").write_text(res["snippet"], encoding="utf-8")
        res["files"] = _listing(job)
        res["timing"] = {"total_s": round(time.time() - (job.started or job.created), 3),
                         "solve_s": res.get("solve_s")}
        job.result = _jsonable(res)
        (job.dir / "studio_result.json").write_text(json.dumps(job.result, indent=1), encoding="utf-8")
        job.state = state
        job.finished = time.time()
        job.stage = None
        job.emit({"type": "done", "state": state, "error": job.error, "verdict": res["verdict"]})


def _rule_verdict(c: dict) -> str:
    return "PASS" if c.get("ok") is True else ("FAIL" if c.get("ok") is False else "CHECK")


def _hint_for(e: Exception) -> str:
    try:
        from ..tools._common import hint_for

        return hint_for(e)
    except Exception:
        return "See the message; python -m femm_agent --doctor diagnoses the installation."


def _rel(job: Job, path: Any) -> str | None:
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(job.dir.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _compact(job: Job, oid: str, opts: dict, r: dict, meta: dict) -> dict:
    files = {k: _rel(job, v) for k, v in (r.get("files") or {}).items() if isinstance(v, str)}
    files = {k: v for k, v in files.items() if v}
    rows = r.get("rows") or []
    if len(rows) > 400:
        step = -(-len(rows) // 400)
        rows = rows[::step]
    return {"experiment": r.get("experiment"), "options": opts, "summary": r.get("summary"),
            "health": [{**c, "verdict": _rule_verdict(c)} for c in r.get("health") or []],
            "health_summary": r.get("health_summary"), "verdict": (r.get("health_summary") or {}).get("verdict", "CHECK"),
            "warnings": r.get("warnings"), "columns": r.get("columns"), "rows": rows, "files": files,
            "timing": r.get("timing"), "full_machine": r.get("full_machine"), "animation": r.get("animation"),
            "headline": offers.headline(oid, r, meta), "raw": r}


def _listing(job: Job) -> list[dict]:
    out = []
    for p in sorted(job.dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".csv", ".json", ".png", ".gif", ".fem", ".py"):
            rel = p.relative_to(job.dir).as_posix()
            out.append({"path": rel, "bytes": p.stat().st_size, "kind": p.suffix.lower().lstrip(".")})
    return out


def cleanup_preview_dir(d: Path) -> None:
    shutil.rmtree(d, ignore_errors=True)
