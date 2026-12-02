"""Animation: pure rendering from synthetic frames (fixed scale, fixed levels, GIF written), the
geometry helpers on a fixture, and the live GIF for the spm benchmark and the ipm template."""
import math
from pathlib import Path

import numpy as np
import pytest

from femm_agent import animation, femfile

FIX = Path(__file__).parent / "fixtures"
pytest.importorskip("matplotlib")


def _disc_frames(n=6):
    """Polar mesh of a disc; A = r sin(theta - angle) (uniform field turning with the rotor)."""
    from matplotlib.tri import Triangulation

    r = np.repeat(np.linspace(0.5, 10, 12), 24)
    t = np.tile(np.linspace(0, 2 * math.pi, 24, endpoint=False), 12)
    nodes = np.column_stack([r * np.cos(t), r * np.sin(t)])
    tri = Triangulation(nodes[:, 0], nodes[:, 1]).triangles
    frames = []
    for k in range(n):
        ang = 15.0 * k
        th = np.arctan2(nodes[:, 1], nodes[:, 0])
        a = np.hypot(nodes[:, 0], nodes[:, 1]) * np.sin(th - math.radians(ang)) * 1e-3 * (1 + 0.1 * k)
        b = np.full(len(tri), 0.5 + 0.1 * k)
        frames.append({"angle": ang, "nodes": nodes, "tri": tri, "B": b, "A": a, "torque": 0.1 * k,
                       "outline": [np.array([[10 * math.cos(x), 10 * math.sin(x)] for x in np.linspace(0, 6.3, 50)])]})
    return frames


def test_render_gif_with_fixed_scale(tmp_path):
    from PIL import Image, ImageSequence

    frames = _disc_frames(6)
    out = animation.render_animation(frames, tmp_path / "a.gif", levels=12, fps=5, png_dir=tmp_path / "png")
    gif = Path(out["gif"])
    assert gif.is_file() and gif.stat().st_size > 0
    with Image.open(gif) as im:
        assert sum(1 for _ in ImageSequence.Iterator(im)) == 6
        assert im.info.get("duration") == 200 and im.info.get("loop") == 0
    assert out["frames"] == 6 and out["flux_levels"] == 12 and len(out["pngs"]) == 6
    assert out["b_max_T"] == pytest.approx(0.5 + 0.1 * 5)          # largest p99.5 over all frames, not per frame
    sizes = {Image.open(p).size for p in out["pngs"]}
    assert len(sizes) == 1                                         # fixed view: every frame the same size
    fixed = animation.render_animation(frames[:2], tmp_path / "b.gif", b_max=2.0, levels=0)
    assert fixed["b_max_T"] == 2.0 and fixed["flux_levels"] == 0


def _corner(path):
    from PIL import Image

    with Image.open(path) as im:
        return im.convert("RGB").getpixel((2, 2))


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def test_render_themes_use_the_plotting_palettes(tmp_path):
    from femm_agent import plotting

    frames = _disc_frames(3)
    light = animation.render_animation(frames, tmp_path / "l.gif", levels=4)
    dark = animation.render_animation(frames, tmp_path / "d.gif", levels=4, theme="dark")
    assert light["b_max_T"] == dark["b_max_T"] and light["flux_levels"] == dark["flux_levels"]
    # the background is each palette's surface (the GIF palette may round a channel by a unit)
    for got, theme in ((_corner(light["gif"]), "light"), (_corner(dark["gif"]), "dark")):
        want = _hex(plotting.PALETTES[theme]["surface"])
        assert max(abs(a - b) for a, b in zip(got, want)) <= 4, (theme, got, want)
    assert animation.BLUES == plotting.PALETTES["light"]["ramp"]
    with pytest.raises(ValueError, match="theme"):
        animation.render_animation(frames, tmp_path / "x.gif", theme="sepia")


