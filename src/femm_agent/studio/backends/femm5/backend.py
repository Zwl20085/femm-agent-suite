"""The FEMM 5 backend: templates, preview and job sessions over femm_agent (imported lazily).

One FEMM engine for previews
(kept between previews, replaced when it died), one fresh engine per job, closed when the job ends.
"""
from __future__ import annotations

import collections
import contextlib
import math
import re
import time
from pathlib import Path
from typing import Any, Callable

from ...jsonutil import public_meta
from ...protocol.schema import (AirGap, Calculation, CalcOption, Circuit, Column, Excitations, Geometry, Material,
                                ModelView, OutputData, Quantity)
from ..air_gap import air_gap_from_meta
from ..base import (Backend, BackendFailure, BackendInputError, BackendUnavailable, JobSession, ProgressCallback,
                    verdict_of_check)

SOLVE_TIMEOUT = 600.0
FIELD_BUNDLE = "field.hpb"
INSTALL_HINT = "Reinstall femm-studio (pip install --force-reinstall femm-studio) and install FEMM 5."


def femm_agent_importable() -> bool:
    try:
        import femm_agent  # noqa: F401
    except ImportError:
        return False
    return True


def default_engine_factory(cwd: str):
    """Launch a headless FEMM 5 on a port the OS picks (retried once if another process takes it)."""
    from femm_agent import ipc

    return ipc.launch(port=0, cwd=cwd)


def femm_installed() -> bool:
    if not femm_agent_importable():
        return False
    from femm_agent import config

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


def _field_of(message: str, names: list[str]) -> str | None:
    for n in sorted(names, key=len, reverse=True):
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", message):
            return n
    return None


def group_extents(model) -> dict[int, float]:
    """Smaller side of each group's bounding box (nodes of the group), problem units."""
    box: dict[int, list[float]] = {}
    for r in model.geometry.get("NumPoints", []):
        if len(r) > 3:
            g = int(r[3])
            x, y = float(r[0]), float(r[1])
            b = box.setdefault(g, [x, x, y, y])
            b[0], b[1], b[2], b[3] = min(b[0], x), max(b[1], x), min(b[2], y), max(b[3], y)
    return {g: min(b[1] - b[0], b[3] - b[2]) or max(b[1] - b[0], b[3] - b[2]) for g, b in box.items()}


# ============================================================================= model view

_MAT_PROPS = (("Mu_x", "mu_r_x", "relative permeability x", ""), ("Mu_y", "mu_r_y", "relative permeability y", ""),
              ("H_c", "Hc", "coercivity", "A/m"), ("Sigma", "sigma", "conductivity", "MS/m"),
              ("Lam_fill", "lam_fill", "lamination fill factor", ""), ("Lam_d", "lam_d", "lamination thickness", "mm"))


