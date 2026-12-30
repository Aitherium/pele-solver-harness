"""Offline deterministic engineering & physics solvers backed by DarkMatter ESM + Node 22.

Runs 100% locally inside the PLE serve container (`/opt/harness/node/bin/node`) with
zero external dependencies and zero network egress.

Exposes:
  - OpenAI function-tool schemas: `DM_TOOL_SCHEMAS`, `get_dm_tool_schemas()`
  - Tool dispatcher (sync & async): `is_dm_tool()`, `execute_dm_tool()`, `execute_dm_tool_async()`
  - Direct Python functions:
      * `dm_solve_truss`
      * `dm_solve_frame3d`
      * `dm_solve_circuit`
      * `dm_solve_thermal`
      * `dm_check_voxel_clearance`
      * `dm_health_check`
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

SOLVERS_DIR = Path(__file__).resolve().parent
DM_CLI_PATH = SOLVERS_DIR / "dm_cli.mjs"

DM_TOOL_NAMES: tuple[str, ...] = (
    "dm_solve_truss",
    "dm_solve_frame3d",
    "dm_solve_circuit",
    "dm_solve_thermal",
    "dm_check_voxel_clearance",
)

_DEFAULT_TIMEOUT_S = 30.0


def find_node_binary(node_bin: str | None = None) -> str:
  """Locate Node 22 (preferring PLE container `/opt/harness/node/bin/node`)."""
  candidates: list[str] = []
  if node_bin:
    candidates.append(node_bin)
  env_bin = os.environ.get("DM_NODE_BIN")
  if env_bin:
    candidates.append(env_bin)
  candidates.extend([
      "/opt/harness/node/bin/node",
      "/opt/harness/node",
      "/opt/node-22/bin/node",
  ])
  which_node = shutil.which("node")
  if which_node:
    candidates.append(which_node)

  for cand in candidates:
    if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
      return cand

  raise FileNotFoundError(
      "Node.js binary not found. Checked DM_NODE_BIN, /opt/harness/node/bin/node, "
      "/opt/node-22/bin/node, and PATH."
  )


def _decode_cli_output(stdout: str, stderr: str, returncode: int) -> dict[str, Any]:
  text = (stdout or "").strip()
  if text:
    try:
      data = json.loads(text)
      if isinstance(data, dict):
        return data
      return {"ok": True, "result": data}
    except json.JSONDecodeError as exc:
      return {
          "ok": False,
          "error": "invalid_json_output",
          "detail": str(exc),
          "returncode": returncode,
          "stdout": text[:1000],
          "stderr": (stderr or "")[:1000],
      }
  return {
      "ok": False,
      "error": "empty_solver_output",
      "returncode": returncode,
      "stderr": (stderr or "")[:1000],
  }


def run_dm_solver(
    solver: str,
    payload: dict[str, Any],
    *,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Invoke `dm_cli.mjs` synchronously with a JSON payload and return parsed JSON."""
  node_path = find_node_binary(node_bin)
  request_bytes = json.dumps({"solver": solver, "payload": payload}).encode("utf-8")
  try:
    proc = subprocess.run(
        [node_path, str(DM_CLI_PATH)],
        input=request_bytes,
        capture_output=True,
        timeout=timeout_s,
        check=False,
    )
  except subprocess.TimeoutExpired:
    return {
        "ok": False,
        "error": "solver_timeout",
        "solver": solver,
        "timeout_s": timeout_s,
    }
  except OSError as exc:
    return {
        "ok": False,
        "error": "solver_exec_error",
        "solver": solver,
        "detail": str(exc),
    }

  return _decode_cli_output(
      proc.stdout.decode("utf-8", errors="replace"),
      proc.stderr.decode("utf-8", errors="replace"),
      proc.returncode,
  )


