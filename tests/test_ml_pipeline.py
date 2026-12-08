import numpy as np
import pandas as pd
import pytest

from ml.baselines import (
    build_gbdt_baseline,
    build_logistic_baseline,
    build_naive_baseline,
    build_tree_baseline,
)
from ml.evaluate import compare_ml_vs_baseline, compute_predictive_metrics, run_feature_ablation
from ml.features import FEATURE_SCHEMA, compute_causal_features
from ml.inference import score_dataframe
from ml.labels import generate_forward_labels, generate_meta_labels
from ml.splits import generate_purged_splits
from ml.train import load_model_artifact, save_model_artifact, train_model


def _make_ml_df(periods: int = 240) -> pd.DataFrame:
    """Deterministic OHLCV + EMA + ATR fixture for ML pipeline testing."""
    timestamps = pd.date_range("2026-01-05 09:30:00", periods=periods, freq="15min", tz="America/New_York")
    t = np.arange(periods, dtype=float)
    closes = 100.0 + 0.04 * t + 2.5 * np.sin(t / 5.0)
    opens = np.roll(closes, 1)
    opens[0] = closes[0] - 0.1
    highs = np.maximum(opens, closes) + 0.5
    lows = np.minimum(opens, closes) - 0.5
    vols = 1000.0 + 200.0 * np.cos(t / 3.0)

    df = pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=timestamps,
    )
    df["ema_fast"] = df["close"].ewm(span=8, adjust=False).mean()
    df["ema_slow"] = df["close"].ewm(span=20, adjust=False).mean()
    df["atr"] = (df["high"] - df["low"]).rolling(5).mean().bfill()
    return df


def test_causal_features_have_zero_future_leakage():
    """Perturbing bars after index t must not change any feature at or before index t."""
    df = _make_ml_df(100)
    feats_orig = compute_causal_features(df)
    assert list(feats_orig.columns) == FEATURE_SCHEMA

    cutoff = 60
    df_perturbed = df.copy()
    df_perturbed.iloc[cutoff + 1 :, df_perturbed.columns.get_loc("close")] *= 2.5
    df_perturbed.iloc[cutoff + 1 :, df_perturbed.columns.get_loc("high")] *= 2.5
    df_perturbed.iloc[cutoff + 1 :, df_perturbed.columns.get_loc("volume")] *= 10.0
    df_perturbed["ema_fast"] = df_perturbed["close"].ewm(span=8, adjust=False).mean()
    df_perturbed["ema_slow"] = df_perturbed["close"].ewm(span=20, adjust=False).mean()

    feats_pert = compute_causal_features(df_perturbed)
    pd.testing.assert_frame_equal(feats_orig.iloc[: cutoff + 1], feats_pert.iloc[: cutoff + 1])


def test_forward_labels_mark_trailing_horizon_nan():
    """Final `horizon` bars must be NaN and never leak forward outcomes."""
    df = _make_ml_df(60)
    horizon = 10
    y = generate_forward_labels(df, horizon=horizon, threshold=0.002, side="LONG")
    assert y.iloc[-horizon:].isna().all()
    assert y.iloc[:-horizon].notna().all()
    assert set(y.dropna().unique()).issubset({0.0, 1.0})


def test_purged_splits_prevent_overlap_and_preserve_holdout():
    """Training and validation indices must be separated by at least horizon + embargo."""
    n = 300
    horizon = 12
    embargo = 4
    splits, holdout_idx = generate_purged_splits(
        n_samples=n, n_splits=3, horizon=horizon, embargo=embargo, holdout_fraction=0.20
    )

    assert len(splits) == 3
    assert holdout_idx[0] == 240
    assert holdout_idx[-1] == 299

    for sp in splits:
        assert sp.purged_count == horizon + embargo
        assert sp.train_idx[-1] + horizon + embargo < sp.val_idx[0] + 1
        assert sp.val_idx[-1] < holdout_idx[0]
        assert len(np.intersect1d(sp.train_idx, sp.val_idx)) == 0


def test_baselines_train_save_load_and_schema_verification(tmp_path):
    """Train naive, logistic, and tree baselines strictly on train; verify persistence & schema check."""
    df = _make_ml_df(240)
    X = compute_causal_features(df)
    y = generate_forward_labels(df, horizon=8, threshold=0.001, side="LONG")

    splits, _ = generate_purged_splits(len(df), n_splits=2, horizon=8, embargo=2, holdout_fraction=0.20)
    sp = splits[0]
    X_tr, y_tr = X.iloc[sp.train_idx], y.iloc[sp.train_idx]
    X_val, y_val = X.iloc[sp.val_idx], y.iloc[sp.val_idx]

    for name, builder in [
        ("naive", build_naive_baseline),
        ("logistic", build_logistic_baseline),
        ("tree", build_tree_baseline),
        ("gbdt", build_gbdt_baseline),
    ]:
        art = train_model(
            model=builder(),
            model_name=name,
            X_train=X_tr,
            y_train=y_tr,
            X_val=X_val,
            y_val=y_val,
            label_spec={"horizon": 8, "threshold": 0.001, "side": "LONG"},
        )
        assert art.feature_schema == FEATURE_SCHEMA
        assert "brier_score" in art.metrics

        m_path, meta_path = save_model_artifact(art, str(tmp_path))
        loaded = load_model_artifact(m_path, meta_path)
        assert loaded.data_hash == art.data_hash

        probs = score_dataframe(df.iloc[sp.val_idx], loaded)
        assert len(probs) == len(sp.val_idx)
        assert ((probs >= 0.0) & (probs <= 1.0)).all()

        # Schema mismatch must fail closed
        loaded.feature_schema = ["wrong_col"]
        with pytest.raises(ValueError, match="schema mismatch"):
            score_dataframe(df.iloc[sp.val_idx], loaded)


