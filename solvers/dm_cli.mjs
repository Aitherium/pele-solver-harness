#!/usr/bin/env node
/**
 * Single-shot stdin JSON -> stdout JSON dispatcher for DarkMatter offline solvers.
 * Pure deterministic ESM for Node 22+ with zero external dependencies and zero network egress.
 *
 * Input (stdin JSON):
 *   { "solver": "<solver_name>", "payload": { ... } }
 *
 * Supported solvers:
 *   - dm_solve_truss           (2D/3D pin-jointed truss DSM + Euler buckling)
 *   - dm_solve_frame3d         (3D 6-DOF space frame / 2D Euler-Bernoulli frame DSM + Sparse CSR PCG)
 *   - dm_solve_circuit         (MNA DC, Transient, and AC Bode/phasor sweep; JSON or SPICE netlist)
 *   - dm_solve_thermal         (Multi-node conduction + convection + radiation steady/transient RK2)
 *   - dm_check_voxel_clearance (3D voxel clash & clearance check for boxes, cylinders/pipes, meshes, OBJ/STL)
 *   - health                   (Runtime & solver self-check)
 */

import { EPS, GRAVITY_STANDARD } from "./dm/core/math.mjs";
import { MATERIALS, solveTruss, solveFrame2D } from "./dm/solvers/structural.mjs";
import { solveFrame3D } from "./dm/solvers/frame3d.mjs";
import { CircuitSolver } from "./dm/solvers/circuit.mjs";
import { ThermalNetwork, estimateConvectionH } from "./dm/solvers/thermal.mjs";
import {
  computeMeshBounds,
  voxelizeTriangles,
  VoxelStructure,
  evaluateBlastLoad,
} from "./dm/solvers/voxel.mjs";
import {
  parseObj,
  parseStl,
  parseSpiceNetlist,
  solveAcSweep,
} from "./dm/solvers/cadIngest.mjs";

/* ── Strict JSON sanitization (no NaN/Infinity/TypedArray leaks) ─────────── */

function jsonReplacer(_key, value) {
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }
  if (ArrayBuffer.isView(value)) {
    return Array.from(value);
  }
  return value;
}

function normalizeNodeId(id) {
  const s = String(id ?? "0").trim();
  if (/^(0|gnd|ground)$/i.test(s)) return "0";
  return s;
}

function resolveMaterialSpec(m) {
  if (m.materialProps && typeof m.materialProps === "object") {
    const base = typeof m.material === "string" && MATERIALS[m.material]
      ? MATERIALS[m.material]
      : MATERIALS.steel_a36;
    return { ...base, ...m.materialProps };
  }
  return m.material;
}

/* ── 1. Truss Solver ─────────────────────────────────────────────────────── */

function handleTruss(payload) {
  const p = payload || {};
  const rawNodes = Array.isArray(p.nodes) ? p.nodes : [];
  const rawMembers = Array.isArray(p.members) ? p.members : [];
  const rawLoads = Array.isArray(p.loads) ? p.loads : [];

  if (rawNodes.length === 0 || rawMembers.length === 0) {
    return { ok: false, error: "empty_truss_model", detail: "Provide non-empty nodes and members arrays." };
  }

  const dim = p.dim ?? p.options?.dim ?? (rawNodes.some((n) => (n.z ?? 0) !== 0) ? 3 : 2);
  const nodes = rawNodes.map((n) => {
    let fix = n.fix;
    if (fix === true) {
      fix = dim === 3 ? [1, 1, 1] : [1, 1];
    } else if (fix === false || fix == null) {
      fix = dim === 3 ? [0, 0, 0] : [0, 0];
    }
    return { ...n, fix };
  });

  const members = rawMembers.map((m) => ({
    ...m,
    material: resolveMaterialSpec(m),
  }));

  const includeSelfWeight =
    p.includeSelfWeight !== undefined
      ? Boolean(p.includeSelfWeight)
      : p.options?.includeSelfWeight !== undefined
        ? Boolean(p.options.includeSelfWeight)
        : false;

  const gravity = p.gravity ?? p.options?.gravity ?? GRAVITY_STANDARD;

  return solveTruss(
    { nodes, members, loads: rawLoads },
    { dim, includeSelfWeight, gravity },
  );
}

/* ── 2. 3D Space Frame / 2D Euler-Bernoulli Frame Solver ─────────────────── */

