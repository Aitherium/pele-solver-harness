"""Domain-agnostic SciPy optimization engine for PELE engineering tasks.

Drives G=1 hard feasibility first (with positive safety margin), then maximizes
normalized objective O' = clip((O - O_naive)/(1 - O_naive), 0, 1) using:
  - scipy.optimize.linprog (HiGHS) for continuous LPs
  - scipy.optimize.milp (HiGHS) for MILPs and exact discrete-set linear models
  - Multi-start SLSQP / trust-constr / differential_evolution for NLPs
  - Discrete rounding & local coordinate repair gated by verifier.verify_problem
"""

from __future__ import annotations

import dataclasses
import heapq
import itertools
import math
from typing import Any, Callable, Sequence

import numpy as np

import verifier

_SCIPY_OPT: Any = None


def _scipy_opt() -> Any:
  global _SCIPY_OPT
  if _SCIPY_OPT is None:
    from scipy import optimize as _opt  # pylint: disable=import-outside-toplevel

    _SCIPY_OPT = _opt
  return _SCIPY_OPT


def __getattr__(name: str) -> Any:
  if name == "optimize":
    return _scipy_opt()
  raise AttributeError(name)


@dataclasses.dataclass(frozen=True)
class OptimizationResult:
  """Result of running the deterministic optimization & verification pipeline."""

  x: list[float]
  verification: verifier.VerificationResult
  method: str
  candidates_evaluated: int

  def to_dict(self) -> dict[str, Any]:
    return {
        "x": [float(v) for v in self.x],
        "method": self.method,
        "candidates_evaluated": self.candidates_evaluated,
        **self.verification.to_dict(),
    }


def _infer_n_vars(spec: dict[str, Any]) -> int:
  if spec.get("n_vars") is not None:
    return int(spec["n_vars"])
  if spec.get("c") is not None:
    return len(spec["c"])
  if spec.get("bounds") is not None:
    return len(spec["bounds"])
  if spec.get("x0") is not None:
    return len(spec["x0"])
  if spec.get("var_names") is not None:
    return len(spec["var_names"])
  if spec.get("A_ub") is not None:
    a = np.asarray(spec["A_ub"], dtype=float)
    return a.shape[1] if a.ndim == 2 else a.size
  if spec.get("A_eq") is not None:
    a = np.asarray(spec["A_eq"], dtype=float)
    return a.shape[1] if a.ndim == 2 else a.size
  raise ValueError("cannot infer decision variable count n_vars from spec")


def _normalize_bounds(
    spec: dict[str, Any], n_vars: int
) -> list[tuple[float | None, float | None]]:
  raw = spec.get("bounds")
  if raw is None:
    return [(None, None)] * n_vars
  if len(raw) != n_vars:
    raise ValueError(f"bounds length {len(raw)} != n_vars {n_vars}")
  out: list[tuple[float | None, float | None]] = []
  for lb, ub in raw:
    lo = None if lb is None or (isinstance(lb, float) and math.isinf(lb) and lb < 0) else float(lb)
    hi = None if ub is None or (isinstance(ub, float) and math.isinf(ub) and ub > 0) else float(ub)
    out.append((lo, hi))
  return out


def _build_objective_callable(
    spec: dict[str, Any], n_vars: int
) -> Callable[[np.ndarray], float]:
  sense = str(spec.get("sense", "min")).lower()
  sign = -1.0 if sense == "max" else 1.0
  var_names = [
      str(n) for n in (spec.get("var_names") or [f"x{i}" for i in range(n_vars)])
  ]

  if callable(spec.get("objective_fn")):
    fn = spec["objective_fn"]
    return lambda x: sign * float(fn(x))
  if isinstance(spec.get("objective_expr"), str):
    compiled = verifier.compile_sympy_expr(spec["objective_expr"], var_names)
    return lambda x: sign * float(compiled(x))
  if spec.get("c") is not None:
    c = np.asarray(spec["c"], dtype=float)
    c0 = float(spec.get("c0", 0.0))
    return lambda x: sign * (float(np.dot(c, x)) + c0)
  raise ValueError("spec must define 'c', 'objective_fn', or 'objective_expr'")


def _is_purely_linear(spec: dict[str, Any]) -> bool:
  return (
      spec.get("c") is not None
      and not spec.get("nonlinear_constraints")
      and not callable(spec.get("objective_fn"))
      and not isinstance(spec.get("objective_expr"), str)
  )


