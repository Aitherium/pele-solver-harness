"""AitherOS PELE Full-Stack Module.

100% compliant with PLE-Bench competition rules:
- Pure in-container CPU Python / NumPy / SciPy
- Zero external network calls
- Zero hard-coded task answers
- Zero reading of `artifacts/` or graders
- Calls only the single declared MODEL_NAME via OPENAI_BASE_URL / MODEL_BASE_URL
"""

from pele_aither.adapter import AitherPeleAdapter
from pele_aither.context_budget import (
    ContextBudgetConfig,
    ContextEntry,
    EvictionReport,
    RevolvingDoorContextPipeline,
    apply_claude_cache_breakpoints,
    estimate_tokens,
    normalize_messages_for_model,
)
from pele_aither.deliverable_guard import (
    DeliverableAuditReport,
    DeliverableOracle,
    DeliverableSpec,
    LoopStallBreaker,
    StallCheck,
    ToolCallValidator,
    ToolValidationResult,
    deduplicate_deliverable_paths,
    recommended_inference_params,
)
from pele_aither.neural_solver import (
    EnsemblePrediction,
    NeuralConstraintEnsemble,
    ResidualMLP,
    is_c_kernel_available,
)
from pele_aither.task_doc_index import CitationResult, DocChunk, TaskDocIndex
from pele_aither.world_optimizer import (
    DesignObservation,
    RegularizedRBFSurrogate,
    WorldModelOptimizer,
    compute_ple_score,
)

__all__ = [
    "AitherPeleAdapter",
    "CitationResult",
    "ContextBudgetConfig",
    "ContextEntry",
    "DeliverableAuditReport",
    "DeliverableOracle",
    "DeliverableSpec",
    "DesignObservation",
    "DocChunk",
    "EnsemblePrediction",
    "EvictionReport",
    "LoopStallBreaker",
    "NeuralConstraintEnsemble",
    "RegularizedRBFSurrogate",
    "ResidualMLP",
    "RevolvingDoorContextPipeline",
    "StallCheck",
    "TaskDocIndex",
    "ToolCallValidator",
    "ToolValidationResult",
    "WorldModelOptimizer",
    "apply_claude_cache_breakpoints",
    "compute_ple_score",
    "deduplicate_deliverable_paths",
    "estimate_tokens",
    "is_c_kernel_available",
    "normalize_messages_for_model",
    "recommended_inference_params",
]
