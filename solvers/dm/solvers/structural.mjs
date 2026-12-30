/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Structural & Civil Engineering Finite Element Analysis (FEA) Solvers.
 *
 * Implements:
 *   1. 3D Pin-Jointed Truss Direct Stiffness Method (3 DOF/node)
 *      - Self-weight gravity, nodal loads, boundary conditions
 *      - Exact axial forces, reactions, stress, utilization ratio, Factor of Safety
 *      - Euler critical buckling check for compression members
 *   2. 2D Euler-Bernoulli Frame / Beam Direct Stiffness Method (3 DOF/node: ux, uy, rz)
 *      - Uniform distributed member loads (consistent fixed-end forces)
 *      - Axial + shear + bending moment + combined extreme-fiber stress
 *   3. Engineering materials library & utilization heat-map color scale
 */

import { EPS, GRAVITY_STANDARD, solveLinearSystem } from "../core/math.mjs";

export const MATERIALS = Object.freeze({
  steel_a36: Object.freeze({
    name: "ASTM A36 Structural Steel",
    E: 200e9,         // Pa
    G: 79.3e9,        // Pa
    nu: 0.26,
    rho: 7850,        // kg/m^3
    yieldTension: 250e6,
    yieldCompression: 250e6,
    ultimate: 400e6,
  }),
  steel_a992: Object.freeze({
    name: "ASTM A992 Structural Steel",
    E: 200e9,
    G: 79.3e9,
    nu: 0.26,
    rho: 7850,
    yieldTension: 345e6,
    yieldCompression: 345e6,
    ultimate: 450e6,
  }),
  aluminum_6061: Object.freeze({
    name: "6061-T6 Aluminum Alloy",
    E: 68.9e9,
    G: 26.0e9,
    nu: 0.33,
    rho: 2700,
    yieldTension: 276e6,
    yieldCompression: 276e6,
    ultimate: 310e6,
  }),
  concrete_c30: Object.freeze({
    name: "C30/37 Structural Concrete",
    E: 33e9,
    G: 13.75e9,
    nu: 0.20,
    rho: 2400,
    yieldTension: 2.9e6,
    yieldCompression: 30e6,
    ultimate: 37e6,
  }),
  timber_df: Object.freeze({
    name: "Douglas Fir Structural Timber",
    E: 12.4e9,
    G: 0.78e9,
    nu: 0.35,
    rho: 530,
    yieldTension: 18e6,
    yieldCompression: 24e6,
    ultimate: 45e6,
  }),
  titanium_ti64: Object.freeze({
    name: "Ti-6Al-4V Titanium Alloy",
    E: 113.8e9,
    G: 44.0e9,
    nu: 0.34,
    rho: 4430,
    yieldTension: 880e6,
    yieldCompression: 880e6,
    ultimate: 950e6,
  }),
});

export function resolveMaterial(mat) {
  if (!mat) return MATERIALS.steel_a36;
  if (typeof mat === "string") return MATERIALS[mat] || MATERIALS.steel_a36;
  return { ...MATERIALS.steel_a36, ...mat };
}

/** Map utilization ratio (0.0 -> emerald, 0.85 -> amber, 1.0+ -> crimson) to 24-bit RGB hex. */
export function utilizationColorHex(ratio) {
  const r = Number(ratio);
  if (!Number.isFinite(r) || r < 0) return 0x8a929e;
  if (r >= 1.0) return 0xd93829;
  if (r >= 0.85) {
    const t = (r - 0.85) / 0.15;
    const R = Math.round(0xe5 + (0xd9 - 0xe5) * t);
    const G = Math.round(0x9a + (0x38 - 0x9a) * t);
    const B = Math.round(0x24 + (0x29 - 0x24) * t);
    return (R << 16) | (G << 8) | B;
  }
  const t = Math.max(0, Math.min(1, r / 0.85));
  const R = Math.round(0x2e + (0xe5 - 0x2e) * t);
  const G = Math.round(0x9f + (0x9a - 0x9f) * t);
  const B = Math.round(0x63 + (0x24 - 0x63) * t);
  return (R << 16) | (G << 8) | B;
}