def _solve_linear_exact(
    spec: dict[str, Any],
    n_vars: int,
    bounds: list[tuple[float | None, float | None]],
) -> tuple[np.ndarray | None, str]:
  """Solves LP, MILP, or discrete-set linear programs via HiGHS."""
  sense = str(spec.get("sense", "min")).lower()
  sign = -1.0 if sense == "max" else 1.0
  c_base = sign * np.asarray(spec["c"], dtype=float)

  a_ub = np.asarray(spec["A_ub"], dtype=float) if spec.get("A_ub") is not None else None
  b_ub = np.asarray(spec["b_ub"], dtype=float) if spec.get("b_ub") is not None else None
  if a_ub is not None and a_ub.ndim == 1:
    a_ub = a_ub.reshape(1, -1)

  a_eq = np.asarray(spec["A_eq"], dtype=float) if spec.get("A_eq") is not None else None
  b_eq = np.asarray(spec["b_eq"], dtype=float) if spec.get("b_eq") is not None else None
  if a_eq is not None and a_eq.ndim == 1:
    a_eq = a_eq.reshape(1, -1)

  discrete_sets: dict[int, list[float]] = {
      int(k): [float(v) for v in vals]
      for k, vals in (spec.get("discrete_sets") or {}).items()
  }
  integrality = spec.get("integrality")

  # If no integrality and no discrete sets, run fast HiGHS LP.
  opt_mod = _scipy_opt()
  if integrality is None and not discrete_sets:
    res = opt_mod.linprog(
        c_base,
        A_ub=a_ub,
        b_ub=b_ub,
        A_eq=a_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )
    if res.success and res.x is not None:
      return np.asarray(res.x, dtype=float), "linprog_highs"
    if res.status == 3 and any(lo is None or hi is None for lo, hi in bounds):
      bounded = [
          (-1e6 if lo is None else lo, 1e6 if hi is None else hi)
          for lo, hi in bounds
      ]
      res_box = opt_mod.linprog(
          c_base,
          A_ub=a_ub,
          b_ub=b_ub,
          A_eq=a_eq,
          b_eq=b_eq,
          bounds=bounded,
          method="highs",
      )
      if res_box.success and res_box.x is not None:
        return np.asarray(res_box.x, dtype=float), "linprog_highs_bounded"
    return None, "linprog_highs_failed"

  # Expand discrete_sets using binary indicator variables for exact global MILP.
  extra_bin_cols: list[tuple[int, list[float]]] = sorted(discrete_sets.items())
  total_bin = sum(len(vals) for _, vals in extra_bin_cols)
  total_vars = n_vars + total_bin

  c_ext = np.zeros(total_vars, dtype=float)
  c_ext[:n_vars] = c_base

  integ_ext = np.zeros(total_vars, dtype=int)
  if integrality is not None:
    integ_ext[:n_vars] = [int(v) for v in integrality]
  integ_ext[n_vars:] = 1  # binary indicators

  lb_ext = np.full(total_vars, -np.inf, dtype=float)
  ub_ext = np.full(total_vars, np.inf, dtype=float)
  for i, (lo, hi) in enumerate(bounds):
    lb_ext[i] = -np.inf if lo is None else float(lo)
    ub_ext[i] = np.inf if hi is None else float(hi)
  lb_ext[n_vars:] = 0.0
  ub_ext[n_vars:] = 1.0

  constraints: list[Any] = []
  if a_ub is not None and b_ub is not None:
    a_pad = np.zeros((a_ub.shape[0], total_vars), dtype=float)
    a_pad[:, :n_vars] = a_ub
    constraints.append(opt_mod.LinearConstraint(a_pad, -np.inf, b_ub))
  if a_eq is not None and b_eq is not None:
    a_pad = np.zeros((a_eq.shape[0], total_vars), dtype=float)
    a_pad[:, :n_vars] = a_eq
    constraints.append(opt_mod.LinearConstraint(a_pad, b_eq, b_eq))

  # Linking constraints for each discrete variable: sum(z_ij) == 1, x_i - sum(v_j z_ij) == 0
  if extra_bin_cols:
    link_rows = np.zeros((2 * len(extra_bin_cols), total_vars), dtype=float)
    link_rhs = np.zeros(2 * len(extra_bin_cols), dtype=float)
    offset = n_vars
    for r_idx, (var_idx, vals) in enumerate(extra_bin_cols):
      k = len(vals)
      # sum(z) == 1
      link_rows[2 * r_idx, offset : offset + k] = 1.0
      link_rhs[2 * r_idx] = 1.0
      # x_var - sum(v * z) == 0
      link_rows[2 * r_idx + 1, var_idx] = 1.0
      link_rows[2 * r_idx + 1, offset : offset + k] = -np.asarray(vals, dtype=float)
      link_rhs[2 * r_idx + 1] = 0.0
      offset += k
    constraints.append(opt_mod.LinearConstraint(link_rows, link_rhs, link_rhs))

  res = opt_mod.milp(
      c=c_ext,
      integrality=integ_ext,
      bounds=opt_mod.Bounds(lb_ext, ub_ext),
      constraints=constraints,
  )
  if res.success and res.x is not None:
    return np.asarray(res.x[:n_vars], dtype=float), "milp_highs"
  if res.status == 4 and any(lo is None or hi is None for lo, hi in bounds):
    lb_box = np.where(np.isneginf(lb_ext), -1e6, lb_ext)
    ub_box = np.where(np.isposinf(ub_ext), 1e6, ub_ext)
    res_box = opt_mod.milp(
        c=c_ext,
        integrality=integ_ext,
        bounds=opt_mod.Bounds(lb_box, ub_box),
        constraints=constraints,
    )
    if res_box.success and res_box.x is not None:
      return np.asarray(res_box.x[:n_vars], dtype=float), "milp_highs_bounded"
  return None, "milp_highs_failed"


def _build_scipy_constraints(
    spec: dict[str, Any],
    n_vars: int,
    ineq_margin: float = 0.0,
) -> list[dict[str, Any]]:
  """Converts linear + nonlinear constraints into SciPy SLSQP dict format."""
  var_names = [
      str(n) for n in (spec.get("var_names") or [f"x{i}" for i in range(n_vars)])
  ]
  cons: list[dict[str, Any]] = []

  if spec.get("A_ub") is not None and spec.get("b_ub") is not None:
    a_ub = np.asarray(spec["A_ub"], dtype=float)
    b_ub = np.asarray(spec["b_ub"], dtype=float)
    if a_ub.ndim == 1:
      a_ub = a_ub.reshape(1, -1)
    cons.append({
        "type": "ineq",
        "fun": lambda x, a=a_ub, b=b_ub, m=ineq_margin: b - a @ x - m,
    })

  if spec.get("A_eq") is not None and spec.get("b_eq") is not None:
    a_eq = np.asarray(spec["A_eq"], dtype=float)
    b_eq = np.asarray(spec["b_eq"], dtype=float)
    if a_eq.ndim == 1:
      a_eq = a_eq.reshape(1, -1)
    cons.append({
        "type": "eq",
        "fun": lambda x, a=a_eq, b=b_eq: a @ x - b,
    })

  for con in spec.get("nonlinear_constraints") or []:
    kind = str(con.get("type", "ineq")).lower()
    if callable(con.get("fn")):
      fn = con["fn"]
    else:
      fn = verifier.compile_sympy_expr(con["expr"], var_names)
    if kind == "ineq":
      # verifier convention: g(x) <= 0; SciPy SLSQP convention: fun(x) >= 0
      cons.append({"type": "ineq", "fun": lambda x, f=fn, m=ineq_margin: -float(f(x)) - m})
    elif kind == "eq":
      cons.append({"type": "eq", "fun": lambda x, f=fn: float(f(x))})
  return cons


def _initial_starts(
    spec: dict[str, Any],
    n_vars: int,
    bounds: list[tuple[float | None, float | None]],
    num_random: int = 6,
) -> list[np.ndarray]:
  """Generates deterministic multi-start initial guesses within bounds."""
  starts: list[np.ndarray] = []
  if spec.get("x0") is not None:
    starts.append(np.asarray(spec["x0"], dtype=float))

  mid = np.zeros(n_vars, dtype=float)
  lo_arr = np.zeros(n_vars, dtype=float)
  hi_arr = np.zeros(n_vars, dtype=float)
  for i, (lo, hi) in enumerate(bounds):
    l_eff = -10.0 if lo is None else float(lo)
    u_eff = max(l_eff + 10.0, 10.0) if hi is None else float(hi)
    lo_arr[i] = l_eff
    hi_arr[i] = u_eff
    if lo is not None and hi is not None:
      mid[i] = 0.5 * (lo + hi)
    elif lo is not None:
      mid[i] = lo + 1.0
    elif hi is not None:
      mid[i] = hi - 1.0
    else:
      mid[i] = 0.0
  starts.append(mid)
  starts.append(lo_arr + 0.25 * (hi_arr - lo_arr))
  starts.append(lo_arr + 0.75 * (hi_arr - lo_arr))

  rng = np.random.default_rng(42)
  for _ in range(num_random):
    starts.append(rng.uniform(lo_arr, hi_arr))
  return starts


def _discrete_and_continuous_indices(
    spec: dict[str, Any], n_vars: int
) -> tuple[list[int], list[int]]:
  """Splits variable indices into discrete/integer vs purely continuous."""
  integrality = spec.get("integrality")
  discrete_sets = {int(k) for k in (spec.get("discrete_sets") or {})}
  disc: list[int] = []
  cont: list[int] = []
  for i in range(n_vars):
    is_int = integrality is not None and int(integrality[i]) in (1, 3)
    if i in discrete_sets or is_int:
      disc.append(i)
    else:
      cont.append(i)
  return disc, cont


