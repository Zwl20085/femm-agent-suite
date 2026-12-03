"""The page's static structure (docs/dev/studio-architecture.md): every parameter group a backend uses has a tab in
groups.js, every module the page imports is served, the HTML carries nothing the CSP would refuse, and the
files stay small. Behaviour of the pure modules is tested by tests/js/*.test.js."""
import base64
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from femm_agent.studio import server
from femm_agent.studio.backends import mock_model

pytestmark = pytest.mark.unit

STATIC = Path(server.__file__).resolve().parent / "static"
JS = STATIC / "js"
MAX_LINES = 400


def _group_tab_keys() -> list[str]:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    # imported as a data: URL, so node reads the file as an ES module wherever it is installed (a site-packages
    # copy has no package.json saying "type": "module"); groups.js imports nothing
    src = base64.b64encode((JS / "groups.js").read_bytes()).decode()
    prog = (f"import {{ GROUP_TAB }} from {json.dumps('data:text/javascript;base64,' + src)};\n"
            "console.log(JSON.stringify(Object.keys(GROUP_TAB)));\n")
    out = subprocess.run([node, "--input-type=module", "-e", prog], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_every_mock_parameter_group_has_a_tab():
    mapped = set(_group_tab_keys())
    groups = {p["group"] for p in mock_model.PARAMETERS}
    assert groups and groups <= mapped, sorted(groups - mapped)


def test_every_femm5_parameter_group_has_a_tab():
    templates = pytest.importorskip("femm_agent.templates")
    mapped = set(_group_tab_keys())
    groups = {p["group"] for name in templates.TEMPLATES for p in templates.describe(name)["parameters"]}
    assert groups and groups <= mapped, f"groups.js GROUP_TAB lacks {sorted(groups - mapped)}"


_IMPORT = re.compile(r"""(?:^|\n)\s*(?:import|export)\s[^;]*?from\s+["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)""")


def test_every_imported_module_is_served():
    """A relative import that resolves to a file outside server.STATIC_SUBDIRS would 404 in the browser."""
    served = server._static_files()
    files = sorted(JS.rglob("*.js"))
    assert len(files) >= 30
    for f in files:
        rel = f.relative_to(STATIC).as_posix()
        assert rel in served, f"{rel} is not served: add its folder to server.STATIC_SUBDIRS"
        for m in _IMPORT.finditer(f.read_text(encoding="utf-8")):
            spec = m.group(1) or m.group(2)
            assert spec.startswith("./") or spec.startswith("../"), f"{rel} imports {spec!r} (bare or absolute)"
            target = (f.parent / spec).resolve()
            assert target.is_file(), f"{rel} imports missing {spec}"
            assert target.relative_to(STATIC).as_posix() in served, f"{rel} imports {spec}, which is not served"


def test_index_html_has_nothing_the_csp_refuses():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<style", html, re.I)
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)                  # no inline event handlers
    for tag in re.findall(r"<script[^>]*>(.*?)</script>", html, re.S | re.I):
        assert tag.strip() == "", "inline script"
    served = server._static_files()
    refs = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
    assert "js/main.js" in refs and "theme.js" in refs
    for r in refs:
        assert r in served, r
    assert html.index("/static/theme.js") < html.index("stylesheet")      # the theme resolves before first paint


def test_the_old_page_is_gone_and_files_stay_small():
    assert not (STATIC / "studio.js").exists() and not (STATIC / "studio.css").exists()
    for f in [*STATIC.rglob("*.js"), *STATIC.glob("*.css")]:
        n = len(f.read_text(encoding="utf-8").splitlines())
        assert n <= MAX_LINES, f"{f.relative_to(STATIC)} has {n} lines (keep files under {MAX_LINES})"
    for name in ("shell.css", "viewport.css", "output.css", "graphs.css"):       # one stylesheet per area
        assert (STATIC / name).is_file(), name


# The area stylesheets (base.css is the shared vocabulary every area may use and extend).
AREA_CSS = ("shell.css", "mascot.css", "panels.css", "viewport.css", "output.css", "graphs.css", "views.css")
_CLASS = re.compile(r"\.([A-Za-z_][\w-]*)")


def _selectors(css):
    """Every style-rule selector of a stylesheet (at-rule preludes and keyframe steps left out)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, prelude = [], ""
    for ch in css:
        if ch == "{":
            s = prelude.strip()
            if s and not s.startswith("@") and not re.fullmatch(r"(from|to|[\d.]+%)(\s*,\s*(from|to|[\d.]+%))*", s):
                out.extend(p.strip() for p in s.split(","))
            prelude = ""
        elif ch in "};":
            prelude = ""
        else:
            prelude += ch
    return out


def _bare_class(selector):
    """The class of a selector that styles a class on its own anywhere on the page (`.x`, `.x:hover`, `svg.x`),
    else None. `.a .x` and `.a.x` are scoped by `.a` and return None."""
    plain = re.sub(r"\[.*?\]|\(.*?\)", "", selector)
    if re.search(r"[\s>+~]", plain):
        return None
    classes = _CLASS.findall(plain)
    return classes[0] if len(classes) == 1 else None


def css_class_collisions(sheets):
    """[(class, owner, other)] where an area stylesheet styles a class on its own (unscoped) and another area
    stylesheet styles the same class in any selector: the two areas then style each other's elements, and which
    one wins depends on the link order in index.html."""
    bare, used = {}, {}
    for name, css in sheets.items():
        for sel in _selectors(css):
            for cls in _CLASS.findall(re.sub(r"\[.*?\]|\(.*?\)", "", sel)):
                used.setdefault(cls, set()).add(name)
            b = _bare_class(sel)
            if b:
                bare.setdefault(b, set()).add(name)
    return sorted((cls, owner, other) for cls, owners in bare.items() for owner in owners
                  for other in used[cls] - {owner})


def test_css_class_collision_check_can_fail():
    """The check itself (a test must be able to fail): the class collision it was written for, and scoped reuse that is fine."""
    clash = {"viewport.css": ".clegend { gap: 12px; }", "graphs.css": ".g .x { } .clegend { gap: 2px; }"}
    assert css_class_collisions(clash) == [("clegend", "graphs.css", "viewport.css"),
                                           ("clegend", "viewport.css", "graphs.css")]
    assert css_class_collisions({"a.css": ".s0 { }", "b.css": ".pip .spark.s0 { }"}) == [("s0", "a.css", "b.css")]
    scoped = {"a.css": ".pc .grid { } .offer.on { }", "b.css": ".g .grid { } .btn.on { } @media (x) { .q { } }"}
    assert css_class_collisions(scoped) == []


def test_no_css_class_is_styled_by_two_areas():
    sheets = {n: (STATIC / n).read_text(encoding="utf-8") for n in AREA_CSS}
    assert css_class_collisions(sheets) == []


def test_mount_contracts_exist():
    """viewport/index.js, output/index.js and graphs/index.js each export mount()."""
    for rel in ("viewport/index.js", "output/index.js", "graphs/index.js"):
        src = (JS / rel).read_text(encoding="utf-8")
        assert re.search(r"^export function mount\(root, ctx\)", src, re.M), rel
    vp = (JS / "viewport" / "index.js").read_text(encoding="utf-8")
    for name in ("setMode", "setJob", "destroy"):
        assert re.search(rf"\b{name}\b", vp), name
