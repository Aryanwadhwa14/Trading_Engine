"""Quant research, experiment tracking, and walk-forward validation package."""
from research.experiment_tracker import (
    ExperimentRecord,
    ExperimentRegistry,
    compute_config_hash,
)
from research.parameter_search import (
    ParameterTrial,
    compute_robustness_score,
    run_cost_sensitivity,
    run_parameter_search,
)
from research.walk_forward import (
    ChronologicalSplit,
    WalkForwardResult,
    WalkForwardWindow,
    build_walk_forward_splits,
    evaluate_holdout,
    run_walk_forward,
)

__all__ = [
    "ChronologicalSplit",
    "ExperimentRecord",
    "ExperimentRegistry",
    "ParameterTrial",
    "WalkForwardResult",
    "WalkForwardWindow",
    "build_walk_forward_splits",
    "compute_config_hash",
    "compute_robustness_score",
    "evaluate_holdout",
    "run_cost_sensitivity",
    "run_parameter_search",
    "run_walk_forward",
]