def _polish_continuous_given_discrete(
    x_snap: np.ndarray,
    discrete_indices: Sequence[int],
    cont_indices: Sequence[int],
    bounds: list[tuple[float | None, float | None]],
    obj_fn: Callable[[np.ndarray], float],
    scipy_cons: list[dict[str, Any]],
) -> list[np.ndarray]:
  """Re-optimizes continuous coordinates while holding discrete/integer vars fixed."""
  if not discrete_indices or not cont_indices:
    return []
  n_vars = len(x_snap)
  fixed_vals = {idx: float(x_snap[idx]) for idx in discrete_indices}

  def expand(y: np.ndarray) -> np.ndarray:
    full = np.empty(n_vars, dtype=float)
    for idx, val in fixed_vals.items():
      full[idx] = val
    for k, c_idx in enumerate(cont_indices):
      full[c_idx] = float(y[k])
    return full

  sub_bounds = [bounds[c_idx] for c_idx in cont_indices]
  sub_finite_bounds = [
      (-1e12 if lo is None else lo, 1e12 if hi is None else hi)
      for lo, hi in sub_bounds
  ]
  sub_cons = [
      {"type": con["type"], "fun": lambda y, c=con: c["fun"](expand(y))}
      for con in scipy_cons
  ]
  y0 = np.array([float(x_snap[c_idx]) for c_idx in cont_indices], dtype=float)
  for k, (lo, hi) in enumerate(sub_bounds):
    if lo is not None and y0[k] < lo:
      y0[k] = float(lo)
    if hi is not None and y0[k] > hi:
      y0[k] = float(hi)

  polished: list[np.ndarray] = []
  for method_name, bnds, opts in (
      ("SLSQP", sub_bounds, {"maxiter": 400, "ftol": 1e-12}),
      (
          "trust-constr",
          sub_finite_bounds,
          {"maxiter": 400, "gtol": 1e-10, "xtol": 1e-10},
      ),
  ):
    try:
      res = _scipy_opt().minimize(
          lambda y: obj_fn(expand(y)),
          y0,
          method=method_name,
          bounds=bnds,
          constraints=sub_cons,
          options=opts,
      )
      if res.x is not None and np.all(np.isfinite(res.x)):
        polished.append(expand(np.asarray(res.x, dtype=float)))
    except Exception:  # pylint: disable=broad-exception-caught
      continue
  return polished


def _discrete_repair(
    spec: dict[str, Any],
    x_cont: np.ndarray,
    bounds: list[tuple[float | None, float | None]],
) -> list[np.ndarray]:
  """Generates rounded and local neighborhood candidates for integer/discrete vars."""
  integrality = spec.get("integrality")
  discrete_sets: dict[int, list[float]] = {
      int(k): sorted(float(v) for v in vals)
      for k, vals in (spec.get("discrete_sets") or {}).items()
  }
  if integrality is None and not discrete_sets:
    return [x_cont]

  # Build candidate value options per discrete/integer coordinate.
  options_per_var: dict[int, list[float]] = {}
  for i in range(len(x_cont)):
    if i in discrete_sets:
      vals = discrete_sets[i]
      # Pick up to 3 nearest discrete values around x_cont[i]
      ranked = sorted(vals, key=lambda v: abs(v - float(x_cont[i])))
      options_per_var[i] = ranked[:3]
    elif integrality is not None and int(integrality[i]) in (1, 3):
      fl = float(math.floor(x_cont[i]))
      ce = float(math.ceil(x_cont[i]))
      lo, hi = bounds[i]
      cands: list[float] = []
      for v in (round(float(x_cont[i])), fl, ce, fl - 1.0, ce + 1.0):
        vf = float(v)
        if (lo is None or vf >= lo - 1e-9) and (hi is None or vf <= hi + 1e-9):
          if vf not in cands:
            cands.append(vf)
      options_per_var[i] = cands[:3] if cands else [float(round(x_cont[i]))]

  if not options_per_var:
    return [x_cont]

  indices = sorted(options_per_var)
  candidates: list[np.ndarray] = []
  # Nearest rounding first
  nearest = np.array(x_cont, dtype=float)
  for idx in indices:
    nearest[idx] = options_per_var[idx][0]
  candidates.append(nearest)

  # Cartesian combinations if small enough, else coordinate-wise perturbations
  combo_count = 1
  for idx in indices:
    combo_count *= len(options_per_var[idx])
  if combo_count <= 243:
    for prod in itertools.product(*(options_per_var[i] for i in indices)):
      cand = np.array(x_cont, dtype=float)
      for idx, val in zip(indices, prod):
        cand[idx] = val
      candidates.append(cand)
  else:
    # Coordinate descent / pairwise search from nearest
    for idx in indices:
      for val in options_per_var[idx]:
        cand = np.array(nearest, dtype=float)
        cand[idx] = val
        candidates.append(cand)
    for a, b in itertools.combinations(indices[:10], 2):
      for va in options_per_var[a]:
        for vb in options_per_var[b]:
          cand = np.array(nearest, dtype=float)
          cand[a] = va
          cand[b] = vb
          candidates.append(cand)
  return candidates


