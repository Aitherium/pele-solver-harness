/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * 3D Euler-Bernoulli Space Frame Direct Stiffness FEA Solver & Sparse CSR PCG Linear Solver.
 *
 * Implements:
 *   - Full 6 DOF/node 3D frame element (ux, uy, uz, rx, ry, rz) with 12x12 local stiffness matrix:
 *       * Axial stiffness EA / L
 *       * Saint-Venant torsional stiffness GJ / L
 *       * Biaxial Euler-Bernoulli bending EIy (x-z plane) and EIz (x-y plane)
 *       * Exact 3D local-to-global transformation with roll angle and vertical-member handling
 *       * Consistent fixed-end forces for uniform distributed loads & optional self-weight
 *   - Sparse Compressed Sparse Row (CSR) builder & Symmetric Preconditioned Conjugate Gradient
 *     (`solveSymmetricCG`, Symmetric Gauss-Seidel / Jacobi preconditioning) for large SPD systems
 *   - Automatic dense LU (<= 120 free DOFs) vs Sparse CSR PCG (> 120 free DOFs) solver selection
 *   - Exact nodal displacements/rotations, support reactions, internal end forces/moments,
 *     combined / von Mises stress, utilization ratio, Factor of Safety, and total structural mass
 */

import { EPS, GRAVITY_STANDARD, solveLinearSystem } from "../core/math.mjs";
import { resolveMaterial, utilizationColorHex } from "./structural.mjs";

const DEFAULT_SPARSE_THRESHOLD = 120;

/* ── 1. Sparse CSR Matrix Utilities & Preconditioned Conjugate Gradient ──── */

/**
 * Build a sorted Compressed Sparse Row (CSR) matrix from coordinate (COO) triplets.
 * Duplicate (row, col) entries are summed deterministically.
 *
 * @param {number} n - Matrix dimension (n x n)
 * @param {Array<[number, number, number]>} entries - Array of [row, col, value]
 * @returns {{ n: number, nnz: number, rowPtr: Int32Array, colIdx: Int32Array, values: Float64Array, diag: Float64Array }}
 */
export function buildSparseCsr(n, entries) {
  const rowMaps = Array.from({ length: n }, () => new Map());
  for (let i = 0; i < entries.length; i++) {
    const r = entries[i][0];
    const c = entries[i][1];
    const v = entries[i][2];
    if (v === 0 || r < 0 || r >= n || c < 0 || c >= n) continue;
    const m = rowMaps[r];
    m.set(c, (m.get(c) ?? 0) + v);
  }

  const rowPtr = new Int32Array(n + 1);
  let nnz = 0;
  for (let r = 0; r < n; r++) {
    rowPtr[r] = nnz;
    nnz += rowMaps[r].size;
  }
  rowPtr[n] = nnz;

  const colIdx = new Int32Array(nnz);
  const values = new Float64Array(nnz);
  const diag = new Float64Array(n);

  let k = 0;
  for (let r = 0; r < n; r++) {
    const cols = [...rowMaps[r].keys()].sort((a, b) => a - b);
    for (let j = 0; j < cols.length; j++) {
      const c = cols[j];
      const v = rowMaps[r].get(c);
      colIdx[k] = c;
      values[k] = v;
      if (c === r) diag[r] = v;
      k++;
    }
  }

  return { n, nnz, rowPtr, colIdx, values, diag };
}

/** Convert a dense row-major Float64Array n x n matrix to CSR format. */
function denseToCsr(dense, n) {
  const entries = [];
  for (let r = 0; r < n; r++) {
    const off = r * n;
    for (let c = 0; c < n; c++) {
      const v = dense[off + c];
      if (v !== 0) entries.push([r, c, v]);
    }
  }
  return buildSparseCsr(n, entries);
}

/** Compute y = A * x for CSR matrix A. */
export function csrMatVec(csr, x, out = new Float64Array(csr.n)) {
  const { n, rowPtr, colIdx, values } = csr;
  for (let r = 0; r < n; r++) {
    let sum = 0;
    const start = rowPtr[r];
    const end = rowPtr[r + 1];
    for (let k = start; k < end; k++) {
      sum += values[k] * x[colIdx[k]];
    }
    out[r] = sum;
  }
  return out;
}

/**
 * Symmetric Gauss-Seidel (SSOR, omega = 1) preconditioner application:
 * solves M * z = r where M = (D + L) D^-1 (D + L^T).
 * Requires sorted column indices per row and strictly positive diagonal.
 */
