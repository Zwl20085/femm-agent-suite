"""Reporting tools: live health check, markdown reports, A/B comparison, file summaries, field maps."""
from __future__ import annotations

import itertools
import json
import time
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from .. import diagnostics, experiments, femfile, reporting
from ..sessions import Session
from ._common import ToolContext, ToolInputError, envelope, run_tool, session_estimates
from .document import SOLUTION_EXT, output_path, save_document
from .geometry import MODEL_EXTENSIONS


# formats matplotlib writes; any other suffix ("motor_1.5mm") is part of the name and gets .png
IMAGE_SUFFIXES = (".png", ".svg", ".svgz", ".pdf", ".jpg", ".jpeg", ".eps", ".ps", ".tif", ".tiff", ".webp")
REPORT_SECTIONS = ("model", "health", "field", "experiments")


def _saved_model(s: Session) -> str:
    """Path of the saved current document (saves into the work dir if it was never saved)."""
    return s.document or save_document(s)


def _new_folder(p: Path) -> Path:
    """Create ``p``, or ``p-2``, ``p-3``, ... when it exists: a second report in the same second keeps the first."""
    for n in itertools.count(1):
        d = p if n == 1 else p.with_name(f"{p.name}-{n}")
        try:
            d.mkdir(parents=True)
            return d
        except FileExistsError:
            continue
    raise AssertionError("unreachable")


