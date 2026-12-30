"""Domain-agnostic deterministic constraint verifier and deliverable checker.

Implements the PELE feasibility gate and scoring contract:
  - G = 1 iff every hard constraint is satisfied (0 otherwise)
  - p = fraction of constraints satisfied in [0, 1]
  - O' = clip((O - O_naive) / (1 - O_naive), 0, 1)
  - s = 0.4 * p + 0.6 * G * O'

Supports linear inequalities/equalities, variable bounds, integer/discrete
sets, nonlinear callable and symbolic (SymPy) constraints, dimensional unit
consistency checks, and native deliverable format validation.
"""

from __future__ import annotations

import ast
import csv
import dataclasses
import fnmatch
import io
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable, Iterable, Sequence

import numpy as np
import yaml

import cad_adapters
import physics_verifiers

_SYMPY_CACHE: dict[str, Any] = {}


def _get_sympy() -> tuple[Any, Any, Any, dict[str, Any], dict[str, Any]]:
  """Lazily imports SymPy and builds safe expression constants/functions."""
  if "sp" not in _SYMPY_CACHE:
    import sympy as sp  # pylint: disable=import-outside-toplevel
    from sympy.physics import units as sp_units  # pylint: disable=import-outside-toplevel
    from sympy.physics.units.prefixes import Prefix  # pylint: disable=import-outside-toplevel

    _SYMPY_CACHE["sp"] = sp
    _SYMPY_CACHE["sp_units"] = sp_units
    _SYMPY_CACHE["Prefix"] = Prefix
    _SYMPY_CACHE["consts"] = {"pi": sp.pi, "E": sp.E}
    _SYMPY_CACHE["funcs"] = {
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "sqrt": sp.sqrt,
        "exp": sp.exp,
        "log": sp.log,
        "Abs": sp.Abs,
        "abs": sp.Abs,
        "Min": sp.Min,
        "Max": sp.Max,
    }
  return (
      _SYMPY_CACHE["sp"],
      _SYMPY_CACHE["sp_units"],
      _SYMPY_CACHE["Prefix"],
      _SYMPY_CACHE["consts"],
      _SYMPY_CACHE["funcs"],
  )


DEFAULT_INEQ_TOL = 1e-6
DEFAULT_EQ_TOL = 1e-6
DEFAULT_INT_TOL = 1e-5


@dataclasses.dataclass(frozen=True)
class ScoreReport:
  """Normalized PELE score breakdown."""

  p: float
  G: int
  O: float  # noqa: E741
  O_naive: float
  O_prime: float
  s: float

  def to_dict(self) -> dict[str, Any]:
    return {
        "p": round(self.p, 8),
        "G": int(self.G),
        "O": round(self.O, 8),
        "O_naive": round(self.O_naive, 8),
        "O_prime": round(self.O_prime, 8),
        "s": round(self.s, 8),
    }


@dataclasses.dataclass(frozen=True)
class VerificationResult:
  """Full deterministic verification result for a candidate design vector."""

  feasible: bool
  G: int
  p: float
  satisfied: int
  total_constraints: int
  min_margin: float
  raw_objective: float
  O: float  # noqa: E741
  O_naive: float
  O_prime: float
  s: float
  violations: list[str]
  deliverable_errors: list[str]

  def to_dict(self) -> dict[str, Any]:
    return {
        "feasible": self.feasible,
        "G": int(self.G),
        "p": round(self.p, 8),
        "satisfied": self.satisfied,
        "total_constraints": self.total_constraints,
        "min_margin": round(self.min_margin, 8),
        "raw_objective": round(self.raw_objective, 8),
        "O": round(self.O, 8),
        "O_naive": round(self.O_naive, 8),
        "O_prime": round(self.O_prime, 8),
        "s": round(self.s, 8),
        "violations": list(self.violations),
        "deliverable_errors": list(self.deliverable_errors),
    }


def _finite_float(val: Any, name: str) -> float:
  if isinstance(val, bool):
    raise ValueError(f"{name} must be numeric, not bool")
  num = float(val)
  if not math.isfinite(num):
    raise ValueError(f"{name} must be finite, got {val!r}")
  return num


def _strict_gate(val: Any) -> int:
  if isinstance(val, bool):
    raise ValueError("G must be integer 0 or 1, not bool")
  if isinstance(val, int) and val in (0, 1):
    return val
  if isinstance(val, float) and math.isfinite(val) and val in (0.0, 1.0):
    return int(val)
  raise ValueError(f"G must be 0 or 1, got {val!r}")


def compute_score(
    p: float,
    g: int,
    o: float,
    o_naive: float = 0.0,
) -> ScoreReport:
  """Computes `O' = clip((O - O_naive)/(1 - O_naive), 0, 1)` and `s`."""
  p_val = _finite_float(p, "p")
  if not (0.0 <= p_val <= 1.0):
    raise ValueError(f"p must be in [0, 1], got {p_val}")
  g_val = _strict_gate(g)
  o_val = _finite_float(o, "O")
  o_naive_val = _finite_float(o_naive, "O_naive")
  if o_naive_val >= 1.0:
    o_prime = 1.0 if o_val >= 1.0 else 0.0
  else:
    o_prime = min(1.0, max(0.0, (o_val - o_naive_val) / (1.0 - o_naive_val)))
  s = 0.4 * p_val + 0.6 * float(g_val) * o_prime
  return ScoreReport(
      p=p_val,
      G=g_val,
      O=o_val,
      O_naive=o_naive_val,
      O_prime=o_prime,
      s=s,
  )


