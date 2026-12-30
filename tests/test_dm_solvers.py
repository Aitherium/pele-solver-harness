"""Analytical ground-truth unit tests for PELE v3 offline DarkMatter solvers."""

from __future__ import annotations

import asyncio
import json
import math
import os

import pytest

from solvers.dm_solvers import (
  DM_TOOL_EXECUTORS,
  DM_TOOL_NAMES,
  DM_TOOL_SCHEMAS,
  dm_check_voxel_clearance,
  dm_health_check,
  dm_solve_circuit,
  dm_solve_frame3d,
  dm_solve_thermal,
  dm_solve_truss,
  execute_dm_tool,
  execute_dm_tool_async,
  find_node_binary,
  get_dm_tool_schemas,
  is_dm_tool,
)

# ---------------------------------------------------------------------------
# 1. Runtime, Node 22 binary, and OpenAI Tool Schema Integrity
# ---------------------------------------------------------------------------


def test_node_binary_and_health():
  node_bin = find_node_binary()
  assert os.path.isfile(node_bin) and os.access(node_bin, os.X_OK)

  health = dm_health_check()
  assert health["ok"] is True
  assert health["nodeVersion"].startswith("v2")
  assert set(DM_TOOL_NAMES).issubset(set(health["solvers"]))


def test_openai_tool_schemas_valid_draft7_gemini_claude_safe():
  schemas = get_dm_tool_schemas()
  assert len(schemas) == len(DM_TOOL_NAMES) == 5
  names = [s["function"]["name"] for s in schemas]
  assert tuple(names) == DM_TOOL_NAMES
  assert set(DM_TOOL_EXECUTORS.keys()) == set(DM_TOOL_NAMES)

  # Ensure schemas are isolated copies
  schemas[0]["function"]["name"] = "mutated"
  assert DM_TOOL_SCHEMAS[0]["function"]["name"] == "dm_solve_truss"

  # Recursively verify no forbidden JSON-schema constructs (anyOf/oneOf/allOf/$ref)
  # and every object node declares explicit non-empty properties.
  def _check_node(obj, path="root"):
    if isinstance(obj, dict):
      for forbidden in ("anyOf", "oneOf", "allOf", "$ref"):
        assert forbidden not in obj, f"Forbidden key {forbidden} at {path}"
      if obj.get("type") == "object":
        assert "properties" in obj and len(obj["properties"]) > 0, (
            f"Empty object schema at {path}"
        )
      for k, v in obj.items():
        _check_node(v, f"{path}.{k}")
    elif isinstance(obj, list):
      for i, item in enumerate(obj):
        _check_node(item, f"{path}[{i}]")

  for s in DM_TOOL_SCHEMAS:
    assert s["type"] == "function"
    assert len(s["function"]["description"]) > 20
    _check_node(s["function"]["parameters"], s["function"]["name"])

  assert is_dm_tool("dm_solve_truss") is True
  assert is_dm_tool("nonexistent_tool") is False


# ---------------------------------------------------------------------------
# 2. Truss Solver (2D, 3D, Euler Buckling, Self-Weight)
# ---------------------------------------------------------------------------


