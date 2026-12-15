from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal

from app.domain.models import Candle, DerivativesSnapshot, Factor, NewsItem, ProfessionalSignal


MAX_NOTIONAL = Decimal("50")
BULLISH_WORDS = {"bullish", "surge", "approval", "partnership", "upgrade", "inflow", "adoption", "breakout"}
BEARISH_WORDS = {"bearish", "hack", "exploit", "lawsuit", "ban", "outflow", "liquidation", "crash", "delisting", "halt"}


def ema(values: list[Decimal], period: int) -> Decimal | None:
    if len(values) < period:
        return None
    multiplier = Decimal("2") / Decimal(str(period + 1))
    result = sum(values[:period], Decimal("0")) / Decimal(str(period))
    for value in values[period:]:
        result = value * multiplier + result * (Decimal("1") - multiplier)
    return result


class ProfessionalSignalEngine:
    def evaluate(
        self,
        symbol: str,
        candles_by_interval: Mapping[str, Sequence[Candle]],
        derivatives: DerivativesSnapshot | None = None,
        news: Sequence[NewsItem] | None = None,
    ) -> ProfessionalSignal:
        started = time.perf_counter()
        factors: list[Factor] = []
        trend_scores: list[float] = []

        for interval in ("1m", "5m", "15m"):
            candles = [item for item in candles_by_interval.get(interval, []) if item.closed]
            closes = [item.close for item in candles]
            fast, slow = ema(closes, 9), ema(closes, 20)
            if fast is None or slow is None or slow == 0:
                factors.append(Factor(f"trend_{interval}", 0.0, 0.15, f"{interval} data insufficient"))
                continue
            raw = float((fast - slow) / slow)
            score = max(-1.0, min(1.0, raw * 8))
            trend_scores.append(score)
            direction = "above" if score > 0 else "below"
            factors.append(Factor(f"trend_{interval}", score, 0.15, f"{interval} EMA9 {direction} EMA20"))

        primary = [item for item in candles_by_interval.get("1m", []) if item.closed]
        if len(primary) >= 25:
            closes = [item.close for item in primary]
            momentum = float((closes[-1] - closes[-10]) / closes[-10])
            factors.append(Factor("momentum", max(-1.0, min(1.0, momentum * 4)), 0.15, f"10-bar return {momentum:.4%}"))

            window = closes[-20:]
            mean = sum(window, Decimal("0")) / Decimal(str(len(window)))
            variance = sum(((item - mean) ** 2 for item in window), Decimal("0")) / Decimal(str(len(window)))
            zscore = float((closes[-1] - mean) / variance.sqrt()) if variance else 0.0
            factors.append(Factor("mean_reversion", max(-1.0, min(1.0, -zscore / 2)), 0.10, f"20-bar z-score {zscore:.2f}"))

            volumes = [item.volume for item in primary]
            volume_mean = sum(volumes[-20:], Decimal("0")) / Decimal("20")
            volume_ratio = float(volumes[-1] / volume_mean) if volume_mean else 0.0
            price_change = float(closes[-1] - closes[-2])
            volume_score = 0.0
            if volume_ratio >= 1.8 and price_change != 0:
                direction = 1.0 if price_change > 0 else -1.0
                volume_score = max(-1.0, min(1.0, direction * min(1.0, volume_ratio - 1.5)))
            factors.append(Factor("volume_anomaly", volume_score, 0.10, f"volume ratio {volume_ratio:.2f}"))

            swing_high = max((item.high for item in primary[-40:]), default=closes[-1])
            swing_low = min((item.low for item in primary[-40:]), default=closes[-1])
            price_range = swing_high - swing_low
            position = float((closes[-1] - swing_low) / price_range) if price_range else 0.0
            factors.append(Factor("support_resistance", max(-1.0, min(1.0, (0.25 - position) * 3)), 0.08, f"range position {position:.2f}"))

            returns = [float(closes[index] / closes[index - 1] - 1) for index in range(1, len(closes))]
            volatility = (sum(item ** 2 for item in returns[-20:]) / 20) ** 0.5
            factors.append(Factor("volatility", -min(1.0, max(0.0, (volatility - 0.003) * 60)), 0.05, f"20-bar volatility {volatility:.4%}"))
        else:
            factors.append(Factor("primary_indicators", 0.0, 0.5, "primary candles insufficient"))

        if trend_scores:
            resonance = sum(trend_scores) / len(trend_scores)
            aligned = all(item > 0 for item in trend_scores) or all(item < 0 for item in trend_scores)
            if aligned:
                resonance *= 1.15
            factors.append(Factor("multi_timeframe_resonance", max(-1.0, min(1.0, resonance)), 0.15, f"{len(trend_scores)} timeframes aligned={aligned}"))

        if derivatives:
            factors.append(Factor("funding_rate", max(-1.0, min(1.0, -float(derivatives.funding_rate) * 5000)), 0.08, f"funding {derivatives.funding_rate:.4%}"))
            factors.append(Factor("long_short_ratio", max(-1.0, min(1.0, -float(derivatives.long_short_ratio - 1))), 0.06, f"long/short {derivatives.long_short_ratio:.2f}"))
            factors.append(Factor("basis", max(-1.0, min(1.0, -float(derivatives.basis) * 100)), 0.05, f"basis {derivatives.basis:.4%}"))

        news_items = list(news or [])
        if news_items:
            hits: Counter[str] = Counter()
            for item in news_items[:20]:
                words = set(item.title.lower().split())
                hits.update(word for word in words if word in BULLISH_WORDS or word in BEARISH_WORDS)
            positive = sum(hits[item] for item in BULLISH_WORDS)
            negative = sum(hits[item] for item in BEARISH_WORDS)
            raw = 0.0 if positive == negative else (positive - negative) / (positive + negative)
            abnormal = abs(positive - negative) >= 3
            if abnormal:
                raw *= 1.25
            factors.append(Factor("news_sentiment", max(-1.0, min(1.0, raw)), 0.10, f"positive={positive} negative={negative} abnormal={abnormal}"))

        weight_total = sum(item.weight for item in factors) or 1.0
        score = sum(item.score * item.weight for item in factors) / weight_total
        agreement = abs(sum((1 if item.score > 0 else -1 if item.score < 0 else 0) * item.weight for item in factors)) / weight_total
        confidence = max(0.0, min(1.0, abs(score) * 0.55 + agreement * 0.30 + min(1.0, len(factors) / 12) * 0.15))
        if score > 0.08 and confidence >= 0.6:
            direction = "long"
        elif score < -0.08 and confidence >= 0.6:
            direction = "short"
        else:
            direction = "hold"
        recommended = (MAX_NOTIONAL * Decimal(str(confidence))).quantize(Decimal("0.01")) if direction != "hold" else Decimal("0")
        top_factors = sorted(factors, key=lambda item: abs(item.score * item.weight), reverse=True)[:4]
        reasons = [f"{item.name}: {item.reason} ({item.score:+.2f})" for item in top_factors]

        return ProfessionalSignal(
            symbol=symbol,
            direction=direction,
            score=round(score, 6),
            confidence=round(confidence, 6),
            recommended_amount=recommended,
            reasons=reasons,
            factors=factors,
            decision_latency_ms=round((time.perf_counter() - started) * 1000, 3),
        )
