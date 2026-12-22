"""Regression tests of the tool layer: input checked before FEMM is touched, truthful session state,
no lost files, replies an agent can act on. Offline (fake engine over the real wire protocol)."""
import asyncio
import json
import os
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from femm_agent import ipc, server
from femm_agent.server import build_server
from femm_agent.sessions import Session, SessionManager
from femm_agent.tools import _common


class Engine:
    """One-line-in / one-line-out engine; ``answers`` maps a command prefix to a reply or a callable."""

    def __init__(self):
        self.received: list[str] = []
        self.answers: dict = {"mi_getprobleminfo": "0\t0\t10\t0.001", "mo_numnodes": "6", "mo_numelements": "6",
                              "mo_getpointvalues": "\t".join(["1e-5", "0.3", "0.4"] + ["0"] * 11)}
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        with conn, conn.makefile("r", encoding="utf-8", newline="\n") as f:
            for raw in f:
                line = raw.rstrip("\n").replace("\\\\", "\\")
                self.received.append(line)
                if line.startswith("quit"):
                    return
                rep = next((v for k, v in self.answers.items() if line.startswith(k)), "")
                conn.sendall(((rep(line) if callable(rep) else rep) + "\n").encode())

    def sent(self, prefix):
        return [x for x in self.received if x.startswith(prefix)]


class Sessions(SessionManager):
    def __init__(self, engine, work):
        super().__init__(install=None, default_work_dir=work)
        self.engine = engine

    def open(self, name="main", headless=True, port=None, work_dir=None, attach=False):
        s = self._live(name)
        if s is None:
            wd = self.default_work_dir / name
            wd.mkdir(parents=True, exist_ok=True)
            sock = socket.create_connection(self.engine.srv.getsockname())
            s = self.sessions[name] = Session(name=name, link=ipc.FemmLink(sock=sock), work_dir=wd)
        return s


class Kit:
    def __init__(self, work, **kw):
        self.eng = Engine()
        self.mcp, self.ctx = build_server(Sessions(self.eng, work), **kw)
        self.work = work

    def __call__(self, name, /, **kw):
        r = self.ctx.extras["tools"][name](**kw)
        json.dumps(r)
        return r

    def fails(self, tool, /, *words, **kw):
        """The call is refused with a hint, without a traceback and without any new FEMM command."""
        n = len(self.eng.received)
        r = self(tool, **kw)
        assert r["ok"] is False, r
        assert "trace" not in r["error"], r["error"]
        assert r["error"]["hint"]
        text = r["error"]["message"] + " " + r["error"]["hint"]
        for w in words:
            assert w in text, (w, text)
        assert self.eng.received[n:] == []
        return r

    def wire(self, name, args):
        """Through the MCP layer: (is_error, envelope)."""
        res = asyncio.run(self.mcp.call_tool(name, args))
        return bool(getattr(res, "is_error", getattr(res, "isError", False))), json.loads(res.content[0].text)


@pytest.fixture()
def kit(tmp_path):
    k = Kit(tmp_path)
    k("femm_new_document")
    yield k
    k.ctx.sessions.close_all()
    k.eng.srv.close()


NAN, INF = float("nan"), float("inf")

# ------------------------------------------------------------------ input validation

