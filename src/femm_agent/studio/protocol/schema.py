"""The JSON side of the FEMM Studio protocol: frozen dataclasses with ``to_dict`` / ``from_dict`` /
``validate`` for everything a backend hands the GUI.

Pure (standard library only). Every ``from_dict`` validates and raises :class:`SchemaError` with the
path of the first bad value; ``to_dict`` returns plain JSON-ready dicts. Keys a reader does not know are
ignored by ``from_dict`` (a newer minor version may add optional keys); a missing required key or a
wrong type is an error. ``SCHEMA_VERSION`` is ``"MAJOR.MINOR"``: a reader accepts its own major version.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, fields
from typing import Any, Mapping

SCHEMA_VERSION = "1.2"
# 1.1 (compatible with 1.0): OutputRow.note / formula, the row source vocabulary (OUTPUT_SOURCE), a derived row
# carries its formula, OutputData.empty_groups, ProgressEvent.units
# 1.2 (compatible with 1.1): ModelView.air_gap / JobResult.air_gap (AirGap), the table bundle's meta.text_columns
# (protocol.fields.text_columns)

VERDICTS = ("PASS", "CHECK", "FAIL", "INFO")
MATERIAL_CLASSES = ("steel", "magnet", "copper", "air", "nomesh", "unassigned")
POLARITIES = ("out", "in", "side")
PROBLEM_TYPES = ("planar", "axisymmetric")
OPTION_TYPES = ("int", "float", "bool", "choice")
EVENT_TYPES = ("queued", "stage", "progress", "health", "experiment_done", "experiment_error", "log", "done")
JOB_STATES = ("queued", "running", "done", "failed", "cancelled")
# Output Data groups in the order a motor designer reads them
OUTPUT_GROUPS: tuple[tuple[str, str], ...] = (
    ("operating_point", "Operating point / drive"),
    ("torque", "Torque"),
    ("flux_voltage", "Flux linkage and voltages"),
    ("inductance", "Inductances"),
    ("losses", "Losses and efficiency"),
    ("flux_density", "Flux densities"),
    ("winding", "Winding"),
    ("materials", "Materials"),
    ("mesh_solver", "Mesh and solver"),
    ("other", "Other"),
)
OUTPUT_GROUP_IDS = tuple(g for g, _ in OUTPUT_GROUPS)
# where an Output Data row comes from (schema 1.1): the base solve, a calculation, an analytic estimate, the
# model / template metadata, the mesh, or a value derived from other rows (then ``formula`` is required)
OUTPUT_SOURCE = re.compile(r"^(solve|model|mesh|estimate|derived|calculation:[A-Za-z0-9_]{1,64})$")


class SchemaError(ValueError):
    """A protocol object that breaks the schema. ``tool_input``: reported without a traceback."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


def schema_compatible(version: str) -> bool:
    """True when ``version`` ("MAJOR.MINOR") has this reader's major version."""
    try:
        major, minor = version.split(".")
        return int(major) == int(SCHEMA_VERSION.split(".")[0]) and int(minor) >= 0
    except (AttributeError, ValueError):
        return False


# ============================================================================= checks

def _fail(path: str, msg: str) -> SchemaError:
    return SchemaError(f"{path}: {msg}")


