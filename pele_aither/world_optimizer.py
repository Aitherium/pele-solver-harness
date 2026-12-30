"""CPU World-Model + Surrogate Optimizer targeting PLE's exact scoring formula.

Targets:
    s = 0.4 * p + 0.6 * G * O'

where:
    p  in [0, 1] : deliverable/process completeness
    G  in {0, 1} : hard feasibility gate (1 iff all safety/constraint margins >= 0)
    O' in [0, 1] : normalized soft objective improvement over naive baseline

Maintains regularized RBF surrogates (pure NumPy/SciPy on CPU) over evaluated
design candidates (`observe(params, constraints, objective)`) and runs
barrier-penalized constrained optimization (`propose_next()`) via SciPy
`differential_evolution` + `Nelder-Mead` local polish to drive G -> 1 and
O' -> 1.0 between LLM turns.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from scipy import optimize as scipy_opt

from pele_aither.neural_solver import NeuralConstraintEnsemble

_VALID_BACKENDS = frozenset({"neural_ensemble", "rbf", "auto"})


def compute_ple_score(
    constraints: Mapping[str, float],
    objective: float,
    *,
    o_naive: float,
    o_target: float,
    sense: str = "min",
    p: float = 1.0,
    tol: float = 1e-9,
) -> dict[str, float]:
    """Computes exact PLE-Bench metrics: G, min_margin, O', and s = 0.4*p + 0.6*G*O'."""
    p_clamped = float(np.clip(p, 0.0, 1.0))
    margins = [float(v) for v in constraints.values()]
    min_margin = min(margins) if margins else 0.0
    g_gate = 1 if (math.isfinite(min_margin) and min_margin >= -tol) else 0

    sense_low = sense.strip().lower()
    if sense_low == "min":
        denom = float(o_naive - o_target)
        raw_op = (float(o_naive) - float(objective)) / denom if abs(denom) > 1e-12 else 0.0
    elif sense_low == "max":
        denom = float(o_target - o_naive)
        raw_op = (float(objective) - float(o_naive)) / denom if abs(denom) > 1e-12 else 0.0
    else:
        raise ValueError(f"unsupported sense {sense!r}; expected 'min' or 'max'")

    o_prime = float(np.clip(raw_op, 0.0, 1.0)) if math.isfinite(raw_op) else 0.0
    score_s = 0.4 * p_clamped + 0.6 * float(g_gate) * o_prime
    return {
        "G": float(g_gate),
        "p": p_clamped,
        "O": float(objective),
        "O_prime": o_prime,
        "s": float(score_s),
        "min_margin": float(min_margin),
    }


@dataclasses.dataclass(frozen=True)
class DesignObservation:
    """One evaluated design candidate in the world model."""

    index: int
    params: np.ndarray
    constraints: dict[str, float]
    objective: float
    o_prime: float
    G: int
    p: float
    s: float
    min_margin: float


class RegularizedRBFSurrogate:
    """Fast CPU regularized multiquadric RBF surrogate with linear polynomial tail."""

    def __init__(self, *, reg: float = 1e-4, epsilon: float | None = None) -> None:
        self.reg = float(reg)
        self.epsilon = epsilon
        self._x_train: np.ndarray | None = None
        self._weights: np.ndarray | None = None
        self._poly_weights: np.ndarray | None = None
        self._y_mean: float = 0.0
        self._y_std: float = 1.0
        self._eps_eff: float = 0.35

    def fit(self, x_norm: np.ndarray, y: np.ndarray) -> RegularizedRBFSurrogate:
        """Fits the surrogate on normalized inputs `x_norm` in [0, 1]^d."""
        x = np.asarray(x_norm, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
        if x.ndim == 1:
            x = x.reshape(-1, 1)
        n, d = x.shape
        self._x_train = x.copy()
        self._y_mean = float(np.mean(y_arr))
        y_std = float(np.std(y_arr))
        self._y_std = y_std if y_std > 1e-12 else 1.0
        y_scaled = (y_arr - self._y_mean) / self._y_std

        dists = np.linalg.norm(x[:, None, :] - x[None, :, :], axis=-1)
        if self.epsilon is not None:
            self._eps_eff = float(self.epsilon)
        else:
            nonzero = dists[dists > 1e-9]
            self._eps_eff = float(np.median(nonzero)) if nonzero.size > 0 else 0.35
            self._eps_eff = max(0.05, min(2.0, self._eps_eff))

        k_mat = np.sqrt(dists * dists + self._eps_eff * self._eps_eff)
        k_reg = k_mat + self.reg * np.eye(n, dtype=np.float64)

        if n >= d + 2:
            p_mat = np.hstack([np.ones((n, 1), dtype=np.float64), x])
            aug = np.zeros((n + d + 1, n + d + 1), dtype=np.float64)
            aug[:n, :n] = k_reg
            aug[:n, n:] = p_mat
            aug[n:, :n] = p_mat.T
            aug[n:, n:] = -1e-8 * np.eye(d + 1, dtype=np.float64)
            rhs = np.zeros(n + d + 1, dtype=np.float64)
            rhs[:n] = y_scaled
            try:
                sol = np.linalg.solve(aug, rhs)
            except np.linalg.LinAlgError:
                sol, *_ = np.linalg.lstsq(aug, rhs, rcond=None)
            self._weights = sol[:n]
            self._poly_weights = sol[n:]
        else:
            try:
                sol = np.linalg.solve(k_reg, y_scaled)
            except np.linalg.LinAlgError:
                sol, *_ = np.linalg.lstsq(k_reg, y_scaled, rcond=None)
            self._weights = sol
            self._poly_weights = None
        return self

    def predict(self, x_norm: np.ndarray) -> float:
        """Predicts scalar output at normalized point `x_norm` in [0, 1]^d."""
        if self._x_train is None or self._weights is None:
            raise RuntimeError("surrogate has not been fitted")
        u = np.asarray(x_norm, dtype=np.float64).reshape(-1)
        diffs = self._x_train - u[None, :]
        dists = np.linalg.norm(diffs, axis=-1)
        phi = np.sqrt(dists * dists + self._eps_eff * self._eps_eff)
        val = float(np.dot(phi, self._weights))
        if self._poly_weights is not None:
            val += float(self._poly_weights[0] + np.dot(self._poly_weights[1:], u))
        return self._y_mean + self._y_std * val


def _halton_point(index: int, dim: int) -> np.ndarray:
    """Deterministic low-discrepancy Halton point in [0.05, 0.95]^dim."""
    primes = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53)
    out = np.zeros(dim, dtype=np.float64)
    for d in range(dim):
        base = primes[d % len(primes)]
        f = 1.0
        r = 0.0
        i = index + 1
        while i > 0:
            f /= base
            r += f * (i % base)
            i //= base
        out[d] = 0.05 + 0.90 * r
    return out


class WorldModelOptimizer:
    """Constrained surrogate optimizer targeting `s = 0.4*p + 0.6*G*O'`."""

    def __init__(
        self,
        param_names: Sequence[str],
        bounds: Sequence[tuple[float, float]],
        *,
        sense: str = "min",
        o_naive: float = 1.0,
        o_target: float = 0.0,
        p_score: float = 1.0,
        reg: float = 1e-4,
        seed: int = 42,
        surrogate_backend: str = "neural_ensemble",
        ensemble_members: int = 5,
        neural_hidden_dim: int = 64,
        neural_epochs: int = 80,
        use_c_kernel: bool = True,
    ) -> None:
        if len(param_names) != len(bounds) or not param_names:
            raise ValueError("param_names and bounds must have the same non-zero length")
        backend_low = surrogate_backend.strip().lower()
        if backend_low not in _VALID_BACKENDS:
            raise ValueError(
                f"unsupported surrogate_backend {surrogate_backend!r}; "
                f"expected one of {sorted(_VALID_BACKENDS)}"
            )
        self.param_names = [str(n) for n in param_names]
        self.bounds = [(float(lo), float(hi)) for lo, hi in bounds]
        for lo, hi in self.bounds:
            if not (math.isfinite(lo) and math.isfinite(hi) and hi > lo):
                raise ValueError(f"invalid finite bound ({lo}, {hi})")
        self.dim = len(self.param_names)
        self.lo = np.array([b[0] for b in self.bounds], dtype=np.float64)
        self.hi = np.array([b[1] for b in self.bounds], dtype=np.float64)
        self.span = self.hi - self.lo
        self.sense = sense.strip().lower()
        self.o_naive = float(o_naive)
        self.o_target = float(o_target)
        self.p_score = float(p_score)
        self.reg = float(reg)
        self.seed = int(seed)
        self.surrogate_backend = backend_low
        self.ensemble_members = int(ensemble_members)
        self.neural_hidden_dim = int(neural_hidden_dim)
        self.neural_epochs = int(neural_epochs)
        self.use_c_kernel = bool(use_c_kernel)

        self.observations: list[DesignObservation] = []
        self._constraint_names: list[str] = []
        self._obj_surrogate: RegularizedRBFSurrogate | None = None
        self._con_surrogates: dict[str, RegularizedRBFSurrogate] = {}
        self._neural_ensemble: NeuralConstraintEnsemble | None = None
        self._fitted_backend: str = backend_low
        self._dirty = True
        self._proposal_count = 0

    @property
    def active_backend(self) -> str:
        """Resolved surrogate backend for the current observation count."""
        if self.surrogate_backend == "rbf":
            return "rbf"
        if self.surrogate_backend == "auto":
            return "neural_ensemble" if len(self.observations) >= 8 else "rbf"
        return "neural_ensemble"

    def _to_norm(self, params: np.ndarray) -> np.ndarray:
        return np.clip((np.asarray(params, dtype=np.float64) - self.lo) / self.span, 0.0, 1.0)

    def _from_norm(self, u: np.ndarray) -> np.ndarray:
        return self.lo + np.clip(np.asarray(u, dtype=np.float64), 0.0, 1.0) * self.span

    def _coerce_params(self, params: Sequence[float] | Mapping[str, float]) -> np.ndarray:
        if isinstance(params, Mapping):
            arr = np.array([float(params[k]) for k in self.param_names], dtype=np.float64)
        else:
            arr = np.asarray(params, dtype=np.float64).reshape(-1)
        if arr.size != self.dim:
            raise ValueError(f"expected {self.dim} parameters, got {arr.size}")
        if not np.all(np.isfinite(arr)):
            raise ValueError("parameters must be finite")
        return arr

    def observe(
        self,
        params: Sequence[float] | Mapping[str, float],
        constraints: Mapping[str, float],
        objective: float,
        *,
        p: float | None = None,
    ) -> DesignObservation:
        """Records one evaluated design candidate and updates PLE score state."""
        x = self._coerce_params(params)
        con_dict = {str(k): float(v) for k, v in constraints.items()}
        for cname in con_dict:
            if cname not in self._constraint_names:
                self._constraint_names.append(cname)

        scored = compute_ple_score(
            con_dict,
            float(objective),
            o_naive=self.o_naive,
            o_target=self.o_target,
            sense=self.sense,
            p=self.p_score if p is None else float(p),
        )
        obs = DesignObservation(
            index=len(self.observations),
            params=x,
            constraints=con_dict,
            objective=float(objective),
            o_prime=float(scored["O_prime"]),
            G=int(scored["G"]),
            p=float(scored["p"]),
            s=float(scored["s"]),
            min_margin=float(scored["min_margin"]),
        )
        self.observations.append(obs)
        self._dirty = True
        return obs

    def best(self) -> DesignObservation | None:
        """Returns the best observed candidate by lexicographic (G, s, min_margin)."""
        if not self.observations:
            return None
        return max(self.observations, key=lambda o: (o.G, round(o.s, 10), o.min_margin))

    def fit(self) -> None:
        """Fits active surrogate backend (`neural_ensemble` or `rbf`) on observed designs."""
        if not self.observations:
            raise RuntimeError("cannot fit surrogate with zero observations")
        x_norm = np.vstack([self._to_norm(o.params) for o in self.observations])
        y_obj = np.array([o.objective for o in self.observations], dtype=np.float64)
        backend = self.active_backend

        if backend == "neural_ensemble":
            n_cons = len(self._constraint_names)
            y_cons = (
                np.column_stack(
                    [
                        np.array(
                            [o.constraints.get(cname, 0.0) for o in self.observations],
                            dtype=np.float64,
                        )
                        for cname in self._constraint_names
                    ]
                )
                if n_cons > 0
                else np.empty((len(self.observations), 0), dtype=np.float64)
            )
            self._neural_ensemble = NeuralConstraintEnsemble(
                in_dim=self.dim,
                n_constraints=n_cons,
                n_members=self.ensemble_members,
                hidden_dim=self.neural_hidden_dim,
                epochs=self.neural_epochs,
                seed=self.seed + len(self.observations) * 31,
                use_c_kernel=self.use_c_kernel,
            ).fit(x_norm, y_obj, y_cons)
            self._fitted_backend = "neural_ensemble"
        else:
            self._obj_surrogate = RegularizedRBFSurrogate(reg=self.reg).fit(x_norm, y_obj)
            self._con_surrogates.clear()
            for cname in self._constraint_names:
                y_c = np.array(
                    [o.constraints.get(cname, 0.0) for o in self.observations],
                    dtype=np.float64,
                )
                self._con_surrogates[cname] = RegularizedRBFSurrogate(reg=self.reg).fit(
                    x_norm, y_c
                )
            self._fitted_backend = "rbf"
        self._dirty = False

    def predict(self, params: Sequence[float] | Mapping[str, float]) -> dict[str, Any]:
        """Predicts objective, constraint margins, and estimated PLE score at `params`."""
        if self._dirty:
            self.fit()
        u = self._to_norm(self._coerce_params(params))

        if self._fitted_backend == "neural_ensemble":
            assert self._neural_ensemble is not None
            pred = self._neural_ensemble.predict_batch(u)
            obj_hat = float(pred.obj_mean[0])
            obj_std = float(pred.obj_std[0])
            cons_hat = {
                cname: float(pred.cons_mean[0, idx])
                for idx, cname in enumerate(self._constraint_names)
            }
            cons_std = {
                cname: float(pred.cons_std[0, idx])
                for idx, cname in enumerate(self._constraint_names)
            }
            scored = compute_ple_score(
                cons_hat,
                obj_hat,
                o_naive=self.o_naive,
                o_target=self.o_target,
                sense=self.sense,
                p=self.p_score,
            )
            return {
                "objective": obj_hat,
                "objective_std": obj_std,
                "constraints": cons_hat,
                "constraints_std": cons_std,
                "prob_feasible": float(pred.prob_feasible[0]),
                "backend": "neural_ensemble",
                **scored,
            }

        assert self._obj_surrogate is not None
        obj_hat = self._obj_surrogate.predict(u)
        cons_hat = {k: sur.predict(u) for k, sur in self._con_surrogates.items()}
        scored = compute_ple_score(
            cons_hat,
            obj_hat,
            o_naive=self.o_naive,
            o_target=self.o_target,
            sense=self.sense,
            p=self.p_score,
        )
        return {"objective": obj_hat, "constraints": cons_hat, "backend": "rbf", **scored}

    def propose_next(
        self,
        *,
        safety_margin: float = 0.0,
        exploration: float = 0.04,
        maxiter: int = 45,
        popsize: int = 8,
    ) -> np.ndarray:
        """Proposes the next design candidate to drive G -> 1 and O' -> 1.0."""
        self._proposal_count += 1
        min_init = max(4, self.dim + 1)
        if len(self.observations) < min_init:
            u = _halton_point(len(self.observations) + self._proposal_count - 1, self.dim)
            return self._from_norm(u)

        if self._dirty:
            self.fit()

        x_obs_norm = np.vstack([self._to_norm(o.params) for o in self.observations])
        best_obs = self.best()
        has_feasible = bool(best_obs is not None and best_obs.G == 1)
        best_feas_obj = float(best_obs.objective) if (has_feasible and best_obs is not None) else None

        denom = (
            float(self.o_naive - self.o_target)
            if self.sense == "min"
            else float(self.o_target - self.o_naive)
        )
        if abs(denom) < 1e-12:
            denom = 1.0

        unit_bounds = [(0.0, 1.0)] * self.dim

        if self._fitted_backend == "neural_ensemble":
            assert self._neural_ensemble is not None
            ens = self._neural_ensemble
            xi = 0.01 * abs(denom)

            def acq_batch(u_batch: np.ndarray) -> np.ndarray:
                u_clip = np.clip(np.asarray(u_batch, dtype=np.float64), 0.0, 1.0)
                if u_clip.ndim == 1:
                    u_clip = u_clip.reshape(1, self.dim)
                cei, pred = ens.constrained_expected_improvement(
                    u_clip,
                    best_feasible_obj=best_feas_obj,
                    sense=self.sense,
                    safety_margin=safety_margin,
                    xi=xi,
                )
                if self.sense == "min":
                    op_raw = (self.o_naive - pred.obj_mean) / denom
                else:
                    op_raw = (pred.obj_mean - self.o_naive) / denom
                op_eff = np.clip(op_raw, -1.0, 1.5)

                if pred.cons_mean.shape[1] > 0:
                    eff_cons = (
                        pred.cons_mean - 0.25 * pred.cons_std
                        if has_feasible
                        else pred.cons_mean
                    )
                    deficits = np.maximum(0.0, float(safety_margin) - eff_cons)
                    viol_lin = np.sum(deficits, axis=1)
                    viol_sq = np.sum(deficits * deficits, axis=1)
                else:
                    viol_lin = np.zeros(u_clip.shape[0], dtype=np.float64)
                    viol_sq = np.zeros(u_clip.shape[0], dtype=np.float64)

                dists = np.linalg.norm(u_clip[:, None, :] - x_obs_norm[None, :, :], axis=-1)
                min_d = np.min(dists, axis=1)
                dup_pen = np.where(min_d < 0.025, 0.25 * (0.025 - min_d) / 0.025, 0.0)
                cei_norm = np.clip(cei / abs(denom), 0.0, 2.0)

                if not has_feasible:
                    return (
                        100.0 * viol_lin
                        + 500.0 * viol_sq
                        - 5.0 * pred.prob_feasible
                        - 0.15 * op_eff
                        - exploration * min_d
                        + dup_pen
                    )
                return (
                    -op_eff
                    - 1.0 * cei_norm
                    + 60.0 * viol_lin
                    + 600.0 * viol_sq
                    - exploration * min_d
                    + dup_pen
                )

            def de_vec_acq(u_cols: np.ndarray) -> np.ndarray:
                return acq_batch(u_cols.T)

            def scalar_acq(u_raw: np.ndarray) -> float:
                return float(acq_batch(np.asarray(u_raw, dtype=np.float64).reshape(1, -1))[0])

            de_res = scipy_opt.differential_evolution(
                de_vec_acq,
                bounds=unit_bounds,
                seed=self.seed + self._proposal_count,
                maxiter=maxiter,
                popsize=popsize,
                polish=False,
                tol=1e-4,
                vectorized=True,
                updating="deferred",
            )
            acquisition = scalar_acq
        else:
            assert self._obj_surrogate is not None

            def acquisition(u_raw: np.ndarray) -> float:
                u = np.clip(np.asarray(u_raw, dtype=np.float64), 0.0, 1.0)
                obj_hat = self._obj_surrogate.predict(u)  # type: ignore[union-attr]
                if self.sense == "min":
                    op_raw = (self.o_naive - obj_hat) / denom
                else:
                    op_raw = (obj_hat - self.o_naive) / denom
                op_eff = float(np.clip(op_raw, -1.0, 1.5))

                viol_lin = 0.0
                viol_sq = 0.0
                for sur in self._con_surrogates.values():
                    m_hat = sur.predict(u)
                    deficit = safety_margin - m_hat
                    if deficit > 0.0:
                        viol_lin += deficit
                        viol_sq += deficit * deficit

                dists = np.linalg.norm(x_obs_norm - u[None, :], axis=-1)
                min_d = float(np.min(dists))
                dup_pen = 0.25 * (0.025 - min_d) / 0.025 if min_d < 0.025 else 0.0

                if not has_feasible:
                    return (
                        100.0 * viol_lin
                        + 500.0 * viol_sq
                        - 0.15 * op_eff
                        - exploration * min_d
                        + dup_pen
                    )
                return -op_eff + 60.0 * viol_lin + 600.0 * viol_sq - exploration * min_d + dup_pen

            de_res = scipy_opt.differential_evolution(
                acquisition,
                bounds=unit_bounds,
                seed=self.seed + self._proposal_count,
                maxiter=maxiter,
                popsize=popsize,
                polish=False,
                tol=1e-4,
            )

        best_u = np.clip(np.asarray(de_res.x, dtype=np.float64), 0.0, 1.0)
        best_val = float(de_res.fun)

        # Local Nelder-Mead polish from DE winner and from best observed candidate
        polish_starts = [best_u]
        if best_obs is not None:
            polish_starts.append(self._to_norm(best_obs.params))
        for u0 in polish_starts:
            nm = scipy_opt.minimize(
                acquisition,
                u0,
                method="Nelder-Mead",
                options={"maxiter": 80, "xatol": 1e-4, "fatol": 1e-4},
            )
            u_cand = np.clip(np.asarray(nm.x, dtype=np.float64), 0.0, 1.0)
            val_cand = float(acquisition(u_cand))
            if val_cand < best_val:
                best_u = u_cand
                best_val = val_cand

        return self._from_norm(best_u)

    def summary_for_context(self) -> str:
        """Compact state summary suitable for the P2 `world_model_state` stream."""
        best = self.best()
        if best is None:
            return f"WorldModelOptimizer({self.param_names}): 0 observations."
        param_str = ", ".join(
            f"{name}={val:.4g}" for name, val in zip(self.param_names, best.params, strict=False)
        )
        return (
            f"Evaluated: {len(self.observations)} candidates | "
            f"Best: G={best.G}, O'={best.o_prime:.4f}, s={best.s:.4f}, "
            f"min_margin={best.min_margin:.4g} | params=({param_str})"
        )
