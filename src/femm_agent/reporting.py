"""Markdown + JSON report builder and A/B comparison of experiment results (pure; no FEMM needed).

``build_report`` takes plain dicts (a :func:`femm_agent.femfile.FemmFile.summary`, experiment
results from :mod:`femm_agent.experiments`, health checks) and figure paths, copies the figures next
to the report, and writes ``report.md`` + ``report.json``.
"""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import health
from .compare import compare_tables

MAX_ROWS = 25


def _fmt(v: Any, digits: int = 5) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        if v != v:
            return "nan"
        if v == 0 or 1e-3 <= abs(v) < 1e5:
            return f"{v:.{digits}g}"
        return f"{v:.{digits - 1}e}"
    if isinstance(v, dict) and set(v) <= {"re", "im"}:
        return f"{_fmt(v.get('re'))}{'+' if (v.get('im') or 0) >= 0 else '-'}j{_fmt(abs(v.get('im') or 0))}"
    if isinstance(v, dict):
        return "; ".join(f"{_fmt(k)}: {_fmt(x)}" for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt(x, 4) for x in v[:6]) + (", ..." if len(v) > 6 else "") + "]"
    s = str(v)
    return s.replace("|", "\\|").replace("\n", " ")


def md_table(columns: Sequence[str], rows: Sequence[Sequence[Any]], max_rows: int = MAX_ROWS) -> str:
    if not columns:
        return ""
    out = ["| " + " | ".join(_fmt(c) for c in columns) + " |", "|" + "---|" * len(columns)]
    shown = list(rows)
    skipped = 0
    if len(shown) > max_rows:
        step = math.ceil(len(shown) / max_rows)
        sub = shown[::step]
        if sub[-1] is not shown[-1]:
            sub.append(shown[-1])
        skipped = len(shown) - len(sub)
        shown = sub
    for r in shown:
        out.append("| " + " | ".join(_fmt(x) for x in r) + " |")
    if skipped:
        out.append(f"\n*{skipped} of {len(rows)} rows omitted; full table in the CSV.*")
    return "\n".join(out)


def checks_table(checks: Iterable[dict]) -> str:
    rows = []
    for c in checks:
        status = {True: "PASS", False: "FAIL", None: "n/a"}[c.get("ok")]
        rows.append([status, c.get("name"), c.get("value"), c.get("expected"), c.get("message")])
    return md_table(["status", "check", "value", "expected", "message"], rows, max_rows=200)


def model_section(summary: dict) -> str:
    p = summary.get("problem", {})
    lines = [f"- **File:** `{Path(summary['path']).name if summary.get('path') else '-'}`  ",
             f"- **Physics:** {summary.get('physics')} ({summary.get('problem_type')}), units {p.get('LengthUnits')}, "
             f"depth {p.get('Depth')}, frequency {p.get('Frequency', 0)} Hz, precision {p.get('Precision')}, "
             f"min angle {p.get('MinAngle')}",
             f"- **Counts:** " + ", ".join(f"{k} {v}" for k, v in summary.get("counts", {}).items())]
    bb = summary.get("bounding_box")
    if bb:
        lines.append(f"- **Bounding box:** x {_fmt(bb['xmin'])}..{_fmt(bb['xmax'])}, y {_fmt(bb['ymin'])}..{_fmt(bb['ymax'])}")
    if summary.get("solution"):
        s = summary["solution"]
        lines.append(f"- **Solution:** {s.get('nodes')} nodes, {s.get('elements')} elements"
                     + (f", air-gap elements {s.get('air_gap_elements')}" if s.get("air_gap_elements") else ""))
    out = "\n".join(lines) + "\n\n"
    mats = [m for m in summary.get("materials", []) if m.get("labels")]
    if mats:
        keys = [k for k in ("mu_x", "Hc_A_per_m", "J_MA_per_m2", "sigma_MS_per_m", "nonlinear", "magnet",
                            "eps_x", "kx") if any(k in m for m in mats)]
        out += "**Materials in use**\n\n" + md_table(["name", "labels"] + keys,
                                                     [[m["name"], m["labels"]] + [m.get(k) for k in keys] for m in mats]) + "\n\n"
    if summary.get("boundaries"):
        out += "**Boundaries**\n\n" + md_table(["name", "type", "segments"], [[b["name"], b["type_name"], b.get("segments")]
                                                                              for b in summary["boundaries"]]) + "\n\n"
    circ = [c for c in summary.get("circuits", []) if "name" in c]
    if circ:
        out += "**Circuits**\n\n" + md_table(["name", "current (A)", "type", "labels", "net turns"],
                                             [[c["name"], c.get("current_re"), c.get("type_name"), c.get("labels"), c.get("turns")]
                                              for c in circ]) + "\n\n"
    return out


