"""Result persistence and comparison.

``InMemoryBacktestStore`` is the default for smoke tests; ``JsonFileBacktestStore``
appends one JSON object per line so results survive a process restart without
adding a database dependency to the backtest module.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Protocol

from app.backtest.models import BacktestResult

_COMPARE_METRICS = (
    "total_return",
    "annualized_return",
    "max_drawdown",
    "sharpe_ratio",
    "sortino_ratio",
    "win_rate",
    "trade_count",
    "profit_factor",
)
_LOWER_IS_BETTER = {"max_drawdown"}


def compare_results(results: list[BacktestResult]) -> dict:
    """Build a side-by-side metric table and pick the best run per metric."""
    rows = [
        {
            "run_id": result.run_id,
            "strategy_name": result.config.get("strategy_name"),
            "symbol": result.config.get("symbol"),
            "metrics": {key: getattr(result.metrics, key) for key in _COMPARE_METRICS},
        }
        for result in results
    ]
    best: dict[str, str | None] = {}
    for key in _COMPARE_METRICS:
        if not results:
            best[key] = None
        elif key in _LOWER_IS_BETTER:
            best[key] = min(results, key=lambda item: getattr(item.metrics, key)).run_id
        else:
            best[key] = max(results, key=lambda item: getattr(item.metrics, key)).run_id
    return {
        "count": len(rows),
        "runs": rows,
        "best_by_metric": best,
    }


class BacktestStore(Protocol):
    def save(self, result: BacktestResult) -> None: ...

    def get(self, run_id: str) -> BacktestResult | None: ...

    def list(self) -> list[BacktestResult]: ...

    def compare(self, run_ids: list[str]) -> dict: ...


class InMemoryBacktestStore:
    """Process-local store, useful for tests and ephemeral runs."""

    def __init__(self) -> None:
        self._results: dict[str, BacktestResult] = {}

    def save(self, result: BacktestResult) -> None:
        self._results[result.run_id] = result

    def get(self, run_id: str) -> BacktestResult | None:
        return self._results.get(run_id)

    def list(self) -> list[BacktestResult]:
        return list(self._results.values())

    def compare(self, run_ids: list[str]) -> dict:
        return compare_results(
            [self._results[run_id] for run_id in run_ids if run_id in self._results]
        )


class JsonFileBacktestStore:
    """Append-only JSONL store; path configurable via ``BACKTEST_RESULTS_PATH``."""

    def __init__(self, path: str | None = None) -> None:
        self.path = Path(
            path or os.getenv("BACKTEST_RESULTS_PATH", ".data/backtest_results.jsonl")
        )
        self._results: dict[str, BacktestResult] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    result = _result_from_dict(data)
                except (ValueError, KeyError, TypeError):
                    continue  # skip a corrupt line, keep the rest usable
                self._results[result.run_id] = result

    def save(self, result: BacktestResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")
        self._results[result.run_id] = result

    def get(self, run_id: str) -> BacktestResult | None:
        return self._results.get(run_id)

    def list(self) -> list[BacktestResult]:
        return list(self._results.values())

    def compare(self, run_ids: list[str]) -> dict:
        return compare_results(
            [self._results[run_id] for run_id in run_ids if run_id in self._results]
        )


def _result_from_dict(data: dict) -> BacktestResult:
    """Rehydrate a result saved by ``BacktestResult.to_dict``."""
    from app.backtest.models import EquityPoint, PerformanceMetrics, TradeRecord

    return BacktestResult(
        run_id=data["run_id"],
        config=dict(data["config"]),
        metrics=PerformanceMetrics(**data["metrics"]),
        equity_curve=[EquityPoint(**point) for point in data["equity_curve"]],
        trades=[TradeRecord(**trade) for trade in data["trades"]],
        signal_count=int(data["signal_count"]),
        as_of=str(data["as_of"]),
    )
