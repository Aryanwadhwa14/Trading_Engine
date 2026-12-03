"""
research/parameter_search.py
────────────────────────────
Parameter grid search and transaction-cost sensitivity analysis on
walk-forward validation windows (never touching the final holdout set).

Selection Rules:
- Every tried configuration (including negative results) is logged.
- Candidates are ranked by a robustness-aware composite score that penalizes
  drawdown and turnover, not raw return alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from indicators.atr import calculate_atr
from indicators.ema import calculate_ema
from research.experiment_tracker import ExperimentRegistry
from research.walk_forward import ChronologicalSplit, WalkForwardResult, run_walk_forward


def compute_robustness_score(
    wf_result: WalkForwardResult,
    drawdown_penalty: float = 0.50,
    turnover_penalty: float = 0.01,
) -> float:
    """
    Score a walk-forward result using return, worst-fold drawdown, and turnover.
    Higher is better; discourages high-churn or high-drawdown fragile optima.
    """
    return round(
        wf_result.mean_net_return_pct
        - drawdown_penalty * abs(wf_result.worst_max_drawdown_pct)
        - turnover_penalty * wf_result.mean_turnover_ratio,
        4,
    )


@dataclass(frozen=True)
class ParameterTrial:
    """Outcome of evaluating one parameter combination across walk-forward folds."""
    params: dict[str, Any]
    walk_forward: WalkForwardResult
    robustness_score: float


def _recompute_indicators(
    data_by_symbol: dict[str, pd.DataFrame],
    ema_fast: int,
    ema_slow: int,
    atr_period: int,
) -> dict[str, pd.DataFrame]:
    """Return a copy of data_by_symbol with updated EMA and ATR columns."""
    out: dict[str, pd.DataFrame] = {}
    for sym, df in data_by_symbol.items():
        d = df.copy()
        d["ema_fast"] = calculate_ema(d, ema_fast)
        d["ema_slow"] = calculate_ema(d, ema_slow)
        d["atr"] = calculate_atr(d, atr_period)
        out[sym] = d
    return out


def run_parameter_search(
    data_by_symbol: dict[str, pd.DataFrame],
    base_config: dict[str, Any],
    param_grid: list[dict[str, Any]],
    split: ChronologicalSplit,
    registry: ExperimentRegistry | None = None,
) -> list[ParameterTrial]:
    """
    Evaluate all configurations in `param_grid` on walk-forward development windows.
    The final holdout period in `split` is NEVER touched.
    """
    trials: list[ParameterTrial] = []

    for idx, overrides in enumerate(param_grid, start=1):
        cfg = base_config.copy()
        cfg.update(overrides)

        ema_fast = int(cfg.get("EMA_FAST", 26))
        ema_slow = int(cfg.get("EMA_SLOW", 55))
        atr_period = int(cfg.get("ATR_PERIOD", 14))

        prepared_data = _recompute_indicators(data_by_symbol, ema_fast, ema_slow, atr_period)
        wf_res = run_walk_forward(
            data_by_symbol=prepared_data,
            config=cfg,
            split=split,
            registry=registry,
            notes=f"param_search_trial_{idx}: {overrides}",
        )
        score = compute_robustness_score(wf_res)
        trials.append(ParameterTrial(params=overrides, walk_forward=wf_res, robustness_score=score))

    trials.sort(key=lambda t: t.robustness_score, reverse=True)
    return trials


def run_cost_sensitivity(
    data_by_symbol: dict[str, pd.DataFrame],
    base_config: dict[str, Any],
    split: ChronologicalSplit,
    multipliers: list[float] | None = None,
    registry: ExperimentRegistry | None = None,
) -> list[dict[str, Any]]:
    """
    Evaluate a configuration across multiple cost multipliers (e.g. 0x, 1x, 2x, 3x)
    on walk-forward validation windows to measure friction fragility.
    """
    if multipliers is None:
        multipliers = [0.0, 1.0, 2.0, 3.0]

    base_comm = float(base_config.get("COMMISSION_RATE", 0.0005))
    base_slip = float(base_config.get("SLIPPAGE_BPS", 5.0))

    results: list[dict[str, Any]] = []
    for mult in multipliers:
        cfg = base_config.copy()
        cfg["COMMISSION_RATE"] = base_comm * mult
        cfg["SLIPPAGE_BPS"] = base_slip * mult

        wf_res = run_walk_forward(
            data_by_symbol=data_by_symbol,
            config=cfg,
            split=split,
            registry=registry,
            notes=f"cost_sensitivity_{mult}x",
        )
        results.append({
            "cost_multiplier": mult,
            "commission_rate": cfg["COMMISSION_RATE"],
            "slippage_bps": cfg["SLIPPAGE_BPS"],
            "mean_net_return_pct": wf_res.mean_net_return_pct,
            "worst_max_drawdown_pct": wf_res.worst_max_drawdown_pct,
            "positive_folds": wf_res.positive_folds,
            "n_folds": wf_res.n_folds,
        })

    return results

