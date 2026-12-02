"""Argument encoding is safe by construction (review finding 1): a string argument either arrives in
FEMM as inert data or is refused before anything is sent; template string parameters are allow-listed;
the Studio refuses hostile names at /api/validate, /api/preview and /api/jobs without starting an engine.

The wire model these tests use is the measured one (docs/femm5-facts.md, "Request line escaping"):
the engine evaluates the line as MicroPython source after FemmLink.raw doubled every backslash."""
import ast
import random
import socket

import pytest

from femm_agent import ipc, templates
from femm_agent.ipc import FemmLink, build_command, encode_arg
from femm_agent.tools._common import envelope

ArgumentError = ValueError     # ipc.ArgumentError subclasses it; the tests also run against the pre-fix code

# the reviewer's payloads (finding 1) and variants that try every escape route
HOSTILE = [
    'x",str(1/0))#',
    "M-19 14 mil\",open('pwned.txt','w').write('pwned'))#",
    'a"',
    '"',
    'a\\"),quit()#',            # backslash-quote: under the doubling the quote closes the literal
    "a\nb", "a\rb", "a\x00b", "a\tb", "a\x0bb", "a\x85b", "a\u2028b", "a\u2029b", "a\ud800b",
]
INERT = ["Air", "M-19 14 mil", "1010 Steel (hot rolled)", "linear:2000", "it's", "a#b", "a)b", "x),quit()#",
         "é中 Ω", "a'b'c", "tab-free (100%)", "C:\\work\\m.fem", "trailing\\", "\\\\server\\share"]


def wire(line: str) -> str:
    """What FemmLink.raw puts on the socket (without the newline)."""
    return line.replace("\\", "\\\\")


def parsed_call_args(line: str):
    """Parse a request line as the engine does (Python source) and return the call's argument values."""
    tree = ast.parse(line, mode="eval")
    assert isinstance(tree.body, ast.Call) and isinstance(tree.body.func, ast.Name)
    return [ast.literal_eval(a) for a in tree.body.args]


@pytest.mark.parametrize("s", HOSTILE)
def test_hostile_strings_are_refused(s):
    with pytest.raises(ArgumentError) as ei:
        encode_arg(s)
    assert ei.value.tool_input and ei.value.hint
    with pytest.raises(ArgumentError):
        build_command("mi_getmaterial", [s])
    with pytest.raises(ArgumentError):
        build_command("mi_addblocklabel", [1, 2, [s]])            # nested in a list as well


@pytest.mark.parametrize("s", INERT)
def test_inert_strings_round_trip_with_and_without_the_doubling(s):
    enc = encode_arg(s)
    expected = s.replace("\\", "/")
    line = build_command("mi_getmaterial", [s, 1.5])
    # the engine's view (raw doubles backslashes) and a replayed journal / exported script (no doubling)
    for src in (wire(line), line):
        assert parsed_call_args(src) == [expected, 1.5]
    assert enc.count('"') == 2 and "\\" not in enc


def test_random_strings_never_leave_their_literal():
    rnd = random.Random(1234)
    alphabet = ['"', "'", "\\", "#", ")", "(", ",", "\n", "\t", "\x00", "é", "中", "a", " ", "x", ";"]
    refused = accepted = 0
    for _ in range(3000):
        s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 12)))
        try:
            line = build_command("f", [s, "tail"])
        except ArgumentError:
            refused += 1
            assert '"' in s or any(c in s for c in "\n\t\x00")
            continue
        accepted += 1
        for src in (wire(line), line):
            assert parsed_call_args(src) == [s.replace("\\", "/"), "tail"]
    assert refused and accepted


def test_numbers_use_the_builtin_repr():
    class Evil(float):
        def __repr__(self):
            return '1),open("pwned","w")#'

    class EvilInt(int):
        def __repr__(self):
            return "1);quit()#"

    assert encode_arg(Evil(2.5)) == "2.5" and encode_arg(EvilInt(3)) == "3"
    assert encode_arg(True) == "1" and encode_arg(1 + 2j) == "(1.0+2.0j)" and encode_arg(1 - 2j) == "(1.0-2.0j)"
    for bad in (float("nan"), float("inf"), -float("inf"), complex(float("inf"), 0)):
        with pytest.raises(ArgumentError):
            encode_arg(bad)
    with pytest.raises(TypeError):
        encode_arg(object())
    np = pytest.importorskip("numpy")
    assert encode_arg(np.float64(1.5)) == "1.5" and encode_arg(np.int64(7)) == "7"


