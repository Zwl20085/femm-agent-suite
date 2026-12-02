"""Rotor-rotation animation: |B| colour map and flux lines over a sweep of rotor angles, as a GIF.

This is a **sequence of magnetostatic solutions**, one per rotor angle, not a transient
simulation: there are no eddy currents, no motional EMF in conductors and no dynamics; each frame
is the static field for the rotor held at that angle with the currents as set (or zeroed).

:func:`rotation_frames` drives FEMM (through ``link.call`` like the experiments): it works on a saved
copy of the current magnetics document, positions the rotor for each angle with either method the
experiments support (``'rotate'``: rotate the rotor groups and re-mesh; ``'age'``: step the
rotor-side angle of a periodic air-gap element, inner or outer per ``gap_side``, mesh unchanged),
solves, and collects per frame the mesh
(nodes, triangles), |B| per element and the vector potential A at the nodes. The model is restored
afterwards exactly as the experiments restore it (geometry / gap angle back, currents back, saved
to ``restore_path`` and re-solved). With ``'age'`` the rotor-side nodes are rotated for display only,
so the picture shows the rotor turning while FEMM's mesh stayed put.

:func:`render_animation` is pure rendering (numpy + matplotlib + Pillow): a FIXED |B| colour scale
and FIXED flux-line levels (contours of A) across all frames, so frames are comparable, the
geometry outline, and the rotor angle (plus torque when known) on each frame.
:func:`animate_rotation` runs both and returns the usual experiment result plus the GIF path.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Sequence

from . import femfile, plotting
from .experiments import _preflight_rotation, _rotation_sweep
from .experiments_core import (ExperimentInputError, Run, _flat, _restore_currents, _zero_currents, as_float,
                               check_gap_side)


def _colours(theme: str = "light") -> dict[str, Any]:
    """The animation's colours from ``plotting.PALETTES[theme]`` (the same |B| ramp, surface and inks as
    ``plotting.plot_field``; flux lines in the flux / copper orange, the palette's second series)."""
    pal = plotting.palette(theme)
    return {"ramp": pal["ramp"], "flux": pal["series"][1], "ink": pal["ink"], "ink2": pal["ink2"],
            "surface": pal["surface"], "grid": pal["grid"]}


# light values under their former names (callers outside this module may use them)
BLUES = _colours()["ramp"]
FLUX_LINE = _colours()["flux"]
INK = _colours()["ink"]
INK2 = _colours()["ink2"]
SURFACE = _colours()["surface"]


# ============================================================================= geometry helpers (pure)

def model_edges(model: femfile.FemmFile, arc_step_deg: float = 4.0) -> list[dict[str, Any]]:
    """Every segment and arc of a parsed model as a polyline: ``{"pts": [[x, y], ...], "group": g,
    "boundary": name or None, "arc": bool}``; arcs are sampled every ``arc_step_deg`` degrees."""
    pts = model.points()
    names = [b.get("BdryName") for b in model.boundaries()]

    def bname(v: Any) -> str | None:
        try:
            i = int(v)
        except (TypeError, ValueError):
            return None
        return names[i - 1] if 0 < i <= len(names) else None

    out: list[dict[str, Any]] = []
    for r in model.geometry.get("NumSegments", []):
        try:
            a, b = pts[int(r[0])], pts[int(r[1])]
        except (IndexError, ValueError):
            continue
        out.append({"pts": [list(a), list(b)], "group": int(r[5]) if len(r) > 5 else 0,
                    "boundary": bname(r[3]) if len(r) > 3 else None, "arc": False, "nodes": [int(r[0]), int(r[1])]})
    for r in model.geometry.get("NumArcSegments", []):
        try:
            a, b, ang = pts[int(r[0])], pts[int(r[1])], float(r[2])
        except (IndexError, ValueError):
            continue
        n = max(2, int(math.ceil(abs(ang) / max(arc_step_deg, 0.1))))
        poly = [list(p) for p in femfile._arc_samples(a, b, ang, n)]
        out.append({"pts": poly, "group": int(r[6]) if len(r) > 6 else 0,
                    "boundary": bname(r[4]) if len(r) > 4 else None, "arc": True, "nodes": [int(r[0]), int(r[1])]})
    return out