BAD_CALLS = [
    ("femm_add_nodes", {"points": []}, "empty"),
    ("femm_add_nodes", {"points": [[0, 0], [1, NAN]]}, "finite"),
    ("femm_add_segments", {"segments": [[0, 0, 1, 0], [1, 2, 3]]}, "segment"),
    ("femm_add_arcs", {"arcs": [[1, 0, 0, 1, 90, 1], [1, 0, 0, 1, 270, 1]]}, "<= 180"),
    ("femm_add_arcs", {"arcs": [[1, 0, 0, 1, 90, 0]]}, "maxseg"),
    ("femm_draw_circle", {"cx": 0, "cy": 0, "r": INF}, "finite"),
    ("femm_draw_circle", {"cx": 0, "cy": 0, "r": 1, "maxseg": 0}, "maxseg"),
    ("femm_select", {"kind": "nodes"}, "points"),
    ("femm_select", {"kind": "rectangle", "rectangle": [0, 0, 1, 1], "entities": "wires"}, "arcs"),
    ("femm_copy_selected", {"rotate_deg": 30, "copies": 0}, "copies"),
    ("femm_mirror_selected", {"x1": 1, "y1": 1, "x2": 1, "y2": 1}, "different"),
    ("femm_scale_selected", {"factor": 0}, "factor"),
    ("femm_problem_define", {"depth": 0}, "depth"),
    ("femm_problem_define", {"frequency": -50}, "frequency"),
    ("femm_problem_define", {"ac_solver": 7}, "Newton"),
    ("femm_set_segment_prop", {"points": [], "boundary": "A0"}, "empty"),
    ("femm_set_arc_prop", {"points": [[1, 0]], "max_seg_deg": 0}, "max_seg_deg"),
    ("femm_add_block_label", {"x": 0, "y": 0, "material": "Air", "mesh_size": -1}, "mesh_size"),
    ("femm_add_boundary", {"name": "A0", "segments": [[1, 2, 3]]}, "point"),
    ("femm_add_circuit", {"name": "A", "current": "five"}, "1+2j"),
    ("femm_material_load", {"names": []}, "Air"),
    ("femm_material_add_bh", {"name": "x", "points": []}, "empty"),
    ("femm_material_add_bh", {"name": "x", "points": [[0, 0], [1]]}, "pair"),
    ("femm_material_add", {"name": "x", "lam_type": 9}, "litz"),
    ("femm_material_modify", {"name": "x", "changes": {"mu_x": 5, "bogus": 1}}, "mu_x"),
    ("femm_material_modify", {"name": "x", "changes": {}}, "nothing"),
    ("femm_smartmesh", {"scope": "everything"}, "global"),
    ("femm_solve", {"timeout": 0}, "timeout"),
    ("femm_solve", {"timeout": NAN}, "timeout"),
    ("femm_run_script", {"code": "a=1", "timeout": -1}, "timeout"),
    ("femm_run_script", {"code": "a=1", "result_var": "1x"}, "identifier"),
    ("femm_eval", {"expression": "  "}, "empty"),
    ("femm_journal", {"limit": -5}, "limit"),
    ("femm_report", {"include": ["helth"]}, "health"),
    ("femm_build_benchmark", {"kind": "ccore", "params": {"gapp": 1}}, "gap"),
    ("femm_experiment_torque_vs_angle", {"rotate_groups": [1], "center": [0, 0, 0]}, "center"),
]


@pytest.mark.parametrize("name,kw,word", BAD_CALLS, ids=[f"{n}-{i}" for i, (n, _k, _w) in enumerate(BAD_CALLS)])
def test_bad_input_is_refused_before_femm(kit, name, kw, word):
    kit.fails(name, word, **kw)


OFFLINE_BAD = [
    ("femm_api_search", {"query": "x", "physics": "acoustics"}, "heatflow"),
    ("femm_api_search", {"query": "x", "phase": "during"}, "post"),
    ("femm_material_get", {"name": "Air", "physics": "zz"}, "magnetics"),
    ("femm_material_search", {"query": "Air", "limit": 0}, "limit"),
    ("femm_manual_section", {"query": " "}, "query"),
]


@pytest.mark.parametrize("name,kw,word", OFFLINE_BAD)
def test_offline_tools_refuse_bad_filters(kit, name, kw, word):
    kit.fails(name, word, **kw)


