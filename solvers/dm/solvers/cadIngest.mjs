/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Zero-Dependency CAD Mesh Parsers & SPICE Electrical Netlist / AC Bode Analyzer.
 *
 * Implements:
 *   1. Geometry ingestion (pure ESM, zero external deps):
 *      - `parseStl(input)`: binary (Uint8Array / ArrayBuffer) and ASCII STL -> Float32Array positions/normals + bounds
 *      - `parseObj(text)`: Wavefront OBJ vertices and triangle/quad/n-gon faces (fan-triangulated) -> indexed mesh + bounds
 *      - `parseGltfJson(gltfJson, buffers?)`: glTF 2.0 JSON + inline base64 or external binary buffers -> mesh primitives + bounds
 *   2. SPICE electrical netlist parser & AC frequency-domain solver:
 *      - `parseSpiceValue(token)`: SPICE engineering suffixes (t, g, meg, k, m, u, n, p, f)
 *      - `parseSpiceNetlist(text)`: builds a `CircuitSolver` directly from `.cir` netlists (R, V, I, C, L, D, comments, directives)
 *      - `solveAcSweep(circuit, options)`: exact complex phasor MNA across logarithmic frequency decades (magnitude dB & phase deg)
 */

import { EPS } from "../core/math.mjs";
import { CircuitSolver } from "./circuit.mjs";
import { computeMeshBounds } from "./voxel.mjs";

/* ── 1. Geometry Helpers & STL Parser (Binary + ASCII) ───────────────────── */

function computeTriangleNormal(ax, ay, az, bx, by, bz, cx, cy, cz) {
  const ux = bx - ax, uy = by - ay, uz = bz - az;
  const vx = cx - ax, vy = cy - ay, vz = cz - az;
  const nx = uy * vz - uz * vy;
  const ny = uz * vx - ux * vz;
  const nz = ux * vy - uy * vx;
  const len = Math.hypot(nx, ny, nz);
  if (len > EPS) return [nx / len, ny / len, nz / len];
  return [0, 0, 1];
}

function toUint8View(input) {
  if (input instanceof ArrayBuffer) return new Uint8Array(input);
  if (ArrayBuffer.isView(input)) return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
  return null;
}

function parseBinaryStlBytes(bytes) {
  if (bytes.byteLength < 84) {
    throw new Error("Binary STL buffer is shorter than 84-byte header.");
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const triangleCount = view.getUint32(80, true);
  const expectedLen = 84 + triangleCount * 50;
  if (bytes.byteLength < expectedLen) {
    throw new Error(`Binary STL truncated: expected ${expectedLen} bytes for ${triangleCount} triangles, got ${bytes.byteLength}.`);
  }

  const positions = new Float32Array(triangleCount * 9);
  const normals = new Float32Array(triangleCount * 9);

  for (let t = 0; t < triangleCount; t++) {
    const base = 84 + t * 50;
    let nx = view.getFloat32(base + 0, true);
    let ny = view.getFloat32(base + 4, true);
    let nz = view.getFloat32(base + 8, true);

    const ax = view.getFloat32(base + 12, true);
    const ay = view.getFloat32(base + 16, true);
    const az = view.getFloat32(base + 20, true);

    const bx = view.getFloat32(base + 24, true);
    const by = view.getFloat32(base + 28, true);
    const bz = view.getFloat32(base + 32, true);

    const cx = view.getFloat32(base + 36, true);
    const cy = view.getFloat32(base + 40, true);
    const cz = view.getFloat32(base + 44, true);

    const nLen = Math.hypot(nx, ny, nz);
    if (!Number.isFinite(nLen) || nLen <= 1e-9) {
      const gn = computeTriangleNormal(ax, ay, az, bx, by, bz, cx, cy, cz);
      nx = gn[0]; ny = gn[1]; nz = gn[2];
    } else {
      nx /= nLen; ny /= nLen; nz /= nLen;
    }

    const pOff = t * 9;
    positions[pOff + 0] = ax; positions[pOff + 1] = ay; positions[pOff + 2] = az;
    positions[pOff + 3] = bx; positions[pOff + 4] = by; positions[pOff + 5] = bz;
    positions[pOff + 6] = cx; positions[pOff + 7] = cy; positions[pOff + 8] = cz;

    normals[pOff + 0] = nx; normals[pOff + 1] = ny; normals[pOff + 2] = nz;
    normals[pOff + 3] = nx; normals[pOff + 4] = ny; normals[pOff + 5] = nz;
    normals[pOff + 6] = nx; normals[pOff + 7] = ny; normals[pOff + 8] = nz;
  }

  return {
    format: "stl",
    encoding: "binary",
    positions,
    normals,
    triangleCount,
    bounds: computeMeshBounds(positions),
  };
}

function parseAsciiStlText(text) {
  const posList = [];
  const normList = [];

  const lines = text.split(/\r?\n/);
  let curNormal = null;
  let loopVerts = [];

  const flushFacet = () => {
    if (loopVerts.length >= 3) {
      const v0 = loopVerts[0];
      for (let i = 1; i + 1 < loopVerts.length; i++) {
        const v1 = loopVerts[i];
        const v2 = loopVerts[i + 1];
        let nx = curNormal ? curNormal[0] : 0;
        let ny = curNormal ? curNormal[1] : 0;
        let nz = curNormal ? curNormal[2] : 0;
        const nLen = Math.hypot(nx, ny, nz);
        if (!Number.isFinite(nLen) || nLen <= 1e-9) {
          const gn = computeTriangleNormal(v0[0], v0[1], v0[2], v1[0], v1[1], v1[2], v2[0], v2[1], v2[2]);
          nx = gn[0]; ny = gn[1]; nz = gn[2];
        } else {
          nx /= nLen; ny /= nLen; nz /= nLen;
        }
        posList.push(v0[0], v0[1], v0[2], v1[0], v1[1], v1[2], v2[0], v2[1], v2[2]);
        normList.push(nx, ny, nz, nx, ny, nz, nx, ny, nz);
      }
    }
    loopVerts = [];
    curNormal = null;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const tokens = line.split(/\s+/);
    const kw = tokens[0].toLowerCase();

    if (kw === "facet" && tokens.length >= 5 && tokens[1].toLowerCase() === "normal") {
      curNormal = [Number(tokens[2]), Number(tokens[3]), Number(tokens[4])];
      loopVerts = [];
    } else if (kw === "vertex" && tokens.length >= 4) {
      const x = Number(tokens[1]);
      const y = Number(tokens[2]);
      const z = Number(tokens[3]);
      if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
        loopVerts.push([x, y, z]);
      }
    } else if (kw === "endfacet" || kw === "endloop") {
      if (loopVerts.length >= 3) flushFacet();
    }
  }
  if (loopVerts.length >= 3) flushFacet();

  const positions = Float32Array.from(posList);
  const normals = Float32Array.from(normList);
  const triangleCount = Math.floor(positions.length / 9);

  return {
    format: "stl",
    encoding: "ascii",
    positions,
    normals,
    triangleCount,
    bounds: computeMeshBounds(positions),
  };
}

