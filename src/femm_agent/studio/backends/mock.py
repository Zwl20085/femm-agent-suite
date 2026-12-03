"""The mock backend: deterministic, SYNTHETIC, no solver.

It exists for offline tests, UI development and demos. Every number it returns comes from the
closed-form model in ``mock_model`` (a made-up potential on a real triangle mesh and made-up machine
constants), never from a field solution, and everything it returns says so: ``synthetic: true`` in the
capabilities, the ModelView, the field bundle, the tables and the Output Data, plus a doubt on every job.

Delays (``build_delay``, ``solve_delay``, ``step_delay``, seconds) imitate a solver's pacing for the UI;
tests set them to zero.
"""
from __future__ import annotations

import csv
import json
import math
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from ..protocol.fields import b_stats, field_arrays, write_field
from ..protocol.schema import (AirGap, Block, Calculation, CalcOption, Circuit, Column, Excitations, FieldSetMeta, Geometry,
                               Material, ModelView, OutputData, Quantity)
from . import mock_model as mm
from .air_gap import air_gap_from_meta
from .base import Backend, BackendInputError, JobSession, ProgressCallback, check_options
from .region_stats import region_b_stats
from .png import colormap, write_png

TEMPLATE = "mock_spm"
SYNTHETIC_NOTE = "SYNTHETIC: made-up analytic field and machine constants (mock backend), not a finite-element solution"
FIELD_BUNDLE = "field.hpb"
PNG_SIZE = 480


def _opt(name: str, label: str, type_: str, default: Any, unit: str = "-", **kw: Any) -> dict[str, Any]:
    return {"name": name, "label": label, "type": type_, "default": default, "unit": unit, **kw}


def offers(m: mm.Machine) -> list[dict[str, Any]]:
    """The calculations the mock offers (synthetic formulas, see ``MockSession.run_calculation``)."""
    return [
        {"id": "cogging", "title": "Cogging torque (synthetic)",
         "description": "Synthetic sinusoidal cogging torque over one cogging period (no solver).",
         "options": [_opt("steps", "steps", "int", 61, "1", min=13, max=361)],
         "chart": {"x": "angle_deg", "y": "cogging_torque_Nm", "xlabel": "rotor angle (deg mech)",
                   "ylabel": "cogging torque (N*m)"}, "default": True},
        {"id": "back_emf", "title": "Back-EMF (synthetic)",
         "description": "Synthetic phase EMF with 3rd and 5th harmonics over one electrical period.",
         "options": [_opt("rpm", "speed", "float", 1500.0, "rpm", min=1.0, max=100000.0),
                     _opt("steps", "steps", "int", 37, "1", min=6, max=361)],
         "chart": {"x": "angle_deg", "y": "emf_A_V", "xlabel": "rotor angle (deg mech)", "ylabel": "EMF A (V)"},
         "default": False},
        {"id": "torque_vs_angle", "title": "Torque vs current angle (synthetic)",
         "description": "dq torque 3/2 p (psi_m i_q + (Ld - Lq) i_d i_q) with synthetic constants.",
         "options": [_opt("current", "current", "float", m.current, "A", min=0.0, max=10000.0),
                     _opt("steps", "steps", "int", 19, "1", min=3, max=361)],
         "chart": {"x": "current_angle_deg", "y": "torque_Nm", "xlabel": "current angle (deg elec)",
                   "ylabel": "torque (N*m)"}, "default": False},
    ]


COLUMN_UNITS = {"angle_deg": ("deg", "rotor angle (mechanical)"), "cogging_torque_Nm": ("N*m", "cogging torque"),
                "emf_A_V": ("V", "phase EMF"), "emf_B_V": ("V", "phase EMF"), "emf_C_V": ("V", "phase EMF"),
                "psi_A_Wb": ("Wb", "flux linkage"), "current_angle_deg": ("deg", "current angle (electrical)"),
                "i_d_A": ("A", "d-axis current"), "i_q_A": ("A", "q-axis current"), "torque_Nm": ("N*m", "torque"),
                "region": ("", "current region (text: field weakening when i_d < 0, field strengthening when i_d > 0, else q axis)")}


