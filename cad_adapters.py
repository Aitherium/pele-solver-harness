"""Clean-room deterministic CAD/BIM/PDF/XLSX/PNG/PLY adapters and 3D clash engine.

Provides pure-Python + NumPy/SciPy (with optional fast-paths when ezdxf,
ifcopenshell, fitz/PyMuPDF, pdfplumber, pypdf, or openpyxl are installed)
parsers and geometric verifiers across all engineering artifact formats:
  - DXF: units/title-block cross-check, layers, blocks/inserts, dimensions,
    TEXT/MTEXT/ATTRIB schedules, LINE/LWPOLYLINE/POLYLINE/CIRCLE/ARC/SOLID/POINT,
    closed-polygon areas & lengths.
  - IFC4 / IFC2X3: subprocess crash-probe guard for ifcopenshell, unit scale
    normalization (m/mm/ft/in), chained IfcLocalPlacement 4x4 transforms,
    3D solid extraction (extruded profiles, swept disks, faceted breps,
    triangulated facesets, boolean clippings, mapped items), real 3D AABB +
    15-axis SAT OBB clash detection with clearance inflation & penetration
    depth in mm, vertical/lateral clearances, and BFS network connectivity.
  - STEP (ISO-10303-21 AP203/AP214/AP242): schema, units, solid/face topology,
    CARTESIAN_POINT cloud, CIRCLE radii, AXIS2_PLACEMENT_3D, AABB + PCA OBB.
  - FCStd (FreeCAD ZIP + Document.xml + *.brp): metadata, object tree,
    parameters, placements, ExpressionEngine, and OpenCASCADE BRep vertex AABB/OBB.
  - PDF engineering prints: multi-tier vector text, title-block fields,
    callout tags, tables, low-text scanned-page detection + optional
    pdftoppm/tesseract OCR fallback.
  - XLSX workbooks: formula error scanner (#REF!, #DIV/0!, etc.), data_only vs
    formula audit, uncached formula detection, schedule extraction, legacy .xls.
  - PNG & PLY: pure-Python PNG IHDR/CRC verification and ASCII PLY bounds/Z stats.
"""

from __future__ import annotations

from collections import deque
import contextlib
import dataclasses
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Any, Callable, Sequence
import xml.etree.ElementTree as ET
import zipfile
import zlib

try:
  import numpy as np  # type: ignore
except ImportError:  # pragma: no cover - pure-Python fallback works too
  np = None  # type: ignore[assignment]


_UNIT_TO_METRES: dict[int, tuple[str, float]] = {
    0: ("unitless", 1.0),
    1: ("inches", 0.0254),
    2: ("feet", 0.3048),
    3: ("miles", 1609.344),
    4: ("millimeters", 0.001),
    5: ("centimeters", 0.01),
    6: ("meters", 1.0),
    7: ("kilometers", 1000.0),
    8: ("microinches", 2.54e-8),
    9: ("mils", 2.54e-5),
    10: ("yards", 0.9144),
}

_XLSX_FORMULA_ERRORS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!")


# ---------------------------------------------------------------------------
# 3D Linear Algebra, AABB, PCA OBB & 15-Axis SAT Collision Engine
# ---------------------------------------------------------------------------

Vec3 = tuple[float, float, float]
Mat4 = tuple[
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
]

IDENTITY_MAT4: Mat4 = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


def _v_add(a: Vec3, b: Vec3) -> Vec3:
  return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_sub(a: Vec3, b: Vec3) -> Vec3:
  return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_dot(a: Vec3, b: Vec3) -> float:
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_cross(a: Vec3, b: Vec3) -> Vec3:
  return (
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
  )


def _v_norm(a: Vec3) -> float:
  return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _v_unit(a: Vec3, fallback: Vec3 = (1.0, 0.0, 0.0)) -> Vec3:
  n = _v_norm(a)
  if n <= 1e-12:
    return fallback
  return (a[0] / n, a[1] / n, a[2] / n)


def mat4_mul(a: Mat4, b: Mat4) -> Mat4:
  """Multiplies two 4x4 homogeneous matrices."""
  rows: list[tuple[float, float, float, float]] = []
  for i in range(4):
    row = tuple(
        sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)
    )
    rows.append(row)  # type: ignore[arg-type]
  return (rows[0], rows[1], rows[2], rows[3])


def mat4_transform_point(m: Mat4, p: Vec3) -> Vec3:
  """Applies 4x4 homogeneous transform to 3D point."""
  x, y, z = p
  return (
      m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
      m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
      m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
  )


def mat4_from_axis2_placement_3d(
    location: Vec3 = (0.0, 0.0, 0.0),
    axis: Vec3 | None = None,
    ref_direction: Vec3 | None = None,
) -> Mat4:
  """Builds 4x4 transform matrix from IFC/STEP Axis2Placement3D vectors."""
  z_ax = _v_unit(axis if axis is not None else (0.0, 0.0, 1.0), (0.0, 0.0, 1.0))
  raw_x = ref_direction if ref_direction is not None else (
      (1.0, 0.0, 0.0) if abs(z_ax[0]) < 0.9 else (0.0, 1.0, 0.0)
  )
  # Gram-Schmidt orthogonalization against z_ax
  proj = _v_dot(raw_x, z_ax)
  x_orth = _v_sub(raw_x, (z_ax[0] * proj, z_ax[1] * proj, z_ax[2] * proj))
  if _v_norm(x_orth) <= 1e-12:
    cand = (1.0, 0.0, 0.0) if abs(z_ax[0]) < 0.9 else (0.0, 1.0, 0.0)
    proj = _v_dot(cand, z_ax)
    x_orth = _v_sub(cand, (z_ax[0] * proj, z_ax[1] * proj, z_ax[2] * proj))
  x_ax = _v_unit(x_orth, (1.0, 0.0, 0.0))
  y_ax = _v_unit(_v_cross(z_ax, x_ax), (0.0, 1.0, 0.0))
  return (
      (x_ax[0], y_ax[0], z_ax[0], location[0]),
      (x_ax[1], y_ax[1], z_ax[1], location[1]),
      (x_ax[2], y_ax[2], z_ax[2], location[2]),
      (0.0, 0.0, 0.0, 1.0),
  )


def _jacobi_sym3(mat: list[list[float]]) -> tuple[Vec3, Vec3, Vec3]:
  """Pure-Python 3x3 symmetric Jacobi eigensolver returning 3 orthonormal axes."""
  a = [row[:] for row in mat]
  v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
  for _ in range(30):
    p, q = 0, 1
    best = abs(a[0][1])
    for i, j in ((0, 2), (1, 2)):
      if abs(a[i][j]) > best:
        best = abs(a[i][j])
        p, q = i, j
    if best <= 1e-12:
      break
    app, aqq, apq = a[p][p], a[q][q], a[p][q]
    tau = (aqq - app) / (2.0 * apq)
    t = (
        1.0 / (abs(tau) + math.sqrt(1.0 + tau * tau))
        if tau >= 0.0
        else -1.0 / (abs(tau) + math.sqrt(1.0 + tau * tau))
    )
    c = 1.0 / math.sqrt(1.0 + t * t)
    s = t * c
    a[p][p] = app - t * apq
    a[q][q] = aqq + t * apq
    a[p][q] = a[q][p] = 0.0
    for r in range(3):
      if r not in (p, q):
        arp, arq = a[r][p], a[r][q]
        a[r][p] = a[p][r] = c * arp - s * arq
        a[r][q] = a[q][r] = s * arp + c * arq
    for r in range(3):
      vrp, vrq = v[r][p], v[r][q]
      v[r][p] = c * vrp - s * vrq
      v[r][q] = s * vrp + c * vrq
  axes = (
      _v_unit((v[0][0], v[1][0], v[2][0]), (1.0, 0.0, 0.0)),
      _v_unit((v[0][1], v[1][1], v[2][1]), (0.0, 1.0, 0.0)),
      _v_unit((v[0][2], v[1][2], v[2][2]), (0.0, 0.0, 1.0)),
  )
  return axes


@dataclasses.dataclass(frozen=True)
class AABB:
  """Axis-aligned 3D bounding box."""

  min_pt: Vec3
  max_pt: Vec3

  @classmethod
  def from_points(cls, pts: Sequence[Vec3]) -> "AABB":
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    return cls((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

  @property
  def size(self) -> Vec3:
    return (
        self.max_pt[0] - self.min_pt[0],
        self.max_pt[1] - self.min_pt[1],
        self.max_pt[2] - self.min_pt[2],
    )

  @property
  def center(self) -> Vec3:
    return (
        0.5 * (self.min_pt[0] + self.max_pt[0]),
        0.5 * (self.min_pt[1] + self.max_pt[1]),
        0.5 * (self.min_pt[2] + self.max_pt[2]),
    )

  def expanded(self, pad: float) -> "AABB":
    return AABB(
        (self.min_pt[0] - pad, self.min_pt[1] - pad, self.min_pt[2] - pad),
        (self.max_pt[0] + pad, self.max_pt[1] + pad, self.max_pt[2] + pad),
    )

  def penetration_depth(self, other: "AABB") -> float:
    """Returns >0 overlap depth on shallowest axis, or <=0 separation."""
    dx = min(self.max_pt[0], other.max_pt[0]) - max(self.min_pt[0], other.min_pt[0])
    dy = min(self.max_pt[1], other.max_pt[1]) - max(self.min_pt[1], other.min_pt[1])
    dz = min(self.max_pt[2], other.max_pt[2]) - max(self.min_pt[2], other.min_pt[2])
    if dx > 0.0 and dy > 0.0 and dz > 0.0:
      return min(dx, dy, dz)
    # Negative separation distance when disjoint
    gap_x = max(0.0, max(self.min_pt[0] - other.max_pt[0], other.min_pt[0] - self.max_pt[0]))
    gap_y = max(0.0, max(self.min_pt[1] - other.max_pt[1], other.min_pt[1] - self.max_pt[1]))
    gap_z = max(0.0, max(self.min_pt[2] - other.max_pt[2], other.min_pt[2] - self.max_pt[2]))
    return -math.sqrt(gap_x * gap_x + gap_y * gap_y + gap_z * gap_z)

  def to_dict(self) -> dict[str, Any]:
    return {
        "min": [round(v, 6) for v in self.min_pt],
        "max": [round(v, 6) for v in self.max_pt],
        "size": [round(v, 6) for v in self.size],
        "center": [round(v, 6) for v in self.center],
    }


@dataclasses.dataclass(frozen=True)
class OBB:
  """Oriented 3D bounding box supporting exact 15-axis SAT collision."""

  center: Vec3
  axes: tuple[Vec3, Vec3, Vec3]  # 3 orthonormal local axes in world coords
  half_extents: Vec3

  @classmethod
  def from_aabb(cls, box: AABB) -> "OBB":
    sz = box.size
    return cls(
        center=box.center,
        axes=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        half_extents=(0.5 * sz[0], 0.5 * sz[1], 0.5 * sz[2]),
    )

  @classmethod
  def from_transform_local_box(
      cls, mat: Mat4, local_min: Vec3, local_max: Vec3
  ) -> "OBB":
    lc = (
        0.5 * (local_min[0] + local_max[0]),
        0.5 * (local_min[1] + local_max[1]),
        0.5 * (local_min[2] + local_max[2]),
    )
    wc = mat4_transform_point(mat, lc)
    ax0 = (mat[0][0], mat[1][0], mat[2][0])
    ax1 = (mat[0][1], mat[1][1], mat[2][1])
    ax2 = (mat[0][2], mat[1][2], mat[2][2])
    s0, s1, s2 = _v_norm(ax0), _v_norm(ax1), _v_norm(ax2)
    u0 = _v_unit(ax0, (1.0, 0.0, 0.0))
    u1 = _v_unit(ax1, (0.0, 1.0, 0.0))
    u2 = _v_unit(ax2, (0.0, 0.0, 1.0))
    he = (
        0.5 * abs(local_max[0] - local_min[0]) * (s0 or 1.0),
        0.5 * abs(local_max[1] - local_min[1]) * (s1 or 1.0),
        0.5 * abs(local_max[2] - local_min[2]) * (s2 or 1.0),
    )
    return cls(center=wc, axes=(u0, u1, u2), half_extents=he)

  @classmethod
  def from_points_pca(cls, pts: Sequence[Vec3]) -> "OBB":
    if not pts:
      return cls((0.0, 0.0, 0.0), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0))
    if len(pts) < 3:
      return cls.from_aabb(AABB.from_points(pts))
    n = float(len(pts))
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    mz = sum(p[2] for p in pts) / n
    if np is not None:
      arr = np.asarray(pts, dtype=float)
      centered = arr - np.array([mx, my, mz])
      cov = (centered.T @ centered) / max(1.0, n)
      _, vecs = np.linalg.eigh(cov)
      axes: tuple[Vec3, Vec3, Vec3] = (
          _v_unit((float(vecs[0, 2]), float(vecs[1, 2]), float(vecs[2, 2])), (1.0, 0.0, 0.0)),
          _v_unit((float(vecs[0, 1]), float(vecs[1, 1]), float(vecs[2, 1])), (0.0, 1.0, 0.0)),
          _v_unit((float(vecs[0, 0]), float(vecs[1, 0]), float(vecs[2, 0])), (0.0, 0.0, 1.0)),
      )
    else:
      cov_m = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
      for x, y, z in pts:
        dx, dy, dz = x - mx, y - my, z - mz
        cov_m[0][0] += dx * dx
        cov_m[0][1] += dx * dy
        cov_m[0][2] += dx * dz
        cov_m[1][1] += dy * dy
        cov_m[1][2] += dy * dz
        cov_m[2][2] += dz * dz
      cov_m[1][0] = cov_m[0][1]
      cov_m[2][0] = cov_m[0][2]
      cov_m[2][1] = cov_m[1][2]
      axes = _jacobi_sym3(cov_m)
    # Ensure right-handed orthonormal basis
    u0 = _v_unit(axes[0], (1.0, 0.0, 0.0))
    proj1 = _v_dot(axes[1], u0)
    u1 = _v_unit(_v_sub(axes[1], (u0[0] * proj1, u0[1] * proj1, u0[2] * proj1)), (0.0, 1.0, 0.0))
    u2 = _v_unit(_v_cross(u0, u1), (0.0, 0.0, 1.0))
    p0 = [_v_dot(p, u0) for p in pts]
    p1 = [_v_dot(p, u1) for p in pts]
    p2 = [_v_dot(p, u2) for p in pts]
    c0 = 0.5 * (min(p0) + max(p0))
    c1 = 0.5 * (min(p1) + max(p1))
    c2 = 0.5 * (min(p2) + max(p2))
    world_c = (
        u0[0] * c0 + u1[0] * c1 + u2[0] * c2,
        u0[1] * c0 + u1[1] * c1 + u2[1] * c2,
        u0[2] * c0 + u1[2] * c1 + u2[2] * c2,
    )
    he = (
        0.5 * (max(p0) - min(p0)),
        0.5 * (max(p1) - min(p1)),
        0.5 * (max(p2) - min(p2)),
    )
    return cls(center=world_c, axes=(u0, u1, u2), half_extents=he)

  @classmethod
  def from_points_in_frame(
      cls, pts: Sequence[Vec3], axes: tuple[Vec3, Vec3, Vec3]
  ) -> "OBB":
    if not pts:
      return cls((0.0, 0.0, 0.0), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0))
    u0 = _v_unit(axes[0], (1.0, 0.0, 0.0))
    proj1 = _v_dot(axes[1], u0)
    u1 = _v_unit(_v_sub(axes[1], (u0[0] * proj1, u0[1] * proj1, u0[2] * proj1)), (0.0, 1.0, 0.0))
    u2 = _v_unit(_v_cross(u0, u1), (0.0, 0.0, 1.0))
    p0 = [_v_dot(p, u0) for p in pts]
    p1 = [_v_dot(p, u1) for p in pts]
    p2 = [_v_dot(p, u2) for p in pts]
    c0 = 0.5 * (min(p0) + max(p0))
    c1 = 0.5 * (min(p1) + max(p1))
    c2 = 0.5 * (min(p2) + max(p2))
    world_c = (
        u0[0] * c0 + u1[0] * c1 + u2[0] * c2,
        u0[1] * c0 + u1[1] * c1 + u2[1] * c2,
        u0[2] * c0 + u1[2] * c1 + u2[2] * c2,
    )
    he = (
        0.5 * (max(p0) - min(p0)),
        0.5 * (max(p1) - min(p1)),
        0.5 * (max(p2) - min(p2)),
    )
    return cls(center=world_c, axes=(u0, u1, u2), half_extents=he)

  def expanded(self, pad: float) -> "OBB":
    return OBB(
        center=self.center,
        axes=self.axes,
        half_extents=(
            self.half_extents[0] + pad,
            self.half_extents[1] + pad,
            self.half_extents[2] + pad,
        ),
    )

  def corners(self) -> list[Vec3]:
    u0, u1, u2 = self.axes
    hx, hy, hz = self.half_extents
    out: list[Vec3] = []
    for sx in (-1.0, 1.0):
      for sy in (-1.0, 1.0):
        for sz in (-1.0, 1.0):
          out.append((
              self.center[0] + sx * hx * u0[0] + sy * hy * u1[0] + sz * hz * u2[0],
              self.center[1] + sx * hx * u0[1] + sy * hy * u1[1] + sz * hz * u2[1],
              self.center[2] + sx * hx * u0[2] + sy * hy * u1[2] + sz * hz * u2[2],
          ))
    return out

  def world_aabb(self) -> AABB:
    return AABB.from_points(self.corners())

  def to_dict(self) -> dict[str, Any]:
    return {
        "center": [round(v, 6) for v in self.center],
        "axes": [[round(c, 6) for c in ax] for ax in self.axes],
        "half_extents": [round(v, 6) for v in self.half_extents],
        "full_extents": [round(2.0 * v, 6) for v in self.half_extents],
    }


