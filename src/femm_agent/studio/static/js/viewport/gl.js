// WebGL2 field layer. The bundle's typed arrays go to the GPU as they are, as data textures (nodes RG32F, A R32F,
// triangles RGB32UI, element B RG32F, element -> region R32I): no vertex buffer and no conversion of the mesh in
// JS. One draw of 3 m vertices; the vertex shader reads its triangle with texelFetch (element = vertex / 3).
//   colour     the quantity (|B|, Bx, By, Br, Bt; element B flat, or nodal-averaged B smooth) through a colour-map
//              lookup texture, optionally the difference to a compare field on the same mesh;
//   flux lines contours of the nodal A interpolated per fragment, width constant on screen (fwidth);
//   mesh       triangle edges from barycentric coordinates, constant on screen, faded out where elements are
//              smaller than about 4 device pixels;
//   regions    a per-region RGBA texture: tint colour and state (hidden, selected, dimmed);
//   threshold  elements above a |B| level hatched on screen.
// Shader sources are JS strings (no inline script: the CSP is unchanged).

const VS = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D; precision highp isampler2D;
uniform usampler2D u_tri; uniform sampler2D u_node, u_A, u_B, u_nB, u_B2, u_nB2, u_fstate; uniform isampler2D u_face;
uniform int u_W; uniform vec4 u_mat; uniform vec4 u_c; uniform bool u_diff, u_hasA;
out vec2 v_pos; out float v_A; out vec3 v_bary; flat out vec2 v_Bf; out vec2 v_Bs; flat out vec4 v_face;
ivec2 at(int i) { return ivec2(i % u_W, i / u_W); }
void main() {
  int e = gl_VertexID / 3, c = gl_VertexID - 3 * e;
  uvec3 t = texelFetch(u_tri, at(e), 0).xyz;
  int n = int(c == 0 ? t.x : (c == 1 ? t.y : t.z));
  vec2 p = texelFetch(u_node, at(n), 0).xy;
  v_pos = p;
  v_A = u_hasA ? texelFetch(u_A, at(n), 0).r : 0.0;
  v_bary = vec3(c == 0 ? 1.0 : 0.0, c == 1 ? 1.0 : 0.0, c == 2 ? 1.0 : 0.0);
  vec2 b = texelFetch(u_B, at(e), 0).xy, nb = texelFetch(u_nB, at(n), 0).xy;
  if (u_diff) { b -= texelFetch(u_B2, at(e), 0).xy; nb -= texelFetch(u_nB2, at(n), 0).xy; }
  v_Bf = b; v_Bs = nb;
  int f = texelFetch(u_face, at(e), 0).r;
  v_face = f >= 0 ? texelFetch(u_fstate, at(f), 0) : vec4(0.0);
  // centre subtracted in two parts (hi + lo) so deep zoom keeps float32 precision
  vec2 d = (p - u_c.xy) - u_c.zw;
  gl_Position = vec4(d * u_mat.xy, 0.0, 1.0);
}`;

const FS = `#version 300 es
precision highp float; precision highp int;
uniform sampler2D u_lut; uniform vec2 u_range; uniform int u_qty; uniform bool u_smooth;
uniform float u_fieldA, u_tint, u_dpr, u_thr, u_lstep, u_loff, u_lw, u_mw, u_ma;
uniform bool u_lines, u_mesh; uniform vec3 u_bg, u_lcol, u_mcol, u_sel, u_hatch;
in vec2 v_pos; in float v_A; in vec3 v_bary; flat in vec2 v_Bf; in vec2 v_Bs; flat in vec4 v_face;
out vec4 o;
float quantity(vec2 b, vec2 p) {
  if (u_qty == 1) return b.x;
  if (u_qty == 2) return b.y;
  float r = length(p);
  if (u_qty == 3) return r > 0.0 ? dot(b, p) / r : 0.0;
  if (u_qty == 4) return r > 0.0 ? (b.y * p.x - b.x * p.y) / r : 0.0;
  return length(b);
}
void main() {
  float st = floor(v_face.a * 255.0 + 0.5);          // 0 normal, 1 hidden, 2 selected, 3 dimmed
  if (st == 1.0) discard;
  vec2 b = u_smooth ? v_Bs : v_Bf;
  float t = clamp((quantity(b, v_pos) - u_range.x) / (u_range.y - u_range.x), 0.0, 1.0);
  vec3 c = mix(u_bg, texture(u_lut, vec2(t * (255.0 / 256.0) + 0.5 / 256.0, 0.5)).rgb, u_fieldA);
  c = mix(c, v_face.rgb, u_tint);
  if (u_thr > 0.0 && length(b) > u_thr && mod(gl_FragCoord.x + gl_FragCoord.y, 7.0 * u_dpr) < 2.2 * u_dpr) c = mix(c, u_hatch, 0.9);
  if (st == 2.0) c = mix(c, u_sel, 0.38);
  if (st == 3.0) c = mix(c, u_bg, 0.7);
  if (u_mesh) {
    vec3 d = fwidth(v_bary);
    vec3 a3 = smoothstep(d * (u_mw - 0.5), d * (u_mw + 0.5), v_bary);
    // fade the mesh out where elements are smaller than about 4 device pixels (it would only grey the field)
    float dense = 1.0 - smoothstep(0.12, 0.3, max(max(d.x, d.y), d.z));
    c = mix(c, u_mcol, (1.0 - min(min(a3.x, a3.y), a3.z)) * u_ma * dense);
  }
  if (u_lines) {
    float s = (v_A - u_loff) / u_lstep;
    float w = fwidth(s);
    if (w > 0.0) {
      float px = abs(fract(s + 0.5) - 0.5) / w;      // distance to the nearest level, device pixels
      c = mix(c, u_lcol, 1.0 - smoothstep(0.5 * u_lw - 0.6, 0.5 * u_lw + 0.6, px));
    }
  }
  o = vec4(c, 1.0);
}`;

function compile(gl, type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("shader: " + gl.getShaderInfoLog(s));
  return s;
}

/** A renderer on the canvas, or {error} when WebGL2 is not available. onRestored(): the browser gave the GPU context
 *  back after losing it (driver reset, sleep, too many contexts); the caller uploads its field again. */
export function createRenderer(canvas, onRestored) {
  let gl = null;
  try { gl = canvas.getContext("webgl2", { antialias: false, premultipliedAlpha: true, preserveDrawingBuffer: false }); } catch (e) { gl = null; }
  if (!gl) return { error: "WebGL2 is not available in this browser, so the field cannot be drawn. The class, material and winding views still work." };
  let prog, vao;
  const U = {};
  function setup() {
    prog = gl.createProgram();
    gl.attachShader(prog, compile(gl, gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, compile(gl, gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error("link: " + gl.getProgramInfoLog(prog));
    const n = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const u = gl.getActiveUniform(prog, i); U[u.name] = gl.getUniformLocation(prog, u.name); }
    vao = gl.createVertexArray();
  }
  try { setup(); } catch (e) {
    return { error: "WebGL2 shaders failed to build (" + e.message + "); the field cannot be drawn." };
  }
  const W = Math.min(2048, gl.getParameter(gl.MAX_TEXTURE_SIZE));
  const maxTexels = W * gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const T = {};               // name -> {tex, unit}
  const UNITS = { tri: 0, node: 1, A: 2, B: 3, nB: 4, B2: 5, nB2: 6, face: 7, fstate: 8, lut: 9 };
  let m = 0, hasA = false;
  const onLost = (e) => e.preventDefault();        // without it the browser never restores the context
  const onBack = () => {
    for (const k of Object.keys(T)) delete T[k];   // the old objects died with the context
    m = 0;
    setup();
    if (onRestored) onRestored();
  };
  canvas.addEventListener("webglcontextlost", onLost);
  canvas.addEventListener("webglcontextrestored", onBack);

  /** Upload count items of `comps` components from a typed array to texture `name` (rows of W, no copy). */
  function upload(name, ifmt, fmt, type, data, comps, count) {
    if (count > maxTexels) throw new Error(`${count} items exceed the GPU texture limit (${maxTexels})`);
    if (T[name]) gl.deleteTexture(T[name]);
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + UNITS[name]);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    const rows = Math.max(1, Math.ceil(count / W));
    gl.texStorage2D(gl.TEXTURE_2D, 1, ifmt, W, rows);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    const full = Math.floor(count / W), rem = count - full * W;
    if (full) gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, W, full, fmt, type, data.subarray(0, full * W * comps));
    if (rem) gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, full, rem, 1, fmt, type, data.subarray(full * W * comps, count * comps));
    T[name] = tex;
  }
  const f2 = (name, data, count) => upload(name, gl.RG32F, gl.RG, gl.FLOAT, data, 2, count);

  return {
    W,
    /** The shown field: F (fieldmath shape), faceMap Int32Array [m]. */
    setField(F, faceMap) {
      m = F.m;
      upload("tri", gl.RGB32UI, gl.RGB_INTEGER, gl.UNSIGNED_INT, F.tris, 3, F.m);
      f2("node", F.nodes, F.n);
      hasA = !!F.A;
      upload("A", gl.R32F, gl.RED, gl.FLOAT, F.A || new Float32Array(1), 1, F.A ? F.n : 1);
      f2("B", F.B, F.m);
      f2("nB", new Float32Array(2), 1);
      this.setCompare(null, null, 0);
      this.setFaceMap(faceMap);
    },
    setFaceMap(faceMap) { upload("face", gl.R32I, gl.RED_INTEGER, gl.INT, faceMap, 1, faceMap.length); },
    /** Nodal B of the shown field for smoothed shading. */
    setNodalB(nb, nNodes) { f2("nB", nb, nNodes); },
    /** Element B (and nodal B) of the compare field on the same mesh; null clears. */
    setCompare(B2, nB2, nNodes) {
      f2("B2", B2 || new Float32Array(2), B2 ? m : 1);
      f2("nB2", nB2 || new Float32Array(2), nB2 ? nNodes : 1);
    },
    /** Region colours and states: RGBA bytes [faces * 4] (alpha = state 0..3). */
    setFaceStates(bytes) {
      upload("fstate", gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, bytes, 4, Math.max(1, bytes.length / 4));
    },
    setLut(bytes) {
      if (T.lut) gl.deleteTexture(T.lut);
      const tex = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + UNITS.lut);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, bytes.length / 4, 1);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, bytes.length / 4, 1, gl.RGBA, gl.UNSIGNED_BYTE, bytes);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      T.lut = tex;
    },
    hasField: () => m > 0,
    /** Draw; p: {mat [4], c [4] (centre hi/lo), pxW, pxH, dpr, qty, range, fieldA, tint, smooth, diff, thr, lines, mesh, colours}. */
    draw(p) {
      gl.viewport(0, 0, p.pxW, p.pxH);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (!m || !T.lut || !T.fstate) return;
      gl.useProgram(prog);
      gl.bindVertexArray(vao);
      for (const [name, unit] of Object.entries(UNITS)) {
        if (!T[name] || !U["u_" + name]) continue;
        gl.activeTexture(gl.TEXTURE0 + unit);
        gl.bindTexture(gl.TEXTURE_2D, T[name]);
        gl.uniform1i(U["u_" + name], unit);
      }
      const set = (k, fn, ...v) => { if (U[k]) gl[fn](U[k], ...v); };
      set("u_W", "uniform1i", W);
      set("u_mat", "uniform4fv", p.mat);
      set("u_c", "uniform4fv", p.c);
      set("u_diff", "uniform1i", p.diff && T.B2 ? 1 : 0);
      set("u_hasA", "uniform1i", hasA ? 1 : 0);
      set("u_qty", "uniform1i", p.qty);
      set("u_smooth", "uniform1i", p.smooth ? 1 : 0);
      set("u_range", "uniform2f", p.range.lo, p.range.hi);
      set("u_fieldA", "uniform1f", p.fieldA);
      set("u_tint", "uniform1f", p.tint);
      set("u_dpr", "uniform1f", p.dpr);
      set("u_thr", "uniform1f", p.thr > 0 ? p.thr : -1);
      set("u_lines", "uniform1i", p.lines && hasA ? 1 : 0);
      set("u_lstep", "uniform1f", p.lines ? p.lines.step : 1);
      set("u_loff", "uniform1f", p.lines ? p.lines.offset : 0);
      set("u_lw", "uniform1f", 1.3 * p.dpr);
      set("u_mesh", "uniform1i", p.mesh > 0 ? 1 : 0);
      set("u_mw", "uniform1f", 0.6 * p.dpr);
      set("u_ma", "uniform1f", p.mesh);
      for (const k of ["bg", "lcol", "mcol", "sel", "hatch"]) set("u_" + k, "uniform3fv", p.colours[k]);
      gl.drawArrays(gl.TRIANGLES, 0, 3 * m);
    },
    finish() { gl.finish(); },
    lost: () => gl.isContextLost(),
    destroy() {
      canvas.removeEventListener("webglcontextlost", onLost);
      canvas.removeEventListener("webglcontextrestored", onBack);
      for (const t of Object.values(T)) gl.deleteTexture(t);
      gl.deleteProgram(prog);
      gl.deleteVertexArray(vao);
      const ext = gl.getExtension("WEBGL_lose_context");
      if (ext) ext.loseContext();
    },
  };
}
