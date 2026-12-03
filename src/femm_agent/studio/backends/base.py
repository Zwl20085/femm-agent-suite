"""The Backend interface: what a finite-element solver adapter implements to plug into FEMM Studio.

A backend owns everything solver-specific: its template catalogue and parameter validation, the
preview (a :class:`~femm_agent.studio.protocol.schema.ModelView` plus the legacy page geometry), the
calculations it offers and their option checks, and a :class:`JobSession` per job that builds,
solves, checks health, writes the field bundle and runs calculations. The app (``app.py``) runs the
queue and the pipeline and never imports a solver.

Rules (docs/dev/studio-architecture.md): backends import no HTTP code; ``protocol/`` imports no backend.
"""
from __future__ import annotations

import abc
import math
from pathlib import Path
from typing import Any, Callable

from ..protocol import schema
from ..protocol.schema import Column, OutputData, OutputGroup, OutputRow

ProgressCallback = Callable[[dict], None]


class BackendInputError(ValueError):
    """Bad input from the page (a parameter, an option, an unknown template): shown with its hint.
    ``status`` is the HTTP status the app answers with (400, or 404 for an unknown name)."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None, field: str | None = None, status: int = 400):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.field = field
        self.status = status


class BackendUnavailable(RuntimeError):
    """The solver is missing or broken; ``doctor`` says what was tried (HTTP 503)."""

    def __init__(self, message: str, hint: str | None = None, doctor: dict | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.doctor = doctor or {}


class BackendFailure(RuntimeError):
    """The solver failed on valid input (HTTP 500 for a preview; the job is marked failed)."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint


class JobSession(abc.ABC):
    """One job on one solver instance. The app calls, in order: ``build``, ``solve``, ``health``,
    ``field``, then ``run_calculation`` per chosen calculation, then ``close`` (always), then
    ``finalize`` and ``output_data`` (no solver needed). ``kill`` may be called from another thread at
    any time and must make a blocked call fail promptly."""

    job_dir: Path

    @property
    def connected(self) -> bool:
        """False once the solver is gone (the app then stops running calculations)."""
        return True

    def context(self):
        """A context manager the app enters around the whole job (default: nothing)."""
        import contextlib

        return contextlib.nullcontext()

    def start(self) -> None:
        """Start the solver (may block); the app checks for a cancel right after. Default: nothing."""

    def hint_for(self, error: Exception) -> str | None:
        """Next-action hint for an error that carries none (default: None)."""
        return None

    @abc.abstractmethod
    def build(self) -> dict[str, Any]:
        """Build the model in the solver; returns the public model metadata (no file paths)."""

    @abc.abstractmethod
    def solve(self) -> dict[str, Any]:
        """Mesh and solve; returns at least ``solve_s`` and ``probe`` (None or {point, B_T})."""

    @abc.abstractmethod
    def health(self) -> dict[str, Any]:
        """Physics checks of the solution: ``checks`` (each with ``verdict``), ``summary`` (with
        ``verdict``) and ``facts``."""

    @abc.abstractmethod
    def field(self) -> dict[str, Any]:
        """Write the field bundle ``field.hpb`` (and optionally a PNG) into ``job_dir``; returns
        ``bundle`` (relative path), ``png`` (relative or None), ``B_max_T``, ``B_p99_T``, ``elements``,
        ``nodes`` and ``absent`` (optional arrays left out, with the reason)."""

    @abc.abstractmethod
    def run_calculation(self, calc_id: str, options: dict[str, Any], progress: ProgressCallback) -> dict[str, Any]:
        """Run one calculation with cleaned options. Calls ``progress`` once per step with at least
        ``step`` and ``total``. Returns the raw result: ``columns``, ``rows``, ``summary``,
        ``health_summary`` ({verdict}), and optionally ``health``, ``warnings``, ``files``, ``timing``."""

    @abc.abstractmethod
    def headline(self, calc_id: str, raw: dict[str, Any]) -> list[dict[str, Any]]:
        """Headline numbers of a calculation: {label, value, unit, verdict, source}."""

    def table_columns(self, calc_id: str, columns: list[str]) -> list[Column]:
        """Unit and quantity of each column of a calculation table (unknown: empty strings)."""
        return [Column(c) for c in columns]

    def table_rows(self, calc_id: str, columns: list[str], rows: list[list[Any]]) -> list[list[Any]]:
        """The rows of a calculation table in the units ``table_columns`` states, as new lists (default: the rows
        as they are). A backend that states a column in another unit than its solver returns it in converts
        here; the app writes these rows into the table bundle and the job result, never the raw ones."""
        return rows

    @abc.abstractmethod
    def finalize(self, res: dict[str, Any], raw_results: dict[str, dict], chosen: list[tuple[str, dict]],
                 state: str) -> dict[str, Any]:
        """After ``close``: ``estimates`` (list), ``doubts`` (list of str), ``snippet`` (str or None) and
        ``verdicts`` (extra verdict entries)."""

    @abc.abstractmethod
    def output_data(self, job_id: str, res: dict[str, Any]) -> OutputData:
        """The job's Output Data: only numbers this backend produced, grouped (``schema.OUTPUT_GROUPS``)."""

    @abc.abstractmethod
    def close(self) -> None:
        """Release the solver (idempotent)."""

    @abc.abstractmethod
    def kill(self) -> None:
        """Stop the solver now, from any thread."""