def model_view(template: str, params: dict, geom: dict, meta: dict, offers_list: list[dict], model) -> ModelView:
    """The protocol view of a FEMM model: geometry, materials (properties read from the .fem), circuits
    (current from the .fem, turns summed over the labels), winding numbers from the builder metadata."""
    from ...geometry import material_class

    mats = {m.get("BlockName"): m for m in model.materials()}
    used = []
    for lab in geom["labels"]:
        if lab["material"] and lab["material"] not in used:
            used.append(lab["material"])
    materials = []
    for name in used:
        m = mats.get(name) or {}
        props = []
        for k, key, label, unit in _MAT_PROPS:
            v = m.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                props.append(Quantity(key, label, float(v), unit))
        if m.get("BHPoints_data"):
            props.append(Quantity("bh_points", "B-H curve points", len(m["BHPoints_data"]), ""))
        materials.append(Material(name, material_class(mats.get(name), name), tuple(props)))
    circuits = []
    for c in model.circuits():
        name = c.get("CircuitName")
        if not name:
            continue
        labs = [lab["index"] for lab in geom["labels"] if lab.get("circuit") == name]
        turns = [lab.get("turns") for lab in geom["labels"] if lab.get("circuit") == name]
        turns = [float(t) for t in turns if isinstance(t, (int, float)) and not isinstance(t, bool)]
        cur = c.get("TotalAmps_re")
        circuits.append(Circuit(name, "series" if int(c.get("CircuitType") or 0) == 1 else "parallel",
                                float(cur) if isinstance(cur, (int, float)) else None,
                                name if name in ("A", "B", "C", "U", "V", "W") else None,
                                sum(abs(t) for t in turns) if turns else None, tuple(labs)))
    winding = []
    for key, label, unit in (("slots", "slots", ""), ("poles", "poles", ""), ("turns_per_slot", "turns per slot", ""),
                             ("turns", "turns", ""), ("layers", "winding layers", "")):
        v = meta.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            winding.append(Quantity(key, label, v, unit))
    w = meta.get("winding") if isinstance(meta.get("winding"), dict) else {}
    for key, label in (("q", "slots per pole per phase q"), ("kw1", "fundamental winding factor")):
        if isinstance(w.get(key), (int, float)):
            winding.append(Quantity(key, label, float(w[key]), ""))
    op = []
    for key, label, unit in (("current", "current", "A"), ("depth_mm", "stack length (depth)", "mm")):
        v = meta.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            op.append(Quantity(key, label, float(v), unit))
    calcs = []
    for o in offers_list:
        calcs.append(Calculation(o["id"], o["title"], o.get("description", ""), bool(o.get("default")),
                                 tuple(CalcOption.from_dict(x, f"{o['id']}.options[{i}]") for i, x in enumerate(o["options"])),
                                 o.get("chart")))
    g = Geometry.from_dict(geom)
    phases = tuple(c.name for c in circuits if c.phase)
    return ModelView("femm5", False, template, params, g, tuple(materials), Excitations(tuple(circuits), phases, tuple(winding)),
                     tuple(op), tuple(calcs), public_meta(meta), air_gap=_air_gap(meta, g.units)).validate()


def _air_gap(meta: dict, units: str) -> AirGap | None:
    gap = air_gap_from_meta(meta, units)
    return AirGap.from_dict(gap) if gap else None


# ============================================================================= backend