def test_feature_ablation_and_trading_comparison():
    """Verify feature ablation report and end-to-end ML vs. unfiltered EMA trading simulation."""
    df = _make_ml_df(240)
    X = compute_causal_features(df)
    y = generate_forward_labels(df, horizon=8, threshold=0.001, side="LONG")

    splits, _ = generate_purged_splits(len(df), n_splits=2, horizon=8, embargo=2, holdout_fraction=0.20)
    sp = splits[1]

    ablation_df = run_feature_ablation(
        X.iloc[sp.train_idx], y.iloc[sp.train_idx],
        X.iloc[sp.val_idx], y.iloc[sp.val_idx],
        model_builder=build_logistic_baseline,
    )
    assert len(ablation_df) == len(FEATURE_SCHEMA) + 1
    assert ablation_df.iloc[0]["dropped_feature"] == "NONE (Full Model)"

    art = train_model(
        model=build_logistic_baseline(),
        model_name="logistic_val",
        X_train=X.iloc[sp.train_idx],
        y_train=y.iloc[sp.train_idx],
        X_val=X.iloc[sp.val_idx],
        y_val=y.iloc[sp.val_idx],
    )

    val_df = df.iloc[sp.val_idx]
    cfg = {
        "INITIAL_BALANCE": 10000.0,
        "RISK_PERCENT": 0.01,
        "MAX_OPEN_POSITIONS": 2,
        "MAX_GROSS_EXPOSURE": 0.80,
        "MAX_SYMBOL_EXPOSURE": 0.80,
        "MAX_DAILY_LOSS": 0.10,
        "COMMISSION_RATE": 0.0005,
        "SLIPPAGE_BPS": 5.0,
        "TIMEFRAME": "15m",
        "EMA_FAST": 8,
        "EMA_SLOW": 20,
        "ENABLE_S1": True,
        "ENABLE_S2": True,
        "ENABLE_S3": False,
        "ENABLE_S4": False,
        "ENTRY_TIMING": "next_bar",
        "CLOSE_EOD": False,
        "CLOSE_POSITIONS_AT_END": True,
    }

    comp = compare_ml_vs_baseline(
        val_data_by_symbol={"SYNTH": val_df},
        artifact=art,
        base_config=cfg,
        start_date=str(val_df.index[0].date()),
        end_date=str(val_df.index[-1].date()),
        ml_min_prob=0.55,
    )
    assert "unfiltered_baseline" in comp
    assert "ml_filtered" in comp
    # Filtered trades must be <= unfiltered trades
    assert comp["ml_filtered"]["total_trades"] <= comp["unfiltered_baseline"]["total_trades"]


def test_meta_labeling_aligns_to_signal_bars():
    """Meta-labels must be non-NaN only on actual signal bars and match binary win/loss."""
    timestamps = pd.date_range("2026-05-01 09:30:00", periods=10, freq="15min", tz="America/New_York")
    opens  = [100.0] * 6 + [100.0, 106.0, 108.0, 110.0]
    highs  = [102.0] * 6 + [103.0, 110.0, 140.0, 112.0]
    lows   = [98.0]  * 6 + [99.0,  105.0, 107.0, 105.0]
    closes = [100.0] * 6 + [102.0, 108.0, 135.0, 108.0]
    vols   = [1000] * 10
    df = pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=timestamps,
    )
    df["ema_fast"] = 105.0
    df["ema_slow"] = 95.0
    df["atr"] = 2.0

    cfg = {
        "INITIAL_BALANCE": 10000.0,
        "RISK_PERCENT": 0.01,
        "COMMISSION_RATE": 0.0005,
        "SLIPPAGE_BPS": 5.0,
        "TIMEFRAME": "15m",
        "EMA_FAST": 26,
        "EMA_SLOW": 55,
        "ENABLE_S1": True,
        "ENABLE_S2": False,
        "ENABLE_S3": False,
        "ENABLE_S4": False,
        "ENTRY_TIMING": "next_bar",
        "CLOSE_EOD": False,
        "CLOSE_POSITIONS_AT_END": True,
    }
    meta_y = generate_meta_labels(df, cfg)
    valid = meta_y.dropna()
    assert len(valid) == 1
    assert valid.iloc[0] == 1.0
    assert meta_y.isna().sum() == 9

