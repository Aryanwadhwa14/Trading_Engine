"""
ml/evaluate.py
──────────────
Predictive evaluation, feature ablation, and net-of-cost trading comparison
between ML-filtered signals and the unfiltered EMA baseline.
"""

from __future__ import annotations

import tempfile
from typing import Any, Callable

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)

from backtest.event_loop import run_portfolio_backtest
from ml.features import FEATURE_SCHEMA
from ml.inference import score_dataframe
from ml.train import train_model


def compute_predictive_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.5,
) -> dict[str, Any]:
    """Compute ROC-AUC, PR-AUC, Brier score, precision, recall, and base rate."""
    y_t = np.asarray(y_true, dtype=int)
    y_p = np.asarray(y_prob, dtype=float)
    y_pred = (y_p >= threshold).astype(int)

    unique = np.unique(y_t)
    roc_auc = round(float(roc_auc_score(y_t, y_p)), 4) if len(unique) >= 2 else None
    pr_auc = round(float(average_precision_score(y_t, y_p)), 4) if len(unique) >= 2 else None

    return {
        "n_samples": int(len(y_t)),
        "base_rate": round(float(np.mean(y_t)), 4) if len(y_t) > 0 else 0.0,
        "roc_auc": roc_auc,
        "pr_auc": pr_auc,
        "brier_score": round(float(brier_score_loss(y_t, y_p)), 4) if len(y_t) > 0 else None,
        "precision": round(float(precision_score(y_t, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_t, y_pred, zero_division=0)), 4),
    }


def run_feature_ablation(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    model_builder: Callable[[], Any],
) -> pd.DataFrame:
    """
    Leave-one-out feature ablation: measures change in validation ROC-AUC and Brier
    score when each feature is removed from the model.
    """
    tr_mask = y_train.notna()
    val_mask = y_val.notna()
    X_tr = X_train.loc[tr_mask]
    y_tr = y_train.loc[tr_mask].astype(int)
    X_v = X_val.loc[val_mask]
    y_v = y_val.loc[val_mask].astype(int)

    full_model = model_builder()
    full_model.fit(X_tr, y_tr)
    full_probs = full_model.predict_proba(X_v)[:, 1]
    full_metrics = compute_predictive_metrics(y_v.values, full_probs)
    base_auc = full_metrics["roc_auc"]
    base_brier = full_metrics["brier_score"]

    rows = [{
        "dropped_feature": "NONE (Full Model)",
        "roc_auc": base_auc,
        "auc_delta": 0.0 if base_auc is not None else None,
        "brier_score": base_brier,
        "brier_delta": 0.0 if base_brier is not None else None,
    }]

    for feat in FEATURE_SCHEMA:
        keep_cols = [c for c in X_tr.columns if c != feat]
        m = model_builder()
        m.fit(X_tr[keep_cols], y_tr)
        probs = m.predict_proba(X_v[keep_cols])[:, 1]
        met = compute_predictive_metrics(y_v.values, probs)
        auc_delta = round(met["roc_auc"] - base_auc, 4) if (met["roc_auc"] is not None and base_auc is not None) else None
        brier_delta = round(met["brier_score"] - base_brier, 4) if (met["brier_score"] is not None and base_brier is not None) else None
        rows.append({
            "dropped_feature": feat,
            "roc_auc": met["roc_auc"],
            "auc_delta": auc_delta,
            "brier_score": met["brier_score"],
            "brier_delta": brier_delta,
        })

    return pd.DataFrame(rows)


def compare_ml_vs_baseline(
    val_data_by_symbol: dict[str, pd.DataFrame],
    artifact: Any,
    base_config: dict[str, Any],
    start_date: str,
    end_date: str,
    ml_min_prob: float = 0.50,
) -> dict[str, Any]:
    """
    Simulate net trading performance after costs on `val_data_by_symbol` for:
    1. Unfiltered EMA baseline
    2. ML-filtered EMA (skips signals where ml_prob < ml_min_prob)
    """
    with tempfile.TemporaryDirectory() as tmp:
        # 1. Unfiltered EMA baseline
        cfg_base = base_config.copy()
        cfg_base["UPLOAD_TO_SHEETS"] = False
        cfg_base["RUN_DIR"] = tmp
        cfg_base["ML_MIN_PROB"] = None
        cfg_base["SPLIT_LABEL"] = "validation_unfiltered"
        _, _, meta_base = run_portfolio_backtest(val_data_by_symbol, cfg_base, start_date, end_date)

        # 2. ML-filtered EMA
        scored_data: dict[str, pd.DataFrame] = {}
        for sym, df in val_data_by_symbol.items():
            d = df.copy()
            d["ml_prob"] = score_dataframe(d, artifact)
            scored_data[sym] = d

        cfg_ml = base_config.copy()
        cfg_ml["UPLOAD_TO_SHEETS"] = False
        cfg_ml["RUN_DIR"] = tmp
        cfg_ml["ML_MIN_PROB"] = ml_min_prob
        cfg_ml["SPLIT_LABEL"] = f"validation_ml_p{ml_min_prob:.2f}"
        _, _, meta_ml = run_portfolio_backtest(scored_data, cfg_ml, start_date, end_date)

    return {
        "unfiltered_baseline": meta_base["metrics"],
        "ml_filtered": meta_ml["metrics"],
        "ml_min_prob": ml_min_prob,
    }