def _obj(d: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(d, Mapping):
        raise _fail(path, f"must be an object, got {type(d).__name__}")
    return d


def _str(v: Any, path: str, optional: bool = False, choices: tuple[str, ...] | None = None) -> str | None:
    if v is None and optional:
        return None
    if not isinstance(v, str):
        raise _fail(path, f"must be a string, got {type(v).__name__}")
    if choices is not None and v not in choices:
        raise _fail(path, f"{v!r} is not one of {list(choices)}")
    return v


def _num(v: Any, path: str, optional: bool = False) -> float | None:
    if v is None and optional:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise _fail(path, f"must be a finite number, got {v!r}")
    return float(v)


def _int(v: Any, path: str, optional: bool = False, lo: int | None = None) -> int | None:
    if v is None and optional:
        return None
    if isinstance(v, bool) or not isinstance(v, int):
        raise _fail(path, f"must be an integer, got {v!r}")
    if lo is not None and v < lo:
        raise _fail(path, f"must be >= {lo}, got {v}")
    return v


def _bool(v: Any, path: str) -> bool:
    if not isinstance(v, bool):
        raise _fail(path, f"must be true or false, got {v!r}")
    return v


def _list(v: Any, path: str) -> list:
    if not isinstance(v, (list, tuple)):
        raise _fail(path, f"must be a list, got {type(v).__name__}")
    return list(v)


def _scalar(v: Any, path: str) -> Any:
    """A JSON scalar: finite number, string, bool or null."""
    if v is None or isinstance(v, (str, bool)):
        return v
    _num(v, path)
    return v                      # integers stay integers (slots, poles, choices)


def _jsonish(v: Any, path: str) -> Any:
    """Any JSON value with finite numbers."""
    if isinstance(v, Mapping):
        return {str(k): _jsonish(x, f"{path}.{k}") for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonish(x, f"{path}[{i}]") for i, x in enumerate(v)]
    if isinstance(v, float) and not math.isfinite(v):
        raise _fail(path, "must be finite (use null for a missing number)")
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    raise _fail(path, f"is not JSON ({type(v).__name__})")


def _pts(v: Any, path: str) -> tuple[tuple[float, float], ...]:
    out = []
    for i, p in enumerate(_list(v, path)):
        p = _list(p, f"{path}[{i}]")
        if len(p) != 2:
            raise _fail(f"{path}[{i}]", "a point is [x, y]")
        out.append((_num(p[0], f"{path}[{i}][0]"), _num(p[1], f"{path}[{i}][1]")))
    return tuple(out)


class _Base:
    """to_dict / validate shared by the dataclasses below."""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in fields(self):          # type: ignore[arg-type]
            key = f.metadata.get("key", f.name)
            v = getattr(self, f.name)
            if f.metadata.get("merge"):
                out.update(v)
                continue
            if v is None and f.metadata.get("omit_none"):
                continue                # absent means absent: the key is left out, not sent as null
            out[key] = _plain(v)
        return out

    def validate(self) -> "_Base":
        """Re-check this object by a round trip through its dict form; returns self."""
        type(self).from_dict(self.to_dict())       # type: ignore[attr-defined]
        return self


def _plain(v: Any) -> Any:
    if isinstance(v, _Base):
        return v.to_dict()
    if isinstance(v, tuple):
        return [_plain(x) for x in v]
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, Mapping):
        return {k: _plain(x) for k, x in v.items()}
    return v


# ============================================================================= model view

@dataclass(frozen=True)
class Quantity(_Base):
    """One named number (or text) with its unit: an operating-point value, a material property."""
    key: str
    label: str
    value: Any
    unit: str = ""

    @classmethod
    def from_dict(cls, d: Any, path: str = "quantity") -> "Quantity":
        d = _obj(d, path)
        return cls(_str(d.get("key"), f"{path}.key"), _str(d.get("label"), f"{path}.label"),
                   _scalar(d.get("value"), f"{path}.value"), _str(d.get("unit", ""), f"{path}.unit"))


@dataclass(frozen=True)
class Face(_Base):
    """A filled region of the drawing: a closed polygon (CCW) and what fills it."""
    pts: tuple[tuple[float, float], ...]
    cls: str | None = field(default=None, metadata={"key": "class"})
    label: int | None = None
    area: float = 0.0
    material: str | None = None
    circuit: str | None = None
    polarity: str | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "face") -> "Face":
        d = _obj(d, path)
        pts = _pts(d.get("pts"), f"{path}.pts")
        if len(pts) < 3:
            raise _fail(f"{path}.pts", "a face needs at least 3 points")
        return cls(pts, _str(d.get("class"), f"{path}.class", True, MATERIAL_CLASSES),
                   _int(d.get("label"), f"{path}.label", True, 0), _num(d.get("area", 0.0), f"{path}.area"),
                   _str(d.get("material"), f"{path}.material", True), _str(d.get("circuit"), f"{path}.circuit", True),
                   _str(d.get("polarity"), f"{path}.polarity", True, POLARITIES))


@dataclass(frozen=True)
class Label(_Base):
    """A block label: the point that gives a region its material, circuit and magnetisation."""
    index: int
    x: float
    y: float
    material: str | None
    cls: str = field(default="unassigned", metadata={"key": "class"})
    group: int = 0
    circuit: str | None = None
    turns: float | None = None
    direction: float | None = None
    polarity: str | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "label") -> "Label":
        d = _obj(d, path)
        return cls(_int(d.get("index"), f"{path}.index", lo=0), _num(d.get("x"), f"{path}.x"),
                   _num(d.get("y"), f"{path}.y"), _str(d.get("material"), f"{path}.material", True),
                   _str(d.get("class", "unassigned"), f"{path}.class", choices=MATERIAL_CLASSES),
                   _int(d.get("group", 0) or 0, f"{path}.group"), _str(d.get("circuit"), f"{path}.circuit", True),
                   _num(d.get("turns"), f"{path}.turns", True), _num(d.get("direction"), f"{path}.direction", True),
                   _str(d.get("polarity"), f"{path}.polarity", True, POLARITIES))


