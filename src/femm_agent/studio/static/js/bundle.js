// Decoder of the FEMM Studio binary array bundle (.hpb), the browser side of
// src/femm_agent/studio/protocol/bundle.py. Same rules as the Python reader: it validates the preamble, the
// JSON header and the canonical layout before it makes a single view, and returns typed-array views
// straight on the given ArrayBuffer (no copy, no per-value parsing). Layout: docs/dev/studio-protocol.md.

export const MAGIC = "HPBNDL";
export const FORMAT_VERSION = 1;
export const PREAMBLE_BYTES = 12;
export const ALIGN = 8;
export const MAX_HEADER_BYTES = 1 << 20;
export const MAX_ARRAYS = 256;
export const MAX_NDIM = 4;
export const SCHEMA_MAJOR = 1;

const TYPES = {
  float32: Float32Array, float64: Float64Array,
  int8: Int8Array, uint8: Uint8Array,
  int16: Int16Array, uint16: Uint16Array,
  int32: Int32Array, uint32: Uint32Array,
};
const HEADER_KEYS = ["arrays", "data_bytes", "kind", "meta", "schema_version"];
const ARRAY_KEYS = ["dtype", "name", "nbytes", "offset", "quantity", "shape", "unit"];
const NAME_RE = /^[A-Za-z_][A-Za-z0-9_.]{0,63}$/;
const KIND_RE = /^[a-z][a-z0-9_]{0,31}$/;

export class BundleError extends Error {
  constructor(message) { super(message); this.name = "BundleError"; }
}

function align(n) { return Math.ceil(n / ALIGN) * ALIGN; }

function sameKeys(obj, keys) {
  const k = Object.keys(obj).sort();
  return k.length === keys.length && k.every((x, i) => x === keys[i]);
}

function isInt(v, lo = 0) { return Number.isSafeInteger(v) && v >= lo; }

function allZero(bytes, from, to) {
  for (let i = from; i < to; i++) if (bytes[i] !== 0) return false;
  return true;
}

function schemaCompatible(v) {
  const m = typeof v === "string" ? /^(\d+)\.(\d+)$/.exec(v) : null;
  return m !== null && Number(m[1]) === SCHEMA_MAJOR;
}

function parseHeaderText(text) {
  const out = JSON.parse(text);
  // JSON.parse keeps the last of repeated keys; refuse them like the Python reader does. Scan the text
  // with a stack of key sets: a string followed by ':' is a key, braces open and close objects, other
  // strings are skipped whole (so braces inside them do not count). Keys are compared as written.
  const stack = [];
  const re = /"((?:[^"\\]|\\.)*)"\s*:|[{}]|"(?:[^"\\]|\\.)*"/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m[0] === "{") stack.push(new Set());
    else if (m[0] === "}") stack.pop();
    else if (m[1] !== undefined && stack.length) {
      const top = stack[stack.length - 1];
      if (top.has(m[1])) throw new BundleError(`bundle header repeats the key "${m[1]}"`);
      top.add(m[1]);
    }
  }
  return out;
}

/**
 * Decode a bundle held in an ArrayBuffer.
 * @param {ArrayBuffer} buffer the whole .hpb file (e.g. from fetch(...).arrayBuffer())
 * @returns {{schemaVersion: string, kind: string, meta: object, dataStart: number,
 *            arrays: Object<string, {data: TypedArray, dtype: string, shape: number[], unit: string, quantity: string}>}}
 */