SOLVED_BAD = [
    ("femm_point_values", {"points": []}, "empty"),
    ("femm_block_integral", {"group": [1], "codes": [99]}, "22"),
    ("femm_line_integral", {"contour": [[0, 0], [1, 0]], "codes": [9]}, "code"),
    ("femm_make_plot", {"contour": [[0, 0], [1, 0]], "plot_type": 44}, "code"),
    ("femm_make_plot", {"contour": [[0, 0], [1, 0]], "path": "model.fem"}, ".txt"),
    ("femm_select_block", {}, "group"),
    ("femm_mesh_arrays", {"fmt": "xlsx"}, "csv"),
    ("femm_mesh_arrays", {"name": "../../escape"}, "plain"),
    ("femm_gap_results", {"boundary": "AGE", "npts": 0}, "npts"),
    ("femm_save_bitmap", {"path": "a.png", "view": "side"}, "pre"),
    ("femm_save_bitmap", {"path": "a.png", "zoom": [1, 2, 3]}, "zoom"),
    ("femm_plot_field", {"zoom": [1, 2, 3]}, "xmin"),
]


@pytest.mark.parametrize("name,kw,word", SOLVED_BAD, ids=[f"{n}-{i}" for i, (n, _k, _w) in enumerate(SOLVED_BAD)])
def test_post_processing_refuses_bad_input(kit, name, kw, word):
    assert kit("femm_solve")["ok"]
    kit.fails(name, word, **kw)


def test_entities_all_and_unknown(kit):
    """The mirror tool documents entities='all'; it was refused, while a typo in femm_select meant 'all'."""
    assert kit("femm_mirror_selected", x1=0, y1=-1, x2=0, y2=1, entities="all")["ok"]
    assert kit.eng.received[-1] == "mi_mirror(0,-1,0,1,4)"
    kit("femm_select", kind="rectangle", rectangle=[0, 0, 1, 1], entities="labels")
    assert kit.eng.received[-1] == "mi_selectrectangle(0.0,0.0,1.0,1.0,2)"


def test_repeated_blocks_are_not_toggled_off(kit):
    kit("femm_solve")
    kit("femm_block_integral", points=[[1, 1], [1, 1]], group=[2, 2], codes=[5])
    assert len(kit.eng.sent("mo_selectblock(")) == 1 and len(kit.eng.sent("mo_groupselectblock(")) == 1


def test_material_rename_goes_last(kit):
    r = kit("femm_material_modify", name="old", changes={"name": "new", "mu_x": 5})
    assert r["ok"] and kit.eng.sent("mi_modifymaterial") == ['mi_modifymaterial("old",1,5)', 'mi_modifymaterial("old",0,"new")']


def test_circuit_tools_name_the_right_tool_for_other_physics(kit):
    kit("femm_new_document", physics="electrostatics")
    kit.fails("femm_modify_circuit", "femm_add_conductor", name="A", current=1.0)


# ------------------------------------------------------------------ session state

def test_failed_solve_does_not_leave_the_old_solution_current(kit):
    assert kit("femm_solve")["ok"]
    kit.ctx.sessions.get("main").checked = True
    kit.eng.answers["mi_analyze"] = "error:a region has no material assigned"
    assert not kit("femm_solve")["ok"]
    s = kit.ctx.sessions.get("main")
    assert (s.solved, s.checked) == (False, False)
    assert not kit("femm_point_values", points=[[0, 0]])["ok"]


def test_builder_failure_does_not_keep_the_previous_document(kit, monkeypatch):
    """FEMM already holds the half-built new document: a save must not land on the previous model."""
    from femm_agent import benchmarks
    mine = kit("femm_save", path="mine.fem")["result"]["saved"]

    def broken(link, path):
        link.call("newdocument", 0)
        raise RuntimeError("boom")
    monkeypatch.setitem(benchmarks.BUILDERS, "ccore", broken)
    assert not kit("femm_build_benchmark", kind="ccore")["ok"]
    assert kit("femm_save")["result"]["saved"] != mine


def test_builder_forgets_the_axisymmetric_flag(kit, monkeypatch):
    from femm_agent import benchmarks
    s = kit.ctx.sessions.get("main")
    s.notes["axi"] = False
    monkeypatch.setitem(benchmarks.BUILDERS, "ccore", lambda link, path: {"groups": {}})
    assert kit("femm_build_benchmark", kind="ccore")["ok"]
    assert "axi" not in s.notes                      # read again: Br/Bz, not Bx/By