/**
 * Solve a 2D or 3D pin-jointed truss via Direct Stiffness Method.
 *
 * Input model:
 *   nodes: [{ id, x, y, z?, fix?: [fx, fy, fz] }]
 *   members: [{ id?, a, b, area, I?, material?, kEff? }]
 *     - area: cross-sectional area (m^2)
 *     - I: minimum second moment of area (m^4); defaults to solid circular section A^2 / (4*pi)
 *     - kEff: effective buckling length factor (default 1.0 for pin-pin)
 *   loads: [{ node, fx?, fy?, fz? }] (Newtons)
 *   options: { includeSelfWeight?: boolean, gravity?: number, dim?: 2 | 3 }
 */
export function solveTruss(model, options = {}) {
  const nodes = model.nodes || [];
  const members = model.members || [];
  const loads = model.loads || [];
  const dim = options.dim ?? (nodes.some((n) => (n.z ?? 0) !== 0) ? 3 : 2);
  const includeSelfWeight = options.includeSelfWeight !== false;
  const g = options.gravity ?? GRAVITY_STANDARD;

  const nNodes = nodes.length;
  const dofPerNode = dim;
  const totalDof = nNodes * dofPerNode;
  const nodeIndex = new Map();
  nodes.forEach((n, i) => nodeIndex.set(n.id ?? i, i));

  const K = new Float64Array(totalDof * totalDof);
  const F = new Float64Array(totalDof);
  const fixed = new Uint8Array(totalDof);

  for (let i = 0; i < nNodes; i++) {
    const fix = nodes[i].fix || [];
    for (let d = 0; d < dofPerNode; d++) {
      if (fix[d]) fixed[i * dofPerNode + d] = 1;
    }
  }

  for (const load of loads) {
    const ni = nodeIndex.get(load.node);
    if (ni === undefined) continue;
    F[ni * dofPerNode + 0] += load.fx ?? 0;
    F[ni * dofPerNode + 1] += load.fy ?? 0;
    if (dim === 3) F[ni * dofPerNode + 2] += load.fz ?? 0;
  }

  let totalMassKg = 0;
  const memberGeom = [];

  for (let mi = 0; mi < members.length; mi++) {
    const m = members[mi];
    const ia = nodeIndex.get(m.a);
    const ib = nodeIndex.get(m.b);
    if (ia === undefined || ib === undefined || ia === ib) {
      return { ok: false, reason: `invalid_member_endpoints:${m.id ?? mi}` };
    }
    const na = nodes[ia];
    const nb = nodes[ib];
    const dx = nb.x - na.x;
    const dy = nb.y - na.y;
    const dz = dim === 3 ? ((nb.z ?? 0) - (na.z ?? 0)) : 0;
    const L = Math.hypot(dx, dy, dz);
    if (L <= EPS) return { ok: false, reason: `zero_length_member:${m.id ?? mi}` };

    const mat = resolveMaterial(m.material);
    const A = Math.max(EPS, m.area ?? 1e-4);
    const I = m.I ?? (A * A) / (4 * Math.PI); // solid circular section fallback
    const kEff = m.kEff ?? 1.0;
    const massKg = mat.rho * A * L;
    totalMassKg += massKg;

    if (includeSelfWeight) {
      const halfWeight = 0.5 * massKg * g;
      F[ia * dofPerNode + 1] -= halfWeight;
      F[ib * dofPerNode + 1] -= halfWeight;
    }

    const dir = dim === 3 ? [dx / L, dy / L, dz / L] : [dx / L, dy / L];
    const kAxial = (mat.E * A) / L;

    const dofs = [];
    for (let d = 0; d < dofPerNode; d++) dofs.push(ia * dofPerNode + d);
    for (let d = 0; d < dofPerNode; d++) dofs.push(ib * dofPerNode + d);

    // Local stiffness block: kAxial * [d*d^T, -d*d^T; -d*d^T, d*d^T]
    for (let r = 0; r < dofPerNode; r++) {
      for (let c = 0; c < dofPerNode; c++) {
        const val = kAxial * dir[r] * dir[c];
        K[dofs[r] * totalDof + dofs[c]] += val;
        K[dofs[r] * totalDof + dofs[dofPerNode + c]] -= val;
        K[dofs[dofPerNode + r] * totalDof + dofs[c]] -= val;
        K[dofs[dofPerNode + r] * totalDof + dofs[dofPerNode + c]] += val;
      }
    }

    memberGeom.push({
      id: m.id ?? `m_${mi}`,
      a: m.a,
      b: m.b,
      ia,
      ib,
      L,
      A,
      I,
      kEff,
      mat,
      massKg,
      dir,
    });
  }

  // Partition free DOFs
  const freeDofs = [];
  for (let i = 0; i < totalDof; i++) {
    if (!fixed[i]) freeDofs.push(i);
  }
  const nf = freeDofs.length;
  const Kff = new Float64Array(nf * nf);
  const Ff = new Float64Array(nf);
  for (let r = 0; r < nf; r++) {
    const gr = freeDofs[r];
    Ff[r] = F[gr];
    for (let c = 0; c < nf; c++) {
      Kff[r * nf + c] = K[gr * totalDof + freeDofs[c]];
    }
  }

  const sol = solveLinearSystem(Kff, Ff, nf, 1e-9);
  if (!sol.ok) {
    return {
      ok: false,
      reason: "mechanism_or_unstable_structure",
      detail: sol,
      totalMassKg,
    };
  }

  const u = new Float64Array(totalDof);
  for (let r = 0; r < nf; r++) u[freeDofs[r]] = sol.x[r];

  // Support reactions R = K * u - F
  const reactions = [];
  for (let i = 0; i < nNodes; i++) {
    const rx = [];
    let hasFixed = false;
    for (let d = 0; d < dofPerNode; d++) {
      const idx = i * dofPerNode + d;
      if (fixed[idx]) {
        hasFixed = true;
        let ku = 0;
        const rowOff = idx * totalDof;
        for (let j = 0; j < totalDof; j++) ku += K[rowOff + j] * u[j];
        rx.push(ku - F[idx]);
      } else {
        rx.push(0);
      }
    }
    if (hasFixed) reactions.push({ node: nodes[i].id ?? i, force: rx });
  }

  // Nodal displacements
  const displacements = [];
  let maxDisplacementM = 0;
  for (let i = 0; i < nNodes; i++) {
    const ux = u[i * dofPerNode + 0];
    const uy = u[i * dofPerNode + 1];
    const uz = dim === 3 ? u[i * dofPerNode + 2] : 0;
    const mag = Math.hypot(ux, uy, uz);
    if (mag > maxDisplacementM) maxDisplacementM = mag;
    displacements.push({ node: nodes[i].id ?? i, ux, uy, uz, magnitude: mag });
  }

  // Member forces, stress, Euler buckling, and utilization
  let maxUtilization = 0;
  let minSafetyFactor = Infinity;
  let buckledCount = 0;
  let yieldedCount = 0;

  const memberResults = memberGeom.map((mg) => {
    let deltaAxial = 0;
    for (let d = 0; d < dofPerNode; d++) {
      const ua = u[mg.ia * dofPerNode + d];
      const ub = u[mg.ib * dofPerNode + d];
      deltaAxial += (ub - ua) * mg.dir[d];
    }
    const strain = deltaAxial / mg.L;
    const stressPa = mg.mat.E * strain;
    const axialForceN = stressPa * mg.A; // positive = tension, negative = compression
    const allowStress = axialForceN >= 0 ? mg.mat.yieldTension : mg.mat.yieldCompression;
    const stressUtil = Math.abs(stressPa) / Math.max(EPS, allowStress);

    const pCr = (Math.PI * Math.PI * mg.mat.E * mg.I) / ((mg.kEff * mg.L) ** 2);
    const bucklingUtil = axialForceN < 0 ? Math.abs(axialForceN) / Math.max(EPS, pCr) : 0;
    const utilization = Math.max(stressUtil, bucklingUtil);
    const safetyFactor = utilization > EPS ? 1 / utilization : Infinity;
    const yielded = stressUtil >= 1.0;
    const buckled = bucklingUtil >= 1.0;

    if (utilization > maxUtilization) maxUtilization = utilization;
    if (safetyFactor < minSafetyFactor) minSafetyFactor = safetyFactor;
    if (yielded) yieldedCount++;
    if (buckled) buckledCount++;

    return {
      id: mg.id,
      a: mg.a,
      b: mg.b,
      lengthM: mg.L,
      areaM2: mg.A,
      massKg: mg.massKg,
      axialForceN,
      stressPa,
      strain,
      eulerCriticalN: pCr,
      stressUtilization: stressUtil,
      bucklingUtilization: bucklingUtil,
      utilization,
      safetyFactor,
      yielded,
      buckled,
      colorHex: utilizationColorHex(utilization),
    };
  });

  return {
    ok: true,
    dim,
    residual: sol.residual,
    totalMassKg,
    maxDisplacementM,
    maxUtilization,
    minSafetyFactor,
    yieldedCount,
    buckledCount,
    stable: yieldedCount === 0 && buckledCount === 0,
    displacements,
    reactions,
    members: memberResults,
  };
}