export function decodeBundle(buffer) {
  if (!(buffer instanceof ArrayBuffer)) throw new BundleError("decodeBundle needs an ArrayBuffer");
  const size = buffer.byteLength;
  if (size < PREAMBLE_BYTES) throw new BundleError(`${size} bytes: too short for a bundle`);
  const bytes = new Uint8Array(buffer);
  const dv = new DataView(buffer);
  for (let i = 0; i < MAGIC.length; i++) {
    if (bytes[i] !== MAGIC.charCodeAt(i)) throw new BundleError("not a FEMM Studio bundle (bad magic)");
  }
  const version = dv.getUint16(6, true);
  if (version !== FORMAT_VERSION) throw new BundleError(`bundle format version ${version}; this reader understands ${FORMAT_VERSION}`);
  const hlen = dv.getUint32(8, true);
  if (hlen > MAX_HEADER_BYTES) throw new BundleError(`bundle header length ${hlen} exceeds ${MAX_HEADER_BYTES}`);
  if (PREAMBLE_BYTES + hlen > size) throw new BundleError("bundle header runs past the end of the file");
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes.subarray(PREAMBLE_BYTES, PREAMBLE_BYTES + hlen));
  } catch (e) {
    throw new BundleError("bundle header is not UTF-8");
  }
  let header;
  try {
    header = parseHeaderText(text);
  } catch (e) {
    if (e instanceof BundleError) throw e;
    throw new BundleError("bundle header is not JSON");
  }
  if (header === null || typeof header !== "object" || Array.isArray(header) || !sameKeys(header, HEADER_KEYS)) {
    throw new BundleError(`bundle header must have exactly the keys ${HEADER_KEYS.join(", ")}`);
  }
  if (!schemaCompatible(header.schema_version)) throw new BundleError(`schema version ${JSON.stringify(header.schema_version)} is not compatible`);
  if (typeof header.kind !== "string" || !KIND_RE.test(header.kind)) throw new BundleError("bad bundle kind");
  if (header.meta === null || typeof header.meta !== "object" || Array.isArray(header.meta)) throw new BundleError("bundle meta must be a JSON object");
  const dataStart = align(PREAMBLE_BYTES + hlen);
  if (dataStart > size) throw new BundleError("bundle header padding runs past the end of the file");
  if (!allZero(bytes, PREAMBLE_BYTES + hlen, dataStart)) throw new BundleError("bundle header padding is not zero");
  const dataBytes = header.data_bytes;
  if (!isInt(dataBytes)) throw new BundleError("data_bytes must be an integer");
  if (dataStart + dataBytes !== size) throw new BundleError(`file is ${size} bytes; the header says ${dataStart + dataBytes}`);
  if (!Array.isArray(header.arrays) || header.arrays.length > MAX_ARRAYS) throw new BundleError(`arrays must be a list of at most ${MAX_ARRAYS} entries`);
  const arrays = {};
  let expect = 0;
  header.arrays.forEach((a, i) => {
    if (a === null || typeof a !== "object" || Array.isArray(a) || !sameKeys(a, ARRAY_KEYS)) {
      throw new BundleError(`arrays[${i}] must have exactly the keys ${ARRAY_KEYS.join(", ")}`);
    }
    if (typeof a.name !== "string" || !NAME_RE.test(a.name) || Object.prototype.hasOwnProperty.call(arrays, a.name)) {
      throw new BundleError(`arrays[${i}]: bad or repeated name`);
    }
    const T = Object.prototype.hasOwnProperty.call(TYPES, a.dtype) ? TYPES[a.dtype] : null;
    if (T === null) throw new BundleError(`${a.name}: dtype ${JSON.stringify(a.dtype)} is not allowed`);
    if (!Array.isArray(a.shape) || a.shape.length < 1 || a.shape.length > MAX_NDIM || !a.shape.every((d) => isInt(d))) {
      throw new BundleError(`${a.name}: shape must be a list of 1 to ${MAX_NDIM} integers`);
    }
    const count = a.shape.reduce((p, d) => p * d, 1);
    if (!Number.isSafeInteger(count) || !isInt(a.nbytes) || a.nbytes !== count * T.BYTES_PER_ELEMENT) {
      throw new BundleError(`${a.name}: nbytes does not match the shape`);
    }
    if (!isInt(a.offset) || a.offset !== expect) {
      throw new BundleError(`${a.name}: offset ${a.offset}; the canonical layout puts it at ${expect}`);
    }
    if (a.offset + a.nbytes > dataBytes) throw new BundleError(`${a.name}: runs past data_bytes`);
    if (typeof a.unit !== "string" || typeof a.quantity !== "string") throw new BundleError(`${a.name}: unit and quantity must be strings`);
    const end = a.offset + a.nbytes;
    if (!allZero(bytes, dataStart + end, dataStart + align(end))) throw new BundleError(`${a.name}: padding after the array is not zero`);
    expect = align(end);
    arrays[a.name] = { data: new T(buffer, dataStart + a.offset, count), dtype: a.dtype, shape: a.shape.slice(),
      unit: a.unit, quantity: a.quantity };
  });
  if (expect !== dataBytes) throw new BundleError(`data_bytes ${dataBytes} does not match the arrays (${expect})`);
  return { schemaVersion: header.schema_version, kind: header.kind, meta: header.meta, dataStart, arrays };
}

/**
 * The text cells of a decoded table bundle (schema 1.2 `meta.text_columns`, docs/dev/studio-protocol.md section 2), checked
 * the way protocol.fields.check_text_columns checks them: {column index: [text or null per row]}; {} when the
 * bundle has none (a 1.0 / 1.1 bundle, or a table without text).
 */
export function tableText(b) {
  if (!b || b.kind !== "table" || !b.arrays.data) throw new BundleError("tableText needs a decoded table bundle");
  const tc = b.meta.text_columns;
  if (tc === undefined) return {};
  if (tc === null || typeof tc !== "object" || Array.isArray(tc)) throw new BundleError("table bundle: text_columns must be an object");
  const names = (b.meta.columns || []).map((c) => c.name);
  const [rows, cols] = b.arrays.data.shape;
  const data = b.arrays.data.data;
  const out = {};
  for (const [name, t] of Object.entries(tc)) {
    const j = names.indexOf(name);
    if (j < 0) throw new BundleError(`table bundle: text column "${name}" is not a column`);
    if (t === null || typeof t !== "object" || Array.isArray(t) || !sameKeys(t, ["categories", "codes"])) {
      throw new BundleError(`table bundle: text column "${name}" must be {categories, codes}`);
    }
    const cats = t.categories, codes = t.codes;
    if (!Array.isArray(cats) || !cats.every((c) => typeof c === "string") || new Set(cats).size !== cats.length) {
      throw new BundleError(`table bundle: text column "${name}": categories must be distinct strings`);
    }
    if (!Array.isArray(codes) || codes.length !== rows) throw new BundleError(`table bundle: text column "${name}": one code per row (${rows})`);
    out[j] = codes.map((c, i) => {
      if (!Number.isInteger(c) || c < -1 || c >= cats.length) throw new BundleError(`table bundle: text column "${name}": code ${c} of row ${i} is not -1 .. ${cats.length - 1}`);
      if (c >= 0 && !Number.isNaN(data[i * cols + j])) throw new BundleError(`table bundle: text column "${name}": row ${i} has both a text and a number`);
      return c >= 0 ? cats[c] : null;
    });
  }
  return out;
}