function handleFrame3D(payload) {
  const p = payload || {};
  const rawNodes = Array.isArray(p.nodes) ? p.nodes : [];
  const rawMembers = Array.isArray(p.members) ? p.members : [];
  const rawLoads = Array.isArray(p.loads) ? p.loads : [];

  if (rawNodes.length === 0 || rawMembers.length === 0) {
    return { ok: false, error: "empty_frame_model", detail: "Provide non-empty nodes and members arrays." };
  }

  const requestedDim = p.dim ?? p.options?.dim ?? null;
  const looks2D =
    requestedDim === 2 ||
    (requestedDim == null &&
      rawNodes.every((n) => n.z === undefined || n.z === null) &&
      rawNodes.some((n) => Array.isArray(n.fix) && n.fix.length === 3));

  const members = rawMembers.map((m) => ({
    ...m,
    material: resolveMaterialSpec(m),
  }));

  if (looks2D) {
    const nodes = rawNodes.map((n) => {
      let fix = n.fix;
      if (fix === true) fix = [1, 1, 1];
      else if (fix === false || fix == null) fix = [0, 0, 0];
      return { ...n, fix };
    });
    const res = solveFrame2D({ nodes, members, loads: rawLoads }, p.options || {});
    return { ...res, dim: 2 };
  }

  const nodes = rawNodes.map((n) => ({
    ...n,
    z: n.z ?? 0,
  }));

  const opts = {
    includeSelfWeight: Boolean(p.includeSelfWeight ?? p.options?.includeSelfWeight ?? false),
    gravity: p.gravity ?? p.options?.gravity ?? GRAVITY_STANDARD,
    solver: p.solver ?? p.options?.solver ?? "auto",
    cgTol: p.cgTol ?? p.options?.cgTol ?? 1e-10,
    cgMaxIterations: p.cgMaxIterations ?? p.options?.cgMaxIterations,
    preconditioner: p.preconditioner ?? p.options?.preconditioner ?? "sgs",
    sparseThreshold: p.sparseThreshold ?? p.options?.sparseThreshold,
  };

  return solveFrame3D({ nodes, members, loads: rawLoads }, opts);
}

/* ── 3. MNA Circuit Solver (DC, Transient, AC Phasor Sweep) ──────────────── */

function buildCircuitFromPayload(p) {
  if (typeof p.spiceNetlist === "string" && p.spiceNetlist.trim().length > 0) {
    return parseSpiceNetlist(p.spiceNetlist);
  }

  const elements = Array.isArray(p.elements) ? p.elements : [];
  if (elements.length === 0) {
    throw new Error("Provide either non-empty 'elements' array or 'spiceNetlist' string.");
  }

  const circuit = new CircuitSolver();
  circuit.acSources = {};

  for (let i = 0; i < elements.length; i++) {
    const el = elements[i];
    const type = String(el.type || "").toUpperCase();
    const id = String(el.id ?? `${type || "E"}${i + 1}`);
    const nPos = normalizeNodeId(el.nPos ?? el.a ?? el.anode ?? el.from);
    const nNeg = normalizeNodeId(el.nNeg ?? el.b ?? el.cathode ?? el.to);

    if (type === "R") {
      const val = Number(el.value ?? el.resistanceOhm ?? el.ohms);
      if (!Number.isFinite(val) || val <= 0) throw new Error(`Invalid resistance for ${id}`);
      circuit.addResistor(id, nPos, nNeg, val, el.maxPowerW ?? Infinity);
    } else if (type === "V") {
      const val = Number(el.value ?? el.voltageV ?? el.volts ?? 0);
      if (!Number.isFinite(val)) throw new Error(`Invalid voltage for ${id}`);
      circuit.addVoltageSource(id, nPos, nNeg, val, el.maxCurrentA ?? Infinity);
      if (el.acMag != null) {
        circuit.acSources[id] = {
          mag: Number(el.acMag),
          phaseDeg: Number(el.acPhaseDeg ?? 0),
        };
      }
    } else if (type === "I") {
      const val = Number(el.value ?? el.currentA ?? el.amps ?? 0);
      if (!Number.isFinite(val)) throw new Error(`Invalid current for ${id}`);
      circuit.addCurrentSource(id, nPos, nNeg, val);
      if (el.acMag != null) {
        circuit.acSources[id] = {
          mag: Number(el.acMag),
          phaseDeg: Number(el.acPhaseDeg ?? 0),
        };
      }
    } else if (type === "C") {
      const val = Number(el.value ?? el.capacitanceF ?? el.farads);
      if (!Number.isFinite(val) || val <= 0) throw new Error(`Invalid capacitance for ${id}`);
      circuit.addCapacitor(id, nPos, nNeg, val, Number(el.initialV ?? 0));
    } else if (type === "L") {
      const val = Number(el.value ?? el.inductanceH ?? el.henrys);
      if (!Number.isFinite(val) || val <= 0) throw new Error(`Invalid inductance for ${id}`);
      circuit.addInductor(id, nPos, nNeg, val, Number(el.initialI ?? 0));
    } else if (type === "D") {
      circuit.addDiode(id, nPos, nNeg, {
        vf: el.vf ?? 0.7,
        rOn: el.rOn ?? 1.0,
        gOff: el.gOff ?? 1e-9,
        maxPowerW: el.maxPowerW ?? Infinity,
      });
    } else {
      throw new Error(`Unsupported circuit element type '${type}' for ${id}`);
    }
  }
  return circuit;
}

