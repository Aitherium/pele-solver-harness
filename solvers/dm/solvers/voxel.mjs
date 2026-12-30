/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/**
 * Triangle Mesh Voxelizer, Structural Support-Collapse Voxel Lattice,
 * and Civil Blast Overpressure Engineering Model (UFC 3-340-02 / Kinney & Graham).
 *
 * Pure deterministic ESM; zero DOM or renderer dependencies.
 */

import { EPS, clamp } from "../core/math.mjs";

/* ── 1. Triangle Mesh Voxelizer (Surface + Optional Solid Ray-Parity Fill) ─ */

export function computeMeshBounds(positions) {
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (let i = 0; i + 2 < positions.length; i += 3) {
    const x = positions[i], y = positions[i + 1], z = positions[i + 2];
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
    if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
  }
  if (!Number.isFinite(minX)) {
    return { min: [0, 0, 0], max: [0, 0, 0], size: [0, 0, 0], center: [0, 0, 0] };
  }
  return {
    min: [minX, minY, minZ],
    max: [maxX, maxY, maxZ],
    size: [maxX - minX, maxY - minY, maxZ - minZ],
    center: [(minX + maxX) * 0.5, (minY + maxY) * 0.5, (minZ + maxZ) * 0.5],
  };
}

/**
 * Voxelize an indexed or non-indexed triangle mesh onto a uniform cubic lattice.
 * Returns { edge, dims: [nx, ny, nz], origin: [minX, minY, minZ], voxels: [[gx, gy, gz], ...] }.
 */
export function voxelizeTriangles(positions, indices = null, options = {}) {
  const bounds = computeMeshBounds(positions);
  const maxExtent = Math.max(bounds.size[0], bounds.size[1], bounds.size[2], EPS);
  const maxAxis = Math.max(2, (options.maxAxis ?? 16) | 0);
  const edge = options.voxelSize ?? (maxExtent / maxAxis);
  const nx = Math.max(1, Math.ceil(bounds.size[0] / edge + 1e-6));
  const ny = Math.max(1, Math.ceil(bounds.size[1] / edge + 1e-6));
  const nz = Math.max(1, Math.ceil(bounds.size[2] / edge + 1e-6));

  const occupied = new Uint8Array(nx * ny * nz);
  const idxOf = (gx, gy, gz) => (gy * nz + gz) * nx + gx;

  const triCount = indices ? Math.floor(indices.length / 3) : Math.floor(positions.length / 9);
  for (let t = 0; t < triCount; t++) {
    const i0 = (indices ? indices[t * 3] : t * 3) * 3;
    const i1 = (indices ? indices[t * 3 + 1] : t * 3 + 1) * 3;
    const i2 = (indices ? indices[t * 3 + 2] : t * 3 + 2) * 3;
    const ax = positions[i0], ay = positions[i0 + 1], az = positions[i0 + 2];
    const bx = positions[i1], by = positions[i1 + 1], bz = positions[i1 + 2];
    const cx = positions[i2], cy = positions[i2 + 1], cz = positions[i2 + 2];

    const e1 = Math.hypot(bx - ax, by - ay, bz - az);
    const e2 = Math.hypot(cx - ax, cy - ay, cz - az);
    const e3 = Math.hypot(cx - bx, cy - by, cz - bz);
    const steps = Math.max(1, Math.ceil((Math.max(e1, e2, e3) / edge) * 2));

    for (let u = 0; u <= steps; u++) {
      for (let v = 0; v <= steps - u; v++) {
        const fu = u / steps;
        const fv = v / steps;
        const fw = 1 - fu - fv;
        const px = ax * fw + bx * fu + cx * fv;
        const py = ay * fw + by * fu + cy * fv;
        const pz = az * fw + bz * fu + cz * fv;
        const gx = clamp(Math.floor((px - bounds.min[0]) / edge), 0, nx - 1);
        const gy = clamp(Math.floor((py - bounds.min[1]) / edge), 0, ny - 1);
        const gz = clamp(Math.floor((pz - bounds.min[2]) / edge), 0, nz - 1);
        occupied[idxOf(gx, gy, gz)] = 1;
      }
    }
  }

  // Optional solid fill along X scanlines (simple flood from outer shell for closed boxes/meshes)
  if (options.solid) {
    for (let gy = 0; gy < ny; gy++) {
      for (let gz = 0; gz < nz; gz++) {
        let first = -1, last = -1;
        for (let gx = 0; gx < nx; gx++) {
          if (occupied[idxOf(gx, gy, gz)]) {
            if (first < 0) first = gx;
            last = gx;
          }
        }
        if (first >= 0 && last > first) {
          for (let gx = first; gx <= last; gx++) occupied[idxOf(gx, gy, gz)] = 1;
        }
      }
    }
  }

  const voxels = [];
  for (let gy = 0; gy < ny; gy++) {
    for (let gz = 0; gz < nz; gz++) {
      for (let gx = 0; gx < nx; gx++) {
        if (occupied[idxOf(gx, gy, gz)]) voxels.push([gx, gy, gz]);
      }
    }
  }
  return { edge, dims: [nx, ny, nz], origin: bounds.min, voxels };
}