def _air_gap(meta: dict, units: str) -> AirGap | None:
    gap = air_gap_from_meta(meta, units)
    return AirGap.from_dict(gap) if gap else None


class MockBackend(Backend):
    name = "mock"
    label = "Mock (synthetic)"
    synthetic = True

    def __init__(self, build_delay: float = 0.05, solve_delay: float = 0.3, step_delay: float = 0.04):
        self.build_delay = build_delay
        self.solve_delay = solve_delay
        self.step_delay = step_delay
        self.dark_images = True

    def available(self) -> bool:
        return True

    def doctor(self) -> dict:
        return {"checks": [{"name": "mock backend", "status": "PASS", "ok": True,
                            "detail": "synthetic backend, no solver needed", "fix": ""}], "summary": SYNTHETIC_NOTE}

    def capabilities(self) -> dict:
        return {**super().capabilities(), "solver": None, "templates": True, "notes": [SYNTHETIC_NOTE]}

    def catalogue(self) -> dict:
        return {"families": [{"family": "synthetic", "templates": [
            {"name": TEMPLATE, "family": "synthetic", "title": "Synthetic slotted PM machine (mock, no solver)",
             "summary": "Parametric slotted surface-PM cross-section with a real triangle mesh and an analytic "
                        "field. For UI development and tests; every number is synthetic."}]}]}

    def describe(self, template: str) -> dict:
        if template != TEMPLATE:
            raise BackendInputError(f"no template {template!r}", f"The mock backend has one template: {TEMPLATE}.",
                                    status=404)
        return {"name": TEMPLATE, "family": "synthetic", "title": "Synthetic slotted PM machine (mock, no solver)",
                "description": "Slotted surface-PM machine drawn and meshed for real, with a made-up analytic "
                               "potential A = -A0 sin(pi (r - r_in) / (r_out - r_in)) cos(p theta). " + SYNTHETIC_NOTE,
                "units": "millimeters", "groups": ["stator", "rotor", "magnets", "geometry", "winding", "excitation",
                                                   "mesh", "solver"],
                "aliases": {}, "returns": "metadata: slots, poles, circuits A/B/C, mesh size; synthetic: true",
                "synthetic": True, "parameters": [dict(p) for p in mm.PARAMETERS]}

    def validate(self, template: Any, params: Any) -> dict:
        if template != TEMPLATE:
            raise BackendInputError(f"unknown template {template!r}", f"The mock backend has one template: {TEMPLATE}.")
        try:
            return mm.validate(params)
        except mm.MachineError as e:
            raise BackendInputError(str(e), e.hint, field=e.field) from None

    def preview(self, template: str, params: dict, work_dir: Path) -> dict:
        m = mm.machine(self.validate(template, params))
        if self.build_delay:
            time.sleep(self.build_delay)
        geom = mm.page_geometry(m)
        meta = self._meta(m)
        offer_list = offers(m)
        return {"family": "synthetic", "geometry": geom, "meta": meta, "offers": offer_list,
                "model_view": self._model_view(m, params, geom, meta, offer_list).to_dict()}

    def _meta(self, m: mm.Machine) -> dict:
        k = mm._cells_per_slot(m)
        return {"kind": TEMPLATE, "units": "millimeters", "synthetic": True, "note": SYNTHETIC_NOTE,
                "depth_mm": m.depth, "slots": m.slots, "poles": m.poles, "pole_pairs": m.pole_pairs,
                "circuits": ["A", "B", "C"], "turns_per_slot": m.turns_per_slot, "current": m.current,
                "radii_mm": {"shaft": m.shaft_r, "rotor": m.rotor_r, "magnet": m.r_magnet, "bore": m.r_bore,
                             "slot_bottom": m.r_slot_bottom, "outer": m.stator_or},
                "mesh_estimate": {"elements": 2 * k * m.slots * max(6, round(m.mesh_elements / (2 * k * m.slots))),
                                  "threshold": 2_000_000, "large": False, "warning": None}}

    def _model_view(self, m: mm.Machine, params: dict, geom: dict, meta: dict, offer_list: list) -> ModelView:
        mats = [Material(name, mm.MATERIALS[name],
                         tuple(Quantity(k, label, v, unit) for k, label, v, unit in mm.MATERIAL_PROPERTIES.get(name, [])))
                for name in mm.MATERIALS if any(lab["material"] == name for lab in geom["labels"])]
        circuits = []
        for ph in ("A", "B", "C"):
            labs = [lab for lab in geom["labels"] if lab["circuit"] == ph]
            circuits.append(Circuit(ph, "series", m.current, ph, float(sum(abs(lab["turns"]) for lab in labs)),
                                    tuple(lab["index"] for lab in labs)))
        winding = (Quantity("slots", "slots", m.slots), Quantity("poles", "poles", m.poles),
                   Quantity("turns_per_slot", "turns per slot", m.turns_per_slot),
                   Quantity("q", "slots per pole per phase q", m.slots / (3 * m.poles)))
        op = (Quantity("current", "phase current amplitude", m.current, "A"),
              Quantity("depth", "stack length", m.depth, "mm"))
        calcs = tuple(Calculation(o["id"], o["title"], o["description"], o["default"],
                                  tuple(CalcOption.from_dict(x) for x in o["options"]), o["chart"]) for o in offer_list)
        return ModelView("mock", True, TEMPLATE, mm.validate(params), Geometry.from_dict(geom), tuple(mats),
                         Excitations(tuple(circuits), ("A", "B", "C"), winding), op, calcs, meta,
                         (SYNTHETIC_NOTE,), air_gap=_air_gap(meta, geom["units"])).validate()

    def clean_options(self, offer: dict, options: Any) -> dict:
        return check_options(offer, options)

    def open_job(self, job_dir: Path, template: str, params: dict, meta: dict) -> "MockSession":
        return MockSession(self, Path(job_dir), template, params)