/**
 * Parse an ASCII STL string or binary STL ArrayBuffer/Uint8Array into typed geometry arrays.
 * Returns `{ format: "stl", encoding, positions: Float32Array, normals: Float32Array, triangleCount, bounds }`.
 */
export function parseStl(input) {
  if (typeof input === "string") {
    return parseAsciiStlText(input);
  }
  const bytes = toUint8View(input);
  if (!bytes) {
    throw new Error("parseStl expects an ASCII string, Uint8Array, or ArrayBuffer.");
  }
  // Exact binary STL size check (84 + triCount * 50) avoids false ASCII matches when header starts with "solid"
  if (bytes.byteLength >= 84) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const triCount = view.getUint32(80, true);
    if (84 + triCount * 50 === bytes.byteLength) {
      return parseBinaryStlBytes(bytes);
    }
  }
  const decoded = new TextDecoder("utf-8").decode(bytes);
  if (/^\s*solid\b/i.test(decoded) && /\bfacet\s+normal\b/i.test(decoded)) {
    return parseAsciiStlText(decoded);
  }
  return parseBinaryStlBytes(bytes);
}

/* ── 2. Wavefront OBJ Parser ─────────────────────────────────────────────── */

/**
 * Parse Wavefront OBJ text (`v` vertices and triangular/quad/n-gon `f` faces, fan-triangulated).
 * Supports positive (1-based) and negative (relative) vertex indices, as well as `v/vt/vn` syntax.
 *
 * Returns `{ format: "obj", positions: Float32Array, indices: Uint32Array, vertexCount, triangleCount, bounds }`.
 */
export function parseObj(text) {
  if (typeof text !== "string") {
    throw new Error("parseObj expects a UTF-8 string.");
  }

  const rawLines = text.replace(/\\\r?\n/g, " ").split(/\r?\n/);
  const verts = [];
  const indices = [];

  for (let i = 0; i < rawLines.length; i++) {
    const line = rawLines[i].replace(/#.*$/, "").trim();
    if (!line) continue;
    const parts = line.split(/\s+/);
    const cmd = parts[0];

    if (cmd === "v" && parts.length >= 4) {
      const x = Number(parts[1]);
      const y = Number(parts[2]);
      const z = Number(parts[3]);
      if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
        verts.push(x, y, z);
      }
    } else if (cmd === "f" && parts.length >= 4) {
      const vCount = verts.length / 3;
      const faceVerts = [];
      for (let k = 1; k < parts.length; k++) {
        const slashIdx = parts[k].indexOf("/");
        const vStr = slashIdx >= 0 ? parts[k].slice(0, slashIdx) : parts[k];
        const rawIdx = parseInt(vStr, 10);
        if (!Number.isFinite(rawIdx) || rawIdx === 0) continue;
        const idx = rawIdx > 0 ? rawIdx - 1 : vCount + rawIdx;
        if (idx >= 0 && idx < vCount) faceVerts.push(idx);
      }
      // Fan-triangulate triangles, quads, and convex n-gons
      for (let k = 1; k + 1 < faceVerts.length; k++) {
        indices.push(faceVerts[0], faceVerts[k], faceVerts[k + 1]);
      }
    }
  }

  const positions = Float32Array.from(verts);
  const idxArr = Uint32Array.from(indices);
  const triangleCount = Math.floor(idxArr.length / 3);

  return {
    format: "obj",
    positions,
    indices: idxArr,
    vertexCount: Math.floor(positions.length / 3),
    triangleCount,
    bounds: computeMeshBounds(positions),
  };
}

/* ── 3. glTF 2.0 JSON Parser ─────────────────────────────────────────────── */

const B64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
const B64_LOOKUP = new Int16Array(128).fill(-1);
for (let i = 0; i < B64_ALPHABET.length; i++) {
  B64_LOOKUP[B64_ALPHABET.charCodeAt(i)] = i;
}

