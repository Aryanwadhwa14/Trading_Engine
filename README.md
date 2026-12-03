# Trading Engine — Quantitative Research & Algorithmic Trading Platform

**Trading Engine** is a modular Python quantitative research and backtesting platform. It is designed around **causal simulation, risk-based position sizing, realistic transaction costs, portfolio-level accounting, and walk-forward validation**.

> [!NOTE]
> This is a research and backtesting platform—it does not guarantee profitable trading, and live broker execution is disabled by default.

---

## Core Capabilities (Implemented)

| Layer | Module(s) | Responsibility |
|---|---|---|
| **Data & Validation** | `data/historical_loader.py`, `data/live_data_loader.py`, `data/validation.py` | Loads Polygon CSVs or `yfinance` data; enforces canonical OHLCV schema, positive prices, monotonic timestamps, and no silent forward-filling |
| **Indicators** | `indicators/ema.py`, `indicators/atr.py` | Causal EMA (`adjust=False`) and True Range / ATR calculations |
| **Strategy Engine** | `strategies/base.py`, `strategies/ema_pullback.py` | Emits typed `Signal` objects with explicit `signal_time` and `available_at` timestamps (4 EMA pullback/scalp setups, S1–S4) |
| **Risk Management** | `risk/position_sizing.py`, `risk/portfolio_limits.py` | Deterministic `RISK_PERCENT` sizing (`risk_budget / stop_distance`), cash caps, `MAX_OPEN_POSITIONS`, `MAX_GROSS_EXPOSURE`, `MAX_SYMBOL_EXPOSURE`, and `MAX_DAILY_LOSS` halts |
| **Execution Simulator** | `execution/fill_simulator.py` | Next-bar (`t+1` open) fills, configurable commissions & slippage, conservative gap-through-stop fills, and `stop_first` same-bar conflict resolution |
| **Portfolio Ledger** | `portfolio/ledger.py` | Single source of truth for shared cash, multi-asset LONG/SHORT positions, gross vs. net P&L, fees, slippage, and mark-to-market equity |
| **Backtesting & Analytics** | `backtest/backtest_engine.py`, `backtest/event_loop.py`, `backtest/performance.py` | Single-asset and chronological multi-asset portfolio backtests; outputs `trades.csv`, `equity_curve.csv`, `portfolio_summary.txt`, and `run_metadata.json` |
| **Research & Validation** | `research/experiment_tracker.py`, `research/walk_forward.py`, `research/parameter_search.py` | Append-only JSONL experiment registry, chronological walk-forward splits with untouched holdout, robustness scoring, and cost sensitivity |
| **Forward Scanner & Alerts** | `forward_test/forward_test_engine.py`, `alerts/telegram_bot.py` | Live candle scanner with signal deduplication and Telegram alerts *(signal scanner only; persistent paper broker planned for Phase 10)* |
| **Reporting Sync** | `upload/tradelogs_update.py`, `upload.py` | Optional Google Sheets trade-log and summary uploader |

---

## Repository Structure

```text
Trading_Engine/
├── main.py                      # CLI entry point (backtest / forward)
├── config.py                    # Central run, risk, execution & strategy config
├── data/                        # Historical/live loaders, Polygon downloader & OHLCV validation
├── indicators/                  # EMA & ATR indicators
├── strategies/                  # Typed Signal contract & EMA pullback strategy (S1–S4)
├── risk/                        # Fractional risk sizing & portfolio exposure/loss limits
├── execution/                   # Bar-based fill simulator (commissions, slippage, gaps)
├── portfolio/                   # Multi-asset cash & position ledger
├── backtest/                    # Single-asset engine, multi-asset event loop & performance analytics
├── research/                    # Experiment registry, walk-forward validation & cost sensitivity
├── forward_test/                # Live signal scanner loop
├── alerts/                      # Telegram alert adapter
├── upload/                      # Google Sheets adapter
├── tests/                       # 55+ deterministic unit & integration tests (pytest)
└── Docs_stuff/                  # system_design.md, phases.md, implementation_audit.md
```

---

## System Architecture

The engine follows a **modular monolith** design where market data, signal generation, risk management, execution simulation, and portfolio accounting are strictly decoupled:

```mermaid
flowchart TD
    A["CLI / main.py + config.py"] --> B["Market Data Loaders (Polygon CSV / yfinance)"]
    B --> C["OHLCV Validation (data/validation.py)"]
    C --> D["Indicators & Features (EMA, ATR)"]
    D --> E["Strategy Engine -> Typed Signal (available_at = t+1)"]
    E --> F["Portfolio & Risk Gates (1% Risk Sizing + Exposure / Daily Loss Caps)"]
    F --> G["Fill Simulator (Next-Bar Open, Fees, Slippage, Gap Stops)"]
    G --> H["Portfolio Ledger (Shared Cash, Positions, Gross/Net P&L)"]
    H --> I["Analytics & Research (Equity Curve, Sharpe, Walk-Forward, Registry)"]
    H -.-> J["Optional Adapters (Telegram Alerts / Google Sheets)"]
```

### Key Design Principles
- **Causal Execution:** Signals confirmed on bar `t` close carry `available_at = t+1` and cannot fill on bar `t` open or close.
- **Risk Can Veto Signals:** Trades are rejected (`quantity = 0`) on invalid stops, insufficient cash, max open positions, gross/symbol exposure limits, or daily loss halts.
- **Single Source of Truth:** `PortfolioLedger` reconciles `net_pnl = gross_pnl - slippage - fees` and `equity = cash + sum(marked_positions)`.
- **Full System Design:** See [Docs_stuff/system_design.md](Docs_stuff/system_design.md) for domain models and low-level contracts.

