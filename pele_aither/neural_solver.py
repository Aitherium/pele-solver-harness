"""Pure-CPU Residual MLP & 5-Member Deep Ensemble Surrogate with Optional C99 Kernel.

100% PLE-Bench compliant:
- Pure CPU NumPy/SciPy + optional on-the-fly C99 shared library (`pele_mlp.c`)
- Zero PyTorch/JAX/GPU dependency, <50 MB RAM, <5 MB disk, zero network calls
- Exact analytical backpropagation + AdamW + cosine LR annealing + input/output standardization
- Calibrated epistemic uncertainty `(obj_mean, obj_std, cons_mean, cons_std)`,
  Probability of Feasibility P(G=1) = prod_k Phi(c_hat_k / sigma_k), and
  Constrained Expected Improvement (cEI).
"""

from __future__ import annotations

import ctypes
import dataclasses
import math
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
from scipy.special import ndtr

_C_LIB_LOCK = threading.Lock()
_C_LIB_LOADED = False
_C_LIB: ctypes.CDLL | None = None
_C_LIB_PATH: Path | None = None

_DOUBLE_PTR = ctypes.POINTER(ctypes.c_double)


def _configure_c_lib(lib: ctypes.CDLL) -> ctypes.CDLL:
    lib.pele_mlp_forward_batch.argtypes = [
        _DOUBLE_PTR,  # X
        ctypes.c_int,  # N
        ctypes.c_int,  # in_dim
        ctypes.c_int,  # hidden_dim
        ctypes.c_int,  # out_dim
        _DOUBLE_PTR,  # x_mean
        _DOUBLE_PTR,  # x_inv_std
        _DOUBLE_PTR,  # W1
        _DOUBLE_PTR,  # b1
        _DOUBLE_PTR,  # W2
        _DOUBLE_PTR,  # b2
        _DOUBLE_PTR,  # W3
        _DOUBLE_PTR,  # b3
        _DOUBLE_PTR,  # W4
        _DOUBLE_PTR,  # b4
        _DOUBLE_PTR,  # y_mean
        _DOUBLE_PTR,  # y_std
        _DOUBLE_PTR,  # out
    ]
    lib.pele_mlp_forward_batch.restype = None

    lib.pele_mlp_ensemble_forward_batch.argtypes = [
        _DOUBLE_PTR,  # X
        ctypes.c_int,  # M
        ctypes.c_int,  # N
        ctypes.c_int,  # in_dim
        ctypes.c_int,  # hidden_dim
        ctypes.c_int,  # out_dim
        _DOUBLE_PTR,  # x_mean_all
        _DOUBLE_PTR,  # x_inv_std_all
        _DOUBLE_PTR,  # W1_all
        _DOUBLE_PTR,  # b1_all
        _DOUBLE_PTR,  # W2_all
        _DOUBLE_PTR,  # b2_all
        _DOUBLE_PTR,  # W3_all
        _DOUBLE_PTR,  # b3_all
        _DOUBLE_PTR,  # W4_all
        _DOUBLE_PTR,  # b4_all
        _DOUBLE_PTR,  # y_mean_all
        _DOUBLE_PTR,  # y_std_all
        _DOUBLE_PTR,  # mean_out
        _DOUBLE_PTR,  # std_out
    ]
    lib.pele_mlp_ensemble_forward_batch.restype = None
    return lib


def _load_c_kernel() -> ctypes.CDLL | None:
    """Compiles (if needed) and loads `libpele_mlp.so`; returns None on fallback."""
    global _C_LIB_LOADED, _C_LIB, _C_LIB_PATH
    if _C_LIB_LOADED:
        return _C_LIB

    with _C_LIB_LOCK:
        if _C_LIB_LOADED:
            return _C_LIB
        _C_LIB_LOADED = True

        c_src = Path(__file__).resolve().parent / "csrc" / "pele_mlp.c"
        if not c_src.exists():
            return None

        # Always cache compiled shared library in temp dir (works under read-only /opt/harness/src)
        so_dir = Path(tempfile.gettempdir()) / "pele_aither_csrc"
        so_dir.mkdir(parents=True, exist_ok=True)
        so_path = so_dir / "libpele_mlp.so"

        needs_build = (not so_path.exists()) or (
            so_path.stat().st_mtime < c_src.stat().st_mtime
        )
        if needs_build:
            cc = shutil.which("gcc") or shutil.which("cc")
            if cc is None:
                return None
            tmp_so = so_dir / f"libpele_mlp.{os.getpid()}.tmp.so"
            cmd = [
                cc,
                "-O3",
                "-shared",
                "-fPIC",
                "-std=c99",
                "-o",
                str(tmp_so),
                str(c_src),
                "-lm",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    check=False,
                    capture_output=True,
                    timeout=30,
                )
                if proc.returncode != 0 or not tmp_so.exists():
                    tmp_so.unlink(missing_ok=True)
                    return None
                os.replace(tmp_so, so_path)
            except (OSError, subprocess.SubprocessError):
                tmp_so.unlink(missing_ok=True)
                return None

        try:
            lib = ctypes.CDLL(str(so_path))
            _C_LIB = _configure_c_lib(lib)
            _C_LIB_PATH = so_path
        except OSError:
            _C_LIB = None
            _C_LIB_PATH = None
        return _C_LIB


