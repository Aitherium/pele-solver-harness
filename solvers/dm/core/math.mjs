/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Core deterministic 3D math, linear algebra, and spatial primitives.
 * Pure ESM with zero external dependencies and deterministic floating-point operations.
 */

export const EPS = 1e-9;
export const GRAVITY_STANDARD = 9.80665; // m/s^2 (ISO 80000-3)

export function clamp(v, min, max) {
  return v < min ? min : v > max ? max : v;
}

export function lerp(a, b, t) {
  return a + (b - a) * t;
}

export function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0 || 1), 0, 1);
  return t * t * (3 - 2 * t);
}

/* ── 3D Vector operations (plain [x, y, z] or Float64Array views) ────────── */

export function vec3(x = 0, y = 0, z = 0) {
  return [x, y, z];
}

export function v3Add(a, b, out = [0, 0, 0]) {
  out[0] = a[0] + b[0];
  out[1] = a[1] + b[1];
  out[2] = a[2] + b[2];
  return out;
}

export function v3Sub(a, b, out = [0, 0, 0]) {
  out[0] = a[0] - b[0];
  out[1] = a[1] - b[1];
  out[2] = a[2] - b[2];
  return out;
}

export function v3Scale(a, s, out = [0, 0, 0]) {
  out[0] = a[0] * s;
  out[1] = a[1] * s;
  out[2] = a[2] * s;
  return out;
}

export function v3AddScaled(a, b, s, out = [0, 0, 0]) {
  out[0] = a[0] + b[0] * s;
  out[1] = a[1] + b[1] * s;
  out[2] = a[2] + b[2] * s;
  return out;
}