def register(mcp: Any, ctx: ToolContext) -> None:

    @mcp.tool()
    def femm_health_check(checks: list[str] | None = None, rotor_groups: list[int] | None = None,
                          stator_groups: list[int] | None = None, force_groups: list[int] | None = None,
                          reaction_groups: list[int] | None = None, flux_lines: list[list[list[float]]] | None = None,
                          b_limit: float = 1.8, not_applicable: dict[str, str] | None = None,
                          session: str = "main") -> dict:
        """Judge the loaded magnetics solution against physics invariants (model saved, femm_solve done).
        `checks`: subset of mesh, precision, energy, saturation, boundary, torque, force, ac, flux, pm
        (default: all that apply). Torque: WST on `rotor_groups` vs minus `stator_groups`; force:
        `force_groups` vs `reaction_groups`; `flux_lines`: two cuts [[[x1,y1],[x2,y2]], [[x3,y3],[x4,y4]]]
        that must carry equal flux; `b_limit`: saturation threshold, T. `not_applicable`: {rule_name:
        reason} for rules that do not apply by design (still computed, listed with ok=null; templates
        return it as health_not_applicable; unknown names are an input error; femm_report reuses it).
        Returns {checks: [{name,
        ok, value, expected, tolerance, message}], summary, facts}; summary.verdict PASS (none failed, >= 1
        passed, none inconclusive), CHECK (nothing applicable or some ok=null) or FAIL. Marks the session
        `checked` until the next solve/load. Self-consistent wrong models pass: also compare a key number
        with femm_estimate(name, args, fem_value=...)."""
        def go(s: Session) -> Any:
            if s.physics != "magnetics":
                raise ToolInputError("femm_health_check covers magnetics models", "Open a .fem model and solve it.")
            path = _saved_model(s)
            res = diagnostics.run(s.link, path, checks, rotor_groups=rotor_groups, stator_groups=stator_groups,
                                  force_groups=force_groups, reaction_groups=reaction_groups, flux_lines=flux_lines,
                                  b_limit=b_limit, not_applicable=not_applicable)
            s.checked = True
            # femm_report on the same model reuses this (validated) map unless it is given its own
            s.notes["health_not_applicable"] = {"document": path,
                                                "map": diagnostics.check_not_applicable(not_applicable)}
            return res
        return run_tool(ctx, session, go, need="solution")

    @mcp.tool()
    def femm_report(title: Annotated[str, Field(description="Report title.")] = "FEMM analysis report", include: list[str] | None = None,
                    experiment_files: list[str] | None = None, zoom: list[float] | None = None,
                    notes: str | None = None, not_applicable: dict[str, str] | None = None,
                    session: str = "main") -> dict:
        """Write report.md + report.json (+ figures/field_B.png) to <work_dir>/reports/<YYYYMMDD-HHMMSS>/. Needs a
        model; the health and field sections also need a magnetics solution (femm_solve), else they are skipped
        and named in `warnings`. `include` (default all): model, health, field, experiments; `experiment_files`:
        result .json paths (default this session's experiments); `zoom` [xmin,xmax,ymin,ymax] for the |B| map;
        `notes` free text. `not_applicable`: {rule_name: reason} for the health section as in femm_health_check;
        omitted: the map the last femm_health_check on this model was given (result `health_not_applicable`
        says which). Returns the written paths, warnings,
        experiments_included and `doubts`: reasons not to
        take the numbers at face value ("health check not run on this session", "no analytic estimate
        attached", "planar depth left at default", experiments with failing checks). Relay every doubt to the
        user (they are also at the top of report.md)."""
        inc = set(include or REPORT_SECTIONS)
        if inc - set(REPORT_SECTIONS):
            def bad_include() -> None:
                raise ToolInputError(f"unknown report section {', '.join(sorted(inc - set(REPORT_SECTIONS)))}",
                                     f"Use include with some of {', '.join(REPORT_SECTIONS)}.")
            return {**envelope(bad_include), "session": session}
        pre = envelope(lambda: diagnostics.check_not_applicable(not_applicable))     # refused before FEMM
        if not pre["ok"]:
            return {"ok": False, "session": session, **{k: v for k, v in pre.items() if k != "ok"}}
        na_given = pre["result"] if not_applicable is not None else None

        def go(s: Session) -> Any:
            out_dir = _new_folder(s.work_dir / "reports" / time.strftime("%Y%m%d-%H%M%S"))
            summary = checks = None
            depth_summary = None
            figs: list[tuple[str, str]] = []
            warnings: list[str] = []
            na_used: dict | None = None
            if s.physics:
                path = _saved_model(s)
                sol = femfile.solution_path(path)
                try:
                    depth_summary = femfile.parse_file(sol if (s.solved and sol.is_file()) else path).summary()
                except Exception as e:
                    warnings.append(f"model summary unreadable: {e}")
                if "model" in inc:
                    summary = depth_summary
                if s.solved and s.physics == "magnetics":
                    if "health" in inc:
                        if na_given is not None:
                            na_used = {"map": na_given, "source": "argument"}
                        else:
                            last = s.notes.get("health_not_applicable") or {}
                            same = last.get("document") == path
                            na_used = {"map": dict(last.get("map") or {}) if same else {},
                                       "source": "last femm_health_check on this model" if same else "none"}
                        try:
                            checks = diagnostics.run(s.link, path, not_applicable=na_used["map"])["checks"]
                        except Exception as e:
                            warnings.append(f"health check skipped: {e}")
                    if "field" in inc:
                        try:
                            snap = experiments.field_snapshot(s.link, out_dir / "field_B.png", zoom=zoom)
                            if snap.get("png"):
                                figs.append((f"|B| (max {snap['B_max_T']:.3g} T, {snap['elements']} elements)", snap["png"]))
                        except Exception as e:
                            warnings.append(f"field map skipped: {e}")
                elif "health" in inc or "field" in inc:
                    warnings.append("no solution loaded: health and field sections skipped (call femm_solve)"
                                    if s.physics == "magnetics" else
                                    f"health and field sections cover magnetics only: skipped for this {s.physics} model "
                                    "(use femm_check_rule and femm_estimate)")
            exps = []
            if "experiments" in inc:
                for f in (experiment_files or s.notes.get("experiments", [])):
                    try:
                        exps.append(json.loads(Path(f).read_text(encoding="utf-8")))
                    except Exception as e:
                        warnings.append(f"could not read {f}: {e}")
            # before the report is written: these know the session (health run or not, estimates), report.md does not
            ran_health = bool(s.checked or checks)
            doubt_list = reporting.doubts(experiments=exps, checks=checks or [], model_summary=depth_summary,
                                          health_run=ran_health if s.physics == "magnetics" else None,
                                          estimates=session_estimates(ctx, s))
            res = reporting.build_report(out_dir, title, model_summary=summary, experiments=exps, checks=checks or [],
                                         figures=figs, notes=notes, doubts=doubt_list)
            res["warnings"] = warnings
            res["experiments_included"] = len(exps)
            if na_used is not None:
                res["health_not_applicable"] = na_used
            res["doubts"] = doubt_list
            return res
        return run_tool(ctx, session, go)

    @mcp.tool()
    def femm_compare_results(a: str, b: Annotated[str, Field(description="Second result: path to an experiment .json file, or JSON text.")], rtol: float = 0.02, label_a: Annotated[str, Field(description="Name of result a in the comparison.")] = "A", label_b: Annotated[str, Field(description="Name of result b in the comparison.")] = "B") -> dict:
        """A/B comparison of two experiment results `a`, `b` (.json paths or JSON text): every numeric
        summary value and common column. Rows match on the first column; when it repeats, on
        circuit + current, id + iq, speed + torque, else by order; phasors as complex. For
        mesh refinements, rotate vs air-gap element, two designs. Differences above `rtol` are
        flagged; no common row: no match. `doubts`: failed checks, default depth, no analytic
        reference. A match of two unchecked results proves nothing."""
        return envelope(lambda: reporting.compare_results(a, b, rtol, label_a, label_b))

    @mcp.tool()
    def femm_file_summary(path: Annotated[str, Field(description="FEMM model or solution file (absolute path).")], arrays: bool = False) -> dict:
        """Parse a FEMM text file offline (no engine): .fem/.fee/.feh/.fec models or .ans/.res/.anh/.anc
        solutions. Returns problem definition, materials (with use counts, nonlinear/magnet flags),
        boundaries (type names, segment counts), circuits (net turns), groups, counts, bounding box,
        magnets. arrays=True on a solution also writes <stem>_mesh.npz (nodes, elements) next to it."""
        def go() -> Any:
            p = Path(path)
            if not p.is_file():
                raise ToolInputError(f"no such file: {path}", "Pass an absolute path to a FEMM model or solution file.")
            if p.suffix.lower() not in (*MODEL_EXTENSIONS, *SOLUTION_EXT):
                raise ToolInputError(f"{p.name} is not a FEMM model or solution file",
                                     "Use a .fem/.fee/.feh/.fec model or a .ans/.res/.anh/.anc solution.")
            m = femfile.parse_file(p)
            out = m.summary()
            if arrays and m.solution is not None:
                import numpy as np

                npz = p.with_name(p.stem + "_mesh.npz")
                np.savez_compressed(npz, nodes=m.nodes(), elements=m.elements())
                out["arrays"] = {"npz": str(npz), "nodes_shape": list(m.nodes().shape),
                                 "elements_shape": list(m.elements().shape)}
            return out
        return envelope(go)

    @mcp.tool()
    def femm_animate_rotation(rotate_groups: list[int], start: float = 0.0, stop: float = 90.0, steps: int = 24,
                              angles: list[float] | None = None, method: str = "rotate",
                              gap_boundary: str | None = None, center: list[float] | None = None,
                              torque_groups: list[int] | None = None, zero_currents: bool = False,
                              fps: Annotated[float, Field(description="GIF frames per second.")] = 8.0, b_max: float | None = None, levels: int = 20,
                              png_frames: bool = False, zoom: list[float] | None = None,
                              gap_side: str = "inner", session: str = "main") -> dict:
        """Rotor-rotation GIF of the open planar magnetics model: one magnetostatic solve per angle (not
        a transient), |B| map with a FIXED colour scale and flux lines at FIXED levels across frames,
        angle and torque per frame. Angles (mech deg): `angles`, or `steps` frames from `start` towards
        `stop`, end excluded (stop = start + 360/poles loops one electrical period). Rotor options as
        femm_experiment_torque_vs_angle (method, rotate_groups, center, torque_groups, gap_boundary,
        gap_side). `zero_currents` = open circuit; `b_max` (T) fixes the colour scale (default 99.5th
        percentile); `levels` flux lines; `zoom` [xmin, xmax, ymin, ymax]; `png_frames` also writes the
        frames. Model restored and re-solved, session left unchecked. Returns paths (files.gif, csv,
        json), animation {frames, b_max_T, flux_levels} and rows [angle, torque, B max, elements], never
        frame arrays. Needs matplotlib. Example: femm_animate_rotation(rotate_groups=[1], method='age',
        gap_boundary='AGE', stop=90, steps=24)."""
        from .. import animation
        from .experiments import _run, _xy

        def go(s: Session) -> Any:
            angs = animation.frame_angles(start, stop, steps, angles)
            return _run(s, animation.animate_rotation, angles=angs, rotate_groups=rotate_groups, method=method,
                        gap_boundary=gap_boundary, center=_xy(center), torque_groups=torque_groups,
                        zero_currents=zero_currents, fps=fps, b_max=b_max, levels=levels, png_frames=png_frames,
                        zoom=zoom, gap_side=gap_side)
        return run_tool(ctx, session, go, need="document")

    @mcp.tool()
    def femm_plot_field(path: Annotated[str | None, Field(description="Image to write (.png, .svg, .pdf).")] = None, zoom: list[float] | None = None, save_arrays: bool = False,
                        session: str = "main") -> dict:
        """|B| colour map of the loaded magnetics solution rendered from the bulk mesh arrays (works
        headless, no GUI screenshot). `zoom` = [xmin, xmax, ymin, ymax] in problem units; default file
        <work_dir>/field_B.png; save_arrays also writes the nodes/elements/B arrays as .npz."""
        def go(s: Session) -> Any:
            if s.physics != "magnetics":
                raise ToolInputError(f"femm_plot_field draws |B| of magnetics models, this session has {s.physics}",
                                     "Use femm_make_plot, femm_field_stats or femm_mesh_arrays for the other physics.")
            if zoom and len(zoom) != 4:
                raise ToolInputError(f"zoom must be [xmin, xmax, ymin, ymax], got {zoom!r}", "Pass four numbers.")
            p = output_path(s, path) if path else s.work_dir / "field_B.png"
            if p.suffix.lower() not in IMAGE_SUFFIXES:
                p = p.with_name(p.name + ".png")
            p.parent.mkdir(parents=True, exist_ok=True)
            npz = p.with_suffix(".npz") if save_arrays else None
            return experiments.field_snapshot(s.link, p, npz, zoom=zoom)
        return run_tool(ctx, session, go, need="solution")
