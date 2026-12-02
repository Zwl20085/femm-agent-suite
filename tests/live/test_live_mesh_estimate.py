"""Live: the pre-solve mesh estimate against FEMM 5's element count for every template at its
defaults and two thin-gap cases (the counts behind tests/test_mesh_estimate.py; about 30 s).

pytest -m live tests/live/test_live_mesh_estimate.py -s   (prints estimate vs actual)
"""
import pytest

from femm_agent import ipc, mesh_estimate, templates

pytestmark = pytest.mark.live

CASES = [(n, {}) for n in sorted(templates.TEMPLATES)] + [("spm", {"gap": 0.05}), ("ccore", {"gap": 0.05})]


@pytest.fixture(scope="module")
def link(femm_install):
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49890))
    yield lk
    lk.close()


@pytest.mark.parametrize("name,params", CASES, ids=[f"{n}-{p}" for n, p in CASES])
def test_estimate_within_the_stated_spread(link, tmp_path, name, params):
    meta = templates.build(link, name, (tmp_path / f"{name}.fem").as_posix(), **params)
    link.call("mi_analyze", 1, timeout=900)
    link.call("mi_loadsolution")
    actual = int(link.call("mo_numelements"))
    est = meta["mesh_estimate"]["elements"]
    print(f"\n{name} {params}: estimate {est}, FEMM {actual}, ratio {est / actual:.2f}")
    assert 1 / mesh_estimate.SPREAD <= est / actual <= mesh_estimate.SPREAD
    assert meta["mesh_estimate"]["warning"] is None           # none of these is near 200k
