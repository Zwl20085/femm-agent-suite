"""PNG figures for experiments and field maps (matplotlib is optional: every function returns
``None`` instead of raising when it is missing). Uses the Agg backend; never opens a window.

Style: one y-axis per chart, thin 2 px lines, recessive grid, a legend whenever there are two or
more series, fixed categorical colour order, and a single-hue sequential ramp for |B| maps.

Themes: every figure function takes ``theme="light"`` (default; reports and downloads) or
``"dark"``. Both themes draw the same data with the same limits, levels and series order; only the
surface, inks and the colours change. The palette follows FEMM Studio's tokens (primary blue, the
flux / copper orange as the second series). Inside ``with dark_companions():`` every light figure
also writes a dark twin next to it (``name.dark.png``, see ``dark_path``): FEMM Studio uses that to
show dark images in its dark theme while the files it lists for download stay light.
"""
from __future__ import annotations

import contextlib
import contextvars
import functools
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

# Fixed categorical order per theme. Light: Studio's chart blue, Studio's flux/copper orange
# (--ph-0), then the validated colour-blind-safe reference order. Dark: the same hues stepped for
# the dark surface. Both pass the dataviz palette validator (lightness band, chroma, adjacent CVD
# separation >= 8, normal-vision floor; dark: every slot >= 3:1 against the surface; light: four
# slots under 3:1, so two or more series always get a legend).
PALETTES: dict[str, dict[str, Any]] = {
    "light": {
        "surface": "#ffffff", "ink": "#17191c", "ink2": "#565c63", "grid": "#e4e5e1", "contour": "#b9bdb8",
        "series": ["#2a78d6", "#e0812a", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"],
        # sequential |B| / map ramp: near the surface at 0, darkest at the top of the scale
        "ramp": ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"],
    },
    "dark": {
        "surface": "#181b1e", "ink": "#e7e8e9", "ink2": "#a3a9b0", "grid": "#2a2f33", "contour": "#59626b",
        "series": ["#5c9ded", "#d07421", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
        # same encoding: 0 recedes into the (dark) surface, the top of the scale stands out (light)
        "ramp": ["#1d2630", "#173f70", "#2a6fc4", "#6aa5f0", "#dce9fb"],
    },
}
THEMES = tuple(PALETTES)

# light values under their historical names (callers outside this module may use them)
SERIES = PALETTES["light"]["series"]
INK = PALETTES["light"]["ink"]
INK2 = PALETTES["light"]["ink2"]
GRID = PALETTES["light"]["grid"]
SURFACE = PALETTES["light"]["surface"]

_COMPANION: contextvars.ContextVar[bool] = contextvars.ContextVar("femm_plot_dark_companion", default=False)


def palette(theme: str = "light") -> dict[str, Any]:
    if theme not in PALETTES:
        raise ValueError(f"theme must be one of {THEMES}, not {theme!r}")
    return PALETTES[theme]


def dark_path(path: str | Path) -> Path:
    """Where the dark twin of a light figure goes: ``a/b/name.png`` -> ``a/b/name.dark.png``."""
    p = Path(path)
    return p.with_name(p.stem + ".dark" + p.suffix)


@contextlib.contextmanager
def dark_companions(on: bool = True) -> Iterator[None]:
    """Within the block every light figure also writes its dark twin (``dark_path``). The twin is a
    second render of the same data, so it costs matplotlib time, never a solve."""
    tok = _COMPANION.set(bool(on))
    try:
        yield
    finally:
        _COMPANION.reset(tok)


def companions_active() -> bool:
    """True inside ``with dark_companions():`` (for renderers outside this module, e.g. the animation GIF)."""
    return _COMPANION.get()


def _closing(fn: Callable[..., str | None], *args, **kw) -> str | None:
    """Call a figure function; when it raises, close the figure it had opened (pyplot keeps it alive)."""
    plt = _plt()
    before = set(plt.get_fignums()) if plt else set()
    try:
        return fn(*args, **kw)
    except Exception:
        if plt:
            for n in set(plt.get_fignums()) - before:
                plt.close(n)
        raise


def _themed(fn: Callable[..., str | None]) -> Callable[..., str | None]:
    @functools.wraps(fn)
    def wrapper(path, *args, theme: str = "light", **kw):
        palette(theme)
        out = _closing(fn, path, *args, theme=theme, **kw)
        if out is not None and theme == "light" and _COMPANION.get():
            try:
                _closing(fn, dark_path(path), *args, theme="dark", **kw)
            except Exception:           # a missing twin only means the page shows the light image
                pass
        return out
    return wrapper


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


def _style(ax, title, xlabel, ylabel, pal=None):
    pal = pal or PALETTES["light"]
    ax.set_facecolor(pal["surface"])
    ax.set_title(title, color=pal["ink"], fontsize=11, loc="left")
    ax.set_xlabel(xlabel, color=pal["ink2"], fontsize=9)
    ax.set_ylabel(ylabel, color=pal["ink2"], fontsize=9)
    ax.grid(True, color=pal["grid"], linewidth=0.8)
    ax.tick_params(colors=pal["ink2"], labelsize=8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(pal["contour"] if pal is PALETTES["dark"] else pal["grid"])


def _colorbar(fig, mappable, ax, pal, label=None, shrink=0.85, labelsize=7):
    cb = fig.colorbar(mappable, ax=ax, shrink=shrink)
    if label:
        cb.set_label(label, color=pal["ink2"], fontsize=9)
    cb.ax.tick_params(labelsize=labelsize, colors=pal["ink2"])
    cb.outline.set_edgecolor(pal["grid"])
    return cb


def _legend(ax, pal, **kw):
    ax.legend(frameon=False, fontsize=8, labelcolor=pal["ink2"], **kw)


def _save(plt, fig, path, pal) -> str:
    fig.savefig(path, facecolor=pal["surface"])
    plt.close(fig)
    return str(path)


@_themed
def plot_curves(path: str | Path, x: Sequence[float], series: Mapping[str, Sequence[float]], *, title: str = "",
                xlabel: str = "", ylabel: str = "", markers: bool = True, dashed: Sequence[str] = (),
                theme: str = "light") -> str | None:
    """Line chart of one or more series sharing x and one y unit (never mix units on one chart)."""
    plt = _plt()
    if plt is None:
        return None
    pal = palette(theme)
    fig, ax = plt.subplots(figsize=(6.4, 3.8), dpi=120)
    fig.patch.set_facecolor(pal["surface"])
    for k, (name, y) in enumerate(series.items()):
        ax.plot(list(x), list(y), color=pal["series"][k % len(pal["series"])], linewidth=2,
                linestyle="--" if name in dashed else "-", marker="o" if markers else None, markersize=3.5,
                label=name)
    _style(ax, title, xlabel, ylabel, pal)
    if len(series) >= 2:
        _legend(ax, pal)
    fig.tight_layout()
    return _save(plt, fig, path, pal)


@_themed
def plot_harmonics(path: str | Path, orders: Sequence[int], amplitudes: Sequence[float], *, title: str = "",
                   xlabel: str = "harmonic order", ylabel: str = "amplitude", max_order: int = 30,
                   skip_dc: bool = True, theme: str = "light") -> str | None:
    """Bar chart of a single-sided amplitude spectrum."""
    plt = _plt()
    if plt is None:
        return None
    pal = palette(theme)
    pairs = [(o, a) for o, a in zip(orders, amplitudes) if o <= max_order and (o > 0 or not skip_dc)]
    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=120)
    fig.patch.set_facecolor(pal["surface"])
    ax.bar([p[0] for p in pairs], [p[1] for p in pairs], color=pal["series"][0], width=0.7)
    _style(ax, title, xlabel, ylabel, pal)
    fig.tight_layout()
    return _save(plt, fig, path, pal)


def _cmap(pal):
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("femm_ramp", pal["ramp"])


@_themed
def plot_field(path: str | Path, nodes, elements, values, *, title: str = "|B| (T)", label: str = "|B| (T)",
               vmax: float | None = None, outline=None, xlim=None, ylim=None, theme: str = "light") -> str | None:
    """Element-constant colour map from bulk arrays: ``nodes`` (N,2), ``elements`` (M,>=3) with
    0-based node indices, ``values`` (M,) e.g. |B| from ``mo_getallb``. ``xlim``/``ylim`` zoom.
    ``outline``: polylines (each a sequence of (x, y), e.g. two-point segments) drawn on top as one
    LineCollection."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np
    from matplotlib.collections import LineCollection
    from matplotlib.tri import Triangulation

    pal = palette(theme)
    p = np.asarray(nodes, dtype=float)
    t = np.asarray(elements)[:, :3].astype(int)
    v = np.asarray(values, dtype=float)
    fig, ax = plt.subplots(figsize=(6.0, 5.2), dpi=130)
    fig.patch.set_facecolor(pal["surface"])
    tri = Triangulation(p[:, 0], p[:, 1], t)
    pc = ax.tripcolor(tri, facecolors=v, cmap=_cmap(pal), vmin=0, vmax=vmax if vmax else float(np.percentile(v, 99.5)),
                      shading="flat")
    if outline is not None:
        lines = [np.asarray(seg, dtype=float) for seg in outline]
        lines = [ln for ln in lines if ln.ndim == 2 and len(ln) >= 2]
        if lines:
            ax.add_collection(LineCollection(lines, colors=pal["ink2"], linewidths=0.5))
    ax.set_aspect("equal")
    if xlim:
        ax.set_xlim(*xlim)
    if ylim:
        ax.set_ylim(*ylim)
    _style(ax, title, "", "", pal)
    ax.grid(False)
    _colorbar(fig, pc, ax, pal, label=label, shrink=0.8, labelsize=8)
    fig.tight_layout()
    return _save(plt, fig, path, pal)


@_themed
def plot_mesh(path: str | Path, nodes, elements, *, title: str = "mesh", xlim=None, ylim=None,
              theme: str = "light") -> str | None:
    plt = _plt()
    if plt is None:
        return None
    import numpy as np
    from matplotlib.tri import Triangulation

    pal = palette(theme)
    p = np.asarray(nodes, dtype=float)
    t = np.asarray(elements)[:, :3].astype(int)
    fig, ax = plt.subplots(figsize=(6.0, 5.2), dpi=130)
    fig.patch.set_facecolor(pal["surface"])
    ax.triplot(Triangulation(p[:, 0], p[:, 1], t), color=pal["series"][0], linewidth=0.2)
    ax.set_aspect("equal")
    if xlim:
        ax.set_xlim(*xlim)
    if ylim:
        ax.set_ylim(*ylim)
    _style(ax, title, "", "", pal)
    ax.grid(False)
    fig.tight_layout()
    return _save(plt, fig, path, pal)


# ----------------------------------------------------------------------------- dq maps and drive performance

def _ramp(theme: str = "light"):
    return _cmap(palette(theme))


@_themed
def plot_dq_maps(path: str | Path, id_axis, iq_axis, psi_d, psi_q, *, title: str = "Flux-linkage map",
                 theme: str = "light") -> str | None:
    """Two contour panels psi_d(id, iq) and psi_q(id, iq) (Wb), arrays indexed [id, iq]."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    pal = palette(theme)
    I_d, I_q = np.meshgrid(np.asarray(id_axis, float), np.asarray(iq_axis, float), indexing="ij")
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0), dpi=120)
    fig.patch.set_facecolor(pal["surface"])
    for ax, z, name in ((axes[0], psi_d, "psi_d (Wb)"), (axes[1], psi_q, "psi_q (Wb)")):
        cs = ax.contourf(I_d, I_q, np.asarray(z, float), levels=14, cmap=_cmap(pal))
        ln = ax.contour(I_d, I_q, np.asarray(z, float), levels=7, colors=pal["ink2"], linewidths=0.6)
        ax.clabel(ln, fontsize=7, fmt="%.3g", colors=pal["ink"])
        _style(ax, name, "i_d (A)", "i_q (A)", pal)
        ax.grid(False)
        _colorbar(fig, cs, ax, pal)
    fig.suptitle(title, x=0.01, ha="left", color=pal["ink"], fontsize=11)
    fig.tight_layout()
    return _save(plt, fig, path, pal)