def _build_unit_namespace() -> dict[str, Any]:
  """Builds a whitelisted mapping of engineering unit aliases to SymPy units."""
  sp, sp_units, Prefix, consts, _ = _get_sympy()
  ns: dict[str, Any] = dict(consts)
  for name in dir(sp_units):
    if name.startswith("_"):
      continue
    obj = getattr(sp_units, name)
    if isinstance(obj, (sp_units.Quantity, Prefix)):
      ns[name] = obj

  # SI prefix multipliers as exact SymPy Rationals/Integers
  kilo = sp.Integer(10**3)
  mega = sp.Integer(10**6)
  giga = sp.Integer(10**9)
  milli = sp.Rational(1, 10**3)
  micro = sp.Rational(1, 10**6)
  nano = sp.Rational(1, 10**9)
  deci = sp.Rational(1, 10)
  centi = sp.Rational(1, 100)

  # Comprehensive SI-prefixed and common engineering unit aliases
  aliases: dict[str, Any] = {
      # Power
      "W": sp_units.watt,
      "watt": sp_units.watt,
      "watts": sp_units.watt,
      "kW": kilo * sp_units.watt,
      "kilowatt": kilo * sp_units.watt,
      "kilowatts": kilo * sp_units.watt,
      "MW": mega * sp_units.watt,
      "megawatt": mega * sp_units.watt,
      "megawatts": mega * sp_units.watt,
      "GW": giga * sp_units.watt,
      "gigawatt": giga * sp_units.watt,
      "gigawatts": giga * sp_units.watt,
      "mW": milli * sp_units.watt,
      "milliwatt": milli * sp_units.watt,
      "milliwatts": milli * sp_units.watt,
      "uW": micro * sp_units.watt,
      "microwatt": micro * sp_units.watt,
      "microwatts": micro * sp_units.watt,
      # Voltage
      "V": sp_units.volt,
      "volt": sp_units.volt,
      "volts": sp_units.volt,
      "kV": kilo * sp_units.volt,
      "kilovolt": kilo * sp_units.volt,
      "kilovolts": kilo * sp_units.volt,
      "MV": mega * sp_units.volt,
      "megavolt": mega * sp_units.volt,
      "megavolts": mega * sp_units.volt,
      "mV": milli * sp_units.volt,
      "millivolt": milli * sp_units.volt,
      "millivolts": milli * sp_units.volt,
      "uV": micro * sp_units.volt,
      "microvolt": micro * sp_units.volt,
      # Current
      "A": sp_units.ampere,
      "ampere": sp_units.ampere,
      "amperes": sp_units.ampere,
      "kA": kilo * sp_units.ampere,
      "kiloampere": kilo * sp_units.ampere,
      "kiloamperes": kilo * sp_units.ampere,
      "MA": mega * sp_units.ampere,
      "mA": milli * sp_units.ampere,
      "milliampere": milli * sp_units.ampere,
      "milliamperes": milli * sp_units.ampere,
      "uA": micro * sp_units.ampere,
      "microampere": micro * sp_units.ampere,
      # Energy
      "J": sp_units.joule,
      "joule": sp_units.joule,
      "joules": sp_units.joule,
      "kJ": kilo * sp_units.joule,
      "kilojoule": kilo * sp_units.joule,
      "kilojoules": kilo * sp_units.joule,
      "MJ": mega * sp_units.joule,
      "megajoule": mega * sp_units.joule,
      "megajoules": mega * sp_units.joule,
      "GJ": giga * sp_units.joule,
      "gigajoule": giga * sp_units.joule,
      "gigajoules": giga * sp_units.joule,
      "mJ": milli * sp_units.joule,
      "millijoule": milli * sp_units.joule,
      "Wh": sp_units.watt * sp_units.hour,
      "kWh": kilo * sp_units.watt * sp_units.hour,
      "MWh": mega * sp_units.watt * sp_units.hour,
      # Pressure / Stress
      "Pa": sp_units.pascal,
      "pascal": sp_units.pascal,
      "pascals": sp_units.pascal,
      "kPa": kilo * sp_units.pascal,
      "kilopascal": kilo * sp_units.pascal,
      "kilopascals": kilo * sp_units.pascal,
      "MPa": mega * sp_units.pascal,
      "megapascal": mega * sp_units.pascal,
      "megapascals": mega * sp_units.pascal,
      "GPa": giga * sp_units.pascal,
      "gigapascal": giga * sp_units.pascal,
      "gigapascals": giga * sp_units.pascal,
      "mPa": milli * sp_units.pascal,
      "millipascal": milli * sp_units.pascal,
      "bar": sp_units.bar,
      "mbar": milli * sp_units.bar,
      "psi": sp_units.psi,
      "ksi": kilo * sp_units.psi,
      # Force
      "N": sp_units.newton,
      "newton": sp_units.newton,
      "newtons": sp_units.newton,
      "kN": kilo * sp_units.newton,
      "kilonewton": kilo * sp_units.newton,
      "kilonewtons": kilo * sp_units.newton,
      "MN": mega * sp_units.newton,
      "meganewton": mega * sp_units.newton,
      "meganewtons": mega * sp_units.newton,
      "GN": giga * sp_units.newton,
      "giganewton": giga * sp_units.newton,
      "mN": milli * sp_units.newton,
      "millinewton": milli * sp_units.newton,
      "lbf": sp_units.pound * sp_units.acceleration_due_to_gravity,
      "kip": kilo * sp_units.pound * sp_units.acceleration_due_to_gravity,
      # Length / Area / Volume
      "m": sp_units.meter,
      "meter": sp_units.meter,
      "meters": sp_units.meter,
      "mm": milli * sp_units.meter,
      "millimeter": milli * sp_units.meter,
      "millimeters": milli * sp_units.meter,
      "cm": centi * sp_units.meter,
      "centimeter": centi * sp_units.meter,
      "centimeters": centi * sp_units.meter,
      "dm": deci * sp_units.meter,
      "decimeter": deci * sp_units.meter,
      "km": kilo * sp_units.meter,
      "kilometer": kilo * sp_units.meter,
      "kilometers": kilo * sp_units.meter,
      "um": micro * sp_units.meter,
      "micrometer": micro * sp_units.meter,
      "micrometers": micro * sp_units.meter,
      "nm": nano * sp_units.meter,
      "nanometer": nano * sp_units.meter,
      "inch": sp_units.inch,
      "inches": sp_units.inch,
      "ft": sp_units.foot,
      "foot": sp_units.foot,
      "feet": sp_units.foot,
      "sqft": sp_units.foot**2,
      "ft2": sp_units.foot**2,
      "m2": sp_units.meter**2,
      "cm2": (centi * sp_units.meter) ** 2,
      "mm2": (milli * sp_units.meter) ** 2,
      "m3": sp_units.meter**3,
      "L": sp_units.liter,
      # Time
      "s": sp_units.second,
      "second": sp_units.second,
      "seconds": sp_units.second,
      "ms": milli * sp_units.second,
      "millisecond": milli * sp_units.second,
      "milliseconds": milli * sp_units.second,
      "us": micro * sp_units.second,
      "microsecond": micro * sp_units.second,
      "microseconds": micro * sp_units.second,
      "ns": nano * sp_units.second,
      "nanosecond": nano * sp_units.second,
      "minute": sp_units.minute,
      "minutes": sp_units.minute,
      "hour": sp_units.hour,
      "hours": sp_units.hour,
      "hr": sp_units.hour,
      "day": sp_units.day,
      "days": sp_units.day,
      # Frequency & Impedance
      "Hz": sp_units.hertz,
      "hertz": sp_units.hertz,
      "kHz": kilo * sp_units.hertz,
      "kilohertz": kilo * sp_units.hertz,
      "MHz": mega * sp_units.hertz,
      "megahertz": mega * sp_units.hertz,
      "GHz": giga * sp_units.hertz,
      "gigahertz": giga * sp_units.hertz,
      "ohm": sp_units.ohm,
      "ohms": sp_units.ohm,
      "kohm": kilo * sp_units.ohm,
      "kiloohm": kilo * sp_units.ohm,
      "Mohm": mega * sp_units.ohm,
      "megaohm": mega * sp_units.ohm,
      # Mass
      "kg": sp_units.kilogram,
      "kilogram": sp_units.kilogram,
      "kilograms": sp_units.kilogram,
      "g": sp_units.gram,
      "gram": sp_units.gram,
      "grams": sp_units.gram,
      "mg": milli * sp_units.gram,
      "milligram": milli * sp_units.gram,
      "milligrams": milli * sp_units.gram,
      "ug": micro * sp_units.gram,
      "microgram": micro * sp_units.gram,
      "lb": sp_units.pound,
      "lbs": sp_units.pound,
      "pound": sp_units.pound,
      "pounds": sp_units.pound,
      # Angle & Rotational
      "deg": sp_units.degree,
      "degree": sp_units.degree,
      "degrees": sp_units.degree,
      "rad": sp_units.radian,
      "radian": sp_units.radian,
      "radians": sp_units.radian,
      "rpm": 2 * sp.pi / sp_units.minute,
  }
  ns.update(aliases)
  return ns


def _get_unit_namespace() -> dict[str, Any]:
  if "unit_ns" not in _SYMPY_CACHE:
    _SYMPY_CACHE["unit_ns"] = _build_unit_namespace()
  return _SYMPY_CACHE["unit_ns"]