function decodeBase64ToBytes(b64) {
  const clean = b64.replace(/[^A-Za-z0-9+/=]/g, "");
  const len = clean.length;
  let pad = 0;
  if (len >= 2 && clean[len - 1] === "=") pad++;
  if (len >= 2 && clean[len - 2] === "=") pad++;
  const outLen = Math.max(0, ((len * 3) >> 2) - pad);
  const out = new Uint8Array(outLen);

  let o = 0;
  for (let i = 0; i < len; i += 4) {
    const c0 = B64_LOOKUP[clean.charCodeAt(i)] & 63;
    const c1 = B64_LOOKUP[clean.charCodeAt(i + 1)] & 63;
    const c2 = i + 2 < len && clean[i + 2] !== "=" ? B64_LOOKUP[clean.charCodeAt(i + 2)] : 0;
    const c3 = i + 3 < len && clean[i + 3] !== "=" ? B64_LOOKUP[clean.charCodeAt(i + 3)] : 0;
    const triple = (c0 << 18) | (c1 << 12) | ((c2 & 63) << 6) | (c3 & 63);
    if (o < outLen) out[o++] = (triple >> 16) & 0xff;
    if (o < outLen) out[o++] = (triple >> 8) & 0xff;
    if (o < outLen) out[o++] = triple & 0xff;
  }
  return out;
}

const GLTF_TYPE_COMPONENTS = Object.freeze({
  SCALAR: 1,
  VEC2: 2,
  VEC3: 3,
  VEC4: 4,
  MAT2: 4,
  MAT3: 9,
  MAT4: 16,
});

const GLTF_COMPONENT_BYTES = Object.freeze({
  5120: 1, // BYTE
  5121: 1, // UNSIGNED_BYTE
  5122: 2, // SHORT
  5123: 2, // UNSIGNED_SHORT
  5125: 4, // UNSIGNED_INT
  5126: 4, // FLOAT
});

function readGltfComponent(view, byteOffset, componentType, normalized) {
  switch (componentType) {
    case 5120: {
      const v = view.getInt8(byteOffset);
      return normalized ? Math.max(v / 127, -1) : v;
    }
    case 5121: {
      const v = view.getUint8(byteOffset);
      return normalized ? v / 255 : v;
    }
    case 5122: {
      const v = view.getInt16(byteOffset, true);
      return normalized ? Math.max(v / 32767, -1) : v;
    }
    case 5123: {
      const v = view.getUint16(byteOffset, true);
      return normalized ? v / 65535 : v;
    }
    case 5125:
      return view.getUint32(byteOffset, true);
    case 5126:
      return view.getFloat32(byteOffset, true);
    default:
      throw new Error(`Unsupported glTF componentType: ${componentType}`);
  }
}

function resolveGltfBuffers(gltf, externalBuffers) {
  const specs = gltf.buffers || [];
  const resolved = [];

  for (let i = 0; i < specs.length; i++) {
    const spec = specs[i];
    let bytes = null;

    if (typeof spec.uri === "string" && spec.uri.startsWith("data:")) {
      const comma = spec.uri.indexOf(",");
      if (comma >= 0 && /;base64/i.test(spec.uri.slice(0, comma))) {
        bytes = decodeBase64ToBytes(spec.uri.slice(comma + 1));
      }
    }

    if (!bytes && externalBuffers) {
      if (Array.isArray(externalBuffers) && externalBuffers[i] != null) {
        bytes = toUint8View(externalBuffers[i]);
      } else if (typeof externalBuffers === "object" && spec.uri && externalBuffers[spec.uri] != null) {
        bytes = toUint8View(externalBuffers[spec.uri]);
      } else if (ArrayBuffer.isView(externalBuffers) || externalBuffers instanceof ArrayBuffer) {
        if (i === 0) bytes = toUint8View(externalBuffers);
      }
    }

    if (!bytes) {
      throw new Error(`Missing binary buffer for glTF buffer index ${i} (${spec.uri || "embedded"}).`);
    }
    resolved.push(bytes);
  }
  return resolved;
}

function readGltfAccessor(gltf, resolvedBuffers, accessorIdx, asUint32 = false) {
  const acc = gltf.accessors?.[accessorIdx];
  if (!acc) throw new Error(`Invalid glTF accessor index: ${accessorIdx}`);
  const numComp = GLTF_TYPE_COMPONENTS[acc.type];
  const compBytes = GLTF_COMPONENT_BYTES[acc.componentType];
  if (!numComp || !compBytes) {
    throw new Error(`Unsupported glTF accessor type=${acc.type} componentType=${acc.componentType}`);
  }

  const count = acc.count | 0;
  const out = asUint32 ? new Uint32Array(count * numComp) : new Float32Array(count * numComp);

  if (acc.bufferView == null) {
    // glTF 2.0 spec: accessor without bufferView is initialized to zeros
    return out;
  }

  const bv = gltf.bufferViews?.[acc.bufferView];
  if (!bv) throw new Error(`Invalid glTF bufferView index: ${acc.bufferView}`);
  const buf = resolvedBuffers[bv.buffer ?? 0];
  if (!buf) throw new Error(`Missing glTF buffer ${bv.buffer ?? 0}`);

  const baseOffset = (bv.byteOffset ?? 0) + (acc.byteOffset ?? 0);
  const stride = bv.byteStride ?? (numComp * compBytes);
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const normalized = Boolean(acc.normalized);

  for (let i = 0; i < count; i++) {
    const elemOff = baseOffset + i * stride;
    for (let c = 0; c < numComp; c++) {
      out[i * numComp + c] = readGltfComponent(view, elemOff + c * compBytes, acc.componentType, normalized);
    }
  }
  return out;
}