function handleCircuit(payload) {
  const p = payload || {};
  let circuit;
  try {
    circuit = buildCircuitFromPayload(p);
  } catch (err) {
    return { ok: false, error: "invalid_circuit_input", detail: err.message };
  }

  const analysis = String(p.analysis ?? "dc").toLowerCase();

  if (analysis === "dc") {
    const res = circuit.solveDC();
    return { ...res, analysis: "dc" };
  }

  if (analysis === "transient") {
    const maxSteps = 200000;
    let dt = p.dt != null ? Number(p.dt) : null;
    let steps = p.steps != null ? Math.floor(Number(p.steps)) : null;
    const durationS = p.durationS != null ? Number(p.durationS) : null;

    if (dt == null && durationS != null && steps != null && steps > 0) {
      dt = durationS / steps;
    } else if (steps == null && durationS != null && dt != null && dt > 0) {
      steps = Math.max(1, Math.round(durationS / dt));
    } else if (dt == null && durationS != null) {
      steps = 1000;
      dt = durationS / steps;
    }

    if (!(dt > 0) || !(steps > 0)) {
      return { ok: false, error: "invalid_transient_params", detail: "Provide positive dt and steps (or durationS)." };
    }
    if (steps > maxSteps) {
      return { ok: false, error: "too_many_steps", detail: `Requested ${steps} steps exceeds cap ${maxSteps}.` };
    }

    const samplePoints = Math.max(1, Math.min(steps, Math.floor(Number(p.samplePoints ?? 50))));
    const stride = Math.max(1, Math.floor(steps / samplePoints));
    const samples = [];
    let lastRes = null;

    for (let s = 1; s <= steps; s++) {
      lastRes = circuit.stepTransient(dt);
      if (!lastRes.ok) {
        return { ...lastRes, analysis: "transient", failedAtStep: s };
      }
      if (s % stride === 0 || s === steps) {
        samples.push({
          step: s,
          timeS: lastRes.time,
          voltages: { ...lastRes.voltages },
        });
      }
    }

    return {
      ...lastRes,
      analysis: "transient",
      dt,
      steps,
      samples,
    };
  }

  if (analysis === "ac") {
    const acOpts = {
      sourceId: p.sourceId,
      outputNode: p.outputNode,
      fStartHz: p.fStartHz ?? 1,
      fStopHz: p.fStopHz ?? 1e6,
      points: p.points ?? 61,
      frequenciesHz: p.frequenciesHz,
      sourceMag: p.sourceMag,
      sourcePhaseDeg: p.sourcePhaseDeg,
    };
    const res = solveAcSweep(circuit, acOpts);
    return { ...res, analysis: "ac" };
  }

  return { ok: false, error: `unsupported_analysis:${analysis}` };
}

/* ── 4. Multi-Node Thermal Network Solver ────────────────────────────────── */

function buildThermalNetwork(p) {
  const net = new ThermalNetwork({ ambientC: p.ambientC ?? 25.0 });
  const nodes = Array.isArray(p.nodes) ? p.nodes : [];
  const links = Array.isArray(p.links) ? p.links : [];
  if (nodes.length === 0) {
    throw new Error("Provide a non-empty 'nodes' array.");
  }
  for (const nd of nodes) {
    const spec = { ...nd };
    if (spec.airVelocityMs != null && spec.convectionH == null) {
      spec.convectionH = estimateConvectionH(Number(spec.airVelocityMs));
    }
    net.addNode(spec);
  }
  for (const lk of links) {
    net.addLink(lk.a, lk.b, lk);
  }
  return net;
}

function computeLinkHeatFlows(net) {
  return net.links.map((lk) => {
    const na = net.getNode(lk.a);
    const nb = net.getNode(lk.b);
    const ta = na ? na.tempC : 0;
    const tb = nb ? nb.tempC : 0;
    return {
      a: lk.a,
      b: lk.b,
      conductanceWK: lk.conductanceWK,
      heatFlowAtoB_W: lk.conductanceWK * (ta - tb),
    };
  });
}

function handleThermal(payload) {
  const p = payload || {};
  const mode = String(p.mode ?? "steady").toLowerCase();

  let net;
  try {
    net = buildThermalNetwork(p);
  } catch (err) {
    return { ok: false, error: "invalid_thermal_input", detail: err.message };
  }

  const maxIters = p.maxIters ?? 32;
  const tolC = p.tolC ?? 1e-7;

  if (mode === "steady") {
    const res = net.solveSteadyState(maxIters, tolC);
    if (!res.ok) return { ...res, mode: "steady" };
    return {
      ...res,
      mode: "steady",
      ambientC: net.ambientC,
      linkHeatFlowsW: computeLinkHeatFlows(net),
    };
  }

  if (mode === "transient" || mode === "both") {
    const durationS = p.durationS != null ? Number(p.durationS) : null;
    const dtParam = p.dt != null ? Number(p.dt) : null;
    const stepsParam = p.steps != null ? Math.floor(Number(p.steps)) : null;

    let totalDuration = durationS;
    let sampleCount = Math.max(1, Math.min(500, Math.floor(Number(p.samplePoints ?? 50))));

    if (totalDuration == null && dtParam != null && stepsParam != null) {
      totalDuration = dtParam * stepsParam;
      sampleCount = Math.min(sampleCount, stepsParam);
    } else if (totalDuration == null && dtParam != null) {
      totalDuration = dtParam;
      sampleCount = 1;
    }

    if (!(totalDuration > 0)) {
      return { ok: false, error: "invalid_transient_duration", detail: "Provide positive durationS (or dt and steps)." };
    }

    const maxSubDt = Number(p.maxSubDt ?? 0.05);
    const stepDt = totalDuration / sampleCount;
    const history = [{ timeS: 0, temperatures: net.temperatures() }];

    for (let i = 1; i <= sampleCount; i++) {
      net.step(stepDt, maxSubDt);
      history.push({ timeS: net.time, temperatures: net.temperatures() });
    }

    const out = {
      ok: true,
      mode,
      ambientC: net.ambientC,
      durationS: totalDuration,
      temperatures: net.temperatures(),
      linkHeatFlowsW: computeLinkHeatFlows(net),
      history,
    };

    if (mode === "both") {
      const steadyNet = buildThermalNetwork(p);
      const sRes = steadyNet.solveSteadyState(maxIters, tolC);
      out.steadyState = sRes.ok
        ? {
            ok: true,
            iterations: sRes.iterations,
            temperatures: sRes.temperatures,
            linkHeatFlowsW: computeLinkHeatFlows(steadyNet),
          }
        : sRes;
    }
    return out;
  }

  return { ok: false, error: `unsupported_thermal_mode:${mode}` };
}