---

## Quickstart

### 1. Install Dependencies
This project uses **`uv`** (Python `>= 3.13`):

```bash
uv sync
```

### 2. Configure Environment (Optional for Backtesting)
For Polygon data downloads, Telegram alerts, or Google Sheets uploads, copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
GOOGLE_SERVICE_ACCOUNT_JSON=
POLYGON_API_KEY=
```

> **Security note:** Never commit `.env` or credential files. `.env` is ignored by `.gitignore`.

### 3. Run the Automated Test Suite
All unit and integration tests use deterministic synthetic fixtures and require **no external APIs or keys**:

```powershell
# Windows PowerShell
$env:PYTHONPATH=".venv\Lib\site-packages"
python -m pytest tests -v
```

```bash
# Linux / macOS
uv run pytest tests -v
```

### 4. Run a Backtest
```bash
# Shared multi-asset portfolio backtest (uses MULTI_TICKER from config.py)
.venv\Scripts\python.exe main.py --mode backtest --use_multi true

# Single-ticker backtest (uses SINGLE_TICKER from config.py)
.venv\Scripts\python.exe main.py --mode backtest --use_multi false
```

Outputs are saved under `results/NN_run/` (`trades.csv`, `equity_curve.csv`, `portfolio_summary.txt`, `run_metadata.json`).

---

## Engineering Roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository audit & test scaffold (`Docs_stuff/implementation_audit.md`) | Done |
| **1** | Deterministic `RISK_PERCENT` position sizing (`risk/position_sizing.py`) | Done |
| **2** | Strict OHLCV data validation & ATR warm-up fix (`data/validation.py`) | Done |
| **3** | Typed `Signal` contract & causal next-bar execution (`strategies/base.py`) | Done |
| **4** | Fill simulator, commissions, slippage, gap stops & ledger (`execution/`, `portfolio/`) | Done |
| **5** | Performance analytics, drawdown, Sharpe & run metadata (`backtest/performance.py`) | Done |
| **6** | Chronological shared multi-asset portfolio & risk limits (`backtest/event_loop.py`) | Done |
| **7** | Experiment registry, walk-forward validation & cost sensitivity (`research/`) | Done |
| **8** | **ML Research Lane** (`ml/` — causal features, purged splits, `scikit-learn` baselines) | **Up Next** |
| **9** | **Factor Research & Regimes** (causal Markov/HMM regime filters & ablation) | Planned |
| **10** | **Persistent Paper Trading** (SQLite order/fill state & `PaperBroker`) | Planned |
| **11** | Optional live broker adapter (explicit owner approval required) | Out of scope |

---

## Assumptions & Known Limitations

- **Bar-Based Simulation:** Entries execute on `t+1` open; intrabar stop/target conflicts default to conservative `stop_first` and flag `ambiguous_bar = True`.
- **Transaction Costs:** Default `config.py` assumes `5 bps` commission per side and `5 bps` adverse slippage on market/stop/EOD fills (`0` slippage on limit take-profits).
- **Data Feeds:** Local backtests use Polygon-derived CSVs; `forward_test` uses `yfinance` (subject to free-tier delays/limits).
- **No Guaranteed Alpha:** Historical/walk-forward results are descriptive research evidence, not financial advice.

---

## Contributing (Open-Source Developers)

Contributions are welcome—especially from developers with hands-on experience in **Python, pandas/NumPy, `scikit-learn`, time-series ML, and `pytest`**.

### High-Impact Areas Open for Contribution
1. **Phase 8 — Time-Series ML (`ml/`):**
   - Causal feature engineering (ATR ratios, EMA spreads, volatility/volume features with zero future leakage).
   - Purged & embargoed walk-forward splits for overlapping forward-return labels.
   - `scikit-learn` baseline classifiers/regressors (logistic regression, tree baselines) to filter low-conviction setups.
2. **Phase 9 — Regime & Factor Research:**
   - Causal Markov-chain / HMM regime detection (filtered state probabilities only—no retrospective smoothing).
   - Feature & factor ablation benchmarks.
3. **Phase 10 — Paper Broker & Persistence:**
   - SQLite-backed `PaperBroker` with idempotent order keys and restart reconciliation.
4. **Data Adapters & Tests:**
   - Additional market data provider adapters under `data/providers/` and edge-case tests.

### How to Contribute
1. **Read the Architecture Docs:** Review [Docs_stuff/system_design.md](Docs_stuff/system_design.md) and [Docs_stuff/phases.md](Docs_stuff/phases.md) before making architectural changes.
2. **Fork & Branch:** Create a focused branch (e.g. `feat/ml-feature-pipeline` or `fix/atr-edge-case`).
3. **Follow Core Principles:**
   - Keep strategy signal logic separate from execution, risk, and reporting side effects.
   - Never introduce look-ahead bias or random time-series shuffling.
   - Write deterministic `pytest` unit tests using synthetic fixtures (no live API calls in unit tests).
4. **Verify Before Opening a PR:**
   - Ensure `python -m pytest tests -v` passes with zero regressions.
   - Do not commit `.env`, API keys, or generated `results/` artifacts.
5. **Open a Pull Request:** Describe what changed, why, how you tested it, and any assumptions or limitations.

---

## License

MIT License
