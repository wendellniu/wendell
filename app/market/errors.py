"""Typed errors raised by exchange adapters and the market service."""
from __future__ import annotations


class MarketError(Exception):
    """Base class for all market data errors."""


class InvalidSymbolError(MarketError):
    """The requested symbol/interval is not supported by the adapter."""


class RateLimitError(MarketError):
    """The exchange (or client limiter) rejected the request due to rate limits."""


class MarketConnectionError(MarketError):
    """Network level failure: timeout, DNS, TLS or dropped connection."""


class ExchangeResponseError(MarketError):
    """The exchange returned a non-success business status or malformed payload."""
