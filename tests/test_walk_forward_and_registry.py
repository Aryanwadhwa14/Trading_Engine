import pytest
import pandas as pd
import numpy as np

from research.experiment_tracker import ExperimentRegistry, compute_config_hash
from research.walk_forward import build_walk_forward_splits, evaluate_holdout, run_walk_forward
from research.parameter_search import run_cost_sensitivity, run_parameter_search


def _make_multi_window_df(periods: int = 120, start: str = "2026-01-05 09:30:00") -> pd.DataFrame:
    """Create a deterministic multi-day 15m OHLCV DataFrame with periodic EMA pullback setups."""
    timestamps = pd.date_range(start, periods=periods, freq="15min", tz="America/New_York")
    # Sinusoidal wave with gentle upward drift so both S1 and S2 setups occur across folds
    t = np.arange(periods, dtype=float)
    closes = 100.0 + 0.05 * t + 3.0 * np.sin(t / 4.0)
    opens = np.roll(closes, 1)
    opens[0] = closes[0] - 0.1
    highs = np.maximum(opens, closes) + 0.6
    lows = np.minimum(opens, closes) - 0.6
    vols = np.full(periods, 1000.0)

    df = pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=timestamps,
    )
    df["ema_fast"] = df["close"].ewm(span=6, adjust=False).mean()
    df["ema_slow"] = df["close"].ewm(span=14, adjust=False).mean()
    df["atr"] = (df["high"] - df["low"]).rolling(5).mean().bfill()
    return df


def test_experiment_registry_logs_and_hashes(tmp_path):
    """Verify deterministic config hashing and append-only JSONL experiment logging."""
    reg_path = str(tmp_path / "registry.jsonl")
    registry = ExperimentRegistry(registry_path=reg_path)

    cfg1 = {"EMA_FAST": 26, "EMA_SLOW": 55, "COMMISSION_RATE": 0.0005, "RUN_DIR": "/tmp/a"}
    cfg2 = {"EMA_FAST": 26, "EMA_SLOW": 55, "COMMISSION_RATE": 0.0005, "RUN_DIR": "/tmp/b"}
    assert compute_config_hash(cfg1) == compute_config_hash(cfg2)

    registry.log_experiment(
        config=cfg1, symbols=["NVDA", "AAPL"], split_label="validation",
        start_date="2026-01-01", end_date="2026-03-01",
        metrics={"net_return_pct": -1.5, "max_drawdown_pct": -2.0, "total_trades": 10},
        notes="negative_baseline",
    )
    registry.log_experiment(
        config=cfg1, symbols=["NVDA", "AAPL"], split_label="holdout_test",
        start_date="2026-03-02", end_date="2026-04-01",
        metrics={"net_return_pct": 1.2, "max_drawdown_pct": -1.1, "total_trades": 8},
        notes="holdout",
    )

    df = registry.to_dataframe()
    assert len(df) == 2
    assert list(df["split_label"]) == ["validation", "holdout_test"]
    assert df.iloc[0]["symbols"] == "AAPL,NVDA"
    assert df.iloc[0]["net_return_pct"] == -1.5


def test_chronological_splits_have_no_overlap_and_preserve_holdout():
    """Verify strict chronological ordering and untouched final holdout isolation."""
    timestamps = pd.date_range("2026-01-01 09:30", periods=200, freq="15min", tz="America/New_York")
    split = build_walk_forward_splits(timestamps, n_folds=3, holdout_fraction=0.20)

    assert len(split.windows) == 3
    for i, w in enumerate(split.windows):
        assert w.train_start < w.train_end < w.val_start < w.val_end
        assert w.val_end < split.holdout_start
        if i > 0:
            # Validation windows advance chronologically without overlap
            assert split.windows[i - 1].val_end < w.val_start

    assert split.holdout_start < split.holdout_end
    assert split.holdout_end == timestamps[-1]


