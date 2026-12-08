"""
ml/splits.py
────────────
Chronological time-series splits with purging and embargo for overlapping labels.

Rules:
- Never randomly shuffle financial time series.
- Purge `horizon` bars at the end of each training fold so training targets
  never overlap into the validation window.
- Apply optional `embargo` buffer bars between training and validation.
- Reserve the final `holdout_fraction` as an untouched holdout set.
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class PurgedWalkForwardSplit:
    """Index arrays for one purged chronological train/validation fold."""
    fold_id: int
    train_idx: np.ndarray
    val_idx: np.ndarray
    purged_count: int


def generate_purged_splits(
    n_samples: int,
    n_splits: int = 3,
    horizon: int = 12,
    embargo: int = 4,
    holdout_fraction: float = 0.20,
) -> tuple[list[PurgedWalkForwardSplit], np.ndarray]:
    """
    Create expanding chronological splits with purging + embargo, plus an untouched holdout.

    Returns
    -------
    tuple[list[PurgedWalkForwardSplit], np.ndarray]
        (list_of_dev_splits, holdout_indices)
    """
    if n_splits < 1:
        raise ValueError(f"n_splits must be >= 1, got {n_splits}")
    if not (0.0 <= holdout_fraction < 0.8):
        raise ValueError(f"holdout_fraction must be in [0, 0.8), got {holdout_fraction}")

    holdout_start = int(n_samples * (1.0 - holdout_fraction))
    holdout_idx = np.arange(holdout_start, n_samples)

    dev_len = holdout_start
    purge_gap = max(0, horizon) + max(0, embargo)

    initial_train = max(30, int(dev_len * 0.40))
    remaining = dev_len - initial_train
    val_block = remaining // n_splits

    if val_block < 10:
        raise ValueError(
            f"Validation block too small ({val_block} bars) for n_samples={n_samples}, n_splits={n_splits}."
        )

    splits: list[PurgedWalkForwardSplit] = []
    for k in range(n_splits):
        val_start = initial_train + k * val_block
        val_end = (val_start + val_block) if k < (n_splits - 1) else dev_len
        train_end_unpurged = val_start
        train_end_purged = max(0, train_end_unpurged - purge_gap)

        if train_end_purged < 10:
            raise ValueError(
                f"Fold {k + 1} has insufficient training samples ({train_end_purged}) after purge_gap={purge_gap}."
            )

        train_idx = np.arange(0, train_end_purged)
        val_idx = np.arange(val_start, val_end)
        splits.append(
            PurgedWalkForwardSplit(
                fold_id=k + 1,
                train_idx=train_idx,
                val_idx=val_idx,
                purged_count=train_end_unpurged - train_end_purged,
            )
        )

    return splits, holdout_idx