def sat_obb_penetration(obb_a: OBB, obb_b: OBB) -> float:
  """15-axis Separating Axis Theorem penetration depth between two OBBs.

  Returns positive penetration depth (smallest overlap across all 15 axes) if
  intersecting, or <= 0 (negative minimum separation gap) if disjoint.
  """
  t_vec = _v_sub(obb_b.center, obb_a.center)
  axes_a = obb_a.axes
  axes_b = obb_b.axes
  ea = obb_a.half_extents
  eb = obb_b.half_extents

  test_axes: list[Vec3] = [axes_a[0], axes_a[1], axes_a[2], axes_b[0], axes_b[1], axes_b[2]]
  for i in range(3):
    for j in range(3):
      cp = _v_cross(axes_a[i], axes_b[j])
      n = _v_norm(cp)
      if n > 1e-8:
        test_axes.append((cp[0] / n, cp[1] / n, cp[2] / n))

  min_overlap = math.inf
  for axis in test_axes:
    ra = (
        ea[0] * abs(_v_dot(axes_a[0], axis))
        + ea[1] * abs(_v_dot(axes_a[1], axis))
        + ea[2] * abs(_v_dot(axes_a[2], axis))
    )
    rb = (
        eb[0] * abs(_v_dot(axes_b[0], axis))
        + eb[1] * abs(_v_dot(axes_b[1], axis))
        + eb[2] * abs(_v_dot(axes_b[2], axis))
    )
    dist = abs(_v_dot(t_vec, axis))
    overlap = (ra + rb) - dist
    if overlap <= 0.0:
      # Separating axis found; negative value is gap along this axis
      if overlap < min_overlap:
        min_overlap = overlap
      return overlap
    if overlap < min_overlap:
      min_overlap = overlap
  return min_overlap


def _segment_segment_distance(a0: Vec3, a1: Vec3, b0: Vec3, b1: Vec3) -> float:
  """Exact Euclidean distance between two finite 3D line segments [a0, a1] and [b0, b1]."""
  d1 = _v_sub(a1, a0)
  d2 = _v_sub(b1, b0)
  r = _v_sub(a0, b0)
  a = _v_dot(d1, d1)
  e = _v_dot(d2, d2)
  f = _v_dot(d2, r)
  eps = 1e-12
  if a <= eps and e <= eps:
    return _v_norm(r)
  if a <= eps:
    s = 0.0
    t = max(0.0, min(1.0, f / e))
  else:
    c = _v_dot(d1, r)
    if e <= eps:
      t = 0.0
      s = max(0.0, min(1.0, -c / a))
    else:
      b = _v_dot(d1, d2)
      denom = a * e - b * b
      if denom > eps:
        s = max(0.0, min(1.0, (b * f - c * e) / denom))
      else:
        s = 0.0
      t = (b * s + f) / e
      if t < 0.0:
        t = 0.0
        s = max(0.0, min(1.0, -c / a))
      elif t > 1.0:
        t = 1.0
        s = max(0.0, min(1.0, (b - c) / a))
  c1 = (a0[0] + s * d1[0], a0[1] + s * d1[1], a0[2] + s * d1[2])
  c2 = (b0[0] + t * d2[0], b0[1] + t * d2[1], b0[2] + t * d2[2])
  return _v_norm(_v_sub(c1, c2))


def _segment_obb_distance(p0: Vec3, p1: Vec3, obb: OBB) -> float:
  """Exact analytical Euclidean distance between 3D line segment [p0, p1] and 3D OBB."""
  c = obb.center
  u0, u1, u2 = obb.axes
  he = obb.half_extents
  d0 = _v_sub(p0, c)
  d1 = _v_sub(p1, c)
  q0 = (_v_dot(d0, u0), _v_dot(d0, u1), _v_dot(d0, u2))
  q1 = (_v_dot(d1, u0), _v_dot(d1, u1), _v_dot(d1, u2))
  dv = (q1[0] - q0[0], q1[1] - q0[1], q1[2] - q0[2])

  # Squared distance f(t) = sum_k clamp_dist(q0[k] + t*dv[k], [-he[k], he[k]])^2
  # is convex, C^1-smooth, and piecewise quadratic across breakpoints in (0, 1).
  ts = [0.0, 1.0]
  for k in range(3):
    dk = dv[k]
    if abs(dk) > 1e-15:
      for bound in (-he[k], he[k]):
        t_b = (bound - q0[k]) / dk
        if 0.0 < t_b < 1.0:
          ts.append(t_b)
  ts.sort()

  def _eval_sq(t: float) -> float:
    s = 0.0
    for k in range(3):
      x = q0[k] + t * dv[k]
      hk = he[k]
      if x < -hk:
        diff = x + hk
        s += diff * diff
      elif x > hk:
        diff = x - hk
        s += diff * diff
    return s

  best_sq = min(_eval_sq(0.0), _eval_sq(1.0))
  for idx in range(len(ts) - 1):
    ta, tb = ts[idx], ts[idx + 1]
    if tb - ta <= 1e-15:
      continue
    t_mid = 0.5 * (ta + tb)
    a_coef = 0.0
    b_coef = 0.0
    for k in range(3):
      dk = dv[k]
      hk = he[k]
      x_mid = q0[k] + t_mid * dk
      if x_mid < -hk:
        a_coef += dk * dk
        b_coef += 2.0 * dk * (q0[k] + hk)
      elif x_mid > hk:
        a_coef += dk * dk
        b_coef += 2.0 * dk * (q0[k] - hk)
    if a_coef > 1e-18:
      t_star = -b_coef / (2.0 * a_coef)
      if t_star < ta:
        t_star = ta
      elif t_star > tb:
        t_star = tb
      val = _eval_sq(t_star)
      if val < best_sq:
        best_sq = val
    for t_edge in (ta, tb):
      val = _eval_sq(t_edge)
      if val < best_sq:
        best_sq = val
  return math.sqrt(max(0.0, best_sq))


def obb_distance(obb_a: OBB, obb_b: OBB) -> float:
  """Exact Euclidean minimum distance between two 3D OBBs (0.0 if overlapping)."""
  if sat_obb_penetration(obb_a, obb_b) > 0.0:
    return 0.0
  ca, cb = obb_a.center, obb_b.center
  aa, ab = obb_a.axes, obb_b.axes
  ha, hb = obb_a.half_extents, obb_b.half_extents
  u = [0.0, 0.0, 0.0]
  v = [0.0, 0.0, 0.0]
  yu = [0.0, 0.0, 0.0]
  yv = [0.0, 0.0, 0.0]
  t = 1.0
  alpha = 0.5
  for _ in range(60):
    pa = (
        ca[0] + yu[0] * aa[0][0] + yu[1] * aa[1][0] + yu[2] * aa[2][0],
        ca[1] + yu[0] * aa[0][1] + yu[1] * aa[1][1] + yu[2] * aa[2][1],
        ca[2] + yu[0] * aa[0][2] + yu[1] * aa[1][2] + yu[2] * aa[2][2],
    )
    pb = (
        cb[0] + yv[0] * ab[0][0] + yv[1] * ab[1][0] + yv[2] * ab[2][0],
        cb[1] + yv[0] * ab[0][1] + yv[1] * ab[1][1] + yv[2] * ab[2][1],
        cb[2] + yv[0] * ab[0][2] + yv[1] * ab[1][2] + yv[2] * ab[2][2],
    )
    diff = _v_sub(pa, pb)
    nu = [max(-ha[k], min(ha[k], yu[k] - alpha * _v_dot(aa[k], diff))) for k in range(3)]
    nv = [max(-hb[k], min(hb[k], yv[k] + alpha * _v_dot(ab[k], diff))) for k in range(3)]
    step2 = sum((nu[k] - u[k]) ** 2 + (nv[k] - v[k]) ** 2 for k in range(3))
    restart = sum((yu[k] - nu[k]) * (nu[k] - u[k]) + (yv[k] - nv[k]) * (nv[k] - v[k]) for k in range(3)) > 0.0
    if restart:
      t = 1.0
      yu = list(nu)
      yv = list(nv)
    else:
      t_next = 0.5 * (1.0 + math.sqrt(1.0 + 4.0 * t * t))
      beta = (t - 1.0) / t_next
      yu = [nu[k] + beta * (nu[k] - u[k]) for k in range(3)]
      yv = [nv[k] + beta * (nv[k] - v[k]) for k in range(3)]
      t = t_next
    u, v = nu, nv
    if step2 <= 1e-22:
      break
  pa = (
      ca[0] + u[0] * aa[0][0] + u[1] * aa[1][0] + u[2] * aa[2][0],
      ca[1] + u[0] * aa[0][1] + u[1] * aa[1][1] + u[2] * aa[2][1],
      ca[2] + u[0] * aa[0][2] + u[1] * aa[1][2] + u[2] * aa[2][2],
  )
  pb = (
      cb[0] + v[0] * ab[0][0] + v[1] * ab[1][0] + v[2] * ab[2][0],
      cb[1] + v[0] * ab[0][1] + v[1] * ab[1][1] + v[2] * ab[2][1],
      cb[2] + v[0] * ab[0][2] + v[1] * ab[1][2] + v[2] * ab[2][2],
  )
  return _v_norm(_v_sub(pa, pb))


# ---------------------------------------------------------------------------
# 1. DXF Parser & Deliverable Verifier
# ---------------------------------------------------------------------------

def _clean_mtext(raw: str) -> str:
  text = raw.replace("\\P", "\n").replace("\\~", " ")
  text = text.replace("%%d", " deg").replace("%%D", " deg")
  text = text.replace("%%c", " dia ").replace("%%C", " dia ")
  text = text.replace("%%p", "+/-").replace("%%P", "+/-")
  text = re.sub(r"\{\\[fFcChHwWaAqQtT][^;]*;([^}]*)\}", r"\1", text)
  text = re.sub(r"\\[A-Za-z][^;]*;", "", text)
  text = text.replace("{", "").replace("}", "")
  return " ".join(text.split())


def _polygon_area_2d(pts: Sequence[tuple[float, float]]) -> float:
  if len(pts) < 3:
    return 0.0
  total = 0.0
  n = len(pts)
  for i in range(n):
    x1, y1 = pts[i]
    x2, y2 = pts[(i + 1) % n]
    total += x1 * y2 - x2 * y1
  return abs(total) * 0.5


def _polyline_length_2d(pts: Sequence[tuple[float, float]], closed: bool) -> float:
  if len(pts) < 2:
    return 0.0
  total = 0.0
  for i in range(len(pts) - 1):
    total += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
  if closed and len(pts) >= 3:
    total += math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
  return total


def _parse_dxf_ascii(text: str) -> dict[str, Any]:
  """Pure-Python ASCII DXF group-code parser across HEADER/TABLES/BLOCKS/ENTITIES."""
  lines = text.splitlines()
  pairs: list[tuple[int, str]] = []
  i = 0
  while i + 1 < len(lines):
    try:
      code = int(lines[i].strip())
    except ValueError:
      i += 1
      continue
    pairs.append((code, lines[i + 1].rstrip("\r\n")))
    i += 2

  header: dict[str, Any] = {}
  layers: dict[str, dict[str, Any]] = {}
  blocks: dict[str, dict[str, Any]] = {}
  entities: list[dict[str, Any]] = []

  section = ""
  in_table = ""
  cur_var = ""
  cur_layer: dict[str, Any] | None = None
  cur_block: dict[str, Any] | None = None
  cur_ent: dict[str, Any] | None = None
  poly_owner: dict[str, Any] | None = None

  def _flush_ent() -> None:
    nonlocal cur_ent, poly_owner
    if cur_ent is None:
      return
    etype = cur_ent["type"]
    if etype == "POLYLINE":
      poly_owner = cur_ent
      cur_ent = None
      return
    if etype == "VERTEX" and poly_owner is not None:
      pt = (cur_ent.get("x", 0.0), cur_ent.get("y", 0.0))
      poly_owner.setdefault("points", []).append(pt)
      cur_ent = None
      return
    if etype == "SEQEND":
      if poly_owner is not None:
        if cur_block is not None:
          cur_block["entities"].append(poly_owner)
        else:
          entities.append(poly_owner)
        poly_owner = None
      cur_ent = None
      return
    if cur_block is not None:
      cur_block["entities"].append(cur_ent)
    else:
      entities.append(cur_ent)
    cur_ent = None

  idx = 0
  n = len(pairs)
  while idx < n:
    code, val = pairs[idx]
    sval = val.strip()
    if code == 0 and sval == "SECTION":
      if idx + 1 < n and pairs[idx + 1][0] == 2:
        section = pairs[idx + 1][1].strip().upper()
        idx += 2
        continue
    if code == 0 and sval == "ENDSEC":
      _flush_ent()
      if cur_layer and cur_layer.get("name"):
        layers[cur_layer["name"]] = cur_layer
        cur_layer = None
      if cur_block and cur_block.get("name"):
        blocks[cur_block["name"]] = cur_block
        cur_block = None
      section = ""
      in_table = ""
      idx += 1
      continue

    if section == "HEADER":
      if code == 9:
        cur_var = sval
      elif cur_var:
        if cur_var == "$ACADVER" and code == 1:
          header["acadver"] = sval
        elif cur_var == "$INSUNITS" and code == 70:
          with contextlib.suppress(ValueError):
            header["insunits"] = int(sval)
        elif cur_var == "$MEASUREMENT" and code == 70:
          with contextlib.suppress(ValueError):
            header["measurement"] = int(sval)
    elif section == "TABLES":
      if code == 0 and sval == "TABLE":
        if idx + 1 < n and pairs[idx + 1][0] == 2:
          in_table = pairs[idx + 1][1].strip().upper()
          idx += 2
          continue
      elif code == 0 and sval == "ENDTAB":
        if cur_layer and cur_layer.get("name"):
          layers[cur_layer["name"]] = cur_layer
          cur_layer = None
        in_table = ""
      elif in_table == "LAYER":
        if code == 0 and sval == "LAYER":
          if cur_layer and cur_layer.get("name"):
            layers[cur_layer["name"]] = cur_layer
          cur_layer = {"name": "", "color": 7, "flags": 0}
        elif cur_layer is not None:
          if code == 2:
            cur_layer["name"] = sval
          elif code == 62:
            with contextlib.suppress(ValueError):
              cur_layer["color"] = int(sval)
          elif code == 70:
            with contextlib.suppress(ValueError):
              cur_layer["flags"] = int(sval)
    elif section == "BLOCKS":
      if code == 0 and sval == "BLOCK":
        _flush_ent()
        cur_block = {"name": "", "base": [0.0, 0.0, 0.0], "entities": []}
      elif code == 0 and sval == "ENDBLK":
        _flush_ent()
        if cur_block and cur_block.get("name"):
          blocks[cur_block["name"]] = cur_block
        cur_block = None
      elif cur_block is not None:
        if code == 0:
          _flush_ent()
          cur_ent = {"type": sval.upper(), "layer": "0"}
        elif cur_ent is None:
          if code == 2:
            cur_block["name"] = sval
          elif code == 10:
            with contextlib.suppress(ValueError):
              cur_block["base"][0] = float(sval)
          elif code == 20:
            with contextlib.suppress(ValueError):
              cur_block["base"][1] = float(sval)
          elif code == 30:
            with contextlib.suppress(ValueError):
              cur_block["base"][2] = float(sval)
        else:
          _apply_dxf_entity_pair(cur_ent, code, val)
    elif section == "ENTITIES":
      if code == 0:
        _flush_ent()
        cur_ent = {"type": sval.upper(), "layer": "0"}
      elif cur_ent is not None:
        _apply_dxf_entity_pair(cur_ent, code, val)
    idx += 1

  _flush_ent()
  return {
      "header": header,
      "layers": layers,
      "blocks": blocks,
      "entities": entities,
  }


def _apply_dxf_entity_pair(ent: dict[str, Any], code: int, val: str) -> None:
  sval = val.strip()
  etype = ent["type"]
  if code == 8:
    ent["layer"] = sval
  elif code in (1, 3) and etype in ("TEXT", "MTEXT", "ATTRIB", "DIMENSION"):
    ent["text"] = ent.get("text", "") + val
  elif code == 2 and etype in ("INSERT", "DIMENSION"):
    ent["name"] = sval
  elif code == 70 and etype in ("LWPOLYLINE", "POLYLINE", "DIMENSION"):
    with contextlib.suppress(ValueError):
      ent["flags"] = int(sval)
  elif code == 42 and etype == "DIMENSION":
    with contextlib.suppress(ValueError):
      ent["measurement"] = float(sval)
  elif code in (10, 20, 30, 11, 21, 31, 40, 41, 43, 50, 51):
    with contextlib.suppress(ValueError):
      fval = float(sval)
      if etype == "LWPOLYLINE" and code == 10:
        ent.setdefault("_pending_x", []).append(fval)
      elif etype == "LWPOLYLINE" and code == 20:
        xs = ent.get("_pending_x") or []
        px = xs[-1] if xs else 0.0
        ent.setdefault("points", []).append((px, fval))
      else:
        key_map = {
            10: "x", 20: "y", 30: "z",
            11: "x2", 21: "y2", 31: "z2",
            40: "r" if etype in ("CIRCLE", "ARC") else "sx",
            41: "sy",
            43: "sz",
            50: "angle" if etype != "ARC" else "start_angle",
            51: "end_angle",
        }
        ent[key_map[code]] = fval