def test_failed_script_still_tracks_its_new_document(kit):
    kit.eng.answers["exec("] = "error:division by zero"
    assert not kit("femm_run_script", code="newdocument(1)\nei_loadsolution()\n1/0\n")["ok"]
    s = kit.ctx.sessions.get("main")
    assert s.physics == "electrostatics" and s.solved is False


def test_state_follows_the_order_of_the_script(kit):
    from femm_agent.tools.scripting import track_state
    s = kit.ctx.sessions.get("main")
    track_state(s, "opendocument('a.fem')\nmi_loadsolution()\nmo_close()\nmi_close()\nopendocument('b.feh')")
    assert (s.physics, s.document, s.solved) == ("heatflow", "b.feh", False)
    kit("femm_call", command="hi_loadsolution")
    assert s.solved
    kit("femm_call", command="ho_close")
    assert not s.solved and s.physics == "heatflow"
    kit("femm_call", command="hi_close")
    assert s.physics is None


def test_forgotten_session_argument_is_named_in_the_hint(kit):
    r = kit("femm_save", session="gui")
    assert not r["ok"] and "'main'" in r["error"]["hint"]


def test_name_error_hints():
    s = Session(name="m", link=None, work_dir=None)
    s.physics = "magnetics"
    h = lambda m: _common.hint_for(ipc.FemmError(m), s)
    assert "femm_api_search" in h("name 'mi_addnodee' isn't defined")          # was: "call femm_solve first"
    assert "mi_ / mo_" in h("name 'ei_addnode' isn't defined")
    assert "femm_solve" in h("name 'mo_getpointvalues' isn't defined")
    assert "femm_solve" not in h("name 'foo' isn't defined")


# ------------------------------------------------------------------ files

def test_model_path_extensions(kit):
    saved = kit("femm_save", path="motor_1.5mm")["result"]["saved"]
    assert saved.endswith("/motor_1.5mm.fem")                                   # was saved without .fem
    assert kit("femm_save", path="notes.txt")["result"]["saved"].endswith("notes.txt.fem")
    kit.fails("femm_save", ".fem", path="field.ans")
    kit.fails("femm_save", ".fem", path="cap.fee")
    kit.fails("femm_save", "folder", path=str(kit.work))


def test_replacing_another_file_is_reported(kit):
    other = kit.work / "main" / "model.fem"
    other.write_text("somebody's model")
    assert "overwrote_existing" in kit("femm_solve")["result"]
    assert "overwrote_existing" not in kit("femm_solve")["result"]             # now its own document
    assert "overwrote_existing" not in kit("femm_save", path="fresh.fem")["result"]


def test_save_creates_the_folder(kit):
    assert kit("femm_save", path="new/sub/m.fem")["ok"] and (kit.work / "main" / "new" / "sub").is_dir()


def test_open_checks_the_type_before_femm(kit):
    f = kit.work / "main" / "notes.txt"
    f.write_text("x")
    kit.fails("femm_open", ".fem", path="notes.txt")


def test_bitmap_failure_keeps_the_existing_image(kit):
    img = kit.work / "main" / "keep.png"
    img.write_bytes(b"old")
    kit("femm_solve")
    r = kit("femm_save_bitmap", path="keep.png")                                # headless: FEMM writes nothing
    assert not r["ok"] and "headless=False" in r["error"]["hint"]
    assert img.read_bytes() == b"old"
    kit.eng.answers["mo_savebitmap"] = lambda ln: (open(ln.split('"')[1], "wb").write(b"new"), "")[1]
    r = kit("femm_save_bitmap", path="keep.png")
    assert r["ok"] and img.read_bytes() == b"new" and r["result"]["file"].endswith("/keep.png")
    assert [p.name for p in img.parent.glob("keep*")] == ["keep.png"]


