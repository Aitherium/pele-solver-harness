/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Modified Nodal Analysis (MNA) Electrical Circuit Solver (DC & Transient).
 *
 * Supports:
 *   - Resistors (R, Ohms)
 *   - Independent DC/Time-varying Voltage Sources (V, Volts)
 *   - Independent Current Sources (I, Amps)
 *   - Capacitors (C, Farads — Backward Euler companion model for transient analysis)
 *   - Inductors (L, Henrys — Backward Euler companion model)
 *   - Diodes (piecewise-linear Shockley/forward-drop model solved via Newton iterations)
 *   - Exact node voltages, branch currents, element power dissipation (W), and rating checks
 */

import { EPS, solveLinearSystem } from "../core/math.mjs";

export class CircuitSolver {
  constructor() {
    this.elements = [];
    this.nodeNames = new Set(["0"]); // "0" is always reference ground
    this.time = 0;
    this.capVoltages = new Map();
    this.indCurrents = new Map();
  }

  _registerNodes(a, b) {
    this.nodeNames.add(String(a));
    this.nodeNames.add(String(b));
  }

  addResistor(id, nPos, nNeg, resistanceOhm, maxPowerW = Infinity) {
    this._registerNodes(nPos, nNeg);
    this.elements.push({
      id, type: "R", a: String(nPos), b: String(nNeg),
      value: Math.max(EPS, resistanceOhm), maxPowerW,
    });
  }

  addVoltageSource(id, nPos, nNeg, voltageV, maxCurrentA = Infinity) {
    this._registerNodes(nPos, nNeg);
    this.elements.push({
      id, type: "V", a: String(nPos), b: String(nNeg),
      value: voltageV, maxCurrentA,
    });
  }

  addCurrentSource(id, nPos, nNeg, currentA) {
    this._registerNodes(nPos, nNeg);
    this.elements.push({
      id, type: "I", a: String(nPos), b: String(nNeg),
      value: currentA,
    });
  }

  addCapacitor(id, nPos, nNeg, capacitanceF, initialV = 0) {
    this._registerNodes(nPos, nNeg);
    this.capVoltages.set(id, initialV);
    this.elements.push({
      id, type: "C", a: String(nPos), b: String(nNeg),
      value: Math.max(EPS, capacitanceF),
    });
  }

  addInductor(id, nPos, nNeg, inductanceH, initialI = 0) {
    this._registerNodes(nPos, nNeg);
    this.indCurrents.set(id, initialI);
    this.elements.push({
      id, type: "L", a: String(nPos), b: String(nNeg),
      value: Math.max(EPS, inductanceH),
    });
  }

  /** Piecewise-linear diode: forward voltage Vf (default 0.7 V), on-resistance Ron (default 1 Ohm). */
  addDiode(id, anode, cathode, options = {}) {
    this._registerNodes(anode, cathode);
    this.elements.push({
      id, type: "D", a: String(anode), b: String(cathode),
      vf: options.vf ?? 0.7,
      rOn: Math.max(1e-3, options.rOn ?? 1.0),
      gOff: options.gOff ?? 1e-9,
      maxPowerW: options.maxPowerW ?? Infinity,
    });
  }