def test_animate_rotation_writes_a_dark_twin_only_inside_dark_companions(tmp_path, monkeypatch):
    from femm_agent import plotting

    def fake_frames(link, angles, rotate_groups, **kw):
        run_dir = Path(kw["out_dir"])
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "r.csv").write_text("x\n", encoding="utf-8")
        res = {"files": {"csv": str(run_dir / "r.csv"), "json": str(run_dir / "r.json")}, "warnings": []}
        return {"frames": _disc_frames(3), "result": res}

    monkeypatch.setattr(animation, "rotation_frames", fake_frames)
    plain = animation.animate_rotation(None, [0, 15, 30], out_dir=tmp_path / "a")
    assert Path(plain["files"]["gif"]).is_file() and not list((tmp_path / "a").glob("*.dark.gif"))
    with plotting.dark_companions():
        res = animation.animate_rotation(None, [0, 15, 30], out_dir=tmp_path / "b")
    gif = Path(res["files"]["gif"])
    twin = plotting.dark_path(gif)
    assert twin.name == "animation.dark.gif" and twin.is_file() and not res["warnings"]
    assert _corner(twin) != _corner(gif)


def test_render_refuses_nothing_to_draw(tmp_path):
    with pytest.raises(ValueError, match="no frames"):
        animation.render_animation([], tmp_path / "x.gif")


def test_frame_angles_exclude_the_end_point():
    assert animation.frame_angles(0, 90, 3) == [0, 30, 60]
    assert animation.frame_angles(angles=[1, 2]) == [1.0, 2.0]
    with pytest.raises(ValueError):
        animation.frame_angles(0, 90, 0)


def test_model_edges_and_gap_radius_on_fixture():
    m = femfile.parse_file(FIX / "spm_age.fem")
    edges = animation.model_edges(m)
    assert len(edges) == len(m.geometry["NumSegments"]) + len(m.geometry["NumArcSegments"])
    arcs = [e for e in edges if e["arc"]]
    assert arcs and all(len(e["pts"]) >= 3 for e in arcs)
    age = [e for e in edges if e["boundary"] == "AGE"]
    assert age
    r = animation.gap_split_radius(m, "AGE")
    assert r == pytest.approx(23.75, abs=1e-6)                     # midway between the two AGE circles
    assert animation.gap_split_radius(m, "nope") is None


# ============================================================================= live

@pytest.fixture
def link():
    from femm_agent import config, ipc

    if config.find_femm() is None:
        pytest.skip("FEMM 5 not installed")
    lk = ipc.launch(port=ipc.pick_free_port(49600))
    yield lk
    lk.close()


@pytest.mark.live
def test_live_spm_animation(link, tmp_path):
    from PIL import Image, ImageSequence

    from femm_agent import benchmarks, experiments_core

    path = (tmp_path / "spm.fem").as_posix()
    benchmarks.build_spm(link, path)
    events = []
    with experiments_core.progress(events.append):
        res = animation.animate_rotation(link, animation.frame_angles(0, 90, 6), [1, 10], torque_groups=[1],
                                         out_dir=tmp_path, restore_path=path)
    gif = Path(res["files"]["gif"])
    assert gif.is_file() and gif.stat().st_size > 0
    with Image.open(gif) as im:
        assert sum(1 for _ in ImageSequence.Iterator(im)) == 6
    assert res["animation"]["frames"] == 6 and res["left_solved"] is True
    assert len([e for e in events if not e.get("done")]) == 6 and events[-1]["done"]
    assert res["summary"]["A_source"] == ["ans"]


@pytest.mark.live
def test_live_ipm_animation_age(link, tmp_path):
    from PIL import Image, ImageSequence

    from femm_agent import templates

    path = (tmp_path / "ipm.fem").as_posix()
    meta = templates.build(link, "ipm", path)
    res = animation.animate_rotation(link, animation.frame_angles(0, 90, 5), meta["rotate_groups"], method="age",
                                     gap_boundary=meta["air_gap_boundary"], out_dir=tmp_path, restore_path=path,
                                     png_frames=True)
    gif = Path(res["files"]["gif"])
    assert gif.is_file() and gif.stat().st_size > 0
    with Image.open(gif) as im:
        assert sum(1 for _ in ImageSequence.Iterator(im)) == 5
    assert res["animation"]["b_max_T"] > 0.5
    gap = femfile.parse_file(path).boundaries()
    assert float([b for b in gap if b["BdryName"] == "AGE"][0].get("innerangle") or 0) == 0   # gap angle restored
