"""Harbor container CAD/FEM/GIS/Office tool orchestration + analytical fallbacks.

Detects and drives native engineering tools inside task containers via
`session.exec` / `freecad_mcp` (`freecadcmd`, `ccx`, `gmsh`, `gdalinfo`,
`ogrinfo`, `proj`, `cs2cs`, `tesseract`, `pdftoppm`, `soffice`), and provides
genuine NumPy/SciPy sparse FEM and geodesy/DEM/hydraulic/acoustic fallbacks
when binaries are absent.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import math
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
from typing import Any, Sequence
import weakref

import cad_adapters

_TOOLCHAIN_CACHE: weakref.WeakKeyDictionary[Any, dict[str, Any]] = (
    weakref.WeakKeyDictionary()
)

_BINARIES = (
    "freecadcmd",
    "FreeCADCmd",
    "ccx",
    "gmsh",
    "gdalinfo",
    "gdal_translate",
    "ogr2ogr",
    "ogrinfo",
    "proj",
    "cs2cs",
    "tesseract",
    "pdftoppm",
    "soffice",
    "libreoffice",
    "qpdf",
)

_PY_PKGS = (
    "ifcopenshell",
    "ezdxf",
    "fitz",
    "pdfplumber",
    "pypdf",
    "trimesh",
    "shapely",
    "CoolProp",
    "openpyxl",
    "docx",
    "formulas",
    "pycel",
    "scipy",
    "numpy",
    "pandas",
)


def _probe_local_toolchain() -> dict[str, Any]:
  bins = {b: bool(shutil.which(b)) for b in _BINARIES}
  pkgs = {p: (importlib.util.find_spec(p) is not None) for p in _PY_PKGS}
  return {
      "scope": "local",
      "binaries": bins,
      "python_packages": pkgs,
      "mcp_servers": [],
      "has_freecad": bins["freecadcmd"] or bins["FreeCADCmd"],
      "has_fem": bins["ccx"] and bins["gmsh"],
      "has_ccx": bins["ccx"],
      "has_gmsh": bins["gmsh"],
      "has_gdal": bins["gdalinfo"] or bins["ogr2ogr"] or bins["ogrinfo"],
      "has_proj": bins["proj"] or bins["cs2cs"],
      "has_ocr": bins["tesseract"] and bins["pdftoppm"],
      "has_libreoffice": bins["soffice"] or bins["libreoffice"],
      "has_freecad_mcp": False,
  }


async def probe_container_toolchain(
    session: Any | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
  """Probes Harbor task container binaries, Python CAD/FEM packages, and MCPs in 1 exec."""
  if session is None:
    return _probe_local_toolchain()

  if not force and session in _TOOLCHAIN_CACHE:
    return _TOOLCHAIN_CACHE[session]

  mcp_names = [
      str(s.get("name") or "")
      for s in (getattr(session, "mcp_servers", None) or [])
      if isinstance(s, dict)
  ]
  has_freecad_mcp = any("freecad" in n.lower() for n in mcp_names)

  if not hasattr(session, "exec"):
    info = _probe_local_toolchain()
    info["mcp_servers"] = mcp_names
    info["has_freecad_mcp"] = has_freecad_mcp
    _TOOLCHAIN_CACHE[session] = info
    return info

  probe_py = (
      "import importlib.util, json, shutil\n"
      f"bins = {list(_BINARIES)!r}\n"
      f"pkgs = {list(_PY_PKGS)!r}\n"
      "b_out = {b: bool(shutil.which(b)) for b in bins}\n"
      "p_out = {p: (importlib.util.find_spec(p) is not None) for p in pkgs}\n"
      "print(json.dumps({'binaries': b_out, 'python_packages': p_out}))\n"
  )
  bins: dict[str, bool] = {b: False for b in _BINARIES}
  pkgs: dict[str, bool] = {p: False for p in _PY_PKGS}
  try:
    res = await session.exec(f"python3 -c {shlex.quote(probe_py)}", timeout_sec=20)
    lines = (res.get("output") or "").strip().splitlines()
    for line in reversed(lines):
      s = line.strip()
      if s.startswith("{") and s.endswith("}"):
        parsed = json.loads(s)
        bins.update(parsed.get("binaries") or {})
        pkgs.update(parsed.get("python_packages") or {})
        break
  except Exception:  # pylint: disable=broad-exception-caught
    pass

  info = {
      "scope": "container",
      "binaries": bins,
      "python_packages": pkgs,
      "mcp_servers": mcp_names,
      "has_freecad": bool(bins.get("freecadcmd") or bins.get("FreeCADCmd")),
      "has_fem": bool(bins.get("ccx") and bins.get("gmsh")),
      "has_ccx": bool(bins.get("ccx")),
      "has_gmsh": bool(bins.get("gmsh")),
      "has_gdal": bool(bins.get("gdalinfo") or bins.get("ogr2ogr") or bins.get("ogrinfo")),
      "has_proj": bool(bins.get("proj") or bins.get("cs2cs")),
      "has_ocr": bool(bins.get("tesseract") and bins.get("pdftoppm")),
      "has_libreoffice": bool(bins.get("soffice") or bins.get("libreoffice")),
      "has_freecad_mcp": has_freecad_mcp,
  }
  with contextlib.suppress(TypeError):
    _TOOLCHAIN_CACHE[session] = info
  return info


def format_toolchain_summary(info: dict[str, Any]) -> str:
  """Formats concise planner/worker capability line from toolchain probe."""
  bins = [k for k, v in (info.get("binaries") or {}).items() if v]
  pkgs = [k for k, v in (info.get("python_packages") or {}).items() if v]
  mcps = list(info.get("mcp_servers") or [])
  return (
      f"Container CAD/FEM/GIS capabilities: binaries={bins or ['none']}; "
      f"python_packages={pkgs or ['none']}; mcp_servers={mcps or ['none']}"
  )


def build_freecad_mcp_plan(
    mcp_tools: Sequence[str] | dict[str, Any],
    target_file: str,
    operation: str = "inspect",
) -> dict[str, Any]:
  """Discovers freecad_mcp tool names and builds a structured execution sequence."""
  names = list(mcp_tools.keys()) if isinstance(mcp_tools, dict) else list(mcp_tools)
  fc_tools = [n for n in names if "freecad" in n.lower()]
  if not fc_tools:
    return {"available": False, "tools": [], "steps": []}

  def _pick(substr: str) -> str | None:
    for t in fc_tools:
      if substr in t.lower():
        return t
    return None

  steps: list[dict[str, Any]] = []
  open_t = _pick("open_document") or _pick("import_step") or _pick("import_cad")
  if open_t:
    steps.append({"tool": open_t, "arguments": {"path": target_file}})

  if operation == "fem":
    for key in (
        "create_fem_analysis",
        "add_fem_solver",
        "add_fem_material",
        "add_fem_fixed_constraint",
        "add_fem_force_constraint",
        "create_fem_mesh",
        "run_fem_analysis",
        "get_fem_results",
    ):
      t = _pick(key)
      if t:
        steps.append({"tool": t, "purpose": key})
  else:
    for key in ("get_bounding_box", "measure_distance", "check_interference", "get_volume", "export_step"):
      t = _pick(key)
      if t:
        steps.append({"tool": t, "purpose": key})

  return {"available": True, "tools": fc_tools, "steps": steps}


async def _exec_cmd(
    session: Any | None,
    command: str,
    timeout_sec: int = 120,
) -> dict[str, Any]:
  if session is not None and hasattr(session, "exec"):
    return await session.exec(command, timeout_sec=timeout_sec)
  proc = subprocess.run(
      ["bash", "-c", command],
      capture_output=True,
      text=True,
      timeout=timeout_sec,
      check=False,
  )
  return {
      "exit_code": proc.returncode,
      "output": f"{proc.stdout}{proc.stderr}",
      "timed_out": False,
  }


def _freecad_inspect_script(params: dict[str, Any], out_json: str) -> str:
  """Generates a static headless freecadcmd script with P dict & R output file."""
  return (
      "import json, math\n"
      "import FreeCAD, Part\n"
      f"P = {json.dumps(params)}\n"
      f"R = {json.dumps(out_json)}\n"
      "res = {'ok': False, 'objects': [], 'volume': 0.0, 'area': 0.0}\n"
      "fpath = P['file_path']\n"
      "low = fpath.lower()\n"
      "shapes = []\n"
      "if low.endswith('.fcstd'):\n"
      "  doc = FreeCAD.openDocument(fpath)\n"
      "  for obj in doc.Objects:\n"
      "    shp = getattr(obj, 'Shape', None) or getattr(obj, 'Part', None)\n"
      "    rec = {'name': obj.Name, 'label': obj.Label, 'type': obj.TypeId}\n"
      "    if shp is not None and hasattr(shp, 'Volume'):\n"
      "      try:\n"
      "        bb = shp.optimalBoundingBox() if hasattr(shp, 'optimalBoundingBox') else shp.BoundBox\n"
      "      except Exception:\n"
      "        bb = shp.BoundBox\n"
      "      rec.update({'volume': float(shp.Volume), 'area': float(shp.Area), 'valid': bool(shp.isValid()), 'bbox': [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax]})\n"
      "      res['volume'] += float(shp.Volume)\n"
      "      res['area'] += float(shp.Area)\n"
      "      shapes.append(shp)\n"
      "    res['objects'].append(rec)\n"
      "else:\n"
      "  shp = Part.read(fpath)\n"
      "  try:\n"
      "    bb = shp.optimalBoundingBox() if hasattr(shp, 'optimalBoundingBox') else shp.BoundBox\n"
      "  except Exception:\n"
      "    bb = shp.BoundBox\n"
      "  res['volume'] = float(shp.Volume)\n"
      "  res['area'] = float(shp.Area)\n"
      "  res['valid'] = bool(shp.isValid())\n"
      "  res['bbox'] = [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax]\n"
      "  res['faces'] = len(shp.Faces)\n"
      "  res['edges'] = len(shp.Edges)\n"
      "  shapes.append(shp)\n"
      "if P.get('export_step') and shapes:\n"
      "  comp = Part.makeCompound(shapes) if len(shapes) > 1 else shapes[0]\n"
      "  comp.exportStep(P['export_step'])\n"
      "  res['exported_step'] = P['export_step']\n"
      "if P.get('clearance_file') and shapes:\n"
      "  other = Part.read(P['clearance_file'])\n"
      "  comp = Part.makeCompound(shapes) if len(shapes) > 1 else shapes[0]\n"
      "  dist, _, _ = comp.distToShape(other)\n"
      "  res['min_distance'] = float(dist)\n"
      "res['ok'] = True\n"
      "with open(R, 'w', encoding='utf-8') as f:\n"
      "  json.dump(res, f)\n"
  )


async def run_freecad_inspection(
    session: Any | None,
    file_path: str | Path,
    *,
    export_step: str | None = None,
    check_clearance_with: str | None = None,
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
  """Runs headless FreeCADCmd inspection/STEP-export/clearance or falls back cleanly."""
  caps = capabilities or await probe_container_toolchain(session)
  fpath = str(file_path)
  bins = caps.get("binaries") or {}
  fc_bin = "freecadcmd" if bins.get("freecadcmd") else ("FreeCADCmd" if bins.get("FreeCADCmd") else "")

  if fc_bin:
    with tempfile.TemporaryDirectory() as tmp_d:
      # When running inside a remote container session, put temp files in /tmp
      base_tmp = "/tmp" if session is not None and hasattr(session, "exec") else tmp_d
      uid = secrets.token_hex(4)
      script_path = f"{base_tmp}/fc_inspect_{uid}.py"
      out_path = f"{base_tmp}/fc_inspect_{uid}.json"
      script = _freecad_inspect_script(
          {
              "file_path": fpath,
              "export_step": export_step,
              "clearance_file": check_clearance_with,
          },
          out_path,
      )
      cmd = (
          f"cat <<'PYEOF' > {shlex.quote(script_path)}\n{script}PYEOF\n"
          f"{fc_bin} {shlex.quote(script_path)} >/dev/null 2>&1 || true\n"
          f"cat {shlex.quote(out_path)} 2>/dev/null || true\n"
          f"rm -f {shlex.quote(script_path)} {shlex.quote(out_path)}"
      )
      res = await _exec_cmd(session, cmd, timeout_sec=180)
      raw_out = (res.get("output") or "").strip()
      for line in reversed(raw_out.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
          with contextlib.suppress(json.JSONDecodeError):
            parsed = json.loads(s)
            parsed["backend"] = fc_bin
            return parsed

  # Pure-Python fallback when FreeCADCmd is absent or local path exists
  p = Path(fpath)
  if p.exists():
    low = p.suffix.lower()
    if low == ".fcstd":
      parsed_fc = cad_adapters.parse_fcstd_artifact(p)
      parsed_fc["backend"] = "cad_adapters_fcstd_fallback"
      return parsed_fc
    if low in (".step", ".stp"):
      parsed_st = cad_adapters.parse_step_solids(p)
      parsed_st["backend"] = "cad_adapters_step_fallback"
      return parsed_st
    if low == ".ifc":
      parsed_ifc = cad_adapters.parse_ifc_artifact(p, run_express_rules=False)
      parsed_ifc["backend"] = "cad_adapters_ifc_fallback"
      return parsed_ifc
  return {
      "ok": False,
      "backend": "unavailable",
      "error": f"FreeCADCmd unavailable and {fpath} not directly readable locally",
  }


# ---------------------------------------------------------------------------
# CalculiX (ccx) + Gmsh FEM Runner & NumPy/SciPy Sparse Stiffness Fallback
# ---------------------------------------------------------------------------

def _parse_ccx_dat_output(dat_text: str) -> dict[str, Any]:
  """Parses CalculiX .dat output for displacements, stresses, reactions, and modes."""
  max_disp = 0.0
  max_vm_mpa = 0.0
  eigenfreqs: list[float] = []
  temps: list[float] = []

  mode = ""
  for line in dat_text.splitlines():
    low = line.lower()
    if "displacements" in low:
      mode = "disp"
      continue
    if "stresses" in low:
      mode = "stress"
      continue
    if "temperatures" in low:
      mode = "temp"
      continue
    if "eigenvalue" in low:
      mode = "freq"
      continue
    parts = line.split()
    if not parts:
      continue
    if mode == "disp" and len(parts) >= 4 and parts[0].isdigit():
      with contextlib.suppress(ValueError):
        ux, uy, uz = float(parts[1]), float(parts[2]), float(parts[3])
        max_disp = max(max_disp, math.sqrt(ux * ux + uy * uy + uz * uz))
    elif mode == "stress" and len(parts) >= 8 and parts[0].isdigit():
      with contextlib.suppress(ValueError):
        sxx, syy, szz, sxy, sxz, syz = (
            float(parts[2]),
            float(parts[3]),
            float(parts[4]),
            float(parts[5]),
            float(parts[6]),
            float(parts[7]),
        )
        vm = math.sqrt(
            0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
            + 3.0 * (sxy * sxy + sxz * sxz + syz * syz)
        )
        max_vm_mpa = max(max_vm_mpa, vm)
    elif mode == "temp" and len(parts) >= 2 and parts[0].isdigit():
      with contextlib.suppress(ValueError):
        temps.append(float(parts[1]))
    elif mode == "freq" and len(parts) >= 4 and parts[0].isdigit():
      with contextlib.suppress(ValueError):
        eigenfreqs.append(float(parts[3]))

  return {
      "displacement_max": max_disp,
      "von_mises_max": max_vm_mpa,
      "eigenfrequencies_hz": eigenfreqs,
      "max_temp": max(temps) if temps else None,
      "min_temp": min(temps) if temps else None,
  }


def _solve_linear_system(K: Any, f: Any) -> Any:
  """Solves linear FEM system using scipy.sparse.linalg.spsolve with dense fallback."""
  import numpy as np  # pylint: disable=import-outside-toplevel

  try:
    from scipy import sparse  # type: ignore  # pylint: disable=import-outside-toplevel
    from scipy.sparse import linalg as spla  # type: ignore  # pylint: disable=import-outside-toplevel

    sp_k = sparse.csc_matrix(K)
    sol = spla.spsolve(sp_k, f)
    if np.all(np.isfinite(sol)):
      return sol
  except Exception:  # pylint: disable=broad-exception-caught
    pass
  return np.linalg.solve(K, f)


def solve_analytical_fem_fallback(problem: dict[str, Any]) -> dict[str, Any]:
  """Genuine NumPy/SciPy FEM stiffness solver for beam, truss, frame, and 2D CST models.

  Supported problem['model_type']:
    - 'beam_1d': 1D Euler-Bernoulli / Timoshenko beam FEA
    - 'truss_2d': 2D pin-jointed truss FEA
    - 'frame_2d': 2D 6-DOF frame FEA (axial + bending)
    - 'plane_stress_cst': 2D Constant Strain Triangle continuum FEA
  """
  import numpy as np  # pylint: disable=import-outside-toplevel

  mtype = str(problem.get("model_type") or "beam_1d").lower()

  if mtype == "beam_1d":
    # nodes: sorted x coordinates OR length + n_elem
    if "nodes_x" in problem:
      xs = [float(v) for v in problem["nodes_x"]]
    else:
      L_tot = float(problem["length"])
      n_el = int(problem.get("n_elements", 10))
      xs = [L_tot * i / n_el for i in range(n_el + 1)]
    n_nodes = len(xs)
    ndof = 2 * n_nodes  # [w_i, theta_i]
    E = float(problem["E"])
    I = float(problem["I"])  # noqa: E741
    c_half = float(problem.get("c", 0.5 * float(problem.get("height", 1.0))))
    G_shear = float(problem.get("G", E / 2.6))
    A_shear = float(problem.get("A_shear", 0.0))
    timoshenko = bool(problem.get("timoshenko", False) and A_shear > 0.0)

    K = np.zeros((ndof, ndof), dtype=float)
    f = np.zeros(ndof, dtype=float)
    udl = float(problem.get("udl", 0.0))  # downward positive or signed load/length
    elem_udls = problem.get("element_udls")

    for e in range(n_nodes - 1):
      Le = xs[e + 1] - xs[e]
      phi = (12.0 * E * I) / (G_shear * A_shear * Le * Le) if timoshenko else 0.0
      fac = E * I / ((1.0 + phi) * (Le ** 3))
      ke = fac * np.array([
          [12.0, 6.0 * Le, -12.0, 6.0 * Le],
          [6.0 * Le, (4.0 + phi) * Le * Le, -6.0 * Le, (2.0 - phi) * Le * Le],
          [-12.0, -6.0 * Le, 12.0, -6.0 * Le],
          [6.0 * Le, (2.0 - phi) * Le * Le, -6.0 * Le, (4.0 + phi) * Le * Le],
      ])
      idx = [2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3]
      K[np.ix_(idx, idx)] += ke
      q_e = float(elem_udls[e]) if elem_udls is not None else udl
      fe = np.array([q_e * Le / 2.0, q_e * Le * Le / 12.0, q_e * Le / 2.0, -q_e * Le * Le / 12.0])
      f[idx] += fe

    for pt in problem.get("point_loads") or []:
      # {'node': idx, 'Fy': val, 'Mz': val} or {'x': pos, 'Fy': val}
      if "node" in pt:
        ni = int(pt["node"])
      else:
        x_t = float(pt["x"])
        ni = min(range(n_nodes), key=lambda k: abs(xs[k] - x_t))
      f[2 * ni] += float(pt.get("Fy", pt.get("F", 0.0)))
      f[2 * ni + 1] += float(pt.get("Mz", pt.get("M", 0.0)))

    fixed_dofs: list[int] = []
    for sup in problem.get("supports") or []:
      if "node" in sup:
        ni = int(sup["node"])
      else:
        x_t = float(sup["x"])
        ni = min(range(n_nodes), key=lambda k: abs(xs[k] - x_t))
      stype = str(sup.get("type", "pinned")).lower()
      if stype in ("pinned", "roller", "simple", "fixed"):
        fixed_dofs.append(2 * ni)
      if stype == "fixed":
        fixed_dofs.append(2 * ni + 1)
      if stype == "spring" and "k" in sup:
        K[2 * ni, 2 * ni] += float(sup["k"])

    fixed_set = sorted(set(fixed_dofs))
    free = [d for d in range(ndof) if d not in fixed_set]
    u = np.zeros(ndof, dtype=float)
    if free:
      u[free] = _solve_linear_system(K[np.ix_(free, free)], f[free])
    reactions = K @ u - f

    max_m = 0.0
    max_v = 0.0
    for e in range(n_nodes - 1):
      Le = xs[e + 1] - xs[e]
      phi = (12.0 * E * I) / (G_shear * A_shear * Le * Le) if timoshenko else 0.0
      fac = E * I / ((1.0 + phi) * (Le ** 3))
      ke = fac * np.array([
          [12.0, 6.0 * Le, -12.0, 6.0 * Le],
          [6.0 * Le, (4.0 + phi) * Le * Le, -6.0 * Le, (2.0 - phi) * Le * Le],
          [-12.0, -6.0 * Le, 12.0, -6.0 * Le],
          [6.0 * Le, (2.0 - phi) * Le * Le, -6.0 * Le, (4.0 + phi) * Le * Le],
      ])
      idx = [2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3]
      q_e = float(elem_udls[e]) if elem_udls is not None else udl
      fe = np.array([q_e * Le / 2.0, q_e * Le * Le / 12.0, q_e * Le / 2.0, -q_e * Le * Le / 12.0])
      el_f = ke @ u[idx] - fe
      max_v = max(max_v, abs(el_f[0]), abs(el_f[2]))
      max_m = max(max_m, abs(el_f[1]), abs(el_f[3]))
      # Check midspan parabolic moment for UDL
      m_mid = 0.5 * (-el_f[1] + el_f[3]) + (q_e * Le * Le / 8.0)
      max_m = max(max_m, abs(m_mid))

    w_vals = u[0::2]
    L_span = xs[-1] - xs[0]
    k_eff = float(problem.get("buckling_k", 1.0))
    p_cr = (math.pi ** 2) * E * I / ((k_eff * L_span) ** 2) if L_span > 0 else 0.0
    sigma_max = max_m * c_half / I if I > 0 else 0.0
    return {
        "ok": True,
        "backend": "scipy_analytical_beam_1d",
        "nodes_x": xs,
        "deflections": [float(v) for v in w_vals],
        "rotations": [float(v) for v in u[1::2]],
        "max_deflection": float(np.max(np.abs(w_vals))),
        "max_moment": float(max_m),
        "max_shear": float(max_v),
        "max_bending_stress": float(sigma_max),
        "euler_buckling_load": float(p_cr),
        "support_reactions": {str(d): float(reactions[d]) for d in fixed_set},
    }

  if mtype == "truss_2d":
    nodes = np.asarray(problem["nodes"], dtype=float)  # (N, 2)
    elements = problem["elements"]  # list of {'i': int, 'j': int, 'A': float, 'E': float, 'I'?: float}
    n_nodes = len(nodes)
    ndof = 2 * n_nodes
    K = np.zeros((ndof, ndof), dtype=float)
    f = np.zeros(ndof, dtype=float)
    for ni, fx, fy in problem.get("loads") or []:
      f[2 * int(ni)] += float(fx)
      f[2 * int(ni) + 1] += float(fy)
    for el in elements:
      i, j = int(el["i"]), int(el["j"])
      dx, dy = nodes[j, 0] - nodes[i, 0], nodes[j, 1] - nodes[i, 1]
      L = math.hypot(dx, dy)
      c, s = dx / L, dy / L
      k_ax = float(el["E"]) * float(el["A"]) / L
      ke = k_ax * np.array([
          [c * c, c * s, -c * c, -c * s],
          [c * s, s * s, -c * s, -s * s],
          [-c * c, -c * s, c * c, c * s],
          [-c * s, -s * s, c * s, s * s],
      ])
      idx = [2 * i, 2 * i + 1, 2 * j, 2 * j + 1]
      K[np.ix_(idx, idx)] += ke
    fixed = sorted(set(int(d) for d in problem["fixed_dofs"]))
    free = [d for d in range(ndof) if d not in fixed]
    u = np.zeros(ndof, dtype=float)
    u[free] = _solve_linear_system(K[np.ix_(free, free)], f[free])
    reactions = K @ u - f
    member_res: list[dict[str, Any]] = []
    max_stress = 0.0
    for m_idx, el in enumerate(elements):
      i, j = int(el["i"]), int(el["j"])
      dx, dy = nodes[j, 0] - nodes[i, 0], nodes[j, 1] - nodes[i, 1]
      L = math.hypot(dx, dy)
      c, s = dx / L, dy / L
      du = (u[2 * j] - u[2 * i]) * c + (u[2 * j + 1] - u[2 * i + 1]) * s
      stress = float(el["E"]) * du / L
      force = stress * float(el["A"])
      max_stress = max(max_stress, abs(stress))
      rec: dict[str, Any] = {"element": m_idx, "axial_force": float(force), "axial_stress": float(stress), "length": L}
      if "I" in el and force < 0.0:
        pcr = (math.pi ** 2) * float(el["E"]) * float(el["I"]) / (L * L)
        rec["euler_buckling_ratio"] = float(abs(force) / pcr)
      member_res.append(rec)
    return {
        "ok": True,
        "backend": "scipy_analytical_truss_2d",
        "displacements": [[float(u[2 * k]), float(u[2 * k + 1])] for k in range(n_nodes)],
        "max_displacement": float(np.max(np.linalg.norm(u.reshape(-1, 2), axis=1))),
        "max_abs_stress": float(max_stress),
        "members": member_res,
        "reactions": {str(d): float(reactions[d]) for d in fixed},
    }

  if mtype == "frame_2d":
    nodes = np.asarray(problem["nodes"], dtype=float)
    elements = problem["elements"]
    n_nodes = len(nodes)
    ndof = 3 * n_nodes
    K = np.zeros((ndof, ndof), dtype=float)
    f = np.zeros(ndof, dtype=float)
    for ni, fx, fy, mz in problem.get("loads") or []:
      f[3 * int(ni)] += float(fx)
      f[3 * int(ni) + 1] += float(fy)
      f[3 * int(ni) + 2] += float(mz)
    el_mats: list[tuple[Any, Any, list[int], float, float, float]] = []
    for el in elements:
      i, j = int(el["i"]), int(el["j"])
      dx, dy = nodes[j, 0] - nodes[i, 0], nodes[j, 1] - nodes[i, 1]
      L = math.hypot(dx, dy)
      c, s = dx / L, dy / L
      E, A, I = float(el["E"]), float(el["A"]), float(el["I"])  # noqa: E741
      k1 = E * A / L
      k2 = E * I / (L ** 3)
      kl = np.array([
          [k1, 0, 0, -k1, 0, 0],
          [0, 12 * k2, 6 * L * k2, 0, -12 * k2, 6 * L * k2],
          [0, 6 * L * k2, 4 * L * L * k2, 0, -6 * L * k2, 2 * L * L * k2],
          [-k1, 0, 0, k1, 0, 0],
          [0, -12 * k2, -6 * L * k2, 0, 12 * k2, -6 * L * k2],
          [0, 6 * L * k2, 2 * L * L * k2, 0, -6 * L * k2, 4 * L * L * k2],
      ])
      T = np.array([
          [c, s, 0, 0, 0, 0],
          [-s, c, 0, 0, 0, 0],
          [0, 0, 1, 0, 0, 0],
          [0, 0, 0, c, s, 0],
          [0, 0, 0, -s, c, 0],
          [0, 0, 0, 0, 0, 1],
      ])
      kg = T.T @ kl @ T
      idx = [3 * i, 3 * i + 1, 3 * i + 2, 3 * j, 3 * j + 1, 3 * j + 2]
      K[np.ix_(idx, idx)] += kg
      el_mats.append((kl, T, idx, A, I, float(el.get("c", 0.5))))
    fixed = sorted(set(int(d) for d in problem["fixed_dofs"]))
    free = [d for d in range(ndof) if d not in fixed]
    u = np.zeros(ndof, dtype=float)
    u[free] = _solve_linear_system(K[np.ix_(free, free)], f[free])
    max_moment = 0.0
    max_combined_stress = 0.0
    for kl, T, idx, A, I, c_ext in el_mats:  # noqa: E741
      fl = kl @ (T @ u[idx])
      m_el = max(abs(fl[2]), abs(fl[5]))
      ax = max(abs(fl[0]), abs(fl[3]))
      max_moment = max(max_moment, m_el)
      max_combined_stress = max(max_combined_stress, ax / A + m_el * c_ext / I)
    return {
        "ok": True,
        "backend": "scipy_analytical_frame_2d",
        "displacements": [[float(u[3 * k]), float(u[3 * k + 1]), float(u[3 * k + 2])] for k in range(n_nodes)],
        "max_moment": float(max_moment),
        "max_combined_stress": float(max_combined_stress),
    }

  if mtype == "plane_stress_cst":
    nodes = np.asarray(problem["nodes"], dtype=float)
    tris = problem["elements"]  # list of [n0, n1, n2]
    E = float(problem["E"])
    nu = float(problem.get("nu", 0.3))
    t = float(problem.get("thickness", 1.0))
    n_nodes = len(nodes)
    ndof = 2 * n_nodes
    D = (E / (1.0 - nu * nu)) * np.array([
        [1.0, nu, 0.0],
        [nu, 1.0, 0.0],
        [0.0, 0.0, 0.5 * (1.0 - nu)],
    ])
    K = np.zeros((ndof, ndof), dtype=float)
    f = np.zeros(ndof, dtype=float)
    for ni, fx, fy in problem.get("loads") or []:
      f[2 * int(ni)] += float(fx)
      f[2 * int(ni) + 1] += float(fy)
    b_list: list[tuple[Any, list[int]]] = []
    for n0, n1, n2 in tris:
      x1, y1 = nodes[n0]
      x2, y2 = nodes[n1]
      x3, y3 = nodes[n2]
      area2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
      area = 0.5 * abs(area2)
      B = (1.0 / area2) * np.array([
          [y2 - y3, 0.0, y3 - y1, 0.0, y1 - y2, 0.0],
          [0.0, x3 - x2, 0.0, x1 - x3, 0.0, x2 - x1],
          [x3 - x2, y2 - y3, x1 - x3, y3 - y1, x2 - x1, y1 - y2],
      ])
      ke = t * area * (B.T @ D @ B)
      idx = [2 * n0, 2 * n0 + 1, 2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1]
      K[np.ix_(idx, idx)] += ke
      b_list.append((B, idx))
    fixed = sorted(set(int(d) for d in problem["fixed_dofs"]))
    free = [d for d in range(ndof) if d not in fixed]
    u = np.zeros(ndof, dtype=float)
    u[free] = _solve_linear_system(K[np.ix_(free, free)], f[free])
    vm_list: list[float] = []
    for B, idx in b_list:
      sig = D @ (B @ u[idx])
      sx, sy, txy = float(sig[0]), float(sig[1]), float(sig[2])
      vm = math.sqrt(sx * sx - sx * sy + sy * sy + 3.0 * txy * txy)
      vm_list.append(vm)
    return {
        "ok": True,
        "backend": "scipy_analytical_plane_stress_cst",
        "max_displacement": float(np.max(np.linalg.norm(u.reshape(-1, 2), axis=1))),
        "von_mises_max": max(vm_list) if vm_list else 0.0,
        "element_von_mises": vm_list,
    }

  raise ValueError(f"Unsupported analytical FEM model_type: {mtype!r}")


async def run_calculix_fem(
    session: Any | None,
    *,
    inp_content: str | None = None,
    step_or_geo_path: str | None = None,
    analytical_problem: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
  """Executes CalculiX `ccx` (+ optional `gmsh`) in container, or falls back to SciPy FEM.

  When both `step_or_geo_path` and `inp_content` are provided, `gmsh` generates
  `mesh.inp` in the working directory so `inp_content` can include it via
  `*INCLUDE, INPUT=mesh.inp`. When `step_or_geo_path` is passed without
  `inp_content`, `gmsh` generates `mesh.inp` (and `ccx` runs a minimal
  `*INCLUDE, INPUT=mesh.inp` wrapper if `ccx` is available, or returns `gmsh`
  mesh generation stats directly).
  """
  caps = capabilities or await probe_container_toolchain(session)
  bins = caps.get("binaries") or {}
  has_ccx = bool(bins.get("ccx"))
  has_gmsh = bool(bins.get("gmsh"))

  if has_ccx and (inp_content or (has_gmsh and step_or_geo_path)):
    base_tmp = "/tmp" if session is not None and hasattr(session, "exec") else tempfile.gettempdir()
    uid = secrets.token_hex(4)
    job = f"job_{uid}"
    work = f"{base_tmp}/ccx_run_{uid}"
    effective_inp = inp_content or "*HEADING\nAuto-generated CalculiX wrapper\n*INCLUDE, INPUT=mesh.inp\n"
    cmd = (
        f"mkdir -p {shlex.quote(work)} && cd {shlex.quote(work)} && "
        f"cat <<'INPEOF' > {job}.inp\n{effective_inp}\nINPEOF\n"
        + (f"gmsh -3 {shlex.quote(step_or_geo_path)} -format inp -o mesh.inp >/dev/null 2>&1 || true\n" if (has_gmsh and step_or_geo_path) else "")
        + f"ccx -i {job} >/dev/null 2>&1; rc=$?\n"
        f"echo \"__RC__=$rc\"\n"
        f"cat {job}.dat 2>/dev/null || true\n"
        f"rm -rf {shlex.quote(work)}"
    )
    res = await _exec_cmd(session, cmd, timeout_sec=300)
    out = res.get("output") or ""
    m_rc = re.search(r"__RC__=(\d+)", out)
    rc = int(m_rc.group(1)) if m_rc else int(res.get("exit_code", 1))
    dat_text = out.split("__RC__=")[1].split("\n", 1)[-1] if "__RC__=" in out else out
    parsed = _parse_ccx_dat_output(dat_text)
    return {
        "ok": rc == 0,
        "backend": "calculix_ccx",
        "exit_code": rc,
        **parsed,
    }

  if has_gmsh and step_or_geo_path and not inp_content:
    base_tmp = "/tmp" if session is not None and hasattr(session, "exec") else tempfile.gettempdir()
    uid = secrets.token_hex(4)
    work = f"{base_tmp}/gmsh_run_{uid}"
    inspect_py = (
        "import json, pathlib\n"
        "p = pathlib.Path('mesh.inp')\n"
        "txt = p.read_text('utf-8', 'replace') if p.exists() else ''\n"
        "lines = [l.strip() for l in txt.splitlines() if l.strip() and not l.strip().startswith('**')]\n"
        "print(json.dumps({'mesh_bytes': len(txt), 'node_headers': sum(1 for l in lines if l.upper().startswith('*NODE')), 'element_headers': sum(1 for l in lines if l.upper().startswith('*ELEMENT'))}))\n"
    )
    cmd = (
        f"mkdir -p {shlex.quote(work)} && cd {shlex.quote(work)} && "
        f"gmsh -3 {shlex.quote(step_or_geo_path)} -format inp -o mesh.inp >/dev/null 2>&1; rc=$?\n"
        f"echo \"__RC__=$rc\"\n"
        f"python3 -c {shlex.quote(inspect_py)}\n"
        f"rm -rf {shlex.quote(work)}"
    )
    res = await _exec_cmd(session, cmd, timeout_sec=180)
    out = res.get("output") or ""
    m_rc = re.search(r"__RC__=(\d+)", out)
    rc = int(m_rc.group(1)) if m_rc else int(res.get("exit_code", 1))
    mesh_meta: dict[str, Any] = {}
    for line in reversed(out.splitlines()):
      s = line.strip()
      if s.startswith("{") and s.endswith("}"):
        with contextlib.suppress(json.JSONDecodeError):
          mesh_meta = json.loads(s)
          break
    return {
        "ok": rc == 0,
        "backend": "gmsh",
        "exit_code": rc,
        **mesh_meta,
    }

  if analytical_problem is not None:
    return solve_analytical_fem_fallback(analytical_problem)

  return {
      "ok": False,
      "backend": "unavailable",
      "error": "ccx binary not available and no analytical_problem fallback supplied",
  }


# ---------------------------------------------------------------------------
# GDAL / PROJ Runner & Pure-Python Geodesy / DEM Grading / Acoustic Fallback
# ---------------------------------------------------------------------------

def _wgs84_to_utm(lat_deg: float, lon_deg: float) -> dict[str, Any]:
  """Pure-Python WGS84 geographic (lat, lon) -> UTM (zone, hemi, easting, northing)."""
  a = 6378137.0
  f = 1.0 / 298.257223563
  e2 = f * (2.0 - f)
  ep2 = e2 / (1.0 - e2)
  k0 = 0.9996
  zone = int((lon_deg + 180.0) // 6.0) + 1
  lon0_deg = (zone - 1) * 6.0 - 180.0 + 3.0
  lat = math.radians(lat_deg)
  lon = math.radians(lon_deg)
  lon0 = math.radians(lon0_deg)

  n = a / math.sqrt(1.0 - e2 * math.sin(lat) ** 2)
  t = math.tan(lat) ** 2
  c = ep2 * math.cos(lat) ** 2
  aa = math.cos(lat) * (lon - lon0)
  m = a * (
      (1.0 - e2 / 4.0 - 3.0 * e2**2 / 64.0 - 5.0 * e2**3 / 256.0) * lat
      - (3.0 * e2 / 8.0 + 3.0 * e2**2 / 32.0 + 45.0 * e2**3 / 1024.0) * math.sin(2.0 * lat)
      + (15.0 * e2**2 / 256.0 + 45.0 * e2**3 / 1024.0) * math.sin(4.0 * lat)
      - (35.0 * e2**3 / 3072.0) * math.sin(6.0 * lat)
  )
  easting = k0 * n * (
      aa + (1.0 - t + c) * aa**3 / 6.0 + (5.0 - 18.0 * t + t**2 + 72.0 * c - 58.0 * ep2) * aa**5 / 120.0
  ) + 500000.0
  northing = k0 * (
      m + n * math.tan(lat) * (
          aa**2 / 2.0
          + (5.0 - t + 9.0 * c + 4.0 * c**2) * aa**4 / 24.0
          + (61.0 - 58.0 * t + t**2 + 600.0 * c - 330.0 * ep2) * aa**6 / 720.0
      )
  )
  if lat_deg < 0.0:
    northing += 10000000.0
  return {
      "zone": zone,
      "hemisphere": "N" if lat_deg >= 0.0 else "S",
      "easting_m": round(easting, 4),
      "northing_m": round(northing, 4),
  }


def solve_geospatial_fallback(spec: dict[str, Any]) -> dict[str, Any]:
  """Pure-Python/NumPy geodesy, DEM grading cut/fill, Manning hydraulics & acoustic IL."""
  kind = str(spec.get("kind") or "geodesy").lower()

  if kind == "geodesy":
    lat1, lon1 = float(spec["lat1"]), float(spec["lon1"])
    utm1 = _wgs84_to_utm(lat1, lon1)
    out: dict[str, Any] = {"ok": True, "backend": "analytical_geodesy", "utm1": utm1}
    if "lat2" in spec and "lon2" in spec:
      lat2, lon2 = float(spec["lat2"]), float(spec["lon2"])
      utm2 = _wgs84_to_utm(lat2, lon2)
      r_earth = 6371000.0
      p1, p2 = math.radians(lat1), math.radians(lat2)
      dp = math.radians(lat2 - lat1)
      dl = math.radians(lon2 - lon1)
      a_h = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
      dist_m = 2.0 * r_earth * math.asin(min(1.0, math.sqrt(a_h)))
      out["utm2"] = utm2
      out["haversine_m"] = round(dist_m, 4)
      out["enu_delta_m"] = [
          round(utm2["easting_m"] - utm1["easting_m"], 4),
          round(utm2["northing_m"] - utm1["northing_m"], 4),
      ]
    return out

  if kind == "dem_grading":
    import numpy as np  # pylint: disable=import-outside-toplevel

    z_grid = np.asarray(spec["elevation_grid"], dtype=float)
    dx = float(spec.get("dx", 1.0))
    dy = float(spec.get("dy", dx))
    target_z = spec["target_elevation"]
    tgt = np.asarray(target_z, dtype=float) if isinstance(target_z, (list, tuple)) else float(target_z)
    diff = z_grid - tgt  # positive = cut, negative = fill
    cell_area = dx * dy
    cut_vol = float(np.sum(np.maximum(diff, 0.0)) * cell_area)
    fill_vol = float(np.sum(np.maximum(-diff, 0.0)) * cell_area)
    gy, gx = np.gradient(z_grid, dy, dx)
    slope = np.sqrt(gx * gx + gy * gy)
    return {
        "ok": True,
        "backend": "analytical_dem_grading",
        "cut_volume": cut_vol,
        "fill_volume": fill_vol,
        "net_volume": cut_vol - fill_vol,
        "max_slope_pct": float(np.max(slope) * 100.0),
        "mean_slope_pct": float(np.mean(slope) * 100.0),
    }

  if kind == "manning":
    n = float(spec["n"])
    slope = float(spec["slope"])
    depth = float(spec["depth"])
    b = float(spec.get("bottom_width", 0.0))
    z_side = float(spec.get("side_slope", 0.0))
    ku = float(spec.get("ku", 1.486))  # 1.486 US customary, 1.0 SI
    g = 32.174 if ku > 1.2 else 9.80665
    area = (b + z_side * depth) * depth
    wetted_p = b + 2.0 * depth * math.sqrt(1.0 + z_side * z_side)
    top_w = b + 2.0 * z_side * depth
    rh = area / wetted_p
    vel = (ku / n) * (rh ** (2.0 / 3.0)) * math.sqrt(slope)
    q = area * vel
    dh = area / top_w if top_w > 0 else depth
    froude = vel / math.sqrt(g * dh)
    return {
        "ok": True,
        "backend": "analytical_manning",
        "area": area,
        "wetted_perimeter": wetted_p,
        "hydraulic_radius": rh,
        "velocity": vel,
        "discharge": q,
        "froude": froude,
    }

  if kind == "acoustic_barrier":
    lw = float(spec["Lw_db"])
    freq = float(spec.get("freq_hz", 500.0))
    c_sound = float(spec.get("c_sound_mps", 343.0))
    src = tuple(float(v) for v in spec["source_xyz"])
    rec = tuple(float(v) for v in spec["receiver_xyz"])
    top = tuple(float(v) for v in spec["barrier_top_xyz"])
    d_sr = math.dist(src, rec)
    a_sb = math.dist(src, top)
    b_br = math.dist(top, rec)
    delta = max(0.0, (a_sb + b_br) - d_sr)
    lam = c_sound / freq
    n_fresnel = 2.0 * delta / lam
    # Maekawa point-source barrier insertion loss (capped at 20 dB standard)
    il = min(20.0, max(0.0, 10.0 * math.log10(3.0 + 20.0 * n_fresnel))) if delta > 0.0 else 0.0
    lp_free = lw - 20.0 * math.log10(max(d_sr, 1e-3)) - 11.0
    return {
        "ok": True,
        "backend": "analytical_acoustic_barrier",
        "distance_m": d_sr,
        "path_diff_m": delta,
        "fresnel_number": n_fresnel,
        "insertion_loss_db": il,
        "lp_unshielded_db": lp_free,
        "lp_shielded_db": lp_free - il,
    }

  raise ValueError(f"Unsupported geospatial fallback kind: {kind!r}")


async def run_gdal_proj_check(
    session: Any | None,
    path_or_query: str,
    *,
    src_crs: str = "EPSG:4326",
    dst_crs: str | None = None,
    coords: tuple[float, float] | None = None,
    fallback_spec: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
  """Runs GDAL/OGR/PROJ inspection inside container or locally, with analytical fallback."""
  caps = capabilities or await probe_container_toolchain(session)
  bins = caps.get("binaries") or {}

  if coords is not None and dst_crs and bins.get("cs2cs"):
    lon, lat = coords
    cmd = f"printf '%s %s\\n' {lon!r} {lat!r} | cs2cs -f '%.4f' {shlex.quote(src_crs)} +to {shlex.quote(dst_crs)}"
    res = await _exec_cmd(session, cmd, timeout_sec=30)
    if res.get("exit_code") == 0 and res.get("output"):
      return {"ok": True, "backend": "cs2cs", "raw": res["output"].strip()}

  if path_or_query and (bins.get("gdalinfo") or bins.get("ogrinfo")):
    low = path_or_query.lower()
    if low.endswith((".tif", ".tiff", ".dem", ".asc")) and bins.get("gdalinfo"):
      res = await _exec_cmd(session, f"gdalinfo -json {shlex.quote(path_or_query)}", timeout_sec=60)
      if res.get("exit_code") == 0:
        with contextlib.suppress(json.JSONDecodeError):
          return {"ok": True, "backend": "gdalinfo", "info": json.loads(res["output"])}
    elif bins.get("ogrinfo"):
      res = await _exec_cmd(session, f"ogrinfo -so -al {shlex.quote(path_or_query)}", timeout_sec=60)
      if res.get("exit_code") == 0:
        return {"ok": True, "backend": "ogrinfo", "raw": res["output"]}

  if fallback_spec is not None:
    return solve_geospatial_fallback(fallback_spec)

  return {
      "ok": False,
      "backend": "unavailable",
      "error": "GDAL/PROJ binaries unavailable and no fallback_spec supplied",
  }


async def run_libreoffice_convert(
    session: Any | None,
    input_path: str,
    target_format: str = "pdf",
    outdir: str = "/tmp/lo_out",
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
  """Converts Office deliverables via LibreOffice headless inside task container."""
  caps = capabilities or await probe_container_toolchain(session)
  bins = caps.get("binaries") or {}
  lo_bin = "soffice" if bins.get("soffice") else ("libreoffice" if bins.get("libreoffice") else "")
  if not lo_bin:
    return {"ok": False, "backend": "unavailable", "error": "LibreOffice not available"}
  cmd = (
      f"mkdir -p {shlex.quote(outdir)} && "
      f"{lo_bin} --headless --convert-to {shlex.quote(target_format)} "
      f"--outdir {shlex.quote(outdir)} {shlex.quote(input_path)}"
  )
  res = await _exec_cmd(session, cmd, timeout_sec=120)
  return {
      "ok": res.get("exit_code") == 0,
      "backend": lo_bin,
      "output": res.get("output", ""),
      "outdir": outdir,
  }


async def run_pdf_ocr_container(
    session: Any | None,
    pdf_path: str,
    *,
    pages: Sequence[int] = (1,),
    dpi: int = 200,
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
  """Runs pdftoppm + tesseract OCR on specific PDF pages inside the task container."""
  caps = capabilities or await probe_container_toolchain(session)
  bins = caps.get("binaries") or {}
  if not (bins.get("pdftoppm") and bins.get("tesseract")):
    return {"ok": False, "backend": "unavailable", "error": "pdftoppm/tesseract not available"}
  p_list = [int(p) for p in pages[:6] if int(p) >= 1] or [1]
  script = (
      "import json, pathlib, subprocess, tempfile\n"
      f"pdf = {pdf_path!r}\n"
      f"pages = {p_list!r}\n"
      f"dpi = {int(dpi)}\n"
      "out = {}\n"
      "with tempfile.TemporaryDirectory() as td:\n"
      "  for p in pages:\n"
      "    pref = str(pathlib.Path(td) / f'p_{p}')\n"
      "    r1 = subprocess.run(['pdftoppm', '-png', '-r', str(dpi), '-f', str(p), '-l', str(p), pdf, pref], capture_output=True, text=True)\n"
      "    imgs = sorted(pathlib.Path(td).glob(f'p_{p}*.png'))\n"
      "    if r1.returncode == 0 and imgs:\n"
      "      r2 = subprocess.run(['tesseract', str(imgs[0]), 'stdout'], capture_output=True, text=True)\n"
      "      out[str(p)] = r2.stdout.strip()\n"
      "print(json.dumps({'ok': True, 'pages': out}))\n"
  )
  res = await _exec_cmd(session, f"python3 -c {shlex.quote(script)}", timeout_sec=120)
  for line in reversed((res.get("output") or "").splitlines()):
    s = line.strip()
    if s.startswith("{") and s.endswith("}"):
      with contextlib.suppress(json.JSONDecodeError):
        return json.loads(s)
  return {"ok": False, "backend": "tesseract", "error": res.get("output", "")[:400]}
