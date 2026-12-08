"""
ml/baselines.py
───────────────
Simple, interpretable baseline models for financial time-series classification.

Hierarchy (per system_design.md):
1. Naive baseline (training base-rate / majority class)
2. Linear / Logistic Regression baseline (with Median Imputer + StandardScaler inside Pipeline)
3. Shallow regularized Decision Tree baseline (max_depth=3)
4. Regularized Histogram Gradient Boosting baseline (HistGradientBoostingClassifier)
"""

from __future__ import annotations

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier


class NaiveBaseRateClassifier(BaseEstimator, ClassifierMixin):
    """Predicts constant positive probability equal to the training set base rate."""

    def fit(self, X, y):
        y_arr = np.asarray(y, dtype=float)
        self.classes_ = np.array([0, 1])
        self.pos_rate_ = float(np.mean(y_arr)) if len(y_arr) > 0 else 0.5
        return self

    def predict_proba(self, X):
        n = len(X)
        p1 = np.full(n, self.pos_rate_, dtype=float)
        p0 = 1.0 - p1
        return np.column_stack([p0, p1])

    def predict(self, X):
        probs = self.predict_proba(X)[:, 1]
        return (probs >= 0.5).astype(int)


def build_naive_baseline() -> NaiveBaseRateClassifier:
    """Return a naive base-rate classifier."""
    return NaiveBaseRateClassifier()


def build_logistic_baseline(
    C: float = 1.0,
    class_weight: str | None = "balanced",
    random_state: int = 42,
) -> Pipeline:
    """Return a leakage-safe Pipeline: Imputer -> StandardScaler -> LogisticRegression."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(
            C=C,
            class_weight=class_weight,
            max_iter=1000,
            random_state=random_state,
        )),
    ])


def build_tree_baseline(
    max_depth: int = 3,
    min_samples_leaf: int = 20,
    class_weight: str | None = "balanced",
    random_state: int = 42,
) -> Pipeline:
    """Return a shallow regularized DecisionTree pipeline."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("clf", DecisionTreeClassifier(
            max_depth=max_depth,
            min_samples_leaf=min_samples_leaf,
            class_weight=class_weight,
            random_state=random_state,
        )),
    ])


def build_gbdt_baseline(
    max_depth: int = 3,
    max_leaf_nodes: int = 15,
    min_samples_leaf: int = 30,
    l2_regularization: float = 2.0,
    learning_rate: float = 0.05,
    max_iter: int = 100,
    random_state: int = 42,
) -> Pipeline:
    """Return a heavily regularized Histogram Gradient Boosting pipeline."""
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("clf", HistGradientBoostingClassifier(
            max_depth=max_depth,
            max_leaf_nodes=max_leaf_nodes,
            min_samples_leaf=min_samples_leaf,
            l2_regularization=l2_regularization,
            learning_rate=learning_rate,
            max_iter=max_iter,
            class_weight="balanced",
            random_state=random_state,
        )),
    ])
