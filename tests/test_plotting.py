"""Offline tests: figures are written as PNG files (skipped without matplotlib)."""
import math

import numpy as np
import pytest

from femm_agent import plotting

pytestmark = pytest.mark.skipif(not plotting.available(), reason="matplotlib not installed")


def _is_png(p):
    with open(p, "rb") as fh:
        return fh.read(8) == b"\x89PNG\r\n\x1a\n"


def test_curves_and_harmonics(tmp_path):
    x = [i * 2.0 for i in range(16)]
    p = plotting.plot_curves(tmp_path / "c.png", x, {"a": [math.sin(v / 5) for v in x], "b": [math.cos(v / 5) for v in x]},
                             title="t", xlabel="x", ylabel="y", dashed=("b",))
    assert _is_png(p)
    p = plotting.plot_harmonics(tmp_path / "h.png", list(range(10)), [1.0 / (k + 1) for k in range(10)], title="h")
    assert _is_png(p)


def test_field_and_mesh(tmp_path):
    nodes = [[0, 0], [1, 0], [1, 1], [0, 1]]
    tri = [[0, 1, 2], [0, 2, 3]]
    p = plotting.plot_field(tmp_path / "f.png", nodes, tri, [0.5, 1.5], title="|B|", xlim=(0, 1), ylim=(0, 1))
    assert _is_png(p)
    p = plotting.plot_mesh(tmp_path / "m.png", nodes, tri)
    assert _is_png(p)


@pytest.fixture
def figures(monkeypatch):
    """Record, for every saved figure, what the data encoding is: axis limits, colour limits,
    contour levels, line data and the surface colour."""
    from matplotlib.figure import Figure

    seen = []
    orig = Figure.savefig

    def rec(self, path, *a, **kw):
        axes = []
        for ax in self.axes:
            axes.append({"xlim": tuple(round(v, 9) for v in ax.get_xlim()), "ylim": tuple(round(v, 9) for v in ax.get_ylim()),
                         "clim": [tuple(c.get_clim()) for c in ax.collections if c.get_array() is not None],
                         "lines": [np.nan_to_num(np.asarray(ln.get_xydata(), float), nan=-12345.0).round(9).tolist()
                                   for ln in ax.get_lines()],
                         "n_collections": len(ax.collections)})
        seen.append({"path": str(path), "facecolor": kw.get("facecolor"), "axes": axes})
        return orig(self, path, *a, **kw)

    monkeypatch.setattr(Figure, "savefig", rec)
    return seen


def _luminance(png):
    import matplotlib.image as mpimg

    img = mpimg.imread(png)
    return float(np.mean(img[2:6, 2:6, :3]))                        # a corner: the figure surface


def test_both_themes_render_the_same_data(tmp_path, figures):
    nodes = [[0, 0], [1, 0], [1, 1], [0, 1]]
    tri = [[0, 1, 2], [0, 2, 3]]
    outline = [[[0, 0], [1, 1]], [[0, 1], [1, 0], [0.5, 0.2]]]       # two polylines (segment and 3-point path)
    ia, qa = np.linspace(-10, 0, 5), np.linspace(0, 10, 5)
    Z = np.add.outer(ia, qa)
    calls = [
        lambda p, th: plotting.plot_field(p, nodes, tri, [0.5, 1.5], outline=outline, theme=th),
        lambda p, th: plotting.plot_curves(p, [0, 1, 2], {"a": [1, 2, 3], "b": [3, 1, 2]}, theme=th),
        lambda p, th: plotting.plot_harmonics(p, [1, 2, 3], [1.0, 0.5, 0.2], theme=th),
        lambda p, th: plotting.plot_dq_maps(p, ia, qa, Z, -Z, theme=th),
        lambda p, th: plotting.plot_dq_trajectory(p, ia, qa, Z, i_max=10.0, mtpa=[(-1, 5), (-2, 8)], theme=th),
        lambda p, th: plotting.plot_envelope(p, [0, 1000, 2000], [5, 5, 3], [0, 0.5, 0.6], base_speed_rpm=1000, theme=th),
        lambda p, th: plotting.plot_efficiency_map(p, [0, 1000, 2000], [0, 5, 10], np.array([[80, 85, 90], [85, 92, 94],
                                                                                            [86, 93, 95.5]]), theme=th),
        lambda p, th: plotting.plot_mesh(p, nodes, tri, theme=th),
    ]
    for k, call in enumerate(calls):
        light, dark = tmp_path / f"{k}.png", tmp_path / f"{k}_d.png"
        assert _is_png(call(light, "light")) and _is_png(call(dark, "dark"))
        a, b = figures[-2], figures[-1]
        assert a["facecolor"] == plotting.PALETTES["light"]["surface"] and b["facecolor"] == plotting.PALETTES["dark"]["surface"]
        assert [{k2: v for k2, v in ax.items()} for ax in a["axes"]] == [{k2: v for k2, v in ax.items()} for ax in b["axes"]], k
        assert _luminance(light) > 0.9 and _luminance(dark) < 0.2, k
    # the outline is one LineCollection, not one Line2D per polyline
    field = [f for f in figures if f["path"].endswith("0.png")][0]
    assert field["axes"][0]["lines"] == [] and field["axes"][0]["n_collections"] == 2     # tripcolor + outline
    with pytest.raises(ValueError):
        plotting.plot_curves(tmp_path / "x.png", [0, 1], {"a": [0, 1]}, theme="sepia")


def test_dark_companions_write_a_twin_only_inside_the_block(tmp_path):
    p = tmp_path / "torque.png"
    plotting.plot_curves(p, [0, 1], {"a": [0, 1]})
    assert not plotting.dark_path(p).exists()
    with plotting.dark_companions():
        out = plotting.plot_curves(p, [0, 1], {"a": [0, 1]})
        plotting.plot_curves(tmp_path / "only_dark.png", [0, 1], {"a": [0, 1]}, theme="dark")
    assert out == str(p) and plotting.dark_path(p) == tmp_path / "torque.dark.png"
    assert _luminance(p) > 0.9 and _luminance(tmp_path / "torque.dark.png") < 0.2      # the file named stays light
    assert not (tmp_path / "only_dark.dark.png").exists()
    plotting.plot_curves(tmp_path / "after.png", [0, 1], {"a": [0, 1]})
    assert not (tmp_path / "after.dark.png").exists()


def test_palette_follows_studio_tokens():
    import re

    from femm_agent.studio import server

    css = (server.STATIC_DIR / "studio.css").read_text(encoding="utf-8")
    light = css.split(":root[data-theme=\"dark\"]")[0]
    dark = css.split(":root[data-theme=\"dark\"]")[1]

    def token(block, name):
        return re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})", block).group(1).lower()

    assert plotting.PALETTES["light"]["series"][0] == token(light, "chart-line")
    assert plotting.PALETTES["dark"]["series"][0] == token(dark, "chart-line")
    assert plotting.PALETTES["light"]["series"][1] == token(light, "ph-0")       # flux / copper accent
    assert plotting.PALETTES["dark"]["series"][1] == token(dark, "ph-0")
    assert plotting.PALETTES["dark"]["surface"] == token(dark, "panel")
    assert plotting.PALETTES["light"]["surface"] == token(light, "panel")