def _bullets(items: Iterable[Any]) -> str:
    return "\n".join("- " + str(x).replace("\n", " ") for x in items)


def experiment_section(res: dict, fig_map: dict[str, str]) -> str:
    name = res.get("experiment", "experiment")
    t = res.get("timing", {})
    out = [f"### {name.replace('_', ' ')}\n",
           f"{t.get('solves', '?')} solves in {t.get('total_s', '?')} s ({t.get('per_solve_s', '?')} s per solve).\n"]
    # the verdict and every limit go above the numbers they qualify
    hs = res.get("health_summary") or health.summarize(res.get("health") or [])
    out.append(f"**Verdict:** {hs.get('verdict')}"
               + (f", failing: {', '.join(map(str, hs['failing']))}" if hs.get("failing") else "") + "\n")
    for head, items in (("Doubts", res.get("doubts")), ("Warnings", res.get("warnings"))):
        if items:
            out.append(f"**{head}**\n\n" + _bullets(items) + "\n")
    params = {k: v for k, v in (res.get("parameters") or {}).items() if v not in (None, [], {})}
    if params:
        out.append("**Parameters:** " + "; ".join(f"{k} = {_fmt(v)}" for k, v in params.items()) + "\n")
    summ = res.get("summary") or {}
    flat = [(k, v) for k, v in summ.items() if not isinstance(v, (list, dict)) or (isinstance(v, dict) and len(v) <= 4)]
    if flat:
        out.append(md_table(["quantity", "value"], [[k, v] for k, v in flat]) + "\n")
    fm = res.get("full_machine")
    if fm:
        out.append(f"**Full machine (this model is 1/{fm.get('factor')} of it)**\n")
        if fm.get("notes"):
            out.append(_bullets(fm["notes"]) + "\n")
        vals = [[k, v] for k, v in (fm.get("summary") or {}).items() if not isinstance(v, list)]
        if vals:
            out.append(md_table(["full-machine quantity", "value"], vals) + "\n")
    for key, path in res.get("files", {}).items():
        if key.startswith("png_") and not key.endswith("_error") and path in fig_map:
            out.append(f"![{name} {key[4:]}]({fig_map[path]})\n")
    if res.get("columns") and res.get("rows"):
        out.append("<details><summary>data table</summary>\n\n" + md_table(res["columns"], res["rows"]) + "\n\n</details>\n")
    if res.get("health"):
        out.append("**Checks**\n\n" + checks_table(res["health"]) + "\n")
    return "\n".join(out) + "\n"