def test_truss_2d_exact_forces_deflection_and_buckling():
  """Symmetrical 3-bar truss (span=8 m, height=3 m, sides=5 m) under 10 kN apex load."""
  E = 200e9
  A = 1e-3  # 10 cm^2
  inertia_i = 2e-7  # m^4
  P = 10_000.0

  res = dm_solve_truss(
      nodes=[
          {"id": "A", "x": 0.0, "y": 0.0, "fix": [1, 1]},
          {"id": "B", "x": 8.0, "y": 0.0, "fix": [0, 1]},
          {"id": "C", "x": 4.0, "y": 3.0, "fix": [0, 0]},
      ],
      members=[
          {"id": "AC", "a": "A", "b": "C", "area": A, "I": inertia_i, "material": "steel_a36"},
          {"id": "BC", "a": "B", "b": "C", "area": A, "I": inertia_i, "material": "steel_a36"},
          {"id": "AB", "a": "A", "b": "B", "area": A, "I": inertia_i, "material": "steel_a36"},
      ],
      loads=[{"node": "C", "fx": 0.0, "fy": -P}],
      include_self_weight=False,
  )

  assert res["ok"] is True
  assert res["dim"] == 2
  assert res["residual"] < 1e-6

  members = {m["id"]: m for m in res["members"]}
  expected_inclined = -(P / 2.0) / (3.0 / 5.0)  # -8333.3333 N
  expected_bottom = abs(expected_inclined) * (4.0 / 5.0)  # +6666.6667 N

  assert members["AC"]["axialForceN"] == pytest.approx(expected_inclined, rel=1e-6)
  assert members["BC"]["axialForceN"] == pytest.approx(expected_inclined, rel=1e-6)
  assert members["AB"]["axialForceN"] == pytest.approx(expected_bottom, rel=1e-6)

  # Euler critical buckling load P_cr = pi^2 * E * I / (K*L)^2 for L=5m, K=1
  expected_pcr = (math.pi ** 2) * E * inertia_i / (5.0 ** 2)
  assert members["AC"]["eulerCriticalN"] == pytest.approx(expected_pcr, rel=1e-6)
  assert members["AC"]["bucklingUtilization"] == pytest.approx(
      abs(expected_inclined) / expected_pcr, rel=1e-6
  )

  # Castigliano exact apex downward deflection:
  # delta_C = (2 * N_incl^2 * 5 + N_bot^2 * 8) / (E * A * P)
  expected_uy = -(
      2.0 * (expected_inclined ** 2) * 5.0 + (expected_bottom ** 2) * 8.0
  ) / (E * A * P)
  disp_c = next(d for d in res["displacements"] if d["node"] == "C")
  assert disp_c["ux"] == pytest.approx(expected_bottom * 4.0 / (E * A), rel=1e-5)
  assert disp_c["uy"] == pytest.approx(expected_uy, rel=1e-6)

  # Reactions sum to +P vertically
  total_ry = sum(r["force"][1] for r in res["reactions"])
  assert total_ry == pytest.approx(P, rel=1e-6)


def test_truss_3d_tripod_and_self_weight():
  """Symmetrical 3D tripod supporting -9000 N vertical load + self-weight check."""
  r = 1.0
  h = 2.0
  L = math.hypot(r, h)  # sqrt(5)
  P = 9000.0
  nodes = [
      {"id": "B1", "x": r, "y": 0.0, "z": 0.0, "fix": [1, 1, 1]},
      {"id": "B2", "x": -0.5 * r, "y": 0.0, "z": r * math.sqrt(3) / 2.0, "fix": [1, 1, 1]},
      {"id": "B3", "x": -0.5 * r, "y": 0.0, "z": -r * math.sqrt(3) / 2.0, "fix": [1, 1, 1]},
      {"id": "TOP", "x": 0.0, "y": h, "z": 0.0, "fix": [0, 0, 0]},
  ]
  members = [
      {"id": "L1", "a": "B1", "b": "TOP", "area": 1e-3, "material": "steel_a36"},
      {"id": "L2", "a": "B2", "b": "TOP", "area": 1e-3, "material": "steel_a36"},
      {"id": "L3", "a": "B3", "b": "TOP", "area": 1e-3, "material": "steel_a36"},
  ]
  loads = [{"node": "TOP", "fy": -P}]

  res = dm_solve_truss(nodes, members, loads, include_self_weight=False)
  assert res["ok"] is True
  assert res["dim"] == 3
  expected_leg = -(P / 3.0) * (L / h)
  for m in res["members"]:
    assert m["axialForceN"] == pytest.approx(expected_leg, rel=1e-6)

  res_sw = dm_solve_truss(nodes, members, loads, include_self_weight=True)
  assert res_sw["ok"] is True
  total_ry_sw = sum(rx["force"][1] for rx in res_sw["reactions"])
  expected_weight = res_sw["totalMassKg"] * 9.80665
  assert total_ry_sw == pytest.approx(P + expected_weight, rel=1e-6)