/* ── 5. 3D Voxel Clash & Clearance Checker ───────────────────────────────── */

function boxToTriangles(min, max) {
  const [x0, y0, z0] = min;
  const [x1, y1, z1] = max;
  const positions = new Float64Array([
    x0, y0, z0,  x1, y0, z0,  x1, y1, z0,  x0, y1, z0, // z = z0
    x0, y0, z1,  x1, y0, z1,  x1, y1, z1,  x0, y1, z1, // z = z1
  ]);
  const indices = new Uint32Array([
    0, 2, 1, 0, 3, 2, // -Z
    4, 5, 6, 4, 6, 7, // +Z
    0, 1, 5, 0, 5, 4, // -Y
    3, 7, 6, 3, 6, 2, // +Y
    0, 4, 7, 0, 7, 3, // -X
    1, 2, 6, 1, 6, 5, // +X
  ]);
  return { positions, indices };
}

function cylinderToTriangles(start, end, radius, segments = 16) {
  const dx = end[0] - start[0];
  const dy = end[1] - start[1];
  const dz = end[2] - start[2];
  const L = Math.hypot(dx, dy, dz);
  if (L <= EPS) {
    throw new Error("Cylinder has zero length.");
  }
  const ax = dx / L, ay = dy / L, az = dz / L;
  // Build orthonormal basis (u, v) perpendicular to axis a
  let rx = 0, ry = 1, rz = 0;
  if (Math.abs(ay) > 0.9) {
    rx = 1; ry = 0; rz = 0;
  }
  // u = normalize(a x r)
  let ux = ay * rz - az * ry;
  let uy = az * rx - ax * rz;
  let uz = ax * ry - ay * rx;
  const uLen = Math.hypot(ux, uy, uz);
  ux /= uLen; uy /= uLen; uz /= uLen;
  // v = a x u
  const vx = ay * uz - az * uy;
  const vy = az * ux - ax * uz;
  const vz = ax * uy - ay * ux;

  const seg = Math.max(8, Math.min(48, Math.floor(segments)));
  // Vertices: 0 = start center, 1 = end center, 2..seg+1 = start ring, seg+2..2*seg+1 = end ring
  const positions = new Float64Array((2 + 2 * seg) * 3);
  positions[0] = start[0]; positions[1] = start[1]; positions[2] = start[2];
  positions[3] = end[0]; positions[4] = end[1]; positions[5] = end[2];

  for (let i = 0; i < seg; i++) {
    const theta = (2 * Math.PI * i) / seg;
    const c = Math.cos(theta) * radius;
    const s = Math.sin(theta) * radius;
    const ox = c * ux + s * vx;
    const oy = c * uy + s * vy;
    const oz = c * uz + s * vz;

    const sOff = (2 + i) * 3;
    positions[sOff + 0] = start[0] + ox;
    positions[sOff + 1] = start[1] + oy;
    positions[sOff + 2] = start[2] + oz;

    const eOff = (2 + seg + i) * 3;
    positions[eOff + 0] = end[0] + ox;
    positions[eOff + 1] = end[1] + oy;
    positions[eOff + 2] = end[2] + oz;
  }

  const idx = [];
  for (let i = 0; i < seg; i++) {
    const next = (i + 1) % seg;
    const s0 = 2 + i;
    const s1 = 2 + next;
    const e0 = 2 + seg + i;
    const e1 = 2 + seg + next;
    // Start cap
    idx.push(0, s1, s0);
    // End cap
    idx.push(1, e0, e1);
    // Side quad
    idx.push(s0, s1, e1);
    idx.push(s0, e1, e0);
  }

  return { positions, indices: new Uint32Array(idx) };
}

