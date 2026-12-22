"""Geometry tools: nodes, segments, arcs, shapes, selection and edit transforms (any physics)."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from ..sessions import Session
from ._common import ToolContext, ToolInputError, as_list, number, require_items, run_tool
from .document import output_path, save_document

EDIT_ACTION = {"nodes": 0, "segments": 1, "labels": 2, "blocks": 2, "arcs": 3, "group": 4, "groups": 4, "all": 4}   # 4: every selected entity


MODEL_EXTENSIONS = (".fem", ".fee", ".feh", ".fec")


def _pt(p: Any, what: str = "point") -> tuple[float, float]:
    if isinstance(p, dict) and "x" in p and "y" in p:
        p = (p["x"], p["y"])
    if isinstance(p, (list, tuple)) and len(p) == 2:
        return number(p[0], f"x of {what}"), number(p[1], f"y of {what}")
    raise ToolInputError(f"{what} must be [x, y], got {p!r}", "Pass points as [[x1, y1], [x2, y2], ...] in problem units.")


def _seg(seg: Any) -> tuple[float, float, float, float]:
    if isinstance(seg, (list, tuple)) and len(seg) == 2:
        (x1, y1), (x2, y2) = _pt(seg[0]), _pt(seg[1])
        return x1, y1, x2, y2
    if isinstance(seg, (list, tuple)) and len(seg) == 4:
        return tuple(number(v, "segment coordinate") for v in seg)  # type: ignore[return-value]
    raise ToolInputError(f"segment must be [[x1,y1],[x2,y2]] or [x1,y1,x2,y2], got {seg!r}",
                         "Pass segments as [[[x1, y1], [x2, y2]], ...].")


def _action(kind: str | None) -> int | None:
    if kind is None or kind == "":
        return None
    k = kind.strip().lower()
    if k not in EDIT_ACTION:
        raise ToolInputError(f"unknown entity kind {kind!r}", "Use nodes, segments, labels, arcs, group or all.")
    return EDIT_ACTION[k]


def add_segment(s: Session, x1: float, y1: float, x2: float, y2: float) -> None:
    s.pre_call("addnode", x1, y1)
    s.pre_call("addnode", x2, y2)
    s.pre_call("addsegment", x1, y1, x2, y2)


def add_arc(s: Session, x1: float, y1: float, x2: float, y2: float, angle: float, maxseg: float) -> None:
    s.pre_call("addnode", x1, y1)
    s.pre_call("addnode", x2, y2)
    s.pre_call("addarc", x1, y1, x2, y2, angle, maxseg)


def draw_circle(s: Session, cx: float, cy: float, r: float, maxseg: float = 1.0) -> list[list[float]]:
    pts = [[cx + r, cy], [cx, cy + r], [cx - r, cy], [cx, cy - r]]
    for p in pts:
        s.pre_call("addnode", *p)
    for i in range(4):
        a, b = pts[i], pts[(i + 1) % 4]
        s.pre_call("addarc", a[0], a[1], b[0], b[1], 90, maxseg)
    return pts


def polyline(s: Session, points: list, closed: bool) -> int:
    pts = [_pt(p) for p in points]
    if len(pts) < 2:
        raise ToolInputError("need at least 2 points", "Pass [[x1,y1],[x2,y2],...].")
    if closed and len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    for p in pts:
        s.pre_call("addnode", *p)
    n = 0
    for i in range(len(pts) - 1):
        s.pre_call("addsegment", *pts[i], *pts[i + 1])
        n += 1
    if closed and len(pts) > 2:
        s.pre_call("addsegment", *pts[-1], *pts[0])
        n += 1
    return n


def summarize_file(path: str | Path) -> dict[str, Any]:
    """Counts and property names from a saved .fem/.fee/.feh/.fec (light parser, header lines only)."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    out: dict[str, Any] = {}
    for key, label in (("NumPoints", "nodes"), ("NumSegments", "segments"), ("NumArcSegments", "arcs"),
                       ("NumHoles", "holes"), ("NumBlockLabels", "block_labels")):
        m = re.search(r"^\s*\[" + key + r"\]\s*=\s*(\d+)", text, re.M | re.I)
        if m:
            out[label] = int(m.group(1))

    def names(begin: str, end: str, key: str) -> list[str]:
        res = []
        for blk in re.findall(r"<" + begin + r">(.*?)<" + end + r">", text, re.S | re.I):
            m = re.search(r"<" + key + r">\s*=\s*\"([^\"]*)\"", blk, re.I)
            if m:
                res.append(m.group(1))
        return res

    out["boundaries"] = names("BeginBdry", "EndBdry", "BdryName")
    out["materials"] = names("BeginBlock", "EndBlock", "BlockName")
    out["circuits"] = names("BeginCircuit", "EndCircuit", "CircuitName")
    out["conductors"] = names("BeginConductor", "EndConductor", "ConductorName")
    out["point_props"] = names("BeginPoint", "EndPoint", "PointName")
    return out