def test_refusal_is_an_input_error_in_the_tool_envelope():
    r = envelope(lambda: build_command("mi_getmaterial", ['x",str(1/0))#']))
    assert r["ok"] is False and "trace" not in r["error"]
    assert "double quote" in r["error"]["hint"]


class Recorder:
    """A socket peer that records every line it receives and answers each with an empty reply."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.lines = []

    def link(self):
        import threading

        def run():
            conn, _ = self.srv.accept()
            buf = b""
            with conn:
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        self.lines.append(line.decode())
                        conn.sendall(b"\n")

        threading.Thread(target=run, daemon=True).start()
        return FemmLink(port=self.port, sock=socket.create_connection(("127.0.0.1", self.port)))


def test_nothing_reaches_the_wire_for_a_refused_argument():
    rec = Recorder()
    link = rec.link()
    for s in HOSTILE:
        with pytest.raises(ArgumentError):
            link.call("mi_getmaterial", s)
    link.call("mi_getmaterial", "it's (fine)")
    link.close(quit_engine=False)
    assert rec.lines == ['mi_getmaterial("it\'s (fine)")']


# ----------------------------------------------------------------------------- templates (finding 1d)

STR_PARAMS = [(t.name, q.name) for t in templates.TEMPLATES.values() for q in t.params if q.type == "str"]


@pytest.mark.parametrize("name,param", STR_PARAMS)
def test_template_string_parameters_are_allow_listed(name, param):
    for bad in HOSTILE + ["it's", "C:\\x", "x" * (templates.MAX_NAME_LEN + 1)]:
        with pytest.raises(templates.TemplateInputError) as ei:
            templates.validate(name, {param: bad})
        assert param in str(ei.value) and ei.value.hint
    assert templates.validate(name, {param: "M-19 14 mil"})[param] == "M-19 14 mil"


def test_every_library_name_passes_the_allow_list():
    import glob
    import json
    from pathlib import Path

    names = []
    from femm_agent.catalog import data_dir          # as the runtime finds it: packaged copy or repo data/
    for f in glob.glob(str(data_dir() / "materials" / "*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        names += [m["name"] for m in (d.get("materials") or []) if isinstance(m, dict) and "name" in m]
    assert len(names) > 500, "material library indexes not found"
    q = next(q for q in templates.TEMPLATES["ipm"].params if q.name == "steel")
    for n in names:
        assert templates._checked_name(templates.TEMPLATES["ipm"], q, n) == n


# ----------------------------------------------------------------------------- Studio (finding 1e)

def test_studio_refuses_hostile_names_before_any_engine(tmp_path):
    import http.client
    import json
    import threading

    from femm_agent.studio import app as studio_app
    from femm_agent.studio.server import make_server

    started = []
    st = studio_app.Studio(tmp_path / "s", engine_factory=lambda cwd: started.append(cwd) or pytest.fail("engine"),
                           femm_available=lambda: True)
    srv = make_server(st, 0)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def post(path, body):
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=20)
        c.request("POST", path, body=json.dumps(body).encode(),
                  headers={"Host": f"127.0.0.1:{srv.port}", "X-Studio-Token": srv.token,
                           "Content-Type": "application/json"})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    try:
        for template, param in (("ipm", "steel"), ("ipm", "magnet"), ("ccore", "iron"), ("solenoid", "steel"),
                                ("inductor_ei", "core"), ("coilgun", "slug_material")):
            for bad in HOSTILE[:5]:
                params = {param: bad}
                s, v = post("/api/validate", {"template": template, "params": params})
                assert s == 200 and v["ok"] is False and v["error"]["field"] == param, (template, bad, v)
                s, v = post("/api/preview", {"template": template, "params": params})
                assert s == 400 and v["ok"] is False and v["error"]["field"] == param
                s, v = post("/api/jobs", {"template": template, "params": params, "experiments": []})
                assert s == 400 and v["ok"] is False and v["error"]["field"] == param
        assert started == [] and st.jobs == {} and not list((tmp_path / "s").rglob("pwned*"))
    finally:
        st.shutdown()
        srv.shutdown()
        srv.server_close()
