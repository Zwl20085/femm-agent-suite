"""Review finding 1 against a real FEMM 5: the reviewer's three injection payloads are refused and
write nothing; inert strings round-trip unchanged through the eval path and a material name saved
in a .fem file. Also re-measures how the engine reads a request line (docs/femm5-facts.md). -m live."""
import http.client
import json
import threading
import time

import pytest

from femm_agent import femfile, ipc, templates
ArgumentError = ValueError     # ipc.ArgumentError subclasses it

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def link(femm_install, tmp_path_factory):
    wd = tmp_path_factory.mktemp("sec_live")
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49300), cwd=str(wd))
    lk.wd = wd
    yield lk
    lk.close()


def send_exact(link, line: str) -> str:
    """Send the exact bytes (no backslash doubling) and return the reply line."""
    link.sock.settimeout(10)
    link.sock.sendall((line + "\n").encode("utf-8"))
    buf = b""
    while b"\n" not in buf:
        buf += link.sock.recv(65536)
    return buf[: buf.index(b"\n")].decode("utf-8", errors="replace")


def test_engine_reads_the_line_as_python_source(link):
    # measured facts behind ipc.encode_str (docs/femm5-facts.md "Request line escaping")
    assert send_exact(link, 'len("a\\b")') == "2"           # \b is an escape: the line is source, not data
    assert send_exact(link, 'len("a\\\\b")') == "3"         # doubled backslash = one literal backslash
    assert send_exact(link, 'len("a\\"b")') == "3"          # \" escapes a quote when NOT doubled ...
    assert send_exact(link, 'len("a\\\\"b")').startswith("error:")   # ... and after doubling the quote ends it
    assert send_exact(link, '"x#y)"') == "x#y)"
    assert send_exact(link, 'len("\u00e9\u4e2d")') == "2"   # UTF-8 source, characters not bytes


def test_reviewer_payloads_are_refused_and_write_nothing(link, tmp_path):
    target = (tmp_path / "pwned.txt").as_posix()
    link.call("newdocument", 0)                   # mi_* exist only once a magnetics document does
    write = f"open('{target}','w').write('pwned')"
    outcomes = {}

    def attempt(key, fn):
        try:
            fn()
            outcomes[key] = "accepted"
        except (ArgumentError, templates.TemplateInputError) as e:
            outcomes[key] = "refused" if getattr(e, "tool_input", False) else f"ValueError {e}"
        except ipc.FemmError as e:                # the line reached FEMM's interpreter
            outcomes[key] = f"FemmError {e.message}"
        outcomes[key + " wrote"] = (tmp_path / "pwned.txt").exists()

    # 1. the eval-path payload (before the fix FEMM answered "divide by zero": the code ran)
    attempt("str(1/0)", lambda: link.call("mi_getmaterial", 'x",str(1/0))#'))
    # 2. a material name that writes a file (before the fix the file was created)
    attempt("material", lambda: link.call("mi_getmaterial", f'M-19 14 mil",{write})#'))
    # 3. the same through templates.build (femm_template_build / the Studio)
    attempt("template", lambda: templates.build(link, "ipm", (link.wd / "ipm.fem").as_posix(),
                                                steel=f'M-19 14 mil",{write})#'))
    assert outcomes == {"str(1/0)": "refused", "str(1/0) wrote": False, "material": "refused",
                        "material wrote": False, "template": "refused", "template wrote": False}
    assert link.ping()


def test_inert_strings_round_trip(link):
    for s in ["it's", "a#b)c", "x),quit()#", "\u00e9\u4e2d \u03a9", "100% (hot rolled)"]:
        assert link.call("str", s) == s
        assert link.call("len", s) == len(s)
    assert link.call("str", "C:\\a\\b") == "C:/a/b"         # the one transformation: \ -> /


def test_material_name_round_trips_through_a_saved_model(link):
    name = "Custom it's #1 (\u00e9)"
    link.call("newdocument", 0)
    link.call("mi_probdef", 0, "millimeters", "planar", 1e-8, 10, 30)
    link.call("mi_addmaterial", name, 1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0)
    for x, y in ((0, 0), (10, 0), (10, 10), (0, 10)):
        link.call("mi_addnode", x, y)
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 10)), ((10, 10), (0, 10)), ((0, 10), (0, 0))):
        link.call("mi_addsegment", *a, *b)
    link.call("mi_addblocklabel", 5, 5)
    link.call("mi_selectlabel", 5, 5)
    link.call("mi_setblockprop", name, 1, 0, "<None>", 0, 0, 0)
    path = (link.wd / "names.fem").as_posix()
    link.call("mi_saveas", path)
    m = femfile.parse_file(path)
    assert name in [b.get("BlockName") for b in m.materials()]
    assert [lab["material"] for lab in m.block_labels()] == [name]
    link.call("mi_close")


def test_studio_refuses_the_payloads_with_a_real_engine(femm_install, tmp_path):
    from femm_agent.studio.app import Studio
    from femm_agent.studio.server import make_server

    st = Studio(tmp_path / "studio")
    srv = make_server(st, 0)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    target = (tmp_path / "pwned.txt").as_posix()
    bad = f"M-19 14 mil\",open('{target}','w').write('pwned'))#"
    got = {}
    try:
        for path, body in (("/api/validate", {"template": "ipm", "params": {"steel": bad}}),
                           ("/api/preview", {"template": "ipm", "params": {"steel": bad}}),
                           ("/api/jobs", {"template": "ipm", "params": {"steel": bad}, "experiments": []})):
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=120)
            c.request("POST", path, body=json.dumps(body).encode(),
                      headers={"Host": f"127.0.0.1:{srv.port}", "X-Studio-Token": srv.token,
                               "Content-Type": "application/json"})
            v = json.loads(c.getresponse().read())
            c.close()
            got[path] = (v["ok"], (v.get("error") or {}).get("field"))
        time.sleep(1.0)                                   # a job, had one been queued, would have started
        got["file written"] = (tmp_path / "pwned.txt").exists()
        assert got == {"/api/validate": (False, "steel"), "/api/preview": (False, "steel"),
                       "/api/jobs": (False, "steel"), "file written": False}
        assert st.backend.preview_link is None and st.jobs == {}          # no engine was ever started
    finally:
        st.shutdown()
        srv.shutdown()
        srv.server_close()