def gap_split_radius(model: femfile.FemmFile, boundary: str, center: Sequence[float] = (0.0, 0.0)) -> float | None:
    """Radius between the inner and outer circles of the air-gap element ``boundary`` (mean of the
    two radii), or None if no arc carries that boundary."""
    cx, cy = float(center[0]), float(center[1])
    radii = sorted({round(math.hypot(e["pts"][0][0] - cx, e["pts"][0][1] - cy), 9)
                    for e in model_edges(model) if e["boundary"] == boundary})
    if not radii:
        return None
    return 0.5 * (radii[0] + radii[-1])


def _rotate(xy, angle_deg: float, center: Sequence[float]):
    import numpy as np

    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)
    p = np.asarray(xy, dtype=float) - np.asarray(center, dtype=float)
    return np.column_stack([c * p[:, 0] - s * p[:, 1], s * p[:, 0] + c * p[:, 1]]) + np.asarray(center, dtype=float)


# ============================================================================= FEMM-driving part

def _nodal_a(run: Run, bulk: dict) -> tuple[Any, str]:
    """A at the mesh nodes: the nodal column of the .ans FEMM just wrote when its node table matches
    the live mesh (exact), else the area-weighted mean of ``mo_getalla`` (element centroids) over
    the elements around each node. Returns (array, source)."""
    import numpy as np

    nodes = bulk["nodes"]
    try:
        # only the node table of the .ans (femfile.read_solution_nodes stops before the element table)
        nd = femfile.read_solution_nodes(femfile.solution_path(run.model_path))
        if nd.ndim == 2 and nd.shape[0] == nodes.shape[0] and nd.shape[1] >= 3 and \
                np.allclose(nd[:, :2], nodes, atol=1e-6, rtol=1e-6):
            return nd[:, 2].astype(float), "ans"
    except Exception:
        pass
    a_el = np.asarray(run.ops.real_array("mo_getalla"), dtype=float)
    if a_el.shape[0] != bulk["tri"].shape[0]:
        raise ExperimentInputError("mo_getalla returned a different element count than mo_getallelements",
                                   "Re-solve the model (femm_solve) and retry.")
    w = bulk["area"].astype(float)
    num = np.zeros(len(nodes))
    den = np.zeros(len(nodes))
    for k in range(3):
        np.add.at(num, bulk["tri"][:, k], a_el * w)
        np.add.at(den, bulk["tri"][:, k], w)
    return num / np.where(den > 0, den, 1.0), "mo_getalla (averaged to nodes)"