/**
 * Solve a 2D Euler-Bernoulli Frame / Beam structure (3 DOF per node: ux, uy, rz).
 *
 * Input model:
 *   nodes: [{ id, x, y, fix?: [fx, fy, frz] }]
 *   members: [{ id?, a, b, area, I, sectionHalfHeight?, material?, wLocalY? }]
 *     - wLocalY: uniform transverse load in member local +y direction (N/m, e.g. negative for downward load)
 *   loads: [{ node, fx?, fy?, mz? }]
 */
export function solveFrame2D(model, options = {}) {
  const nodes = model.nodes || [];
  const members = model.members || [];
  const loads = model.loads || [];
  const nNodes = nodes.length;
  const totalDof = nNodes * 3;
  const nodeIndex = new Map();
  nodes.forEach((n, i) => nodeIndex.set(n.id ?? i, i));

  const K = new Float64Array(totalDof * totalDof);
  const F = new Float64Array(totalDof);
  const fixed = new Uint8Array(totalDof);

  for (let i = 0; i < nNodes; i++) {
    const fix = nodes[i].fix || [];
    if (fix[0]) fixed[i * 3 + 0] = 1;
    if (fix[1]) fixed[i * 3 + 1] = 1;
    if (fix[2]) fixed[i * 3 + 2] = 1;
  }

  for (const l of loads) {
    const ni = nodeIndex.get(l.node);
    if (ni === undefined) continue;
    F[ni * 3 + 0] += l.fx ?? 0;
    F[ni * 3 + 1] += l.fy ?? 0;
    F[ni * 3 + 2] += l.mz ?? 0;
  }

  const elemData = [];
  let totalMassKg = 0;

  for (let mi = 0; mi < members.length; mi++) {
    const m = members[mi];
    const ia = nodeIndex.get(m.a);
    const ib = nodeIndex.get(m.b);
    if (ia === undefined || ib === undefined || ia === ib) {
      return { ok: false, reason: `invalid_frame_member:${m.id ?? mi}` };
    }
    const na = nodes[ia], nb = nodes[ib];
    const dx = nb.x - na.x, dy = nb.y - na.y;
    const L = Math.hypot(dx, dy);
    if (L <= EPS) return { ok: false, reason: `zero_length_member:${m.id ?? mi}` };

    const c = dx / L;
    const s = dy / L;
    const mat = resolveMaterial(m.material);
    const A = Math.max(EPS, m.area ?? 1e-3);
    const I = Math.max(EPS, m.I ?? 1e-5);
    const halfH = m.sectionHalfHeight ?? Math.sqrt(3 * I / A);
    const massKg = mat.rho * A * L;
    totalMassKg += massKg;

    const ea = (mat.E * A) / L;
    const ei = mat.E * I;
    const k1 = (12 * ei) / (L * L * L);
    const k2 = (6 * ei) / (L * L);
    const k3 = (4 * ei) / L;
    const k4 = (2 * ei) / L;

    const kLocal = [
      [ea, 0, 0, -ea, 0, 0],
      [0, k1, k2, 0, -k1, k2],
      [0, k2, k3, 0, -k2, k4],
      [-ea, 0, 0, ea, 0, 0],
      [0, -k1, -k2, 0, k1, -k2],
      [0, k2, k4, 0, -k2, k3],
    ];

    const T = [
      [c, s, 0, 0, 0, 0],
      [-s, c, 0, 0, 0, 0],
      [0, 0, 1, 0, 0, 0],
      [0, 0, 0, c, s, 0],
      [0, 0, 0, -s, c, 0],
      [0, 0, 0, 0, 0, 1],
    ];

    // kGlobal = T^T * kLocal * T
    const tmp = Array.from({ length: 6 }, () => new Float64Array(6));
    for (let i = 0; i < 6; i++) {
      for (let j = 0; j < 6; j++) {
        let sum = 0;
        for (let k = 0; k < 6; k++) sum += kLocal[i][k] * T[k][j];
        tmp[i][j] = sum;
      }
    }
    const dofs = [ia * 3, ia * 3 + 1, ia * 3 + 2, ib * 3, ib * 3 + 1, ib * 3 + 2];
    for (let i = 0; i < 6; i++) {
      for (let j = 0; j < 6; j++) {
        let sum = 0;
        for (let k = 0; k < 6; k++) sum += T[k][i] * tmp[k][j];
        K[dofs[i] * totalDof + dofs[j]] += sum;
      }
    }

    // Consistent equivalent nodal loads for uniform local transverse load wLocalY
    const w = m.wLocalY ?? 0;
    const feLocal = [0, (w * L) / 2, (w * L * L) / 12, 0, (w * L) / 2, -(w * L * L) / 12];
    if (w !== 0) {
      for (let i = 0; i < 6; i++) {
        let gVal = 0;
        for (let k = 0; k < 6; k++) gVal += T[k][i] * feLocal[k];
        F[dofs[i]] += gVal;
      }
    }

    elemData.push({ id: m.id ?? `f_${mi}`, a: m.a, b: m.b, L, A, I, halfH, mat, massKg, kLocal, T, dofs, feLocal });
  }

  const freeDofs = [];
  for (let i = 0; i < totalDof; i++) if (!fixed[i]) freeDofs.push(i);
  const nf = freeDofs.length;
  const Kff = new Float64Array(nf * nf);
  const Ff = new Float64Array(nf);
  for (let r = 0; r < nf; r++) {
    Ff[r] = F[freeDofs[r]];
    for (let c = 0; c < nf; c++) Kff[r * nf + c] = K[freeDofs[r] * totalDof + freeDofs[c]];
  }

  const sol = solveLinearSystem(Kff, Ff, nf, 1e-9);
  if (!sol.ok) return { ok: false, reason: "unstable_frame", detail: sol };

  const u = new Float64Array(totalDof);
  for (let r = 0; r < nf; r++) u[freeDofs[r]] = sol.x[r];

  let maxDeflectionM = 0;
  const displacements = nodes.map((n, i) => {
    const ux = u[i * 3], uy = u[i * 3 + 1], rz = u[i * 3 + 2];
    const mag = Math.hypot(ux, uy);
    if (mag > maxDeflectionM) maxDeflectionM = mag;
    return { node: n.id ?? i, ux, uy, rz, magnitude: mag };
  });

  let maxUtilization = 0;
  const memberResults = elemData.map((e) => {
    const uGlobal = e.dofs.map((d) => u[d]);
    const uLocal = new Float64Array(6);
    for (let i = 0; i < 6; i++) {
      let s = 0;
      for (let k = 0; k < 6; k++) s += e.T[i][k] * uGlobal[k];
      uLocal[i] = s;
    }
    const fLocal = new Float64Array(6);
    for (let i = 0; i < 6; i++) {
      let s = 0;
      for (let k = 0; k < 6; k++) s += e.kLocal[i][k] * uLocal[k];
      fLocal[i] = s - e.feLocal[i];
    }
    const axialN = fLocal[3];
    const maxShearN = Math.max(Math.abs(fLocal[1]), Math.abs(fLocal[4]));
    const maxMomentNm = Math.max(Math.abs(fLocal[2]), Math.abs(fLocal[5]));
    const maxStressPa = Math.abs(axialN) / e.A + (maxMomentNm * e.halfH) / e.I;
    const utilization = maxStressPa / Math.max(EPS, e.mat.yieldTension);
    if (utilization > maxUtilization) maxUtilization = utilization;
    return {
      id: e.id,
      a: e.a,
      b: e.b,
      lengthM: e.L,
      massKg: e.massKg,
      axialForceN: axialN,
      maxShearN,
      maxMomentNm,
      maxStressPa,
      utilization,
      safetyFactor: utilization > EPS ? 1 / utilization : Infinity,
      colorHex: utilizationColorHex(utilization),
    };
  });

  return {
    ok: true,
    residual: sol.residual,
    totalMassKg,
    maxDeflectionM,
    maxUtilization,
    minSafetyFactor: maxUtilization > EPS ? 1 / maxUtilization : Infinity,
    displacements,
    members: memberResults,
  };
}