def build_report(out_dir: str | Path, title: str, *, model_summary: dict | None = None,
                 experiments: Sequence[dict] = (), checks: Sequence[dict] = (),
                 figures: Sequence[tuple[str, str]] = (), notes: str | None = None,
                 doubts: Sequence[str] | None = None) -> dict[str, Any]:
    """Write ``report.md`` + ``report.json`` (+ ``figures/``) into ``out_dir``; returns their paths.

    ``doubts`` (the list of :func:`doubts`) is printed at the top. When it is not given, the reasons that
    follow from the arguments alone are (failing checks, experiments without a passed check, default depth)."""
    out = Path(out_dir)
    figdir = out / "figures"
    figdir.mkdir(parents=True, exist_ok=True)
    fig_map: dict[str, str] = {}
    taken: set[str] = set()

    def take(path: str) -> str | None:
        p = Path(path)
        if not p.is_file():
            return None
        if str(path) in fig_map:
            return fig_map[str(path)]
        stem, n = (p.parent.name + "_" + p.stem if p.parent.name else p.stem), 1
        dest = figdir / (stem + p.suffix)
        while dest.name in taken:            # same folder and file name from another place
            n += 1
            dest = figdir / f"{stem}_{n}{p.suffix}"
        taken.add(dest.name)
        if p.resolve() != dest.resolve():
            shutil.copyfile(p, dest)
        rel = f"figures/{dest.name}"
        fig_map[str(path)] = rel
        return rel

    for res in experiments:
        for key, path in (res.get("files") or {}).items():
            if key.startswith("png_") and not key.endswith("_error"):
                take(path)
    md = [f"# {title}\n", f"*Generated {time.strftime('%Y-%m-%d %H:%M')} by FEMM Agent Suite.*\n"]
    if notes:
        md.append(notes + "\n")
    doubt_list = list(doubts) if doubts is not None else _result_doubts(experiments, checks, model_summary)
    if doubt_list:
        md.append("## Doubts\n\nReasons not to take the numbers below at face value:\n\n" + _bullets(doubt_list) + "\n")
    if checks:
        fails = [c for c in checks if c.get("ok") is False]
        open_ = [c for c in checks if c.get("ok") is None]
        md.append("## Health checks\n")
        if fails:
            line = f"**{len(fails)} check(s) failing:** " + ", ".join(c["name"] for c in fails)
        elif health.verdict(checks) == "PASS":
            line = "All applicable checks pass."
        else:
            line = (f"**Verdict CHECK:** none failed, {len(checks) - len(open_)} passed, {len(open_)} inconclusive or not "
                    "applicable: " + ", ".join(str(c.get("name")) for c in open_))
        md.append(line + "\n")
        md.append(checks_table(checks) + "\n")
    if model_summary:
        md.append("## Model\n")
        md.append(model_section(model_summary))
    figs = []
    for caption, path in figures:
        rel = take(path)
        if rel:
            figs.append((caption, rel))
    if figs:
        md.append("## Figures\n")
        for caption, rel in figs:
            md.append(f"![{caption}]({rel})\n\n*{caption}*\n")
    if experiments:
        md.append("## Experiments\n")
        for res in experiments:
            md.append(experiment_section(res, fig_map))
    md_path = out / "report.md"
    md_path.write_text("\n".join(md), encoding="utf-8")
    payload = {"title": title, "model": model_summary, "checks": list(checks), "doubts": doubt_list,
               "experiments": [{k: v for k, v in r.items() if k != "rows"} | {"n_rows": len(r.get("rows") or [])}
                               for r in experiments],
               "figures": [{"caption": c, "path": str(out / r)} for c, r in figs]}
    json_path = out / "report.json"
    json_path.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    return {"markdown": str(md_path), "json": str(json_path), "figures": [str(out / r) for _, r in figs]
            + [str(out / v) for v in fig_map.values()]}


# ----------------------------------------------------------------------------- A/B comparison

def _depth_doubt(model_summary: dict | None) -> str | None:
    if not model_summary or model_summary.get("problem_type") != "planar":
        return None
    depth = (model_summary.get("problem") or {}).get("Depth")
    try:
        default = depth is None or float(depth) == 1.0
    except (TypeError, ValueError):
        default = False
    if not default:
        return None
    units = (model_summary.get("problem") or {}).get("LengthUnits", "unit")
    return (f"planar depth left at default (1 {units}): forces, torques, energies and flux linkages scale with it; "
            "set the stack length with femm_problem_define(depth=...)")


def _result_doubts(exps: Iterable[dict], checks: Iterable[dict], model_summary: dict | None) -> list[str]:
    """The doubts that follow from the results alone (no session state): see :func:`doubts`."""
    out: list[str] = []
    failing = [c.get("name") for c in checks if c.get("ok") is False]
    if failing:
        out.append(f"health check verdict FAIL: failing rules {failing}")
    d = _depth_doubt(model_summary)
    if d:
        out.append(d)
    for e in exps:
        hs = e.get("health_summary") or {}
        if hs.get("failed"):
            out.append(f"experiment {e.get('experiment')} has failing checks: {hs.get('failing')} "
                       f"({(e.get('files') or {}).get('json', 'no file')})")
        elif hs.get("passed") == 0:
            out.append(f"experiment {e.get('experiment')}: no physics check applied or passed, its numbers are unchecked")
        for d in e.get("doubts") or []:      # an experiment's own limits (e.g. efficiency_map: estimate, neglected losses)
            out.append(f"{e.get('experiment')}: {d}")
    return out


