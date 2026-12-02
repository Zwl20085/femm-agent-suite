"""Benchmarks of the binary transport (marker ``timing``; excluded by default).

    .venv\\Scripts\\python -m pytest -m timing -s tests/test_studio_timing.py

For a ~100k-element field (the mock machine): bundle bytes and encode time against the same arrays as
JSON, server time-to-last-byte over loopback (raw, and the same bundle gzip-compressed), Python decode,
JS decode in node, and the FEMM 5 adapter's .ans -> bundle step on a solution file written in the .ans
layout from the mock mesh (FEMM itself is not needed; the step parses with femm_agent.femfile).
Numbers are printed as one JSON line ``TIMING {...}``; docs/dev/studio-protocol.md quotes a run.
"""
import gzip
import http.client
import json
import shutil
import statistics
import subprocess
import threading
import time
import zlib
from pathlib import Path

import pytest

from femm_agent.studio.app import Studio
from femm_agent.studio.backends import mock_model as mm
from femm_agent.studio.backends.mock import MockBackend
from femm_agent.studio.protocol import bundle
from femm_agent.studio.protocol.fields import read_field
from femm_agent.studio.server import make_server

pytestmark = pytest.mark.timing
ROOT = Path(__file__).resolve().parents[1]
REPEAT = 7


def best(fn, n=REPEAT):
    """(median seconds, last result) of n calls."""
    ts, out = [], None
    for _ in range(n):
        t0 = time.perf_counter()
        out = fn()
        ts.append(time.perf_counter() - t0)
    return statistics.median(ts), out