def test_export_refuses_a_non_python_target(kit):
    kit.fails("femm_export_pyfemm_script", ".py", path="model.fem")
    assert kit("femm_export_pyfemm_script", path="again")["result"]["file"].endswith("again.py")


def test_mesh_array_names_keep_their_dots(tmp_path):
    from femm_agent.tools.postproc import save_arrays
    rows = {"b": ([[1.0, 2.0]], ["B1", "B2"])}
    assert save_arrays(tmp_path / "mesh_0.5mm", rows, "npz")[0].endswith("mesh_0.5mm.npz")
    assert save_arrays(tmp_path / "mesh_0.5mm", rows, "csv")[0].endswith("mesh_0.5mm_b.csv")


def test_file_summary_refuses_other_files(kit):
    f = kit.work / "readme.md"
    f.write_text("# no model")
    kit.fails("femm_file_summary", ".fem", path=str(f))                        # was ok:true with an empty model


# ------------------------------------------------------------------ replies

def test_bulk_replies_go_to_a_file(kit):
    kit.eng.answers["mo_getallb"] = "\t".join(["0.5"] * 9000)
    kit("femm_solve")
    for r in (kit("femm_call", command="mo_getallb"), kit("femm_eval", expression="mo_getallb()")):
        cut = r["result"]["value_truncated"]
        assert len(r["result"]["value"]) == 100 and cut["total_length"] == 9000
        with open(cut["file"], encoding="utf-8") as f:
            assert json.load(f) == [0.5] * 9000
    assert "value_truncated" not in kit("femm_call", command="mo_numelements")["result"]


def test_facts_query_is_bounded(kit):
    r = kit("femm_facts", query="mi_")["result"]
    assert len(json.dumps(r)) < 40_000 and r["matched"] == len(r["sections"]) + len(r["not_shown"])
    assert kit("femm_facts", query="zzz-nothing")["result"]["hint"]


# ------------------------------------------------------------------ the MCP boundary

def test_schema_errors_use_the_envelope(kit):
    err, env = kit.wire("femm_draw_circle", {"cx": "a", "cy": 0})
    assert err and env["ok"] is False and env["session"] == "main"
    assert "r: Field required" in env["error"]["message"] and "cx" in env["error"]["hint"]


def test_misspelt_arguments_are_refused(kit):
    n = len(kit.eng.received)
    err, env = kit.wire("femm_add_block_label", {"x": 0, "y": 0, "material": "Copper", "turn": 100})
    assert err and "'turns'" in env["error"]["message"] and kit.eng.received[n:] == []
    assert not kit.wire("femm_api_search", {"query": "addnode", "session": "main"})[0]    # harmless extras pass
    assert not kit.wire("femm_template_list", {"random_string": "x"})[0]


def test_unknown_tool_names_the_closest(kit, tmp_path):
    err, env = kit.wire("femm_draw_circel", {})
    assert err and "femm_draw_circle" in env["error"]["hint"]
    comp = Kit(tmp_path / "c", profile="compact")
    err, env = comp.wire("femm_draw_circle", {"cx": 0, "cy": 0, "r": 1})
    assert err and "femm_call" in env["error"]["hint"]


def test_reply_is_strict_json(kit):
    err, env = kit.wire("femm_units_convert", {"conversion": "rad2deg", "value": NAN})
    assert not err and env["result"]["value"] is None and env["non_finite"] == ["result.value = nan"]
    np = pytest.importorskip("numpy")
    assert _common.json_safe({"a": np.float64(1.5), "b": np.arange(2), 3: (1j,)}) == {"a": 1.5, "b": [0, 1],
                                                                                    "3": [{"re": 0.0, "im": 1.0}]}


def test_exception_outside_the_envelope_is_enveloped():
    def femm_x():
        raise RuntimeError("boom")
    out = server._protocol_safe(femm_x)()
    assert out["ok"] is False and "boom" in out["error"]["message"] and out["error"]["hint"]


