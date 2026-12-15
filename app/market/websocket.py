"""Reconnecting WebSocket stream helper.

Wraps a connection factory with exponential-backoff reconnection so an adapter
can expose a continuous async iterator of ``MarketEvent`` objects. The factory
and parser are injectable, which makes disconnect/reconnect behaviour testable
without a live exchange.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from app.domain.models import MarketEvent
from app.logging_setup import get_logger

logger = get_logger(__name__)

ConnectFn = Callable[[], Awaitable[Any]]
ParseFn = Callable[[str], MarketEvent | None]
OnConnectFn = Callable[[Any], Awaitable[None]] | None


async def _default_parse(raw: str) -> MarketEvent | None:
    return None


class ReconnectingStream:
    def __init__(
        self,
        connect: ConnectFn,
        parse: ParseFn = _default_parse,
        *,
        on_connect: OnConnectFn = None,
        base_delay: float = 0.5,
        max_delay: float = 30.0,
        max_reconnects: int | None = None,
    ) -> None:
        self._connect = connect
        self._parse = parse
        self._on_connect = on_connect
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._max_reconnects = max_reconnects

    async def events(self) -> AsyncIterator[MarketEvent]:
        """Yield parsed events, reconnecting with backoff after a disconnect."""
        attempt = 0
        while True:
            ws: Any = None
            try:
                ws = await self._connect()
                if self._on_connect is not None:
                    await self._on_connect(ws)
                attempt = 0  # reset backoff after a healthy connection
                async for raw in ws:
                    text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
                    event = self._parse(text)
                    if event is not None:
                        yield event
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect on any stream failure
                attempt += 1
                logger.warning("market stream disconnected (attempt %s): %s", attempt, exc)
                if self._max_reconnects is not None and attempt > self._max_reconnects:
                    raise
                delay = min(self._base_delay * (2 ** (attempt - 1)), self._max_delay)
                await asyncio.sleep(delay)
            finally:
                if ws is not None:
                    close = getattr(ws, "close", None)
                    if close is not None:
                        try:
                            result = close()
                            if asyncio.iscoroutine(result):
                                await result
                        except Exception:  # noqa: BLE001
                            pass


def decode_json(raw: str) -> Any:
    """Small helper used by adapter parsers."""
    return json.loads(raw)