class Femm5Backend(Backend):
    name = "femm5"
    label = "FEMM 5"
    synthetic = False

    def __init__(self, engine_factory: Callable[[str], Any] | None = None,
                 femm_available: Callable[[], bool] | None = None, solve_timeout: float = SOLVE_TIMEOUT,
                 dark_images: bool = True):
        self.engine_factory = engine_factory or default_engine_factory
        self._femm_available = femm_available or femm_installed
        self.solve_timeout = solve_timeout
        self.dark_images = dark_images
        self.preview_link = None

    # ------------------------------------------------------------------ availability
    def available(self) -> bool:
        return femm_agent_importable() and bool(self._femm_available())

    def doctor(self) -> dict:
        if not femm_agent_importable():
            return {"checks": [{"name": "femm_agent", "status": "FAIL", "ok": False,
                                "detail": "the femm_agent package cannot be imported",
                                "fix": INSTALL_HINT}], "summary": "femm_agent missing"}
        from femm_agent import doctor

        return doctor.report(doctor.run_checks())

    def capabilities(self) -> dict:
        return {**super().capabilities(), "physics": ["magnetics"], "solver": "FEMM 5 (femm_agent)",
                "templates": True, "notes": ["axisymmetric field bundles carry no nodal A (not verified on FEMM 5)"]}

    def unavailable_hint(self) -> str:
        if not femm_agent_importable():
            return INSTALL_HINT
        return ("Install FEMM 5 (https://www.femm.info) or set FEMM_DIR to its bin folder, then reload this page. "
                "The diagnosis below lists what was tried.")

    def _need_agent(self) -> None:
        if not femm_agent_importable():
            raise BackendUnavailable("the femm_agent package is not installed", INSTALL_HINT, self.doctor())

    # ------------------------------------------------------------------ templates
    def catalogue(self) -> dict:
        if not femm_agent_importable():
            return {"families": []}
        from femm_agent import templates

        fams: dict[str, list] = collections.OrderedDict()
        for t in templates.list_templates():
            fams.setdefault(t["family"], []).append(t)
        return {"families": [{"family": f, "templates": ts} for f, ts in fams.items()]}

    def describe(self, template: str) -> dict:
        if not femm_agent_importable():
            raise BackendInputError(f"no template {template!r}", INSTALL_HINT, status=404)
        from femm_agent import templates

        try:
            return templates.describe(template)
        except templates.TemplateInputError as e:
            raise BackendInputError(str(e), e.hint, status=404) from None

    def validate(self, template: Any, params: Any) -> dict:
        self._need_agent()
        from femm_agent import templates

        try:
            return templates.validate(template, params or {})
        except templates.TemplateInputError as e:
            names = []
            try:
                names = [q["name"] for q in templates.describe(template)["parameters"]]
            except templates.TemplateInputError:
                pass
            msg = str(e)
            raise BackendInputError(msg, e.hint, field=_field_of(msg.split(":", 1)[-1] if "template '" in msg
                                                                 else msg, names)) from None

    # ------------------------------------------------------------------ preview
    def preview(self, template: str, params: dict, work_dir: Path) -> dict:
        self._need_agent()
        from femm_agent import femfile, templates

        from ... import geometry, offers

        key = re.sub(r"[^A-Za-z0-9_-]", "_", template)
        path = Path(work_dir) / f"{key}-{time.time_ns()}.fem"
        meta = model = None
        for attempt in (0, 1):
            try:
                if self.preview_link is None or not getattr(self.preview_link, "connected", True):
                    self.preview_link = self.engine_factory(str(work_dir))
                meta = templates.build(self.preview_link, template, path.as_posix(), **params)
                model = femfile.parse_file(path)
                break
            except Exception as e:
                if getattr(e, "tool_input", False):
                    # parameters that cannot be built: TemplateInputError, or a builder's GeometryError /
                    # SectorError found while drawing. An input error (400) with its hint; the engine is fine
                    raise BackendInputError(str(e), getattr(e, "hint", None)) from None
                self._drop_preview_link()
                if attempt:
                    raise BackendFailure(f"preview build failed: {type(e).__name__}: {e}",
                                         getattr(e, "hint", None) or "Check the parameters; if FEMM keeps failing "
                                         "run python -m femm_agent --doctor.") from None
        for p in (path, femfile.solution_path(path)):
            try:
                p.unlink()
            except OSError:
                pass
        geom = geometry.preview_geometry(model)
        offer_list = offers.offers(meta, group_extents(model))
        mv = model_view(template, params, geom, meta, offer_list, model)
        return {"family": templates.TEMPLATES[template].family, "geometry": geom, "meta": meta, "offers": offer_list,
                "model_view": mv.to_dict()}

    def _drop_preview_link(self) -> None:
        lk, self.preview_link = self.preview_link, None
        if lk is not None:
            try:
                lk.close()
            except Exception:
                pass

    def shutdown(self) -> None:
        self._drop_preview_link()

    def clean_options(self, offer: dict, options: Any) -> dict:
        from ... import offers

        if options is not None and not isinstance(options, dict):
            raise BackendInputError(f"options of {offer['id']} must be an object")
        try:
            return offers.clean_options(offer, options)
        except offers.OptionError as e:
            raise BackendInputError(str(e), e.hint, field=e.field) from None

    def open_job(self, job_dir: Path, template: str, params: dict, meta: dict) -> "Femm5Session":
        return Femm5Session(self, Path(job_dir), template, params, meta)

    def compare_outputs(self, a: dict, b: dict, rtol: float = 0.02) -> dict:
        from femm_agent import reporting

        return reporting.compare_results(a, b, rtol=rtol, label_a="a", label_b="b")


# ============================================================================= job session

# column-name suffix -> (unit, quantity), femm_agent's naming convention for experiment columns
_SUFFIX_UNITS = (("_deg_mech", "deg", "angle"), ("_deg", "deg", "angle"), ("_Nm", "N*m", "torque"),
                 ("_per_A", "H", "flux linkage per ampere"), ("_Wb", "Wb", "flux linkage"), ("_N", "N", "force"),
                 ("_V", "V", "voltage"), ("_A", "A", "current"), ("_mH", "mH", "inductance"), ("_H", "H", "inductance"),
                 ("_T", "T", "flux density"), ("_W", "W", "power"), ("_J", "J", "energy"), ("_rpm", "rpm", "speed"),
                 ("_Hz", "Hz", "frequency"), ("_pct", "%", "ratio"), ("_mm", "mm", "length"))