class MockStopped(RuntimeError):
    hint = "The job was cancelled."


class MockFailure(RuntimeError):
    """The error the mock raises on request (parameter ``fail_at``): SYNTHETIC, to test the failed state."""
    hint = "This failure was requested: set fail_at to never (Calculation tab, Solver group) to run the job normally."


class MockSession(JobSession):
    def __init__(self, backend: MockBackend, job_dir: Path, template: str, params: dict):
        self.backend = backend
        self.job_dir = job_dir
        self.template = template
        self.m = mm.machine(params)
        self.stopped = threading.Event()
        self.closed = False
        self.mesh: mm.Mesh | None = None
        self.A: np.ndarray | None = None
        self.B: np.ndarray | None = None

    @property
    def connected(self) -> bool:
        return not self.stopped.is_set() and not self.closed

    def _fail(self, stage: str) -> None:
        if self.m.fail_at == stage:
            raise MockFailure(f"SYNTHETIC failure at the {stage} stage (mock parameter fail_at = {stage})")

    def _sleep(self, s: float) -> None:
        if s > 0 and self.stopped.wait(s):
            raise MockStopped("mock solver stopped")
        if self.stopped.is_set():
            raise MockStopped("mock solver stopped")

    def build(self) -> dict:
        self._sleep(self.backend.build_delay)
        self._fail("build")
        self.mesh = mm.build_mesh(self.m)
        return {**self.backend._meta(self.m), "elements": len(self.mesh.triangles), "nodes": len(self.mesh.nodes)}

    def solve(self) -> dict:
        t0 = time.time()
        self._sleep(self.backend.solve_delay)
        self._fail("solve")
        self.A = mm.potential(self.m, self.mesh.nodes)
        self.B = mm.element_b(self.mesh.nodes, self.mesh.triangles, self.A)
        return {"solve_s": round(time.time() - t0, 3), "probe": None}

    def health(self) -> dict:
        self._fail("health")
        tri, B = self.mesh.triangles, self.B
        bmag = np.hypot(B[:, 0], B[:, 1])
        jump = normal_b_jump(self.mesh.nodes, tri, B)
        ring = len(self.mesh.radii)
        n_theta = self.mesh.n_theta
        edge_a = np.abs(np.concatenate([self.A[:n_theta], self.A[(ring - 1) * n_theta:]])).max()
        checks = [
            {"name": "normal B continuity", "ok": bool(jump <= 1e-9 * max(bmag.max(), 1e-30)), "value": jump, "limit": "1e-9 x |B|max",
             "detail": f"largest jump of B.n across interior edges {jump:.3g} T (curl of a continuous A: zero up to "
                       "rounding)"},
            {"name": "A = 0 on the outer and inner circles", "ok": bool(edge_a <= 1e-12), "value": float(edge_a),
             "detail": f"max |A| on the boundary rings {edge_a:.3g} Wb/m"},
            {"name": "|B| max plausible", "ok": bool(bmag.max() <= 2.5), "value": float(bmag.max()), "limit": 2.5,
             "detail": f"|B| max {bmag.max():.4g} T"},
        ]
        failed = [c["name"] for c in checks if not c["ok"]]
        summary = {"verdict": "FAIL" if failed else "PASS", "passed": len(checks) - len(failed), "failed": len(failed),
                   "failing": failed, "synthetic": True}
        return {"checks": checks, "summary": summary,
                "facts": {"elements": int(len(tri)), "nodes": int(len(self.mesh.nodes)), "synthetic": True}}

    def field(self) -> dict:
        self._fail("field")
        arrays = field_arrays(self.mesh.nodes, self.mesh.triangles, self.B, self.mesh.block, self.A)
        bmax, bp99 = b_stats(arrays["B"])
        blocks = tuple(Block(b["index"], b["material"], b["class"], b["circuit"], b["group"], b["turns"])
                       for b in self.mesh.blocks)
        meta = FieldSetMeta(length_unit="mm", problem_type="planar", n_nodes=len(arrays["nodes"]),
                            n_elements=len(arrays["triangles"]), blocks=blocks, B_max_T=bmax, B_p99_T=bp99,
                            source="mock analytic potential: A at nodes, B = curl of the linear interpolant",
                            synthetic=True, depth=self.m.depth, depth_unit="mm", notes=(SYNTHETIC_NOTE,))
        t0 = time.perf_counter()
        nbytes = write_field(self.job_dir / FIELD_BUNDLE, arrays, meta)
        write_s = time.perf_counter() - t0
        png = self._png(bmax)
        regions = region_b_stats(arrays["nodes"], arrays["triangles"], arrays["B"], arrays["block"], blocks, (1,))
        return {"bundle": FIELD_BUNDLE, "png": png, "B_max_T": bmax, "B_p99_T": bp99, "regions": regions,
                "elements": meta.n_elements, "nodes": meta.n_nodes, "absent": {}, "synthetic": True,
                "bundle_info": {"bytes": nbytes, "write_s": round(write_s, 4)}}

    def _png(self, bmax: float) -> str:
        """|B| per element on a pixel grid (element found from the structured mesh), light and dark."""
        mesh, m = self.mesh, self.m
        n = PNG_SIZE
        ext = m.stator_or * 1.02
        xs = np.linspace(-ext, ext, n)
        X, Y = np.meshgrid(xs, -xs)
        R, T = np.hypot(X, Y), np.mod(np.arctan2(Y, X), 2 * math.pi)
        radii, nt = mesh.radii, mesh.n_theta
        j = np.searchsorted(radii, R, side="right") - 1
        inside = (j >= 0) & (j < len(radii) - 1)
        jc = np.clip(j, 0, len(radii) - 2)
        tf = T / (2 * math.pi / nt)
        i = np.minimum(tf.astype(np.int64), nt - 1)
        u = (R - radii[jc]) / (radii[jc + 1] - radii[jc])
        v = tf - i
        first = jc * nt + i
        tri = np.where(v >= u, first, (len(radii) - 1) * nt + first)
        bmag = np.hypot(self.B[:, 0], self.B[:, 1])
        val = np.where(inside, bmag[np.clip(tri, 0, len(bmag) - 1)] / max(bmax, 1e-30), np.nan)
        rgb = colormap(val)
        out = None
        for bg, name in (((255, 255, 255), "field_B.png"), ((30, 30, 30), "field_B.dark.png")):
            img = np.where(inside[..., None], rgb, np.array(bg, dtype=np.uint8))
            p = write_png(self.job_dir / name, img)
            out = out or p
        return "field_B.png"

    # ------------------------------------------------------------------ calculations
    def run_calculation(self, calc_id: str, options: dict, progress: ProgressCallback) -> dict:
        m = self.m
        p = m.pole_pairs
        psi = mm.phase_flux_linkage(m)
        t0 = time.time()
        if calc_id == "cogging":
            n = options["steps"]
            order = math.lcm(m.slots, m.poles)
            period = 360.0 / order
            amp = 0.002 * psi * order          # synthetic amplitude, N*m
            cols = ["angle_deg", "cogging_torque_Nm"]
            f = [lambda a: a, lambda a: amp * math.sin(math.radians(order * a))]
            xs = [period * k / (n - 1) for k in range(n)]
        elif calc_id == "back_emf":
            n = options["steps"]
            w = options["rpm"] / 60.0 * 2 * math.pi * p           # electrical rad/s
            stop = 360.0 / p
            cols = ["angle_deg", "psi_A_Wb", "emf_A_V", "emf_B_V", "emf_C_V"]

            def emf(a: float, shift: float) -> float:
                th = math.radians(p * a) + shift
                return w * psi * (math.cos(th) + 0.06 * 3 * math.cos(3 * th) + 0.03 * 5 * math.cos(5 * th))
            f = [lambda a: a,
                 lambda a: psi * (math.sin(math.radians(p * a)) + 0.06 * math.sin(3 * math.radians(p * a))
                                  + 0.03 * math.sin(5 * math.radians(p * a))),
                 lambda a: emf(a, 0.0), lambda a: emf(a, -2 * math.pi / 3), lambda a: emf(a, 2 * math.pi / 3)]
            xs = [stop * k / n for k in range(n)]                # one period, end point excluded (for the DFT)
        elif calc_id == "torque_vs_angle":
            n = options["steps"]
            cur = options["current"]
            cols = ["current_angle_deg", "i_d_A", "i_q_A", "torque_Nm", "region"]

            def torque(g: float) -> float:
                i_d, i_q = -cur * math.sin(math.radians(g)), cur * math.cos(math.radians(g))
                return 1.5 * p * (psi * i_q + (mm.LD_H - mm.LQ_H) * i_d * i_q)
            f = [lambda g: g, lambda g: -cur * math.sin(math.radians(g)), lambda g: cur * math.cos(math.radians(g)),
                 torque]
            xs = [-90.0 + 180.0 * k / (n - 1) for k in range(n)]
        else:
            raise BackendInputError(f"unknown calculation {calc_id!r}")
        rows = []
        for k, x in enumerate(xs):
            self._sleep(self.backend.step_delay)
            if k == len(xs) // 2:
                self._fail("calculation")             # half way, so the dock shows a partly filled segment
            row = [fn(x) for fn in f]
            if calc_id == "torque_vs_angle":          # a text column (schema 1.2 text_columns)
                row.append("field weakening" if row[1] < 0 else "field strengthening" if row[1] > 0 else "q axis")
            rows.append(row)
            progress({"experiment": calc_id, "step": k + 1, "total": len(xs), "solves": k + 1,
                      "elapsed_s": round(time.time() - t0, 3), "values": dict(zip(cols, row)), "synthetic": True})
        summary = self._summary(calc_id, cols, rows, options, psi)
        progress({"experiment": calc_id, "step": len(xs), "total": len(xs), "done": True,
                  "elapsed_s": round(time.time() - t0, 3)})
        res = {"experiment": calc_id, "columns": cols, "rows": rows, "summary": summary, "synthetic": True,
               "health": [{"name": "synthetic result", "ok": None, "detail": SYNTHETIC_NOTE}],
               "health_summary": {"verdict": "CHECK", "failed": False, "synthetic": True},
               "warnings": [SYNTHETIC_NOTE], "timing": {"total_s": round(time.time() - t0, 3), "solves": len(xs)}}
        res["files"] = self._write_outputs(calc_id, res)
        return res

    def _summary(self, calc_id: str, cols: list[str], rows: list[list[Any]], options: dict, psi: float) -> dict:
        a = np.asarray([[v for v in r if not isinstance(v, str)] for r in rows], dtype=float)    # numbers only
        if calc_id == "cogging":
            t = a[:, 1]
            return {"peak_to_peak_Nm": float(t.max() - t.min()), "period_deg": float(a[-1, 0] - a[0, 0])}
        if calc_id == "back_emf":
            e = a[:, 2]
            spec = np.abs(np.fft.rfft(e)) / len(e) * 2
            fund = spec[1] if len(spec) > 1 else 0.0
            harm = math.sqrt(float((spec[2:] ** 2).sum())) if len(spec) > 2 else 0.0
            return {"emf_peak_V": float(np.abs(e).max()), "emf_rms_V": float(np.sqrt((e ** 2).mean())),
                    "thd_pct": 100.0 * harm / fund if fund else None, "psi_peak_Wb": float(np.abs(a[:, 1]).max()),
                    "rpm": options["rpm"]}
        t = a[:, 3]
        k = int(np.argmax(t))
        return {"peak_torque_Nm": float(t[k]), "angle_at_peak_deg": float(a[k, 0]), "current_A": options["current"],
                "psi_m_Wb": psi, "Ld_H": mm.LD_H, "Lq_H": mm.LQ_H}

    def _write_outputs(self, calc_id: str, res: dict) -> dict:
        d = self.job_dir / calc_id
        d.mkdir(exist_ok=True)
        with open(d / f"{calc_id}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(res["columns"])
            w.writerows(res["rows"])
        files = {"csv": str(d / f"{calc_id}.csv"), "json": str(d / f"{calc_id}.json")}
        (d / f"{calc_id}.json").write_text(json.dumps({**res, "files": files}, indent=1, allow_nan=False), encoding="utf-8")
        return files

    def headline(self, calc_id: str, raw: dict) -> list[dict]:
        s = raw.get("summary") or {}
        v = (raw.get("health_summary") or {}).get("verdict", "CHECK")
        pick = {"cogging": [("peak_to_peak_Nm", "cogging torque peak to peak", "N*m")],
                "back_emf": [("emf_peak_V", "EMF peak", "V"), ("emf_rms_V", "EMF rms", "V"), ("thd_pct", "EMF THD", "%")],
                "torque_vs_angle": [("peak_torque_Nm", "peak torque", "N*m"), ("angle_at_peak_deg", "current angle at peak", "deg")]}
        out = []
        for key, label, unit in pick.get(calc_id, []):
            x = s.get(key)
            if isinstance(x, (int, float)) and math.isfinite(x):
                out.append({"label": label, "value": x, "unit": unit, "verdict": v, "source": f"{calc_id} (synthetic)"})
        return out

    def table_columns(self, calc_id: str, columns: list[str]) -> list[Column]:
        return [Column(c, *COLUMN_UNITS.get(c, ("", ""))) for c in columns]

    def finalize(self, res: dict, raw_results: dict, chosen: list, state: str) -> dict:
        return {"estimates": [], "doubts": [SYNTHETIC_NOTE], "snippet": None, "verdicts": {}}

    def output_data(self, job_id: str, res: dict) -> OutputData:
        from .mock_output import mock_output_data

        return mock_output_data(job_id, res, self.m, offers(self.m))

    def start(self) -> None:
        if self.stopped.is_set():
            raise MockStopped("mock solver stopped")

    def close(self) -> None:
        self.closed = True

    def kill(self) -> None:
        self.stopped.set()


def normal_b_jump(nodes: np.ndarray, tri: np.ndarray, B: np.ndarray) -> float:
    """Largest |B1.n - B2.n| over interior edges shared by two triangles (T)."""
    m = len(tri)
    edges = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    owner = np.tile(np.arange(m), 3)
    key = np.sort(edges, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    ks, os_ = key[order], owner[order]
    same = np.all(ks[1:] == ks[:-1], axis=1)
    i = np.nonzero(same)[0]
    if not len(i):
        return 0.0
    b = ks[i]
    t = nodes[b[:, 1]] - nodes[b[:, 0]]
    nrm = np.column_stack([t[:, 1], -t[:, 0]]) / np.hypot(t[:, 0], t[:, 1])[:, None]
    j1, j2 = os_[i], os_[i + 1]
    return float(np.abs(((B[j1] - B[j2]) * nrm).sum(axis=1)).max())