def _ast_to_sympy(
    expr_str: str,
    allowed_names: dict[str, Any],
    allowed_funcs: dict[str, Any],
    *,
    unknown_prefix: str = "unknown symbol",
) -> Any:
  """Parses a mathematical expression via strict AST whitelist (no eval/sympify)."""
  sp, _, _, _, _ = _get_sympy()
  if not isinstance(expr_str, str) or not expr_str.strip():
    raise ValueError("expression must be a non-empty string")
  try:
    tree = ast.parse(expr_str, mode="eval")
  except SyntaxError as exc:
    raise ValueError(f"invalid expression syntax: {exc}") from exc

  def _visit(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
      return _visit(node.body)
    if isinstance(node, ast.Constant):
      val = node.value
      if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"disallowed constant type: {type(val).__name__}")
      if isinstance(val, float) and not math.isfinite(val):
        raise ValueError(f"non-finite constant: {val!r}")
      return sp.Integer(val) if isinstance(val, int) else sp.Float(val)
    if isinstance(node, ast.Name):
      if node.id in allowed_names:
        return allowed_names[node.id]
      raise ValueError(f"{unknown_prefix}: {node.id}")
    if isinstance(node, ast.UnaryOp):
      operand = _visit(node.operand)
      if isinstance(node.op, ast.UAdd):
        return +operand
      if isinstance(node.op, ast.USub):
        return -operand
      raise ValueError(f"unsupported unary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
      left = _visit(node.left)
      right = _visit(node.right)
      if isinstance(node.op, ast.Add):
        return left + right
      if isinstance(node.op, ast.Sub):
        return left - right
      if isinstance(node.op, ast.Mult):
        return left * right
      if isinstance(node.op, ast.Div):
        return left / right
      if isinstance(node.op, ast.Pow):
        if isinstance(right, (sp.Integer, int)):
          exp_abs = abs(int(right))
          if exp_abs > 10_000:
            raise ValueError(f"exponent too large: {right}")
          if isinstance(left, (sp.Integer, int)) and abs(int(left)) > 1:
            base_bits = abs(int(left)).bit_length()
            if base_bits * exp_abs > 100_000:
              raise ValueError(
                  f"chained integer power too large: {base_bits} * {exp_abs}"
              )
        return left ** right
      if isinstance(node.op, ast.Mod):
        try:
          mod_res = sp.Mod(left, right)
        except (ZeroDivisionError, ArithmeticError) as exc:
          raise ValueError(f"modulo by zero: {exc}") from exc
        if isinstance(mod_res, sp.Basic) and mod_res.has(
            sp.zoo, sp.nan, sp.oo, -sp.oo
        ):
          raise ValueError("modulo by zero or non-finite result")
        return mod_res
      raise ValueError(f"unsupported binary operator: {type(node.op).__name__}")
    if isinstance(node, ast.Call):
      if not isinstance(node.func, ast.Name):
        raise ValueError(f"disallowed call target: {type(node.func).__name__}")
      fname = node.func.id
      if fname not in allowed_funcs:
        raise ValueError(f"disallowed function call: {fname}")
      if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
        raise ValueError("keyword and starred arguments are not allowed")
      if not node.args:
        raise ValueError(f"function {fname} requires at least one argument")
      if fname in ("Min", "Max"):
        args = [_visit(a) for a in node.args]
      elif fname == "log":
        if len(node.args) > 2:
          raise ValueError("log takes 1 or 2 arguments")
        args = [_visit(a) for a in node.args]
      else:
        if len(node.args) != 1:
          raise ValueError(f"function {fname} takes exactly 1 argument")
        args = [_visit(node.args[0])]
      return allowed_funcs[fname](*args)
    raise ValueError(f"disallowed expression construct: {type(node).__name__}")

  return _visit(tree)


def compile_sympy_expr(
    expr_str: str,
    var_names: Sequence[str],
) -> Callable[[Sequence[float]], float]:
  """Compiles a safe AST-validated SymPy expression string into a numeric callable."""
  sp, _, _, consts, funcs = _get_sympy()
  symbols = {name: sp.Symbol(name, real=True) for name in var_names}
  local_dict = {**consts, **symbols}
  expr = _ast_to_sympy(
      expr_str,
      local_dict,
      funcs,
      unknown_prefix="unknown symbol",
  )
  free = {str(s) for s in expr.free_symbols}
  unknown = free - set(var_names)
  if unknown:
    raise ValueError(f"unknown symbols in expression {expr_str!r}: {sorted(unknown)}")
  ordered_syms = [symbols[n] for n in var_names]
  if expr.has(sp.zoo, sp.nan, sp.oo, -sp.oo, sp.I):
    msg = f"expression {expr_str!r} is non-real or non-finite ({expr})"

    def _invalid_expr(_x: Sequence[float]) -> float:
      raise ValueError(msg)

    return _invalid_expr
  try:
    fn = sp.lambdify(ordered_syms, expr, modules=["numpy", "math"])
  except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
    raise ValueError(f"expression {expr_str!r} compilation failed: {exc}") from exc

  def evaluated(x: Sequence[float]) -> float:
    try:
      val = fn(*[float(v) for v in x])
      if isinstance(val, complex) or (
          isinstance(val, sp.Basic)
          and val.has(sp.I, sp.zoo, sp.nan, sp.oo, -sp.oo)
      ):
        raise ValueError(
            f"expression {expr_str!r} evaluated to non-real or non-finite {val!r}"
        )
      arr = np.asarray(val)
      if np.iscomplexobj(arr):
        raise ValueError(
            f"expression {expr_str!r} evaluated to complex value {val!r}"
        )
      with np.errstate(all="ignore"):
        out = float(arr.astype(float))
    except (
        ZeroDivisionError,
        TypeError,
        ValueError,
        ArithmeticError,
        OverflowError,
        AttributeError,
    ) as exc:
      raise ValueError(
          f"expression {expr_str!r} evaluation failed: {exc}"
      ) from exc
    if not math.isfinite(out):
      raise ValueError(f"expression {expr_str!r} evaluated to non-finite {out}")
    return out

  return evaluated


def check_dimensional_consistency(
    lhs_expr: str,
    rhs_expr: str,
    unit_map: dict[str, Any] | None = None,
) -> tuple[bool, str]:
  """Verifies whether two AST-validated SymPy unit expressions share the same dimension."""
  sp, sp_units, Prefix, _, funcs = _get_sympy()
  namespace = dict(_get_unit_namespace())
  if unit_map:
    namespace.update(unit_map)
  try:
    lhs = _ast_to_sympy(
        lhs_expr,
        namespace,
        funcs,
        unknown_prefix="unknown unit symbol",
    )
    rhs = _ast_to_sympy(
        rhs_expr,
        namespace,
        funcs,
        unknown_prefix="unknown unit symbol",
    )
    unknown_syms = sorted(str(s) for s in (lhs.free_symbols | rhs.free_symbols))
    if unknown_syms:
      return False, f"unknown unit symbol: {', '.join(unknown_syms)}"
    if lhs == 0 and rhs == 0:
      return True, "dimensionally consistent"
    if lhs == 0 or rhs == 0:
      return False, f"unit check error: zero operand in {lhs_expr} vs {rhs_expr}"
    ratio = sp.simplify(lhs / rhs)
    if ratio.has(sp.zoo, sp.nan, sp.oo, -sp.oo):
      return False, f"unit check error: non-finite ratio for {lhs_expr} vs {rhs_expr}"
    # Dimensionless ratio reduces to pure number with no Quantity terms.
    if ratio.has(sp_units.Quantity, Prefix):
      converted = sp_units.convert_to(lhs, rhs)
      if (converted / rhs).has(sp_units.Quantity, Prefix):
        return False, f"dimension mismatch: {lhs_expr} vs {rhs_expr}"
    return True, "dimensionally consistent"
  except ValueError as exc:
    msg = str(exc)
    if msg.startswith("unknown unit symbol:"):
      return False, msg
    return False, f"unit check error: {msg}"
  except Exception as exc:  # pylint: disable=broad-exception-caught
    return False, f"unit check error: {exc}"


def verify_deliverable_bytes(name: str, data: bytes) -> list[str]:
  """Validates format integrity of a deliverable payload in memory."""
  errors: list[str] = []
  if not data:
    return [f"{name}: empty deliverable (0 bytes)"]
  lower = name.lower()
  if lower.endswith(".zip"):
    try:
      with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        bad = zf.testzip()
        if bad is not None:
          errors.append(f"{name}: corrupt zip member {bad}")
        names = zf.namelist()
        if not names:
          errors.append(f"{name}: empty zip archive")
        for member in names:
          if member.endswith("/"):
            continue
          if ".." in Path(member).parts or member.startswith("/"):
            errors.append(f"{name}: unsafe zip member path {member}")
            continue
          inner = zf.read(member)
          if any(
              member.lower().endswith(ext)
              for ext in (".json", ".yaml", ".yml", ".csv", ".py")
          ):
            errors.extend(verify_deliverable_bytes(f"{name}:{member}", inner))
    except zipfile.BadZipFile as exc:
      errors.append(f"{name}: invalid zip archive ({exc})")
  elif lower.endswith(".json"):
    try:
      json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
      errors.append(f"{name}: invalid JSON ({exc})")
  elif lower.endswith((".yaml", ".yml")):
    try:
      yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
      errors.append(f"{name}: invalid YAML ({exc})")
  elif lower.endswith(".csv"):
    try:
      text = data.decode("utf-8")
      rows = list(csv.reader(io.StringIO(text)))
      if not rows:
        errors.append(f"{name}: empty CSV")
    except (UnicodeDecodeError, csv.Error) as exc:
      errors.append(f"{name}: invalid CSV ({exc})")
  elif lower.endswith(".py"):
    try:
      ast.parse(data.decode("utf-8"), filename=name)
    except (UnicodeDecodeError, SyntaxError) as exc:
      errors.append(f"{name}: invalid Python syntax ({exc})")
  elif lower.endswith((".md", ".txt")):
    try:
      text = data.decode("utf-8")
      if not text.strip():
        errors.append(f"{name}: whitespace-only text file")
    except UnicodeDecodeError as exc:
      errors.append(f"{name}: invalid UTF-8 text ({exc})")
  elif lower.endswith(".ifc"):
    try:
      text = data.decode("utf-8")
      if not text.strip():
        errors.append(f"{name}: whitespace-only IFC file")
      elif "ISO-10303-21;" not in text or "END-ISO-10303-21;" not in text:
        errors.append(f"{name}: missing ISO-10303-21 STEP markers")
    except UnicodeDecodeError as exc:
      errors.append(f"{name}: invalid UTF-8 IFC ({exc})")
  elif lower.endswith(".dxf"):
    try:
      text = data.decode("utf-8", errors="replace")
      errors.extend(cad_adapters.verify_dxf_deliverable(text, min_text_entities=0))
    except Exception as exc:  # pylint: disable=broad-exception-caught
      errors.append(f"{name}: invalid DXF ({exc})")
  elif lower.endswith((".step", ".stp")):
    try:
      text = data.decode("utf-8", errors="replace")
      errors.extend(cad_adapters.verify_step_deliverable(text, require_solids=False))
    except Exception as exc:  # pylint: disable=broad-exception-caught
      errors.append(f"{name}: invalid STEP ({exc})")
  elif lower.endswith(".fcstd"):
    try:
      with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        if "Document.xml" not in zf.namelist():
          errors.append(f"{name}: FCStd missing Document.xml")
    except zipfile.BadZipFile as exc:
      errors.append(f"{name}: invalid FCStd ZIP ({exc})")
  elif lower.endswith(".pdf"):
    if not data.lstrip().startswith(b"%PDF-"):
      errors.append(f"{name}: invalid PDF header (missing %PDF-)")
  elif lower.endswith(".png"):
    png_errs, _ = cad_adapters.verify_png_bytes(data, label=name)
    errors.extend(png_errs)
  elif lower.endswith(".ply"):
    try:
      res = cad_adapters.parse_ply_artifact(data)
      if not res.get("ok"):
        errors.append(str(res.get("error") or f"{name}: invalid PLY"))
    except Exception as exc:  # pylint: disable=broad-exception-caught
      errors.append(f"{name}: invalid PLY ({exc})")
  elif lower.endswith(".xlsx"):
    try:
      with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        if "xl/workbook.xml" not in zf.namelist():
          errors.append(f"{name}: XLSX missing xl/workbook.xml")
    except zipfile.BadZipFile as exc:
      errors.append(f"{name}: invalid XLSX archive ({exc})")
  return errors


def verify_deliverables(paths: Sequence[str | Path]) -> list[str]:
  """Validates existence, non-emptiness, and format integrity of output files."""
  errors: list[str] = []
  for raw_path in paths:
    p = Path(raw_path)
    if not p.exists():
      errors.append(f"{p}: missing deliverable")
      continue
    if p.is_dir():
      entries = list(p.rglob("*"))
      if not any(e.is_file() for e in entries):
        errors.append(f"{p}: deliverable directory contains no files")
      continue
    try:
      data = p.read_bytes()
    except OSError as exc:
      errors.append(f"{p}: unreadable deliverable ({exc})")
      continue
    errors.extend(verify_deliverable_bytes(str(p), data))
  return errors


def _extract_var_names(spec: dict[str, Any], n_vars: int) -> list[str]:
  names = spec.get("var_names")
  if isinstance(names, (list, tuple)) and len(names) == n_vars:
    return [str(n) for n in names]
  return [f"x{i}" for i in range(n_vars)]


def _normalize_objective(
    raw_obj: float,
    spec: dict[str, Any],
) -> float:
  """Maps raw objective value to normalized `O` in `[0, 1]`."""
  if callable(spec.get("objective_to_O")):
    return min(1.0, max(0.0, float(spec["objective_to_O"](raw_obj))))
  sense = str(spec.get("sense", "min")).lower()
  certified = spec.get("certified_bound")
  if certified is not None:
    bound = _finite_float(certified, "certified_bound")
    if sense == "min":
      if raw_obj <= 0.0:
        return 1.0 if raw_obj <= bound else 0.0
      if bound <= 0.0:
        return 0.0
      return min(1.0, max(0.0, bound / raw_obj))
    if bound <= 0.0:
      return 0.0
    return min(1.0, max(0.0, raw_obj / bound))
  worst = spec.get("worst_bound")
  best = spec.get("best_bound")
  if worst is not None and best is not None:
    w = _finite_float(worst, "worst_bound")
    b = _finite_float(best, "best_bound")
    if abs(b - w) > 1e-12:
      return min(1.0, max(0.0, (raw_obj - w) / (b - w)))
  return min(1.0, max(0.0, raw_obj))


def evaluate_raw_objective(spec: dict[str, Any], x: Sequence[float]) -> float:
  """Computes raw objective scalar from linear `c`, callable, or SymPy expr."""
  arr = np.asarray(x, dtype=float)
  var_names = _extract_var_names(spec, len(arr))
  if callable(spec.get("objective_fn")):
    return _finite_float(spec["objective_fn"](arr), "objective_fn(x)")
  if isinstance(spec.get("objective_expr"), str):
    fn = compile_sympy_expr(spec["objective_expr"], var_names)
    return _finite_float(fn(arr), "objective_expr(x)")
  if spec.get("c") is not None:
    c = np.asarray(spec["c"], dtype=float)
    val = float(np.dot(c, arr)) + float(spec.get("c0", 0.0))
    return _finite_float(val, "c @ x")
  raise ValueError("problem spec must define 'c', 'objective_fn', or 'objective_expr'")


def verify_problem(
    spec: dict[str, Any],
    x: Sequence[float],
    *,
    deliverable_paths: Sequence[str | Path] | None = None,
) -> VerificationResult:
  """Deterministically verifies all constraints and computes PELE score `s`."""
  arr = np.asarray(x, dtype=float)
  if arr.ndim != 1 or arr.size == 0 or not np.all(np.isfinite(arr)):
    raise ValueError("candidate vector x must be non-empty 1-D finite floats")

  n_vars = int(arr.size)
  var_names = _extract_var_names(spec, n_vars)
  ineq_tol = float(spec.get("ineq_tol", DEFAULT_INEQ_TOL))
  eq_tol = float(spec.get("eq_tol", DEFAULT_EQ_TOL))
  int_tol = float(spec.get("int_tol", DEFAULT_INT_TOL))

  total = 0
  satisfied = 0
  hard_failed = False
  margins: list[float] = []
  violations: list[str] = []

  def record(name: str, margin: float, ok: bool, hard: bool = True) -> None:
    nonlocal total, satisfied, hard_failed
    total += 1
    margins.append(margin)
    if ok:
      satisfied += 1
    else:
      if hard:
        hard_failed = True
      violations.append(f"{name}: margin={margin:.6g}")

  # 1. Variable bounds
  bounds = spec.get("bounds")
  if bounds is not None:
    if len(bounds) != n_vars:
      raise ValueError(f"bounds length {len(bounds)} != n_vars {n_vars}")
    for i, b in enumerate(bounds):
      lb, ub = b
      vname = var_names[i]
      if lb is not None and math.isfinite(float(lb)):
        margin = float(arr[i] - float(lb))
        record(f"bound_lb[{vname}]", margin, margin >= -ineq_tol, hard=True)
      if ub is not None and math.isfinite(float(ub)):
        margin = float(float(ub) - arr[i])
        record(f"bound_ub[{vname}]", margin, margin >= -ineq_tol, hard=True)

  # 2. Linear inequality constraints: A_ub @ x <= b_ub
  if spec.get("A_ub") is not None and spec.get("b_ub") is not None:
    a_ub = np.asarray(spec["A_ub"], dtype=float)
    b_ub = np.asarray(spec["b_ub"], dtype=float)
    if a_ub.ndim == 1:
      a_ub = a_ub.reshape(1, -1)
    if a_ub.shape[1] != n_vars or a_ub.shape[0] != b_ub.shape[0]:
      raise ValueError("A_ub / b_ub dimension mismatch")
    slacks = b_ub - (a_ub @ arr)
    for row_idx, slack in enumerate(slacks):
      m = float(slack)
      record(f"lin_ineq[{row_idx}]", m, m >= -ineq_tol, hard=True)

  # 3. Linear equality constraints: A_eq @ x == b_eq
  if spec.get("A_eq") is not None and spec.get("b_eq") is not None:
    a_eq = np.asarray(spec["A_eq"], dtype=float)
    b_eq = np.asarray(spec["b_eq"], dtype=float)
    if a_eq.ndim == 1:
      a_eq = a_eq.reshape(1, -1)
    if a_eq.shape[1] != n_vars or a_eq.shape[0] != b_eq.shape[0]:
      raise ValueError("A_eq / b_eq dimension mismatch")
    residuals = np.abs((a_eq @ arr) - b_eq)
    for row_idx, res in enumerate(residuals):
      m = float(eq_tol - res)
      record(f"lin_eq[{row_idx}]", m, float(res) <= eq_tol, hard=True)

  # 4. Integrality constraints
  integrality = spec.get("integrality")
  if integrality is not None:
    for i, kind in enumerate(integrality):
      if int(kind) in (1, 3):
        err = abs(float(arr[i]) - round(float(arr[i])))
        record(f"integrality[{var_names[i]}]", int_tol - err, err <= int_tol, hard=True)

  # 5. Discrete allowed sets (e.g. standard wire gauges or structural sections)
  discrete_sets = spec.get("discrete_sets") or {}
  for idx_raw, allowed in discrete_sets.items():
    idx = int(idx_raw)
    vals = [float(v) for v in allowed]
    err = min(abs(float(arr[idx]) - v) for v in vals)
    record(f"discrete[{var_names[idx]}]", int_tol - err, err <= int_tol, hard=True)

  # 6. Nonlinear constraints: callables or SymPy expressions
  for c_idx, con in enumerate(spec.get("nonlinear_constraints") or []):
    kind = str(con.get("type", "ineq")).lower()
    hard = bool(con.get("hard", True))
    cname = str(con.get("name") or f"nl_{kind}[{c_idx}]")
    if callable(con.get("fn")):
      val = _finite_float(con["fn"](arr), cname)
    elif isinstance(con.get("expr"), str):
      fn = compile_sympy_expr(con["expr"], var_names)
      val = _finite_float(fn(arr), cname)
    else:
      raise ValueError(f"constraint {cname} missing callable 'fn' or SymPy 'expr'")
    if kind == "ineq":
      # Convention: g(x) <= 0 is feasible -> margin = -g(x)
      margin = -val
      record(cname, margin, margin >= -ineq_tol, hard=hard)
    elif kind == "eq":
      err = abs(val)
      record(cname, eq_tol - err, err <= eq_tol, hard=hard)
    else:
      raise ValueError(f"unsupported constraint type {kind!r}")

  # 7. Deliverable validation (if requested)
  deliverable_errors: list[str] = []
  if deliverable_paths:
    deliverable_errors = verify_deliverables(deliverable_paths)
    if deliverable_errors:
      hard_failed = True
      violations.extend(deliverable_errors)

  p_val = (satisfied / total) if total > 0 else 1.0
  g_val = 0 if hard_failed else 1
  min_margin = min(margins) if margins else 0.0

  raw_obj = evaluate_raw_objective(spec, arr)
  o_val = _normalize_objective(raw_obj, spec)
  o_naive = float(spec.get("O_naive", 0.0))
  score = compute_score(p_val, g_val, o_val, o_naive)

  return VerificationResult(
      feasible=(g_val == 1),
      G=score.G,
      p=score.p,
      satisfied=satisfied,
      total_constraints=total,
      min_margin=min_margin,
      raw_objective=raw_obj,
      O=score.O,
      O_naive=score.O_naive,
      O_prime=score.O_prime,
      s=score.s,
      violations=violations,
      deliverable_errors=deliverable_errors,
  )


_DEFAULT_MAX_ZIP_BYTES = 25 * 1024 * 1024
_DEFAULT_MAX_ZIP_FILES = 200
_PLACEHOLDER_WORD_RE = re.compile(
    r"\b(?:TBD|TBA|XXX|TODO|FIXME)\b"
    r"|<\s*fill\b[^>]*>"
    r"|(?:(?<!\w)[+-])?\b(?:NaN|nan|Inf|Infinity)\b",
    re.IGNORECASE,
)
_PLACEHOLDER_CASE_SENSITIVE_RE = re.compile(
    r"\b(?:TBD|TBA|XXX|TODO|FIXME)\b"
    r"|<\s*fill[^>]*>"
    r"|(?:(?<!\w)[+-])?\b(?:NaN|nan|Inf|Infinity)\b"
)
_ADOPTED_CODE_RE = re.compile(
    r"\b(?:IBC|IFC|IMC|IPC|IECC|NEC|NFPA|ASCE|ASHRAE|ASTM|ACI|AISC|IEEE|ANSI|OSHA|SMACNA|UFGS|TIA|NEMA|UL|ISO|AASHTO)\b",
    re.IGNORECASE,
)


def _is_stray_archive_member(member: str, allowed_zips: set[str]) -> str | None:
  parts = Path(member).parts
  name = Path(member).name
  if "__MACOSX" in parts or "__pycache__" in parts:
    return f"stray metadata/cache entry {member}"
  if name in (".DS_Store", "Thumbs.db") or name.startswith("~$"):
    return f"stray OS/office temp file {member}"
  if name.endswith((".pyc", ".pyo", ".tmp")):
    return f"stray build/temp file {member}"
  if member.lower().endswith(".zip") and member not in allowed_zips:
    return f"unexpected nested zip {member}"
  return None


def verify_archive_package(
    zip_path: str | Path,
    expected_members: Sequence[str] | None = None,
    max_bytes: int = _DEFAULT_MAX_ZIP_BYTES,
    max_files: int = _DEFAULT_MAX_ZIP_FILES,
) -> list[str]:
  """Validates zip readability, size/file limits, member paths, and inner formats."""
  p = Path(zip_path)
  if not p.exists() or not p.is_file():
    return [f"{p}: missing archive package"]
  size = p.stat().st_size
  if size <= 0:
    return [f"{p}: empty archive (0 bytes)"]
  errors: list[str] = []
  if size > max_bytes:
    errors.append(f"{p}: archive size {size} exceeds limit {max_bytes} bytes")
  allowed_zips = {
      m for m in (expected_members or []) if m.lower().endswith(".zip")
  }
  try:
    with zipfile.ZipFile(p, "r") as zf:
      bad = zf.testzip()
      if bad is not None:
        errors.append(f"{p}: corrupt zip member {bad}")
      all_names = zf.namelist()
      file_members = [m for m in all_names if not m.endswith("/")]
      if not file_members:
        errors.append(f"{p}: archive contains no files")
      if len(file_members) > max_files:
        errors.append(
            f"{p}: archive has {len(file_members)} files, exceeds limit {max_files}"
        )
      for member in file_members:
        if (
            ".." in Path(member).parts
            or member.startswith("/")
            or "\\" in member
        ):
          errors.append(f"{p}: unsafe zip member path {member}")
          continue
        stray_reason = _is_stray_archive_member(member, allowed_zips)
        if stray_reason:
          errors.append(f"{p}: {stray_reason}")
          continue
        inner = zf.read(member)
        if len(inner) == 0:
          errors.append(f"{p}:{member}: empty deliverable (0 bytes)")
          continue
        lower_member = member.lower()
        if lower_member.endswith((".xlsx", ".docx")):
          try:
            with zipfile.ZipFile(io.BytesIO(inner), "r") as inner_zf:
              inner_bad = inner_zf.testzip()
              if inner_bad is not None:
                errors.append(
                    f"{p}:{member}: corrupt OOXML archive member {inner_bad}"
                )
              elif not inner_zf.namelist():
                errors.append(f"{p}:{member}: empty OOXML archive")
          except zipfile.BadZipFile as exc:
            errors.append(f"{p}:{member}: invalid OOXML archive ({exc})")
        elif any(
            lower_member.endswith(ext)
            for ext in (".json", ".yaml", ".yml", ".csv", ".py", ".md", ".txt")
        ):
          errors.extend(verify_deliverable_bytes(f"{p}:{member}", inner))
      if expected_members:
        for pat in expected_members:
          if not any(
              m == pat or fnmatch.fnmatch(m, pat) for m in file_members
          ):
            errors.append(f"{p}: missing expected member {pat!r}")
  except zipfile.BadZipFile as exc:
    errors.append(f"{p}: invalid zip archive ({exc})")
  return errors


def _extract_docx_text(docx_path: Path) -> tuple[str, list[str]]:
  """Extracts text from a .docx via python-docx or pure-Python XML fallback."""
  try:
    import docx  # type: ignore  # pylint: disable=import-outside-toplevel

    document = docx.Document(str(docx_path))
    chunks: list[str] = [par.text for par in document.paragraphs if par.text]
    for tbl in document.tables:
      for row in tbl.rows:
        for cell in row.cells:
          if cell.text:
            chunks.append(cell.text)
    return "\n".join(chunks), []
  except ImportError:
    pass
  except Exception as exc:  # pylint: disable=broad-exception-caught
    return "", [f"{docx_path}: python-docx failed to read document ({exc})"]

  try:
    with zipfile.ZipFile(docx_path, "r") as zf:
      if "word/document.xml" not in zf.namelist():
        return "", [f"{docx_path}: missing word/document.xml"]
      xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    texts = [elem.text for elem in root.iter() if elem.text and elem.text.strip()]
    return "\n".join(texts), []
  except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
    return "", [f"{docx_path}: unreadable docx archive ({exc})"]


def verify_docx_readable(
    docx_path: str | Path,
    required_headings: Sequence[str] | None = None,
) -> list[str]:
  """Verifies .docx readability and optional required headings."""
  p = Path(docx_path)
  if not p.exists() or not p.is_file():
    return [f"{p}: missing docx deliverable"]
  if p.stat().st_size <= 0:
    return [f"{p}: empty docx file (0 bytes)"]
  text, errors = _extract_docx_text(p)
  if errors:
    return errors
  if not text.strip():
    return [f"{p}: docx contains no readable text"]
  if required_headings:
    lower_text = text.lower()
    for heading in required_headings:
      if heading.lower() not in lower_text:
        errors.append(f"{p}: missing required heading {heading!r}")
  return errors


def verify_single_target_docx(
    search_root: str | Path,
    expected_filename: str,
) -> list[str]:
  """Enforces a single exact readable .docx deliverable in `search_root`."""
  root = Path(search_root)
  if not root.exists():
    return [f"{root}: search root does not exist"]
  all_docx = [
      p for p in sorted(root.rglob("*")) if p.is_file() and p.suffix.lower() == ".docx"
  ]
  errors: list[str] = []
  temp_locks = [p for p in all_docx if p.name.startswith("~$")]
  for lock in temp_locks:
    errors.append(f"{lock}: stray temporary office lock file")
  real_docx = [p for p in all_docx if not p.name.startswith("~$")]
  if not real_docx:
    errors.append(f"{root}: missing expected docx {expected_filename!r}")
    return errors
  if len(real_docx) > 1:
    rels = [str(p.relative_to(root).as_posix()) for p in real_docx]
    errors.append(
        f"{root}: expected exactly 1 .docx deliverable, found {len(real_docx)}: {rels}"
    )
    return errors

  target = real_docx[0]
  rel = target.relative_to(root).as_posix()
  expected_norm = expected_filename.replace("\\", "/").lstrip("./")
  matched = (
      (rel == expected_norm or rel.endswith("/" + expected_norm))
      if "/" in expected_norm
      else (target.name == expected_norm)
  )
  if not matched:
    errors.append(
        f"{target}: unexpected docx name {rel!r}, expected {expected_norm!r}"
    )
    return errors
  errors.extend(verify_docx_readable(target))
  return errors


def _read_scannable_text(item: str | Path) -> list[tuple[str, str]]:
  """Returns `(label, text)` pairs for a file path or raw text string."""
  if isinstance(item, Path) or (
      isinstance(item, str)
      and "\n" not in item
      and len(item) < 512
      and Path(item).exists()
      and Path(item).is_file()
  ):
    p = Path(item)
    low = p.name.lower()
    if low.endswith(".docx"):
      txt, _ = _extract_docx_text(p)
      return [(str(p), txt)]
    if low.endswith(".xlsx"):
      return [(str(p), "\n".join(_read_xlsx_text_cells(p)))]
    if low.endswith(".zip"):
      out: list[tuple[str, str]] = []
      try:
        with zipfile.ZipFile(p, "r") as zf:
          for m in zf.namelist():
            if m.endswith("/"):
              continue
            if any(
                m.lower().endswith(ext)
                for ext in (".md", ".txt", ".csv", ".json", ".yaml", ".yml")
            ):
              out.append(
                  (f"{p}:{m}", zf.read(m).decode("utf-8", "replace"))
              )
      except zipfile.BadZipFile:
        pass
      return out
    try:
      return [(str(p), p.read_text(encoding="utf-8", errors="replace"))]
    except OSError:
      return []
  return [("text", str(item))]


def scan_placeholders(paths_or_texts: str | Path | Iterable[str | Path]) -> list[str]:
  """Detects unexpanded placeholders (TBD, TBA, XXX, TODO, FIXME, <fill, NaN, Inf)."""
  items: Iterable[str | Path] = (
      [paths_or_texts]
      if isinstance(paths_or_texts, (str, Path))
      else paths_or_texts
  )
  findings: list[str] = []
  for item in items:
    for label, text in _read_scannable_text(item):
      for m in _PLACEHOLDER_CASE_SENSITIVE_RE.finditer(text):
        tok = m.group(0)
        # Allow lowercase 'inf' only if not standalone numeric token; pattern already checks case for Inf.
        findings.append(f"{label}: placeholder token {tok!r} at offset {m.start()}")
      for m in re.finditer(r"\b(?:tbd|tba|todo|fixme)\b|<\s*fill[^>]*>", text, re.I):
        tok = m.group(0)
        if not any(f"offset {m.start()}" in f and label in f for f in findings):
          findings.append(f"{label}: placeholder token {tok!r} at offset {m.start()}")
  return findings


def check_verbatim_overlap(
    text: str,
    reference_texts: Sequence[str],
    min_words: int = 16,
) -> list[str]:
  """Detects >= `min_words` verbatim n-gram copies against reference texts."""
  if min_words < 1 or not text or not reference_texts:
    return []
  tokens = re.findall(r"[a-z0-9]+", text.lower())
  if len(tokens) < min_words:
    return []

  ref_ngrams: dict[tuple[str, ...], int] = {}
  for ref_idx, ref in enumerate(reference_texts):
    rtoks = re.findall(r"[a-z0-9]+", (ref or "").lower())
    for i in range(len(rtoks) - min_words + 1):
      ng = tuple(rtoks[i : i + min_words])
      ref_ngrams.setdefault(ng, ref_idx)

  if not ref_ngrams:
    return []

  hits: list[tuple[int, int, int]] = []
  for i in range(len(tokens) - min_words + 1):
    ng = tuple(tokens[i : i + min_words])
    ref_idx = ref_ngrams.get(ng)
    if ref_idx is not None:
      if hits and hits[-1][2] == ref_idx and i <= hits[-1][1]:
        prev_start, _, _ = hits[-1]
        hits[-1] = (prev_start, i + min_words, ref_idx)
      else:
        hits.append((i, i + min_words, ref_idx))

  return [
      (
          f"verbatim overlap ({end - start} words >= {min_words}) with "
          f"reference[{ref_idx}]: {' '.join(tokens[start : min(end, start + min_words)])!r}"
      )
      for start, end, ref_idx in hits
  ]


def _load_register_rows(rows_or_path: Any) -> tuple[list[dict[str, Any]], list[str]]:
  if isinstance(rows_or_path, (str, Path)):
    p = Path(rows_or_path)
    if not p.exists():
      return [], [f"{p}: missing register file"]
    if p.suffix.lower() == ".csv":
      with p.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        return [dict(r) for r in reader], []
    if p.suffix.lower() == ".xlsx":
      sheets = _read_xlsx_sheets(p)
      if not sheets:
        return [], [f"{p}: unreadable or empty xlsx register"]
      sheet_name = next(
          (name for name in sheets if name.strip().lower() == "register"),
          next(
              (name for name in sheets if "register" in name.strip().lower()),
              next(iter(sheets)),
          ),
      )
      grid = sheets[sheet_name]
      if not grid:
        return [], [f"{p}:{sheet_name}: empty Register sheet"]
      headers = [str(h or "").strip() for h in grid[0]]
      loaded: list[dict[str, Any]] = []
      for r in grid[1:]:
        if not any(str(v or "").strip() for v in r):
          continue
        loaded.append(
            {
                headers[i]: (r[i] if i < len(r) else "")
                for i in range(len(headers))
                if headers[i]
            }
        )
      return loaded, []
    return [], [f"{p}: unsupported register format {p.suffix}"]
  return [dict(r) for r in rows_or_path], []


def _normalize_doc_token(name: str) -> str:
  base = Path(name.strip()).name.lower()
  return re.sub(r"\s+", " ", base)


def _bounded_doc_contains(needle: str, haystack: str) -> bool:
  if len(needle) < 4 or not haystack:
    return False
  pattern = rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])"
  return re.search(pattern, haystack) is not None