/* ── 2. Destructible Structural Voxel Lattice with Support Connectivity ──── */

export class VoxelStructure {
  constructor(voxels, options = {}) {
    this.voxelSize = options.voxelSize ?? 0.25;
    this.origin = options.origin ? [...options.origin] : [0, 0, 0];
    this.density = options.density ?? 2400; // kg/m^3 (concrete default)
    this.cells = new Map();
    for (const v of voxels) {
      const key = `${v[0]},${v[1]},${v[2]}`;
      this.cells.set(key, { gx: v[0], gy: v[1], gz: v[2], intact: true, health: 1.0 });
    }
  }

  cellWorldCenter(c) {
    return [
      this.origin[0] + (c.gx + 0.5) * this.voxelSize,
      this.origin[1] + (c.gy + 0.5) * this.voxelSize,
      this.origin[2] + (c.gz + 0.5) * this.voxelSize,
    ];
  }

  intactCount() {
    let n = 0;
    for (const c of this.cells.values()) if (c.intact) n++;
    return n;
  }

  /** Remove all intact cells within `radius` meters of `worldPoint`. Returns detached cell records. */
  excavateSphere(worldPoint, radius) {
    const r2 = radius * radius;
    const removed = [];
    for (const c of this.cells.values()) {
      if (!c.intact) continue;
      const p = this.cellWorldCenter(c);
      const dx = p[0] - worldPoint[0], dy = p[1] - worldPoint[1], dz = p[2] - worldPoint[2];
      if (dx * dx + dy * dy + dz * dz <= r2) {
        c.intact = false;
        removed.push({ ...c, worldPos: p });
      }
    }
    return removed;
  }

  /**
   * 6-neighbor BFS from foundation layer (gy === 0). Any intact voxel not reachable
   * from a grounded support detaches and is returned for dynamic rigid-body debris spawning.
   */
  collapseUnsupported() {
    const supported = new Set();
    const queue = [];
    for (const [k, c] of this.cells.entries()) {
      if (c.intact && c.gy === 0) {
        supported.add(k);
        queue.push(c);
      }
    }
    const dirs = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
    let head = 0;
    while (head < queue.length) {
      const cur = queue[head++];
      for (const [dx, dy, dz] of dirs) {
        const nk = `${cur.gx + dx},${cur.gy + dy},${cur.gz + dz}`;
        if (supported.has(nk)) continue;
        const nb = this.cells.get(nk);
        if (nb && nb.intact) {
          supported.add(nk);
          queue.push(nb);
        }
      }
    }

    const detached = [];
    for (const [k, c] of this.cells.entries()) {
      if (c.intact && !supported.has(k)) {
        c.intact = false;
        detached.push({ ...c, worldPos: this.cellWorldCenter(c) });
      }
    }
    return detached;
  }
}

/* ── 3. Civil Structural Blast-Load Model (Kinney & Graham / UFC 3-340-02) ─ */

const P_ATM = 101325; // Pa (ISA sea level)

/**
 * Evaluate free-air or surface-burst blast wave parameters at standoff distance R (m)
 * for an accidental industrial explosion of TNT-equivalent mass W_kg (kg).
 * References: Kinney & Graham (1985), UFC 3-340-02.
 */
export function evaluateBlastLoad(distanceM, tntEquivalentKg, options = {}) {
  const surfaceFactor = options.surfaceBurst ? 1.8 : 1.0;
  const W = Math.max(1e-6, tntEquivalentKg * surfaceFactor);
  const Z = Math.max(0.053, Math.max(0, distanceM) / Math.cbrt(W));

  const incidentOverpressurePa =
    P_ATM *
    (808 * (1 + (Z / 4.5) ** 2)) /
    (Math.sqrt(1 + (Z / 0.048) ** 2) * Math.sqrt(1 + (Z / 0.32) ** 2) * Math.sqrt(1 + (Z / 1.35) ** 2));

  // Rankine-Hugoniot normal reflection in ideal air (gamma = 1.4)
  const reflectedOverpressurePa =
    (2 * incidentOverpressurePa * (7 * P_ATM + 4 * incidentOverpressurePa)) /
    (7 * P_ATM + incidentOverpressurePa);

  const positiveDurationS =
    ((980 * (1 + (Z / 0.54) ** 10)) /
      ((1 + (Z / 0.02) ** 3) * (1 + (Z / 0.74) ** 6) * Math.sqrt(1 + (Z / 6.9) ** 2))) *
    Math.cbrt(W) *
    1e-3;

  const incidentImpulsePaS =
    ((0.067 * Math.sqrt(1 + (Z / 0.23) ** 4)) / (Z * Z * Math.cbrt(1 + (Z / 1.55) ** 3))) *
    100 *
    Math.cbrt(W);

  return {
    scaledDistanceZ: Z,
    incidentOverpressurePa,
    reflectedOverpressurePa,
    positiveDurationS,
    incidentImpulsePaS,
  };
}