# (calculation, column) -> (unit, quantity) of a column femm_agent returns as a fraction without a unit, which the
# table states in percent: the efficiency map's ``efficiency`` is P_mech / (P_mech + losses) as a fraction
# (femm_agent performance.py); the table bundle, the job result and the progress values carry it x 100 in %.
PERCENT_COLUMNS = {("efficiency_map", "efficiency"): ("%", "efficiency")}


def _percent(v: Any) -> Any:
    return v * 100.0 if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def percent_rows(calc_id: str, columns: list[str], rows: list[list[Any]]) -> list[list[Any]]:
    """New rows with the PERCENT_COLUMNS of ``calc_id`` multiplied by 100 (text and missing cells kept)."""
    js = [j for j, c in enumerate(columns) if (calc_id, c) in PERCENT_COLUMNS]
    if not js:
        return rows
    return [[_percent(v) if j in js else v for j, v in enumerate(r)] for r in rows]


def percent_values(calc_id: str, values: Any) -> Any:
    """A progress event's ``values`` {column: value} with the PERCENT_COLUMNS of ``calc_id`` x 100 (a new dict)."""
    if not isinstance(values, dict) or not any((calc_id, k) in PERCENT_COLUMNS for k in values):
        return values
    return {k: _percent(v) if (calc_id, k) in PERCENT_COLUMNS else v for k, v in values.items()}


def column_unit(name: str) -> tuple[str, str]:
    for suf, unit, qty in _SUFFIX_UNITS:
        if name.endswith(suf):
            return unit, qty
    if name == "slip":
        return "", "slip"
    return "", ""