function triangulatePrimitiveIndices(rawIndices, vertexCount, mode) {
  const src = rawIndices || Uint32Array.from({ length: vertexCount }, (_, i) => i);
  if (mode === 4 || mode === undefined) {
    const usable = Math.floor(src.length / 3) * 3;
    return usable === src.length ? src : src.subarray(0, usable);
  }
  if (mode === 5) {
    // TRIANGLE_STRIP
    const out = [];
    for (let i = 0; i + 2 < src.length; i++) {
      if ((i & 1) === 0) out.push(src[i], src[i + 1], src[i + 2]);
      else out.push(src[i + 1], src[i], src[i + 2]);
    }
    return Uint32Array.from(out);
  }
  if (mode === 6) {
    // TRIANGLE_FAN
    const out = [];
    for (let i = 1; i + 1 < src.length; i++) {
      out.push(src[0], src[i], src[i + 1]);
    }
    return Uint32Array.from(out);
  }
  return new Uint32Array(0);
}

/**
 * Parse a glTF 2.0 JSON object or string (with inline base64 data URIs or external `buffers`)
 * and extract triangle mesh primitives cleanly.
 *
 * Returns `{ format: "gltf", meshes, positions, normals, indices, triangleCount, bounds }`.
 */
export function parseGltfJson(gltfJson, buffers = null) {
  const gltf = typeof gltfJson === "string" ? JSON.parse(gltfJson) : gltfJson;
  if (!gltf || typeof gltf !== "object") {
    throw new Error("parseGltfJson expects a glTF 2.0 JSON object or string.");
  }

  const resolvedBuffers = resolveGltfBuffers(gltf, buffers);
  const meshes = [];
  const mergedPos = [];
  const mergedNorm = [];
  const mergedIdx = [];
  let vertexOffset = 0;
  let allHaveNormals = true;

  const gltfMeshes = gltf.meshes || [];
  for (let mi = 0; mi < gltfMeshes.length; mi++) {
    const mSpec = gltfMeshes[mi];
    const primitives = [];

    for (let pi = 0; pi < (mSpec.primitives || []).length; pi++) {
      const prim = mSpec.primitives[pi];
      const posAccIdx = prim.attributes?.POSITION;
      if (posAccIdx === undefined) continue;

      const positions = readGltfAccessor(gltf, resolvedBuffers, posAccIdx, false);
      const vertexCount = Math.floor(positions.length / 3);

      let normals = null;
      if (prim.attributes?.NORMAL !== undefined) {
        normals = readGltfAccessor(gltf, resolvedBuffers, prim.attributes.NORMAL, false);
      } else {
        allHaveNormals = false;
      }

      const rawIdx = prim.indices !== undefined
        ? readGltfAccessor(gltf, resolvedBuffers, prim.indices, true)
        : null;
      const mode = prim.mode ?? 4;
      const indices = triangulatePrimitiveIndices(rawIdx, vertexCount, mode);
      const triangleCount = Math.floor(indices.length / 3);

      primitives.push({
        mode,
        material: prim.material ?? null,
        positions,
        normals,
        indices,
        vertexCount,
        triangleCount,
        bounds: computeMeshBounds(positions),
      });

      for (let i = 0; i < positions.length; i++) mergedPos.push(positions[i]);
      if (normals) {
        for (let i = 0; i < normals.length; i++) mergedNorm.push(normals[i]);
      }
      for (let i = 0; i < indices.length; i++) mergedIdx.push(indices[i] + vertexOffset);
      vertexOffset += vertexCount;
    }

    meshes.push({
      name: mSpec.name ?? `mesh_${mi}`,
      primitives,
    });
  }

  const positions = Float32Array.from(mergedPos);
  const indices = Uint32Array.from(mergedIdx);
  const normals = allHaveNormals && mergedNorm.length === mergedPos.length
    ? Float32Array.from(mergedNorm)
    : null;

  return {
    format: "gltf",
    meshes,
    positions,
    normals,
    indices,
    vertexCount: Math.floor(positions.length / 3),
    triangleCount: Math.floor(indices.length / 3),
    bounds: computeMeshBounds(positions),
  };
}

/* ── 4. SPICE Netlist Parser ─────────────────────────────────────────────── */

const SPICE_SUFFIXES = Object.freeze({
  t: 1e12,
  g: 1e9,
  meg: 1e6,
  k: 1e3,
  m: 1e-3,
  u: 1e-6,
  n: 1e-9,
  p: 1e-12,
  f: 1e-15,
});

/**
 * Parse a numeric SPICE engineering value token (e.g. `10k`, `1.5meg`, `100nF`, `4.7uH`, `22p`, `1e-3`).
 * Returns `NaN` if the token is not a valid SPICE number.
 */
export function parseSpiceValue(token, params = null) {
  if (typeof token === "number") return token;
  if (typeof token !== "string") return NaN;
  const trimmed = token.trim();
  if (!trimmed) return NaN;

  // Parameter lookup `{name}` or bare parameter name
  const paramKey = trimmed.startsWith("{") && trimmed.endsWith("}")
    ? trimmed.slice(1, -1).trim().toLowerCase()
    : trimmed.toLowerCase();
  if (params && params.has(paramKey)) return params.get(paramKey);

  const match = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|t|g|k|m|u|n|p|f)?([a-z%]*)$/i.exec(trimmed);
  if (!match) return NaN;
  const num = Number(match[1]);
  if (!Number.isFinite(num)) return NaN;
  const suffix = match[2] ? match[2].toLowerCase() : "";
  const mult = suffix ? SPICE_SUFFIXES[suffix] : 1;
  return num * mult;
}

function normalizeSpiceNode(name) {
  const s = String(name).trim();
  if (s === "0" || s.toLowerCase() === "gnd") return "0";
  return s;
}

function parseKvTokens(tokens, params) {
  const out = {};
  for (const tok of tokens) {
    const eq = tok.indexOf("=");
    if (eq > 0) {
      const k = tok.slice(0, eq).trim().toLowerCase();
      const v = parseSpiceValue(tok.slice(eq + 1).trim(), params);
      if (Number.isFinite(v)) out[k] = v;
    }
  }
  return out;
}