class Backend(abc.ABC):
    """A solver adapter. One instance serves one app; ``preview`` may keep a solver between calls."""

    name: str = "base"
    label: str = "backend"
    synthetic: bool = False

    # ------------------------------------------------------------------ availability
    @abc.abstractmethod
    def available(self) -> bool:
        """Whether the solver can run here (cheap; called on every status request)."""

    @abc.abstractmethod
    def doctor(self) -> dict[str, Any]:
        """Diagnosis of the installation: {"checks": [...], ...}."""

    def unavailable_hint(self) -> str:
        """Next action when ``available()`` is False (shown with the doctor report)."""
        return "See the diagnosis below; after fixing the installation reload this page."

    def capabilities(self) -> dict[str, Any]:
        """What the GUI can expect from this backend."""
        from ..protocol import bundle

        return {"name": self.name, "label": self.label, "synthetic": self.synthetic,
                "schema_version": schema.SCHEMA_VERSION, "bundle_format": bundle.FORMAT_VERSION,
                "physics": ["magnetics"], "field_arrays": sorted(schema.FIELD_ARRAYS),
                "output_groups": [{"id": g, "title": t} for g, t in schema.OUTPUT_GROUPS]}

    # ------------------------------------------------------------------ templates
    @abc.abstractmethod
    def catalogue(self) -> dict[str, Any]:
        """{"families": [{"family", "templates": [{name, title, family, description, ...}]}]}."""

    @abc.abstractmethod
    def describe(self, template: str) -> dict[str, Any]:
        """Parameter schema of a template; unknown name: BackendInputError(status=404)."""

    @abc.abstractmethod
    def validate(self, template: Any, params: Any) -> dict[str, Any]:
        """Full, checked parameters (defaults filled); BackendInputError with ``field`` otherwise."""

    def params_used(self, template: str, params: dict) -> list[dict[str, Any]]:
        """Parameters in schema order with default, unit, group and whether they differ from the default."""
        try:
            spec = self.describe(template)["parameters"]
        except BackendInputError:
            return [{"name": k, "value": v, "default": None, "unit": "", "group": "", "changed": True}
                    for k, v in params.items()]
        return [{"name": q["name"], "value": params.get(q["name"], q.get("default")), "default": q.get("default"),
                 "unit": q.get("unit", ""), "group": q.get("group", ""),
                 "changed": not same_value(params.get(q["name"], q.get("default")), q.get("default"))} for q in spec]

    # ------------------------------------------------------------------ preview and jobs
    @abc.abstractmethod
    def preview(self, template: str, params: dict[str, Any], work_dir: Path) -> dict[str, Any]:
        """Build the model without solving. Returns ``geometry`` (page geometry), ``meta`` (public
        metadata), ``offers`` (calculation dicts, the page's form) and ``model_view`` (ModelView dict).
        Raises BackendInputError (400), BackendUnavailable (503) or BackendFailure (500)."""

    @abc.abstractmethod
    def clean_options(self, offer: dict[str, Any], options: Any) -> dict[str, Any]:
        """Coerce and range-check one calculation's options; BackendInputError(field=option) otherwise."""

    @abc.abstractmethod
    def open_job(self, job_dir: Path, template: str, params: dict[str, Any], meta: dict[str, Any]) -> JobSession:
        """A session for one job (the solver may start lazily in ``build``)."""

    def compare_outputs(self, a: dict[str, Any], b: dict[str, Any], rtol: float = 0.02) -> dict[str, Any]:
        """Compare two calculation outputs (summary values and common columns); see ``compare_outputs``."""
        return compare_outputs(a, b, rtol)

    def shutdown(self) -> None:
        """Release preview resources (called at app shutdown)."""