def test_annotations_cover_every_tool(kit):
    tools = {t.name: t.annotations for t in asyncio.run(kit.mcp.list_tools())}
    assert server.READ_ONLY_TOOLS | server.DESTRUCTIVE_TOOLS <= set(tools)
    assert not server.READ_ONLY_TOOLS & server.DESTRUCTIVE_TOOLS
    dump = lambda a: a.model_dump(by_alias=True, exclude_none=True) if a else {}
    assert dump(tools["femm_point_values"]) == {"readOnlyHint": True}
    assert dump(tools["femm_draw_circle"]) == {"destructiveHint": False}
    assert dump(tools["femm_run_script"]) == {}              # protocol default: may be destructive


def test_experiment_steps_become_progress_notifications(kit, monkeypatch):
    from femm_agent import experiments, experiments_core
    sent = []

    class Context:
        async def report_progress(self, progress, total=None, message=None):
            sent.append((progress, total, message))

    def fake(link, out_dir, restore_path, **kw):
        cb = experiments_core._PROGRESS.get()
        for k in (1, 2):
            cb({"experiment": "cogging", "step": k, "total": 2})
        cb({"experiment": "cogging", "done": True})
        return {"rows": [], "files": {"json": "x.json"}}
    monkeypatch.setattr(experiments, "cogging", fake)

    async def go():
        with server._progress_to(Context()):
            tool = kit.mcp._tool_manager.get_tool("femm_experiment_cogging")
            return await tool.fn_metadata.call_fn(tool.fn, False, {"rotate_groups": [1], "slots": 12, "poles": 4})
    assert asyncio.run(go())["ok"]
    assert sent == [(1.0, 2.0, "cogging: step 1 of 2"), (2.0, 2.0, "cogging: step 2 of 2")]


def test_session_open_says_when_options_were_not_applied(kit):
    r = kit("femm_session_open", name="main", headless=False)["result"]
    assert r["reused"] and "headless=True" in r["warning"]
    assert "warning" not in kit("femm_session_open", name="main")["result"]
    assert "reused" not in kit("femm_session_open", name="other")["result"]


def test_parallel_script_files_do_not_collide(kit):
    for _ in range(3):
        kit("femm_run_script", code="a = 1")
    assert len({x for x in kit.eng.sent("exec(open(")}) == 3


@pytest.fixture()
def frozen_clock(monkeypatch):
    """Every call falls in one clock tick (about 15 ms on Windows)."""
    now, now_ns, local = time.time(), time.time_ns(), time.localtime()
    monkeypatch.setattr(time, "time_ns", lambda: now_ns)
    monkeypatch.setattr(time, "time", lambda: now)
    strftime = time.strftime
    monkeypatch.setattr(time, "strftime", lambda f, t=None: strftime(f, t or local))


def _cutting_engine(kit, value):
    """FEMM's replies for a global: 255 bytes of a container's text, all of a repr() string."""
    kit.eng.answers["repr(globals().get('result'))"] = repr(value)
    kit.eng.answers["globals().get('result')"] = repr(value)[:255]


@pytest.mark.parametrize("value", [[k + 0.5 for k in range(200)], [1.0] * 51, {"a": "x" * 400}, "[" + "y" * 400, [1.5]],
                         ids=["long list", "exactly 255", "dict", "string", "short"])
def test_a_script_result_is_complete_although_femm_cuts_the_reply(kit, value):
    _cutting_engine(kit, value)
    r = kit("femm_run_script", code="result = 1")["result"]
    assert r["result"] == value
    exported = kit("femm_export_pyfemm_script")["result"]["file"]
    assert "globals()" not in open(exported, encoding="utf-8").read()       # reading the result is not the user's script


def test_eval_says_when_femm_cut_the_reply(kit):
    kit.eng.answers["[k"] = repr([k + 0.5 for k in range(200)])[:255]
    assert "repr(" in kit("femm_eval", expression="[k + 0.5 for k in range(200)]")["result"]["warning"]
    kit.eng.answers["repr([k"] = repr([k + 0.5 for k in range(200)])
    r = kit("femm_eval", expression="repr([k + 0.5 for k in range(200)])")["result"]
    assert len(r["value"]) == 200 and "warning" not in r