@dataclass(frozen=True)
class BoundaryLine(_Base):
    pts: tuple[tuple[float, float], ...]
    boundary: str | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "boundary") -> "BoundaryLine":
        d = _obj(d, path)
        pts = _pts(d.get("pts"), f"{path}.pts")
        if len(pts) < 2:
            raise _fail(f"{path}.pts", "a boundary polyline needs at least 2 points")
        return cls(pts, _str(d.get("boundary"), f"{path}.boundary", True))


@dataclass(frozen=True)
class Geometry(_Base):
    units: str
    problem_type: str
    faces: tuple[Face, ...]
    labels: tuple[Label, ...]
    boundaries: tuple[BoundaryLine, ...] = ()
    bbox: dict[str, float] | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "geometry") -> "Geometry":
        d = _obj(d, path)
        labels = tuple(Label.from_dict(x, f"{path}.labels[{i}]") for i, x in enumerate(_list(d.get("labels"), f"{path}.labels")))
        faces = tuple(Face.from_dict(x, f"{path}.faces[{i}]") for i, x in enumerate(_list(d.get("faces"), f"{path}.faces")))
        for i, f in enumerate(faces):
            if f.label is not None and f.label >= len(labels):
                raise _fail(f"{path}.faces[{i}].label", f"{f.label} is not a label index (0..{len(labels) - 1})")
        bb = d.get("bbox")
        if bb is not None:
            bb = _obj(bb, f"{path}.bbox")
            bb = {k: _num(bb.get(k), f"{path}.bbox.{k}") for k in ("xmin", "xmax", "ymin", "ymax")}
        return cls(_str(d.get("units"), f"{path}.units"),
                   _str(d.get("problem_type"), f"{path}.problem_type", choices=PROBLEM_TYPES), faces, labels,
                   tuple(BoundaryLine.from_dict(x, f"{path}.boundaries[{i}]")
                         for i, x in enumerate(_list(d.get("boundaries", []), f"{path}.boundaries"))), bb)


@dataclass(frozen=True)
class Material(_Base):
    name: str
    cls: str = field(metadata={"key": "class"})
    properties: tuple[Quantity, ...] = ()

    @classmethod
    def from_dict(cls, d: Any, path: str = "material") -> "Material":
        d = _obj(d, path)
        return cls(_str(d.get("name"), f"{path}.name"),
                   _str(d.get("class"), f"{path}.class", choices=MATERIAL_CLASSES),
                   tuple(Quantity.from_dict(x, f"{path}.properties[{i}]")
                         for i, x in enumerate(_list(d.get("properties", []), f"{path}.properties"))))


@dataclass(frozen=True)
class Circuit(_Base):
    """An excitation circuit: its current, phase, total turns and the labels it drives."""
    name: str
    kind: str = "series"
    current_A: float | None = None
    phase: str | None = None
    turns: float | None = None
    labels: tuple[int, ...] = ()

    @classmethod
    def from_dict(cls, d: Any, path: str = "circuit") -> "Circuit":
        d = _obj(d, path)
        return cls(_str(d.get("name"), f"{path}.name"), _str(d.get("kind", "series"), f"{path}.kind"),
                   _num(d.get("current_A"), f"{path}.current_A", True), _str(d.get("phase"), f"{path}.phase", True),
                   _num(d.get("turns"), f"{path}.turns", True),
                   tuple(_int(x, f"{path}.labels[{i}]", lo=0) for i, x in enumerate(_list(d.get("labels", []), f"{path}.labels"))))


@dataclass(frozen=True)
class Excitations(_Base):
    circuits: tuple[Circuit, ...] = ()
    phases: tuple[str, ...] = ()
    winding: tuple[Quantity, ...] = ()

    @classmethod
    def from_dict(cls, d: Any, path: str = "excitations") -> "Excitations":
        d = _obj(d, path)
        return cls(tuple(Circuit.from_dict(x, f"{path}.circuits[{i}]") for i, x in enumerate(_list(d.get("circuits", []), f"{path}.circuits"))),
                   tuple(_str(x, f"{path}.phases[{i}]") for i, x in enumerate(_list(d.get("phases", []), f"{path}.phases"))),
                   tuple(Quantity.from_dict(x, f"{path}.winding[{i}]") for i, x in enumerate(_list(d.get("winding", []), f"{path}.winding"))))


