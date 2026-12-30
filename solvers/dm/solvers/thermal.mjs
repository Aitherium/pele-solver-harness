/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Multi-Node Thermal Network & Heat Transfer Solver.
 *
 * Models:
 *   - Conduction between nodes: Q = G_ij * (T_j - T_i), G = k * A / L = 1 / R_th
 *   - Ambient convection: Q = h * A * (T_amb - T_i)
 *   - Stefan-Boltzmann radiation: Q = eps * sigma * A * (T_env^4 - T_i^4)
 *   - Internal heat generation (e.g., electrical Joule heating, mechanical friction)
 *   - Fixed-temperature (Dirichlet) reservoirs
 *   - Exact analytical steady-state linear solver + substepped transient RK2 integrator
 */

import { EPS, solveLinearSystem } from "../core/math.mjs";

export const STEFAN_BOLTZMANN = 5.670374419e-8; // W / (m^2 * K^4)
export const KELVIN_OFFSET = 273.15;

export class ThermalNetwork {
  constructor(options = {}) {
    this.ambientC = options.ambientC ?? 25.0;
    this.nodes = [];
    this.nodeMap = new Map();
    this.links = [];
    this.time = 0;
  }

  addNode(spec) {
    const id = spec.id ?? `tnode_${this.nodes.length}`;
    const node = {
      id,
      tempC: spec.tempC ?? this.ambientC,
      capacitanceJK: Math.max(EPS, spec.capacitanceJK ?? 100.0), // m * c_p (J/K)
      heatGenW: spec.heatGenW ?? 0,
      convectionAreaM2: Math.max(0, spec.convectionAreaM2 ?? 0),
      convectionH: Math.max(0, spec.convectionH ?? 10.0),       // W / (m^2 * K)
      emissivity: Math.max(0, Math.min(1, spec.emissivity ?? 0)),
      radiationAreaM2: Math.max(0, spec.radiationAreaM2 ?? spec.convectionAreaM2 ?? 0),
      fixed: Boolean(spec.fixed),
    };
    this.nodes.push(node);
    this.nodeMap.set(id, node);
    return node;
  }

  getNode(id) {
    return this.nodeMap.get(id) || null;
  }

  /**
   * Add a conductive thermal link between node A and node B.
   * Provide either `conductanceWK` (W/K) or `resistanceKW` (K/W), or `{ k, area, length }`.
   */
  addLink(a, b, spec = {}) {
    let conductanceWK;
    if (spec.conductanceWK != null) conductanceWK = spec.conductanceWK;
    else if (spec.resistanceKW != null) conductanceWK = 1 / Math.max(EPS, spec.resistanceKW);
    else if (spec.k != null && spec.area != null && spec.length != null) {
      conductanceWK = (spec.k * spec.area) / Math.max(EPS, spec.length);
    } else {
      conductanceWK = 1.0;
    }
    const link = { a, b, conductanceWK: Math.max(0, conductanceWK) };
    this.links.push(link);
    return link;
  }