# ---------------------------------------------------------------------------
# 3. 3D Space Frame & 2D Euler-Bernoulli Frame Solver
# ---------------------------------------------------------------------------


def test_frame3d_cantilever_bending_and_torsion():
  """3D cantilever beam (L=4 m) under tip force P_y and tip torque T_x."""
  E = 200e9
  G = 79.3e9
  A = 2e-3
  Iz = 2e-5
  Iy = 1e-5
  J = 4e-5
  L = 4.0
  P = 10_000.0
  T = 2_000.0

  res = dm_solve_frame3d(
      nodes=[
          {"id": "ROOT", "x": 0.0, "y": 0.0, "z": 0.0, "fix": [1, 1, 1, 1, 1, 1]},
          {"id": "TIP", "x": L, "y": 0.0, "z": 0.0, "fix": [0, 0, 0, 0, 0, 0]},
      ],
      members=[
          {
              "id": "BEAM1",
              "a": "ROOT",
              "b": "TIP",
              "area": A,
              "Iz": Iz,
              "Iy": Iy,
              "J": J,
              "material": "steel_a36",
          }
      ],
      loads=[{"node": "TIP", "fy": -P, "mx": T}],
  )

  assert res["ok"] is True
  assert res["dim"] == 3
  tip = next(d for d in res["displacements"] if d["node"] == "TIP")
  assert tip["uy"] == pytest.approx(-(P * L ** 3) / (3.0 * E * Iz), rel=1e-6)
  assert tip["rz"] == pytest.approx(-(P * L ** 2) / (2.0 * E * Iz), rel=1e-6)
  assert tip["rx"] == pytest.approx((T * L) / (G * J), rel=1e-6)

  root_rx = next(r for r in res["reactions"] if r["node"] == "ROOT")
  assert root_rx["force"][1] == pytest.approx(P, rel=1e-6)
  assert root_rx["moment"][0] == pytest.approx(-T, rel=1e-6)
  assert root_rx["moment"][2] == pytest.approx(P * L, rel=1e-6)

  m = res["members"][0]
  assert m["momentZNm"] == pytest.approx(P * L, rel=1e-6)
  assert m["torsionNm"] == pytest.approx(T, rel=1e-6)


def test_frame3d_fixed_fixed_udl_and_sparse_cg_parity():
  """Fixed-fixed 3D beam (L=6 m, 2 elements with midspan node) under UDL w=-5000 N/m."""
  E = 200e9
  Iz = 5e-5
  L = 6.0
  w = -5000.0

  nodes = [
      {"id": "A", "x": 0.0, "y": 0.0, "z": 0.0, "fix": [1, 1, 1, 1, 1, 1]},
      {"id": "M", "x": L / 2.0, "y": 0.0, "z": 0.0, "fix": [0, 0, 0, 0, 0, 0]},
      {"id": "B", "x": L, "y": 0.0, "z": 0.0, "fix": [1, 1, 1, 1, 1, 1]},
  ]
  members = [
      {"id": "AM", "a": "A", "b": "M", "area": 4e-3, "Iz": Iz, "Iy": Iz, "J": 2 * Iz, "wLocalY": w, "material": "steel_a36"},
      {"id": "MB", "a": "M", "b": "B", "area": 4e-3, "Iz": Iz, "Iy": Iz, "J": 2 * Iz, "wLocalY": w, "material": "steel_a36"},
  ]

  res_dense = dm_solve_frame3d(nodes, members, solver="dense")
  res_cg = dm_solve_frame3d(nodes, members, solver="cg")
  assert res_dense["ok"] is True
  assert res_cg["ok"] is True
  assert res_cg["solverUsed"] == "sparse-cg"

  expected_mid_uy = (w * L ** 4) / (384.0 * E * Iz)
  expected_end_moment = abs(w) * L ** 2 / 12.0

  mid_dense = next(d for d in res_dense["displacements"] if d["node"] == "M")
  mid_cg = next(d for d in res_cg["displacements"] if d["node"] == "M")
  assert mid_dense["uy"] == pytest.approx(expected_mid_uy, rel=1e-6)
  assert mid_cg["uy"] == pytest.approx(expected_mid_uy, rel=1e-6)

  rx_a = next(r for r in res_dense["reactions"] if r["node"] == "A")
  assert rx_a["force"][1] == pytest.approx(abs(w) * L / 2.0, rel=1e-6)
  assert abs(rx_a["moment"][2]) == pytest.approx(expected_end_moment, rel=1e-6)