  _solveStamp(dt = null) {
    const nonGround = [...this.nodeNames].filter((n) => n !== "0").sort();
    const nIdx = new Map();
    nonGround.forEach((name, i) => nIdx.set(name, i));
    const numNodes = nonGround.length;

    const vSources = this.elements.filter((e) => e.type === "V");
    const numV = vSources.length;
    const dim = numNodes + numV;
    if (dim === 0) return { ok: true, voltages: { "0": 0 }, elements: {}, totalPowerW: 0, faults: [] };

    const diodes = this.elements.filter((e) => e.type === "D");
    const diodeOn = new Map(diodes.map((d) => [d.id, false]));

    let sol = null;
    const maxDiodeIters = diodes.length > 0 ? 16 : 1;

    for (let dIter = 0; dIter < maxDiodeIters; dIter++) {
      const A = new Float64Array(dim * dim);
      const z = new Float64Array(dim);

      const stampG = (a, b, g) => {
        const ia = nIdx.get(a);
        const ib = nIdx.get(b);
        if (ia !== undefined) A[ia * dim + ia] += g;
        if (ib !== undefined) A[ib * dim + ib] += g;
        if (ia !== undefined && ib !== undefined) {
          A[ia * dim + ib] -= g;
          A[ib * dim + ia] -= g;
        }
      };

      const stampI = (a, b, currentFromAtoB) => {
        const ia = nIdx.get(a);
        const ib = nIdx.get(b);
        if (ia !== undefined) z[ia] -= currentFromAtoB;
        if (ib !== undefined) z[ib] += currentFromAtoB;
      };

      let vIdx = 0;
      for (const el of this.elements) {
        if (el.type === "R") {
          stampG(el.a, el.b, 1 / el.value);
        } else if (el.type === "I") {
          stampI(el.a, el.b, el.value);
        } else if (el.type === "C") {
          if (dt && dt > 0) {
            const gEq = el.value / dt;
            const vPrev = this.capVoltages.get(el.id) ?? 0;
            stampG(el.a, el.b, gEq);
            // Companion current source from b -> a of magnitude gEq * vPrev
            stampI(el.b, el.a, gEq * vPrev);
          } else {
            // DC open circuit with tiny Gmin for numerical stability
            stampG(el.a, el.b, 1e-12);
          }
        } else if (el.type === "L") {
          if (dt && dt > 0) {
            const gEq = dt / el.value;
            const iPrev = this.indCurrents.get(el.id) ?? 0;
            stampG(el.a, el.b, gEq);
            stampI(el.a, el.b, iPrev);
          } else {
            // DC short circuit (low resistance 1e-6 Ohm)
            stampG(el.a, el.b, 1e6);
          }
        } else if (el.type === "D") {
          if (diodeOn.get(el.id)) {
            const gOn = 1 / el.rOn;
            stampG(el.a, el.b, gOn);
            // Model as Vf in series with rOn: Norton equiv I = gOn * Vf from b -> a
            stampI(el.b, el.a, gOn * el.vf);
          } else {
            stampG(el.a, el.b, el.gOff);
          }
        } else if (el.type === "V") {
          const row = numNodes + vIdx;
          const ia = nIdx.get(el.a);
          const ib = nIdx.get(el.b);
          if (ia !== undefined) {
            A[ia * dim + row] += 1;
            A[row * dim + ia] += 1;
          }
          if (ib !== undefined) {
            A[ib * dim + row] -= 1;
            A[row * dim + ib] -= 1;
          }
          const vVal = typeof el.value === "function" ? el.value(this.time) : el.value;
          z[row] = vVal;
          vIdx++;
        }
      }

      sol = solveLinearSystem(A, z, dim, 1e-12);
      if (!sol.ok) return { ok: false, reason: "singular_circuit_matrix", detail: sol };

      // Check diode state consistency
      let changed = false;
      for (const d of diodes) {
        const va = d.a === "0" ? 0 : sol.x[nIdx.get(d.a)];
        const vb = d.b === "0" ? 0 : sol.x[nIdx.get(d.b)];
        const shouldBeOn = (va - vb) > d.vf;
        if (shouldBeOn !== diodeOn.get(d.id)) {
          diodeOn.set(d.id, shouldBeOn);
          changed = true;
        }
      }
      if (!changed) break;
    }

    const voltages = { "0": 0 };
    nonGround.forEach((name, i) => { voltages[name] = sol.x[i]; });

    const elemResults = {};
    const faults = [];
    let totalPowerW = 0;
    let vIdx = 0;

    for (const el of this.elements) {
      const va = voltages[el.a];
      const vb = voltages[el.b];
      const vDrop = va - vb;
      let currentA = 0;

      if (el.type === "R") {
        currentA = vDrop / el.value;
      } else if (el.type === "I") {
        currentA = el.value;
      } else if (el.type === "V") {
        currentA = sol.x[numNodes + vIdx++];
      } else if (el.type === "C") {
        if (dt && dt > 0) {
          const vPrev = this.capVoltages.get(el.id) ?? 0;
          currentA = (el.value / dt) * (vDrop - vPrev);
          this.capVoltages.set(el.id, vDrop);
        }
      } else if (el.type === "L") {
        if (dt && dt > 0) {
          const iPrev = this.indCurrents.get(el.id) ?? 0;
          currentA = iPrev + (dt / el.value) * vDrop;
          this.indCurrents.set(el.id, currentA);
        } else {
          currentA = vDrop * 1e6;
        }
      } else if (el.type === "D") {
        currentA = diodeOn.get(el.id) ? (vDrop - el.vf) / el.rOn : vDrop * el.gOff;
      }

      const powerW = vDrop * currentA;
      if (el.type === "R" || el.type === "D") totalPowerW += Math.max(0, powerW);
      if (el.maxPowerW && Math.abs(powerW) > el.maxPowerW) {
        faults.push({ element: el.id, kind: "overpower", value: Math.abs(powerW), limit: el.maxPowerW });
      }
      if (el.maxCurrentA && Math.abs(currentA) > el.maxCurrentA) {
        faults.push({ element: el.id, kind: "overcurrent", value: Math.abs(currentA), limit: el.maxCurrentA });
      }

      elemResults[el.id] = {
        type: el.type,
        voltageV: vDrop,
        currentA,
        powerW,
        conducting: el.type === "D" ? diodeOn.get(el.id) : undefined,
      };
    }

    return {
      ok: true,
      time: this.time,
      residual: sol.residual,
      voltages,
      elements: elemResults,
      totalDissipatedPowerW: totalPowerW,
      faults,
    };
  }

  solveDC() {
    return this._solveStamp(null);
  }

  stepTransient(dt) {
    this.time += dt;
    return this._solveStamp(dt);
  }
}
