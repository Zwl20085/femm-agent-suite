"""Transport and engine-lifetime behaviour against a real FEMM 5 (docs/femm5-facts.md, "Core reliability").
-m live."""
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from femm_agent import benchmarks, femfile, ipc
from femm_agent.experiments_core import Ops, _flat, as_complex, as_float

pytestmark = pytest.mark.live
SRC = os.path.dirname(os.path.dirname(os.path.abspath(ipc.__file__)))


def _alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259


def test_parallel_threads_on_one_engine(femm_install, tmp_path):
    lk = ipc.launch(femm_install, port=0, cwd=str(tmp_path))
    try:
        bad = []

        def worker(t):
            for k in range(100):
                v = lk.raw(f"{t}*1000+{k}", timeout=10)
                if v != t * 1000 + k:
                    bad.append((t, k, v))

        ts = [threading.Thread(target=worker, args=(t,)) for t in range(1, 5)]
        [t.start() for t in ts]
        [t.join(60) for t in ts]
        assert not bad
    finally:
        lk.close()


def test_multiline_string_reply_does_not_shift_the_next_reply(femm_install, tmp_path):
    lk = ipc.launch(femm_install, port=0, cwd=str(tmp_path))
    try:
        assert lk.raw('"a"+chr(10)+"b"') == "a"      # measured: the engine sends a\nb\n
        assert lk.raw("2+3") == 5
    finally:
        lk.close()


def test_launch_retries_when_the_chosen_port_is_taken(femm_install, tmp_path, monkeypatch):
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    taken = held.getsockname()[1]
    real = ipc.os_free_port
    calls = []

    def first_taken(host="127.0.0.1"):
        calls.append(1)
        return taken if len(calls) == 1 else real(host)

    monkeypatch.setattr(ipc, "os_free_port", first_taken)
    try:
        with pytest.raises(ipc.FemmLinkError):       # measured: the engine exits at once when its port is held
            ipc._launch_on(femm_install.headless, True, taken, str(tmp_path), 30)
        # launch(port=0): the OS "chooses" the held port first (race simulated), the retry gets a fresh one
        lk = ipc.launch(femm_install, port=0, cwd=str(tmp_path))
        assert lk.port != taken and lk.raw("1+1") == 2 and len(calls) == 2
        lk.close()
    finally:
        held.close()


@pytest.mark.skipif(os.name != "nt", reason="kill-on-close job object is Windows only")
@pytest.mark.parametrize("when", ["startup", "solve"])
def test_engine_dies_with_a_hard_killed_parent(femm_install, tmp_path, when):
    code = f"""
import subprocess, sys, tempfile, time
from femm_agent import config, ipc, benchmarks
if {when!r} == "startup":
    p = subprocess.Popen([str(config.find_femm().headless), "--port", str(ipc.pick_free_port())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x08000000)
    ipc._assign_to_job(p)
    print("ENGINE", p.pid, flush=True)
else:
    lk = ipc.launch(port=0, cwd=tempfile.mkdtemp())
    benchmarks.build_spm(lk, (tempfile.mkdtemp() + "/m.fem").replace(chr(92), "/"), mesh_gap=0.1,
                         mesh_magnet=0.25, mesh_iron=0.3, mesh_coil=0.4)
    print("ENGINE", lk.pid, flush=True)
    lk.call("mi_analyze", 1, timeout=900)
time.sleep(600)
"""
    par = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                           env=dict(os.environ, PYTHONPATH=SRC))
    pid = int(par.stdout.readline().split()[1])
    time.sleep(2.0)                      # in the solve case: well inside a ~5 s solve
    assert _alive(pid)
    par.kill()                           # TerminateProcess: no atexit, no finally
    par.wait()
    t0 = time.time()
    while _alive(pid) and time.time() - t0 < 10:
        time.sleep(0.1)
    alive = _alive(pid)
    if alive:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    assert not alive


def test_bulk_fast_path_and_node_reader_on_real_solution(femm_install, tmp_path):
    lk = ipc.launch(femm_install, port=0, cwd=str(tmp_path))
    try:
        p = (tmp_path / "spm.fem").as_posix()
        benchmarks.build_spm(lk, p)
        lk.call("mi_analyze", 1)
        lk.call("mi_loadsolution")
        for name in ("mo_getallnodes", "mo_getallelements", "mo_getallb", "mo_getalla"):
            text = lk.call_text(name)
            fast = ipc.parse_real_array(text)
            old = np.asarray([as_float(x) for x in _flat(ipc.parse_reply(text))])
            assert fast is not None and fast.tobytes() == old.tobytes(), name
        b = Ops(lk).bulk()
        old_b = np.asarray([as_complex(x) for x in _flat(lk.call("mo_getallb"))]).reshape(-1, 2)
        assert b["B_complex"].tobytes() == old_b.tobytes()
        ans = femfile.solution_path(p)
        assert femfile.read_solution_nodes(ans).tobytes() == femfile.parse_file(ans).nodes().tobytes()
    finally:
        lk.close()