function applySgsPreconditioner(csr, diag, r, z, tmp) {
  const { n, rowPtr, colIdx, values } = csr;
  // Forward solve: (D + L) * tmp = r
  for (let i = 0; i < n; i++) {
    let sum = r[i];
    const start = rowPtr[i];
    const end = rowPtr[i + 1];
    for (let k = start; k < end; k++) {
      const c = colIdx[k];
      if (c >= i) break;
      sum -= values[k] * tmp[c];
    }
    tmp[i] = sum / diag[i];
  }
  // Backward solve: (D + U) * z = D * tmp
  for (let i = n - 1; i >= 0; i--) {
    let sum = diag[i] * tmp[i];
    const start = rowPtr[i];
    const end = rowPtr[i + 1];
    for (let k = end - 1; k >= start; k--) {
      const c = colIdx[k];
      if (c <= i) break;
      sum -= values[k] * z[c];
    }
    z[i] = sum / diag[i];
  }
}

/**
 * Solve Symmetric Positive Definite (SPD) linear system A * x = b using
 * Preconditioned Conjugate Gradient (PCG).
 *
 * Accepts either a Sparse CSR object `{ n, rowPtr, colIdx, values, diag? }`
 * or a dense row-major `Float64Array`/`Array` of length `b.length * b.length`.
 *
 * @param {object|Float64Array|number[]} A
 * @param {Float64Array|number[]} b
 * @param {object} [options]
 * @returns {{ ok: boolean, x?: Float64Array, iterations?: number, residual?: number, relativeResidual?: number, reason?: string }}
 */
export function solveSymmetricCG(A, b, options = {}) {
  const n = b.length;
  if (n === 0) {
    return { ok: true, x: new Float64Array(0), iterations: 0, residual: 0, relativeResidual: 0 };
  }

  let csr;
  if (A && A.rowPtr && A.colIdx && A.values) {
    csr = A;
  } else if (A && A.length === n * n) {
    csr = denseToCsr(A, n);
  } else {
    return { ok: false, reason: "invalid_matrix_format" };
  }

  const tol = options.tol ?? 1e-10;
  const maxIterations = Math.max(10, options.maxIterations ?? Math.max(2000, n * 10));
  const precondMode = options.preconditioner ?? "sgs"; // "sgs" | "jacobi" | "none"

  const diag = csr.diag ? csr.diag : new Float64Array(n);
  if (!csr.diag) {
    for (let i = 0; i < n; i++) {
      for (let k = csr.rowPtr[i]; k < csr.rowPtr[i + 1]; k++) {
        if (csr.colIdx[k] === i) {
          diag[i] = csr.values[k];
          break;
        }
      }
    }
  }

  for (let i = 0; i < n; i++) {
    if (!Number.isFinite(diag[i]) || diag[i] <= 1e-18) {
      return { ok: false, reason: "non_positive_diagonal_or_singular", singularRow: i };
    }
  }

  const x = options.x0 ? Float64Array.from(options.x0) : new Float64Array(n);
  const r = new Float64Array(n);
  const z = new Float64Array(n);
  const p = new Float64Array(n);
  const Ap = new Float64Array(n);
  const tmp = new Float64Array(n);

  let bNormSq = 0;
  for (let i = 0; i < n; i++) bNormSq += b[i] * b[i];
  const bNorm = Math.sqrt(bNormSq);
  if (bNorm === 0) {
    return { ok: true, x: new Float64Array(n), iterations: 0, residual: 0, relativeResidual: 0 };
  }

  if (options.x0) {
    csrMatVec(csr, x, Ap);
    for (let i = 0; i < n; i++) r[i] = b[i] - Ap[i];
  } else {
    for (let i = 0; i < n; i++) r[i] = b[i];
  }

  const applyPrecond = (rin, zout) => {
    if (precondMode === "sgs") {
      applySgsPreconditioner(csr, diag, rin, zout, tmp);
    } else if (precondMode === "jacobi") {
      for (let i = 0; i < n; i++) zout[i] = rin[i] / diag[i];
    } else {
      for (let i = 0; i < n; i++) zout[i] = rin[i];
    }
  };

  applyPrecond(r, z);
  for (let i = 0; i < n; i++) p[i] = z[i];

  let rzOld = 0;
  for (let i = 0; i < n; i++) rzOld += r[i] * z[i];

  const targetRes = tol * bNorm;
  let iter = 0;
  let converged = false;

  for (; iter < maxIterations; iter++) {
    csrMatVec(csr, p, Ap);

    let pAp = 0;
    for (let i = 0; i < n; i++) pAp += p[i] * Ap[i];
    if (!Number.isFinite(pAp) || pAp <= 1e-30) {
      if (Math.abs(rzOld) <= targetRes * targetRes) {
        converged = true;
        break;
      }
      return { ok: false, reason: "matrix_not_positive_definite", iterations: iter };
    }

    const alpha = rzOld / pAp;
    let rNormSq = 0;
    for (let i = 0; i < n; i++) {
      x[i] += alpha * p[i];
      r[i] -= alpha * Ap[i];
      rNormSq += r[i] * r[i];
    }

    const rNorm = Math.sqrt(rNormSq);
    if (!Number.isFinite(rNorm)) {
      return { ok: false, reason: "cg_diverged", iterations: iter + 1 };
    }
    if (rNorm <= targetRes) {
      iter++;
      converged = true;
      break;
    }

    applyPrecond(r, z);
    let rzNew = 0;
    for (let i = 0; i < n; i++) rzNew += r[i] * z[i];
    if (!Number.isFinite(rzNew) || Math.abs(rzOld) <= 1e-300) {
      return { ok: false, reason: "cg_breakdown", iterations: iter + 1 };
    }

    const beta = rzNew / rzOld;
    for (let i = 0; i < n; i++) p[i] = z[i] + beta * p[i];
    rzOld = rzNew;
  }

  // Verify true residual ||A*x - b||
  csrMatVec(csr, x, Ap);
  let maxRes = 0;
  let trueResSq = 0;
  for (let i = 0; i < n; i++) {
    if (!Number.isFinite(x[i])) {
      return { ok: false, reason: "non_finite_solution", iterations: iter };
    }
    const diff = Ap[i] - b[i];
    const absDiff = Math.abs(diff);
    if (absDiff > maxRes) maxRes = absDiff;
    trueResSq += diff * diff;
  }
  const relRes = Math.sqrt(trueResSq) / bNorm;

  if (!converged && relRes > Math.max(tol * 100, 1e-6)) {
    return {
      ok: false,
      reason: "cg_did_not_converge",
      iterations: iter,
      residual: maxRes,
      relativeResidual: relRes,
    };
  }

  return {
    ok: true,
    x,
    iterations: iter,
    residual: maxRes,
    relativeResidual: relRes,
  };
}