def fetch(port, token, path):
    """Seconds from sending the request to the last body byte, and the body."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    t0 = time.perf_counter()
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "X-Studio-Token": token})
    r = c.getresponse()
    body = r.read()
    t = time.perf_counter() - t0
    c.close()
    assert r.status == 200
    return t, body


def test_transport_benchmark(tmp_path):
    out = {}
    st = Studio(tmp_path / "w", backend=MockBackend(0, 0, 0))
    srv = make_server(st, 0)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        r = st.submit("mock_spm", {"mesh_elements": 100_000}, [])
        jid = r["job"]["id"]
        t0 = time.time()
        while not st.get(jid).terminal:
            assert time.time() - t0 < 120
            time.sleep(0.05)
        job = st.get(jid)
        path = job.dir / job.result["field_bundle"]
        fb = read_field(path)
        a = fb.arrays
        out["elements"], out["nodes"] = int(len(a["triangles"])), int(len(a["nodes"]))
        arrays = [bundle.Array(s.name, a[s.name], s.unit, s.quantity) for s in bundle.read(path).specs]
        meta = fb.meta.to_dict()

        # ---- encode: bundle vs JSON of the same arrays
        out["bundle_bytes"] = path.stat().st_size
        out["bundle_encode_s"], raw = best(lambda: bundle.encode("field", meta, arrays))
        assert len(raw) == out["bundle_bytes"]
        as_json = {"meta": meta, **{k: v.tolist() for k, v in a.items()}}
        out["json_encode_s"], js = best(lambda: json.dumps(as_json, separators=(",", ":")).encode(), 3)
        out["json_bytes"] = len(js)
        out["json_decode_s"], _ = best(lambda: json.loads(js), 3)

        # ---- decode in Python: validated header + zero-copy views, and with field checks
        out["py_decode_s"], _ = best(lambda: bundle.decode(raw))
        out["py_read_field_s"], _ = best(lambda: read_field(raw))

        # ---- loopback time to last byte: raw bundle, and the same bytes gzip-compressed
        port, tok = srv.port, srv.token
        fetch(port, tok, f"/api/jobs/{jid}/field")                               # warm up
        ts = [fetch(port, tok, f"/api/jobs/{jid}/field")[0] for _ in range(REPEAT)]
        out["ttlb_raw_s"] = statistics.median(ts)
        for level in (1, 6):
            gz = gzip.compress(raw, compresslevel=level)
            (job.dir / f"gz{level}.hpb").write_bytes(gz)
            out[f"gzip{level}_bytes"] = len(gz)
            out[f"gzip{level}_compress_s"], _ = best(lambda lv=level: gzip.compress(raw, compresslevel=lv), 3)
            ts = [fetch(port, tok, f"/api/jobs/{jid}/files/gz{level}.hpb")[0] for _ in range(REPEAT)]
            out[f"ttlb_gzip{level}_s"] = statistics.median(ts)
            out[f"gunzip{level}_s"], _ = best(lambda g=gz: zlib.decompress(g, 31))
            out[f"gzip{level}_total_precompressed_s"] = out[f"ttlb_gzip{level}_s"] + out[f"gunzip{level}_s"]

        # ---- JS decode in node (median of 21 decodes of the same buffer, after 3 warm-up runs)
        node = shutil.which("node")
        if node:
            prog = ("import { readFileSync } from 'node:fs';\n"
                    "import { decodeBundle } from '../../src/femm_agent/studio/static/js/bundle.js';\n"
                    f"const b = readFileSync({json.dumps(str(path))});\n"
                    "const buf = b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);\n"
                    "for (let i = 0; i < 3; i++) decodeBundle(buf);\n"
                    "const ts = []; let d;\n"
                    "for (let i = 0; i < 21; i++) { const t0 = performance.now(); d = decodeBundle(buf); ts.push(performance.now() - t0); }\n"
                    "ts.sort((x, y) => x - y);\n"
                    "console.log(JSON.stringify({ median_ms: ts[10], elements: d.arrays.triangles.shape[0] }));\n")
            script = ROOT / "tests" / "js" / "_bench_tmp.mjs"
            script.write_text(prog, encoding="utf-8")
            try:
                res = subprocess.run([node, str(script)], cwd=ROOT, capture_output=True, text=True, check=True)
            finally:
                script.unlink()
            jsr = json.loads(res.stdout.strip().splitlines()[-1])
            out["js_decode_s"] = jsr["median_ms"] / 1000
            assert jsr["elements"] == out["elements"]
            json_path = tmp_path / "field.json"
            json_path.write_bytes(js)
            prog2 = ("import { readFileSync } from 'node:fs';\n"
                     f"const t = readFileSync({json.dumps(str(json_path))}, 'utf8');\n"
                     "JSON.parse(t); const ts = [];\n"
                     "for (let i = 0; i < 5; i++) { const t0 = performance.now(); JSON.parse(t); ts.push(performance.now() - t0); }\n"
                     "ts.sort((x, y) => x - y); console.log(JSON.stringify({ median_ms: ts[2] }));\n")
            script.write_text(prog2, encoding="utf-8")
            try:
                res = subprocess.run([node, str(script)], cwd=ROOT, capture_output=True, text=True, check=True)
            finally:
                script.unlink()
            out["js_json_parse_s"] = json.loads(res.stdout.strip().splitlines()[-1])["median_ms"] / 1000

        # ---- FEMM 5 adapter: .ans -> bundle on a solution file in the .ans layout from the mock mesh
        try:
            import femm_agent  # noqa: F401
        except ImportError:
            out["ans_to_bundle"] = "femm_agent not installed"
        else:
            from femm_agent.studio.backends.femm5.field import build_field_bundle

            fem = (ROOT / "tests" / "fixtures" / "ccore.fem").read_text(encoding="utf-8")
            mesh = mm.build_mesh(mm.machine({"mesh_elements": 100_000}))
            A = mm.potential(mm.machine({"mesh_elements": 100_000}), mesh.nodes)
            lines = ["[Solution]", str(len(mesh.nodes))]
            lines += [f"{x:.10g}\t{y:.10g}\t{av:.10g}\t0" for (x, y), av in zip(mesh.nodes, A)]
            lines.append(str(len(mesh.triangles)))
            lines += [f"{p}\t{q}\t{r}\t{b % 3}\t-1\t-1\t-1\t0" for (p, q, r), b in zip(mesh.triangles, mesh.block)]
            lines += ["0", "0"]
            ans = tmp_path / "big.ans"
            ans.write_text(fem + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
            out["ans_bytes"] = ans.stat().st_size
            info = build_field_bundle(ans, tmp_path / "big.hpb")
            out["ans_to_bundle_s"] = info["total_s"]
            out["ans_parse_s"] = info["parse_s"]
            out["ans_bundle_write_s"] = info["write_s"]
            out["ans_elements"] = info["elements"]
    finally:
        st.shutdown()
        srv.shutdown()
        srv.server_close()
    print("TIMING " + json.dumps({k: (round(v, 6) if isinstance(v, float) else v) for k, v in out.items()}))
    assert 90_000 <= out["elements"] <= 110_000
    assert out["bundle_bytes"] < out["json_bytes"] / 2                    # binary is the smaller transport
    assert out["py_decode_s"] < out["json_decode_s"]                      # and the faster one to decode