def _doc_matches(cited: str, candidates: Iterable[str]) -> bool:
  c_norm = _normalize_doc_token(cited)
  c_stem = Path(c_norm).stem
  if not c_norm:
    return False
  for cand in candidates:
    t_norm = _normalize_doc_token(str(cand))
    t_stem = Path(t_norm).stem
    if not t_norm:
      continue
    if c_norm == t_norm or (c_stem and t_stem and c_stem == t_stem):
      return True
    if _bounded_doc_contains(t_stem, c_norm):
      return True
    if _bounded_doc_contains(c_stem, t_norm):
      return True
  return False


def _normalize_reg_key(key: Any) -> str:
  return re.sub(r"[\s/_-]+", "_", str(key or "").strip().lower()).strip("_")


def audit_constraint_register(
    rows: Sequence[dict[str, Any]] | str | Path,
    workspace_docs: Iterable[str] | None = None,
    superseded_docs: Iterable[str] | None = None,
    required_cols: Sequence[str] | None = None,
    max_rows: int | None = None,
    min_precision: float = 0.60,
) -> dict[str, Any]:
  """Audits constraint register schema, 1-req-per-row rule, placeholders, doc existence, and superseded bans."""
  loaded_rows, load_errors = _load_register_rows(rows)
  errors: list[str] = list(load_errors)
  warnings: list[str] = []
  if load_errors:
    return {
        "ok": False,
        "errors": errors,
        "warnings": warnings,
        "rows_checked": 0,
        "valid_rows": 0,
        "precision": 0.0,
        "superseded_hits": [],
        "multi_clause_rows": [],
        "missing_docs": [],
        "placeholder_rows": [],
    }

  checked = loaded_rows[:max_rows] if max_rows is not None else loaded_rows
  if not checked:
    errors.append("constraint register has 0 rows")
    return {
        "ok": False,
        "errors": errors,
        "warnings": warnings,
        "rows_checked": 0,
        "valid_rows": 0,
        "precision": 0.0,
        "superseded_hits": [],
        "multi_clause_rows": [],
        "missing_docs": [],
        "placeholder_rows": [],
    }

  raw_cols_lower = set().union(
      *({str(k).strip().lower() for k in r.keys() if k is not None} for r in checked)
  )
  norm_cols = set().union(
      *({_normalize_reg_key(k) for k in r.keys() if k is not None} for r in checked)
  )
  if required_cols:
    missing_cols = [
        c
        for c in required_cols
        if str(c).strip().lower() not in raw_cols_lower
        and _normalize_reg_key(c) not in norm_cols
    ]
    if missing_cols:
      errors.append(f"missing required register columns: {missing_cols}")

  ws_list = [str(d) for d in (workspace_docs or ())]
  sup_list = [str(d) for d in (superseded_docs or ())]
  superseded_hits: list[str] = []
  multi_clause_rows: list[int] = []
  missing_docs: list[str] = []
  placeholder_rows: list[int] = []
  valid_rows = 0

  for idx, row in enumerate(checked):
    row_ok = True
    norm_row: dict[str, Any] = {}
    for raw_k, raw_v in row.items():
      if raw_k is None:
        continue
      k_low = str(raw_k).strip().lower()
      k_norm = _normalize_reg_key(raw_k)
      if k_low and (k_low not in norm_row or norm_row[k_low] in (None, "")):
        norm_row[k_low] = raw_v
      if k_norm and (k_norm not in norm_row or norm_row[k_norm] in (None, "")):
        norm_row[k_norm] = raw_v

    doc = str(
        norm_row.get("document")
        or norm_row.get("doc")
        or norm_row.get("source")
        or ""
    ).strip()
    clause = str(
        norm_row.get("clause")
        or norm_row.get("section")
        or ""
    ).strip()
    req = str(
        norm_row.get("requirement")
        or norm_row.get("description")
        or ""
    ).strip()
    val = str(norm_row.get("value") or "").strip()
    status = str(
        norm_row.get("status")
        or norm_row.get("disposition")
        or ""
    ).strip().lower()

    # 1. Empty or placeholder check
    row_text = " ".join(str(v or "") for v in row.values())
    if not doc or (not clause and not req) or scan_placeholders([row_text]):
      row_ok = False
      placeholder_rows.append(idx)

    # 2. 1-requirement-per-row check (multi-clause / multi-value packing)
    multi_clause = (
        (";" in clause or "|" in clause or "\n" in clause)
        or (";" in val or "|" in val or "\n" in val)
        or len(re.findall(r"\b(?:section|clause|art(?:icle)?\.?)\s+\d", clause, re.I)) > 1
        or bool(re.search(r"\(\d+\).*\(\d+\)", req))
        or len([seg for seg in req.split(";") if len(seg.strip()) > 15]) > 1
    )
    if multi_clause:
      row_ok = False
      multi_clause_rows.append(idx)

    # 3. Superseded/cancelled document ban as governing authority
    explicitly_superseded = any(
        tok in status for tok in ("superseded", "cancelled", "canceled", "rejected", "void")
    )
    if not explicitly_superseded and doc:
      if (sup_list and _doc_matches(doc, sup_list)) or re.search(
          r"\b(?:superseded|cancelled|canceled|obsolete|void)\b", doc, re.I
      ):
        row_ok = False
        superseded_hits.append(f"row[{idx}] cites superseded document {doc!r}")

    # 4. Workspace document existence
    if ws_list and doc:
      if not _doc_matches(doc, ws_list) and not _ADOPTED_CODE_RE.search(doc):
        row_ok = False
        missing_docs.append(f"row[{idx}]={doc}")

    if row_ok:
      valid_rows += 1

  precision = valid_rows / len(checked)
  if superseded_hits:
    errors.extend(superseded_hits)
  if multi_clause_rows:
    warnings.append(f"multi-clause packing in rows {multi_clause_rows[:10]}")
  if placeholder_rows:
    warnings.append(f"empty/placeholder fields in rows {placeholder_rows[:10]}")
  if missing_docs:
    warnings.append(f"unmatched documents: {missing_docs[:10]}")
  if precision < min_precision:
    errors.append(
        f"register precision {precision:.3f} below floor {min_precision:.3f}"
    )

  return {
      "ok": len(errors) == 0,
      "errors": errors,
      "warnings": warnings,
      "rows_checked": len(checked),
      "valid_rows": valid_rows,
      "precision": round(precision, 6),
      "superseded_hits": superseded_hits,
      "multi_clause_rows": multi_clause_rows,
      "missing_docs": missing_docs,
      "placeholder_rows": placeholder_rows,
  }