def solve_problem(
    spec: dict[str, Any],
    *,
    deliverable_paths: Sequence[str] | None = None,
    safety_eps: float | None = None,
) -> OptimizationResult:
  """Solves a constrained optimization problem and verifies `G=1` and `s`."""
  n_vars = _infer_n_vars(spec)
  bounds = _normalize_bounds(spec, n_vars)
  best_x: np.ndarray | None = None
  best_ver: verifier.VerificationResult | None = None
  best_method = "unsolved"
  evaluated = 0
  eff_eps = float(
      safety_eps if safety_eps is not None else spec.get("safety_eps", 0.0)
  )

  def consider(cand: np.ndarray, method_name: str) -> None:
    nonlocal best_x, best_ver, best_method, evaluated
    # Clip candidate strictly within finite bounds if slightly outside due to float tol
    clipped = np.array(cand, dtype=float)
    for i, (lo, hi) in enumerate(bounds):
      if lo is not None and clipped[i] < lo and clipped[i] >= lo - 1e-7:
        clipped[i] = lo
      if hi is not None and clipped[i] > hi and clipped[i] <= hi + 1e-7:
        clipped[i] = hi
    if not np.all(np.isfinite(clipped)):
      return
    try:
      ver = verifier.verify_problem(
          spec, clipped, deliverable_paths=deliverable_paths
      )
    except Exception:  # pylint: disable=broad-exception-caught
      return
    evaluated += 1
    if best_ver is None:
      best_x, best_ver, best_method = clipped, ver, method_name
      return
    # Strict lexicographic preference: G=1 over G=0, then higher s, then larger safety margin
    key_new = (ver.G, round(ver.s, 10), ver.min_margin)
    key_old = (best_ver.G, round(best_ver.s, 10), best_ver.min_margin)
    if key_new > key_old:
      best_x, best_ver, best_method = clipped, ver, method_name

  # 1. Exact linear / MILP path when applicable (with optional safety_eps margin buffer)
  if _is_purely_linear(spec):
    if eff_eps > 0.0 and spec.get("b_ub") is not None:
      buf_spec = dict(spec)
      buf_spec["b_ub"] = [
          float(b) - eff_eps * max(1.0, abs(float(b))) for b in spec["b_ub"]
      ]
      x_buf, m_buf = _solve_linear_exact(buf_spec, n_vars, bounds)
      if x_buf is not None:
        consider(x_buf, f"{m_buf}_buffered")
    if best_ver is None or not best_ver.feasible or eff_eps <= 0.0:
      x_lin, m_lin = _solve_linear_exact(spec, n_vars, bounds)
      if x_lin is not None:
        consider(x_lin, m_lin)

  # 2. Nonlinear / general multi-start SLSQP + trust-constr + discrete repair
  if best_ver is None or not best_ver.feasible or not _is_purely_linear(spec):
    obj_fn = _build_objective_callable(spec, n_vars)
    scipy_cons = _build_scipy_constraints(spec, n_vars)
    starts = _initial_starts(spec, n_vars, bounds)
    finite_bounds = [
        (
            -1e12 if lo is None else lo,
            1e12 if hi is None else hi,
        )
        for lo, hi in bounds
    ]
    disc_idx, cont_idx = _discrete_and_continuous_indices(spec, n_vars)
    polished_keys: set[tuple[tuple[float, ...], bool]] = set()

    def eval_and_repair(
        x_cand: np.ndarray,
        label: str,
        polish_cons: list[dict[str, Any]],
        is_interior: bool = False,
    ) -> None:
      consider(x_cand, label)
      if not disc_idx:
        return
      for repaired in _discrete_repair(spec, x_cand, bounds):
        consider(repaired, f"{label}_repaired")
        if cont_idx and len(polished_keys) < 54:
          dkey = (tuple(float(repaired[i]) for i in disc_idx), is_interior)
          if dkey not in polished_keys:
            polished_keys.add(dkey)
            for polished in _polish_continuous_given_discrete(
                repaired,
                disc_idx,
                cont_idx,
                bounds,
                obj_fn,
                polish_cons,
            ):
              consider(polished, f"{label}_minlp_polished")

    for x0 in starts:
      consider(x0, "initial_guess")
      for method_name in ("SLSQP", "trust-constr"):
        opts = (
            {"maxiter": 600, "ftol": 1e-12}
            if method_name == "SLSQP"
            else {"maxiter": 600, "gtol": 1e-10, "xtol": 1e-10}
        )
        try:
          res = _scipy_opt().minimize(
              obj_fn,
              x0,
              method=method_name,
              bounds=bounds if method_name == "SLSQP" else finite_bounds,
              constraints=scipy_cons,
              options=opts,
          )
          if res.x is not None and np.all(np.isfinite(res.x)):
            eval_and_repair(
                np.asarray(res.x, dtype=float),
                f"minimize_{method_name}",
                scipy_cons,
                is_interior=False,
            )
        except Exception:  # pylint: disable=broad-exception-caught
          continue

    # 2b. Interior safety-margin polish if still infeasible or hugging boundary
    if best_ver is None or not best_ver.feasible or best_ver.min_margin <= 0.0:
      margin_cons = _build_scipy_constraints(spec, n_vars, ineq_margin=1e-5)
      polish_starts = ([best_x] if best_x is not None else []) + starts[:3]
      for x0 in polish_starts:
        for method_name in ("SLSQP", "trust-constr"):
          opts = (
              {"maxiter": 600, "ftol": 1e-12}
              if method_name == "SLSQP"
              else {"maxiter": 600, "gtol": 1e-10, "xtol": 1e-10}
          )
          try:
            res = _scipy_opt().minimize(
                obj_fn,
                x0,
                method=method_name,
                bounds=bounds if method_name == "SLSQP" else finite_bounds,
                constraints=margin_cons,
                options=opts,
            )
            if res.x is not None and np.all(np.isfinite(res.x)):
              eval_and_repair(
                  np.asarray(res.x, dtype=float),
                  f"minimize_{method_name}_interior",
                  margin_cons,
                  is_interior=True,
              )
          except Exception:  # pylint: disable=broad-exception-caught
            continue

    # 3. Differential evolution global fallback if still infeasible
    if best_ver is None or not best_ver.feasible:
      de_bounds = [
          (
              float(lo) if lo is not None else -1e3,
              float(hi) if hi is not None else 1e3,
          )
          for lo, hi in bounds
      ]

      def penalized_obj(x: np.ndarray) -> float:
        base = obj_fn(x)
        try:
          ver = verifier.verify_problem(spec, x)
        except Exception:  # pylint: disable=broad-exception-caught
          return base + 1e9
        if ver.feasible:
          return base
        penalty = max(0.0, -ver.min_margin) * 1e4 + (
            ver.total_constraints - ver.satisfied
        ) * 1e3
        return base + penalty

      try:
        de_res = _scipy_opt().differential_evolution(
            penalized_obj,
            bounds=de_bounds,
            seed=42,
            maxiter=120,
            popsize=10,
            polish=True,
        )
        if de_res.x is not None and np.all(np.isfinite(de_res.x)):
          eval_and_repair(
              np.asarray(de_res.x, dtype=float),
              "differential_evolution",
              scipy_cons,
              is_interior=False,
          )
      except Exception:  # pylint: disable=broad-exception-caught
        pass

  if best_x is None or best_ver is None:
    raise RuntimeError("optimizer failed to evaluate any valid candidate")

  return OptimizationResult(
      x=[float(v) for v in best_x],
      verification=best_ver,
      method=best_method,
      candidates_evaluated=evaluated,
  )


def _normalize_3d_obstacles(
    obstacles: Sequence[Any], default_clearance: float
) -> list[tuple[float, float, float, float, float, float]]:
  boxes: list[tuple[float, float, float, float, float, float]] = []
  for obs in obstacles:
    c = float(default_clearance)
    if isinstance(obs, dict):
      c += float(obs.get("clearance", 0.0))
      if "bounds" in obs:
        vals = [float(v) for v in obs["bounds"]]
      else:
        mn = obs["min"]
        mx = obs["max"]
        vals = [float(mn[0]), float(mn[1]), float(mn[2]), float(mx[0]), float(mx[1]), float(mx[2])]
    elif len(obs) == 2 and hasattr(obs[0], "__len__"):
      mn, mx = obs[0], obs[1]
      vals = [float(mn[0]), float(mn[1]), float(mn[2]), float(mx[0]), float(mx[1]), float(mx[2])]
    elif len(obs) == 6:
      vals = [float(v) for v in obs]
    else:
      raise ValueError(f"unsupported obstacle specification: {obs!r}")
    x0, x1 = min(vals[0], vals[3]), max(vals[0], vals[3])
    y0, y1 = min(vals[1], vals[4]), max(vals[1], vals[4])
    z0, z1 = min(vals[2], vals[5]), max(vals[2], vals[5])
    boxes.append((x0 - c, y0 - c, z0 - c, x1 + c, y1 + c, z1 + c))
  return boxes