@_themed
def plot_dq_trajectory(path: str | Path, id_axis, iq_axis, torque, *, i_max: float, mtpa=None, envelope=None,
                       title: str = "Operating trajectory in the id-iq plane", theme: str = "light") -> str | None:
    """Torque contours over (id, iq), the current-limit circle, the MTPA curve and the envelope's
    operating points (field weakening / MTPV) as the speed rises."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    pal = palette(theme)
    I_d, I_q = np.meshgrid(np.asarray(id_axis, float), np.asarray(iq_axis, float), indexing="ij")
    fig, ax = plt.subplots(figsize=(6.4, 5.0), dpi=120)
    fig.patch.set_facecolor(pal["surface"])
    ln = ax.contour(I_d, I_q, np.asarray(torque, float), levels=10, colors=pal["contour"], linewidths=0.9)
    ax.clabel(ln, fontsize=7, fmt="%.3g N*m", colors=pal["ink2"])
    th = np.linspace(np.pi / 2, np.pi, 100)
    ax.plot(i_max * np.cos(th), i_max * np.sin(th), color=pal["ink2"], linewidth=1.2, linestyle="--",
            label="current limit")
    if mtpa:
        ax.plot([p[0] for p in mtpa], [p[1] for p in mtpa], color=pal["series"][0], linewidth=2, label="MTPA")
    if envelope:
        ax.plot([p[0] for p in envelope], [p[1] for p in envelope], color=pal["series"][1], linewidth=2, marker="o",
                markersize=3, label="max torque vs speed (FW / MTPV)")
    ax.set_xlim(float(np.min(id_axis)), 0)
    ax.set_ylim(0, float(np.max(iq_axis)))
    ax.set_aspect("equal")
    _style(ax, title, "i_d (A)", "i_q (A)", pal)
    _legend(ax, pal, loc="upper left")
    fig.tight_layout()
    return _save(plt, fig, path, pal)


@_themed
def plot_envelope(path: str | Path, speed_rpm, torque, power_kw, *, base_speed_rpm: float | None = None,
                  title: str = "Torque-speed envelope", theme: str = "light") -> str | None:
    """Two stacked panels sharing the speed axis: maximum torque (N*m) and shaft power (kW)."""
    plt = _plt()
    if plt is None:
        return None
    pal = palette(theme)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(6.4, 5.2), dpi=120, sharex=True)
    fig.patch.set_facecolor(pal["surface"])
    sp = [s for s, t in zip(speed_rpm, torque) if t is not None]
    a1.plot(sp, [t for t in torque if t is not None], color=pal["series"][0], linewidth=2)
    a2.plot(sp, [p for p, t in zip(power_kw, torque) if t is not None], color=pal["series"][1], linewidth=2)
    for ax in (a1, a2):
        if base_speed_rpm:
            ax.axvline(base_speed_rpm, color=pal["ink2"], linewidth=0.8, linestyle=":")
    _style(a1, title, "", "max torque (N*m)", pal)
    _style(a2, "", "speed (rpm)", "power at max torque (kW)", pal)
    if base_speed_rpm:
        a1.text(base_speed_rpm, a1.get_ylim()[1] * 0.97, " base speed", color=pal["ink2"], fontsize=8, va="top")
    fig.tight_layout()
    return _save(plt, fig, path, pal)


@_themed
def plot_efficiency_map(path: str | Path, speeds, torques, eta, *, env_speed=None, env_torque=None,
                        title: str = "Efficiency map (estimate)", label: str = "efficiency (%)",
                        note: str | None = None, theme: str = "light") -> str | None:
    """Filled contours of ``eta`` (2D, [torque, speed], NaN outside the envelope, in %) with the
    envelope drawn on top."""
    plt = _plt()
    if plt is None:
        return None
    import numpy as np

    pal = palette(theme)
    z = np.asarray(eta, float)
    fig, ax = plt.subplots(figsize=(6.8, 4.6), dpi=120)
    fig.patch.set_facecolor(pal["surface"])
    finite = z[np.isfinite(z)]
    if finite.size:
        lo = max(50.0, float(np.floor(np.percentile(finite, 5) / 2) * 2))
        levels = [x for x in (50, 60, 70, 75, 80, 84, 86, 88, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99) if x >= lo]
        top = float(np.nanmax(z))
        if top <= lo:                       # everything below 50 %: start the scale at the lowest value
            lo = float(np.floor(np.min(finite)))
            levels = [float(x) for x in np.linspace(lo, top, 7)[1:-1]]
        levels = [lo] + [x for x in levels if lo < x < top] + [top + 1e-6]
        # extend="min": reachable points below the scale get its lowest colour (blank = outside the envelope)
        cs = ax.contourf(np.asarray(speeds, float), np.asarray(torques, float), z, levels=levels, cmap=_cmap(pal),
                         extend="min")
        ln = ax.contour(np.asarray(speeds, float), np.asarray(torques, float), z, levels=levels[1:-1],
                        colors=pal["ink2"], linewidths=0.5)
        ax.clabel(ln, fontsize=7, fmt="%g", colors=pal["ink"])
        _colorbar(fig, cs, ax, pal, label=label)
    if env_speed is not None:
        ax.plot([s for s, t in zip(env_speed, env_torque) if t is not None], [t for t in env_torque if t is not None],
                color=pal["ink"], linewidth=1.6)
    _style(ax, title, "speed (rpm)", "torque (N*m)", pal)
    ax.grid(False)
    if note:
        fig.text(0.01, 0.01, note, fontsize=7, color=pal["ink2"])
        fig.tight_layout(rect=(0, 0.04, 1, 1))
    else:
        fig.tight_layout()
    return _save(plt, fig, path, pal)