def rotation_frames(link, angles: Sequence[float], rotate_groups: Sequence[int] = (1,), *, method: str = "rotate",
                    gap_boundary: str | None = None, center: Sequence[float] = (0.0, 0.0),
                    torque_groups: Sequence[int] | None = None, zero_currents: bool = False, out_dir=None,
                    restore_path=None, solve_timeout: float | None = 600.0, tag: str | None = None,
                    gap_side: str = "inner") -> dict[str, Any]:
    """Solve the model at each rotor angle (mechanical degrees) and collect the frames.

    A sequence of magnetostatic solutions, not a transient simulation. ``method='rotate'`` rotates
    ``rotate_groups`` about ``center`` and re-meshes each step (torque = WST block integral on
    ``torque_groups``, default ``rotate_groups``); ``method='age'`` steps the rotor-side angle of the
    periodic air-gap element ``gap_boundary`` (``gap_side`` 'inner', default, or 'outer' for an
    outer rotor; torque from ``mo_gapintegral``, negated for 'outer'). ``zero_currents`` sets every
    circuit to 0 A during the sweep (open circuit; restored afterwards).

    Returns ``{"frames": [...], "result": <experiment result>}``. Each frame is a dict with
    ``angle`` (deg), ``nodes`` (N, 2) as displayed (rotor side turned for 'age'), ``tri`` (M, 3)
    0-based, ``B`` (M,) |B| in T per element, ``A`` (N,) Wb/m at the nodes, ``torque`` (N*m or
    None) and ``outline`` (list of (k, 2) polylines at that angle). ``result`` is the standard
    experiment dict (rows: angle, torque, B max; csv/json files; the model restored and re-solved),
    without the arrays. Planar magnetics only.

    Memory: all frames are held until the caller drops them (``tri`` int32, ``B`` and ``A`` float32,
    ``nodes`` float64): about 27 bytes per mesh element per frame (measured on the SPM benchmark), 0.55 MB for a 20 000-element mesh;
    :func:`render_animation` adds one paletted image per frame (about 0.3 MB at the default size). The
    Studio caps an animation at 72 frames (studio/offers.py ANIMATION_FRAME_LIMIT)."""
    import numpy as np

    run = Run(link, "animation", out_dir, restore_path, solve_timeout, tag)
    if run.model.problem_type != "planar":
        raise ExperimentInputError("rotation animation needs a planar model",
                                   "Axisymmetric models cannot rotate about the axis; use femm_plot_field for a still.")
    angs = [float(a) for a in angles]
    if not angs:
        raise ExperimentInputError("no angles given", "Pass angles=[...] or start/stop/steps with steps >= 1.")
    if method == "age" and not gap_boundary:
        ages = [b.get("BdryName") for b in run.model.boundaries() if int(b.get("BdryType", 0) or 0) in (6, 7)]
        if len(ages) == 1:
            gap_boundary = ages[0]
    _preflight_rotation(run, rotate_groups, method, torque_groups, None, center, gap_boundary=gap_boundary,
                        gap_side=gap_side)
    cx, cy = (float(center[0]), float(center[1]))
    edges = model_edges(run.model)
    r_split = gap_split_radius(run.model, gap_boundary, (cx, cy)) if method == "age" and gap_boundary else None
    if method == "age" and gap_boundary and r_split is None:
        raise ExperimentInputError(f"no arc of the model carries the air-gap boundary {gap_boundary!r}",
                                   "Pass the name of the periodic air-gap boundary drawn on the gap circles.")
    rot_set = {int(g) for g in rotate_groups}
    check_gap_side(gap_side)
    outer = gap_side == "outer"

    def rotor_side(r) -> Any:
        # rotor side of the air-gap element: inside the split radius (inner rotor) or outside it (outer rotor)
        return r >= r_split * (1 - 1e-9) if outer else r <= r_split * (1 + 1e-9)

    def edge_rotates(e: dict) -> bool:
        if method == "rotate":
            return e["group"] in rot_set
        return all(rotor_side(math.hypot(x - cx, y - cy)) for x, y in e["pts"])

    moving = [edge_rotates(e) for e in edges]
    frames: list[dict[str, Any]] = []
    sources: set[str] = set()
    # 'age': FEMM keeps one mesh for every rotor angle, so nodes / elements are read on frame 0, read
    # again on frame 1 and compared (hash of the arrays), and from then on only B is read per frame.
    # If frame 1 differs, every frame reads the whole mesh as before.
    mesh: dict[str, Any] = {}

    def _signature(b: dict) -> bytes:
        import hashlib

        h = hashlib.sha1(np.ascontiguousarray(b["nodes"]).tobytes())
        for k in ("tri", "area", "group"):
            h.update(np.ascontiguousarray(b[k]).tobytes())
        return h.digest()

    def fetch() -> dict:
        if method != "age" or not mesh.get("static", True) or len(frames) < 2:
            full = run.ops.bulk()
            if method == "age":
                if not frames:
                    mesh.update({k: full[k] for k in ("nodes", "tri", "centroid", "area", "group")})
                    mesh["sig"] = _signature(full)
                    mesh["tri32"] = full["tri"].astype(np.int32)
                elif len(frames) == 1:
                    mesh["static"] = _signature(full) == mesh["sig"]
            return full
        b = run.ops.complex_array("mo_getallb").reshape(-1, 2)
        if len(b) != len(mesh["tri"]):          # should not happen with 'age'; read everything then
            mesh["static"] = False
            return run.ops.bulk()
        return {**{k: mesh[k] for k in ("nodes", "tri", "centroid", "area", "group")}, "B": b.real, "B_complex": b}

    def grab(rec: dict) -> None:
        bulk = fetch()
        a_nodes, src = _nodal_a(run, bulk)
        sources.add(src)
        nodes = bulk["nodes"].astype(float)
        ang = rec["angle"]
        if method == "age" and ang:
            side = rotor_side(np.hypot(nodes[:, 0] - cx, nodes[:, 1] - cy))
            nodes = nodes.copy()
            nodes[side] = _rotate(nodes[side], ang, (cx, cy))
        outline = [(_rotate(e["pts"], ang, (cx, cy)) if mv and ang else np.asarray(e["pts"], dtype=float))
                   for e, mv in zip(edges, moving)]
        # with 'rotate' the saved geometry is already turned by FEMM, but the outline comes from the
        # model as first saved, so it is turned here for both methods
        bmag = np.hypot(bulk["B"][:, 0], bulk["B"][:, 1])
        # compact dtypes: every frame stays in memory until the GIF is written (see the docstring)
        tri32 = mesh["tri32"] if method == "age" and mesh.get("static") and bulk["tri"] is mesh["tri"] \
            else bulk["tri"].astype(np.int32)       # one shared triangle array for a static 'age' mesh
        frames.append({"angle": ang, "nodes": nodes, "tri": tri32,
                       "B": bmag.astype(np.float32), "A": np.asarray(a_nodes, dtype=np.float32),
                       "torque": rec.get("torque"), "outline": outline})

    if zero_currents:
        _zero_currents(run, run.circuit_names())
    try:
        _rotation_sweep(run, angs, rotate_groups, (cx, cy), method, gap_boundary, torque_groups, [], None,
                        record_coenergy=False, after_solve=grab, gap_side=gap_side,
                        step_values=lambda r: {"angle_deg": r["angle"], "torque_Nm": r["torque"],
                                               "B_max_T": float(frames[-1]["B"].max()) if len(frames[-1]["B"]) else 0.0})
    finally:
        if zero_currents:
            _restore_currents(run)
    rows = [[f["angle"], f["torque"], float(f["B"].max()) if len(f["B"]) else 0.0, int(len(f["tri"]))] for f in frames]
    summary = {"frames": len(frames), "method": method, "torque_mean_Nm": sum(r[1] for r in rows) / len(rows),
               "B_max_T": max(r[2] for r in rows), "A_source": sorted(sources),
               "note": "sequence of magnetostatic solutions (one per rotor angle), not a transient simulation"}
    result = run.finish({"angles": angs, "rotate_groups": list(rotate_groups), "method": method,
                         "gap_boundary": gap_boundary, "gap_side": gap_side, "center": [cx, cy],
                         "zero_currents": zero_currents,
                         "torque_groups": list(torque_groups or rotate_groups)},
                        ["angle_deg", "torque_Nm", "B_max_T", "elements"], rows, summary)
    return {"frames": frames, "result": result}


