"""Drop-in `AitherPeleAdapter` bridging AitherOS PELE stack into `pele-harness/harness.py`.

Designed for a clean ~10-line integration into `RoleAgent` without mutating
`pele-harness` transport, model-family compliance, or WebSocket protocol.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pele_aither.context_budget import (
    ContextBudgetConfig,
    RevolvingDoorContextPipeline,
    normalize_messages_for_model,
)
from pele_aither.deliverable_guard import (
    DeliverableAuditReport,
    DeliverableOracle,
    DeliverableSpec,
    LoopStallBreaker,
    PhysicsCheckFn,
    StallCheck,
    ToolCallValidator,
    recommended_inference_params,
)
from pele_aither.task_doc_index import CitationResult, TaskDocIndex
from pele_aither.world_optimizer import DesignObservation, WorldModelOptimizer


class AitherPeleAdapter:
    """Unified facade combining P2 Context Pipeline, Doc Index, World Optimizer, and Guard."""

    def __init__(
        self,
        *,
        model_name: str = "",
        context_config: ContextBudgetConfig | None = None,
        max_identical_calls: int = 3,
        max_consecutive_errors: int = 4,
        surrogate_backend: str = "neural_ensemble",
    ) -> None:
        self.model_name = model_name
        self.surrogate_backend = surrogate_backend
        self.context = RevolvingDoorContextPipeline(context_config)
        self.doc_index = TaskDocIndex()
        self.tool_validator = ToolCallValidator()
        self.stall_breaker = LoopStallBreaker(
            max_identical_calls=max_identical_calls,
            max_consecutive_errors=max_consecutive_errors,
        )
        self.deliverable_oracle = DeliverableOracle()
        self.world_optimizer: WorldModelOptimizer | None = None
        self.workdir: Path | None = None

    def on_session_start(
        self,
        *,
        workdir: str | Path,
        system_rules: str,
        hard_constraints: Sequence[str] = (),
        deliverables: Sequence[DeliverableSpec] = (),
        tools: Sequence[dict[str, Any]] = (),
        index_docs: bool = True,
    ) -> dict[str, Any]:
        """Initializes all subsystems at the start of a PELE task session."""
        self.workdir = Path(workdir).resolve()
        self.context.set_pinned("system_rules", system_rules)
        if hard_constraints:
            self.context.set_pinned(
                "hard_constraints",
                "\n".join(f"- {c}" for c in hard_constraints),
            )
        if deliverables:
            self.context.set_pinned(
                "deliverable_checklist",
                "\n".join(f"- {d.rel_path} ({d.fmt})" for d in deliverables),
            )
            for spec in deliverables:
                self.deliverable_oracle.add_deliverable(spec)
        for tool in tools:
            self.tool_validator.register_tool(tool)

        chunks_indexed = self.doc_index.index_directory(self.workdir) if index_docs else 0
        return {"workdir": str(self.workdir), "chunks_indexed": chunks_indexed}

    def attach_world_optimizer(self, optimizer: WorldModelOptimizer) -> None:
        """Attaches a task-specific surrogate optimizer and publishes initial state."""
        self.world_optimizer = optimizer
        self.context.add("world_model_state", optimizer.summary_for_context(), priority=2.0)

    def create_world_optimizer(
        self,
        param_names: Sequence[str],
        bounds: Sequence[tuple[float, float]],
        *,
        surrogate_backend: str | None = None,
        **kwargs: Any,
    ) -> WorldModelOptimizer:
        """Constructs and attaches a `WorldModelOptimizer` with the configured backend."""
        opt = WorldModelOptimizer(
            param_names=param_names,
            bounds=bounds,
            surrogate_backend=surrogate_backend or self.surrogate_backend,
            **kwargs,
        )
        self.attach_world_optimizer(opt)
        return opt

    def register_physics_check(self, name: str, fn: PhysicsCheckFn) -> None:
        """Registers a deterministic physics/constraint verifier with the pre-submission gate."""
        self.deliverable_oracle.register_physics_check(name, fn)

    def search_docs(
        self,
        query: str,
        *,
        top_k: int = 5,
        inject_into_context: bool = True,
    ) -> list[CitationResult]:
        """Runs hybrid BM25 + dense doc search and optionally injects citations into P2 context."""
        hits = self.doc_index.query(query, top_k=top_k)
        if inject_into_context and hits:
            formatted = "\n".join(f"[{h.citation}] {h.snippet}" for h in hits)
            self.context.add("retrieved_specs", formatted, priority=float(hits[0].score))
        return hits

    def before_tool_call(self, name: str, raw_args: Any) -> tuple[bool, dict[str, Any] | str]:
        """Validates a tool call schema before execution in `RoleAgent.run_tool`."""
        res = self.tool_validator.validate(name, raw_args)
        if not res.ok or res.normalized_args is None:
            return False, "error: tool validation failed: " + "; ".join(res.errors)
        return True, res.normalized_args

    def after_tool_call(
        self,
        name: str,
        args: dict[str, Any],
        result: Any,
        *,
        tool_call_id: str = "",
    ) -> StallCheck:
        """Records tool result into P2 `tool_history` and checks for loops/stalls."""
        self.context.add_message(
            {"role": "tool", "tool_call_id": tool_call_id or name, "content": result},
            stream="tool_history",
        )
        return self.stall_breaker.record(name, args, result)

    def observe_design(
        self,
        params: Sequence[float] | Mapping[str, float],
        constraints: Mapping[str, float],
        objective: float,
    ) -> DesignObservation:
        """Records a design evaluation and refreshes `world_model_state` in P2 context."""
        if self.world_optimizer is None:
            raise RuntimeError("no WorldModelOptimizer attached; call attach_world_optimizer first")
        obs = self.world_optimizer.observe(params, constraints, objective)
        self.context.add("world_model_state", self.world_optimizer.summary_for_context(), priority=2.0)
        return obs

    def propose_next_design(self, **kwargs: Any) -> np.ndarray:
        """Runs CPU surrogate optimization to propose the next candidate design."""
        if self.world_optimizer is None:
            raise RuntimeError("no WorldModelOptimizer attached; call attach_world_optimizer first")
        return self.world_optimizer.propose_next(**kwargs)

    def prepare_messages(self, model_name: str | None = None) -> list[dict[str, Any]]:
        """Builds budget-enforced, Harmony-normalized messages with optional Claude caching."""
        return self.context.build_messages(model_name=model_name or self.model_name)

    def normalize_messages(
        self,
        messages: Sequence[dict[str, Any]],
        model_name: str | None = None,
    ) -> list[dict[str, Any]]:
        """Normalizes raw chat messages (e.g. legacy `functions` -> `tool`) for strict templates."""
        return normalize_messages_for_model(messages, model_name=model_name or self.model_name)

    def recommended_inference_params(
        self,
        model_name: str | None = None,
        *,
        requested_max_tokens: int | None = None,
        requested_max_turns: int | None = None,
    ) -> dict[str, Any]:
        """Returns per-model-family sampling and minimum token/turn guardrails."""
        return recommended_inference_params(
            model_name=model_name or self.model_name,
            requested_max_tokens=requested_max_tokens,
            requested_max_turns=requested_max_turns,
        )

    def can_finalize(self, workdir: str | Path | None = None) -> DeliverableAuditReport:
        """Pre-submission deliverable & physics verification gate."""
        target = workdir or self.workdir
        if target is None:
            raise RuntimeError("workdir not set")
        return self.deliverable_oracle.verify(target)