/* ── 2. 3D Space Frame Element Formulation ───────────────────────────────── */

/**
 * Compute orthonormal right-handed 3x3 direction cosine matrix R (row-major, length 9)
 * transforming global 3-vectors to local member coordinates (v_local = R * v_global).
 *
 * Rows of R are:
 *   row 0 = ex (along member A -> B)
 *   row 1 = ey (local strong/vertical axis, rotated by rollRad about ex)
 *   row 2 = ez = ex x ey (local lateral axis)
 */
export function buildMemberOrientation3D(dx, dy, dz, rollRad = 0, refUp = null) {
  const L = Math.hypot(dx, dy, dz);
  if (L <= EPS) return null;

  const ex0 = dx / L;
  const ex1 = dy / L;
  const ex2 = dz / L;

  let ez0x, ez0y, ez0z;
  let upX = 0, upY = 1, upZ = 0;
  if (refUp && refUp.length === 3) {
    const uLen = Math.hypot(refUp[0], refUp[1], refUp[2]);
    if (uLen > EPS) {
      upX = refUp[0] / uLen;
      upY = refUp[1] / uLen;
      upZ = refUp[2] / uLen;
    }
  }

  // ez0 = ex x up
  ez0x = ex1 * upZ - ex2 * upY;
  ez0y = ex2 * upX - ex0 * upZ;
  ez0z = ex0 * upY - ex1 * upX;
  let ezLen = Math.hypot(ez0x, ez0y, ez0z);

  if (ezLen < 1e-6) {
    // Member is nearly parallel to refUp (e.g. vertical column along +/- Y):
    // align ez0 with global +Z so right-handed ey0 = ez0 x ex lies in X-Z plane.
    const altX = 0, altY = 0, altZ = 1;
    const dot = ex0 * altX + ex1 * altY + ex2 * altZ;
    ez0x = altX - dot * ex0;
    ez0y = altY - dot * ex1;
    ez0z = altZ - dot * ex2;
    ezLen = Math.hypot(ez0x, ez0y, ez0z);
    if (ezLen < 1e-6) {
      // Fallback if ex was somehow parallel to both refUp and +Z
      ez0x = 1; ez0y = 0; ez0z = 0;
      ezLen = 1;
    }
  }
  ez0x /= ezLen;
  ez0y /= ezLen;
  ez0z /= ezLen;

  // ey0 = ez0 x ex (guaranteed unit and right-handed: ex x ey0 = ez0)
  const ey0x = ez0y * ex2 - ez0z * ex1;
  const ey0y = ez0z * ex0 - ez0x * ex2;
  const ey0z = ez0x * ex1 - ez0y * ex0;

  const c = Math.cos(rollRad);
  const s = Math.sin(rollRad);

  // Rotate (ey0, ez0) about ex by rollRad
  const eyx = c * ey0x + s * ez0x;
  const eyy = c * ey0y + s * ez0y;
  const eyz = c * ey0z + s * ez0z;

  const ezx = -s * ey0x + c * ez0x;
  const ezy = -s * ey0y + c * ez0y;
  const ezz = -s * ey0z + c * ez0z;

  return new Float64Array([
    ex0, ex1, ex2,
    eyx, eyy, eyz,
    ezx, ezy, ezz,
  ]);
}