export function v3Dot(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

export function v3Cross(a, b, out = [0, 0, 0]) {
  const ax = a[0], ay = a[1], az = a[2];
  const bx = b[0], by = b[1], bz = b[2];
  out[0] = ay * bz - az * by;
  out[1] = az * bx - ax * bz;
  out[2] = ax * by - ay * bx;
  return out;
}

export function v3LenSq(a) {
  return a[0] * a[0] + a[1] * a[1] + a[2] * a[2];
}

export function v3Len(a) {
  return Math.hypot(a[0], a[1], a[2]);
}

export function v3Norm(a, out = [0, 0, 0]) {
  const len = Math.hypot(a[0], a[1], a[2]);
  if (len > EPS) {
    const inv = 1 / len;
    out[0] = a[0] * inv;
    out[1] = a[1] * inv;
    out[2] = a[2] * inv;
  } else {
    out[0] = 0;
    out[1] = 0;
    out[2] = 0;
  }
  return out;
}

export function v3Dist(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

export function v3Copy(a, out = [0, 0, 0]) {
  out[0] = a[0];
  out[1] = a[1];
  out[2] = a[2];
  return out;
}

/* ── Quaternions [x, y, z, w] ────────────────────────────────────────────── */

export function quatIdentity() {
  return [0, 0, 0, 1];
}

export function quatNormalize(q, out = [0, 0, 0, 1]) {
  const len = Math.hypot(q[0], q[1], q[2], q[3]);
  if (len > EPS) {
    const inv = 1 / len;
    out[0] = q[0] * inv;
    out[1] = q[1] * inv;
    out[2] = q[2] * inv;
    out[3] = q[3] * inv;
  } else {
    out[0] = 0; out[1] = 0; out[2] = 0; out[3] = 1;
  }
  return out;
}

export function quatFromAxisAngle(axis, angleRad, out = [0, 0, 0, 1]) {
  const len = Math.hypot(axis[0], axis[1], axis[2]);
  if (len <= EPS) {
    out[0] = 0; out[1] = 0; out[2] = 0; out[3] = 1;
    return out;
  }
  const half = angleRad * 0.5;
  const s = Math.sin(half) / len;
  out[0] = axis[0] * s;
  out[1] = axis[1] * s;
  out[2] = axis[2] * s;
  out[3] = Math.cos(half);
  return out;
}

export function quatMul(a, b, out = [0, 0, 0, 1]) {
  const ax = a[0], ay = a[1], az = a[2], aw = a[3];
  const bx = b[0], by = b[1], bz = b[2], bw = b[3];
  out[0] = aw * bx + ax * bw + ay * bz - az * by;
  out[1] = aw * by - ax * bz + ay * bw + az * bx;
  out[2] = aw * bz + ax * by - ay * bx + az * bw;
  out[3] = aw * bw - ax * bx - ay * by - az * bz;
  return out;
}

export function quatConjugate(q, out = [0, 0, 0, 1]) {
  out[0] = -q[0];
  out[1] = -q[1];
  out[2] = -q[2];
  out[3] = q[3];
  return out;
}

export function quatRotateVec3(q, v, out = [0, 0, 0]) {
  const qx = q[0], qy = q[1], qz = q[2], qw = q[3];
  const vx = v[0], vy = v[1], vz = v[2];
  const tx = 2 * (qy * vz - qz * vy);
  const ty = 2 * (qz * vx - qx * vz);
  const tz = 2 * (qx * vy - qy * vx);
  out[0] = vx + qw * tx + (qy * tz - qz * ty);
  out[1] = vy + qw * ty + (qz * tx - qx * tz);
  out[2] = vz + qw * tz + (qx * ty - qy * tx);
  return out;
}

export function quatInvRotateVec3(q, v, out = [0, 0, 0]) {
  const qx = -q[0], qy = -q[1], qz = -q[2], qw = q[3];
  const vx = v[0], vy = v[1], vz = v[2];
  const tx = 2 * (qy * vz - qz * vy);
  const ty = 2 * (qz * vx - qx * vz);
  const tz = 2 * (qx * vy - qy * vx);
  out[0] = vx + qw * tx + (qy * tz - qz * ty);
  out[1] = vy + qw * ty + (qz * tx - qx * tz);
  out[2] = vz + qw * tz + (qx * ty - qy * tx);
  return out;
}

/** Integrate orientation quaternion by world angular velocity omega over dt. */
export function quatIntegrate(q, omega, dt, out = [0, 0, 0, 1]) {
  const wx = omega[0], wy = omega[1], wz = omega[2];
  const qx = q[0], qy = q[1], qz = q[2], qw = q[3];
  const half = 0.5 * dt;
  const nx = qx + half * (wx * qw + wy * qz - wz * qy);
  const ny = qy + half * (wy * qw + wz * qx - wx * qz);
  const nz = qz + half * (wz * qw + wx * qy - wy * qx);
  const nw = qw + half * (-wx * qx - wy * qy - wz * qz);
  const len = Math.hypot(nx, ny, nz, nw);
  if (len > EPS) {
    const inv = 1 / len;
    out[0] = nx * inv;
    out[1] = ny * inv;
    out[2] = nz * inv;
    out[3] = nw * inv;
  } else {
    out[0] = 0; out[1] = 0; out[2] = 0; out[3] = 1;
  }
  return out;
}

/** 3x3 rotation matrix (row-major 9-element Float64Array) from unit quaternion. */
export function mat3FromQuat(q, out = new Float64Array(9)) {
  const x = q[0], y = q[1], z = q[2], w = q[3];
  const xx = x * x, yy = y * y, zz = z * z;
  const xy = x * y, xz = x * z, yz = y * z;
  const wx = w * x, wy = w * y, wz = w * z;
  out[0] = 1 - 2 * (yy + zz);
  out[1] = 2 * (xy - wz);
  out[2] = 2 * (xz + wy);
  out[3] = 2 * (xy + wz);
  out[4] = 1 - 2 * (xx + zz);
  out[5] = 2 * (yz - wx);
  out[6] = 2 * (xz - wy);
  out[7] = 2 * (yz + wx);
  out[8] = 1 - 2 * (xx + yy);
  return out;
}

/** Transform diagonal local inverse inertia I_local_inv into world frame: R * diag(invI) * R^T. */
export function worldInvInertia(R, invI, out = new Float64Array(9)) {
  const ix = invI[0], iy = invI[1], iz = invI[2];
  const r00 = R[0], r01 = R[1], r02 = R[2];
  const r10 = R[3], r11 = R[4], r12 = R[5];
  const r20 = R[6], r21 = R[7], r22 = R[8];

  const a00 = r00 * ix, a01 = r01 * iy, a02 = r02 * iz;
  const a10 = r10 * ix, a11 = r11 * iy, a12 = r12 * iz;
  const a20 = r20 * ix, a21 = r21 * iy, a22 = r22 * iz;

  out[0] = a00 * r00 + a01 * r01 + a02 * r02;
  out[1] = a00 * r10 + a01 * r11 + a02 * r12;
  out[2] = a00 * r20 + a01 * r21 + a02 * r22;
  out[3] = a10 * r00 + a11 * r01 + a12 * r02;
  out[4] = a10 * r10 + a11 * r11 + a12 * r12;
  out[5] = a10 * r20 + a11 * r21 + a12 * r22;
  out[6] = a20 * r00 + a21 * r01 + a22 * r02;
  out[7] = a20 * r10 + a21 * r11 + a22 * r12;
  out[8] = a20 * r20 + a21 * r21 + a22 * r22;
  return out;
}

export function mat3MulVec3(M, v, out = [0, 0, 0]) {
  const x = v[0], y = v[1], z = v[2];
  out[0] = M[0] * x + M[1] * y + M[2] * z;
  out[1] = M[3] * x + M[4] * y + M[5] * z;
  out[2] = M[6] * x + M[7] * y + M[8] * z;
  return out;
}

/* ── Dense Linear System Solver (Gaussian elimination with partial pivoting) ─ */

/**
 * Solve A * x = b for dense n x n matrix A (row-major Float64Array of length n*n)
 * and right-hand side b (Float64Array of length n). Does not mutate inputs.
 * Returns { ok: true, x: Float64Array, residual: number } or { ok: false, reason, singularRow }.
 */
export function solveLinearSystem(A, b, n, tol = 1e-12) {
  if (n === 0) return { ok: true, x: new Float64Array(0), residual: 0 };
  const M = new Float64Array(A);
  const rhs = new Float64Array(b);

  for (let col = 0; col < n; col++) {
    let pivotRow = col;
    let maxVal = Math.abs(M[col * n + col]);
    for (let row = col + 1; row < n; row++) {
      const v = Math.abs(M[row * n + col]);
      if (v > maxVal) {
        maxVal = v;
        pivotRow = row;
      }
    }
    if (!Number.isFinite(maxVal) || maxVal < tol) {
      return { ok: false, reason: "singular_or_ill_conditioned", singularRow: col, pivot: maxVal };
    }
    if (pivotRow !== col) {
      for (let j = col; j < n; j++) {
        const tmp = M[col * n + j];
        M[col * n + j] = M[pivotRow * n + j];
        M[pivotRow * n + j] = tmp;
      }
      const tmpB = rhs[col];
      rhs[col] = rhs[pivotRow];
      rhs[pivotRow] = tmpB;
    }
    const diag = M[col * n + col];
    for (let row = col + 1; row < n; row++) {
      const factor = M[row * n + col] / diag;
      if (factor === 0) continue;
      M[row * n + col] = 0;
      for (let j = col + 1; j < n; j++) {
        M[row * n + j] -= factor * M[col * n + j];
      }
      rhs[row] -= factor * rhs[col];
    }
  }

  const x = new Float64Array(n);
  for (let i = n - 1; i >= 0; i--) {
    let sum = rhs[i];
    for (let j = i + 1; j < n; j++) {
      sum -= M[i * n + j] * x[j];
    }
    x[i] = sum / M[i * n + i];
    if (!Number.isFinite(x[i])) {
      return { ok: false, reason: "non_finite_solution", singularRow: i };
    }
  }

  // Compute max-norm residual ||Ax - b||_inf
  let maxRes = 0;
  for (let i = 0; i < n; i++) {
    let ax = 0;
    const rowOff = i * n;
    for (let j = 0; j < n; j++) ax += A[rowOff + j] * x[j];
    const err = Math.abs(ax - b[i]);
    if (err > maxRes) maxRes = err;
  }

  return { ok: true, x, residual: maxRes };
}