def test_frame2d_cantilever_udl():
  """2D Euler-Bernoulli cantilever beam under uniform downward load."""
  E = 200e9
  inertia_i = 1e-5
  L = 3.0
  w = -2000.0
  res = dm_solve_frame3d(
      nodes=[
          {"id": "N0", "x": 0.0, "y": 0.0, "fix": [1, 1, 1]},
          {"id": "N1", "x": L, "y": 0.0, "fix": [0, 0, 0]},
      ],
      members=[
          {"id": "B1", "a": "N0", "b": "N1", "area": 2e-3, "I": inertia_i, "wLocalY": w, "material": "steel_a36"}
      ],
      dim=2,
  )
  assert res["ok"] is True
  assert res["dim"] == 2
  tip = next(d for d in res["displacements"] if d["node"] == "N1")
  assert tip["uy"] == pytest.approx((w * L ** 4) / (8.0 * E * inertia_i), rel=1e-6)
  assert res["members"][0]["maxMomentNm"] == pytest.approx(abs(w) * L ** 2 / 2.0, rel=1e-6)


# ---------------------------------------------------------------------------
# 4. MNA Circuit Solver (DC, Diode, Transient RC, SPICE AC Bode Sweep)
# ---------------------------------------------------------------------------


def test_circuit_dc_divider_power_and_fault():
  """12 V -> R1(100) -> mid -> R2(200) || R3(200) -> 0; checks exact V, I, P, and overpower fault."""
  res = dm_solve_circuit(
      elements=[
          {"id": "V1", "type": "V", "nPos": "in", "nNeg": "0", "value": 12.0},
          {"id": "R1", "type": "R", "nPos": "in", "nNeg": "mid", "value": 100.0, "maxPowerW": 0.25},
          {"id": "R2", "type": "R", "nPos": "mid", "nNeg": "0", "value": 200.0},
          {"id": "R3", "type": "R", "nPos": "mid", "nNeg": "0", "value": 200.0},
      ],
      analysis="dc",
  )
  assert res["ok"] is True
  assert res["voltages"]["in"] == pytest.approx(12.0, rel=1e-9)
  assert res["voltages"]["mid"] == pytest.approx(6.0, rel=1e-9)
  assert res["elements"]["R1"]["currentA"] == pytest.approx(0.06, rel=1e-9)
  assert res["elements"]["R1"]["powerW"] == pytest.approx(0.36, rel=1e-9)
  assert res["totalDissipatedPowerW"] == pytest.approx(0.72, rel=1e-9)
  assert any(f["element"] == "R1" and f["kind"] == "overpower" for f in res["faults"])


def test_circuit_dc_diode():
  """5 V source -> 99 Ohm resistor -> diode (Vf=0.7V, rOn=1 Ohm) -> ground."""
  res = dm_solve_circuit(
      elements=[
          {"id": "V1", "type": "V", "nPos": "vcc", "nNeg": "gnd", "value": 5.0},
          {"id": "R1", "type": "R", "nPos": "vcc", "nNeg": "anode", "value": 99.0},
          {"id": "D1", "type": "D", "nPos": "anode", "nNeg": "gnd", "vf": 0.7, "rOn": 1.0},
      ],
      analysis="dc",
  )
  assert res["ok"] is True
  expected_i = (5.0 - 0.7) / (99.0 + 1.0)
  assert res["elements"]["D1"]["conducting"] is True
  assert res["elements"]["D1"]["currentA"] == pytest.approx(expected_i, rel=1e-6)
  assert res["voltages"]["anode"] == pytest.approx(0.7 + expected_i * 1.0, rel=1e-6)


