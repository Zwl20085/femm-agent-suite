"""PNG figures for experiments and field maps (matplotlib is optional: every function returns
``None`` instead of raising when it is missing). Uses the Agg backend; never opens a window.

Style: one y-axis per chart, thin 2 px lines, recessive grid, a legend whenever there are two or
more series, fixed categorical colour order, and a single-hue sequential ramp for |B| maps.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

# fixed categorical order (validated colour-blind-safe reference palette, light surface)
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
INK = "#0b0b0b"
INK2 = "#52514e"
GRID = "#e4e3df"
SURFACE = "#fcfcfb"


def _plt():
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt

        return plt
    except Exception:
        return None


def available() -> bool:
    return _plt() is not None


def _style(ax, title, xlabel, ylabel):
    ax.set_facecolor(SURFACE)
    ax.set_title(title, color=INK, fontsize=11, loc="left")
    ax.set_xlabel(xlabel, color=INK2, fontsize=9)
    ax.set_ylabel(ylabel, color=INK2, fontsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.tick_params(colors=INK2, labelsize=8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)


def plot_curves(path: str | Path, x: Sequence[float], series: Mapping[str, Sequence[float]], *, title: str = "",
                xlabel: str = "", ylabel: str = "", markers: bool = True, dashed: Sequence[str] = ()) -> str | None:
    """Line chart of one or more series sharing x and one y unit (never mix units on one chart)."""
    plt = _plt()
    if plt is None:
        return None
    fig, ax = plt.subplots(figsize=(6.4, 3.8), dpi=120)
    fig.patch.set_facecolor(SURFACE)
    for k, (name, y) in enumerate(series.items()):
        ax.plot(list(x), list(y), color=SERIES[k % len(SERIES)], linewidth=2,
                linestyle="--" if name in dashed else "-", marker="o" if markers else None, markersize=3.5,
                label=name)
    _style(ax, title, xlabel, ylabel)
    if len(series) >= 2:
        ax.legend(frameon=False, fontsize=8, labelcolor=INK2)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_harmonics(path: str | Path, orders: Sequence[int], amplitudes: Sequence[float], *, title: str = "",
                   xlabel: str = "harmonic order", ylabel: str = "amplitude", max_order: int = 30,
                   skip_dc: bool = True) -> str | None:
    """Bar chart of a single-sided amplitude spectrum."""
    plt = _plt()
    if plt is None:
        return None
    pairs = [(o, a) for o, a in zip(orders, amplitudes) if o <= max_order and (o > 0 or not skip_dc)]
    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=120)
    fig.patch.set_facecolor(SURFACE)
    ax.bar([p[0] for p in pairs], [p[1] for p in pairs], color=SERIES[0], width=0.7)
    _style(ax, title, xlabel, ylabel)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_field(path: str | Path, nodes, elements, values, *, title: str = "|B| (T)", label: str = "|B| (T)",
               vmax: float | None = None, outline=None, xlim=None, ylim=None) -> str | None:
    """Element-constant colour map from bulk arrays: ``nodes`` (N,2), ``elements`` (M,>=3) with
    0-based node indices, ``values`` (M,) e.g. |B| from ``mo_getallb``. ``xlim``/``ylim`` zoom."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.tri import Triangulation

    p = np.asarray(nodes, dtype=float)
    t = np.asarray(elements)[:, :3].astype(int)
    v = np.asarray(values, dtype=float)
    cmap = LinearSegmentedColormap.from_list("blues", ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"])
    fig, ax = plt.subplots(figsize=(6.0, 5.2), dpi=130)
    fig.patch.set_facecolor(SURFACE)
    tri = Triangulation(p[:, 0], p[:, 1], t)
    pc = ax.tripcolor(tri, facecolors=v, cmap=cmap, vmin=0, vmax=vmax if vmax else float(np.percentile(v, 99.5)),
                      shading="flat")
    if outline is not None:
        for seg in outline:
            ax.plot([seg[0][0], seg[1][0]], [seg[0][1], seg[1][1]], color=INK2, linewidth=0.5)
    ax.set_aspect("equal")
    if xlim:
        ax.set_xlim(*xlim)
    if ylim:
        ax.set_ylim(*ylim)
    _style(ax, title, "", "")
    ax.grid(False)
    cb = fig.colorbar(pc, ax=ax, shrink=0.8)
    cb.set_label(label, color=INK2, fontsize=9)
    cb.ax.tick_params(labelsize=8, colors=INK2)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_mesh(path: str | Path, nodes, elements, *, title: str = "mesh", xlim=None, ylim=None) -> str | None:
    plt = _plt()
    if plt is None:
        return None
    import numpy as np
    from matplotlib.tri import Triangulation

    p = np.asarray(nodes, dtype=float)
    t = np.asarray(elements)[:, :3].astype(int)
    fig, ax = plt.subplots(figsize=(6.0, 5.2), dpi=130)
    fig.patch.set_facecolor(SURFACE)
    ax.triplot(Triangulation(p[:, 0], p[:, 1], t), color=SERIES[0], linewidth=0.2)
    ax.set_aspect("equal")
    if xlim:
        ax.set_xlim(*xlim)
    if ylim:
        ax.set_ylim(*ylim)
    _style(ax, title, "", "")
    ax.grid(False)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


# ----------------------------------------------------------------------------- dq maps and drive performance

def _ramp():
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("blues", ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"])


def plot_dq_maps(path: str | Path, id_axis, iq_axis, psi_d, psi_q, *, title: str = "Flux-linkage map") -> str | None:
    """Two contour panels psi_d(id, iq) and psi_q(id, iq) (Wb), arrays indexed [id, iq]."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    I_d, I_q = np.meshgrid(np.asarray(id_axis, float), np.asarray(iq_axis, float), indexing="ij")
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0), dpi=120)
    fig.patch.set_facecolor(SURFACE)
    for ax, z, name in ((axes[0], psi_d, "psi_d (Wb)"), (axes[1], psi_q, "psi_q (Wb)")):
        cs = ax.contourf(I_d, I_q, np.asarray(z, float), levels=14, cmap=_ramp())
        ln = ax.contour(I_d, I_q, np.asarray(z, float), levels=7, colors=INK2, linewidths=0.6)
        ax.clabel(ln, fontsize=7, fmt="%.3g")
        _style(ax, name, "i_d (A)", "i_q (A)")
        ax.grid(False)
        cb = fig.colorbar(cs, ax=ax, shrink=0.85)
        cb.ax.tick_params(labelsize=7, colors=INK2)
    fig.suptitle(title, x=0.01, ha="left", color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_dq_trajectory(path: str | Path, id_axis, iq_axis, torque, *, i_max: float, mtpa=None, envelope=None,
                       title: str = "Operating trajectory in the id-iq plane") -> str | None:
    """Torque contours over (id, iq), the current-limit circle, the MTPA curve and the envelope's
    operating points (field weakening / MTPV) as the speed rises."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    I_d, I_q = np.meshgrid(np.asarray(id_axis, float), np.asarray(iq_axis, float), indexing="ij")
    fig, ax = plt.subplots(figsize=(6.4, 5.0), dpi=120)
    fig.patch.set_facecolor(SURFACE)
    ln = ax.contour(I_d, I_q, np.asarray(torque, float), levels=10, colors=GRID, linewidths=0.9)
    ax.clabel(ln, fontsize=7, fmt="%.3g N*m", colors=INK2)
    th = np.linspace(np.pi / 2, np.pi, 100)
    ax.plot(i_max * np.cos(th), i_max * np.sin(th), color=INK2, linewidth=1.2, linestyle="--", label="current limit")
    if mtpa:
        ax.plot([p[0] for p in mtpa], [p[1] for p in mtpa], color=SERIES[0], linewidth=2, label="MTPA")
    if envelope:
        ax.plot([p[0] for p in envelope], [p[1] for p in envelope], color=SERIES[1], linewidth=2, marker="o",
                markersize=3, label="max torque vs speed (FW / MTPV)")
    ax.set_xlim(float(np.min(id_axis)), 0)
    ax.set_ylim(0, float(np.max(iq_axis)))
    ax.set_aspect("equal")
    _style(ax, title, "i_d (A)", "i_q (A)")
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_envelope(path: str | Path, speed_rpm, torque, power_kw, *, base_speed_rpm: float | None = None,
                  title: str = "Torque-speed envelope") -> str | None:
    """Two stacked panels sharing the speed axis: maximum torque (N*m) and shaft power (kW)."""
    plt = _plt()
    if plt is None:
        return None
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(6.4, 5.2), dpi=120, sharex=True)
    fig.patch.set_facecolor(SURFACE)
    sp = [s for s, t in zip(speed_rpm, torque) if t is not None]
    a1.plot(sp, [t for t in torque if t is not None], color=SERIES[0], linewidth=2)
    a2.plot(sp, [p for p, t in zip(power_kw, torque) if t is not None], color=SERIES[1], linewidth=2)
    for ax in (a1, a2):
        if base_speed_rpm:
            ax.axvline(base_speed_rpm, color=INK2, linewidth=0.8, linestyle=":")
    _style(a1, title, "", "max torque (N*m)")
    _style(a2, "", "speed (rpm)", "power at max torque (kW)")
    if base_speed_rpm:
        a1.text(base_speed_rpm, a1.get_ylim()[1] * 0.97, " base speed", color=INK2, fontsize=8, va="top")
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def plot_efficiency_map(path: str | Path, speeds, torques, eta, *, env_speed=None, env_torque=None,
                        title: str = "Efficiency map (estimate)", label: str = "efficiency (%)",
                        note: str | None = None) -> str | None:
    """Filled contours of ``eta`` (2D, [torque, speed], NaN outside the envelope, in %) with the
    envelope drawn on top."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    z = np.asarray(eta, float)
    fig, ax = plt.subplots(figsize=(6.8, 4.6), dpi=120)
    fig.patch.set_facecolor(SURFACE)
    finite = z[np.isfinite(z)]
    if finite.size:
        lo = max(50.0, float(np.floor(np.percentile(finite, 5) / 2) * 2))
        levels = [x for x in (50, 60, 70, 75, 80, 84, 86, 88, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99) if x >= lo]
        top = float(np.nanmax(z))
        levels = [lo] + [x for x in levels if lo < x < top] + [top + 1e-6]
        cs = ax.contourf(np.asarray(speeds, float), np.asarray(torques, float), z, levels=levels, cmap=_ramp())
        ln = ax.contour(np.asarray(speeds, float), np.asarray(torques, float), z, levels=levels[1:-1], colors=INK2,
                        linewidths=0.5)
        ax.clabel(ln, fontsize=7, fmt="%g")
        cb = fig.colorbar(cs, ax=ax, shrink=0.85)
        cb.set_label(label, color=INK2, fontsize=9)
        cb.ax.tick_params(labelsize=7, colors=INK2)
    if env_speed is not None:
        ax.plot([s for s, t in zip(env_speed, env_torque) if t is not None], [t for t in env_torque if t is not None],
                color=INK, linewidth=1.6)
    _style(ax, title, "speed (rpm)", "torque (N*m)")
    ax.grid(False)
    if note:
        fig.text(0.01, 0.01, note, fontsize=7, color=INK2)
        fig.tight_layout(rect=(0, 0.04, 1, 1))
    else:
        fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return str(path)
