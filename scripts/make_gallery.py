"""Build the README / docs gallery from live FEMM 5 runs of the registered templates.

    python scripts/make_gallery.py [OUT_DIR] [--femm-dir BIN] [--only spm,ipm_v] [--work DIR]

For every case (the 10 templates at their defaults; ipm twice, flat and V magnets) it builds the
model, draws the geometry from the same preview the Studio uses (``femm_agent.studio.geometry``)
with the main parameters as dimension labels, solves it, runs the health check, renders |B| with
flux lines, and runs the experiment that characterises the device:

* spm, ipm (V and flat), spm_outer: cogging torque (31 steps over one period) and a rotation GIF
  over one electrical period at open circuit (a sequence of magnetostatic solves);
* induction: torque vs slip; inductor_ei: L(I); solenoid: force vs stroke;
* transformer: field at open circuit and at short circuit (ampere-turn balanced secondary);
* ccore, coilgun, round_wire: the solve and its estimate;
* ipm_v_efficiency: the torque-speed envelope and efficiency estimate of the V-magnet ipm with the
  Studio's default drive limits (``ipm_v_efficiency_map.png``; about 6 min).

It also writes ``how_it_works.gif`` (the SPM rotated and solved step by step, beside the commands the
suite sent to FEMM for each frame). File names are fixed (``<case>_geometry.png``, ``<case>_field.png``,
``<case>_rotation.gif`` ...). The measured headline numbers are printed as JSON and written to
``headlines.json`` in OUT_DIR, which the docs quote. Needs FEMM 5, numpy, matplotlib (Pillow).
Budgets: GIF <= 1.2 MB, PNG <= 250 kB, the whole gallery <= 9 MB; the script reports each size.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIF_BUDGET = 1_200_000
PNG_BUDGET = 250_000
TOTAL_BUDGET = 9_000_000

# colours: the Studio's material palette (studio.css) and the field ramp of plotting.plot_field
CLASS_FILL = {"steel": "#aeb7c1", "magnet": "#cf6a8e", "copper": "#c08a4e", "air": "#eef3f7", "nomesh": "#f6f6f4",
              "unassigned": "#ffffff", None: "#ffffff"}
PHASE = ["#e0812a", "#2c9a6b", "#6d5bd0", "#c2a12b", "#3b8fc9"]
BLUES = ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"]
INK, INK2, LINE, DIM, FLUX = "#17191c", "#565c63", "#5d6670", "#b42318", "#eb6834"
SURFACE = "#ffffff"

CASES = [
    # key, template, params, title
    ("spm", "spm", {}, "Surface-PM motor, inner rotor (12 slots / 4 poles)"),
    ("ipm_v", "ipm", {"layout": "v"}, "Interior-PM motor, V magnets (24 slots / 4 poles)"),
    ("ipm_flat", "ipm", {"layout": "flat"}, "Interior-PM motor, flat magnets (24 slots / 4 poles)"),
    ("spm_outer", "spm_outer", {}, "Outer-rotor surface-PM motor (12 slots / 10 poles)"),
    ("induction", "induction", {}, "Squirrel-cage induction motor (36 slots / 28 bars / 4 poles)"),
    ("inductor_ei", "inductor_ei", {}, "Gapped EI-core inductor"),
    ("transformer", "transformer", {}, "Shell-type single-phase transformer"),
    ("solenoid", "solenoid", {}, "Plunger solenoid (axisymmetric)"),
    ("ccore", "ccore", {}, "C-core actuator"),
    ("coilgun", "coilgun", {}, "Coil and iron slug (axisymmetric coilgun)"),
    ("round_wire", "round_wire", {}, "Round copper wire, 50 Hz"),
    ("ipm_v_efficiency", "ipm", {"layout": "v"}, "Interior-PM motor, V magnets: torque-speed and efficiency map"),
]
ROTATING = {"spm", "ipm_v", "ipm_flat", "spm_outer"}
EFFICIENCY = {"ipm_v_efficiency"}
NEGLECTED_TEXT = "magnet eddy, PWM, AC copper, stray and mechanical loss neglected"       # the efficiency-map figure only (no geometry / field / cogging again)


# ============================================================================= small helpers

def _plt():
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": INK2,
                         "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
                         "svg.hashsalt": "femm-gallery"})
    return plt


def save_png(fig, path: Path, colors: int = 192) -> int:
    """Render a figure to a palette PNG (deterministic, small) and return its size in bytes."""
    from PIL import Image

    plt = _plt()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor(), metadata={"Software": None})
    plt.close(fig)
    buf.seek(0)
    img = Image.open(buf).convert("RGB")
    img = img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    img.save(path, optimize=True)
    return path.stat().st_size


def gif_from_images(images, path: Path, fps: float, colors: int = 96, scale: float = 1.0) -> int:
    """Write RGB PIL images as a looping GIF with ONE shared palette (smaller, no palette flicker)."""
    from PIL import Image

    if scale != 1.0:
        images = [im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS) for im in images]
    w, h = images[0].size
    k = min(len(images), 6)
    sheet = Image.new("RGB", (w, h * k))
    for i in range(k):
        sheet.paste(images[i * len(images) // k], (0, h * i))
    pal = sheet.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    frames = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in images]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(round(1000 / fps)), loop=0,
                   optimize=True, disposal=1)
    return path.stat().st_size


def fig_to_image(fig):
    from PIL import Image

    plt = _plt()
    fig.canvas.draw()
    img = Image.fromarray(__import__("numpy").asarray(fig.canvas.buffer_rgba())[:, :, :3].copy())
    plt.close(fig)
    return img


def sig(v, n=4):
    """Round to n significant digits for the JSON (the docs quote these)."""
    if v is None or isinstance(v, (bool, int)) or not isinstance(v, float) or not math.isfinite(v) or v == 0:
        return v
    return float(f"{v:.{n}g}")


# ============================================================================= geometry figure

def _style_axes(ax):
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)


def draw_preview(ax, g: dict):
    """Fill every face by material class (copper by circuit), as the Studio does."""
    from matplotlib.patches import Polygon

    circuits = list(g.get("circuits") or [])
    for f in g["faces"]:
        fc = CLASS_FILL.get(f["class"], "#ffffff")
        if f["class"] == "copper" and f.get("circuit") in circuits and len(circuits) > 1:
            fc = PHASE[circuits.index(f["circuit"]) % len(PHASE)]
        ax.add_patch(Polygon(f["pts"], closed=True, fc=fc, ec=LINE, lw=0.35, zorder=1))
    for b in g["boundaries"]:
        import numpy as np

        p = np.asarray(b["pts"], dtype=float)
        ax.plot(p[:, 0], p[:, 1], color="#1f5fa8", lw=0.8, zorder=2)


def device_box(g: dict, pad: float = 0.08):
    xs, ys = [], []
    for f in g["faces"]:
        if f["class"] in ("steel", "copper", "magnet"):
            xs += [p[0] for p in f["pts"]]
            ys += [p[1] for p in f["pts"]]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    return [min(xs) - pad * span, max(xs) + pad * span, min(ys) - pad * span, max(ys) + pad * span]


class Annot:
    """Dimension lines, radius arrows and call-outs in model units."""

    def __init__(self, ax, scale: float):
        self.ax, self.s = ax, scale          # scale: a typical length of the drawing (for offsets)
        self.box = []

    def _keep(self, x, y):
        self.box.append((x, y))

    def text(self, x, y, s, ha="center", va="center", rot=0, size=8):
        self.ax.text(x, y, s, ha=ha, va=va, rotation=rot, fontsize=size, color=DIM, zorder=6,
                     bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.85})
        self._keep(x, y)

    def dim(self, a, b, label, off=(0.0, 0.0), ha="center", va="center", text_at=0.5, rot=None, nudge=(0.0, 0.0)):
        """Dimension line a-b shifted by ``off`` with extension lines back to a and b."""
        (x1, y1), (x2, y2) = a, b
        ox, oy = off
        A, B = (x1 + ox, y1 + oy), (x2 + ox, y2 + oy)
        if ox or oy:
            for (px, py), (qx, qy) in (((x1, y1), A), ((x2, y2), B)):
                self.ax.plot([px, qx], [py, qy], color=DIM, lw=0.5, zorder=5)
        self.ax.annotate("", xy=B, xytext=A, zorder=5,
                         arrowprops={"arrowstyle": "<|-|>", "color": DIM, "lw": 0.8, "shrinkA": 0, "shrinkB": 0,
                                     "mutation_scale": 7})
        tx = A[0] + text_at * (B[0] - A[0]) + nudge[0]
        ty = A[1] + text_at * (B[1] - A[1]) + nudge[1]
        if rot is None:
            rot = 0
        self.text(tx, ty, label, ha=ha, va=va, rot=rot)
        self._keep(*A)
        self._keep(*B)

    def radius(self, r, ang_deg, label, r0=0.0, text_r=None, ha="center"):
        t = math.radians(ang_deg)
        a = (r0 * math.cos(t), r0 * math.sin(t))
        b = (r * math.cos(t), r * math.sin(t))
        self.ax.annotate("", xy=b, xytext=a, zorder=5,
                         arrowprops={"arrowstyle": "-|>", "color": DIM, "lw": 0.8, "shrinkA": 0, "shrinkB": 0,
                                     "mutation_scale": 8})
        tr = text_r if text_r is not None else 0.55 * (r0 + r)
        self.text(tr * math.cos(t), tr * math.sin(t), label, ha=ha)

    def call(self, xy, label, xytext, ha="left"):
        self.ax.annotate(label, xy=xy, xytext=xytext, fontsize=8, color=DIM, ha=ha, va="center", zorder=6,
                         arrowprops={"arrowstyle": "-", "color": DIM, "lw": 0.6, "shrinkA": 2, "shrinkB": 0},
                         bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.85})
        self.ax.plot([xy[0]], [xy[1]], "o", ms=2.2, color=DIM, zorder=6)
        self._keep(*xytext)
        self._keep(*xy)


def _lab(g, cls, pred=lambda lab: True):
    for lab in g["labels"]:
        if lab["class"] == cls and pred(lab):
            return lab["x"], lab["y"]
    return None


def _polar(r, deg):
    t = math.radians(deg)
    return r * math.cos(t), r * math.sin(t)


def _fmt(v, unit="mm"):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return f"{v:g} {unit}" if unit else f"{v:g}"


def annotate(key: str, ax, p: dict, meta: dict, g: dict) -> None:
    """The main parameters of each template as dimension labels on its geometry."""
    R = meta.get("radii_mm") or {}
    if key in ("spm", "ipm_v", "ipm_flat", "spm_outer", "induction"):
        outer = R.get("outer")
        a = Annot(ax, outer)
        if key == "spm_outer":
            a.radius(p["stator_or"], 150, f"stator_or {_fmt(p['stator_or'])}", text_r=0.62 * p["stator_or"])
            a.radius(p["rotor_or"], 30, f"rotor_or {_fmt(p['rotor_or'])}", text_r=0.78 * p["rotor_or"])
            a.radius(p["stator_ir"], 270, f"stator_ir {_fmt(p['stator_ir'])}", text_r=0.5 * p["stator_ir"])
            ang = meta["slot_angles_deg"][0]
            rb = p["stator_or"] - p["tip_h"] - p["slot_depth"] / 2
        else:
            ro = p.get("rotor_or") or p.get("rotor_r")
            a.radius(p["stator_or"], 52, f"stator_or {_fmt(p['stator_or'])}", text_r=0.80 * p["stator_or"])
            a.radius(ro, 215, f"{'rotor_or' if 'rotor_or' in p else 'rotor_r'} {_fmt(ro)}", text_r=0.55 * ro)
            ang = meta.get("slot_angles_deg", [180.0 / p["slots"]])[0] if meta.get("slot_angles_deg") else 180.0 / p["slots"]
            rb = R["bore"] + p["tip_h"] + p["slot_depth"] / 2
        sx, sy = _polar(rb, ang + 360.0 / p["slots"] * (2 if key != "induction" else 6))
        lim = outer * 1.02
        a.call((sx, sy), f"slot: slot_w {_fmt(p['slot_w'])}, slot_depth {_fmt(p['slot_depth'])}\n"
                         f"slot_open {_fmt(p['slot_open'])}, tip_h {_fmt(p['tip_h'])}", (0.30 * lim, 1.12 * lim))
        gr = R.get("bore") if key != "spm_outer" else p["stator_or"]
        gx, gy = _polar(gr + (p["gap"] / 2 if key == "spm_outer" else -p["gap"] / 2), 128)
        a.call((gx, gy), f"gap {_fmt(p['gap'])}", (-1.12 * lim, 0.95 * lim))
        a.text(0, -1.14 * lim, f"{p['slots']} slots / {p['poles']} poles, depth {_fmt(p['depth'])}, "
                               f"{p['turns_per_slot']} turns per slot", size=8)
        if key == "spm":
            mx, my = _polar(p["rotor_r"] + p["magnet_t"] / 2, -20)
            a.call((mx, my), f"magnet_t {_fmt(p['magnet_t'])} ({p['magnet']})", (0.55 * lim, -0.95 * lim))
        elif key in ("ipm_v", "ipm_flat"):
            from femm_agent import templates_pm

            pg = templates_pm.ipm_pole_geometry(layout=p["layout"], rotor_or=p["rotor_or"], bridge=p["bridge"],
                                                magnet_w=p["magnet_w"], magnet_t=p["magnet_t"],
                                                pocket_len=p["pocket_len"], rib=p["rib"], v_angle=p["v_angle"],
                                                poles=p["poles"])
            m = pg["magnets"][0]["pts"]
            cx = sum(q[0] for q in m) / 4
            cy = sum(q[1] for q in m) / 4
            txt = f"magnet {_fmt(p['magnet_w'])} x {_fmt(p['magnet_t'])} ({p['magnet']})"
            if p["layout"] == "v":
                txt += f"\nv_angle {p['v_angle']:g} deg, rib {_fmt(p['rib'])}"
            a.call((cx, cy), txt, (0.45 * lim, -1.0 * lim))
            pk = pg["pockets"][0]["pts"]
            px = sum(q[0] for q in pk) / len(pk)
            py = sum(q[1] for q in pk) / len(pk)
            a.call((px, py), f"air pocket, bridge {_fmt(p['bridge'])}", (-1.12 * lim, -0.95 * lim))
        elif key == "spm_outer":
            mx, my = _polar(p["stator_or"] + p["gap"] + p["magnet_t"] / 2, 300)
            a.call((mx, my), f"magnet_t {_fmt(p['magnet_t'])}, magnet_arc {p['magnet_arc']:g}\n({p['magnet']}, rotor outside)",
                   (0.40 * lim, -1.0 * lim))
        elif key == "induction":
            bar = _lab(g, "copper", lambda lab: not lab.get("circuit"))
            if bar:
                a.call(bar, f"{p['rotor_bars']} {p['bar_type']} bars: bar_w {_fmt(p['bar_w'])}, "
                            f"bar_depth {_fmt(p['bar_depth'])}\n{p['bar_conductivity']:g} MS/m, slip {p['slip']:g}, "
                            f"{p['current']:g} A peak, {p['frequency']:g} Hz", (0.05 * lim, -1.0 * lim))
        ax.set_xlim(-1.25 * lim, 1.25 * lim)
        ax.set_ylim(-1.22 * lim, 1.25 * lim)
        return
    if key == "inductor_ei":
        cw, ow, ww, wh, yk, ih, gap = (p[k] for k in ("center_w", "outer_w", "window_w", "window_h", "yoke", "i_h", "gap"))
        x1, x2, x3 = cw / 2, cw / 2 + ww, cw / 2 + ww + ow
        top = yk + wh
        a = Annot(ax, x3)
        yb = -0.15 * x3
        nd = (0, -0.07 * x3)
        a.dim((-x1, 0), (x1, 0), f"center_w {_fmt(cw)}", off=(0, yb), va="top", nudge=nd)
        a.dim((x1, 0), (x2, 0), f"window_w {_fmt(ww)}", off=(0, yb * 2.3), va="top", nudge=nd)
        a.dim((x2, 0), (x3, 0), f"outer_w {_fmt(ow)}", off=(0, yb), va="top", nudge=(0.12 * x3, nd[1]))
        xr = x3 + 0.22 * x3
        a.dim((x3, 0), (x3, yk), f"yoke {_fmt(yk)}", off=(xr - x3, 0), ha="left", text_at=0.5)
        a.dim((x3, yk), (x3, top), f"window_h {_fmt(wh)}", off=(xr - x3, 0), ha="left")
        a.dim((x3, top), (x3, top + ih), f"i_h {_fmt(ih)}", off=(xr - x3, 0), ha="left")
        a.call((0, top - gap / 2), f"gap {_fmt(gap)} ({p['gap_location']} leg)", (-1.35 * x3, top + 1.0 * ih))
        coil = _lab(g, "copper")
        if coil:
            a.call(coil, f"coil: {p['turns']} turns, {p['current']:g} A", (-1.45 * x3, 0.55 * top))
        a.text(0, -0.75 * x3, f"core {p['core']}, depth {_fmt(p['depth'])}", size=8)
        ax.set_xlim(-1.6 * x3, 1.75 * x3)
        ax.set_ylim(-0.85 * x3, top + ih + 0.45 * x3)
        return
    if key == "transformer":
        lw, ow, ww, wh, yk = (p[k] for k in ("leg_w", "outer_w", "window_w", "window_h", "yoke"))
        x1, x2, x3 = lw / 2, lw / 2 + ww, lw / 2 + ww + ow
        top = 2 * yk + wh
        a = Annot(ax, x3)
        yb = -0.13 * x3
        nd = (0, -0.06 * x3)
        a.dim((-x1, 0), (x1, 0), f"leg_w {_fmt(lw)}", off=(0, yb), va="top", nudge=nd)
        a.dim((x1, 0), (x2, 0), f"window_w {_fmt(ww)}", off=(0, yb * 2.3), va="top", nudge=nd)
        a.dim((x2, 0), (x3, 0), f"outer_w {_fmt(ow)}", off=(0, yb), va="top", nudge=(0.1 * x3, nd[1]))
        xr = 0.2 * x3
        a.dim((x3, 0), (x3, yk), f"yoke {_fmt(yk)}", off=(xr, 0), ha="left")
        a.dim((x3, yk), (x3, yk + wh), f"window_h {_fmt(wh)}", off=(xr, 0), ha="left")
        a.dim((x3, yk + wh), (x3, top), f"yoke {_fmt(yk)}", off=(xr, 0), ha="left")
        xp = x1 + p["leg_clearance"] + p["primary_build"] / 2
        xs = x1 + p["leg_clearance"] + p["primary_build"] + p["duct"] + p["secondary_build"] / 2
        ym = yk + wh / 2
        a.call((-xp, ym + 6), f"primary (inner): N1 {p['turns_primary']}\nbuild {_fmt(p['primary_build'])}, "
                              f"{p['current_primary']:g} A", (-1.75 * x3, top + 0.15 * x3))
        a.call((-xs, ym - 6), f"secondary: N2 {p['turns_secondary']}\nbuild {_fmt(p['secondary_build'])}, "
                              f"duct {_fmt(p['duct'])}", (-1.75 * x3, 0.25 * yk))
        a.call((xs, yk + wh / 2 + p["winding_h"] / 2), f"winding_h {_fmt(p['winding_h'])}", (0.55 * x3, top + 0.2 * x3))
        a.text(0, -0.72 * x3, f"{p['core_type']} type, core {p['core']}, depth {_fmt(p['depth'])}", size=8)
        ax.set_xlim(-1.8 * x3, 1.75 * x3)
        ax.set_ylim(-0.82 * x3, top + 0.4 * x3)
        return
    if key == "solenoid":
        z = meta["z_mm"]
        fo, fh = p["frame_or"], p["frame_h"]
        a = Annot(ax, fo)
        yb = z["plunger_bottom"] - 0.25 * fo
        a.dim((0, z["plunger_bottom"]), (fo, z["plunger_bottom"]), f"frame_or {_fmt(fo)}", off=(0, -0.25 * fo))
        a.dim((fo, 0), (fo, fh), f"frame_h {_fmt(fh)}", off=(0.25 * fo, 0), ha="left")
        a.dim((0, z["plunger_bottom"]), (0, z["plunger_top"]), f"plunger_len\n{_fmt(p['plunger_len'])}",
              off=(-0.25 * fo, 0), ha="right")
        a.call((p["plunger_r"] / 2, (z["plunger_top"] + z["stop_face"]) / 2), f"gap {_fmt(p['gap'])} (stroke)",
               (2.05 * fo, fh + 0.15 * fo))
        a.call((p["plunger_r"] * 0.6, z["plunger_bottom"] + 0.3 * p["plunger_len"]), f"plunger_r {_fmt(p['plunger_r'])}",
               (-1.0 * fo, yb + 0.05 * fo), ha="right")
        coil = _lab(g, "copper")
        if coil:
            a.call(coil, f"coil: {p['turns']} turns, {p['current']:g} A\ncoil_ri {_fmt(p['coil_ri'])}",
                   (2.05 * fo, 0.62 * fh))
        a.call((fo - p["shell_t"] / 2, fh * 0.8), f"shell_t {_fmt(p['shell_t'])}", (2.05 * fo, 0.8 * fh))
        a.call((fo * 0.7, p["plate_t"] / 2), f"plate_t {_fmt(p['plate_t'])}, hole_r {_fmt(p['hole_r'])}",
               (2.05 * fo, 0.1 * fh))
        a.text(-0.55 * fo, fh + 0.12 * fo, "axis r = 0", size=8)
        ax.axvline(0, color=INK2, lw=0.6, ls=(0, (6, 3)), zorder=3)
        a.text(fo / 2, yb - 0.45 * fo, f"steel {p['steel']}", size=8)
        ax.set_xlim(-1.4 * fo, 3.7 * fo)
        ax.set_ylim(yb - 0.6 * fo, fh + 0.35 * fo)
        return
    if key == "ccore":
        W, H, w, gap, ah = (p[k] for k in ("outer_w", "outer_h", "core_width", "gap", "armature_h"))
        a = Annot(ax, W)
        a.dim((-W / 2, 0), (W / 2, 0), f"outer_w {_fmt(W)}", off=(0, -0.3 * W))
        a.dim((W / 2, 0), (W / 2, H), f"outer_h {_fmt(H)}", off=(0.15 * W, 0), ha="left")
        a.dim((W / 2, H + gap), (W / 2, H + gap + ah), f"armature_h {_fmt(ah)}", off=(0.15 * W, 0), ha="left")
        a.dim((-W / 2, 0.75 * H), (-W / 2 + w, 0.75 * H), f"core_width\n{_fmt(w)}", off=(0, 0), va="bottom")
        a.call((W / 2 - w / 2, H + gap / 2), f"gap {_fmt(gap)} (each leg)", (0.55 * W, H + gap + ah + 0.12 * W))
        coil = _lab(g, "copper")
        if coil:
            a.call((coil[0] + 0.2 * W, coil[1]), f"coil: {p['turns']} turns, {p['current']:g} A",
                   (-1.05 * W, 0.2 * H))
        a.text(0, H + gap + ah + 0.25 * W, f"iron {p['iron']}, depth {_fmt(p['depth'])}", size=8)
        ax.set_xlim(-1.1 * W, 1.15 * W)
        ax.set_ylim(-0.55 * W, H + gap + ah + 0.32 * W)
        return
    if key == "coilgun":
        ri, ro, L, rs = p["coil_ri"], p["coil_ro"], p["coil_len"], p["slug_radius"]
        a = Annot(ax, ro)
        a.dim((0, -L / 2), (ri, -L / 2), f"coil_ri\n{_fmt(ri, 'in')}", off=(0, -0.2 * ro), va="top")
        a.dim((0, -L / 2), (ro, -L / 2), f"coil_ro {_fmt(ro, 'in')}", off=(0, -0.42 * ro))
        a.dim((ro, -L / 2), (ro, L / 2), f"coil_len {_fmt(L, 'in')}", off=(0.12 * ro, 0), ha="left")
        a.call((rs * 0.5, p["slug_z"]), f"iron slug, slug_radius {_fmt(rs, 'in')}", (0.35 * ro, L / 2 + 0.25 * ro))
        a.text(0.6 * ro, 0, f"{p['turns']} turns\n{p['current']:g} A", size=8)
        ax.axvline(0, color=INK2, lw=0.6, ls=(0, (6, 3)), zorder=3)
        a.text(-0.12 * ro, -L / 2 - 0.1 * ro, "axis", size=8, ha="right")
        ax.set_xlim(-0.35 * ro, 1.75 * ro)
        ax.set_ylim(-L / 2 - 0.65 * ro, L / 2 + 0.4 * ro)
        return
    if key == "round_wire":
        r, rb = p["radius"], p["boundary_radius"]
        a = Annot(ax, rb)
        a.radius(rb, 40, f"boundary_radius {_fmt(rb)} (A = 0)", text_r=0.62 * rb)
        a.call((r * 0.5, -r * 0.5), f"wire radius {_fmt(r)}, copper 58 MS/m", (0.15 * rb, -0.7 * rb))
        a.text(0, -1.14 * rb, f"{p['current']:g} A at {p['frequency']:g} Hz, depth {_fmt(p['depth'])}", size=8)
        ax.set_xlim(-1.12 * rb, 1.12 * rb)
        ax.set_ylim(-1.24 * rb, 1.1 * rb)
        return
    raise KeyError(key)


def geometry_figure(key: str, title: str, path_fem: str, p: dict, meta: dict, out: Path) -> int:
    from femm_agent import femfile
    from femm_agent.studio import geometry

    plt = _plt()
    g = geometry.preview_geometry(femfile.parse_file(path_fem))
    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=110)
    fig.patch.set_facecolor(SURFACE)
    draw_preview(ax, g)
    annotate(key, ax, p, meta, g)
    _style_axes(ax)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    fig.tight_layout()
    return save_png(fig, out)


# ============================================================================= field figure

def nodal_a(model_path: str, n_nodes: int):
    """Re(A) at the mesh nodes from the .ans FEMM just wrote (None if the tables do not match)."""
    from femm_agent import femfile

    try:
        nd = femfile.parse_file(femfile.solution_path(model_path)).nodes()
    except Exception:
        return None
    if nd.shape[0] != n_nodes or nd.shape[1] < 3:
        return None
    return nd[:, 2].astype(float)


def field_figure(link, model_path: str, out: Path, title: str, zoom, *, vmax=None, levels=18, axisym=False,
                 outline=True) -> dict:
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.tri import Triangulation

    from femm_agent import animation, femfile
    from femm_agent.experiments_core import Ops

    plt = _plt()
    bulk = Ops(link).bulk()
    bc = bulk["B_complex"]
    bmag = np.sqrt(np.abs(bc[:, 0]) ** 2 + np.abs(bc[:, 1]) ** 2)
    nodes = bulk["nodes"].astype(float)
    a = nodal_a(model_path, len(nodes))
    x0, x1, y0, y1 = zoom
    inside = (bulk["centroid"][:, 0] >= x0) & (bulk["centroid"][:, 0] <= x1) & \
             (bulk["centroid"][:, 1] >= y0) & (bulk["centroid"][:, 1] <= y1)
    vmax = vmax or float(np.percentile(bmag[inside], 99.5))
    aspect = (y1 - y0) / (x1 - x0)
    fig, ax = plt.subplots(figsize=(min(6.4, max(3.4, 4.4 / aspect + 1.3)), 5.0), dpi=110)
    fig.patch.set_facecolor(SURFACE)
    tri = Triangulation(nodes[:, 0], nodes[:, 1], bulk["tri"])
    cmap = LinearSegmentedColormap.from_list("blues", BLUES)
    pc = ax.tripcolor(tri, facecolors=bmag, cmap=cmap, vmin=0.0, vmax=vmax, shading="flat", rasterized=True)
    if a is not None and levels:
        f = a      # axisymmetric: the .ans nodal value is already a flux function (~ r A), so contour it as is
        sel = np.unique(bulk["tri"][inside].ravel())
        lo, hi = float(f[sel].min()), float(f[sel].max())
        if hi > lo:
            ax.tricontour(tri, f, levels=list(np.linspace(lo, hi, levels + 2)[1:-1]), colors=FLUX, linewidths=0.6,
                          linestyles="solid")
    if outline:
        for e in animation.model_edges(femfile.parse_file(model_path)):
            q = np.asarray(e["pts"], dtype=float)
            ax.plot(q[:, 0], q[:, 1], color=INK2, lw=0.4)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    _style_axes(ax)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    cb = fig.colorbar(pc, ax=ax, shrink=0.8, pad=0.02)
    cb.set_label("|B| (T)" + (", peak" if np.abs(bc.imag).max() > 0 else ""), color=INK2, fontsize=8)
    cb.ax.tick_params(labelsize=7, colors=INK2)
    fig.tight_layout()
    size = save_png(fig, out)
    return {"elements": int(len(bulk["tri"])), "B_max_T": float(bmag.max()), "B_p99_T": float(np.percentile(bmag, 99)),
            "size": size}


def curve_figure(out: Path, x, series: dict, title: str, xlabel: str, ylabel: str, *, markers=True, xlog=False,
                 note: str | None = None, invert_x=False) -> int:
    plt = _plt()
    fig, ax = plt.subplots(figsize=(6.0, 3.9), dpi=110)
    fig.patch.set_facecolor(SURFACE)
    colors = ["#2a78d6", "#eb6834", "#2c9a6b"]
    for (name, y), c in zip(series.items(), colors):
        ax.plot(x, y, "-o" if markers else "-", ms=3.5, lw=1.6, color=c, label=name)
    if xlog:
        ax.set_xscale("symlog", linthresh=0.01)
    if invert_x:
        ax.invert_xaxis()
    ax.grid(True, color="#e6e7e3", lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if len(series) > 1:
        ax.legend(frameon=False, fontsize=8)
    if note:
        ax.text(0.99, 0.02, note, transform=ax.transAxes, ha="right", va="bottom", fontsize=7, color=INK2)
    fig.tight_layout()
    return save_png(fig, out, colors=64)


# ============================================================================= rotation GIF

class JournalMarks:
    """Proxy of a FemmLink that notes the journal length whenever a frame is read (mo_getallnodes),
    so each animation frame can show the commands sent for it."""

    def __init__(self, link):
        self._link = link
        self.marks: list[int] = []

    def call(self, name, *args, **kw):
        if name == "mo_getallnodes":
            self.marks.append(len(self._link.journal))
        return self._link.call(name, *args, **kw)

    def __getattr__(self, item):
        return getattr(self._link, item)


def rotation_gif(link, meta: dict, model_path: str, out: Path, work: Path, frames_n: int, zoom, title: str):
    from femm_agent import animation
    from femm_agent.studio import offers

    kw = offers._rotation_kw(meta)
    period_e = 360.0 / (meta["poles"] / 2)
    angles = [round(period_e * k / frames_n, 9) for k in range(frames_n)]
    proxy = JournalMarks(link)
    j0 = len(link.journal)
    got = animation.rotation_frames(proxy, angles, meta["rotate_groups"], zero_currents=True, out_dir=work / "anim",
                                    restore_path=model_path, **kw)
    frames = got["frames"]
    b_max = max(float(__import__("numpy").percentile(f["B"], 99.5)) for f in frames)
    tmp = work / "anim_tmp.gif"
    levels = max(6, round(64 / int(meta["poles"])))           # 16 at 4 poles, 6 at 10 (see field_figure's caller)
    animation.render_animation(frames, tmp, b_max=b_max, levels=levels, fps=6, png_dir=work / "anim_png",
                               title=title, size_in=5.6, dpi=84, zoom=zoom)
    from PIL import Image

    images = [Image.open(p).convert("RGB") for p in sorted((work / "anim_png").glob("frame_*.png"))][:len(frames)]
    size = gif_from_images(images, out, fps=6, colors=96)
    colors = 96
    while size > GIF_BUDGET and colors > 24:
        colors -= 24
        size = gif_from_images(images, out, fps=6, colors=colors)
    res = got["result"]
    journal = list(link.journal[j0:])
    return {"size": size, "frames": len(frames), "colors": colors, "method": kw["method"],
            "angles_deg": [angles[0], angles[-1]], "electrical_period_deg": period_e, "b_max_T": b_max,
            "torque_mean_Nm": res["summary"]["torque_mean_Nm"], "frames_data": frames,
            "journal": journal, "marks": [m - j0 for m in proxy.marks]}


def _no_paths(line: str) -> str:
    """Replace every quoted file path in a journal line by its file name (no local paths in images)."""
    import re

    return re.sub(r'"[^"]*[/\\]([^"/\\]+)"', r'"\1"', line)


def how_it_works_gif(anim: dict, out: Path, zoom, frames_max: int = 12) -> dict:
    """Left: the commands the suite sent to FEMM for each frame (from the session journal); right:
    the solved field. Shows that an animation is a sequence of static solves."""
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.tri import Triangulation

    plt = _plt()
    frames = anim["frames_data"][:frames_max]
    marks = anim["marks"]
    journal = anim["journal"]
    cmap = LinearSegmentedColormap.from_list("blues", BLUES)
    images = []
    prev = 0
    for k, f in enumerate(frames):
        end = marks[k] if k < len(marks) else len(journal)
        chunk = [ln for ln in journal[prev:end] if not ln.startswith("#")]
        prev = end
        keep = [ln for ln in chunk if ln.split("(")[0] in (
            "mi_selectgroup", "mi_moverotate", "mi_modifyboundprop", "mi_modifycircprop", "mi_saveas",
            "mi_analyze", "mi_loadsolution", "mo_blockintegral", "mo_gapintegral", "mo_groupselectblock")]
        keep = (keep or chunk)[-9:] + ["mo_getallnodes()", "mo_getallelements()", "mo_getallb()"]
        keep = [_no_paths(ln) for ln in keep]
        fig = plt.figure(figsize=(8.0, 3.9), dpi=100)
        fig.patch.set_facecolor(SURFACE)
        axl = fig.add_axes([0.0, 0.0, 0.47, 1.0])
        axl.axis("off")
        axl.text(0.04, 0.94, f"step {k + 1} of {len(frames)}: rotor at {f['angle']:.1f} deg", fontsize=10, color=INK,
                 weight="bold", transform=axl.transAxes)
        axl.text(0.04, 0.86, "Python -> FEMM 5 (TCP, one line per request)", fontsize=8, color=INK2,
                 transform=axl.transAxes)
        y = 0.78
        for ln in keep:
            s = ln if len(ln) <= 44 else ln[:41] + "..."
            axl.text(0.04, y, s, fontsize=7.6, family="monospace", color="#1f5fa8", transform=axl.transAxes)
            y -= 0.062
        tq = f["torque"]
        axl.text(0.04, 0.08, f"torque read back: {tq:+.4f} N*m" if tq is not None else "", fontsize=8.5, color=INK,
                 family="monospace", transform=axl.transAxes)
        axl.text(0.04, 0.02, "each frame is one magnetostatic solve, not a transient", fontsize=7, color=INK2,
                 transform=axl.transAxes)
        ax = fig.add_axes([0.48, 0.02, 0.5, 0.96])
        tri = Triangulation(f["nodes"][:, 0], f["nodes"][:, 1], f["tri"])
        ax.tripcolor(tri, facecolors=np.asarray(f["B"], dtype=float), cmap=cmap, vmin=0, vmax=anim["b_max_T"],
                     shading="flat")
        for poly in f.get("outline") or []:
            q = np.asarray(poly, dtype=float)
            ax.plot(q[:, 0], q[:, 1], color=INK2, lw=0.4)
        ax.set_xlim(zoom[0], zoom[1])
        ax.set_ylim(zoom[2], zoom[3])
        _style_axes(ax)
        images.append(fig_to_image(fig))
    size = gif_from_images(images, out, fps=2.5, colors=64)
    return {"size": size, "frames": len(images)}


# ============================================================================= per-case experiments

def run_case(link, key: str, name: str, params: dict, title: str, out: Path, work: Path, args) -> dict:
    import numpy as np

    from femm_agent import diagnostics, estimate, experiments, experiments_induction, templates
    from femm_agent.experiments_core import Ops, as_float
    from femm_agent.studio import offers

    t0 = time.time()
    d = work / key
    d.mkdir(parents=True, exist_ok=True)
    model = (d / f"{key}.fem").as_posix()
    meta = templates.build(link, name, model, **params)
    p = meta["parameters"]
    files: dict[str, int] = {}
    files[f"{key}_geometry.png"] = geometry_figure(key, title, model, p, meta, out / f"{key}_geometry.png")
    from femm_agent import femfile
    from femm_agent.studio import geometry

    g = geometry.preview_geometry(femfile.parse_file(model))
    zoom = device_box(g, 0.06)
    if key == "round_wire":
        r = p["radius"]
        zoom = [-2.4 * r, 2.4 * r, -2.4 * r, 2.4 * r]
    axisym = meta.get("problem") == "axisymmetric" or name == "coilgun"
    ops = Ops(link)
    ops.solve()
    head: dict = {"template": name, "parameters_changed": params}
    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))
    head["health_verdict"] = hc["summary"]["verdict"]
    head["health_failing"] = hc["summary"].get("failing", [])
    # ok = None: "not applicable" (e.g. the linear-energy identities with magnets) or informational
    head["health_inconclusive"] = {c["name"]: ("not applicable" if str(c.get("message", "")).startswith("not applicable")
                                               else "informational") for c in hc["checks"] if c.get("ok") is None}
    head["health_checks"] = {"passed": hc["summary"]["passed"], "failed": hc["summary"]["failed"],
                             "inconclusive": hc["summary"]["not_applicable"]}
    ops.solve()
    ftitle = "|B| and flux lines" + (" (Re A at t = 0)" if (p.get("frequency") or 0) > 0 and name != "induction" else "")
    if name == "induction":
        ftitle = f"|B| (peak) and flux lines, slip {p['slip']:g}, rotor frame"
    # flux lines: the levels span the whole model, so a machine gets that many loops per pole and with many
    # poles the lines merge into a dark band (spm_outer, 10 poles); keep about 72 / poles (18 at 4, 7 at 10)
    nlev = max(6, round(72 / int(meta["poles"]))) if meta.get("poles") else 18
    fld = field_figure(link, model, out / f"{key}_field.png", ftitle, zoom, axisym=axisym, levels=nlev)
    files[f"{key}_field.png"] = fld.pop("size")
    head.update({k: v if isinstance(v, int) else sig(v) for k, v in fld.items()})
    est = meta.get("estimate") or {}

    if key in ROTATING:
        o = next(x for x in offers.offers(meta) if x["id"] == "cogging")
        opts = offers.clean_options(o, {"steps": 31, "periods": 1.0})
        r = offers.run_offer(link, "cogging", opts, meta, d / "exp", model)
        s = r["summary"]
        head["cogging"] = {"peak_to_peak_Nm": sig(s["peak_to_peak_Nm"]), "period_deg": sig(s["period_deg"]),
                           "steps": 31, "method": offers.rotor_method(meta), "verdict": r["health_summary"]["verdict"],
                           "failing": r["health_summary"].get("failing", [])}
        ang = [row[0] for row in r["rows"]]
        tq = [row[r["columns"].index("cogging_torque_Nm")] for row in r["rows"]] if "cogging_torque_Nm" in r["columns"] \
            else [row[1] for row in r["rows"]]
        files[f"{key}_cogging.png"] = curve_figure(out / f"{key}_cogging.png", ang, {"cogging torque": tq},
                                                   f"{title}: cogging torque", "rotor angle (deg mech)", "torque (N*m)")
        if not args.no_gif:
            R = meta["radii_mm"]["outer"] * 1.03
            anim = rotation_gif(link, meta, model, out / f"{key}_rotation.gif", d, args.frames, [-R, R, -R, R],
                                f"{key}: |B| and flux lines, open circuit")
            files[f"{key}_rotation.gif"] = anim["size"]
            head["animation"] = {k: sig(v) if isinstance(v, float) else v for k, v in anim.items()
                                 if k in ("frames", "colors", "method", "electrical_period_deg", "b_max_T",
                                          "torque_mean_Nm")}
            if key == "spm":
                hw = how_it_works_gif(anim, out / "how_it_works.gif", [-R, R, -R, R])
                files["how_it_works.gif"] = hw["size"]
    elif name == "induction":
        o = next(x for x in offers.offers(meta) if x["id"] == "torque_vs_slip")
        opts = offers.clean_options(o, {})
        r = offers.run_offer(link, "torque_vs_slip", opts, meta, d / "exp", model)
        cols = r["columns"]
        rows = sorted(r["rows"], key=lambda q: q[cols.index("slip")])
        sl = [q[cols.index("slip")] for q in rows]
        tq = [q[cols.index("torque_Nm")] for q in rows]
        k = int(np.argmax(tq))
        head["torque_vs_slip"] = {"slips": sl, "torque_Nm": [sig(v) for v in tq], "peak_torque_Nm": sig(tq[k]),
                                  "slip_at_peak": sl[k], "verdict": r["health_summary"]["verdict"],
                                  "failing": r["health_summary"].get("failing", []),
                                  "current_A_peak": p["current"], "frequency_Hz": p["frequency"]}
        files["induction_torque_slip.png"] = curve_figure(
            out / "induction_torque_slip.png", sl, {"torque (WST, frozen rotor)": tq},
            f"Induction motor: torque vs slip ({p['current']:g} A peak, {p['frequency']:g} Hz, current-fed)",
            "slip", "torque (N*m)", xlog=True, note="one time-harmonic solve per slip, rotor frame")
    elif name == "inductor_ei":
        it = meta["inductance_test"]
        r = experiments.inductance(link, it["circuits"], currents=it["currents"], out_dir=d / "exp", restore_path=model)
        cols = r["columns"]
        cur = [q[cols.index("current_A")] for q in r["rows"]]
        ls = [q[cols.index("L_secant_H")] * 1e3 for q in r["rows"]]
        head["L_of_I"] = {"currents_A": cur, "L_secant_mH": [sig(v) for v in ls], "verdict": r["health_summary"]["verdict"],
                          "estimate_mH_ideal_iron": sig(est["inductance_H"] * 1e3)}
        files["inductor_ei_L_of_I.png"] = curve_figure(out / "inductor_ei_L_of_I.png", cur, {"L secant (FEM)": ls},
                                                       f"EI inductor: L(I), {p['core']}, gap {p['gap']:g} mm",
                                                       "current (A)", "secant inductance (mH)",
                                                       note="one magnetostatic solve per current")
    elif name == "solenoid":
        r = experiments.force_vs_position(link, meta["motion"]["groups"], dy=0.2, steps=9, out_dir=d / "exp",
                                          restore_path=model, tolerance=0.05)
        cols = r["columns"]
        pos = [q[cols.index("position")] for q in r["rows"]] if "position" in cols else [0.2 * i for i in range(9)]
        f = [q[cols.index("F_along_motion_N")] for q in r["rows"]]
        vw = [q[cols.index("F_virtual_work_N")] for q in r["rows"]]
        gaps = [p["gap"] - x for x in pos]
        head["force_stroke"] = {"gap_mm": [sig(x) for x in gaps], "F_wst_N": [sig(v) for v in f],
                                "F_virtual_work_N": [sig(v) for v in vw], "F_at_built_gap_N": sig(f[0]),
                                "estimate_N": sig(est["force_N"]), "F_over_estimate": sig(f[0] / est["force_N"]),
                                "verdict": r["health_summary"]["verdict"],
                                "failing": r["health_summary"].get("failing", [])}
        files["solenoid_force_stroke.png"] = curve_figure(
            out / "solenoid_force_stroke.png", gaps, {"weighted stress tensor": f, "virtual work dW'/dx": vw},
            f"Solenoid: pull force vs gap ({p['turns']} turns x {p['current']:g} A)", "working gap (mm)",
            "force on the plunger (N)", invert_x=True, note="one magnetostatic solve per position")
    elif name == "transformer":
        n1, n2, i1 = p["turns_primary"], p["turns_secondary"], p["current_primary"]
        ops.solve()
        p1, p2 = ops.circuit("primary")["flux"].real, ops.circuit("secondary")["flux"].real
        ops.close_post()
        ops.set_current("secondary", meta["short_circuit_secondary_current"])
        ops.solve()
        w = as_float(ops.block_integral(2))
        fs = field_figure(link, model, out / "transformer_field_short_circuit.png",
                          f"Short circuit: I2 = {meta['short_circuit_secondary_current']:g} A, leakage field", zoom)
        files["transformer_field_short_circuit.png"] = fs["size"]
        ops.close_post()
        ops.set_current("secondary", 0.0)
        ls = 2 * w / i1 ** 2
        head["transformer"] = {"open_circuit_ratio_error": sig((p2 / p1) / (n2 / n1) - 1, 3),
                               "leakage_H": sig(ls), "leakage_estimate_H": sig(est["leakage_inductance_H"]),
                               "leakage_over_estimate": sig(ls / est["leakage_inductance_H"])}
    elif name == "ccore":
        x, y = meta["probe_gap_point"]
        ops.solve()
        b = math.hypot(*[as_float(v) for v in ops.point(x, y).values()][1:3])
        c = ops.circuit("coil")
        ops.close_post()
        head["ccore"] = {"gap_B_T": sig(b), "gap_B_estimate_T": sig(est["gap_B_T"]),
                         "L_H": sig(c["flux"].real / c["current"].real), "L_estimate_no_fringing_H": sig(est["inductance_H"])}
    elif name == "coilgun":
        ops.solve()
        c = ops.circuit("coil")
        ops.close_post()
        head["coilgun"] = {"L_H": sig(c["flux"].real / c["current"].real), "J_A_per_mm2": sig(meta["J_A_per_mm2"])}
    elif name == "round_wire":
        ops.solve()
        c = ops.circuit("wire")
        ops.close_post()
        z = c["voltage"] / c["current"]
        depth_m = p["depth"] / 1000.0
        zi = estimate.round_wire_internal_impedance(p["radius"] / 1000.0, meta["sigma_S_per_m"], p["frequency"]) * depth_m
        head["round_wire"] = {"R_ohm": sig(z.real), "R_bessel_ohm": sig(zi.real), "R_diff": sig(z.real / zi.real - 1, 3),
                              "R_dc_ohm": sig(est["R_dc_ohm"]), "frequency_Hz": p["frequency"]}
    head["files"] = files
    head["seconds"] = round(time.time() - t0, 1)
    return head


def run_efficiency_case(link, key: str, name: str, params: dict, title: str, out: Path, work: Path, args) -> dict:
    """Torque-speed envelope and efficiency estimate with the Studio's default drive limits
    (offers.pm_drive_defaults) and iron loss from the FEMM 5 example's M-19 coefficients: one figure,
    efficiency contours over speed and torque beside the operating trajectory in the id-iq plane."""
    import numpy as np

    from femm_agent import experiments_dqmap, templates
    from femm_agent.studio import offers

    t0 = time.time()
    d = work / key
    d.mkdir(parents=True, exist_ok=True)
    model = (d / f"{key}.fem").as_posix()
    meta = templates.build(link, name, model, **params)
    lim = offers.pm_drive_defaults(meta)
    r = experiments_dqmap.efficiency_map(
        link, i_max=lim["i_max"], v_dc=lim["v_dc"], winding=experiments_dqmap.winding_from_template(meta),
        iron_loss=lim["iron_loss"] if lim["iron_loss"] != "none" else None, poles=meta["poles"], slots=meta["slots"],
        method="age", gap_boundary=meta["air_gap_boundary"], gap_side=meta["air_gap_rotor_side"],
        rotate_groups=meta["rotate_groups"], out_dir=d / "exp", restore_path=model)
    s = r["summary"]
    files = {f"{key}_map.png": efficiency_figure(r, lim, out / "ipm_v_efficiency_map.png")}
    checks = {c["name"]: (sig(c["value"]) if isinstance(c["value"], float) else c["value"]) for c in r["health"]}
    return {"template": name, "parameters_changed": params, "i_max_A": lim["i_max"], "v_dc_V": lim["v_dc"],
            "r_phase_ohm": sig(s["r_phase_ohm"]), "base_speed_rpm": sig(s["base_speed_rpm"]),
            "max_speed_rpm": sig(s["max_speed_rpm"]) if s["max_speed_rpm"] else None,
            "peak_torque_Nm": sig(s["peak_torque_Nm"]), "max_power_W": sig(s["max_power_W"]),
            "peak_efficiency": sig(s["peak_efficiency"]), "peak_efficiency_at": s["peak_efficiency_at"],
            "loss_model": s["loss_model"], "checks": checks, "verdict": r["health_summary"]["verdict"],
            "solves": r["timing"]["solves"], "files": {"ipm_v_efficiency_map.png": files[f"{key}_map.png"]},
            "seconds": round(time.time() - t0, 1)}


def efficiency_figure(r: dict, lim: dict, path: Path) -> int:
    """The gallery figure from an efficiency_map result (its json works too): efficiency contours over
    speed and torque (values below 70 % share the lowest colour) beside the id-iq trajectory."""
    import numpy as np

    from femm_agent import experiments_dqmap

    s = r["summary"]
    cols = r["columns"]
    rows = r["rows"]
    speeds = sorted({q[cols.index("speed_rpm")] for q in rows})
    levels = sorted({q[cols.index("torque_Nm")] for q in rows})
    eta = np.full((len(levels), len(speeds)), np.nan)
    for q in rows:
        if q[cols.index("efficiency")] is not None:
            eta[levels.index(q[cols.index("torque_Nm")]), speeds.index(q[cols.index("speed_rpm")])] = \
                100 * q[cols.index("efficiency")]
    env = r["envelope"]
    ec = r["envelope_columns"]
    plt = _plt()
    from matplotlib.colors import LinearSegmentedColormap

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10.4, 4.3), dpi=100, gridspec_kw={"width_ratios": [1.35, 1]})
    fig.patch.set_facecolor(SURFACE)
    cmap = LinearSegmentedColormap.from_list("b", BLUES)
    top = float(np.nanmax(eta))
    lv = [x for x in (70, 80, 85, 88, 90, 91, 92, 93, 94, 95, 96, 97, 98) if x < top]
    cs = a1.contourf(speeds, levels, np.clip(eta, 70, None), levels=lv + [top + 1e-6], cmap=cmap)
    ln = a1.contour(speeds, levels, eta, levels=lv[1:], colors=INK2, linewidths=0.5)
    a1.clabel(ln, fontsize=7, fmt="%g")
    es = [e[ec.index("speed_rpm")] for e in env if e[ec.index("torque_Nm")]]
    et = [e[ec.index("torque_Nm")] for e in env if e[ec.index("torque_Nm")]]
    a1.plot(es, et, color=INK, lw=1.6, label="max torque (envelope)")
    a1.axvline(s["base_speed_rpm"], color=INK2, lw=0.8, ls=":", label=f"base speed {s['base_speed_rpm']:.0f} rpm")
    cb = fig.colorbar(cs, ax=a1, shrink=0.85)
    cb.set_label("efficiency, estimate (%); below 70 one colour", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    a1.set_title(f"Efficiency estimate, copper + iron ({lim['i_max']:g} A peak, {lim['v_dc']:g} V dc)", fontsize=9,
                 loc="left", color=INK)
    a1.set_xlabel("speed (rpm)")
    a1.set_ylabel("torque (N*m)")
    a1.legend(frameon=True, facecolor=SURFACE, edgecolor="none", fontsize=7, loc="lower left")
    m = experiments_dqmap.dqmap.load_map(r["files"]["map_npz"])
    half = len(m["iq_A"]) // 2
    I_d, I_q = np.meshgrid(m["id_A"], m["iq_A"][half:], indexing="ij")
    tq = m["torque_fem_Nm"][:, half:]
    c2 = a2.contour(I_d, I_q, tq, levels=8, colors="#c9ced4", linewidths=0.8)
    a2.clabel(c2, fontsize=6, fmt="%.2g")
    th = np.linspace(np.pi / 2, np.pi, 80)
    a2.plot(lim["i_max"] * np.cos(th), lim["i_max"] * np.sin(th), "--", color=INK2, lw=1, label="current limit")
    mt = r["mtpa"]
    a2.plot([q[1] for q in mt], [q[2] for q in mt], color="#2a78d6", lw=2, label="MTPA")
    a2.plot([e[ec.index("id_A")] for e in env if e[ec.index("torque_Nm")]],
            [e[ec.index("iq_A")] for e in env if e[ec.index("torque_Nm")]], "-o", ms=2.5, color=FLUX, lw=1.6,
            label="max torque vs speed")
    a2.set_aspect("equal")
    a2.set_xlim(m["id_A"][0], 0)
    a2.set_ylim(0, m["iq_A"][-1])
    a2.set_title("id-iq plane (FEM torque contours, N*m)", fontsize=9, loc="left", color=INK)
    a2.set_xlabel("i_d (A)")
    a2.set_ylabel("i_q (A)")
    a2.legend(frameon=False, fontsize=7, loc="lower left")
    for ax in (a1, a2):
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.text(0.01, 0.01, "Static solves (flux-linkage map averaged over rotor positions), not a transient simulation.\n"
                         "Efficiency is an ESTIMATE: copper (estimated DC R) + iron (FEMM 5 example coefficients); "
                         f"{NEGLECTED_TEXT}.", fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    return save_png(fig, path, colors=96)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", nargs="?", default=str(ROOT / "docs" / "images" / "gallery"))
    ap.add_argument("--femm-dir", help="FEMM 5 bin folder (default: FEMM_DIR or the default install)")
    ap.add_argument("--work", help="folder for models and experiment output (default: a temporary folder)")
    ap.add_argument("--only", help="comma-separated case keys (default: all)")
    ap.add_argument("--frames", type=int, default=24, help="frames per rotation GIF (one electrical period)")
    ap.add_argument("--no-gif", action="store_true", help="skip the rotation animations")
    args = ap.parse_args(argv)
    if args.femm_dir:
        os.environ["FEMM_DIR"] = args.femm_dir
    from femm_agent import __version__, ipc
    from femm_agent.config import femm_version, find_femm

    inst = find_femm()
    if inst is None:
        print("FEMM 5 not found: pass --femm-dir or set FEMM_DIR", file=sys.stderr)
        return 2
    out = Path(args.out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(args.work).resolve() if args.work else Path(tempfile.mkdtemp(prefix="femm-gallery-"))
    work.mkdir(parents=True, exist_ok=True)
    only = set(args.only.split(",")) if args.only else None
    hl_path = out / "headlines.json"
    headlines = json.loads(hl_path.read_text(encoding="utf-8")) if hl_path.is_file() and only else {}
    headlines.setdefault("_run", {})
    ver = (femm_version(inst) or "").splitlines()
    headlines["_run"] = {"suite_version": __version__, "femm_version": ver[0] if ver else None,
                         "script": "scripts/make_gallery.py", "date": time.strftime("%Y-%m-%d")}
    link = ipc.launch(inst, port=ipc.pick_free_port(49960), cwd=str(work))
    try:
        for key, name, params, title in CASES:
            if only and key not in only:
                continue
            print(f"[{key}] ...", file=sys.stderr, flush=True)
            run = run_efficiency_case if key in EFFICIENCY else run_case
            headlines[key] = run(link, key, name, params, title, out, work, args)
            print(f"[{key}] {headlines[key]['seconds']} s", file=sys.stderr, flush=True)
    finally:
        link.close()
    hl_path.write_text(json.dumps(headlines, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(headlines, indent=1, sort_keys=True))
    total = 0
    bad = []
    print("\nsize table", file=sys.stderr)
    for f in sorted(out.iterdir()):
        if f.suffix.lower() not in (".png", ".gif"):
            continue
        n = f.stat().st_size
        total += n
        lim = GIF_BUDGET if f.suffix.lower() == ".gif" else PNG_BUDGET
        flag = "" if n <= lim else "  OVER BUDGET"
        if flag:
            bad.append(f.name)
        print(f"{f.name:40s} {n / 1000:8.1f} kB{flag}", file=sys.stderr)
    print(f"{'total':40s} {total / 1e6:8.2f} MB{'  OVER BUDGET' if total > TOTAL_BUDGET else ''}", file=sys.stderr)
    return 1 if bad or total > TOTAL_BUDGET else 0


if __name__ == "__main__":
    sys.exit(main())
