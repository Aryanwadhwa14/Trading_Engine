"""
ml/features.py
──────────────
Causal feature engineering for ML signal filtering.

Strict Causality Contract:
- Every feature at bar `t` uses ONLY data available at or before bar `t` close.
- Negative shifts (`.shift(-k)`) are strictly forbidden here.
- FEATURE_SCHEMA defines the exact ordered columns required at both training and inference.
"""

from __future__ import annotations

import pandas as pd
import numpy as np


FEATURE_SCHEMA: list[str] = [
    "ret_1",
    "ret_3",
    "ret_5",
    "ema_spread_pct",
    "close_to_ema_fast_pct",
    "close_to_ema_slow_pct",
    "atr_pct",
    "bar_range_pct",
    "body_ratio",
    "vol_ratio_20",
]


def compute_causal_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute causal feature matrix from an OHLCV + indicator DataFrame.

    Requires columns: open, high, low, close, volume, ema_fast, ema_slow, atr.
    Returns a DataFrame with columns exactly matching FEATURE_SCHEMA.
    """
    required = {"open", "high", "low", "close", "volume", "ema_fast", "ema_slow", "atr"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns for feature extraction: {sorted(missing)}")

    close = df["close"].astype(float)
    open_ = df["open"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    vol = df["volume"].astype(float)
    ema_fast = df["ema_fast"].astype(float)
    ema_slow = df["ema_slow"].astype(float)
    atr = df["atr"].astype(float)

    feat = pd.DataFrame(index=df.index)
    feat["ret_1"] = close.pct_change(1)
    feat["ret_3"] = close.pct_change(3)
    feat["ret_5"] = close.pct_change(5)

    safe_close = close.replace(0.0, np.nan)
    feat["ema_spread_pct"] = (ema_fast - ema_slow) / safe_close
    feat["close_to_ema_fast_pct"] = (close - ema_fast) / safe_close
    feat["close_to_ema_slow_pct"] = (close - ema_slow) / safe_close
    feat["atr_pct"] = atr / safe_close
    feat["bar_range_pct"] = (high - low) / safe_close
    feat["body_ratio"] = (close - open_) / ((high - low) + 1e-9)

    vol_ma20 = vol.rolling(20, min_periods=1).mean()
    feat["vol_ratio_20"] = vol / (vol_ma20 + 1e-9)

    return feat[FEATURE_SCHEMA]

