"""
research/experiment_tracker.py
──────────────────────────────
Immutable experiment configuration hashing and append-only JSONL experiment registry.

Every trial (including negative/failed runs) is recorded with:
- deterministic config hash
- git commit revision
- symbols, timeframe, split label, date range
- strategy parameters and cost assumptions
- reconciled performance metrics
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from backtest.performance import _get_git_revision


def compute_config_hash(config: dict[str, Any]) -> str:
    """Compute a deterministic 12-char SHA-256 hash of relevant experiment parameters."""
    excluded = {"RUN_DIR", "UPLOAD_TO_SHEETS", "STRATEGY_SHEET_ID", "TRADE_LOG_SHEET_ID"}
    filtered = {k: v for k, v in config.items() if k not in excluded}
    canonical = json.dumps(filtered, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class ExperimentRecord:
    """Immutable record of a single backtest or research trial."""
    experiment_id: str
    timestamp_utc: str
    git_revision: str | None
    config_hash: str
    symbols: list[str]
    timeframe: str
    split_label: str
    start_date: str
    end_date: str
    parameters: dict[str, Any]
    costs: dict[str, float]
    metrics: dict[str, Any]
    notes: str = ""


class ExperimentRegistry:
    """Append-only JSONL registry for reproducible quant research experiments."""

    def __init__(self, registry_path: str = "results/experiments/registry.jsonl") -> None:
        self.registry_path = registry_path
        parent = os.path.dirname(os.path.abspath(registry_path))
        os.makedirs(parent, exist_ok=True)

    def log_experiment(
        self,
        config: dict[str, Any],
        symbols: list[str],
        split_label: str,
        start_date: str,
        end_date: str,
        metrics: dict[str, Any],
        notes: str = "",
    ) -> ExperimentRecord:
        """Create and append an immutable ExperimentRecord to the JSONL registry."""
        record = ExperimentRecord(
            experiment_id=str(uuid.uuid4())[:8],
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            git_revision=_get_git_revision(),
            config_hash=compute_config_hash(config),
            symbols=sorted(symbols),
            timeframe=str(config.get("TIMEFRAME", "5m")),
            split_label=split_label,
            start_date=str(start_date),
            end_date=str(end_date),
            parameters={
                "ema_fast": config.get("EMA_FAST"),
                "ema_slow": config.get("EMA_SLOW"),
                "risk_percent": config.get("RISK_PERCENT"),
                "trend_rr": config.get("TREND_RR"),
                "scalp_rr": config.get("SCALP_RR"),
                "close_eod": config.get("CLOSE_EOD", False),
                "entry_timing": config.get("ENTRY_TIMING", "next_bar"),
                "max_open_positions": config.get("MAX_OPEN_POSITIONS"),
                "max_gross_exposure": config.get("MAX_GROSS_EXPOSURE"),
            },
            costs={
                "commission_rate": float(config.get("COMMISSION_RATE", 0.0)),
                "slippage_bps": float(config.get("SLIPPAGE_BPS", 0.0)),
            },
            metrics=metrics,
            notes=notes,
        )

        with open(self.registry_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record), default=str) + "\n")

        return record

    def load_all(self) -> list[ExperimentRecord]:
        """Load all logged experiment records in chronological write order."""
        if not os.path.isfile(self.registry_path):
            return []
        records: list[ExperimentRecord] = []
        with open(self.registry_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                records.append(ExperimentRecord(**data))
        return records

    def to_dataframe(self) -> pd.DataFrame:
        """Flatten logged experiments into a DataFrame for analysis and comparison."""
        records = self.load_all()
        if not records:
            return pd.DataFrame()
        rows = []
        for r in records:
            row = {
                "experiment_id": r.experiment_id,
                "timestamp_utc": r.timestamp_utc,
                "config_hash": r.config_hash,
                "symbols": ",".join(r.symbols),
                "timeframe": r.timeframe,
                "split_label": r.split_label,
                "start_date": r.start_date,
                "end_date": r.end_date,
                "commission_rate": r.costs.get("commission_rate"),
                "slippage_bps": r.costs.get("slippage_bps"),
                "net_return_pct": r.metrics.get("net_return_pct"),
                "net_profit": r.metrics.get("net_profit"),
                "max_drawdown_pct": r.metrics.get("max_drawdown_pct"),
                "sharpe_ratio": r.metrics.get("sharpe_ratio"),
                "profit_factor": r.metrics.get("profit_factor"),
                "total_trades": r.metrics.get("total_trades"),
                "turnover_ratio": r.metrics.get("turnover_ratio"),
                "notes": r.notes,
            }
            rows.append(row)
        return pd.DataFrame(rows)