/**
 * Assemble the 12x12 local stiffness matrix (flat row-major Float64Array(144))
 * for a 3D Euler-Bernoulli space frame element.
 *
 * Local DOF order:
 *   Node A: [0:ux, 1:uy, 2:uz, 3:rx, 4:ry, 5:rz]
 *   Node B: [6:ux, 7:uy, 8:uz, 9:rx, 10:ry, 11:rz]
 *
 * Sign conventions (right-handed x', y', z'):
 *   - Bending in x'-y' plane (uy, rz) uses EIz with slope duy/dx = +rz
 *   - Bending in x'-z' plane (uz, ry) uses EIy with slope duz/dx = -ry
 */
export function buildLocalStiffness3D(E, G, A, Iy, Iz, J, L) {
  const k = new Float64Array(144);
  const L2 = L * L;
  const L3 = L2 * L;

  const ka = (E * A) / L;
  const kt = (G * J) / L;

  // x-y bending (about z axis -> Iz)
  const az1 = (12 * E * Iz) / L3;
  const az2 = (6 * E * Iz) / L2;
  const az3 = (4 * E * Iz) / L;
  const az4 = (2 * E * Iz) / L;

  // x-z bending (about y axis -> Iy)
  const ay1 = (12 * E * Iy) / L3;
  const ay2 = (6 * E * Iy) / L2;
  const ay3 = (4 * E * Iy) / L;
  const ay4 = (2 * E * Iy) / L;

  const setSym = (r, c, val) => {
    k[r * 12 + c] = val;
    k[c * 12 + r] = val;
  };

  // Axial (0, 6)
  setSym(0, 0, ka);
  setSym(0, 6, -ka);
  setSym(6, 6, ka);

  // Torsion (3, 9)
  setSym(3, 3, kt);
  setSym(3, 9, -kt);
  setSym(9, 9, kt);

  // Bending in x'-y' plane: (1: uy_a, 5: rz_a, 7: uy_b, 11: rz_b)
  setSym(1, 1, az1);
  setSym(1, 5, az2);
  setSym(1, 7, -az1);
  setSym(1, 11, az2);
  setSym(5, 5, az3);
  setSym(5, 7, -az2);
  setSym(5, 11, az4);
  setSym(7, 7, az1);
  setSym(7, 11, -az2);
  setSym(11, 11, az3);

  // Bending in x'-z' plane: (2: uz_a, 4: ry_a, 8: uz_b, 10: ry_b)
  setSym(2, 2, ay1);
  setSym(2, 4, -ay2);
  setSym(2, 8, -ay1);
  setSym(2, 10, -ay2);
  setSym(4, 4, ay3);
  setSym(4, 8, ay2);
  setSym(4, 10, ay4);
  setSym(8, 8, ay1);
  setSym(8, 10, ay2);
  setSym(10, 10, ay3);

  return k;
}

/**
 * Transform 12x12 local stiffness matrix to global coordinates:
 * K_global = T^T * K_local * T where T = block_diag(R, R, R, R).
 */
