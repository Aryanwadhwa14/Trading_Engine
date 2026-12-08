"""
ml/inference.py
───────────────
Schema-verified inference for causal ML signal scoring.

Guarantees that the inference feature columns match the trained model's
`feature_schema` in exact order and names before generating probabilities.
"""

from __future__ import annotations

import pandas as pd

from ml.features import compute_causal_features
from ml.train import ModelArtifact


def score_dataframe(df: pd.DataFrame, artifact: ModelArtifact) -> pd.Series:
    """
    Compute causal features on `df`, validate schema against `artifact.feature_schema`,
    and return predicted positive-class probabilities indexed to `df.index`.
    """
    features = compute_causal_features(df)

    if list(features.columns) != list(artifact.feature_schema):
        raise ValueError(
            f"Inference feature schema mismatch: got {list(features.columns)}, "
            f"expected {artifact.feature_schema}"
        )

    probs = artifact.model.predict_proba(features)[:, 1]
    return pd.Series(probs, index=df.index, name="ml_prob")