def test_circuit_transient_rc_charging():
  """RC step response: V=10 V, R=1 kOhm, C=1 mF (tau=1 s), V_C(tau) = 10*(1 - e^-1)."""
  res = dm_solve_circuit(
      elements=[
          {"id": "V1", "type": "V", "nPos": "in", "nNeg": "0", "value": 10.0},
          {"id": "R1", "type": "R", "nPos": "in", "nNeg": "out", "value": 1000.0},
          {"id": "C1", "type": "C", "nPos": "out", "nNeg": "0", "value": 1e-3, "initialV": 0.0},
      ],
      analysis="transient",
      dt=0.001,
      steps=1000,
      sample_points=20,
  )
  assert res["ok"] is True
  expected_vc = 10.0 * (1.0 - math.exp(-1.0))
  assert res["voltages"]["out"] == pytest.approx(expected_vc, rel=2e-3)
  assert len(res["samples"]) >= 20


def test_circuit_spice_ac_lowpass_bode():
  """SPICE RC low-pass filter with f_c = 1000 Hz: -3.01 dB and -45 deg at 1000 Hz."""
  r_val = 1000.0
  fc = 1000.0
  c_val = 1.0 / (2.0 * math.pi * r_val * fc)
  netlist = f"""* 1 kHz RC Low-Pass Filter
V1 in 0 AC 1 0
R1 in out {r_val}
C1 out 0 {c_val:.12e}
.end
"""
  res = dm_solve_circuit(
      spice_netlist=netlist,
      analysis="ac",
      output_node="out",
      frequencies_hz=[10.0, 100.0, 1000.0, 10000.0],
  )
  assert res["ok"] is True
  pt_fc = next(p for p in res["points"] if abs(p["freqHz"] - 1000.0) < 1e-6)
  assert pt_fc["magnitude"] == pytest.approx(1.0 / math.sqrt(2.0), rel=1e-5)
  assert pt_fc["magnitudeDb"] == pytest.approx(-3.0103, abs=1e-3)
  assert pt_fc["phaseDeg"] == pytest.approx(-45.0, abs=1e-3)


# ---------------------------------------------------------------------------
# 5. Multi-Node Thermal Solver (Steady Conduction/Convection, Radiation, Transient)
# ---------------------------------------------------------------------------


def test_thermal_steady_conduction_convection():
  """Chip (100 W) -> R_th=0.5 K/W -> Heatsink (h*A = 2 W/K) -> Ambient 25 C."""
  res = dm_solve_thermal(
      ambient_c=25.0,
      nodes=[
          {"id": "chip", "heatGenW": 100.0},
          {"id": "heatsink", "convectionAreaM2": 0.1, "convectionH": 20.0},
      ],
      links=[{"a": "chip", "b": "heatsink", "resistanceKW": 0.5}],
      mode="steady",
  )
  assert res["ok"] is True
  assert res["temperatures"]["heatsink"] == pytest.approx(75.0, abs=1e-6)
  assert res["temperatures"]["chip"] == pytest.approx(125.0, abs=1e-6)
  assert res["linkHeatFlowsW"][0]["heatFlowAtoB_W"] == pytest.approx(100.0, abs=1e-6)


