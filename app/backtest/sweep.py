"""Parameter grid search and comparison helpers."""
from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from app.backtest.engine import BacktestEngine
from app.backtest.models import BacktestConfig, BacktestResult
from app.backtest.store import compare_results
from app.domain.models import Candle

_RANKABLE = {
    "total_return",
    "annualized_return",
    "max_drawdown",
    "sharpe_ratio",
    "sortino_ratio",
    "win_rate",
    "profit_factor",
}


def run_sweep(
    engine: BacktestEngine,
    base_config: BacktestConfig,
    candles: Sequence[Candle],
    param_grid: dict[str, list[Any]],
    rank_by: str = "sharpe_ratio",
) -> list[BacktestResult]:
    """Run one backtest per grid combination and rank the results.

    ``param_grid`` keys are strategy parameter names; values are the candidate
    values to try. A higher ``rank_by`` value ranks better for every metric
    except ``max_drawdown``, where the smallest drawdown ranks best.
    """
    if rank_by not in _RANKABLE:
        raise ValueError(f"rank_by must be one of {sorted(_RANKABLE)}")

    results: list[BacktestResult] = []
    if not param_grid:
        results.append(engine.run(base_config, candles))
    else:
        keys = list(param_grid)
        for combination in itertools.product(*(param_grid[key] for key in keys)):
            params = dict(base_config.strategy_params)
            params.update(dict(zip(keys, combination)))
            config = replace(base_config, strategy_params=params)
            results.append(engine.run(config, candles))

    reverse = rank_by != "max_drawdown"
    results.sort(key=lambda result: getattr(result.metrics, rank_by), reverse=reverse)
    return results


def compare(results: list[BacktestResult]) -> dict:
    """Public wrapper around the shared comparison table."""
    return compare_results(results)
