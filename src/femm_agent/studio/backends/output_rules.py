"""From a calculation's summary (nested dicts and lists) to Output Data rows, by explicit rules (pure).

Nothing is dropped silently. :func:`flatten` turns a summary into ``(key, value)`` leaves (``a.b``,
``a[0]``, ``a[0].order``); every leaf with a value is either

* a row, by the first :class:`Row` rule whose pattern matches the whole key (group, label, unit, a
  display factor and a note), or
* consumed by a :class:`Skip` rule that says why it is not a row of its own (a file path on this
  machine, a value used in another row's label), or
* a row in the ``other`` group with the raw key as its label and NO unit (the unit of an unmapped key is
  not guessed); :func:`map_summary` reports those keys so a test can list them.

A leaf whose value is ``None`` is absent and gives no row.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

# every unit an Output Data row may carry ("" = dimensionless or text)
UNITS = frozenset({"", "%", "A", "A/mm^2", "V", "V/(rad/s)", "Wb", "H", "mH", "ohm", "W", "kW", "J", "N*m", "N",
                   "T", "Hz", "rpm", "deg", "s", "mm", "mm^2", "in", "m"})


@dataclass(frozen=True)
class Row:
    group: str
    label: str
    unit: str = ""
    factor: float = 1.0
    note: str | None = None
    graded: bool = True        # carries the calculation's verdict (False for inputs, counts and text)


@dataclass(frozen=True)
class Skip:
    reason: str


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, bool, int, float))


def flatten(v: Any, prefix: str = "") -> list[tuple[str, Any]]:
    """Leaves of a nested summary: dict keys joined with '.', list items as [i]; a list of strings is one leaf
    (its items joined with '; ')."""
    out: list[tuple[str, Any]] = []
    if isinstance(v, dict):
        for k, x in v.items():
            out.extend(flatten(x, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(v, (list, tuple)) and v and all(isinstance(x, str) for x in v):
        out.append((prefix, "; ".join(v)))            # a list of names or notes is one text row
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            out.extend(flatten(x, f"{prefix}[{i}]"))
    else:
        out.append((prefix, v))
    return out


def _sibling(key: str, name: str) -> str:
    return re.sub(r"[^.\[\]]+$", name, key)


def _label(template: str, m: re.Match, key: str, leaves: dict[str, Any]) -> str:
    def sib(mm: re.Match) -> str:
        v = leaves.get(_sibling(key, mm.group(1)))
        return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
    s = re.sub(r"\{sib:([A-Za-z0-9_]+)\}", sib, template)
    return s.format(*m.groups())


@dataclass(frozen=True)
class Mapped:
    items: list[tuple[str, dict[str, Any]]]   # (group, row dict) for base.build_output_data
    other: list[str]                           # keys with no rule (landed in "other")
    skipped: dict[str, str]                    # key -> reason
    absent: list[str]                          # keys whose value is None


def map_summary(calc_id: str, summary: Any, rules: Iterable[tuple[str, Row | Skip]], verdict: str | None,
                prefix: str = "", label_suffix: str = "") -> Mapped:
    """Rows of one calculation summary. ``rules``: (regex over the flattened key, Row or Skip), first match
    wins. Every row: key ``<calc>.<prefix><leaf key>``, source ``calculation:<calc>``."""
    compiled = [(re.compile(p + r"\Z"), r) for p, r in rules]
    leaves = flatten(summary or {})
    lookup = dict(leaves)
    items, other, skipped, absent = [], [], {}, []
    for key, v in leaves:
        if v is None:
            absent.append(key)
            continue
        rule, m = None, None
        for rx, r in compiled:
            m = rx.match(key)
            if m:
                rule = r
                break
        if isinstance(rule, Skip):
            skipped[key] = rule.reason
            continue
        row = {"key": f"{calc_id}.{prefix}{key}", "source": f"calculation:{calc_id}"}
        if isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isfinite(float(v)):
            absent.append(key)
            continue
        if rule is None:
            other.append(key)
            row.update({"label": f"{calc_id}: {key}{label_suffix}", "value": v, "unit": "",
                        "note": "summary key without an Output Data rule: shown as reported, unit not stated"})
            items.append(("other", row))
            continue
        val = v
        if isinstance(v, (int, float)) and not isinstance(v, bool) and rule.factor != 1.0:
            val = float(v) * rule.factor
        note = rule.note
        if rule.factor != 1.0:
            note = ((note + "; ") if note else "") + f"summary value {key} x {rule.factor:g}"
        row.update({"label": _label(rule.label, m, key, lookup) + label_suffix, "value": val, "unit": rule.unit,
                    "note": note, "verdict": verdict if rule.graded and isinstance(v, (int, float))
                    and not isinstance(v, bool) else None})
        items.append((rule.group, row))
    return Mapped(items, other, skipped, absent)


def rule_groups(rules: Iterable[tuple[str, Row | Skip]]) -> set[str]:
    """Groups a calculation's rules can fill (for the empty-group hints)."""
    return {r.group for _, r in rules if isinstance(r, Row) and r.group != "other"}


def empty_group_hints(present: set[str], offered: list[dict], calc_groups: dict[str, set[str]],
                      ran: set[str], groups: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    """[{id, title, calculations [{id, title}]}] for every group without rows: the offered calculations that
    were not run in this job and whose rules fill that group (empty list: no calculation would)."""
    out = []
    for gid, title in groups:
        if gid in present or gid == "other":
            continue
        calcs = [{"id": o["id"], "title": o.get("title") or o["id"]} for o in offered
                 if o["id"] not in ran and gid in calc_groups.get(o["id"], set())]
        out.append({"id": gid, "title": title, "calculations": calcs})
    return out