def test_thermal_steady_stefan_boltzmann_radiation():
  """Pure radiative equilibrium: Q = eps * sigma * A * (T^4 - T_amb^4)."""
  sigma = 5.670374419e-8
  eps = 0.9
  A = 1.0
  Q = 500.0
  t_amb_c = 25.0
  t_amb_k = t_amb_c + 273.15
  expected_t_c = ((t_amb_k ** 4 + Q / (eps * sigma * A)) ** 0.25) - 273.15

  res = dm_solve_thermal(
      ambient_c=t_amb_c,
      nodes=[
          {
              "id": "panel",
              "heatGenW": Q,
              "emissivity": eps,
              "radiationAreaM2": A,
              "convectionAreaM2": 0.0,
          }
      ],
      mode="steady",
  )
  assert res["ok"] is True
  assert res["temperatures"]["panel"] == pytest.approx(expected_t_c, abs=1e-4)


def test_thermal_transient_lumped_capacitance():
  """Single lumped body: C=500 J/K, G_conv=5 W/K (tau=100 s), Q=100 W, T0=T_amb=25 C."""
  res = dm_solve_thermal(
      ambient_c=25.0,
      nodes=[
          {
              "id": "block",
              "tempC": 25.0,
              "capacitanceJK": 500.0,
              "heatGenW": 100.0,
              "convectionAreaM2": 0.5,
              "convectionH": 10.0,
          }
      ],
      mode="both",
      duration_s=100.0,
      sample_points=20,
  )
  assert res["ok"] is True
  expected_t100 = 25.0 + 20.0 * (1.0 - math.exp(-1.0))
  assert res["temperatures"]["block"] == pytest.approx(expected_t100, rel=1e-3)
  assert res["steadyState"]["temperatures"]["block"] == pytest.approx(45.0, abs=1e-6)


# ---------------------------------------------------------------------------
# 6. 3D Voxel Clash & Clearance Checker
# ---------------------------------------------------------------------------


def test_voxel_clearance_boxes_clash_and_violation():
  # Case A: Overlapping boxes (overlap = 0.5 x 1 x 1 = 0.5 m^3)
  clash_res = dm_check_voxel_clearance(
      objects=[
          {"id": "box_a", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]},
          {"id": "box_b", "min": [0.5, 0.0, 0.0], "max": [1.5, 1.0, 1.0]},
      ],
      voxel_size=0.1,
  )
  assert clash_res["ok"] is True
  assert clash_res["hasClashes"] is True
  assert clash_res["clashCount"] == 1
  assert clash_res["clashes"][0]["overlapVolumeM3"] == pytest.approx(0.5, rel=0.15)
  assert clash_res["clashes"][0]["distanceM"] == 0.0

  # Case B: Separated boxes with 0.15 m gap vs 0.30 m required clearance
  viol_res = dm_check_voxel_clearance(
      objects=[
          {"id": "panel_a", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]},
          {"id": "panel_b", "min": [1.15, 0.0, 0.0], "max": [2.15, 1.0, 1.0]},
      ],
      voxel_size=0.1,
      min_clearance_m=0.30,
  )
  assert viol_res["ok"] is True
  assert viol_res["hasClashes"] is False
  assert viol_res["hasClearanceViolations"] is True
  assert viol_res["clearanceViolations"][0]["distanceM"] == pytest.approx(0.15, abs=1e-6)
  assert viol_res["clearanceViolations"][0]["deficitM"] == pytest.approx(0.15, abs=1e-6)

  # Case C: Adjacent touching boxes (flush face at x=1.0) -> NOT a hard clash
  touch_res = dm_check_voxel_clearance(
      objects=[
          {"id": "left", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]},
          {"id": "right", "min": [1.0, 0.0, 0.0], "max": [2.0, 1.0, 1.0]},
      ],
      voxel_size=0.1,
  )
  assert touch_res["ok"] is True
  assert touch_res["hasClashes"] is False
  assert touch_res["pairs"][0]["distanceM"] == pytest.approx(0.0, abs=1e-9)
  assert touch_res["pairs"][0]["overlapVolumeM3"] == pytest.approx(0.0, abs=1e-9)