class Femm5Session(JobSession):
    def __init__(self, backend: Femm5Backend, job_dir: Path, template: str, params: dict, meta_hint: dict):
        self.backend = backend
        self.job_dir = job_dir
        self.template = template
        self.params = params
        self.meta_hint = meta_hint
        self.link = None
        self.meta: dict = {}
        self.model = (job_dir / f"{template}.fem").as_posix()

    @property
    def connected(self) -> bool:
        return self.link is not None and getattr(self.link, "connected", True)

    def context(self):
        if not femm_agent_importable():
            return contextlib.nullcontext()
        from femm_agent import plotting

        return plotting.dark_companions(self.backend.dark_images)

    def start(self) -> None:
        self.link = self.backend.engine_factory(str(self.job_dir))

    def build(self) -> dict:
        from femm_agent import templates

        self.meta = templates.build(self.link, self.template, self.model, **self.params)
        return {**self.meta, "model_file": f"{self.template}.fem"}

    def solve(self) -> dict:
        from femm_agent import experiments

        t0 = time.time()
        self.link.call("mi_analyze", 1, timeout=self.backend.solve_timeout)
        self.link.call("mi_loadsolution")
        out: dict[str, Any] = {"solve_s": round(time.time() - t0, 3), "probe": None}
        pt = self.meta.get("probe_gap_point")
        if isinstance(pt, (list, tuple)) and len(pt) == 2:
            try:
                pv = experiments.Ops(self.link).point(float(pt[0]), float(pt[1]))
                out["probe"] = {"point": list(pt), "B_T": math.hypot(experiments.as_float(pv["B1"]),
                                                                     experiments.as_float(pv["B2"]))}
            except Exception as e:
                out["probe_error"] = f"{type(e).__name__}: {e}"
        from .solve_facts import collect

        try:
            out["facts"] = collect(self.link, self.model, self.meta)
        except Exception as e:                 # noqa: BLE001 - the sheet then lacks these rows, the job goes on
            out["facts_error"] = f"{type(e).__name__}: {e}"
        return out

    def health(self) -> dict:
        from femm_agent import diagnostics

        hc = diagnostics.run(self.link, self.model, not_applicable=self.meta.get("health_not_applicable"))
        return {"checks": [{**c, "verdict": verdict_of_check(c)} for c in hc["checks"]], "summary": hc["summary"],
                "facts": hc["facts"]}

    def field(self) -> dict:
        from femm_agent import experiments, femfile

        from .field import build_field_bundle

        out: dict[str, Any] = {"bundle": None, "png": None}
        try:
            snap = experiments.field_snapshot(self.link, self.job_dir / "field_B.png")
            out.update({"png": _rel(self.job_dir, snap.get("png")), "B_max_T": snap.get("B_max_T"),
                        "B_p99_T": snap.get("B_p99_T"), "elements": snap.get("elements"), "nodes": snap.get("nodes")})
        except Exception as e:
            out["png_error"] = f"{type(e).__name__}: {e}"
        ans = femfile.solution_path(self.model)
        try:
            motion = self.meta.get("motion") if isinstance(self.meta.get("motion"), dict) else {}
            info = build_field_bundle(ans, self.job_dir / FIELD_BUNDLE,
                                      live_b=lambda: experiments.Ops(self.link).bulk()["B"],
                                      rotor_groups=[int(g) for g in self.meta.get("rotate_groups") or []],
                                      moving_groups=[int(g) for g in motion.get("groups") or []
                                                     if isinstance(g, (int, float))])
            out["bundle"] = FIELD_BUNDLE
            out["bundle_info"] = info
            out["absent"] = info["absent"]
            out.setdefault("B_max_T", info["B_max_T"])
            out.setdefault("B_p99_T", info["B_p99_T"])
            out.setdefault("elements", info["elements"])
            out.setdefault("nodes", info["nodes"])
            out["bundle_B_max_T"] = info["B_max_T"]
        except Exception as e:
            out["bundle_error"] = f"{type(e).__name__}: {e}"
        if out["bundle"] is None and out["png"] is None:
            raise RuntimeError(out.get("bundle_error") or out.get("png_error") or "no field output")
        return out

    def run_calculation(self, calc_id: str, options: dict, progress: ProgressCallback) -> dict:
        from femm_agent import experiments_core

        from ... import offers

        # the job engine is closed after the last calculation and health / field ran before them, so no
        # calculation needs the closing re-solve of the restored model
        def forward(ev: dict) -> None:            # progress values in the units table_columns states
            progress({**ev, "values": percent_values(calc_id, ev["values"])} if "values" in ev else ev)

        with experiments_core.progress(forward), experiments_core.final_solve(False):
            return offers.run_offer(self.link, calc_id, options, self.meta, self.job_dir, self.model)

    def headline(self, calc_id: str, raw: dict) -> list[dict]:
        from ... import offers

        return offers.headline(calc_id, raw, self.meta)

    def table_columns(self, calc_id: str, columns: list[str]) -> list[Column]:
        return [Column(c, *PERCENT_COLUMNS[(calc_id, c)]) if (calc_id, c) in PERCENT_COLUMNS else Column(c, *column_unit(c))
                for c in columns]

    def table_rows(self, calc_id: str, columns: list[str], rows: list[list[Any]]) -> list[list[Any]]:
        return percent_rows(calc_id, columns, rows)

    def finalize(self, res: dict, raw_results: dict, chosen: list, state: str) -> dict:
        from femm_agent import __version__ as femm_agent_version
        from femm_agent import health, reporting

        from ... import offers

        meta = res.get("meta") or self.meta_hint
        estimates = offers.estimate_rows(meta, raw_results, dict(chosen), res.get("probe"))
        checks = (res.get("health") or {}).get("checks") or []
        doubts = reporting.doubts(experiments=list(raw_results.values()), checks=checks,
                                  health_run=bool(res.get("health")) if state == "done" else False,
                                  estimates=[{"name": e["key"], **e} for e in estimates])
        verdicts = {}
        if estimates:
            verdicts["estimates"] = health.verdict([{"ok": e["verdict"] == "PASS" or
                                                     (None if e["verdict"] in ("CHECK", "INFO") else False)}
                                                    for e in estimates])
        snippet = offers.snippet(self.template, self.params, chosen, meta, femm_agent_version, self.job_dir.name)
        return {"estimates": estimates, "doubts": doubts, "snippet": snippet, "verdicts": verdicts}

    def output_data(self, job_id: str, res: dict) -> OutputData:
        from .output import femm_output_data

        return femm_output_data(job_id, res)

    def hint_for(self, error: Exception) -> str | None:
        try:
            from femm_agent.tools._common import hint_for

            return hint_for(error)
        except Exception:
            return None

    def close(self) -> None:
        lk, self.link = self.link, None
        if lk is not None:
            try:
                lk.close()
            except Exception:
                pass

    def kill(self) -> None:
        kill_link(self.link)


def _rel(root: Path, path: Any) -> str | None:
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return None