def verify_design_basis_md(
    md_text: str | Path,
    required_json_keys: Sequence[str] | None = None,
    required_markers: Sequence[str] | None = None,
) -> list[str]:
  """Validates design_basis.md fenced JSON block, required keys/markers, and placeholders."""
  if isinstance(md_text, Path):
    if not md_text.exists():
      return [f"{md_text}: missing markdown file"]
    text = md_text.read_text(encoding="utf-8", errors="replace")
    label = str(md_text)
  else:
    text = str(md_text)
    label = "design_basis.md"
  if not text.strip():
    return [f"{label}: empty markdown"]

  errors = scan_placeholders([text])
  json_blocks = re.findall(r"```json\s*\n(.*?)\n```", text, flags=re.S | re.I)
  if not json_blocks:
    errors.append(f"{label}: missing fenced ```json block")
  else:
    parsed_dicts: list[dict[str, Any]] = []
    for idx, block in enumerate(json_blocks):
      try:
        obj = json.loads(
            block,
            parse_constant=lambda c: (_ for _ in ()).throw(
                ValueError(f"non-finite JSON constant {c}")
            ),
        )
        if isinstance(obj, dict):
          parsed_dicts.append(obj)
      except ValueError as exc:
        errors.append(f"{label}: invalid JSON block[{idx}] ({exc})")
    if required_json_keys:
      if not parsed_dicts:
        errors.append(f"{label}: no JSON object block found for required keys")
      else:
        combined_keys = set().union(*(d.keys() for d in parsed_dicts))
        missing = [k for k in required_json_keys if k not in combined_keys]
        if missing:
          errors.append(f"{label}: missing required JSON keys {missing}")
  if required_markers:
    for marker in required_markers:
      if marker not in text:
        errors.append(f"{label}: missing required marker {marker!r}")
  return errors