/** Exact minimum distance between two axis-aligned boxes (0 if touching/overlapping). */
function aabbDistance(aMin, aMax, bMin, bMax) {
  const dx = Math.max(0, aMin[0] - bMax[0], bMin[0] - aMax[0]);
  const dy = Math.max(0, aMin[1] - bMax[1], bMin[1] - aMax[1]);
  const dz = Math.max(0, aMin[2] - bMax[2], bMin[2] - aMax[2]);
  return Math.hypot(dx, dy, dz);
}

/** Exact overlap volume of two AABBs (> 0 iff strictly overlapping). */
function aabbOverlapVolume(aMin, aMax, bMin, bMax) {
  const ox = Math.max(0, Math.min(aMax[0], bMax[0]) - Math.max(aMin[0], bMin[0]));
  const oy = Math.max(0, Math.min(aMax[1], bMax[1]) - Math.max(aMin[1], bMin[1]));
  const oz = Math.max(0, Math.min(aMax[2], bMax[2]) - Math.max(aMin[2], bMin[2]));
  return ox * oy * oz;
}

/** Exact minimum distance between two 3D line segments P0-P1 and Q0-Q1 (Ericson, Real-Time Collision Detection). */
function segmentSegmentDistance(p0, p1, q0, q1) {
  const d1x = p1[0] - p0[0], d1y = p1[1] - p0[1], d1z = p1[2] - p0[2];
  const d2x = q1[0] - q0[0], d2y = q1[1] - q0[1], d2z = q1[2] - q0[2];
  const rx = p0[0] - q0[0], ry = p0[1] - q0[1], rz = p0[2] - q0[2];

  const a = d1x * d1x + d1y * d1y + d1z * d1z;
  const e = d2x * d2x + d2y * d2y + d2z * d2z;
  const f = d2x * rx + d2y * ry + d2z * rz;

  let s = 0, t = 0;
  if (a <= EPS && e <= EPS) {
    return Math.hypot(rx, ry, rz);
  }
  if (a <= EPS) {
    t = Math.max(0, Math.min(1, f / e));
  } else {
    const c = d1x * rx + d1y * ry + d1z * rz;
    if (e <= EPS) {
      s = Math.max(0, Math.min(1, -c / a));
    } else {
      const b = d1x * d2x + d1y * d2y + d1z * d2z;
      const denom = a * e - b * b;
      if (denom !== 0) {
        s = Math.max(0, Math.min(1, (b * f - c * e) / denom));
      } else {
        s = 0;
      }
      t = (b * s + f) / e;
      if (t < 0) {
        t = 0;
        s = Math.max(0, Math.min(1, -c / a));
      } else if (t > 1) {
        t = 1;
        s = Math.max(0, Math.min(1, (b - c) / a));
      }
    }
  }
  const cx = p0[0] + d1x * s - (q0[0] + d2x * t);
  const cy = p0[1] + d1y * s - (q0[1] + d2y * t);
  const cz = p0[2] + d1z * s - (q0[2] + d2z * t);
  return Math.hypot(cx, cy, cz);
}

function parseObjectGeometry(obj, idx) {
  const id = String(obj.id ?? `obj_${idx}`);
  const kind = String(obj.type ?? "").toLowerCase();

  if (typeof obj.objText === "string" && obj.objText.trim()) {
    const parsed = parseObj(obj.objText);
    return { id, geomKind: "mesh", positions: parsed.positions, indices: parsed.indices, bounds: parsed.bounds };
  }
  if (typeof obj.stlText === "string" && obj.stlText.trim()) {
    const parsed = parseStl(obj.stlText);
    return { id, geomKind: "mesh", positions: parsed.positions, indices: null, bounds: parsed.bounds };
  }
  if (Array.isArray(obj.positions) && obj.positions.length >= 9) {
    const positions = Float64Array.from(obj.positions);
    const indices = Array.isArray(obj.indices) ? Uint32Array.from(obj.indices) : null;
    return { id, geomKind: "mesh", positions, indices, bounds: computeMeshBounds(positions) };
  }
  if (kind === "cylinder" || (Array.isArray(obj.start) && Array.isArray(obj.end) && obj.radius != null)) {
    const start = obj.start.map(Number);
    const end = obj.end.map(Number);
    const radius = Math.max(EPS, Number(obj.radius));
    const mesh = cylinderToTriangles(start, end, radius, obj.segments ?? 16);
    return {
      id,
      geomKind: "cylinder",
      start,
      end,
      radius,
      positions: mesh.positions,
      indices: mesh.indices,
      bounds: computeMeshBounds(mesh.positions),
    };
  }
  if (kind === "box" || (Array.isArray(obj.min) && Array.isArray(obj.max)) || (Array.isArray(obj.center) && Array.isArray(obj.size))) {
    let min, max;
    if (Array.isArray(obj.min) && Array.isArray(obj.max)) {
      min = [
        Math.min(Number(obj.min[0]), Number(obj.max[0])),
        Math.min(Number(obj.min[1]), Number(obj.max[1])),
        Math.min(Number(obj.min[2]), Number(obj.max[2])),
      ];
      max = [
        Math.max(Number(obj.min[0]), Number(obj.max[0])),
        Math.max(Number(obj.min[1]), Number(obj.max[1])),
        Math.max(Number(obj.min[2]), Number(obj.max[2])),
      ];
    } else {
      const c = obj.center.map(Number);
      const s = obj.size.map((v) => Math.abs(Number(v)) * 0.5);
      min = [c[0] - s[0], c[1] - s[1], c[2] - s[2]];
      max = [c[0] + s[0], c[1] + s[1], c[2] + s[2]];
    }
    const mesh = boxToTriangles(min, max);
    return {
      id,
      geomKind: "box",
      min,
      max,
      positions: mesh.positions,
      indices: mesh.indices,
      bounds: computeMeshBounds(mesh.positions),
    };
  }

  throw new Error(`Object '${id}' must specify box (min/max or center/size), cylinder (start/end/radius), mesh (positions), objText, or stlText.`);
}