function transformStiffnessToGlobal(kLocal, R) {
  // Exploit block-diagonal structure of T = diag(R, R, R, R):
  // Each 3x3 block (bi, bj) of K_global is R^T * K_local(bi, bj) * R.
  const kGlobal = new Float64Array(144);
  const tmp = new Float64Array(9);

  for (let bi = 0; bi < 4; bi++) {
    const rOff = bi * 3;
    for (let bj = 0; bj < 4; bj++) {
      const cOff = bj * 3;
      // tmp = K_block * R
      for (let i = 0; i < 3; i++) {
        const k0 = kLocal[(rOff + i) * 12 + cOff + 0];
        const k1 = kLocal[(rOff + i) * 12 + cOff + 1];
        const k2 = kLocal[(rOff + i) * 12 + cOff + 2];
        tmp[i * 3 + 0] = k0 * R[0] + k1 * R[3] + k2 * R[6];
        tmp[i * 3 + 1] = k0 * R[1] + k1 * R[4] + k2 * R[7];
        tmp[i * 3 + 2] = k0 * R[2] + k1 * R[5] + k2 * R[8];
      }
      // K_global_block = R^T * tmp
      for (let i = 0; i < 3; i++) {
        const r0 = R[0 * 3 + i];
        const r1 = R[1 * 3 + i];
        const r2 = R[2 * 3 + i];
        const row = (rOff + i) * 12 + cOff;
        kGlobal[row + 0] = r0 * tmp[0] + r1 * tmp[3] + r2 * tmp[6];
        kGlobal[row + 1] = r0 * tmp[1] + r1 * tmp[4] + r2 * tmp[7];
        kGlobal[row + 2] = r0 * tmp[2] + r1 * tmp[5] + r2 * tmp[8];
      }
    }
  }
  return kGlobal;
}

/** Transform a 12-vector from global to local (T * v) using 3x3 block R. */
function vec12GlobalToLocal(R, vGlobal, out = new Float64Array(12)) {
  for (let b = 0; b < 4; b++) {
    const o = b * 3;
    const x = vGlobal[o], y = vGlobal[o + 1], z = vGlobal[o + 2];
    out[o + 0] = R[0] * x + R[1] * y + R[2] * z;
    out[o + 1] = R[3] * x + R[4] * y + R[5] * z;
    out[o + 2] = R[6] * x + R[7] * y + R[8] * z;
  }
  return out;
}

/** Transform a 12-vector from local to global (T^T * v) using 3x3 block R. */
function vec12LocalToGlobal(R, vLocal, out = new Float64Array(12)) {
  for (let b = 0; b < 4; b++) {
    const o = b * 3;
    const x = vLocal[o], y = vLocal[o + 1], z = vLocal[o + 2];
    out[o + 0] = R[0] * x + R[3] * y + R[6] * z;
    out[o + 1] = R[1] * x + R[4] * y + R[7] * z;
    out[o + 2] = R[2] * x + R[5] * y + R[8] * z;
  }
  return out;
}

/* ── 3. Main 3D Space Frame Solver ───────────────────────────────────────── */

/**
 * Solve a 3D Euler-Bernoulli Space Frame via Direct Stiffness Method (6 DOF/node).
 *
 * Input model:
 *   nodes: [{ id, x, y, z, fix?: boolean | [ux, uy, uz, rx, ry, rz] }]
 *   members: [{
 *     id?, a, b, area?, I?, Iy?, Iz?, J?,
 *     rollRad?, rollDeg?, up?,
 *     sectionHalfHeight?, sectionHalfWidth?, torsionRadius?,
 *     material?, wLocalX?, wLocalY?, wLocalZ?
 *   }]
 *   loads: [{ node, fx?, fy?, fz?, mx?, my?, mz? }]
 *
 * Options:
 *   includeSelfWeight?: boolean (default false)
 *   gravity?: number (default 9.80665 m/s^2, downward along -Y)
 *   sparseThreshold?: number (default 120 free DOFs)
 *   solver?: "auto" | "dense" | "cg" (default "auto")
 *   cgTol?: number (default 1e-10)
 *   cgMaxIterations?: number
 *   preconditioner?: "sgs" | "jacobi" | "none" (default "sgs")
 */