def _col_letter_to_idx(col: str) -> int:
  idx = 0
  for ch in col.upper():
    if "A" <= ch <= "Z":
      idx = idx * 26 + (ord(ch) - ord("A") + 1)
  return idx - 1


def _read_xlsx_sheets(xlsx_path: Path) -> dict[str, list[list[Any]]]:
  """Reads raw cell values/formulas per sheet via openpyxl or pure-Python XML."""
  try:
    import openpyxl  # type: ignore  # pylint: disable=import-outside-toplevel

    wb = openpyxl.load_workbook(str(xlsx_path), data_only=False, read_only=True)
    out: dict[str, list[list[Any]]] = {}
    for name in wb.sheetnames:
      ws = wb[name]
      out[name] = [list(row) for row in ws.iter_rows(values_only=True)]
    wb.close()
    return out
  except ImportError:
    pass
  except Exception:  # pylint: disable=broad-exception-caught
    return {}

  try:
    with zipfile.ZipFile(xlsx_path, "r") as zf:
      names = set(zf.namelist())
      if "xl/workbook.xml" not in names:
        return {}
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
            rels_map[rid] = (
                clean_tgt if clean_tgt.startswith("xl/") else f"xl/{clean_tgt}"
            )

      sheet_entries: list[tuple[str, str]] = []
      for elem in wb_root.iter():
        if elem.tag.endswith("}sheet") or elem.tag == "sheet":
          sname = elem.attrib.get("name", "")
          rid = next((v for k, v in elem.attrib.items() if k.endswith("}id") or k == "r:id"), "")
          target = rels_map.get(rid, "")
          if sname and target in names:
            sheet_entries.append((sname, target))

      result: dict[str, list[list[Any]]] = {}
      for sname, spath in sheet_entries:
        sroot = ET.fromstring(zf.read(spath))
        rows_out: list[list[Any]] = []
        for row_el in sroot.iter():
          if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
            continue
          row_vals: dict[int, Any] = {}
          max_c = -1
          for cell in row_el:
            if not (cell.tag.endswith("}c") or cell.tag == "c"):
              continue
            ref = cell.attrib.get("r", "")
            col_letters = "".join(ch for ch in ref if ch.isalpha())
            c_idx = _col_letter_to_idx(col_letters) if col_letters else (max_c + 1)
            max_c = max(max_c, c_idx)
            ctype = cell.attrib.get("t", "")
            f_el = next((ch for ch in cell if ch.tag.endswith("}f") or ch.tag == "f"), None)
            v_el = next((ch for ch in cell if ch.tag.endswith("}v") or ch.tag == "v"), None)
            is_el = next((ch for ch in cell if ch.tag.endswith("}is") or ch.tag == "is"), None)
            if f_el is not None and (f_el.text is not None or f_el.attrib):
              row_vals[c_idx] = "=" + (f_el.text or "")
            elif ctype == "s" and v_el is not None and v_el.text is not None:
              s_idx = int(v_el.text)
              row_vals[c_idx] = shared[s_idx] if 0 <= s_idx < len(shared) else ""
            elif ctype == "inlineStr" and is_el is not None:
              row_vals[c_idx] = "".join(t.text or "" for t in is_el.iter() if t.tag.endswith("}t") or t.tag == "t")
            elif v_el is not None and v_el.text is not None:
              txt = v_el.text
              try:
                row_vals[c_idx] = int(txt) if txt.isdigit() else float(txt)
              except ValueError:
                row_vals[c_idx] = txt
            else:
              row_vals[c_idx] = None
          if max_c >= 0:
            rows_out.append([row_vals.get(i) for i in range(max_c + 1)])
        result[sname] = rows_out
      return result
  except (zipfile.BadZipFile, ET.ParseError, OSError):
    return {}