/**
 * Parse a standard SPICE `.cir` netlist string into a configured `CircuitSolver` instance.
 *
 * Supported elements:
 *   - `R<id> <n+> <n-> <ohms> [maxPowerW=...]`
 *   - `V<id> <n+> <n-> [DC <v>] [AC <mag> [<phaseDeg>]] [<v>]`
 *   - `I<id> <n+> <n-> [DC <i>] [AC <mag> [<phaseDeg>]] [<i>]`
 *   - `C<id> <n+> <n-> <farads> [IC=<v0>]`
 *   - `L<id> <n+> <n-> <henrys> [IC=<i0>]`
 *   - `D<id> <anode> <cathode> [model] [vf=...] [ron=...]`
 *   - `*` full-line comments, `;` inline comments, `+` line continuations
 *   - `.param`, `.model`, `.ac`, `.title`, `.end` directives
 *
 * Returns a `CircuitSolver` instance with additional metadata properties:
 *   `spiceTitle`, `acSources`, `spiceDirectives`, `spiceWarnings`.
 */
export function parseSpiceNetlist(text) {
  if (typeof text !== "string") {
    throw new Error("parseSpiceNetlist expects a string.");
  }

  const circuit = new CircuitSolver();
  const params = new Map();
  const diodeModels = new Map();
  const acSources = {};
  const directives = [];
  const warnings = [];
  let title = null;

  // Join '+' continuation lines and strip full-line '*' comments
  const rawLines = text.split(/\r?\n/);
  const logicalLines = [];
  for (let i = 0; i < rawLines.length; i++) {
    const raw = rawLines[i].trim();
    if (!raw) continue;
    if (raw.startsWith("*")) {
      if (title === null && i === 0) title = raw.slice(1).trim();
      continue;
    }
    const noInlineComment = raw.replace(/[;$].*$/, "").trim();
    if (!noInlineComment) continue;
    if (noInlineComment.startsWith("+") && logicalLines.length > 0) {
      logicalLines[logicalLines.length - 1] += " " + noInlineComment.slice(1).trim();
    } else {
      logicalLines.push(noInlineComment);
    }
  }

  // Pre-pass: collect .param and .model definitions regardless of file order
  for (let li = 0; li < logicalLines.length; li++) {
    const line = logicalLines[li];
    if (!line.startsWith(".")) continue;
    const tokens = line.split(/\s+/);
    const lowerFirst = tokens[0].toLowerCase();
    if (lowerFirst === ".end") break;
    if (lowerFirst === ".param") {
      const kv = parseKvTokens(tokens.slice(1), params);
      for (const [k, v] of Object.entries(kv)) params.set(k, v);
    } else if (lowerFirst === ".model" && tokens.length >= 3) {
      const modelName = tokens[1].toLowerCase();
      const parenMatch = /\(([^)]*)\)/.exec(line);
      const kvTokens = parenMatch ? parenMatch[1].trim().split(/\s+/) : tokens.slice(3);
      const kv = parseKvTokens(kvTokens, params);
      diodeModels.set(modelName, {
        vf: kv.vf ?? kv.vj ?? 0.7,
        rOn: kv.ron ?? kv.rs ?? 1.0,
        gOff: kv.goff ?? 1e-9,
      });
    }
  }

  for (let li = 0; li < logicalLines.length; li++) {
    const line = logicalLines[li];
    const tokens = line.split(/\s+/);
    if (tokens.length === 0) continue;

    const first = tokens[0];
    const lowerFirst = first.toLowerCase();

    if (first.startsWith(".")) {
      directives.push(line);
      if (lowerFirst === ".end") break;
      if (lowerFirst === ".title") {
        title = line.slice(first.length).trim();
      }
      continue;
    }

    const kind = first[0].toUpperCase();
    const isElementKind = kind === "R" || kind === "V" || kind === "I" || kind === "C" || kind === "L" || kind === "D";

    // Handle optional SPICE title line on line 0 when it doesn't parse as a valid element
    if (li === 0 && title === null) {
      const looksValidElement =
        isElementKind &&
        tokens.length >= 3 &&
        (kind === "D"
          ? tokens.length <= 5 &&
            (/^D\d/i.test(first) ||
              tokens[1] === "0" ||
              tokens[2] === "0" ||
              /^gnd$/i.test(tokens[1]) ||
              /^gnd$/i.test(tokens[2]) ||
              (tokens[3] && (diodeModels.has(tokens[3].toLowerCase()) || tokens[3].includes("="))))
          : kind === "V" || kind === "I"
            ? tokens.length >= 4 && (Number.isFinite(parseSpiceValue(tokens[3], params)) || /^(dc|ac)$/i.test(tokens[3]))
            : tokens.length >= 4 && Number.isFinite(parseSpiceValue(tokens[3], params)));

      if (!looksValidElement) {
        title = line;
        continue;
      }
    }

    if (!isElementKind) {
      warnings.push(`Ignored unsupported SPICE line: ${line}`);
      continue;
    }

    if (tokens.length < 3) {
      warnings.push(`Malformed SPICE element line: ${line}`);
      continue;
    }

    const id = first;
    const nPos = normalizeSpiceNode(tokens[1]);
    const nNeg = normalizeSpiceNode(tokens[2]);
    const rest = tokens.slice(3);
    const kv = parseKvTokens(rest, params);

    if (kind === "R") {
      const val = parseSpiceValue(rest[0], params);
      if (!Number.isFinite(val) || val <= 0) {
        throw new Error(`Invalid resistance value on line: ${line}`);
      }
      circuit.addResistor(id, nPos, nNeg, val, kv.maxpowerw ?? kv.pmax ?? Infinity);
    } else if (kind === "C") {
      const val = parseSpiceValue(rest[0], params);
      if (!Number.isFinite(val) || val <= 0) {
        throw new Error(`Invalid capacitance value on line: ${line}`);
      }
      circuit.addCapacitor(id, nPos, nNeg, val, kv.ic ?? 0);
    } else if (kind === "L") {
      const val = parseSpiceValue(rest[0], params);
      if (!Number.isFinite(val) || val <= 0) {
        throw new Error(`Invalid inductance value on line: ${line}`);
      }
      circuit.addInductor(id, nPos, nNeg, val, kv.ic ?? 0);
    } else if (kind === "D") {
      let opts = {};
      if (rest[0] && !rest[0].includes("=")) {
        const mod = diodeModels.get(rest[0].toLowerCase());
        if (mod) opts = { ...mod };
      }
      if (kv.vf !== undefined) opts.vf = kv.vf;
      if (kv.ron !== undefined) opts.rOn = kv.ron;
      if (kv.goff !== undefined) opts.gOff = kv.goff;
      if (kv.maxpowerw !== undefined) opts.maxPowerW = kv.maxpowerw;
      circuit.addDiode(id, nPos, nNeg, opts);
    } else if (kind === "V" || kind === "I") {
      let dcVal = 0;
      let dcSet = false;
      let acMag = null;
      let acPhaseDeg = 0;

      for (let t = 0; t < rest.length; t++) {
        const tok = rest[t];
        const low = tok.toLowerCase();
        if (tok.includes("=")) continue;
        if (low === "dc" && t + 1 < rest.length) {
          const v = parseSpiceValue(rest[t + 1], params);
          if (Number.isFinite(v)) {
            dcVal = v;
            dcSet = true;
            t++;
          }
        } else if (low === "ac") {
          acMag = 1.0;
          if (t + 1 < rest.length) {
            const m = parseSpiceValue(rest[t + 1], params);
            if (Number.isFinite(m)) {
              acMag = m;
              t++;
              if (t + 1 < rest.length) {
                const ph = parseSpiceValue(rest[t + 1], params);
                if (Number.isFinite(ph)) {
                  acPhaseDeg = ph;
                  t++;
                }
              }
            }
          }
        } else if (!dcSet) {
          const v = parseSpiceValue(tok, params);
          if (Number.isFinite(v)) {
            dcVal = v;
            dcSet = true;
          }
        }
      }

      if (acMag !== null) {
        acSources[id] = { mag: acMag, phaseDeg: acPhaseDeg };
      }
      if (kind === "V") {
        circuit.addVoltageSource(id, nPos, nNeg, dcVal, kv.maxcurrenta ?? kv.imax ?? Infinity);
      } else {
        circuit.addCurrentSource(id, nPos, nNeg, dcVal);
      }
    }
  }

  circuit.spiceTitle = title;
  circuit.acSources = acSources;
  circuit.spiceDirectives = directives;
  circuit.spiceWarnings = warnings;
  return circuit;
}

