"""
ml/labels.py
────────────
Forward outcome label generation (training targets ONLY).

Rules:
- Labels look forward by `horizon` bars (or trade exit) and are NEVER exposed as features.
- Trailing `horizon` rows are NaN and must be excluded from training/eval.
- Meta-labeling aligns labels strictly to actual EMA signal bars using net-of-cost P&L.
"""

from __future__ import annotations

import tempfile
from typing import Any, Literal
import pandas as pd


def generate_forward_labels(
    df: pd.DataFrame,
    horizon: int = 12,
    threshold: float = 0.002,
    side: Literal["LONG", "SHORT"] = "LONG",
) -> pd.Series:
    """
    Generate binary forward-outcome target:
    - LONG:  1 if (close[t + horizon] / close[t] - 1) > threshold else 0
    - SHORT: 1 if (1 - close[t + horizon] / close[t]) > threshold else 0

    Trailing `horizon` bars are NaN because their future outcome is unknown.
    """
    if horizon < 1:
        raise ValueError(f"horizon must be >= 1, got {horizon}")
    if "close" not in df.columns:
        raise ValueError("DataFrame must contain 'close' column.")

    close = df["close"].astype(float)
    future_close = close.shift(-horizon)

    if side.upper() == "LONG":
        fwd_ret = (future_close / close) - 1.0
    elif side.upper() == "SHORT":
        fwd_ret = 1.0 - (future_close / close)
    else:
        raise ValueError(f"Invalid side '{side}'. Must be 'LONG' or 'SHORT'.")

    labels = pd.Series(float("nan"), index=df.index, name=f"target_h{horizon}_{side.lower()}")
    valid_mask = fwd_ret.notna()
    labels.loc[valid_mask] = (fwd_ret.loc[valid_mask] > threshold).astype(float)
    return labels


def _parse_pst_timestamp(ts_str: str, target_tz: Any) -> pd.Timestamp:
    """Convert 'YYYY-MM-DD HH:MM:SS (PST)' string back to a Timestamp in `target_tz`."""
    clean = str(ts_str).replace(" (PST)", "").strip()
    ts = pd.Timestamp(clean)
    if ts.tz is None:
        ts = ts.tz_localize("America/Los_Angeles")
    if target_tz is not None:
        return ts.tz_convert(target_tz)
    return ts.tz_localize(None)


def generate_meta_labels(
    df: pd.DataFrame,
    config: dict[str, Any],
) -> pd.Series:
    """
    Generate meta-labels on actual EMA signal bars:
    - Simulates the unfiltered strategy on `df` with full transaction costs.
    - Returns a Series aligned to `df.index` where:
      - `1.0` at signal bars whose simulated trade achieved Net PnL > 0
      - `0.0` at signal bars whose simulated trade had Net PnL <= 0
      - `NaN` on all non-signal bars
    """
    from backtest.backtest_engine import run_backtest

    labels = pd.Series(float("nan"), index=df.index, name="meta_target")
    if len(df) < 6:
        return labels

    with tempfile.TemporaryDirectory() as tmp:
        cfg = config.copy()
        cfg["UPLOAD_TO_SHEETS"] = False
        cfg["RUN_DIR"] = tmp
        cfg["ML_MIN_PROB"] = None
        if "SINGLE_TICKER" not in cfg:
            cfg["SINGLE_TICKER"] = "META"
        if "TIMEFRAME" not in cfg:
            cfg["TIMEFRAME"] = "45m"

        trades_df = run_backtest(
            df,
            cfg,
            start_date=str(df.index[0].date()),
            end_date=str(df.index[-1].date()),
        )

    if trades_df is None or trades_df.empty:
        return labels

    target_tz = df.index.tz
    for _, row in trades_df.iterrows():
        sig_ts = _parse_pst_timestamp(row["Signal Time"], target_tz)
        if sig_ts in labels.index:
            labels.loc[sig_ts] = 1.0 if float(row["PnL ($)"]) > 0.0 else 0.0

    return labels
