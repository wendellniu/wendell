"""Shared market-data contract.

Only normalized domain models live here. Exchange-specific payloads are
converted by adapter modules before they reach strategies, risk or execution.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

SignalDirection = Literal["long", "short", "hold"]


@dataclass(slots=True, frozen=True)
class Candle:
    """One OHLCV bar. ``closed`` lets callers exclude still-forming bars."""

    symbol: str
    interval: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool = True