@dataclass(frozen=True)
class CalcOption(_Base):
    """One option of a calculation: type, default, unit, range or choices. ``extra`` keeps further keys
    a backend's page logic uses (e.g. ``min_rule``, ``labels``)."""
    name: str
    label: str
    type: str
    default: Any
    unit: str = "-"
    min: float | None = None
    max: float | None = None
    choices: tuple[Any, ...] | None = None
    hint: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, metadata={"merge": True})

    _KNOWN = ("name", "label", "type", "default", "unit", "min", "max", "choices", "hint")

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "label": self.label, "type": self.type, "default": self.default,
                             "unit": self.unit}
        for k in ("min", "max", "hint"):
            if getattr(self, k) is not None:
                d[k] = getattr(self, k)
        if self.choices is not None:
            d["choices"] = list(self.choices)
        d.update(_plain(self.extra))
        return d

    @classmethod
    def from_dict(cls, d: Any, path: str = "option") -> "CalcOption":
        d = _obj(d, path)
        t = _str(d.get("type"), f"{path}.type", choices=OPTION_TYPES)
        default = d.get("default")
        choices = None
        if t == "bool":
            _bool(default, f"{path}.default")
        elif t == "choice":
            choices = tuple(_scalar(c, f"{path}.choices[{i}]") for i, c in enumerate(_list(d.get("choices"), f"{path}.choices")))
            if default not in choices:
                raise _fail(f"{path}.default", f"{default!r} is not one of the choices")
        else:
            _num(default, f"{path}.default")
        lo, hi = _num(d.get("min"), f"{path}.min", True), _num(d.get("max"), f"{path}.max", True)
        if lo is not None and hi is not None and lo > hi:
            raise _fail(path, f"min {lo} > max {hi}")
        extra = {k: _jsonish(v, f"{path}.{k}") for k, v in d.items() if k not in cls._KNOWN}
        return cls(_str(d.get("name"), f"{path}.name"), _str(d.get("label"), f"{path}.label"), t, default,
                   _str(d.get("unit", "-"), f"{path}.unit"), lo, hi, choices, _str(d.get("hint"), f"{path}.hint", True),
                   extra)


@dataclass(frozen=True)
class Calculation(_Base):
    """A calculation the backend can run on the model, with its option schema and live-chart spec."""
    id: str
    title: str
    description: str = ""
    default: bool = False
    options: tuple[CalcOption, ...] = ()
    chart: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "calculation") -> "Calculation":
        d = _obj(d, path)
        chart = d.get("chart")
        return cls(_str(d.get("id"), f"{path}.id"), _str(d.get("title"), f"{path}.title"),
                   _str(d.get("description", ""), f"{path}.description"), _bool(d.get("default", False), f"{path}.default"),
                   tuple(CalcOption.from_dict(x, f"{path}.options[{i}]") for i, x in enumerate(_list(d.get("options", []), f"{path}.options"))),
                   None if chart is None else _jsonish(_obj(chart, f"{path}.chart"), f"{path}.chart"))


@dataclass(frozen=True)
class AirGap(_Base):
    """The air gap of a rotating machine (schema 1.2): the radii about the origin that bound it, ``inner`` <
    ``outer``, and ``probe``, the radius a gap probe defaults to (inside the gap), all in ``unit``, which is the
    geometry's length unit. ``source`` says where the backend took them from. Only sent when the backend knows
    them; a model without an air gap (or one the backend cannot locate) has none."""
    unit: str
    inner: float
    outer: float
    probe: float
    source: str = ""

    @classmethod
    def from_dict(cls, d: Any, path: str = "air_gap") -> "AirGap":
        d = _obj(d, path)
        inner, outer = _num(d.get("inner"), f"{path}.inner"), _num(d.get("outer"), f"{path}.outer")
        probe = _num(d.get("probe"), f"{path}.probe")
        if not 0 < inner < outer:
            raise _fail(path, f"needs 0 < inner < outer, got inner {inner}, outer {outer}")
        if not inner <= probe <= outer:
            raise _fail(f"{path}.probe", f"{probe} is not inside the gap ({inner} .. {outer})")
        return cls(_str(d.get("unit"), f"{path}.unit"), inner, outer, probe, _str(d.get("source", ""), f"{path}.source"))


def _air_gap(d: Mapping[str, Any], path: str, units: str | None) -> AirGap | None:
    if d.get("air_gap") is None:
        return None
    gap = AirGap.from_dict(d["air_gap"], f"{path}.air_gap")
    if units is not None and gap.unit != units:
        raise _fail(f"{path}.air_gap.unit", f"{gap.unit!r} must be the geometry's length unit {units!r}")
    return gap