# ============================================================================= helpers shared by backends

def same_value(a: Any, b: Any) -> bool:
    import json

    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return float(a) == float(b)
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def verdict_of_check(c: dict) -> str:
    return "PASS" if c.get("ok") is True else ("FAIL" if c.get("ok") is False else "CHECK")


def check_options(offer: dict[str, Any], opts: Any) -> dict[str, Any]:
    """Generic option check against a calculation's option schema (type, range, choices; unknown keys
    refused). Backends add cross-option rules on top."""
    if opts is not None and not isinstance(opts, dict):
        raise BackendInputError(f"options of {offer['id']} must be an object", None, None)
    opts = dict(opts or {})
    spec = {o["name"]: o for o in offer["options"]}
    unknown = [k for k in opts if k not in spec]
    if unknown:
        raise BackendInputError(f"unknown option(s) for {offer['id']}: {unknown}", f"Options: {list(spec)}.", unknown[0])
    out = {}
    for name, o in spec.items():
        v = opts.get(name, o["default"])
        t = o["type"]
        if t == "bool":
            if not isinstance(v, bool):
                raise BackendInputError(f"{offer['id']}.{name} must be true or false", None, name)
        elif t == "choice":
            if v not in o["choices"]:
                raise BackendInputError(f"{offer['id']}.{name} = {v!r} is not one of {o['choices']}",
                                        f"Use one of {o['choices']}.", name)
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                raise BackendInputError(f"{offer['id']}.{name} must be a number", f"{o['label']} in {o['unit']}.", name)
            if t == "int":
                if float(v) != int(v):
                    raise BackendInputError(f"{offer['id']}.{name} must be a whole number", None, name)
                v = int(v)
            else:
                v = float(v)
            if ("min" in o and v < o["min"]) or ("max" in o and v > o["max"]):
                raise BackendInputError(f"{offer['id']}.{name} = {v} is outside {o.get('min')} .. {o.get('max')} "
                                        f"{o['unit']}", f"{o['label']}: {o.get('min')} to {o.get('max')} {o['unit']}.", name)
        out[name] = v
    return out


def _scalar(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict) and "re" in v:
        return float(v["re"])
    return None


def _walk(prefix: str, v: Any, out: dict[str, float]) -> None:
    s = _scalar(v)
    if s is not None:
        out[prefix] = s
    elif isinstance(v, dict):
        for k, x in v.items():
            _walk(f"{prefix}.{k}" if prefix else str(k), x, out)


