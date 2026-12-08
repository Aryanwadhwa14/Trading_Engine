"""ML research lane package."""
from ml.baselines import (
    NaiveBaseRateClassifier,
    build_gbdt_baseline,
    build_logistic_baseline,
    build_naive_baseline,
    build_tree_baseline,
)
from ml.evaluate import (
    compare_ml_vs_baseline,
    compute_predictive_metrics,
    run_feature_ablation,
)
from ml.features import FEATURE_SCHEMA, compute_causal_features
from ml.inference import score_dataframe
from ml.labels import generate_forward_labels, generate_meta_labels
from ml.splits import PurgedWalkForwardSplit, generate_purged_splits
from ml.train import ModelArtifact, load_model_artifact, save_model_artifact, train_model

__all__ = [
    "FEATURE_SCHEMA",
    "ModelArtifact",
    "NaiveBaseRateClassifier",
    "PurgedWalkForwardSplit",
    "build_gbdt_baseline",
    "build_logistic_baseline",
    "build_naive_baseline",
    "build_tree_baseline",
    "compare_ml_vs_baseline",
    "compute_causal_features",
    "compute_predictive_metrics",
    "generate_forward_labels",
    "generate_meta_labels",
    "generate_purged_splits",
    "load_model_artifact",
    "run_feature_ablation",
    "save_model_artifact",
    "score_dataframe",
    "train_model",
]