def test_parameter_search_and_holdout_evaluation(tmp_path):
    """Verify parameter search logs all trials on dev windows only, then holdout runs once."""
    df = _make_multi_window_df(periods=140)
    data = {"SYNTH": df}
    split = build_walk_forward_splits(df.index, n_folds=2, holdout_fraction=0.20)

    reg = ExperimentRegistry(registry_path=str(tmp_path / "exp.jsonl"))
    base_cfg = {
        "INITIAL_BALANCE": 10000.0,
        "RISK_PERCENT": 0.01,
        "MAX_OPEN_POSITIONS": 2,
        "MAX_GROSS_EXPOSURE": 0.80,
        "MAX_SYMBOL_EXPOSURE": 0.80,
        "MAX_DAILY_LOSS": 0.10,
        "COMMISSION_RATE": 0.0005,
        "SLIPPAGE_BPS": 5.0,
        "TIMEFRAME": "15m",
        "EMA_FAST": 6,
        "EMA_SLOW": 14,
        "ATR_PERIOD": 5,
        "ENABLE_S1": True,
        "ENABLE_S2": True,
        "ENABLE_S3": False,
        "ENABLE_S4": False,
        "ENTRY_TIMING": "next_bar",
        "CLOSE_EOD": False,
        "CLOSE_POSITIONS_AT_END": True,
    }

    grid = [
        {"EMA_FAST": 5, "EMA_SLOW": 12},
        {"EMA_FAST": 8, "EMA_SLOW": 18},
    ]
    trials = run_parameter_search(data, base_cfg, grid, split, registry=reg)
    assert len(trials) == 2

    # 2 candidates * 2 folds = 4 validation records; zero holdout records yet
    logged_df = reg.to_dataframe()
    assert len(logged_df) == 4
    assert "holdout_test" not in set(logged_df["split_label"])

    # Now evaluate best candidate ONCE on untouched holdout
    best_cfg = {**base_cfg, **trials[0].params}
    holdout_metrics = evaluate_holdout(data, best_cfg, split, registry=reg)
    assert holdout_metrics["split_label"] == "holdout_test"

    logged_after = reg.to_dataframe()
    assert len(logged_after) == 5
    assert "holdout_test" in set(logged_after["split_label"])


def test_cost_sensitivity_degrades_return_monotonically(tmp_path):
    """Higher cost multipliers (0x -> 2x) must reduce or equal net return."""
    df = _make_multi_window_df(periods=140)
    data = {"SYNTH": df}
    split = build_walk_forward_splits(df.index, n_folds=2, holdout_fraction=0.20)
    reg = ExperimentRegistry(registry_path=str(tmp_path / "cost_exp.jsonl"))

    cfg = {
        "INITIAL_BALANCE": 10000.0,
        "RISK_PERCENT": 0.01,
        "MAX_OPEN_POSITIONS": 2,
        "MAX_GROSS_EXPOSURE": 0.80,
        "MAX_SYMBOL_EXPOSURE": 0.80,
        "MAX_DAILY_LOSS": 0.10,
        "COMMISSION_RATE": 0.001,
        "SLIPPAGE_BPS": 10.0,
        "TIMEFRAME": "15m",
        "EMA_FAST": 6,
        "EMA_SLOW": 14,
        "ENABLE_S1": True,
        "ENABLE_S2": True,
        "ENABLE_S3": False,
        "ENABLE_S4": False,
        "ENTRY_TIMING": "next_bar",
        "CLOSE_EOD": False,
        "CLOSE_POSITIONS_AT_END": True,
    }

    sens = run_cost_sensitivity(data, cfg, split, multipliers=[0.0, 1.0, 2.0], registry=reg)
    assert len(sens) == 3
    if sens[0]["mean_net_return_pct"] != sens[2]["mean_net_return_pct"]:
        assert sens[0]["mean_net_return_pct"] >= sens[1]["mean_net_return_pct"] >= sens[2]["mean_net_return_pct"]