def _segment_hits_box_3d(
    p: tuple[float, float, float],
    q: tuple[float, float, float],
    box: tuple[float, float, float, float, float, float],
) -> bool:
  bx0, by0, bz0, bx1, by1, bz1 = box
  sx0, sx1 = min(p[0], q[0]), max(p[0], q[0])
  sy0, sy1 = min(p[1], q[1]), max(p[1], q[1])
  sz0, sz1 = min(p[2], q[2]), max(p[2], q[2])
  return (
      sx1 >= bx0 - 1e-9
      and sx0 <= bx1 + 1e-9
      and sy1 >= by0 - 1e-9
      and sy0 <= by1 + 1e-9
      and sz1 >= bz0 - 1e-9
      and sz0 <= bz1 + 1e-9
  )


def _point_in_box_3d(
    p: tuple[float, float, float],
    box: tuple[float, float, float, float, float, float],
) -> bool:
  return (
      box[0] - 1e-9 <= p[0] <= box[3] + 1e-9
      and box[1] - 1e-9 <= p[1] <= box[4] + 1e-9
      and box[2] - 1e-9 <= p[2] <= box[5] + 1e-9
  )


def _dedup_sorted(vals: list[float], tol: float = 1e-7) -> list[float]:
  out: list[float] = []
  for v in sorted(vals):
    if not out or abs(v - out[-1]) > tol:
      out.append(float(v))
  return out


def route_3d_orthogonal_mep(
    start_xyz: Sequence[float],
    goal_xyz: Sequence[float],
    obstacles: Sequence[Any],
    grid_step: float,
    clearance: float = 0.0,
) -> dict[str, Any]:
  """Routes a collision-free 3D orthogonal MEP polyline via Hanan-grid A*."""
  if grid_step <= 0:
    raise ValueError("grid_step must be > 0")
  if clearance < 0:
    raise ValueError("clearance must be >= 0")
  start = (float(start_xyz[0]), float(start_xyz[1]), float(start_xyz[2]))
  goal = (float(goal_xyz[0]), float(goal_xyz[1]), float(goal_xyz[2]))
  boxes = _normalize_3d_obstacles(obstacles, clearance)

  for box in boxes:
    if _point_in_box_3d(start, box):
      raise ValueError(f"start_xyz {start} violates obstacle clearance {box}")
    if _point_in_box_3d(goal, box):
      raise ValueError(f"goal_xyz {goal} violates obstacle clearance {box}")

  if all(abs(start[i] - goal[i]) <= 1e-9 for i in range(3)):
    return {
        "waypoints": [list(start)],
        "total_length": 0.0,
        "bends": 0,
        "collision_free": True,
    }

  margin = max(1e-4, min(float(grid_step) * 0.1, 1e-2))
  xs = [start[0], goal[0]]
  ys = [start[1], goal[1]]
  zs = [start[2], goal[2]]
  for bx0, by0, bz0, bx1, by1, bz1 in boxes:
    xs.extend([bx0 - margin, bx1 + margin])
    ys.extend([by0 - margin, by1 + margin])
    zs.extend([bz0 - margin, bz1 + margin])

  ux = _dedup_sorted(xs)
  uy = _dedup_sorted(ys)
  uz = _dedup_sorted(zs)
  ix_s = min(range(len(ux)), key=lambda i: abs(ux[i] - start[0]))
  iy_s = min(range(len(uy)), key=lambda i: abs(uy[i] - start[1]))
  iz_s = min(range(len(uz)), key=lambda i: abs(uz[i] - start[2]))
  ix_g = min(range(len(ux)), key=lambda i: abs(ux[i] - goal[0]))
  iy_g = min(range(len(uy)), key=lambda i: abs(uy[i] - goal[1]))
  iz_g = min(range(len(uz)), key=lambda i: abs(uz[i] - goal[2]))

  def coord(ijk: tuple[int, int, int]) -> tuple[float, float, float]:
    return (ux[ijk[0]], uy[ijk[1]], uz[ijk[2]])

  def heuristic(ijk: tuple[int, int, int]) -> float:
    p = coord(ijk)
    return abs(p[0] - goal[0]) + abs(p[1] - goal[1]) + abs(p[2] - goal[2])

  start_ijk = (ix_s, iy_s, iz_s)
  goal_ijk = (ix_g, iy_g, iz_g)
  bend_eps = 1e-5 * float(grid_step)

  pq: list[tuple[float, float, tuple[int, int, int], int]] = [
      (heuristic(start_ijk), 0.0, start_ijk, -1)
  ]
  dist: dict[tuple[tuple[int, int, int], int], float] = {(start_ijk, -1): 0.0}
  parent: dict[
      tuple[tuple[int, int, int], int], tuple[tuple[int, int, int], int] | None
  ] = {(start_ijk, -1): None}

  dims = (len(ux), len(uy), len(uz))
  found_state: tuple[tuple[int, int, int], int] | None = None

  while pq:
    _, g_cost, cur, last_ax = heapq.heappop(pq)
    if cur == goal_ijk:
      found_state = (cur, last_ax)
      break
    if g_cost > dist.get((cur, last_ax), math.inf) + 1e-12:
      continue
    p_cur = coord(cur)
    for ax in range(3):
      for delta in (-1, 1):
        nxt_idx = cur[ax] + delta
        if not (0 <= nxt_idx < dims[ax]):
          continue
        nxt = list(cur)
        nxt[ax] = nxt_idx
        nxt_t = (nxt[0], nxt[1], nxt[2])
        p_nxt = coord(nxt_t)
        if any(_segment_hits_box_3d(p_cur, p_nxt, b) for b in boxes):
          continue
        step_len = abs(p_nxt[ax] - p_cur[ax])
        bend_cost = bend_eps if (last_ax != -1 and last_ax != ax) else 0.0
        ng = g_cost + step_len + bend_cost
        state = (nxt_t, ax)
        if ng < dist.get(state, math.inf) - 1e-12:
          dist[state] = ng
          parent[state] = (cur, last_ax)
          heapq.heappush(pq, (ng + heuristic(nxt_t), ng, nxt_t, ax))

  if found_state is None:
    raise ValueError("no collision-free orthogonal path found")

  raw_pts: list[tuple[float, float, float]] = []
  cur_st: tuple[tuple[int, int, int], int] | None = found_state
  while cur_st is not None:
    raw_pts.append(coord(cur_st[0]))
    cur_st = parent[cur_st]
  raw_pts.reverse()

  # Simplify collinear consecutive waypoints
  waypoints: list[list[float]] = []
  for pt in raw_pts:
    if len(waypoints) >= 2:
      a, b = waypoints[-2], waypoints[-1]
      same_axes = sum(
          abs(a[k] - b[k]) < 1e-8 and abs(b[k] - pt[k]) < 1e-8 for k in range(3)
      )
      if same_axes >= 2:
        waypoints[-1] = [float(pt[0]), float(pt[1]), float(pt[2])]
        continue
    waypoints.append([float(pt[0]), float(pt[1]), float(pt[2])])

  total_len = sum(
      abs(waypoints[i + 1][0] - waypoints[i][0])
      + abs(waypoints[i + 1][1] - waypoints[i][1])
      + abs(waypoints[i + 1][2] - waypoints[i][2])
      for i in range(len(waypoints) - 1)
  )
  return {
      "waypoints": waypoints,
      "total_length": round(total_len, 8),
      "bends": max(0, len(waypoints) - 2),
      "collision_free": True,
  }


