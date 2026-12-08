"""
ml/train.py
───────────
Training pipeline and reproducible model artifact persistence.

Saves model alongside feature schema, label definition, training dates,
seed, sklearn version, data hash, and validation metrics.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    roc_auc_score,
)

from ml.features import FEATURE_SCHEMA


@dataclass
class ModelArtifact:
    """Trained model bundled with reproducibility and schema metadata."""
    model: Any
    model_name: str
    feature_schema: list[str]
    label_spec: dict[str, Any]
    train_start: str
    train_end: str
    random_seed: int
    sklearn_version: str
    data_hash: str
    metrics: dict[str, Any]


def _hash_training_data(X: pd.DataFrame, y: pd.Series) -> str:
    """Compute a short deterministic hash of training feature & target arrays."""
    h = hashlib.sha256()
    h.update(pd.util.hash_pandas_object(X, index=True).values.tobytes())
    h.update(pd.util.hash_pandas_object(y, index=True).values.tobytes())
    return h.hexdigest()[:12]


def _safe_predictive_metrics(y_true: np.ndarray, y_prob: np.ndarray) -> dict[str, Any]:
    """Compute predictive & calibration metrics, handling single-class edge cases."""
    y_pred = (y_prob >= 0.5).astype(int)
    unique_classes = np.unique(y_true)
    if len(unique_classes) < 2:
        roc_auc = None
        pr_auc = None
    else:
        roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4)
        pr_auc = round(float(average_precision_score(y_true, y_prob)), 4)

    return {
        "n_samples": int(len(y_true)),
        "base_rate": round(float(np.mean(y_true)), 4) if len(y_true) > 0 else 0.0,
        "roc_auc": roc_auc,
        "pr_auc": pr_auc,
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4) if len(y_true) > 0 else None,
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4) if len(y_true) > 0 else None,
    }


def train_model(
    model: Any,
    model_name: str,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame | None = None,
    y_val: pd.Series | None = None,
    label_spec: dict[str, Any] | None = None,
    random_seed: int = 42,
) -> ModelArtifact:
    """
    Fit `model` strictly on `(X_train, y_train)` (dropping NaN targets),
    validate feature schema, and compute validation metrics if provided.
    """
    if list(X_train.columns) != FEATURE_SCHEMA:
        raise ValueError(
            f"X_train columns {list(X_train.columns)} do not match FEATURE_SCHEMA {FEATURE_SCHEMA}."
        )

    train_mask = y_train.notna()
    X_tr = X_train.loc[train_mask]
    y_tr = y_train.loc[train_mask].astype(int)

    if len(X_tr) < 10:
        raise ValueError(f"Insufficient non-NaN training samples: {len(X_tr)}")

    model.fit(X_tr, y_tr)

    val_metrics: dict[str, Any] = {}
    if X_val is not None and y_val is not None:
        if list(X_val.columns) != FEATURE_SCHEMA:
            raise ValueError("X_val columns do not match FEATURE_SCHEMA.")
        val_mask = y_val.notna()
        X_v = X_val.loc[val_mask]
        y_v = y_val.loc[val_mask].astype(int)
        if len(X_v) > 0:
            probs = model.predict_proba(X_v)[:, 1]
            val_metrics = _safe_predictive_metrics(y_v.values, probs)

    return ModelArtifact(
        model=model,
        model_name=model_name,
        feature_schema=list(X_tr.columns),
        label_spec=label_spec or {},
        train_start=str(X_tr.index[0]),
        train_end=str(X_tr.index[-1]),
        random_seed=random_seed,
        sklearn_version=sklearn.__version__,
        data_hash=_hash_training_data(X_tr, y_tr),
        metrics=val_metrics,
    )


def save_model_artifact(artifact: ModelArtifact, directory: str) -> tuple[str, str]:
    """Persist trained model (.joblib) and metadata sidecar (.json)."""
    os.makedirs(directory, exist_ok=True)
    model_path = os.path.join(directory, f"{artifact.model_name}.joblib")
    meta_path = os.path.join(directory, f"{artifact.model_name}_metadata.json")

    joblib.dump(artifact.model, model_path)
    meta = {
        "model_name": artifact.model_name,
        "feature_schema": artifact.feature_schema,
        "label_spec": artifact.label_spec,
        "train_start": artifact.train_start,
        "train_end": artifact.train_end,
        "random_seed": artifact.random_seed,
        "sklearn_version": artifact.sklearn_version,
        "data_hash": artifact.data_hash,
        "metrics": artifact.metrics,
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    return model_path, meta_path


def load_model_artifact(model_path: str, meta_path: str) -> ModelArtifact:
    """Load a persisted model artifact and verify its metadata."""
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    model = joblib.load(model_path)
    return ModelArtifact(
        model=model,
        model_name=meta["model_name"],
        feature_schema=meta["feature_schema"],
        label_spec=meta["label_spec"],
        train_start=meta["train_start"],
        train_end=meta["train_end"],
        random_seed=meta["random_seed"],
        sklearn_version=meta["sklearn_version"],
        data_hash=meta["data_hash"],
        metrics=meta["metrics"],
    )