@dataclass(frozen=True)
class ModelView(_Base):
    """Everything the GUI shows about a model before it is solved."""
    backend: str
    synthetic: bool
    template: str
    params: dict[str, Any]
    geometry: Geometry
    materials: tuple[Material, ...] = ()
    excitations: Excitations = field(default_factory=Excitations)
    operating_point: tuple[Quantity, ...] = ()
    calculations: tuple[Calculation, ...] = ()
    meta: dict[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION
    air_gap: AirGap | None = field(default=None, metadata={"omit_none": True})

    @classmethod
    def from_dict(cls, d: Any, path: str = "model_view") -> "ModelView":
        d = _obj(d, path)
        sv = _str(d.get("schema_version"), f"{path}.schema_version")
        if not schema_compatible(sv):
            raise _fail(f"{path}.schema_version", f"{sv!r} is not compatible with {SCHEMA_VERSION}")
        calcs = tuple(Calculation.from_dict(x, f"{path}.calculations[{i}]")
                      for i, x in enumerate(_list(d.get("calculations", []), f"{path}.calculations")))
        ids = [c.id for c in calcs]
        if len(set(ids)) != len(ids):
            raise _fail(f"{path}.calculations", f"repeated id in {ids}")
        geom = Geometry.from_dict(d.get("geometry"), f"{path}.geometry")
        return cls(_str(d.get("backend"), f"{path}.backend"), _bool(d.get("synthetic"), f"{path}.synthetic"),
                   _str(d.get("template"), f"{path}.template"), _jsonish(_obj(d.get("params"), f"{path}.params"), f"{path}.params"),
                   geom,
                   tuple(Material.from_dict(x, f"{path}.materials[{i}]") for i, x in enumerate(_list(d.get("materials", []), f"{path}.materials"))),
                   Excitations.from_dict(d.get("excitations", {}), f"{path}.excitations"),
                   tuple(Quantity.from_dict(x, f"{path}.operating_point[{i}]")
                         for i, x in enumerate(_list(d.get("operating_point", []), f"{path}.operating_point"))),
                   calcs, _jsonish(_obj(d.get("meta", {}), f"{path}.meta"), f"{path}.meta"),
                   tuple(_str(x, f"{path}.notes[{i}]") for i, x in enumerate(_list(d.get("notes", []), f"{path}.notes"))),
                   sv, _air_gap(d, path, geom.units))


# ============================================================================= field set, tables

@dataclass(frozen=True)
class Block(_Base):
    """One entry of a field bundle's block table: what element block index ``index`` is made of."""
    index: int
    material: str | None
    cls: str = field(default="unassigned", metadata={"key": "class"})
    circuit: str | None = None
    group: int = 0
    turns: float | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "block") -> "Block":
        d = _obj(d, path)
        return cls(_int(d.get("index"), f"{path}.index", lo=0), _str(d.get("material"), f"{path}.material", True),
                   _str(d.get("class", "unassigned"), f"{path}.class", choices=MATERIAL_CLASSES),
                   _str(d.get("circuit"), f"{path}.circuit", True), _int(d.get("group", 0) or 0, f"{path}.group"),
                   _num(d.get("turns"), f"{path}.turns", True))


FIELD_ARRAYS = {   # name -> (dtype, trailing shape, required)
    "nodes": ("float32", (2,), True),
    "triangles": ("uint32", (3,), True),
    "A": ("float32", (), False),
    "B": ("float32", (2,), True),
    "block": ("int32", (), True),
}


@dataclass(frozen=True)
class FieldSetMeta(_Base):
    """The ``meta`` of a field bundle (kind ``field``). ``absent`` names each optional array that is
    not in the bundle with the reason (absent means not computed, never zero-filled)."""
    length_unit: str
    problem_type: str
    n_nodes: int
    n_elements: int
    blocks: tuple[Block, ...]
    B_max_T: float
    B_p99_T: float
    source: str
    synthetic: bool
    depth: float | None = None
    depth_unit: str = ""
    frequency_Hz: float = 0.0
    field_part: str = "real"
    absent: dict[str, str] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, d: Any, path: str = "field_meta") -> "FieldSetMeta":
        d = _obj(d, path)
        absent = _obj(d.get("absent", {}), f"{path}.absent")
        return cls(_str(d.get("length_unit"), f"{path}.length_unit"),
                   _str(d.get("problem_type"), f"{path}.problem_type", choices=PROBLEM_TYPES),
                   _int(d.get("n_nodes"), f"{path}.n_nodes", lo=0), _int(d.get("n_elements"), f"{path}.n_elements", lo=0),
                   tuple(Block.from_dict(x, f"{path}.blocks[{i}]") for i, x in enumerate(_list(d.get("blocks"), f"{path}.blocks"))),
                   _num(d.get("B_max_T"), f"{path}.B_max_T"), _num(d.get("B_p99_T"), f"{path}.B_p99_T"),
                   _str(d.get("source"), f"{path}.source"), _bool(d.get("synthetic"), f"{path}.synthetic"),
                   _num(d.get("depth"), f"{path}.depth", True), _str(d.get("depth_unit", ""), f"{path}.depth_unit"),
                   _num(d.get("frequency_Hz", 0.0), f"{path}.frequency_Hz"),
                   _str(d.get("field_part", "real"), f"{path}.field_part", choices=("real", "imag", "magnitude")),
                   {str(k): _str(v, f"{path}.absent.{k}") for k, v in absent.items()},
                   tuple(_str(x, f"{path}.notes[{i}]") for i, x in enumerate(_list(d.get("notes", []), f"{path}.notes"))))