function handleVoxelClearance(payload) {
  const p = payload || {};
  const rawObjects = Array.isArray(p.objects) ? p.objects : [];
  if (rawObjects.length === 0) {
    return { ok: false, error: "empty_objects", detail: "Provide a non-empty 'objects' array." };
  }

  const parsedObjects = [];
  try {
    for (let i = 0; i < rawObjects.length; i++) {
      parsedObjects.push(parseObjectGeometry(rawObjects[i], i));
    }
  } catch (err) {
    return { ok: false, error: "invalid_object_geometry", detail: err.message };
  }

  // Compute global scene bounds
  const gMin = [Infinity, Infinity, Infinity];
  const gMax = [-Infinity, -Infinity, -Infinity];
  for (const o of parsedObjects) {
    for (let d = 0; d < 3; d++) {
      if (o.bounds.min[d] < gMin[d]) gMin[d] = o.bounds.min[d];
      if (o.bounds.max[d] > gMax[d]) gMax[d] = o.bounds.max[d];
    }
  }
  const sceneExtent = Math.max(gMax[0] - gMin[0], gMax[1] - gMin[1], gMax[2] - gMin[2], EPS);
  const maxAxis = Math.max(4, Math.min(96, Math.floor(Number(p.maxAxis ?? 32))));
  let edge = p.voxelSize != null ? Math.max(EPS, Number(p.voxelSize)) : sceneExtent / maxAxis;

  // Safeguard per-object voxel grid memory (cap individual object lattice to <= 1_500_000 cells)
  const MAX_CELLS_PER_OBJ = 1500000;
  for (const o of parsedObjects) {
    const nx = Math.max(1, Math.ceil(o.bounds.size[0] / edge + 1e-6));
    const ny = Math.max(1, Math.ceil(o.bounds.size[1] / edge + 1e-6));
    const nz = Math.max(1, Math.ceil(o.bounds.size[2] / edge + 1e-6));
    if (nx * ny * nz > MAX_CELLS_PER_OBJ) {
      const vol = Math.max(o.bounds.size[0], edge) * Math.max(o.bounds.size[1], edge) * Math.max(o.bounds.size[2], edge);
      const minSafeEdge = Math.cbrt(vol / MAX_CELLS_PER_OBJ);
      if (minSafeEdge > edge) edge = minSafeEdge;
    }
  }

  const solid = p.solid !== false;
  const minClearanceM = Math.max(0, Number(p.minClearanceM ?? 0));
  const voxelVol = edge * edge * edge;

  // Voxelize each object locally via darkmatter voxelizeTriangles, then project to unified global lattice
  const objectSummaries = [];
  const objectVoxelSets = [];
  const objectWorldCenters = [];
  const unionGlobalVoxels = new Map();

  for (const o of parsedObjects) {
    const globalSet = new Set();
    const worldCenters = [];

    if (o.geomKind === "box") {
      // Exact cell-center inclusion on unified global lattice: eliminates +1e-6 boundary slab overshoot
      // so adjacent touching boxes [0,1] and [1,2] never produce false 1-voxel clashes.
      const gx0 = Math.max(0, Math.floor((o.min[0] - gMin[0]) / edge + 1e-9));
      const gy0 = Math.max(0, Math.floor((o.min[1] - gMin[1]) / edge + 1e-9));
      const gz0 = Math.max(0, Math.floor((o.min[2] - gMin[2]) / edge + 1e-9));
      const gx1 = Math.max(gx0, Math.ceil((o.max[0] - gMin[0]) / edge - 1e-9) - 1);
      const gy1 = Math.max(gy0, Math.ceil((o.max[1] - gMin[1]) / edge - 1e-9) - 1);
      const gz1 = Math.max(gz0, Math.ceil((o.max[2] - gMin[2]) / edge - 1e-9) - 1);
      for (let gy = gy0; gy <= gy1; gy++) {
        for (let gz = gz0; gz <= gz1; gz++) {
          for (let gx = gx0; gx <= gx1; gx++) {
            const wx = gMin[0] + (gx + 0.5) * edge;
            const wy = gMin[1] + (gy + 0.5) * edge;
            const wz = gMin[2] + (gz + 0.5) * edge;
            if (
              wx >= o.min[0] - 1e-9 && wx <= o.max[0] + 1e-9 &&
              wy >= o.min[1] - 1e-9 && wy <= o.max[1] + 1e-9 &&
              wz >= o.min[2] - 1e-9 && wz <= o.max[2] + 1e-9
            ) {
              const key = `${gx},${gy},${gz}`;
              globalSet.add(key);
              worldCenters.push([wx, wy, wz]);
              if (!unionGlobalVoxels.has(key)) unionGlobalVoxels.set(key, [gx, gy, gz]);
            }
          }
        }
      }
    } else {
      const vox = voxelizeTriangles(o.positions, o.indices, { voxelSize: edge, solid });
      for (const [lx, ly, lz] of vox.voxels) {
        const wx = vox.origin[0] + (lx + 0.5) * edge;
        const wy = vox.origin[1] + (ly + 0.5) * edge;
        const wz = vox.origin[2] + (lz + 0.5) * edge;
        // Skip boundary overshoot cells outside mesh AABB
        if (
          wx > o.bounds.max[0] + 1e-9 ||
          wy > o.bounds.max[1] + 1e-9 ||
          wz > o.bounds.max[2] + 1e-9
        ) {
          continue;
        }
        const gx = Math.floor((wx - gMin[0]) / edge + 1e-9);
        const gy = Math.floor((wy - gMin[1]) / edge + 1e-9);
        const gz = Math.floor((wz - gMin[2]) / edge + 1e-9);
        const key = `${gx},${gy},${gz}`;
        if (!globalSet.has(key)) {
          globalSet.add(key);
          const center = [
            gMin[0] + (gx + 0.5) * edge,
            gMin[1] + (gy + 0.5) * edge,
            gMin[2] + (gz + 0.5) * edge,
          ];
          worldCenters.push(center);
          if (!unionGlobalVoxels.has(key)) unionGlobalVoxels.set(key, [gx, gy, gz]);
        }
      }
    }

    objectVoxelSets.push(globalSet);
    objectWorldCenters.push(worldCenters);
    const exactBoxVol =
      o.geomKind === "box"
        ? (o.max[0] - o.min[0]) * (o.max[1] - o.min[1]) * (o.max[2] - o.min[2])
        : null;
    objectSummaries.push({
      id: o.id,
      kind: o.geomKind,
      boundsMin: o.bounds.min,
      boundsMax: o.bounds.max,
      size: o.bounds.size,
      voxelCount: globalSet.size,
      estimatedVolumeM3: exactBoxVol !== null ? exactBoxVol : globalSet.size * voxelVol,
    });
  }

  // Pairwise clash and clearance checks
  const clashes = [];
  const clearanceViolations = [];
  const pairs = [];
  let minClearanceFoundM = Infinity;

  for (let i = 0; i < parsedObjects.length; i++) {
    for (let j = i + 1; j < parsedObjects.length; j++) {
      const oa = parsedObjects[i];
      const ob = parsedObjects[j];
      const setA = objectVoxelSets[i];
      const setB = objectVoxelSets[j];

      // 1. Voxel overlap on shared global lattice
      let overlapVoxelCount = 0;
      const sampleClashPoints = [];
      const [small, large] = setA.size <= setB.size ? [setA, setB] : [setB, setA];
      for (const key of small) {
        if (large.has(key)) {
          overlapVoxelCount++;
          if (sampleClashPoints.length < 5) {
            const [gx, gy, gz] = key.split(",").map(Number);
            sampleClashPoints.push([
              gMin[0] + (gx + 0.5) * edge,
              gMin[1] + (gy + 0.5) * edge,
              gMin[2] + (gz + 0.5) * edge,
            ]);
          }
        }
      }

      // 2. Compute exact analytical or voxel-based minimum clearance distance
      const boxDist = aabbDistance(oa.bounds.min, oa.bounds.max, ob.bounds.min, ob.bounds.max);
      let distanceM = boxDist;
      let analyticalOverlap = false;
      let distanceMethod = "aabb";

      if (oa.geomKind === "box" && ob.geomKind === "box") {
        distanceM = boxDist;
        analyticalOverlap = aabbOverlapVolume(oa.min, oa.max, ob.min, ob.max) > 1e-12;
        distanceMethod = "exact_aabb";
      } else if (oa.geomKind === "cylinder" && ob.geomKind === "cylinder") {
        const segDist = segmentSegmentDistance(oa.start, oa.end, ob.start, ob.end);
        const rawGap = segDist - (oa.radius + ob.radius);
        distanceM = Math.max(0, rawGap);
        analyticalOverlap = rawGap < -1e-9;
        distanceMethod = "exact_capsule_segment";
      } else if (overlapVoxelCount > 0) {
        distanceM = 0;
        distanceMethod = "voxel_overlap";
      } else if (boxDist <= minClearanceM + 2 * edge) {
        // Compute tighter voxel-center distance when within clearance band
        const ptsA = objectWorldCenters[i];
        const ptsB = objectWorldCenters[j];
        if (ptsA.length > 0 && ptsB.length > 0 && ptsA.length * ptsB.length <= 2_500_000) {
          let bestSq = Infinity;
          for (let a = 0; a < ptsA.length; a++) {
            const pa = ptsA[a];
            for (let b = 0; b < ptsB.length; b++) {
              const pb = ptsB[b];
              const dx = pa[0] - pb[0];
              const dy = pa[1] - pb[1];
              const dz = pa[2] - pb[2];
              const d2 = dx * dx + dy * dy + dz * dz;
              if (d2 < bestSq) bestSq = d2;
            }
          }
          // Subtract voxel half-widths along axis to estimate surface-to-surface gap
          distanceM = Math.max(0, Math.sqrt(bestSq) - edge);
          distanceMethod = "voxel_surface";
        }
      }

      let isClash = overlapVoxelCount > 0 || analyticalOverlap;
      let overlapVolM3 = overlapVoxelCount * voxelVol;
      if (oa.geomKind === "box" && ob.geomKind === "box") {
        // Use exact analytical AABB overlap volume for box-box pairs
        const exactOverlap = aabbOverlapVolume(oa.min, oa.max, ob.min, ob.max);
        isClash = exactOverlap > 1e-12;
        overlapVolM3 = exactOverlap;
      }
      if (isClash) distanceM = 0;

      if (distanceM < minClearanceFoundM) minClearanceFoundM = distanceM;

      const pairRec = {
        a: oa.id,
        b: ob.id,
        clash: isClash,
        distanceM,
        distanceMethod,
        overlapVoxelCount,
        overlapVolumeM3: overlapVolM3,
      };
      pairs.push(pairRec);

      if (isClash) {
        clashes.push({
          ...pairRec,
          sampleClashPoints,
        });
      } else if (minClearanceM > 0 && distanceM < minClearanceM - 1e-9) {
        clearanceViolations.push({
          ...pairRec,
          requiredClearanceM: minClearanceM,
          deficitM: minClearanceM - distanceM,
        });
      }
    }
  }

  const out = {
    ok: true,
    voxelSizeM: edge,
    minClearanceRequiredM: minClearanceM,
    hasClashes: clashes.length > 0,
    hasClearanceViolations: clearanceViolations.length > 0,
    clashCount: clashes.length,
    clearanceViolationCount: clearanceViolations.length,
    minClearanceFoundM: Number.isFinite(minClearanceFoundM) ? minClearanceFoundM : null,
    sceneBoundsMin: gMin,
    sceneBoundsMax: gMax,
    objects: objectSummaries,
    clashes,
    clearanceViolations,
    pairs,
  };

  if (p.checkSupportCollapse) {
    const struct = new VoxelStructure([...unionGlobalVoxels.values()], {
      voxelSize: edge,
      origin: gMin,
    });
    const detached = struct.collapseUnsupported();
    out.supportCollapse = {
      totalVoxels: unionGlobalVoxels.size,
      supportedVoxels: struct.intactCount(),
      unsupportedVoxels: detached.length,
      allSupported: detached.length === 0,
    };
  }

  if (p.blast && typeof p.blast === "object") {
    out.blast = evaluateBlastLoad(
      Number(p.blast.distanceM ?? 10),
      Number(p.blast.tntEquivalentKg ?? 1),
      { surfaceBurst: Boolean(p.blast.surfaceBurst) },
    );
  }

  return out;
}