def test_voxel_clearance_cylinders_pipes_and_obj():
  # Parallel pipes: centerlines 0.35 m apart, radius 0.10 m each -> exact gap = 0.15 m
  pipes_ok = dm_check_voxel_clearance(
      objects=[
          {"id": "cw_supply", "type": "cylinder", "start": [0, 0, 0], "end": [5, 0, 0], "radius": 0.10},
          {"id": "cw_return", "type": "cylinder", "start": [0, 0.35, 0], "end": [5, 0.35, 0], "radius": 0.10},
      ],
      voxel_size=0.05,
      min_clearance_m=0.10,
  )
  assert pipes_ok["ok"] is True
  assert pipes_ok["hasClashes"] is False
  assert pipes_ok["hasClearanceViolations"] is False
  assert pipes_ok["minClearanceFoundM"] == pytest.approx(0.15, abs=1e-6)

  # Crossing pipes at same Z -> hard clash
  pipes_clash = dm_check_voxel_clearance(
      objects=[
          {"id": "pipe_x", "type": "cylinder", "start": [0, 1, 0], "end": [2, 1, 0], "radius": 0.10},
          {"id": "pipe_y", "type": "cylinder", "start": [1, 0, 0], "end": [1, 2, 0], "radius": 0.10},
      ],
      voxel_size=0.05,
  )
  assert pipes_clash["ok"] is True
  assert pipes_clash["hasClashes"] is True

  # Inline OBJ cube clash check
  def _cube_obj(dx: float) -> str:
    return (
        f"v {dx} 0 0\nv {dx+1} 0 0\nv {dx+1} 1 0\nv {dx} 1 0\n"
        f"v {dx} 0 1\nv {dx+1} 0 1\nv {dx+1} 1 1\nv {dx} 1 1\n"
        "f 1 3 2\nf 1 4 3\nf 5 6 7\nf 5 7 8\n"
        "f 1 2 6\nf 1 6 5\nf 4 8 7\nf 4 7 3\n"
        "f 1 5 8\nf 1 8 4\nf 2 3 7\nf 2 7 6\n"
    )

  obj_res = dm_check_voxel_clearance(
      objects=[
          {"id": "mesh_a", "objText": _cube_obj(0.0)},
          {"id": "mesh_b", "objText": _cube_obj(0.4)},
      ],
      voxel_size=0.1,
  )
  assert obj_res["ok"] is True
  assert obj_res["hasClashes"] is True


# ---------------------------------------------------------------------------
# 7. OpenAI Tool Dispatcher (Sync & Async) and Error Resilience
# ---------------------------------------------------------------------------


def test_tool_dispatcher_sync_async_and_errors():
  args_json = json.dumps({
      "ambientC": 20.0,
      "nodes": [{"id": "n1", "heatGenW": 50.0, "convectionAreaM2": 1.0, "convectionH": 5.0}],
      "mode": "steady",
  })
  sync_res = execute_dm_tool("dm_solve_thermal", args_json)
  assert sync_res["ok"] is True
  assert sync_res["temperatures"]["n1"] == pytest.approx(30.0, abs=1e-6)

  async_res = asyncio.run(execute_dm_tool_async("dm_solve_thermal", args_json))
  assert async_res["ok"] is True
  assert async_res["temperatures"]["n1"] == pytest.approx(30.0, abs=1e-6)

  # Error handling: unknown tool, malformed JSON, unstable mechanism
  assert execute_dm_tool("unknown_tool", {})["ok"] is False
  assert execute_dm_tool("dm_solve_truss", "{not json")["ok"] is False
  unstable = execute_dm_tool(
      "dm_solve_truss",
      {
          "nodes": [
              {"id": "A", "x": 0, "y": 0, "fix": [0, 0]},
              {"id": "B", "x": 1, "y": 0, "fix": [0, 0]},
          ],
          "members": [{"id": "M1", "a": "A", "b": "B", "area": 1e-3}],
          "loads": [{"node": "B", "fy": -100}],
      },
  )
  assert unstable["ok"] is False