@dataclass(frozen=True)
class Column(_Base):
    name: str
    unit: str = ""
    quantity: str = ""

    @classmethod
    def from_dict(cls, d: Any, path: str = "column") -> "Column":
        d = _obj(d, path)
        return cls(_str(d.get("name"), f"{path}.name"), _str(d.get("unit", ""), f"{path}.unit"),
                   _str(d.get("quantity", ""), f"{path}.quantity"))


@dataclass(frozen=True)
class Table(_Base):
    """A calculation table. In JSON it may be decimated (``decimated``); the bundle has every row."""
    name: str
    title: str
    columns: tuple[Column, ...]
    rows: tuple[tuple[float | None, ...], ...]
    n_rows_total: int
    decimated: bool = False

    @classmethod
    def from_dict(cls, d: Any, path: str = "table") -> "Table":
        d = _obj(d, path)
        cols = tuple(Column.from_dict(x, f"{path}.columns[{i}]") for i, x in enumerate(_list(d.get("columns"), f"{path}.columns")))
        rows = []
        for i, r in enumerate(_list(d.get("rows"), f"{path}.rows")):
            r = _list(r, f"{path}.rows[{i}]")
            if len(r) != len(cols):
                raise _fail(f"{path}.rows[{i}]", f"{len(r)} cells for {len(cols)} columns")
            rows.append(tuple(_num(x, f"{path}.rows[{i}][{j}]", True) for j, x in enumerate(r)))
        n = _int(d.get("n_rows_total"), f"{path}.n_rows_total", lo=0)
        if n < len(rows):
            raise _fail(f"{path}.n_rows_total", f"{n} is less than the {len(rows)} rows given")
        return cls(_str(d.get("name"), f"{path}.name"), _str(d.get("title"), f"{path}.title"), cols, tuple(rows), n,
                   _bool(d.get("decimated", False), f"{path}.decimated"))


# ============================================================================= output data

def _minor(version: str) -> int:
    return int(version.split(".")[1])


@dataclass(frozen=True)
class OutputRow(_Base):
    """One number (or fact) the backend produced, with unit, source and verdict where one exists.
    ``note``: how it was obtained or what it assumes; ``formula``: how a derived value was computed
    (required when ``source`` is ``derived``, schema 1.1)."""
    key: str
    label: str
    value: Any
    unit: str = ""
    source: str = ""
    verdict: str | None = None
    note: str | None = None
    formula: str | None = None

    @classmethod
    def from_dict(cls, d: Any, path: str = "row", version: str = SCHEMA_VERSION) -> "OutputRow":
        d = _obj(d, path)
        v = _scalar(d.get("value"), f"{path}.value")
        if v is None:
            raise _fail(f"{path}.value", "absent values are left out of OutputData, not sent as null")
        src = _str(d.get("source", ""), f"{path}.source")
        formula = _str(d.get("formula"), f"{path}.formula", True)
        if _minor(version) >= 1:
            if not OUTPUT_SOURCE.match(src):
                raise _fail(f"{path}.source", f"{src!r} is not solve, model, mesh, estimate, derived or calculation:<id>")
            if src == "derived" and not formula:
                raise _fail(f"{path}.formula", "a derived row states its formula")
        return cls(_str(d.get("key"), f"{path}.key"), _str(d.get("label"), f"{path}.label"), v,
                   _str(d.get("unit", ""), f"{path}.unit"), src,
                   _str(d.get("verdict"), f"{path}.verdict", True, VERDICTS), _str(d.get("note"), f"{path}.note", True),
                   formula)


@dataclass(frozen=True)
class OutputGroup(_Base):
    id: str
    title: str
    rows: tuple[OutputRow, ...]

    @classmethod
    def from_dict(cls, d: Any, path: str = "group", version: str = SCHEMA_VERSION) -> "OutputGroup":
        d = _obj(d, path)
        return cls(_str(d.get("id"), f"{path}.id", choices=OUTPUT_GROUP_IDS), _str(d.get("title"), f"{path}.title"),
                   tuple(OutputRow.from_dict(x, f"{path}.rows[{i}]", version)
                         for i, x in enumerate(_list(d.get("rows"), f"{path}.rows"))))