def compare_outputs(a: dict, b: dict, rtol: float = 0.02) -> dict[str, Any]:
    """Two calculation outputs side by side (ported from femm_agent.reporting.compare_results, without
    the FEMM-specific doubts): every numeric summary value, and every common numeric column with rows
    matched on the first column. A difference counts when |a - b| > rtol * max(|a|, |b|) (columns:
    relative to the column's peak magnitude)."""
    sa: dict[str, float] = {}
    sb: dict[str, float] = {}
    _walk("", a.get("summary") or {}, sa)
    _walk("", b.get("summary") or {}, sb)
    summ = []
    for k in sorted(set(sa) & set(sb)):
        x, y = sa[k], sb[k]
        den = max(abs(x), abs(y))
        rel = abs(x - y) / den if den else 0.0
        summ.append({"key": k, "a": x, "b": y, "diff": y - x, "rel_diff": rel, "differs": rel > rtol})
    cols = []
    ca, cb = a.get("columns") or [], b.get("columns") or []
    ra, rb = a.get("rows") or [], b.get("rows") or []
    if ca and cb and ra and rb:
        key_a = {(_scalar(r[0]) if _scalar(r[0]) is not None else r[0]): r for r in ra}
        common = [(key_a[k], r) for r in rb for k in [(_scalar(r[0]) if _scalar(r[0]) is not None else r[0])] if k in key_a]
        for name in ca[1:]:
            if name not in cb:
                continue
            ia, ib = ca.index(name), cb.index(name)
            pairs = [(_scalar(x[ia]), _scalar(y[ib])) for x, y in common]
            pairs = [(p, q) for p, q in pairs if p is not None and q is not None]
            if not pairs:
                continue
            peak = max(max(abs(p), abs(q)) for p, q in pairs) or 1.0
            mx = max(abs(p - q) for p, q in pairs)
            rms = math.sqrt(sum((p - q) ** 2 for p, q in pairs) / len(pairs))
            cols.append({"column": name, "rows_compared": len(pairs), "max_abs_diff": mx, "rms_diff": rms,
                         "max_rel_to_peak": mx / peak, "differs": mx / peak > rtol})
    nd = sum(1 for s in summ if s["differs"]) + sum(1 for c in cols if c["differs"])
    return {"rtol": rtol, "summary": summ, "columns": cols, "n_differences": nd, "same_within_rtol": nd == 0}


# ----------------------------------------------------------------------------- Output Data

# unit -> group for headline numbers whose unit says what they are; anything else lands in "other"
UNIT_GROUPS = {
    "N*m": "torque", "Nm": "torque", "N m": "torque", "N": "torque",
    "Wb": "flux_voltage", "mWb": "flux_voltage", "V": "flux_voltage", "V/krpm": "flux_voltage",
    "H": "inductance", "mH": "inductance", "uH": "inductance",
    "W": "losses", "kW": "losses", "%": "losses",
    "T": "flux_density",
    "rpm": "operating_point", "A": "operating_point", "Hz": "operating_point", "deg": "operating_point",
}


def group_of(unit: str, label: str = "") -> str:
    low = label.lower()
    if "efficiency" in low or "loss" in low:
        return "losses"
    if "thd" in low:
        return "flux_voltage"
    return UNIT_GROUPS.get(unit, "other")


def build_output_data(job_id: str, backend: str, synthetic: bool, items: list[tuple[str, dict]],
                      empty_hints: list[dict] | None = None) -> OutputData:
    """OutputData from (group id, row dict) pairs: rows with a missing or non-finite value are left out
    (absent means absent), repeated keys keep the first, groups come out in OUTPUT_GROUPS order. Every unit
    must be in ``output_rules.UNITS`` (a ValueError names the row otherwise). ``empty_hints``: the
    ``output_rules.empty_group_hints`` of the groups that got no row."""
    from .output_rules import UNITS

    rows: dict[str, list[OutputRow]] = {g: [] for g in schema.OUTPUT_GROUP_IDS}
    seen = set()
    for gid, r in items:
        v = r.get("value")
        if v is None or (isinstance(v, float) and not math.isfinite(v)):
            continue
        if isinstance(v, (list, dict, tuple)):
            continue
        key = str(r.get("key") or r.get("label"))
        if key in seen:
            continue
        seen.add(key)
        unit = str(r.get("unit") or "")
        if unit not in UNITS:
            raise ValueError(f"Output Data row {key!r}: unit {unit!r} is not in output_rules.UNITS")
        verdict = r.get("verdict") if r.get("verdict") in schema.VERDICTS else None
        note = r.get("note") or None
        formula = r.get("formula") or None
        rows[gid if gid in rows else "other"].append(OutputRow(key, str(r.get("label") or key), v, unit,
                                                               str(r.get("source") or ""), verdict,
                                                               str(note) if note else None,
                                                               str(formula) if formula else None))
    groups = tuple(OutputGroup(g, t, tuple(rows[g])) for g, t in schema.OUTPUT_GROUPS if rows[g])
    present = {g.id for g in groups}
    empty = tuple(schema.EmptyGroup(e["id"], e["title"], tuple(e.get("calculations") or ()))
                  for e in (empty_hints or []) if e["id"] not in present)
    return OutputData(job_id, backend, synthetic, groups, empty).validate()