def _point_in_poly_2d(pt: tuple[float, float], poly: Sequence[Sequence[float]]) -> bool:
  x, y = pt
  inside = False
  n = len(poly)
  if n < 3:
    return False
  j = n - 1
  for i in range(n):
    xi, yi = float(poly[i][0]), float(poly[i][1])
    xj, yj = float(poly[j][0]), float(poly[j][1])
    if ((yi > y) != (yj > y)) and (
        x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi
    ):
      inside = not inside
    j = i
  return inside


def _seg_intersect_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
  def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

  def on_seg(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> bool:
    return (
        min(p[0], r[0]) - 1e-9 <= q[0] <= max(p[0], r[0]) + 1e-9
        and min(p[1], r[1]) - 1e-9 <= q[1] <= max(p[1], r[1]) + 1e-9
    )

  o1 = orient(a, b, c)
  o2 = orient(a, b, d)
  o3 = orient(c, d, a)
  o4 = orient(c, d, b)
  if (o1 > 1e-9 and o2 < -1e-9 or o1 < -1e-9 and o2 > 1e-9) and (
      o3 > 1e-9 and o4 < -1e-9 or o3 < -1e-9 and o4 > 1e-9
  ):
    return True
  if abs(o1) <= 1e-9 and on_seg(a, c, b):
    return True
  if abs(o2) <= 1e-9 and on_seg(a, d, b):
    return True
  if abs(o3) <= 1e-9 and on_seg(c, a, d):
    return True
  if abs(o4) <= 1e-9 and on_seg(c, b, d):
    return True
  return False


def _segment_crosses_polys_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    polys: Sequence[Sequence[Sequence[float]]],
) -> bool:
  mid = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
  for poly in polys:
    if len(poly) < 3:
      continue
    if _point_in_poly_2d(mid, poly) or _point_in_poly_2d(a, poly) or _point_in_poly_2d(b, poly):
      return True
    n = len(poly)
    for i in range(n):
      c = (float(poly[i][0]), float(poly[i][1]))
      d = (float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1]))
      if _seg_intersect_2d(a, b, c, d):
        return True
  return False


def _shortest_2d_path(
    p_start: tuple[float, float],
    p_goal: tuple[float, float],
    polys: Sequence[Sequence[Sequence[float]]],
    bounds: tuple[float, float, float, float] | None,
) -> tuple[list[tuple[float, float]], float] | None:
  if not polys or not _segment_crosses_polys_2d(p_start, p_goal, polys):
    return [p_start, p_goal], math.hypot(p_goal[0] - p_start[0], p_goal[1] - p_start[1])

  waypoints: list[tuple[float, float]] = [p_start, p_goal]
  for poly in polys:
    if len(poly) < 3:
      continue
    cx = sum(float(pt[0]) for pt in poly) / len(poly)
    cy = sum(float(pt[1]) for pt in poly) / len(poly)
    for pt in poly:
      vx, vy = float(pt[0]), float(pt[1])
      dx, dy = vx - cx, vy - cy
      norm = math.hypot(dx, dy) or 1.0
      cand = (vx + 1e-2 * dx / norm, vy + 1e-2 * dy / norm)
      if bounds is not None:
        if not (bounds[0] <= cand[0] <= bounds[2] and bounds[1] <= cand[1] <= bounds[3]):
          continue
      if not any(_point_in_poly_2d(cand, pl) for pl in polys):
        waypoints.append(cand)

  n_pts = len(waypoints)
  adj: list[list[tuple[int, float]]] = [[] for _ in range(n_pts)]
  for i in range(n_pts):
    for j in range(i + 1, n_pts):
      if not _segment_crosses_polys_2d(waypoints[i], waypoints[j], polys):
        d = math.hypot(
            waypoints[j][0] - waypoints[i][0], waypoints[j][1] - waypoints[i][1]
        )
        adj[i].append((j, d))
        adj[j].append((i, d))

  dist = [math.inf] * n_pts
  prev = [-1] * n_pts
  dist[0] = 0.0
  pq: list[tuple[float, int]] = [(0.0, 0)]
  while pq:
    d_cur, u = heapq.heappop(pq)
    if u == 1:
      break
    if d_cur > dist[u] + 1e-12:
      continue
    for v, w in adj[u]:
      nd = d_cur + w
      if nd < dist[v] - 1e-12:
        dist[v] = nd
        prev[v] = u
        heapq.heappush(pq, (nd, v))
  if not math.isfinite(dist[1]):
    return None
  path: list[tuple[float, float]] = []
  cur = 1
  while cur != -1:
    path.append(waypoints[cur])
    cur = prev[cur]
  path.reverse()
  return path, dist[1]


def _kruskal_mst(
    n_nodes: int, weighted_edges: list[tuple[float, int, int, list[tuple[float, float]]]]
) -> list[dict[str, Any]]:
  parent = list(range(n_nodes))

  def find(x: int) -> int:
    while parent[x] != x:
      parent[x] = parent[parent[x]]
      x = parent[x]
    return x

  chosen: list[dict[str, Any]] = []
  for length, u, v, path in sorted(weighted_edges, key=lambda e: e[0]):
    ru, rv = find(u), find(v)
    if ru != rv:
      parent[ru] = rv
      chosen.append({
          "u": u,
          "v": v,
          "length": round(length, 8),
          "path": [[round(p[0], 6), round(p[1], 6)] for p in path],
      })
  return chosen