def register(mcp, ctx: ToolContext) -> None:
    @mcp.tool()
    def femm_add_nodes(points: Annotated[list[list[float]], Field(description="Node coordinates [[x, y], ...], problem units.")], session: str = "main") -> dict:
        """Add nodes at [[x, y], ...] (problem units; axi: x is r >= 0). Existing nodes at the same
        place are reused by FEMM. Usually you want femm_draw_polygon / femm_add_segments instead."""
        def run(s: Session):
            pts = [_pt(p) for p in require_items(points, "points", "[[0, 0], [10, 0]]")]   # all checked before any
            for p in pts:
                s.pre_call("addnode", *p)
            return {"added": len(pts)}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_add_segments(segments: list[list[Any]], session: str = "main") -> dict:
        """Add straight segments in problem units (axisymmetric: x is r >= 0). `segments` is
        [[[x1,y1],[x2,y2]], ...] or [[x1,y1,x2,y2], ...]. Missing end nodes are created. Segments that cross are
        split by FEMM at the intersection. Segments only bound regions: add a block label inside each closed
        region afterwards (femm_add_block_label). Example: femm_add_segments([[0,0,10,0],[10,0,10,5]])."""
        def run(s: Session):
            segs = [_seg(g) for g in require_items(segments, "segments", "[[0, 0, 10, 0]]")]
            for g in segs:
                add_segment(s, *g)
            return {"added": len(segs)}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_add_arcs(arcs: list[list[float]], session: str = "main") -> dict:
        """Add arcs [[x1, y1, x2, y2, angle_deg, maxseg_deg], ...]: from (x1,y1) counter-clockwise to
        (x2,y2) sweeping `angle_deg` (0 < angle <= 180); maxseg_deg is the arc discretisation
        (1 deg fine, 5-10 coarse; air gaps want <= 1). End nodes are created as needed."""
        def run(s: Session):
            todo = []
            for a in require_items(arcs, "arcs", "[[1, 0, 0, 1, 90, 1]]"):
                if len(a) == 5:
                    a = list(a) + [1.0]
                if len(a) != 6:
                    raise ToolInputError(f"arc must be [x1,y1,x2,y2,angle,maxseg], got {a!r}", "Six numbers per arc.")
                todo.append([*(number(v, "arc coordinate") for v in a[:4]), number(a[4], "arc angle_deg", gt=0, le=180),
                             number(a[5], "arc maxseg_deg", gt=0)])
            for a in todo:
                add_arc(s, *a)
            return {"added": len(todo)}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_draw_rectangle(x1: float, y1: float, x2: float, y2: float, session: str = "main") -> dict:
        """Axis-aligned rectangle in problem units with opposite corners (x1,y1), (x2,y2): creates 4 nodes and 4
        segments (existing nodes are reused; corner order does not matter). It creates no block label: add one
        inside with femm_add_block_label. Axisymmetric: x is r and must be >= 0.
        Example: femm_draw_rectangle(0, 0, 20, 5)."""
        def run(s: Session):
            s.pre_call("drawrectangle", x1, y1, x2, y2)
            return {"corners": [[x1, y1], [x2, y2]], "centre": [(x1 + x2) / 2, (y1 + y2) / 2]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_draw_circle(cx: float, cy: float, r: float, maxseg: float = 1.0, session: str = "main") -> dict:
        """Full circle of radius r around (cx, cy) as four 90-degree arcs (nodes at 0/90/180/270 deg).
        maxseg = arc discretisation in degrees. For a half circle in axi models, use femm_add_arcs."""
        def run(s: Session):
            if r <= 0:
                raise ToolInputError("radius must be > 0", "Pass r > 0 in problem units.")
            for v, what in ((cx, "cx"), (cy, "cy"), (r, "r")):
                number(v, what)
            number(maxseg, "maxseg", gt=0, le=90)
            return {"nodes": draw_circle(s, cx, cy, r, maxseg), "label_hint": [cx, cy]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_draw_polygon(points: Annotated[list[list[float]], Field(description="Vertices [[x, y], ...], problem units.")], closed: bool = True, session: str = "main") -> dict:
        """Polygon through [[x, y], ...]: nodes + segments, closed back to the first point by default.
        Returns the vertex centroid (a block-label candidate only if the polygon is convex)."""
        def run(s: Session):
            n = polyline(s, points, closed)
            pts = [_pt(p) for p in points]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            return {"segments": n, "closed": closed, "vertex_centroid": [cx, cy]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_draw_polyline(points: list[list[float]], session: str = "main") -> dict:
        """Open chain of straight segments through `points` [[x, y], ...] (problem units, at least 2 points). The
        last point is not joined to the first. Same as femm_draw_polygon(closed=False); use femm_draw_polygon for
        a closed outline. Add a block label inside any closed region you form. Example:
        femm_draw_polyline([[0,0],[5,0],[5,3]])."""
        return run_tool(ctx, session, lambda s: {"segments": polyline(s, points, False)}, need="document")

    @mcp.tool()
    def femm_select(kind: str, points: list[list[float]] | None = None, rectangle: list[float] | None = None,
                    circle: list[float] | None = None, group: int | None = None, entities: str = "all",
                    clear_first: bool = True, session: str = "main") -> dict:
        """Select objects for the next edit (femm_set_group, femm_delete_selected, femm_move_selected ...). `kind`:
        nodes | segments | arcs | labels (nearest object to each of `points` [[x,y]]); group (needs `group`);
        rectangle (`rectangle`=[x1,y1,x2,y2]); circle (`circle`=[cx,cy,R]). `entities` for rectangle/circle:
        nodes|segments|labels|arcs|all. `clear_first` (default True) clears the previous selection; False adds
        to it. Returns {kind, picked: [...]}: one entry per point pick (the selected object's coordinates);
        group / rectangle / circle give an empty `picked`, so verify the effect another way (femm_file_summary)."""
        def run(s: Session):
            k = kind.strip().lower()
            picks: list[Any] = []
            fn = {"nodes": "selectnode", "node": "selectnode", "segments": "selectsegment", "segment": "selectsegment",
                  "arcs": "selectarcsegment", "arc": "selectarcsegment", "labels": "selectlabel",
                  "label": "selectlabel", "blocks": "selectlabel"}.get(k)
            def clear() -> None:             # only once the arguments are known to be good
                if clear_first:
                    s.pre_call("clearselected")

            if fn:
                pts = [_pt(p) for p in require_items(points, "points", "[[5, 0]]")]
                clear()
                for p in pts:
                    picks.append(s.pre_call(fn, *p))
            elif k == "group":
                if group is None:
                    raise ToolInputError("kind=group needs group=<n>", "Pass group=<integer>.")
                clear()
                s.pre_call("selectgroup", int(group))
            elif k in ("rectangle", "circle"):
                mode = _action(entities)
                if mode is None:
                    mode = 4
                if k == "rectangle":
                    if not rectangle or len(rectangle) != 4:
                        raise ToolInputError("rectangle must be [x1, y1, x2, y2]", "Pass rectangle=[x1, y1, x2, y2].")
                    box = [number(v, "rectangle coordinate") for v in rectangle]
                    clear()
                    s.pre_call("selectrectangle", *box, mode)
                else:
                    if not circle or len(circle) != 3:
                        raise ToolInputError("circle must be [cx, cy, R]", "Pass circle=[cx, cy, R].")
                    ring = [number(circle[0], "cx"), number(circle[1], "cy"), number(circle[2], "R", gt=0)]
                    clear()
                    s.pre_call("selectcircle", *ring, mode)
            else:
                raise ToolInputError(f"unknown selection kind {kind!r}",
                                     "Use nodes, segments, arcs, labels, group, rectangle or circle.")
            return {"kind": k, "picked": picks}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_clear_selected(session: str = "main") -> dict:
        """Deselect everything in the pre-processor. Edit tools that act on a selection (femm_move_selected,
        femm_set_group, femm_delete_selected ...) use the current selection. femm_select clears first by default,
        so call this only to abandon a selection. Needs an open document. The post-processor block selection is
        separate (femm_block_integral manages its own)."""
        return run_tool(ctx, session, lambda s: s.pre_call("clearselected"), need="document")

    @mcp.tool()
    def femm_delete_selected(kind: str = "all", session: str = "main") -> dict:
        """Delete the current selection (made with femm_select). `kind`: all | nodes | segments | arcs | labels
        (default all). Deleting nodes also deletes the segments and arcs attached to them. Not undoable except by
        re-opening the saved file, so check what femm_select picked first. Example:
        femm_select(kind="rectangle", rectangle=[0,0,5,5]); femm_delete_selected(kind="segments")."""
        def run(s: Session):
            cmd = {"all": "deleteselected", "nodes": "deleteselectednodes", "segments": "deleteselectedsegments",
                   "arcs": "deleteselectedarcsegments", "labels": "deleteselectedlabels"}.get(kind)
            if cmd is None:
                raise ToolInputError(f"unknown kind {kind!r}", "Use all, nodes, segments, arcs or labels.")
            s.pre_call(cmd)
            return {"deleted": kind}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_move_selected(dx: float = 0.0, dy: float = 0.0, rotate_deg: float | None = None,
                           about: list[float] | None = None, entities: str | None = None, session: str = "main") -> dict:
        """Move the selection: translate by (dx, dy), or rotate by `rotate_deg` (counter-clockwise)
        about `about`=[x, y] (default origin). entities: nodes|segments|labels|arcs|all restricts
        what moves; pass 'all' (= 'group') to move everything selected."""
        def run(s: Session):
            ea = _action(entities)
            extra = [ea] if ea is not None else []
            if rotate_deg is not None:
                bx, by = _pt(about) if about else (0.0, 0.0)
                s.pre_call("moverotate", bx, by, rotate_deg, *extra)
                return {"rotated_deg": rotate_deg, "about": [bx, by]}
            s.pre_call("movetranslate", dx, dy, *extra)
            return {"translated": [dx, dy]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_copy_selected(dx: float = 0.0, dy: float = 0.0, rotate_deg: float | None = None,
                           about: list[float] | None = None, copies: int = 1, entities: str | None = None,
                           session: str = "main") -> dict:
        """Copy the selection `copies` times, each shifted by a further (dx, dy) or rotated by a
        further `rotate_deg` about `about` (default origin). Typical: one slot drawn, then
        femm_select(kind='group') + femm_copy_selected(rotate_deg=360/Q, copies=Q-1, entities='group')."""
        def run(s: Session):
            ea = _action(entities)
            extra = [ea] if ea is not None else []
            if copies < 1:
                raise ToolInputError(f"copies must be >= 1, got {copies}",
                                     "copies counts the new objects: for Q slots in total pass copies=Q-1.")
            if rotate_deg is not None:
                bx, by = _pt(about) if about else (0.0, 0.0)
                s.pre_call("copyrotate", bx, by, rotate_deg, int(copies), *extra)
                return {"rotated_deg": rotate_deg, "copies": copies}
            s.pre_call("copytranslate", dx, dy, int(copies), *extra)
            return {"translated": [dx, dy], "copies": copies}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_mirror_selected(x1: float, y1: float, x2: float, y2: float, entities: str | None = None,
                             session: str = "main") -> dict:
        """Mirror-copy the selection about the line through (x1,y1)-(x2,y2) (problem units). The original stays, so
        the selection is duplicated, not moved. `entities` (nodes | segments | labels | arcs | all, default all)
        restricts what is mirrored. Use it to complete a symmetric model from half. Example:
        femm_mirror_selected(0, -1, 0, 1) mirrors about the y axis."""
        def run(s: Session):
            ea = _action(entities)
            if (x1, y1) == (x2, y2):
                raise ToolInputError("the mirror line needs two different points",
                                     "Pass e.g. (0, -1) and (0, 1) to mirror about the y axis.")
            s.pre_call("mirror", x1, y1, x2, y2, *([ea] if ea is not None else []))
            return {"mirror_line": [[x1, y1], [x2, y2]]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_scale_selected(factor: float, about: list[float] | None = None, entities: str | None = None,
                            session: str = "main") -> dict:
        """Scale the selection by `factor` (> 0, dimensionless) about `about`=[x, y] (problem units, default the
        origin). Uniform scaling only. It changes geometry only: problem depth, turns and currents stay, so
        fields and results change. `entities` optionally restricts the object kind. Example:
        femm_scale_selected(2.0, about=[0, 0]) doubles every selected dimension."""
        def run(s: Session):
            number(factor, "factor", gt=0)
            bx, by = _pt(about) if about else (0.0, 0.0)
            ea = _action(entities)
            s.pre_call("scale", bx, by, factor, *([ea] if ea is not None else []))
            return {"factor": factor, "about": [bx, by]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_set_group(group: int, session: str = "main") -> dict:
        """Put the current selection into group number `group` (integer; 0 = no group). Groups move or rotate parts
        (femm_move_selected, experiments' rotor/force groups), and feed femm_block_integral(group=[...]) and
        femm_field_stats(region="group:N"). A block's group is that of its label (femm_set_block_prop group=).
        Typical: femm_select(kind="circle", circle=[0,0,R], entities="all"); femm_set_group(1)."""
        def run(s: Session):
            s.pre_call("setgroup", int(group))
            return {"group": group}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_import_dxf(path: Annotated[str, Field(description="DXF file to read.")], tolerance: float | None = None, session: str = "main") -> dict:
        """Import a DXF drawing into the current model (xi_readdxf). `tolerance` merges nodes closer
        than this (problem units); leave None for FEMM's default. Check the result with
        femm_geometry_summary, then add block labels."""
        def run(s: Session):
            p = Path(path)
            if not p.is_absolute():
                p = s.work_dir / p
            if not p.is_file():
                raise ToolInputError(f"DXF not found: {p}", "Pass an existing .dxf path.")
            args: list[Any] = [p.resolve().as_posix()]
            if tolerance is not None:
                args.append(float(tolerance))
            s.pre_call("readdxf", *args)
            return {"imported": args[0]}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_export_dxf(path: str, session: str = "main") -> dict:
        """Write the current geometry (nodes, segments, arcs; not labels or properties) to a DXF file (xi_savedxf).
        `path`: absolute, or relative to the session work dir. Needs an open document. Units follow the problem
        units. `exists` false = nothing was written. For a model you can reopen use femm_save instead."""
        def run(s: Session):
            out = output_path(s, path)
            if out.suffix.lower() != ".dxf":
                keep = out.stem if out.suffix.lower() in MODEL_EXTENSIONS else out.name
                out = out.with_name(keep + ".dxf")
            out.parent.mkdir(parents=True, exist_ok=True)
            p = out.resolve().as_posix()
            s.pre_call("savedxf", p)
            return {"saved": p, "exists": Path(p).is_file()}
        return run_tool(ctx, session, run, need="document")

    @mcp.tool()
    def femm_geometry_summary(session: str = "main") -> dict:
        """Counts of nodes, segments, arcs, block labels and the defined materials, boundaries,
        circuits/conductors, plus the bounding box. FEMM 5 has no pre-processor count getters, so
        this saves the model (to its current path, or <work_dir>/model.<ext>) and reads the counts
        from the saved file. Use it to sanity-check a model before meshing."""
        def run(s: Session):
            path = save_document(s)
            out = summarize_file(path)
            out["file"] = path
            try:
                bb = s.pre_call("getboundingbox")
                if isinstance(bb, list) and len(bb) == 4:
                    out["bounding_box"] = {"x_min": bb[0], "x_max": bb[1], "y_min": bb[2], "y_max": bb[3]}
                    out["size"] = [bb[1] - bb[0], bb[3] - bb[2]]
                    out["diagonal"] = math.hypot(bb[1] - bb[0], bb[3] - bb[2])
            except Exception:
                pass
            return out
        return run_tool(ctx, session, run, need="document")