/* ── Main Stdin -> Stdout Dispatcher ─────────────────────────────────────── */

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

function dispatch(solver, payload) {
  switch (solver) {
    case "dm_solve_truss":
    case "truss":
      return handleTruss(payload);
    case "dm_solve_frame3d":
    case "frame3d":
    case "frame2d":
      return handleFrame3D(payload);
    case "dm_solve_circuit":
    case "circuit":
      return handleCircuit(payload);
    case "dm_solve_thermal":
    case "thermal":
      return handleThermal(payload);
    case "dm_check_voxel_clearance":
    case "voxel_clearance":
    case "voxel":
      return handleVoxelClearance(payload);
    case "health":
      return {
        ok: true,
        nodeVersion: process.version,
        materials: Object.keys(MATERIALS),
        solvers: [
          "dm_solve_truss",
          "dm_solve_frame3d",
          "dm_solve_circuit",
          "dm_solve_thermal",
          "dm_check_voxel_clearance",
        ],
      };
    default:
      return { ok: false, error: `unknown_solver:${solver}` };
  }
}

async function main() {
  try {
    const raw = (await readStdin()).trim();
    if (!raw) {
      process.stdout.write(JSON.stringify({ ok: false, error: "empty_stdin" }) + "\n");
      process.exitCode = 1;
      return;
    }
    const req = JSON.parse(raw);
    const solver = req.solver ?? req.tool ?? "";
    const payload = req.payload ?? req.args ?? req.arguments ?? {};
    const result = dispatch(solver, payload);
    process.stdout.write(JSON.stringify(result, jsonReplacer) + "\n");
  } catch (err) {
    process.stdout.write(
      JSON.stringify({ ok: false, error: "dispatcher_exception", detail: err?.message ?? String(err) }) + "\n",
    );
    process.exitCode = 1;
  }
}

main();