async def run_dm_solver_async(
    solver: str,
    payload: dict[str, Any],
    *,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Invoke `dm_cli.mjs` asynchronously without blocking the asyncio event loop."""
  node_path = find_node_binary(node_bin)
  request_bytes = json.dumps({"solver": solver, "payload": payload}).encode("utf-8")
  try:
    proc = await asyncio.create_subprocess_exec(
        node_path,
        str(DM_CLI_PATH),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
  except OSError as exc:
    return {
        "ok": False,
        "error": "solver_exec_error",
        "solver": solver,
        "detail": str(exc),
    }

  try:
    stdout_b, stderr_b = await asyncio.wait_for(
        proc.communicate(request_bytes),
        timeout=timeout_s,
    )
  except TimeoutError:
    proc.kill()
    await proc.wait()
    return {
        "ok": False,
        "error": "solver_timeout",
        "solver": solver,
        "timeout_s": timeout_s,
    }

  return _decode_cli_output(
      stdout_b.decode("utf-8", errors="replace"),
      stderr_b.decode("utf-8", errors="replace"),
      proc.returncode or 0,
  )


# ---------------------------------------------------------------------------
# Direct Typed Python Wrappers
# ---------------------------------------------------------------------------


def dm_health_check(
    *, timeout_s: float = 10.0, node_bin: str | None = None
) -> dict[str, Any]:
  """Verify Node binary and DarkMatter ESM solver availability."""
  return run_dm_solver("health", {}, timeout_s=timeout_s, node_bin=node_bin)


def dm_solve_truss(
    nodes: list[dict[str, Any]],
    members: list[dict[str, Any]],
    loads: list[dict[str, Any]] | None = None,
    *,
    include_self_weight: bool = False,
    gravity: float = 9.80665,
    dim: int | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Solve a 2D or 3D pin-jointed truss via Direct Stiffness Method."""
  payload: dict[str, Any] = {
      "nodes": nodes,
      "members": members,
      "loads": loads or [],
      "includeSelfWeight": include_self_weight,
      "gravity": gravity,
  }
  if dim is not None:
    payload["dim"] = dim
  return run_dm_solver(
      "dm_solve_truss", payload, timeout_s=timeout_s, node_bin=node_bin
  )


def dm_solve_frame3d(
    nodes: list[dict[str, Any]],
    members: list[dict[str, Any]],
    loads: list[dict[str, Any]] | None = None,
    *,
    include_self_weight: bool = False,
    gravity: float = 9.80665,
    dim: int = 3,
    solver: str = "auto",
    cg_tol: float = 1e-10,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Solve a 3D 6-DOF Euler-Bernoulli space frame (or 2D frame with dim=2)."""
  payload: dict[str, Any] = {
      "nodes": nodes,
      "members": members,
      "loads": loads or [],
      "includeSelfWeight": include_self_weight,
      "gravity": gravity,
      "dim": dim,
      "solver": solver,
      "cgTol": cg_tol,
  }
  return run_dm_solver(
      "dm_solve_frame3d", payload, timeout_s=timeout_s, node_bin=node_bin
  )


def dm_solve_circuit(
    elements: list[dict[str, Any]] | None = None,
    *,
    spice_netlist: str | None = None,
    analysis: str = "dc",
    dt: float | None = None,
    steps: int | None = None,
    duration_s: float | None = None,
    sample_points: int = 50,
    source_id: str | None = None,
    output_node: str | None = None,
    f_start_hz: float = 1.0,
    f_stop_hz: float = 1e6,
    points: int = 61,
    frequencies_hz: list[float] | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Solve a DC, transient, or AC phasor/Bode circuit using MNA."""
  payload: dict[str, Any] = {
      "analysis": analysis,
      "samplePoints": sample_points,
      "fStartHz": f_start_hz,
      "fStopHz": f_stop_hz,
      "points": points,
  }
  if elements is not None:
    payload["elements"] = elements
  if spice_netlist is not None:
    payload["spiceNetlist"] = spice_netlist
  if dt is not None:
    payload["dt"] = dt
  if steps is not None:
    payload["steps"] = steps
  if duration_s is not None:
    payload["durationS"] = duration_s
  if source_id is not None:
    payload["sourceId"] = source_id
  if output_node is not None:
    payload["outputNode"] = output_node
  if frequencies_hz is not None:
    payload["frequenciesHz"] = frequencies_hz
  return run_dm_solver(
      "dm_solve_circuit", payload, timeout_s=timeout_s, node_bin=node_bin
  )


def dm_solve_thermal(
    nodes: list[dict[str, Any]],
    links: list[dict[str, Any]] | None = None,
    *,
    ambient_c: float = 25.0,
    mode: str = "steady",
    duration_s: float | None = None,
    dt: float | None = None,
    steps: int | None = None,
    max_sub_dt: float = 0.05,
    sample_points: int = 50,
    max_iters: int = 32,
    tol_c: float = 1e-7,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Solve a multi-node conduction/convection/radiation thermal network."""
  payload: dict[str, Any] = {
      "ambientC": ambient_c,
      "nodes": nodes,
      "links": links or [],
      "mode": mode,
      "maxSubDt": max_sub_dt,
      "samplePoints": sample_points,
      "maxIters": max_iters,
      "tolC": tol_c,
  }
  if duration_s is not None:
    payload["durationS"] = duration_s
  if dt is not None:
    payload["dt"] = dt
  if steps is not None:
    payload["steps"] = steps
  return run_dm_solver(
      "dm_solve_thermal", payload, timeout_s=timeout_s, node_bin=node_bin
  )


def dm_check_voxel_clearance(
    objects: list[dict[str, Any]],
    *,
    voxel_size: float | None = None,
    max_axis: int = 32,
    min_clearance_m: float = 0.0,
    solid: bool = True,
    check_support_collapse: bool = False,
    blast: dict[str, Any] | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Check 3D spatial clashes and minimum clearances across boxes, cylinders, and meshes."""
  payload: dict[str, Any] = {
      "objects": objects,
      "maxAxis": max_axis,
      "minClearanceM": min_clearance_m,
      "solid": solid,
      "checkSupportCollapse": check_support_collapse,
  }
  if voxel_size is not None:
    payload["voxelSize"] = voxel_size
  if blast is not None:
    payload["blast"] = blast
  return run_dm_solver(
      "dm_check_voxel_clearance",
      payload,
      timeout_s=timeout_s,
      node_bin=node_bin,
  )


# ---------------------------------------------------------------------------
# OpenAI Function-Tool Schemas (strict Draft-7 compatible with Gemini & Claude)
# ---------------------------------------------------------------------------

_MATERIAL_PROPS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Optional custom material overrides in SI units.",
    "properties": {
        "E": {"type": "number", "description": "Young's modulus (Pa)."},
        "G": {"type": "number", "description": "Shear modulus (Pa)."},
        "nu": {"type": "number", "description": "Poisson's ratio."},
        "rho": {"type": "number", "description": "Density (kg/m^3)."},
        "yieldTension": {"type": "number", "description": "Tensile yield strength (Pa)."},
        "yieldCompression": {"type": "number", "description": "Compressive yield strength (Pa)."},
    },
}

DM_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "dm_solve_truss",
            "description": (
                "Deterministic 2D/3D pin-jointed truss Direct Stiffness Method (DSM) FEA solver (SI units: m, N, Pa, kg). "
                "Computes exact nodal displacements, support reactions, axial member forces (+tension / -compression), "
                "axial stress, Euler critical buckling load, utilization ratios, and Factors of Safety. "
                "Built-in materials: steel_a36, steel_a992, aluminum_6061, concrete_c30, timber_df, titanium_ti64."
            ),
            "parameters": {
                "type": "object",
                "required": ["nodes", "members"],
                "properties": {
                    "nodes": {
                        "type": "array",
                        "description": "Truss joints with coordinates (m) and DOF restraints (1=fixed, 0=free).",
                        "items": {
                            "type": "object",
                            "required": ["id", "x", "y"],
                            "properties": {
                                "id": {"type": "string", "description": "Unique node identifier."},
                                "x": {"type": "number", "description": "X coordinate (m)."},
                                "y": {"type": "number", "description": "Y coordinate (m)."},
                                "z": {"type": "number", "description": "Z coordinate (m, omit or 0 for 2D)."},
                                "fix": {
                                    "type": "array",
                                    "description": "Fixed DOF flags [fx, fy] for 2D or [fx, fy, fz] for 3D (1=fixed, 0=free).",
                                    "items": {"type": "integer"},
                                },
                            },
                        },
                    },
                    "members": {
                        "type": "array",
                        "description": "Pin-jointed bar elements connecting node a to node b.",
                        "items": {
                            "type": "object",
                            "required": ["a", "b", "area"],
                            "properties": {
                                "id": {"type": "string", "description": "Member identifier."},
                                "a": {"type": "string", "description": "Start node id."},
                                "b": {"type": "string", "description": "End node id."},
                                "area": {"type": "number", "description": "Cross-sectional area (m^2)."},
                                "I": {"type": "number", "description": "Minimum second moment of area (m^4) for Euler buckling."},
                                "kEff": {"type": "number", "description": "Effective buckling length factor K (default 1.0)."},
                                "material": {
                                    "type": "string",
                                    "description": "Material preset: steel_a36, steel_a992, aluminum_6061, concrete_c30, timber_df, titanium_ti64.",
                                },
                                "materialProps": _MATERIAL_PROPS_SCHEMA,
                            },
                        },
                    },
                    "loads": {
                        "type": "array",
                        "description": "External nodal point loads in Newtons.",
                        "items": {
                            "type": "object",
                            "required": ["node"],
                            "properties": {
                                "node": {"type": "string", "description": "Loaded node id."},
                                "fx": {"type": "number", "description": "Force in +X (N)."},
                                "fy": {"type": "number", "description": "Force in +Y (N)."},
                                "fz": {"type": "number", "description": "Force in +Z (N)."},
                            },
                        },
                    },
                    "dim": {
                        "type": "integer",
                        "enum": [2, 3],
                        "description": "Spatial dimension (2 or 3; auto-detected from z coordinates if omitted).",
                    },
                    "includeSelfWeight": {
                        "type": "boolean",
                        "description": "If true, apply member self-weight rho*A*L*g downward along -Y (default false).",
                    },
                    "gravity": {
                        "type": "number",
                        "description": "Gravitational acceleration in m/s^2 (default 9.80665).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dm_solve_frame3d",
            "description": (
                "Deterministic 3D Euler-Bernoulli space frame (6 DOF/node: ux,uy,uz,rx,ry,rz) and 2D frame (dim=2: ux,uy,rz) "
                "Direct Stiffness FEA solver with automatic dense LU / sparse CSR PCG selection (SI units: m, N, N*m, Pa). "
                "Computes nodal displacements/rotations, support reactions, member axial/shear/torsion/bending moments, "
                "von Mises stress, utilization, and FoS. For simply-supported beams under distributed load wLocalY, include a "
                "midspan node to capture midspan bending moment and deflection."
            ),
            "parameters": {
                "type": "object",
                "required": ["nodes", "members"],
                "properties": {
                    "nodes": {
                        "type": "array",
                        "description": "Frame joints with coordinates (m) and DOF restraints.",
                        "items": {
                            "type": "object",
                            "required": ["id", "x", "y"],
                            "properties": {
                                "id": {"type": "string", "description": "Unique node identifier."},
                                "x": {"type": "number", "description": "X coordinate (m)."},
                                "y": {"type": "number", "description": "Y coordinate (m)."},
                                "z": {"type": "number", "description": "Z coordinate (m, default 0)."},
                                "fix": {
                                    "type": "array",
                                    "description": "Fixed DOF flags: [ux,uy,uz,rx,ry,rz] for 3D or [ux,uy,rz] for dim=2 (1=fixed, 0=free).",
                                    "items": {"type": "integer"},
                                },
                            },
                        },
                    },
                    "members": {
                        "type": "array",
                        "description": "Euler-Bernoulli beam/column elements.",
                        "items": {
                            "type": "object",
                            "required": ["a", "b"],
                            "properties": {
                                "id": {"type": "string", "description": "Member identifier."},
                                "a": {"type": "string", "description": "Start node id."},
                                "b": {"type": "string", "description": "End node id."},
                                "area": {"type": "number", "description": "Cross-sectional area A (m^2)."},
                                "I": {"type": "number", "description": "Second moment of area I (m^4) if Iy==Iz."},
                                "Iy": {"type": "number", "description": "Second moment of area about local y axis (m^4, x-z bending)."},
                                "Iz": {"type": "number", "description": "Second moment of area about local z axis (m^4, x-y bending)."},
                                "J": {"type": "number", "description": "Torsional constant J (m^4, defaults to Iy+Iz)."},
                                "rollDeg": {"type": "number", "description": "Section roll angle about member axis (degrees)."},
                                "sectionHalfHeight": {"type": "number", "description": "Extreme fiber distance cy (m) for bending stress."},
                                "sectionHalfWidth": {"type": "number", "description": "Extreme fiber distance cz (m) for weak-axis bending."},
                                "wLocalX": {"type": "number", "description": "Uniform axial distributed load (N/m)."},
                                "wLocalY": {"type": "number", "description": "Uniform transverse load along local +y (N/m, negative = downward)."},
                                "wLocalZ": {"type": "number", "description": "Uniform lateral load along local +z (N/m)."},
                                "material": {"type": "string", "description": "Material preset (steel_a36, steel_a992, aluminum_6061, concrete_c30, timber_df, titanium_ti64)."},
                                "materialProps": _MATERIAL_PROPS_SCHEMA,
                            },
                        },
                    },
                    "loads": {
                        "type": "array",
                        "description": "External nodal forces (N) and moments (N*m).",
                        "items": {
                            "type": "object",
                            "required": ["node"],
                            "properties": {
                                "node": {"type": "string", "description": "Loaded node id."},
                                "fx": {"type": "number", "description": "Force X (N)."},
                                "fy": {"type": "number", "description": "Force Y (N)."},
                                "fz": {"type": "number", "description": "Force Z (N)."},
                                "mx": {"type": "number", "description": "Moment about X (N*m)."},
                                "my": {"type": "number", "description": "Moment about Y (N*m)."},
                                "mz": {"type": "number", "description": "Moment about Z (N*m)."},
                            },
                        },
                    },
                    "dim": {
                        "type": "integer",
                        "enum": [2, 3],
                        "description": "3 for 6-DOF 3D space frame (default), 2 for 3-DOF 2D planar frame.",
                    },
                    "includeSelfWeight": {
                        "type": "boolean",
                        "description": "Include member self-weight along -Y (default false).",
                    },
                    "solver": {
                        "type": "string",
                        "enum": ["auto", "dense", "cg"],
                        "description": "Linear solver selection (default 'auto').",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dm_solve_circuit",
            "description": (
                "Deterministic Modified Nodal Analysis (MNA) electrical circuit solver supporting DC operating point, "
                "Backward-Euler transient simulation (R, C, L, V, I, piecewise-linear diodes), and complex phasor AC "
                "frequency sweep (Bode magnitude dB, phase deg, 3dB cutoff, or single-frequency 50/60 Hz phasor analysis). "
                "Accepts structured JSON 'elements' OR a standard SPICE '.cir' netlist string. Reference ground node is '0' (or 'gnd')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "analysis": {
                        "type": "string",
                        "enum": ["dc", "transient", "ac"],
                        "description": "Analysis type: 'dc' (default), 'transient', or 'ac' (complex phasor / Bode sweep).",
                    },
                    "elements": {
                        "type": "array",
                        "description": "Circuit elements list (use this OR spiceNetlist).",
                        "items": {
                            "type": "object",
                            "required": ["id", "type", "nPos", "nNeg"],
                            "properties": {
                                "id": {"type": "string", "description": "Unique element name (e.g. R1, V1, C1, L1, D1)."},
                                "type": {"type": "string", "enum": ["R", "V", "I", "C", "L", "D"], "description": "Element type."},
                                "nPos": {"type": "string", "description": "Positive/anode node name ('0' for ground)."},
                                "nNeg": {"type": "string", "description": "Negative/cathode node name ('0' for ground)."},
                                "value": {"type": "number", "description": "Value in SI units: Ohms (R), Volts (V), Amps (I), Farads (C), Henrys (L)."},
                                "initialV": {"type": "number", "description": "Initial capacitor voltage (V) for transient analysis."},
                                "initialI": {"type": "number", "description": "Initial inductor current (A) for transient analysis."},
                                "vf": {"type": "number", "description": "Diode forward voltage drop (V, default 0.7)."},
                                "rOn": {"type": "number", "description": "Diode forward on-resistance (Ohms, default 1.0)."},
                                "maxPowerW": {"type": "number", "description": "Optional power rating limit (W) for fault flagging."},
                                "maxCurrentA": {"type": "number", "description": "Optional current rating limit (A) for V sources."},
                                "acMag": {"type": "number", "description": "AC excitation magnitude for 'ac' analysis."},
                                "acPhaseDeg": {"type": "number", "description": "AC excitation phase in degrees (default 0)."},
                            },
                        },
                    },
                    "spiceNetlist": {
                        "type": "string",
                        "description": "Optional SPICE .cir netlist string (supports R, V, I, C, L, D, .param, .model, SI suffixes).",
                    },
                    "dt": {"type": "number", "description": "Transient time step (s)."},
                    "steps": {"type": "integer", "description": "Number of transient steps (max 200000)."},
                    "durationS": {"type": "number", "description": "Total transient duration (s)."},
                    "samplePoints": {"type": "integer", "description": "Number of waveform sample points returned (default 50)."},
                    "sourceId": {"type": "string", "description": "Excitation source id for 'ac' analysis."},
                    "outputNode": {"type": "string", "description": "Measured output node name for 'ac' analysis."},
                    "fStartHz": {"type": "number", "description": "AC sweep start frequency (Hz, default 1)."},
                    "fStopHz": {"type": "number", "description": "AC sweep stop frequency (Hz, default 1e6)."},
                    "points": {"type": "integer", "description": "Log-spaced AC sweep point count (default 61)."},
                    "frequenciesHz": {
                        "type": "array",
                        "description": "Explicit list of frequencies in Hz for 'ac' analysis (e.g. [60] for 60 Hz phasors).",
                        "items": {"type": "number"},
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dm_solve_thermal",
            "description": (
                "Deterministic multi-node thermal network solver (SI units: degC, W, J/K, W/K, K/W, m^2). "
                "Models conductive links (G = 1/R_th = k*A/L), ambient convection (h*A*(T_amb - T)), "
                "Stefan-Boltzmann radiation (eps*sigma*A*(T_amb^4 - T^4)), internal heat generation, and fixed-T reservoirs. "
                "Supports exact Newton-linearized steady-state equilibrium and adaptive substepped RK2 transient simulation."
            ),
            "parameters": {
                "type": "object",
                "required": ["nodes"],
                "properties": {
                    "ambientC": {"type": "number", "description": "Ambient environment temperature in degC (default 25.0)."},
                    "mode": {
                        "type": "string",
                        "enum": ["steady", "transient", "both"],
                        "description": "Solve mode: 'steady' (default), 'transient', or 'both'.",
                    },
                    "nodes": {
                        "type": "array",
                        "description": "Thermal nodes in the network.",
                        "items": {
                            "type": "object",
                            "required": ["id"],
                            "properties": {
                                "id": {"type": "string", "description": "Unique node id."},
                                "tempC": {"type": "number", "description": "Initial or fixed temperature (degC, defaults to ambientC)."},
                                "capacitanceJK": {"type": "number", "description": "Thermal mass m*c_p (J/K) for transient analysis."},
                                "heatGenW": {"type": "number", "description": "Internal heat source power (W)."},
                                "convectionAreaM2": {"type": "number", "description": "Exposed convection surface area (m^2)."},
                                "convectionH": {"type": "number", "description": "Convection coefficient h (W/(m^2*K))."},
                                "airVelocityMs": {"type": "number", "description": "Optional air speed (m/s) to auto-estimate convectionH."},
                                "emissivity": {"type": "number", "description": "Surface radiative emissivity in [0, 1]."},
                                "radiationAreaM2": {"type": "number", "description": "Radiating surface area (m^2, defaults to convectionAreaM2)."},
                                "fixed": {"type": "boolean", "description": "If true, hold node at fixed Dirichlet tempC."},
                            },
                        },
                    },
                    "links": {
                        "type": "array",
                        "description": "Conductive thermal links between node pairs.",
                        "items": {
                            "type": "object",
                            "required": ["a", "b"],
                            "properties": {
                                "a": {"type": "string", "description": "First node id."},
                                "b": {"type": "string", "description": "Second node id."},
                                "conductanceWK": {"type": "number", "description": "Thermal conductance G (W/K)."},
                                "resistanceKW": {"type": "number", "description": "Thermal resistance R_th (K/W)."},
                                "k": {"type": "number", "description": "Thermal conductivity (W/(m*K)), used with area and length."},
                                "area": {"type": "number", "description": "Cross-sectional area (m^2), used with k and length."},
                                "length": {"type": "number", "description": "Conduction path length (m), used with k and area."},
                            },
                        },
                    },
                    "durationS": {"type": "number", "description": "Transient simulation duration (s)."},
                    "dt": {"type": "number", "description": "Transient step size (s), used with steps if durationS omitted."},
                    "steps": {"type": "integer", "description": "Number of transient steps if durationS omitted."},
                    "maxSubDt": {"type": "number", "description": "Maximum RK2 substep size (s, default 0.05)."},
                    "samplePoints": {"type": "integer", "description": "Number of history snapshots returned (default 50)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dm_check_voxel_clearance",
            "description": (
                "Deterministic 3D spatial clash detection and minimum clearance verification tool (SI units: meters). "
                "Supports axis-aligned boxes (min/max or center/size), cylindrical pipes/conduits (start/end/radius), "
                "triangle meshes (positions/indices), and inline OBJ or ASCII STL geometry. "
                "Detects hard clashes (voxel overlap + exact analytical overlap for boxes/cylinders) and clearance "
                "violations against minClearanceM, returning clash volumes, coordinates, and pairwise distances."
            ),
            "parameters": {
                "type": "object",
                "required": ["objects"],
                "properties": {
                    "objects": {
                        "type": "array",
                        "description": "3D solid components to check for clashes and clearances.",
                        "items": {
                            "type": "object",
                            "required": ["id"],
                            "properties": {
                                "id": {"type": "string", "description": "Component identifier (e.g. pipe_cw_supply, beam_b1, panel_mdp)."},
                                "type": {
                                    "type": "string",
                                    "enum": ["box", "cylinder", "mesh"],
                                    "description": "Geometry primitive type (auto-inferred from fields if omitted).",
                                },
                                "min": {
                                    "type": "array",
                                    "description": "Box minimum corner [x, y, z] in meters.",
                                    "items": {"type": "number"},
                                },
                                "max": {
                                    "type": "array",
                                    "description": "Box maximum corner [x, y, z] in meters.",
                                    "items": {"type": "number"},
                                },
                                "center": {
                                    "type": "array",
                                    "description": "Box center [x, y, z] in meters (alternative to min/max).",
                                    "items": {"type": "number"},
                                },
                                "size": {
                                    "type": "array",
                                    "description": "Box full dimensions [sx, sy, sz] in meters (used with center).",
                                    "items": {"type": "number"},
                                },
                                "start": {
                                    "type": "array",
                                    "description": "Cylinder/pipe start centerline point [x, y, z] in meters.",
                                    "items": {"type": "number"},
                                },
                                "end": {
                                    "type": "array",
                                    "description": "Cylinder/pipe end centerline point [x, y, z] in meters.",
                                    "items": {"type": "number"},
                                },
                                "radius": {"type": "number", "description": "Cylinder/pipe outer radius in meters."},
                                "positions": {
                                    "type": "array",
                                    "description": "Flat triangle mesh vertex coordinates [x0,y0,z0,x1,y1,z1,...] in meters.",
                                    "items": {"type": "number"},
                                },
                                "indices": {
                                    "type": "array",
                                    "description": "Optional flat triangle index buffer [i0,i1,i2,...].",
                                    "items": {"type": "integer"},
                                },
                                "objText": {"type": "string", "description": "Optional inline Wavefront OBJ mesh text."},
                                "stlText": {"type": "string", "description": "Optional inline ASCII STL mesh text."},
                            },
                        },
                    },
                    "voxelSize": {"type": "number", "description": "Uniform cubic voxel edge length in meters (auto-sized from maxAxis if omitted)."},
                    "maxAxis": {"type": "integer", "description": "Auto voxel grid resolution along longest scene axis (4..96, default 32)."},
                    "minClearanceM": {"type": "number", "description": "Minimum required surface-to-surface clearance in meters (default 0.0)."},
                    "solid": {"type": "boolean", "description": "Fill interior of closed meshes when voxelizing (default true)."},
                    "checkSupportCollapse": {
                        "type": "boolean",
                        "description": "If true, run 6-neighbor BFS support-connectivity check from lowest layer.",
                    },
                },
            },
        },
    },
]


def get_dm_tool_schemas() -> list[dict[str, Any]]:
  """Return a fresh deep copy of all DarkMatter OpenAI function-tool schemas."""
  return copy.deepcopy(DM_TOOL_SCHEMAS)


def is_dm_tool(name: str) -> bool:
  """Return True if `name` is handled by the DarkMatter solver dispatcher."""
  return name in DM_TOOL_NAMES


def _parse_arguments(arguments: dict[str, Any] | str) -> dict[str, Any]:
  if isinstance(arguments, str):
    parsed = json.loads(arguments)
    if not isinstance(parsed, dict):
      raise TypeError("Tool arguments JSON must decode to an object.")
    return parsed
  if isinstance(arguments, dict):
    return arguments
  raise TypeError(f"Unsupported arguments type: {type(arguments).__name__}")


def execute_dm_tool(
    name: str,
    arguments: dict[str, Any] | str,
    *,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Execute a named DarkMatter solver tool synchronously."""
  if not is_dm_tool(name):
    return {"ok": False, "error": f"unknown_dm_tool:{name}"}
  try:
    payload = _parse_arguments(arguments)
  except (ValueError, TypeError, json.JSONDecodeError) as exc:
    return {"ok": False, "error": "invalid_tool_arguments", "detail": str(exc)}
  return run_dm_solver(name, payload, timeout_s=timeout_s, node_bin=node_bin)


async def execute_dm_tool_async(
    name: str,
    arguments: dict[str, Any] | str,
    *,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    node_bin: str | None = None,
) -> dict[str, Any]:
  """Execute a named DarkMatter solver tool asynchronously."""
  if not is_dm_tool(name):
    return {"ok": False, "error": f"unknown_dm_tool:{name}"}
  try:
    payload = _parse_arguments(arguments)
  except (ValueError, TypeError, json.JSONDecodeError) as exc:
    return {"ok": False, "error": "invalid_tool_arguments", "detail": str(exc)}
  return await run_dm_solver_async(
      name, payload, timeout_s=timeout_s, node_bin=node_bin
  )


DM_TOOL_EXECUTORS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    name: (lambda args, _n=name: execute_dm_tool(_n, args))
    for name in DM_TOOL_NAMES
}