def _read_xlsx_text_cells(xlsx_path: Path) -> list[str]:
  sheets = _read_xlsx_sheets(xlsx_path)
  texts: list[str] = []
  for rows in sheets.values():
    for row in rows:
      for val in row:
        if val is not None:
          texts.append(str(val))
  return texts


def verify_xlsx_contract(
    xlsx_path: str | Path,
    require_formulas_cols: dict[str, Sequence[str | int]] | None = None,
    forbid_formulas_sheets: Sequence[str] | None = None,
    check_formula_errors: bool = True,
) -> list[str]:
  """Validates .xlsx readability, formula errors, and live-formula vs stored-value contracts."""
  p = Path(xlsx_path)
  if not p.exists() or not p.is_file():
    return [f"{p}: missing xlsx deliverable"]
  if p.stat().st_size <= 0:
    return [f"{p}: empty xlsx file (0 bytes)"]
  info = cad_adapters.inspect_xlsx_workbook(p)
  if not info.get("ok") and not info.get("sheets_formulas"):
    return [str(info.get("error") or f"{p}: unreadable or empty xlsx workbook")]
  if info.get("is_legacy_xls"):
    return []
  sheets = info.get("sheets_formulas") or _read_xlsx_sheets(p)
  if not sheets:
    return [f"{p}: unreadable or empty xlsx workbook"]

  errors: list[str] = []
  if check_formula_errors:
    for ferr in info.get("formula_errors") or []:
      errors.append(f"{p}:{ferr}")
  if require_formulas_cols:
    for sname, cols in require_formulas_cols.items():
      if sname not in sheets:
        errors.append(f"{p}: missing required sheet {sname!r}")
        continue
      grid = sheets[sname]
      if len(grid) < 2:
        errors.append(f"{p}:{sname}: no data rows for formula check")
        continue
      headers = [str(h or "").strip() for h in grid[0]]
      col_indices: list[tuple[str, int]] = []
      for col in cols:
        if isinstance(col, int):
          col_indices.append((str(col), col))
        elif col in headers:
          col_indices.append((col, headers.index(col)))
        else:
          errors.append(f"{p}:{sname}: missing required formula column {col!r}")
      for r_idx, row in enumerate(grid[1:], start=2):
        if not any(v is not None and str(v).strip() != "" for v in row):
          continue
        for cname, c_idx in col_indices:
          val = row[c_idx] if c_idx < len(row) else None
          if not (isinstance(val, str) and val.startswith("=")):
            errors.append(
                f"{p}:{sname} row {r_idx} col {cname!r}: expected live '=' formula, got {val!r}"
            )

  if forbid_formulas_sheets:
    forbid_all = "*" in forbid_formulas_sheets
    targets = list(sheets.keys()) if forbid_all else list(forbid_formulas_sheets)
    for sname in targets:
      if sname not in sheets:
        if not forbid_all:
          errors.append(f"{p}: missing sheet {sname!r}")
        continue
      for r_idx, row in enumerate(sheets[sname], start=1):
        for c_idx, val in enumerate(row, start=1):
          if isinstance(val, str) and val.startswith("="):
            errors.append(
                f"{p}:{sname} R{r_idx}C{c_idx}: forbidden formula {val!r} (stored values required)"
            )
  return errors


