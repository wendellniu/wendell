"""Candle persistence: SQLAlchemy (PostgreSQL) and in-memory backends."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.models import Candle


class Base(DeclarativeBase):
    pass


class CandleRow(Base):
    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "open_time", name="uq_market_candle"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    interval: Mapped[str] = mapped_column(String(8), index=True)
    open_time: Mapped[datetime] = mapped_column(DateTime, index=True)
    open: Mapped[Decimal] = mapped_column(Numeric(30, 12))
    high: Mapped[Decimal] = mapped_column(Numeric(30, 12))
    low: Mapped[Decimal] = mapped_column(Numeric(30, 12))
    close: Mapped[Decimal] = mapped_column(Numeric(30, 12))
    volume: Mapped[Decimal] = mapped_column(Numeric(30, 12))
    closed: Mapped[bool] = mapped_column(Boolean, default=True)


def _naive(dt: datetime) -> datetime:
    """Store datetimes naive UTC for portability across PostgreSQL and SQLite."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


class InMemoryCandleRepository:
    """Dependency-free store used for local runs, strategy tests and backtests."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str, datetime], Candle] = {}

    async def upsert_candles(self, candles: Sequence[Candle]) -> int:
        changed = 0
        for candle in candles:
            key = (candle.symbol, candle.interval, candle.open_time)
            if key not in self._data or self._data[key] != candle:
                changed += 1
            self._data[key] = candle
        return changed

    async def query_candles(
        self,
        symbol: str,
        interval: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Candle]:
        rows = [
            c for (s, i, t), c in self._data.items()
            if s == symbol and i == interval
            and (start is None or t >= start)
            and (end is None or t <= end)
        ]
        rows.sort(key=lambda c: c.open_time)
        return rows[:limit]

    async def close(self) -> None:
        self._data.clear()


class SqlAlchemyCandleRepository:
    """PostgreSQL-backed candle store using async SQLAlchemy sessions."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    @classmethod
    def from_engine(cls, engine: Any) -> "SqlAlchemyCandleRepository":
        return cls(async_sessionmaker(engine, expire_on_commit=False))

    async def init_schema(self) -> None:
        from sqlalchemy.ext.asyncio import AsyncEngine

        engine = self._sessions.kw.get("bind")
        if isinstance(engine, AsyncEngine):
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

    async def upsert_candles(self, candles: Sequence[Candle]) -> int:
        if not candles:
            return 0
        changed = 0
        async with self._sessions() as session:
            for candle in candles:
                open_time = _naive(candle.open_time)
                result = await session.execute(
                    select(CandleRow).where(
                        CandleRow.symbol == candle.symbol,
                        CandleRow.interval == candle.interval,
                        CandleRow.open_time == open_time,
                    )
                )
                row = result.scalar_one_or_none()
                values = dict(
                    open=candle.open, high=candle.high, low=candle.low,
                    close=candle.close, volume=candle.volume, closed=candle.closed,
                )
                if row is None:
                    session.add(CandleRow(
                        symbol=candle.symbol, interval=candle.interval,
                        open_time=open_time, **values,
                    ))
                    changed += 1
                else:
                    for key, value in values.items():
                        setattr(row, key, value)
                    changed += 1
            await session.commit()
        return changed

    async def query_candles(
        self,
        symbol: str,
        interval: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Candle]:
        stmt = (
            select(CandleRow)
            .where(CandleRow.symbol == symbol, CandleRow.interval == interval)
            .order_by(CandleRow.open_time.asc())
            .limit(limit)
        )
        if start is not None:
            stmt = stmt.where(CandleRow.open_time >= _naive(start))
        if end is not None:
            stmt = stmt.where(CandleRow.open_time <= _naive(end))
        async with self._sessions() as session:
            result = await session.execute(stmt)
            rows = result.scalars().all()
        return [
            Candle(
                symbol=r.symbol, interval=r.interval, open_time=_aware(r.open_time),
                open=r.open, high=r.high, low=r.low, close=r.close,
                volume=r.volume, closed=r.closed,
            )
            for r in rows
        ]

    async def close(self) -> None:
        await self._sessions.kw["bind"].dispose()