def test_file_stamps_are_distinct_within_a_tick_and_across_threads(frozen_clock):
    names = [_common.unique_stamp() for _ in range(20_000)]
    with ThreadPoolExecutor(8) as ex:
        for part in ex.map(lambda _: [_common.unique_stamp() for _ in range(5_000)], range(8)):
            names += part
    assert len(set(names)) == 60_000


def test_files_written_within_one_tick_are_all_kept(kit, frozen_clock):
    s = kit.ctx.sessions.sessions["main"]
    for k in range(3):
        assert kit("femm_run_script", code=f"a = {k}")["ok"]
    assert sorted(p.read_text() for p in (s.work_dir / "scripts").iterdir()) == ["a = 0", "a = 1", "a = 2"]
    notes = [_common.bounded_value(s, [k] * 3000, "result")[1]["file"] for k in range(3)]
    assert [json.loads(open(f).read())[0] for f in notes] == [0, 1, 2]
    reports = {kit("femm_report", include=["experiments"])["result"]["markdown"] for _ in range(3)}
    assert len(reports) == 3
    assert kit("femm_solve")["ok"]
    kit.eng.answers.update({"mo_getallnodes": "", "mo_getallgapb": "0.1\t0.2\t0.3\t0.4"})
    kit.eng.answers["mo_makeplot"] = lambda line: open(re.search(r'"([^"]+)"', line)[1], "w").close() or ""
    for tool, kw, n in (("femm_mesh_arrays", {"which": "nodes"}, 3), ("femm_gap_results", {"boundary": "AGE"}, 3)):
        seen = [json.dumps(kit(tool, **kw)) for _ in range(3)]
        assert all('"ok": true' in x for x in seen), seen
        assert len({re.search(r"[^\"]*/arrays/[^\"]*", x)[0] for x in seen}) == n
    plots = [kit("femm_make_plot", contour=[[0, 0], [1, 0]]) for _ in range(3)]
    assert len(list((s.work_dir / "plots").iterdir())) == 3, plots


def test_batch_scripts_of_parallel_calls_run_their_own_code(kit, frozen_clock, monkeypatch, tmp_path):
    """The batch folder is shared by every call: each engine must be handed its own script."""
    from femm_agent.tools import scripting

    (tmp_path / "bin").mkdir()
    exe = tmp_path / "bin" / ("femm_headless.exe" if os.name == "nt" else "femm_headless")
    exe.touch()
    monkeypatch.setattr(Sessions, "install", SimpleNamespace(bin_dir=exe.parent, headless=exe))
    together = threading.Barrier(4, timeout=10)

    def run(cmd, **_kw):
        together.wait()                                            # every script is on disk now
        return SimpleNamespace(returncode=0, stdout=open(cmd[4]).read(), stderr="")
    monkeypatch.setattr(scripting.subprocess, "run", run)
    with ThreadPoolExecutor(4) as ex:
        out = list(ex.map(lambda k: kit("femm_run_script", code=f"print({k})", mode="batch"), range(4)))
    assert [r["result"]["stdout"] for r in out] == [f"print({k})" for k in range(4)]


def test_a_script_file_is_never_overwritten(tmp_path):
    p = _common.write_new(tmp_path / "s.py", "a")
    with pytest.raises(FileExistsError):
        _common.write_new(p, "b")
    assert p.read_text() == "a"


# ------------------------------------------------------------------ input that is valid and was refused / lost

def test_axisymmetric_depth_may_be_zero(kit):
    assert kit("femm_problem_define", problem_type="axi", depth=0)["ok"]            # ignored there
    kit.fails("femm_problem_define", "depth", problem_type="axi", depth=-1)
    kit.fails("femm_problem_define", "depth", problem_type="planar", depth=0)