@dataclass(frozen=True)
class EmptyGroup(_Base):
    """A group with no rows in this job, and the offered calculations that would fill it (schema 1.1)."""
    id: str
    title: str
    calculations: tuple[dict[str, str], ...] = ()

    @classmethod
    def from_dict(cls, d: Any, path: str = "empty_group") -> "EmptyGroup":
        d = _obj(d, path)
        calcs = []
        for i, c in enumerate(_list(d.get("calculations", []), f"{path}.calculations")):
            c = _obj(c, f"{path}.calculations[{i}]")
            calcs.append({"id": _str(c.get("id"), f"{path}.calculations[{i}].id"),
                          "title": _str(c.get("title"), f"{path}.calculations[{i}].title")})
        return cls(_str(d.get("id"), f"{path}.id", choices=OUTPUT_GROUP_IDS), _str(d.get("title"), f"{path}.title"),
                   tuple(calcs))


@dataclass(frozen=True)
class OutputData(_Base):
    """Output Data of a job: groups in ``OUTPUT_GROUPS`` order, each row a produced number;
    ``empty_groups`` the groups without rows, each with the calculations that would fill it."""
    job: str
    backend: str
    synthetic: bool
    groups: tuple[OutputGroup, ...]
    empty_groups: tuple[EmptyGroup, ...] = ()
    schema_version: str = SCHEMA_VERSION

    @classmethod
    def from_dict(cls, d: Any, path: str = "output_data") -> "OutputData":
        d = _obj(d, path)
        sv = _str(d.get("schema_version"), f"{path}.schema_version")
        if not schema_compatible(sv):
            raise _fail(f"{path}.schema_version", f"{sv!r} is not compatible with {SCHEMA_VERSION}")
        groups = tuple(OutputGroup.from_dict(x, f"{path}.groups[{i}]", sv)
                       for i, x in enumerate(_list(d.get("groups"), f"{path}.groups")))
        order = [OUTPUT_GROUP_IDS.index(g.id) for g in groups]
        if order != sorted(set(order)):
            raise _fail(f"{path}.groups", "groups must be unique and in OUTPUT_GROUPS order")
        empty = tuple(EmptyGroup.from_dict(x, f"{path}.empty_groups[{i}]")
                      for i, x in enumerate(_list(d.get("empty_groups", []), f"{path}.empty_groups")))
        both = {g.id for g in groups} & {e.id for e in empty}
        if both:
            raise _fail(f"{path}.empty_groups", f"{sorted(both)} have rows")
        return cls(_str(d.get("job"), f"{path}.job"), _str(d.get("backend"), f"{path}.backend"),
                   _bool(d.get("synthetic"), f"{path}.synthetic"), groups, empty, sv)

    def row(self, key: str) -> OutputRow | None:
        for g in self.groups:
            for r in g.rows:
                if r.key == key:
                    return r
        return None


# ============================================================================= events and results

@dataclass(frozen=True)
class ProgressEvent(_Base):
    """One server-sent event of a job. ``extra`` keeps the event-specific fields (values, summary, ...)."""
    type: str
    seq: int
    t: float
    stage: str | None = None
    label: str | None = None
    index: int | None = None
    count: int | None = None
    step: int | None = None
    total: int | None = None
    offer: str | None = None
    message: str | None = None
    state: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, metadata={"merge": True})

    _KNOWN = ("type", "seq", "t", "stage", "label", "index", "count", "step", "total", "offer", "message", "state")

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"type": self.type, "seq": self.seq, "t": self.t}
        for k in self._KNOWN[3:]:
            if getattr(self, k) is not None:
                d[k] = getattr(self, k)
        d.update(_plain(self.extra))
        return d

    @classmethod
    def from_dict(cls, d: Any, path: str = "event") -> "ProgressEvent":
        d = _obj(d, path)
        typ = _str(d.get("type"), f"{path}.type", choices=EVENT_TYPES)
        if typ == "done":
            _str(d.get("state"), f"{path}.state", choices=JOB_STATES)
        if typ == "progress":
            _str(d.get("offer"), f"{path}.offer")
        if typ == "stage":
            _str(d.get("stage"), f"{path}.stage")
        if "units" in d:          # schema 1.1: {value key: unit} for the event's values ("" = no unit)
            for k, u in _obj(d["units"], f"{path}.units").items():
                _str(u, f"{path}.units.{k}")
        extra = {k: _jsonish(v, f"{path}.{k}") for k, v in d.items() if k not in cls._KNOWN}
        return cls(typ, _int(d.get("seq"), f"{path}.seq", lo=0), _num(d.get("t"), f"{path}.t"),
                   _str(d.get("stage"), f"{path}.stage", True), _str(d.get("label"), f"{path}.label", True),
                   _int(d.get("index"), f"{path}.index", True, 0), _int(d.get("count"), f"{path}.count", True, 0),
                   _int(d.get("step"), f"{path}.step", True), _int(d.get("total"), f"{path}.total", True),
                   _str(d.get("offer"), f"{path}.offer", True), _str(d.get("message"), f"{path}.message", True),
                   _str(d.get("state"), f"{path}.state", True, JOB_STATES), extra)