# ============================================================================= rendering (pure)

def _plt():
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt

        return plt
    except Exception:
        return None


def _remove_artist(art: Any) -> None:
    try:
        art.remove()
    except (AttributeError, NotImplementedError, ValueError):
        for c in getattr(art, "collections", []):   # matplotlib < 3.8: a ContourSet is not one artist
            c.remove()


def render_animation(frames: Sequence[dict], path: str | Path, *, b_max: float | None = None, levels: int = 20,
                     fps: float = 8.0, png_dir: str | Path | None = None, title: str = "|B| and flux lines",
                     show_torque: bool = True, dpi: int = 100, size_in: float = 5.6,
                     zoom: Sequence[float] | None = None, theme: str = "light") -> dict[str, Any]:
    """Write a looping GIF (and optionally ``frame_000.png`` ... in ``png_dir``) from frames as
    returned by :func:`rotation_frames` (keys ``nodes``, ``tri``, ``B``, ``A``, ``angle``, optional
    ``torque`` and ``outline``). ``theme`` "light" (default) or "dark" picks the colours from
    ``plotting.PALETTES``; both themes draw the same scale, levels and view.

    The colour scale is FIXED across frames: 0 .. ``b_max`` T (default: the largest 99.5th
    percentile of |B| over all frames, so a few singular corner elements do not wash it out). The
    flux lines are contours of A at ``levels`` FIXED values spread over the A range of all frames.
    The view (``zoom`` = [xmin, xmax, ymin, ymax] or the extent of all frames) is fixed too.
    Returns {gif, frames, b_max_T, flux_levels, png_dir, pngs}. Needs matplotlib (and Pillow,
    which matplotlib installs)."""
    plt = _plt()
    if plt is None:
        raise ExperimentInputError("rendering the animation needs matplotlib", "pip install matplotlib (it brings Pillow).")
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.tri import Triangulation
    from PIL import Image

    if theme not in plotting.THEMES:
        raise ExperimentInputError(f"theme must be one of {list(plotting.THEMES)}, got {theme!r}",
                                   "Pass theme='light' or theme='dark'.")
    col = _colours(theme)
    if not frames:
        raise ExperimentInputError("no frames to render", "Run rotation_frames with at least one angle.")
    if levels < 0:
        raise ExperimentInputError(f"levels must be >= 0, got {levels}", "Use about 15-30 flux lines.")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if b_max is None:
        b_max = max(float(np.percentile(f["B"], 99.5)) if len(f["B"]) else 0.0 for f in frames)
    b_max = float(b_max) if b_max and b_max > 0 else 1.0
    amin = min(float(np.min(f["A"])) for f in frames)
    amax = max(float(np.max(f["A"])) for f in frames)
    lv = list(np.linspace(amin, amax, levels + 2)[1:-1]) if levels and amax > amin else []
    if zoom:
        xlim, ylim = (zoom[0], zoom[1]), (zoom[2], zoom[3])
    else:
        allp = np.vstack([f["nodes"] for f in frames])
        pad = 0.02 * max(np.ptp(allp[:, 0]), np.ptp(allp[:, 1]), 1e-12)
        xlim = (allp[:, 0].min() - pad, allp[:, 0].max() + pad)
        ylim = (allp[:, 1].min() - pad, allp[:, 1].max() + pad)
    from matplotlib.collections import LineCollection

    cmap = LinearSegmentedColormap.from_list("femm_ramp", col["ramp"])
    pngs: list[str] = []
    if png_dir:
        Path(png_dir).mkdir(parents=True, exist_ok=True)
    images = []
    # One figure, axes and colour bar for all frames (the scale is fixed, so the bar never changes);
    # per frame only the field, the flux lines, the outline and the two captions are replaced. The
    # layout is solved once on frame 0, so the drawing does not shift between frames.
    fig, ax = plt.subplots(figsize=(size_in, size_in * 0.92), dpi=dpi)
    fig.patch.set_facecolor(col["surface"])
    palette = None
    try:
        ax.set_facecolor(col["surface"])
        ax.set_title(title, color=col["ink"], fontsize=10, loc="left")
        dynamic: list[Any] = []
        for k, f in enumerate(frames):
            for art in dynamic:
                _remove_artist(art)
            dynamic = []
            tri = Triangulation(f["nodes"][:, 0], f["nodes"][:, 1], f["tri"])
            pc = ax.tripcolor(tri, facecolors=np.asarray(f["B"], dtype=float), cmap=cmap, vmin=0.0, vmax=b_max,
                              shading="flat")
            dynamic.append(pc)
            if lv:
                cs = ax.tricontour(tri, np.asarray(f["A"], dtype=float), levels=lv, colors=col["flux"], linewidths=0.7,
                                   linestyles="solid")
                dynamic.append(cs)
            polys = [np.asarray(poly, dtype=float) for poly in f.get("outline") or []]
            if polys:
                # one collection instead of one Line2D per polyline (hundreds on slotted machines); same
                # colour, width, joins and caps as the former ax.plot lines, drawn above the contours
                lc = LineCollection(polys, colors=col["ink2"], linewidths=0.45, capstyle="projecting", joinstyle="round",
                                    zorder=2)
                ax.add_collection(lc, autolim=False)
                dynamic.append(lc)
            label = f"rotor {f['angle']:+.2f} deg"
            if show_torque and f.get("torque") is not None:
                label += f"   T = {f['torque']:.4g} N*m"
            dynamic.append(ax.text(0.0, -0.02, label, transform=ax.transAxes, va="top", ha="left", color=col["ink"],
                                   fontsize=9, family="monospace"))
            dynamic.append(ax.text(1.0, -0.02, f"frame {k + 1}/{len(frames)}  static solves", transform=ax.transAxes,
                                   va="top", ha="right", color=col["ink2"], fontsize=7))
            if k == 0:
                ax.set_xlim(*xlim)
                ax.set_ylim(*ylim)
                ax.set_aspect("equal")
                ax.set_xticks([])
                ax.set_yticks([])
                for s in ax.spines.values():
                    s.set_visible(False)
                cb = fig.colorbar(pc, ax=ax, shrink=0.78, pad=0.02)
                cb.set_label(f"|B| (T), fixed scale 0-{b_max:.3g}", color=col["ink2"], fontsize=8)
                cb.ax.tick_params(labelsize=7, colors=col["ink2"])
                cb.outline.set_edgecolor(col["grid"])     # as plotting._colorbar
                fig.tight_layout()
            fig.canvas.draw()
            rgba = np.asarray(fig.canvas.buffer_rgba())
            img = Image.fromarray(rgba[:, :, :3].copy())
            if png_dir:
                p = Path(png_dir) / f"frame_{k:03d}.png"
                img.save(p)
                pngs.append(str(p))
            # ONE palette for the whole GIF, taken from frame 0 (fixed colour scale, so frame 0 holds the
            # ramp); a palette per frame made static pixels change colour between frames (shimmer)
            if palette is None:
                palette = img.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
                images.append(palette)
            else:
                images.append(img.quantize(palette=palette, dither=Image.Dither.NONE))
    finally:
        plt.close(fig)
    duration = max(20, int(round(1000.0 / max(fps, 0.1))))
    images[0].save(path, save_all=True, append_images=images[1:], duration=duration, loop=0, disposal=1)
    return {"gif": str(path), "frames": len(frames), "b_max_T": b_max, "flux_levels": len(lv),
            "png_dir": str(png_dir) if png_dir else None, "pngs": pngs}


