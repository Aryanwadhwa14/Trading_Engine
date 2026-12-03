"""
research/walk_forward.py
────────────────────────
Chronological train / validation / untouched-holdout splitting and
rolling walk-forward evaluation.

Rules & Leakage Controls:
- Strictly chronological: never shuffles financial time series.
- Final holdout period is isolated upfront and never used during parameter selection.
- Reports stability across folds rather than cherry-picking a single window.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from backtest.event_loop import run_portfolio_backtest
from research.experiment_tracker import ExperimentRegistry


@dataclass(frozen=True)
class WalkForwardWindow:
    """One chronological train + validation window."""
    fold_id: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    val_start: pd.Timestamp
    val_end: pd.Timestamp


@dataclass(frozen=True)
class ChronologicalSplit:
    """Complete walk-forward development folds plus untouched final holdout."""
    windows: list[WalkForwardWindow]
    holdout_start: pd.Timestamp
    holdout_end: pd.Timestamp


def build_walk_forward_splits(
    timestamps: pd.DatetimeIndex | list[pd.Timestamp],
    n_folds: int = 3,
    holdout_fraction: float = 0.20,
    train_fraction_of_window: float = 0.65,
) -> ChronologicalSplit:
    """
    Build strictly chronological rolling walk-forward windows with an isolated final holdout.

    Example for 1000 bars, holdout_fraction=0.20, n_folds=3:
    - Holdout: last 20% of timestamps (bars 800..999) — untouched during selection.
    - Development: first 80% (bars 0..799), split into 3 rolling or contiguous validation folds
      each preceded by a chronological training window.
    """
    if n_folds < 1:
        raise ValueError(f"n_folds must be >= 1, got {n_folds}")
    if not (0.0 < holdout_fraction < 0.8):
        raise ValueError(f"holdout_fraction must be in (0, 0.8), got {holdout_fraction}")
    if not (0.2 < train_fraction_of_window < 0.9):
        raise ValueError(f"train_fraction_of_window must be in (0.2, 0.9), got {train_fraction_of_window}")

    sorted_ts = pd.DatetimeIndex(sorted(set(timestamps)))
    n_total = len(sorted_ts)
    if n_total < (n_folds + 2) * 10:
        raise ValueError(f"Not enough timestamps ({n_total}) for {n_folds} walk-forward folds.")

    holdout_idx = int(n_total * (1.0 - holdout_fraction))
    dev_ts = sorted_ts[:holdout_idx]
    holdout_ts = sorted_ts[holdout_idx:]

    n_dev = len(dev_ts)
    # Divide development set into expanding/rolling folds:
    # Reserve initial min_train, then split remaining dev_ts into `n_folds` equal validation blocks
    initial_train_len = max(20, int(n_dev * train_fraction_of_window * 0.6))
    remaining = n_dev - initial_train_len
    val_block_len = remaining // n_folds
    if val_block_len < 10:
        raise ValueError("Validation block too small; reduce n_folds or provide more data.")

    windows: list[WalkForwardWindow] = []
    for k in range(n_folds):
        val_start_idx = initial_train_len + k * val_block_len
        val_end_idx = (val_start_idx + val_block_len - 1) if k < n_folds - 1 else (n_dev - 1)
        train_end_idx = val_start_idx - 1

        windows.append(WalkForwardWindow(
            fold_id=k + 1,
            train_start=dev_ts[0],
            train_end=dev_ts[train_end_idx],
            val_start=dev_ts[val_start_idx],
            val_end=dev_ts[val_end_idx],
        ))

    return ChronologicalSplit(
        windows=windows,
        holdout_start=holdout_ts[0],
        holdout_end=holdout_ts[-1],
    )


def _slice_data_by_window(
    data_by_symbol: dict[str, pd.DataFrame],
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> dict[str, pd.DataFrame]:
    """Slice each symbol DataFrame to [start_ts, end_ts] chronologically."""
    sliced: dict[str, pd.DataFrame] = {}
    for sym, df in data_by_symbol.items():
        idx = df.index
        # Align timezone comparison if needed
        s_ts = start_ts.tz_localize(idx.tz) if (idx.tz is not None and start_ts.tz is None) else (
            start_ts.tz_convert(idx.tz) if (idx.tz is not None and start_ts.tz is not None) else start_ts.tz_localize(None)
        )
        e_ts = end_ts.tz_localize(idx.tz) if (idx.tz is not None and end_ts.tz is None) else (
            end_ts.tz_convert(idx.tz) if (idx.tz is not None and end_ts.tz is not None) else end_ts.tz_localize(None)
        )
        sub = df.loc[(idx >= s_ts) & (idx <= e_ts)]
        if len(sub) >= 6:
            sliced[sym] = sub
    return sliced


@dataclass
class WalkForwardResult:
    """Aggregated out-of-sample walk-forward results across all validation folds."""
    fold_metrics: list[dict[str, Any]]
    mean_net_return_pct: float
    std_net_return_pct: float
    worst_max_drawdown_pct: float
    mean_turnover_ratio: float
    total_trades: int
    positive_folds: int
    n_folds: int


def run_walk_forward(
    data_by_symbol: dict[str, pd.DataFrame],
    config: dict[str, Any],
    split: ChronologicalSplit,
    registry: ExperimentRegistry | None = None,
    notes: str = "",
) -> WalkForwardResult:
    """
    Evaluate `config` across all chronological walk-forward validation folds.
    Does NOT touch the final holdout period.
    """
    fold_metrics: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        for w in split.windows:
            val_data = _slice_data_by_window(data_by_symbol, w.val_start, w.val_end)
            if not val_data:
                continue

            cfg = config.copy()
            cfg["UPLOAD_TO_SHEETS"] = False
            cfg["RUN_DIR"] = tmp
            cfg["SPLIT_LABEL"] = f"walk_forward_fold_{w.fold_id}"

            start_str = w.val_start.strftime("%Y-%m-%d")
            end_str = w.val_end.strftime("%Y-%m-%d")

            _, _, meta = run_portfolio_backtest(val_data, cfg, start_str, end_str)
            m = dict(meta["metrics"])
            m["fold_id"] = w.fold_id
            m["val_start"] = start_str
            m["val_end"] = end_str
            fold_metrics.append(m)

            if registry is not None:
                registry.log_experiment(
                    config=cfg,
                    symbols=list(val_data.keys()),
                    split_label=cfg["SPLIT_LABEL"],
                    start_date=start_str,
                    end_date=end_str,
                    metrics=m,
                    notes=notes,
                )

    if not fold_metrics:
        return WalkForwardResult(
            fold_metrics=[],
            mean_net_return_pct=0.0,
            std_net_return_pct=0.0,
            worst_max_drawdown_pct=0.0,
            mean_turnover_ratio=0.0,
            total_trades=0,
            positive_folds=0,
            n_folds=0,
        )

    rets = [m["net_return_pct"] for m in fold_metrics]
    dds = [m["max_drawdown_pct"] for m in fold_metrics]
    turns = [m["turnover_ratio"] for m in fold_metrics]
    trades_sum = sum(m["total_trades"] for m in fold_metrics)
    pos_folds = sum(1 for r in rets if r > 0)

    return WalkForwardResult(
        fold_metrics=fold_metrics,
        mean_net_return_pct=round(float(np.mean(rets)), 4),
        std_net_return_pct=round(float(np.std(rets)), 4),
        worst_max_drawdown_pct=round(float(np.min(dds)), 4),
        mean_turnover_ratio=round(float(np.mean(turns)), 2),
        total_trades=trades_sum,
        positive_folds=pos_folds,
        n_folds=len(fold_metrics),
    )


def evaluate_holdout(
    data_by_symbol: dict[str, pd.DataFrame],
    config: dict[str, Any],
    split: ChronologicalSplit,
    registry: ExperimentRegistry | None = None,
    notes: str = "Final untouched holdout evaluation",
) -> dict[str, Any]:
    """
    Evaluate a finalized configuration ONCE on the untouched holdout period.
    """
    holdout_data = _slice_data_by_window(data_by_symbol, split.holdout_start, split.holdout_end)
    if not holdout_data:
        raise ValueError("Holdout slice contains insufficient data.")

    with tempfile.TemporaryDirectory() as tmp:
        cfg = config.copy()
        cfg["UPLOAD_TO_SHEETS"] = False
        cfg["RUN_DIR"] = tmp
        cfg["SPLIT_LABEL"] = "holdout_test"

        start_str = split.holdout_start.strftime("%Y-%m-%d")
        end_str = split.holdout_end.strftime("%Y-%m-%d")
        _, _, meta = run_portfolio_backtest(holdout_data, cfg, start_str, end_str)
        metrics = dict(meta["metrics"])

        if registry is not None:
            registry.log_experiment(
                config=cfg,
                symbols=list(holdout_data.keys()),
                split_label="holdout_test",
                start_date=start_str,
                end_date=end_str,
                metrics=metrics,
                notes=notes,
            )
        return metrics