  _rates(temps) {
    const n = this.nodes.length;
    const qNet = new Float64Array(n);
    const idxMap = new Map();
    for (let i = 0; i < n; i++) idxMap.set(this.nodes[i].id, i);

    const tAmbK = this.ambientC + KELVIN_OFFSET;
    const tAmbK4 = tAmbK ** 4;

    for (let i = 0; i < n; i++) {
      const node = this.nodes[i];
      if (node.fixed) continue;
      let q = node.heatGenW;
      if (node.convectionAreaM2 > 0 && node.convectionH > 0) {
        q += node.convectionH * node.convectionAreaM2 * (this.ambientC - temps[i]);
      }
      if (node.emissivity > 0 && node.radiationAreaM2 > 0) {
        const tK = Math.max(1, temps[i] + KELVIN_OFFSET);
        q += node.emissivity * STEFAN_BOLTZMANN * node.radiationAreaM2 * (tAmbK4 - tK ** 4);
      }
      qNet[i] += q;
    }

    for (const link of this.links) {
      const ia = idxMap.get(link.a);
      const ib = idxMap.get(link.b);
      if (ia === undefined || ib === undefined) continue;
      const qAB = link.conductanceWK * (temps[ib] - temps[ia]);
      if (!this.nodes[ia].fixed) qNet[ia] += qAB;
      if (!this.nodes[ib].fixed) qNet[ib] -= qAB;
    }

    const dTdt = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      dTdt[i] = this.nodes[i].fixed ? 0 : qNet[i] / this.nodes[i].capacitanceJK;
    }
    return dTdt;
  }

  /** Advance transient temperature state by dt seconds using adaptive substepped RK2 (midpoint). */
  step(dt, maxSubDt = 0.05) {
    if (!(dt > 0) || this.nodes.length === 0) return this.temperatures();
    // Estimate stability limit from max conductance / capacitance
    let maxRate = 0;
    const gSum = new Float64Array(this.nodes.length);
    const idxMap = new Map();
    this.nodes.forEach((n, i) => {
      idxMap.set(n.id, i);
      gSum[i] = n.convectionH * n.convectionAreaM2;
    });
    for (const l of this.links) {
      const ia = idxMap.get(l.a), ib = idxMap.get(l.b);
      if (ia !== undefined) gSum[ia] += l.conductanceWK;
      if (ib !== undefined) gSum[ib] += l.conductanceWK;
    }
    for (let i = 0; i < this.nodes.length; i++) {
      if (this.nodes[i].fixed) continue;
      const rate = gSum[i] / this.nodes[i].capacitanceJK;
      if (rate > maxRate) maxRate = rate;
    }
    const stableDt = maxRate > EPS ? Math.min(maxSubDt, 0.4 / maxRate) : maxSubDt;
    const substeps = Math.max(1, Math.ceil(dt / stableDt));
    const h = dt / substeps;

    const n = this.nodes.length;
    const T = new Float64Array(n);
    const Tmid = new Float64Array(n);
    for (let i = 0; i < n; i++) T[i] = this.nodes[i].tempC;

    for (let s = 0; s < substeps; s++) {
      const k1 = this._rates(T);
      for (let i = 0; i < n; i++) Tmid[i] = T[i] + 0.5 * h * k1[i];
      const k2 = this._rates(Tmid);
      for (let i = 0; i < n; i++) {
        if (!this.nodes[i].fixed) T[i] += h * k2[i];
      }
    }

    for (let i = 0; i < n; i++) this.nodes[i].tempC = T[i];
    this.time += dt;
    return this.temperatures();
  }

  /**
   * Solve steady-state equilibrium temperatures directly (Newton-linearized radiation + exact linear conduction/convection).
   */
  solveSteadyState(maxIters = 16, tolC = 1e-6) {
    const n = this.nodes.length;
    if (n === 0) return { ok: true, temperatures: {} };
    const idxMap = new Map();
    this.nodes.forEach((node, i) => idxMap.set(node.id, i));
    const freeIdx = [];
    for (let i = 0; i < n; i++) if (!this.nodes[i].fixed) freeIdx.push(i);
    const nf = freeIdx.length;
    if (nf === 0) return { ok: true, temperatures: this.temperatures(), iterations: 0 };

    const T = Float64Array.from(this.nodes, (nd) => nd.tempC);
    const freeMap = new Int32Array(n).fill(-1);
    freeIdx.forEach((gi, fi) => { freeMap[gi] = fi; });
    const tAmbK = this.ambientC + KELVIN_OFFSET;

    let iter = 0;
    for (; iter < maxIters; iter++) {
      const A = new Float64Array(nf * nf);
      const b = new Float64Array(nf);

      for (let fi = 0; fi < nf; fi++) {
        const gi = freeIdx[fi];
        const nd = this.nodes[gi];
        let diag = nd.convectionH * nd.convectionAreaM2;
        let rhs = nd.heatGenW + diag * this.ambientC;

        if (nd.emissivity > 0 && nd.radiationAreaM2 > 0) {
          const tK = Math.max(1, T[gi] + KELVIN_OFFSET);
          // Linearized h_rad = eps * sigma * (T^2 + T_amb^2) * (T + T_amb)
          const hRad = nd.emissivity * STEFAN_BOLTZMANN * (tK * tK + tAmbK * tAmbK) * (tK + tAmbK);
          const gRad = hRad * nd.radiationAreaM2;
          diag += gRad;
          rhs += gRad * this.ambientC;
        }
        A[fi * nf + fi] += diag;
        b[fi] += rhs;
      }

      for (const l of this.links) {
        const ia = idxMap.get(l.a), ib = idxMap.get(l.b);
        if (ia === undefined || ib === undefined) continue;
        const fa = freeMap[ia], fb = freeMap[ib];
        const G = l.conductanceWK;
        if (fa >= 0 && fb >= 0) {
          A[fa * nf + fa] += G;
          A[fb * nf + fb] += G;
          A[fa * nf + fb] -= G;
          A[fb * nf + fa] -= G;
        } else if (fa >= 0 && fb < 0) {
          A[fa * nf + fa] += G;
          b[fa] += G * T[ib];
        } else if (fb >= 0 && fa < 0) {
          A[fb * nf + fb] += G;
          b[fb] += G * T[ia];
        }
      }

      const sol = solveLinearSystem(A, b, nf, 1e-12);
      if (!sol.ok) return { ok: false, reason: "thermal_network_ungrounded", detail: sol };

      let maxDelta = 0;
      for (let fi = 0; fi < nf; fi++) {
        const gi = freeIdx[fi];
        const diff = Math.abs(sol.x[fi] - T[gi]);
        if (diff > maxDelta) maxDelta = diff;
        T[gi] = sol.x[fi];
      }
      if (maxDelta < tolC) {
        iter++;
        break;
      }
    }

    for (let i = 0; i < n; i++) this.nodes[i].tempC = T[i];
    return { ok: true, iterations: iter, temperatures: this.temperatures() };
  }

  temperatures() {
    const out = {};
    for (const nd of this.nodes) out[nd.id] = nd.tempC;
    return out;
  }
}

/** Estimate flat-plate forced/natural convection coefficient h (W / m^2 K) from air velocity v (m/s). */
export function estimateConvectionH(airVelocityMs = 0) {
  const v = Math.max(0, airVelocityMs);
  if (v < 0.05) return 8.0; // natural convection baseline
  // Empirical engineering correlation for forced airflow over finned surfaces
  return 10.45 - v + 10 * Math.sqrt(v);
}
