"""experiments_core.final_solve(False): no closing re-solve, post-processor closed, numbers unchanged;
and the port / engine-lifetime helpers of ipc (offline)."""
import socket
import time

from femm_agent import experiments as ex
from femm_agent import experiments_core, ipc
from test_experiments import FakeFemm


def _solves(fake):
    return sum(1 for name, _ in fake.calls if name == "mi_analyze")


def test_final_solve_off_saves_one_solve_and_keeps_the_numbers(tmp_path):
    a = FakeFemm("ccore.fem")
    ref = ex.force_vs_position(a, [1], dy=0.5, steps=3, out_dir=tmp_path / "a")
    b = FakeFemm("ccore.fem")
    with experiments_core.final_solve(False):
        got = ex.force_vs_position(b, [1], dy=0.5, steps=3, out_dir=tmp_path / "b")
    assert _solves(a) == _solves(b) + 1                       # exactly the trailing re-solve is gone
    assert ref["left_solved"] is True and got["left_solved"] is False
    assert got["rows"] == ref["rows"] and got["summary"] == ref["summary"]
    assert [c["value"] for c in got["health"]] == [c["value"] for c in ref["health"]]
    assert b.calls[-1][0] == "mo_close"                       # nothing can read the last sweep step's field
    assert [n for n, _ in a.calls][:-2] == [n for n, _ in b.calls][:-1]   # same sweep; only the tail differs
    # the default comes back outside the block
    c = FakeFemm("ccore.fem")
    assert ex.force_vs_position(c, [1], dy=0.5, steps=3, out_dir=tmp_path / "c")["left_solved"] is True


def test_pick_free_port_without_start_asks_the_os_and_is_fast():
    t0 = time.perf_counter()
    ports = [ipc.pick_free_port() for _ in range(50)]
    assert time.perf_counter() - t0 < 1.0
    for p in ports[:5]:
        assert ipc.port_is_free(p)


def test_pick_free_port_with_start_skips_a_held_port_quickly():
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    p = held.getsockname()[1]
    try:
        assert not ipc.port_is_free(p)
        t0 = time.perf_counter()
        got = ipc.pick_free_port(p, count=50)
        assert got != p and p < got < p + 50
        n_free = sum(ipc.port_is_free(q) for q in range(40000, 40200))
        assert time.perf_counter() - t0 < 1.0, n_free      # the connect probe took ~0.2 s per free port
    finally:
        held.close()


def test_attached_links_are_never_tracked_for_cleanup():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    s = socket.create_connection(("127.0.0.1", port))
    link = ipc.FemmLink(port=port, sock=s, proc=None)       # what connect() builds
    assert id(link) not in ipc._LAUNCHED
    link.close(quit_engine=False)
    srv.close()