@pytest.mark.parametrize("code", [0, 7, 8])
def test_every_lamination_code_of_femm_is_accepted(kit, code):
    assert kit("femm_material_add", name="w", lam_type=code, wire_d=1.0)["ok"]
    assert kit.eng.sent("mi_addmaterial")


@pytest.mark.parametrize("value,first", [
    ({(i, q): float(i * q) for i in range(50) for q in range(50)}, "(0, 0)"),
    ({"s": set(range(3000)), "b": b"\x00"}, "s"),
    ([float("nan")] * 3000, None),
], ids=["tuple keys", "set and bytes", "nan"])
def test_a_large_script_value_of_any_type_is_written(kit, value, first):
    s = kit.ctx.sessions.sessions["main"]
    head, note = _common.bounded_value(s, value, "result")
    text = open(note["file"], encoding="utf-8").read()
    data = json.loads(text, parse_constant=lambda c: pytest.fail(f"{c} is not JSON"))
    assert len(json.dumps(_common.json_safe(head))) < 20_000
    if first is None:
        assert data == [None] * 3000 and "3000" in note["non_finite"]
    else:
        assert first in data and "non_finite" not in note


def test_run_script_returns_a_map_keyed_by_tuples(kit):
    kit.eng.answers["globals().get('result')"] = repr({(i, q): 1.5 for i in range(50) for q in range(50)})
    direct = kit("femm_run_script", code="result = 1")                  # Kit: json.dumps of what the tool returns
    assert direct["ok"] and direct["result"]["value_truncated"]["total_length"] == 2500
    err, r = kit.wire("femm_run_script", {"code": "result = 1"})
    assert not err and r["ok"], r
    assert r["result"]["result"]["(0, 0)"] == 1.5


@pytest.mark.parametrize("given,written,magic", [
    ("field.svg", "field.svg", b"<?xml"), ("field.pdf", "field.pdf", b"%PDF"), ("field.JPG", "field.JPG", b"\xff\xd8"),
    ("field.png", "field.png", b"\x89PNG"), ("motor_1.5mm", "motor_1.5mm.png", b"\x89PNG")])
def test_plot_field_writes_the_format_of_the_suffix(kit, monkeypatch, given, written, magic):
    pytest.importorskip("matplotlib")
    import numpy as np
    from femm_agent.experiments_core import Ops
    monkeypatch.setattr(Ops, "bulk", lambda self: {
        "nodes": np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]), "tri": np.array([[0, 1, 2]]),
        "area": np.array([0.5]), "group": np.array([0]), "B": np.array([[1.0, 0.0]])})
    assert kit("femm_solve")["ok"]
    assert kit("femm_plot_field", path=given)["ok"]
    d = kit.ctx.sessions.sessions["main"].work_dir
    assert (d / written).read_bytes().startswith(magic)
    assert [p.name for p in d.glob(given.split(".")[0] + "*") if p.suffix != ".fem"] == [written]


@pytest.mark.parametrize("name,fmt,files", [
    ("mesh.npz", "npz", ["mesh.npz"]), ("mesh.csv", "csv", ["mesh_nodes.csv"]), ("mesh.CSV", "npz", ["mesh.npz"]),
    ("mesh_0.5mm", "npz", ["mesh_0.5mm.npz"]), ("a.npz.npz", "npz", ["a.npz.npz"])])
def test_mesh_array_name_may_carry_the_extension(kit, name, fmt, files):
    assert kit("femm_solve")["ok"]
    kit.eng.answers["mo_getallnodes"] = ""
    r = kit("femm_mesh_arrays", which="nodes", name=name, fmt=fmt)
    assert r["ok"], r
    assert sorted(p.name for p in (kit.ctx.sessions.sessions["main"].work_dir / "arrays").iterdir()) == files


def test_mesh_array_name_that_is_only_an_extension_is_refused(kit):
    assert kit("femm_solve")["ok"]
    kit.fails("femm_mesh_arrays", "plain", name=".npz")