def doubts(*, experiments: Iterable[dict] = (), checks: Iterable[dict] = (), model_summary: dict | None = None,
           health_run: bool | None = None, estimates: Iterable[dict] = ()) -> list[str]:
    """Reasons a reader should not take the numbers at face value (pure).

    `checks`: a health check's rows (any ok=false gives a "health check verdict FAIL" doubt).
    `health_run` False adds "health check not run on this session"; None skips that item (not
    session-bound). `estimates`: records of femm_estimate(..., fem_value=, session=) calls
    ({name, verdict, diff_pct, ...}); any of them clears "no analytic estimate attached", and a
    CHECK / FAIL verdict among them is a doubt itself."""
    exps = list(experiments)
    checks = list(checks)
    ests = list(estimates)
    out: list[str] = []
    if health_run is False:
        out.append("health check not run on this session (call femm_health_check before reporting numbers)")
    base = _result_doubts(exps, checks, model_summary)
    if base and base[0].startswith("health check verdict FAIL"):
        out.append(base.pop(0))
    names = [str(c.get("name", "")) for c in checks] + [str(c.get("name", "")) for e in exps for c in e.get("health") or []]
    if not ests and not any("analytic" in n or "estimate" in n for n in names):
        out.append("no analytic estimate attached (compare a key number with femm_estimate(name, args, fem_value=..., "
                   "session=...))")
    for r in ests:
        if r.get("verdict") == "INFO":
            out.append(f"estimate {r.get('name')}: no tolerance stated, not graded (FEM differs by {_pct(r)} %)")
        elif r.get("verdict") != "PASS":
            out.append(f"estimate {r.get('name')}: verdict {r.get('verdict')} (FEM differs by "
                       f"{_pct(r)} %, tolerance {r.get('tolerance_pct')} %)")
    return out + base


def _pct(r: dict) -> str:
    d = r.get("diff_pct")
    return "nan" if d is None else f"{d:.3g}"


def _model_summary_of(result: dict) -> dict | None:
    """Parsed summary of the model an experiment ran on (its saved copy), None if unreadable."""
    path = result.get("model")
    if not path or not Path(path).is_file():
        return None
    try:
        from . import femfile
        return femfile.parse_file(path).summary()
    except Exception:
        return None


def load_result(obj: Any) -> dict:
    """Accept a result dict, a JSON string, or a path to an experiment .json file."""
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith("{"):
            return json.loads(s)
        return json.loads(Path(s).read_text(encoding="utf-8"))
    raise TypeError("expected a result dict, JSON text, or a path to a result .json")


def compare_results(a: Any, b: Any, rtol: float = 0.02, label_a: str = "A", label_b: str = "B") -> dict[str, Any]:
    """Compare two experiment outputs: every numeric summary value, and every common numeric column
    (rows matched on the first column, e.g. angle or position; when it repeats, on the grid's input
    columns or by occurrence, see :func:`compare.pair_rows`). A difference counts when |a - b| > rtol * max(|a|, |b|) (columns:
    relative to the column's peak magnitude). Complex values: the imaginary part of a summary value is
    listed as ``<key>.im`` and counts relative to the magnitude; columns compare |a - b| of the phasors.
    ``same_within_rtol`` is False, with a doubt, when there is nothing in common to compare or no row of
    the two tables could be paired."""
    A, B = load_result(a), load_result(b)
    c = compare_tables(A, B, rtol, label_a, label_b)
    dbt = [c["not_compared"]] if c["not_compared"] else []
    for lab, R in ((label_a, A), (label_b, B)):
        dbt += [f"{lab}: {d}" for d in doubts(experiments=[R], model_summary=_model_summary_of(R))]
    return {"experiment": [A.get("experiment"), B.get("experiment")], **c, "doubts": dbt,
            "timing": {label_a: A.get("timing"), label_b: B.get("timing")}}