def optimize_2d_site_network(
    nodes: Sequence[Any],
    edges_or_bounds: Any = None,
    exclusion_polys: Sequence[Sequence[Sequence[float]]] | None = None,
    acoustic_sources: Sequence[dict[str, Any]] | None = None,
    road_weight: float = 0.3,
    utility_weight: float = 1.0,
) -> dict[str, Any]:
  """Builds 2D exclusion-aware MST road/utility networks and evaluates acoustic barrier loss."""
  pts: list[tuple[float, float]] = []
  for n in nodes:
    if isinstance(n, dict):
      pts.append((float(n["x"]), float(n["y"])))
    else:
      pts.append((float(n[0]), float(n[1])))

  polys = list(exclusion_polys or [])
  bounds: tuple[float, float, float, float] | None = None
  candidate_pairs: list[tuple[int, int]] = []

  if isinstance(edges_or_bounds, dict) and "bounds" in edges_or_bounds:
    b = edges_or_bounds["bounds"]
    bounds = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
  elif (
      isinstance(edges_or_bounds, (tuple, list))
      and len(edges_or_bounds) == 4
      and all(isinstance(v, (int, float)) for v in edges_or_bounds)
  ):
    bounds = (
        float(edges_or_bounds[0]),
        float(edges_or_bounds[1]),
        float(edges_or_bounds[2]),
        float(edges_or_bounds[3]),
    )
  elif isinstance(edges_or_bounds, (tuple, list)) and edges_or_bounds:
    candidate_pairs = [(int(e[0]), int(e[1])) for e in edges_or_bounds]

  n_pts = len(pts)
  if not candidate_pairs and n_pts >= 2:
    candidate_pairs = [(i, j) for i in range(n_pts) for j in range(i + 1, n_pts)]

  road_candidates: list[tuple[float, int, int, list[tuple[float, float]]]] = []
  util_candidates: list[tuple[float, int, int, list[tuple[float, float]]]] = []
  for u, v in candidate_pairs:
    road_res = _shortest_2d_path(pts[u], pts[v], polys, bounds)
    if road_res is not None:
      road_candidates.append((road_res[1], u, v, road_res[0]))
    d_direct = math.hypot(pts[v][0] - pts[u][0], pts[v][1] - pts[u][1])
    util_candidates.append((d_direct, u, v, [pts[u], pts[v]]))

  road_edges = _kruskal_mst(n_pts, road_candidates) if n_pts >= 2 else []
  utility_edges = _kruskal_mst(n_pts, util_candidates) if n_pts >= 2 else []
  if n_pts >= 2 and len(road_edges) < n_pts - 1:
    raise ValueError("site road network disconnected due to exclusion polygons")

  road_len = sum(e["length"] for e in road_edges)
  util_len = sum(e["length"] for e in utility_edges)

  acoustic_levels: list[dict[str, Any]] = []
  for s_idx, src in enumerate(acoustic_sources or []):
    sx, sy = float(src["x"]), float(src["y"])
    lw = float(src.get("Lw", src.get("lw", 90.0)))
    barriers = src.get("barriers") or []
    receivers = src.get("receivers") or []
    for r_idx, rec in enumerate(receivers):
      rx, ry = (float(rec["x"]), float(rec["y"])) if isinstance(rec, dict) else (float(rec[0]), float(rec[1]))
      d = max(1.0, math.hypot(rx - sx, ry - sy))
      blocked = 0
      for bar in barriers:
        if len(bar) == 2 and len(bar[0]) == 2 and not isinstance(bar[0][0], (list, tuple)):
          b0 = (float(bar[0][0]), float(bar[0][1]))
          b1 = (float(bar[1][0]), float(bar[1][1]))
          if _seg_intersect_2d((sx, sy), (rx, ry), b0, b1):
            blocked = 1
            break
        elif _segment_crosses_polys_2d((sx, sy), (rx, ry), [bar]):
          blocked = 1
          break
      lp = lw - 20.0 * math.log10(d) - 11.0 - 10.0 * blocked
      acoustic_levels.append({
          "source": s_idx,
          "receiver": r_idx,
          "distance": round(d, 6),
          "blocked": bool(blocked),
          "Lp_dBA": round(lp, 6),
      })

  return {
      "road_edges": road_edges,
      "utility_edges": utility_edges,
      "road_length": round(road_len, 8),
      "utility_length": round(util_len, 8),
      "weighted_cost": round(road_weight * road_len + utility_weight * util_len, 8),
      "acoustic_levels": acoustic_levels,
  }