def _extract_dxf_schedule_rows(texts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
  """Extracts `<TAG> <KEY> <VALUE>` engineering schedule rows from DXF text entities."""
  rows: list[dict[str, Any]] = []
  pat = re.compile(r"^\s*([A-Z0-9][A-Z0-9_-]{1,24})\s+([A-Za-z][A-Za-z0-9_./-]{1,40})\s+(.+?)\s*$")
  for item in texts:
    for line in str(item.get("text") or "").splitlines():
      m = pat.match(line)
      if m:
        raw_val = m.group(3).strip()
        num_val: float | None = None
        m_num = re.match(r"^([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b", raw_val)
        if m_num:
          with contextlib.suppress(ValueError):
            num_val = float(m_num.group(1))
        rows.append({
            "tag": m.group(1),
            "key": m.group(2),
            "value": raw_val,
            "numeric": num_val,
            "layer": item.get("layer", "0"),
        })
  return rows


def parse_dxf_artifact(dxf_path_or_text: str | Path) -> dict[str, Any]:
  """Parses a DXF file or ASCII text into structured geometry, layers, and schedules."""
  if isinstance(dxf_path_or_text, Path) or (
      isinstance(dxf_path_or_text, str)
      and "\n" not in dxf_path_or_text
      and "SECTION" not in dxf_path_or_text
  ):
    p = Path(dxf_path_or_text)
    if not p.exists() or not p.is_file():
      return {"ok": False, "error": f"{p}: missing dxf file"}
    if p.stat().st_size <= 0:
      return {"ok": False, "error": f"{p}: empty dxf file"}
    raw_text = p.read_text(encoding="utf-8", errors="replace")
    label = str(p)
    file_path: Path | None = p
  else:
    raw_text = str(dxf_path_or_text)
    label = "inline.dxf"
    file_path = None

  ezdxf_audit_errors: list[str] = []
  backend = "pure_python"
  raw: dict[str, Any] | None = None

  if file_path is not None:
    try:
      import ezdxf  # type: ignore  # pylint: disable=import-outside-toplevel

      doc = ezdxf.readfile(str(file_path))
      auditor = doc.audit()
      ezdxf_audit_errors = [str(e) for e in getattr(auditor, "errors", [])][:20]
      backend = "ezdxf"
      insunits = int(doc.header.get("$INSUNITS", 0) or 0)
      measurement = int(doc.header.get("$MEASUREMENT", 0) or 0)
      acadver = str(doc.header.get("$ACADVER", ""))
      layers_dict: dict[str, dict[str, Any]] = {
          lyr.dxf.name: {
              "name": lyr.dxf.name,
              "color": getattr(lyr.dxf, "color", 7),
              "flags": getattr(lyr.dxf, "flags", 0),
          }
          for lyr in doc.layers
      }
      blocks_dict = {
          blk.name: {"name": blk.name, "entity_count": len(blk)}
          for blk in doc.blocks
      }
      ents: list[dict[str, Any]] = []
      for ent in doc.modelspace():
        etype = ent.dxftype()
        rec: dict[str, Any] = {"type": etype, "layer": str(getattr(ent.dxf, "layer", "0"))}
        if etype == "TEXT":
          rec["text"] = str(ent.dxf.text or "")
          ins = getattr(ent.dxf, "insert", (0.0, 0.0, 0.0))
          rec["x"], rec["y"], rec["z"] = float(ins[0]), float(ins[1]), float(ins[2]) if len(ins) > 2 else 0.0
        elif etype == "MTEXT":
          rec["text"] = str(ent.text or "")
          ins = getattr(ent.dxf, "insert", (0.0, 0.0, 0.0))
          rec["x"], rec["y"], rec["z"] = float(ins[0]), float(ins[1]), float(ins[2]) if len(ins) > 2 else 0.0
        elif etype == "LINE":
          s, e = ent.dxf.start, ent.dxf.end
          rec["x"], rec["y"], rec["z"] = float(s[0]), float(s[1]), float(s[2])
          rec["x2"], rec["y2"], rec["z2"] = float(e[0]), float(e[1]), float(e[2])
        elif etype == "LWPOLYLINE":
          rec["points"] = [(float(pt[0]), float(pt[1])) for pt in ent.get_points("xy")]
          rec["flags"] = 1 if ent.closed else 0
        elif etype == "POLYLINE":
          rec["points"] = [(float(v.dxf.location[0]), float(v.dxf.location[1])) for v in ent.vertices]
          rec["flags"] = 1 if ent.is_closed else 0
        elif etype in ("CIRCLE", "ARC"):
          c = ent.dxf.center
          rec["x"], rec["y"], rec["z"] = float(c[0]), float(c[1]), float(c[2])
          rec["r"] = float(ent.dxf.radius)
          if etype == "ARC":
            rec["start_angle"] = float(ent.dxf.start_angle)
            rec["end_angle"] = float(ent.dxf.end_angle)
        elif etype == "POINT":
          loc = ent.dxf.location
          rec["x"], rec["y"], rec["z"] = float(loc[0]), float(loc[1]), float(loc[2])
        elif etype == "INSERT":
          rec["name"] = str(ent.dxf.name)
          ins = ent.dxf.insert
          rec["x"], rec["y"], rec["z"] = float(ins[0]), float(ins[1]), float(ins[2])
          rec["sx"] = float(getattr(ent.dxf, "xscale", 1.0))
          rec["sy"] = float(getattr(ent.dxf, "yscale", 1.0))
          rec["angle"] = float(getattr(ent.dxf, "rotation", 0.0))
        elif etype == "DIMENSION":
          rec["text"] = str(getattr(ent.dxf, "text", "") or "")
          with contextlib.suppress(Exception):
            rec["measurement"] = float(ent.get_measurement())
        ents.append(rec)
      raw = {
          "header": {"acadver": acadver, "insunits": insunits, "measurement": measurement},
          "layers": layers_dict,
          "blocks": blocks_dict,
          "entities": ents,
      }
    except ImportError:
      raw = None
    except Exception as exc:  # pylint: disable=broad-exception-caught
      return {"ok": False, "error": f"{label}: invalid dxf ({exc})"}

  if raw is None:
    if "ENTITIES" not in raw_text.upper() and "SECTION" not in raw_text.upper():
      return {"ok": False, "error": f"{label}: invalid ASCII DXF (missing SECTION/ENTITIES)"}
    raw = _parse_dxf_ascii(raw_text)

  hdr = raw["header"]
  insunits = int(hdr.get("insunits", 0) or 0)
  unit_name, unit_scale_m = _UNIT_TO_METRES.get(insunits, ("unitless", 1.0))

  texts: list[dict[str, Any]] = []
  dimensions: list[dict[str, Any]] = []
  inserts: list[dict[str, Any]] = []
  polylines: list[dict[str, Any]] = []
  lines_geom: list[dict[str, Any]] = []
  circles: list[dict[str, Any]] = []
  points: list[dict[str, Any]] = []
  layer_summary: dict[str, dict[str, Any]] = {}
  all_xy: list[tuple[float, float]] = []

  def _touch_layer(lyr: str, etype: str) -> dict[str, Any]:
    bucket = layer_summary.setdefault(
        lyr,
        {"entity_count": 0, "types": {}, "texts": [], "total_length": 0.0, "total_area": 0.0},
    )
    bucket["entity_count"] += 1
    bucket["types"][etype] = bucket["types"].get(etype, 0) + 1
    return bucket

  for ent in raw["entities"]:
    etype = str(ent.get("type") or "")
    lyr = str(ent.get("layer") or "0")
    lb = _touch_layer(lyr, etype)
    if etype in ("TEXT", "MTEXT", "ATTRIB"):
      cleaned = _clean_mtext(str(ent.get("text") or ""))
      if cleaned:
        rec = {
            "type": etype,
            "layer": lyr,
            "text": cleaned,
            "pos": [ent.get("x", 0.0), ent.get("y", 0.0), ent.get("z", 0.0)],
        }
        texts.append(rec)
        lb["texts"].append(cleaned)
      if "x" in ent and "y" in ent:
        all_xy.append((float(ent["x"]), float(ent["y"])))
    elif etype == "DIMENSION":
      dimensions.append({
          "layer": lyr,
          "text": _clean_mtext(str(ent.get("text") or "")),
          "measurement": ent.get("measurement"),
      })
    elif etype == "INSERT":
      inserts.append({
          "name": ent.get("name", ""),
          "layer": lyr,
          "pos": [ent.get("x", 0.0), ent.get("y", 0.0), ent.get("z", 0.0)],
          "scale": [ent.get("sx", 1.0), ent.get("sy", 1.0), ent.get("sz", 1.0)],
          "rotation": ent.get("angle", 0.0),
      })
      if "x" in ent and "y" in ent:
        all_xy.append((float(ent["x"]), float(ent["y"])))
    elif etype == "LINE":
      x1, y1 = float(ent.get("x", 0.0)), float(ent.get("y", 0.0))
      x2, y2 = float(ent.get("x2", 0.0)), float(ent.get("y2", 0.0))
      length = math.hypot(x2 - x1, y2 - y1)
      lines_geom.append({"layer": lyr, "start": [x1, y1], "end": [x2, y2], "length": length})
      lb["total_length"] += length
      all_xy.extend([(x1, y1), (x2, y2)])
    elif etype in ("LWPOLYLINE", "POLYLINE"):
      pts = [(float(px), float(py)) for px, py in (ent.get("points") or [])]
      closed = bool(int(ent.get("flags", 0) or 0) & 1)
      if not closed and len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-6:
        closed = True
      length = _polyline_length_2d(pts, closed)
      area = _polygon_area_2d(pts) if closed else 0.0
      polylines.append({
          "layer": lyr,
          "closed": closed,
          "vertex_count": len(pts),
          "points": pts,
          "length": length,
          "area": area,
      })
      lb["total_length"] += length
      lb["total_area"] += area
      all_xy.extend(pts)
    elif etype in ("CIRCLE", "ARC"):
      cx, cy, r = float(ent.get("x", 0.0)), float(ent.get("y", 0.0)), abs(float(ent.get("r", 0.0)))
      circles.append({"type": etype, "layer": lyr, "center": [cx, cy], "radius": r})
      all_xy.extend([(cx - r, cy - r), (cx + r, cy + r)])
      if etype == "CIRCLE":
        lb["total_length"] += 2.0 * math.pi * r
        lb["total_area"] += math.pi * r * r
    elif etype == "POINT":
      px, py = float(ent.get("x", 0.0)), float(ent.get("y", 0.0))
      points.append({"layer": lyr, "pos": [px, py, float(ent.get("z", 0.0))]})
      all_xy.append((px, py))

  # Title-block / text unit cross-check
  combined_text = "\n".join(t["text"] for t in texts).upper()
  title_unit_hint: str | None = None
  if re.search(r"\bALL\s+DIMENSIONS\s+IN\s+FEET\b|\bUNITS?\s*[:=]\s*(?:FT|FEET)\b", combined_text):
    title_unit_hint = "feet"
  elif re.search(r"\bALL\s+DIMENSIONS\s+IN\s+MILLIMET(?:ER|RE)S\b|\bUNITS?\s*[:=]\s*MM\b", combined_text):
    title_unit_hint = "millimeters"
  elif re.search(r"\bALL\s+DIMENSIONS\s+IN\s+MET(?:ER|RE)S\b|\bUNITS?\s*[:=]\s*(?:M|METERS|METRES)\b", combined_text):
    title_unit_hint = "meters"
  elif re.search(r"\bALL\s+DIMENSIONS\s+IN\s+INCHES\b|\bUNITS?\s*[:=]\s*(?:IN|INCHES)\b", combined_text):
    title_unit_hint = "inches"

  unit_mismatch = bool(
      title_unit_hint and unit_name != "unitless" and title_unit_hint != unit_name
  )

  bbox = None
  if all_xy:
    xs = [p[0] for p in all_xy]
    ys = [p[1] for p in all_xy]
    bbox = {
        "min": [min(xs), min(ys)],
        "max": [max(xs), max(ys)],
        "span": [max(xs) - min(xs), max(ys) - min(ys)],
    }

  schedules = _extract_dxf_schedule_rows(texts)

  return {
      "ok": True,
      "backend": backend,
      "acadver": hdr.get("acadver", ""),
      "insunits": insunits,
      "unit_name": unit_name,
      "unit_scale_m": unit_scale_m,
      "measurement": hdr.get("measurement", 0),
      "title_unit_hint": title_unit_hint,
      "unit_mismatch": unit_mismatch,
      "ezdxf_audit_errors": ezdxf_audit_errors,
      "layers": sorted(set(raw["layers"].keys()) | set(layer_summary.keys())),
      "layer_summary": layer_summary,
      "blocks": list(raw["blocks"].keys()),
      "entity_count": len(raw["entities"]),
      "texts": texts,
      "dimensions": dimensions,
      "inserts": inserts,
      "lines": lines_geom,
      "polylines": polylines,
      "circles": circles,
      "points": points,
      "schedules": schedules,
      "bbox": bbox,
    }


def verify_dxf_deliverable(
    dxf_path_or_text: str | Path,
    *,
    min_text_entities: int = 1,
    required_layers: Sequence[str] | None = None,
    min_geometry_entities: int = 0,
    check_unit_consistency: bool = False,
) -> list[str]:
  """Validates a DXF deliverable for parseability, text/geometry counts, layers, and units."""
  parsed = parse_dxf_artifact(dxf_path_or_text)
  if not parsed.get("ok"):
    return [str(parsed.get("error") or "invalid DXF")]
  label = str(dxf_path_or_text) if isinstance(dxf_path_or_text, Path) else "deliverable.dxf"
  errors: list[str] = []
  for err in parsed.get("ezdxf_audit_errors") or []:
    errors.append(f"{label}: ezdxf audit: {err}")
  if len(parsed["texts"]) < min_text_entities:
    errors.append(
        f"{label}: found {len(parsed['texts'])} TEXT/MTEXT entities, expected >= {min_text_entities}"
    )
  geom_count = (
      len(parsed["lines"])
      + len(parsed["polylines"])
      + len(parsed["circles"])
      + len(parsed["points"])
      + len(parsed["inserts"])
  )
  if geom_count < min_geometry_entities:
    errors.append(
        f"{label}: found {geom_count} geometry/insert entities, expected >= {min_geometry_entities}"
    )
  if required_layers:
    present = set(parsed["layers"])
    missing = [layer for layer in required_layers if layer not in present]
    if missing:
      errors.append(f"{label}: missing required DXF layers {missing}")
  if check_unit_consistency and parsed.get("unit_mismatch"):
    errors.append(
        f"{label}: $INSUNITS ({parsed['unit_name']}) disagrees with title-block unit ({parsed['title_unit_hint']})"
    )
  return errors


# ---------------------------------------------------------------------------
# 2. ISO-10303-21 STEP Tokenizer + STEP Solids + IFC4/IFC2X3 3D Clash Engine
# ---------------------------------------------------------------------------

def _split_step_args(inner: str) -> list[str]:
  """Splits top-level comma-separated STEP arguments respecting strings & parens."""
  args: list[str] = []
  cur: list[str] = []
  depth = 0
  in_str = False
  i = 0
  n = len(inner)
  while i < n:
    ch = inner[i]
    if ch == "'":
      cur.append(ch)
      if in_str and i + 1 < n and inner[i + 1] == "'":
        cur.append("'")
        i += 2
        continue
      in_str = not in_str
    elif not in_str:
      if ch == "(":
        depth += 1
        cur.append(ch)
      elif ch == ")":
        depth = max(0, depth - 1)
        cur.append(ch)
      elif ch == "," and depth == 0:
        args.append("".join(cur).strip())
        cur = []
        i += 1
        continue
      else:
        cur.append(ch)
    else:
      cur.append(ch)
    i += 1
  tail = "".join(cur).strip()
  if tail or args:
    args.append(tail)
  return args


def _step_ref(tok: str) -> int | None:
  m = re.match(r"^#(\d+)$", tok.strip())
  return int(m.group(1)) if m else None


def _step_refs(tok: str) -> list[int]:
  s = tok.strip()
  if s.startswith("(") and s.endswith(")"):
    s = s[1:-1]
  return [int(m) for m in re.findall(r"#(\d+)", s)]


def _step_str(tok: str) -> str:
  s = tok.strip()
  if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
    return s[1:-1].replace("''", "'")
  return "" if s in ("$", "*") else s


def _step_float(tok: str, default: float = 0.0) -> float:
  s = tok.strip()
  if not s or s in ("$", "*"):
    return default
  try:
    return float(s)
  except ValueError:
    return default


def _step_floats(tok: str) -> list[float]:
  s = tok.strip()
  if s.startswith("(") and s.endswith(")"):
    s = s[1:-1]
  out: list[float] = []
  for part in s.split(","):
    part = part.strip()
    if part:
      with contextlib.suppress(ValueError):
        out.append(float(part))
  return out


def _parse_step_entities(text: str) -> tuple[str, dict[int, tuple[str, list[str]]]]:
  """Parses ISO-10303-21 HEADER schema + DATA `#id=TYPE(...)` records."""
  schema_m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", text, flags=re.I)
  schema = schema_m.group(1) if schema_m else ""

  data_idx = text.upper().find("DATA;")
  if data_idx < 0:
    return schema, {}
  end_idx = text.upper().find("ENDSEC;", data_idx)
  body = text[data_idx + 5 : end_idx if end_idx > 0 else len(text)]

  # Strip STEP /* ... */ comments safely outside quotes
  records: dict[int, tuple[str, list[str]]] = {}
  buf: list[str] = []
  in_str = False
  i = 0
  n = len(body)
  while i < n:
    ch = body[i]
    if not in_str and ch == "/" and i + 1 < n and body[i + 1] == "*":
      end_c = body.find("*/", i + 2)
      i = n if end_c < 0 else end_c + 2
      continue
    if ch == "'":
      buf.append(ch)
      if in_str and i + 1 < n and body[i + 1] == "'":
        buf.append("'")
        i += 2
        continue
      in_str = not in_str
    elif not in_str and ch == ";":
      stmt = "".join(buf).strip()
      buf.clear()
      if stmt.startswith("#"):
        m = re.match(r"^#(\d+)\s*=\s*([A-Za-z0-9_]+)\s*\((.*)\)\s*$", stmt, flags=re.S)
        if m:
          records[int(m.group(1))] = (m.group(2).upper(), _split_step_args(m.group(3)))
        else:
          mc = re.match(r"^#(\d+)\s*=\s*\((.*)\)\s*$", stmt, flags=re.S)
          if mc:
            records[int(mc.group(1))] = ("__COMPLEX__", [mc.group(2).strip()])
    else:
      buf.append(ch)
    i += 1
  return schema, records


def _extract_step_length_scale_m(records: dict[int, tuple[str, list[str]]]) -> tuple[str, float]:
  """Resolves STEP/IFC length unit scale to metres."""
  prefix_scale = {
      ".EXA.": 1e18,
      ".PETA.": 1e15,
      ".TERA.": 1e12,
      ".GIGA.": 1e9,
      ".MEGA.": 1e6,
      ".KILO.": 1e3,
      ".HECTO.": 1e2,
      ".DECA.": 10.0,
      ".DECI.": 0.1,
      ".CENTI.": 0.01,
      ".MILLI.": 0.001,
      ".MICRO.": 1e-6,
      ".NANO.": 1e-9,
  }
  conv_names = {
      "FOOT": ("foot", 0.3048),
      "FEET": ("foot", 0.3048),
      "INCH": ("inch", 0.0254),
      "YARD": ("yard", 0.9144),
      "MILE": ("mile", 1609.344),
  }

  def _conv_from_entity(etype: str, args: list[str]) -> tuple[str, float] | None:
    joined = " ".join(args).upper()
    if ".AREAUNIT." in joined or ".VOLUMEUNIT." in joined or ".PLANEANGLEUNIT." in joined:
      return None
    if "CONVERSION_BASED_UNIT" in etype or etype == "IFCCONVERSIONBASEDUNIT" or (
        etype == "__COMPLEX__" and "CONVERSION_BASED_UNIT" in joined and "LENGTH_UNIT" in joined
    ):
      if ".LENGTHUNIT." in joined or "LENGTH_UNIT" in joined:
        for k, (uname, factor) in conv_names.items():
          if k in joined:
            return uname, factor
        # Generic fallback: resolve IFCMEASUREWITHUNIT(value, base_unit)
        if len(args) >= 4:
          mw_id = _step_ref(args[3])
          if mw_id and mw_id in records and "MEASUREWITHUNIT" in records[mw_id][0]:
            mw_args = records[mw_id][1]
            m_num = re.search(r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", mw_args[0]) if mw_args else None
            if m_num:
              val = float(m_num.group(1))
              base_id = _step_ref(mw_args[1]) if len(mw_args) > 1 else None
              base_sc = 1.0
              if base_id and base_id in records:
                b_res = _si_from_entity(*records[base_id])
                if b_res:
                  base_sc = b_res[1]
              uname = _step_str(args[2]).lower() or "conversion_unit"
              return uname, val * base_sc
    return None

  def _si_from_entity(etype: str, args: list[str]) -> tuple[str, float] | None:
    joined = " ".join(args).upper()
    if ".AREAUNIT." in joined or ".VOLUMEUNIT." in joined or ".PLANEANGLEUNIT." in joined:
      return None
    if etype in ("SI_UNIT", "IFCSIUNIT") or (
        etype == "__COMPLEX__" and "LENGTH_UNIT" in joined and "SI_UNIT" in joined
    ):
      if ".LENGTHUNIT." in joined or "LENGTH_UNIT" in joined or ".METRE." in joined:
        for pfx, sc in prefix_scale.items():
          if pfx in joined:
            return f"{pfx.strip('.').lower()}metre", sc
        if ".METRE." in joined:
          return "metre", 1.0
    return None

  # Pass 1: Authoritative IFCUNITASSIGNMENT references (prioritizing conversion-based units)
  assigned_ids: list[int] = []
  for _, (etype, args) in records.items():
    if etype == "IFCUNITASSIGNMENT" and args:
      assigned_ids.extend(_step_refs(args[0]))
  for uid in assigned_ids:
    if uid in records:
      res = _conv_from_entity(*records[uid])
      if res is not None:
        return res
  for uid in assigned_ids:
    if uid in records:
      res = _si_from_entity(*records[uid])
      if res is not None:
        return res

  # Pass 2: Fallback for STEP / IFC files without IFCUNITASSIGNMENT
  for _, (etype, args) in records.items():
    res = _conv_from_entity(etype, args)
    if res is not None:
      return res
  for _, (etype, args) in records.items():
    res = _si_from_entity(etype, args)
    if res is not None:
      return res
  return "metre", 1.0


def _ifcopenshell_crash_probe(ifc_path: Path, timeout_sec: float = 20.0) -> tuple[bool, str]:
  """Guards against C++ segfaults in ifcopenshell.open() via isolated subprocess."""
  probe = (
      "import sys, ifcopenshell; "
      f"m = ifcopenshell.open({str(ifc_path)!r}); "
      "print(len(m.by_type('IfcProduct')))"
  )
  try:
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
      return False, f"ifcopenshell crash/error probe rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}"
    return True, ""
  except subprocess.TimeoutExpired:
    return False, "ifcopenshell probe timed out"
  except OSError as exc:
    return False, f"ifcopenshell probe OS error: {exc}"


def parse_ifc_artifact(
    ifc_path_or_step: str | Path,
    *,
    run_express_rules: bool = True,
) -> dict[str, Any]:
  """Parses IFC4/IFC2X3 into unit-normalized 3D world AABBs, OBBs, storeys, and Psets."""
  temp_file: Path | None = None
  if isinstance(ifc_path_or_step, Path) or (
      isinstance(ifc_path_or_step, str)
      and "\n" not in ifc_path_or_step
      and "ISO-10303-21" not in ifc_path_or_step
  ):
    p = Path(ifc_path_or_step)
    if not p.exists() or not p.is_file():
      return {"ok": False, "error": f"{p}: missing IFC file"}
    text = p.read_text(encoding="utf-8", errors="replace")
    label = str(p)
    ifc_file = p
  else:
    text = str(ifc_path_or_step)
    label = "model.ifc"
    ifc_file = None

  if not text.strip():
    return {"ok": False, "error": f"{label}: empty IFC content"}

  markers_missing = [
      m
      for m in ("ISO-10303-21;", "HEADER;", "FILE_SCHEMA", "DATA;", "END-ISO-10303-21;")
      if m not in text
  ]
  schema, records = _parse_step_entities(text)
  if not records:
    return {
        "ok": False,
        "error": f"{label}: no STEP entities found",
        "markers_missing": markers_missing,
    }

  unit_name, unit_scale_m = _extract_step_length_scale_m(records)

  # Optional ifcopenshell validation & geom fast-path
  express_errors: list[str] = []
  geom_boxes: dict[str, tuple[AABB, OBB]] = {}
  used_ifcopenshell = False
  try:
    import ifcopenshell  # type: ignore  # pylint: disable=import-outside-toplevel
    import ifcopenshell.validate as ifc_validate  # type: ignore  # pylint: disable=import-outside-toplevel

    if ifc_file is None:
      with tempfile.NamedTemporaryFile("w", suffix=".ifc", delete=False, encoding="utf-8") as tf:
        tf.write(text)
        temp_file = Path(tf.name)
      ifc_file = temp_file
    probe_ok, probe_err = _ifcopenshell_crash_probe(ifc_file)
    if not probe_ok:
      express_errors.append(probe_err)
    else:
      used_ifcopenshell = True
      model = ifcopenshell.open(str(ifc_file))
      if run_express_rules:
        logger = ifc_validate.json_logger()
        ifc_validate.validate(model, logger, express_rules=True)
        express_errors.extend(str(m) for m in getattr(logger, "statements", []))
      with contextlib.suppress(ImportError, Exception):
        import ifcopenshell.geom as ifc_geom  # type: ignore  # pylint: disable=import-outside-toplevel

        settings = ifc_geom.settings()
        settings.set(settings.USE_WORLD_COORDS, True)
        for prod in model.by_type("IfcProduct"):
          if getattr(prod, "Representation", None) is None:
            continue
          with contextlib.suppress(Exception):
            shape = ifc_geom.create_shape(settings, prod)
            verts = shape.geometry.verts
            if len(verts) >= 3:
              pts = [
                  (float(verts[k]), float(verts[k + 1]), float(verts[k + 2]))
                  for k in range(0, len(verts) - 2, 3)
              ]
              geom_boxes[str(prod.GlobalId)] = (AABB.from_points(pts), OBB.from_points_pca(pts))
  except ImportError:
    pass
  except Exception as exc:  # pylint: disable=broad-exception-caught
    express_errors.append(f"ifcopenshell error: {exc}")
  finally:
    if temp_file is not None and temp_file.exists():
      temp_file.unlink()

  # Pure-Python placement, solid, storey & property-set resolver
  def _get_vec3(eid: int | None, default: Vec3 = (0.0, 0.0, 0.0)) -> Vec3:
    if eid is None or eid not in records:
      return default
    et, args = records[eid]
    if et in ("IFCCARTESIANPOINT", "IFCDIRECTION") and args:
      vals = _step_floats(args[0])
      return (
          vals[0] if len(vals) > 0 else 0.0,
          vals[1] if len(vals) > 1 else 0.0,
          vals[2] if len(vals) > 2 else 0.0,
      )
    return default

  def _placement_mat(eid: int | None, seen: set[int] | None = None) -> Mat4:
    if eid is None or eid not in records:
      return IDENTITY_MAT4
    seen = set() if seen is None else seen
    if eid in seen:
      return IDENTITY_MAT4
    seen.add(eid)
    et, args = records[eid]
    if et == "IFCAXIS2PLACEMENT3D":
      loc = _get_vec3(_step_ref(args[0])) if len(args) > 0 else (0.0, 0.0, 0.0)
      z_ax = _get_vec3(_step_ref(args[1]), (0.0, 0.0, 1.0)) if len(args) > 1 and _step_ref(args[1]) else None
      x_dir = _get_vec3(_step_ref(args[2]), (1.0, 0.0, 0.0)) if len(args) > 2 and _step_ref(args[2]) else None
      loc_m = (loc[0] * unit_scale_m, loc[1] * unit_scale_m, loc[2] * unit_scale_m)
      return mat4_from_axis2_placement_3d(loc_m, z_ax, x_dir)
    if et == "IFCLOCALPLACEMENT":
      parent_m = _placement_mat(_step_ref(args[0]), seen) if len(args) > 0 and _step_ref(args[0]) else IDENTITY_MAT4
      rel_m = _placement_mat(_step_ref(args[1]), seen) if len(args) > 1 and _step_ref(args[1]) else IDENTITY_MAT4
      return mat4_mul(parent_m, rel_m)
    if et == "IFCAXIS2PLACEMENT2D":
      loc = _get_vec3(_step_ref(args[0])) if len(args) > 0 else (0.0, 0.0, 0.0)
      x_dir = _get_vec3(_step_ref(args[1]), (1.0, 0.0, 0.0)) if len(args) > 1 and _step_ref(args[1]) else (1.0, 0.0, 0.0)
      loc_m = (loc[0] * unit_scale_m, loc[1] * unit_scale_m, 0.0)
      return mat4_from_axis2_placement_3d(loc_m, (0.0, 0.0, 1.0), (x_dir[0], x_dir[1], 0.0))
    return IDENTITY_MAT4

  def _profile_pts_2d(pid: int | None) -> list[tuple[float, float]]:
    if pid is None or pid not in records:
      return []
    pet, pargs = records[pid]
    if pet == "IFCRECTANGLEPROFILEDEF" and len(pargs) >= 5:
      xdim = _step_float(pargs[3]) * unit_scale_m
      ydim = _step_float(pargs[4]) * unit_scale_m
      pos_m = _placement_mat(_step_ref(pargs[2])) if _step_ref(pargs[2]) else IDENTITY_MAT4
      pts2 = [
          (-0.5 * xdim, -0.5 * ydim),
          (0.5 * xdim, -0.5 * ydim),
          (0.5 * xdim, 0.5 * ydim),
          (-0.5 * xdim, 0.5 * ydim),
      ]
      return [(mat4_transform_point(pos_m, (x, y, 0.0))[:2]) for x, y in pts2]
    if pet == "IFCCIRCLEPROFILEDEF" and len(pargs) >= 4:
      r = _step_float(pargs[3]) * unit_scale_m
      pos_m = _placement_mat(_step_ref(pargs[2])) if _step_ref(pargs[2]) else IDENTITY_MAT4
      pts2 = [(r * math.cos(a), r * math.sin(a)) for a in (0.0, 0.5 * math.pi, math.pi, 1.5 * math.pi, 0.25 * math.pi, 0.75 * math.pi, 1.25 * math.pi, 1.75 * math.pi)]
      return [(mat4_transform_point(pos_m, (x, y, 0.0))[:2]) for x, y in pts2]
    if pet == "IFCARBITRARYCLOSEDPROFILEDEF" and len(pargs) >= 3:
      cid = _step_ref(pargs[2])
      if cid and cid in records:
        cet, cargs = records[cid]
        if cet == "IFCPOLYLINE" and cargs:
          out: list[tuple[float, float]] = []
          for pt_id in _step_refs(cargs[0]):
            v = _get_vec3(pt_id)
            out.append((v[0] * unit_scale_m, v[1] * unit_scale_m))
          return out
        if cet == "IFCINDEXEDPOLYCURVE" and cargs:
          pl_id = _step_ref(cargs[0])
          if pl_id and pl_id in records and records[pl_id][0] == "IFCCARTESIANPOINTLIST2D":
            coords_raw = records[pl_id][1][0]
            nums = [float(v) for v in re.findall(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", coords_raw)]
            return [
                (nums[k] * unit_scale_m, nums[k + 1] * unit_scale_m)
                for k in range(0, len(nums) - 1, 2)
            ]
    return []

  def _extract_curve_points_world(curve_id: int | None, world_m: Mat4) -> list[Vec3]:
    if curve_id is None or curve_id not in records:
      return []
    cet, cargs = records[curve_id]
    if cet == "IFCPOLYLINE" and cargs:
      out_pts: list[Vec3] = []
      for pt_id in _step_refs(cargs[0]):
        v = _get_vec3(pt_id)
        out_pts.append(
            mat4_transform_point(world_m, (v[0] * unit_scale_m, v[1] * unit_scale_m, v[2] * unit_scale_m))
        )
      return out_pts
    if cet == "IFCINDEXEDPOLYCURVE" and cargs:
      pl_id = _step_ref(cargs[0])
      if pl_id and pl_id in records:
        plet, plargs = records[pl_id]
        if plet in ("IFCCARTESIANPOINTLIST3D", "IFCCARTESIANPOINTLIST2D") and plargs:
          nums = [float(v) for v in re.findall(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", plargs[0])]
          dim = 3 if plet == "IFCCARTESIANPOINTLIST3D" else 2
          raw_pts: list[Vec3] = []
          for k in range(0, len(nums) - (dim - 1), dim):
            x = nums[k] * unit_scale_m
            y = nums[k + 1] * unit_scale_m
            z = (nums[k + 2] * unit_scale_m) if dim == 3 else 0.0
            raw_pts.append(mat4_transform_point(world_m, (x, y, z)))
          if len(cargs) > 1 and cargs[1].strip() not in ("$", "*", ""):
            seg_matches = re.findall(r"IFC(?:LINE|ARC)INDEX\s*\(\s*\(([^)]+)\)\s*\)", cargs[1], flags=re.I)
            if seg_matches:
              ordered: list[Vec3] = []
              for sm in seg_matches:
                for tok in re.findall(r"\d+", sm):
                  idx1 = int(tok)
                  if 1 <= idx1 <= len(raw_pts):
                    pt = raw_pts[idx1 - 1]
                    if not ordered or _v_norm(_v_sub(pt, ordered[-1])) > 1e-12:
                      ordered.append(pt)
              return ordered
          return raw_pts
    return []

  def _axes_from_mat4(m: Mat4) -> tuple[Vec3, Vec3, Vec3]:
    return (
        _v_unit((m[0][0], m[1][0], m[2][0]), (1.0, 0.0, 0.0)),
        _v_unit((m[0][1], m[1][1], m[2][1]), (0.0, 1.0, 0.0)),
        _v_unit((m[0][2], m[1][2], m[2][2]), (0.0, 0.0, 1.0)),
    )

  def _mat4_is_rotated(m: Mat4) -> bool:
    return any(
        abs(m[r][c] - (1.0 if r == c else 0.0)) > 1e-9
        for r in range(3)
        for c in range(3)
    )

  def _solid_geom_world(
      item_id: int | None, world_m: Mat4, depth: int = 0
  ) -> tuple[list[Vec3], list[OBB], list[tuple[Vec3, Vec3, float]]]:
    if item_id is None or item_id not in records or depth > 8:
      return [], [], []
    et, args = records[item_id]
    if et == "IFCEXTRUDEDAREASOLID" and len(args) >= 4:
      pid = _step_ref(args[0])
      pos_m = _placement_mat(_step_ref(args[1])) if _step_ref(args[1]) else IDENTITY_MAT4
      edir = _get_vec3(_step_ref(args[2]), (0.0, 0.0, 1.0))
      dep = _step_float(args[3]) * unit_scale_m
      ext_vec = (edir[0] * dep, edir[1] * dep, edir[2] * dep)
      full_m = mat4_mul(world_m, pos_m)
      orth_z = abs(edir[0]) < 1e-6 and abs(edir[1]) < 1e-6

      if pid is not None and pid in records:
        pet, pargs = records[pid]
        if pet == "IFCRECTANGLEPROFILEDEF" and len(pargs) >= 5:
          xdim = _step_float(pargs[3]) * unit_scale_m
          ydim = _step_float(pargs[4]) * unit_scale_m
          p_pos_m = _placement_mat(_step_ref(pargs[2])) if _step_ref(pargs[2]) else IDENTITY_MAT4
          prof_world_m = mat4_mul(full_m, p_pos_m)
          pts2 = [
              (-0.5 * xdim, -0.5 * ydim),
              (0.5 * xdim, -0.5 * ydim),
              (0.5 * xdim, 0.5 * ydim),
              (-0.5 * xdim, 0.5 * ydim),
          ]
          pts: list[Vec3] = []
          for px, py in pts2:
            lp = mat4_transform_point(p_pos_m, (px, py, 0.0))
            pts.append(mat4_transform_point(full_m, (lp[0], lp[1], 0.0)))
            pts.append(mat4_transform_point(full_m, (lp[0] + ext_vec[0], lp[1] + ext_vec[1], ext_vec[2])))
          if orth_z:
            z0, z1 = 0.0, edir[2] * dep
            exact_obb = OBB.from_transform_local_box(
                prof_world_m,
                (-0.5 * xdim, -0.5 * ydim, min(z0, z1)),
                (0.5 * xdim, 0.5 * ydim, max(z0, z1)),
            )
          else:
            exact_obb = OBB.from_points_in_frame(pts, _axes_from_mat4(prof_world_m))
          return pts, [exact_obb], []

        if pet == "IFCCIRCLEPROFILEDEF" and len(pargs) >= 4:
          r = _step_float(pargs[3]) * unit_scale_m
          p_pos_m = _placement_mat(_step_ref(pargs[2])) if _step_ref(pargs[2]) else IDENTITY_MAT4
          prof_world_m = mat4_mul(full_m, p_pos_m)
          pts = []
          for k in range(16):
            ang = 2.0 * math.pi * k / 16.0
            lp = mat4_transform_point(p_pos_m, (r * math.cos(ang), r * math.sin(ang), 0.0))
            pts.append(mat4_transform_point(full_m, (lp[0], lp[1], 0.0)))
            pts.append(mat4_transform_point(full_m, (lp[0] + ext_vec[0], lp[1] + ext_vec[1], ext_vec[2])))
          cyls: list[tuple[Vec3, Vec3, float]] = []
          if orth_z:
            z0, z1 = 0.0, edir[2] * dep
            exact_obb = OBB.from_transform_local_box(
                prof_world_m,
                (-r, -r, min(z0, z1)),
                (r, r, max(z0, z1)),
            )
            c0 = mat4_transform_point(prof_world_m, (0.0, 0.0, z0))
            c1 = mat4_transform_point(prof_world_m, (0.0, 0.0, z1))
            if _v_norm(_v_sub(c1, c0)) > 1e-12:
              cyls.append((c0, c1, r))
          else:
            exact_obb = OBB.from_points_in_frame(pts, _axes_from_mat4(prof_world_m))
          return pts, [exact_obb], cyls

      prof_pts = _profile_pts_2d(pid)
      if not prof_pts:
        return [], [], []
      pts = []
      for x, y in prof_pts:
        pts.append(mat4_transform_point(full_m, (x, y, 0.0)))
        pts.append(mat4_transform_point(full_m, (x + ext_vec[0], y + ext_vec[1], ext_vec[2])))
      if _mat4_is_rotated(full_m):
        return pts, [OBB.from_points_in_frame(pts, _axes_from_mat4(full_m))], []
      return pts, [], []

    if et == "IFCSWEPTDISKSOLID" and len(args) >= 2:
      dir_id = _step_ref(args[0])
      rad = _step_float(args[1]) * unit_scale_m
      raw_curve = _extract_curve_points_world(dir_id, world_m)
      curve_pts: list[Vec3] = []
      for cp in raw_curve:
        if not curve_pts or _v_norm(_v_sub(cp, curve_pts[-1])) > 1e-12:
          curve_pts.append(cp)
      if not curve_pts:
        return [], [], []
      if len(curve_pts) == 1:
        p0 = curve_pts[0]
        pts = [
            (p0[0] + dx, p0[1] + dy, p0[2] + dz)
            for dx in (-rad, rad)
            for dy in (-rad, rad)
            for dz in (-rad, rad)
        ]
        return pts, [OBB(center=p0, axes=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), half_extents=(rad, rad, rad))], []

      pts = []
      seg_obbs: list[OBB] = []
      cyls = []
      for idx_s in range(len(curve_pts) - 1):
        p0 = curve_pts[idx_s]
        p1 = curve_pts[idx_s + 1]
        d = _v_sub(p1, p0)
        seg_len = _v_norm(d)
        if seg_len <= 1e-12:
          continue
        u_ax = (d[0] / seg_len, d[1] / seg_len, d[2] / seg_len)
        ref = (0.0, 0.0, 1.0) if abs(u_ax[2]) < 0.9 else (1.0, 0.0, 0.0)
        v_ax = _v_unit(_v_cross(u_ax, ref))
        w_ax = _v_unit(_v_cross(u_ax, v_ax))
        seg_c = (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]), 0.5 * (p0[2] + p1[2]))
        seg_obbs.append(OBB(center=seg_c, axes=(u_ax, v_ax, w_ax), half_extents=(0.5 * seg_len, rad, rad)))
        cyls.append((p0, p1, rad))
        angles = [2.0 * math.pi * k / 12.0 for k in range(12)]
        for m in range(3):
          if abs(v_ax[m]) > 1e-12 or abs(w_ax[m]) > 1e-12:
            a_ext = math.atan2(w_ax[m], v_ax[m])
            angles.append(a_ext)
            angles.append(a_ext + math.pi)
        for ang in angles:
          ca, sa = math.cos(ang), math.sin(ang)
          off = (
              rad * (ca * v_ax[0] + sa * w_ax[0]),
              rad * (ca * v_ax[1] + sa * w_ax[1]),
              rad * (ca * v_ax[2] + sa * w_ax[2]),
          )
          pts.append(_v_add(p0, off))
          pts.append(_v_add(p1, off))

      # Merge collinear segments into a single cylinder-aligned OBB & cylinder
      if len(seg_obbs) > 1:
        u0 = seg_obbs[0].axes[0]
        p_start = curve_pts[0]
        p_end = curve_pts[-1]
        collinear = all(
            abs(_v_dot(u0, ob.axes[0])) > 1.0 - 1e-6
            and _v_norm(_v_cross(_v_sub(ob.center, p_start), u0)) <= 1e-6
            for ob in seg_obbs
        )
        if collinear:
          projs = [_v_dot(_v_sub(cp, p_start), u0) for cp in curve_pts]
          t_min, t_max = min(projs), max(projs)
          total_len = t_max - t_min
          if total_len > 1e-12:
            t_mid = 0.5 * (t_min + t_max)
            c_merged = (p_start[0] + t_mid * u0[0], p_start[1] + t_mid * u0[1], p_start[2] + t_mid * u0[2])
            pa = (p_start[0] + t_min * u0[0], p_start[1] + t_min * u0[1], p_start[2] + t_min * u0[2])
            pb = (p_start[0] + t_max * u0[0], p_start[1] + t_max * u0[1], p_start[2] + t_max * u0[2])
            _, v0, w0 = seg_obbs[0].axes
            seg_obbs = [OBB(center=c_merged, axes=(u0, v0, w0), half_extents=(0.5 * total_len, rad, rad))]
            cyls = [(pa, pb, rad)]
          else:
            p_end = p_start
            del p_end
      return pts, seg_obbs, cyls

    if et == "IFCFACETEDBREP" and args:
      shell_id = _step_ref(args[0])
      pts = []
      if shell_id and shell_id in records:
        for fid in _step_refs(records[shell_id][1][0]):
          if fid in records:
            for b_id in _step_refs(records[fid][1][0]):
              if b_id in records:
                loop_id = _step_ref(records[b_id][1][0])
                if loop_id and loop_id in records:
                  for pt_id in _step_refs(records[loop_id][1][0]):
                    v = _get_vec3(pt_id)
                    pts.append(
                        mat4_transform_point(world_m, (v[0] * unit_scale_m, v[1] * unit_scale_m, v[2] * unit_scale_m))
                    )
      return pts, [], []
    if et == "IFCTRIANGULATEDFACESET" and args:
      coord_id = _step_ref(args[0])
      if coord_id and coord_id in records and records[coord_id][0] == "IFCCARTESIANPOINTLIST3D":
        nums = [float(v) for v in re.findall(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", records[coord_id][1][0])]
        pts = [
            mat4_transform_point(world_m, (nums[k] * unit_scale_m, nums[k + 1] * unit_scale_m, nums[k + 2] * unit_scale_m))
            for k in range(0, len(nums) - 2, 3)
        ]
        return pts, [], []
    if et in ("IFCBOOLEANCLIPPINGRESULT", "IFCBOOLEANRESULT") and len(args) >= 2:
      return _solid_geom_world(_step_ref(args[1]), world_m, depth + 1)
    if et == "IFCMAPPEDITEM" and len(args) >= 2:
      src_id = _step_ref(args[0])
      tgt_id = _step_ref(args[1])
      tgt_m = IDENTITY_MAT4
      if tgt_id and tgt_id in records and "CARTESIANTRANSFORMATIONOPERATOR" in records[tgt_id][0]:
        targs = records[tgt_id][1]
        x_d = _get_vec3(_step_ref(targs[0]), (1.0, 0.0, 0.0)) if len(targs) > 0 and _step_ref(targs[0]) else (1.0, 0.0, 0.0)
        loc = _get_vec3(_step_ref(targs[2]), (0.0, 0.0, 0.0)) if len(targs) > 2 and _step_ref(targs[2]) else (0.0, 0.0, 0.0)
        z_d = _get_vec3(_step_ref(targs[4]), (0.0, 0.0, 1.0)) if len(targs) > 4 and _step_ref(targs[4]) else (0.0, 0.0, 1.0)
        tgt_m = mat4_from_axis2_placement_3d((loc[0] * unit_scale_m, loc[1] * unit_scale_m, loc[2] * unit_scale_m), z_d, x_d)
      if src_id and src_id in records and records[src_id][0] == "IFCREPRESENTATIONMAP":
        sargs = records[src_id][1]
        orig_m = _placement_mat(_step_ref(sargs[0])) if len(sargs) > 0 else IDENTITY_MAT4
        rep_id = _step_ref(sargs[1]) if len(sargs) > 1 else None
        combined_m = mat4_mul(world_m, mat4_mul(tgt_m, orig_m))
        if rep_id and rep_id in records:
          pts_all: list[Vec3] = []
          obbs_all: list[OBB] = []
          cyls_all: list[tuple[Vec3, Vec3, float]] = []
          for sub_id in _step_refs(records[rep_id][1][-1]):
            s_pts, s_obbs, s_cyls = _solid_geom_world(sub_id, combined_m, depth + 1)
            pts_all.extend(s_pts)
            obbs_all.extend(s_obbs)
            cyls_all.extend(s_cyls)
          return pts_all, obbs_all, cyls_all
    return [], [], []

  # Extract PropertySets & RelDefinesByProperties
  psets_by_id: dict[int, tuple[str, dict[str, Any]]] = {}
  for eid, (et, args) in records.items():
    if et == "IFCPROPERTYSET" and len(args) >= 5:
      pname = _step_str(args[2])
      props: dict[str, Any] = {}
      for prop_id in _step_refs(args[4]):
        if prop_id in records and records[prop_id][0] == "IFCPROPERTYSINGLEVALUE":
          p_args = records[prop_id][1]
          k = _step_str(p_args[0]) if len(p_args) > 0 else ""
          v_raw = p_args[2] if len(p_args) > 2 else ""
          m_val = re.match(r"^[A-Z0-9_]+\((.*)\)$", v_raw.strip(), flags=re.S)
          inner_v = m_val.group(1) if m_val else v_raw
          val_s = _step_str(inner_v) if "'" in inner_v else inner_v.strip()
          with contextlib.suppress(ValueError):
            if re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", str(val_s)):
              val_s = float(val_s)  # type: ignore[assignment]
          if k:
            props[k] = val_s
      psets_by_id[eid] = (pname, props)

  elem_psets: dict[int, dict[str, dict[str, Any]]] = {}
  for _, (et, args) in records.items():
    if et == "IFCRELDEFINESBYPROPERTIES" and len(args) >= 6:
      pdef_id = _step_ref(args[5])
      if pdef_id in psets_by_id:
        pname, pdict = psets_by_id[pdef_id]
        for obj_id in _step_refs(args[4]):
          elem_psets.setdefault(obj_id, {})[pname] = pdict

  storeys: list[dict[str, Any]] = []
  elements: list[dict[str, Any]] = []
  skip_spatial = {"IFCPROJECT", "IFCSITE", "IFCBUILDINGSTOREY"}

  for eid, (et, args) in records.items():
    if et == "IFCBUILDINGSTOREY":
      elev = _step_float(args[9]) * unit_scale_m if len(args) > 9 else 0.0
      storeys.append({
          "id": eid,
          "global_id": _step_str(args[0]) if args else "",
          "name": _step_str(args[2]) if len(args) > 2 else "",
          "elevation_m": elev,
      })
      continue
    if not et.startswith("IFC") or et in skip_spatial:
      continue
    # Heuristic for IfcProduct subclasses with ObjectPlacement (#args[5]) and Representation (#args[6])
    if len(args) < 7:
      continue
    pl_ref = _step_ref(args[5])
    rep_ref = _step_ref(args[6])
    if rep_ref is None or rep_ref not in records:
      continue
    rep_type = records[rep_ref][0]
    if "SHAPE" not in rep_type and "REPRESENTATION" not in rep_type:
      continue
    gid = _step_str(args[0])
    name = _step_str(args[2])
    obj_type = _step_str(args[4])
    tag = _step_str(args[7]) if len(args) > 7 else ""
    aabb: AABB | None = None
    obb: OBB | None = None
    obbs_list: list[OBB] = []
    cyls_list: list[tuple[Vec3, Vec3, float]] = []

    world_m = _placement_mat(pl_ref) if pl_ref else IDENTITY_MAT4
    rep_args = records[rep_ref][1]
    pts: list[Vec3] = []
    exact_obbs: list[OBB] = []
    if rep_type == "IFCSHAPEREPRESENTATION":
      for item_id in _step_refs(rep_args[-1]):
        s_pts, s_obbs, s_cyls = _solid_geom_world(item_id, world_m)
        pts.extend(s_pts)
        exact_obbs.extend(s_obbs)
        cyls_list.extend(s_cyls)
    else:
      for sub_rep_id in _step_refs(rep_args[-1]):
        if sub_rep_id in records and "REPRESENTATION" in records[sub_rep_id][0]:
          for item_id in _step_refs(records[sub_rep_id][1][-1]):
            s_pts, s_obbs, s_cyls = _solid_geom_world(item_id, world_m)
            pts.extend(s_pts)
            exact_obbs.extend(s_obbs)
            cyls_list.extend(s_cyls)

    if gid in geom_boxes:
      aabb, geom_obb = geom_boxes[gid]
      if exact_obbs:
        obbs_list = exact_obbs
        obb = exact_obbs[0] if len(exact_obbs) == 1 else geom_obb
      else:
        obb = geom_obb
        obbs_list = [geom_obb]
    elif pts:
      aabb = AABB.from_points(pts)
      if exact_obbs:
        obbs_list = exact_obbs
        obb = exact_obbs[0] if len(exact_obbs) == 1 else OBB.from_points_in_frame(pts, _axes_from_mat4(world_m))
      else:
        obb = OBB.from_points_pca(pts)
        obbs_list = [obb]
    if aabb is not None and obb is not None:
      elements.append({
          "step_id": eid,
          "global_id": gid,
          "ifc_type": et,
          "name": name,
          "object_type": obj_type,
          "tag": tag,
          "aabb_m": aabb,
          "obb_m": obb,
          "obbs_m": obbs_list or [obb],
          "cylinders_m": cyls_list,
          "aabb_mm": {
              "min": [round(v * 1000.0, 3) for v in aabb.min_pt],
              "max": [round(v * 1000.0, 3) for v in aabb.max_pt],
          },
          "psets": elem_psets.get(eid, {}),
      })

  pset_names = sorted({pname for pname, _ in psets_by_id.values()})
  return {
      "ok": len(markers_missing) == 0,
      "schema": schema,
      "unit_name": unit_name,
      "unit_scale_m": unit_scale_m,
      "used_ifcopenshell": used_ifcopenshell,
      "markers_missing": markers_missing,
      "express_errors": express_errors,
      "entity_count": len(records),
      "pset_names": pset_names,
      "storeys": storeys,
      "elements": elements,
  }


def check_ifc_clashes_and_clearances(
    ifc_or_parsed: str | Path | dict[str, Any],
    *,
    tol_mm: float = 2.0,
    touching_slop_mm: float = 1.0,
    inflation_by_type_mm: dict[str, float] | None = None,
    pair_filter: Callable[[dict[str, Any], dict[str, Any]], bool] | None = None,
    min_headroom_mm: float | None = None,
    headroom_exempt_types: Sequence[str] | None = None,
    sprinkler_clearance: tuple[float, float] | None = None,
    pdu_wet_clearance_mm: float | None = None,
    separation_rules: Sequence[tuple[str, str, float]] | None = None,
    connectivity_groups: Sequence[str] | None = None,
    connectivity_tol_mm: float = 5.0,
) -> dict[str, Any]:
  """Runs 3D AABB+OBB SAT clash detection, clearance checks, and graph connectivity."""
  parsed = ifc_or_parsed if isinstance(ifc_or_parsed, dict) else parse_ifc_artifact(ifc_or_parsed)
  if not parsed.get("ok") and not parsed.get("elements"):
    return {"ok": False, "error": parsed.get("error", "IFC parse failed"), "clashes": []}

  elems: list[dict[str, Any]] = list(parsed.get("elements") or [])
  inf_map = {k.upper(): float(v) for k, v in (inflation_by_type_mm or {}).items()}

  def _inf_m(el: dict[str, Any]) -> float:
    return inf_map.get(el["ifc_type"].upper(), 0.0) / 1000.0

  def _elem_obbs(el: dict[str, Any]) -> list[OBB]:
    obs = el.get("obbs_m")
    return list(obs) if obs else [el["obb_m"]]

  def _broad_aabb(el: dict[str, Any], pad_m: float) -> AABB:
    if pad_m <= 0.0:
      return el["aabb_m"]
    corners: list[Vec3] = []
    for ob in _elem_obbs(el):
      corners.extend(ob.expanded(pad_m).corners())
    return AABB.from_points(corners) if corners else el["aabb_m"].expanded(pad_m * math.sqrt(3.0))

  _non_physical_types = {"IFCSPACE", "IFCOPENINGELEMENT"}

  def _pair_penetration_m(a: dict[str, Any], b: dict[str, Any], pad_a: float, pad_b: float) -> float:
    obs_a = _elem_obbs(a)
    obs_b = _elem_obbs(b)
    exp_a = [ob.expanded(pad_a) for ob in obs_a]
    exp_b = [ob.expanded(pad_b) for ob in obs_b]
    cyls_a = a.get("cylinders_m") or []
    cyls_b = b.get("cylinders_m") or []

    if cyls_a and cyls_b and len(cyls_a) == len(obs_a) and len(cyls_b) == len(obs_b):
      best = -math.inf
      for oa, (a0, a1, ra) in zip(exp_a, cyls_a, strict=True):
        for ob, (b0, b1, rb) in zip(exp_b, cyls_b, strict=True):
          p_obb = sat_obb_penetration(oa, ob)
          if p_obb <= 0.0:
            p_pair = p_obb
          else:
            d_seg = _segment_segment_distance(a0, a1, b0, b1)
            cap_pen = (ra + pad_a + rb + pad_b) - d_seg
            p_pair = min(p_obb, cap_pen)
          if p_pair > best:
            best = p_pair
      return best

    if cyls_a and len(cyls_a) == len(obs_a) and not cyls_b:
      best = -math.inf
      for oa, (c0, c1, rad) in zip(exp_a, cyls_a, strict=True):
        for exp_ob, raw_ob in zip(exp_b, obs_b, strict=True):
          p_obb = sat_obb_penetration(oa, exp_ob)
          if p_obb <= 0.0:
            p_pair = p_obb
          else:
            min_dist = _segment_obb_distance(c0, c1, raw_ob) - rad
            cap_pen = (pad_a + pad_b) - min_dist
            p_pair = min(p_obb, cap_pen)
          if p_pair > best:
            best = p_pair
      return best

    if cyls_b and len(cyls_b) == len(obs_b) and not cyls_a:
      best = -math.inf
      for exp_oa, raw_oa in zip(exp_a, obs_a, strict=True):
        for ob, (c0, c1, rad) in zip(exp_b, cyls_b, strict=True):
          p_obb = sat_obb_penetration(exp_oa, ob)
          if p_obb <= 0.0:
            p_pair = p_obb
          else:
            min_dist = _segment_obb_distance(c0, c1, raw_oa) - rad
            cap_pen = (pad_a + pad_b) - min_dist
            p_pair = min(p_obb, cap_pen)
          if p_pair > best:
            best = p_pair
      return best

    best_pen = -math.inf
    for oa in exp_a:
      for ob in exp_b:
        p = sat_obb_penetration(oa, ob)
        if p > best_pen:
          best_pen = p
    if best_pen <= 0.0:
      return best_pen
    if cyls_a and cyls_b:
      best_cyl = -math.inf
      for a0, a1, ra in cyls_a:
        for b0, b1, rb in cyls_b:
          d_seg = _segment_segment_distance(a0, a1, b0, b1)
          cap_pen = (ra + pad_a + rb + pad_b) - d_seg
          if cap_pen > best_cyl:
            best_cyl = cap_pen
      return min(best_pen, best_cyl)
    if cyls_a or cyls_b:
      cyls = cyls_a if cyls_a else cyls_b
      boxes = obs_b if cyls_a else obs_a
      best_cyl_box = -math.inf
      for c0, c1, rad in cyls:
        for ob in boxes:
          min_dist = _segment_obb_distance(c0, c1, ob) - rad
          cap_pen = (pad_a + pad_b) - min_dist
          if cap_pen > best_cyl_box:
            best_cyl_box = cap_pen
      return min(best_pen, best_cyl_box)
    return best_pen

  def _elem_obb_distance_m(a: dict[str, Any], b: dict[str, Any]) -> float:
    obs_a = _elem_obbs(a)
    obs_b = _elem_obbs(b)
    cyls_a = a.get("cylinders_m") or []
    cyls_b = b.get("cylinders_m") or []
    if cyls_a and cyls_b and len(cyls_a) == len(obs_a) and len(cyls_b) == len(obs_b):
      best = math.inf
      for oa, (a0, a1, ra) in zip(obs_a, cyls_a, strict=True):
        for ob, (b0, b1, rb) in zip(obs_b, cyls_b, strict=True):
          d_pair = max(obb_distance(oa, ob), max(0.0, _segment_segment_distance(a0, a1, b0, b1) - ra - rb))
          if d_pair < best:
            best = d_pair
      return best
    if cyls_a and len(cyls_a) == len(obs_a) and not cyls_b:
      best = math.inf
      for oa, (c0, c1, rad) in zip(obs_a, cyls_a, strict=True):
        for ob in obs_b:
          d_pair = max(obb_distance(oa, ob), max(0.0, _segment_obb_distance(c0, c1, ob) - rad))
          if d_pair < best:
            best = d_pair
      return best
    if cyls_b and len(cyls_b) == len(obs_b) and not cyls_a:
      best = math.inf
      for oa in obs_a:
        for ob, (c0, c1, rad) in zip(obs_b, cyls_b, strict=True):
          d_pair = max(obb_distance(oa, ob), max(0.0, _segment_obb_distance(c0, c1, oa) - rad))
          if d_pair < best:
            best = d_pair
      return best
    best = math.inf
    for oa in obs_a:
      for ob in obs_b:
        d = obb_distance(oa, ob)
        if d < best:
          best = d
    if cyls_a and cyls_b:
      best_cyl = min(
          max(0.0, _segment_segment_distance(a0, a1, b0, b1) - ra - rb)
          for a0, a1, ra in cyls_a
          for b0, b1, rb in cyls_b
      )
      return max(best, best_cyl)
    if cyls_a or cyls_b:
      cyls = cyls_a if cyls_a else cyls_b
      boxes = obs_b if cyls_a else obs_a
      best_cyl_box = min(
          max(0.0, _segment_obb_distance(c0, c1, ob) - rad)
          for c0, c1, rad in cyls
          for ob in boxes
      )
      return max(best, best_cyl_box)
    return best

  clashes: list[dict[str, Any]] = []
  n = len(elems)
  for i in range(n):
    a = elems[i]
    if pair_filter is None and a["ifc_type"].upper() in _non_physical_types:
      continue
    pad_a = _inf_m(a)
    aabb_a = _broad_aabb(a, pad_a)
    for j in range(i + 1, n):
      b = elems[j]
      if pair_filter is None and b["ifc_type"].upper() in _non_physical_types:
        continue
      if pair_filter is not None and not pair_filter(a, b):
        continue
      pad_b = _inf_m(b)
      aabb_b = _broad_aabb(b, pad_b)
      if aabb_a.penetration_depth(aabb_b) <= 0.0:
        continue
      depth_mm = _pair_penetration_m(a, b, pad_a, pad_b) * 1000.0
      if depth_mm > tol_mm:
        clashes.append({
            "a_id": a["global_id"],
            "a_type": a["ifc_type"],
            "a_name": a["name"],
            "b_id": b["global_id"],
            "b_type": b["ifc_type"],
            "b_name": b["name"],
            "penetration_mm": round(depth_mm, 3),
            "touching_only": depth_mm <= touching_slop_mm,
        })

  clearance_violations: list[dict[str, Any]] = []

  if min_headroom_mm is not None:
    exempt = {
        t.upper()
        for t in (
            headroom_exempt_types
            or ("IFCSLAB", "IFCWALL", "IFCCOLUMN", "IFCFURNITURE", "IFCSPACE", "IFCBUILDING", "IFCOPENINGELEMENT")
        )
    }
    for el in elems:
      el_type = el["ifc_type"].upper()
      if el_type in exempt or el_type in _non_physical_types:
        continue
      min_z_mm = el["aabb_m"].min_pt[2] * 1000.0
      if min_z_mm < min_headroom_mm:
        clearance_violations.append({
            "rule": "min_headroom",
            "id": el["global_id"],
            "type": el["ifc_type"],
            "name": el["name"],
            "actual_mm": round(min_z_mm, 2),
            "required_mm": min_headroom_mm,
        })

  if sprinkler_clearance is not None:
    below_mm, lateral_mm = sprinkler_clearance
    sprinklers = [
        e for e in elems
        if "FIRESUPPRESSION" in e["ifc_type"].upper() and e["ifc_type"].upper() not in _non_physical_types
    ]
    for spk in sprinklers:
      sb = spk["aabb_m"]
      excl = AABB(
          (sb.min_pt[0] - lateral_mm / 1000.0, sb.min_pt[1] - lateral_mm / 1000.0, sb.min_pt[2] - below_mm / 1000.0),
          (sb.max_pt[0] + lateral_mm / 1000.0, sb.max_pt[1] + lateral_mm / 1000.0, sb.min_pt[2]),
      )
      excl_obb = OBB.from_aabb(excl)
      for el in elems:
        el_type = el["ifc_type"].upper()
        if el is spk or "FIRESUPPRESSION" in el_type or el_type in _non_physical_types:
          continue
        if excl.penetration_depth(el["aabb_m"]) <= 0.0:
          continue
        pen_m = max(sat_obb_penetration(excl_obb, eo) for eo in _elem_obbs(el))
        el_cyls = el.get("cylinders_m") or []
        if pen_m > 0.0 and el_cyls:
          cyl_pen = max(-(_segment_obb_distance(c0, c1, excl_obb) - rad) for c0, c1, rad in el_cyls)
          pen_m = min(pen_m, cyl_pen)
        pen_mm = pen_m * 1000.0
        if pen_mm > tol_mm:
          clearance_violations.append({
              "rule": "sprinkler_clearance",
              "sprinkler": spk["name"] or spk["global_id"],
              "intruder": el["name"] or el["global_id"],
              "penetration_mm": round(pen_mm, 2),
          })

  if pdu_wet_clearance_mm is not None:
    pdus = [
        e for e in elems
        if e["ifc_type"].upper() not in _non_physical_types
        and ("ELECTRICDISTRIBUTIONBOARD" in e["ifc_type"].upper() or "PDU" in (e["name"] + e["object_type"]).upper())
    ]
    wets = [
        e for e in elems
        if e["ifc_type"].upper() not in _non_physical_types
        and "PIPESEGMENT" in e["ifc_type"].upper()
    ]
    for pdu in pdus:
      pb = pdu["aabb_m"]
      zone = AABB(
          (pb.min_pt[0], pb.min_pt[1], pb.max_pt[2]),
          (pb.max_pt[0], pb.max_pt[1], pb.max_pt[2] + pdu_wet_clearance_mm / 1000.0),
      )
      pdu_obb = pdu["obb_m"]
      z_ax_idx = next((k for k in range(3) if abs(pdu_obb.axes[k][2]) > 0.999), None)
      if z_ax_idx is not None:
        xy_idx = [k for k in range(3) if k != z_ax_idx]
        u_x = pdu_obb.axes[xy_idx[0]]
        u_y = pdu_obb.axes[xy_idx[1]]
        u_z = (0.0, 0.0, 1.0)
        zone_h = pdu_wet_clearance_mm / 1000.0
        zone_obb = OBB(
            center=(pdu_obb.center[0], pdu_obb.center[1], pb.max_pt[2] + 0.5 * zone_h),
            axes=(u_x, u_y, u_z),
            half_extents=(pdu_obb.half_extents[xy_idx[0]], pdu_obb.half_extents[xy_idx[1]], 0.5 * zone_h),
        )
      else:
        zone_obb = OBB.from_aabb(zone)
      for pipe in wets:
        if zone.penetration_depth(pipe["aabb_m"]) <= 0.0:
          continue
        pen_m = max(sat_obb_penetration(zone_obb, po) for po in _elem_obbs(pipe))
        p_cyls = pipe.get("cylinders_m") or []
        if pen_m > 0.0 and p_cyls:
          cyl_pen = max(-(_segment_obb_distance(c0, c1, zone_obb) - rad) for c0, c1, rad in p_cyls)
          pen_m = min(pen_m, cyl_pen)
        pen_mm = pen_m * 1000.0
        if pen_mm > tol_mm:
          clearance_violations.append({
              "rule": "pdu_wet_clearance",
              "pdu": pdu["name"] or pdu["global_id"],
              "pipe": pipe["name"] or pipe["global_id"],
          })

  if separation_rules:
    for type_a, type_b, req_mm in separation_rules:
      grp_a = [e for e in elems if type_a.upper() in e["ifc_type"].upper()]
      grp_b = [e for e in elems if type_b.upper() in e["ifc_type"].upper()]
      seen_pairs: set[tuple[int, int]] = set()
      for ea in grp_a:
        for eb in grp_b:
          if ea is eb:
            continue
          pair_key = (min(id(ea), id(eb)), max(id(ea), id(eb)))
          if pair_key in seen_pairs:
            continue
          seen_pairs.add(pair_key)
          aabb_gap_mm = -ea["aabb_m"].penetration_depth(eb["aabb_m"]) * 1000.0
          if aabb_gap_mm >= req_mm:
            continue
          pen_m = _pair_penetration_m(ea, eb, 0.0, 0.0)
          if pen_m > 0.0:
            gap_mm = -pen_m * 1000.0
          else:
            gap_mm = max(_elem_obb_distance_m(ea, eb), -pen_m) * 1000.0
          if gap_mm < req_mm:
            clearance_violations.append({
                "rule": "separation",
                "a": ea["name"] or ea["global_id"],
                "b": eb["name"] or eb["global_id"],
                "actual_mm": round(gap_mm, 2),
                "required_mm": req_mm,
            })

  connectivity: dict[str, Any] = {}
  if connectivity_groups:
    tol_m = connectivity_tol_mm / 1000.0
    for grp_kw in connectivity_groups:
      nodes = [e for e in elems if grp_kw.upper() in e["ifc_type"].upper()]
      adj: dict[int, list[int]] = {i: [] for i in range(len(nodes))}
      for i in range(len(nodes)):
        ba = nodes[i]["aabb_m"].expanded(tol_m)
        for j in range(i + 1, len(nodes)):
          if ba.penetration_depth(nodes[j]["aabb_m"]) >= 0.0:
            if _elem_obb_distance_m(nodes[i], nodes[j]) <= tol_m + 1e-9:
              adj[i].append(j)
              adj[j].append(i)
      visited: set[int] = set()
      comps = 0
      for i in range(len(nodes)):
        if i in visited:
          continue
        comps += 1
        q = deque([i])
        visited.add(i)
        while q:
          cur = q.popleft()
          for nxt in adj[cur]:
            if nxt not in visited:
              visited.add(nxt)
              q.append(nxt)
      connectivity[grp_kw] = {
          "segment_count": len(nodes),
          "connected_components": comps,
          "single_component": len(nodes) == 0 or comps == 1,
      }

  return {
      "ok": len(clashes) == 0 and len(clearance_violations) == 0 and all(
          v["single_component"] for v in connectivity.values()
      ),
      "element_count": len(elems),
      "clashes": clashes,
      "clearance_violations": clearance_violations,
      "connectivity": connectivity,
  }


# ---------------------------------------------------------------------------
# 3. STEP 3D Solids Parser & Verifier
# ---------------------------------------------------------------------------

def parse_step_solids(step_path_or_text: str | Path) -> dict[str, Any]:
  """Parses ISO-10303-21 AP203/AP214/AP242 STEP 3D geometry & topology."""
  if isinstance(step_path_or_text, Path) or (
      isinstance(step_path_or_text, str)
      and "\n" not in step_path_or_text
      and "ISO-10303-21" not in step_path_or_text
  ):
    p = Path(step_path_or_text)
    if not p.exists() or not p.is_file():
      return {"ok": False, "error": f"{p}: missing STEP file"}
    text = p.read_text(encoding="utf-8", errors="replace")
    label = str(p)
  else:
    text = str(step_path_or_text)
    label = "model.step"

  if "ISO-10303-21;" not in text or "END-ISO-10303-21;" not in text:
    return {"ok": False, "error": f"{label}: missing ISO-10303-21 STEP markers"}

  schema, records = _parse_step_entities(text)
  if not records:
    return {"ok": False, "error": f"{label}: no STEP data records found"}

  unit_name, unit_scale_m = _extract_step_length_scale_m(records)
  points: list[Vec3] = []
  circles: list[dict[str, Any]] = []
  placements: list[dict[str, Any]] = []
  counts: dict[str, int] = {}

  def _pt(eid: int | None) -> Vec3 | None:
    if eid is None or eid not in records:
      return None
    et, args = records[eid]
    if et == "CARTESIAN_POINT" and len(args) >= 2:
      vals = _step_floats(args[1])
      if len(vals) >= 3:
        return (vals[0], vals[1], vals[2])
    return None

  for eid, (et, args) in records.items():
    counts[et] = counts.get(et, 0) + 1
    if et == "CARTESIAN_POINT" and len(args) >= 2:
      vals = _step_floats(args[1])
      if len(vals) >= 3:
        points.append((vals[0], vals[1], vals[2]))
    elif et == "CIRCLE" and len(args) >= 3:
      r = _step_float(args[2])
      pl_id = _step_ref(args[1])
      center = None
      if pl_id and pl_id in records and records[pl_id][0] == "AXIS2_PLACEMENT_3D":
        center = _pt(_step_ref(records[pl_id][1][1])) if len(records[pl_id][1]) > 1 else None
      circles.append({"id": eid, "radius": r, "center": list(center) if center else None})
    elif et == "AXIS2_PLACEMENT_3D" and len(args) >= 2:
      loc = _pt(_step_ref(args[1]))
      if loc is not None:
        placements.append({"id": eid, "location": list(loc)})

  aabb = AABB.from_points(points) if points else None
  obb = OBB.from_points_pca(points) if points else None
  scale_mm = unit_scale_m * 1000.0
  dims_mm = [round(v * scale_mm, 3) for v in aabb.size] if aabb else []

  return {
      "ok": True,
      "schema": schema,
      "unit_name": unit_name,
      "unit_scale_m": unit_scale_m,
      "entity_count": len(records),
      "solid_count": counts.get("MANIFOLD_SOLID_BREP", 0) + counts.get("BREP_WITH_VOIDS", 0),
      "shell_count": counts.get("CLOSED_SHELL", 0) + counts.get("OPEN_SHELL", 0),
      "face_count": counts.get("ADVANCED_FACE", 0) + counts.get("FACE_SURFACE", 0),
      "plane_count": counts.get("PLANE", 0),
      "cylinder_count": counts.get("CYLINDRICAL_SURFACE", 0),
      "point_count": len(points),
      "circles": circles,
      "placements": placements,
      "aabb": aabb.to_dict() if aabb else None,
      "obb": obb.to_dict() if obb else None,
      "dimensions_mm": dims_mm,
  }


def verify_step_deliverable(
    step_path_or_text: str | Path,
    *,
    require_solids: bool = True,
) -> list[str]:
  """Validates a STEP AP203/AP214/AP242 3D geometry file."""
  parsed = parse_step_solids(step_path_or_text)
  if not parsed.get("ok"):
    return [str(parsed.get("error") or "invalid STEP")]
  label = str(step_path_or_text) if isinstance(step_path_or_text, Path) else "model.step"
  errors: list[str] = []
  if parsed["point_count"] < 3:
    errors.append(f"{label}: insufficient CARTESIAN_POINT geometry ({parsed['point_count']})")
  if require_solids and parsed["solid_count"] == 0 and parsed["shell_count"] == 0 and parsed["face_count"] == 0:
    errors.append(f"{label}: no MANIFOLD_SOLID_BREP / CLOSED_SHELL / ADVANCED_FACE entities")
  return errors


# ---------------------------------------------------------------------------
# 4. FreeCAD .FCStd (ZIP + Document.xml + *.brp) Parser & Verifier
# ---------------------------------------------------------------------------

def _parse_brp_vertices(brp_text: str) -> list[Vec3]:
  """Extracts 3D vertex coordinates from OpenCASCADE ASCII BRep (*.brp) text."""
  lines = brp_text.splitlines()
  pts: list[Vec3] = []
  i = 0
  n = len(lines)
  while i < n:
    if lines[i].strip() == "Ve" and i + 2 < n:
      # Line i+1: tolerance, Line i+2: x y z
      parts = lines[i + 2].split()
      if len(parts) >= 3:
        with contextlib.suppress(ValueError):
          pts.append((float(parts[0]), float(parts[1]), float(parts[2])))
      i += 3
      continue
    i += 1
  return pts


def parse_fcstd_artifact(fcstd_path: str | Path) -> dict[str, Any]:
  """Parses a FreeCAD .FCStd ZIP archive (Document.xml + *.brp) without FreeCAD."""
  p = Path(fcstd_path)
  if not p.exists() or not p.is_file():
    return {"ok": False, "error": f"{p}: missing FCStd file"}
  if p.stat().st_size <= 0:
    return {"ok": False, "error": f"{p}: empty FCStd file"}

  try:
    with zipfile.ZipFile(p, "r") as zf:
      bad = zf.testzip()
      if bad is not None:
        return {"ok": False, "error": f"{p}: corrupt ZIP member {bad}"}
      names = zf.namelist()
      if "Document.xml" not in names:
        return {"ok": False, "error": f"{p}: missing Document.xml"}
      doc_root = ET.fromstring(zf.read("Document.xml"))

      metadata: dict[str, Any] = {
          "schema_version": doc_root.attrib.get("SchemaVersion", ""),
          "program_version": doc_root.attrib.get("ProgramVersion", ""),
      }
      objects: list[dict[str, Any]] = []
      object_props: dict[str, dict[str, Any]] = {}

      # Document-level properties
      for prop_el in doc_root.findall("./Properties/Property"):
        pname = prop_el.attrib.get("name", "")
        ptype = prop_el.attrib.get("type", "")
        if not pname:
          continue
        str_el = prop_el.find("./String")
        int_el = prop_el.find("./Integer")
        flt_el = prop_el.find("./Float")
        if str_el is not None:
          metadata[pname] = str_el.attrib.get("value", "")
        elif int_el is not None:
          with contextlib.suppress(ValueError):
            metadata[pname] = int(int_el.attrib.get("value", "0"))
        elif flt_el is not None:
          with contextlib.suppress(ValueError):
            metadata[pname] = float(flt_el.attrib.get("value", "0"))
        elif ptype:
          metadata[pname] = ptype

      # Object definitions
      for obj_el in doc_root.findall("./Objects/Object"):
        oname = obj_el.attrib.get("name", "")
        otype = obj_el.attrib.get("type", "")
        if oname:
          objects.append({"name": oname, "type": otype, "properties": {}})

      # ObjectData properties
      for obj_el in doc_root.findall("./ObjectData/Object"):
        oname = obj_el.attrib.get("name", "")
        props: dict[str, Any] = {}
        for prop_el in obj_el.findall("./Properties/Property"):
          pname = prop_el.attrib.get("name", "")
          if not pname:
            continue
          flt_el = prop_el.find("./Float")
          int_el = prop_el.find("./Integer")
          str_el = prop_el.find("./String")
          plc_el = prop_el.find("./PropertyPlacement")
          expr_el = prop_el.find("./ExpressionEngine")
          part_el = prop_el.find("./Part")
          if flt_el is not None:
            with contextlib.suppress(ValueError):
              props[pname] = float(flt_el.attrib.get("value", "0"))
          elif int_el is not None:
            with contextlib.suppress(ValueError):
              props[pname] = int(int_el.attrib.get("value", "0"))
          elif str_el is not None:
            props[pname] = str_el.attrib.get("value", "")
          elif plc_el is not None:
            props[pname] = {
                k: float(plc_el.attrib[k])
                for k in ("Px", "Py", "Pz", "Q0", "Q1", "Q2", "Q3", "A", "Ox", "Oy", "Oz")
                if k in plc_el.attrib
            }
          elif expr_el is not None:
            props[pname] = [
                {"path": e.attrib.get("path", ""), "expr": e.attrib.get("expression", "")}
                for e in expr_el.findall("./Expression")
            ]
          elif part_el is not None:
            props[pname] = part_el.attrib.get("file", "")
        if oname:
          object_props[oname] = props

      for obj in objects:
        obj["properties"] = object_props.get(obj["name"], {})
        if "Label" in obj["properties"]:
          obj["label"] = obj["properties"]["Label"]

      brp_files: dict[str, dict[str, Any]] = {}
      all_pts: list[Vec3] = []
      for name in names:
        if name.lower().endswith(".brp"):
          pts = _parse_brp_vertices(zf.read(name).decode("utf-8", "replace"))
          all_pts.extend(pts)
          brp_files[name] = {
              "vertex_count": len(pts),
              "aabb": AABB.from_points(pts).to_dict() if pts else None,
          }

      aabb = AABB.from_points(all_pts) if all_pts else None
      obb = OBB.from_points_pca(all_pts) if all_pts else None
      return {
          "ok": True,
          "metadata": metadata,
          "objects": objects,
          "object_count": len(objects),
          "brp_files": brp_files,
          "point_count": len(all_pts),
          "aabb": aabb.to_dict() if aabb else None,
          "obb": obb.to_dict() if obb else None,
      }
  except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
    return {"ok": False, "error": f"{p}: invalid FCStd ({exc})"}


def verify_fcstd_deliverable(fcstd_path: str | Path) -> list[str]:
  """Validates a FreeCAD .FCStd file without requiring FreeCAD installed."""
  parsed = parse_fcstd_artifact(fcstd_path)
  if not parsed.get("ok"):
    return [str(parsed.get("error") or "invalid FCStd")]
  return []


# ---------------------------------------------------------------------------
# 5. PDF Engineering Prints Parser (Vector + Title-Block + Tables + OCR)
# ---------------------------------------------------------------------------

def _extract_pdf_title_block_and_callouts(text: str) -> dict[str, Any]:
  """Extracts common engineering drawing title-block metadata and callout tags."""
  title_block: dict[str, str] = {}
  patterns = {
      "drawing_number": r"(?im)\b(?:DWG|DRAWING)\s*(?:NO\.?|NUMBER|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9_.-]{1,30})",
      "revision": r"(?im)\b(?:REV(?:ISION)?)\s*[:\-]?\s*([A-Z0-9]{1,8})\b",
      "scale": r"(?im)\bSCALE\s*[:\-]?\s*([^\n\r]{1,32})",
      "date": r"(?im)\bDATE\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})",
      "sheet": r"(?im)\bSHEET\s*[:\-]?\s*([A-Z0-9-]+\s*(?:OF\s*\d+)?)",
  }
  for key, pat in patterns.items():
    m = re.search(pat, text)
    if m:
      title_block[key] = m.group(1).strip()

  callouts = sorted(set(re.findall(r"\b[A-Z]{1,4}-\d{1,4}[A-Z]?\b", text)))[:100]
  return {"title_block": title_block, "callouts": callouts}


def _pure_python_pdf_inspect(raw: bytes) -> dict[str, Any]:
  """Pure-Python fallback inspecting PDF pages, /Font, /Subtype /Image, and FlateDecode text."""
  page_matches = re.findall(rb"/Type\s*/Page\b(?!s)", raw)
  has_font = b"/Font" in raw
  image_count = len(re.findall(rb"/Subtype\s*/Image\b", raw))

  texts: list[str] = []
  for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.S):
    chunk = m.group(1)
    decoded = chunk
    if chunk.startswith(b"\x78"):
      with contextlib.suppress(zlib.error):
        decoded = zlib.decompress(chunk)
    # Extract literal strings inside PDF BT...ET operators
    for sm in re.finditer(rb"\(([^()\\]{2,200})\)\s*(?:Tj|TJ|')", decoded):
      txt = sm.group(1).decode("latin-1", "replace").strip()
      if txt and any(ch.isalnum() for ch in txt):
        texts.append(txt)

  combined = "\n".join(texts)
  return {
      "page_count": len(page_matches),
      "has_font": has_font,
      "image_count": image_count,
      "page_texts": [combined] if combined else [""],
  }


def parse_pdf_artifact(
    pdf_path: str | Path,
    *,
    min_chars_per_page: int = 30,
    run_ocr: bool = False,
    ocr_dpi: int = 200,
    max_ocr_pages: int = 4,
) -> dict[str, Any]:
  """Extracts vector text, title-block fields, callouts, tables, and OCR status from PDF."""
  p = Path(pdf_path)
  if not p.exists() or not p.is_file():
    return {"ok": False, "error": f"{p}: missing PDF file"}
  if p.stat().st_size <= 0:
    return {"ok": False, "error": f"{p}: empty PDF file"}

  raw = p.read_bytes()
  if not raw.lstrip().startswith(b"%PDF-"):
    return {"ok": False, "error": f"{p}: missing %PDF- header"}

  backend = "pure_python"
  page_texts: list[str] = []
  tables: list[dict[str, Any]] = []
  has_images = b"/Subtype /Image" in raw or b"/Subtype/Image" in raw

  # Tier 1: PyMuPDF (fitz)
  tier_errors: list[str] = []
  try:
    import fitz  # type: ignore  # pylint: disable=import-outside-toplevel

    doc = fitz.open(str(p))
    backend = "fitz"
    for page in doc:
      page_texts.append(page.get_text("text") or "")
      if page.get_images(full=False):
        has_images = True
    doc.close()
  except ImportError:
    pass
  except Exception as exc:  # pylint: disable=broad-exception-caught
    tier_errors.append(f"fitz: {exc}")

  # Tier 2: pdfplumber (also extracts structured tables!)
  try:
    import pdfplumber  # type: ignore  # pylint: disable=import-outside-toplevel

    with pdfplumber.open(str(p)) as pdf:
      if not page_texts:
        backend = "pdfplumber"
        for page in pdf.pages:
          page_texts.append(page.extract_text() or "")
      for idx, page in enumerate(pdf.pages, start=1):
        with contextlib.suppress(Exception):
          for tbl in page.extract_tables() or []:
            if tbl:
              tables.append({"page": idx, "rows": tbl})
  except ImportError:
    pass
  except Exception as exc:  # pylint: disable=broad-exception-caught
    tier_errors.append(f"pdfplumber: {exc}")

  # Tier 3: pypdf
  if not page_texts:
    try:
      import pypdf  # type: ignore  # pylint: disable=import-outside-toplevel

      reader = pypdf.PdfReader(str(p))
      backend = "pypdf"
      for page in reader.pages:
        page_texts.append(page.extract_text() or "")
    except ImportError:
      pass
    except Exception as exc:  # pylint: disable=broad-exception-caught
      tier_errors.append(f"pypdf: {exc}")

  # Tier 4: pure-Python stream fallback
  if not page_texts:
    pp = _pure_python_pdf_inspect(raw)
    has_text = any(t.strip() for t in pp["page_texts"])
    err_joined = " ".join(tier_errors).lower()
    structural_corrupt = any(
        tok in err_joined
        for tok in (
            "eof marker not found",
            "no /root",
            "pdfreaderror",
            "pdfsyntaxerror",
            "pdfstreamerror",
            "pdfminerexception",
            "stream has ended unexpectedly",
            "syntax error",
            "invalid pdf",
            "failed to open",
        )
    ) or (not tier_errors and b"%%EOF" not in raw)
    if structural_corrupt and not has_text and pp["image_count"] == 0:
      detail = "; ".join(tier_errors) if tier_errors else "missing %%EOF trailer"
      return {"ok": False, "error": f"{p}: corrupt or truncated PDF ({detail})"}
    has_structure = (
        pp["page_count"] > 0
        or pp["has_font"]
        or pp["image_count"] > 0
        or has_text
    )
    if not has_structure:
      detail = "; ".join(tier_errors) if tier_errors else "no valid PDF pages, fonts, images, or text"
      return {"ok": False, "error": f"{p}: corrupt or empty PDF ({detail})"}
    page_texts = pp["page_texts"]
    has_images = has_images or (pp["image_count"] > 0)

  page_char_counts = [len(t.strip()) for t in page_texts]
  ocr_pages = [
      idx
      for idx, cnt in enumerate(page_char_counts, start=1)
      if cnt < min_chars_per_page
  ]
  needs_ocr = len(ocr_pages) > 0
  ocr_applied = False

  if run_ocr and ocr_pages and shutil.which("pdftoppm") and shutil.which("tesseract"):
    with tempfile.TemporaryDirectory() as tmp_dir:
      for pno in ocr_pages[:max_ocr_pages]:
        prefix = str(Path(tmp_dir) / f"page_{pno}")
        proc_ppm = subprocess.run(
            ["pdftoppm", "-png", "-r", str(ocr_dpi), "-f", str(pno), "-l", str(pno), str(p), prefix],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc_ppm.returncode == 0:
          imgs = sorted(Path(tmp_dir).glob(f"page_{pno}*.png"))
          if imgs:
            proc_ocr = subprocess.run(
                ["tesseract", str(imgs[0]), "stdout"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc_ocr.returncode == 0 and proc_ocr.stdout.strip():
              page_texts[pno - 1] = proc_ocr.stdout.strip()
              ocr_applied = True
    page_char_counts = [len(t.strip()) for t in page_texts]
    ocr_pages = [
        idx
        for idx, cnt in enumerate(page_char_counts, start=1)
        if cnt < min_chars_per_page
    ]
    needs_ocr = len(ocr_pages) > 0

  full_text = "\n\n".join(page_texts)
  meta = _extract_pdf_title_block_and_callouts(full_text)

  return {
      "ok": True,
      "backend": backend,
      "page_count": len(page_texts),
      "page_char_counts": page_char_counts,
      "total_chars": sum(page_char_counts),
      "has_images": has_images,
      "needs_ocr": needs_ocr,
      "ocr_pages": ocr_pages,
      "ocr_applied": ocr_applied,
      "title_block": meta["title_block"],
      "callouts": meta["callouts"],
      "tables": tables,
      "text": full_text,
      "page_texts": page_texts,
  }


# ---------------------------------------------------------------------------
# 6. XLSX Formula / Cached-Value / Schedule Inspector
# ---------------------------------------------------------------------------

def _read_xlsx_xml_dual(xlsx_path: Path) -> tuple[dict[str, list[list[Any]]], dict[str, list[list[Any]]], dict[str, int]]:
  """Pure-Python dual reader returning (formulas_sheets, values_sheets, merged_counts)."""
  with zipfile.ZipFile(xlsx_path, "r") as zf:
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names:
      return {}, {}, {}
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
      s_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
      for si in s_root:
        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
    rels_map: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
      r_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
      for rel in r_root:
        rid = rel.attrib.get("Id", "")
        tgt = rel.attrib.get("Target", "")
        if rid and tgt:
          clean_tgt = tgt.lstrip("/")
          rels_map[rid] = clean_tgt if clean_tgt.startswith("xl/") else f"xl/{clean_tgt}"

    sheet_entries: list[tuple[str, str]] = []
    for elem in wb_root.iter():
      if elem.tag.endswith("}sheet") or elem.tag == "sheet":
        sname = elem.attrib.get("name", "")
        rid = next((v for k, v in elem.attrib.items() if k.endswith("}id") or k == "r:id"), "")
        target = rels_map.get(rid, "")
        if sname and target in names:
          sheet_entries.append((sname, target))

    f_sheets: dict[str, list[list[Any]]] = {}
    v_sheets: dict[str, list[list[Any]]] = {}
    merged: dict[str, int] = {}

    def _col_idx(col: str) -> int:
      idx = 0
      for ch in col.upper():
        if "A" <= ch <= "Z":
          idx = idx * 26 + (ord(ch) - ord("A") + 1)
      return idx - 1

    for sname, spath in sheet_entries:
      sroot = ET.fromstring(zf.read(spath))
      merged[sname] = sum(1 for el in sroot.iter() if el.tag.endswith("}mergeCell") or el.tag == "mergeCell")
      f_rows: list[list[Any]] = []
      v_rows: list[list[Any]] = []
      for row_el in sroot.iter():
        if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
          continue
        f_map: dict[int, Any] = {}
        v_map: dict[int, Any] = {}
        max_c = -1
        for cell in row_el:
          if not (cell.tag.endswith("}c") or cell.tag == "c"):
            continue
          ref = cell.attrib.get("r", "")
          col_l = "".join(ch for ch in ref if ch.isalpha())
          c_idx = _col_idx(col_l) if col_l else (max_c + 1)
          max_c = max(max_c, c_idx)
          ctype = cell.attrib.get("t", "")
          f_el = next((ch for ch in cell if ch.tag.endswith("}f") or ch.tag == "f"), None)
          v_el = next((ch for ch in cell if ch.tag.endswith("}v") or ch.tag == "v"), None)
          is_el = next((ch for ch in cell if ch.tag.endswith("}is") or ch.tag == "is"), None)
          val: Any = None
          if ctype == "s" and v_el is not None and v_el.text is not None:
            s_idx = int(v_el.text)
            val = shared[s_idx] if 0 <= s_idx < len(shared) else ""
          elif ctype == "inlineStr" and is_el is not None:
            val = "".join(t.text or "" for t in is_el.iter() if t.tag.endswith("}t") or t.tag == "t")
          elif v_el is not None and v_el.text is not None:
            txt = v_el.text
            if ctype == "e":
              val = txt
            else:
              try:
                val = int(txt) if txt.isdigit() else float(txt)
              except ValueError:
                val = txt
          v_map[c_idx] = val
          if f_el is not None and (f_el.text is not None or f_el.attrib):
            f_map[c_idx] = "=" + (f_el.text or "")
          else:
            f_map[c_idx] = val
        if max_c >= 0:
          f_rows.append([f_map.get(i) for i in range(max_c + 1)])
          v_rows.append([v_map.get(i) for i in range(max_c + 1)])
      f_sheets[sname] = f_rows
      v_sheets[sname] = v_rows
    return f_sheets, v_sheets, merged


def inspect_xlsx_workbook(xlsx_path: str | Path) -> dict[str, Any]:
  """Inspects an Excel workbook for formula errors, uncached formulas, and schedules."""
  p = Path(xlsx_path)
  if not p.exists() or not p.is_file():
    return {"ok": False, "error": f"{p}: missing workbook"}
  if p.stat().st_size <= 0:
    return {"ok": False, "error": f"{p}: empty workbook"}

  head = p.read_bytes()[:8]
  if head.startswith(b"\xd0\xcf\x11\xe0"):
    return {
        "ok": True,
        "is_legacy_xls": True,
        "sheets": {},
        "formula_errors": [],
        "uncached_formulas": [],
        "note": "Legacy binary .xls (OLE2) detected; use xlrd or LibreOffice conversion for full inspection",
    }

  f_sheets: dict[str, list[list[Any]]] = {}
  v_sheets: dict[str, list[list[Any]]] = {}
  merged_counts: dict[str, int] = {}
  backend = "pure_python"

  try:
    import openpyxl  # type: ignore  # pylint: disable=import-outside-toplevel

    wb_f = openpyxl.load_workbook(str(p), data_only=False, read_only=False)
    wb_v = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
    backend = "openpyxl"
    for sname in wb_f.sheetnames:
      ws_f = wb_f[sname]
      merged_counts[sname] = len(ws_f.merged_cells.ranges)
      f_sheets[sname] = [list(row) for row in ws_f.iter_rows(values_only=True)]
    for sname in wb_v.sheetnames:
      ws_v = wb_v[sname]
      v_sheets[sname] = [list(row) for row in ws_v.iter_rows(values_only=True)]
    wb_f.close()
    wb_v.close()
  except ImportError:
    try:
      f_sheets, v_sheets, merged_counts = _read_xlsx_xml_dual(p)
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
      return {"ok": False, "error": f"{p}: invalid xlsx ({exc})"}
  except Exception as exc:  # pylint: disable=broad-exception-caught
    return {"ok": False, "error": f"{p}: unreadable xlsx ({exc})"}

  if not f_sheets:
    return {"ok": False, "error": f"{p}: workbook contains no readable sheets"}

  formula_errors: list[str] = []
  uncached_formulas: list[str] = []
  formula_counts: dict[str, int] = {}
  schedules: dict[str, list[dict[str, Any]]] = {}

  for sname, f_rows in f_sheets.items():
    v_rows = v_sheets.get(sname, [])
    f_cnt = 0
    for r_idx, row in enumerate(f_rows, start=1):
      v_row = v_rows[r_idx - 1] if r_idx - 1 < len(v_rows) else []
      for c_idx, fval in enumerate(row, start=1):
        vval = v_row[c_idx - 1] if c_idx - 1 < len(v_row) else None
        is_formula = isinstance(fval, str) and fval.startswith("=")
        if is_formula:
          f_cnt += 1
          if vval is None:
            uncached_formulas.append(f"{sname}!R{r_idx}C{c_idx}:{fval}")
        for check_val in (fval, vval):
          if isinstance(check_val, str):
            for err_tok in _XLSX_FORMULA_ERRORS:
              if err_tok in check_val:
                formula_errors.append(f"{sname}!R{r_idx}C{c_idx}: {check_val}")
                break
    formula_counts[sname] = f_cnt
    # Extract normalized row dicts using first non-empty row with >=2 headers
    data_rows = v_rows if v_rows else f_rows
    for hdr_i, hdr_row in enumerate(data_rows[:10]):
      headers = [str(c).strip() if c is not None else "" for c in hdr_row]
      if sum(1 for h in headers if h) >= 2:
        records: list[dict[str, Any]] = []
        for drow in data_rows[hdr_i + 1 :]:
          if not any(v is not None and str(v).strip() != "" for v in drow):
            continue
          rec = {
              headers[k]: drow[k] if k < len(drow) else None
              for k in range(len(headers))
              if headers[k]
          }
          if rec:
            records.append(rec)
        schedules[sname] = records
        break

  return {
      "ok": len(formula_errors) == 0,
      "backend": backend,
      "is_legacy_xls": False,
      "sheet_names": list(f_sheets.keys()),
      "formula_counts": formula_counts,
      "merged_cell_counts": merged_counts,
      "formula_errors": formula_errors,
      "uncached_formulas": uncached_formulas,
      "schedules": schedules,
      "sheets_formulas": f_sheets,
      "sheets_values": v_sheets,
  }


# ---------------------------------------------------------------------------
# 7. PNG IHDR/CRC Validator & ASCII PLY Point-Cloud Parser
# ---------------------------------------------------------------------------

def verify_png_bytes(data: bytes, label: str = "image.png") -> tuple[list[str], dict[str, Any]]:
  """Validates PNG signature, IHDR metadata, CRC-32 across ALL chunks, and IDAT/IEND presence."""
  if len(data) < 33:
    return [f"{label}: truncated PNG ({len(data)} bytes)"], {}
  if data[:8] != b"\x89PNG\r\n\x1a\n":
    return [f"{label}: invalid PNG signature"], {}

  offset = 8
  n = len(data)
  seen_ihdr = False
  seen_idat = False
  seen_iend = False
  errors: list[str] = []
  meta: dict[str, Any] = {}

  while offset < n:
    if offset + 12 > n:
      errors.append(f"{label}: truncated PNG chunk header at offset {offset}")
      break
    length, chunk_type = struct.unpack(">I4s", data[offset : offset + 8])
    end_data = offset + 8 + length
    if end_data + 4 > n:
      errors.append(f"{label}: truncated PNG chunk {chunk_type!r} at offset {offset}")
      break
    chunk_body = data[offset + 8 : end_data]
    crc_expected = struct.unpack(">I", data[end_data : end_data + 4])[0]
    crc_actual = zlib.crc32(chunk_type + chunk_body) & 0xFFFFFFFF
    if crc_actual != crc_expected:
      cname = chunk_type.decode("latin-1", "replace")
      errors.append(f"{label}: {cname} CRC mismatch (0x{crc_actual:08x} != 0x{crc_expected:08x})")
    if offset == 8:
      if chunk_type != b"IHDR" or length != 13:
        return [f"{label}: expected 13-byte IHDR chunk, got {chunk_type!r} ({length})"], {}
      seen_ihdr = True
      width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk_body)
      if width <= 0 or height <= 0:
        errors.append(f"{label}: invalid PNG dimensions {width}x{height}")
      if bit_depth not in (1, 2, 4, 8, 16):
        errors.append(f"{label}: invalid PNG bit_depth={bit_depth}")
      if color_type not in (0, 2, 3, 4, 6):
        errors.append(f"{label}: invalid PNG color_type={color_type}")
      meta = {
          "width": width,
          "height": height,
          "bit_depth": bit_depth,
          "color_type": color_type,
          "compression": comp,
          "filter": flt,
          "interlace": interlace,
      }
    elif chunk_type == b"IDAT":
      seen_idat = True
    elif chunk_type == b"IEND":
      seen_iend = True
      if length != 0:
        errors.append(f"{label}: invalid non-empty IEND chunk ({length} bytes)")
      offset = end_data + 4
      break
    offset = end_data + 4

  if not seen_ihdr:
    errors.append(f"{label}: missing IHDR chunk")
  if not seen_idat:
    errors.append(f"{label}: missing IDAT chunk")
  if not seen_iend:
    errors.append(f"{label}: missing IEND chunk")
  return errors, meta


_PLY_TYPE_MAP: dict[str, str] = {
    "char": "b",
    "int8": "b",
    "uchar": "B",
    "uint8": "B",
    "short": "h",
    "int16": "h",
    "ushort": "H",
    "uint16": "H",
    "int": "i",
    "int32": "i",
    "uint": "I",
    "uint32": "I",
    "float": "f",
    "float32": "f",
    "double": "d",
    "float64": "d",
}


def parse_ply_artifact(ply_path_or_text: str | Path | bytes) -> dict[str, Any]:
  """Parses ASCII or binary PLY point clouds into 3D bounds and Z-elevation summary."""
  if isinstance(ply_path_or_text, bytes):
    raw = ply_path_or_text
    label = "scan.ply"
  elif isinstance(ply_path_or_text, Path) or (
      isinstance(ply_path_or_text, str)
      and "\n" not in ply_path_or_text
      and not ply_path_or_text.lstrip().startswith("ply")
  ):
    p = Path(ply_path_or_text)
    if not p.exists() or not p.is_file():
      return {"ok": False, "error": f"{p}: missing PLY file"}
    raw = p.read_bytes()
    label = str(p)
  else:
    raw = str(ply_path_or_text).encode("utf-8")
    label = "scan.ply"

  end_m = re.search(rb"end_header\r?\n", raw)
  if not raw.lstrip().startswith(b"ply") or end_m is None:
    return {"ok": False, "error": f"{label}: missing 'ply' magic or end_header"}

  header_lines = raw[: end_m.start()].decode("ascii", "replace").splitlines()
  body = raw[end_m.end() :]

  fmt = ""
  vertex_count = 0
  props: list[str] = []
  prop_types: list[str] = []
  in_vertex = False
  for raw_line in header_lines[1:]:
    parts = raw_line.strip().split()
    if not parts:
      continue
    if parts[0] == "format" and len(parts) >= 2:
      fmt = parts[1].lower()
    elif parts[0] == "element" and len(parts) >= 3:
      in_vertex = parts[1] == "vertex"
      if in_vertex:
        with contextlib.suppress(ValueError):
          vertex_count = int(parts[2])
    elif parts[0] == "property" and in_vertex and len(parts) >= 3 and parts[1] != "list":
      prop_types.append(parts[1].lower())
      props.append(parts[-1].lower())

  ix = props.index("x") if "x" in props else 0
  iy = props.index("y") if "y" in props else 1
  iz = props.index("z") if "z" in props else 2
  pts: list[Vec3] = []

  if fmt == "ascii":
    for line in body.decode("utf-8", "replace").splitlines():
      if len(pts) >= vertex_count and vertex_count > 0:
        break
      parts = line.split()
      if len(parts) <= max(ix, iy, iz):
        continue
      with contextlib.suppress(ValueError):
        pts.append((float(parts[ix]), float(parts[iy]), float(parts[iz])))
  elif fmt in ("binary_little_endian", "binary_big_endian") and all(
      t in _PLY_TYPE_MAP for t in prop_types
  ):
    endian = "<" if fmt == "binary_little_endian" else ">"
    fmt_str = endian + "".join(_PLY_TYPE_MAP[t] for t in prop_types)
    stride = struct.calcsize(fmt_str)
    count = min(vertex_count, len(body) // stride) if stride > 0 else 0
    if stride > 0 and count > 0 and max(ix, iy, iz) < len(prop_types):
      view = memoryview(body)[: count * stride]
      for rec in struct.iter_unpack(fmt_str, view):
        pts.append((float(rec[ix]), float(rec[iy]), float(rec[iz])))
  else:
    return {
        "ok": True,
        "format": fmt,
        "declared_vertices": vertex_count,
        "point_count": 0,
        "note": f"PLY format {fmt!r}; header parsed",
    }

  if not pts:
    return {"ok": False, "error": f"{label}: zero vertex points parsed"}

  aabb = AABB.from_points(pts)
  zs = sorted(pt[2] for pt in pts)
  n = len(zs)
  z_mean = sum(zs) / n
  z_std = math.sqrt(sum((z - z_mean) ** 2 for z in zs) / n)
  z_med = zs[n // 2] if n % 2 == 1 else 0.5 * (zs[n // 2 - 1] + zs[n // 2])
  p05 = zs[max(0, int(0.05 * (n - 1)))]
  p95 = zs[min(n - 1, int(0.95 * (n - 1)))]

  return {
      "ok": True,
      "format": fmt,
      "declared_vertices": vertex_count,
      "point_count": n,
      "aabb": aabb.to_dict(),
      "z_stats": {
          "min": round(zs[0], 6),
          "max": round(zs[-1], 6),
          "mean": round(z_mean, 6),
          "median": round(z_med, 6),
          "p05": round(p05, 6),
          "p95": round(p95, 6),
          "std": round(z_std, 6),
      },
  }