def verify_dxf_text_entities(
    dxf_path: str | Path,
    min_text_entities: int = 1,
    required_layers: Sequence[str] | None = None,
    min_geometry_entities: int = 0,
    check_unit_consistency: bool = False,
) -> list[str]:
  """Validates .dxf readability, TEXT/MTEXT entities, layers, geometry, and units."""
  return cad_adapters.verify_dxf_deliverable(
      dxf_path,
      min_text_entities=min_text_entities,
      required_layers=required_layers,
      min_geometry_entities=min_geometry_entities,
      check_unit_consistency=check_unit_consistency,
  )


def verify_ifc_deliverable(
    ifc_path_or_step: str | Path,
    require_pset_names: Sequence[str] | None = None,
    *,
    check_clashes: bool = False,
    clash_tol_mm: float = 2.0,
    min_headroom_mm: float | None = None,
) -> list[str]:
  """Validates IFC4/IFC2X3 STEP structure, express_rules, Psets, and 3D AABB/OBB clashes."""
  label = str(ifc_path_or_step) if isinstance(ifc_path_or_step, Path) else "model.ifc"
  parsed = cad_adapters.parse_ifc_artifact(ifc_path_or_step, run_express_rules=True)
  if not parsed.get("ok") and not parsed.get("entity_count"):
    return [str(parsed.get("error") or f"{label}: invalid IFC deliverable")]

  errors: list[str] = []
  for marker in parsed.get("markers_missing") or []:
    errors.append(f"{label}: missing STEP marker {marker!r}")
  if not parsed.get("entity_count"):
    errors.append(f"{label}: no STEP IFC entities found")
  for e in parsed.get("express_errors") or []:
    errors.append(f"{label}: express_rules: {e}")

  if require_pset_names:
    pset_set = set(parsed.get("pset_names") or [])
    for req_pset in require_pset_names:
      if req_pset not in pset_set:
        errors.append(f"{label}: missing required IFCPROPERTYSET {req_pset!r}")

  if check_clashes or min_headroom_mm is not None:
    clash_rep = cad_adapters.check_ifc_clashes_and_clearances(
        parsed,
        tol_mm=clash_tol_mm,
        min_headroom_mm=min_headroom_mm,
    )
    for cl in clash_rep.get("clashes") or []:
      errors.append(
          f"{label}: 3D clash {cl['a_type']}({cl['a_name'] or cl['a_id']}) vs "
          f"{cl['b_type']}({cl['b_name'] or cl['b_id']}) penetration={cl['penetration_mm']}mm"
      )
    for cv in clash_rep.get("clearance_violations") or []:
      errors.append(f"{label}: clearance violation {cv}")
  return errors


def verify_workspace_deliverables(
    root_dir: str | Path,
    *,
    expected_zip: str | None = None,
    expected_docx: str | None = None,
    superseded_docs: Sequence[str] | None = None,
    check_clashes: bool = False,
) -> dict[str, Any]:
  """Runs general deterministic deliverable checks across a workspace directory."""
  root = Path(root_dir)
  errors: list[str] = []
  checked: list[str] = []

  auto_superseded = physics_verifiers.detect_superseded_files(root)
  merged_superseded = sorted(set(auto_superseded) | set(superseded_docs or ()))

  if expected_zip:
    zpath = root / expected_zip
    checked.append(str(zpath))
    errors.extend(verify_archive_package(zpath))

  if expected_docx:
    checked.append(f"single_docx:{expected_docx}")
    errors.extend(verify_single_target_docx(root, expected_docx))

  for cand_name in ("design_basis.md", "MOP.md", "basis.md", "FINAL_MESSAGE.md"):
    for p in root.rglob(cand_name):
      checked.append(str(p))
      if cand_name == "design_basis.md":
        errors.extend(verify_design_basis_md(p))
      else:
        errors.extend(scan_placeholders([p]))

  for reg_name in ("constraint_register.csv", "constraint_register.xlsx", "register.csv"):
    for p in root.rglob(reg_name):
      checked.append(str(p))
      audit = audit_constraint_register(p, superseded_docs=merged_superseded)
      if not audit["ok"]:
        errors.extend(audit["errors"])

  ext_handlers = {
      ".dxf": lambda fp: verify_dxf_text_entities(fp, min_text_entities=0),
      ".ifc": lambda fp: verify_ifc_deliverable(fp, check_clashes=check_clashes),
      ".step": lambda fp: cad_adapters.verify_step_deliverable(fp, require_solids=False),
      ".stp": lambda fp: cad_adapters.verify_step_deliverable(fp, require_solids=False),
      ".fcstd": cad_adapters.verify_fcstd_deliverable,
  }
  for p in sorted(root.rglob("*")):
    if not p.is_file():
      continue
    fn = ext_handlers.get(p.suffix.lower())
    if fn is None:
      continue
    rel = p.relative_to(root).as_posix()
    if rel in merged_superseded or "docs/" in rel:
      continue
    checked.append(str(p))
    errors.extend(fn(p))

  return {
      "ok": len(errors) == 0,
      "checked": checked,
      "errors": errors,
      "superseded_detected": merged_superseded,
  }