/* ── 5. Complex Phasor MNA & AC Frequency Sweep (Bode Analyzer) ──────────── */

/**
 * Solve complex linear system (Ar + j*Ai) * (xr + j*xi) = (br + j*bi)
 * using Gaussian elimination with partial pivoting by complex modulus.
 */
function solveComplexLinearSystem(Ar, Ai, br, bi, n, tol = 1e-15) {
  if (n === 0) return { ok: true, xr: new Float64Array(0), xi: new Float64Array(0) };

  const Mr = new Float64Array(Ar);
  const Mi = new Float64Array(Ai);
  const rhR = new Float64Array(br);
  const rhI = new Float64Array(bi);

  for (let col = 0; col < n; col++) {
    let pivotRow = col;
    let maxMag = Math.hypot(Mr[col * n + col], Mi[col * n + col]);
    for (let row = col + 1; row < n; row++) {
      const mag = Math.hypot(Mr[row * n + col], Mi[row * n + col]);
      if (mag > maxMag) {
        maxMag = mag;
        pivotRow = row;
      }
    }
    if (!Number.isFinite(maxMag) || maxMag < tol) {
      return { ok: false, reason: "singular_ac_matrix", singularRow: col };
    }

    if (pivotRow !== col) {
      for (let j = col; j < n; j++) {
        const aIdx = col * n + j;
        const bIdx = pivotRow * n + j;
        const tr = Mr[aIdx]; Mr[aIdx] = Mr[bIdx]; Mr[bIdx] = tr;
        const ti = Mi[aIdx]; Mi[aIdx] = Mi[bIdx]; Mi[bIdx] = ti;
      }
      const tbr = rhR[col]; rhR[col] = rhR[pivotRow]; rhR[pivotRow] = tbr;
      const tbi = rhI[col]; rhI[col] = rhI[pivotRow]; rhI[pivotRow] = tbi;
    }

    const pr = Mr[col * n + col];
    const pi = Mi[col * n + col];
    const pDen = pr * pr + pi * pi;

    for (let row = col + 1; row < n; row++) {
      const ar = Mr[row * n + col];
      const ai = Mi[row * n + col];
      if (ar === 0 && ai === 0) continue;

      // factor = (ar + j*ai) / (pr + j*pi)
      const fr = (ar * pr + ai * pi) / pDen;
      const fi = (ai * pr - ar * pi) / pDen;
      Mr[row * n + col] = 0;
      Mi[row * n + col] = 0;

      const rowOff = row * n;
      const colOff = col * n;
      for (let j = col + 1; j < n; j++) {
        const cr = Mr[colOff + j];
        const ci = Mi[colOff + j];
        Mr[rowOff + j] -= fr * cr - fi * ci;
        Mi[rowOff + j] -= fr * ci + fi * cr;
      }
      rhR[row] -= fr * rhR[col] - fi * rhI[col];
      rhI[row] -= fr * rhI[col] + fi * rhR[col];
    }
  }

  const xr = new Float64Array(n);
  const xi = new Float64Array(n);
  for (let i = n - 1; i >= 0; i--) {
    let sr = rhR[i];
    let si = rhI[i];
    const rowOff = i * n;
    for (let j = i + 1; j < n; j++) {
      const cr = Mr[rowOff + j];
      const ci = Mi[rowOff + j];
      sr -= cr * xr[j] - ci * xi[j];
      si -= cr * xi[j] + ci * xr[j];
    }
    const dr = Mr[rowOff + i];
    const di = Mi[rowOff + i];
    const dDen = dr * dr + di * di;
    if (dDen <= 1e-300) {
      return { ok: false, reason: "zero_pivot_backsub", singularRow: i };
    }
    xr[i] = (sr * dr + si * di) / dDen;
    xi[i] = (si * dr - sr * di) / dDen;
    if (!Number.isFinite(xr[i]) || !Number.isFinite(xi[i])) {
      return { ok: false, reason: "non_finite_ac_solution", singularRow: i };
    }
  }

  return { ok: true, xr, xi };
}