export function solveFrame3D(model, options = {}) {
  const nodes = model?.nodes || [];
  const members = model?.members || [];
  const loads = model?.loads || [];
  const nNodes = nodes.length;
  const totalDof = nNodes * 6;

  if (nNodes === 0 || members.length === 0) {
    return { ok: false, reason: "empty_frame_model" };
  }

  const includeSelfWeight = Boolean(options.includeSelfWeight);
  const g = options.gravity ?? GRAVITY_STANDARD;
  const sparseThreshold = options.sparseThreshold ?? DEFAULT_SPARSE_THRESHOLD;
  const solverMode = options.solver ?? "auto";

  const nodeIndex = new Map();
  nodes.forEach((n, i) => nodeIndex.set(n.id ?? i, i));

  const fixed = new Uint8Array(totalDof);
  for (let i = 0; i < nNodes; i++) {
    const fix = nodes[i].fix;
    if (fix === true) {
      for (let d = 0; d < 6; d++) fixed[i * 6 + d] = 1;
    } else if (Array.isArray(fix)) {
      for (let d = 0; d < 6; d++) {
        if (fix[d]) fixed[i * 6 + d] = 1;
      }
    }
  }

  // Partition free DOFs
  const freeDofs = [];
  const freeMap = new Int32Array(totalDof).fill(-1);
  for (let i = 0; i < totalDof; i++) {
    if (!fixed[i]) {
      freeMap[i] = freeDofs.length;
      freeDofs.push(i);
    }
  }
  const nf = freeDofs.length;

  // External nodal force vector (all DOFs)
  const F = new Float64Array(totalDof);
  for (const l of loads) {
    const ni = nodeIndex.get(l.node);
    if (ni === undefined) continue;
    const base = ni * 6;
    F[base + 0] += l.fx ?? 0;
    F[base + 1] += l.fy ?? 0;
    F[base + 2] += l.fz ?? 0;
    F[base + 3] += l.mx ?? 0;
    F[base + 4] += l.my ?? 0;
    F[base + 5] += l.mz ?? 0;
  }

  const useSparse = solverMode === "cg" || (solverMode === "auto" && nf > sparseThreshold);
  const KffDense = useSparse ? null : new Float64Array(nf * nf);
  const csrEntries = useSparse ? [] : null;

  let totalMassKg = 0;
  const elemData = [];

  for (let mi = 0; mi < members.length; mi++) {
    const m = members[mi];
    const ia = nodeIndex.get(m.a);
    const ib = nodeIndex.get(m.b);
    if (ia === undefined || ib === undefined || ia === ib) {
      return { ok: false, reason: `invalid_frame3d_member:${m.id ?? mi}` };
    }

    const na = nodes[ia];
    const nb = nodes[ib];
    const dx = (nb.x ?? 0) - (na.x ?? 0);
    const dy = (nb.y ?? 0) - (na.y ?? 0);
    const dz = (nb.z ?? 0) - (na.z ?? 0);
    const L = Math.hypot(dx, dy, dz);
    if (L <= EPS) {
      return { ok: false, reason: `zero_length_member:${m.id ?? mi}` };
    }

    const mat = resolveMaterial(m.material);
    const E = Math.max(EPS, mat.E);
    const G = Math.max(EPS, mat.G ?? E / (2 * (1 + (mat.nu ?? 0.3))));
    const A = Math.max(EPS, m.area ?? 1e-3);
    const defaultI = (A * A) / (4 * Math.PI);
    const Iz = Math.max(EPS, m.Iz ?? m.I ?? defaultI);
    const Iy = Math.max(EPS, m.Iy ?? m.I ?? Iz);
    const J = Math.max(EPS, m.J ?? (Iy + Iz));

    const cy = Math.max(EPS, m.sectionHalfHeight ?? Math.sqrt((3 * Iz) / A));
    const cz = Math.max(EPS, m.sectionHalfWidth ?? Math.sqrt((3 * Iy) / A));
    const rTorsion = Math.max(EPS, m.torsionRadius ?? Math.max(cy, cz));

    const massKg = mat.rho * A * L;
    totalMassKg += massKg;

    const rollRad = m.rollRad ?? ((m.rollDeg ?? 0) * Math.PI) / 180;
    const R = buildMemberOrientation3D(dx, dy, dz, rollRad, m.up || null);
    if (!R) return { ok: false, reason: `degenerate_orientation:${m.id ?? mi}` };

    const kLocal = buildLocalStiffness3D(E, G, A, Iy, Iz, J, L);
    const kGlobal = transformStiffnessToGlobal(kLocal, R);

    const dofs = [
      ia * 6 + 0, ia * 6 + 1, ia * 6 + 2, ia * 6 + 3, ia * 6 + 4, ia * 6 + 5,
      ib * 6 + 0, ib * 6 + 1, ib * 6 + 2, ib * 6 + 3, ib * 6 + 4, ib * 6 + 5,
    ];

    // Assemble into free-DOF stiffness matrix
    for (let i = 0; i < 12; i++) {
      const fi = freeMap[dofs[i]];
      if (fi < 0) continue;
      const rowOff = i * 12;
      for (let j = 0; j < 12; j++) {
        const fj = freeMap[dofs[j]];
        if (fj < 0) continue;
        const val = kGlobal[rowOff + j];
        if (val === 0) continue;
        if (useSparse) {
          csrEntries.push([fi, fj, val]);
        } else {
          KffDense[fi * nf + fj] += val;
        }
      }
    }

    // Consistent fixed-end forces for uniform local distributed loads + optional self-weight
    let wx = m.wLocalX ?? 0;
    let wy = m.wLocalY ?? 0;
    let wz = m.wLocalZ ?? 0;
    if (includeSelfWeight) {
      // Global self-weight per unit length: [0, -rho * A * g, 0] -> project into local frame
      const wGlobalY = -mat.rho * A * g;
      wx += R[1] * wGlobalY;
      wy += R[4] * wGlobalY;
      wz += R[7] * wGlobalY;
    }

    const feLocal = new Float64Array(12);
    if (wx !== 0 || wy !== 0 || wz !== 0) {
      const L2 = L * L;
      feLocal[0] = (wx * L) / 2;
      feLocal[1] = (wy * L) / 2;
      feLocal[2] = (wz * L) / 2;
      feLocal[3] = 0;
      feLocal[4] = -(wz * L2) / 12;
      feLocal[5] = (wy * L2) / 12;
      feLocal[6] = (wx * L) / 2;
      feLocal[7] = (wy * L) / 2;
      feLocal[8] = (wz * L) / 2;
      feLocal[9] = 0;
      feLocal[10] = (wz * L2) / 12;
      feLocal[11] = -(wy * L2) / 12;

      const feGlobal = vec12LocalToGlobal(R, feLocal);
      for (let i = 0; i < 12; i++) {
        F[dofs[i]] += feGlobal[i];
      }
    }

    elemData.push({
      id: m.id ?? `f3d_${mi}`,
      a: m.a,
      b: m.b,
      L,
      A,
      Iy,
      Iz,
      J,
      cy,
      cz,
      rTorsion,
      mat,
      massKg,
      R,
      kLocal,
      dofs,
      feLocal,
    });
  }

  // Extract RHS for free DOFs
  const Ff = new Float64Array(nf);
  for (let i = 0; i < nf; i++) Ff[i] = F[freeDofs[i]];

  let sol;
  let solverUsed;
  let nnz = 0;
  let iterations = 1;

  if (nf === 0) {
    sol = { ok: true, x: new Float64Array(0), residual: 0 };
    solverUsed = "trivial";
  } else if (useSparse) {
    const csr = buildSparseCsr(nf, csrEntries);
    nnz = csr.nnz;
    sol = solveSymmetricCG(csr, Ff, {
      tol: options.cgTol ?? 1e-10,
      maxIterations: options.cgMaxIterations,
      preconditioner: options.preconditioner ?? "sgs",
    });
    solverUsed = "sparse-cg";
    iterations = sol.iterations ?? 0;
  } else {
    nnz = nf * nf;
    sol = solveLinearSystem(KffDense, Ff, nf, 1e-12);
    solverUsed = "dense-lu";
  }

  if (!sol.ok) {
    return {
      ok: false,
      reason: "unstable_frame3d",
      solverUsed,
      detail: sol,
      totalMassKg,
    };
  }

  // Assemble full displacement vector u
  const u = new Float64Array(totalDof);
  for (let i = 0; i < nf; i++) u[freeDofs[i]] = sol.x[i];

  // Nodal displacements and rotations
  let maxDisplacementM = 0;
  let maxRotationRad = 0;
  const displacements = nodes.map((n, i) => {
    const base = i * 6;
    const ux = u[base + 0];
    const uy = u[base + 1];
    const uz = u[base + 2];
    const rx = u[base + 3];
    const ry = u[base + 4];
    const rz = u[base + 5];
    const mag = Math.hypot(ux, uy, uz);
    const rotMag = Math.hypot(rx, ry, rz);
    if (mag > maxDisplacementM) maxDisplacementM = mag;
    if (rotMag > maxRotationRad) maxRotationRad = rotMag;
    return {
      node: n.id ?? i,
      ux,
      uy,
      uz,
      rx,
      ry,
      rz,
      magnitude: mag,
      rotationMagnitude: rotMag,
    };
  });

  // Member internal forces, stresses, utilization, and global reaction accumulation
  // R_global = sum_e (T^T * (kLocal * uLocal - feLocal)) - F_nodal
  // Note: F already includes sum_e (T^T * feLocal), so K*u - F = sum_e (T^T * kLocal * uLocal) - F
  const KuGlobal = new Float64Array(totalDof);
  let maxUtilization = 0;
  let minSafetyFactor = Infinity;
  let yieldedCount = 0;

  const uElemGlobal = new Float64Array(12);
  const uElemLocal = new Float64Array(12);
  const kUlocal = new Float64Array(12);
  const kUglobal = new Float64Array(12);

  const memberResults = elemData.map((e) => {
    for (let i = 0; i < 12; i++) uElemGlobal[i] = u[e.dofs[i]];
    vec12GlobalToLocal(e.R, uElemGlobal, uElemLocal);

    const fLocal = new Float64Array(12);
    for (let i = 0; i < 12; i++) {
      let s = 0;
      const off = i * 12;
      for (let j = 0; j < 12; j++) s += e.kLocal[off + j] * uElemLocal[j];
      kUlocal[i] = s;
      fLocal[i] = s - e.feLocal[i];
    }

    vec12LocalToGlobal(e.R, kUlocal, kUglobal);
    for (let i = 0; i < 12; i++) KuGlobal[e.dofs[i]] += kUglobal[i];

    // Internal member forces (positive axial = tension, positive torsion = +x' at B)
    const axialForceN = fLocal[6];
    const torsionNm = fLocal[9];
    const shearYN = Math.max(Math.abs(fLocal[1]), Math.abs(fLocal[7]));
    const shearZN = Math.max(Math.abs(fLocal[2]), Math.abs(fLocal[8]));
    const momentYNm = Math.max(Math.abs(fLocal[4]), Math.abs(fLocal[10]));
    const momentZNm = Math.max(Math.abs(fLocal[5]), Math.abs(fLocal[11]));

    // Combined extreme-fiber normal stress + torsional & transverse shear -> von Mises
    const axialStressPa = Math.abs(axialForceN) / e.A;
    const bendingStressYPa = (momentZNm * e.cy) / e.Iz;
    const bendingStressZPa = (momentYNm * e.cz) / e.Iy;
    const normalStressPa = axialStressPa + bendingStressYPa + bendingStressZPa;
    const torsionShearPa = (Math.abs(torsionNm) * e.rTorsion) / e.J;
    const transverseShearPa = Math.hypot(shearYN, shearZN) / e.A;
    const shearStressPa = torsionShearPa + transverseShearPa;
    const vonMisesPa = Math.sqrt(normalStressPa * normalStressPa + 3 * shearStressPa * shearStressPa);

    const allowStress = axialForceN >= 0 ? e.mat.yieldTension : e.mat.yieldCompression;
    const utilization = vonMisesPa / Math.max(EPS, allowStress);
    const safetyFactor = utilization > EPS ? 1 / utilization : Infinity;
    const yielded = utilization >= 1.0;

    if (utilization > maxUtilization) maxUtilization = utilization;
    if (safetyFactor < minSafetyFactor) minSafetyFactor = safetyFactor;
    if (yielded) yieldedCount++;

    return {
      id: e.id,
      a: e.a,
      b: e.b,
      lengthM: e.L,
      areaM2: e.A,
      massKg: e.massKg,
      axialForceN,
      shearYN,
      shearZN,
      torsionNm,
      momentYNm,
      momentZNm,
      endForcesLocal: Array.from(fLocal),
      axialStressPa,
      bendingStressPa: bendingStressYPa + bendingStressZPa,
      torsionShearPa,
      shearStressPa,
      combinedStressPa: vonMisesPa,
      vonMisesPa,
      utilization,
      safetyFactor,
      yielded,
      colorHex: utilizationColorHex(utilization),
    };
  });

  // Support reactions R = K * u - F on fixed DOFs
  const reactions = [];
  for (let i = 0; i < nNodes; i++) {
    const base = i * 6;
    let hasFixed = false;
    const force = [0, 0, 0];
    const moment = [0, 0, 0];
    for (let d = 0; d < 6; d++) {
      if (fixed[base + d]) {
        hasFixed = true;
        const rx = KuGlobal[base + d] - F[base + d];
        if (d < 3) force[d] = rx;
        else moment[d - 3] = rx;
      }
    }
    if (hasFixed) {
      reactions.push({
        node: nodes[i].id ?? i,
        force,
        moment,
      });
    }
  }

  return {
    ok: true,
    dim: 3,
    dofPerNode: 6,
    totalDof,
    freeDofCount: nf,
    solverUsed,
    iterations,
    nnz,
    residual: sol.residual,
    relativeResidual: sol.relativeResidual ?? 0,
    totalMassKg,
    maxDisplacementM,
    maxRotationRad,
    maxUtilization,
    minSafetyFactor,
    yieldedCount,
    stable: yieldedCount === 0,
    displacements,
    reactions,
    members: memberResults,
  };
}