def solve_discrete_catalog_milp(
    items: Sequence[Any],
    catalog_options: Sequence[dict[str, Any]] | dict[str, Sequence[dict[str, Any]]],
    constraints: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
  """Selects 1 discrete catalog option per item minimizing material + labor cost."""
  if not items:
    raise ValueError("items must be non-empty")

  norm_items: list[dict[str, Any]] = []
  for idx, it in enumerate(items):
    if isinstance(it, dict):
      norm_items.append({"id": str(it.get("id", f"item_{idx}")), **it})
    else:
      norm_items.append({"id": str(it)})

  per_item_opts: list[list[dict[str, Any]]] = []
  for idx, item in enumerate(norm_items):
    if isinstance(catalog_options, dict):
      opts = list(catalog_options.get(item["id"]) or [])
    elif catalog_options and isinstance(catalog_options[0], (list, tuple)):
      opts = list(catalog_options[idx])  # type: ignore[arg-type]
    else:
      opts = list(catalog_options)  # type: ignore[arg-type]
    if not opts:
      raise ValueError(f"no catalog options available for item {item['id']!r}")
    per_item_opts.append([dict(o) for o in opts])

  offsets: list[int] = []
  total_vars = 0
  for opts in per_item_opts:
    offsets.append(total_vars)
    total_vars += len(opts)

  c = np.zeros(total_vars, dtype=float)
  mat_costs = np.zeros(total_vars, dtype=float)
  lab_costs = np.zeros(total_vars, dtype=float)
  for i, opts in enumerate(per_item_opts):
    base = offsets[i]
    for j, opt in enumerate(opts):
      if "material_cost" in opt or "labor_cost" in opt:
        mc = float(opt.get("material_cost", 0.0))
        lc = float(opt.get("labor_cost", 0.0))
      else:
        mc = float(opt.get("cost", 0.0))
        lc = 0.0
      mat_costs[base + j] = mc
      lab_costs[base + j] = lc
      c[base + j] = mc + lc

  opt_mod = _scipy_opt()
  lin_cons: list[Any] = []
  # Exactly 1 option per item
  one_hot = np.zeros((len(norm_items), total_vars), dtype=float)
  for i, opts in enumerate(per_item_opts):
    one_hot[i, offsets[i] : offsets[i] + len(opts)] = 1.0
  lin_cons.append(
      opt_mod.LinearConstraint(one_hot, np.ones(len(norm_items)), np.ones(len(norm_items)))
  )

  for con in constraints or []:
    ctype = str(con.get("type", "per_item")).lower()
    attr = con.get("attr")
    op = str(con.get("op", "<=")).strip()
    if ctype == "global":
      row = np.zeros((1, total_vars), dtype=float)
      if attr:
        for i, opts in enumerate(per_item_opts):
          for j, opt in enumerate(opts):
            row[0, offsets[i] + j] = float(opt.get(attr, 0.0))
      elif isinstance(con.get("coeffs"), dict):
        for (i_idx, j_idx), w in con["coeffs"].items():
          row[0, offsets[int(i_idx)] + int(j_idx)] = float(w)
      rhs = float(con["rhs"])
      lb, ub = (-np.inf, rhs) if op == "<=" else ((rhs, np.inf) if op == ">=" else (rhs, rhs))
      lin_cons.append(opt_mod.LinearConstraint(row, [lb], [ub]))
    else:
      if not attr:
        continue
      item_field = con.get("item_field")
      for i, (item, opts) in enumerate(zip(norm_items, per_item_opts)):
        if item_field is not None:
          if item_field not in item:
            continue
          rhs = float(item[item_field])
        elif "rhs" in con:
          rhs = float(con["rhs"])
        else:
          continue
        row = np.zeros((1, total_vars), dtype=float)
        for j, opt in enumerate(opts):
          row[0, offsets[i] + j] = float(opt.get(attr, 0.0))
        lb, ub = (-np.inf, rhs) if op == "<=" else ((rhs, np.inf) if op == ">=" else (rhs, rhs))
        lin_cons.append(opt_mod.LinearConstraint(row, [lb], [ub]))

  res = opt_mod.milp(
      c=c,
      integrality=np.ones(total_vars, dtype=int),
      bounds=opt_mod.Bounds(np.zeros(total_vars), np.ones(total_vars)),
      constraints=lin_cons,
  )
  if not res.success or res.x is None:
    raise ValueError(f"discrete catalog MILP infeasible: {res.message}")

  selected: list[dict[str, Any]] = []
  total_mat = 0.0
  total_lab = 0.0
  for i, (item, opts) in enumerate(zip(norm_items, per_item_opts)):
    base = offsets[i]
    j_best = int(np.argmax(res.x[base : base + len(opts)]))
    opt = opts[j_best]
    total_mat += float(mat_costs[base + j_best])
    total_lab += float(lab_costs[base + j_best])
    selected.append({
        "item_id": item["id"],
        "option_index": j_best,
        "option": opt,
    })

  return {
      "feasible": True,
      "selected": selected,
      "total_cost": round(total_mat + total_lab, 6),
      "material_cost": round(total_mat, 6),
      "labor_cost": round(total_lab, 6),
      "status": int(res.status),
  }


def solve_rcpsp_schedule_milp(
    activities: Sequence[dict[str, Any]],
    precedences: Sequence[Any],
    resource_limits: dict[str, float],
    horizon: int,
) -> dict[str, Any]:
  """Solves resource-constrained project scheduling (RCPSP) via time-indexed MILP."""
  if not activities:
    raise ValueError("activities must be non-empty")
  if horizon <= 0:
    raise ValueError("horizon must be positive")

  acts = [dict(a) for a in activities]
  id_to_idx = {str(a["id"]): i for i, a in enumerate(acts)}
  ranges: list[range] = []
  offsets: list[int] = []
  total_x = 0
  for a in acts:
    dur = int(a["duration"])
    if dur < 0 or dur > horizon:
      raise ValueError(f"activity {a['id']!r} duration {dur} invalid for horizon {horizon}")
    rel = max(0, int(a.get("release", 0)))
    dl = min(horizon, int(a.get("deadline", horizon))) - dur
    if dl < rel:
      raise ValueError(f"activity {a['id']!r} has empty feasible start window")
    r = range(rel, dl + 1)
    ranges.append(r)
    offsets.append(total_x)
    total_x += len(r)

  cmax_idx = total_x
  total_vars = total_x + 1
  c = np.zeros(total_vars, dtype=float)
  c[cmax_idx] = 1.0
  for i, a in enumerate(acts):
    base = offsets[i]
    cost_a = float(a.get("cost", 0.0))
    for k, t in enumerate(ranges[i]):
      c[base + k] = 1e-4 * float(t) + cost_a

  integ = np.ones(total_vars, dtype=int)
  integ[cmax_idx] = 0
  lb = np.zeros(total_vars, dtype=float)
  ub = np.ones(total_vars, dtype=float)
  ub[cmax_idx] = float(horizon)

  opt_mod = _scipy_opt()
  lin_cons: list[Any] = []
  # 1. Start each activity exactly once + makespan bound
  start_mat = np.zeros((len(acts), total_vars), dtype=float)
  mk_mat = np.zeros((len(acts), total_vars), dtype=float)
  for i, a in enumerate(acts):
    dur = int(a["duration"])
    base = offsets[i]
    for k, t in enumerate(ranges[i]):
      start_mat[i, base + k] = 1.0
      mk_mat[i, base + k] = float(t + dur)
    mk_mat[i, cmax_idx] = -1.0
  lin_cons.append(
      opt_mod.LinearConstraint(start_mat, np.ones(len(acts)), np.ones(len(acts)))
  )
  lin_cons.append(
      opt_mod.LinearConstraint(mk_mat, np.full(len(acts), -np.inf), np.zeros(len(acts)))
  )

  # 2. Precedence constraints: finish(u) + lag <= start(v)
  if precedences:
    prec_rows = np.zeros((len(precedences), total_vars), dtype=float)
    for p_idx, prec in enumerate(precedences):
      if isinstance(prec, dict):
        u_id, v_id = str(prec["pred"]), str(prec["succ"])
        lag = int(prec.get("lag", 0))
      else:
        u_id, v_id = str(prec[0]), str(prec[1])
        lag = int(prec[2]) if len(prec) > 2 else 0
      u, v = id_to_idx[u_id], id_to_idx[v_id]
      dur_u = int(acts[u]["duration"])
      for k, t in enumerate(ranges[u]):
        prec_rows[p_idx, offsets[u] + k] += float(t + dur_u + lag)
      for k, t in enumerate(ranges[v]):
        prec_rows[p_idx, offsets[v] + k] -= float(t)
    lin_cons.append(
        opt_mod.LinearConstraint(
            prec_rows,
            np.full(len(precedences), -np.inf),
            np.zeros(len(precedences)),
        )
    )

  # 3. Resource capacity per period
  for rname, cap in resource_limits.items():
    res_rows = np.zeros((horizon, total_vars), dtype=float)
    for tau in range(horizon):
      for i, a in enumerate(acts):
        dur = int(a["duration"])
        res_map = a.get("resources") or a.get("res") or {}
        req = float(res_map.get(rname, 0.0))
        if req <= 0.0 or dur == 0:
          continue
        base = offsets[i]
        for k, t in enumerate(ranges[i]):
          if t <= tau < t + dur:
            res_rows[tau, base + k] = req
    lin_cons.append(
        opt_mod.LinearConstraint(
            res_rows,
            np.full(horizon, -np.inf),
            np.full(horizon, float(cap)),
        )
    )

  res = opt_mod.milp(
      c=c,
      integrality=integ,
      bounds=opt_mod.Bounds(lb, ub),
      constraints=lin_cons,
  )
  if not res.success or res.x is None:
    raise ValueError(f"RCPSP MILP infeasible: {res.message}")

  schedule: dict[str, dict[str, int]] = {}
  makespan = 0
  for i, a in enumerate(acts):
    base = offsets[i]
    k_best = int(np.argmax(res.x[base : base + len(ranges[i])]))
    t_start = ranges[i][k_best]
    t_end = t_start + int(a["duration"])
    makespan = max(makespan, t_end)
    schedule[str(a["id"])] = {"start": t_start, "end": t_end}

  return {
      "feasible": True,
      "makespan": makespan,
      "schedule": schedule,
      "status": int(res.status),
  }


def solve_structural_fem(problem: dict[str, Any]) -> dict[str, Any]:
  """Delegates to the NumPy/SciPy sparse structural FEM solver in harbor_tools."""
  import harbor_tools  # pylint: disable=import-outside-toplevel

  return harbor_tools.solve_analytical_fem_fallback(problem)


def solve_geospatial_check(spec: dict[str, Any]) -> dict[str, Any]:
  """Delegates to the analytical geodesy/DEM/Manning/acoustic solver in harbor_tools."""
  import harbor_tools  # pylint: disable=import-outside-toplevel

  return harbor_tools.solve_geospatial_fallback(spec)