/**
 * Perform small-signal AC phasor Modified Nodal Analysis (Bode frequency sweep)
 * on a `CircuitSolver` instance across logarithmically spaced frequency points.
 *
 * Options:
 *   - sourceId?: string (defaults to first AC-tagged source or first V/I source)
 *   - outputNode: string (node name to measure transfer response)
 *   - fStartHz?: number (default 1 Hz)
 *   - fStopHz?: number (default 1e6 Hz)
 *   - points?: number (default 61)
 *   - frequenciesHz?: number[] (optional custom frequency list overriding log grid)
 *
 * Returns:
 *   `{ ok, sourceId, outputNode, points: [{ freqHz, omegaRadS, re, im, magnitude, magnitudeDb, phaseDeg }], cutoff3dBHz, peakGainDb, peakFreqHz }`
 */
export function solveAcSweep(circuitOrWrapper, options = {}) {
  const circuit = circuitOrWrapper?.circuit instanceof CircuitSolver
    ? circuitOrWrapper.circuit
    : circuitOrWrapper;

  if (!circuit || !Array.isArray(circuit.elements)) {
    return { ok: false, reason: "invalid_circuit_solver" };
  }

  const outputNode = normalizeSpiceNode(options.outputNode ?? "");
  if (!outputNode || !circuit.nodeNames.has(outputNode)) {
    return { ok: false, reason: `unknown_output_node:${options.outputNode}` };
  }

  // Locate excitation source
  let sourceEl = null;
  if (options.sourceId) {
    sourceEl = circuit.elements.find((e) => e.id === options.sourceId) || null;
    if (!sourceEl) return { ok: false, reason: `unknown_source_id:${options.sourceId}` };
  } else {
    const acIds = circuit.acSources ? Object.keys(circuit.acSources) : [];
    if (acIds.length > 0) {
      sourceEl = circuit.elements.find((e) => e.id === acIds[0]) || null;
    }
    if (!sourceEl) {
      sourceEl = circuit.elements.find((e) => e.type === "V") || circuit.elements.find((e) => e.type === "I") || null;
    }
    if (!sourceEl) return { ok: false, reason: "no_independent_source_found" };
  }

  const acSpec = circuit.acSources?.[sourceEl.id] || { mag: 1.0, phaseDeg: 0.0 };
  const srcMag = options.sourceMag ?? acSpec.mag ?? 1.0;
  const srcPhaseRad = ((options.sourcePhaseDeg ?? acSpec.phaseDeg ?? 0.0) * Math.PI) / 180;
  const srcRe = srcMag * Math.cos(srcPhaseRad);
  const srcIm = srcMag * Math.sin(srcPhaseRad);
  const srcDen = srcRe * srcRe + srcIm * srcIm;
  if (srcDen <= 1e-30) return { ok: false, reason: "zero_ac_source_magnitude" };

  // Build frequency grid
  let freqs;
  if (Array.isArray(options.frequenciesHz) && options.frequenciesHz.length > 0) {
    freqs = options.frequenciesHz.map(Number).filter((f) => Number.isFinite(f) && f >= 0);
  } else {
    const fStart = Math.max(1e-6, options.fStartHz ?? 1);
    const fStop = Math.max(fStart, options.fStopHz ?? 1e6);
    const count = Math.max(1, (options.points ?? 61) | 0);
    freqs = [];
    if (count === 1 || fStop === fStart) {
      freqs.push(fStart);
    } else {
      const log0 = Math.log10(fStart);
      const log1 = Math.log10(fStop);
      for (let i = 0; i < count; i++) {
        freqs.push(10 ** (log0 + ((log1 - log0) * i) / (count - 1)));
      }
    }
  }
  if (freqs.length === 0) return { ok: false, reason: "empty_frequency_grid" };

  // Precompute DC operating point conductance for diodes (only if diodes exist)
  const diodes = circuit.elements.filter((e) => e.type === "D");
  const diodeG = new Map();
  if (diodes.length > 0) {
    const dc = circuit.solveDC();
    for (const d of diodes) {
      const conducting = dc.ok && dc.elements?.[d.id]?.conducting;
      diodeG.set(d.id, conducting ? 1 / d.rOn : d.gOff);
    }
  }

  const nonGround = [...circuit.nodeNames].filter((n) => n !== "0").sort();
  const nIdx = new Map();
  nonGround.forEach((name, i) => nIdx.set(name, i));
  const numNodes = nonGround.length;

  const vSources = circuit.elements.filter((e) => e.type === "V");
  const inductors = circuit.elements.filter((e) => e.type === "L");
  const numV = vSources.length;
  const numL = inductors.length;
  const dim = numNodes + numV + numL;

  const outIdx = outputNode === "0" ? -1 : nIdx.get(outputNode);
  const sweepPoints = [];
  let peakGainDb = -Infinity;
  let peakFreqHz = freqs[0];

  for (let fi = 0; fi < freqs.length; fi++) {
    const freqHz = freqs[fi];
    const omega = 2 * Math.PI * freqHz;

    const Ar = new Float64Array(dim * dim);
    const Ai = new Float64Array(dim * dim);
    const zr = new Float64Array(dim);
    const zi = new Float64Array(dim);

    const stampY = (a, b, gRe, gIm) => {
      const ia = nIdx.get(a);
      const ib = nIdx.get(b);
      if (ia !== undefined) {
        Ar[ia * dim + ia] += gRe;
        Ai[ia * dim + ia] += gIm;
      }
      if (ib !== undefined) {
        Ar[ib * dim + ib] += gRe;
        Ai[ib * dim + ib] += gIm;
      }
      if (ia !== undefined && ib !== undefined) {
        Ar[ia * dim + ib] -= gRe;
        Ai[ia * dim + ib] -= gIm;
        Ar[ib * dim + ia] -= gRe;
        Ai[ib * dim + ia] -= gIm;
      }
    };

    let vCursor = 0;
    let lCursor = 0;

    for (const el of circuit.elements) {
      if (el.type === "R") {
        stampY(el.a, el.b, 1 / el.value, 0);
      } else if (el.type === "C") {
        stampY(el.a, el.b, 0, omega * el.value);
      } else if (el.type === "D") {
        stampY(el.a, el.b, diodeG.get(el.id) ?? el.gOff, 0);
      } else if (el.type === "I") {
        if (el.id === sourceEl.id) {
          const ia = nIdx.get(el.a);
          const ib = nIdx.get(el.b);
          if (ia !== undefined) { zr[ia] -= srcRe; zi[ia] -= srcIm; }
          if (ib !== undefined) { zr[ib] += srcRe; zi[ib] += srcIm; }
        }
      } else if (el.type === "V") {
        const row = numNodes + vCursor++;
        const ia = nIdx.get(el.a);
        const ib = nIdx.get(el.b);
        if (ia !== undefined) {
          Ar[ia * dim + row] += 1;
          Ar[row * dim + ia] += 1;
        }
        if (ib !== undefined) {
          Ar[ib * dim + row] -= 1;
          Ar[row * dim + ib] -= 1;
        }
        if (el.id === sourceEl.id) {
          zr[row] = srcRe;
          zi[row] = srcIm;
        }
      } else if (el.type === "L") {
        const row = numNodes + numV + lCursor++;
        const ia = nIdx.get(el.a);
        const ib = nIdx.get(el.b);
        if (ia !== undefined) {
          Ar[ia * dim + row] += 1;
          Ar[row * dim + ia] += 1;
        }
        if (ib !== undefined) {
          Ar[ib * dim + row] -= 1;
          Ar[row * dim + ib] -= 1;
        }
        // Va - Vb - j * omega * L * I_L = 0
        Ai[row * dim + row] -= omega * el.value;
      }
    }

    const sol = solveComplexLinearSystem(Ar, Ai, zr, zi, dim);
    if (!sol.ok) {
      return { ok: false, reason: sol.reason, freqHz, detail: sol };
    }

    const vOutRe = outIdx < 0 ? 0 : sol.xr[outIdx];
    const vOutIm = outIdx < 0 ? 0 : sol.xi[outIdx];

    // Normalized transfer function H(jw) = V_out / S_in
    const hRe = (vOutRe * srcRe + vOutIm * srcIm) / srcDen;
    const hIm = (vOutIm * srcRe - vOutRe * srcIm) / srcDen;
    const magnitude = Math.hypot(hRe, hIm);
    const magnitudeDb = 20 * Math.log10(Math.max(1e-300, magnitude));
    const phaseDeg = (Math.atan2(hIm, hRe) * 180) / Math.PI;

    if (magnitudeDb > peakGainDb) {
      peakGainDb = magnitudeDb;
      peakFreqHz = freqHz;
    }

    sweepPoints.push({
      freqHz,
      omegaRadS: omega,
      re: hRe,
      im: hIm,
      vOutRe,
      vOutIm,
      magnitude,
      magnitudeDb,
      phaseDeg,
    });
  }

  // Estimate -3 dB cutoff frequency relative to peak passband gain via log-frequency interpolation
  const targetDb = peakGainDb - 3.010299956639812;
  let cutoff3dBHz = null;
  for (let i = 0; i + 1 < sweepPoints.length; i++) {
    const a = sweepPoints[i];
    const b = sweepPoints[i + 1];
    const da = a.magnitudeDb - targetDb;
    const db = b.magnitudeDb - targetDb;
    if ((da >= 0 && db <= 0) || (da <= 0 && db >= 0)) {
      const span = b.magnitudeDb - a.magnitudeDb;
      const t = Math.abs(span) > EPS ? (targetDb - a.magnitudeDb) / span : 0.5;
      if (a.freqHz > 0 && b.freqHz > 0) {
        cutoff3dBHz = 10 ** (Math.log10(a.freqHz) + t * (Math.log10(b.freqHz) - Math.log10(a.freqHz)));
      } else {
        cutoff3dBHz = a.freqHz + t * (b.freqHz - a.freqHz);
      }
      break;
    }
  }

  return {
    ok: true,
    sourceId: sourceEl.id,
    outputNode,
    points: sweepPoints,
    peakGainDb,
    peakFreqHz,
    cutoff3dBHz,
  };
}