def is_c_kernel_available() -> bool:
    """Returns True if the compiled C99 batched MLP kernel is loaded and ready."""
    return _load_c_kernel() is not None


def get_c_kernel_path() -> Path | None:
    """Returns the path to the loaded `libpele_mlp.so`, or None if using NumPy fallback."""
    _load_c_kernel()
    return _C_LIB_PATH


def _sigmoid(z: np.ndarray) -> np.ndarray:
    """Numerically stable logistic sigmoid."""
    pos = z >= 0.0
    out = np.empty_like(z, dtype=np.float64)
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    ez = np.exp(z[~pos])
    out[~pos] = ez / (1.0 + ez)
    return out


def _silu(z: np.ndarray) -> np.ndarray:
    """SiLU / Swish activation: z * sigmoid(z)."""
    return z * _sigmoid(z)


def _silu_and_grad(z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Returns (silu(z), d/dz silu(z)) without redundant exp() evaluations."""
    sig = _sigmoid(z)
    act = z * sig
    grad = sig * (1.0 + z * (1.0 - sig))
    return act, grad


def _as_c_ptr(arr: np.ndarray) -> Any:
    return arr.ctypes.data_as(_DOUBLE_PTR)


class ResidualMLP:
    """Pure-NumPy Residual MLP with exact analytical backprop and AdamW.

    Architecture:
        x_s = (x - x_mean) / x_std
        h0  = silu(x_s @ W1 + b1)                [in_dim -> hidden_dim]
        r1  = silu(h0  @ W2 + b2)                [hidden_dim -> hidden_dim]
        h1  = h0 + (r1 @ W3 + b3)                [residual skip connection]
        y_s = h1 @ W4 + b4                       [hidden_dim -> out_dim]
        y   = y_s * y_std + y_mean
    """

    PARAM_NAMES = ("W1", "b1", "W2", "b2", "W3", "b3", "W4", "b4")
    WEIGHT_NAMES = ("W1", "W2", "W3", "W4")

    def __init__(
        self,
        in_dim: int,
        out_dim: int,
        *,
        hidden_dim: int = 64,
        lr: float = 1.4e-2,
        min_lr: float = 2e-4,
        weight_decay: float = 1.5e-2,
        epochs: int = 90,
        grad_clip: float = 5.0,
        seed: int = 42,
    ) -> None:
        if in_dim <= 0 or out_dim <= 0 or hidden_dim <= 0:
            raise ValueError("in_dim, out_dim, and hidden_dim must be positive")
        self.in_dim = int(in_dim)
        self.out_dim = int(out_dim)
        self.hidden_dim = int(hidden_dim)
        self.lr = float(lr)
        self.min_lr = float(min_lr)
        self.weight_decay = float(weight_decay)
        self.epochs = int(epochs)
        self.grad_clip = float(grad_clip)
        self.seed = int(seed)

        rng = np.random.default_rng(self.seed)
        h = self.hidden_dim
        self.params: dict[str, np.ndarray] = {
            "W1": np.ascontiguousarray(
                rng.normal(0.0, math.sqrt(2.0 / self.in_dim), size=(self.in_dim, h)),
                dtype=np.float64,
            ),
            "b1": np.zeros(h, dtype=np.float64),
            "W2": np.ascontiguousarray(
                rng.normal(0.0, math.sqrt(2.0 / h), size=(h, h)),
                dtype=np.float64,
            ),
            "b2": np.zeros(h, dtype=np.float64),
            "W3": np.ascontiguousarray(
                rng.normal(0.0, 0.5 * math.sqrt(1.0 / h), size=(h, h)),
                dtype=np.float64,
            ),
            "b3": np.zeros(h, dtype=np.float64),
            "W4": np.ascontiguousarray(
                rng.normal(0.0, math.sqrt(1.0 / h), size=(h, self.out_dim)),
                dtype=np.float64,
            ),
            "b4": np.zeros(self.out_dim, dtype=np.float64),
        }

        self.x_mean = np.zeros(self.in_dim, dtype=np.float64)
        self.x_std = np.ones(self.in_dim, dtype=np.float64)
        self.x_inv_std = np.ones(self.in_dim, dtype=np.float64)
        self.y_mean = np.zeros(self.out_dim, dtype=np.float64)
        self.y_std = np.ones(self.out_dim, dtype=np.float64)
        self.final_loss: float = float("inf")

    def loss_and_grads_standardized(
        self,
        x_s: np.ndarray,
        y_s: np.ndarray,
    ) -> tuple[float, dict[str, np.ndarray]]:
        """Computes exact MSE loss `0.5 * mean((y_hat - y_s)^2)` and analytical gradients."""
        p = self.params
        n = x_s.shape[0]
        scale = 1.0 / float(n * self.out_dim)

        z1 = x_s @ p["W1"] + p["b1"]
        h0, dsilu1 = _silu_and_grad(z1)

        z2 = h0 @ p["W2"] + p["b2"]
        r1, dsilu2 = _silu_and_grad(z2)

        z3 = r1 @ p["W3"] + p["b3"]
        h1 = h0 + z3

        y_hat = h1 @ p["W4"] + p["b4"]
        err = y_hat - y_s
        loss = 0.5 * float(np.mean(err * err))

        # Backprop
        dy = err * scale
        dW4 = h1.T @ dy
        db4 = np.sum(dy, axis=0)

        dh1 = dy @ p["W4"].T
        dW3 = r1.T @ dh1
        db3 = np.sum(dh1, axis=0)

        dr1 = dh1 @ p["W3"].T
        dz2 = dr1 * dsilu2
        dW2 = h0.T @ dz2
        db2 = np.sum(dz2, axis=0)

        # Residual skip adds dh1 directly into dh0
        dh0 = dh1 + dz2 @ p["W2"].T
        dz1 = dh0 * dsilu1
        dW1 = x_s.T @ dz1
        db1 = np.sum(dz1, axis=0)

        grads = {
            "W1": dW1,
            "b1": db1,
            "W2": dW2,
            "b2": db2,
            "W3": dW3,
            "b3": db3,
            "W4": dW4,
            "b4": db4,
        }
        return loss, grads

    def fit(self, x: np.ndarray, y: np.ndarray) -> ResidualMLP:
        """Fits the ResidualMLP with automatic standardization, AdamW, and cosine LR."""
        x_arr = np.asarray(x, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr.reshape(-1, self.in_dim)
        if y_arr.ndim == 1:
            y_arr = y_arr.reshape(-1, self.out_dim)
        if x_arr.shape[0] != y_arr.shape[0] or x_arr.shape[0] == 0:
            raise ValueError("x and y must have matching non-zero sample counts")

        self.x_mean = np.ascontiguousarray(np.mean(x_arr, axis=0), dtype=np.float64)
        x_std = np.std(x_arr, axis=0)
        self.x_std = np.ascontiguousarray(np.where(x_std > 1e-12, x_std, 1.0), dtype=np.float64)
        self.x_inv_std = np.ascontiguousarray(1.0 / self.x_std, dtype=np.float64)

        self.y_mean = np.ascontiguousarray(np.mean(y_arr, axis=0), dtype=np.float64)
        y_std = np.std(y_arr, axis=0)
        self.y_std = np.ascontiguousarray(np.where(y_std > 1e-12, y_std, 1.0), dtype=np.float64)

        x_s = (x_arr - self.x_mean) * self.x_inv_std
        y_s = (y_arr - self.y_mean) / self.y_std

        beta1 = 0.9
        beta2 = 0.999
        eps = 1e-8
        m_state = {k: np.zeros_like(v) for k, v in self.params.items()}
        v_state = {k: np.zeros_like(v) for k, v in self.params.items()}

        best_loss = float("inf")
        best_params = {k: v.copy() for k, v in self.params.items()}

        total_steps = max(1, self.epochs)
        for step in range(1, total_steps + 1):
            loss, grads = self.loss_and_grads_standardized(x_s, y_s)
            if loss < best_loss:
                best_loss = loss
                for k in self.PARAM_NAMES:
                    best_params[k][...] = self.params[k]

            if self.grad_clip > 0.0:
                sq_norm = sum(float(np.sum(g * g)) for g in grads.values())
                gnorm = math.sqrt(sq_norm)
                if gnorm > self.grad_clip:
                    clip_scale = self.grad_clip / (gnorm + 1e-12)
                    for k in self.PARAM_NAMES:
                        grads[k] = grads[k] * clip_scale

            # Cosine annealing schedule
            progress = float(step - 1) / float(max(1, total_steps - 1))
            lr_t = self.min_lr + 0.5 * (self.lr - self.min_lr) * (1.0 + math.cos(math.pi * progress))

            bc1 = 1.0 - (beta1**step)
            bc2 = 1.0 - (beta2**step)
            for k in self.PARAM_NAMES:
                g = grads[k]
                m_k = beta1 * m_state[k] + (1.0 - beta1) * g
                v_k = beta2 * v_state[k] + (1.0 - beta2) * (g * g)
                m_state[k] = m_k
                v_state[k] = v_k

                m_hat = m_k / bc1
                v_hat = v_k / bc2

                # Decoupled AdamW weight decay on weight matrices only
                if k in self.WEIGHT_NAMES and self.weight_decay > 0.0:
                    self.params[k] *= 1.0 - lr_t * self.weight_decay
                self.params[k] -= lr_t * m_hat / (np.sqrt(v_hat) + eps)

        # Final check after last update
        final_loss, _ = self.loss_and_grads_standardized(x_s, y_s)
        if final_loss < best_loss:
            best_loss = final_loss
        else:
            for k in self.PARAM_NAMES:
                self.params[k] = np.ascontiguousarray(best_params[k], dtype=np.float64)

        self.final_loss = float(best_loss)
        return self

    def _predict_batch_numpy(self, x_2d: np.ndarray) -> np.ndarray:
        p = self.params
        x_s = (x_2d - self.x_mean) * self.x_inv_std
        h0 = _silu(x_s @ p["W1"] + p["b1"])
        r1 = _silu(h0 @ p["W2"] + p["b2"])
        h1 = h0 + (r1 @ p["W3"] + p["b3"])
        y_s = h1 @ p["W4"] + p["b4"]
        return y_s * self.y_std + self.y_mean

    def predict_batch(self, x: np.ndarray, *, use_c_kernel: bool = True) -> np.ndarray:
        """Predicts outputs for a batch of inputs `x` of shape `(N, in_dim)` or `(in_dim,)`."""
        x_arr = np.asarray(x, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr.reshape(1, self.in_dim)
        x_c = np.ascontiguousarray(x_arr, dtype=np.float64)
        n = x_c.shape[0]

        if use_c_kernel:
            lib = _load_c_kernel()
            if lib is not None:
                out = np.empty((n, self.out_dim), dtype=np.float64)
                p = self.params
                lib.pele_mlp_forward_batch(
                    _as_c_ptr(x_c),
                    n,
                    self.in_dim,
                    self.hidden_dim,
                    self.out_dim,
                    _as_c_ptr(self.x_mean),
                    _as_c_ptr(self.x_inv_std),
                    _as_c_ptr(p["W1"]),
                    _as_c_ptr(p["b1"]),
                    _as_c_ptr(p["W2"]),
                    _as_c_ptr(p["b2"]),
                    _as_c_ptr(p["W3"]),
                    _as_c_ptr(p["b3"]),
                    _as_c_ptr(p["W4"]),
                    _as_c_ptr(p["b4"]),
                    _as_c_ptr(self.y_mean),
                    _as_c_ptr(self.y_std),
                    _as_c_ptr(out),
                )
                return out

        return self._predict_batch_numpy(x_c)


@dataclasses.dataclass(frozen=True)
class EnsemblePrediction:
    """Batched predictive distribution from `NeuralConstraintEnsemble`."""

    obj_mean: np.ndarray
    obj_std: np.ndarray
    cons_mean: np.ndarray
    cons_std: np.ndarray
    prob_feasible: np.ndarray


class NeuralConstraintEnsemble:
    """5-Member Deep Ensemble of `ResidualMLP` models for constrained optimization.

    Predicts objective + K constraint margins jointly with epistemic uncertainty,
    Probability of Feasibility P(G=1) = prod_k Phi(c_hat_k / sigma_k), and
    Constrained Expected Improvement (cEI).
    """

    def __init__(
        self,
        in_dim: int,
        n_constraints: int,
        *,
        n_members: int = 5,
        hidden_dim: int = 64,
        lr: float = 1.4e-2,
        min_lr: float = 2e-4,
        weight_decay: float = 1.5e-2,
        epochs: int = 90,
        seed: int = 42,
        use_c_kernel: bool = True,
    ) -> None:
        if in_dim <= 0 or n_members <= 0 or n_constraints < 0:
            raise ValueError("invalid ensemble dimensions")
        self.in_dim = int(in_dim)
        self.n_constraints = int(n_constraints)
        self.out_dim = 1 + self.n_constraints
        self.n_members = int(n_members)
        self.hidden_dim = int(hidden_dim)
        self.lr = float(lr)
        self.min_lr = float(min_lr)
        self.weight_decay = float(weight_decay)
        self.epochs = int(epochs)
        self.seed = int(seed)
        self.use_c_kernel = bool(use_c_kernel)

        self.members: list[ResidualMLP] = []
        self._packed: dict[str, np.ndarray] | None = None

    def _pack_for_c_kernel(self) -> None:
        """Packs all member weights into contiguous C-order arrays for single-call dispatch."""
        if not self.members:
            self._packed = None
            return
        self._packed = {
            "x_mean": np.ascontiguousarray(np.stack([m.x_mean for m in self.members], axis=0)),
            "x_inv_std": np.ascontiguousarray(
                np.stack([m.x_inv_std for m in self.members], axis=0)
            ),
            "W1": np.ascontiguousarray(np.stack([m.params["W1"] for m in self.members], axis=0)),
            "b1": np.ascontiguousarray(np.stack([m.params["b1"] for m in self.members], axis=0)),
            "W2": np.ascontiguousarray(np.stack([m.params["W2"] for m in self.members], axis=0)),
            "b2": np.ascontiguousarray(np.stack([m.params["b2"] for m in self.members], axis=0)),
            "W3": np.ascontiguousarray(np.stack([m.params["W3"] for m in self.members], axis=0)),
            "b3": np.ascontiguousarray(np.stack([m.params["b3"] for m in self.members], axis=0)),
            "W4": np.ascontiguousarray(np.stack([m.params["W4"] for m in self.members], axis=0)),
            "b4": np.ascontiguousarray(np.stack([m.params["b4"] for m in self.members], axis=0)),
            "y_mean": np.ascontiguousarray(np.stack([m.y_mean for m in self.members], axis=0)),
            "y_std": np.ascontiguousarray(np.stack([m.y_std for m in self.members], axis=0)),
        }

    def fit(
        self,
        x: np.ndarray,
        y_obj: np.ndarray,
        y_cons: np.ndarray | None = None,
    ) -> NeuralConstraintEnsemble:
        """Fits `n_members` independently initialized/bootstrapped `ResidualMLP` models."""
        x_arr = np.asarray(x, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr.reshape(-1, self.in_dim)
        n = x_arr.shape[0]
        obj_arr = np.asarray(y_obj, dtype=np.float64).reshape(n, 1)

        if self.n_constraints > 0:
            if y_cons is None:
                raise ValueError("y_cons required when n_constraints > 0")
            cons_arr = np.asarray(y_cons, dtype=np.float64).reshape(n, self.n_constraints)
            y_all = np.hstack([obj_arr, cons_arr])
            feas_mask = np.all(cons_arr >= -1e-9, axis=1)
            feas_indices = np.flatnonzero(feas_mask)
        else:
            y_all = obj_arr
            feas_indices = np.array([], dtype=np.int64)

        self.members = []
        rng = np.random.default_rng(self.seed)

        for m in range(self.n_members):
            mlp = ResidualMLP(
                in_dim=self.in_dim,
                out_dim=self.out_dim,
                hidden_dim=self.hidden_dim,
                lr=self.lr,
                min_lr=self.min_lr,
                weight_decay=self.weight_decay,
                epochs=self.epochs,
                seed=self.seed + m * 997,
            )
            if m == 0 or n < 6:
                idx = np.arange(n, dtype=np.int64)
            elif n <= 20:
                # Full-coverage bootstrap: retain every point once + random resampled duplicates
                # so small engineering datasets never drop the sole feasible boundary anchor.
                extra = rng.integers(0, n, size=max(2, n // 3))
                idx = np.concatenate([np.arange(n, dtype=np.int64), extra])
            else:
                idx = rng.integers(0, n, size=n)
                # Ensure at least one feasible observation is retained when available
                if feas_indices.size > 0 and not np.any(np.isin(idx, feas_indices)):
                    idx[0] = int(rng.choice(feas_indices))

            mlp.fit(x_arr[idx], y_all[idx])
            self.members.append(mlp)

        self._pack_for_c_kernel()
        return self

    def predict_batch(
        self,
        x: np.ndarray,
        *,
        safety_margin: float = 0.0,
        use_c_kernel: bool | None = None,
    ) -> EnsemblePrediction:
        """Predicts `(obj_mean, obj_std, cons_mean, cons_std, prob_feasible)` for batch `x`."""
        if not self.members:
            raise RuntimeError("ensemble has not been fitted")
        x_arr = np.asarray(x, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr.reshape(1, self.in_dim)
        x_c = np.ascontiguousarray(x_arr, dtype=np.float64)
        n = x_c.shape[0]

        want_c = self.use_c_kernel if use_c_kernel is None else bool(use_c_kernel)
        lib = _load_c_kernel() if want_c else None

        if lib is not None and self._packed is not None:
            mean_all = np.empty((n, self.out_dim), dtype=np.float64)
            std_all = np.empty((n, self.out_dim), dtype=np.float64)
            pk = self._packed
            lib.pele_mlp_ensemble_forward_batch(
                _as_c_ptr(x_c),
                self.n_members,
                n,
                self.in_dim,
                self.hidden_dim,
                self.out_dim,
                _as_c_ptr(pk["x_mean"]),
                _as_c_ptr(pk["x_inv_std"]),
                _as_c_ptr(pk["W1"]),
                _as_c_ptr(pk["b1"]),
                _as_c_ptr(pk["W2"]),
                _as_c_ptr(pk["b2"]),
                _as_c_ptr(pk["W3"]),
                _as_c_ptr(pk["b3"]),
                _as_c_ptr(pk["W4"]),
                _as_c_ptr(pk["b4"]),
                _as_c_ptr(pk["y_mean"]),
                _as_c_ptr(pk["y_std"]),
                _as_c_ptr(mean_all),
                _as_c_ptr(std_all),
            )
        else:
            preds = np.stack([m._predict_batch_numpy(x_c) for m in self.members], axis=0)
            mean_all = np.mean(preds, axis=0)
            std_all = np.std(preds, axis=0)

        obj_mean = mean_all[:, 0]
        obj_std = np.maximum(std_all[:, 0], 1e-6)
        if self.n_constraints > 0:
            cons_mean = mean_all[:, 1:]
            cons_std = np.maximum(std_all[:, 1:], 1e-6)
            z_cons = (cons_mean - float(safety_margin)) / cons_std
            prob_feasible = np.prod(ndtr(z_cons), axis=1)
        else:
            cons_mean = np.empty((n, 0), dtype=np.float64)
            cons_std = np.empty((n, 0), dtype=np.float64)
            prob_feasible = np.ones(n, dtype=np.float64)

        return EnsemblePrediction(
            obj_mean=obj_mean,
            obj_std=obj_std,
            cons_mean=cons_mean,
            cons_std=cons_std,
            prob_feasible=prob_feasible,
        )

    def constrained_expected_improvement(
        self,
        x: np.ndarray,
        *,
        best_feasible_obj: float | None,
        sense: str = "min",
        safety_margin: float = 0.0,
        xi: float = 0.01,
        use_c_kernel: bool | None = None,
    ) -> tuple[np.ndarray, EnsemblePrediction]:
        """Computes Constrained Expected Improvement `cEI(x) = EI(x) * P(G=1 | x)`."""
        pred = self.predict_batch(x, safety_margin=safety_margin, use_c_kernel=use_c_kernel)
        pof = pred.prob_feasible

        if best_feasible_obj is None:
            return pof, pred

        sense_low = sense.strip().lower()
        if sense_low == "min":
            improvement = float(best_feasible_obj) - pred.obj_mean - float(xi)
        elif sense_low == "max":
            improvement = pred.obj_mean - float(best_feasible_obj) - float(xi)
        else:
            raise ValueError(f"unsupported sense {sense!r}; expected 'min' or 'max'")

        z = improvement / pred.obj_std
        pdf = np.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
        cdf = ndtr(z)
        ei = np.maximum(0.0, improvement * cdf + pred.obj_std * pdf)
        cei = ei * pof
        return cei, pred