def frame_angles(start: float = 0.0, stop: float = 90.0, steps: int = 24,
                 angles: Sequence[float] | None = None) -> list[float]:
    """Explicit ``angles``, or ``steps`` angles from ``start`` towards ``stop`` with the end point
    excluded (a whole period then loops without a repeated frame)."""
    if angles is not None:
        return [float(a) for a in angles]
    if steps < 1:
        raise ExperimentInputError(f"steps must be >= 1, got {steps}", "Pass steps >= 2 for an animation.")
    return [start + (stop - start) * k / steps for k in range(steps)]


def animate_rotation(link, angles: Sequence[float], rotate_groups: Sequence[int] = (1,), *, method: str = "rotate",
                     gap_boundary: str | None = None, center: Sequence[float] = (0.0, 0.0),
                     torque_groups: Sequence[int] | None = None, zero_currents: bool = False,
                     gif_path: str | Path | None = None, fps: float = 8.0, b_max: float | None = None,
                     levels: int = 20, png_frames: bool = False, zoom: Sequence[float] | None = None, out_dir=None,
                     restore_path=None, solve_timeout: float | None = 600.0, tag: str | None = None,
                     gap_side: str = "inner") -> dict[str, Any]:
    """:func:`rotation_frames` + :func:`render_animation`: the experiment result (rows angle,
    torque, B max; csv/json; model restored) with ``files.gif`` and an ``animation`` entry
    {gif, frames, b_max_T, flux_levels, png_dir}. Frame arrays are never returned. A sequence of
    magnetostatic solutions, not a transient simulation. ``gap_side`` as in :func:`rotation_frames`."""
    got = rotation_frames(link, angles, rotate_groups, method=method, gap_boundary=gap_boundary, center=center,
                          torque_groups=torque_groups, zero_currents=zero_currents, out_dir=out_dir,
                          restore_path=restore_path, solve_timeout=solve_timeout, tag=tag, gap_side=gap_side)
    res = got["result"]
    run_dir = Path(res["files"]["csv"]).parent
    gif = Path(gif_path) if gif_path else run_dir / "animation.gif"
    try:
        anim = render_animation(got["frames"], gif, b_max=b_max, levels=levels, fps=fps,
                                png_dir=(run_dir / "frames") if png_frames else None, zoom=zoom)
    except ExperimentInputError as e:
        res["warnings"].append(f"animation not rendered: {e} ({e.hint})")
        res["animation"] = None
        return res
    anim.pop("pngs", None)
    if plotting.companions_active():
        # inside plotting.dark_companions (FEMM Studio): a dark twin name.dark.gif from the same frames, same
        # scale and levels; a failure only means the page shows the light GIF
        try:
            render_animation(got["frames"], plotting.dark_path(gif), b_max=anim["b_max_T"], levels=levels, fps=fps,
                             zoom=zoom, theme="dark")
        except Exception as e:
            res["warnings"].append(f"dark animation twin not rendered: {type(e).__name__}: {e}")
    res["animation"] = anim
    res["files"]["gif"] = anim["gif"]
    try:
        Path(res["files"]["json"]).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    except (OSError, KeyError):
        pass
    return res