@dataclass(frozen=True)
class FileRef(_Base):
    path: str
    bytes: int
    kind: str

    @classmethod
    def from_dict(cls, d: Any, path: str = "file") -> "FileRef":
        d = _obj(d, path)
        p = _str(d.get("path"), f"{path}.path")
        if p.startswith(("/", "\\")) or ".." in p.split("/") or "\\" in p or ":" in p:
            raise _fail(f"{path}.path", f"{p!r} must be a relative path inside the job folder")
        return cls(p, _int(d.get("bytes"), f"{path}.bytes", lo=0), _str(d.get("kind"), f"{path}.kind"))


@dataclass(frozen=True)
class JobResult(_Base):
    """The result of a job (``GET /api/jobs/<id>`` -> ``result``). The fields below are the protocol;
    ``extra`` carries the page-specific detail (experiments, health, snippet, ...)."""
    job: str
    backend: str
    synthetic: bool
    template: str
    state: str
    verdict: str
    headline: tuple[dict[str, Any], ...]
    files: tuple[FileRef, ...]
    errors: dict[str, Any]
    field_bundle: str | None = None
    tables: dict[str, dict[str, Any]] = field(default_factory=dict)
    output_data: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, metadata={"merge": True})
    schema_version: str = SCHEMA_VERSION
    air_gap: AirGap | None = field(default=None, metadata={"omit_none": True})   # 1.2: the gap of the job's model

    _KNOWN = ("job", "backend", "synthetic", "template", "state", "verdict", "headline", "files", "errors",
              "field_bundle", "tables", "output_data", "schema_version", "air_gap")

    @classmethod
    def from_dict(cls, d: Any, path: str = "result") -> "JobResult":
        d = _obj(d, path)
        sv = _str(d.get("schema_version"), f"{path}.schema_version")
        if not schema_compatible(sv):
            raise _fail(f"{path}.schema_version", f"{sv!r} is not compatible with {SCHEMA_VERSION}")
        heads = []
        for i, h in enumerate(_list(d.get("headline"), f"{path}.headline")):
            h = _obj(h, f"{path}.headline[{i}]")
            _str(h.get("label"), f"{path}.headline[{i}].label")
            _num(h.get("value"), f"{path}.headline[{i}].value")
            _str(h.get("unit", ""), f"{path}.headline[{i}].unit")
            _str(h.get("verdict"), f"{path}.headline[{i}].verdict", True, VERDICTS)
            heads.append(_jsonish(h, f"{path}.headline[{i}]"))
        tables = {}
        for k, v in _obj(d.get("tables", {}), f"{path}.tables").items():
            v = _obj(v, f"{path}.tables.{k}")
            _str(v.get("path"), f"{path}.tables.{k}.path")
            _int(v.get("rows"), f"{path}.tables.{k}.rows", lo=0)
            _int(v.get("cols"), f"{path}.tables.{k}.cols", lo=0)
            tables[str(k)] = _jsonish(v, f"{path}.tables.{k}")
        extra = {k: _jsonish(v, f"{path}.{k}") for k, v in d.items() if k not in cls._KNOWN}
        return cls(_str(d.get("job"), f"{path}.job"), _str(d.get("backend"), f"{path}.backend"),
                   _bool(d.get("synthetic"), f"{path}.synthetic"), _str(d.get("template"), f"{path}.template"),
                   _str(d.get("state"), f"{path}.state", choices=JOB_STATES),
                   _str(d.get("verdict"), f"{path}.verdict", choices=VERDICTS), tuple(heads),
                   tuple(FileRef.from_dict(x, f"{path}.files[{i}]") for i, x in enumerate(_list(d.get("files"), f"{path}.files"))),
                   _jsonish(_obj(d.get("errors"), f"{path}.errors"), f"{path}.errors"),
                   _str(d.get("field_bundle"), f"{path}.field_bundle", True), tables,
                   _str(d.get("output_data"), f"{path}.output_data", True), extra, sv, _air_gap(d, path, None))
