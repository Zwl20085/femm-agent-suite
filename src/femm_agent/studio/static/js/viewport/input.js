// Mouse, touch and keyboard input of the viewport, turned into a few calls on h (screen coordinates in CSS px
// from the stage's top left):
//   wheel           h.zoom(f, sx, sy) about the cursor
//   drag            h.pan(dx, dy); Shift+drag h.box(rect) then h.boxEnd(rect) (box zoom)
//   click           h.click(sx, sy, {add}) (Ctrl / Cmd: add to the selection); double click h.dblclick(sx, sy)
//   move / leave    h.hover(sx, sy) / h.leave()
//   two fingers     pinch zoom and pan
//   right click     h.context(sx, sy); the context-menu key or Shift+F10: h.context at the last pointer point
//   keys            arrows pan, + / - zoom, F or 0 fit, others h.key(e) (returns true when used)

const DRAG_PX = 4;

export function bindInput(hit, h) {
  const pts = new Map();          // pointerId -> {x, y}
  let drag = null, pinch = null, last = null;
  const local = (e) => { const r = hit.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };

  function onWheel(e) {
    e.preventDefault();
    const [sx, sy] = local(e);
    const d = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
    h.zoom(Math.pow(1.0015, -Math.max(-300, Math.min(300, d))), sx, sy);
  }
  function onDown(e) {
    if (e.button === 2) return;
    hit.focus({ preventScroll: true });
    const [sx, sy] = local(e);
    pts.set(e.pointerId, { x: sx, y: sy });
    try { hit.setPointerCapture(e.pointerId); } catch (err) { /* synthetic events */ }
    if (pts.size === 2) {
      const [a, b] = [...pts.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
      drag = null;
      return;
    }
    if (e.button !== 0) return;
    drag = { x0: sx, y0: sy, x: sx, y: sy, moved: false, box: e.shiftKey, add: e.ctrlKey || e.metaKey };
  }
  function onMove(e) {
    const [sx, sy] = local(e);
    last = [sx, sy];
    if (pts.has(e.pointerId)) pts.set(e.pointerId, { x: sx, y: sy });
    if (pinch && pts.size === 2) {
      const [a, b] = [...pts.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y), mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      h.pan(mx - pinch.mx, my - pinch.my);
      if (pinch.d > 0 && d > 0) h.zoom(d / pinch.d, mx, my);
      pinch = { d, mx, my };
      return;
    }
    if (drag) {
      if (!drag.moved && Math.abs(sx - drag.x0) + Math.abs(sy - drag.y0) > DRAG_PX) { drag.moved = true; hit.classList.add("dragging"); }
      if (drag.moved) {
        if (drag.box) h.box({ sx0: drag.x0, sy0: drag.y0, sx1: sx, sy1: sy });
        else h.pan(sx - drag.x, sy - drag.y);
      }
      drag.x = sx; drag.y = sy;
    }
    h.hover(sx, sy, !!drag && drag.moved);
  }
  function onUp(e) {
    pts.delete(e.pointerId);
    if (pinch) { if (pts.size < 2) pinch = null; drag = null; return; }
    const d = drag;
    drag = null;
    hit.classList.remove("dragging");
    if (!d) return;
    if (d.moved && d.box) h.boxEnd({ sx0: d.x0, sy0: d.y0, sx1: d.x, sy1: d.y });
    else if (!d.moved) h.click(d.x0, d.y0, { add: d.add });
  }
  function onCancel(e) {
    pts.delete(e.pointerId);
    pinch = null; drag = null;
    hit.classList.remove("dragging");
  }
  function onLeave() { if (!drag && !pinch) h.leave(); }
  function onDbl(e) { const [sx, sy] = local(e); h.dblclick(sx, sy); }
  function onCtx(e) {
    e.preventDefault();
    const [sx, sy] = local(e);
    last = [sx, sy];
    h.context(sx, sy, false);
  }
  function onKey(e) {
    const k = e.key;
    const W = hit.clientWidth, H = hit.clientHeight;
    if ((k === "F10" && e.shiftKey) || k === "ContextMenu") {
      const [sx, sy] = last || [W / 2, H / 2];
      h.context(sx, sy, true);
    } else if (e.ctrlKey || e.metaKey || e.altKey) {
      if (!h.key(e)) return;
    } else if (k === "+" || k === "=") h.zoom(1.25, W / 2, H / 2);
    else if (k === "-" || k === "_") h.zoom(1 / 1.25, W / 2, H / 2);
    else if (k === "f" || k === "F" || k === "0") h.fit();
    else if (k === "ArrowLeft") h.pan(0.1 * W, 0);
    else if (k === "ArrowRight") h.pan(-0.1 * W, 0);
    else if (k === "ArrowUp") h.pan(0, 0.1 * H);
    else if (k === "ArrowDown") h.pan(0, -0.1 * H);
    else if (!h.key(e)) return;
    e.preventDefault();
  }

  const on = [["wheel", onWheel, { passive: false }], ["pointerdown", onDown], ["pointermove", onMove], ["pointerup", onUp],
    ["pointercancel", onCancel], ["pointerleave", onLeave], ["dblclick", onDbl], ["contextmenu", onCtx], ["keydown", onKey]];
  for (const [t, f, o] of on) hit.addEventListener(t, f, o);
  return {
    lastPoint: () => last,
    destroy() { for (const [t, f, o] of on) hit.removeEventListener(t, f, o); },
  };
}
